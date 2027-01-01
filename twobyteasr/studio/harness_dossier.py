"""Read-only, local Story Cut Plan index. Project time is integer [start, end) ms.

The edited project's clips and projected captions are authoritative. Optional
W11 measurements rank them. They can never provide a transcript, a source, a
cut plan or a prebuilt event. No inference, decoding or network is required.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import copy, deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from itertools import accumulate
import json
from math import ceil, isfinite
from pathlib import Path, PureWindowsPath
import re

from ..media.recording_identity import file_identity
from ..projects.document_read import read_cues, read_fields
from ..projects.save_ownership import access
from ..timeline.studio_edit_sequence import (
    MIN_SEGMENT_MS, projected_cues, sequence_of, source_cue_id_of, timeline_duration_ms,
)
from ..timeline.studio_media_pool import primary_video_track_id
from . import highlight_discourse as discourse
from .highlight_fusion import _weights
from .highlight_links import Episode, event_trace
from .highlight_quality import ROUTINE, clean
from .highlight_story import _clues, _topic_terms

L0_BYTES = 4096
L1_BYTES = 128 * 1024
_SECTIONS = ("assets", "locks", "speakers", "chapters")
_SCARE = re.compile(r"吓死|嚇死|吓我|嚇我|吓人|嚇人|惊吓|驚嚇|jump\s*scare", re.I)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def _span(clip):
    return dict(clip_id=clip.id, asset_id=clip.asset_id,
                start_ms=clip.timeline_in_ms, end_ms=clip.timeline_out_ms,
                source_in_ms=clip.source_in_ms, source_out_ms=clip.source_out_ms)


def _source(span, at):
    source_length = span["source_out_ms"] - span["source_in_ms"]
    length = span["end_ms"] - span["start_ms"]
    return span["source_in_ms"] + round((at - span["start_ms"]) * source_length / length)


def _media(project):
    """Reject ambiguous ownership instead of filling holes with a fictitious video."""
    stamps = {a.canonical_source: file_identity(a.canonical_source) for a in project.media_pool}
    sources = {a.asset_id: a for a in project.media_pool}
    if len(sources) != len(project.media_pool):
        raise ValueError("duplicate asset id")
    assets = [dict(asset_id=a.asset_id, name=a.display_name, duration_ms=a.duration_ms,
                   offline=bool(a.offline or not stamps[a.canonical_source])) for a in project.media_pool]
    main = primary_video_track_id(project)
    spans, locks = [], []
    for track in (*project.video_tracks, *project.audio_tracks):
        for clip in track.clips:
            row = _span(clip)
            if track.locked:
                locks.append(dict(row, track_id=track.id, kind=track.kind))
            if track.kind != "video" or track.id != main or not track.enabled or not clip.enabled:
                continue
            asset = sources.get(clip.asset_id)
            if not asset or asset.offline or not stamps[asset.canonical_source]:
                continue
            if (0 <= clip.source_in_ms < clip.source_out_ms <= asset.duration_ms
                    and 0 <= clip.timeline_in_ms < clip.timeline_out_ms):
                spans.append(row)
    spans.sort(key=lambda s: s["start_ms"])
    if (len({s["clip_id"] for s in spans}) != len(spans)
            or any(a["end_ms"] > b["start_ms"] for a, b in zip(spans, spans[1:]))):
        raise ValueError("ambiguous main track clips")
    return assets, spans, locks, stamps


def _project_view(project):
    # The legacy projection builds an EditSequenceRuntime on first access.
    # Give it a shallow shell so it doesn't install one on the live document
    # or borrow its mutable caption and metadata banks.
    with access(project):
        view = copy(project)
    view.studio_state = read_fields(view, "studio_state")
    view.generation_metadata = read_fields(view, "generation_metadata")
    view.cues = read_cues(view)
    return view


def _transcript(view, locks):
    translations = view.generation_metadata.get("translations") or {}
    locked = set(view.studio_state.get("locked_cue_ids") or ())
    tracks = set(view.studio_state.get("locked_speakers") or ())
    tracks.update(view.studio_state.get("subtitle_track_locks") or ())
    original_ids = {c.id for c in view.cues}
    rows = []
    for cue in projected_cues(view):
        if cue.end_ms <= cue.start_ms:
            continue
        owner = cue.id if cue.id in original_ids else source_cue_id_of(cue.id)
        row = dict(id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms, speaker_id=cue.speaker_id,
                   text=cue.text, original_text=cue.original_text, translation=translations.get(owner))
        if (owner in locked or cue.id in locked or cue.speaker_id in tracks
                or ("translation" in tracks and owner in translations)):
            locks.append(dict(kind="caption", track_id=cue.speaker_id, cue_id=cue.id,
                              start_ms=cue.start_ms, end_ms=cue.end_ms))
        rows.append(row)
    return sorted(rows, key=lambda r: (r["start_ms"], r["end_ms"], r["id"]))


def _snapshot(project):
    view = _project_view(project)
    assets, spans, locks, stamps = _media(view)
    rows = _transcript(view, locks)
    sequence = sequence_of(view)
    duration = timeline_duration_ms(view)
    # Bind to source identity, AV edits, caption edits and eligibility. Never
    # include window selection, playhead, save timestamp or the draft itself.
    state = view.studio_state
    keys = ("primary_video_track_id", "caption_bound_clip_ids", "locked_cue_ids", "subtitle_track_locks",
            "locked_speakers", "caption_ripple_disabled_speakers", "clip_transitions", "chapter_bar")
    # Background probing can populate codec caches and change "linked" to
    # "relinked" for the very same file between CLI inspection and Studio
    # review. Bind to actual file stamps, stable asset IDs and geometry instead.
    # Audible stream membership, mute and gain still belong to the track graph.
    sources = [(a.asset_id, a.canonical_source, a.display_name, a.duration_ms, a.offline)
               for a in view.media_pool]
    base = _digest([view.project_id, duration, stamps, rows, locks, spans, sources,
                    [[asdict(item) for item in collection] for collection in
                     (view.video_tracks, view.audio_tracks, view.av_track_groups, view.speakers,
                      sequence.markers, sequence.clip_candidates)],
                    {key: state.get(key) for key in keys}])
    return view, assets, spans, locks, stamps, rows, duration, base


def project_revision(project):
    """Fingerprint the live sources, eligibility and transcript without deriving events."""
    return _snapshot(project)[-1]


def _number(value, low, high):
    if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
        raise ValueError("invalid measurement")
    return value


def _stamp(value, duration):
    if type(value) is not int or not 0 <= value < duration:
        raise ValueError("measurement outside project clock")
    return value


def _label(text):
    if not isinstance(text, str) or len(text) > 4096:
        raise ValueError("invalid visual evidence")
    return text


def _image(path, directory, *, loading):
    # A sidecar may refer only to images under its own folder. No UNC,
    # absolute path, traversal, device or alternate data stream from disk.
    if not path:
        return ""
    raw = str(path)
    if loading and (directory is None or PureWindowsPath(raw).anchor or Path(raw).anchor
                    or ".." in PureWindowsPath(raw).parts or ":" in raw):
        raise ValueError("unsafe thumbnail reference")
    path = Path(raw)
    if directory is not None:
        root = Path(directory).resolve(strict=True)
        path = (root / path).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError("thumbnail outside evidence directory")
    else:
        path = path.resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
        raise ValueError("invalid thumbnail")
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("thumbnail exceeds 8 MiB")
    with path.open("rb") as stream:
        header = stream.read(12)
    if not (header.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))
            or (header[:4] == b"RIFF" and header[8:] == b"WEBP")):
        raise ValueError("invalid thumbnail data")
    if path.parent.name.startswith("director-frames-") and sha256(path.read_bytes()).hexdigest() != path.stem:
        raise ValueError("director thumbnail has changed")
    return str(path)


def _measurements(peaks, scenes, frames, ocr):
    # W11 EnergyPoint, VisualContext, VisualGlossary, visual_context.EvidenceFrame
    # and the older 250-ms normalized waveform pairs use one project clock here.
    energy, pictures, words = [], [], []
    for p in peaks:
        if hasattr(p, "at_ms"):
            energy.append([p.at_ms, p.score, p.dbfs, p.units_s, list(p.events)])
        else:
            at, level = p
            energy.append([at, level, None, None, []])
    if hasattr(scenes, "cuts_ms"):
        pictures.extend([f.at_ms, "", f.summary] for f in scenes.keyframes if not f.transition)
        scenes = scenes.cuts_ms
    for frame in frames.items() if isinstance(frames, Mapping) else frames:
        if hasattr(frame, "thumbnail"):
            pictures.append([frame.time_ms, str(frame.thumbnail), ""])
            words.extend([frame.time_ms, frame.last_ms + 1, line.text] for line in frame.lines)
        else:
            at, path = frame
            pictures.append([at, str(path), ""])
    for term in getattr(ocr, "terms", ocr):
        if hasattr(term, "text"):
            words.append([term.start_ms, term.end_ms, term.text])
        else:
            at, text = term
            words.append([at, at + 1, text])
    return dict(peaks=energy, scenes=list(scenes), frames=pictures, ocr=words)


def _checked(raw, duration, directory, loading):
    if (not isinstance(raw, dict) or set(raw) != {"peaks", "scenes", "frames", "ocr"}
            or any(not isinstance(rows, list) for rows in raw.values())):
        raise ValueError("invalid measurement fields")
    for name, count in (("peaks", 5), ("frames", 3), ("ocr", 3)):
        if any(not isinstance(row, list) or len(row) != count for row in raw[name]):
            raise ValueError("invalid measurement row")
    peaks, frames, words = [], {}, []
    for at, value, dbfs, units, events in raw["peaks"]:
        if (not isinstance(events, list) or len(events) > 4
                or any(e not in ("surge", "rapid", "scream", "laugh") for e in events)):
            raise ValueError("invalid acoustic event")
        if dbfs is not None:
            _number(dbfs, -200, 100)
            _number(units, 0, 100000)
        elif units is not None or events:
            raise ValueError("unknown acoustic units")
        peaks.append(dict(at_ms=_stamp(at, duration), score=_number(value, 0, 1),
                          dbfs=dbfs, units_s=units, events=list(events)))
        if len(peaks) > 1 and at <= peaks[-2]["at_ms"]:
            raise ValueError("acoustic points must be strictly increasing")
    scenes = sorted({_stamp(at, duration) for at in raw["scenes"]})
    for at, path, summary in raw["frames"]:
        if not isinstance(path, str):
            raise ValueError("invalid thumbnail path")
        row = frames.setdefault(_stamp(at, duration), dict(at_ms=at, path="", summary=""))
        if path:
            row["path"] = _image(path, directory, loading=loading)
        if summary:
            row["summary"] = _label(summary)
    for a, b, text in raw["ocr"]:
        if type(b) is not int or not _stamp(a, duration) < b <= duration:
            raise ValueError("OCR outside project clock")
        words.append(dict(start_ms=a, end_ms=b, text=_label(text)))
    return peaks, scenes, [frames[t] for t in sorted(frames)], sorted(words, key=lambda w: w["start_ms"])


def export_evidence(project, *, peaks=(), scenes=(), frames=(), ocr=(), evidence_dir=None):
    """Make a JSON sidecar payload. The caller owns persistence and the image cache."""
    *_, duration, base = _snapshot(project)
    raw = _measurements(peaks, scenes, frames, ocr)
    _checked(raw, duration, evidence_dir, False)
    for row in raw["frames"]:
        if row[1]:
            if evidence_dir is None:
                raise ValueError("thumbnail export needs evidence_dir")
            root = Path(evidence_dir).resolve(strict=True)
            row[1] = (root / row[1]).resolve(strict=True).relative_to(root).as_posix()
    return dict(version=1, source_revision=base, measurements=raw, digest=_digest([base, raw]))


class _Window:
    """Half-open lookup, including rows that began earlier and still overlap."""

    def __init__(self, rows, *, point=False):
        self.rows = rows
        self.starts = [row["at_ms" if point else "start_ms"] for row in rows]
        self.ends = None if point else list(accumulate((r["end_ms"] for r in rows), max))

    def within(self, start, end):
        left = bisect_left(self.starts, start) if self.ends is None else bisect_right(self.ends, start)
        chunk = self.rows[left:bisect_left(self.starts, end)]
        return chunk if self.ends is None else [r for r in chunk if r["end_ms"] > start]


def _units(sentences):
    # In a cross-talk chain A overlaps B overlaps C. A's end and C's start
    # are both illegal. Adjacent sentences with a shared edge stay separate.
    units = []
    for start, end in sentences:
        if units and start < units[-1][1]:
            units[-1] = units[-1][0], max(units[-1][1], end)
        else:
            units.append((start, end))
    return units


def _edges(units, spans, scenes, peaks):
    points = set(scenes)
    for start, end in units:
        points.update((start, end))
    for span in spans:
        points.update((span["start_ms"], span["end_ms"]))
    valleys = set()
    for i in range(1, len(peaks) - 1):
        prev, cur, after = peaks[i - 1:i + 2]
        at = cur["at_ms"]
        if at - prev["at_ms"] > 500 or after["at_ms"] - at > 500:
            continue
        key = "dbfs" if cur["dbfs"] is not None else "score"
        a, b, c = prev[key], cur[key], after[key]
        if a is not None and c is not None and b <= (-40 if key == "dbfs" else .03) and b <= min(a, c):
            valleys.add(at)
    starts = [s[0] for s in units]
    bounds = [s["start_ms"] for s in spans]
    safe = set()
    for t in points | valleys:
        i, j = bisect_left(starts, t), bisect_right(bounds, t)
        if j and t <= spans[j - 1]["end_ms"] and (not i or units[i - 1][1] <= t):
            safe.add(t)
    return tuple(sorted(safe)), tuple(sorted(valleys & safe))


def _highlights(view, spans, stamps):
    """Project accepted/local source evidence, never use an AI or OCR quote as speech."""
    candidates = defaultdict(list)
    for c in sequence_of(view).clip_candidates:
        if c.status == "ignored" or not c.clip_range or (c.origin == "ai" and c.status != "accepted"):
            continue
        path = c.source_path or view.media.path
        trace = event_trace(c)
        if trace and trace.get("stamp") != stamps.get(path):
            continue
        candidates[path].append((c, trace))
    assets = {a.asset_id: a for a in view.media_pool}
    found = []
    for s in spans:
        asset = assets[s["asset_id"]]
        for c, trace in candidates[asset.canonical_source]:
            if c.source_duration_ms and c.source_duration_ms != asset.duration_ms:
                continue
            a, b = c.clip_range
            if s["source_in_ms"] <= a < b <= s["source_out_ms"]:
                key = c.key_moment_ms if c.key_moment_ms is not None and a <= c.key_moment_ms < b else a
                at = s["start_ms"] + round((key - s["source_in_ms"]) * (s["end_ms"] - s["start_ms"])
                                          / (s["source_out_ms"] - s["source_in_ms"]))
                found.append(dict(at_ms=at, title=c.title, id=c.id, score=c.score,
                                  linked=bool(trace.get("setup_ref")), accepted=c.status == "accepted"))
    return _Window(sorted(found, key=lambda r: r["at_ms"]), point=True)


def _salience(row):
    text = row["text"][:300]
    return (int(bool(discourse.PIVOT.search(text))) * 4 + int(bool(discourse.RETURN.search(text))) * 3
            + int(bool(discourse.RESOLVED.search(text))) * 2 + int(bool(discourse.PROMISE.search(text))) * 2
            + int(bool(discourse.REACTION.search(text))) + int(bool(_SCARE.search(text))) * 3
            - int(bool(ROUTINE.search(text))) * 8)


def _windows(book, units, highlights):
    """Take one strong exchange per temporal stratum so a loud hour cannot bury the rest."""
    duration = book.duration_ms
    target = min(220, max(1, ceil(duration / 144000), min(120, len(units) or len(book.scene_cuts) + 1)))
    if not duration:
        return
    slots = defaultdict(list)
    starts = [span["start_ms"] for span in book.spans]
    for a, b in units:
        idx = bisect_right(starts, a) - 1
        if idx >= 0 and b <= book.spans[idx]["end_ms"]:
            slots[(a * target // duration, idx)].append((a, b))
    if len(units) >= 80 and len({slot for slot, _ in slots}) < 80:
        # Long sessions with a short conversational portion and long gaps.
        active = sorted((run, i) for (_, i), runs in slots.items() for run in runs)
        slots.clear()
        for n, (run, i) in enumerate(active):
            slots[(n * target // len(active), i)].append(run)
    best = {}
    for (slot, idx), runs in slots.items():
        def rank(pair):
            a, b = pair
            speech = max((_salience(c) for c in book._cues.within(a, b)), default=0)
            energy = max((p["score"] for p in book._energy.within(a, b)), default=0.)
            pick = max((12 if h["accepted"] else 6 for h in highlights.within(a, b)), default=0)
            visual = int(bool(book._ocr.within(a, b))) + int(bool(book._frames.within(a, b)))
            return speech + 6 * energy + pick + visual, -abs((a + b) * target - (slot * 2 + 1) * duration)

        center = max(range(len(runs)), key=lambda i: rank(runs[i]))
        left = right = center
        # Keep setup, punchline and immediate replies together without ever
        # crossing a source cut, a long pause, or another selected exchange.
        while left and runs[center][0] - runs[left - 1][0] <= 9000 and runs[left][0] - runs[left - 1][1] < 2500:
            left -= 1
        while (right + 1 < len(runs) and runs[right + 1][1] - runs[left][0] <= 20000
               and runs[right + 1][0] - runs[right][1] < 2500):
            right += 1
        a, b = runs[left][0], runs[right][1]
        quality = rank(runs[center])
        if b - a >= MIN_SEGMENT_MS and (slot not in best or quality > best[slot][0]):
            best[slot] = quality, idx, a, b
    # A silent shot can still be worth seeing. Only actual clip/shot
    # boundaries may originate this range, never evenly fabricated times.
    safe = set(book.cut_points)
    speech_slots = set(best)
    for idx, span in enumerate(book.spans):
        a, b = span["start_ms"], span["end_ms"]
        edges = (a, *book.scene_cuts[bisect_right(book.scene_cuts, a):bisect_left(book.scene_cuts, b)], b)
        for start, end in zip(edges, edges[1:]):
            slot = (start + end) * target // (2 * duration)
            if (slot in speech_slots or start not in safe or end not in safe or end - start < MIN_SEGMENT_MS
                    or book._cues.within(start, end)):
                continue
            peak = max((p["score"] for p in book._energy.within(start, end)), default=0.)
            quality = (peak, bool(book._ocr.within(start, end)), bool(book._frames.within(start, end)))
            if slot not in best or quality > best[slot][0]:
                best[slot] = quality, idx, start, end
    for _, idx, start, end in sorted(best.values(), key=lambda hit: hit[2]):
        yield book.spans[idx], start, end


def _describe(book, highlights, span, start, end):
    cues = book._cues.within(start, end)
    peaks = book._energy.within(start, end)
    words = book._ocr.within(start, end)
    frames = book._frames.within(start, end)
    links = highlights.within(start, end)
    chosen = max(links, key=lambda h: (h["accepted"], h["score"]), default=None)
    winner = max(peaks, key=lambda p: p["score"], default=None)
    focus = chosen["at_ms"] if chosen else winner["at_ms"] if winner else (start + end) // 2
    key = max(cues, key=lambda c: (_salience(c), -abs(c["start_ms"] + c["end_ms"] - 2 * focus)), default=None)
    quote = key["text"] if key else ""
    speakers = [c["speaker_id"] for c in cues if c["speaker_id"]]
    turns = sum(a != b for a, b in zip(speakers, speakers[1:]))
    lines = [c["text"][:300] for c in cues]
    tags = list(_clues(lines))
    if turns:
        tags.append("互动")
    if any(discourse.PROMISE.search(line) for line in lines):
        tags.append("伏笔")
    if any(discourse.RETURN.search(line) for line in lines):
        tags.append("呼应")
    if any(discourse.PIVOT.search(line) for line in lines):
        tags.append("转折")
    if any(_SCARE.search(line) for line in lines):
        tags.append("惊吓")
    if chosen:
        tags.append("高光")
        if chosen["linked"]:
            tags.append("前因")
    labels = [label for p in peaks for label in p["events"]]
    tags.extend(labels)
    if "laugh" in labels or any(re.search(r"哈哈|笑死|\bhaha", line, re.I) for line in lines):
        tags.append("笑声")
    if words:
        tags.append("OCR")
    if frames:
        tags.append("画面")
    roles = set(tags)
    signal = .28 * bool(cues) + .08 * bool(roles & {"目标", "前因", "伏笔"})
    signal += .12 * bool(roles & {"结果", "转折", "呼应"}) + .08 * bool(roles & {"反应", "惊吓"})
    if chosen:
        signal = max(signal, .7 * chosen["score"])
    event = Episode(0, 0, len(cues) - 1, "", signal, turns=turns)
    onset = next((p["at_ms"] for p in peaks if "surge" in p["events"]), None)
    weights, _, _ = _weights(event, {}, {}, onset, None, {})
    # Energy is a listening hint, not a claim of an emotion or cause.
    emotion = max(winner["score"] if winner else 0., .55 if roles & {"反应", "惊吓"} else 0.)
    score = min(1., sum(weights.values()) + .22 * emotion + .04 * bool(words) + .04 * bool(frames))
    terms = Counter(term for line in lines for term in sorted(_topic_terms(line)))
    topic = chosen["title"] if chosen else words[0]["text"] if words else ""
    if not topic and terms:
        topic = terms.most_common(1)[0][0]
    if "惊吓" in roles:
        topic = clean(next(s for s in lines if _SCARE.search(s)))[:24]
    source_in, source_out = _source(span, start), _source(span, end)
    token = _digest([span["asset_id"], span["clip_id"], start, end, source_in, source_out])[:16]
    cast = list(dict.fromkeys(speakers))
    result = dict(event_id="e" + token, clip_id=span["clip_id"], asset_id=span["asset_id"],
                  start_ms=start, end_ms=end, source_in_ms=source_in, source_out_ms=source_out,
                  quote=quote[:48], speakers=cast[:6], turns=turns,
                  score=round(score, 3), emotion=round(emotion, 3), tags=list(dict.fromkeys(tags)), topic=topic[:24])
    if len(cast) > 6:
        result["speaker_count"] = len(cast)
    if chosen:
        result["highlight_id"] = chosen["id"]
    if words:
        result["ocr"] = list(dict.fromkeys(w["text"][:20] for w in words))[:2]
    if quote[48:]:
        result["excerpt"] = True
    return result


def _fit_events(events, duration):
    """Spend fewer bytes on excerpts before dropping time coverage. L2 stays intact."""
    if sum(len(_json(e).encode()) + 1 for e in events) <= L1_BYTES:
        return events
    for event in events:
        if len(event["quote"]) > 24:
            event.update(quote=event["quote"][:24], excerpt=True)
        if event.get("ocr"):
            event["ocr"] = [event["ocr"][0][:12]]
        if len(event["speakers"]) > 3:
            event.setdefault("speaker_count", len(event["speakers"]))
            event["speakers"] = event["speakers"][:3]
    sizes = [len(_json(e).encode()) + 1 for e in events]
    if sum(sizes) <= L1_BYTES:
        return events
    # Preserve the opening, midpoint and ending. Take one strong event from
    # each populated time band before considering its next-best exchange.
    bands = defaultdict(list)
    for i, event in enumerate(events):
        bands[event["start_ms"] * 16 // duration].append(i)
    center = min(range(len(events)), key=lambda i: abs(events[i]["start_ms"] + events[i]["end_ms"] - duration))
    anchors = {0, center, len(events) - 1}
    ranks = []
    for group in bands.values():
        group.sort(key=lambda i: (i not in anchors, -events[i]["score"], i))
        ranks.extend((-1 if i in anchors else rank, -events[i]["score"], i) for rank, i in enumerate(group))
    remaining, selected = L1_BYTES, []
    for _, _, i in sorted(ranks):
        if sizes[i] <= remaining:
            remaining -= sizes[i]
            selected.append(i)
    return [events[i] for i in sorted(selected)]


def _chapters(view, duration, events):
    authored = (view.studio_state.get("chapter_bar") or {}).get("chapters") or ()
    rows = [dict(start_ms=c["start_ms"], end_ms=c["end_ms"], title=c.get("title", ""))
            for c in authored if isinstance(c, Mapping) and type(c.get("start_ms")) is int
            and type(c.get("end_ms")) is int and 0 <= c["start_ms"] < c["end_ms"] <= duration]
    if rows:
        return sorted(rows, key=lambda r: r["start_ms"])
    markers = {m.time_ms: m.label for m in sequence_of(view).markers if 0 <= m.time_ms < duration}
    if not markers:
        for event in events:
            if not markers or event["start_ms"] - next(reversed(markers)) >= 1800000:
                markers[event["start_ms"]] = (event["quote"] or event["topic"])[:20]
    times = sorted(markers)
    return [dict(start_ms=a, end_ms=b, title=markers[a]) for a, b in zip(times, times[1:] + [duration])]


def _overview(book, peaks):
    bins = [0] * 16
    for p in peaks:
        if p["score"] >= .7:
            bins[p["at_ms"] * len(bins) // book.duration_ms] += 1
    result = dict(revision=book.revision, duration_ms=book.duration_ms, event_count=len(book.events),
                  totals={k: len(v) for k, v in book._sections.items()}, peak_bins=bins,
                  modalities=dict(cues=len(book.sentences), peaks=len(peaks), scene_cuts=len(book.scene_cuts),
                                  frames=len(book._frames.rows), ocr=len(book._ocr.rows)),
                  **{k: rows[:24] for k, rows in book._sections.items()})
    # Bound even json.dumps' default escaping. Full lists remain pageable.
    while len(json.dumps(result).encode()) > L0_BYTES:
        key = max(_SECTIONS, key=lambda k: len(json.dumps(result[k])))
        result[key].pop()
    return result


class HarnessDossier:
    """Detached index. inspect() returns owned JSON data, never live project objects."""

    def __init__(self, snapshot, measurements, locks):
        view, assets, spans, protected, stamps, rows, self.duration_ms, base = snapshot
        self.source_revision = base
        peaks, scenes, frames, words = measurements
        self._cues, self._ocr = _Window(rows), _Window(words)
        self._energy, self._frames = _Window(peaks, point=True), _Window(frames, point=True)
        self.sentences = tuple((r["start_ms"], r["end_ms"]) for r in rows)
        self.spans = tuple(spans)
        self.scene_cuts = tuple(scenes)
        fields = ("event_id", "clip_id", "asset_id", "start_ms", "end_ms", "source_in_ms", "source_out_ms",
                  "timeline_in_ms", "timeline_out_ms")
        self.locks = tuple(protected + [dict({k: lock[k] for k in fields if k in lock}, kind="draft")
                                       for lock in locks])
        units = _units(self.sentences)
        self.cut_points, self.valleys = _edges(units, spans, scenes, peaks)
        highlights = _highlights(view, spans, stamps)
        events = [_describe(self, highlights, span, a, b)
                  for span, a, b in _windows(self, units, highlights) if _source(span, b) > _source(span, a)]
        events = _fit_events(events, self.duration_ms)
        self.events = events
        self.by_id = {e["event_id"]: e for e in events}
        self.revision = _digest([base, measurements, self.locks, events, self.cut_points])
        counts = Counter(c["speaker_id"] for c in rows)
        names = {s.id: s.name for s in view.speakers}
        speakers = [dict(speaker_id=k, name=names.get(k, ""), cues=n) for k, n in counts.most_common()]
        self._sections = dict(assets=assets, locks=list(self.locks), speakers=speakers,
                              chapters=_chapters(view, self.duration_ms, events))
        self.overview = _overview(self, peaks)

    def with_draft_locks(self, locked):
        """Overlay the latest creator selections for L0, without invalidating the source index.

        The store separately binds each redraft to its own lock revision. Changing
        one checkbox cannot invalidate every sibling's source plan.
        """
        if not locked:
            return self
        view = copy(self)
        fields = ("draft_id", "event_id", "clip_id", "asset_id", "start_ms", "end_ms",
                  "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms")
        extra = [dict({k: row[k] for k in fields}, kind="draft") for row in locked]
        view.locks = (*self.locks, *extra)
        view._sections = dict(self._sections, locks=list(view.locks))
        view.overview = _overview(view, self._energy.rows)
        return view

    def _matches(self, event, query, speaker, tag):
        if tag and tag.casefold() not in (s.casefold() for s in event["tags"]):
            return False
        if not speaker and not query:
            return True
        start, end = event["start_ms"], event["end_ms"]
        rows = self._cues.within(start, end)
        if speaker and not any(r["speaker_id"] == speaker for r in rows):
            return False
        if not query:
            return True
        text = [event["topic"], *event["tags"], *(c["text"] for c in rows),
                *(c["translation"] or "" for c in rows), *(w["text"] for w in self._ocr.within(start, end)),
                *(f["summary"] for f in self._frames.within(start, end))]
        return any(query.casefold() in s.casefold() for s in text)

    def inspect(self, level="L0", *, event_id=None, start_ms=None, end_ms=None, query="", speaker_id="",
                tag="", offset=0, limit=250, section="", format="json"):
        """L0 summary or paged inventory, L1 semantic search, L2 exact quotations and measurements."""
        if (type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 250
                or any(not isinstance(s, str) for s in (query, speaker_id, tag, section))
                or format not in ("json", "jsonl") or (format == "jsonl" and level != "L1")):
            raise ValueError("invalid dossier query")
        if section and (level != "L0" or section not in _SECTIONS):
            raise ValueError("invalid L0 section")
        if (query or speaker_id or tag) and level != "L1":
            raise ValueError("semantic filters require L1")
        if event_id is not None and (not isinstance(event_id, str) or event_id not in self.by_id):
            raise ValueError("unknown event_id")
        if start_ms is not None or end_ms is not None:
            if (type(start_ms) is not int or type(end_ms) is not int
                    or not 0 <= start_ms < end_ms <= self.duration_ms):
                raise ValueError("invalid dossier window")
        if level == "L0":
            if start_ms is not None or event_id is not None:
                raise ValueError("L0 has no time filter")
            if not section:
                return deepcopy(self.overview)
            rows = self._sections[section]
            page = dict(revision=self.revision, total=len(rows), offset=offset, **{section: []})
            # Reserve the first page's framing bytes for the cursor. Never
            # shorten an identity to make the last item appear to fit.
            size = len(json.dumps(page)) + 48
            for row in rows[offset:offset + limit]:
                size += len(json.dumps(row)) + 2
                if size > L0_BYTES:
                    if not page[section]:
                        raise ValueError("single inventory item exceeds 4 KiB")
                    break
                page[section].append(deepcopy(row))
            page["next_offset"] = offset + len(page[section]) if offset + len(page[section]) < len(rows) else None
            return page
        if level == "L1":
            matches = [e for e in self.events if (event_id is None or e["event_id"] == event_id)
                       and (start_ms is None or (start_ms < e["end_ms"] and end_ms > e["start_ms"]))
                       and self._matches(e, query, speaker_id, tag)]
            page = matches[offset:offset + limit]
            result = dict(revision=self.revision, total=len(matches), offset=offset)
            if format == "jsonl":
                return dict(result, jsonl="".join(_json(row) + "\n" for row in page))
            return dict(result, events=deepcopy(page))
        if level != "L2" or (event_id is None) == (start_ms is None):
            raise ValueError("L2 needs event_id or start_ms and end_ms")
        if event_id is not None:
            event = self.by_id[event_id]
            start_ms, end_ms = max(0, event["start_ms"] - 2000), min(self.duration_ms, event["end_ms"] + 2000)
        result = dict(revision=self.revision, start_ms=start_ms, end_ms=end_ms, offset=offset, totals={})
        for name, window in (("cues", self._cues), ("peaks", self._energy), ("frames", self._frames),
                             ("ocr", self._ocr)):
            items = window.within(start_ms, end_ms)
            result["totals"][name] = len(items)
            result[name] = deepcopy(items[offset:offset + limit])
        # Include a legal *out* edge at end_ms, although observations are half-open.
        for name in ("scene_cuts", "valleys", "cut_points"):
            points = getattr(self, name)
            a, b = bisect_left(points, start_ms), bisect_right(points, end_ms)
            result["totals"][name] = b - a
            result[name] = list(points[a + offset:min(b, a + offset + limit)])
        # The context window may include neighbours. Only the core's own
        # previews should be offered as representative images for this event.
        a, b = (event["start_ms"], event["end_ms"]) if event_id is not None else (start_ms, end_ms)
        result["thumbnails"] = [f["path"] for f in result["frames"] if f["path"] and a <= f["at_ms"] < b]
        return result


def build_dossier(project, *, peaks=(), scenes=(), frames=(), ocr=(), locks=(),
                  evidence=None, evidence_dir=None):
    """Build against a validated SubtitleProject. Input measurements use the current edit clock."""
    snapshot = _snapshot(project)
    duration, base = snapshot[-2:]
    if evidence is not None:
        if (not isinstance(evidence, dict) or set(evidence) != {"version", "source_revision", "measurements", "digest"}
                or type(evidence["version"]) is not int or evidence["version"] != 1
                or evidence["source_revision"] != base
                or evidence["digest"] != _digest([base, evidence["measurements"]])):
            raise ValueError("stale or damaged director evidence")
        if peaks or scenes or frames or ocr:
            raise ValueError("use direct measurements or a sidecar, not both")
        raw = evidence["measurements"]
    else:
        raw = _measurements(peaks, scenes, frames, ocr)
    measurements = _checked(raw, duration, evidence_dir, evidence is not None)
    return HarnessDossier(snapshot, measurements, locks)


def _representatives(book, context, view, token, report):
    """One actual visible frame per eligible event. Never substitute a nearby clip."""
    from io import BytesIO

    from ..recognition.visual_context import picture_spans
    from .director_agent import _frame_score, safe_frame
    from .director_frames import frame_image

    primary = primary_video_track_id(view)
    visible = picture_spans(view)
    starts = [s.start for s in visible]
    cuts = book.scene_cuts
    keys = sorted(context.keyframes, key=lambda f: f.at_ms)
    times = [f.at_ms for f in keys]
    pictures = {}
    for event in book.events:
        token.raise_if_cancelled()
        a, b = event["start_ms"], event["end_ms"]
        report("thumbnails", a, book.duration_ms)
        frames = keys[bisect_left(times, a):bisect_left(times, b)]
        source_id = f"{primary}/{event['clip_id']}"
        candidates = (f for f in frames if f.clip_id == source_id and safe_frame(f, cuts, {}))
        for f in sorted(candidates, key=lambda f: -_frame_score(f, (a + b) // 2))[:3]:
            pos = bisect_right(starts, f.at_ms) - 1
            if pos < 0:
                continue
            span = visible[pos]
            if (f.at_ms >= span.end or span.clip_id != source_id
                    or not span.source_in <= f.source_ms < span.source_out
                    or min(span.end - 1, span.timeline_time(f.source_ms)) != f.at_ms):
                continue
            image = frame_image(span.path, f.source_ms, token)
            if image is not None:
                buffer = BytesIO()
                image.save(buffer, format="JPEG", quality=82)
                pictures[f.at_ms] = buffer.getvalue()
                break
    return pictures


def _publish_pictures(directory, pictures):
    from tempfile import TemporaryDirectory

    if not pictures:
        return {}
    names = {at: sha256(body).hexdigest() + ".jpg" for at, body in pictures.items()}
    folder = directory / ("director-frames-" + _digest(sorted(names.items()))[:24])
    if folder.exists():
        if folder.resolve() != folder or not folder.is_dir():
            raise ValueError("invalid director frame folder")
        for at, name in names.items():
            path = folder / name
            if (path.resolve() != path or path.stat().st_size != len(pictures[at])
                    or path.read_bytes() != pictures[at]):
                raise ValueError("unexpected existing thumbnail")
    else:
        # No partly published batch if interrupted. No edits to an old cache.
        with TemporaryDirectory(dir=directory, prefix="director-stage-") as stage:
            work = Path(stage) / folder.name
            work.mkdir()
            for at, name in names.items():
                (work / name).write_bytes(pictures[at])
            work.rename(folder)
    return {at: folder / name for at, name in names.items()}


def collect_w11_evidence(project, *, evidence_dir, ocr=False, timeout_s=300, token=None, progress=None):
    """Explicitly decode a detached Studio project with local W11 (TWOBYTEASR_ASR_NEXTGEN=1).

    Example for an existing project path p, on a worker with the feature enabled::

        payload = collect_w11_evidence(project, evidence_dir=p.parent, ocr=True)
        index = build_dossier(project, evidence=payload, evidence_dir=p.parent)

    The caller can atomically save payload to p.with_suffix('.director-evidence.json').
    Only thumbnails are published here. The default build_dossier never calls this.
    The deadline is cooperative, checked at W11 audio/video cancellation points.
    """
    from time import monotonic

    from ..recognition.nextgen_delivery import enabled
    from ..recognition.recognition_input import TimelineInputError
    from ..recognition.service import CancellationToken, CancelledError
    from ..recognition.visual_glossary_bridge import analyze_project
    from .director_scan import _energy

    if not enabled():
        raise PermissionError("set TWOBYTEASR_ASR_NEXTGEN=1 for an explicit local W11 scan")
    directory = Path(evidence_dir).resolve(strict=True)
    if not directory.is_dir() or type(ocr) is not bool or _number(timeout_s, 0, 86400) == 0:
        raise ValueError("invalid W11 scan options")
    deadline = monotonic() + timeout_s

    class Budget(CancellationToken):
        @property
        def is_cancelled(self):
            return super().is_cancelled or (token is not None and token.is_cancelled) or monotonic() >= deadline

    budget = Budget()
    report = progress or (lambda *_: None)
    try:
        budget.raise_if_cancelled()
        snapshot = _snapshot(project)
        view, _, spans, _, _, _, duration, base = snapshot
        if not spans:
            raise ValueError("no available source clips")
        report("sound", 0, duration)
        budget.raise_if_cancelled()
        cues = sorted(projected_cues(view), key=lambda c: c.start_ms)
        try:
            curve = _energy(view, cues, budget)
        except TimelineInputError:
            # A silent source may still have useful shot, OCR and caption evidence.
            curve = ()
        budget.raise_if_cancelled()
        report("picture", 0, duration)
        context, glossary = analyze_project(view, ocr=ocr, cancelled=lambda: budget.is_cancelled,
                                            on_keyframe=lambda f, _: report("picture", f.at_ms, duration))
        budget.raise_if_cancelled()
        if context.failed_clips or not context.frame_count:
            raise ValueError("incomplete W11 picture scan")
        if ocr and glossary.status != "ok":
            raise ValueError("local OCR unavailable")
        # A padded audio packet may extend milliseconds past the actual picture.
        curve = [p for p in curve if p.at_ms < duration]
        # W11 scans the visible composite, while the event edits only the
        # primary lane. An overlay's image or OCR cannot describe its source.
        primary = primary_video_track_id(view)
        owners = {f"{primary}/{s['clip_id']}" for s in spans}
        context = replace(context, keyframes=tuple(f for f in context.keyframes if f.clip_id in owners))
        terms = [t for t in glossary.terms if t.clip_id in owners]
        raw = _measurements(curve, context, (), terms)
        book = HarnessDossier(snapshot, _checked(raw, duration, None, False), ())
        pictures = _representatives(book, context, view, budget, report)
        budget.raise_if_cancelled()
        if project_revision(project) != base:
            raise ValueError("project or media changed during analysis")
        budget.raise_if_cancelled()
        images = _publish_pictures(directory, pictures)
        raw["frames"].extend([at, path.relative_to(directory).as_posix(), ""] for at, path in images.items())
        return dict(version=1, source_revision=base, measurements=raw, digest=_digest([base, raw]))
    except (CancelledError, InterruptedError) as exc:
        if monotonic() >= deadline:
            raise TimeoutError("W11 analysis timed out") from exc
        raise
