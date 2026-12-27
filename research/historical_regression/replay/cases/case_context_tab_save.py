"""R1: every tool page must be savable (manual save and autosave)."""
import json
import pytest
from PySide6.QtWidgets import QApplication
from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr import studio_ui
from twobyteasr.studio_ui import SubtitleStudioPage


def _open(path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(path.parent / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_a, **_k: None)
    for name in ("_generate_waveform", "_generate_project_waveforms"):
        if hasattr(page, name):
            monkeypatch.setattr(page, name, lambda *_a, **_k: None)
    page.open_project(path)
    app.processEvents()
    return page


def test_state_can_be_captured_with_every_tool_page_open(tmp_path, monkeypatch):
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"mp4")
    path = save_project(SubtitleProject(media=StudioMedia(path=str(media), duration_ms=5000),
                                        cues=[StudioCue("a", 0, 1200, "one"), StudioCue("b", 1400, 2600, "two")]),
                        tmp_path / "tabs.2byteproj")
    page = _open(path, monkeypatch)
    drawer = page.context_drawer
    failures = {}
    for index in range(drawer.count()):
        drawer.setCurrentIndex((index + 1) % drawer.count())
        drawer.setCurrentIndex(index)
        try:
            page._capture_studio_state()
            json.dumps(page.project.studio_state)
        except Exception as exc:  # the product swallows this in autosave
            failures[drawer.tabToolTip(index) or index] = f"{type(exc).__name__}: {exc}"
    page.undo_stack.setClean()
    page.close()
    assert not failures, failures
