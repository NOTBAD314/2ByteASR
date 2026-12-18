"""Workbench dividers: a guide line while dragging, one layout pass on release (2026-12-10).

User (12-08): dragging a divider lagged behind the pointer. User (12-10): it still lagged, and the
video showed several overlapping copies of the picture (a 3D layer, the main picture, a standee)
while the tool panel on the right showed cut-off, shifted pieces. In a real window with a V1 film, a
look, two 3D layers and a keyframed layer every live step cost 31-48 ms (list/video, video/tools)
and 73-95 ms (upper/timeline): the paused composite (3D + look) was drawn again at each size
(~18 ms), Qt laid out and repainted the three panels (~11 ms), event filters, caption rasters and
timeline rebuilds took the rest. The copies come from the composite: it is one picture with the
main video and every layer in it, placed in mpv's window in window pixels. Each step resized mpv's
window at once and the composite of the new size arrived later (drawn, written, sent), so for a
quarter to more than half of a drag mpv showed its own V1 at the new size under a composite of an
older size. The user chose: when a live drag cannot follow the pointer (about 8 ms a step) without
copies, show only a line while dragging and lay out once on release.

``watch(splitter)``: the divider's handles show a guide line (a small owned top-level window, so it
stays above the native video windows) and swallow the moves; on release the handle gets one move
at the release point (Qt's own ``moveSplitter``, the same limits and pushing as before) and the
release itself. Nothing in the workbench changes size while the line moves.

Views still ask ``active()`` and hand work that only has to be right once the drag rests to
``defer(key, callback)``; it runs once when the drag rests: the mouse button comes up on a handle,
or no divider moved for ``SETTLE_MS``. The deferred callbacks always run: ``settle`` takes them all,
also after a failing one.
"""

from __future__ import annotations

from typing import Callable, Hashable

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QMouseEvent, QPainter
from PySide6.QtWidgets import QApplication, QSplitter, QSplitterHandle, QWidget

SETTLE_MS = 120
GUIDE_THICKNESS = 3


def _accent() -> QColor:
    try:
        from ..design.studio_theme import _active_theme
        color = QColor(_active_theme(None).accent)
        if color.isValid():
            return color
    except Exception:
        pass
    return QColor('#e0607e')


class GuideLine(QWidget):
    """Where the divider will go. Its own small window: native video windows cannot cover it, and
    moving it repaints nothing of the workbench."""

    def __init__(self, owner: QWidget):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        super().__init__(owner, flags)
        self.setObjectName('splitterGuideLine')
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color = _accent()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.color)
        painter.end()


class _Drag:
    """One guided drag: the handle, the pointer's offset inside it, the last position."""

    def __init__(self, splitter: QSplitter, handle: QSplitterHandle, index: int, offset: int):
        self.splitter, self.handle, self.index, self.offset = splitter, handle, index, offset
        self.window = splitter.window()
        self.start = self.position = self.current()

    def vertical(self) -> bool:
        return self.splitter.orientation() == Qt.Orientation.Vertical

    def pick(self, point) -> int:
        return int(point.y() if self.vertical() else point.x())

    def current(self) -> int:
        return self.pick(self.handle.pos())

    def position_for(self, global_point: QPointF) -> int:
        """Where the handle lands for this pointer: QSplitterHandle's arithmetic, then the splitter's
        own limits (minimum sizes, pushing the next panels, collapsing)."""
        wanted = self.pick(self.splitter.mapFromGlobal(global_point.toPoint())) - self.offset
        try:
            return int(self.splitter.closestLegalPosition(wanted, self.index))
        except (AttributeError, TypeError):        # not reachable on this binding: the plain range
            low, high = self.splitter.getRange(self.index)
            return max(low, min(high, wanted)) if low <= high else self.position

    def guide_rect(self) -> QRect:
        """The line, in global coordinates, centred on where the handle would be."""
        splitter, area = self.splitter, self.splitter.contentsRect()
        width = splitter.handleWidth()
        middle = self.position + width // 2 - GUIDE_THICKNESS // 2
        local = (QRect(area.x(), middle, area.width(), GUIDE_THICKNESS) if self.vertical()
                 else QRect(middle, area.y(), GUIDE_THICKNESS, area.height()))
        return QRect(splitter.mapToGlobal(local.topLeft()), local.size())


class SplitterDragState(QObject):
    def __init__(self):
        super().__init__()
        self._active = False
        self._pending: dict[Hashable, Callable[[], object]] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SETTLE_MS)
        self._timer.timeout.connect(self.settle)
        self._drag: _Drag | None = None
        self._guides: dict[int, GuideLine] = {}
        self._replaying = False

    def watch(self, splitter: QSplitter, *, guide: bool = True) -> None:
        if splitter.property('_drag_state_watched'):
            return
        splitter.setProperty('_drag_state_watched', True)
        splitter.setProperty('_drag_guide', bool(guide))
        splitter.splitterMoved.connect(self._moved)
        splitter.installEventFilter(self)          # handles added later (ChildAdded)
        self._watch_handles(splitter)

    def _watch_handles(self, splitter) -> None:
        from shiboken6 import isValid
        if isValid(splitter):
            for index in range(splitter.count()):
                self._watch_handle(splitter.handle(index))

    def _watch_handle(self, handle) -> None:
        if isinstance(handle, QSplitterHandle) and not handle.property('_drag_state_watched'):
            handle.setProperty('_drag_state_watched', True)
            handle.installEventFilter(self)

    def active(self) -> bool:
        return self._active

    def guiding(self) -> bool:
        """True while a guide line stands in for a divider (nothing has been resized yet)."""
        return self._drag is not None

    def defer(self, key: Hashable, callback: Callable[[], object]) -> bool:
        """Run ``callback`` once the drag rests; False (nothing kept) when no drag is on."""
        if not self._active:
            return False
        self._pending[key] = callback
        return True

    def _moved(self, *_args) -> None:
        self._active = True
        self._timer.start()

    # ---- the guided drag

    def _guide_for(self, splitter: QSplitter) -> GuideLine:
        window = splitter.window()
        guide = self._guides.get(id(window))
        from shiboken6 import isValid
        if guide is None or not isValid(guide):
            guide = self._guides[id(window)] = GuideLine(window)
        return guide

    def _begin(self, handle: QSplitterHandle, event) -> None:
        splitter = handle.splitter()
        if (splitter is None or not splitter.property('_drag_guide') or not splitter.opaqueResize()
                or (splitter.isRightToLeft() and splitter.orientation() == Qt.Orientation.Horizontal)):
            return
        index = splitter.indexOf(handle)
        if index <= 0:
            return
        drag = _Drag(splitter, handle, index, 0)
        drag.offset = drag.pick(event.position().toPoint())
        self._drag = drag
        self._timer.stop()                         # the drag rests on release, however long it lasts
        guide = self._guide_for(splitter)
        guide.color = _accent()
        guide.setGeometry(drag.guide_rect())
        guide.show()
        guide.raise_()
        # A release the handle never sees (a dialog took the mouse, the app lost focus) still ends it.
        from ..design.app_events import listen_types
        listen_types(self, 'ApplicationStateChange', 'ChildAdded', 'MouseButtonPress', 'MouseButtonRelease', 'MouseMove')

    def _follow(self, event) -> None:
        drag = self._drag
        position = drag.position_for(event.globalPosition())
        if position != drag.position:
            drag.position = position
            guide = self._guide_for(drag.splitter)
            guide.move(drag.guide_rect().topLeft())

    def _finish(self, event, *, apply: bool = True) -> None:
        """Hide the line; move the divider once, through the handle's own move handling."""
        drag, self._drag = self._drag, None
        if drag is None:
            return
        from ..design.app_events import unlisten
        unlisten(self)
        self._timer.start(0)                       # deferred work runs after this pass
        from shiboken6 import isValid
        guide = self._guides.get(id(drag.window))
        if guide is not None and isValid(guide):
            guide.hide()
        if not apply or not isValid(drag.handle) or not isValid(drag.splitter):
            return
        if event is not None:
            drag.position = drag.position_for(event.globalPosition())
        if drag.position == drag.current():
            return
        # The handle maps the global point into the splitter and subtracts the press offset: give it
        # the point that lands on ``drag.position``.
        across = drag.handle.geometry().center()
        inside = (QPoint(across.x(), drag.position + drag.offset) if drag.vertical()
                  else QPoint(drag.position + drag.offset, across.y()))
        global_point = QPointF(drag.splitter.mapToGlobal(inside))
        handle_point = QPointF(drag.handle.mapFromGlobal(global_point.toPoint()))
        move = QMouseEvent(QEvent.Type.MouseMove, handle_point, global_point, Qt.MouseButton.NoButton,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self._replaying = True
        try:
            QApplication.sendEvent(drag.handle, move)
        finally:
            self._replaying = False

    def eventFilter(self, watched, event):
        kind = event.type()
        if self._replaying:
            return False
        if kind == QEvent.Type.ChildAdded and isinstance(watched, QSplitter):
            if watched.property('_drag_state_watched'):
                # The handle is still being constructed here: look once it exists.
                QTimer.singleShot(0, self, lambda splitter=watched: self._watch_handles(splitter))
            return False
        if self._drag is not None and not isinstance(watched, QSplitterHandle):
            # Only while the line is shown (the application-wide filter).
            if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._finish(None)                 # where the line was last shown
            elif (kind == QEvent.Type.ApplicationStateChange       # a plain QEvent in PySide: ask the application
                  and QApplication.applicationState() != Qt.ApplicationState.ApplicationActive):
                self._finish(None)
            return False
        if not isinstance(watched, QSplitterHandle):
            return False
        if kind == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                self._finish(None, apply=False)    # a drag whose release never came
                self._active = True
                self._timer.start()
                self._begin(watched, event)
            return False                           # the handle records its own press offset
        if kind == QEvent.Type.MouseMove and self._drag is not None:
            if watched is not self._drag.handle:
                return True                            # another handle: no live move under the line
            if not event.buttons() & Qt.MouseButton.LeftButton:
                self._finish(event)                    # the release went elsewhere: put it where the line is
                return False
            self._follow(event)
            return True                                # nothing is laid out while the line moves
        if kind == QEvent.Type.MouseButtonRelease:
            if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
                self._finish(event)
            if self._active:
                # After the splitter has handled the release itself.
                self._timer.start(0)
        return False

    def settle(self) -> None:
        self._timer.stop()
        self._timer.setInterval(SETTLE_MS)
        self._active = False
        while self._pending:
            key = next(iter(self._pending))
            callback = self._pending.pop(key)
            try:
                callback()
            except RuntimeError:
                continue                           # its widget is gone
            except Exception:
                import traceback
                traceback.print_exc()


_STATE: SplitterDragState | None = None


def drag_state() -> SplitterDragState:
    global _STATE
    if _STATE is None:
        _STATE = SplitterDragState()
    return _STATE


def watch(splitter: QSplitter, *, guide: bool = True) -> None:
    drag_state().watch(splitter, guide=guide)


def active() -> bool:
    return _STATE is not None and _STATE.active()


def guiding() -> bool:
    return _STATE is not None and _STATE.guiding()


def defer(key: Hashable, callback: Callable[[], object]) -> bool:
    return _STATE is not None and _STATE.defer(key, callback)
