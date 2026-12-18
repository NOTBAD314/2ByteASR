"""Keep the native picture at video aspect while Qt owns the letterbox bars.

Windows can scale the last GPU buffer before mpv presents its next frame.
A picture-shaped child keeps that intermediate frame in proportion too.
"""
import math
import sys

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QWidget


class _GdiFill:
    """GetDCEx/FillRect with 64-bit handle types; children and siblings stay clipped out."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self._ctypes, self._w = ctypes, wintypes
        user, gdi = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
        user.GetDCEx.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.DWORD]
        user.GetDCEx.restype = wintypes.HDC
        user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
        gdi.CreateSolidBrush.argtypes = [wintypes.COLORREF]
        gdi.CreateSolidBrush.restype = wintypes.HBRUSH
        gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self.user, self.gdi = user, gdi

    def fill(self, hwnd: int, rgb: tuple[int, int, int]) -> bool:
        box = self._w.RECT()
        if not self.user.GetClientRect(hwnd, self._ctypes.byref(box)) or box.right <= 0 or box.bottom <= 0:
            return False
        dc = self.user.GetDCEx(hwnd, None, 0x0002 | 0x0008 | 0x0010)  # DCX_CACHE | CLIPCHILDREN | CLIPSIBLINGS
        if not dc:
            return False
        brush = self.gdi.CreateSolidBrush(rgb[0] | (rgb[1] << 8) | (rgb[2] << 16))
        try:
            return bool(brush) and bool(self.user.FillRect(dc, self._ctypes.byref(box), brush))
        finally:
            if brush:
                self.gdi.DeleteObject(brush)
            self.user.ReleaseDC(hwnd, dc)


_GDI_FILL = None


def paint_native_background_now(widget: QWidget, rgb) -> bool:
    """Fill a native surface with its own background at once, child windows excluded (2026-12-08).

    User: dragging a divider showed old pixels in the video area, a block of the export page
    once. A native window that grows shows whatever the window's surface last held there until
    Qt paints it at the end of the layout pass (25-70 ms per divider step measured), and where
    mpv's window sat for a long time that was a page closed long ago. Qt paints the same colour
    moments later; the mpv picture (a child window) is never touched."""
    global _GDI_FILL
    if rgb is None or sys.platform != 'win32':
        return False
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.platformName() != 'windows' or not widget.isVisible():
        return False
    hwnd = int(widget.internalWinId() or 0)
    if not hwnd:
        return False
    if _GDI_FILL is None:
        _GDI_FILL = _GdiFill()
    return _GDI_FILL.fill(hwnd, rgb)


def styled_background_rgb(widget: QWidget):
    """The opaque colour Qt's style (style sheet included) paints behind ``widget``, or None."""
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QStyle, QStyleOption
    widget.ensurePolished()   # an unpolished widget still answers with its previous sheet
    image = QImage(4, 4, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    option = QStyleOption()
    option.initFrom(widget)
    option.rect = QRect(0, 0, 4, 4)
    painter = QPainter(image)
    try:
        widget.style().drawPrimitive(QStyle.PrimitiveElement.PE_Widget, option, painter, widget)
    finally:
        painter.end()
    color = image.pixelColor(2, 2)
    return (color.red(), color.green(), color.blue()) if color.alpha() == 255 else None


def fitted_video_rect(size: QSize, aspect: float) -> QRect:
    width, height = max(1, size.width()), max(1, size.height())
    if not math.isfinite(aspect) or aspect <= 0:
        aspect = 16 / 9
    fitted_width = min(width, max(1, round(height * aspect)))
    fitted_height = min(height, max(1, round(fitted_width / aspect)))
    return QRect((width - fitted_width) // 2, (height - fitted_height) // 2,
                 fitted_width, fitted_height)


MIN_NATIVE_VIDEO_SIDE = 64


def native_video_rect(size: QSize, aspect: float) -> QRect:
    """Where the player window goes: the fitted picture, but never shorter than 64 px (2026-12-08).

    User: dragging the list/video divider while paused left the picture a flat colour or the
    wrong size for the whole drag. mpv draws a paused picture again at every new window size by
    itself (within about 25 ms), but when the column was pushed to nothing its window became 1x1
    and mpv (gpu-next, correct-downscaling) built a 3840-tap downscaling pass for it: the player
    stopped for 0.3-2 s, missed every size the column grew through, and Windows stretched the
    1x1 picture over the window. Below 64 px the window keeps 64 px on its short side, centred;
    the host clips it, so a column narrower than that shows the middle of the picture."""
    fitted = fitted_video_rect(size, aspect)
    if min(fitted.width(), fitted.height()) >= MIN_NATIVE_VIDEO_SIDE:
        return fitted
    if not math.isfinite(aspect) or aspect <= 0:
        aspect = 16 / 9
    if aspect >= 1:
        width, height = round(MIN_NATIVE_VIDEO_SIDE * aspect), MIN_NATIVE_VIDEO_SIDE
    else:
        width, height = MIN_NATIVE_VIDEO_SIDE, round(MIN_NATIVE_VIDEO_SIDE / aspect)
    return QRect(size.width() // 2 - width // 2, size.height() // 2 - height // 2, width, height)


class VideoViewportHost(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("studioVideoOverlayHost")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#studioVideoOverlayHost { background: #000; }")
        if sys.platform == 'win32':
            # One native parent owns the clip at the current container size.
            # The canvas intentionally has DontCreateNativeAncestors, so an
            # alien host left its foreign child clipped only by the main HWND.
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._video_canvas = None
        self._video_aspect = 16 / 9

    def set_canvas(self, canvas: QWidget) -> None:
        self._video_canvas = canvas
        canvas.setParent(self)
        canvas.setMinimumSize(1, 1)
        self._fit_video()
        canvas.show()

    def suspend_canvas(self, canvas: QWidget) -> None:
        # Export borrows the native child until set_canvas restores it.
        if self._video_canvas is canvas:
            self._video_canvas = None

    def set_video_size(self, width: int, height: int) -> None:
        if self._video_canvas is None or self._video_canvas.parentWidget() is not self:
            return
        if width > 0 and height > 0:
            self._video_aspect = width / height
            self._fit_video()

    def _fit_video(self) -> None:
        if self._video_canvas is None or self._video_canvas.parentWidget() is not self:
            return
        target = native_video_rect(self.size(), self._video_aspect)
        if self._video_canvas.geometry() != target:
            self._video_canvas.setGeometry(target)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_video()
        # The letterbox bars at once, not when the whole layout pass has painted (2026-12-08).
        paint_native_background_now(self, (0, 0, 0))

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        # Windows moves a child window by copying its old pixels; on a real desktop that
        # carried stale pieces (old video frames, list rows) along with each divider step.
        paint_native_background_now(self, (0, 0, 0))
