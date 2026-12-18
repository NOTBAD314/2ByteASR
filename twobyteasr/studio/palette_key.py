"""Ctrl+Space on Windows, where Chinese input methods use it as their own on / off key (2026-12-16).

Windows lists Ctrl+Space as an input-method hot key (IMM hot key 0x10 and 0x70, ``HKCU\\Control Panel\\Input Method\\
Hot Keys``). Pressed while such a layout is active, it switches the input method and the program is then sent nothing
or a key-down whose virtual key is ``VK_PROCESSKEY``; only the scan code still says it was the space bar. So:

* While the workbench is in front and no text is being typed, the key is asked for with ``RegisterHotKey``. That is
  decided before any input method sees the key, so the search opens and the input method stays as it was, ready for
  the first word. It is given back as soon as the window loses the front or a text box takes the keyboard: there the
  key stays the input method's.
* If another program holds the key already, or the input method was first, ``taken_space`` reads the space bar out of
  the ``VK_PROCESSKEY`` message.

Nothing is asked for on other systems, without a real window (tests), or on a desktop the user is not looking at.
"""
from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from ..design.app_events import listen

KEY = 'Ctrl+Space'
WM_HOTKEY, VK_PROCESSKEY, VK_SPACE, SPACE_SCAN_CODE = 0x0312, 0xE5, 0x20, 0x39
HOTKEY_ID = 0x2B59
MOD_CONTROL, MOD_NOREPEAT = 0x0002, 0x4000


def taken_space(message) -> bool:
    """Whether the key-down an input method took (``VK_PROCESSKEY``) is the space bar."""
    if int(message.wParam) != VK_PROCESSKEY:
        return False
    if (int(message.lParam) >> 16) & 0xFF == SPACE_SCAN_CODE:
        return True
    try:
        return ctypes.windll.imm32.ImmGetVirtualKey(ctypes.c_void_p(message.hwnd)) == VK_SPACE
    except (AttributeError, OSError):
        return False


def _users_desktop() -> bool:
    """False on a private desktop (scripts run there): its key must not be taken from the one the user works on."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetThreadDesktop.restype = ctypes.c_void_p
    name = ctypes.create_unicode_buffer(64)
    desktop = ctypes.c_void_p(user32.GetThreadDesktop(kernel32.GetCurrentThreadId()))
    user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), None)
    return name.value.casefold() == 'default'


class PaletteKey(QObject):
    """Holds the key while the workbench can use it. ``pressed`` runs whatever Ctrl+Space is bound to."""

    def __init__(self, page):
        super().__init__(page)
        self.page, self.held = page, False
        self.possible = sys.platform == 'win32' and QGuiApplication.platformName() == 'windows' and _users_desktop()
        if not self.possible:
            return
        self.later = QTimer(self)
        self.later.setSingleShot(True)
        self.later.timeout.connect(self.sync)
        listen(self, (QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate, QEvent.Type.ApplicationDeactivate))
        app = QApplication.instance()
        app.focusChanged.connect(self._ask)
        app.aboutToQuit.connect(self.release)

    def eventFilter(self, _watched, event):
        if event.type() == QEvent.Type.ApplicationDeactivate:
            self.release()
        else:
            self._ask()
        return False

    def _ask(self, *_):
        self.later.start(0)          # several focus events belong to one change

    def wanted(self) -> bool:
        page = self.page
        return (page.isVisible() and page.window().isActiveWindow() and KEY in page._shortcut_lookup
                and QApplication.activeModalWidget() is None and not page._editing_has_focus())

    def sync(self):
        try:
            wanted = self.wanted()
        except RuntimeError:         # the page is going away
            wanted = False
        if not wanted:
            self.release()
        elif not self.held:
            self.held = bool(ctypes.windll.user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_NOREPEAT, VK_SPACE))

    def release(self):
        if self.held:
            ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
            self.held = False

    def pressed(self):
        from .quick_command_palette import _focused
        if _focused(self.page):
            self.page._dispatch_shortcut_key(KEY)
