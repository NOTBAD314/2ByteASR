"""Opt-in, local-only voice profiles. Anonymous track IDs remain project-local.

Only explicit enrolment and confirmation may add a sample.  Store the sum
of unit embeddings and a count, not the waveform or each constituent vector.
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field, replace
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

import numpy as np

from .speaker_vault_audio import EcapaEmbedder, extract_voices, spectral_embedding, unit

__all__ = ("VoiceProfile", "VoiceMatch", "SpeakerVault", "apply_speaker_matches",
           "EcapaEmbedder", "extract_voices", "spectral_embedding")


_PORTABLE = frozenset({
    "font_family", "latin_font_family", "font_size", "primary_color", "outline_color", "outline_width",
    "outline2_color", "outline2_width", "shadow", "bold", "italic", "underline", "back_color",
    "border_style", "spacing", "font_style_name", "font_weight",
})


def portable_style(style):
    """Carry typography across episodes without local font paths, geometry or executable effects."""
    return {name: getattr(style, name) for name in _PORTABLE} if style is not None else {}


@dataclass(frozen=True)
class VoiceProfile:
    key: str
    name: str
    role: str = "guest"
    color: str = ""
    style_id: str = ""
    series: str = ""
    notes: str = ""
    threshold: float = .92
    preset: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.key.strip() or not self.name.strip() or self.role not in ("host", "partner", "guest"):
            raise ValueError("invalid voice profile")
        if self.color and not re.fullmatch("#[0-9a-fA-F]{6}", self.color):
            raise ValueError("expected #RRGGBB")
        if not isinstance(self.preset, dict) or not self.preset.keys() <= _PORTABLE:
            raise ValueError("invalid voice style")
        if self.preset:
            from ..projects.studio_project import SubtitleStyle
            style = SubtitleStyle("voice", "Voice", **self.preset)
            style.validate()
            object.__setattr__(self, "preset", {key: getattr(style, key) for key in self.preset})
        if not 0 < self.threshold <= 1:
            raise ValueError("invalid similarity threshold")


@dataclass(frozen=True)
class VoiceMatch:
    status: str
    profile: VoiceProfile | None = None
    score: float = 0.
    samples: int = 0
    _revision: str = field(default="", repr=False)
    _sample: tuple[float, ...] = field(default=(), repr=False)
    runner_up: float | None = field(default=None, repr=False, compare=False)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS voice_profiles (
    model TEXT NOT NULL, id TEXT NOT NULL, profile TEXT NOT NULL,
    vector_sum BLOB NOT NULL, samples INTEGER NOT NULL CHECK(samples > 0),
    revision TEXT NOT NULL, PRIMARY KEY (model, id))
"""


class SpeakerVault:
    """Short SQLite transactions. No file creation on lookup or a missing bank."""

    def __init__(self, path, *, model="spectral-v1", candidate_threshold=.70, margin=.06):
        self.path = Path(path).resolve()
        if not model.strip() or not 0 < candidate_threshold <= 1 or not 0 <= margin <= 1:
            raise ValueError("invalid voice matching policy")
        self.model = model
        self.candidate_threshold = candidate_threshold
        self.margin = margin

    @contextmanager
    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            db.execute(_SCHEMA)
            yield db

    def _rows(self):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            rows = db.execute("SELECT profile, vector_sum, samples, revision FROM voice_profiles "
                              "WHERE model=? ORDER BY id", (self.model,)).fetchall()
        return [(VoiceProfile(**json.loads(meta)), np.frombuffer(data, dtype="<f8"), n, version)
                for meta, data, n, version in rows]

    def profiles(self):
        return tuple(row[0] for row in self._rows())

    def delete(self, key):
        if not self.path.exists():
            return False
        with self._write() as db:
            return db.execute("DELETE FROM voice_profiles WHERE model=? AND id=?",
                              (self.model, key)).rowcount == 1

    def _add(self, profile, vectors, revision=None):
        samples = [unit(v) for v in vectors]
        if not samples:
            raise ValueError("missing voice samples")
        total, count = np.sum(np.stack(samples), axis=0), len(samples)
        with self._write() as db:
            prior = db.execute("SELECT vector_sum, samples, revision FROM voice_profiles "
                               "WHERE model=? AND id=?", (self.model, profile.key)).fetchone()
            if revision is not None and (not prior or prior[2] != revision):
                raise ValueError("voice candidate expired")
            if prior:
                old = np.frombuffer(prior[0], dtype="<f8")
                if old.shape != total.shape:
                    raise ValueError("embedding dimension changed")
                total += old
                count += prior[1]
            unit(total)  # a cancelling pair must not leave an unusable profile
            db.execute("INSERT OR REPLACE INTO voice_profiles VALUES (?,?,?,?,?,?)",
                       (self.model, profile.key, json.dumps(asdict(profile), ensure_ascii=False),
                        total.astype("<f8").tobytes(), count, uuid4().hex))
        return count

    def enroll(self, profile: VoiceProfile, embeddings):
        """Explicitly add approved samples and replace the presentation metadata."""
        return self._add(profile, embeddings)

    def _rank(self, embedding, rows, series):
        probe = unit(embedding)
        ranked = []
        for profile, total, n, revision in rows:
            if profile.series and profile.series != series:
                continue
            if total.shape != probe.shape:
                continue
            score = float(np.clip(unit(total) @ probe, -1., 1.))
            ranked.append((score, profile, n, revision))
        ranked.sort(key=lambda row: row[0], reverse=True)
        if not ranked or ranked[0][0] < self.candidate_threshold:
            return VoiceMatch("unknown", score=ranked[0][0] if ranked else 0.)
        score, profile, n, revision = ranked[0]
        clear = len(ranked) == 1 or score - ranked[1][0] > self.margin
        status = "auto" if clear and score >= profile.threshold else "candidate"
        if os.environ.get("TWOBYTEASR_EVIDENCE_PROOFREAD") == "1":
            from .evidence_graph import voice_decision
            status = voice_decision(score, ranked[1][0] if len(ranked) > 1 else None,
                                    threshold=profile.threshold, margin=self.margin,
                                    candidate_threshold=self.candidate_threshold, samples=n)
            if status == "unknown":
                return VoiceMatch(status, score=score)
        return VoiceMatch(status, profile, score, n, revision, tuple(map(float, probe)),
                          ranked[1][0] if len(ranked) > 1 else None)

    def match(self, embedding, *, series=""):
        return self._rank(embedding, self._rows(), series)

    def confirm(self, match: VoiceMatch):
        """Add exactly once. A concurrent edit or deletion invalidates the offer."""
        if match.status != "candidate" or not match.profile or not match._revision:
            raise ValueError("not a pending voice candidate")
        n = self._add(match.profile, [match._sample], match._revision)
        return VoiceMatch("confirmed", match.profile, match.score, n)

    def identify(self, audio, sample_rate, segments, *, series="", embedder=spectral_embedding):
        if getattr(embedder, "model", self.model) != self.model:
            raise ValueError("wrong embedding model for this bank")
        if not self.path.exists():
            return {}
        probes = extract_voices(audio, sample_rate, segments, embedder=embedder)
        return self.identify_vectors(probes, series=series)

    def identify_vectors(self, probes, *, series=""):
        """Rank a single frozen batch for both preview and explicit enrolment."""
        rows = self._rows()
        if not rows:
            return {}
        matches = {key: self._rank(probe, rows, series) for key, probe in probes.items()}
        # Two labels pointing to the same person need review, never merge them
        # just because a timbre happens to be similar.
        counts = Counter(m.profile.key for m in matches.values() if m.status == "auto")
        for key, match in matches.items():
            if match.status == "auto" and counts[match.profile.key] > 1:
                matches[key] = replace(match, status="candidate")
        return matches


def apply_speaker_matches(project, matches):
    """Style a *detached new* Studio project. No raw IDs, words, locks or host flags change."""
    from ..projects.auto_pipeline import _cue_has_manual_style, _is_anonymous_speaker

    state = project.studio_state
    locked = set(state.get("locked_speakers") or ()) | set(state.get("subtitle_track_locks") or ())
    entries = project.generation_metadata.get("speaker_names", {}).get("entries", {})
    styles = {style.id for style in project.styles}
    changed = {}
    for speaker in project.speakers:
        match = matches.get(speaker.id)
        if (not match or not match.profile or match.status not in {"auto", "confirmed"}
                or speaker.id in locked or speaker.hidden):
            continue
        entry = entries.get(speaker.id)
        if entry is not None and (not entry.get("automatic") or entry.get("name") != speaker.name):
            continue
        if not _is_anonymous_speaker(speaker.name, speaker.id):
            continue
        profile = match.profile
        speaker.name = profile.name
        if entry is not None:
            entry.update(name=profile.name, automatic=False)
        # Preserve any hand-picked presentation even on an anonymous speaker.
        if speaker.style_id == "default" and not speaker.color:
            if profile.style_id in styles:
                speaker.style_id = profile.style_id
            speaker.color = profile.color
            changed[speaker.id] = profile
    for cue in project.cues:
        profile = changed.get(cue.speaker_id)
        if not profile or _cue_has_manual_style(cue):
            continue
        if profile.style_id in styles:
            cue.style_id = cue.base_preset_id = profile.style_id
        fallback = {} if profile.style_id in styles else profile.preset
        if fallback or profile.color:
            cue.appearance_override = {**fallback, **cue.appearance_override}
            if profile.color:
                cue.appearance_override["primary_color"] = profile.color
            cue.appearance_generation += 1
    return tuple(changed)
