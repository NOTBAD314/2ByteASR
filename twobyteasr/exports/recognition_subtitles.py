"""Deliver explicitly requested home-page subtitle files from the saved result."""
from __future__ import annotations

from itertools import count
from pathlib import Path

from .studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts


def export_recognition_subtitles(project_path, switches):
    formats = {"srt": {"srt"}, "txt": {"txt"}, "both": {"srt", "txt"}}.get(switches.get("home_export_format"))
    if not formats:
        return ()
    from ..projects.studio_project import load_project
    project = load_project(project_path)
    parent = Path(project_path).parent / "exports"
    parent.mkdir(exist_ok=True)
    # A repeated delivery, including a concurrent one, preserves earlier files.
    for index in count(1):
        directory = parent / ("识别字幕" if index == 1 else f"识别字幕 ({index})")
        try:
            directory.mkdir()
            break
        except FileExistsError:
            continue
    try:
        options = SubtitleExportOptions(frozenset(formats), label_combined_txt=switches.get("label_combined_txt") is True)
        return export_subtitle_artifacts(project, directory, Path(project.media.path).stem or "字幕", options)
    except Exception:
        if not any(directory.iterdir()):
            directory.rmdir()
        raise
