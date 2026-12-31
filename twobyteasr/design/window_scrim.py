"""A reusable uniform-opacity Windows dimmer. Its owner keeps the existing input guard."""
from functools import lru_cache
import sys

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QColor,QPainter
from PySide6.QtWidgets import QApplication,QDialog,QWidget


@lru_cache(maxsize=1)
def supported():
    if sys.platform!='win32' or QApplication.platformName()!='windows':
        return False
    import ctypes
    yes=ctypes.c_int()
    return ctypes.windll.dwmapi.DwmIsCompositionEnabled(ctypes.byref(yes))==0 and bool(yes.value)


class WindowScrim(QWidget):
    def __init__(self,cover):
        flags = (Qt.Tool|Qt.FramelessWindowHint|Qt.NoDropShadowWindowHint
                 |Qt.WindowDoesNotAcceptFocus|Qt.WindowTransparentForInput)
        super().__init__(cover.owner,flags)
        self.cover=cover
        self.backdrop=None
        self.color=QColor(Qt.black)
        self.setObjectName('settingsShade')
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowOpacity(0.)
        cover.installEventFilter(self)

    def attach(self,backdrop):
        from ..app import floating_anchor
        self.backdrop=backdrop
        self.color=QColor(backdrop.color)
        self.setGeometry(self.cover.geometry())
        self.winId()
        floating_anchor.no_system_animation(self)
        self.setWindowOpacity(0.)
        self.show()
        self.follow()
        self.update()
        self.dim(backdrop.alpha)

    def follow(self):
        from ..app import floating_anchor
        import ctypes
        from ctypes import wintypes
        floating_anchor.cover_window(self,self.cover.owner)
        user=ctypes.WinDLL('user32')
        set_pos=user.SetWindowPos
        set_pos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
        set_pos(int(self.winId()),int(self.cover.winId()),0,0,0,0,0x213)

    def dim(self,alpha):
        if self.color!=self.backdrop.color:
            self.color=QColor(self.backdrop.color)
            self.update()
        self.setWindowOpacity(max(0.,min(1.,alpha/255.)))

    def release(self):
        self.setWindowOpacity(0.)
        self.hide()
        self.backdrop=None

    def eventFilter(self,watched,event):
        if self.backdrop is not None and watched is self.cover:
            if event.type() in (QEvent.Move,QEvent.Resize,QEvent.ScreenChangeInternal):
                self.follow()
            elif event.type()==QEvent.Hide:
                self.hide()
            elif event.type()==QEvent.Show:
                self.show()
                self.follow()
        return False

    def paintEvent(self,event):
        with QPainter(self) as painter:
            painter.fillRect(event.rect(),self.color)


class CompositorScrim(QObject):
    """The dim as one flat colour the compositor fades by itself (2026-12-18: the Qt dimmer set a window's
    opacity once a frame from the GUI thread, in between everything else that thread does when a dialog
    opens, so the dim stepped). It lies right over ``host``, under its dialogs, and takes no input."""

    active = []                 # bottom to top

    def __init__(self, host, backdrop, dialog=None):
        super().__init__(host)
        self.host = host
        self.dialog = dialog        # whose dim this is
        self.backdrop = backdrop
        self.color = QColor(backdrop.color)
        self.cover = None
        self.stage = self.layer = None
        self._build()
        self.active.append(self)
        host.installEventFilter(self)

    def _build(self):
        from . import compositor
        from .panel_flight import WindowPanel, shell
        hwnd = int(self.host.winId())
        below = [scrim for scrim in self.active if scrim.host is self.host and scrim.stage is not None]
        rect = compositor.window_rect(hwnd, inside=True)
        stage = compositor.Stage.acquire(hwnd, rect, above=below[-1].stage.hwnd if below else hwnd)
        if stage is None:
            raise OSError('no stage for the dim')
        color = QColor(self.color)
        color.setAlpha(255)
        # Only what is not dimmed yet, in its own outline. 2026-12-23 (user: popups over popups must not get
        # darker and darker): over a card in the main window (``ModalHost``) the rest is dimmed already.
        shape = card_shape(self.host)
        if shape is None and isinstance(self.host, QDialog):
            shape = WindowPanel(self.host).shape()
        if shape is not None and shape[4] > 0:
            x, y, width, height, radius = shape[:5]
            self.layer = stage.picture(shell(width, height, radius, color)).put(x=x, y=y)
        else:
            self.layer = stage.fill(color, rect[2], rect[3])
        self.layer.put(opacity=max(0., min(1., self.backdrop.alpha / 255.)))
        self.stage = stage
        stage.show()

    def dim(self, alpha):
        if self.color != self.backdrop.color:
            self.color = QColor(self.backdrop.color)
            self._rebuild()
        self._guarded(lambda: self.layer.put(opacity=max(0., min(1., alpha / 255.))))

    def play(self, alpha, tween):
        self._guarded(lambda: self.layer.play(tween, opacity=max(0., min(1., alpha / 255.))))

    def _guarded(self, change):
        if self.stage is None:
            return
        try:
            change()
            self.stage.commit()
        except OSError:             # the display driver went away: no dim is better than a stuck one
            self.release()

    def _rebuild(self):
        stage, self.stage = self.stage, None
        if stage is not None:
            stage.release()
        try:
            self._build()
        except OSError:
            self.stage = None

    def release(self):
        from shiboken6 import isValid
        stage, self.stage = self.stage, None
        if self in self.active:
            self.active.remove(self)
        host, self.host, self.dialog = self.host, None, None     # no cycle through a window that may go
        if host is not None and isValid(host):
            host.removeEventFilter(self)
        if stage is not None:
            stage.release()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if self.stage is not None and watched is self.host:
            kind = event.type()
            if kind in (QEvent.Type.Resize, QEvent.Type.ScreenChangeInternal, QEvent.Type.Show):
                self._rebuild()
                # The window moves its card after this filter has run: once more with the card in its place.
                if kind != QEvent.Type.Show and getattr(self.host, '_modal_host', None) is not None:
                    QTimer.singleShot(0, self, lambda: self.stage is not None and self._rebuild())
            elif kind == QEvent.Type.Move:
                from . import compositor
                self.stage.place(compositor.window_rect(int(self.host.winId()), inside=True), keep=True)
            elif kind == QEvent.Type.Hide:
                stage, self.stage = self.stage, None
                stage.release()
        elif watched is self.host and event.type() == QEvent.Type.Show:
            self._rebuild()
        return False


def top_scrim(owner):
    """The window handle of the uppermost dim over ``owner`` (0 without one)."""
    found = [scrim for scrim in CompositorScrim.active if scrim.host is owner and scrim.stage is not None]
    return found[-1].stage.hwnd if found else 0


def card_shape(window):
    """``PanelFlight`` shape of the card shown inside ``window`` over its own dim, in the window; else None."""
    modal = getattr(window, '_modal_host', None)
    if not isinstance(modal, QWidget) or not modal.isVisible() or not modal.card.isVisible():
        return None
    from . import compositor
    from .panel_flight import CardPanel
    panel = CardPanel(modal.card)
    x, y = panel.rect()[:2]
    left, top = compositor.window_rect(panel.hwnd, inside=True)[:2]
    _x, _y, width, height, radius = panel.shape()[:5]
    return x - left, y - top, width, height, radius


def dimmed_by(host, other=None):
    """The open dialog that already dims ``host`` (the uppermost one), or None. ``other`` does not count."""
    from shiboken6 import isValid
    found = None
    for dialog in getattr(QApplication.instance(), '_spring_visible_dialogs', ()):
        if (dialog is not other and isValid(dialog) and dialog.isVisible()
                and getattr(dialog, '_modal_backdrop', None) is not None
                and dialog._modal_backdrop.parentWidget() is host):
            found = dialog
    return found


def acquire_over(backdrop, host, dialog=None):
    """The compositor's dim behind ``dialog`` over ``host``, or None where it cannot be used. Every surface is
    dimmed once: with a dialog open over ``host`` already, the new dim covers that dialog and nothing else."""
    from .panel_flight import usable
    if not usable():
        return None
    try:
        return CompositorScrim(dimmed_by(host, dialog) or host, backdrop, dialog)
    except (OSError, RuntimeError):
        return None


def acquire(backdrop,cover):
    if not supported():
        return None
    idle=getattr(cover,'_idle_scrim',None)
    if idle is None or idle.backdrop is not None:
        idle=WindowScrim(cover)
        if not hasattr(cover,'_idle_scrim'):
            cover._idle_scrim=idle
    idle.attach(backdrop)
    return idle
