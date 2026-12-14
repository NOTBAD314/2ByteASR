"""Deliver the queued zero-delay work only after Qt has destroyed the owner."""
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QApplication, QWidget, QTabBar
from shiboken6 import isValid

from twobyteasr.caption_style.motion_inspector_ui import MotionInspector
from twobyteasr.studio.studio_timing_preview import CueTimingPreview


@pytest.fixture
def loop(monkeypatch):
    app = QApplication.instance() or QApplication([])
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, value, tb: errors.append(str(value)))
    def retire(parent):
        parent.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(parent)
        app.processEvents()
        app.processEvents()
        assert not errors
    return retire


def test_pending_motion_resize_dies_with_inspector(loop):
    owner = QWidget()
    inspector = MotionInspector.__new__(MotionInspector)
    QWidget.__init__(inspector, owner)
    inspector.tabs = QTabBar(inspector)
    inspector.tabs.addTab("动画")
    inspector.stages = ("entry",)
    inspector.reflow = lambda _columns: None
    inspector._grid_width = lambda: 400
    inspector.resizeEvent(QResizeEvent(QSize(400, 260), QSize(380, 260)))
    loop(owner)


def test_render_finishing_after_preview_destruction_does_not_emit(loop, monkeypatch):
    from twobyteasr.studio import studio_timing_preview
    owner = QWidget()
    owner.show()
    owner.timeline = SimpleNamespace(_timeline_cue_by_id={"a": object()})
    owner.project = object()
    owner.video = SimpleNamespace(_paused=True)
    owner._advanced_preview_size = lambda: (320, 180)
    preview = CueTimingPreview(owner)
    preview._warm_ids = ["a"]
    pending = []
    monkeypatch.setattr(preview._worker, "submit", pending.append)
    snapshot = SimpleNamespace(stable_hash=lambda: "not cached", cue_id="a")
    monkeypatch.setattr(studio_timing_preview, "build_visual_cue_snapshot", lambda *a, **kw: snapshot)
    monkeypatch.setattr("twobyteasr.rendering.studio_live_canvas.compiled_scene_for_snapshot", lambda *_: None)
    monkeypatch.setattr(studio_timing_preview, "render_live_snapshot", lambda *a, **kw: None)
    preview._warm_next()
    loop(owner)
    assert not isValid(preview)
    pending.pop()()


@pytest.mark.parametrize("route", ["ready", "removed", "no_snapshot", "cached"])
def test_pending_warm_step_dies_with_page(loop, monkeypatch, route):
    from twobyteasr.studio import studio_timing_preview
    owner = QWidget()
    owner.show()
    owner.timeline = SimpleNamespace(_timeline_cue_by_id={"a": object()})
    owner.project = object()
    owner.video = SimpleNamespace(_paused=True)
    owner._advanced_preview_size = lambda: (320, 180)
    preview = CueTimingPreview(owner)
    preview._warm_ids = ["missing" if route == "removed" else "a"]
    if route == "ready":
        preview._ready(preview._warm_generation, "a", None, None)
    else:
        snapshot = SimpleNamespace(stable_hash=lambda: "stored") if route == "cached" else None
        preview._cache["stored"] = object()
        monkeypatch.setattr(studio_timing_preview, "build_visual_cue_snapshot", lambda *a, **kw: snapshot)
        preview._warm_next()
    loop(owner)
