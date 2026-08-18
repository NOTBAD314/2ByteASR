"""System-font checks for Subtitle Studio projects and render settings."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtGui import QFontDatabase

from .studio_project import SubtitleProject


def installed_font_families() -> set[str]:
    return {str(name).strip().casefold() for name in QFontDatabase.families() if str(name).strip()}


def missing_project_fonts(
    project: SubtitleProject,
    installed: Iterable[str] | None = None,
) -> list[str]:
    available = (
        installed_font_families()
        if installed is None
        else {str(name).strip().casefold() for name in installed if str(name).strip()}
    )
    missing = {
        style.font_family.strip()
        for style in project.styles
        if style.font_family.strip().casefold() not in available
    }
    return sorted(missing, key=str.casefold)
