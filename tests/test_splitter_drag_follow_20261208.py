"""2026-12-08 user: dragging the studio dividers lagged and showed glitches, worst in the
player (a black area with a white 「fps / 7 MB」 block left over from the export page, and a
small stranded copy of the picture).

* mpv resizes its own child window from its own process, so a busy player left the picture
  at the old size; the canvas now hands the new size over itself (async, never blocking).
* Windows copies a moved or resized native window's old pixels, stale ones included; the
  host and canvas now fill their own background at once, child windows clipped out.
* Per-step GUI work: fixed tab labels were rewritten and the tool selector re-flowed on
  every step, and the hidden rulers re-measured, re-masked and repainted.
"""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QSize
from PySide6.QtGui import QMoveEvent, QResizeEvent
from PySide6.QtWidgets import QApplication, QTabWidget, QWidget

from twobyteasr.studio import canvas_native_region, video_viewport
from twobyteasr.studio.canvas_rulers_guides import CanvasRulers
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_video_canvas import MpvCanvas
from twobyteasr.studio.video_viewport import VideoViewportHost, styled_background_rgb

APP = QApplication.instance() or QApplication([])


class _Calls(list):
    def hook(self, name, result=True):
        def call(*args, **_kwargs):
            self.append((name, args))
            return result
        return call


def test_canvas_resize_hands_size_to_mpv_and_paints_before_vacated_repaint():
    canvas = MpvCanvas()
    calls = _Calls()
    canvas._follow_native_child_size = calls.hook('follow')
    canvas._paint_surface_now = calls.hook('paint')
    canvas._repaint_vacated = calls.hook('vacated', None)
    canvas.resizeEvent(QResizeEvent(QSize(640, 360), QSize(320, 180)))
    assert [name for name, _ in calls] == ['follow', 'paint', 'vacated']

    calls.clear()
    canvas.moveEvent(QMoveEvent(QPoint(30, 20), QPoint(10, 10)))
    assert [name for name, _ in calls] == ['paint', 'vacated']


class _FakeApi:
    def __init__(self, parent_size, child_size, child=99):
        self.sizes = {1234: parent_size, child: child_size}
        self.child = child
        self.resized = []

    def find(self, parent):
        return self.child if parent == 1234 else 0

    def client_size(self, hwnd):
        return self.sizes.get(hwnd, (0, 0))

    def resize_async(self, hwnd, width, height):
        self.resized.append((hwnd, width, height))
        return True


@pytest.fixture
def windows_canvas(monkeypatch):
    canvas = MpvCanvas()
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(canvas_native_region, 'QApplication',
                        type('App', (), {'platformName': staticmethod(lambda: 'windows')}))
    canvas.internalWinId = lambda: 1234
    canvas._embed_hwnd = 1234
    canvas._controller = object()
    return canvas


def test_follow_resizes_mpv_child_async_only_when_it_differs(windows_canvas, monkeypatch):
    api = _FakeApi((800, 450), (640, 360))
    monkeypatch.setattr(canvas_native_region, '_child_window_api', lambda: api)
    assert windows_canvas._follow_native_child_size() is True
    assert api.resized == [(99, 800, 450)]

    api.sizes[99] = (800, 450)
    assert windows_canvas._follow_native_child_size() is False
    assert len(api.resized) == 1


def test_follow_leaves_foreign_or_unbound_windows_alone(windows_canvas, monkeypatch):
    api = _FakeApi((800, 450), (640, 360))
    monkeypatch.setattr(canvas_native_region, '_child_window_api', lambda: api)
    windows_canvas._embed_hwnd = 4321          # the controller embedded a different surface
    assert windows_canvas._follow_native_child_size() is False
    windows_canvas._embed_hwnd = 1234
    windows_canvas._controller = None          # no player bound
    assert windows_canvas._follow_native_child_size() is False
    windows_canvas._controller = object()
    api.child = 0                              # mpv has not created its window yet
    assert windows_canvas._follow_native_child_size() is False
    api.child, api.sizes[1234] = 99, (0, 0)    # collapsed surface
    assert windows_canvas._follow_native_child_size() is False
    assert api.resized == []


def test_follow_is_off_outside_the_windows_platform():
    canvas = MpvCanvas()                       # offscreen platform
    canvas._embed_hwnd = int(canvas.internalWinId() or 0)
    canvas._controller = object()
    assert canvas._follow_native_child_size() is False


def test_mpv_child_resize_never_moves_reorders_activates_or_waits():
    flags = canvas_native_region._ChildWindowApi.SIZE_ONLY_ASYNC
    assert flags & 0x4000        # SWP_ASYNCWINDOWPOS: a hung player never blocks the GUI thread
    assert flags & 0x0002 and flags & 0x0004 and flags & 0x0010   # NOMOVE NOZORDER NOACTIVATE
    assert not flags & 0x0001    # SWP_NOSIZE would make it a no-op


def test_styled_background_rgb_reads_the_style_sheet_colour():
    widget = QWidget()
    widget.setStyleSheet('background: #123456;')
    assert styled_background_rgb(widget) == (0x12, 0x34, 0x56)
    widget.setStyleSheet('background: rgba(10, 20, 30, 100);')
    assert styled_background_rgb(widget) is None   # translucent: nothing safe to pre-fill


def test_canvas_surface_colour_is_cached_until_the_style_changes(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'win32')
    painted = []
    monkeypatch.setattr(video_viewport, 'paint_native_background_now',
                        lambda widget, rgb: painted.append(rgb) or True)
    measured = []
    real = video_viewport.styled_background_rgb
    monkeypatch.setattr(video_viewport, 'styled_background_rgb',
                        lambda widget: measured.append(1) or real(widget))
    canvas = MpvCanvas()
    assert canvas._paint_surface_now() is False      # hidden: nothing measured or painted
    assert painted == [] and measured == []
    canvas.setStyleSheet('background: #102030;')
    canvas.show()
    APP.processEvents()
    canvas._paint_surface_now()
    canvas._paint_surface_now()
    assert painted == [(0x10, 0x20, 0x30)] * 2
    assert len(measured) == 1
    canvas.setStyleSheet('background: #405060;')    # theme switch -> StyleChange
    canvas._paint_surface_now()
    assert painted[-1] == (0x40, 0x50, 0x60)
    assert len(measured) == 2


def test_native_fill_is_a_no_op_off_windows_and_never_creates_a_window():
    widget = QWidget()
    widget.show()
    APP.processEvents()
    assert video_viewport.paint_native_background_now(widget, (0, 0, 0)) is False
    assert video_viewport.paint_native_background_now(widget, None) is False
    widget.close()


def test_viewport_host_fills_its_bars_on_resize_and_move(monkeypatch):
    filled = []
    monkeypatch.setattr(video_viewport, 'paint_native_background_now',
                        lambda widget, rgb: filled.append((widget, rgb)) or True)
    host = VideoViewportHost()
    canvas = QWidget()
    host.set_canvas(canvas)
    host.resize(400, 400)
    host.resizeEvent(QResizeEvent(QSize(400, 400), QSize(200, 200)))
    assert filled[-1] == (host, (0, 0, 0))
    assert canvas.geometry().height() == 225     # still fitted to 16:9 in the same call
    filled.clear()
    host.moveEvent(QMoveEvent(QPoint(5, 5), QPoint(0, 0)))
    assert filled == [(host, (0, 0, 0))]


def _rulers(monkeypatch):
    picture = QWidget()
    picture.resize(320, 180)
    picture.show()
    APP.processEvents()
    rulers = CanvasRulers(picture)
    rulers.set_requested(False, remember=False)
    redraws = []
    real_redraw = rulers.redraw
    rulers.redraw = lambda: (redraws.append(1), real_redraw())
    return picture, rulers, redraws


def test_hidden_rulers_skip_work_on_every_divider_step(monkeypatch):
    picture, rulers, redraws = _rulers(monkeypatch)
    assert rulers.isHidden()
    for width in (300, 280, 260):
        picture.resize(width, 180)
        APP.processEvents()
    assert redraws == []
    rulers.set_requested(True, remember=False)       # switching on measures again
    assert redraws == [1]
    assert rulers.size() == picture.size()
    picture.close()


def test_visible_rulers_follow_the_picture_in_the_same_turn(monkeypatch):
    picture, rulers, _redraws = _rulers(monkeypatch)
    rulers.project = object()
    rulers.set_requested(True, remember=False)
    assert rulers.isVisible()
    picture.resize(500, 200)                          # no event loop turn in between
    assert rulers.size() == QSize(500, 200)
    picture.close()


class _Selector:
    def __init__(self):
        self.syncs = 0

    def sync(self):
        self.syncs += 1


class _Drawer(QTabWidget):
    def __init__(self):
        super().__init__()
        self.text_writes = 0
        for _ in range(6):
            self.addTab(QWidget(), 'x')

    def setTabText(self, index, text):
        self.text_writes += 1
        super().setTabText(index, text)


class _Page:
    pass


def test_fixed_tab_labels_are_not_rewritten_on_every_resize():
    page = _Page()
    page.context_drawer = _Drawer()
    page.context_tools = _Selector()
    SubtitleStudioPage._update_context_tab_labels(page)
    assert page.context_drawer.text_writes == 6
    assert page.context_tools.syncs == 1

    for _ in range(5):                               # divider steps
        SubtitleStudioPage._update_context_tab_labels(page)
    assert page.context_drawer.text_writes == 6
    assert page.context_tools.syncs == 1

    page.context_drawer.setCurrentIndex(2)           # page switch still re-syncs
    SubtitleStudioPage._update_context_tab_labels(page)
    assert page.context_tools.syncs == 2

    QTabWidget.setTabText(page.context_drawer, 0, 'other language')
    SubtitleStudioPage._update_context_tab_labels(page)
    assert page.context_drawer.text_writes == 7
    assert page.context_tools.syncs == 3
    assert page.context_drawer.property('tabMode') == 'full'
