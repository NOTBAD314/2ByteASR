"""Read-only, occurrence-scoped evidence for Studio proofreading.

A card points to the source and to the exact character span in one live
instance. The edges in 'candidates' keep conflicting explanations inspectable.
No model calls, text edits, learning or speaker registration happen here.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache
from itertools import accumulate
import json
from math import isfinite
import os
from pathlib import Path
import re
import sqlite3

import numpy as np

from ..glossary.literal_automaton import LiteralAutomaton
from ..glossary.terminology import GlossarySnapshot, TermResolver
from ..projects.document_read import read_cues, read_fields, read_selected
from ..subtitle_rules import chinese_script
from .separation_gate import GateDecision, archive_stamp, archive_tracks, audition
from .visual_glossary_bridge import VisualGlossary, VisualTerm


def voice_decision(score, runner_up=None, *, threshold=.92, margin=.08, candidate_threshold=.45, samples=0) -> str:
    """A cosine is not a probability. Weak or ambiguous probes cannot assign a name."""
    if not (0 < threshold <= 1 and 0 <= margin <= 1 and 0 < candidate_threshold <= 1
            and max(.45, candidate_threshold) <= score <= 1):
        return "unknown"
    if runner_up is not None:
        if not -1 <= runner_up <= score:
            return "unknown"
        if score - runner_up <= max(.08, margin) + 1e-12:
            return "candidate"
    # One enrolment cannot describe within-speaker variation. Leave close
    # matches as named listening candidates until another sample is approved.
    floor = .92 if type(samples) is int and samples >= 2 else .96
    return "auto" if score >= max(floor, threshold) else "candidate"


@dataclass(frozen=True)
class ConfidenceCalibration:
    """Optional reliability curve fitted *only* on separate, labelled development cases."""
    upper: tuple[float, ...]
    rates: tuple[float, ...]

    def __post_init__(self):
        if (not self.upper or len(self.upper) != len(self.rates)
                or not all(0 <= value <= 1 for value in (*self.upper, *self.rates))
                or any(a >= b for a, b in zip(self.upper, self.upper[1:]))
                or any(a > b for a, b in zip(self.rates, self.rates[1:]))):
            raise ValueError("invalid reliability curve")

    @classmethod
    def fit(cls, examples):
        # Pool adjacent violators. Ties have one score, with a single uniform
        # prior per tied score to keep tiny development sets conservative.
        bins = defaultdict(Counter)
        for score, correct in examples:
            if not 0 <= score <= 1 or type(correct) is not bool:
                raise ValueError("expected bounded score and a boolean label")
            bins[score][correct] += 1
        if not bins:
            raise ValueError("empty calibration set")
        blocks = []
        for score, labels in sorted(bins.items()):
            yes, n = labels[True] + 1, sum(labels.values()) + 2
            while blocks and blocks[-1][1] * n > yes * blocks[-1][2]:
                _, wins, count = blocks.pop()
                yes, n = yes + wins, n + count
            blocks.append((score, yes, n))
        return cls(tuple(b for b, _, _ in blocks), tuple(y / n for _, y, n in blocks))

    def predict(self, score):
        if not 0 <= score <= 1:
            raise ValueError("invalid score")
        return self.rates[min(len(self.rates) - 1, bisect_left(self.upper, score))]


# Isotonic fit on the 47 scorable development observations in the frozen W16
# corpus. It is an extra veto on "high", never a substitute for independent
# evidence or a probability estimate for natural speech. Explicitly supplied
# calibrators can still be tested without changing the Studio score.
DEVELOPMENT_RELIABILITY = ConfidenceCalibration((.74, .77, .99), (4/11, .5, 41/46))


@dataclass(frozen=True)
class AudioRef:
    path: str
    start_ms: int
    end_ms: int
    stream: int = 0
    channel: int | None = None  # audio.npy: mix=0, raw worker channels=1,2
    sample_rate: int = 16000
    home_stream_index: int | None = None
    home_clock: bool = False
    _samples: object = field(default=None, repr=False, compare=False)
    _stamp: tuple = field(default=(), repr=False)

    def pcm(self):
        """Return a detached mono float32 interval. Media files use the Studio player."""
        if self.channel not in (0, 1, 2):
            raise ValueError("use the media player for source files")
        if self.path:
            path = Path(self.path)
            if archive_stamp(path) != self._stamp:
                raise ValueError("overlap audio changed")
            track = archive_tracks(path, self.sample_rate)[self.channel]
        else:
            track = self._samples
        a, b = (round(ms * self.sample_rate / 1000) for ms in (self.start_ms, self.end_ms))
        if track is None or not 0 <= a < b <= len(track) + self.sample_rate // 1000:
            raise ValueError("invalid listening interval")
        clip = np.array(track[a:b], dtype=np.float32, copy=True)
        if not clip.size or not np.isfinite(clip).all():
            raise ValueError("invalid overlap samples")
        return clip


@dataclass(frozen=True)
class FrameRef:
    path: str
    at_ms: int
    text: str
    category: str
    confidence: float | None
    clip_id: str = ""


@dataclass(frozen=True)
class VoiceEvidence:
    status: str
    key: str
    name: str
    score: float


@dataclass(frozen=True)
class HistoryHit:
    source: str
    target: str
    project_id: str
    cue_id: str
    series: str = ""
    person: str = ""
    span: tuple[int, int] | None = None


@dataclass(frozen=True)
class Candidate:
    target: str
    entity_id: str
    raw_score: float
    reasons: tuple[str, ...]
    frames: tuple[FrameRef, ...]
    libraries: tuple[str, ...]
    history: tuple[HistoryHit, ...]
    acoustic_models: tuple[str, ...]
    families: int
    kind: str = ""
    listen_reason: str = ""
    listen_sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceCard:
    cue_id: str
    text: str
    start: int
    end: int
    before: str
    after: str
    entity_id: str
    speaker_id: str
    start_ms: int
    end_ms: int
    confidence: float
    raw_score: float
    high_confidence: bool
    reasons: tuple[str, ...]
    alternatives: tuple[str, ...]
    protected: bool
    original: AudioRef | None
    separated: AudioRef | None
    prefer_separated: bool
    frames: tuple[FrameRef, ...]
    libraries: tuple[str, ...]
    history_count: int
    voice: VoiceEvidence | None
    mix: AudioRef | None = None
    overlap: tuple[int, int, str] | None = None
    gate: GateDecision | None = None
    candidates: tuple[Candidate, ...] = ()
    focus: AudioRef | None = None

    @property
    def review_only(self):
        return bool(self.after and not self.entity_id)

    @property
    def batchable(self):
        return bool(self.after and self.entity_id and not self.protected and "conflict" not in self.reasons
                    and not {"unmapped", "cut_word", "cut_sentence"}.intersection(self.reasons))


@dataclass(frozen=True)
class EvidenceGraph:
    cards: tuple[EvidenceCard, ...]

    @cached_property
    def _index(self):
        by_cue, by_entity = defaultdict(list), defaultdict(list)
        for card in self.cards:
            by_cue[card.cue_id].append(card)
            if card.batchable:
                by_entity[card.entity_id].append(card)
        return by_cue, by_entity

    def for_cue(self, cue_id):
        return tuple(self._index[0].get(cue_id, ()))

    def related(self, card):
        if not card.batchable or card not in self.for_cue(card.cue_id):
            return ()
        peers = self._index[1].get(card.entity_id, ())
        kinds = {c.candidates[0].kind for c in peers if c.candidates and c.candidates[0].kind}
        kind = card.candidates[0].kind if card.candidates else ""
        return tuple(other for other in peers if other != card and other.after == card.after
                     and (len(kinds) <= 1 or kind and other.candidates and other.candidates[0].kind == kind))


def _same(path, other):
    return bool(path and other and os.path.normcase(os.path.normpath(path)) == os.path.normcase(os.path.normpath(other)))


def _voices(matches, info, series):
    """An archived candidate, a collision or missing identity can never be promoted."""
    rows = {}
    if matches is None:
        from .nextgen_delivery import enabled, voice_bank
        profiles = {}
        if info.get("voices") and enabled():
            try:
                profiles = {p.key: p for p in voice_bank().profiles() if not p.series or p.series == series}
            except (OSError, sqlite3.Error, ValueError):
                pass
        for label, old in (info.get("voices") or {}).items():
            if isinstance(old, dict):
                key = old.get("key")
                rows[label] = old.get("status"), old.get("score"), profiles.get(key), key, None, old.get("samples", 0)
    else:
        for label, match in matches.items():
            profile = match.profile
            if profile and profile.series and profile.series != series:
                continue
            rows[label] = (match.status, match.score, profile, profile.key if profile else "",
                           getattr(match, "runner_up", None), match.samples)
    result = {}
    counts = Counter(k for status, _, _, k, _, _ in rows.values() if status == "auto" and k)
    for sid, (status, score, profile, key, runner, samples) in rows.items():
        if type(score) not in (float, int) or not -1 <= score <= 1:
            continue
        if not key or status not in {"auto", "candidate", "confirmed"}:
            status = "unknown"
        elif status != "confirmed":
            vote = voice_decision(score, runner, threshold=profile.threshold if profile else .92, samples=samples)
            if vote == "unknown":
                status = "unknown"
            elif status != "auto" or counts[key] > 1 or vote != "auto":
                status = "candidate"
        if status == "unknown":
            key = ""
        result[sid] = VoiceEvidence(status, key, profile.name if key and profile else "", score)
    return result


def _snapshot(project, meta, series):
    from ..glossary.terminology import snapshot_glossaries
    from ..projects.series_store import SeriesStore

    try:
        frozen = GlossarySnapshot.from_dict(meta.get("terminology_snapshot") or {})
    except (KeyError, TypeError, AttributeError, ValueError):
        frozen = GlossarySnapshot()
    ids = list(project.glossary_ids)
    if series:
        try:
            bound = SeriesStore().get(series)
            if bound and bound.id == series:
                ids.extend(bound.glossary_ids)
        except (ValueError, OSError):
            pass
    if not ids:
        return frozen
    import subtitle_core as legacy
    current = snapshot_glossaries(legacy, ids)
    known = {library.id for library in current.libraries}
    return GlossarySnapshot(tuple(lib for lib in current.libraries if lib.found) + tuple(
        lib for lib in frozen.libraries if lib.id not in known and lib.found))


def _history(project, meta, memory, series, history):
    """Only opted-in or explicitly confirmed events, deduplicated by their origin."""
    from ..glossary.creator_memory import CreatorMemory
    from ..glossary.adaptive_intent import applies
    from ..runtime_paths import user_data_root

    for row in history:
        if (row.series and row.series == series) or (not row.series and row.project_id == project.project_id):
            yield row
    for job in meta.get("glossary_review_jobs") or ():
        if (not isinstance(job, dict) or job.get("source") != "user_confirmed"
                or job.get("project_id") != project.project_id
                or job.get("kind") not in {"recognition_entity_review", "project_entity_confirmation", "evidence_proofread"}):
            continue
        if project.media.fingerprint:
            if job.get("media_fingerprint") != project.media.fingerprint:
                continue
        elif not _same(job.get("media_path"), project.media.path):
            continue
        for row in job.get("confirmed_occurrences") or ():
            cue_id = row.get("cue_id")
            if not cue_id or ("applied_cue_ids" in job and cue_id not in job["applied_cue_ids"]):
                continue
            aliases = (row["alias"],) if row.get("alias") else job.get("aliases") or (job.get("alias"),)
            text, span = row.get("text") or "", row.get("span")
            for alias in aliases:
                if not isinstance(alias, str) or not alias or alias not in text:
                    continue
                if span is not None and (not isinstance(span, (list, tuple)) or len(span) != 2
                                         or not all(type(n) is int for n in span)
                                         or not 0 <= span[0] < span[1] <= len(text)
                                         or text[span[0]:span[1]] != alias):
                    continue
                yield HistoryHit(alias, job.get("canonical"), project.project_id, cue_id,
                                 span=tuple(span) if span else None)
    if memory is False:
        return
    if memory is None:
        memory = CreatorMemory(user_data_root() / "creator-memory")
    if not memory.path.is_file():
        return
    try:
        # Consent, series and events from one snapshot. Never call inventory(),
        # which is intentionally available even when recommendations are off.
        with memory._transaction() as db:
            if memory._state(db)[0] != 1:
                return
            context = dict(project=project.project_id, series=memory._series(db, project.project_id))
            for _, item in memory._items(db):
                if item.kind in ("correction", "name") and applies(item.context, context):
                    yield HistoryHit(item.source, item.target, item.project, item.event, item.series, item.person)
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return


@dataclass(frozen=True)
class _Interval:
    start_ms: int
    end_ms: int
    data: object


class _Intervals:
    """Index overlapping half-open intervals once, including nested long windows."""
    def __init__(self, rows):
        self.rows = sorted(rows, key=lambda row: row.start_ms)
        self.starts = tuple(x.start_ms for x in self.rows)
        self.ends = tuple(accumulate((x.end_ms for x in self.rows), max))

    def at(self, a, b):
        left, right = bisect_right(self.ends, a), bisect_left(self.starts, b)
        return (x for x in self.rows[left:right] if x.end_ms > a)


def _frames(project, info, visual, domain, path):
    from .visual_context import picture_spans

    clips = ()
    if visual and visual.terms and domain == "timeline":
        clips = picture_spans(project)
    intervals = _Intervals(_Interval(c.start, c.end, c) for c in clips)

    def pictures():
        for payload in (info.get("picture") or {}).get("terms") or ():
            try:
                term = VisualTerm(**payload)
            except TypeError:
                continue
            # W11 delivery scans the new, as-yet-uncut source.
            yield term, project.media.path, "source"
        for term in visual.terms if visual else ():
            yield term, path, domain

    grouped = defaultdict(list)
    for term, media, clock in pictures():
        a, b = term.start_ms, term.end_ms
        if (type(a) is not int or type(b) is not int or not 0 <= a < b
                or not isinstance(term.text, str) or not 1 < len(term.text) <= 64
                or term.confidence is not None and (
                    type(term.confidence) not in (float, int) or not .75 <= term.confidence <= 1)):
            continue
        if clock == "timeline":
            here = next((x.data for x in intervals.at(a, b) if x.start_ms <= a < x.end_ms
                         and (not term.clip_id or term.clip_id == x.data.clip_id)), None)
            if here is None and (term.clip_id or clips or project.video_tracks):
                continue
            if here:
                media = here.path
                stamp = here.source_time(a)
                b = min(b, here.end)
            else:
                stamp = a
        else:
            stamp = a
        ref = FrameRef(str(media), stamp, term.text, term.category, term.confidence, term.clip_id)
        grouped[clock].append(_Interval(a, b, ref))
    source, timeline = _Intervals(grouped["source"]), _Intervals(grouped["timeline"])

    def for_cue(cue, span):
        items = [row.data for row in timeline.at(cue.start_ms, cue.end_ms)]
        if span:
            items.extend(row.data for row in source.at(span.start_ms, span.end_ms) if _same(row.data.path, span.path))
        return tuple(dict.fromkeys(items))
    return for_cue


def _original(span, label, lanes, identity, main):
    """A relative audio ordinal does not identify an absolute container stream."""
    if not span:
        return None
    home = _same(span.path, main) and (not identity.get("path") or _same(identity["path"], span.path))
    selection = (identity.get("selection") or {}) if home else {}
    ordinal, index = selection.get("audio_stream", 0), selection.get("audio_stream_index")
    lane = lanes.get(label) or {}
    if lane.get("ordinal") is not None:
        if lane.get("source_path") and not _same(span.path, lane["source_path"]):
            return None
        ordinal, index = lane["ordinal"], lane.get("stream_index")
    if (type(ordinal) is not int or ordinal < 0
            or index is not None and (type(index) is not int or index < ordinal)):
        return None
    return AudioRef(str(span.path), span.start_ms, span.end_ms, stream=ordinal, home_stream_index=index,
                    home_clock=bool(home and ("audio_stream" in selection or lane.get("ordinal") is not None)))


def _duets(cues, spans, info, path, lanes):
    from .speaker_vault_audio import Activity, activity_spans

    # Two uses of one source may have different speaker overrides. They do
    # not overlap unless their *instance* intervals also intersect.
    instances = _Intervals(_Interval(c.start_ms, c.end_ms, (spans[c.id], c.speaker_id))
                           for c in cues if spans[c.id] and c.speaker_id)
    measured = []
    for row in info.get("overlap_ranges") or ():
        if isinstance(row, (tuple, list)) and len(row) == 4:
            a, b, left, right = row
            if (type(a) is int and type(b) is int and 0 <= a < b and left and right
                    and isinstance(left, str) and isinstance(right, str)):
                measured.append(_Interval(a, b, (left, right)))
    evidence = _Intervals(measured)

    def for_cue(cue, span):
        if not span:
            return None
        active = []
        lane = (lanes.get(cue.speaker_id) or {}).get("ordinal")
        for instance in instances.at(cue.start_ms, cue.end_ms):
            other, label = instance.data
            if (lanes.get(label) or {}).get("ordinal") != lane:
                continue
            both = span.intersection(other)
            if both:
                active.append(Activity(both.start_ms / 1000, both.end_ms / 1000, label))
        if _same(path, span.path):
            for row in evidence.at(span.start_ms, span.end_ms):
                a, b = max(row.start_ms, span.start_ms), min(row.end_ms, span.end_ms)
                active.extend(Activity(a / 1000, b / 1000, label) for label in row.data)
        if len(active) < 2:
            return None
        options = []
        for a, b, labels in activity_spans(active, 1000, span.end_ms):
            if len(labels) == 2 and cue.speaker_id in labels and b - a >= 180:
                peer = next(s for s in labels if s != cue.speaker_id)
                options.append((a, b, peer))
        return max(options, key=lambda v: v[1] - v[0], default=None)
    return for_cue


_BAD_EVIDENCE = (ValueError, KeyError, TypeError, AttributeError, EOFError, OSError, IndexError, OverflowError)


def _auditions(windows, domain, path, main):
    @lru_cache(maxsize=256)
    def load(folder, offset=0):
        try:
            return audition(folder, offset)
        except _BAD_EVIDENCE:
            return None

    def previews():
        for value in windows:
            offset, record = value if isinstance(value, tuple) else (0, value)
            if isinstance(record, (str, Path)):
                window = load(str(record), offset)
            else:
                try:
                    window = audition(record, offset)
                except _BAD_EVIDENCE:
                    continue
            if window:
                yield window

    external = _Intervals(previews())

    def archived(cue, span, rows):
        if not _same(span.path, main):
            return
        for _, row in rows:
            if row.get("speaker_id") != cue.speaker_id:
                continue
            receipt = row.get("caption_arbitration") or {}
            for entry in [receipt.get("overlap"), *(receipt.get("overlap_review") or ())]:
                if not isinstance(entry, dict) or not isinstance(entry.get("archive"), str):
                    continue
                if "media_path" in entry and not _same(entry["media_path"], span.path):
                    continue
                channel = entry.get("channel")
                if type(channel) is not int or channel not in (0, 1):
                    continue
                item = load(entry["archive"])
                if not item or item.speakers[channel] != cue.speaker_id:
                    continue
                start, end = entry.get("start"), entry.get("end")
                if not all(type(t) in (int, float) and isfinite(t) for t in (start, end)):
                    continue
                if (round(start * 1000), round(end * 1000)) != (item.start_ms, item.end_ms):
                    continue
                if "media_path" in entry and (row.get("segment_id"), cue.speaker_id) not in item.original_ids:
                    continue
                if span.start_ms < item.end_ms and item.start_ms < span.end_ms:
                    yield item

    def for_cue(cue, span, rows):
        if not span:
            return None, None, None
        a, b = (cue.start_ms, cue.end_ms) if domain == "timeline" else (span.start_ms, span.end_ms)
        options = []
        if domain == "timeline" or _same(span.path, path):
            options = [(item, a, b) for item in external.at(a, b) if cue.speaker_id in item.speakers]
        if not options:
            options = [(item, span.start_ms, span.end_ms) for item in archived(cue, span, rows)]
        if not options:
            return None, None, None
        item, a, b = max(options, key=lambda v: min(v[0].end_ms, v[2]) - max(v[0].start_ms, v[1]))
        start, end = max(0, a - item.start_ms), min(item.end_ms, b) - item.start_ms

        def ref(i):
            return AudioRef(item.path, start, end, channel=i, sample_rate=item.rate,
                            _samples=None if item.path else item.tracks[i], _stamp=item.stamp)
        return ref(0), ref(1 + item.speakers.index(cue.speaker_id)), item.quality[cue.speaker_id]
    return for_cue


def _focus(cue, a, b, rows, original, main):
    """Return only genuinely timed whole words. Do not guess a fraction of a word."""
    from .overlap_separation import _word
    from ..glossary.terminology import word_text_spans

    if not original or not _same(original.path, main):
        return None
    matches = set()
    for _, row in rows:
        if (row.get("speaker_id") != cue.speaker_id or not row.get("words")
                or row.get("start_ms") != original.start_ms or row.get("end_ms") != original.end_ms):
            continue
        try:
            words = word_text_spans(cue.text, map(_word, row["words"])) or ()
            inside = [(x, y, w) for x, y, w in words if a <= x < y <= b]
            if not inside or inside[0][0] != a or inside[-1][1] != b:
                continue
            times = [(round(word.start * 1000), round(word.end * 1000)) for _, _, word in inside]
        except _BAD_EVIDENCE:
            continue
        if all(original.start_ms <= x < y <= original.end_ms for x, y in times) and all(
                earlier[1] <= later[0] for earlier, later in zip(times, times[1:])):
            matches.add((times[0][0], times[-1][1]))
    if len(matches) == 1:
        start, end = matches.pop()
        return replace(original, start_ms=start, end_ms=end)
    return None


def _readings(cue, span, rows, main, overlap):
    """Only independent, same-owner observations covering this exact caption."""
    from .asr_source_evidence import project_row_observations
    if not rows or not span or not _same(span.path, main):
        return ()
    source = replace(cue, start_ms=span.start_ms, end_ms=span.end_ms)
    result = []
    for ref, row in rows:
        if (row.get("speaker_id") not in (None, "", cue.speaker_id)
                or row.get("start_ms") != span.start_ms or row.get("end_ms") != span.end_ms):
            continue
        for reading in project_row_observations(ref, row, source):
            if (reading["context_only"] or reading["coverage_unknown"]
                    or reading["speaker_id"] not in ("", cue.speaker_id)
                    or overlap and not reading.get("speaker_verified")
                    or reading["start_ms"] != span.start_ms or reading["end_ms"] != span.end_ms
                    or len(reading["text"]) != len(cue.text)):
                continue
            # The caption being questioned is not its own independent witness.
            if reading.get("source") != "primary":
                result.append((reading["model"], reading["text"]))
    return tuple(dict.fromkeys(result))


_HAN = re.compile(r"[\u3400-\u9fff]+")


@lru_cache(maxsize=2048)
def _sounds(token):
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        return tuple(token)
    return tuple(lazy_pinyin(chinese_script.to_simplified(token)))


def _sounds_like(source, target):
    return (len(source) == len(target) and bool(_HAN.fullmatch(source + target))
            and _sounds(source) == _sounds(target))


_KINDS = {word: group for group, words in (
    ("item", ("装备", "武器", "道具", "物品", "item", "weapon", "equipment")),
    ("character", ("人物", "角色", "角色名", "人名", "选手 ID", "怪物/Boss", "character", "person", "boss")),
    ("location", ("地名", "地点", "区域", "地图", "location", "region")),
    ("skill", ("技能", "skill")), ("quest", ("任务", "quest")),
) for word in words}


def _kind(label):
    return _KINDS.get(chinese_script.to_simplified(label)) if isinstance(label, str) else None


class _Claims:
    """Index the document's stable spelling rules separately from transient OCR."""
    def __init__(self, snapshot, history, script):
        self.script = script
        self.resolver = TermResolver(snapshot, script=script if script == "zh-Hant" else None)
        self.history = defaultdict(lambda: defaultdict(dict))
        self.concepts, self.owners = defaultdict(set), defaultdict(set)
        self.kinds = defaultdict(set)
        self.disabled = set()
        for library in snapshot.libraries:
            for entry in library.terms:
                if not entry.correction_enabled:
                    self.disabled.update(chinese_script.fold(w) for w in (entry.canonical, *entry.aliases))
                elif entry.confirmed and library.found:
                    name = self.render(entry.canonical)
                    self.owners[name].add(library.id)
                    if category := _kind(entry.category):
                        self.kinds[name].add(category)
                    if entry.concept_id:
                        self.concepts[name].add(entry.concept_id)
        for h in history:
            if not h.source or not h.project_id or not h.cue_id or not isinstance(h.target, str) or not h.target:
                continue
            name = self.render(h.target)
            if h.person and h.person not in self.concepts.get(name, ()):
                continue  # identity-scoped creator choices cannot become global aliases
            self.history[h.source][name][h.project_id, h.cue_id, h.span] = h
        self.matcher = LiteralAutomaton(self.history) if self.history else None

    def render(self, text):
        return chinese_script.to_traditional(text) if self.script == "zh-Hant" else text

    def _rank(self, cue, start, end, name, owners, frames, readings):
        source = cue.text[start:end]
        events = tuple(self.history.get(source, {}).get(name, {}).values())
        matches = tuple(f for f in frames if self.render(f.text) == name)
        models = tuple(sorted({model for model, text in readings if text[start:end] == name}))
        related = _sounds_like(source, name)
        reasons = []
        scores = []
        if related:
            reasons.append("phonetic")
        if matches:
            reasons.append("ocr")
            strongest = max(f.confidence if f.confidence is not None else .75 for f in matches)
            scores.append(.35 + .25 * strongest + (.18 if related else 0.))
        if owners:
            reasons.append("glossary")
            scores.append(.74)
        if events:
            reasons.append("history")
            scores.append(.60 + .05 * min(len(events), 4))
        if models:
            reasons.append("acoustic")
            scores.append(.68)
        # One vote per evidence family. Repeated OCR frames of a static HUD,
        # copies of a caption or two aliases in one library cannot inflate it.
        raw = min(.99, max(scores) + .12 * (len(scores) - 1)) if scores else 0.
        concepts = self.concepts.get(name) or ()
        kinds = set(self.kinds.get(name, ()))
        kinds.update(category for f in matches if (category := _kind(f.category)))
        if len(concepts) > 1 or len(kinds) > 1:
            reasons.append("conflict")
        kind = next(iter(kinds)) if len(kinds) == 1 else ""
        identity = ("concept", next(iter(concepts))) if len(concepts) == 1 else (
            "spelling", name, "" if owners else kind)
        return Candidate(name, json.dumps(identity, ensure_ascii=False), round(raw, 6), tuple(reasons),
                         matches, tuple(sorted(owners)), events, models, len(scores), kind)

    def for_cue(self, cue, frames, readings):
        text = cue.text
        terms = self.resolver.resolve(text)
        candidates = defaultdict(lambda: defaultdict(set))
        blocked = set()
        for hit in terms.hits:
            candidates[hit.start, hit.end][hit.canonical].update(hit.library_ids)
        for skip in terms.skipped:
            matching = [c for c in terms.conflicts if c.key.casefold() == skip.source.casefold()]
            if not matching:
                blocked.add((skip.start, skip.end))
            for conflict in matching:
                for target in conflict.targets:
                    candidates[skip.start, skip.end][target].update(self.owners[target])
        if self.matcher:
            for start, end in self.matcher.finditer(text):
                for name in self.history.get(text[start:end], ()):
                    candidates[start, end][name].update(self.owners.get(name, ()))
        # Scan original code points. This also resolves repeated occurrences of a
        # name within a line, which cannot be represented by a sentence diff.
        for name in dict.fromkeys(self.render(f.text) for f in frames):
            if not _HAN.fullmatch(name):
                continue
            for start in range(len(text) - len(name) + 1):
                end = start + len(name)
                source = text[start:end]
                if sum(a != b for a, b in zip(source, name)) == 1 and _sounds_like(source, name):
                    candidates[start, end][name].update(self.owners.get(name, ()))
        for (start, end), targets in sorted(candidates.items()):
            source = text[start:end]
            if (start, end) in blocked or chinese_script.fold(source) in self.disabled:
                continue
            ranks = [self._rank(cue, start, end, name, owners, frames, readings)
                     for name, owners in targets.items() if name != source and chinese_script.fold(name) not in self.disabled]
            if ranks:
                ranks.sort(key=lambda r: (-r.raw_score, r.target))
                # Keeping the current spelling is a real competing hypothesis.
                # Preserve its supporting frames, past confirmations, alternative
                # ASR and canonical library entries for inspection, without making
                # a no-op a proposed edit or a batch target.
                keep = self._rank(cue, start, end, source, self.owners.get(self.render(source), ()), frames, readings)
                if keep.families:
                    support = tuple(r for r in keep.reasons if r != "phonetic")
                    ranks.append(replace(keep, entity_id="", reasons=("as_written", *support)))
                yield start, end, tuple(ranks)


_NAMING = re.compile(
    r"(?:我(?:本人)?(?:就)?叫|我的?名字(?:是|叫)|"
    r"(?:账号|帐号|[昵暱]称|网名|用户名|本名|花名|游戏名|外号|(?<![a-z])id(?![a-z]))"
    r"(?:字|名)?(?:就|本来|还是)?(?:是|叫|写作|取作|改成|为)?|my (?:name|handle|username) is)"
    r"[\s:：‘“「『]*$", re.IGNORECASE)
_SPELLING = re.compile(r"字读|个字|偏旁|字旁|字形|声调|上声|去声|轻声|平声|写成|读作|念作|写作|谐音|同音|拼写")


def _explicit_spelling(text, start, end, best):
    """A person's chosen name or an explicit comparison is not a global entity alias."""
    prefix = chinese_script.to_simplified(text[max(0, start - 32):start])
    if _NAMING.search(prefix):
        return "chosen_name"
    outside = chinese_script.to_simplified(text[:start] + " " + text[end:])
    target = chinese_script.to_simplified(best.target)
    source = chinese_script.to_simplified(text[start:end])
    if target in outside:
        return "contrast"
    if _SPELLING.search(outside) and any(letter in outside for letter in set(source) - set(target)):
        return "spelling_hint"
    if len(source) <= 2 and best.kind == "skill" and not (best.acoustic_models or best.history):
        # A HUD action can also be an everyday verb. A name on screen and a
        # glossary alias do not tell whether the speaker is naming a move.
        return "short_action"
    return None


def _protected(cue, state, locked, manual, rows):
    from ..timeline.hand_typed import is_typed
    from ..timeline.studio_edit_sequence import source_cue_id_of

    keys = (cue.id, source_cue_id_of(cue.id))
    if (any(key in locked for key in keys) or is_typed(manual, cue.id) or getattr(cue, "locked", False)
            or cue.original_text and cue.original_text != cue.text or cue.transform.get("timing_locked")
            or any((state.get("review_confirmations") or {}).get(key) or
                   str((state.get("cue_statuses") or {}).get(key, "")).lower() == "done" for key in keys)):
        return True
    return any(str(row.get("final_text_owner") or "").casefold() in {"manual", "user", "human", "edited"}
               or bool((row.get("caption_arbitration") or {}).get("manual_edit")) for _, row in rows)


def _listen_offer(offers, item, text):
    """Keep a live listening suggestion without counting that UI projection as another witness."""
    from ..subtitle_rules.listen_candidates import reason_text

    if item.get("text") != text:
        return
    pair = tuple(item.get("span") or ())
    if len(pair) != 2 or not all(type(x) is int for x in pair) or not 0 <= pair[0] < pair[1] <= len(text):
        if not offers:
            offers[0, len(text)] = ()
        return
    a, b = pair
    suggestion, evidence = item.get("suggestion") or {}, item.get("evidence") or {}
    target = suggestion.get("text")
    expected = ((item.get("reason") or {}).get("params") or {}).get("word")
    if expected and expected != text[a:b]:
        return
    if (suggestion.get("action") != "replace" or not isinstance(target, str)
            or not target.strip() or target == text[a:b]):
        if not any(x <= a and b <= y for x, y in offers):
            offers[pair] = ()
        return
    sources = [s for s in evidence.get("sources") or () if isinstance(s, str)]
    for row in evidence.get("others") or ():
        if isinstance(row, dict) and row.get("model") and row.get("text"):
            sources.append(f"{row['model']} · {row['text']}")
    reason = reason_text(item)
    choices = list(offers.get(pair, ()))
    for index, claim in enumerate(choices):
        if claim.target == target:
            choices[index] = replace(claim, listen_reason=reason,
                                     listen_sources=tuple(dict.fromkeys((*claim.listen_sources, *sources))))
            break
    else:
        # A warning has neither a verified entity nor a calibrated score.
        # It cannot authorise a replacement or become a cross-line alias.
        choices.append(Candidate(target, "", 0., ("listen",), (), (), (), (), 0,
                                 listen_reason=reason, listen_sources=tuple(dict.fromkeys(sources))))
    offers[pair] = tuple(choices)


def build_graph(project, *, visual: VisualGlossary | None = None, glossary: GlossarySnapshot | None = None,
                memory=None, matches=None, windows=(), history=(), cue_ids=None, fallback_ids=(),
                visual_domain="timeline", window_domain="source", source_path="", calibration=None,
                listen_items=None, cancelled=lambda: False) -> EvidenceGraph:
    """Read W11 receipts and optional, explicitly bounded fresh local evidence.

    'source' inputs must belong to source_path (by default the original movie);
    timeline evidence is local to this revision. cue_ids requests specific cues
    with a fallback card. fallback_ids requests the same alongside all proposals.
    """
    from ..timeline.caption_locks import locked_ids
    from ..timeline.semantic_provenance import SourceIndex

    if {visual_domain, window_domain} - {"timeline", "source"}:
        raise ValueError("unknown evidence timebase")
    def polled(rows):
        for index, row in enumerate(rows):
            if index % 128 == 0 and cancelled():
                raise InterruptedError("evidence scan cancelled")
            yield row

    if cancelled():
        raise InterruptedError("evidence scan cancelled")
    state, meta = read_fields(project, "studio_state"), read_fields(project, "generation_metadata")
    info = meta.get("asr_nextgen") or {}
    series = (state.get("series_binding") or {}).get("series_id") or ""
    script = chinese_script.normalize_script((meta.get("language") or {}).get("script"))
    if glossary is None:
        glossary = _snapshot(project, meta, series)
    claims = _Claims(glossary, _history(project, meta, memory, series, history), script)
    voices = _voices(matches, info, series)
    main = project.media.path
    path = source_path or main
    pictures = _frames(project, info, visual, visual_domain, path)
    sounds = _auditions(windows, window_domain, path, main)
    wanted = None if cue_ids is None else set(cue_ids)
    fallback = set(fallback_ids) | (wanted or set())
    locked = locked_ids(project, ids=wanted) | set(state.get("locked_cue_ids") or ())
    manual = state.get("manual_caption_text") or {}
    index = SourceIndex(project)
    cues = read_cues(project)
    spans = {cue.id: index.span_for(cue) for cue in polled(cues)}
    lanes = state.get("speaker_audio_sources") or {}
    duets = _duets(polled(cues), spans, info, main, lanes)
    identity = meta.get("media_identity") or {}
    if listen_items is None:
        from ..subtitle_rules.listen_candidates import build
        listen_items = build(project).items
    suspects = defaultdict(list)
    for item in listen_items:
        if item.get("state") == "open" and item.get("cue_id"):
            suspects[item["cue_id"]].append(item)
    cards = []
    for cue in polled(cues if wanted is None else read_selected(project, wanted)):
        span = spans[cue.id]
        original = _original(span, cue.speaker_id, lanes, identity, main)
        rows = [(r, project.asr_evidence[r]) for r in cue.evidence_refs if isinstance(project.asr_evidence.get(r), dict)]
        overlap = duets(cue, span) if original else None
        mix, separated, gate = sounds(cue, span, rows) if original else (None, None, None)
        frames = pictures(cue, span)
        readings = _readings(cue, span, rows, main, overlap or separated)
        protected = _protected(cue, state, locked, manual, rows)
        voice = voices.get(cue.speaker_id)
        receipt = index.receipts.get(cue.id) or {}
        reason = str(receipt.get('needs_review') or '')
        if (state.get('cue_statuses') or {}).get(cue.id) == 'done':
            reason = ''
        boundary = ''
        if reason.startswith(('word_crosses_', '剪口切进', '剪口仅保留')):
            boundary = 'cut_word'
        elif reason.startswith(('ripple_boundary_', 'generated_edit_cut_', '剪口截断', '裁边截断')):
            boundary = 'cut_sentence'
        lost = bool(not original and (receipt.get('source_spans') or receipt.get('source_cue_id')))
        base = [boundary] if boundary else []
        if protected:
            base.append("protected")
        if not original:
            base.append("unmapped")
        if voice:
            base.append("voice" if voice.status in {"confirmed", "auto"} else "unknown")
        if overlap or separated:
            base.extend(("overlap", "separated" if gate and gate.accepted else "mix"))
        offers = {(a, b): values for a, b, values in claims.for_cue(cue, frames, readings)}
        for item in suspects.get(cue.id, ()):
            _listen_offer(offers, item, cue.text)
        if not offers and (cue.id in fallback or overlap or separated or boundary or lost):
            offers[0, len(cue.text)] = ()
        for (a, b), ranks in sorted(offers.items()):
            best = ranks[0] if ranks else None
            reasons = [*best.reasons] if best else ["manual_review"]
            if len(ranks) > 1 or any((x, y) != (a, b) and x < b and a < y and rivals
                                    for (x, y), rivals in offers.items()):
                reasons.append("conflict")
            if best and any(claims.render(f.text) == cue.text[a:b] for f in frames):
                reasons.append("conflict")
            if best and any("as_written" in choice.reasons for choice in ranks):
                reasons.append("as_written")
            if best and (context := _explicit_spelling(cue.text, a, b, best)):
                reasons.extend((context, "conflict"))
            conflict = "conflict" in reasons
            raw = best.raw_score if best else 0.
            score = calibration.predict(raw) if best and best.families and calibration else raw
            if conflict:
                score = min(.49, score)
            elif best and (best.families < 2 or not original or protected):
                score = min(.84, score)
            reliability = (calibration or DEVELOPMENT_RELIABILITY).predict(raw)
            high = bool(best and best.families >= 2 and min(score, raw, reliability) >= .85
                        and not conflict and not protected and not boundary and original)
            relevant = tuple(dict.fromkeys((*best.frames, *frames))) if best else frames
            cards.append(EvidenceCard(
                cue.id, cue.text, a, b, cue.text[a:b], best.target if best else "", best.entity_id if best else "",
                cue.speaker_id, cue.start_ms, cue.end_ms, score, raw, high, tuple(dict.fromkeys(reasons + base)),
                tuple(r.target for r in ranks[1:]), protected, original, separated, bool(gate and gate.accepted),
                relevant, best.libraries if best else (), len(best.history) if best else 0, voice,
                mix, overlap, gate, ranks, _focus(cue, a, b, rows, original, main)))
    return EvidenceGraph(tuple(cards))
