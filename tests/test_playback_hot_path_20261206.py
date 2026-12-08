"""2026-12-06: per-frame work on the GUI thread during playback.

Measured on a 10,000-caption project (resolve + position_changed per frame):
9.7 ms -> 1.1 ms. Crossing one caption boundary cost 331 ms, because the AI
design label projected every caption of the project (normalizing the same
media paths through pathlib 680k times) to find one.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects import studio_project
from twobyteasr.studio.studio_ai_flow import StudioAIFlowMixin
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.clip_time_mapper import clear_clip_time_traces, clip_time_traces

from tests import test_cut_loop_time_domain_20261206 as cut

APP = QApplication.instance() or QApplication([])


def test_absolute_media_paths_are_normalized_once(tmp_path, monkeypatch):
    path = str(tmp_path / "Clip.MP4")
    assert studio_project._normalized_media_source(path) == studio_project._normalize_source(path)
    calls = []
    monkeypatch.setattr(studio_project, "_normalize_source", lambda value: calls.append(value) or value)
    studio_project._normalized_absolute_source.cache_clear()
    for _ in range(1_000):
        studio_project._normalized_media_source(path)
    assert calls == [path]
    studio_project._normalized_absolute_source.cache_clear()


def test_relative_media_paths_still_follow_the_working_directory(tmp_path, monkeypatch):
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    monkeypatch.chdir(tmp_path / "one")
    first = studio_project._normalized_media_source("clip.mp4")
    monkeypatch.chdir(tmp_path / "two")
    second = studio_project._normalized_media_source("clip.mp4")
    assert first != second and second.endswith(os.path.normcase(os.path.join("two", "clip.mp4")))


class _Host(StudioAIFlowMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.project = object()
        self.selected_cue_id = "c1"
        self.ai_design_target_label = QLabel(self)


def test_hidden_design_label_waits_until_it_is_shown(monkeypatch):
    lookups = []
    monkeypatch.setattr("twobyteasr.timeline.studio_design_target.design_cue",
                        lambda project, cue_id: lookups.append(cue_id))
    host = _Host()
    try:
        for index in range(50):  # playback crossing captions with the AI tab closed
            host.selected_cue_id = f"c{index}"
            host._refresh_ai_design_target()
        assert lookups == []
        host.show()
        QCoreApplication.processEvents()
        assert lookups == ["c49"]  # brought up to date once, for the current caption
        host._refresh_ai_design_target()  # visible: refreshes directly as before
        assert len(lookups) == 2
    finally:
        host.close()
        host.deleteLater()


def test_clip_time_trace_records_clip_changes_not_frames(tmp_path, monkeypatch):
    page, _controller = cut._page(tmp_path, monkeypatch)
    try:
        page._clip_time_traced = {}
        clear_clip_time_traces()
        for frame in range(60):
            page._multitrack_preview_layers(10_000 + frame * 16)
        assert 1 <= len(clip_time_traces()) <= 2
    finally:
        clear_clip_time_traces()
        cut._close(page)


def test_hot_path_optional_states_have_class_defaults():
    # A getattr miss on a Qt object costs ~12 us; these are read every frame.
    for name, default in {
        "_caption_seek_preparation": None, "_closing_project": False, "_caption_scene": None,
        "_subtitle_transform_handoff_cue_id": "", "_explicit_project_seek": False, "_cut_preview": None,
        "_silent_preview_selected": False, "_caption_draft": None,
    }.items():
        assert SubtitleStudioPage.__dict__.get(name, "missing") == default, name
