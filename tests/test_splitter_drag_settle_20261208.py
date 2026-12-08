"""2026-12-08 round 2: what only has to be right once a divider rests waits for it.

User: dragging the studio dividers must follow the pointer. Each step forced a synchronous
window redraw (4-11 ms) and published a new caption raster and transform frame to the player
(3-5 ms). They now run once
the drag rests (``studio/splitter_drag.py``); the resting pass must always happen. Round 3: the
caption and transform frame follow every step again (a 100 ms cadence left them visibly off the
picture), and still publish once where the divider rests.
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QResizeEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSplitter, QWidget

from twobyteasr.studio import splitter_drag
from twobyteasr.studio.splitter_drag import SETTLE_MS, SplitterDragState

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def drag(monkeypatch):
    state = SplitterDragState()
    monkeypatch.setattr(splitter_drag, '_STATE', state)
    return state


def _splitter(state):
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    splitter.resize(400, 200)
    state.watch(splitter)
    return splitter


def test_deferred_work_runs_once_when_the_divider_rests(drag):
    splitter = _splitter(drag)
    calls = []
    assert drag.defer('k', lambda: calls.append('idle')) is False     # no drag: caller does it now
    splitter.splitterMoved.emit(120, 1)
    assert splitter_drag.active()
    assert splitter_drag.defer('k', lambda: calls.append(1))
    assert splitter_drag.defer('k', lambda: calls.append(2))         # same key: the latest wins
    splitter.splitterMoved.emit(130, 1)
    QTest.qWait(SETTLE_MS // 3)
    assert calls == [] and splitter_drag.active()                    # still moving
    QTest.qWait(SETTLE_MS * 2)
    assert calls == [2]
    assert not splitter_drag.active()


def test_mouse_release_on_the_handle_settles_at_once(drag):
    splitter = _splitter(drag)
    splitter.show()
    handle = splitter.handle(1)
    calls = []
    QTest.mousePress(handle, Qt.MouseButton.LeftButton)
    assert splitter_drag.active()
    splitter_drag.defer('k', lambda: calls.append(1))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
    QTest.qWait(10)                                                   # well before SETTLE_MS
    assert calls == [1] and not splitter_drag.active()
    splitter.close()


def test_a_failing_callback_never_skips_the_others(drag, capsys):
    splitter = _splitter(drag)
    splitter.splitterMoved.emit(120, 1)
    calls = []

    def gone():
        raise RuntimeError('Internal C++ object already deleted')

    def broken():
        raise ValueError('boom')
    drag.defer('a', gone)
    drag.defer('b', broken)
    drag.defer('c', lambda: calls.append('c'))
    drag.settle()
    assert calls == ['c']
    assert 'boom' in capsys.readouterr().err


def test_handles_added_later_are_watched(drag):
    splitter = QSplitter(Qt.Orientation.Vertical)
    drag.watch(splitter)
    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    splitter.addWidget(QWidget())
    APP.processEvents()
    assert splitter.handle(1).property('_drag_state_watched')
    assert splitter.handle(2).property('_drag_state_watched')


# ---- the views that wait



class _CaptionPage(QObject):
    def __init__(self):
        super().__init__()
        self.advanced_cue_overlay = SimpleNamespace(_base_rect=QRect(0, 0, 320, 180), set_base_geometry=lambda r: None)
        self.position_overlay = SimpleNamespace(_content_rect=lambda: QRectF(0, 0, 320, 180))
        self.project = object()
        self.session = SimpleNamespace(generation=1)
        self._close_requested = False
        self.published = 0

    def ensure_active_subtitle_renderer(self, reason=''):
        assert reason == 'overlay_sync'
        self.published += 1


def test_caption_follows_every_divider_step_and_once_at_rest(drag):
    # Round 3: a 100 ms cadence left the caption visibly off the picture mpv had already
    # redrawn at the new size; it follows every step (one publish per event-loop turn).
    from twobyteasr.studio.studio_advanced_flow import StudioAdvancedFlowMixin
    sync = StudioAdvancedFlowMixin._sync_advanced_cue_overlay
    page = _CaptionPage()
    sync(page)
    APP.processEvents()
    assert page.published == 1               # no drag: as before
    drag._moved()
    for step in range(5):
        sync(page)
        sync(page)                           # twice in one turn: published once
        APP.processEvents()
        assert page.published == 2 + step
    drag.settle()
    assert page.published == 7               # and where the divider rests


def test_transform_frame_follows_every_divider_step_and_once_at_rest(drag):
    from twobyteasr.studio.studio_position_overlay import SubtitlePositionOverlay
    overlay = SubtitlePositionOverlay()
    overlay.resize(320, 180)
    overlay.show()
    APP.processEvents()
    published = []
    overlay._publish_to_mpv = lambda: (setattr(overlay, '_compositor_publish_pending', False),
                                       published.append(1))
    drag._moved()
    overlay.resize(300, 170)
    overlay._schedule_compositor_publish()
    APP.processEvents()
    for width in (290, 280, 270):
        before = len(published)
        overlay.resize(width, 170)
        overlay._schedule_compositor_publish()
        APP.processEvents()
        assert len(published) == before + 1  # every step while it moves
    count = len(published)
    drag.settle()
    APP.processEvents()
    assert len(published) == count + 1       # and where the divider rests
    overlay.close()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows player window redraw')
def test_vacated_area_redraw_waits_for_the_resting_divider(drag, monkeypatch):
    import ctypes
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    root = QWidget()
    canvas = QWidget(root)
    canvas.setGeometry(40, 10, 160, 100)
    canvas._redraw_paused_picture = lambda *args: None
    root.show()
    callbacks, redraws = [], []
    monkeypatch.setattr(QApplication, 'platformName', lambda: 'windows')
    monkeypatch.setattr(QTimer, 'singleShot', lambda delay, owner, fn: callbacks.append((delay, fn)))
    monkeypatch.setattr(ctypes.windll.user32, 'RedrawWindow', lambda *args: redraws.append(args))
    try:
        drag._moved()
        MpvCanvas._repaint_vacated(canvas, QRect(10, 10, 160, 100))
        MpvCanvas._repaint_vacated(canvas, QRect(30, 10, 145, 100))
        assert callbacks == [] and redraws == []
        drag.settle()
        assert [delay for delay, _ in callbacks] == [0, 150, 400, 900]
        for _, callback in callbacks:
            callback()
        assert len(redraws) == 4             # the passes once, for both steps together
    finally:
        canvas._redraw_timer.stop()
        root.close()


def test_cue_list_repaints_only_new_rows_when_its_height_changes():
    from twobyteasr.studio.studio_workspace import ResponsiveCueTableView
    view = ResponsiveCueTableView()
    assert view.viewport().testAttribute(Qt.WidgetAttribute.WA_StaticContents)
    view.resize(300, 400)
    updates = []
    view.viewport().update = lambda *args: updates.append(args)
    view.resizeEvent(QResizeEvent(QSize(300, 460), QSize(300, 400)))
    assert updates == []
    view.resizeEvent(QResizeEvent(QSize(280, 460), QSize(300, 460)))
    assert updates == [()]                   # a new width re-flows every card
