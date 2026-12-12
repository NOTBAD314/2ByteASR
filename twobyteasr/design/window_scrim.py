"""A reusable uniform-opacity Windows dimmer. Its owner keeps the existing input guard."""
from functools import lru_cache
import sys

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor,QPainter
from PySide6.QtWidgets import QApplication,QWidget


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
