"""Own first presentation and trace the handoff to the desktop window."""

import ctypes
import os
import traceback
from ctypes import wintypes
from enum import Enum

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QGuiApplication

from ..diagnostics.startup_trace import mark, trace
from .window_constraints import existing_native_handle


def window_state(window):
    hwnd = existing_native_handle(window)
    screen = window.screen()
    state = dict(object_id=id(window), hwnd=hwnd, visible=window.isVisible(),
                 minimized=window.isMinimized(), maximized=window.isMaximized(),
                 opacity=window.windowOpacity(), geometry=list(window.geometry().getRect()),
                 screen=screen.name() if screen else None, device_pixel_ratio=window.devicePixelRatioF(),
                 window_flags=int(window.windowFlags()))
    if hwnd and os.name == "nt" and QGuiApplication.platformName() == 'windows':
        user = ctypes.windll.user32
        handle = wintypes.HWND(hwnd)
        user.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user.GetWindow.restype = wintypes.HWND
        style = user.GetWindowLongW(handle, -20)
        owner = user.GetWindow(handle, 4)
        visible = bool(user.IsWindowVisible(handle))
        user.GetForegroundWindow.restype = wintypes.HWND
        foreground = user.GetForegroundWindow()
        cloaked = wintypes.DWORD()
        cloak_status = ctypes.windll.dwmapi.DwmGetWindowAttribute(handle, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        state.update(native_visible=visible, native_minimized=bool(user.IsIconic(handle)), native_owner=owner,
                     native_extended_style=style, native_state_style=user.GetWindowLongW(handle, -16),
                     native_foreground=foreground == hwnd, foreground_hwnd=foreground,
                     native_cloaked=cloaked.value if cloak_status == 0 else None,
                     taskbar_candidate=visible and bool(style & 0x40000 or not owner and not style & 0x80))
    return state


class StartupPhase(Enum):
    INITIALIZING = 'initializing'
    PRESENTING = 'presenting'
    RUNNING = 'running'
    SHUTTING_DOWN = 'shutting_down'


class StartupWindow(QObject):
    def __init__(self, window, after_first_frame):
        super().__init__(window)
        self.window = window
        self.after_first_frame = after_first_frame
        self.phase = StartupPhase.INITIALIZING
        self.first_paint = False
        self.cover_released = False
        self.recovery_available = False
        window.installEventFilter(self)
        trace("MAIN_WINDOW_LIFECYCLE", event="created", **window_state(window))

    def present(self):
        if self.phase is not StartupPhase.INITIALIZING:
            return
        from .launch_picture import adopt

        window = self.window
        window._apply_initial_geometry_once()
        adopt(window)
        self.phase = StartupPhase.PRESENTING
        self.recovery_available = True
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        mark("FIRST_SHOW", **window_state(window))
        # An occluded desktop can suppress paint. Release the cover in that
        # case without reactivating or changing the main window state.
        QTimer.singleShot(400, self, self._cover_timeout)
        for delay in (1000, 3000, 5000):
            QTimer.singleShot(delay, self, lambda delay=delay: self._sample(delay))
        QTimer.singleShot(5000, self, self._end_startup_validation)

    def _end_startup_validation(self):
        self.recovery_available = False

    def _validate_native_visibility(self):
        if not self.recovery_available or self.phase is StartupPhase.SHUTTING_DOWN:
            return
        state = window_state(self.window)
        if (not state.get("hwnd") or not state["visible"] or state["minimized"]
                or state.get("native_minimized") or state.get("native_cloaked") != 0
                or state.get("native_owner") or state.get("native_visible") is not False):
            return
        # Qt still expects the owner to be visible. Restore the native flag
        # once while respecting present focus, position and Z ordering.
        self.recovery_available = False
        hwnd = wintypes.HWND(state["hwnd"])
        ok = bool(ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x57))
        trace("MAIN_WINDOW_LIFECYCLE", event="native_visibility_recovery", before=state, succeeded=ok,
              **window_state(self.window))

    def _sample(self, delay):
        if self.phase is not StartupPhase.SHUTTING_DOWN:
            trace("MAIN_WINDOW_LIFECYCLE", event="sample", sample_ms=delay,
                  phase=self.phase.value, **window_state(self.window))

    def _release_cover(self, *, animate, reason):
        if self.cover_released:
            return
        self.cover_released = True
        from .launch_picture import dismiss
        trace("MAIN_WINDOW_LIFECYCLE", event="cover_release", reason=reason,
              **window_state(self.window))
        dismiss(fade=animate)

    def _cover_timeout(self):
        if self.phase is StartupPhase.PRESENTING:
            self._release_cover(animate=False, reason='paint_timeout')

    def _presented(self):
        if self.phase is not StartupPhase.PRESENTING or not self.first_paint:
            return
        state = window_state(self.window)
        if state.get("native_visible") is False:
            self._validate_native_visibility()
            state = window_state(self.window)
        if (not state['visible'] or not state.get('native_visible', True)
                or state['minimized'] or state.get('native_minimized', False)):
            self.first_paint = False
            return
        self.phase = StartupPhase.RUNNING
        self._release_cover(animate=True, reason='first_frame')
        mark("INTERACTIVE", **state)
        self.after_first_frame()

    def eventFilter(self, window, event):
        event_type = event.type()
        if (self.phase is StartupPhase.PRESENTING and event_type == QEvent.Type.Paint
                and not self.first_paint and not window.isMinimized() and window.isVisible()):
            self.first_paint = True
            mark("FIRST_PAINT")
            QTimer.singleShot(0, self, self._presented)
        if event_type in {QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Close,
                          QEvent.Type.WindowStateChange, QEvent.Type.WinIdChange}:
            source = [f"{os.path.basename(frame.filename)}:{frame.lineno}:{frame.name}"
                      for frame in traceback.extract_stack(limit=16)[:-1]]
            trace("MAIN_WINDOW_LIFECYCLE", event=event_type.name, spontaneous=event.spontaneous(),
                  phase=self.phase.value, source=source, **window_state(window))
        if self.phase is StartupPhase.PRESENTING and (
                event_type == QEvent.Type.Hide or
                event_type == QEvent.Type.WindowStateChange and window.isMinimized()):
            QTimer.singleShot(0, self, self._window_withdrawn)
        if event_type == QEvent.Type.Close:
            self._end_startup_validation()
        elif self.recovery_available and event_type in {QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.WinIdChange}:
            QTimer.singleShot(0, self, self._validate_native_visibility)
        return False

    def _window_withdrawn(self):
        if self.phase is StartupPhase.PRESENTING and (not self.window.isVisible() or self.window.isMinimized()):
            self._release_cover(animate=False, reason='window_hidden_or_minimized')

    def shutdown(self):
        from .launch_picture import cancel_handoff

        self.phase = StartupPhase.SHUTTING_DOWN
        cancel_handoff()
