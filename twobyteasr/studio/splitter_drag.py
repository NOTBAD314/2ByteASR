"""Is a workbench divider being dragged? One answer for every view (2026-12-08).

User: dragging a divider lagged behind the pointer. Every step re-did work that only has to be
right once the divider rests (a synchronous window redraw, a new caption raster), so a step
took 25-45 ms. Views ask ``active()`` and hand such
work to ``defer(key, callback)``; it runs once when the drag rests: the mouse button comes up on
a handle, or no divider moved for ``SETTLE_MS`` (a pause mid-drag counts as resting).
The deferred callbacks always run: ``settle`` takes them all, also after a failing one.
"""

from __future__ import annotations

from typing import Callable, Hashable

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QSplitter, QSplitterHandle

SETTLE_MS = 120


class SplitterDragState(QObject):
    def __init__(self):
        super().__init__()
        self._active = False
        self._pending: dict[Hashable, Callable[[], object]] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SETTLE_MS)
        self._timer.timeout.connect(self.settle)

    def watch(self, splitter: QSplitter) -> None:
        if splitter.property('_drag_state_watched'):
            return
        splitter.setProperty('_drag_state_watched', True)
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

    def defer(self, key: Hashable, callback: Callable[[], object]) -> bool:
        """Run ``callback`` once the drag rests; False (nothing kept) when no drag is on."""
        if not self._active:
            return False
        self._pending[key] = callback
        return True

    def _moved(self, *_args) -> None:
        self._active = True
        self._timer.start()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.ChildAdded and isinstance(watched, QSplitter):
            # The handle is still being constructed here: look once it exists.
            QTimer.singleShot(0, self, lambda splitter=watched: self._watch_handles(splitter))
        elif kind == QEvent.Type.MouseButtonPress and isinstance(watched, QSplitterHandle):
            self._active = True
            self._timer.start()
        elif kind == QEvent.Type.MouseButtonRelease and isinstance(watched, QSplitterHandle) and self._active:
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


def watch(splitter: QSplitter) -> None:
    drag_state().watch(splitter)


def active() -> bool:
    return _STATE is not None and _STATE.active()


def defer(key: Hashable, callback: Callable[[], object]) -> bool:
    return _STATE is not None and _STATE.defer(key, callback)
