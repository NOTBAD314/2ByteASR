"""Resident-only motion. No effect or snapshot is attached to an editor or player."""
from PySide6.QtCore import QEvent, QPoint, Qt, QVariantAnimation
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from ..design import motion_tokens as tokens
from ..design.ui_motion import reduced_motion, watch_motion
from . import bunny_events, ui_zoom


def enabled(values=None):
    prefs = bunny_events.load() if values is None else values
    return prefs.get('animate', True) and not reduced_motion()


def cancel(window):
    image = getattr(window, '_bunny_departure', None)
    if image is not None:
        image.finish()


def arrive(window, mascot, *, greet=False, still=None, values=None):
    cancel(window)
    if mascot is None:
        return
    mascot.cancel_entrance()
    if not enabled(values) or mascot.held_still or window.isMinimized():
        return
    mascot.enter(tokens.BUNNY_ENTER, ui_zoom.px(tokens.BUNNY_ENTER_RISE_PX),
                 cue_ms=tokens.BUNNY_ENTER_WAVE_DELAY_MS, cue=(lambda: mascot.act('hello')) if greet else None,
                 still_visible=still is not None)
    if still is not None:
        mascot.continue_entrance(still.fade_start)


def depart(window, mascot, values=None):
    if (mascot is None or not mascot.isVisible() or not window.isVisible() or window.isMinimized()
            or mascot.drawn_away or not enabled(values)):
        return
    cancel(window)
    # Capture only this transparent widget. Its real native carrier and input
    # region can be retired immediately even while the last pose fades out.
    image = _Departure(window, mascot)
    window._bunny_departure = image
    image.show()
    image.raise_()
    image.fade.start()


class _Departure(QWidget):
    def __init__(self, window, mascot):
        floating = mascot.window() is not window
        if floating:
            from .bunny_puck import _tool_flags
            flags = _tool_flags(False)
        else:
            flags = Qt.WindowType.Widget
        super().__init__(window, flags)
        self.owner = window
        self.setObjectName('bunnyDeparture')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.picture = mascot.grab()
        self.resize(mascot.size())
        origin = mascot.mapToGlobal(QPoint())
        self.move(origin if floating else window.mapFromGlobal(origin))
        self.fade = QVariantAnimation(self)
        self.fade.setDuration(tokens.PAGE_OUT.ms)
        self.fade.setEasingCurve(tokens.easing_curve(tokens.PAGE_OUT))
        self.fade.setStartValue(0.)
        self.fade.setEndValue(1.)
        self.fade.valueChanged.connect(self.update_frame)
        self.fade.finished.connect(self.finish)
        window.installEventFilter(self)
        watch_motion(self.motion_changed)

    def eventFilter(self, watched, event):
        if watched is self.owner and event.type() in (QEvent.Type.Hide, QEvent.Type.Close,
                QEvent.Type.WindowStateChange, QEvent.Type.Move, QEvent.Type.Resize):
            self.finish()
        return False

    def motion_changed(self, reduced):
        if reduced:
            self.finish()

    def finish(self):
        if getattr(self.owner, '_bunny_departure', None) is self:
            self.owner._bunny_departure = None
            self.owner.removeEventFilter(self)
            self.fade.stop()
            self.hide()
            self.deleteLater()

    def update_frame(self, value):
        self.update()

    def paintEvent(self, event):
        progress = self.fade.currentValue()
        with QPainter(self) as painter:
            painter.setOpacity(1. - progress)
            painter.drawPixmap(0, round(progress * 9), self.picture)
