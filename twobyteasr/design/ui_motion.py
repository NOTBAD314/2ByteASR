"""Small, interruptible motion policy for independent UI surfaces."""

from __future__ import annotations

import os
from contextlib import contextmanager

from PySide6.QtCore import QCoreApplication, QEvent, QEasingCurve, QVariantAnimation, Qt, QObject, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget, QSplitter


MOTION_FAST_MS = 120
MOTION_STANDARD_MS = 180
MOTION_EMPHASIS_MS = 280
MOTION_PANEL_MS = 240


def system_reduced_motion() -> bool:
    if os.environ.get("TWOBYTEASR_REDUCE_MOTION") == "1":
        return True
    if os.name == "nt":
        try:
            import ctypes

            enabled = ctypes.c_int(1)
            # SPI_GETCLIENTAREAANIMATION: Windows accessibility animation policy.
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
            return not bool(enabled.value)
        except (AttributeError, OSError):
            pass
    return False


def reduced_motion() -> bool:
    app = QApplication.instance()
    explicit = app.property("reduceMotion") if app is not None else None
    return bool(explicit) if explicit is not None else system_reduced_motion()


class _MotionPolicy(QObject):
    changed = Signal(bool)

    def eventFilter(self, watched, event):
        # QApplication filters receive all UI events. Share one filter across mascots.
        if (watched is self.app and event.type() == QEvent.Type.DynamicPropertyChange
                and event.propertyName() == b"reduceMotion"):
            self.changed.emit(reduced_motion())
        return False


def watch_motion(slot):
    app = QApplication.instance()
    policy = getattr(app, "_motion_policy", None)
    if policy is None:
        policy = app._motion_policy = _MotionPolicy(app)
        policy.app = app
        from .app_events import listen
        listen(policy, (QEvent.Type.DynamicPropertyChange,))
    policy.changed.connect(slot)


def motion_duration(token_ms: int) -> int:
    return 0 if reduced_motion() else max(0, int(token_ms))


def settle_layout(root: QWidget, *, invalidate: bool = False) -> None:
    for _step in settle_layout_steps(root, invalidate=invalidate):
        pass


def settle_layout_steps(root: QWidget, *, invalidate: bool = False):
    """Drain geometry work only. Never run timers, input, network or paint."""
    from .gui_slices import GuiSlice
    from shiboken6 import isValid
    budget = GuiSlice()
    if not isValid(root):   # the generator starts lazily, possibly after its page was closed
        return
    root.ensurePolished()
    # Hidden pages can contain thousands of controls. They do not participate
    # in this transition's geometry and will settle naturally when shown.
    # Walk only the visible tree (pruning hidden subtrees at their top) instead
    # of listing every descendant of the window and testing each one
    # (2026-10-12: a page switch enumerated all pages' widgets).
    direct = Qt.FindChildOption.FindDirectChildrenOnly
    layout_request = QEvent.Type.LayoutRequest
    stack = [root]
    while stack:
        yield from budget.checkpoint()
        widget = stack.pop()
        if not isValid(widget):
            continue
        if widget.layout() is not None:
            if invalidate:
                # A hidden ancestor defers resize events. Cached nested
                # layouts may still describe its pre-project placeholder.
                widget.layout().invalidate()
            widget.layout().activate()
        QCoreApplication.sendPostedEvents(widget, layout_request)
        if isinstance(widget, QSplitter):
            widget.refresh()
        children = [child for child in widget.findChildren(QWidget, options=direct) if not child.isHidden()]
        stack.extend(reversed(children))


def flush_layout_requests(levels: int = 8) -> None:
    """Deliver the layout passes already posted, now instead of over the next event-loop turns.

    A row that changes its height tells its parent with a posted LayoutRequest, the parent tells
    its own, and Qt delivers one such level per call. No timers, input, network or painting."""
    for _ in range(levels):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)


@contextmanager
def atomic_layout(root: QWidget, *, geometry_root: QWidget | None = None, settle_children: bool = True):
    """Nested-safe first-frame boundary; native media ownership is unchanged."""
    enabled = root.updatesEnabled()
    if enabled:
        root.setUpdatesEnabled(False)
    try:
        yield
        from ..diagnostics.navigation_timing import phase
        with phase('navigation.settle'):
            target = geometry_root if geometry_root is not None else root
            if settle_children:
                settle_layout(target)
            elif target.layout() is not None:
                target.layout().activate()
    finally:
        if enabled:
            root.setUpdatesEnabled(True)
            root.update()


class _RevealCue(QWidget):
    """A local 2px edge cue; never animates a layout or the video surface."""
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setGeometry(0, 0, parent.width(), 2)
        self._progress = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(motion_duration(MOTION_STANDARD_MS))
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._advance)
        self.animation.finished.connect(self.deleteLater)

    def _advance(self, value):
        self._progress = float(value)
        self.update()

    def paintEvent(self, event):
        from .theme_manager import theme_key
        from .ui_theme import theme_definition
        color = QColor(theme_definition(theme_key()).accent)
        color.setAlphaF((1.0-self._progress)*.65)
        painter = QPainter(self)
        painter.fillRect(self.rect(), color)


def reveal_cue(widget: QWidget) -> None:
    if reduced_motion() or not widget.isVisible():
        return
    old = getattr(widget, '_reveal_cue', None)
    if old is not None:
        try:
            old.animation.stop(); old.hide(); old.deleteLater()
        except RuntimeError:
            pass
    cue = _RevealCue(widget)
    widget._reveal_cue = cue
    cue.show(); cue.raise_(); cue.animation.start()


__all__ = [
    "MOTION_EMPHASIS_MS", "MOTION_FAST_MS", "MOTION_STANDARD_MS",
    "motion_duration", "reduced_motion", "system_reduced_motion",
]
