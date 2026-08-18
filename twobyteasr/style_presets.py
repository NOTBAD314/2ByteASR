"""Built-in and user-owned Subtitle Studio style presets."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Iterable

from .studio_project import SubtitleProject, SubtitleStyle, studio_data_root


BUILTIN_PRESETS = {
    "default": SubtitleStyle("default", "2Byte 默认"),
    "clean-white": SubtitleStyle("clean-white", "简洁白字", font_size=48, outline_width=2, shadow=0),
    "game": SubtitleStyle("game", "游戏字幕", font_size=54, outline_width=4, shadow=1, bold=True),
    "livestream": SubtitleStyle(
        "livestream", "直播切片", font_size=56, primary_color="#FFF4B8", outline_width=4, bold=True
    ),
    "dialogue-a": SubtitleStyle("dialogue-a", "双人对话 白", font_size=50),
    "dialogue-b": SubtitleStyle("dialogue-b", "双人对话 蓝", font_size=50, primary_color="#B9DDFF"),
}


class StylePresetStore:
    def __init__(self, base: str | os.PathLike[str] | None = None) -> None:
        self.path = studio_data_root(base) / "style-presets.json"

    def load_user(self) -> dict[str, SubtitleStyle]:
        if not self.path.is_file():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            styles = {
                str(item["id"]): SubtitleStyle(**item)
                for item in payload.get("presets", [])
                if isinstance(item, dict) and str(item.get("id") or "") not in BUILTIN_PRESETS
            }
            for style in styles.values():
                style.validate()
            return styles
        except (OSError, ValueError, TypeError, KeyError):
            return {}

    def all(self) -> dict[str, SubtitleStyle]:
        return {**BUILTIN_PRESETS, **self.load_user()}

    def save_user(self, styles: Iterable[SubtitleStyle]) -> None:
        clean = []
        for style in styles:
            style.validate()
            if style.id in BUILTIN_PRESETS:
                raise ValueError("built-in style presets are read-only")
            clean.append(asdict(style))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=".style-presets.", suffix=".tmp", dir=str(self.path.parent)
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                json.dump({"schema_version": 1, "presets": clean}, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def upsert(self, style: SubtitleStyle) -> None:
        if style.id in BUILTIN_PRESETS:
            raise ValueError("built-in style presets are read-only")
        styles = self.load_user()
        styles[style.id] = style
        self.save_user(styles.values())

    def delete(self, style_id: str) -> None:
        if style_id in BUILTIN_PRESETS:
            raise ValueError("built-in style presets cannot be deleted")
        styles = self.load_user()
        styles.pop(str(style_id), None)
        self.save_user(styles.values())


def install_style(project: SubtitleProject, style: SubtitleStyle) -> None:
    style.validate()
    project.styles = [item for item in project.styles if item.id != style.id]
    project.styles.append(style)
    project.validate()
