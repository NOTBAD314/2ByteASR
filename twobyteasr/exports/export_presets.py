"""Product and user-owned export presets. Stored outside .2byteproj."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .studio_render import encoder_choices, hardware_encoders_for
from ..storage import kept_copy


PRODUCT_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "recommended",
        "label": "推荐",
        "container": "mp4",
        "codec": "h264",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 20,
        "preset_speed": "balanced",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "h264",
    },
    {
        "id": "fast",
        "label": "快速导出",
        "container": "mp4",
        "codec": "h264",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 23,
        "preset_speed": "fast",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "h264",
    },
    {
        "id": "high",
        "label": "高质量",
        "container": "mp4",
        "codec": "h264",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 16,
        "preset_speed": "quality",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "h264",
    },
    {
        "id": "small",
        "label": "小体积",
        "container": "mp4",
        "codec": "hevc",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 24,
        "preset_speed": "balanced",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "hevc-hw",
    },
    {
        "id": "av1",
        "label": "AV1 高压缩",
        "container": "mp4",
        "codec": "av1",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 28,
        "preset_speed": "balanced",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "av1-hw",
    },
    {
        "id": "custom",
        "label": "自定义",
        "container": "mp4",
        "codec": "h264",
        "encoder": "auto",
        "quality_mode": "cq",
        "quality": 20,
        "preset_speed": "balanced",
        "resolution": (0, 0),
        "fps": 0.0,
        "audio_codec": "copy",
        "requires": "",
    },
)


def _user_preset_path() -> Path:
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    return root / "2ByteASR" / "SubtitleStudio" / "export-presets.json"


def _preset_file(raw: bytes):
    payload = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(payload, (dict, list)):       # the first versions stored the bare list
        raise ValueError("not a preset file")
    return payload


def load_user_presets() -> list[dict[str, Any]]:
    try:
        payload = kept_copy.load(_user_preset_path(), _preset_file)
    except (OSError, ValueError):
        return []
    items = payload.get("presets") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    return [dict(item) for item in items if isinstance(item, dict) and item.get("id")]


def save_user_presets(presets: list[dict[str, Any]]) -> None:
    raw = json.dumps({"presets": presets}, ensure_ascii=False, indent=2).encode("utf-8")
    kept_copy.write(_user_preset_path(), raw, _preset_file)


def preset_available(preset: dict[str, Any], ffmpeg_path: str) -> bool:
    requires = str(preset.get("requires") or "")
    if requires == "hevc-hw":
        return bool(hardware_encoders_for("hevc", ffmpeg_path))
    if requires == "av1-hw":
        return bool(hardware_encoders_for("av1", ffmpeg_path))
    if requires in {"h264", "hevc", "av1"}:
        return bool(encoder_choices(ffmpeg_path, requires))
    return True


def visible_product_presets(ffmpeg_path: str, capabilities=...) -> list[dict[str, Any]]:
    if capabilities is ...:
        return [dict(item) for item in PRODUCT_PRESETS if preset_available(item, ffmpeg_path)]
    if capabilities is None:
        return [dict(item) for item in PRODUCT_PRESETS]
    available = capabilities.get('available_by_codec', {})
    result = []
    for item in PRODUCT_PRESETS:
        requirement = item['requires']
        codec = requirement.removesuffix('-hw')
        choices = available.get(codec, ())
        if requirement.endswith('-hw'):
            choices = [name for name in choices if not name.startswith('lib')]
        if not requirement or choices:
            result.append(dict(item))
    return result
