"""Versioned Subtitle Studio project model and crash-safe persistence."""

from __future__ import annotations

from ..system import studio_mode

import copy
import functools
import hashlib
import json
import logging
import marshal
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

from ..storage.atomic_files import replace_atomic, whole_characters
from ..storage.half_characters import whole
from .field_flags import flag
from .project_snapshot import _is_qt, _qt_plain, copy_json_value


PROJECT_SCHEMA_VERSION = 1
PROJECT_SUFFIX = ".2byteproj"
STUDIO_DATA_DIRNAME = "SubtitleStudioPreview"
PROJECT_ARCHIVE_DIRNAME = "2ByteASR Projects"
PROJECT_LIBRARY_DIRNAME = "Projects"

_SUBTITLE_TIMECODE_RE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})[.,](\d{1,3})$")
_ASS_OVERRIDE_TAG_RE = re.compile(r"\{[^}]*\}")


def parse_subtitle_timecode_ms(value: str) -> int | None:
    """Parse ASS ``H:MM:SS.cc`` / SRT ``HH:MM:SS,mmm`` into milliseconds."""
    match = _SUBTITLE_TIMECODE_RE.match(str(value or "").strip())
    if match is None:
        return None
    hours, minutes, seconds, fraction = match.groups()
    fraction_ms = int(fraction) * {1: 100, 2: 10, 3: 1}[len(fraction)]
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + fraction_ms


def parse_ass_dialogue_line(line: str) -> tuple[int, int, str, str, str] | None:
    """Parse one ASS ``Dialogue:`` line into (start_ms, end_ms, style, actor, text).

    Text has override tags stripped and ``\\N`` line breaks flattened to
    spaces. Returns ``None`` for malformed lines.
    """
    fields = line.split(",", 9)
    if len(fields) < 10:
        return None
    start_ms = parse_subtitle_timecode_ms(fields[1])
    end_ms = parse_subtitle_timecode_ms(fields[2])
    if start_ms is None or end_ms is None:
        return None
    text = re.sub(r'\\(\\|N|n|h)', lambda match: '\\' if match[1] == '\\' else ' ',
                  _ASS_OVERRIDE_TAG_RE.sub("", fields[9]).replace("\\\u2060", "\\\\")).strip()
    return start_ms, end_ms, fields[3].strip(), fields[4].strip(), text


class ProjectValidationError(ValueError):
    """Raised when a project cannot be safely loaded or saved."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_id(value: Any, field_name: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ProjectValidationError(f"{field_name} must not be empty")
    return cleaned


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _mapping(value: Any, *, owned: bool = False) -> dict[str, Any]:
    """A dict of ``value``; deep-copied unless the caller owns the data
    (fresh ``json.loads`` or revision thaw output that nothing else holds).

    The copy is plain JSON data made in one C call (``copy_json_value``), not
    a per-node ``copy.deepcopy`` that runs object hooks and yields the GIL.
    """
    if type(value) is dict:
        return value.copy() if owned else copy_json_value(value, field="project field")
    if not isinstance(value, Mapping):
        return {}
    if owned:
        return dict(value)
    return copy_json_value(dict(value), field="project field")


@dataclass
class StudioMedia:
    path: str
    display_name: str = ""
    duration_ms: int = 0
    fingerprint: str = ""
    width: int = 0
    height: int = 0

    def validate(self) -> None:
        self.path = str(self.path or "").strip()
        self.display_name = str(self.display_name or (Path(self.path).name if self.path else "未命名工程"))
        self.duration_ms = max(0, int(self.duration_ms or 0))
        self.fingerprint = str(self.fingerprint or "").strip()
        self.width = max(0, int(self.width or 0))
        self.height = max(0, int(self.height or 0))


@dataclass
class MediaAsset:
    """Stable project media identity independent from an absolute file path."""

    asset_id: str
    canonical_source: str
    display_name: str = ""
    fingerprint: str = ""
    duration_ms: int = 0
    video_metadata: dict[str, Any] = field(default_factory=dict)
    audio_metadata: dict[str, Any] = field(default_factory=dict)
    proxy_identity: str = ""
    offline: bool = False
    relink_state: str = "linked"

    def validate(self) -> None:
        self.asset_id = _clean_id(self.asset_id, "media_asset.asset_id")
        self.canonical_source = str(self.canonical_source or "").strip()
        self.display_name = str(
            self.display_name
            or (Path(self.canonical_source).name if self.canonical_source else self.asset_id)
        )
        self.fingerprint = str(self.fingerprint or "").strip()
        self.duration_ms = max(0, int(self.duration_ms or 0))
        self.video_metadata = _mapping(self.video_metadata)
        self.audio_metadata = _mapping(self.audio_metadata)
        self.proxy_identity = str(self.proxy_identity or "").strip()
        self.offline = bool(self.offline)
        self.relink_state = str(
            self.relink_state or ("offline" if self.offline else "linked")
        ).strip()
        if self.relink_state not in {"linked", "offline", "relinked", "proxy"}:
            self.relink_state = "offline" if self.offline else "linked"

    @classmethod
    def from_legacy(cls, media: StudioMedia) -> "MediaAsset":
        identity = media.fingerprint or str(Path(media.path)) or media.display_name
        asset_id = "asset-" + hashlib.sha1(identity.encode("utf-8", "replace")).hexdigest()[:12]
        asset = cls(
            asset_id=asset_id,
            canonical_source=media.path,
            display_name=media.display_name,
            fingerprint=media.fingerprint,
            duration_ms=media.duration_ms,
            video_metadata={"width": media.width, "height": media.height},
            offline=bool(media.path and not Path(media.path).is_file()),
        )
        asset.validate()
        return asset


@dataclass
class VideoTransform:
    """Clip-local composition transform in normalized canvas coordinates."""

    position_x: float = 0.5
    position_y: float = 0.5
    scale_x: float = 1.0
    scale_y: float = 1.0
    rotation: float = 0.0
    opacity: float = 1.0
    anchor_x: float = 0.5
    anchor_y: float = 0.5
    fit_mode: str = "contain"

    def validate(self) -> None:
        self.position_x = max(-4.0, min(5.0, float(self.position_x)))
        self.position_y = max(-4.0, min(5.0, float(self.position_y)))
        self.scale_x = max(0.01, min(20.0, float(self.scale_x)))
        self.scale_y = max(0.01, min(20.0, float(self.scale_y)))
        # The sign stays: a clip turned by -10 and keyed must go back to 0 the short way, not through 350.
        self.rotation = math.fmod(float(self.rotation), 360.0) + 0.0
        self.opacity = max(0.0, min(1.0, float(self.opacity)))
        self.anchor_x = max(0.0, min(1.0, float(self.anchor_x)))
        self.anchor_y = max(0.0, min(1.0, float(self.anchor_y)))
        self.fit_mode = str(self.fit_mode or "contain").strip().lower()
        if self.fit_mode not in {"contain", "cover", "stretch"}:
            self.fit_mode = "contain"


def span_fits_speed(timeline_ms: int, source_ms: int, rate: float) -> bool:
    """Both ends are rounded to whole milliseconds, so a span may be off by that much."""
    return abs(timeline_ms * rate - source_ms) <= max(1.0, rate)


@dataclass
class VideoClip:
    id: str
    asset_id: str
    source_in_ms: int = 0
    source_out_ms: int = 0
    timeline_in_ms: int = 0
    timeline_out_ms: int = 0
    playback_rate: float = 1.0
    enabled: bool = True
    audio_enabled: bool = True
    transform: VideoTransform = field(default_factory=VideoTransform)
    # ADR-0005（四十五轮）：素材效果——混合模式 + 绿幕抠像。缺省空=无效果
    # （旧工程向后兼容）。序列化经 asdict 自动携带。
    effects: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        self.id = _clean_id(self.id, "video_clip.id")
        self.asset_id = _clean_id(self.asset_id, "video_clip.asset_id")
        self.source_in_ms = max(0, int(self.source_in_ms or 0))
        self.source_out_ms = max(self.source_in_ms, int(self.source_out_ms or 0))
        self.timeline_in_ms = max(0, int(self.timeline_in_ms or 0))
        self.playback_rate = max(0.01, min(8.0, float(self.playback_rate or 1.0)))
        expected_out = self.timeline_in_ms + int(
            round((self.source_out_ms - self.source_in_ms) / self.playback_rate)
        )
        self.timeline_out_ms = max(self.timeline_in_ms, int(self.timeline_out_ms or expected_out))
        # Integer source/project endpoints each quantize to milliseconds. A
        # split at a fractional rate must not move its shared project edge.
        if not span_fits_speed(self.timeline_out_ms - self.timeline_in_ms, self.source_out_ms - self.source_in_ms, self.playback_rate):
            self.timeline_out_ms = expected_out
        self.enabled = bool(self.enabled)
        self.audio_enabled = bool(self.audio_enabled)
        if isinstance(self.transform, Mapping):
            self.transform = VideoTransform(**dict(self.transform))
        self.transform.validate()
        self.effects = normalize_clip_effects(self.effects)


def normalize_clip_effects(value: object) -> dict[str, Any]:
    """素材效果契约（ADR-0005）：blendMode + chromaKey，全部字段钳制。"""
    effects = dict(value) if isinstance(value, Mapping) else {}
    # 2026-12-10: 26 modes (playback.blend_modes.MODES), a superset of the six saved before; unknown → normal.
    from ..playback.blend_modes import known
    effects["blendMode"] = known(effects.get("blendMode"))
    raw_key = effects.get("chromaKey")
    key = dict(raw_key) if isinstance(raw_key, Mapping) else {}

    def _unit(name: str, default: float) -> float:
        try:
            return max(0.0, min(1.0, float(key.get(name, default) or 0.0)))
        except (TypeError, ValueError):
            return default

    color = str(key.get("color") or "#00FF00").strip()
    from .color_names import valid_color
    if not valid_color(color):
        color = "#00FF00"
    effects["chromaKey"] = {
        "enabled": bool(key.get("enabled")),
        "color": color,
        "similarity": _unit("similarity", 0.32),
        "smoothness": _unit("smoothness", 0.10),
        "spillSuppression": bool(key.get("spillSuppression", True)),
    }
    # 2026-11-30：打码框（马赛克/模糊/色块，关键帧在源时间）。只有用过才写入，
    # 旧版本保留该键但不绘制。
    if "redactions" in effects:
        from ..media.redaction import normalize_redactions

        boxes = normalize_redactions(effects.get("redactions"))
        if boxes:
            effects["redactions"] = boxes
        else:
            effects.pop("redactions", None)
    # 2026-12-09：3D 图层（深度、绕 X/Y 的旋转、朝向及其关键帧）。只有打开过才写入；
    # 不认识这个键的旧版本原样保留它，把图层按平面显示。
    if "layer3d" in effects:
        from ..timeline.layer3d import cleaned

        space = cleaned(effects.get("layer3d"))
        if space:
            effects["layer3d"] = space
        else:
            effects.pop("layer3d", None)
    if "camera3d" in effects:
        from ..timeline.camera3d import cleaned as cleaned_camera

        camera = cleaned_camera(effects.get("camera3d"))
        if camera:
            effects["camera3d"] = camera
        else:
            effects.pop("camera3d", None)
    return effects


@dataclass
class VideoTrack:
    id: str
    name: str
    clips: list[VideoClip] = field(default_factory=list)
    enabled: bool = True
    muted: bool = False
    soloed: bool = False
    locked: bool = False
    z_index: int = 0
    kind: str = "video"

    def validate(self) -> None:
        self.id = _clean_id(self.id, "video_track.id")
        self.name = str(self.name or self.id)
        self.enabled = bool(self.enabled)
        self.muted = bool(self.muted)
        self.soloed = bool(self.soloed)
        self.locked = flag(self.locked)
        self.z_index = int(self.z_index or 0)
        self.kind = str(self.kind or "video").strip().lower()
        if self.kind != "video":
            raise ProjectValidationError(f"video track {self.id} has invalid kind {self.kind}")
        seen: set[str] = set()
        for clip in self.clips:
            clip.validate()
            if clip.id in seen:
                raise ProjectValidationError(f"duplicate video clip id {clip.id}")
            seen.add(clip.id)
        self.clips.sort(key=lambda item: (item.timeline_in_ms, item.timeline_out_ms, item.id))


@dataclass
class AudioClip:
    """Timeline audio component linked to one source asset and, normally, one video clip."""

    id: str
    asset_id: str
    source_in_ms: int = 0
    source_out_ms: int = 0
    timeline_in_ms: int = 0
    timeline_out_ms: int = 0
    stream_index: int = 0
    linked_video_clip_id: str = ""
    link_group_id: str = ""
    enabled: bool = True
    playback_rate: float = 1.0
    gain_db: float = 0.0
    effects: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        self.id = _clean_id(self.id, "audio_clip.id")
        if not isinstance(self.effects, dict):
            raise ProjectValidationError('audio_clip.effects must be an object')
        self.asset_id = _clean_id(self.asset_id, "audio_clip.asset_id")
        self.source_in_ms = max(0, int(self.source_in_ms or 0))
        self.source_out_ms = max(self.source_in_ms, int(self.source_out_ms or 0))
        self.timeline_in_ms = max(0, int(self.timeline_in_ms or 0))
        self.playback_rate = max(0.01, min(8.0, float(self.playback_rate or 1.0)))
        self.gain_db = max(-60.0, min(24.0, float(self.gain_db or 0.0)))
        expected_out = self.timeline_in_ms + round((self.source_out_ms - self.source_in_ms) / self.playback_rate)
        self.timeline_out_ms = max(self.timeline_in_ms, int(self.timeline_out_ms or expected_out))
        if (not self.linked_video_clip_id
                and not span_fits_speed(self.timeline_out_ms - self.timeline_in_ms, self.source_out_ms - self.source_in_ms, self.playback_rate)):
            self.timeline_out_ms = expected_out
        self.stream_index = max(0, int(self.stream_index or 0))
        self.linked_video_clip_id = str(self.linked_video_clip_id or "").strip()
        self.link_group_id = str(self.link_group_id or "").strip()
        self.enabled = bool(self.enabled)


@dataclass
class AudioTrack:
    id: str
    name: str
    clips: list[AudioClip] = field(default_factory=list)
    enabled: bool = True
    muted: bool = False
    soloed: bool = False
    locked: bool = False
    z_index: int = 0
    linked_video_track_id: str = ""
    kind: str = "audio"
    # 2026-10-24 (multi-track import): >= 0 marks a lane that follows its
    # video track's clips and plays audio stream N (``0:a:N``) of each clip's
    # source. -1 = an ordinary lane. Saved only when >= 0 (see to_dict).
    stream_ordinal: int = -1

    def validate(self) -> None:
        self.id = _clean_id(self.id, "audio_track.id")
        self.name = str(self.name or self.id)
        self.enabled = bool(self.enabled)
        self.muted = bool(self.muted)
        self.soloed = bool(self.soloed)
        self.locked = flag(self.locked)
        self.z_index = int(self.z_index or 0)
        self.linked_video_track_id = str(self.linked_video_track_id or "").strip()
        self.stream_ordinal = max(-1, int(self.stream_ordinal if self.stream_ordinal is not None else -1))
        if self.stream_ordinal >= 0 and not self.linked_video_track_id:
            self.stream_ordinal = -1
        self.kind = str(self.kind or "audio").strip().lower()
        if self.kind != "audio":
            raise ProjectValidationError(f"audio track {self.id} has invalid kind {self.kind}")
        seen: set[str] = set()
        for clip in self.clips:
            clip.validate()
            if clip.id in seen:
                raise ProjectValidationError(f"duplicate audio clip id {clip.id}")
            seen.add(clip.id)
        self.clips.sort(key=lambda item: (item.timeline_in_ms, item.timeline_out_ms, item.id))


@dataclass
class AVTrackGroup:
    """Explicit identity link between a video lane and its compact audio lane."""

    id: str
    video_track_id: str = ""
    audio_track_id: str = ""
    linked: bool = True

    def validate(self) -> None:
        self.id = _clean_id(self.id, "av_track_group.id")
        self.video_track_id = str(self.video_track_id or "").strip()
        self.audio_track_id = _clean_id(self.audio_track_id, "av_track_group.audio_track_id")
        self.linked = bool(self.linked)


@dataclass
class StudioCue:
    id: str
    start_ms: int
    end_ms: int
    text: str
    speaker_id: str = "S00"
    style_id: str = "default"
    base_preset_id: str = ""
    effect_id: str = "none"
    original_text: str = ""
    evidence_refs: list[str] = field(default_factory=list)
    raw_ass_override: str = ""
    appearance_override: dict[str, Any] = field(default_factory=dict)
    appearance_generation: int = 0
    transform: dict[str, Any] = field(default_factory=dict)

    def with_interval(self, start_ms, end_ms):
        """A new timing row; retain the same read-only text, style and evidence values."""
        if type(self) is StudioCue:
            row = object.__new__(StudioCue)
            row.__dict__ = self.__dict__.copy()
        else:
            row = copy.copy(self)
        row.start_ms, row.end_ms = start_ms, end_ms
        return row

    def __deepcopy__(self, memo):
        # Undo snapshots and edit working copies deep-copy every cue several
        # times per edit. The canonical cue is data-only and can be cloned
        # with a single marshal round trip. Extension attributes that are
        # not serializable still use the ordinary deepcopy path.
        if type(self) is StudioCue:
            try:
                fields = marshal.loads(marshal.dumps(vars(self)))
            except (TypeError, ValueError):
                pass
            else:
                clone = object.__new__(StudioCue)
                vars(clone).update(fields)
                memo[id(self)] = clone
                return clone
        clone = copy.copy(self)
        memo[id(self)] = clone
        for name, value in vars(self).items():
            if value is None or type(value) in _ATOMIC_CUE_VALUES:
                continue
            if type(value) in (dict, list):
                try:
                    setattr(clone, name, marshal.loads(marshal.dumps(value)))
                    continue
                except ValueError:
                    pass
            setattr(clone, name, copy.deepcopy(value, memo))
        return clone

    def validate(self, *, owned: bool = False) -> None:
        self.id = _clean_id(self.id, "cue.id")
        self.start_ms = int(self.start_ms)
        self.end_ms = int(self.end_ms)
        if self.start_ms < 0 or self.end_ms <= self.start_ms:
            raise ProjectValidationError(
                f"cue {self.id} has invalid timing {self.start_ms}..{self.end_ms}"
            )
        self.text = whole_characters(str(self.text or ""))
        self.speaker_id = str(self.speaker_id or "S00").strip() or "S00"
        self.style_id = str(self.style_id or "default").strip() or "default"
        self.base_preset_id = (
            str(self.base_preset_id or self.style_id).strip() or "default"
        )
        self.effect_id = str(self.effect_id or "none").strip() or "none"
        self.original_text = str(self.original_text or self.text)
        self.evidence_refs = _string_list(self.evidence_refs)
        self.raw_ass_override = str(self.raw_ass_override or "")
        self.appearance_override = _mapping(self.appearance_override, owned=owned)
        self.appearance_generation = max(0, int(self.appearance_generation or 0))
        self.transform = _mapping(self.transform, owned=owned)


_ATOMIC_CUE_VALUES = (str, int, float, bool)


STYLE_FIELDS_WRITTEN_WHEN_SET = ("latin_font_family",)
SPEAKER_NAME_STYLE_FIELDS = ("name_color", "name_font", "name_bold")


@dataclass
class StudioSpeaker:
    id: str
    name: str = ""
    style_id: str = "default"
    color: str = ""
    # 三十八轮：diarization 说话人轨。hidden=从成片/导出/高保真预览中排除
    # （编辑器仍可见可改）；is_host=使用者人工指定主讲（无自动身份推断，
    # speaker id 是 file-local 的，不承诺跨文件同一人）。
    hidden: bool = False
    is_host: bool = False
    # 2026-11-20: how this speaker's name prefix looks in the picture (game-
    # style subtitles). Empty/False follows the caption; written only when set.
    name_color: str = ""
    name_font: str = ""
    name_bold: bool = False

    def validate(self) -> None:
        self.id = _clean_id(self.id, "speaker.id")
        self.name = str(self.name or self.id)
        self.style_id = str(self.style_id or "default").strip() or "default"
        self.color = str(self.color or "").strip()
        self.hidden = bool(self.hidden)
        self.is_host = bool(self.is_host)
        self.name_color = str(self.name_color or "").strip()
        self.name_font = str(self.name_font or "").strip()
        self.name_bold = bool(self.name_bold)


@dataclass
class SubtitleStyle:
    id: str
    name: str
    font_family: str = "Microsoft YaHei UI"
    font_size: float = 52.0
    primary_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline_width: float = 3.0
    # Optional second stroke layer painted over the first (e.g. black outer +
    # white inner). Empty color / zero width keeps the single-layer contract.
    outline2_color: str = ""
    outline2_width: float = 0.0
    shadow: float = 1.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    back_color: str = "#000000"
    border_style: int = 1
    spacing: float = 0.0
    alignment: int = 2
    margin_l: int = 40
    margin_r: int = 40
    margin_v: int = 42
    position_x: int | None = None
    position_y: int | None = None
    scale_x: float = 100.0
    scale_y: float = 100.0

    # Optional authored face identity. Empty/0 preserves legacy family+bold;
    # resolved fallbacks are never written here.
    font_style_name: str = ""
    font_weight: int = 0
    font_file: str = ""
    font_face_index: int = 0
    latin_font_family: str = ""

    def validate(self) -> None:
        self.id = _clean_id(self.id, "style.id")
        self.name = str(self.name or self.id)
        self.font_family = str(self.font_family or "Microsoft YaHei UI")
        self.font_style_name = str(self.font_style_name or "")
        self.font_weight = max(0, min(1000, int(self.font_weight)))
        self.font_file = str(self.font_file or "")
        self.latin_font_family = str(self.latin_font_family or "").strip()
        self.font_face_index = max(0, int(self.font_face_index))
        from ..caption_style.font_metadata import restore_legacy_heavy_identity
        restore_legacy_heavy_identity(self)
        self.font_size = max(1.0, float(self.font_size))
        self.primary_color = str(self.primary_color or "#FFFFFF")
        self.outline_color = str(self.outline_color or "#000000")
        self.outline_width = max(0.0, float(self.outline_width))
        self.outline2_color = str(self.outline2_color or "")
        self.outline2_width = max(0.0, float(self.outline2_width))
        if self.outline2_width > 0 and not self.outline2_color:
            self.outline2_color = "#000000"
        self.shadow = max(0.0, float(self.shadow))
        self.bold = bool(self.bold)
        self.italic = bool(self.italic)
        self.underline = bool(self.underline)
        self.back_color = str(self.back_color or "#000000")
        self.border_style = 3 if int(self.border_style) == 3 else 1
        self.spacing = float(self.spacing)
        self.alignment = min(9, max(1, int(self.alignment)))
        self.margin_l = max(0, int(self.margin_l))
        self.margin_r = max(0, int(self.margin_r))
        self.margin_v = max(0, int(self.margin_v))
        self.position_x = None if self.position_x is None else max(0, int(self.position_x))
        self.position_y = None if self.position_y is None else max(0, int(self.position_y))
        self.scale_x = max(1.0, float(self.scale_x))
        self.scale_y = max(1.0, float(self.scale_y))

    def stroke_layers(self) -> list[dict[str, object]]:
        """Paint order for Qt/Remotion previews: outermost layer first."""
        layers = [{"color": self.outline_color, "width": float(self.outline_width)}]
        if self.outline2_width > 0:
            layers.append({"color": self.outline2_color or "#000000", "width": float(self.outline2_width)})
        return layers


def default_style() -> SubtitleStyle:
    from ..caption_style.font_system import resolve_source_han_heavy

    face = resolve_source_han_heavy()
    return SubtitleStyle(
        id="default",
        name="2Byte 默认",
        font_family=face.family,
        font_size=56.0,
        primary_color="#FFFFFF",
        outline_color="#000000",
        outline_width=4.0,
        shadow=2.0,
        bold=face.weight >= 700,
        alignment=2,
        margin_v=54,
    )


def default_effects() -> dict[str, Any]:
    from ..caption_style.effect_dsl import builtin_effects

    return builtin_effects()


def _normalized_media_source(value: str) -> str:
    source = str(value or "").strip()
    if not source:
        return ""
    if os.path.isabs(source):
        return _normalized_absolute_source(source)
    return _normalize_source(source)  # relative: depends on the cwd, never cached


def _normalize_source(source: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.fspath(Path(source).expanduser())))
    except (OSError, ValueError):
        return os.path.normcase(source)


@functools.lru_cache(maxsize=4096)
def _normalized_absolute_source(source: str) -> str:
    """2026-12-06: projecting 10k cues normalized the same few paths 680k
    times through pathlib (331 ms each time playback crossed a cue)."""
    return _normalize_source(source)


def _asset_has_audio(asset: MediaAsset) -> bool:
    from ..media.animated_gif import is_frame_image
    if is_frame_image(asset.canonical_source):
        return False
    metadata = _mapping(asset.audio_metadata)
    if "has_audio" in metadata:
        return bool(metadata.get("has_audio"))
    if (
        metadata.get("codec")
        or metadata.get("audio_codec")
        or int(metadata.get("channels", 0) or 0) > 0
        or int(metadata.get("sample_rate", 0) or 0) > 0
    ):
        return True
    # Recognition graphs often persist an empty audio_metadata object. Assume
    # audio until a later probe records has_audio=False so A1 is not dropped.
    return True


_UNPROBED_AUDIO_SUFFIXES = {".wav", ".wave", ".mp3", ".flac", ".aac", ".m4a", ".opus", ".aif", ".aiff"}


def asset_has_video(asset) -> bool:
    metadata = asset.video_metadata or {}
    if "has_video" in metadata:
        return metadata["has_video"] is not False
    # A saved older project can have a linked V1 placeholder for unprobed
    # audio. Only explicit picture metadata or an ambiguous container may
    # make that placeholder a video decoder target.
    return Path(asset.canonical_source).suffix.lower() not in _UNPROBED_AUDIO_SUFFIXES


def _primary_media_asset(project: SubtitleProject) -> MediaAsset | None:
    wanted = _normalized_media_source(project.media.path)
    if wanted:
        for asset in project.media_pool:
            if _normalized_media_source(asset.canonical_source) == wanted:
                return asset
    primary_track = next((track for track in project.video_tracks if track.id == "V1"), None)
    if primary_track and primary_track.clips:
        asset_id = primary_track.clips[0].asset_id
        return next((asset for asset in project.media_pool if asset.asset_id == asset_id), None)
    return project.media_pool[0] if project.media_pool else None


def film_size(video_metadata: Mapping[str, Any] | None) -> tuple[int, int]:
    """Width and height an asset gives a project that has none of its own, 0 where it does not say.

    The still of a puppet is larger than its picture, by margins the picture can move into; its mark
    remembers the picture's size (studio/puppet_make.py), so the film stays as large as it was.
    """
    metadata = video_metadata or {}
    mark = metadata.get("puppet")
    picture = mark.get("picture") if isinstance(mark, Mapping) else None
    if (isinstance(picture, (list, tuple)) and len(picture) == 2       # a damaged mark: the still's own size
            and all(type(side) is int and side > 0 for side in picture)):
        return picture[0], picture[1]
    return int(metadata.get("width") or 0), int(metadata.get("height") or 0)


def canvas_asset(project: SubtitleProject) -> MediaAsset | None:
    """The asset whose picture gives the project its size: the main media, or the film behind an opening still.

    2026-12-15: a project begun with a photo was exported in the photo's shape and seen in the film's.
    The film whose size the project already has keeps it, so a second film does not change the picture.
    """
    from ..media.animated_gif import is_frame_image
    primary = _primary_media_asset(project)
    if primary is None or not is_frame_image(primary.canonical_source):
        return primary
    pool = {asset.asset_id: asset for asset in project.media_pool}
    films = []
    for track in sorted(project.video_tracks, key=lambda item: item.z_index):
        for clip in sorted(track.clips, key=lambda item: item.timeline_in_ms):
            asset = pool.get(clip.asset_id)
            if (asset is not None and not (asset.video_metadata or {}).get("generator")
                    and not is_frame_image(asset.canonical_source) and min(film_size(asset.video_metadata)) > 0):
                films.append(asset)
    held = (int(project.media.width or 0), int(project.media.height or 0))
    return next((asset for asset in films if film_size(asset.video_metadata) == held), films[0] if films else primary)


def _sequence_asset(project: SubtitleProject, film: MediaAsset, source_path: object) -> MediaAsset:
    """The asset whose length a main sequence with this path holds: the main film, or another one of the pool.

    With another film on the main track, 「返回完整录播」 and cutting from the clip box make a sequence of
    that film, while the project's main film stays the same.
    """
    source = _normalized_media_source(source_path)
    if not source or source == _normalized_media_source(film.canonical_source):
        return film
    return next((asset for asset in project.media_pool
                 if _normalized_media_source(asset.canonical_source) == source), film)


def film_length_in_doubt(project: SubtitleProject) -> bool:
    """Whether the lengths saved for the main film contradict each other, so that only its file can tell.

    Until 2026-12-27 saving could stretch the film to the end of its last clip on the timeline. It never
    touched the length noted when the file was last read (``media_time_mapping``) and seldom the main
    sequence's, so one of them gives such a project away.
    """
    asset = _primary_media_asset(project)
    if asset is None:
        return False
    sequence = _mapping(project.edit_sequence)
    saved = [project.media.duration_ms, asset.duration_ms,
             _mapping(project.studio_state.get("media_time_mapping")).get("duration_ms")]
    if _sequence_asset(project, asset, sequence.get("source_path")) is asset:
        saved.append(sequence.get("source_duration_ms"))
    return len({int(value or 0) for value in saved} - {0}) > 1


def _legacy_film_length_ms(asset: MediaAsset, sequence: Mapping[str, Any]) -> int:
    """The main film's length as its cuts tell it, for a project so old that it saved none at all.

    Only cuts of that file count, and only where they end in the file. Where a cut ends on the
    timeline says nothing about the file; it is read only for a cut saved without a source range.
    """
    segments = sequence.get("segments")
    film = _normalized_media_source(asset.canonical_source or sequence.get("source_path"))
    length = 0
    for segment in segments if isinstance(segments, list) else ():
        if not isinstance(segment, Mapping):
            continue
        source = _normalized_media_source(segment.get("source_path") or sequence.get("source_path"))
        if film and source and source != film:
            continue
        for side in ("source", "timeline"):
            start, end = (int(segment.get(f"{side}_{edge}_ms", 0) or 0) for edge in ("in", "out"))
            if end > start:
                length = max(length, end)
                break
    return length


def _repair_primary_media_contract(project: SubtitleProject, *, probed_ms: int = 0) -> None:
    """Repair legacy split-brain StudioMedia/MediaAsset state without changing valid edits.

    ``probed_ms``: the main film's length as just read from its file. It replaces every saved length,
    also a longer one. No clip is cut for it: one that already ends past the film keeps its range, can
    still be moved, split and shortened, and cannot be pulled out further (``studio_clip_edit._trim``).
    """

    from ..media.animated_gif import is_frame_image
    asset = _primary_media_asset(project)
    if asset is None:
        return
    if project.media.path and not asset.canonical_source:
        asset.canonical_source = project.media.path
    if asset.canonical_source and not project.media.path:
        project.media.path = asset.canonical_source
    if project.media.display_name and not asset.display_name:
        asset.display_name = project.media.display_name
    if asset.display_name and not project.media.display_name:
        project.media.display_name = asset.display_name
    if project.media.fingerprint and not asset.fingerprint:
        asset.fingerprint = project.media.fingerprint
    if asset.fingerprint and not project.media.fingerprint:
        project.media.fingerprint = asset.fingerprint
    sequence = _mapping(project.edit_sequence)
    played = _sequence_asset(project, asset, sequence.get("source_path"))
    # 2026-12-27: the end of the last cut on the timeline used to count as well, so every save of a
    # film moved later, copied or parted made the file as long as the timeline; so did the length of
    # another film's sequence.
    duration_ms = probed_ms or max(
        int(project.media.duration_ms or 0),
        int(asset.duration_ms or 0),
        int(sequence.get("source_duration_ms", 0) or 0) if played is asset else 0,
    )
    # A previously overextended cut is not a new measurement of the recording.
    # Only use source ranges of this file if all duration fields are absent.
    if not duration_ms:
        duration_ms = _legacy_film_length_ms(asset, sequence)
    if duration_ms:
        project.media.duration_ms = duration_ms
        asset.duration_ms = duration_ms
    video_metadata = _mapping(asset.video_metadata)
    if project.media.width and not int(video_metadata.get("width", 0) or 0):
        video_metadata["width"] = int(project.media.width)
    if project.media.height and not int(video_metadata.get("height", 0) or 0):
        video_metadata["height"] = int(project.media.height)
    asset.video_metadata = video_metadata
    shown = canvas_asset(project)
    width, height = film_size(shown.video_metadata if shown is not None else video_metadata)
    if shown is asset and not (is_frame_image(asset.canonical_source) and min(width, height) > 0):
        width, height = max(int(project.media.width or 0), width), max(int(project.media.height or 0), height)
    if (project.studio_state or {}).get('portrait_canvas'):
        from .caption_canvas import picture_size
        width, height = picture_size(project) or (width,height)
    project.media.width, project.media.height = width, height

    # Only expand the zero-length migration artifact. A real user trim remains untouched.
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.asset_id != asset.asset_id or duration_ms <= 0:
                continue
            if clip.source_out_ms <= clip.source_in_ms and clip.timeline_out_ms <= clip.timeline_in_ms:
                clip.source_out_ms = clip.source_in_ms + duration_ms
                clip.timeline_out_ms = clip.timeline_in_ms + duration_ms

    sequence = _mapping(project.edit_sequence)
    if sequence:
        if project.media.path and not str(sequence.get("source_path") or "").strip():
            sequence["source_path"] = project.media.path
        known = int(sequence.get("source_duration_ms", 0) or 0)
        if played.duration_ms and (known <= 0 or (probed_ms and played is asset)):
            sequence["source_duration_ms"] = int(played.duration_ms)
        for segment in sequence.get("segments", ()) if isinstance(sequence.get("segments"), list) else ():
            if not isinstance(segment, dict):
                continue
            if project.media.path and not str(segment.get("source_path") or "").strip():
                segment["source_path"] = project.media.path
            source_in = max(0, int(segment.get("source_in_ms", 0) or 0))
            source_out = max(source_in, int(segment.get("source_out_ms", 0) or 0))
            timeline_in = max(0, int(segment.get("timeline_in_ms", 0) or 0))
            timeline_out = max(timeline_in, int(segment.get("timeline_out_ms", 0) or 0))
            if duration_ms and source_out <= source_in and timeline_out <= timeline_in:
                segment["source_out_ms"] = source_in + duration_ms
                segment["timeline_out_ms"] = timeline_in + duration_ms
        object.__setattr__(project, "edit_sequence", sequence)

    # An open project reads its live sequence, not the mapping above. Left at zero length it
    # sent every seek to 0 after the media details arrived late (2026-12-08).
    runtime = getattr(project, "_edit_sequence_runtime", None)
    live = getattr(runtime, "sequence", None)
    if live is not None and duration_ms:
        played = _sequence_asset(project, asset, live.source_path)
        known = int(live.source_duration_ms or 0)
        changed = known <= 0 or bool(probed_ms and played is asset and known != probed_ms)
        if changed:
            live.source_duration_ms = int(played.duration_ms or duration_ms)
        for segment in live.segments:
            if segment.source_out_ms <= segment.source_in_ms and segment.timeline_out_ms <= segment.timeline_in_ms:
                segment.source_out_ms = segment.source_in_ms + duration_ms
                segment.timeline_out_ms = segment.timeline_in_ms + duration_ms
                changed = True
        if changed:
            runtime.reindex(validate=False)


def _audio_track_number(track_id: str) -> int:
    match = re.fullmatch(r"A(\d+)", str(track_id or ""), flags=re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _next_audio_track_id(project: SubtitleProject, preferred: int = 0) -> str:
    from .settings_by_id import audio_ids_with_settings
    # A project saved before 2026-12-27 can still hold the curve of a deleted lane: its number is not given again.
    used = {track.id for track in project.audio_tracks} | audio_ids_with_settings(project)
    if preferred > 0 and f"A{preferred}" not in used:
        return f"A{preferred}"
    index = max([_audio_track_number(item) for item in used] + [0]) + 1
    while f"A{index}" in used:
        index += 1
    return f"A{index}"


def _ensure_linked_av_contract(project: SubtitleProject, *, materialize_unreferenced_audio=False) -> None:
    """Materialize explicit V/A lane identity and keep linked clip edits in lockstep."""

    valid_video_ids = {track.id for track in project.video_tracks}
    removed_audio_ids = {
        group.audio_track_id
        for group in project.av_track_groups
        if group.linked and group.video_track_id and group.video_track_id not in valid_video_ids
    }
    project.av_track_groups = [
        group
        for group in project.av_track_groups
        if not group.video_track_id or group.video_track_id in valid_video_ids
    ]
    if removed_audio_ids:
        project.audio_tracks = [
            track for track in project.audio_tracks
            if track.id not in removed_audio_ids
        ]
    assets = {asset.asset_id: asset for asset in project.media_pool}
    audio_tracks = {track.id: track for track in project.audio_tracks}
    group_by_video = {
        group.video_track_id: group
        for group in project.av_track_groups
        if group.video_track_id
    }
    detached_tracks = {g.audio_track_id for g in project.av_track_groups if not g.linked}
    from ..media.animated_gif import is_frame_image
    detached_clip_ids = {c.linked_video_clip_id for t in project.audio_tracks
                         if t.id in detached_tracks for c in t.clips if c.linked_video_clip_id}
    for video_index, video_track in enumerate(project.video_tracks, 1):
        group = group_by_video.get(video_track.id)
        audio_track = audio_tracks.get(group.audio_track_id) if group else None
        # Never create an audio component for an insert that explicitly owns only
        # picture. Retire only the default, empty, exclusively owned auto-link;
        # preserve custom, populated, shared or detached lanes.
        # 2026-12-09 (user: pictures and adjustment layers have no sound, yet V2 kept an A2):
        # this used to apply to cut-out tracks only, so a track made with "+" and then
        # filled with pictures kept its empty audio row.
        picture_only = video_track.clips and all(not c.audio_enabled for c in video_track.clips)
        if picture_only:
            remaining_ids = {v.id for v in video_track.clips} if audio_track and audio_track.clips else set()
            if (group is not None and group.linked and audio_track is not None
                    and group.id == f"av-{video_track.id.lower()}-{audio_track.id.lower()}"
                    and audio_track.linked_video_track_id == video_track.id
                    # Sound of pictures that have gone goes below; the lane is as good as empty.
                    and not any(not c.linked_video_clip_id or c.linked_video_clip_id in remaining_ids
                                for c in audio_track.clips) and audio_track.stream_ordinal < 0
                    and audio_track.id != project.studio_state.get("audio_master_track_id")
                    and audio_track.id not in (project.studio_state.get("audio_track_gain_db") or {})
                    and audio_track.id not in (project.studio_state.get("audio_keyframes") or {})
                    and audio_track.name == audio_track.id and audio_track.enabled
                    and not (audio_track.muted or audio_track.locked or audio_track.soloed)
                    and sum(g.audio_track_id == audio_track.id for g in project.av_track_groups) == 1):
                project.av_track_groups.remove(group)
                project.audio_tracks.remove(audio_track)
                audio_tracks.pop(audio_track.id)
                continue
            if group is None:
                continue
        # Animated visual-only lanes do not own an empty audio lane. Existing
        # user audio/groups are preserved, including detached or muted lanes.
        # A dropped picture says "with its sound", a freeze frame or cut-out does not: both on one lane are
        # still a lane without sound (2026-12-23).
        if group is None and video_track.clips and all(
                not clip.audio_enabled or clip.asset_id in assets
                and is_frame_image(assets[clip.asset_id].canonical_source)
                and not _asset_has_audio(assets[clip.asset_id]) for clip in video_track.clips):
            continue
        # Detached audio owns its timing/content. Validation must not recreate,
        # trim or delete its clips when the former video changes.
        if group is not None and not group.linked:
            continue
        if audio_track is None:
            audio_id = _next_audio_track_id(project, video_index)
            audio_track = AudioTrack(
                id=audio_id,
                name=audio_id,
                linked_video_track_id=video_track.id,
                z_index=video_index - 1,
            )
            project.audio_tracks.append(audio_track)
            audio_tracks[audio_id] = audio_track
            if group is None:
                group = AVTrackGroup(
                    id=f"av-{video_track.id.lower()}-{audio_id.lower()}",
                    video_track_id=video_track.id,
                    audio_track_id=audio_id,
                    linked=True,
                )
                project.av_track_groups.append(group)
                group_by_video[video_track.id] = group
            else:
                group.audio_track_id = audio_id
        audio_track.linked_video_track_id = video_track.id
        existing_by_video = {
            clip.linked_video_clip_id: clip
            for clip in audio_track.clips
            if clip.linked_video_clip_id
        }
        video_clip_ids = {clip.id for clip in video_track.clips}
        audio_track.clips = [
            clip for clip in audio_track.clips
            if not clip.linked_video_clip_id or clip.linked_video_clip_id in video_clip_ids
        ]
        for video_clip in video_track.clips:
            if video_clip.id in detached_clip_ids:
                continue
            asset = assets.get(video_clip.asset_id)
            audio_clip = existing_by_video.get(video_clip.id)
            # A clip that is there follows its picture even when the film turned out to be silent: left as it
            # was, a cut kept it at the whole length of the film, twice.
            if audio_clip is None and (asset is None or not _asset_has_audio(asset)):
                continue
            if audio_clip is None and not video_clip.audio_enabled:
                # 2026-10-25: placed as picture only (or its sound was split
                # off). A clip whose audio was merely switched off keeps the
                # linked clip it already has.
                continue
            if audio_clip is None:
                # A source-monitor video-only insert explicitly owns no audio.
                # Existing muted components retain their edits and identity.
                if not video_clip.audio_enabled:
                    continue
                audio_clip = AudioClip(
                    id=f"audio-{video_clip.id}",
                    asset_id=video_clip.asset_id,
                    linked_video_clip_id=video_clip.id,
                    link_group_id=group.id,
                    # A fresh import plays the file's default stream.
                    stream_index=_primary_stream_of(asset),
                )
                audio_track.clips.append(audio_clip)
            if group.linked:
                audio_clip.asset_id = video_clip.asset_id
                audio_clip.source_in_ms = video_clip.source_in_ms
                audio_clip.source_out_ms = video_clip.source_out_ms
                audio_clip.timeline_in_ms = video_clip.timeline_in_ms
                audio_clip.timeline_out_ms = video_clip.timeline_out_ms
                audio_clip.playback_rate = video_clip.playback_rate
                audio_clip.link_group_id = group.id
        # enabled belongs to the user; validation must not unmute/reenable it.
        # So does a clip's stream: validation never picks another one.

    _sync_stream_lanes(project, assets)

    # Pure-audio assets receive a standalone compact lane and no fake video lane.
    # Allocation belongs to import/legacy hydration, not graph validation.
    # Otherwise deleting a track would recreate it from the retained asset.
    if not materialize_unreferenced_audio:return
    video_asset_ids = {clip.asset_id for track in project.video_tracks for clip in track.clips}
    audio_asset_ids = {clip.asset_id for track in project.audio_tracks for clip in track.clips}
    for asset in project.media_pool:
        if materialize_unreferenced_audio is not True and asset.asset_id not in materialize_unreferenced_audio:continue
        # Missing dimensions are unknown, not evidence of pure audio. A
        # metadata-less video import must not gain a duplicate standalone A.
        has_video = asset_has_video(asset)
        if not _asset_has_audio(asset) or asset.asset_id in video_asset_ids or asset.asset_id in audio_asset_ids:
            continue
        if has_video:
            continue
        # A pure-audio file with several streams gets one lane per stream;
        # only its default stream is audible at first.
        from ..media.audio_streams import asset_streams
        primary = _primary_stream_of(asset)
        ordinals = [primary] + [row["ordinal"] for row in asset_streams(asset) if row["ordinal"] != primary]
        for ordinal in ordinals:
            audio_id = _next_audio_track_id(project)
            track = AudioTrack(id=audio_id, name=audio_id, z_index=len(project.audio_tracks),
                               muted=ordinal != primary)
            if asset.duration_ms:
                track.clips.append(AudioClip(
                    id=f"audio-{asset.asset_id}" + (f"-a{ordinal}" if ordinal != primary else ""),
                    asset_id=asset.asset_id,
                    source_out_ms=asset.duration_ms,
                    timeline_out_ms=asset.duration_ms,
                    stream_index=ordinal,
                ))
            project.audio_tracks.append(track)


def _primary_stream_of(asset: MediaAsset | None) -> int:
    """Relative audio ordinal a fresh lane plays: the default stream, else 0."""
    from ..media.audio_streams import asset_streams, primary_ordinal
    streams = asset_streams(asset) if asset is not None else []
    return primary_ordinal(streams) if streams else 0


def stream_lane_tracks(project: SubtitleProject, video_track_id: str = "") -> list[AudioTrack]:
    """Lanes that follow a video track and play its sources' other streams."""
    return [track for track in project.audio_tracks
            if track.stream_ordinal >= 0
            and (not video_track_id or track.linked_video_track_id == video_track_id)]


def _sync_stream_lanes(project: SubtitleProject, assets: Mapping[str, MediaAsset]) -> None:
    """Follower lanes for the further audio streams of each video track's media.

    2026-10-24: a multi-track MP4/MKV used to show (and play, and recognize)
    only one stream. Each other stream gets its own lane under the video
    track's A lane, muted at first so playback and export sound as before.
    Lanes are created once per (source, video track): the source records it
    in ``audio_metadata["stream_lanes_for"]`` (part of undo snapshots), so a
    lane the user deletes is not recreated when the project is reopened.
    Clips mirror the video clips (trim, move, split, speed) like the linked
    A lane does; their gain and enabled state belong to the user.
    """
    from ..media.audio_streams import asset_streams
    video_ids = {track.id for track in project.video_tracks}
    project.audio_tracks = [
        track for track in project.audio_tracks
        if track.stream_ordinal < 0 or track.linked_video_track_id in video_ids
    ]
    groups = {g.video_track_id: g for g in project.av_track_groups if g.video_track_id}
    by_id = {track.id: track for track in project.audio_tracks}
    for video in project.video_tracks:
        group = groups.get(video.id)
        primary = by_id.get(group.audio_track_id) if group is not None else None
        played = {clip.linked_video_clip_id: clip.stream_index
                  for clip in (primary.clips if primary is not None else ())
                  if clip.linked_video_clip_id}
        lanes = {track.stream_ordinal: track for track in stream_lane_tracks(project, video.id)}
        # A picture-only clip (2026-10-25) has no sound on any lane.
        silent = {clip.id for clip in video.clips if not clip.audio_enabled and clip.id not in played}
        for clip in video.clips:
            asset = assets.get(clip.asset_id)
            streams = asset_streams(asset) if asset is not None else []
            if len(streams) < 2 or clip.id in silent:
                continue
            metadata = asset.audio_metadata
            done = [str(item) for item in metadata.get("stream_lanes_for") or [] if str(item)]
            if video.id in done:
                continue
            playing = played.get(clip.id, _primary_stream_of(asset))
            for row in streams:
                ordinal = int(row["ordinal"])
                if ordinal == playing or ordinal in lanes:
                    continue
                lane_id = _next_audio_track_id(project)
                lane = AudioTrack(id=lane_id, name=lane_id, muted=True,
                                  linked_video_track_id=video.id, stream_ordinal=ordinal)
                anchor = max([project.audio_tracks.index(t) for t in (primary, *lanes.values())
                              if t is not None and t in project.audio_tracks] or [len(project.audio_tracks) - 1])
                project.audio_tracks.insert(anchor + 1, lane)
                lane.z_index = anchor + 1
                lanes[ordinal] = lane
                by_id[lane_id] = lane
            metadata["stream_lanes_for"] = done + [video.id]
        for ordinal, lane in lanes.items():
            existing = {c.linked_video_clip_id: c for c in lane.clips if c.linked_video_clip_id}
            mirrored = []
            for clip in video.clips:
                asset = assets.get(clip.asset_id)
                if asset is None or not _asset_has_audio(asset):
                    continue
                # Disabling the primary component prevents A1 being created
                # again. An existing follower owns its own stream and gain.
                # A picture-only insertion still creates no audio anywhere.
                if clip.id in silent and clip.id not in existing:
                    continue
                if not any(row["ordinal"] == ordinal for row in asset_streams(asset)):
                    continue
                if played.get(clip.id, -1) == ordinal:
                    continue  # the A lane already plays this stream of the clip
                audio_clip = existing.get(clip.id) or AudioClip(
                    id=f"audio-{clip.id}-a{ordinal}", asset_id=clip.asset_id,
                    linked_video_clip_id=clip.id)
                audio_clip.asset_id = clip.asset_id
                audio_clip.stream_index = ordinal
                audio_clip.source_in_ms = clip.source_in_ms
                audio_clip.source_out_ms = clip.source_out_ms
                audio_clip.timeline_in_ms = clip.timeline_in_ms
                audio_clip.timeline_out_ms = clip.timeline_out_ms
                audio_clip.playback_rate = clip.playback_rate
                audio_clip.link_group_id = ""
                mirrored.append(audio_clip)
            lane.clips = mirrored


def sync_linked_av_contract(project: SubtitleProject, *, materialize_unreferenced_audio=False) -> None:
    """Public mutation boundary used by media commands and timeline edits."""

    _ensure_linked_av_contract(project, materialize_unreferenced_audio=materialize_unreferenced_audio)


def _set_asset_probe_metadata(target: MediaAsset, identity: Mapping[str, Any]) -> None:
    previous = _mapping(target.video_metadata)
    target.video_metadata = {
        "has_video": bool(identity.get("has_video")),
        "codec": str(identity.get("video_codec") or ""),
        "width": max(0, int(identity.get("width", 0) or 0)),
        "height": max(0, int(identity.get("height", 0) or 0)),
        "fps": max(0.0, float(identity.get("fps", 0.0) or 0.0)),
        "timebase": str(identity.get("video_timebase") or identity.get("timebase") or ""),
        "rotation": int(identity.get("rotation", 0) or 0),
        "start_time_ms": float(identity.get("video_start_ms", 0.0) or 0.0),
        "first_pts_ms": float(identity.get("video_first_pts_ms", 0.0) or 0.0),
        "best_effort_timestamp_ms": float(identity.get("video_best_effort_timestamp_ms", 0.0) or 0.0),
        "source_start_ms": float(identity.get("source_start_ms", identity.get("container_start_ms", identity.get("format_start_ms", 0.0))) or 0.0),
    }
    curve = previous.get("continuous_retime")
    if isinstance(curve, dict) and curve.get("fingerprint") and curve["fingerprint"] == identity.get("fingerprint"):
        target.video_metadata["continuous_retime"] = curve
    if "puppet" in previous and all(previous.get(side) == target.video_metadata[side] for side in ("width", "height")):
        target.video_metadata["puppet"] = previous["puppet"]      # the same still: it keeps the size of its picture
    previous_audio = _mapping(target.audio_metadata)
    target.audio_metadata = {
        "has_audio": bool(identity.get("has_audio")),
        "codec": str(identity.get("audio_codec") or ""),
        "sample_rate": max(0, int(identity.get("sample_rate", 0) or 0)),
        "channels": max(0, int(identity.get("channels", 0) or 0)),
        "timebase": str(identity.get("audio_timebase") or identity.get("timebase") or ""),
        "stream_index": max(0, int(identity.get("audio_stream_index", 0) or 0)),
        "audio_stream_index": max(0, int(identity.get("audio_stream_index", 0) or 0)),
        "start_time_ms": float(identity.get("audio_start_ms", 0.0) or 0.0),
        "first_pts_ms": float(identity.get("audio_first_pts_ms", 0.0) or 0.0),
        "best_effort_timestamp_ms": float(identity.get("audio_best_effort_timestamp_ms", 0.0) or 0.0),
        "sample_timeline_origin_ms": float(identity.get("sample_timeline_origin_ms", identity.get("audio_start_ms", 0.0)) or 0.0),
        "source_start_ms": float(identity.get("source_start_ms", identity.get("container_start_ms", identity.get("format_start_ms", 0.0))) or 0.0),
    }
    from ..media.audio_streams import normalize_streams
    streams = normalize_streams(identity.get("audio_streams"))
    if streams or "audio_streams" in identity:
        target.audio_metadata["streams"] = streams
    elif previous_audio.get("streams"):
        target.audio_metadata["streams"] = normalize_streams(previous_audio.get("streams"))
    if previous_audio.get("stream_lanes_for"):
        # Lanes already made for this source stay as the user left them.
        target.audio_metadata["stream_lanes_for"] = list(previous_audio["stream_lanes_for"])


def media_time_mapping(identity: Mapping[str, Any], duration_ms: int) -> dict:
    return {
        "container_start_ms": float(identity.get("container_start_ms", identity.get("format_start_ms", 0.0)) or 0.0),
        "source_start_ms": float(identity.get("source_start_ms", identity.get("container_start_ms", identity.get("format_start_ms", 0.0))) or 0.0),
        "video_start_ms": float(identity.get("video_start_ms", 0.0) or 0.0),
        "audio_start_ms": float(identity.get("audio_start_ms", 0.0) or 0.0),
        "duration_ms": int(duration_ms or 0),
        "video_timebase": str(identity.get("video_timebase") or identity.get("timebase") or ""),
        "audio_timebase": str(identity.get("audio_timebase") or identity.get("timebase") or ""),
        "sample_rate": int(identity.get("sample_rate", 0) or 0),
        "sample_timeline_origin_ms": float(identity.get("sample_timeline_origin_ms", identity.get("audio_start_ms", 0.0)) or 0.0),
    }


def _real_place(path):
    try:
        return os.path.normcase(str(Path(path).expanduser().resolve())) if str(path or '').strip() else ''
    except (OSError, ValueError, RuntimeError):
        return ''


def hydrate_media_contract(
    project: SubtitleProject,
    identity: Mapping[str, Any],
    *,
    source_path: str | os.PathLike[str] | None = None,
    asset_id: str = "",
) -> MediaAsset:
    """Apply one probe snapshot to StudioMedia, MediaAsset, clips and linked audio lanes."""

    supplied = source_path or identity.get("source_path") or identity.get("path") or project.media.path
    source = str(Path(supplied).expanduser())
    target = next((asset for asset in project.media_pool if asset.asset_id == asset_id), None) if asset_id else None
    if target is None:
        normalized = _normalized_media_source(source)
        target = next(
            (asset for asset in project.media_pool if _normalized_media_source(asset.canonical_source) == normalized),
            None,
        )
    if (target is not None and os.path.isabs(source)
            and _normalized_media_source(target.canonical_source) == _normalized_media_source(source)):
        # Publishing a worker's answer for the same absolute project path
        # must not resolve the drive again on the GUI thread.
        source = target.canonical_source
    else:
        source = str(Path(source).resolve())
        if target is None:
            target = next((asset for asset in project.media_pool
                           if _real_place(asset.canonical_source) == os.path.normcase(source)), None)
        if target is not None and _real_place(target.canonical_source) == os.path.normcase(source):
            # A moved folder behind a link keeps the name used by edits and word receipts.
            source = target.canonical_source
    if target is None:
        seed = str(identity.get("fingerprint") or source)
        target = MediaAsset(
            asset_id="asset-" + hashlib.sha1(seed.encode("utf-8", "replace")).hexdigest()[:12],
            canonical_source=source,
        )
        project.media_pool.append(target)
    duration_ms = max(0, int(identity.get("duration_ms", 0) or 0))
    target.canonical_source = source
    target.display_name = Path(source).name
    target.fingerprint = str(identity.get("fingerprint") or target.fingerprint)
    target.duration_ms = duration_ms or target.duration_ms
    _set_asset_probe_metadata(target, identity)
    project.studio_state["media_time_mapping"] = media_time_mapping(identity, target.duration_ms)
    target.offline = False
    target.relink_state = "relinked" if target.fingerprint else "linked"

    primary = _primary_media_asset(project)
    probed_ms = 0
    if primary is None or primary.asset_id == target.asset_id or _normalized_media_source(project.media.path) == _normalized_media_source(source):
        probed_ms = duration_ms
        project.media.path = source
        project.media.display_name = Path(source).name
        project.media.duration_ms = target.duration_ms
        project.media.fingerprint = target.fingerprint
        project.media.width, project.media.height = film_size(target.video_metadata)
    _repair_primary_media_contract(project, probed_ms=probed_ms)
    # Re-probing an existing asset must not restore a deliberately deleted lane.
    _ensure_linked_av_contract(project)
    return target


@dataclass
class SubtitleProject:
    media: StudioMedia
    media_pool: list[MediaAsset] = field(default_factory=list)
    video_tracks: list[VideoTrack] = field(default_factory=list)
    audio_tracks: list[AudioTrack] = field(default_factory=list)
    av_track_groups: list[AVTrackGroup] = field(default_factory=list)
    cues: list[StudioCue] = field(default_factory=list)
    speakers: list[StudioSpeaker] = field(default_factory=list)
    styles: list[SubtitleStyle] = field(default_factory=lambda: [default_style()])
    effects: dict[str, Any] = field(default_factory=default_effects)
    style_recipes: dict[str, Any] = field(default_factory=dict)
    generation_metadata: dict[str, Any] = field(default_factory=dict)
    asr_evidence: dict[str, Any] = field(default_factory=dict)
    glossary_ids: list[str] = field(default_factory=list)
    edit_history: list[dict[str, Any]] = field(default_factory=list)
    render_settings: dict[str, Any] = field(default_factory=dict)
    report_path: str = ""
    original_outputs: dict[str, str] = field(default_factory=dict)
    studio_state: dict[str, Any] = field(default_factory=dict)
    edit_sequence: dict[str, Any] = field(default_factory=dict)
    project_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    schema_version: int = PROJECT_SCHEMA_VERSION

    def __getattribute__(self,name):
        if name == 'asr_evidence':
            state = object.__getattribute__(self,'__dict__')
            ref = state.get('_external_asr')
            if ref:
                from .recognition_evidence_store import read_or_recover, read_field, evidence_folder
                source = state.get('_attachment_source')
                if source is not None and evidence_folder(source, ref[1]) == ref[0]:
                    state[name] = read_or_recover(source, self.project_id, 'asr_evidence', ref[1])
                else:
                    state[name] = read_field(*ref)
                state.pop('_external_asr',None)
                state.pop('_attachment_source',None)
        return object.__getattribute__(self,name)

    def __getattr__(self, name):
        if name in ('cues', 'studio_state', 'generation_metadata'):
            root = vars(self).get('_caption_revision')
            if root is not None:
                # A legacy caller gets an owned, editable schema value. Future
                # commands see the borrowed field and rebase from its edits.
                value = root.field(name, lazy=True)
                if name == 'studio_state' and vars(self).get('_caption_view_state'):
                    view = vars(self)['_caption_view_state']
                    value.update(marshal.loads(view))
                    owner = vars(self).get('_formal_owner')
                    if owner is None or owner.legacy:
                        vars(self).pop('_caption_view_state', None)
                vars(self)[name] = value
                return value
        raise AttributeError(name)

    def __setattr__(self, name: str, value: Any) -> None:
        """Invalidate only the runtime sequence on an external schema replace.

        Normal persistence uses a guard so serializing the canonical runtime
        does not tear down its indexes.  This keeps direct compatibility
        assignments (older tests/importers) correct without polling/comparing a
        full dict on every read.
        """
        if name=='asr_evidence':
            vars(self).pop('_external_asr',None)
            vars(self).pop('_attachment_source',None)

        if name == "edit_sequence" and not bool(
            getattr(self, "_persisting_edit_sequence", False)
        ):
            self.__dict__.pop("_edit_sequence_runtime", None)
            state = self.__dict__.get("_studio_state_runtime")
            if state is not None:
                state._sequence_runtime = None
        object.__setattr__(self, name, value)

    def validate(self, *, owned: bool = False, _validated_cues=None) -> None:
        """Normalize the persisted schema in place.

        JSON fields are deep-copied so the project never shares them with a
        caller; ``owned`` skips that for data nothing else holds (2026-10-22:
        the copies were 2.4 s of every open and formal save on 2090 cues).
        """
        if int(self.schema_version) != PROJECT_SCHEMA_VERSION:
            raise ProjectValidationError(
                f"unsupported project schema_version {self.schema_version}"
            )
        initialize_tracks = not self.video_tracks and not self.audio_tracks and not _mapping(self.edit_sequence, owned=True).get('empty_timeline',False)
        self.project_id = _clean_id(self.project_id, "project_id")
        self.media.validate()
        if not self.media_pool and (self.media.path or self.media.duration_ms):
            self.media_pool = [MediaAsset.from_legacy(self.media)]
        asset_ids: set[str] = set()
        for asset in self.media_pool:
            asset.validate()
            if asset.asset_id in asset_ids:
                raise ProjectValidationError(f"duplicate media asset id {asset.asset_id}")
            asset_ids.add(asset.asset_id)
        if not self.video_tracks and self.media_pool and not _mapping(self.edit_sequence, owned=True).get('empty_timeline',False):
            asset = self.media_pool[0]
            clip_id = "clip-" + hashlib.sha1(asset.asset_id.encode("utf-8")).hexdigest()[:12]
            self.video_tracks = [VideoTrack(
                id="V1",
                name="V1",
                clips=[VideoClip(
                    id=clip_id,
                    asset_id=asset.asset_id,
                    source_in_ms=0,
                    source_out_ms=asset.duration_ms,
                    timeline_in_ms=0,
                    timeline_out_ms=asset.duration_ms,
                )],
                locked=flag(
                    _mapping(self.edit_sequence, owned=True).get("video_track_locked"),
                    default=bool(_mapping(self.edit_sequence, owned=True).get("segments"))),
                z_index=0,
            )]
        track_ids: set[str] = set()
        clip_ids: set[str] = set()
        for index, track in enumerate(self.video_tracks):
            track.validate()
            if track.id in track_ids:
                raise ProjectValidationError(f"duplicate video track id {track.id}")
            track_ids.add(track.id)
            track.z_index = index if track.z_index < 0 else track.z_index
            for clip in track.clips:
                if clip.id in clip_ids:
                    raise ProjectValidationError(f"duplicate video clip id {clip.id}")
                if clip.asset_id not in asset_ids:
                    raise ProjectValidationError(
                        f"video clip {clip.id} references missing asset {clip.asset_id}"
                    )
                clip_ids.add(clip.id)
        _repair_primary_media_contract(self)
        _ensure_linked_av_contract(self, materialize_unreferenced_audio=initialize_tracks)
        audio_track_ids: set[str] = set()
        audio_clip_ids: set[str] = set()
        for index, track in enumerate(self.audio_tracks):
            track.validate()
            if track.id in audio_track_ids:
                raise ProjectValidationError(f"duplicate audio track id {track.id}")
            audio_track_ids.add(track.id)
            track.z_index = index if track.z_index < 0 else track.z_index
            for clip in track.clips:
                if clip.id in audio_clip_ids:
                    raise ProjectValidationError(f"duplicate audio clip id {clip.id}")
                if clip.asset_id not in asset_ids:
                    raise ProjectValidationError(
                        f"audio clip {clip.id} references missing asset {clip.asset_id}"
                    )
                audio_clip_ids.add(clip.id)
        group_ids: set[str] = set()
        for group in self.av_track_groups:
            group.validate()
            if group.id in group_ids:
                raise ProjectValidationError(f"duplicate AV track group id {group.id}")
            if group.video_track_id and group.video_track_id not in track_ids:
                raise ProjectValidationError(
                    f"AV track group {group.id} references missing video track {group.video_track_id}"
                )
            if group.audio_track_id not in audio_track_ids:
                raise ProjectValidationError(
                    f"AV track group {group.id} references missing audio track {group.audio_track_id}"
                )
            group_ids.add(group.id)
        self.created_at = str(self.created_at or _utc_now())
        self.updated_at = str(self.updated_at or self.created_at)
        self.report_path = str(self.report_path or "")
        self.glossary_ids = _string_list(self.glossary_ids)
        self.effects = _mapping(self.effects, owned=owned)
        self.style_recipes = _mapping(self.style_recipes, owned=owned)
        self.generation_metadata = _mapping(self.generation_metadata, owned=owned)
        from ..recognition.language_decision import migrate_project
        migrate_project(self)
        self.asr_evidence = _mapping(self.asr_evidence, owned=owned)
        self.render_settings = _mapping(self.render_settings, owned=owned)
        self.original_outputs = {
            str(key): str(value)
            for key, value in _mapping(self.original_outputs, owned=owned).items()
            if str(key).strip() and str(value).strip()
        }
        self.studio_state = _mapping(self.studio_state, owned=owned)
        # Validation normalizes the persisted schema but is not an external
        # replacement of canonical runtime state.
        object.__setattr__(self, "edit_sequence", _mapping(self.edit_sequence, owned=owned))
        self.edit_history = [
            _mapping(item, owned=owned) for item in self.edit_history if isinstance(item, Mapping)
        ]

        seen_cues: set[str] = set()
        for cue in (() if self.cues is _validated_cues else self.cues):
            cue.validate(owned=owned)
            if cue.id in seen_cues:
                raise ProjectValidationError(f"duplicate cue id {cue.id}")
            seen_cues.add(cue.id)

        seen_speakers: set[str] = set()
        for speaker in self.speakers:
            speaker.validate()
            if speaker.id in seen_speakers:
                raise ProjectValidationError(f"duplicate speaker id {speaker.id}")
            seen_speakers.add(speaker.id)

        from .speaker_names import ensure_speaker_names
        from .unified_document import attached
        if attached(self) is None:              # an open project gets its names in the step that brings the speaker
            ensure_speaker_names(self)

        seen_styles: set[str] = set()
        for style in self.styles:
            style.validate()
            if style.id in seen_styles:
                raise ProjectValidationError(f"duplicate style id {style.id}")
            seen_styles.add(style.id)
        if "default" not in seen_styles:
            # Apply the same installed-face migration as a subsequent reload.
            # The first persisted anchor must already contain this exact identity.
            fallback = default_style()
            fallback.validate()
            self.styles.insert(0, fallback)

        # Recipes remain a renderer-neutral, JSON-only boundary. Validate on
        # every load/save so generated code can never enter the project core.
        if self.style_recipes:
            from ..caption_style.style_recipe import StyleRecipe, StyleRecipeValidationError

            normalized_recipes: dict[str, Any] = {}
            for recipe_id, payload in self.style_recipes.items():
                clean_id = _clean_id(recipe_id, "style_recipe.id")
                try:
                    normalized_recipes[clean_id] = StyleRecipe.from_dict(payload).to_dict()
                except StyleRecipeValidationError as exc:
                    raise ProjectValidationError(f"invalid style recipe {clean_id}: {exc}") from exc
            self.style_recipes = normalized_recipes

    def hidden_speaker_ids(self) -> frozenset[str]:
        """被使用者隐藏的说话人（成片/导出/高保真预览排除；编辑器保留）。"""
        return frozenset(
            speaker.id for speaker in self.speakers if speaker.hidden
        )

    def visible_cues(self) -> list["StudioCue"]:
        from ..subtitle_rules.display_continuity import visible_display_cues
        return visible_display_cues(self)

    def to_dict(self) -> dict[str, Any]:
        from ..timeline.studio_edit_sequence import persist_sequence

        # ``to_dict`` is an explicit persistence/snapshot boundary.  Getters
        # never perform this runtime -> schema synchronization.
        persist_sequence(self)
        self.validate()
        payload = asdict(self)
        # QC metrics are deterministic and can be rebuilt. P22 projects may
        # still contain this transient cache; do not keep growing project files.
        state = payload.get("studio_state", {})
        if isinstance(state, dict):
            state.pop("review_risks", None)
            _write_out_journal(payload)
        # Ordinary lanes are written exactly as before, so projects without
        # multi-track sources keep opening in earlier builds.
        payload["audio_tracks"] = [audio_track_payload(track) for track in self.audio_tracks]
        # Same for speakers: name styling is written only when it is set, and for
        # style fields added after 1.3.1.
        drop_unset_speaker_name_styles(payload)
        drop_unset_style_fields(payload)
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any], *, owned: bool = False, _validated_cues=None) -> "SubtitleProject":
        """``owned``: nothing else holds ``payload`` (fresh parse or thaw), so
        its JSON fields are used as they are instead of deep-copied twice."""
        if isinstance(payload, Mapping) and payload.get('_render_snapshot_only'):
            raise ProjectValidationError('渲染快照不能作为正式工程打开')
        if not isinstance(payload, Mapping):
            raise ProjectValidationError("project root must be a JSON object")
        schema_version = int(payload.get("schema_version", 0) or 0)
        if schema_version != PROJECT_SCHEMA_VERSION:
            raise ProjectValidationError(
                f"unsupported project schema_version {schema_version}"
            )
        media_payload = payload.get("media")
        if not isinstance(media_payload, Mapping):
            raise ProjectValidationError("project media must be a JSON object")
        edit_sequence = _mapping(payload.get("edit_sequence"), owned=owned)
        if (not edit_sequence and "video_tracks" not in payload
                and media_payload.get("path") and payload.get("cues")):
            # A saved caption-only recording from before the track graph
            # used a protected identity video. New project objects still
            # start unlocked and a persisted track graph keeps its own lock.
            edit_sequence["video_track_locked"] = True
        project = cls(
            media=StudioMedia(**dict(media_payload)),
            media_pool=[
                MediaAsset(**dict(item))
                for item in payload.get("media_pool", [])
                if isinstance(item, Mapping)
            ],
            video_tracks=[
                VideoTrack(
                    **{
                        **dict(item),
                        "clips": [
                            VideoClip(
                                **{
                                    **dict(clip),
                                    "transform": VideoTransform(
                                        **dict(clip.get("transform", {}))
                                    ),
                                }
                            )
                            for clip in item.get("clips", [])
                            if isinstance(clip, Mapping)
                        ],
                    }
                )
                for item in payload.get("video_tracks", [])
                if isinstance(item, Mapping)
            ],
            audio_tracks=[
                AudioTrack(
                    **{
                        **dict(item),
                        "clips": [
                            AudioClip(**dict(clip))
                            for clip in item.get("clips", [])
                            if isinstance(clip, Mapping)
                        ],
                    }
                )
                for item in payload.get("audio_tracks", [])
                if isinstance(item, Mapping)
            ],
            av_track_groups=[
                AVTrackGroup(**dict(item))
                for item in payload.get("av_track_groups", [])
                if isinstance(item, Mapping)
            ],
            cues=[StudioCue(**dict(item)) for item in payload.get("cues", [])],
            speakers=[StudioSpeaker(**dict(item)) for item in payload.get("speakers", [])],
            styles=[SubtitleStyle(**dict(item)) for item in payload.get("styles", [])],
            effects=_mapping(payload.get("effects"), owned=owned),
            style_recipes=_mapping(payload.get("style_recipes"), owned=owned),
            generation_metadata=_mapping(payload.get("generation_metadata"), owned=owned),
            asr_evidence=_mapping(payload.get("asr_evidence"), owned=owned),
            glossary_ids=_string_list(payload.get("glossary_ids")),
            edit_history=list(payload.get("edit_history", [])),
            render_settings=_mapping(payload.get("render_settings"), owned=owned),
            report_path=str(payload.get("report_path") or ""),
            original_outputs=_mapping(payload.get("original_outputs"), owned=owned),
            studio_state=_mapping(payload.get("studio_state"), owned=owned),
            edit_sequence=edit_sequence,
            project_id=str(payload.get("project_id") or ""),
            created_at=str(payload.get("created_at") or ""),
            updated_at=str(payload.get("updated_at") or ""),
            schema_version=schema_version,
        )
        if _validated_cues is None:
            project.validate(owned=owned)
        else:
            project.cues = _validated_cues
            project.validate(owned=owned, _validated_cues=_validated_cues)
        from ..timeline.studio_edit_sequence import ensure_edit_sequence

        ensure_edit_sequence(project)
        return project


def studio_data_root(base: str | os.PathLike[str] | None = None) -> Path:
    if base is not None:
        root = Path(base)
    else:
        from ..runtime_paths import user_data_root
        return user_data_root() / STUDIO_DATA_DIRNAME
    return root / "2ByteASR" / STUDIO_DATA_DIRNAME


def speaker_track_preference() -> int | None:
    """「默认独立字幕轨」 (studio preference ``speaker_main_tracks``), or None."""
    from ..recognition.speaker_roles import CAP_CHOICES
    try:
        payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
        value = int((payload.get("studio_preferences") or {}).get("speaker_main_tracks") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    return value if value in CAP_CHOICES else None


def studio_settings_path(base: str | os.PathLike[str] | None = None) -> Path:
    return studio_data_root(base) / "settings.json"


LIBRARY_INDEX_VERSION = 2
_LIBRARY_INDEX_LOCK = threading.RLock()
_LIBRARY_INDEX_SUMMARY_KEYS = (
    "summary_version", "project_id", "name", "name_origin", "name_custom", "cue_count", "duration_ms", "source_media",
    "created_at", "updated_at", "width", "height", "cover_path", "cover_mtime_ns", "cover_size",
)


def library_index_path(base: str | os.PathLike[str] | None = None) -> Path:
    """Persistent Library summary index; keyed by resolved project path.

    Sits next to the Studio settings file so tests/settings redirection
    (studio_settings_path monkeypatching) isolates the index with them.
    """
    if base is not None:
        return Path(base) / "library-index.json"
    return studio_settings_path().parent / "library-index.json"


def load_library_index(base: str | os.PathLike[str] | None = None, *, diagnostics: list[str] | None = None) -> dict[str, dict[str, object]]:
    path = library_index_path(base)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as exc:
        if diagnostics is not None:
            diagnostics.append(f"工程索引读取失败：{path}（{exc}）；保留原索引，只读扫描工程。")
        return {}
    if not isinstance(payload, dict) or payload.get("version") != LIBRARY_INDEX_VERSION:
        if diagnostics is not None:
            diagnostics.append(f'工程索引版本或格式无效：{path}；保留原索引，只读扫描工程。')
        return {}
    entries = payload.get("projects")
    if not isinstance(entries, dict):
        if diagnostics is not None:
            diagnostics.append(f'工程索引条目格式无效：{path}；保留原索引，只读扫描工程。')
        return {}
    return {str(key): dict(value) for key, value in entries.items() if isinstance(value, dict)}


def save_library_index(
    index: Mapping[str, dict[str, object]],
    base: str | os.PathLike[str] | None = None,
) -> None:
    """Atomically persist the Library index; corruption-safe on failure."""
    payload = {
        "version": LIBRARY_INDEX_VERSION,
        "projects": dict(index),
    }
    try:
        _atomic_json_write(library_index_path(base), payload)
    except OSError:
        pass


def library_index_entry_stale(entry: Mapping[str, object] | None, stat: os.stat_result | None) -> bool:
    """True when the cached summary cannot represent the on-disk project."""
    if not isinstance(entry, dict) or stat is None:
        return True
    return (
        int(entry.get("mtime_ns", -1)) != int(stat.st_mtime_ns)
        or int(entry.get("size", -1)) != int(stat.st_size)
    )


def require_private_output(path: Path) -> Path:
    """No project mutation outside this trial, including through directory junctions."""
    if studio_mode.isolated():
        home = Path(os.environ.get("TWOBYTE_UNIFIED_HOME", ""))
        if (not home.is_absolute() or home.resolve() != home
                or not (home / f"roots-{os.getpid()}.json").is_file()
                or not path.is_absolute() or not path.is_relative_to(home)
                or path == home or path.resolve() != path):
            raise PermissionError("隔离试用只能修改本次试用目录中的工程。请从打开工程导入副本。")
    return path


def project_library_root(base: str | os.PathLike[str] | None = None) -> Path:
    """Writable app-owned project library; never defaults to the Desktop."""
    if base is not None:
        return require_private_output(Path(base) / PROJECT_LIBRARY_DIRNAME)
    # Explicit preferences and the default share the same user-data boundary.
    try:
        configured = studio_settings_path()
        if configured.is_file():
            payload = json.loads(configured.read_text(encoding="utf-8"))
            custom_root = str(payload.get("project_root") or "").strip() if isinstance(payload, dict) else ""
            if custom_root:
                try:
                    return require_private_output(Path(custom_root).expanduser())
                except PermissionError:
                    # Previously saved preferences may predate profile isolation.
                    # Never enumerate that library or change the saved preference here.
                    pass
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        raise OSError(f"工程库设置读取失败：{configured}（{exc}）；未切换到空目录。") from exc
    from ..runtime_paths import user_data_root
    return require_private_output(user_data_root() / PROJECT_LIBRARY_DIRNAME)


def canonical_project_path(media_path: str | os.PathLike[str]) -> Path:
    """Return the single project-library path for a source media file."""
    media = Path(media_path)
    from .project_paths import legacy_stem, internal_project_path
    safe_name = legacy_stem(media.stem)
    legacy = project_library_root() / safe_name / f"{safe_name}{PROJECT_SUFFIX}"
    if legacy.is_file():
        return legacy
    return internal_project_path(project_library_root(), os.path.normcase(str(media.resolve())), kind='media')


def trim_recent_projects(records: list, limit: int) -> list:
    """The recent list with at most ``limit`` ordinary entries, in the same order.

    The library folder is scanned, so its projects may leave this list. Nothing
    else remembers a project kept outside it: those stay until the user removes
    them, and so do pinned ones. Neither uses up the limit. No project path is
    looked up on disk (it may be on an offline drive).
    """
    if len(records) <= limit:
        return list(records)
    def key(path):
        return os.path.normcase(str(path)).rstrip("\\/") + os.sep
    try:
        from .project_paths import library_roots
        roots = tuple(key(root) for root in library_roots(project_library_root()))
    except OSError:
        return list(records)       # where the library is cannot be told now: drop nothing
    kept, ordinary = [], 0
    for item in records:
        pinned = isinstance(item, dict) and bool(item.get("pinned"))
        path = str(item.get("path", "") if isinstance(item, dict) else item)
        if not pinned and (not path or os.path.normcase(os.path.abspath(path)).startswith(roots)):
            ordinary += 1
            if ordinary > limit:
                continue
        kept.append(item)
    return kept


def forget_outside_index_entries() -> None:
    """After the user cleared the recent list: the index must not bring outside projects back.

    A damaged index reads as empty here and is left as it is.
    """
    with _LIBRARY_INDEX_LOCK:
        index = load_library_index()
        outside = trim_recent_projects(list(index), 0)
        if outside:
            for path in outside:
                index.pop(path, None)
            save_library_index(index)


def register_recent_project(
    path: str | os.PathLike[str],
    *,
    source_media: str = "",
    cue_count: int = 0,
    name: str = "",
    name_origin: Mapping[str, Any] | None = None,
) -> None:
    """Register a canonical project without moving or rewriting old projects."""
    require_private_output(Path(path))
    target = Path(path).resolve()
    settings = studio_settings_path()
    from ..storage.studio_settings import update_settings

    def mutate(payload):
        records = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        pinned = any(isinstance(item, dict) and item.get("pinned") and str(item.get("path", "")) == str(target)
                     for item in records)
        records = [item for item in records if isinstance(item, dict) and str(item.get("path", "")) != str(target)]
        record = {
            "path": str(target),
            "name": str(name or (Path(source_media).stem if source_media else target.stem)),
            "cue_count": int(cue_count),
            "source_media": str(source_media or ""),
        }
        if name_origin:
            record["name_origin"] = dict(name_origin)
        if pinned:
            record["pinned"] = True
        # 2026-12-08: the cover written with the project is in the index from the
        # start, so the library and Home show it without a later backfill.
        from .project_cover import canonical_cover
        cover = canonical_cover(target)
        if cover.is_file():
            record["cover_path"] = str(cover)
        records.insert(0, record)
        payload["recent_projects"] = trim_recent_projects(records, 18)

    update_settings(settings, mutate, required=False)


def adopt_recent_project_result(original: str | os.PathLike[str], result: str | os.PathLike[str],
                                *, cue_count: int) -> None:
    """One library entry after a result was written back into its source project.

    The source project keeps its own record (name, cover, times) with the new
    caption count and moves to the front; the independent result's record goes.
    """
    def same(left, right):
        return os.path.normcase(os.path.abspath(str(left))) == os.path.normcase(os.path.abspath(str(right)))
    settings = studio_settings_path()
    from ..storage.studio_settings import update_settings

    def mutate(payload):
        records = [item for item in payload.get("recent_projects", []) if isinstance(item, dict)]
        kept = next((item for item in records if same(item.get("path", ""), original)), None)
        dropped = next((item for item in records if same(item.get("path", ""), result)), None)
        if kept is None:
            target = Path(original).resolve()
            kept = {"path": str(target), "name": target.stem,
                    "source_media": str((dropped or {}).get("source_media") or "")}
        kept["cue_count"] = int(cue_count)
        from .project_cover import canonical_cover
        cover = canonical_cover(original)
        if cover.is_file():
            kept["cover_path"] = str(cover)
        others = [item for item in records if item is not kept and item is not dropped]
        payload["recent_projects"] = trim_recent_projects([kept, *others], 18)

    update_settings(settings, mutate, required=False)


def legacy_project_library_root() -> Path:
    return Path.home() / "Desktop" / PROJECT_ARCHIVE_DIRNAME


def project_archive_path(
    output_path: str | os.PathLike[str],
    media_path: str | os.PathLike[str] = "",
) -> Path:
    """Return the user-visible archive path for a recognition project."""
    output = Path(output_path)
    raw_name = Path(media_path).stem if media_path else output.stem
    safe_name = "".join("_" if char in '<>:"/\\|?*' else char for char in raw_name).strip(" .")
    safe_name = safe_name or "Subtitle Project"
    # Preserve explicit non-Desktop output paths for backwards compatibility;
    # Desktop-created projects move into the app-owned library instead.
    if output.parent.name.casefold() == "desktop" or os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
        project_dir = project_library_root() / safe_name
    else:
        project_dir = output.parent / PROJECT_ARCHIVE_DIRNAME / safe_name
    for child in ("subtitles", "reports", "source", "autosave", "cache", "preview", "backup", "renders", "exports"):
        require_private_output(project_dir / child).mkdir(parents=True, exist_ok=True)
    return project_dir / f"{safe_name}{PROJECT_SUFFIX}"


def waveform_cache_root(base: str | os.PathLike[str] | None = None) -> Path:
    return studio_data_root(base) / "waveform-cache"


def _atomic_json_write(path: Path, payload: Mapping[str, Any], *, compact: bool = False,
                       cooperative: bool = False) -> None:
    require_private_output(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    from ..storage.temporary_file import beside
    descriptor, temporary_name = beside(path)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n", errors="whole-characters") as stream:
            if compact and cooperative:
                # The detached proofreading writer must let the GUI run while
                # large receipts are encoded. The one-shot C encoder holds
                # the process GIL for the entire document.
                encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                for piece in encoder.iterencode(payload):
                    stream.write(piece)
            elif compact:
                # The C encoder avoids a long Python iterator competing with
                # GUI actions during frequent proofreading saves. Same JSON
                # values, atomic publication and fsync; whitespace only differs.
                stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            else:
                json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        _publish_json(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _atomic_json_blob_write(path: Path, content: str | Iterable[str | bytes], *, verify_target=None,
                            independent_previous=False) -> dict[str, float]:
    """Atomically persist pre-serialized JSON and expose the durability phases.

    ``content`` may be string pieces; they are written one by one.
    """

    import time

    require_private_output(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    from ..storage.temporary_file import beside
    descriptor, temporary_name = beside(path)
    temporary = Path(temporary_name)
    write_started = time.perf_counter()
    fsync_ms = 0.0
    from ..diagnostics.save_trace import phase
    try:
        with os.fdopen(descriptor, "wb") as stream:
            with phase('file.temp_write_flush'):
                if isinstance(content, str):
                    stream.write(content.encode("utf-8", "whole-characters"))
                else:
                    for piece in content:
                        stream.write(piece if isinstance(piece, bytes) else piece.encode("utf-8", "whole-characters"))
                stream.flush()
                bytes_written = stream.tell()
            fsync_started = time.perf_counter()
            with phase('file.fsync'):
                os.fsync(stream.fileno())
            fsync_ms = (time.perf_counter() - fsync_started) * 1000.0
        with phase('file.atomic_replace'):
            if (isinstance(content, list) and len(content) == 1 and isinstance(content[0], bytes)
                    and content[0].startswith(b'2BYTES01') and temporary.read_bytes() != content[0]):
                raise OSError('Studio 工程写入校验失败，原文件未替换')
            if verify_target is not None:
                verify_target()
            backup_ms = (_publish_json(temporary, path, independent_previous=True) if independent_previous
                         else _publish_json(temporary, path))
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return {
        "persist_ms": (time.perf_counter() - write_started) * 1000.0,
        "fsync_ms": fsync_ms,
        "bytes_written": bytes_written,
        "backup_ms": backup_ms,
    }


def project_backup_path(path: str | os.PathLike[str]) -> Path:
    project_path = require_private_output(Path(path))
    archive_backup = project_path.parent / "backup"
    if archive_backup.is_dir():
        return require_private_output(archive_backup / f"{project_path.stem}.previous{project_path.suffix}")
    return require_private_output(project_path.with_suffix(project_path.suffix + ".bak"))


from ..diagnostics.studio_events import project_io


# 2026-12-10 puppets, 2026-12-11 paint layers: a clip names its documents by sha (puppet/clip_binding.py,
# timeline/content_paint.py). A save copies them next to the project, an open copies a project's into the
# library. The module that does it is imported only for a project that has such a clip.
# 2026-12-23 code clips: named by their record in studio_state (timeline/code_clips.py), not by the clip.
_CLIP_DOCUMENTS = {
    # word an undo step about one has, library folder (of studio_data_root), folder next to the project, module
    "puppet": ("puppet", "puppet-docs", "puppets", "twobyteasr.puppet.project_io"),
    "paint": ("tb-paint", "paint-strokes", "paints", "twobyteasr.playback.paint_store"),
    "code": ("codeClips", "code-clips", "codeclips", "twobyteasr.playback.code_store"),
}


def _check_formal_outputs(target: Path, *, reading: bool = False) -> None:
    """Check before mkdir, attachment export, cross-file recovery or mutation of project.updated_at.

    ``reading``: the caller will not replace ``target``, so an older version's project is allowed."""
    if os.environ.get("TWOBYTE_UNIFIED_STUDIO") != "1":
        return
    require_private_output(target)
    if not reading and studio_mode.daily() and target.exists() and not studio_mode.editable(target):
        raise PermissionError('不能覆盖旧版工程，请另存 2.0 副本。')
    project_backup_path(target)
    # Backups/recovery checkpoints can share their parent's evidence and clip folders.
    from .recognition_evidence_store import evidence_folder
    from ..storage.project_folder import project_folder_for
    require_private_output(evidence_folder(target) / "recognition_evidence")
    folder = project_folder_for(target)
    for _, library, beside, _ in _CLIP_DOCUMENTS.values():
        require_private_output(folder / beside)
        require_private_output(studio_data_root() / library)
    require_private_output(folder / "puppets/textures")
    require_private_output(studio_data_root() / "puppet-docs/textures")
    require_private_output(studio_data_root() / "code-clips/came")


def _named_documents(payload) -> set:
    """Which of ``_CLIP_DOCUMENTS`` the video clips name, nested sequences' included.

    Imports nothing, so a project without puppets or paint layers never loads their modules to be saved or opened."""
    found: set = set()
    if not isinstance(payload, Mapping):
        return found
    state = payload.get("studio_state")
    nests = state.get("nestedSequences") if isinstance(state, Mapping) else None   # timeline.nested_sequences.KEY
    groups = [payload.get("video_tracks")]
    if isinstance(state, Mapping) and state.get("codeClips"):
        found.add("code")
    if isinstance(nests, Mapping):
        groups += [record.get("video_tracks") for record in nests.values() if isinstance(record, Mapping)]
    for tracks in groups:
        for track in tracks if isinstance(tracks, (list, tuple)) else ():
            clips = track.get("clips") if isinstance(track, Mapping) else None
            for clip in clips if isinstance(clips, (list, tuple)) else ():
                effects = clip.get("effects") if isinstance(clip, Mapping) else None
                if not isinstance(effects, Mapping):
                    continue
                if "puppet" in effects:
                    found.add("puppet")
                layer = effects.get("contentLayer")
                if isinstance(layer, Mapping) and layer.get("kind") == "paint":
                    found.add("paint")
    return found


def _frozen_nests_with_documents(state) -> dict:
    """``{"nestedSequences": plain}`` of a frozen studio_state when a puppet or a paint layer may be inside,
    ``{"codeClips": plain}`` when it has any, else ``{}``.

    Runs on every Studio autosave into a project's own folder, so it decodes nothing to say no: a marshal
    blob keeps its strings as raw UTF-8 bytes, a FrozenMap tree is walked as ``_named_documents`` walks
    plain data, and anything else (a CaptionField would rebuild the whole studio_state) counts as none."""
    from .studio_revisions import FrozenBlob, FrozenMap, thaw_json

    def pairs(node):
        return node.items if isinstance(node, FrozenMap) else ()

    def child(node, name):
        return next((item for key, item in pairs(node) if key == name), None)

    def rows(value):
        return value if isinstance(value, tuple) else ()
    nests = child(state, "nestedSequences")
    if isinstance(nests, FrozenBlob):
        maybe = any(word.encode() in nests.data for word, *_ in _CLIP_DOCUMENTS.values())
    else:
        maybe = any(key == "puppet" or key == "contentLayer" and child(value, "kind") == "paint"
                    for _, record in pairs(nests) for track in rows(child(record, "video_tracks"))
                    for clip in rows(child(track, "clips")) for key, value in pairs(child(clip, "effects")))
    found = {"nestedSequences": thaw_json(nests)} if maybe else {}
    codes = child(state, "codeClips")
    return found if codes is None else {**found, "codeClips": thaw_json(codes)}


def _journal_in(payload):
    """The undo history in a payload's studio_state (studio_revisions.EDIT_JOURNAL_KEY), or None."""
    from .studio_revisions import EDIT_JOURNAL_KEY
    state = payload.get("studio_state") if isinstance(payload, Mapping) else None
    return state.get(EDIT_JOURNAL_KEY) if isinstance(state, Mapping) else None


def _document_folders_exist(kind, path) -> bool:
    """Whether this computer's library of ``kind`` or the project's folder of them exists. A computer that
    never had one has neither, so its saves and opens never read an undo history for it."""
    _word, library, beside, _module = _CLIP_DOCUMENTS[kind]
    if (studio_data_root() / library).is_dir():
        return True
    if path is None:
        return False
    # storage.project_folder.project_folder_for, a little wider: backups and recovery points share their project's
    parent = Path(path).parent
    folders = (parent, parent.parent) if parent.name in ("backup", "autosave") else (parent,)
    return any((folder / beside).is_dir() for folder in folders)


def _clip_documents(action: str, payload, path, journal=None) -> None:
    """``<module>.<action>(payload, path, journal=journal)`` for each of ``_CLIP_DOCUMENTS`` the payload has, or
    its undo history ``journal`` names; never fails a save or open.

    ``payload`` and ``journal`` may be functions returning them, so a writer of frozen data builds the view
    only in here, and the history is fetched and read only where a folder of such documents exists."""
    require_private_output(Path(path))
    try:
        payload = payload() if callable(payload) else payload
        named = _named_documents(payload)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("工程 %s 的木偶文档和笔画没有处理（%s）", path, action)
        return
    for kind, (word, _library, _beside, module) in _CLIP_DOCUMENTS.items():
        try:
            wanted = kind in named
            if journal is not None and (wanted or _document_folders_exist(kind, path)):
                journal = journal() if callable(journal) else journal
                if not wanted:
                    from . import edit_journal
                    wanted = bool(edit_journal.texts_mentioning(journal, word))
            if wanted:
                import importlib
                # What could not be copied stays in the library, and ``export_failures`` says so. It never stops the
                # save: with one lost drawing a project could not be saved again at all.
                getattr(importlib.import_module(module), action)(payload, path, journal=journal)
        except Exception:
            import logging
            logging.getLogger(__name__).exception("工程 %s 的%s没有处理（%s）", path,
                                                  {"puppet": "木偶文档", "paint": "笔画", "code": "代码片段"}[kind], action)


@project_io("save")
def save_project(project: SubtitleProject, path: str | os.PathLike[str], *, compact: bool = False,
                 owned: bool = False, cooperative: bool = True) -> Path:
    runtime = getattr(project, "_studio_state_runtime", None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError("不能在媒体编辑事务提交前保存工程")
    target = Path(path)
    if target.suffix.lower() != PROJECT_SUFFIX:
        target = target.with_suffix(PROJECT_SUFFIX)
    _check_formal_outputs(target)
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1':
        from .durable_proposal import checkpoint_source,save_detached
        from .unified_document import attached
        if attached(project) is not None:
            raise RuntimeError('已绑定工程必须通过工作台提交并保存')
        if checkpoint_source(target,project):
            return save_detached(project,target,target)
    project.updated_at = _utc_now()
    if owned:
        # A writer's detached snapshot already owns every JSON field. Keep
        # validation and the normal backup/atomic write, without deep-copying
        # all recognition evidence twice again during serialization.
        from ..timeline.studio_edit_sequence import persist_sequence
        persist_sequence(project)
        project.validate(owned=True)
        payload = _private_project_payload(project)
        payload.get('studio_state', {}).pop('review_risks', None)
    else:
        payload = project.to_dict()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        return _write_formal(payload, target, compact, owned, cooperative)
    except (TypeError, RecursionError) as error:
        # A value JSON has no form for costs that value's type, not the save of the whole project.
        from ..storage.atomic_files import storable
        logging.getLogger(__name__).warning("工程里有存不进文件的值，已换成最接近的写法：%s", error)
        return _write_formal(storable(payload), target, compact, owned, cooperative)


def _write_formal(payload, target, compact, owned, cooperative):
    from .recognition_evidence_store import externalize
    payload = externalize(payload,target)
    _clip_documents("export_for_save", payload, target, lambda: _journal_in(payload))
    with _saving_formal(target):
        if compact and owned:
            _atomic_json_write(target, payload, compact=True, cooperative=cooperative)
        elif compact:
            _atomic_json_write(target, payload, compact=True)
        else:
            _atomic_json_write(target, payload)
    return target


# Cache only schema names, never an instance (or one of its transient
# Qt/decoder owners). Avoid building a fresh fields() tuple for every cue.
_RECORD_NAMES = {kind: tuple(item.name for item in fields(kind)) for kind in (
    SubtitleProject, StudioMedia, MediaAsset, VideoTrack, VideoClip, VideoTransform,
    AudioTrack, AudioClip, AVTrackGroup, StudioCue, StudioSpeaker, SubtitleStyle,
)}


def borrowed_record(value):
    """Synchronous schema view. Encode or detach before crossing a thread/process boundary.

    Keep record owners alive across allocations, lazy field reads and GC. A
    callback replacing a list during the walk must not change its membership.
    Plain JSON subtrees are still borrowed, including packed history.
    """
    kind = type(value)
    if kind in (str, int, float, bool, bytes, dict, type(None)):
        return value
    names = _RECORD_NAMES.get(kind)
    if names is None:
        if isinstance(value, list):
            if any(is_dataclass(entry) or _is_qt(type(entry))
                   for entry in value if type(entry) not in (str, int, float, bool, dict, list, type(None))):
                return [borrowed_record(entry) for entry in tuple(value)]
            return value
        if _is_qt(kind):
            # Never probe a QObject's attributes: its C++ owner may already
            # be gone. Apply the same plain-value policy as worker snapshots.
            return _qt_plain(value, "project record")
        if not is_dataclass(value):
            return value
        names = tuple(item.name for item in fields(kind))
    row = {name: borrowed_record(getattr(value, name)) for name in names}
    if isinstance(value, AudioClip) and not row['effects']:
        row.pop('effects')
    return row


def _write_out_journal(payload) -> None:
    """The undo history of a payload as JSON holds it; the live settings keep their packed one."""
    from .edit_journal import saved_graph, well_formed
    from .studio_revisions import EDIT_JOURNAL_KEY
    state = payload.get("studio_state")
    graph = state.get(EDIT_JOURNAL_KEY) if isinstance(state, Mapping) else None
    if well_formed(graph):
        payload["studio_state"] = {**state, EDIT_JOURNAL_KEY: saved_graph(graph)}


def _private_project_payload(project: SubtitleProject, *, write_history: bool = True) -> dict[str, Any]:
    """Record view for owned persistence or an immediate GUI-owned read.

    Records (media, tracks, cues, styles, speakers) are converted as asdict
    does; JSON fields are passed as they are instead of deep-copied (their
    content is the same; 2026-10-22: asdict copied 2.0 s on 2090 cues).
    Borrowed JSON fields must never be mutated or sent to a worker unless the
    caller owns the project. An immediate synchronous fingerprint may read
    them at the GUI document boundary without cloning the evidence graph.
    ``write_history=False``: the caller hands a packed undo history on as it is.
    """
    payload = borrowed_record(project)
    if write_history:
        _write_out_journal(payload)
    for track in payload["audio_tracks"]:
        _omit_unset_stream_ordinal(track)
    drop_unset_speaker_name_styles(payload)
    drop_unset_style_fields(payload)
    return payload


def speaker_record(speaker: "StudioSpeaker") -> dict[str, Any]:
    """``asdict(speaker)`` without unset name styling, for records kept in metadata."""
    result = asdict(speaker)
    for key in SPEAKER_NAME_STYLE_FIELDS:
        if not result.get(key):
            result.pop(key, None)
    return result


def drop_unset_speaker_name_styles(payload: dict[str, Any]) -> None:
    """Unstyled speakers keep their earlier record in files and fingerprints.

    ``to_dict``, the owned payload and ``SpeakerDTO.to_dict`` must agree, or a
    frozen autosave's fingerprint differs from the reopened project's.
    """
    for speaker in payload.get("speakers", ()):
        for key in SPEAKER_NAME_STYLE_FIELDS:
            if not speaker.get(key):
                speaker.pop(key, None)


def drop_unset_style_fields(payload: dict[str, Any]) -> None:
    """Styles that use nothing newer keep opening in earlier builds, which refuse unknown fields."""
    for style in payload.get("styles", ()):
        for key in STYLE_FIELDS_WRITTEN_WHEN_SET:
            if not style.get(key):
                style.pop(key, None)


def detached_snapshot_payload(project: SubtitleProject) -> dict[str, Any]:
    """``to_dict`` of a snapshot the caller already owns (export worker input).

    ``document_snapshot`` has detached every field, so validation runs
    without copying again and the payload is detached in one plain-data copy
    instead of ``asdict`` walking the whole evidence graph node by node on the
    GUI thread (2026-11-19 export-start crash). The payload shares nothing
    with ``project``.
    """
    from ..timeline.studio_edit_sequence import persist_sequence
    from .project_snapshot import copy_json_value

    persist_sequence(project)
    project.validate(owned=True)
    payload = copy_json_value(_private_project_payload(project), field="project")
    state = payload.get("studio_state", {})
    if isinstance(state, dict):
        state.pop("review_risks", None)
    return payload


def audio_track_payload(track: AudioTrack) -> dict[str, Any]:
    """One saved audio lane; ``stream_ordinal`` only on stream-follower lanes."""
    payload = asdict(track)
    for clip in payload['clips']:
        if not clip['effects']:
            clip.pop('effects')
    _omit_unset_stream_ordinal(payload)
    return payload


def _omit_unset_stream_ordinal(payload):
    if int(payload.get("stream_ordinal", -1)) < 0:
        payload.pop("stream_ordinal", None)


def borrowed_media_records(project):
    """Encode these views before handing them to another thread."""
    # The media schema has three nested record edges. Visit those edges
    # directly instead of probing every scalar in every clip for a dataclass.
    # Use declared fields: UI/decoder annotations in __dict__ are transient.
    videos = []
    for track in project.video_tracks:
        row = _media_fields(track)
        clips = []
        for clip in track.clips:
            record = _media_fields(clip)
            record["transform"] = _media_fields(clip.transform)
            clips.append(record)
        row["clips"] = clips
        videos.append(row)
    audios = []
    for track in project.audio_tracks:
        row = _media_fields(track)
        row["clips"] = [_media_fields(clip) for clip in track.clips]
        _omit_unset_stream_ordinal(row)
        audios.append(row)
    return dict(media_pool=[_media_fields(asset) for asset in project.media_pool], audio_tracks=audios,
                video_tracks=videos, av_track_groups=[_media_fields(group) for group in project.av_track_groups])


def _media_fields(record):
    names = _RECORD_NAMES.get(type(record))
    if names is None:
        return borrowed_record(record)
    row = {name: getattr(record, name) for name in names}
    if isinstance(record, AudioClip) and not record.effects:
        row.pop('effects')
    return row


_FORMAL_TEXT_CACHES: dict[tuple[str, bool], object] = {}


# Formal saves, autosaves and the library share the same JSON writers.
_formal_target = ContextVar('formal_project_target', default=None)


@contextmanager
def _saving_formal(target):
    from .project_disk import SaveConflictError
    token = _formal_target.set(target)
    try:
        yield
    except SaveConflictError:
        # This file belongs to the other writer, not our recovery chain.
        raise
    except OSError:
        # On a failed first overwrite, keep the original accessible via the
        # recovery path too. A hard link cannot displace an existing backup.
        try:
            os.link(target, project_backup_path(target))
        except OSError:
            pass
        raise
    finally:
        _formal_target.reset(token)


def _pending_previous(target, incoming):
    # A same-volume rename preserves the incoming file identity. Before C
    # replaces B, B's staged copy cannot match the live file's identity.
    st = incoming.stat()
    key = (os.path.normcase(target.name), st.st_ino, st.st_size, st.st_mtime_ns)
    digest = hashlib.sha256(os.fsencode(repr(key))).hexdigest()[:32]
    return target.parent / f'.2byte-previous-{digest}.tmp'


def _commit_previous(pending, backup, target):
    """Finishing a full native checkpoint must protect the same branches as append."""
    from .unified_storage import MAGIC, _preserve_divergent
    if backup.is_file():
        try:
            with pending.open('rb') as prior:
                native = prior.read(len(MAGIC)) == MAGIC
                prior.seek(0)
                # The first upgrade stages JSON. Its existing backup may be
                # the only remaining copy of a different line of edits.
                with target.open('rb') as published:
                    first_upgrade = not native and published.read(len(MAGIC)) == MAGIC
                if native or first_upgrade:
                    old = backup.read_bytes()
                    if old and (prior.read(len(old)) != old or (first_upgrade and prior.read(1))):
                        _preserve_divergent(backup, old)
        except OSError as exc:
            # The primary is already durable. Keep both the pending previous
            # save and the independent backup for the next open.
            raise PermissionError('无法保留独立备份，未轮替') from exc
    replace_atomic(pending, backup)


def _finish_previous(target):
    require_private_output(target)
    pending = _pending_previous(target, target)
    if pending.is_file() and not pending.is_symlink():
        try:
            _commit_previous(pending, project_backup_path(target), target)
        except PermissionError:
            logging.getLogger(__name__).warning('上一次保存的备份正被占用，先留在 %s', pending)


def _publish_json(temporary, target, *, independent_previous=False):
    import time
    from ..diagnostics.save_trace import phase
    from .project_disk import before_replace
    require_private_output(target)
    require_private_output(temporary)
    if _formal_target.get() == target:
        from . import before_upgrade
        before_upgrade.written(temporary)
        from .project_disk import exclusive_target
        if exclusive_target(target):
            before_replace(temporary, target)
            if os.name == 'nt':
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
                temporary.unlink()
            return 0.0
    if _formal_target.get() != target or not target.is_file():
        if _formal_target.get() == target:
            before_replace(temporary, target)
        replace_atomic(temporary, target)
        return 0.0
    started = time.perf_counter()
    _finish_previous(target)
    before_upgrade.keep(target)
    backup = project_backup_path(target)
    pending = _pending_previous(target, temporary)
    staged = False
    try:
        with phase('file.backup_fsync_replace'):
            # A transferred project may sit on a volume without links. Keep a byte
            # copy of the delivered version, independent even from an open old handle.
            if not independent_previous:
                try:
                    os.link(target, pending)
                    staged = True  # B was already synced at publication.
                except OSError:
                    pass
            if not staged:
                with target.open('rb') as src, pending.open('xb') as dst:
                    staged = True
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
        elapsed = time.perf_counter() - started
        before_replace(temporary, target)
        replace_atomic(temporary, target)
    except BaseException:
        if staged and temporary.exists():
            pending.unlink(missing_ok=True)
        raise
    # An exit here leaves both A and B intact. Reopen completes this rename
    # only for the matching published version of C.
    started = time.perf_counter()
    try:
        _commit_previous(pending, backup, target)
    except FileNotFoundError:
        if pending.exists() or not backup.is_file():
            raise  # A concurrent reader may already have finished the rename.
    except PermissionError:
        # The project itself is saved. Reporting a failure here made every later save a conflict with our own file.
        logging.getLogger(__name__).warning('工程已保存；上一次的备份正被占用，先留在 %s', pending)
    return (elapsed + time.perf_counter() - started) * 1000.0


def _formal_text_cache(target: Path, *, compact=False):
    """Pretty text of unchanged evidence rows from this file's previous save."""
    from .frozen_json_text import FrozenTextCache, pretty, dump
    key = (str(target), bool(compact))
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        cache = _FORMAL_TEXT_CACHES.pop(key, None) or FrozenTextCache(
            dump if compact else pretty, preserve_journal=compact)
        _FORMAL_TEXT_CACHES[key] = cache
        while len(_FORMAL_TEXT_CACHES) > 2:
            _FORMAL_TEXT_CACHES.pop(next(iter(_FORMAL_TEXT_CACHES)))
    return cache


def release_formal_cache(path):
    """An inactive save cache can hold every caption root of the closed edit.

    A writer already in progress owns its own strong reference. Only remove
    the path lookup, never mutate a cache another thread is still using.
    """
    if not path:
        return
    key = os.path.normcase(os.path.abspath(path))
    released = []
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        for cache_key in tuple(_FORMAL_TEXT_CACHES):
            if os.path.normcase(os.path.abspath(cache_key[0])) == key:
                released.append(_FORMAL_TEXT_CACHES.pop(cache_key))
    released.clear()


def _compact_revision_cues(rows, fallback):
    """Encode the fixed cue schema in bulk. Preserve opaque annotation JSON."""
    try:
        import orjson
    except ImportError:
        return fallback(rows)
    # IDs, clocks, text and evidence references are normalized strings or
    # integers. Authored maps may contain floats with legacy spellings.
    def plain(row):
        return not row['transform'] and not row['appearance_override']
    pieces = []
    batch = []
    def flush():
        if batch:
            pieces.append(orjson.dumps(batch, option=orjson.OPT_SORT_KEYS)[1:-1].decode('utf8'))
            batch.clear()
    try:
        for row in rows:
            if plain(row):
                batch.append(row)
            else:
                flush()
                pieces.append(fallback(row))
        flush()
        return '[' + ','.join(pieces) + ']'
    except (UnicodeError, TypeError, ValueError):
        return fallback(rows)


@project_io("save_revision")
def save_project_revision(
    revision: object, path: str | os.PathLike[str],
    *, compact=False,
) -> tuple[Path, dict[str, float]]:
    """Write a captured formal save with the same schema and previous-copy policy."""
    import time
    from ..diagnostics.save_trace import current as current_save_trace, phase
    trace = current_save_trace()
    stage_started = time.perf_counter_ns()

    target = Path(path)
    if target.suffix.lower() != PROJECT_SUFFIX:
        target = target.with_suffix(PROJECT_SUFFIX)
    _check_formal_outputs(target)
    started = time.perf_counter()
    from .studio_revisions import FrozenBlob, FrozenMap, PersistenceRevision, freeze_json, thaw_json
    # 2026-10-22: validation only copies recognition evidence and generation
    # metadata, so their text is encoded straight from the frozen values,
    # reusing each unchanged evidence row's text from the previous save.
    frozen = {}
    attachments = {}
    if isinstance(revision, PersistenceRevision):
        from dataclasses import replace
        from .document_read import field_map
        from .recognition_evidence_store import EvidenceRef
        metadata = field_map(revision.generation_metadata)
        if isinstance(metadata, FrozenMap):
            attachments = {k: v for k, v in metadata.items if isinstance(v, EvidenceRef)}
            if attachments:
                metadata = FrozenMap(tuple((k, v) for k, v in metadata.items if k not in attachments))
            # A managed revision usually supplies FieldChanges. Without the
            # directory, every save materializes its entire recognition bank
            # before the immutable evidence cache even gets a chance to run.
            if metadata is not revision.generation_metadata:
                revision = replace(revision, generation_metadata=metadata)
        frozen = {name: getattr(revision, name) for name in ("asr_evidence", "generation_metadata")
                  if isinstance(getattr(revision, name), (FrozenMap, FrozenBlob))}
    # Caption archives/word receipts are opaque JSON at validation, just like
    # ASR evidence. Keep them frozen while validating the rest of the schema;
    # thawing and pretty-printing their huge tree again stalls long saves and
    # creates a second set of every word object. Small state still follows the
    # normal normalization path (including transient review-risk removal).
    state_heavy = {}
    if isinstance(revision, PersistenceRevision):
        from .studio_revisions import EDIT_JOURNAL_KEY
        revision = replace(revision, studio_state=field_map(revision.studio_state))
    if isinstance(revision, PersistenceRevision) and isinstance(revision.studio_state, FrozenMap):
        state_heavy = {key: value for key, value in revision.studio_state.items
                       if key in {'caption_timeline', 'term_word_overrides', 'segmentation_review_records',
                                  'glossary_proofread_review', 'initial_subtitle_layout',
                                  'speaker_roles', EDIT_JOURNAL_KEY}}
    # Parsing/validation normalizes exactly the same project schema as the
    # synchronous writer, but only on the worker's private materialized copy
    # (owned: the thawed payload is not shared, so it is not copied again).
    skip = frozenset(frozen) | ({'studio_state'} if state_heavy else set())
    from ..timeline.caption_interval_tree import CaptionTree
    pinned_cues = (compact and bool(frozen) and isinstance(revision, PersistenceRevision)
                   and revision.content_token is not None and isinstance(revision.cues, CaptionTree))
    snapshot = revision
    if pinned_cues:
        snapshot = replace(revision, cues=())
    captured = snapshot.to_payload(skip=skip) if skip else snapshot.to_payload()
    if state_heavy:
        captured['studio_state'] = {key: thaw_json(value) for key, value in revision.studio_state.items
                                    if key not in state_heavy}
    detached = SubtitleProject.from_dict(captured, owned=True, _validated_cues=revision.cues) if pinned_cues else SubtitleProject.from_dict(captured, owned=True)
    from ..timeline.studio_edit_sequence import persist_sequence
    persist_sequence(detached)
    if pinned_cues:
        detached.cues = []
    payload = _private_project_payload(detached)
    # Match SubtitleProject.to_dict: transient QC is never part of a save.
    state = payload.get("studio_state")
    if isinstance(state, dict):
        state.pop("review_risks", None)
    if state_heavy:
        frozen['studio_state'] = FrozenMap(tuple(sorted(
            {**{key: freeze_json(value) for key, value in (state or {}).items()}, **state_heavy}.items())))
    # A formal save from Studio uses frozen DTOs. Keep its evidence in the
    # same content-addressed layout as the recognition writer.
    from .recognition_evidence_store import externalize, MIN_BYTES
    target.parent.mkdir(parents=True,exist_ok=True)
    def large(value):
        if isinstance(value,FrozenBlob):
            return len(value.data)>=MIN_BYTES
        if isinstance(value,FrozenMap):
            return sum(len(item.data) for _,item in value.items if isinstance(item,FrozenBlob))>=MIN_BYTES
        return False
    if any(large(frozen.get(k)) for k in ('generation_metadata','asr_evidence')):
        reduced = None
        # Only cue text and IDs are needed for the legacy source-span hint.
        if compact:
            from .recognition_evidence_store import externalize_in_encoder
            hints = ([dict(id=c.id, text=c.text) for c in revision.cues] if pinned_cues else
                     [dict(id=c['id'], text=c['text']) for c in payload['cues']])
            reduced = externalize_in_encoder(frozen, hints, target, _formal_text_cache(target, compact=True),
                                             allow_worker=threading.current_thread().name == 'studio-persistence')
        if reduced is None:
            with phase('project.evidence_thaw'):
                for key in ('generation_metadata','asr_evidence'):
                    if key in frozen:
                        payload[key]=thaw_json(frozen[key])
            working=dict(payload)
            if pinned_cues:
                working['cues']=[dict(id=c.id,text=c.text) for c in revision.cues]
            with phase('project.evidence_externalize'):
                reduced = externalize(working,target)
        frozen.pop('asr_evidence', None)
        frozen.pop('generation_metadata', None)
        for k in ('generation_metadata','asr_evidence','recognition_evidence_files'):
            if k in reduced:
                payload[k]=reduced[k]
        if pinned_cues and not frozen:
            frozen['studio_state'] = freeze_json(payload['studio_state'])
    elif not frozen:
        with phase('project.evidence_externalize'):
            payload = externalize(payload,target)
    if attachments:
        manifest = payload.setdefault('recognition_evidence_files', {'version': 1, 'fields': {}})
        with phase('project.evidence_verify_publish'):
            manifest['fields'].update({k: v.publish(target) for k, v in attachments.items()})
    # Whichever branch ran (a frozen small revision runs neither): the clips' tracks are plain here.
    def journal():                  # the undo history: whichever holds it, frozen or plain
        from .studio_revisions import EDIT_JOURNAL_KEY
        held = state_heavy.get(EDIT_JOURNAL_KEY)
        if held is None and isinstance(frozen.get('studio_state'), FrozenMap):
            held = next((value for key, value in frozen['studio_state'].items if key == EDIT_JOURNAL_KEY), None)
        return held if held is not None else _journal_in(payload)
    _clip_documents("export_for_save", payload, target, journal)
    materialize_ms = (time.perf_counter() - started) * 1000.0
    if trace:
        trace.add('project.materialize_validate', stage_started, time.perf_counter_ns())
    started = time.perf_counter()
    stage_started = time.perf_counter_ns()
    if frozen:
        from .frozen_json_text import pretty_document_pieces, frozen_part, object_pieces, dump
        cache = _formal_text_cache(target, compact=compact)
        journal_before = cache.journal_bytes
        encoded_before, reused_before = cache.encoded, cache.reused
        # Only pre-encode values actually written from the frozen directory.
        # Externalized metadata and ASR rows are already published as blobs.
        to_encode = replace(revision, asr_evidence=frozen.get('asr_evidence'),
                            generation_metadata=frozen.get('generation_metadata'),
                            studio_state=frozen.get('studio_state'))
        _prefetch_evidence(cache, to_encode, caption_state=True, wait=True)
        if compact:
            from .frozen_json_text import _dto_list_part
            parts = {key: _dto_list_part(revision.cues, cache) if key == 'cues' and pinned_cues else frozen_part(frozen[key], cache, binary=True) if key in frozen else
                     [_compact_revision_cues(value, dump) if key == 'cues' and revision.content_token is not None else dump(value)]
                     for key, value in payload.items()}
            content = _text_chunks([*object_pieces(parts), '\n'])
        else:
            content = list(_text_chunks(pretty_document_pieces(payload, frozen, cache)))
        cache.finish()
    else:
        content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    serialize_ms = (time.perf_counter() - started) * 1000.0
    compression_ms = 0.0  # the project itself is uncompressed
    if trace:
        trace.add('project.serialize', stage_started, time.perf_counter_ns())
        compression_ms = sum(e['duration_ms'] for e in trace.events
                             if e['stage'] == 'evidence.gzip' and e['started_ns'] >= trace.request_ns)
        trace.counters['compression_ms'] = compression_ms
        if frozen:
            trace.counters['pieces_encoded'] = cache.encoded-encoded_before
            trace.counters['pieces_reused'] = cache.reused-reused_before
    target.parent.mkdir(parents=True, exist_ok=True)
    with _saving_formal(target):
        phases = _atomic_json_blob_write(target, content)
    phases.update(materialize_ms=materialize_ms, serialize_ms=serialize_ms)
    if frozen:
        phases.update(pieces_encoded=cache.encoded-encoded_before, pieces_reused=cache.reused-reused_before)
        phases['journal_bytes_reused'] = cache.journal_bytes - journal_before
    phases['compression_ms'] = compression_ms
    return target, phases


# These records name files and the media made from them; a name has to stay what it is on the disk.
_FILE_FIELDS = frozenset(("media", "media_pool", "video_tracks", "audio_tracks", "av_track_groups",
                          "edit_sequence", "report_path"))


def load_project_to_edit(path: str | os.PathLike[str]) -> SubtitleProject:
    """``load_project`` for the Studio: its text holds no half character (see ``half_characters``).

    The editor hashes, draws, searches and sends caption text in many places, and each of them needs
    text that UTF-8 can express. The file itself only changes with the next save.
    """
    return load_project(path, whole_text=True)


@project_io("load")
def load_project(path: str | os.PathLike[str], *, apply_annotations=True, defer_caption_index=False,
                 cancel_check=None, adopt_attachments=True, whole_text=False) -> SubtitleProject:
    # Opening can finish a pending backup or restore missing evidence in place.
    # External trial imports use unified_open's read-only snapshot path.
    project_path = require_private_output(Path(path))
    _check_formal_outputs(project_path, reading=True)
    try:
        from .project_read_cache import identity, read_payload
        disk_version = identity(project_path)
        # An older version's files stay as they are, its half-finished backup included.
        if project_path.suffix.lower() == PROJECT_SUFFIX and not (
                studio_mode.daily() and not studio_mode.editable(project_path)):
            try:
                _finish_previous(project_path)
            except OSError:
                pass  # Read-only folder or another reader completed the rename.
        evidence_rows = {}
        # The history stays in the bytes it was read from, whoever opens the project: written out as
        # records, one of an hour's edit took over ten gigabytes.
        extensions = {}
        payload = read_payload(project_path, evidence_rows=evidence_rows, defer_journal=True,
                               cancel_check=cancel_check, extensions=extensions)
        if payload.get('_render_snapshot_only'):
            raise ProjectValidationError('这是渲染快照，不能作为正式工程或恢复稿打开')
        from .recognition_evidence_store import KEY as evidence_key, bind, restore
        manifest = payload.get(evidence_key)
    except (OSError, ValueError) as exc:
        raise ProjectValidationError(f"could not read project {project_path}: {exc}") from exc
    # An autosave checkpoint may carry the later changes in its overlay.
    overlay = _autosave_overlay(project_path, payload)
    if overlay is not None:
        if manifest:
            from .project_compatibility import check_evidence
            check_evidence(payload)
            payload = restore(payload,project_path)
            manifest = None
        payload = _apply_autosave_overlay(payload, overlay)
    from .media_graph_integrity import validate_autosave_integrity, graph_counts
    try:
        # Read from the opened bytes, including an autosave overlay, never from
        # a possibly replaced project when the editor later requests a copy.
        autosave = payload.get('autosave')
        if isinstance(autosave, dict) and autosave.get('unverified_projection') is True:
            groups = autosave.get('checkpoint_groups', {})
            from ..storage.studio_checkpoint import extension_groups
            if (not isinstance(groups, dict) or not all(isinstance(rows, dict) for rows in groups.values())
                    or extension_groups(dict.fromkeys(groups, {})).keys() != groups.keys()):
                raise ValueError('恢复点中的扩展目录无效')
            extensions.update(groups)
        extra = {key: value for key, value in payload.items()
                 if key not in SubtitleProject.__dataclass_fields__ and key not in ('autosave', evidence_key)}
        if extra:
            extensions['fields'] = extra
        from .project_compatibility import check_disk_fields
        check_disk_fields(payload)
        expected = validate_autosave_integrity(payload)
        if 'portable_archive_v1' in (payload.get('studio_state') or {}):
            from .portable_project import bind_paths
            bind_paths(payload, project_path, cancel_check)
        if whole_text:
            payload = {key: value if key in _FILE_FIELDS else whole(value) for key, value in payload.items()}
        # 2026-10-21: projects saved after a 「已选」 batch style edit carry one
        # dead derived style per subtitle; every later commit paid for all of them.
        # Drop them from the raw data: building them first cost seconds per open.
        from ..caption_style.style_cleanup import prune_unused_derived_payload
        if isinstance(payload, dict):
            prune_unused_derived_payload(payload)
        project = SubtitleProject.from_dict(payload, owned=True)
        from .project_compatibility import verify_audio_survived
        verify_audio_survived(payload, project)
        if isinstance(autosave, dict):
            project._recovery_note = {k: autosave.get(k) for k in ('generation', 'session_id', 'project_path', 'saved_at')}
        from .edit_journal import KEY as history_key, compact_graph
        if history_key in project.studio_state:
            project.studio_state[history_key] = compact_graph(project.studio_state[history_key])
        if manifest:
            bind(project,manifest,project_path)
        if apply_annotations:
            from ..recognition.background_lyrics import published, adopt
            annotation = published(project, project_path)
            if annotation:
                adopt(project,annotation)
        from .low_share_speakers import restore_automatic_low_share
        project = restore_automatic_low_share(project)
        from .source_span_repair import repair as repair_source_spans
        refs = manifest["fields"] if manifest else {}
        if refs.get("segmentation_source_spans",{}).get("legacy_spans",True):
            repair_source_spans(project)
        from ..subtitle_rules.sentence_refine_history import import_grouping_history
        sandbox_home = os.environ.get("TWOBYTE_UNIFIED_HOME")
        if (not sandbox_home or not project.report_path or
                Path(project.report_path).resolve().is_relative_to(Path(sandbox_home).resolve())):
            import_grouping_history(project)
        from ..recognition.speech_coverage import reconcile_legacy_text_loss
        if refs.get("speech_coverage",{}).get("legacy_gaps",True):
            reconcile_legacy_text_loss(project)
        if project.studio_state.get("link_imports"):
            from ..media.link_manifest import relocate_project_downloads
            relocate_project_downloads(project, project_path)
        if project.studio_state.get("codeClips") and not project.studio_state.get('portable_archive_v1'):
            from ..playback.code_store import find_films
            find_films(project, project_path)
        if expected is not None:
            actual = graph_counts({key: [asdict(x) for x in getattr(project, key)]
                                   for key in ("media_pool", "video_tracks", "audio_tracks", "av_track_groups")})
            if actual != expected["counts"]:
                raise ValueError("恢复时媒体轨道或片段数量发生变化，拒绝不完整恢复。")
        from ..timeline.caption_revision import available
        # Taken now: asked for after the hand-over below, it would end the fast path at once.
        history = project.studio_state.get(history_key)
        # No public reference has escaped. Migrations read recognition rows.
        # Overlay recovery can replace arbitrary fields; use its actual bytes.
        if overlay is None:
            project._reader_evidence = evidence_rows
        try:
            # The Studio reader still needs to migrate roles, words and handoffs.
            # Its prepare() publishes the final index after those steps.
            revision = None if manifest or defer_caption_index else available(project)
        finally:
            vars(project).pop('_reader_evidence', None)
        if revision is not None:
            revision.install(project)
            from .studio_runtime_state import state_for
            state_for(project)
        from .save_ownership import own_loaded_project
        own_loaded_project(project)
        if defer_caption_index:
            from .edit_journal import JournalRecords, well_formed
            if well_formed(history):
                vars(project)['_formal_owner'].reader_journal = any(
                    isinstance(node, dict) and isinstance(node.get('delta'), JournalRecords)
                    for node in history['nodes'].values())
        project._studio_disk_version = disk_version
        if extensions:
            project._checkpoint_extensions = json.dumps(extensions, allow_nan=False, separators=(',', ':')).encode()
        if adopt_attachments:
            _clip_documents("adopt_for_open", payload, project_path, lambda: _journal_in(payload))
        return project
    except (ValueError, KeyError, TypeError) as exc:
        raise ProjectValidationError(str(exc)) from exc


def _project_media_candidates(project: SubtitleProject) -> list[str]:
    candidates = [str(project.media.path or "")]
    sequence = project.edit_sequence if isinstance(project.edit_sequence, Mapping) else {}
    candidates.append(str(sequence.get("source_path") or ""))
    for segment in sequence.get("segments", ()) if isinstance(sequence, Mapping) else ():
        if isinstance(segment, Mapping):
            candidates.append(str(segment.get("source_path") or ""))
    state = project.studio_state if isinstance(project.studio_state, Mapping) else {}
    for key in ("media_path", "source_media", "timeline_source"):
        candidates.append(str(state.get(key) or ""))
    return list(dict.fromkeys(item.strip() for item in candidates if item.strip()))


def _project_autosave_snapshots(
    project_path: Path,
    *,
    newer_than_ns: int | None = None,
) -> list[tuple[Path, SubtitleProject]]:
    from .declined_recovery import is_declined
    if _isolated_recovery():
        # The portable library shares a private directory across projects.
        # Scope both legacy and session candidates to this path's digest.
        canonical = _autosave_path_for_identity("", project_path, None)
        candidates = (canonical, *canonical.parent.glob(f"{canonical.stem}.*{PROJECT_SUFFIX}"))
    else:
        candidates = (project_path.resolve().parent / "autosave").glob(f"*{PROJECT_SUFFIX}")
    try:
        paths = sorted(
            (item for item in candidates if item.is_file()),
            key=autosave_effective_mtime_ns,
            reverse=True,
        )
    except OSError:
        return []
    snapshots: list[tuple[Path, SubtitleProject]] = []
    for path in paths:
        try:
            mtime_ns = autosave_effective_mtime_ns(path)
        except OSError:
            continue
        # 2026-09-19：官方保存成功后其内容总是 autosave 的超集；恢复链
        # (recoverable_autosave) 也只考虑 mtime 更新的候选。旧于官方的
        # autosave 在 Library 富化里永远不提供增量，跳过免掉重复全量解析。
        if newer_than_ns is not None and mtime_ns <= newer_than_ns or is_declined(path):
            continue
        try:
            snapshots.append((path, load_recovery_point(path, project_path)))
        except (OSError, ValueError, TypeError):
            continue
    return snapshots


def _recover_preview_cues(
    project_path: Path,
    *,
    expected_count: int = 0,
    valid_style_ids: set[str] | None = None,
) -> tuple[list[StudioCue], str]:
    """Recover last-known visible cues from Studio-owned ASS artifacts.

    This is deliberately a last-resort migration path for early blank-project
    builds that rendered manual/imported cues but failed to persist them.  It
    never reads arbitrary sidecar subtitles and prefers the newest preview
    whose event count matches the last recorded Library count.
    """
    preview_dir = project_path.resolve().parent / "preview"
    try:
        paths = sorted(
            preview_dir.glob("*.ass"),
            key=lambda item: item.stat().st_mtime_ns,
            reverse=True,
        )
    except OSError:
        return [], ""
    parsed: list[tuple[Path, list[StudioCue]]] = []
    known_styles = valid_style_ids or {"default"}
    for path in paths:
        cues: list[StudioCue] = []
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        for index, line in enumerate(lines, 1):
            if not line.startswith("Dialogue:"):
                continue
            parsed_line = parse_ass_dialogue_line(line)
            if parsed_line is None:
                continue
            start_ms, end_ms, style_id, actor, text = parsed_line
            if end_ms <= start_ms:
                continue
            cues.append(StudioCue(
                id=f"recovered-{path.stem[-12:]}-{index}",
                start_ms=start_ms,
                end_ms=end_ms,
                text=text,
                speaker_id=actor or "S00",
                style_id=style_id if style_id in known_styles else "default",
                original_text=text,
            ))
        if cues:
            if expected_count > 0 and len(cues) == expected_count:
                return cues, str(path)
            parsed.append((path, cues))
    if not parsed:
        return [], ""
    # Without a matching recorded count, prefer the richest recent artifact;
    # generated empty/stale preview files cannot erase real manual cues.
    path, cues = max(parsed, key=lambda item: (len(item[1]), item[0].stat().st_mtime_ns))
    return cues, str(path)


def library_project_snapshot(
    path: str | os.PathLike[str],
    recent: Mapping[str, Any] | None = None,
) -> tuple[SubtitleProject, dict[str, object], bool]:
    """Build the canonical Library view from project, sequence and recovery data."""
    project_path = Path(path).expanduser().resolve()
    official = load_project(project_path)
    effective = copy.deepcopy(official)
    recent_data = dict(recent or {})
    try:
        official_mtime_ns = project_path.stat().st_mtime_ns
    except OSError:
        official_mtime_ns = None
    autosaves = _project_autosave_snapshots(project_path, newer_than_ns=official_mtime_ns)
    sources = [official, *(snapshot for _path, snapshot in autosaves)]

    media_candidates: list[str] = []
    for candidate_project in sources:
        media_candidates.extend(_project_media_candidates(candidate_project))
    media_candidates.append(str(recent_data.get("source_media") or ""))
    media_candidates = list(dict.fromkeys(item for item in media_candidates if item))
    existing_media = next((item for item in media_candidates if Path(item).expanduser().is_file()), "")
    chosen_media = existing_media or next(iter(media_candidates), "")
    if chosen_media:
        effective.media.path = str(Path(chosen_media).expanduser())
        effective.media.display_name = Path(chosen_media).name

    richest = max(
        sources,
        key=lambda item: (
            len(item.cues),
            int(item.media.duration_ms or 0),
            int(item.media.width or 0) * int(item.media.height or 0),
            len(_project_media_candidates(item)),
        ),
    )
    if not effective.cues and richest.cues:
        effective.cues = copy.deepcopy(richest.cues)
    if len(effective.styles) <= 1 and len(richest.styles) > 1:
        effective.styles = copy.deepcopy(richest.styles)
        effective.effects = copy.deepcopy(richest.effects)
        effective.style_recipes = copy.deepcopy(richest.style_recipes)
    if not effective.speakers and richest.speakers:
        effective.speakers = copy.deepcopy(richest.speakers)
    for field_name in ("generation_metadata", "asr_evidence", "render_settings", "studio_state"):
        current = getattr(effective, field_name)
        candidate = getattr(richest, field_name)
        if not current and candidate:
            setattr(effective, field_name, copy.deepcopy(candidate))

    durations = [
        int(item.media.duration_ms or 0)
        for item in sources
    ] + [
        int((item.edit_sequence or {}).get("source_duration_ms", 0) or 0)
        for item in sources
    ] + [int(recent_data.get("duration_ms", 0) or 0)]
    effective.media.duration_ms = max(durations, default=0)
    for dimension in ("width", "height"):
        setattr(
            effective.media,
            dimension,
            max((int(getattr(item.media, dimension, 0) or 0) for item in sources), default=0),
        )
    if not str((effective.edit_sequence or {}).get("source_path") or ""):
        best_sequence = max(
            (copy.deepcopy(item.edit_sequence) for item in sources),
            key=lambda value: (
                bool(str(value.get("source_path") or "")),
                len(value.get("segments", ())),
                int(value.get("source_duration_ms", 0) or 0),
            ),
        )
        effective.edit_sequence = best_sequence
    sequence = effective.edit_sequence if isinstance(effective.edit_sequence, dict) else {}
    if chosen_media:
        sequence["source_path"] = str(sequence.get("source_path") or chosen_media)
        sequence["source_duration_ms"] = int(sequence.get("source_duration_ms") or effective.media.duration_ms)
        segments = sequence.get("segments") if isinstance(sequence.get("segments"), list) else []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            segment["source_path"] = str(segment.get("source_path") or chosen_media)
            if int(segment.get("source_out_ms", 0) or 0) <= int(segment.get("source_in_ms", 0) or 0):
                segment["source_in_ms"] = 0
                segment["source_out_ms"] = effective.media.duration_ms
                segment["timeline_in_ms"] = 0
                segment["timeline_out_ms"] = effective.media.duration_ms
        effective.edit_sequence = sequence

    expected_count = int(recent_data.get("cue_count", 0) or 0)
    recovered_from = ""
    if not effective.cues and expected_count > 0 and not _isolated_recovery():
        effective.cues, recovered_from = _recover_preview_cues(
            project_path,
            expected_count=expected_count,
            valid_style_ids={style.id for style in effective.styles},
        )
    effective.studio_state = dict(effective.studio_state or {})
    if recovered_from:
        effective.studio_state["library_recovered_cues_from"] = recovered_from
    from ..timeline.studio_edit_sequence import ensure_edit_sequence

    ensure_edit_sequence(effective)
    effective.validate()
    from .project_cover import canonical_cover
    cover = canonical_cover(project_path)
    summary = {
        "project_id": effective.project_id,
        "name": str(effective.studio_state.get("project_name") or recent_data.get("name") or project_path.stem),
        "name_origin": dict(effective.studio_state.get("project_name_origin") or {}),
        "name_custom": bool(effective.studio_state.get("project_name") and not effective.studio_state.get("project_name_automatic")),
        "cue_count": max(len(effective.cues), expected_count if not effective.cues else 0),
        "duration_ms": int(effective.media.duration_ms or 0),
        "source_media": str(effective.media.path or ""),
        "created_at": effective.created_at,
        "updated_at": effective.updated_at,
        "width": int(effective.media.width or 0),
        "height": int(effective.media.height or 0),
        "cover_path": str(cover) if cover.is_file() else str(recent_data.get("cover_path") or ""),
    }
    changed = any((
        official.media.path != effective.media.path,
        int(official.media.duration_ms or 0) != int(effective.media.duration_ms or 0),
        int(official.media.width or 0) != int(effective.media.width or 0),
        int(official.media.height or 0) != int(effective.media.height or 0),
        len(official.cues) != len(effective.cues),
        official.edit_sequence != effective.edit_sequence,
    ))
    return effective, summary, changed


def repair_project_library_metadata(
    path: str | os.PathLike[str],
    recent: Mapping[str, Any] | None = None,
    *,
    media_metadata: Mapping[str, Any] | None = None,
    expected_version=None,
) -> tuple[SubtitleProject, dict[str, object], bool]:
    """Persist one recovered Library project through the normal backup path."""
    require_private_output(Path(path).expanduser())
    project_path = Path(path).expanduser().resolve()
    from .project_disk import in_use, writing
    from .project_read_cache import identity
    base = expected_version or identity(project_path)
    project, summary, changed = library_project_snapshot(project_path, recent)
    metadata = dict(media_metadata or {})
    if metadata:
        for field_name in ("duration_ms", "width", "height", "fingerprint"):
            value = metadata.get(field_name)
            if value not in (None, "", 0):
                setattr(project.media, field_name, value)
        from ..timeline.studio_edit_sequence import ensure_edit_sequence

        ensure_edit_sequence(project)
        summary.update({
            "duration_ms": int(project.media.duration_ms or 0),
            "width": int(project.media.width or 0),
            "height": int(project.media.height or 0),
        })
        changed = True
    if changed:
        # A background library scan must never promote a private candidate
        # recovery point into a project shared with the installed version.
        if _isolated_recovery() or studio_mode.daily():
            return project, summary, False
        project.studio_state = dict(project.studio_state or {})
        project.studio_state["library_metadata_repaired_at"] = _utc_now()
        with writing(project_path, base) as ticket:
            if in_use(project_path):
                return project, summary, False
            save_project(project, project_path)
            project._studio_disk_version = ticket.receipt()
    return project, summary, changed


def _isolated_recovery() -> bool:
    return os.environ.get("TWOBYTEASR_PORTABLE_RC1") == "1" or studio_mode.isolated()


def autosave_path(
    project: SubtitleProject,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
) -> Path:
    return _autosave_path_for_identity(project.project_id, project_path, base)


_here = ContextVar("autosaves_on_this_computer", default=False)


@contextmanager
def _autosaves_on_this_computer():
    token = _here.set(True)
    try:
        yield
    finally:
        _here.reset(token)


def _local_autosaves(base=None) -> Path:
    return studio_data_root(base) / "autosaves"


def recovery_points(project_id: str, project_path, base=None) -> list[Path]:
    """Every recovery point of this project, beside it and on this computer.

    A project with its own ``autosave`` folder was looked for only there. What was written on this computer while
    its drive was away was never offered again."""
    beside = _autosave_path_for_identity(project_id, project_path, base)
    found = {}
    for canonical in (beside, _local_autosaves(base) / beside.name):
        for path in (canonical, *canonical.parent.glob(f"{canonical.stem}.*{PROJECT_SUFFIX}")):
            try:
                if path.is_file():
                    found[path] = None
            except OSError:
                continue
    return list(found)


def session_autosave_places(project_id: str, project_path, session_id: str, base=None) -> tuple[Path, ...]:
    """Where one editor session writes its recovery point: beside the project, or on this computer."""
    beside = session_autosave_path(project_id, project_path, session_id, base)
    return tuple(dict.fromkeys((beside, _local_autosaves(base) / beside.name)))


def session_recovery_points(project_id: str, project_path, session_id: str, base=None) -> list[Path]:
    """What one editor session wrote for this project, wherever it could."""
    name = session_autosave_path(project_id, project_path, session_id, base).name
    return [path for path in recovery_points(project_id, project_path, base) if path.name == name]


def _autosave_path_for_identity(
    project_id: str,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
) -> Path:
    identity = str(Path(project_path).resolve()) if project_path else str(project_id)
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    if project_path and not _isolated_recovery() and not _here.get():
        project_dir = Path(project_path).resolve().parent
        archive_autosave = project_dir / "autosave"
        if archive_autosave.is_dir():
            return archive_autosave / f"{key}{PROJECT_SUFFIX}"
    return require_private_output(studio_data_root(base) / "autosaves" / f"{key}{PROJECT_SUFFIX}")


def save_autosave(
    project: SubtitleProject | object,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
) -> Path:
    to_payload = getattr(project, "to_payload", None)
    if callable(to_payload):
        payload = to_payload()
        project_id = str(payload.get("project_id") or "")
        target = _autosave_path_for_identity(project_id, project_path, base)
    else:
        if not isinstance(project, SubtitleProject):
            raise TypeError("autosave source must be SubtitleProject or persistence revision")
        target = autosave_path(project, project_path, base)
        payload = project.to_dict()
    payload["autosave"] = {
        "saved_at": _utc_now(),
        "project_path": str(Path(project_path).resolve()) if project_path else "",
    }
    from .media_graph_integrity import graph_integrity
    payload["autosave"]["media_graph_integrity"] = graph_integrity(payload)
    if target.parent.name == "autosave":   # a recovery point in the project's own folder carries its documents
        _clip_documents("export_for_save", payload, target)
    _atomic_json_write(target, payload)
    _write_autosave_fingerprint_sidecar(target, payload)
    return target


def save_autosave_revision(
    revision: object,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
    *, session_id: str = "",
) -> tuple[Path, dict[str, float]]:
    """Persist an immutable DTO without reconstructing a mutable project."""
    if not callable(getattr(revision, "to_payload", None)):
        raise TypeError("revision must provide to_payload()")
    try:
        return _write_autosave_revision(revision, project_path, base, session_id=session_id)
    except OSError as error:
        # Beside the project it shares that disk's fate: full, read-only or gone. One more place, always on this computer.
        if not project_path or _autosave_path_for_identity("", project_path, base).parent == _local_autosaves(base):
            raise
        logging.getLogger(__name__).warning("工程旁边写不进恢复点，改写在本机：%s", error)
        with _autosaves_on_this_computer():
            return _write_autosave_revision(revision, project_path, base, session_id=session_id)


def _write_autosave_revision(revision, project_path, base, *, session_id):
    import time

    to_payload = revision.to_payload
    from .studio_revisions import PersistenceRevision
    if isinstance(revision, PersistenceRevision):
        return _save_frozen_autosave_revision(revision, project_path, base, session_id=session_id)
    materialize_started = time.perf_counter()
    payload = to_payload()
    materialize_ms = (time.perf_counter() - materialize_started) * 1000.0
    payload["autosave"] = {
        "saved_at": _utc_now(),
        "project_path": str(Path(project_path).resolve()) if project_path else "",
        "session_id": session_id,
        "generation": int(getattr(revision, "generation", 0)),
    }
    from .media_graph_integrity import graph_integrity
    payload["autosave"]["media_graph_integrity"] = graph_integrity(payload)
    generation = int(getattr(revision, "generation", 0))
    # 2026-10-22: the newer-generation check parsed the whole previous file
    # (62 MB in report-eb10) on every autosave. The generation is now
    # remembered per target, with the sidecar as the on-disk record.
    target, newer_on_disk, files = _autosave_target(str(payload.get("project_id") or ""), project_path, base,
                                             session_id, generation)
    _verify_autosave(target, files)
    if newer_on_disk:
        return target, dict(materialize_ms=materialize_ms, serialize_ms=0., persist_ms=0., fsync_ms=0.)
    if target.parent.name == "autosave":   # a recovery point in the project's own folder carries its documents
        _clip_documents("export_for_save", payload, target)
    serialize_started = time.perf_counter()
    # Recovery files are machine-read. Pretty printing walks every nested item
    # in Python while the editor competes for the GIL. Compact JSON preserves
    # the complete payload and lets the standard encoder use its C fast path.
    # The same top-level parts also produce the content fingerprint below, so
    # the project is encoded once instead of twice.
    parts = _canonical_json_parts(payload)
    content = (_join_canonical_object(parts) if parts is not None
               else json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)) + "\n"
    serialize_ms = (time.perf_counter() - serialize_started) * 1000.0
    _check_json_recovery_target(target)
    phases = _atomic_json_blob_write(target, content, verify_target=lambda: _verify_autosave(target, files))
    fingerprint_started = time.perf_counter()
    _write_autosave_fingerprint_sidecar(
        target, payload, fingerprint=_content_fingerprint_payload(payload, parts=parts),
        generation=generation,
    )
    if session_id:
        _remember_generation(target, generation)
    phases.update({
        "materialize_ms": materialize_ms,
        "serialize_ms": serialize_ms,
        "fingerprint_ms": (time.perf_counter() - fingerprint_started) * 1000.0,
    })
    return target, phases


def session_autosave_path(project_id: str, project_path, session_id: str, base=None) -> Path:
    """The recovery file one editor session writes for this project."""
    target = _autosave_path_for_identity(project_id, project_path, base)
    if not session_id:
        return target
    if not session_id.isalnum():
        raise ValueError("invalid autosave session id")
    return require_private_output(target.with_name(f"{target.stem}.{session_id}{target.suffix}"))


def _autosave_target(project_id: str, project_path, base, session_id: str, generation: int) -> tuple[Path, bool, tuple]:
    """Per-session autosave path, and whether a newer generation is already there."""
    target = session_autosave_path(project_id, project_path, session_id, base)
    from .project_recovery_inspection import recovery_files, signature
    files = signature(target)
    if not session_id:
        return target, False, files
    # Writers from one page are serialized by its write lock. A shutdown
    # flush may win that lock before an already captured background write.
    if target.is_symlink() or (not target.is_file() and any(p.exists() or p.is_symlink()
                                                             for p in recovery_files(target)[1:])):
        raise OSError('恢复位置已有独立资料，未覆盖')
    if target.is_file():
        with _AUTOSAVE_TEXT_CACHES_LOCK:
            previous_generation = _AUTOSAVE_GENERATIONS.get(str(target))
            written = _AUTOSAVE_FILES.get(str(target))
            seal = _AUTOSAVE_SEALS.get(str(target))
        if previous_generation is not None and written is not None and written != files:
            from .unified_storage import missing_seal_tail
            if not missing_seal_tail(target, written, files, seal):
                raise OSError('恢复文件已由其他程序更改，未覆盖')
            if previous_generation > generation:
                raise OSError('较新的恢复文件不完整，不能以较早的修改覆盖')
        if previous_generation is None and project_path:
            try:
                recovered = load_recovery_point(target, project_path)
                note = recovered._recovery_note
                if (recovered.project_id != project_id or note.get('session_id') != session_id
                        or getattr(recovered, '_short_recovery_point', None) or signature(target) != files):
                    raise ValueError('recovery identity')
                previous_generation = note.get('generation')
                if type(previous_generation) is not int or previous_generation < 0:
                    raise ValueError('recovery generation')
            except (ValueError, TypeError, AttributeError) as exc:
                raise OSError('无法核对现有恢复文件，未覆盖') from exc
        elif previous_generation is None:
            previous_generation = _autosave_generation_on_disk(target)
        if previous_generation is not None and previous_generation > generation:
            return target, True, files
    return target, False, files


def _verify_autosave(target, expected):
    from .project_recovery_inspection import signature
    if signature(target) != expected:
        raise OSError('恢复位置在保存时发生变化，未覆盖')


def _check_json_recovery_target(target):
    """The generation cache cannot tell whether this file now requires a later reader."""
    from .unified_storage import _saved
    from ..storage.studio_checkpoint import NewerProject, _scan
    if target.is_file() and (prefix := _saved(target)):
        try:
            _scan(prefix)
        except NewerProject:
            raise
        except (ValueError, RecursionError):
            pass  # A torn recovery point can still be replaced by the current one.


def _save_frozen_autosave_revision(revision, project_path, base, *, session_id: str) -> tuple[Path, dict[str, float]]:
    """``save_autosave_revision`` for a frozen PersistenceRevision.

    Same file and fingerprint as encoding ``revision.to_payload()``, but text
    of values unchanged since this target's previous autosave is reused
    (``frozen_json_text``): one edited cue costs one cue, not the project.
    """
    import time
    from .frozen_json_text import fingerprint_pieces, object_pieces, persistence_parts
    from .media_graph_integrity import GRAPH_FIELDS, graph_integrity
    from .studio_revisions import thaw_json
    from ..diagnostics.save_trace import phase

    generation = int(revision.generation)
    target, newer_on_disk, files = _autosave_target(revision.project_id, project_path, base, session_id, generation)
    _verify_autosave(target, files)
    if newer_on_disk:
        return target, dict(materialize_ms=0., serialize_ms=0., persist_ms=0., fsync_ms=0.)
    started = time.perf_counter()
    with phase('recovery.media_integrity'):
        graph = {name: thaw_json(getattr(revision, name)) for name in GRAPH_FIELDS}
        integrity = graph_integrity(graph)
    autosave = {
        "saved_at": _utc_now(),
        "project_path": str(Path(project_path).resolve()) if project_path else "",
        "session_id": session_id,
        "generation": generation,
        "media_graph_integrity": integrity,
    }
    cache = _autosave_text_cache(target)
    encoded_before, reused_before = cache.encoded, cache.reused
    from dataclasses import replace
    from .document_read import field_map
    revision = replace(revision, studio_state=field_map(revision.studio_state),
                       generation_metadata=field_map(revision.generation_metadata))
    if target.parent.name == "autosave":   # a recovery point in the project's own folder carries its documents
        _clip_documents("export_for_save", lambda: {
            "video_tracks": graph["video_tracks"], "studio_state": _frozen_nests_with_documents(revision.studio_state)},
            target)
    materialize_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    _prefetch_evidence(cache, revision, caption_state=True, wait=True)
    with phase('recovery.assemble'):
        parts = persistence_parts(revision, cache)
        if revision.recovery_extensions is not None:
            autosave['unverified_projection'] = True
            groups = json.loads(revision.recovery_extensions or b'{}')
            for name, value in groups.pop('fields', {}).items():
                if name not in parts and name != 'autosave':
                    parts[name] = [_canonical_json(value, 1)]
            if groups:
                autosave['checkpoint_groups'] = groups
        rows = _evidence_row_texts(revision, cache)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        checkpoint = _AUTOSAVE_CHECKPOINTS.get(str(target))
    overlay = None
    if checkpoint is not None and checkpoint.matches(target):
        overlay = checkpoint.overlay_pieces(parts, rows, autosave, generation, revision.studio_state, cache)
    if overlay is None:
        autosave["checkpoint_id"] = uuid.uuid4().hex
    parts["autosave"] = [_canonical_json(autosave, 1)]
    fingerprint = fingerprint_pieces(revision, parts, cache)
    serialize_ms = (time.perf_counter() - started) * 1000.0
    _check_json_recovery_target(target)

    def verify_target():
        _verify_autosave(target, files)

    if overlay is not None:
        # Stage 2 (2026-10-22): only the changed parts, next to the checkpoint.
        phases = _atomic_json_blob_write(_autosave_overlay_path(target), _text_chunks(overlay), verify_target=verify_target)
        phases["overlay_chars"] = sum(len(piece) for piece in overlay)
    else:
        pieces = object_pieces(parts)
        pieces.append("\n")
        # Large chunks: every buffer flush releases the GIL, and getting it back
        # while the editor runs costs up to a switch interval. Writing ~20,000
        # small pieces made one autosave take 21 s in the 2090-cue soak.
        phases = _atomic_json_blob_write(target, _text_chunks(pieces), verify_target=verify_target)
        _discard_autosave_overlay(target)
        _remember_checkpoint(target, _AutosaveCheckpoint.after_write(
            target, autosave["checkpoint_id"], generation, parts, rows, revision.studio_state, cache))
    cache.finish()
    fingerprint_started = time.perf_counter()
    with phase('recovery.fingerprint'):
        digest = hashlib.sha256()
        for chunk in _text_chunks(fingerprint):
            digest.update(chunk.encode("utf-8", "whole-characters"))
        _write_autosave_fingerprint_sidecar(
            target, {"project_id": revision.project_id}, fingerprint=digest.hexdigest(), generation=generation,
        )
    if session_id:
        _remember_generation(target, generation)
    phases.update({
        "materialize_ms": materialize_ms,
        "serialize_ms": serialize_ms,
        "fingerprint_ms": (time.perf_counter() - fingerprint_started) * 1000.0,
        "pieces_encoded": cache.encoded - encoded_before,
        "pieces_reused": cache.reused - reused_before,
    })
    return target, phases


# --------------------------------------------------------------------------
# Autosave checkpoint + overlay (2026-10-22, report-eb10 stage 2)
#
# A 62 MB project rewrote 62 MB every ~20 s. Now the first autosave of a
# session writes the whole project (the checkpoint, same format as before,
# plus a random ``checkpoint_id`` in its autosave block); later ones write
# ``<checkpoint>.overlay`` with only the top-level fields and evidence rows
# that differ from it. ``load_project`` applies a matching overlay, so every
# reader of an autosave sees the latest state. Programs older than this see
# only the checkpoint (``*.overlay`` is not a project file): older content,
# never a broken mix. A full checkpoint is written again when the overlay
# grows past an eighth of the project, or the checkpoint changed on disk.

OVERLAY_SUFFIX = ".overlay"
OVERLAY_FORMAT = "2byteasr-autosave-overlay"


def _autosave_overlay_path(target: Path) -> Path:
    return Path(target).with_name(Path(target).name + OVERLAY_SUFFIX)


def _discard_autosave_overlay(target: Path) -> None:
    path = require_private_output(_autosave_overlay_path(target))
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def autosave_effective_mtime_ns(candidate: Path) -> int:
    """mtime of an autosave including its overlay (when present)."""
    mtime = Path(candidate).stat().st_mtime_ns
    try:
        return max(mtime, _autosave_overlay_path(candidate).stat().st_mtime_ns)
    except OSError:
        return mtime


def discard_own_autosave(candidate):
    """A matching session suffix does not prove that this is still our write."""
    from .project_recovery_inspection import signature
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        expected = _AUTOSAVE_FILES.get(str(candidate))
    if not expected or expected != signature(candidate):
        return False
    discard_autosave(candidate)
    return True


def discard_autosave(candidate: Path) -> None:
    """Delete a recovery point: the autosave, its overlay and its sidecar."""
    candidate = Path(candidate)
    paths = (candidate, _autosave_overlay_path(candidate), candidate.with_name(f"{candidate.stem}.fingerprint.json"))
    for path in paths:
        require_private_output(path)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        _forget_autosave(str(candidate))
        _AUTOSAVE_SOURCES.pop(str(candidate), None)
    for path in paths:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    from .declined_recovery import forget
    forget(candidate)


def continue_autosave_from(target: Path, source: Path) -> None:
    """The session that writes ``target`` starts from the recovery file ``source``."""
    from .declined_recovery import lineage, stamp
    rows = [stamp(source), *lineage(source)]
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        _AUTOSAVE_SOURCES[str(target)] = rows
        while len(_AUTOSAVE_SOURCES) > 64:
            _AUTOSAVE_SOURCES.pop(next(iter(_AUTOSAVE_SOURCES)))


def remember_checkpoint_sources(target):
    """Rust already owns the checkpoint. Store ancestry only, never a synthetic content hash."""
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        sources = _AUTOSAVE_SOURCES.get(str(target))
    if sources:
        sidecar = target.with_name(target.stem + '.fingerprint.json')
        require_private_output(sidecar)
        _atomic_json_write(sidecar, {'continues': sources})


def decline_autosave(candidate: Path) -> None:
    """Delete a recovery point nobody wants, and stop offering the older ones it went on from."""
    from .declined_recovery import decline, lineage
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        older = _AUTOSAVE_SOURCES.get(str(candidate))
    require_private_output(Path(candidate))
    from .declined_recovery import stamp
    row = stamp(candidate)
    decline(Path(candidate).parent, older if older is not None else lineage(candidate))
    try:
        discard_autosave(candidate)
    except PermissionError:
        # A blocked deletion must not undo an explicit decision. The mark
        # stops matching as soon as another session changes this file.
        decline(Path(candidate).parent, [row])
        raise


def _prefetch_evidence(cache, revision, *, caption_state: bool = False, wait: bool = False) -> None:
    """Rows not encoded yet (first save of a session) go to the resident worker."""
    from .studio_revisions import CaptionField, DeferredJSON, FrozenMap, FrozenBlob, FrozenReceiptRows
    from .recognition_evidence_store import EvidenceRef
    evidence = getattr(revision, "asr_evidence", None)
    evidence_values = [value for _key, value in evidence.items] if isinstance(evidence, FrozenMap) else []
    if isinstance(evidence, FrozenBlob):
        evidence_values.append(evidence)
    blobs, nodes, fields = [], [], []
    if caption_state:
        # Formal saves also contain the independent captions' word receipts.
        # Their JSON encoding belongs on the same resident process as ASR
        # evidence, so the writer thread does not compete with GUI Python.
        def collect(value):
            if isinstance(value, (FrozenBlob, FrozenReceiptRows, EvidenceRef)):
                blobs.append(value)
            elif isinstance(value, DeferredJSON):
                nodes.append(value)
            elif isinstance(value, CaptionField):
                fields.append(value)
            elif isinstance(value, FrozenMap):
                for _key, item in value.items:collect(item)
        collect(getattr(revision, 'studio_state', None))
        # Project metadata can be one very large blob. Counting blobs alone
        # sent thousands of evidence rows to the process but left that entire
        # translation/history graph on the GUI's competing Python thread.
        metadata=getattr(revision,'generation_metadata',None)
        if isinstance(metadata,FrozenMap):collect(metadata)
        if isinstance(metadata,FrozenBlob) and len(metadata.data)>=256*1024:blobs.append(metadata)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        sources = (*_AUTOSAVE_TEXT_CACHES.values(), *_FORMAL_TEXT_CACHES.values())
    reused, characters = cache.reuse_from([*evidence_values, *blobs, *nodes, *fields], sources)
    from ..diagnostics.save_trace import current as current_save_trace, phase
    trace = current_save_trace()
    if trace:
        trace.counters['shared_encoded_chunks'] = reused
        trace.counters['shared_encoded_characters'] = characters
    with phase('encode.evidence'):
        cache.prefetch(evidence_values, wait=wait)
    if caption_state:
        with phase('encode.blobs'):
            cache.prefetch(blobs, wait=wait)
        with phase('encode.caption_roots'):
            cache.prefetch_captions(fields, wait=wait)
        with phase('encode.journal'):
            count = cache.prefetch_journal(nodes, wait=wait)
            cache.pin_journal(nodes)
            if trace:
                trace.counters['journal_nodes_submitted_successfully'] = count
                trace.counters['journal_nodes_cached'] = sum(cache.known(node) for node in nodes) - count


def _evidence_row_texts(revision, cache) -> dict[str, str] | None:
    """Canonical text of each evidence row (cache hits after persistence_parts)."""
    from .studio_revisions import FrozenMap
    evidence = revision.asr_evidence
    if not isinstance(evidence, FrozenMap):
        return None
    return {key: cache.frozen(value) for key, value in evidence.items}


def _journal_index(state, cache):
    """Transient index of canonical node text. Never pin the document or its roots."""
    from .studio_revisions import EDIT_JOURNAL_KEY, FrozenMap
    from .frozen_json_text import frozen_part
    if not isinstance(state, FrozenMap):
        return None
    journal = dict(state.items).get(EDIT_JOURNAL_KEY)
    nodes = dict(journal.items).get('nodes') if isinstance(journal, FrozenMap) else None
    if not isinstance(nodes, FrozenMap):
        return None
    index = {}
    for key, node in nodes.items:
        digest = hashlib.sha256()
        encoded = frozen_part(node, cache) if isinstance(node, FrozenMap) else [cache.frozen(node)]
        for piece in _text_chunks(encoded):
            digest.update(piece.encode('utf-8'))
        index[key] = digest.digest()
    return index


def _journal_overlay(state, previous, cache):
    """Keep the header and modified nodes, inheriting only byte-identical entries."""
    from .studio_revisions import EDIT_JOURNAL_KEY, FrozenMap
    from .frozen_json_text import frozen_part
    index = _journal_index(state, cache)
    if not index:
        return None
    keep = {k for k, digest in index.items() if previous.get(k) == digest}
    if not keep:
        return None
    def update(obj, key, value):
        return FrozenMap(tuple((k, value if k == key else v) for k, v in obj.items))
    journal = dict(state.items)[EDIT_JOURNAL_KEY]
    changed = FrozenMap(tuple((k, v) for k, v in dict(journal.items)['nodes'].items if k not in keep))
    reduced = update(state, EDIT_JOURNAL_KEY, update(journal, 'nodes', changed))
    return sorted(keep), frozen_part(reduced, cache)


class _AutosaveCheckpoint:
    """What the last full autosave of one target contained."""

    def __init__(self, checkpoint_id, generation, parts, rows, size, mtime_ns):
        import sys
        # Only on full writes. Do not rescan any text on incremental saves.
        self.text_bytes = (sum(map(sys.getsizeof, (rows or {}).values())) +
                           sum(sum(map(sys.getsizeof, chunks)) for chunks in parts.values()))
        self.checkpoint_id = checkpoint_id
        self.generation = generation
        self.parts = parts
        self.rows = rows
        self.size = size
        self.mtime_ns = mtime_ns
        self.journal = None

    @classmethod
    def after_write(cls, target, checkpoint_id, generation, parts, rows, state=None, cache=None):
        info = Path(target).stat()
        # A whole pinned evidence blob has no row index. Keep its exact
        # canonical text under the same budget for unchanged-evidence edits.
        excluded = {"autosave"} if rows is None else {"autosave", "asr_evidence"}
        journal = None
        if state is not None and sum(map(len, parts.get('studio_state', ()))) > 8 * 1024**2:
            journal = _journal_index(state, cache)
            if journal:
                excluded.add('studio_state')
        kept = {key: value for key, value in parts.items() if key not in excluded}
        result = cls(checkpoint_id, generation, kept, None if rows is None else dict(rows),
                     info.st_size, info.st_mtime_ns)
        result.journal = journal
        if journal:
            result.text_bytes += sum(len(k.encode()) + 128 for k in journal)
        return result

    def matches(self, target) -> bool:
        try:
            info = Path(target).stat()
        except OSError:
            return False
        return info.st_size == self.size and info.st_mtime_ns == self.mtime_ns

    def overlay_pieces(self, parts, rows, autosave, generation, state=None, cache=None) -> list[str] | None:
        """Overlay text pieces, or None when a full checkpoint is cheaper."""
        if self.journal:
            delta = _journal_overlay(state, self.journal, cache)
            if not delta:
                return None
            keep, compact = delta
            parts = dict(parts, studio_state=compact)
        replace = [key for key in sorted(parts) if key not in {"autosave", "asr_evidence"}
                   and self.parts.get(key) != parts[key]]
        stored = self.rows
        if stored is None or rows is None:
            # Never synthesize row changes without both indices. A changed
            # blob, or switching representations, needs a fresh checkpoint.
            if stored is not rows or self.parts.get("asr_evidence") != parts["asr_evidence"]:
                return None
            stored, rows = {}, {}
        changed = sorted(key for key, text in rows.items()
                         if stored.get(key) is not text and stored.get(key) != text)
        deleted = sorted(key for key in stored if key not in rows)
        pieces = ['{"base":', _canonical_json({"checkpoint_id": self.checkpoint_id,
                                               "generation": self.generation}, 1),
                  ',"evidence_delete":', json.dumps(deleted, ensure_ascii=False), ',"evidence_set":{']
        for index, key in enumerate(changed):
            pieces.extend(("," if index else "", json.dumps(key, ensure_ascii=False), ":", rows[key]))
        pieces.extend(('},"format":', json.dumps(OVERLAY_FORMAT), ',"generation":', str(int(generation)),
                       ',"replace":{"autosave":', _canonical_json(autosave, 1)))
        for key in replace:
            pieces.extend((",", json.dumps(key, ensure_ascii=False), ":"))
            pieces.extend(parts[key])
        if self.journal:
            pieces.extend(('},"version":2,"journal_keep":', json.dumps(keep)))
        else:
            pieces.append('},"version":1}\n')
        size = sum(len(piece) for piece in pieces)
        if size > max(4 * 1024 * 1024, self.size // 8):
            return None
        if self.journal:
            # Authenticate no data here; this checksum detects torn or
            # accidentally modified recovery metadata, including omitted IDs.
            digest = hashlib.sha256()
            for part in _text_chunks(pieces):
                digest.update(part.encode('utf-8'))
            pieces.append(',"overlay_sha256":"' + digest.hexdigest() + '"}\n')
        return pieces


_AUTOSAVE_CHECKPOINTS: dict[str, _AutosaveCheckpoint] = {}
_CHECKPOINT_BUDGET = 128 * 1024 * 1024


def _forget_autosave(key):
    # Caller holds the cache lock. Active writers own their own references.
    _AUTOSAVE_CHECKPOINTS.pop(key, None)
    _AUTOSAVE_GENERATIONS.pop(key, None)
    _AUTOSAVE_FILES.pop(key, None)
    _AUTOSAVE_SEALS.pop(key, None)
    _AUTOSAVE_TEXT_CACHES.pop(key, None)


def release_autosave_session(session_id):
    """Drop all paths used by this window, including paths before Save As."""
    if not session_id:
        return
    suffix = f'.{session_id}{PROJECT_SUFFIX}'
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        keys = _AUTOSAVE_CHECKPOINTS.keys() | _AUTOSAVE_GENERATIONS.keys() | _AUTOSAVE_TEXT_CACHES.keys()
        for key in keys:
            if key.endswith(suffix):
                _forget_autosave(key)


def _remember_checkpoint(target, checkpoint):
    key = str(target)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        _AUTOSAVE_CHECKPOINTS.pop(key, None)
        if checkpoint is None:
            return
        _AUTOSAVE_CHECKPOINTS[key] = checkpoint
        while (len(_AUTOSAVE_CHECKPOINTS) > 3 or
               sum(c.text_bytes for c in _AUTOSAVE_CHECKPOINTS.values()) > _CHECKPOINT_BUDGET):
            oldest = next(iter(_AUTOSAVE_CHECKPOINTS))
            _AUTOSAVE_CHECKPOINTS.pop(oldest)
            _AUTOSAVE_TEXT_CACHES.pop(oldest, None)


def _remember_generation(target, generation, *, seal=None):
    from .project_recovery_inspection import signature
    key = str(target)
    files = signature(target)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        _AUTOSAVE_FILES[key] = files
        _AUTOSAVE_SEALS[key] = seal
        previous = _AUTOSAVE_GENERATIONS.pop(key, generation)
        _AUTOSAVE_GENERATIONS[key] = max(generation, previous)
        while len(_AUTOSAVE_GENERATIONS) > 64:
            oldest = next(iter(_AUTOSAVE_GENERATIONS))
            _AUTOSAVE_GENERATIONS.pop(oldest)
            _AUTOSAVE_FILES.pop(oldest, None)
            _AUTOSAVE_SEALS.pop(oldest, None)


def _autosave_overlay(project_path: Path, payload: Mapping[str, Any]) -> dict | None:
    """The overlay written on top of this autosave checkpoint, or None."""
    overlay_path = _autosave_overlay_path(project_path)
    autosave = payload.get("autosave") if isinstance(payload, Mapping) else None
    checkpoint_id = autosave.get("checkpoint_id") if isinstance(autosave, Mapping) else None
    if not checkpoint_id or not overlay_path.is_file():
        return None
    try:
        raw = overlay_path.read_bytes()
        overlay = json.loads(raw)
    except (OSError, ValueError):
        return None
    base = overlay.get("base") if isinstance(overlay, Mapping) else None
    if (not isinstance(base, Mapping) or overlay.get("format") != OVERLAY_FORMAT
            or overlay.get("version") not in (1, 2) or base.get("checkpoint_id") != checkpoint_id
            or not isinstance(overlay.get("replace"), Mapping)):
        return None
    if overlay['version'] == 1 and ('journal_keep' in overlay or 'overlay_sha256' in overlay):
        return None
    if overlay['version'] == 2:
        from .studio_revisions import EDIT_JOURNAL_KEY
        try:
            prefix, sep, suffix = raw.rpartition(b',"overlay_sha256":"')
            if not sep or suffix != hashlib.sha256(prefix).hexdigest().encode('ascii') + b'"}\n':
                return None
            keep = overlay['journal_keep']
            old = payload['studio_state'][EDIT_JOURNAL_KEY]['nodes']
            new = overlay['replace']['studio_state'][EDIT_JOURNAL_KEY]['nodes']
            if (not isinstance(old, dict) or not isinstance(new, dict)
                    or not isinstance(keep, list) or not keep or len(set(keep)) != len(keep)
                    or any(k not in old or k in new for k in keep)
                    or base['generation'] != autosave['generation']
                    or type(overlay['generation']) is not int or overlay['generation'] < base['generation']
                    or overlay['replace']['autosave']['generation'] != overlay['generation']):
                return None
            new.update((k, old[k]) for k in keep)
            head = overlay['replace']['studio_state'][EDIT_JOURNAL_KEY].get('head')
            visited = set()
            while head:
                if head in visited or head not in new or not isinstance(new[head], Mapping):
                    return None
                visited.add(head)
                head = new[head].get('parent')
        except (KeyError, TypeError):
            return None
    return overlay


def _apply_autosave_overlay(payload: dict, overlay: Mapping[str, Any]) -> dict:
    payload.update(overlay["replace"])
    evidence = payload.get("asr_evidence")
    if not isinstance(evidence, dict):
        evidence = payload["asr_evidence"] = {}
    for key in overlay.get("evidence_delete") or ():
        evidence.pop(key, None)
    rows = overlay.get("evidence_set")
    if isinstance(rows, Mapping):
        evidence.update(rows)
    return payload


def _text_chunks(pieces, limit: int = 4 * 1024 * 1024):
    """Join string pieces into chunks of about ``limit`` characters."""
    buffer, size = [], 0
    for piece in pieces:
        if isinstance(piece, bytes):
            if buffer:
                yield "".join(buffer)
                buffer, size = [], 0
            yield piece
            continue
        # One journal node can be tens of MB. Avoid a single enormous
        # Unicode join and UTF-8 conversion while holding the editor GIL.
        if len(piece) >= limit:
            if buffer:
                yield "".join(buffer)
                buffer, size = [], 0
            for start in range(0, len(piece), limit):
                yield piece[start:start + limit]
            continue
        buffer.append(piece)
        size += len(piece)
        if size >= limit:
            yield "".join(buffer)
            buffer, size = [], 0
    if buffer:
        yield "".join(buffer)


_AUTOSAVE_TEXT_CACHES: dict[str, object] = {}
_AUTOSAVE_TEXT_CACHES_LOCK = threading.Lock()


def _autosave_text_cache(target: Path):
    """The text cache of one autosave target; a few targets at most.

    One target is written by one page at a time (its write lock)."""
    from .frozen_json_text import FrozenTextCache
    key = str(target)
    with _AUTOSAVE_TEXT_CACHES_LOCK:
        cache = _AUTOSAVE_TEXT_CACHES.pop(key, None) or FrozenTextCache(preserve_journal=True)
        _AUTOSAVE_TEXT_CACHES[key] = cache
        while len(_AUTOSAVE_TEXT_CACHES) > 3:
            _AUTOSAVE_TEXT_CACHES.pop(next(iter(_AUTOSAVE_TEXT_CACHES)))
    return cache


# Highest autosave generation this process wrote to each per-session target.
_AUTOSAVE_GENERATIONS: dict[str, int] = {}
_AUTOSAVE_FILES: dict[str, tuple] = {}
_AUTOSAVE_SEALS: dict[str, bytes | None] = {}
# Own recovery file -> the ones its session went on from (declined_recovery). A closing window
# drops its other caches before its last write, which still has to note these.
_AUTOSAVE_SOURCES: dict[str, list] = {}


def _autosave_generation_on_disk(target: Path) -> int | None:
    """Generation of an existing autosave this process did not write."""
    sidecar = autosave_fingerprint_sidecar(target)
    if "generation" in sidecar:
        try:
            return int(sidecar["generation"])
        except (TypeError, ValueError):
            pass
    try:
        # Sidecars before 2026-10-22 carry no generation: parse once.
        from .project_read_cache import read_payload
        previous = read_payload(target)
        overlay = _autosave_overlay(target, previous)
        if overlay is not None:
            return int(overlay["generation"])
        return int((previous.get("autosave") or {}).get("generation", -1))
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return None


def _canonical_json(value: Any, depth: int = 1) -> str:
    """``json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))``.

    The first ``depth`` levels are encoded child by child and joined, which
    gives the same text. The C encoder holds the GIL for a whole call; one
    call over a 60 MB project kept the GUI thread waiting ~0.3 s per autosave
    (report-eb10). Between children other threads get their turn. Only
    dicts with all-``str`` keys are split; the encoder sorts and coerces other
    key types itself.
    """
    if depth > 0 and isinstance(value, dict) and value and all(type(key) is str for key in value):
        return "{" + ",".join(
            json.dumps(key, ensure_ascii=False) + ":" + _canonical_json(value[key], depth - 1)
            for key in sorted(value)
        ) + "}"
    if depth > 0 and isinstance(value, (list, tuple)) and value:
        return "[" + ",".join(_canonical_json(item, depth - 1) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _canonical_json_parts(payload: Mapping[str, Any]) -> dict[str, str] | None:
    """Canonical text of each top-level value, or None if a key is not ``str``."""
    if not all(type(key) is str for key in payload):
        return None
    return {key: _canonical_json(value, 1) for key, value in payload.items()}


def _join_canonical_object(parts: Mapping[str, str]) -> str:
    return "{" + ",".join(
        json.dumps(key, ensure_ascii=False) + ":" + parts[key] for key in sorted(parts)
    ) + "}"


def _content_fingerprint_payload(payload: dict, *, parts: Mapping[str, str] | None = None) -> str:
    """Canonical content hash shared by loaded projects and autosave payloads.

    ``parts`` are the already encoded top-level values of ``payload`` (from
    ``_canonical_json_parts``); unchanged values are reused, not re-encoded.
    """
    source = payload
    payload = dict(payload)
    payload.pop("autosave", None)
    payload.pop("updated_at", None)
    payload.pop("created_at", None)
    state = payload.get("studio_state")
    if isinstance(state, dict):
        payload["studio_state"] = {
            key: value for key, value in state.items()
            if key not in {"last_opened", "review_risks", "review_confirmations", "cue_statuses"}
        }
        from .edit_journal import KEY, outline
        if KEY in state:
            # The same steps can be held and saved in two forms; which steps there are is what counts.
            payload["studio_state"][KEY] = outline(state[KEY])
    payload.pop("project_id", None)
    if parts is not None and all(type(key) is str for key in payload):
        encoded = _join_canonical_object({
            key: parts[key] if key in parts and value is source.get(key) else _canonical_json(value, 1)
            for key, value in payload.items()
        })
    else:
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8", "whole-characters")).hexdigest()


def project_content_fingerprint(project: SubtitleProject) -> str:
    """Hash meaningful project content while ignoring runtime/recovery noise."""
    from ..timeline.studio_edit_sequence import persist_sequence
    persist_sequence(project)
    project.validate()
    payload = _private_project_payload(project, write_history=False)
    state = payload.get("studio_state")
    if isinstance(state, Mapping):
        from .edit_journal import KEY
        # The hash looks at the history's outline only (``_content_fingerprint_payload``).
        history = state.get(KEY)
        payload["studio_state"] = {key: value for key, value in state.items() if key != KEY}
        parts = _canonical_json_parts(payload)
        if history is not None:
            payload["studio_state"] = {**payload["studio_state"], KEY: history}
        return _content_fingerprint_payload(payload, parts=parts)
    # Split the canonical encoding at bounded record boundaries. In the
    # project reader this yields the GIL between evidence rows instead of one
    # C encoder monopolizing it for the complete long bilingual document.
    return _content_fingerprint_payload(payload, parts=_canonical_json_parts(payload))


def _write_autosave_fingerprint_sidecar(
    target: Path, payload: dict, *, fingerprint: str = "", generation: int | None = None,
) -> None:
    """Tiny sidecar so recovery can compare content without parsing 9MB JSON.

    2026-09-18：重复进入实测每次打开都为"官方 vs autosave 指纹比对"完整
    解析一次候选（438-710ms）。边车持有 project_id + content_fingerprint；
    读取方必须校验 sidecar mtime ≥ 候选 mtime，陈旧即回退全量解析。
    2026-10-22：另存 generation，下一次自动保存不必再解析整份旧文件。
    """
    try:
        sidecar = {
            "project_id": str(payload.get("project_id") or ""),
            "content_fingerprint": fingerprint or _content_fingerprint_payload(payload),
            "recovery_sha256": _recovery_digest(target),
        }
        if generation is not None:
            sidecar["generation"] = int(generation)
        with _AUTOSAVE_TEXT_CACHES_LOCK:
            sources = _AUTOSAVE_SOURCES.get(str(target))
        if sources:
            sidecar["continues"] = sources
        _atomic_json_write(
            target.with_name(f"{target.stem}.fingerprint.json"),
            sidecar,
        )
    except OSError:
        pass


def _recovery_digest(candidate: Path) -> str:
    """Bind the fast path to the bytes, even if a damaged drive reports the old mtime."""
    import hashlib
    digest = hashlib.sha256()
    for part in (candidate, _autosave_overlay_path(candidate)):
        if part != candidate and not part.exists():
            continue
        with part.open('rb') as stream:
            digest.update(os.fstat(stream.fileno()).st_size.to_bytes(8, 'big'))
            for chunk in iter(lambda: stream.read(1 << 20), b''):
                digest.update(chunk)
    return digest.hexdigest()


def autosave_fingerprint_sidecar(candidate: Path) -> dict:
    """Fresh fingerprint sidecar for an autosave candidate, or {}."""
    sidecar = candidate.with_name(f"{candidate.stem}.fingerprint.json")
    try:
        # Written after the autosave and its overlay; older means stale.
        if not sidecar.is_file() or sidecar.stat().st_mtime_ns < autosave_effective_mtime_ns(candidate):
            return {}
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    if isinstance(payload, dict) and str(payload.get("content_fingerprint") or ""):
        return payload
    return {}


def recoverable_autosave(
    project_path: str | os.PathLike[str],
    base: str | os.PathLike[str] | None = None,
    *,
    official: SubtitleProject | None = None,
) -> Path | None:
    candidate, _recovered, version = _probe_recoverable_autosave(project_path, base, official=official)
    return None if version is UNREADABLE else candidate


UNREADABLE = object()


def recovery_to_offer(project_path, base=None, *, official=None):
    """``recoverable_autosave``, or else a newer one nobody can read, so that the window can name it."""
    return _probe_recoverable_autosave(project_path, base, official=official)[0]


class _RecoveryOwnerConflict(ProjectValidationError):
    pass


def load_recovery_point(candidate, official_path):
    """A filename and a project ID can both be copied by sync software."""
    from .project_read_cache import release_open_bytes
    from .project_recovery_inspection import signature
    candidate = Path(candidate)
    if candidate.is_symlink() or candidate.resolve() == Path(official_path).resolve():
        raise _RecoveryOwnerConflict('恢复文件必须是独立副本')
    before = signature(candidate)
    release_open_bytes(candidate)
    project = _read_recovery(candidate, official_path)
    note = vars(project).get('_recovery_note') or {}
    source = note.get('project_path')
    if (not isinstance(source, str) or not os.path.isabs(source)
            or os.path.normcase(os.path.normpath(source)) != os.path.normcase(str(Path(official_path).resolve()))
            or signature(candidate) != before):
        raise _RecoveryOwnerConflict('恢复文件已改变或属于不同位置的工程')
    project._loaded_recovery_signature = before
    return project


def _read_recovery(candidate, official_path):
    """A recovery point; when its end was being written as the power went, the one before that, if it still is news."""
    try:
        return load_project(candidate, defer_caption_index=True)
    except (OSError, ValueError, TypeError):
        from ..storage.studio_checkpoint import complete_part, decode
        raw = Path(candidate).read_bytes()
        part = complete_part(raw)
        if part is None or len(part) == len(raw):
            raise
        saved = datetime.fromisoformat(str((decode(part).get("autosave") or {}).get("saved_at")))
        if saved.timestamp() <= Path(official_path).stat().st_mtime:
            raise
        with tempfile.TemporaryDirectory(prefix=".recovery-", dir=Path(candidate).parent, ignore_cleanup_errors=True) as folder:
            whole = Path(folder) / Path(candidate).name
            whole.write_bytes(part)
            project = load_project(whole, defer_caption_index=True)
        vars(project)["_short_recovery_point"] = str(candidate)
        return project


def _probe_recoverable_autosave(project_path, base=None, *, official=None):
    """Also lend the identity-checked document to the current recovery inspection.

    This is a local hand-off, never a process cache of mutable projects. Only a verified
    origin permits adoption, even if a copied fingerprint matches.
    """
    from .project_recovery_inspection import load_when_free, signature
    target = Path(project_path)
    project = official if official is not None else load_project(target)
    canonical = autosave_path(project, target, base)
    candidates = [canonical, *canonical.parent.glob(f"{canonical.stem}.*{PROJECT_SUFFIX}")]
    candidates = sorted((x for x in candidates if x.is_file()), key=autosave_effective_mtime_ns, reverse=True)
    from .declined_recovery import is_declined
    project = official if official is not None else load_project(target, defer_caption_index=True)
    candidates = sorted(recovery_points(project.project_id, target, base), key=autosave_effective_mtime_ns, reverse=True)
    damaged = None
    for candidate in candidates:
        if autosave_effective_mtime_ns(candidate) <= target.stat().st_mtime_ns or is_declined(candidate):
            continue
        try:
            version = signature(candidate)
            recovered = load_when_free(candidate, target)
            if recovered.project_id == project.project_id:
                return candidate, recovered, version
        except PermissionError:
            return candidate, None, None        # newer, and nobody could look inside: the caller says so
        except (OSError, ValueError, TypeError) as exc:
            if isinstance(exc, _RecoveryOwnerConflict):
                project._recovery_owner_uncertain = True
            # Said once the project is open: the work after the last save was in here.
            vars(project).setdefault('_unreadable_recovery_point', str(candidate))
            damaged = damaged or candidate
            continue
    # Newer, unreadable, and nothing older to offer: said (inspect_recovery), not skipped.
    return (damaged, None, UNREADABLE) if damaged else (None, None, None)


def project_from_runtime_cues(
    media_path: str | os.PathLike[str],
    cues: Iterable[Any],
    *,
    report_path: str = "",
    original_outputs: Mapping[str, str] | None = None,
    generation_metadata: Mapping[str, Any] | None = None,
    asr_evidence: Mapping[str, Any] | None = None,
    glossary_ids: Iterable[str] = (),
    media_identity: Mapping[str, Any] | None = None,
    initialize_layout: bool = True,
) -> SubtitleProject:
    studio_cues: list[StudioCue] = []
    segmentation_spans = {}
    speaker_ids: list[str] = []
    used_cue_ids: set[str] = set()
    generation = generation_metadata or {}
    for index, cue in enumerate(cues, 1):
        speaker_id = str(getattr(cue, "speaker", "S00") or "S00")
        if speaker_id not in speaker_ids:
            speaker_ids.append(speaker_id)
        cue_id = str(getattr(cue, "cue_id", index) or index)
        if cue_id in used_cue_ids:
            cue_id = f"{cue_id}-{index}"
        used_cue_ids.add(cue_id)
        spans=getattr(cue,'source_spans',None)
        if spans:
            segmentation_spans[cue_id] = {'parts':copy.deepcopy(spans),
                'timing_basis':str(getattr(cue,'timing_basis','source_evidence')),
                'origin':str(getattr(cue,'grouping_origin','unrecorded')),
                'boundary_receipt':copy.deepcopy(getattr(cue,'grouping_boundary_receipt',{})),
                'language':str(getattr(cue,'segmentation_language',''))}
        text = whole_characters(str(getattr(cue, "text", "") or ""))
        studio_cues.append(
            StudioCue(
                id=cue_id,
                start_ms=round(float(getattr(cue, "start", 0.0)) * 1000),
                end_ms=round(float(getattr(cue, "end", 0.0)) * 1000),
                text=text,
                speaker_id=speaker_id,
                original_text=text,
                evidence_refs=[],
                transform={key: copy.deepcopy(getattr(cue, key))
                           for key in ("display_handoff", "display_timing_receipt")
                           if getattr(cue, key, None)},
            )
        )
    project = SubtitleProject(
        media=StudioMedia(path=str(Path(media_path).resolve())),
        cues=studio_cues,
        speakers=[StudioSpeaker(id=item) for item in speaker_ids],
        generation_metadata=_mapping(generation_metadata),
        asr_evidence=_mapping(asr_evidence),
        glossary_ids=_string_list(list(glossary_ids)),
        report_path=str(report_path or ""),
        original_outputs=_mapping(original_outputs),
    )
    from .speaker_names import initialize_speaker_names
    if segmentation_spans:
        from ..subtitle_rules.segmentation_profiles import VERSION, SPAN_VERSION
        project.generation_metadata['segmentation_source_spans'] = {
            'version':SPAN_VERSION,'policy_version':VERSION,'index_unit':'python_unicode_codepoint',
            'cues':segmentation_spans}
    initialize_speaker_names(project)
    from .speaker_organization import apply_new_project_policy
    apply_new_project_policy(project)
    # Labels whose voiceprints agree strongly become one speaker (2026-10-28).
    from ..recognition.scoped_voiceprint import apply_automatic
    originals = {cue.id: cue.speaker_id for cue in project.cues}
    joined = apply_automatic(project)
    # What a gap's own recognition brought back and no voiceprint could place: one lane (2026-12-23).
    from .recovered_voices import gather
    if gather(project) or joined:
        from .speaker_organization import merged_display_edges
        aliases = {originals[c.id]: c.speaker_id for c in project.cues}
        edges = merged_display_edges(project, originals, aliases,
                    protected_cuts=project.generation_metadata.get('delivery_cut_ms', ()))
        for c in project.cues:
            if c.id in edges:
                c.end_ms, c.transform = edges[c.id][2:]
    from .low_share_speakers import apply_low_share_policy
    grouped = apply_low_share_policy(project)
    if grouped is not None:
        project.cues, project.speakers = grouped.cues, grouped.speakers
        project.generation_metadata, project.studio_state = grouped.generation_metadata, grouped.studio_state
    identity = dict(media_identity or {})
    if not identity and Path(media_path).is_file():
        from ..studio.studio_helpers import probe_media_identity

        try:
            identity = dict(probe_media_identity(media_path))
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            project.generation_metadata["media_contract_probe_error"] = str(exc)
    if identity:
        hydrate_media_contract(project, identity, source_path=media_path)
    # 2026-11-22: background-music lyrics found by recognition, after every
    # speaker policy, on their own hidden speaker.
    from ..recognition.background_lyrics import apply_to_project
    apply_to_project(project)
    punctuation = generation.get("subtitle_punctuation") or {}
    if isinstance(punctuation, Mapping) and punctuation.get("mode") == "add":
        # Speakers are final and the recognizer's own marks are at hand: decide which
        # captions end inside a sentence and get no automatic final mark.
        from ..subtitle_rules.caption_sentence_ends import automatic_end_marks
        overrides = automatic_end_marks(project, project.cues)
        for cue in project.cues:
            if cue.id in overrides:
                cue.appearance_override = overrides[cue.id]
    project.validate()
    if initialize_layout:
        from ..caption_style.subtitle_stacking import initialize_project_layout
        initialize_project_layout(project)
    return project


def create_studio_outputs(
    media_path: str | os.PathLike[str],
    cues: Iterable[Any],
    *,
    txt_path: str,
    srt_path: str = "",
    report_path: str = "",
    segments: Iterable[Any] = (),
    generation_metadata: Mapping[str, Any] | None = None,
    glossary_ids: Iterable[str] = (),
    target_project_path: str | os.PathLike[str] = "",
    recognition_snapshot: Mapping[str, Any] | None = None,
    decoded_audio_seconds: float | None = None,
    on_committed=None,
    adaptive_delivery=None,
) -> dict[str, str]:
    """Create an archived Studio project without mutating ASR outputs."""

    cues = list(cues)
    metadata = _mapping(generation_metadata)
    from ..recognition.recognition_result import recognition_project_path
    job_id = str(metadata.get("job_id") or "")
    analysis_transcript = bool(metadata.get("analysis_transcript"))

    project_path = (
        Path(target_project_path).expanduser().resolve()
        if str(target_project_path or "").strip()
        else recognition_project_path(media_path, job_id or uuid.uuid4().hex)
    )
    # A file of this same job is only read and handed over again below, never written.
    _check_formal_outputs(project_path, reading=bool(job_id))
    existing_job_project = None
    if job_id and project_path.is_file():
        existing_job_project = load_project(project_path)
        prior = existing_job_project.generation_metadata.get("recognition_result") or {}
        if prior.get("job_id") != job_id:
            raise ProjectValidationError("识别输出路径已被其它任务占用；已保留原工程。")
    evidence: dict[str, Any] = {}
    segment_rows = []
    for index, segment in enumerate(segments, 1):
        segment_id = str(getattr(segment, "segment_id", index) or index)
        reference = f"segment:{segment_id}"
        row = {
            "start_ms": round(float(getattr(segment, "start", 0.0)) * 1000),
            "end_ms": round(float(getattr(segment, "end", 0.0)) * 1000),
            "text": str(getattr(segment, "text", "") or ""),
            "speaker_id": str(getattr(segment, "speaker", "S00") or "S00"),
            "primary_source": str(getattr(segment, "primary_source", "") or ""),
            "caption_arbitration": copy.deepcopy(getattr(segment, "caption_arbitration", {}) or {}),
            "moss_text": str(getattr(segment, "moss_text", "") or ""),
            "moss_start": float(getattr(segment, "moss_start", getattr(segment, "start", 0.0)) or 0.0),
            "moss_end": float(getattr(segment, "moss_end", getattr(segment, "end", 0.0)) or 0.0),
            "firered_text": str(getattr(segment, "firered_text", "") or ""),
            "firered_start": float(getattr(segment, "firered_start", 0.0) or 0.0),
            "firered_end": float(getattr(segment, "firered_end", 0.0) or 0.0),
            "firered_alignment_confidence": float(getattr(segment, "firered_alignment_confidence", 0.0) or 0.0),
            "firered_llm_text": str(getattr(segment, "firered_llm_text", "") or ""),
            "qwen_asr_text": str(getattr(segment, "qwen_asr_text", "") or ""),
            "qwen_text": str(getattr(segment, "qwen_text", getattr(segment, "qwen_asr_text", "")) or ""),
            "qwen_confidence": float(getattr(segment, "qwen_confidence", 0.0) or 0.0),
            "final_text": str(getattr(segment, "final_text", getattr(segment, "text", "")) or ""),
            "final_start": float(getattr(segment, "final_start", getattr(segment, "start", 0.0)) or 0.0),
            "final_end": float(getattr(segment, "final_end", getattr(segment, "end", 0.0)) or 0.0),
            "final_text_owner": str(getattr(segment, "final_text_owner", "MOSS") or "MOSS"),
            "final_timing_owner": str(getattr(segment, "final_timing_owner", "MOSS") or "MOSS"),
            "alternate_text": str(getattr(segment, "alternate_text", "") or ""),
            "confidence": float(getattr(segment, "confidence", 0.0) or 0.0),
        }
        # 2026-09-18 VIII：持久化词级时间戳（AI 断句的停顿证据/词级拆分
        # 时间分配依赖它；此前只有读取端、没有写入端，拆分恒走占比估算）。
        # 单位约定：显式 start_ms/end_ms 键=毫秒；start/end=秒（WordUnit
        # 与 API 词级字段的既有约定）。additive 键，旧工程无该键自动回落。
        words_payload = []
        arbitration=row['caption_arbitration']
        if row['primary_source'].startswith('vibevoice_'):
            row['native_model_probability']=None
            row['confidence_kind']=arbitration.get('confidence_kind','unknown')
            if row['confidence_kind']=='unknown':row['confidence']=None
        for word in getattr(segment, "words", None) or ():
            if isinstance(word, Mapping):
                word_text = str(word.get("text") or word.get("word") or "")
                if "start_ms" in word or "end_ms" in word:
                    word_start_ms = float(word.get("start_ms", 0) or 0)
                    word_end_ms = float(word.get("end_ms", word_start_ms) or word_start_ms)
                else:
                    word_start_ms = float(word.get("start", 0) or 0) * 1000.0
                    word_end_ms = float(word.get("end", word_start_ms / 1000.0) or 0) * 1000.0
            else:
                word_text = str(getattr(word, "text", "") or getattr(word, "word", "") or "")
                start_attr = getattr(word, "start_ms", None)
                if start_attr is None:
                    word_start_ms = float(getattr(word, "start", 0.0) or 0.0) * 1000.0
                    word_end_ms = float(getattr(word, "end", getattr(word, "start", 0.0) or 0.0) or 0.0) * 1000.0
                else:
                    word_start_ms = float(start_attr or 0)
                    word_end_ms = float(getattr(word, "end_ms", word_start_ms) or word_start_ms)
            if word_text.strip() and word_end_ms > word_start_ms:
                words_payload.append({
                    "text": word_text,
                    "start_ms": int(round(word_start_ms)),
                    "end_ms": int(round(word_end_ms)),
                })
        word_timing = arbitration.get("word_timing") if isinstance(arbitration, Mapping) else None
        if isinstance(word_timing, Mapping) and word_timing.get("basis") in {"provider_words", "aligner_words"}:
            # 2026-10-14: a cloud provider's (or the aligner's) multi-character
            # words are the measured units; the per-character split is display only.
            measured = [
                {"text": str(word.get("text") or ""), "start_ms": int(word["start_ms"]), "end_ms": int(word["end_ms"])}
                for word in word_timing.get("measured_words") or ()
                if isinstance(word, Mapping) and str(word.get("text") or "").strip()
                and isinstance(word.get("start_ms"), int) and isinstance(word.get("end_ms"), int)
                and word["end_ms"] >= word["start_ms"]
            ]
            if measured:
                words_payload = measured
            arbitration["word_timing"] = {key: value for key, value in word_timing.items() if key != "measured_words"}
            arbitration["word_timing"]["measured_word_count"] = len(measured)
        if words_payload:
            row["words"] = words_payload
        evidence[reference] = row
        segment_rows.append((reference, row))
    original_outputs = {"txt": txt_path}
    if srt_path:
        original_outputs["srt"] = srt_path
    source_metadata = None
    valid_duration_ms = 0
    if job_id and not recognition_snapshot and decoded_audio_seconds is not None:
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        # A new Home result has a full content identity, including same-stat
        # replacements. Probe once freshly, then reuse it during construction.
        source_metadata = GLOBAL_MEDIA_SERVICE.metadata(media_path, refresh=existing_job_project is None)
        decoded_ms = max(0, round(float(decoded_audio_seconds) * 1000))
        video_end_ms = max(0, round(float(source_metadata.video_stream_end_ms or 0.0)))
        # Some formats omit stream duration. Preserve their container bound
        # conservatively rather than cutting a potentially longer video tail.
        unknown_video_end = bool(source_metadata.has_video and video_end_ms <= 0)
        video_bound_ms = int(source_metadata.duration_ms) if unknown_video_end else video_end_ms
        valid_duration_ms = max(decoded_ms, video_bound_ms)
        if valid_duration_ms <= 0:
            raise ProjectValidationError("新识别工程缺少有效媒体时长，已停止交付。")
        metadata["input_duration_evidence"] = {
            "decoded_audio_ms": decoded_ms, "video_stream_end_ms": video_end_ms,
            "container_duration_ms": int(source_metadata.duration_ms),
            "valid_duration_ms": valid_duration_ms,
            "policy": "unknown_video_end_container_bound_preserved" if unknown_video_end else "max_decoded_audio_and_valid_video_end",
        }
    project = project_from_runtime_cues(
        media_path,
        cues,
        report_path=report_path,
        original_outputs=original_outputs,
        generation_metadata=metadata,
        asr_evidence=evidence,
        glossary_ids=glossary_ids,
        media_identity=source_metadata.to_dict() if source_metadata is not None else None,
        initialize_layout=False,
    )
    if valid_duration_ms:
        project.media.duration_ms = valid_duration_ms
        for asset in project.media_pool:
            asset.duration_ms = valid_duration_ms
        for track in (*project.video_tracks, *project.audio_tracks):
            for clip in track.clips:
                clip.source_in_ms = clip.timeline_in_ms = 0
                clip.source_out_ms = clip.timeline_out_ms = valid_duration_ms
        # This is the initial Home graph only. Existing trimmed projects and
        # timeline recognition keep their supplied mapping unchanged.
        project.edit_sequence = {}
    provisional_rows = [
        dict(item)
        for item in metadata.get("asr_provisional_cues", [])
        if isinstance(item, Mapping)
    ]
    if provisional_rows:
        states: dict[str, str] = {
            str(item.get("id") or ""): "invalidated"
            for item in provisional_rows
            if str(item.get("id") or "")
        }
        from .recognition_provenance import replacement_mapping
        replacement,receipts=replacement_mapping(project,provisional_rows,segment_rows)
        project.generation_metadata['asr_replacement_receipts']=receipts
        states.update({cue.id: "final" for cue in project.cues})
        project.generation_metadata["asr_cue_states"] = states
        project.generation_metadata["asr_replacement_mapping"] = replacement
    # Query half-open speech intervals. Preserve the original evidence order
    # even when source speakers overlap or upstream records arrived out of order.
    from bisect import bisect_left,bisect_right
    from itertools import accumulate
    intervals=sorted((int(row['start_ms']),int(row['end_ms']),i,ref)
                     for i,(ref,row) in enumerate(segment_rows))
    starts=[r[0] for r in intervals]
    covered=list(accumulate((r[1] for r in intervals),max))
    for cue in project.cues:
        left=bisect_right(covered,cue.start_ms)
        right=bisect_left(starts,cue.end_ms)
        cue.evidence_refs=[ref for _,ref in sorted((i,ref) for _,end,i,ref in intervals[left:right]
                                                    if end>cue.start_ms)]
    from ..recognition.cue_forced_alignment import attach_project_evidence
    attach_project_evidence(project, cues)
    punctuation_mode = str((metadata.get("subtitle_punctuation") or {}).get("mode") or "original")
    if punctuation_mode in ("add", "none"):
        # The punctuation choice made before recognition; 保留原文 stays implicit.
        from ..subtitle_rules.punctuation_style import state_value
        project.studio_state["punctuation"] = state_value(punctuation_mode)
    output_mode = str((metadata.get("subtitle_output") or {}).get("mode") or "original")
    if output_mode in ("translation", "bilingual") and project.generation_metadata.get("translations"):
        # The display the user chose before recognition (original/translation/bilingual).
        from ..caption_style.bilingual_layout import BilingualSettings, compact_defaults
        project.studio_state["bilingual"] = dict(BilingualSettings(mode=output_mode).to_dict(), **compact_defaults())
        project.studio_state["bilingual_mode"] = True
    # Main/secondary speaker roles for the timeline: decided once here, on a
    # project nobody has arranged yet (older projects only via the menu).
    from ..recognition.speaker_roles import initialize_for_recognition
    initialize_for_recognition(project, cap=speaker_track_preference())
    if existing_job_project is not None:
        from ..recognition.recognition_result import committed_result_reference, cue_identity, digest_payload
        reference = committed_result_reference(existing_job_project, project_path)
        incoming_digest = digest_payload(cue_identity(project))
        # A retried worker sends the pre-correction text. Compare a second
        # complete identity only after verifying the committed result above.
        # Keep the delivered caption untouched even if its rule was deleted.
        matches = incoming_digest == reference["cue_digest"]
        if not matches and existing_job_project.generation_metadata.get("source_cue_digest") == incoming_digest:
            originals = [dict(row, text=cue.original_text) for row, cue in
                         zip(cue_identity(existing_job_project), existing_job_project.cues)]
            matches = digest_payload(originals) == incoming_digest
        if (not matches
                or dict(metadata.get("media_identity") or {}).get("fingerprint") != reference["media_fingerprint"]):
            raise ProjectValidationError("同一识别任务返回了不同结果；已保留先前提交的工程。")
        if adaptive_delivery is not None:
            adaptive_delivery.reused = True
        if on_committed:
            on_committed(existing_job_project)
        return {"project": str(project_path), "txt": str(txt_path),
                "result_ref_json": json.dumps(reference, ensure_ascii=False, sort_keys=True)}
    if project_path.is_file() and not job_id:
        existing = load_project(project_path)
        existing_media = os.path.normcase(os.path.abspath(existing.media.path))
        incoming_media = os.path.normcase(os.path.abspath(os.fspath(media_path)))
        if existing_media and existing_media != incoming_media:
            raise ProjectValidationError(
                "recognition target project belongs to a different media file"
            )
        if not project.cues and existing.cues:
            existing.generation_metadata['last_empty_recognition'] = copy.deepcopy(metadata)
            if metadata.get('transcript_acceptance'):
                existing.generation_metadata['transcript_acceptance'] = copy.deepcopy(metadata['transcript_acceptance'])
            project = existing
        elif analysis_transcript:
            analysis_payload = {
                "updated_at": _utc_now(),
                "generation_metadata": metadata,
                "glossary_ids": _string_list(list(glossary_ids)),
                "cues": project.to_dict().get("cues", []),
                "speakers": project.to_dict().get("speakers", []),
                "asr_evidence": project.asr_evidence,
                "outputs": original_outputs,
            }
            existing.studio_state["analysis_transcript"] = analysis_payload
            # 三十一轮：快速分析的最终带时间轴 cue 直接留在工程里。流式
            # provisional cue 在识别过程中进了列表，完成后若被整批清空，
            # 用户看到的就是"二十分钟识别完字幕全消失"。仅当工程没有
            # 正式字幕（或现有字幕本身就是上次分析稿）时采纳；正式识别
            # （replace_cues）仍然整体替换。
            prior_states = _mapping(existing.generation_metadata).get("asr_cue_states") or {}
            prior_cues_all_from_asr = bool(existing.cues) and all(
                str(prior_states.get(cue.id)) in {"final", "invalidated", "provisional"}
                for cue in existing.cues
            )
            if not existing.cues or prior_cues_all_from_asr:
                existing.cues = project.cues
                existing.speakers = existing.speakers or project.speakers
                if project.generation_metadata.get("asr_cue_states"):
                    merged_meta = dict(existing.generation_metadata or {})
                    merged_meta["asr_cue_states"] = dict(
                        project.generation_metadata["asr_cue_states"]
                    )
                    merged_meta["asr_replacement_mapping"] = dict(
                        project.generation_metadata.get("asr_replacement_mapping", {})
                    )
                    existing.generation_metadata = merged_meta
            project = existing
        else:
            project.project_id = existing.project_id
            project.created_at = existing.created_at
            # Recognition and manual Studio import share one MediaAsset graph.
            # Keep established edits, then hydrate that same graph with the
            # fresh source probe created above.
            project.media = existing.media
            project.media_pool = existing.media_pool
            project.video_tracks = existing.video_tracks
            project.audio_tracks = existing.audio_tracks
            project.av_track_groups = existing.av_track_groups
            project.styles = existing.styles
            project.effects = existing.effects
            project.style_recipes = existing.style_recipes
            project.render_settings = existing.render_settings
            project.studio_state = existing.studio_state
            project.edit_sequence = existing.edit_sequence
            project.edit_history = existing.edit_history
            from ..studio.studio_helpers import probe_media_identity

            try:
                identity = probe_media_identity(media_path)
            except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
                project.generation_metadata["media_contract_probe_error"] = str(exc)
            else:
                hydrate_media_contract(project, identity, source_path=media_path)
    if recognition_snapshot:
        from ..recognition.recognition_input import attach_timeline_result
        project = attach_timeline_result(project, recognition_snapshot)
    if adaptive_delivery is not None and job_id and cues and not analysis_transcript:
        adaptive_delivery.prepare(project)
    acceptance = project.generation_metadata.get('transcript_acceptance') or {}
    if acceptance.get('input_pcm'):
        from ..recognition.transcript_acceptance import digest
        from ..playback.audio_graph import capture_audio_graph
        acceptance['audio_graph_digest'] = digest(capture_audio_graph(project))
        acceptance['source_identities'] = copy.deepcopy(project.generation_metadata.get('input_source_identities') or {})
    if (os.environ.get("TWOBYTEASR_ASR_NEXTGEN") == "1" and not recognition_snapshot
            and not analysis_transcript and not project_path.exists()):
        from ..recognition.nextgen_delivery import enrich_new_project
        enrich_new_project(project)
    # Validate duplicate/conflicting delivery before touching committed files.
    try:
        from ..caption_style.subtitle_stacking import initialize_project_layout
        initialize_project_layout(project)
        if job_id:
            from ..recognition.recognition_result import stamp_result
            stamp_result(project, project_path, job_id=job_id, media_identity=metadata.get("media_identity"))
        project_path.parent.mkdir(parents=True, exist_ok=True)
        for child in ("subtitles", "reports", "source", "autosave", "cache", "preview", "backup", "renders", "exports"):
            require_private_output(project_path.parent / child).mkdir(parents=True, exist_ok=True)
        subtitles_dir = project_path.parent / "subtitles"
        reports_dir = project_path.parent / "reports"
        if txt_path and Path(txt_path).is_file():
            shutil.copy2(txt_path, require_private_output(subtitles_dir / ("analysis_transcript.txt" if analysis_transcript else "transcript.txt")))
        if srt_path and Path(srt_path).is_file():
            shutil.copy2(srt_path, require_private_output(subtitles_dir / ("analysis.srt" if analysis_transcript else "master.srt")))
        if report_path and Path(report_path).is_file():
            shutil.copy2(report_path, require_private_output(reports_dir / 'task-report.json'))
        save_project(project, project_path, compact=True, owned=True, cooperative=False)
    except (OSError, ImportError, ValueError, RuntimeError) as exc:
        from ..recognition.recognition_recovery import checkpoint_failed_delivery
        from .project_paths import save_error_details
        recovery = checkpoint_failed_delivery(project, project_path, exc)
        return {'project':'', 'project_error':str(exc), 'recovery_project':str(recovery),
                'generated_cue_count':len(project.cues), 'project_save_diagnostic':save_error_details(exc, project_path),
                'project_save_traceback':__import__('traceback').format_exc(), 'txt':str(txt_path)}
    reference = None
    if job_id:
        from ..recognition.recognition_result import committed_result_reference
        reference = committed_result_reference(project, project_path)
    if not ((recognition_snapshot or {}).get("range_ms")
            or (recognition_snapshot or {}).get("merge_in_studio")):
        # A range run's result only feeds the open project's replacement
        # (2026-10-25); it is not another project in the library.
        try:
            # 2026-12-08: one frame of the picture as the project's cover, now,
            # so a recognised project is not a grey placeholder in the library.
            from .project_cover import write_project_cover
            write_project_cover(project_path, project, timeout=8)
        except Exception:  # noqa: BLE001 - a cover is optional; the library fills it in later
            pass
        if recognition_snapshot:
            # 2026-11-20 (user): a Studio-run result showed up as "timeline" -
            # media_path is the rendered timeline.wav input. The library names
            # it after the project it came from and its own source media.
            register_recent_project(
                project_path, cue_count=len(project.cues),
                source_media=str(Path(project.media.path).resolve()) if project.media.path else "",
                name=str(project.studio_state.get("project_name") or ""),
                name_origin=project.studio_state.get("project_name_origin"))
        else:
            register_recent_project(project_path, source_media=str(Path(media_path).resolve()), cue_count=len(project.cues))
    outputs = {"project": str(project_path), "txt": str(txt_path)}
    if reference is not None:
        outputs["result_ref_json"] = json.dumps(reference, ensure_ascii=False, sort_keys=True)
    if on_committed:
        on_committed(project)
    return outputs


def analysis_transcript_cues(project: SubtitleProject) -> list[StudioCue]:
    """Return the non-destructive fast transcript stored for Clip Assistant."""
    payload = _mapping(project.studio_state.get("analysis_transcript"))
    cues: list[StudioCue] = []
    for raw in payload.get("cues", []) if isinstance(payload.get("cues"), list) else []:
        if not isinstance(raw, Mapping):
            continue
        try:
            cue = StudioCue(
                id=str(raw.get("id") or ""),
                start_ms=int(raw.get("start_ms") or 0),
                end_ms=int(raw.get("end_ms") or 0),
                text=str(raw.get("text") or ""),
                speaker_id=str(raw.get("speaker_id") or "S00"),
                original_text=str(raw.get("original_text") or raw.get("text") or ""),
                evidence_refs=_string_list(raw.get("evidence_refs")),
            )
            cue.validate()
        except (TypeError, ValueError, ProjectValidationError):
            continue
        cues.append(cue)
    return cues
