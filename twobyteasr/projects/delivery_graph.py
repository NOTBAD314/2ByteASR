"""Target-specific impact propagation and export-only W6 jobs.

The graph is a local sidecar. Millisecond intervals are half-open. Target
selections use the master's edited timeline and can repeat or reorder shots.
Impacts and patch receipts use the resulting *output* clock. A source change
can require a translation review without changing any deliverable pixels.

No recognition or translation provider runs here, including on queue resume.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Mapping
from uuid import uuid4

from ..automation.queue_store import QueueStore, content_hash, read_json, save_json
from ..timeline.studio_edit_sequence import (
    TemporalIntervalIndex, projected_cues, sequence_of, source_cue_id_of, timeline_duration_ms,
)
from .document_read import read_fields, read_records_only
from .studio_project import SubtitleProject


def _stamp(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _text_key(value):
    return hashlib.sha256(value.encode()).hexdigest() if value else ""


def _locale(value):
    from ..subtitle_rules.subtitle_translation import normalize_target
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing translation locale")
    return normalize_target(value)


@dataclass(frozen=True)
class DeliveryTarget:
    """An empty selection means the whole timeline. Margins are fractions L,T,R,B."""

    key: str
    language: str = "source"
    width: int = 1920
    height: int = 1080
    ranges_ms: tuple[tuple[int, int], ...] = ()
    bilingual: bool = False
    framing: str = "fit"
    style_preset: str = ""
    safe_area: tuple[float, ...] = (.04, .05, .04, .07)
    line_limit: int = 28
    chars_per_second: float = 18

    def __post_init__(self):
        if not re.fullmatch(r"[\w-]{1,64}", self.key) or Path(self.key).is_reserved():
            raise ValueError("Invalid delivery target key")
        if self.language not in ("source", "clean"):
            object.__setattr__(self, "language", _locale(self.language))
        elif self.bilingual:
            raise ValueError("A bilingual target needs a translation locale")
        if type(self.bilingual) is not bool or not isinstance(self.style_preset, str):
            raise ValueError("Invalid target layer or style")
        if any(type(n) is not int or not 16 <= n <= 8192 or n % 2 for n in (self.width, self.height)):
            raise ValueError("Target dimensions must be even integers in [16, 8192]")
        if self.framing not in {"fit", "follow", "inherit"}:
            raise ValueError("Invalid framing policy")
        object.__setattr__(self, "ranges_ms", tuple(tuple(pair) for pair in self.ranges_ms))
        for a, b in self.ranges_ms:
            if type(a) is not int or type(b) is not int or not 0 <= a < b:
                raise ValueError("Invalid delivery interval")
        object.__setattr__(self, "safe_area", tuple(self.safe_area))
        if len(self.safe_area) != 4 or any(type(n) not in (int, float) or not 0 <= n < .5 for n in self.safe_area):
            raise ValueError("Invalid safe area")
        if (type(self.line_limit) is not int or self.line_limit < 1
                or type(self.chars_per_second) not in (int, float)
                or not math.isfinite(self.chars_per_second) or self.chars_per_second <= 0):
            raise ValueError("Invalid reading limits")

    def parts(self, duration):
        """(master start, master end, output start), in playback order."""
        cursor = 0
        for a, b in self.ranges_ms or ((0, duration),):
            b = min(b, duration)
            if b > a:
                yield a, b, cursor
                cursor += b - a


@dataclass(frozen=True)
class DeliveryImpact:
    key: str
    ranges_ms: tuple[tuple[int, int], ...]
    reflow_cues: tuple[str, ...]
    protected: tuple[str, ...]
    review: tuple[str, ...]
    slow_reading: tuple[str, ...]
    duration_ms: int
    previous_duration_ms: int
    cleared: tuple[str, ...] = ()
    media_changed: bool = False

    @property
    def affected(self):
        return bool(self.ranges_ms or self.review or self.duration_ms != self.previous_duration_ms)


@dataclass(frozen=True)
class _Text:
    token: str
    length: int
    manual: bool
    cleared: bool


@dataclass(frozen=True)
class _Caption:
    owner: str
    start: int
    end: int
    source: str
    length: int
    original_visible: bool
    locales_hidden: tuple[str, ...]
    translations: dict[str, _Text]
    appearance: str
    style: str
    original_style: str
    translation_style: str

    def same_except_style(self, other):
        return (other is not None and self.style != other.style and self.owner == other.owner
                and self.start == other.start and self.end == other.end and self.source == other.source
                and self.original_visible == other.original_visible and self.locales_hidden == other.locales_hidden
                and self.appearance == other.appearance and self.original_style == other.original_style
                and self.translation_style == other.translation_style and self.translations == other.translations)

    def visible(self, target):
        if target.language == "clean":
            return None
        original = self.original_visible and (target.language == "source" or target.bilingual)
        layer = self.translations.get(target.language) if target.language not in self.locales_hidden else None
        token = layer.token if layer else ""
        if not (original and self.source or token):
            return None
        return (self.start, self.end, self.source if original else "", token,
                self.appearance, self.style if not target.style_preset else "",
                self.original_style if original else "", self.translation_style if token else "")


@dataclass
class _Snapshot:
    project_id: str
    duration: int
    cues: dict[str, _Caption]
    styles: dict[str, str]
    media: list[tuple[int, int, str]]
    settings: str

    def __post_init__(self):
        ordered = sorted(self.cues.values(), key=lambda row: row.start)
        overlaps = any(a.end > b.start for a, b in zip(ordered, ordered[1:]))
        self.index = TemporalIntervalIndex((c.start, c.end, c) for c in ordered) if overlaps else None

    @classmethod
    def from_dict(cls, data):
        cues = {}
        for key, row in data["cues"].items():
            translations = {lang: _Text(**item) for lang, item in row["translations"].items()}
            cues[key] = _Caption(**dict(row, translations=translations, locales_hidden=tuple(row["locales_hidden"])))
        return cls(**dict(data, cues=cues, media=[tuple(item) for item in data["media"]]))


@dataclass(frozen=True)
class MasterDiff:
    before: _Snapshot
    after: _Snapshot
    changed_ids: frozenset[str]
    media_ranges_ms: tuple[tuple[int, int], ...]
    targets: tuple[DeliveryTarget, ...]
    layers: dict[str, dict[str, str]]
    only_styles: bool


def _union(ranges):
    result = []
    for a, b in sorted(ranges):
        if a >= b:
            continue
        if result and result[-1][1] >= a:
            result[-1] = result[-1][0], max(result[-1][1], b)
        else:
            result.append((a, b))
    return tuple(result)


def _map(parts, start, end):
    for a, b, offset in parts:
        if a < end and b > start:
            yield offset + max(a, start) - a, offset + min(b, end) - a


def _gain_program(points, a, b):
    """Piecewise dB descriptors, including the held value beyond the last point."""
    from ..timeline.audio_keyframes import GainCurve
    curve = GainCurve.from_rows(points)
    if not curve.points:
        return
    first = curve.points[0]
    if first.db and a < first.time_ms:
        yield a, min(b, first.time_ms), float(first.db)
    for index, left in enumerate(curve.points):
        right = curve.points[index + 1] if index + 1 < len(curve.points) else None
        start = max(a, left.time_ms)
        end = min(b, right.time_ms) if right else b
        if start >= end:
            continue
        if not right or left.interpolation == "hold" or left.db == right.db:
            if left.db:
                yield start, end, float(left.db)
        else:
            yield start, end, (left.interpolation, left.time_ms, float(left.db), right.time_ms, float(right.db))


def _sound_spans(project, state, assets):
    """Follow the renderer's audible routing, including solo, stem swaps and gaps."""
    from copy import copy
    from ..exports.audio_export import capture_audio_mix
    view = copy(project)
    vars(view)["studio_state"] = state
    # An offline handoff must keep its intended sound program for relinking.
    # This is a pure graph read, never an instruction to decode offline media.
    view.media_pool = [replace(a, offline=False) if a.offline else a for a in project.media_pool]
    for layer in capture_audio_mix(view):
        a, b = layer["timeline_in_ms"], layer["timeline_out_ms"]
        rate = layer["playback_rate"]
        key = _stamp(("audio", assets[layer["asset_id"]], layer["stream_index"], layer["stream_start_ms"],
                      layer["source_in_ms"] - a * rate, rate, layer["gain_db"], layer["project_gain_db"],
                      layer.get("playbackPitchV1")))
        yield a, b, key
        for envelope in layer["audio_envelopes"]:
            if envelope["role"] == "track_gain":
                for start, end, gain in _gain_program(envelope["points"], a, b):
                    yield start, end, _stamp((key, gain))
            else:
                start, end = max(a, envelope["start_ms"]), min(b, envelope["end_ms"])
                if start < end:
                    yield start, end, _stamp((key, envelope))


def _media_spans(project, state, duration):
    """Equal affine source time and render parameters survive a plain split."""
    from ..system.cache_identity import file_revision
    assets = {}
    for asset in project.media_pool:
        try:
            revision = file_revision(asset.canonical_source, allow_scan=False)
        except OSError:
            revision = None
        assets[asset.asset_id] = _stamp((asset.canonical_source, asset.fingerprint, revision,
                                        asset.video_metadata, asset.audio_metadata))
    yield from _sound_spans(project, state, assets)
    rendered = {}
    for order, track in enumerate(project.video_tracks):
        if not track.enabled:
            continue
        for clip in track.clips:
            a, b, rate = clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate
            if not clip.enabled or a >= b:
                continue
            # Keyframes and transitions may be relative to either edge.
            timed = clip.effects.keys() - {"blendMode", "chromaKey"}
            edges = (a, b, clip.source_in_ms, clip.source_out_ms) if timed else ()
            token = _stamp(("video", order, track.z_index, assets[clip.asset_id], rate,
                            clip.source_in_ms - rate * a, asdict(clip.transform), clip.effects, edges))
            rendered[(track.id, clip.id)] = token
            yield a, b, token
    for transition in state.get("clip_transitions", ()):
        if transition.get("media") != "video":
            continue
        sides = [rendered.get((transition.get("track_id"), transition.get(key)))
                 for key in ("left_clip_id", "right_clip_id")]
        if any(sides):
            # Both handles depend on both adjacent clips, including the part
            # outside either clip's nominal timeline interval.
            yield (transition.get("start_ms", 0), transition.get("end_ms", duration),
                   _stamp(("transition", transition, sides)))
    for segment in sequence_of(project).segments:
        if segment.duration_ms:
            rate = segment.source_duration_ms / segment.duration_ms
            yield segment.timeline_in_ms, segment.timeline_out_ms, _stamp((
                "cut", segment.source_path, rate, segment.source_in_ms - rate * segment.timeline_in_ms))


def _media_changes(before, after):
    limit = max(before.duration, after.duration)
    if before.settings != after.settings:
        return ((0, limit),)
    edges = defaultdict(list)
    for spans, sign in ((before.media, -1), (after.media, 1)):
        for a, b, token in spans:
            edges[a].append((token, sign))
            edges[b].append((token, -sign))
    changes = [(min(before.duration, after.duration), limit)]
    active, previous = Counter(), 0
    for edge in sorted(edges):
        if active:
            changes.append((previous, edge))
        for key, delta in edges[edge]:
            active[key] += delta
            if not active[key]:
                del active[key]
        previous = edge
    return _union(changes)


def _additional_layers(layers):
    result = {}
    for alias, rows in (layers or {}).items():
        key = _locale(alias)
        if (key in result or not isinstance(rows, Mapping)
                or any(not isinstance(k, str) or not k or not isinstance(t, str) for k, t in rows.items())):
            raise ValueError("Expected unique locale and manual text by cue ID")
        result[key] = dict(rows)
    return result


class _Languages:
    """Read the active Studio language and extra manual sidecar languages."""

    def __init__(self, project, layers):
        from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET, record_target
        meta = read_fields(project, "generation_metadata")
        bank = meta.get("translation_records") or {}
        self.records = bank.get("records") or {}
        self.legacy = meta.get("translations") or {}
        self.default = bank.get("target") or DEFAULT_TARGET
        self.locale = record_target
        self.layers = layers
        self.owners = {c.id for c in read_records_only(project)}

    def owner(self, cue):
        return cue.id if cue.id in self.owners else source_cue_id_of(cue.id)

    def values(self, cue):
        key, owner = cue.id, self.owner(cue)
        result = {}
        for locale, bank in self.layers.items():
            text = bank.get(key, bank.get(owner))
            if text is not None:
                result[locale] = (text, True, not text.strip())
        record = self.records.get(key, self.records.get(owner)) or {}
        group = cue.appearance_override.get("translation_group") or {}
        target = self.locale(record.get("target"), self.default)
        manual = record.get("origin") == "manual" or record.get("confirmed") or not record
        legacy = self.legacy.get(key, self.legacy.get(owner, ""))
        # A legacy direct edit can be newer than its translation record.
        manual_edit = legacy and legacy != record.get("text") and not record.get("cleared")
        if manual_edit:
            manual = True
        if target and (record or legacy) and (manual or record.get("cleared") or target not in result):
            cleared = bool(record.get("cleared"))
            text = "" if cleared else str(legacy if manual_edit else record.get("text", legacy) or "")
            result[target] = (text, bool(manual or cleared), cleared)
        if not record and not legacy and group.get("target"):
            target = self.locale(group["target"])
        if group.get("text") and target and self.locale(group.get("target") or target) == target:
            # An estimated split may still draw one shared translation. Once
            # a child has its own human decision, a stale group cannot undo it.
            shared = (record.get("split_estimate") and group.get("id")
                      and record.get("group_id") == group["id"])
            _, protected, cleared = result.get(target, ("", False, False))
            if not cleared and (not protected or shared):
                result[target] = (group["text"], True, False)
        return result


def _snapshot(project, targets, layers, *, previous=None):
    from types import SimpleNamespace
    from ..caption_style.style_recipe import recipe_payload_for_style
    from ..caption_style.subtitle_visibility import layer_visible
    from ..recognition.speaker_roles import GROUP_KEY, state_of
    from ..subtitle_rules.punctuation_style import cue_verbatim
    if getattr(getattr(project, "_studio_state_runtime", None), "_active", None) is not None:
        raise RuntimeError("Finish editing before planning a delivery")
    languages = _Languages(project, layers)
    locales = sorted({t.language for t in targets} - {"clean", "source"})
    state = read_fields(project, "studio_state")
    view = SimpleNamespace(studio_state=state)
    roles = state_of(view)
    hidden_speakers = project.hidden_speaker_ids()
    track = state.get("subtitle_track_visibility", {})
    visibility = {}
    styles = {s.id: _stamp((dict(asdict(s), name=""), recipe_payload_for_style(project.style_recipes, s.id)))
              for s in project.styles}
    for target in targets:
        if target.style_preset and target.style_preset not in styles:
            raise ValueError(f"Missing style preset {target.style_preset}")
    speakers = {s.id: (_stamp((s.id, s.color, s.name, s.name_color, s.name_font, s.name_bold)
                              if state.get("show_speaker_names") else (s.id, s.color)), s.style_id)
                for s in project.speakers}
    effects = {key: _stamp(value) for key, value in project.effects.items()}
    drawing = _stamp({k: state[k] for k in ("caption_group_transform", "punctuation", "auto_subtitle_stacking",
                                            "caption_global_link", "speaker_labels", "caption_layout",
                                            "show_speaker_names") if k in state})
    appearances, cues = {}, {}
    for cue in projected_cues(project, domain="timeline"):
        if cue.id in cues:
            raise ValueError(f"Ambiguous timeline cue {cue.id}")
        if cue.transform.get("hidden") or not cue.transform.get("visible", True):
            continue
        if cue.speaker_id not in visibility:
            # A group's eye hides both layers, a speaker's original eye only the original.
            role = (roles.get("manual") or {}).get(cue.speaker_id) or (roles.get("auto") or {}).get(cue.speaker_id)
            group_on = track.get("speaker:" + cue.speaker_id, True) and not (
                roles.get("grouped") and role == "secondary" and not track.get(GROUP_KEY, True))
            hidden = tuple(lang for lang in locales if not group_on or not track.get(
                "translation:" + lang, track.get("translation", True)))
            visibility[cue.speaker_id] = layer_visible(view, cue, "original", hidden_speakers=hidden_speakers), hidden
        visible, hidden = visibility[cue.speaker_id]
        speaker, default = speakers.get(cue.speaker_id, ("", "default"))
        preset = cue.base_preset_id if cue.base_preset_id in styles else cue.style_id
        base = styles.get(preset, styles.get(default, styles.get("default")))
        style = (base or "") + styles.get(cue.style_id, "")
        owner = languages.owner(cue)
        fields = dict(cue.appearance_override)
        fields.pop("translation_group", None)
        fields.pop("text_alignment", None)  # editor's source-text mirror, not a visual field
        fields.pop("manual_punctuation_epoch", None)
        appearance = (drawing, speaker)
        transform = dict(cue.transform)
        overrides = transform.pop("language_layers", {})
        motion = transform.pop("language_motion", {})
        original_fx = cue.effect_id
        translation_fx = motion.get("translation_effect_id", original_fx)
        original = (fields.pop("original", None), overrides.get("original"), cue.raw_ass_override,
                    cue_verbatim(state, cue),
                    fields.pop("punctuation_no_end_mark", None), effects.get(original_fx) if original_fx != "none" else None,
                    styles.get((overrides.get("original") or {}).get("style_id")),
                    fields.pop("text_marks", None), state.get("term_word_overrides", {}).get(owner))
        translation = (fields.pop("translation", None), overrides.get("translation"),
                       styles.get((overrides.get("translation") or {}).get("style_id")),
                       effects.get(translation_fx) if translation_fx != "none" else None)
        extra = (fields, transform)
        if any(extra):
            look = _stamp((appearance, extra))
        else:
            if appearance not in appearances:
                appearances[appearance] = _stamp(appearance)
            look = appearances[appearance]
        translated = {locale: _Text(_text_key(text), len(text), manual, cleared)
                      for locale, (text, manual, cleared) in languages.values(cue).items()}
        item = _Caption(owner, cue.start_ms, cue.end_ms, _text_key(cue.text), len(cue.text),
                        visible, hidden, translated, look, style, _stamp(original) if any(original) else "",
                        _stamp(translation) if any(translation) else "")
        # Only keep new records for actual changes. Repeated edits of one name
        # should not retain another film's worth of Python objects per diff.
        prior = previous.cues.get(cue.id) if previous else None
        cues[cue.id] = prior if prior == item else item
    settings = _stamp((project.media.path, project.media.fingerprint, project.media.width, project.media.height,
                       {k: v for k, v in project.render_settings.items() if k != "_cue_domain"},
                       {k: state[k] for k in ("chapter_bar", "portrait_canvas", "canvas_background",
                                              "audio_mix", "color_management", "av_sync_overrides", "sequence_fps",
                                              "nestedSequences", "codeClips", "media_time_mapping") if k in state}))
    duration = max(timeline_duration_ms(project), max((row.end for row in cues.values()), default=0))
    return _Snapshot(project.project_id, duration, cues, styles, list(_media_spans(project, state, duration)), settings)


def _impact(diff, target, previous):
    old, new = diff.before, diff.after
    parts = tuple(target.parts(new.duration))
    prior = tuple(previous.parts(old.duration)) if previous else ()
    length = sum(b - a for a, b, _ in parts)
    old_length = sum(b - a for a, b, _ in prior)
    ranges = []
    media_changed = (parts != prior or not previous or target.width != previous.width
                     or target.height != previous.height or target.framing != previous.framing)
    if target != previous or (parts != prior and target.ranges_ms):
        ranges.append((0, length))
    for a, b in diff.media_ranges_ms:
        for interval in _map(parts, a, b):
            media_changed = True
            ranges.append(interval)
    # A truncation may only remove frames. Preserve the new duration in the receipt.
    if length < old_length and length and not ranges:
        ranges.append((max(0, length - 1000), length))

    reflow, review, protected, slow, cleared = set(), set(), set(), set(), set()
    force_style = (target.style_preset and
                   old.styles.get(target.style_preset) != new.styles.get(target.style_preset))
    language = target.language
    changed = diff.changed_ids if not (target != previous or force_style) else old.cues.keys() | new.cues.keys()
    restyle = target == previous and diff.only_styles
    if restyle and target.style_preset and not force_style:
        changed = ()
    # Walk the ordered map for bulk changes so adjacent ranges arrive together.
    if len(changed) > len(new.cues) / 2 and changed == new.cues.keys():
        changed = new.cues
    layout = []
    full = parts == ((0, new.duration, 0),) and parts == prior
    ceiling = max((b for _, b, _ in (*prior, *parts)), default=0)
    if language != "clean":
        for key in changed:
            left, right = old.cues.get(key), new.cues.get(key)
            if not full and (not left or left.start >= ceiling) and (not right or right.start >= ceiling):
                continue
            after = right and right.visible(target)
            spans = () if not right or full else tuple(_map(parts, right.start, right.end))
            if not restyle:
                before = left and left.visible(previous or target)
                if (right and (full or spans) and language != "source"
                        and language not in right.locales_hidden):
                    layer = right.translations.get(language)
                    source_changed = not left or left.source != right.source
                    if layer and layer.manual and (source_changed or left.translations.get(language) != layer):
                        protected.add(right.owner)
                        if layer.cleared:
                            cleared.add(right.owner)
                    if source_changed and not (layer and layer.cleared):
                        review.add(right.owner)
                if before == after and not (force_style or target != previous):
                    continue
                moved = not after or not left or left.start != right.start or left.end != right.end
                if before and moved and (full or any(_map(prior, left.start, left.end))):
                    layout.append((left.start, left.end))
            if after and (full or spans):
                layout.append((right.start, right.end))
                reflow.add(right.owner)
                layer = right.translations.get(language)
                chars = max(right.length if after[2] else 0, layer.length if layer and after[3] else 0)
                if chars * 1000 > (right.end - right.start) * target.chars_per_second or (
                        not full and any(chars * 1000 > (b - a) * target.chars_per_second for a, b in spans)):
                    slow.add(right.owner)
                    review.add(right.owner)

        if full:
            ranges.extend(layout)
        else:
            for a, b in layout:
                ranges.extend(_map(parts, a, b))
        for a, b in _union(layout) if new.index else ():
            # An overlapping cue can move even when its own text is untouched.
            for row in new.index.query(a, b):
                if row.visible(target) and any(_map(parts, max(a, row.start), min(b, row.end))):
                    reflow.add(row.owner)
                    ranges.extend(_map(parts, row.start, row.end))
    return DeliveryImpact(target.key, _union(ranges), tuple(sorted(reflow)), tuple(sorted(protected)),
                          tuple(sorted(review)), tuple(sorted(slow)), length, old_length, tuple(sorted(cleared)),
                          media_changed)


def _targets(rows):
    rows = tuple(rows)
    if not rows or len(rows) != len({t.key.casefold() for t in rows}):
        raise ValueError("Delivery targets must be non-empty and have unique keys")
    return rows


class DeliveryGraph:
    """A baseline, its declared targets and optional per-locale manual text."""

    def __init__(self, master: SubtitleProject, targets, *, layers=None):
        self.targets = _targets(targets)
        self._layers = _additional_layers(layers)
        self._base = _snapshot(master, self.targets, self._layers)

    @property
    def project_id(self):
        return self._base.project_id

    @classmethod
    def standard(cls, master, *, highlights=None, layers=None):
        selected = ((0, 60_000),) if highlights is None else tuple(highlights)
        vertical = dict(width=1080, height=1920, ranges_ms=selected, line_limit=12,
                        safe_area=(.07, .10, .16, .20))
        return cls(master, (
            DeliveryTarget("bilibili"),
            DeliveryTarget("youtube-en", "en", line_limit=42, chars_per_second=22),
            DeliveryTarget("youtube-ja", "ja", line_limit=22, chars_per_second=14),
            DeliveryTarget("douyin", **vertical),
            DeliveryTarget("shorts-en", "en", **vertical),
            DeliveryTarget("clean", "clean"),
        ), layers=layers)

    def diff(self, current_project, *, targets=None, layers=None):
        if current_project.project_id != self.project_id:
            raise ValueError("Delivery baseline belongs to a different master")
        targets = self.targets if targets is None else _targets(targets)
        layers = ({lang: rows.copy() for lang, rows in self._layers.items()} if layers is None
                  else _additional_layers(layers))
        after = _snapshot(current_project, targets, layers, previous=self._base)
        old, new = self._base.cues, after.cues
        keys = frozenset(k for k in old.keys() | new.keys() if old.get(k) is not new.get(k))
        styles = bool(keys) and all(k in old and old[k].same_except_style(new.get(k)) for k in keys)
        return MasterDiff(self._base, after, keys, _media_changes(self._base, after), targets, layers, styles)

    def analyze_impact(self, master_diff: MasterDiff):
        if master_diff.before is not self._base:
            raise ValueError("Stale delivery diff")
        previous = {target.key: target for target in self.targets}
        return {t.key: _impact(master_diff, t, previous.get(t.key)) for t in master_diff.targets}

    def rebased(self, current_project, *, targets=None, layers=None):
        change = self.diff(current_project, targets=targets, layers=layers)
        return self._from(change.after, change.targets, change.layers)

    @classmethod
    def _from(cls, snapshot, targets, layers):
        graph = cls.__new__(cls)
        graph.targets, graph._layers, graph._base = targets, layers, snapshot
        return graph

    def save(self, path):
        path = Path(path)
        if path.suffix.lower() != ".json":
            raise ValueError("A delivery graph is a separate JSON file")
        if path.is_symlink():
            raise ValueError("Choose an independent delivery sidecar")
        if path.exists() and self.load(path).project_id != self.project_id:
            raise ValueError("Refusing to replace another master's graph")
        data = dict(version=1, targets=[asdict(t) for t in self.targets], layers=self._layers,
                    baseline=asdict(self._base))
        save_json(path, dict(data, sha256=_stamp(data)))
        return path

    @classmethod
    def load(cls, path):
        data = read_json(Path(path))
        digest = data.pop("sha256", None)
        if data.get("version") != 1 or digest != _stamp(data):
            raise ValueError("Invalid delivery graph version or digest")
        return cls._from(_Snapshot.from_dict(data["baseline"]),
                         _targets(DeliveryTarget(**t) for t in data["targets"]),
                         _additional_layers(data["layers"]))

    def enqueue(self, current_project, output_dir, *, exports=("video",), targets=None, layers=None,
                clean_masters=None, cache=None):
        """Queue only changed targets. Supplying clean masters opts those targets into GOP output."""
        change = self.diff(current_project, targets=targets, layers=layers)
        impacts = self.analyze_impact(change)
        jobs = [t for t in change.targets if impacts[t.key].ranges_ms]
        if not jobs:
            return None
        return DeliveryQueue.create(current_project, change, jobs, impacts, output_dir,
                                    tuple(exports), clean_masters or {}, cache)


def _target_project(source, change, target):
    """Make an owned render copy. Never switch the master language or edit its records."""
    from copy import copy
    from ..caption_style.bilingual_layout import _translation_appearance
    from ..caption_style.caption_layer_transform import materialize_layer
    from ..caption_style.caption_text_layout import wrap_caption_text
    from ..exports.export_timeline import output_canvas
    from ..exports.render_snapshot import render_snapshot

    languages = _Languages(source, change.layers)
    rows = []
    if target.language != "clean":
        for cue in projected_cues(source):
            row = change.after.cues.get(cue.id)
            visible = row and row.visible(target)
            if not visible:
                continue
            original = cue.text if visible[2] else ""
            translation = languages.values(cue)[target.language][0] if visible[3] else ""
            line = "\n".join(text for text in (original, translation) if text)
            drawn = copy(materialize_layer(cue, "original" if original else "translation"))
            drawn.text = wrap_caption_text(line, len, target.line_limit).text
            drawn.original_text = line
            drawn.appearance_override = dict(drawn.appearance_override)
            if not original:
                drawn.transform = dict(drawn.transform)
                _translation_appearance(cue, drawn, {cue.id: translation})
                for name in ("text_alignment", "manual_punctuation_epoch", "punctuation_no_end_mark"):
                    drawn.appearance_override.pop(name, None)
            drawn.appearance_override.pop("translation_group", None)
            if target.style_preset:
                drawn.style_id = drawn.base_preset_id = target.style_preset
            rows.append(drawn)
    view = copy(source)
    vars(view).pop("_studio_state_runtime", None)
    view.edit_sequence = sequence_of(source).to_dict()
    snapshot = render_snapshot(view, cues=rows, video_only=True)
    # The selected language is already materialized in rows. Construct a new
    # target with its own view and no second pass over the translation bank.
    project = replace(
        snapshot, project_id=uuid4().hex, speakers=[replace(s, hidden=False) for s in snapshot.speakers],
        render_settings=dict(snapshot.render_settings, _cue_domain="timeline"),
        generation_metadata={k: v for k, v in snapshot.generation_metadata.items()
                             if k not in ("translation_records", "translations")},
        studio_state=dict(snapshot.studio_state, bilingual={"mode": "original"}, bilingual_mode=False,
                          subtitle_track_visibility={}))
    if target.framing == "follow":
        from ..caption_style.portrait_layout import SIZES
        from .caption_canvas import configure_canvas
        ratio = next((k for k, (w, h) in SIZES.items() if w * target.height == h * target.width), None)
        if not ratio:
            raise ValueError("Unsupported subject tracking aspect ratio")
        configure_canvas(project, ratio, "follow")
    elif target.framing == "fit":
        for track in project.video_tracks:
            for clip in track.clips:
                clip.transform.fit_mode = "contain"
    output_canvas(project, target.width, target.height)
    width = project.render_settings.get("play_res_x", 1920)
    height = project.render_settings.get("play_res_y", 1080)
    left, top, right, bottom = target.safe_area
    for style in project.styles:
        style.margin_l = max(style.margin_l, round(left * width))
        style.margin_r = max(style.margin_r, round(right * width))
        style.margin_v = max(style.margin_v, round((top if style.alignment >= 7 else bottom) * height))
    return project


def _patches(parts, ranges):
    """Map a possibly continuous output patch back across every contributing cut."""
    for a, b, offset in parts:
        for left, right in ranges:
            start, end = max(offset, left), min(offset + b - a, right)
            if start < end:
                yield dict(master_ms=(a + start - offset, a + end - offset), output_ms=(start, end))


def _subtitle(project, parts, output):
    from ..exports.studio_subtitle_export import compile_srt
    from ..exports.export_timeline import write_snapshot_ass
    rows = []
    for cue in project.cues:
        for index, (start, end) in enumerate(_map(parts, cue.start_ms, cue.end_ms)):
            row = cue.with_interval(start, end)
            if index:
                row.id = f"{cue.id}#delivery-{index}"
            rows.append(row)
    rows.sort(key=lambda c: (c.start_ms, c.end_ms, c.id))
    if output.suffix == ".srt":
        # A BOM is a valid empty track after deleting the only line.
        output.write_text(compile_srt(rows), encoding="utf-8-sig")
    else:
        write_snapshot_ass(replace(project, cues=rows), output)


@dataclass(frozen=True)
class DeliveryJob:
    project: SubtitleProject
    target: DeliveryTarget
    impact: DeliveryImpact
    output: Path
    control: object
    progress: object
    parts: tuple


def _studio_ranges(job, project_path):
    from ..automation.native_export import _settings, render_preset
    from ..exports.export_request import ExportRequest
    from ..exports.export_timeline import export_project_snapshot
    from ..exports.studio_render import run_render_job
    from ..rendering.advanced_renderer import AdvancedRendererBackend
    from ..system.platform_media import ffmpeg_tool

    target = job.target
    ffmpeg = ffmpeg_tool()
    settings = replace(_settings(render_preset("recommended"), ffmpeg), width=target.width,
                       height=target.height, audio_codec="aac")
    patches = list(_patches(job.parts, job.impact.ranges_ms))
    for index, patch in enumerate(patches):
        job.control.check()
        start, finish = patch["master_ms"]
        seconds = (finish - start) / 1000
        output = job.output if not index else job.output.with_suffix(f".{index + 1:04d}.mp4")
        patch["file"] = output.name
        snapshot = export_project_snapshot(job.project, start_ms=start, end_ms=finish, render_only=True)
        request = ExportRequest(snapshot, output, settings, start / 1000, seconds, seconds, "full",
                                False, True, 1, project_path, settings.encoder, ffmpeg=str(ffmpeg))
        task = request.build(cancelled=job.control.is_set)
        try:
            if request.advanced:
                AdvancedRendererBackend().render(snapshot, ffmpeg, task, cancelled=job.control.is_set)
            else:
                run_render_job(ffmpeg, task, cancelled=job.control.is_set)
        finally:
            for path in (task.ass_path, task.completion_preview_path):
                if path:
                    Path(path).unlink(missing_ok=True)
        job.progress(target.key, index + 1, len(patches))
    return patches


def _check_movie(path, target, duration):
    from fractions import Fraction
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import run_hidden_subprocess
    probe = run_hidden_subprocess(
        [str(ffmpeg_tool("ffprobe")), "-v", "error", "-select_streams", "v:0", "-of", "json",
         "-show_entries", "stream=width,height,duration,avg_frame_rate", str(path)],
        capture_output=True, timeout=30, check=True, purpose="Verify delivery frame size and duration")
    stream = json.loads(probe.stdout)["streams"][0]
    if (stream["width"], stream["height"]) != (target.width, target.height):
        raise ValueError("Delivery frame size does not match the target")
    frame = 1000 / float(Fraction(stream["avg_frame_rate"]))
    if abs(float(stream["duration"]) * 1000 - duration) > frame + 1:
        raise ValueError("Delivery duration does not match the selected ranges")


def _binding(snapshot, target, parts, versions):
    """A clean master cannot inherit an old grade, shot sequence or audio mix."""
    events = Counter()
    for a, b, key in snapshot.media:
        for left, right in _map(parts, a, b):
            events[left, key] += 1
            events[right, key] -= 1
    rows = sorted((edge, key, count) for (edge, key), count in events.items() if count)
    return _stamp((snapshot.settings, target.width, target.height, target.framing, parts, rows,
                   versions["checksum"]))


def _require_clean(job, clean, versions):
    from ..exports.export_media import identity_video_graph
    from ..exports.video_export import capture_video_graph
    from ..recognition.task_journal import FileLease
    path = Path(clean["path"])
    if content_hash(path, job.control.check) != clean["sha256"]:
        raise ValueError("Selected clean master has changed")
    _check_movie(path, job.target, job.impact.duration_ms)
    mismatch = ("Clean master does not match the current framing, edits or mix. "
                "Deliver without it, or prepare a new clean master and baseline.")
    if job.impact.media_changed or not versions["files"] or not all(versions["files"].values()):
        raise ValueError(mismatch)
    # The original (including a renamed copy) cannot already contain an
    # authored crop, grade, edit, complex mix, gain curve or mute.
    for name in versions["files"]:
        source = Path(name)
        if not source.samefile(path) and (source.stat().st_size != path.stat().st_size
                                         or content_hash(source, job.control.check) != clean["sha256"]):
            continue
        graph = capture_video_graph(job.project)
        if (not sequence_of(job.project).is_identity()
                or job.parts != ((0, job.project.media.duration_ms, 0),)
                or not identity_video_graph(graph, source) or graph.get("clip_transitions")
                or any(row["audio_envelopes"] or row["project_gain_db"] for row in graph["audio_mix"])
                or any(c.effects.keys() - {"blendMode", "chromaKey"}
                       for t in job.project.video_tracks if t.enabled for c in t.clips if c.enabled)):
            raise ValueError(mismatch)
    # Persist by bytes, not path. Explicitly choosing a new name must
    # never re-authorize the same stale film after a baseline advance.
    folder = Path(clean["cache"]).parent / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / (clean["sha256"] + ".json")
    with FileLease(receipt.with_suffix(".lock")):
        if receipt.exists():
            if read_json(receipt).get("binding") != clean["binding"]:
                raise ValueError(mismatch)
        else:
            save_json(receipt, dict(binding=clean["binding"]))
    return path


def _video(job, request, project_path, render, dispatch):
    clean = request.get("clean")
    gop = None
    if render is not None:
        render(job)
        mode, patches = "custom", []
    elif clean:
        path = _require_clean(job, clean, request["versions"])
        from ..exports.gop_incremental_render import Dependency, render_incremental
        result = render_incremental(path, job.output, clean["cache"], project=job.project,
                                    ranges_ms=tuple((a, b) for a, b, _ in job.parts),
                                    dependencies=(Dependency("clip", 0, None, clean["binding"]),),
                                    dispatch=dispatch, cancelled=job.control.is_set, progress=job.progress)
        gop = dict(encoded=result.encoded, reused=result.reused, reuse_ratio=result.reuse_ratio,
                   reason=result.reason, mux=result.mux, clean_sha256=clean["sha256"], binding=clean["binding"])
        mode, patches = "gop", []
    else:
        mode, patches = "patches", _studio_ranges(job, project_path)
    if patches:
        for patch in patches:
            start, end = patch["output_ms"]
            _check_movie(job.output.parent / patch["file"], job.target, end - start)
    else:
        _check_movie(job.output, job.target, job.impact.duration_ms)
    save_json(job.output.with_suffix(".delivery.json"), dict(
        version=1, mode=mode, target=asdict(job.target), impact=asdict(job.impact), patches=patches, gop=gop))


def _as_impact(data):
    return DeliveryImpact(**dict(data, ranges_ms=tuple(tuple(pair) for pair in data["ranges_ms"]),
                                 **{k: tuple(data[k]) for k in ("reflow_cues", "protected", "review",
                                                              "slow_reading", "cleared")}))


class _DeliveryStore(QueueStore):
    """Private W6 store. Normal ASR queue discovery must never consume these inputs."""

    @classmethod
    def open(cls, directory):
        directory = Path(directory).resolve()
        spec = read_json(directory / "delivery-queue.json")
        if spec.get("digest") != _stamp(spec["plan"]):
            raise ValueError("Invalid delivery queue plan")
        store = cls(directory, spec["plan"])
        if store.profile.translation != "off" or store.max_cost_usd != 0 or store.watch:
            raise ValueError("Delivery queues are export-only")
        store.plan = spec["plan"]
        return store

    def cache_key(self, item):
        return self.directory / f"export-{item.index}.json"

    def remember(self, item):
        # These products are specific to the master and this selection. Do
        # not register them for reuse in W6's unrelated recognition jobs.
        pass

    def items(self):
        rows = super().items()
        if len(rows) != len(self.plan["requests"]):
            raise ValueError("Missing delivery jobs")
        for item, (key, digest) in zip(rows, self.plan["requests"]):
            path = self.directory / "requests" / f"{key}.json"
            if (item.stem != key or Path(item.source) != path or item.digest != digest
                    or item.reused_source or item.superseded or not item.planned
                    or any(self.paths(item).get(k) != v for k, v in item.outputs.items())):
                raise ValueError("Delivery job no longer matches its plan")
        return rows


def _run_stages(runner, item, stamp, render, dispatch):
    from ..automation.profile import automation_root
    from ..automation.publication import discard_incomplete_stage, finish_publication, staging
    from ..automation.queue_store import artifacts_valid, file_stamp
    from ..automation.runner import _slot
    from ..exports.export_validation import capture_source_versions
    from .studio_project import save_project
    store, control = runner.store, runner.control
    discard_incomplete_stage(store, item)
    finish_publication(store, item)
    for files in item.receipts.values():
        if any(Path(path).exists() and file_stamp(Path(path)) != mark for path, mark in files.items()):
            raise ValueError("Existing delivery was edited outside the queue")
    request = read_json(Path(item.source))
    target = DeliveryTarget(**request["target"])
    impact = _as_impact(request["impact"])
    parts = tuple(tuple(row) for row in request["parts"])
    for kind in ("project", *store.profile.exports):
        if artifacts_valid(item, kind):
            continue
        control.check()
        runner._state(item, "exporting", target=kind)
        runner._unchanged(item, stamp)
        project = SubtitleProject.from_dict(request["project"])
        with staging(store, item, kind, control) as stage:
            output = stage / Path(store.paths(item)[kind]).name
            if kind == "project":
                save_project(project, output, compact=True, owned=True)
            elif kind == "video":
                with _slot(automation_root() / "recognition-or-render.lock", control):
                    mode = store.directory / "render-mode.json"
                    chosen = {"custom": render is not None}
                    if not mode.exists():
                        save_json(mode, chosen)
                    elif read_json(mode) != chosen:
                        raise ValueError("Resume with the renderer selected for this delivery")
                    versions = request.get("versions")
                    if versions and capture_source_versions(versions["files"], control.check) != versions:
                        if request.get("clean"):
                            raise ValueError("Selected clean master has changed or its sources were replaced")
                        raise ValueError("Media changed after submission")
                    job = DeliveryJob(project, target, impact, output, control, runner._progress(item), parts)
                    _video(job, request, item.outputs["project"], render, dispatch)
                    if versions and capture_source_versions(versions["files"], control.check) != versions:
                        raise ValueError("Media changed during delivery")
            else:
                _subtitle(project, parts, output)
            runner._unchanged(item, stamp)


class DeliveryQueue:
    """One durable W6 queue per user submission, reopenable without the live editor."""

    def __init__(self, store):
        self.store = store
        self.directory = store.directory
        self.impacts = {k: _as_impact(v) for k, v in store.plan["impacts"].items()}

    @classmethod
    def open(cls, directory):
        return cls(_DeliveryStore.open(directory))

    @classmethod
    def create(cls, project, change, jobs, impacts, output_dir, exports, clean_masters, cache):
        from ..automation.profile import AutomationProfile
        from ..automation.queue_store import BatchItem, now, resource_key
        from ..exports.export_validation import capture_source_versions
        from ..exports.export_request import submission_versions
        from .studio_project import detached_snapshot_payload
        if not set(exports) <= {"video", "srt", "ass"} or len(exports) != len(set(exports)):
            raise ValueError("Expected unique video, srt or ass outputs")
        if clean_masters.keys() - impacts.keys():
            raise ValueError("Unrecognized clean master target")
        queue_id = uuid4().hex
        root = Path(output_dir).resolve()
        folder = root / ".delivery" / queue_id
        destination = root / queue_id
        profile = AutomationProfile(name="DeliveryGraph", translation="off", exports=exports,
                                    skip_processed=False, output_dir=str(destination))
        identity = _stamp(("export-only", queue_id))
        plan = dict(version=1, queue_id=queue_id, profile=profile.to_dict(), recognition_key=identity,
                    charge_route=identity, resource_key=resource_key(profile), series_name="", created_at=now(),
                    max_cost_usd=0, requests=[], impacts={k: asdict(v) for k, v in impacts.items()})
        store = _DeliveryStore(folder, plan)
        folder.mkdir(parents=True, exist_ok=False)
        clean_hashes = {}
        for index, target in enumerate(jobs, 1):
            owned = _target_project(project, change, target)
            key = target.key
            impact = impacts[key]
            parts = tuple(target.parts(change.after.duration))
            request = dict(target=asdict(target), impact=asdict(impact), parts=parts,
                           project=detached_snapshot_payload(owned))
            if "video" in exports:
                inputs = set()
                spans = ((a, b) for a, b, _ in parts) if key in clean_masters else (
                    patch["master_ms"] for patch in _patches(parts, impact.ranges_ms))
                for a, b in spans:
                    inputs.update(submission_versions(owned, a, b, lambda: None))
                request["versions"] = capture_source_versions(inputs, lambda: None)
                if key in clean_masters:
                    clean = Path(clean_masters[key]).resolve()
                    if clean not in clean_hashes:
                        clean_hashes[clean] = content_hash(clean)
                    cache_root = Path(cache).resolve() if cache else root / ".delivery-cache"
                    request["clean"] = dict(path=str(clean), sha256=clean_hashes[clean],
                                            binding=_binding(change.after, target, parts, request["versions"]),
                                            cache=str(cache_root / key))
            source = folder / "requests" / f"{key}.json"
            save_json(source, request)
            digest = content_hash(source)
            plan["requests"].append((key, digest))
            item = BatchItem(index, str(source), key, digest=digest, cue_count=len(owned.cues),
                             needs_review=len(impact.review), review_cue_id=next(iter(impact.review), ""),
                             engine="DeliveryGraph", notes=[f"{key} · {len(impact.ranges_ms)} intervals"])
            store.save(item)
        if _snapshot(project, change.targets, change.layers, previous=change.after) != change.after:
            raise ValueError("Master changed during preparation. Recalculate delivery impact")
        save_json(folder / "delivery-queue.json", dict(plan=plan, digest=_stamp(plan)))
        return cls.open(folder)

    def run(self, *, control=None, emit=None, only=None, render=None, dispatch=None):
        """Optional render(job) must write a complete MP4, checked before publication."""
        from ..automation.runner import BatchRunner

        class ExportRunner(BatchRunner):
            def _stages(self, item, input_stamp):
                _run_stages(self, item, input_stamp, render, dispatch)

        def forward(event):
            # W6 emits this event after writing its report and before releasing
            # its lease. A retry must not race another runner's final report.
            if event["event"] == "report":
                self._finish_report()
            if emit:
                emit(event)

        report = ExportRunner(self.store, control=control, emit=forward).run(only=only)
        return self._annotate(report)

    def _annotate(self, report):
        report["impacts"] = self.store.plan["impacts"]
        for row in report["items"]:
            if row["retry_command"]:
                row["retry_command"] = ("from twobyteasr.projects.delivery_graph import DeliveryQueue\n"
                                        f"DeliveryQueue.open({str(self.directory)!r}).run(only={row['index']})")
        return report

    def _finish_report(self):
        from ..storage.atomic_files import write_text_atomic
        # W6's generic CLI retries would take the ASR route. These jobs use
        # DeliveryQueue.open(directory).run(only=index) instead.
        report = read_json(self.directory / "batch-report.json")
        old = [row["retry_command"] for row in report["items"]]
        self._annotate(report)
        markdown = self.directory / "batch-report.md"
        text = markdown.read_text(encoding="utf-8")
        for command, row in zip(old, report["items"]):
            if command:
                text = text.replace(command, row["retry_command"])
        write_text_atomic(markdown, text.replace("\x60\x60\x60cmd", "\x60\x60\x60python"))
        save_json(self.directory / "batch-report.json", report)
