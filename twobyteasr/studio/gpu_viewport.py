"""A view drawn by the GPU compositing engine, for places with no mpv picture under them.

``GpuViewportWidget`` shows scenes (``playback.gpu_scene``) the engine renders: the Custom, Top
and Front views of the 3D workspace. The main preview keeps mpv's window and takes the engine's
frames through the overlay channel instead.

Two ways of getting a frame on screen
-------------------------------------
* ``surface``: the widget owns a native window and the engine presents into it directly. Qt
  neither paints nor clears that window.
* ``readback``: the engine renders offscreen, the pixels come back, and Qt paints them. Slower by
  one copy, but it works wherever offscreen rendering works.

Which one is used is found out once per session (``gpu_engine.presents_to_windows``), on a
throwaway device and a throwaway window, because a driver that cannot set up a window takes the
whole device down with it when asked. Machines seen to need ``readback``: a Hyper-V guest with a
partitioned AMD adapter under Vulkan.

How it stays out of the way
---------------------------
* Everything that waits for the graphics card runs on one worker thread per widget. The Qt
  thread only records what is wanted (the newest scene, the newest size) and returns.
* Only the newest scene is drawn. Scenes that arrive while a frame is being drawn replace each
  other, so dragging a control never builds a queue.
* In ``surface`` mode the surface is released on the worker before the native window goes away
  (hide, close, a re-parenting that changes the window id, deletion of a parent). The Qt thread
  waits for that, for at most ``RELEASE_SECONDS``. A stuck worker keeps its own hidden native
  window until release, independent of the widget and its ancestors.
* When the engine is switched off, missing, or fails, the widget shows a line of text saying so
  and emits ``unavailable``; nothing else in the application depends on it.

Sizes given to the engine are physical pixels: the widget's size times the screen's scale factor.
"""

from __future__ import annotations

import json
import logging
import sys
import threading

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPlatformSurfaceEvent, QWindow
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..i18n import tr
from ..playback import gpu_engine

log = logging.getLogger(__name__)

RELEASE_SECONDS = 2.0
FRAME_TAKEN_SECONDS = 1.0


def _window_kind() -> str:
    """The engine's name for this platform's window handles, or '' where presenting is not wired up."""
    if sys.platform == 'win32':
        return 'win32'
    if sys.platform == 'darwin':
        return 'appkit'
    return ''


def fit_rect(frame_width, frame_height, width, height) -> tuple:
    """The largest rectangle of the frame's shape inside ``width`` x ``height``, centred: x, y, w, h."""
    if frame_width <= 0 or frame_height <= 0 or width <= 0 or height <= 0:
        return 0.0, 0.0, 0.0, 0.0
    if width * frame_height <= height * frame_width:
        fitted = (float(width), width * frame_height / frame_width)
    else:
        fitted = (height * frame_width / frame_height, float(height))
    return (width - fitted[0]) / 2, (height - fitted[1]) / 2, fitted[0], fitted[1]


# Only the GUI thread owns these. Neither a Python reference to a QWidget
# nor ignoring its close event keeps a native *child* alive at parent teardown.
_retiring = set()


class _RetiringWindows(QTimer):
    def __init__(self, thread, windows):
        super().__init__()
        self.thread_owner, self.windows = thread, windows
        _retiring.add(self)
        self.timeout.connect(self._check)
        self.start(50)

    def _check(self):
        if self.thread_owner.is_alive():
            return
        self.stop()
        for window in self.windows:
            window.deleteLater()
        self.windows = ()
        _retiring.discard(self)
        self.deleteLater()


class _SurfaceWatcher(QObject):
    """Hears from Qt that a native window is about to be destroyed, and has its surface released.

    Deleting a parent destroys a view's window without hiding the view first, and by then the
    view's own event handlers no longer run. This object is not part of the widget tree, so it
    still hears the one notice Qt gives while the native window exists.
    """

    def __init__(self, release):
        super().__init__()
        self._release = release

    def eventFilter(self, _watched, event):     # noqa: N802
        if (event.type() == QEvent.Type.PlatformSurface
                and event.surfaceEventType() == QPlatformSurfaceEvent.SurfaceEventType.SurfaceAboutToBeDestroyed):
            self._release()
        return False


class GpuViewportWidget(QWidget):
    """Shows scenes drawn by the GPU engine. Call ``show_scene`` with the newest scene; that is all."""

    frameShown = Signal(dict)       # the engine's report for a frame that reached the screen
    unavailable = Signal(str)       # why this view cannot draw; the text is also shown in the view
    _modeDecided = Signal(str)
    _frameReady = Signal(object, dict)

    def __init__(self, parent=None, *, engine=None, mode=None):
        """``engine`` and ``mode`` ('surface' or 'readback') are for tests; leave them out otherwise."""
        super().__init__(parent)
        self.setObjectName('gpuViewport')
        # A real window of its own; without the second attribute every ancestor would become one too.
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMinimumSize(16, 16)

        self._notice = QLabel(self)
        self._notice.setObjectName('gpuViewportNotice')
        self._notice.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._notice.setWordWrap(True)
        self._notice.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(self._notice)

        self._engine_override = engine
        self._mode_override = mode
        self._mode = ''                 # '' until found out, then 'surface' or 'readback'
        self._wake = threading.Condition()
        self._scene = None              # (text, width, height, scale) not drawn yet
        self._last_scene = None         # the scene on screen, drawn again after a resize or an expose
        self._window = 0                # native handle to draw into; 0 = hidden
        self._target = None             # detachable native child, owned on the GUI thread
        self._probe_window = None       # throwaway window for finding out the mode
        self._probe_handle = 0
        self._size = (0, 0)             # physical pixels
        self._dirty = False             # the window needs the last scene again
        self._letting_go = False        # the Qt thread is waiting for the worker to let go of the window
        self._closing = False
        self._deferred = False
        self._released = threading.Event()
        self._released.set()
        self._frame_taken = threading.Event()
        self._frame_taken.set()
        self._image = None              # readback mode: the frame Qt paints, and the bytes it points into
        self._image_bytes = None
        self._failed = ''
        self._frames = 0
        self._thread = None
        self._watched = None            # the QWindow whose destruction is being watched
        self._watcher = _SurfaceWatcher(self._detach)
        self.unavailable.connect(self._show_notice)
        self._modeDecided.connect(self._apply_mode)
        self._frameReady.connect(self._take_frame)
        self.destroyed.connect(lambda *_args, stop=self._stop_worker: stop())

    # ---- what callers use ----------------------------------------------------------------

    def show_scene(self, scene, scale: float = 1.0) -> None:
        """Draws ``scene`` (a ``gpu_scene.Scene`` or its JSON text) as soon as the worker is free.

        ``scale`` below 1 draws a smaller frame and stretches it, for a lighter preview while dragging.
        """
        if isinstance(scene, str):
            text = scene
            described = json.loads(scene)
            width, height = int(described['width']), int(described['height'])
        else:
            text, width, height = scene.to_json(), int(scene.width), int(scene.height)
        with self._wake:
            self._scene = (text, width, height, float(scale))
            self._wake.notify()

    def frames_shown(self) -> int:
        return self._frames

    def mode(self) -> str:
        """'surface', 'readback', or '' before the first frame has been attempted."""
        return self._mode

    def failure(self) -> str:
        """Why the view is not drawing, or '' while it is."""
        return self._failed

    def paintEngine(self):              # noqa: N802 (Qt name) — in surface mode Qt must not paint into the engine's window
        return None if self._mode == 'surface' else super().paintEngine()

    # ---- Qt events: record what changed, never wait for the graphics card ------------------

    def showEvent(self, event):         # noqa: N802
        super().showEvent(event)
        self._attach()

    def hideEvent(self, event):         # noqa: N802
        self._detach()
        super().hideEvent(event)

    def closeEvent(self, event):        # noqa: N802
        self._stop_worker()
        super().closeEvent(event)

    def resizeEvent(self, event):       # noqa: N802
        super().resizeEvent(event)
        self._redraw()

    def paintEvent(self, _event):       # noqa: N802
        if self._mode == 'surface':
            self._redraw()              # exposed again: the engine shows the last frame
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.black)
        if self._image is not None and not self._failed:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(QRectF(*fit_rect(self._image.width(), self._image.height(), self.width(), self.height())),
                              self._image)
        painter.end()

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.WinIdChange:
            # Re-parenting can replace the native window. The surface of the old one is already
            # released (Qt announced its destruction); draw into the new one.
            if self.isVisible():
                self._detach()
                self._attach()
        elif kind in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
            self._redraw()
        return super().event(event)

    # ---- attaching to and letting go of the native window ---------------------------------

    def _physical_size(self) -> tuple:
        ratio = self.devicePixelRatioF()
        # A fractional DPI must not ask for a readback larger than the view.
        pixels = int if (self._mode or self._mode_override) == 'readback' else round
        return max(1, pixels(self.width() * ratio)), max(1, pixels(self.height() * ratio))

    def _redraw(self) -> None:
        if self._target is not None:
            self._target.setGeometry(self.rect())
        with self._wake:
            self._size = self._physical_size()
            self._dirty = True
            self._wake.notify()

    def _attach(self) -> None:
        if self._deferred:
            self._fail(tr('GPU 视图未能及时释放，请重新打开视图。'))
        if self._failed or self._closing:
            return
        if not _window_kind() and self._mode_override != 'readback':
            self._mode_override = 'readback'        # no window presenting on this system yet; Qt paints the frames
        handle = int(self.winId())
        native = self.windowHandle()
        if native is not None and native is not self._watched:
            native.installEventFilter(self._watcher)
            self._watched = native
        if (self._mode or self._mode_override) != 'readback' and self._target is None:
            self._target = QWindow(native)
            self._target.setFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowTransparentForInput
                                  | Qt.WindowType.WindowDoesNotAcceptFocus)
            self._target.setGeometry(self.rect())
            if self._mode == 'surface':
                self._target.show()
        if self._target is not None:
            handle = int(self._target.winId())
        if not self._mode and self._mode_override is None and self._probe_window is None:
            # Found out on a window of its own, so a driver that fails leaves this one untouched.
            self._probe_window = QWidget()
            self._probe_window.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self._probe_window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            self._probe_window.resize(16, 16)
            self._probe_handle = int(self._probe_window.winId())
        with self._wake:
            self._window = handle
            self._size = self._physical_size()
            self._dirty = True
            self._released.clear()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name='gpu-viewport', daemon=True)
                self._thread.start()
            self._wake.notify()

    def _detach(self) -> None:
        """Has the worker release the surface and waits until it has, so the window can go away."""
        with self._wake:
            if self._closing or (self._window == 0 and self._released.is_set()):
                return
            self._window = 0
            self._letting_go = True
            self._wake.notify()
        self._frame_taken.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and not self._released.wait(RELEASE_SECONDS):
            # Do not reuse a delayed surface, even if Qt reuses the same id.
            with self._wake:
                self._closing = True
                self._wake.notify()
            self._defer_release(thread)
            return
        self._drop_target()

    def _drop_target(self):
        target, self._target = self._target, None
        if target is not None:
            target.hide()
            target.deleteLater()

    def _defer_release(self, thread):
        self._deferred = True
        log.warning('GPU viewport: deferring window destruction after %.2f s', RELEASE_SECONDS)
        target, self._target = self._target, None
        if target is not None:
            target.hide()
            target.setParent(None)
        probe, self._probe_window = self._probe_window, None
        _RetiringWindows(thread, tuple(w for w in (target, probe) if w is not None))

    def _stop_worker(self) -> None:
        with self._wake:
            if self._closing:
                return
            self._closing = True
            self._window = 0
            self._wake.notify()
        self._frame_taken.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(RELEASE_SECONDS)
            if thread.is_alive():
                self._defer_release(thread)
                return
        self._drop_target()
        self._drop_probe_window()

    def _drop_probe_window(self) -> None:
        window, self._probe_window = self._probe_window, None
        if window is not None:
            window.deleteLater()

    def _apply_mode(self, mode: str) -> None:
        if self._closing or self._failed:
            return
        self._mode = mode
        self._drop_probe_window()
        surface = mode == 'surface'
        if not surface:
            self._drop_target()
            self._redraw()
        elif self._target is not None:
            self._target.show()
        self.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen, surface)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, surface)
        self.update()

    def _take_frame(self, pixels, report: dict) -> None:
        if self._closing or not self._window:
            self._frame_taken.set()
            return
        width, height = report['width'], report['height']
        self._image_bytes = pixels
        self._image = QImage(pixels, width, height, width * 4, QImage.Format.Format_ARGB32_Premultiplied)
        self._frame_taken.set()
        self._frames += 1
        self.frameShown.emit(report)
        self.update()

    def _fail(self, reason: str) -> None:
        if not self._failed:
            self._failed = reason
            self.unavailable.emit(reason)

    def _show_notice(self, reason: str) -> None:
        if self._closing and not self._deferred:
            return
        self._failed = reason
        if self._target is not None:
            self._target.hide()
        self._drop_probe_window()
        # The notice is an ordinary child widget; it needs Qt to paint this window.
        self._mode = 'readback' if self._mode != 'readback' else self._mode
        self.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self._notice.setText(reason)
        self._notice.show()
        self.update()

    # ---- the worker ------------------------------------------------------------------------

    def _run(self) -> None:
        engine = self._engine_override or gpu_engine.shared()
        if engine is None:
            status = gpu_engine.status()
            if status['choice'] == 'off':
                reason = tr('GPU 画面合成已在设置里关闭。')
            else:
                reason = tr('GPU 视图不可用：{reason}').format(reason=status['error'] or status['disabled'] or tr('原因未知'))
            self._released.set()
            self._report(self._fail, reason)
            return
        mode = self._mode_override
        if mode is None:
            mode = 'surface' if gpu_engine.presents_to_windows(_window_kind(), self._probe_handle) else 'readback'
        if not self._report(self._modeDecided.emit, mode):
            self._released.set()
            return
        surface = None
        attached = 0
        configured = (0, 0)
        try:
            while True:
                with self._wake:
                    while not (self._closing or self._letting_go or self._window != attached or self._scene is not None
                               or (attached and self._last_scene is not None and (self._dirty or self._size != configured))):
                        self._wake.wait()
                    closing, window, size = self._closing, self._window, self._size
                    self._letting_go = False
                    scene, self._scene = self._scene, None
                    dirty, self._dirty = self._dirty, False
                if scene is not None:
                    self._last_scene = scene
                if window != attached or closing:
                    if surface is not None:
                        # Release only once, including if the driver reports a
                        # failure after the handle has already been removed.
                        orphan, surface = surface, None
                        engine.destroy_surface(orphan)
                    attached = 0
                    if closing:
                        return
                    if window:
                        if mode == 'surface':
                            surface = engine.create_surface(_window_kind(), window, size[0], size[1])
                        attached, configured = window, size
                        dirty = True
                if not attached:
                    # Nothing of the window is held now. If the Qt thread asked for it again in
                    # the meantime it cleared the flag after this and the next round attaches.
                    with self._wake:
                        if self._window == 0:
                            self._released.set()
                if self._closing or self._letting_go or not attached or self._last_scene is None:
                    continue
                resized = size != configured
                if resized and surface is not None:
                    engine.resize_surface(surface, size[0], size[1])
                configured = size
                if scene is None and not dirty and not resized:
                    continue
                text, width, height, scale = self._last_scene
                if mode == 'surface':
                    report = engine.render_to_surface(surface, text, scale=scale)
                    if not self._closing and self._window == attached and report.get('shown'):
                        self._frames += 1
                        if not self._report(self.frameShown.emit, dict(report)):
                            return
                else:
                    # No more pixels than the view can show, and no faster than Qt takes them.
                    fitted = min(1.0, size[0] / max(1, width), size[1] / max(1, height))
                    report, pixels = engine.render_bytes(text, scale=max(1 / 64, min(scale, fitted)))
                    self._frame_taken.clear()
                    if self._closing or not self._window:
                        continue
                    if not self._report(self._frameReady.emit, pixels, dict(report)):
                        return
                    self._frame_taken.wait(FRAME_TAKEN_SECONDS)
                if self._engine_override is None:
                    gpu_engine.report_success()
        except Exception as error:                  # engine errors, a lost device, a window that vanished
            log.warning('GPU viewport stopped: %s', error)
            if self._engine_override is None:
                gpu_engine.report_failure(error)
            if not self._closing:
                reason = str(error).splitlines() or [type(error).__name__]
                self._report(self._fail, tr('GPU 视图不可用：{reason}').format(reason=reason[0]))
        finally:
            if surface is not None:
                try:
                    engine.destroy_surface(surface)
                except Exception:                   # already failing; the engine drops it with the device
                    pass
            self._released.set()

    def _report(self, call, *arguments) -> bool:
        """Emits a signal from the worker; False when the widget was deleted in the meantime."""
        try:
            with self._wake:
                if self._closing:
                    return False
                call(*arguments)
                return True
        except RuntimeError:
            return False
