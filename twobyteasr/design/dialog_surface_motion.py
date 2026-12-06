"""Rounded dialog motion on the dialog's own Qt backing store.

2026-12-03 (user: opening the AI settings showed the panel several times over, offset, on a black
box, and it was not smooth): a dialog that is its own native window has nothing under its backing
store. Every frame drew the shrunken, half-transparent panel over the previous frame, never
cleared, starting from the new window's black. A window now first paints what it covers (the
main window as it was, without the dim, taken once) and the dim at its current strength, then the
panel. A card inside the main window (the model picker) is painted over by its parent as before.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSizeF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QDialog, QGraphicsEffect

from . import motion_tokens as tokens
from .painted_motion import PaintedMotion
from ..diagnostics.navigation_timing import timed


class DialogSurfaceMotion(QGraphicsEffect):
    """Paint a single captured surface, then draw live content on the same paint device."""

    def __init__(self, dialog, origin, frame_ms, retired):
        super().__init__(dialog)
        self.setObjectName('dialogCanvas')
        self.dialog = dialog
        self.origin = origin
        self.frame_ms = frame_ms
        self.retired = retired
        self.picture = QPixmap()
        self.capture_pending = True
        self.opening = True
        self.amount = 0.0
        self.initial = 0.0
        self.result = None
        self.on_closed = None
        self.clock = None
        self.backdrop = None
        self._under = None             # (picture of what a window covers, its top left in it)
        self._disposed = False
        self.token = tokens.SETTINGS_TRANSITION if getattr(dialog, 'UNIFIED_TRANSITION', False) else tokens.STUDIO_DIALOG
        self.curve = tokens.easing_curve(self.token)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)

    def prepare(self):
        if self._disposed or not self.dialog.isVisible():
            return
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.backdrop = getattr(self.dialog, '_modal_backdrop', None)
        self.arm()

    def arm(self):
        self.clock = PaintedMotion(self.token.ms, self.frame_ms)
        if self.opening:
            self.amount = self.curve.valueForProgress(self.clock.first_interval())
        self.update()
        self.timer.start(self.frame_ms)

    def close(self, result, *, on_closed=None):
        if self.result is not None:
            return
        self.result = result
        self.on_closed = on_closed
        self.opening = False
        self.initial = self.amount
        self._under = None             # what it covers now (the main window may have changed)
        # A close before the first visible frame has no panel to animate.
        if not self.amount:
            self.finish()
            return
        self.arm()
        # A covered or deactivated window may receive no paint to acknowledge
        # the closing frame. Keep the normal motion, but release its owner if
        # the platform stops exposing the backing store altogether.
        from .transitions import GHOST_SAFETY_MS
        QTimer.singleShot(GHOST_SAFETY_MS, self, self.finish)

    def tick(self):
        from .transitions import _keep_heap_quiet
        _keep_heap_quiet()
        if self.clock.finished:
            self.finish()
        elif (p := self.clock.step()) is not None:
            k = self.curve.valueForProgress(p)
            target = 1.0 if self.opening else 0.0
            self.amount = self.initial + (target - self.initial) * k
            self.update()
            if self.backdrop is not None:
                self.backdrop.set_progress(self.backdrop.ALPHA * self.amount)

    @timed('dialog.motion.paint')
    def draw(self, painter):
        if self.capture_pending:
            from ..diagnostics.navigation_timing import phase
            with phase('dialog.motion.snapshot'):
                self.picture = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, QPoint(),
                                                 QGraphicsEffect.PixmapPadMode.NoPad)
            self.capture_pending = False
        if self.picture.isNull():
            self.drawSource(painter)
        elif self.opening and self.amount >= 1.0:
            painter.drawPixmap(QPoint(), self.picture)
        else:
            if self.dialog.isWindow():
                self._paint_under(painter)
            if self.amount <= 0.0:
                if self.clock is not None:
                    self.clock.painted()
                return
            bounds = QRectF(self.dialog.rect())
            size = 1.0 - (1.0 - tokens.DIALOG_SURFACE_SCALE) * (1.0 - self.amount)
            anchor = bounds.center()
            if self.origin is not None:
                clicked = self.dialog.mapFromGlobal(self.origin.center())
                anchor = QPointF(max(0, min(bounds.width(), clicked.x())),
                                 max(0, min(bounds.height(), clicked.y())))
            rect = QRectF(anchor * (1.0 - size), bounds.size() * size)
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setOpacity(self.amount)
            painter.drawPixmap(rect, self.picture, QRectF(self.picture.rect()))
            painter.restore()
        if self.clock is not None:
            self.clock.painted()

    def _capture_under(self):
        """What the window covers, without the dim: the dim's own held picture of the main window
        while it fades, else the main window's widgets under the window, drawn once."""
        dialog = self.dialog
        parent = dialog.parentWidget()
        host = parent.window() if parent is not None else None
        if host is None or host is dialog or not host.isVisible():
            return QPixmap(), QPoint()
        at = host.mapFromGlobal(dialog.mapToGlobal(QPoint()))
        backdrop = getattr(dialog, '_modal_backdrop', None)
        held = getattr(backdrop, '_under', None)
        if isinstance(held, QPixmap) and not held.isNull():
            return QPixmap(held), at
        from ..diagnostics.navigation_timing import phase
        guarded = backdrop is not None and hasattr(backdrop, '_grabbing')
        if guarded:
            backdrop._grabbing = True      # the dim leaves itself out of the picture
        try:
            with phase('dialog.motion.under'):
                picture = host.grab(QRect(at, dialog.size()))
        finally:
            if guarded:
                backdrop._grabbing = False
        return picture, QPoint()

    def _paint_under(self, painter):
        if self._under is None:
            self._under = self._capture_under()
        picture, at = self._under
        bounds = QRectF(self.dialog.rect())
        if picture.isNull():
            from .main_ui_dialogs import _active_theme
            painter.fillRect(bounds, QColor(getattr(self.dialog, '_theme_fill', _active_theme().surface)))
        else:
            from .device_pixels import draw_picture
            ratio = picture.devicePixelRatio() or 1.0
            draw_picture(painter, QPointF(), picture,
                         QRectF(QPointF(at) * ratio, QSizeF(bounds.size()) * ratio))
        backdrop = getattr(self.dialog, '_modal_backdrop', None)
        alpha = getattr(backdrop, 'alpha', 0) if backdrop is not None else 0
        if alpha > 0 and hasattr(backdrop, 'color'):
            fill = QColor(backdrop.color)
            fill.setAlpha(max(0, min(255, round(alpha))))
            painter.fillRect(bounds, fill)

    def finish(self, *, cancelled=False):
        if self._disposed:
            return
        self._disposed = True
        self._under = None
        self.timer.stop()
        dialog, result = self.dialog, self.result
        self.retired()
        if self.backdrop is not None:
            if not cancelled and result is None:
                self.backdrop.set_progress(self.backdrop.ALPHA)
            elif result is not None:
                self.backdrop.set_progress(0)
                self.backdrop.flight_owned = False
        if result is not None and not cancelled and dialog.isVisible():
            if self.on_closed is None:
                QDialog.done(dialog, result)
            else:
                self.on_closed()
        if dialog.graphicsEffect() is self:
            dialog.setGraphicsEffect(None)
