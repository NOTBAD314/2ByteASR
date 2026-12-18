"""2026-12-10: workbench dividers show a guide line while dragged and lay out once on release.

User: dragging the divider between the video and the tool panel still lagged behind the pointer,
and the video showed several overlapping copies of the picture while the tool panel showed cut-off
pieces. Every live step re-laid the three panels and drew the paused composite (3D layers, a look)
again (31-95 ms a step in a real window), and mpv's window took each new size before the composite
of that size arrived. Now nothing changes size while the line moves; the release moves the divider
once through the handle's own move handling (``studio/splitter_drag.py``).
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QSplitter, QWidget

from twobyteasr.studio import splitter_drag
from twobyteasr.studio.splitter_drag import GuideLine, SplitterDragState

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def drag(monkeypatch):
    state = SplitterDragState()
    monkeypatch.setattr(splitter_drag, '_STATE', state)
    yield state
    for guide in state._guides.values():
        guide.close()


class _Resizes(QObject):
    def __init__(self, *widgets):
        super().__init__()
        self.count = 0
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, _watched, event):
        if event.type() == QEvent.Type.Resize:
            self.count += 1
        return False


def _splitter(orientation=Qt.Orientation.Horizontal, count=3):
    splitter = QSplitter(orientation)
    splitter.setChildrenCollapsible(False)
    splitter.setHandleWidth(5)
    splitter.setOpaqueResize(True)
    for _ in range(count):
        child = QWidget()
        child.setMinimumSize(60, 40)
        splitter.addWidget(child)
    splitter.resize(600, 400) if orientation == Qt.Orientation.Horizontal else splitter.resize(400, 600)
    splitter.show()
    APP.processEvents()
    return splitter


def _send(handle, kind, along, *, vertical=False, buttons=Qt.MouseButton.LeftButton, button=Qt.MouseButton.NoButton):
    """A mouse event on ``handle`` at ``along`` px from the handle's own origin along the splitter."""
    local = QPoint(2, along) if vertical else QPoint(along, 2)
    event = QMouseEvent(kind, QPointF(local), QPointF(handle.mapToGlobal(local)), button, buttons,
                        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(handle, event)
    APP.processEvents()


def _drag(handle, steps, *, vertical=False, release=True):
    _send(handle, QEvent.Type.MouseButtonPress, 2, vertical=vertical, button=Qt.MouseButton.LeftButton)
    for offset in steps:
        _send(handle, QEvent.Type.MouseMove, 2 + offset - _moved(handle, vertical), vertical=vertical)
    if release:
        _send(handle, QEvent.Type.MouseButtonRelease, 2 + steps[-1] - _moved(handle, vertical), vertical=vertical,
              buttons=Qt.MouseButton.NoButton, button=Qt.MouseButton.LeftButton)


def _moved(handle, vertical):
    """How far the handle itself moved since the press (a live handle follows the pointer)."""
    origin = handle.property('_test_origin')
    if origin is None:
        origin = handle.y() if vertical else handle.x()
        handle.setProperty('_test_origin', origin)
    return (handle.y() if vertical else handle.x()) - origin


def test_nothing_resizes_while_the_line_moves_and_once_on_release(drag):
    splitter = _splitter()
    drag.watch(splitter)
    before = splitter.sizes()
    resizes = _Resizes(*(splitter.widget(i) for i in range(3)))
    moved = []
    splitter.splitterMoved.connect(lambda *args: moved.append(args))
    handle = splitter.handle(2)
    _drag(handle, [-20, -60, -100], release=False)
    assert splitter.sizes() == before and resizes.count == 0 and moved == []
    assert drag.guiding()
    guide = drag._guides[id(splitter.window())]
    assert guide.isVisible()
    # The line stands where the handle would be: 100 px to the left of it, centred on it.
    expected_x = splitter.mapToGlobal(QPoint(handle.x() - 100 + 5 // 2 - 1, 0)).x()
    assert abs(guide.geometry().x() - expected_x) <= 1
    assert guide.geometry().height() == splitter.contentsRect().height()
    _send(handle, QEvent.Type.MouseButtonRelease, 2 - 100, buttons=Qt.MouseButton.NoButton,
          button=Qt.MouseButton.LeftButton)
    assert not guide.isVisible() and not drag.guiding()
    assert len(moved) == 1
    after = splitter.sizes()
    assert after[1] == before[1] - 100 and after[2] == before[2] + 100 and after[0] == before[0]
    assert resizes.count == 2                 # the two panels next to the handle, once each
    splitter.close()


@pytest.mark.parametrize('vertical', [False, True])
def test_the_release_lands_where_a_live_drag_would(drag, vertical):
    orientation = Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal
    guided, live = _splitter(orientation), _splitter(orientation)
    drag.watch(guided)
    # Far past the limit: the line stops at the range, the panel at its minimum, as live.
    for splitter in (guided, live):
        _drag(splitter.handle(1), [-30, -200, -900], vertical=vertical)
    assert guided.sizes() == live.sizes()
    assert guided.sizes()[0] == (40 if vertical else 60)
    guided.close()
    live.close()


def test_a_press_without_a_move_changes_nothing(drag):
    splitter = _splitter()
    drag.watch(splitter)
    before = splitter.sizes()
    handle = splitter.handle(1)
    _send(handle, QEvent.Type.MouseButtonPress, 2, button=Qt.MouseButton.LeftButton)
    _send(handle, QEvent.Type.MouseButtonRelease, 2, buttons=Qt.MouseButton.NoButton, button=Qt.MouseButton.LeftButton)
    assert splitter.sizes() == before and not drag.guiding()
    splitter.close()


def test_a_release_elsewhere_puts_the_divider_where_the_line_is(drag):
    splitter = _splitter()
    drag.watch(splitter)
    before = splitter.sizes()
    handle = splitter.handle(1)
    _drag(handle, [40, 80], release=False)
    assert splitter.sizes() == before
    other = splitter.widget(2)                 # a dialog or another widget took the mouse
    local = QPoint(10, 10)
    QApplication.sendEvent(other, QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(local),
                                              QPointF(other.mapToGlobal(local)), Qt.MouseButton.LeftButton,
                                              Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    APP.processEvents()
    assert not drag.guiding() and not drag._guides[id(splitter.window())].isVisible()
    assert splitter.sizes()[0] == before[0] + 80
    splitter.close()


def test_switching_to_another_app_ends_the_drag(drag, monkeypatch):
    """PySide hands the state change over as a plain QEvent: the state itself is the application's to ask."""
    splitter = _splitter()
    drag.watch(splitter)
    before = splitter.sizes()
    _drag(splitter.handle(1), [40], release=False)
    for state, shown in ((Qt.ApplicationState.ApplicationActive, True), (Qt.ApplicationState.ApplicationInactive, False)):
        monkeypatch.setattr(QApplication, 'applicationState', staticmethod(lambda state=state: state))
        QApplication.sendEvent(APP, QEvent(QEvent.Type.ApplicationStateChange))
        assert drag.guiding() is shown
    assert splitter.sizes()[0] == before[0] + 40, 'it lands where the line was'
    splitter.close()


def test_the_drag_stays_active_until_release_however_slow(drag):
    from PySide6.QtTest import QTest
    from twobyteasr.studio.splitter_drag import SETTLE_MS
    splitter = _splitter()
    drag.watch(splitter)
    handle = splitter.handle(1)
    calls = []
    _drag(handle, [30], release=False)
    splitter_drag.defer('k', lambda: calls.append(1))
    QTest.qWait(SETTLE_MS * 2)                 # the pointer holds still with the button down
    assert splitter_drag.active() and calls == []
    _send(handle, QEvent.Type.MouseButtonRelease, 2 + 30, buttons=Qt.MouseButton.NoButton,
          button=Qt.MouseButton.LeftButton)
    QTest.qWait(10)
    assert calls == [1] and not splitter_drag.active()
    splitter.close()


def test_work_put_off_during_the_drag_runs_once_after_release(drag):
    splitter = _splitter()
    drag.watch(splitter)
    calls = []
    handle = splitter.handle(1)
    _drag(handle, [30, 60], release=False)
    assert splitter_drag.active()
    splitter_drag.defer('k', lambda: calls.append(1))
    _send(handle, QEvent.Type.MouseButtonRelease, 2 + 60, buttons=Qt.MouseButton.NoButton,
          button=Qt.MouseButton.LeftButton)
    APP.processEvents()
    from PySide6.QtTest import QTest
    QTest.qWait(10)
    assert calls == [1] and not splitter_drag.active()
    splitter.close()


def test_a_splitter_watched_without_a_guide_stays_live(drag):
    splitter = _splitter()
    drag.watch(splitter, guide=False)
    before = splitter.sizes()
    handle = splitter.handle(1)
    _drag(handle, [50], release=False)
    assert splitter.sizes()[0] == before[0] + 50 and not drag.guiding()
    _send(handle, QEvent.Type.MouseButtonRelease, 2, buttons=Qt.MouseButton.NoButton, button=Qt.MouseButton.LeftButton)
    splitter.close()


def test_the_guide_line_never_takes_focus_or_the_mouse():
    owner = QWidget()
    guide = GuideLine(owner)
    flags = guide.windowFlags()
    assert flags & Qt.WindowType.Tool and flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert guide.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert guide.isWindow() and guide.parentWidget() is owner     # owned: above the workbench, not above other apps
    owner.close()


def test_the_workbench_dividers_use_the_guide():
    import inspect
    from twobyteasr.studio import studio_workspace
    source = inspect.getsource(studio_workspace)
    assert 'splitter_drag.watch(splitter)' in source               # default: guide=True
    assert inspect.signature(splitter_drag.watch).parameters['guide'].default is True


# ---- the full picture at the new size, at once

class _Surface(QWidget):
    VIDEO_OVERLAY_ID = 0

    def __init__(self):
        super().__init__()
        from twobyteasr.studio.canvas_overlays import _RasterMailbox
        self._video_fast_queue = _RasterMailbox()
        self._active_compositor_overlays = {0}
        self._video_overlay_epoch = 5


def _picture(surface, rect):
    from PySide6.QtGui import QImage
    image = QImage(rect.width(), rect.height(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0xff336699)
    item = (5, 0, image, rect, {'caller': 'video_compositor'})
    surface._video_fast_queue.put(item)
    assert surface._video_fast_queue.get() is item          # the publisher took it
    return image


def test_the_last_picture_goes_again_at_the_new_place_when_the_surface_resizes():
    # Until the picture drawn for the new size arrives (50-110 ms), mpv showed its own video at
    # the new size under the picture of the old size: two copies of the main picture and layers.
    from PySide6.QtCore import QRect
    from twobyteasr.studio.canvas_native_region import CanvasNativeRegionMixin
    surface = _Surface()
    surface.resize(320, 180)
    image = _picture(surface, QRect(0, 0, 320, 180))
    assert not CanvasNativeRegionMixin._replace_full_picture(surface)   # same size: nothing
    surface.resize(320, 240)                                          # taller: letterboxed
    assert CanvasNativeRegionMixin._replace_full_picture(surface)
    epoch, slot, again, rect, context = surface._video_fast_queue.get()
    assert (epoch, slot) == (5, 0) and again is image                 # the same pixels, not drawn again
    assert rect == QRect(0, 30, 320, 180) and context['replaced_for_size']
    surface.resize(160, 120)                                          # smaller
    assert CanvasNativeRegionMixin._replace_full_picture(surface)
    assert surface._video_fast_queue.get()[3] == QRect(0, 15, 160, 90)
    surface.close()


@pytest.mark.parametrize('case', ['no picture shown', 'removed since'])
def test_a_picture_no_longer_shown_is_not_put_back(case):
    from PySide6.QtCore import QRect
    from twobyteasr.studio.canvas_native_region import CanvasNativeRegionMixin
    surface = _Surface()
    surface.resize(320, 180)
    _picture(surface, QRect(0, 0, 320, 180))
    if case == 'no picture shown':
        surface._active_compositor_overlays.clear()
    else:
        surface._video_overlay_epoch += 1                             # remove_compositor_overlay
    surface.resize(200, 180)
    assert not CanvasNativeRegionMixin._replace_full_picture(surface)
    assert surface._video_fast_queue.qsize() == 0
    surface.close()
