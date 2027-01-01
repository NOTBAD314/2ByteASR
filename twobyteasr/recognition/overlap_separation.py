"""Offline or worker-assisted recovery of two independent simultaneous speech lanes.

The opt-in entry accepts pre-existing speech evidence, *not* an open Studio
project. All time ranges are half-open source seconds. A worker can suggest
two tracks without identifying them; in that case solo speech must resolve
their permutation before either lane can enter the transcript.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from .overlap_backends import (LOCAL_ASR_BACKENDS, PrimaryASR, SepFormer, SeparationBackend,
                               Sources, SpectralSeparator, WorkerSeparator)
from .speaker_vault_audio import Activity, activity_spans, embed_batch, mono, solo_samples, spectral_embedding
from .transcript_data import SpeechSegment, SubtitleCue, WordUnit, serialize_segments

__all__ = ("Activity", "OverlapWindow", "detect_overlaps", "SeparationBackend", "Sources",
           "SpectralSeparator", "WorkerSeparator", "SepFormer", "PrimaryASR", "LOCAL_ASR_BACKENDS",
           "WindowEvidence", "EpisodeResult", "resolve_episode")


@dataclass(frozen=True)
class OverlapWindow:
    start: float
    end: float
    speakers: tuple[str, str]
    confidence: float
    rms: float


def _windows(pcm, rate, spans, min_seconds, min_confidence, min_rms):
    if not 0 < min_seconds <= 10 or not 0 < min_confidence <= 1 or not 0 < min_rms <= 1:
        raise ValueError("invalid overlap thresholds")
    pairs = []
    for lo, hi, active in spans:
        # Do not reassign a third, even low-confidence, participant to one of two tracks.
        if len(active) != 2 or min(active.values()) < min_confidence:
            continue
        speakers = tuple(sorted(active))
        confidence = min(active.values())
        if pairs and pairs[-1][1:3] == (lo, speakers):
            lo, _, _, previous = pairs.pop()
            confidence = min(confidence, previous)
        pairs.append((lo, hi, speakers, confidence))
    for start, end, speakers, confidence in pairs:
        # Bound SepFormer's attention matrix. Avoid tiny discarded final chunks.
        count = (end - start + 20 * rate - 1) // (20 * rate)
        for i in range(count):
            lo = start + (end - start) * i // count
            hi = start + (end - start) * (i + 1) // count
            if hi - lo < min_seconds * rate:
                continue
            rms = float(np.sqrt(np.mean(np.square(pcm[lo:hi], dtype=np.float64))))
            if rms >= min_rms:
                yield OverlapWindow(lo / rate, hi / rate, speakers, confidence, rms)


def detect_overlaps(audio, sample_rate, activities, *, min_seconds=.18, min_confidence=.50, min_rms=.003):
    """Require concurrent distinct voices and non-silent energy over the shared interval."""
    pcm = mono(audio, sample_rate)
    spans = activity_spans(activities, sample_rate, len(pcm))
    return tuple(_windows(pcm, sample_rate, spans, min_seconds, min_confidence, min_rms))


@dataclass
class WindowEvidence:
    window: OverlapWindow
    original: tuple[SpeechSegment, ...]
    status: str = "review"
    reason: str = ""
    speakers: tuple[str, ...] = ()
    candidates: tuple[SpeechSegment, ...] = ()
    path: str = ""
    _samples: tuple = field(default=(), repr=False)
    quality: dict = field(default_factory=dict)
    sample_rate: int = 16000

    def audio(self):
        """Exact mixture followed by raw worker channels in their recorded order."""
        if self.path:
            return tuple(np.load(Path(self.path) / "audio.npy", allow_pickle=False))
        return self._samples

    def archive(self, folder, sample_rate, backend):
        root = Path(folder)
        root.mkdir(parents=True, exist_ok=True)
        dest = Path(tempfile.mkdtemp(prefix="overlap-", dir=root)).resolve()
        np.save(dest / "audio.npy", np.stack(self._samples), allow_pickle=False)
        report = dict(version=1, window=asdict(self.window), sample_rate=sample_rate, backend=backend,
                      status=self.status, reason=self.reason, speakers=self.speakers,
                      original=serialize_segments(self.original), candidates=serialize_segments(self.candidates))
        # A reader only treats a directory as complete once this receipt exists.
        tmp = dest / "receipt.tmp"
        tmp.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        tmp.replace(dest / "receipt.json")
        self.path = str(dest)
        self._samples = ()


@dataclass(frozen=True)
class EpisodeResult:
    segments: tuple[SpeechSegment, ...]
    evidence: tuple[WindowEvidence, ...]
    protected_ids: frozenset[int] = frozenset()

    @property
    def cues(self):
        result = []
        for row in self.segments:
            start, end = row.start, row.end
            if (0 <= row.final_start < row.final_end < float("inf")
                    and round(row.final_end * 1000) > round(row.final_start * 1000)):
                start, end = row.final_start, row.final_end
            result.append(SubtitleCue(row.segment_id, start, end, row.final_text or row.text,
                                      timing_locked=_timing_locked(row), speaker=row.speaker))
        return tuple(sorted(result, key=lambda cue: (cue.start, cue.speaker, cue.end, cue.cue_id)))

    def to_project(self, media_path):
        """Build a detached Studio document. References are speaker-specific, not time-only."""
        from ..projects.studio_project import project_from_runtime_cues

        evidence = {}
        listening = {}
        for record in self.evidence:
            if record.path and record.quality:
                for row in record.original:
                    if row.speaker in record.speakers:
                        listening.setdefault(row.segment_id, []).append(dict(
                            archive=record.path, media_path=str(Path(media_path).resolve()),
                            channel=record.speakers.index(row.speaker), start=record.window.start,
                            end=record.window.end))
        for segment in self.segments:
            item = asdict(segment)
            item.update(start_ms=round(1000 * segment.start), end_ms=round(1000 * segment.end),
                        speaker_id=segment.speaker, words=[
                            dict(text=w.text, start_ms=round(1000 * w.start), end_ms=round(1000 * w.end))
                            for w in map(_word, segment.words)])
            provenance = item["caption_arbitration"].get("overlap")
            if provenance and 0 <= provenance.get("window", -1) < len(self.evidence):
                record = self.evidence[provenance["window"]]
                provenance["original_ids"] = [r.segment_id for r in record.original]
                if record.path:
                    provenance["archive"] = record.path
            if segment.segment_id in listening:
                item["caption_arbitration"]["overlap_review"] = listening[segment.segment_id]
            evidence[f"segment:{segment.segment_id}"] = item
        # Keep ID zero instead of letting the legacy allocator treat it as absent.
        cues = [replace(c, cue_id=str(c.cue_id)) for c in self.cues]
        project = project_from_runtime_cues(media_path, cues, asr_evidence=evidence)
        sources = {str(r.segment_id): r for r in self.segments}
        manual = dict(project.studio_state.get("manual_caption_text") or {})
        for cue in project.cues:
            row = sources[cue.id]
            cue.evidence_refs = [f"segment:{cue.id}"]
            if _timing_locked(row):
                cue.transform["timing_locked"] = True
            if _manual_text(row, self.protected_ids):
                cue.original_text = row.text
                manual[cue.id] = cue.text
        if manual:
            return replace(project, studio_state={**project.studio_state, "manual_caption_text": manual})
        return project


def _word(word):
    if isinstance(word, WordUnit):
        return word
    if "start_ms" in word:
        start, end = word["start_ms"] / 1000, word["end_ms"] / 1000
    else:
        start, end = word["start"], word["end"]
    return WordUnit(float(start), float(end), str(word.get("text") or word.get("word") or ""),
                    float(word.get("probability") or 0.))


def _assign(sources, window, anchors, embedder, rate):
    if sources.speakers is not None:
        if sorted(sources.speakers) != list(window.speakers):
            raise ValueError("worker speaker mismatch")
        return tuple(sources.speakers)
    a, b = window.speakers
    if a not in anchors or b not in anchors:
        return ()
    left, right, first, second = embed_batch(embedder, [anchors[a], anchors[b], *sources.tracks], rate)
    direct = (left @ first, right @ second)
    reverse = (left @ second, right @ first)
    best = max(direct, reverse, key=sum)
    if min(best) < .25 or abs(sum(direct) - sum(reverse)) < .16:
        return ()
    return (a, b) if best == direct else (b, a)


def _shift(row, window, speaker, channel, index):
    offset = window.start
    duration = window.end - offset
    if not 0 <= row.start < row.end <= duration + .0001 or not row.text.strip():
        raise ValueError("ASR outside overlap")
    words = []
    for word in map(_word, row.words):
        if not 0 <= word.start < word.end <= duration + .0001:
            raise ValueError("word outside overlap")
        words.append(replace(word, start=offset + word.start, end=min(window.end, offset + word.end)))
    lo, hi = offset + row.start, min(window.end, offset + row.end)
    if round(1000 * hi) <= round(1000 * lo):
        raise ValueError("empty Studio interval")
    receipt = deepcopy(row.caption_arbitration)
    receipt["overlap"] = dict(window=index, channel=channel, start=offset, end=window.end)
    return replace(row, start=lo, end=hi, words=words, speaker=speaker, final_start=lo, final_end=hi,
                   final_text=row.final_text or row.text, caption_arbitration=receipt)


_HUMAN = {"user", "human", "manual", "edited"}


def _timing_locked(row):
    return row.timing_locked or row.final_timing_owner.casefold() in _HUMAN


def _manual_text(row, protected_ids):
    return (row.segment_id in protected_ids or row.final_text not in ("", row.text)
            or row.final_text_owner.casefold() in _HUMAN or bool(row.caption_arbitration.get("manual_edit")))


def _protected(row, protected_ids):
    return _timing_locked(row) or _manual_text(row, protected_ids)


def _lane_safe(record, min_seconds):
    """Require useful, non-overlapping output on *both* channels before replacing text."""
    for speaker in record.speakers:
        rows = sorted((r for r in record.candidates if r.speaker == speaker), key=lambda r: r.start)
        if sum(r.end - r.start for r in rows) + 1e-6 < min_seconds:
            return False
        if any(a.end > b.start + .0001 for a, b in zip(rows, rows[1:])):
            return False
        # Some local engines supply no posterior (stored as the legacy 0).
        # Never mistake absence for a measured rejection.
        for row in rows:
            measured = row.confidence != 0 or row.caption_arbitration.get("confidence_kind") == "measured"
            if measured and not .50 <= row.confidence <= 1:
                return False
        originals = [r for r in record.original if r.speaker == speaker and
                     record.window.start <= r.start < r.end <= record.window.end]
        # Guard both text and acoustic support: a one-word answer at the
        # midpoint is not a replacement for a sentence. Count letters/digits
        # so changing punctuation alone does not trigger a rejection.
        def units_of_text(items):
            return sum(ch.isalnum() for row in items for ch in row.text)

        if units_of_text(rows) < .60 * units_of_text(originals):
            return False
        for original in originals:
            covered = sum(max(0., min(r.end, original.end) - max(r.start, original.start)) for r in rows)
            if covered + 1e-6 < .80 * (original.end - original.start):
                return False
            units = list(map(_word, original.words)) or [original]
            if any(not any(row.start <= (word.start + word.end) / 2 < row.end for row in rows)
                   for word in units):
                return False
    return True


def _recover(record, rate, anchors, backend, transcribe, index, min_seconds):
    mixture = record._samples[0]
    window = record.window
    sources = backend.separate(mixture.copy(), rate, speakers=window.speakers, anchors=anchors)
    if len(sources.tracks) != 2:
        raise ValueError("two tracks required")
    tracks = tuple(mono(track, rate).copy() for track in sources.tracks)
    if any(len(track) != len(mixture) for track in tracks):
        raise ValueError("worker shifted the timebase")
    record._samples = (mixture, *tracks)
    if any(np.std(t) < 1e-5 for t in tracks) or abs(np.corrcoef(*tracks)[0, 1]) > .985:
        record.reason = "empty_or_duplicate_source"
        return
    labels = _assign(Sources(tracks, sources.speakers), window, anchors,
                     getattr(backend, "embedder", spectral_embedding), rate)
    record.speakers = labels
    for channel, track in enumerate(tracks):
        # Neural separators have arbitrary scale. Avoid clipping the ASR WAV,
        # keeping the unscaled worker signals for later listening.
        normalized = track / max(1., float(np.max(np.abs(track))) / .98)
        speaker = labels[channel] if labels else f"unassigned-{channel}"
        rows = tuple(_shift(r, window, speaker, channel, index) for r in transcribe(normalized, rate))
        record.candidates += rows
    if not labels:
        record.reason = "unassigned_sources"
    elif {s.speaker for s in record.candidates} != set(labels):
        record.reason = "incomplete_asr"
    elif any(r.speaker not in labels for r in record.original):
        record.reason = "conflicting_speaker"
    elif not _lane_safe(record, min_seconds):
        record.reason = "insufficient_coverage"
    if labels and os.environ.get("TWOBYTEASR_EVIDENCE_PROOFREAD") == "1":
        from .separation_gate import lane_decisions
        record.quality = lane_decisions(record._samples, rate, labels, record.original, record.candidates)


def resolve_episode(audio, sample_rate, segments, *, backend: SeparationBackend, transcribe,
                    protected_ids=(), evidence_dir=None, activities=None, min_confidence=.50,
                    min_seconds=.18, min_rms=.003):
    """Recover each eligible overlap independently. Never overwrite a boundary-crossing cue.

    The optional activities track can recover speech absent from the first
    transcript. Without one, each segment's confidence is used as the activity
    confidence. Supply protected_ids for human edits without explicit owners.
    """
    if os.environ.get("TWOBYTEASR_ASR_NEXTGEN") != "1":
        return EpisodeResult(tuple(segments), (), frozenset(protected_ids))
    from .service import CancelledError

    pcm = mono(audio, sample_rate)
    original = tuple(segments)
    retained = {r.segment_id: r for r in original}
    if len(retained) != len(original):
        raise ValueError("non-unique source segment IDs")
    protected = set(protected_ids)
    next_id = max(retained, default=0) + 1
    timeline = activities if activities is not None else original
    spans = list(activity_spans(timeline, sample_rate, len(pcm)))
    windows = tuple(_windows(pcm, sample_rate, spans, min_seconds, min_confidence, min_rms))
    anchors = solo_samples(pcm, sample_rate, spans) if windows else {}
    starts, ends = [w.start for w in windows], [w.end for w in windows]
    affected = [[] for _ in windows]
    for row in original:
        for i in range(bisect_right(ends, row.start), bisect_left(starts, row.end)):
            affected[i].append(row)
    evidence = []
    for i, window in enumerate(windows):
        lo, hi = round(window.start * sample_rate), round(window.end * sample_rate)
        record = WindowEvidence(window, tuple(affected[i]), _samples=(pcm[lo:hi].copy(),), sample_rate=sample_rate)
        evidence.append(record)
        try:
            _recover(record, sample_rate, {s: anchors[s] for s in window.speakers if s in anchors},
                     backend, transcribe, i, min_seconds)
        except CancelledError:
            raise
        except (ValueError, RuntimeError, OSError, KeyError, TypeError, AttributeError,
                EOFError) as exc:
            record.reason = type(exc).__name__
        if not record.reason:
            held = {r.speaker for r in record.original if _protected(r, protected)
                    or r.start < window.start or r.end > window.end}
            rejected = {label for label, gate in record.quality.items() if not gate.accepted}
            held.update(rejected)
            for r in record.original:
                if r.speaker not in held:
                    retained.pop(r.segment_id, None)
            for row in record.candidates:
                if row.speaker not in held:
                    retained[next_id] = replace(row, segment_id=next_id)
                    next_id += 1
            record.status = ("review" if len(held) == 2 else "partial") if held else "merged"
            if held:
                record.reason = "prefer_mixture" if rejected else "protected_or_crossing"
        if evidence_dir is not None:
            record.archive(evidence_dir, sample_rate, type(backend).__name__)
    rows = tuple(sorted(retained.values(), key=lambda r: (r.start, r.speaker, r.end, r.segment_id)))
    return EpisodeResult(rows, tuple(evidence), frozenset(protected))
