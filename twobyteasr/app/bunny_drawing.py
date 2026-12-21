"""One of 兔白's drawings as an ordinary widget (2026-12-21).

The page itself runs in the hidden browser (``rendering/page_browser``); this widget shows its pictures and hands
it the mouse and the keyboard. It never blocks the window: the browser is started, and pages are opened, off the
GUI thread. Only a few pages are alive at once; the others keep their last picture and wake up when clicked.
"""
from __future__ import annotations

import threading
from collections import deque

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

LIVE_PAGES = 4                       # pages that run at the same time
_live: list = []                     # the drawings whose page runs, oldest first
_CURSORS = {'pointer': Qt.CursorShape.PointingHandCursor, 'text': Qt.CursorShape.IBeamCursor, 'grab': Qt.CursorShape.OpenHandCursor,
            'grabbing': Qt.CursorShape.ClosedHandCursor, 'move': Qt.CursorShape.SizeAllCursor, 'crosshair': Qt.CursorShape.CrossCursor,
            'ew-resize': Qt.CursorShape.SizeHorCursor, 'col-resize': Qt.CursorShape.SizeHorCursor, 'ns-resize': Qt.CursorShape.SizeVerCursor,
            'row-resize': Qt.CursorShape.SizeVerCursor, 'nwse-resize': Qt.CursorShape.SizeFDiagCursor,
            'nesw-resize': Qt.CursorShape.SizeBDiagCursor, 'not-allowed': Qt.CursorShape.ForbiddenCursor}
_KEYS = {Qt.Key.Key_Return: ('Enter', 13, '\r'), Qt.Key.Key_Enter: ('Enter', 13, '\r'), Qt.Key.Key_Backspace: ('Backspace', 8, ''),
         Qt.Key.Key_Delete: ('Delete', 46, ''), Qt.Key.Key_Left: ('ArrowLeft', 37, ''), Qt.Key.Key_Right: ('ArrowRight', 39, ''),
         Qt.Key.Key_Up: ('ArrowUp', 38, ''), Qt.Key.Key_Down: ('ArrowDown', 40, ''), Qt.Key.Key_Home: ('Home', 36, ''),
         Qt.Key.Key_End: ('End', 35, ''), Qt.Key.Key_Space: (' ', 32, ' '), Qt.Key.Key_Tab: ('Tab', 9, '')}
_KEYS = {int(key): value for key, value in _KEYS.items()}


class _Post(QObject):
    """From the browser's thread to the window's, in order."""
    came = Signal()

    def __init__(self, view):
        super().__init__()
        self.waiting: deque = deque()
        self.came.connect(lambda: view._listen(self), Qt.ConnectionType.QueuedConnection)
        self.dead = False

    def __call__(self, kind, value):
        if self.dead:
            return
        if kind == 'picture':
            value = QImage.fromData(value, 'PNG')      # decoding stays off the GUI thread
        try:
            self.waiting.append((kind, value))
            self.came.emit()
        except RuntimeError:                           # the widget went while the picture was on its way
            self.dead = True


class DrawingView(QWidget):
    """``html`` is the finished page (``bunny_draw_data.page``). ``jumped``/``asked`` come from the user's own click."""
    ready = Signal(dict)             # the first picture is up: height, over, cut, seen, errors
    failed = Signal(str)
    jumped = Signal(float)
    asked = Signal(str)
    grew = Signal()

    def __init__(self, html: str, parent=None, *, zoom: float = 1.0, words: str = '', resources=None):
        super().__init__(parent)
        self.setObjectName('bunnyDrawing')
        self.html, self.zoom, self.resources = html, max(0.5, float(zoom)), resources
        self.image, self.page, self.state = QImage(), None, 'new'       # new, opening, live, still, failed
        self.facts: dict = {}
        self._css_height, self._post, self._start_press = 0, None, None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(words or '兔白画的图')
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(60)
        self._settle.timeout.connect(self._resize_page)
        self._look = QTimer(self)                      # scrolled away or hidden: the page rests
        self._look.setInterval(700)
        self._look.timeout.connect(self._watch_visibility)

    # -- the page's life
    def css_width(self) -> int:
        return max(1, round(self.width() / self.zoom))

    def _scale(self) -> float:
        return self.devicePixelRatioF() * self.zoom

    def start(self):
        if self.state not in ('new', 'still', 'failed') or self.width() < 40:
            return
        first = self.state != 'still'
        self.state = 'opening'
        self._first = first
        post = self._post = _Post(self)
        html, width, scale, resources = self.html, self.css_width(), self._scale(), self.resources

        def work():
            from ..rendering import page_browser
            try:
                browser = page_browser.shared(resources() if callable(resources) else resources)
                page = browser.open(html, width, scale, post)
            except (page_browser.BrowserMissing, OSError) as error:
                post('failed', str(error))
                return
            post('page', page)
            if post.dead:
                page.close()
        threading.Thread(target=work, daemon=True, name='bunny-drawing').start()

    def _listen(self, post):
        while post.waiting:
            kind, value = post.waiting.popleft()
            if post is not self._post:
                if kind == 'page':
                    value.close()
                continue
            getattr(self, f'_on_{kind}')(value)

    def _on_page(self, page):
        self.page = page
        if self.state == 'opening' and page.closed:
            return
        _live.append(self)
        while len(_live) > LIVE_PAGES:
            resting = next((view for view in _live if view is not self and not view._seen()), _live[0])
            resting.rest()

    def _on_picture(self, image):
        if image.isNull():
            return
        image.setDevicePixelRatio(1.0)
        first, self.image = self.image.isNull(), image
        self.update()
        if first:
            self.grew.emit()

    def _on_height(self, height):
        height = round(height * self.zoom)
        if height != self.height():
            self._css_height = height
            self.setFixedHeight(height)
            self.grew.emit()

    def _on_ready(self, facts):
        self.state, self.facts = 'live', facts
        self._look.start()
        if self._first:
            self.ready.emit(facts)

    def _on_failed(self, why):
        self._drop()
        if self.state == 'live' or not self._first:
            self.state = 'still'                       # the last picture stays; a click tries again
            return
        self.state = 'failed'
        self.failed.emit(why)

    def _on_jump(self, seconds):
        self.jumped.emit(seconds)

    def _on_ask(self, words):
        self.asked.emit(words)

    def _on_cursor(self, name):
        shape = _CURSORS.get(name)
        self.setCursor(shape) if shape is not None else self.unsetCursor()

    def _drop(self):
        self._look.stop()
        if self in _live:
            _live.remove(self)
        page, self.page = self.page, None
        if page is not None:
            page.close()

    def rest(self):
        """Keep the picture, let the page go."""
        if self.state == 'live':
            self.state, self._post = 'still', None
            self._drop()
            self.unsetCursor()

    def finish(self):
        """The drawing is taken away."""
        post, self._post = self._post, None
        if post is not None:
            post.dead = True
        self._drop()
        self.state = 'failed'

    def set_page(self, html: str):
        """Another page in the same place (a repaired drawing, new colours)."""
        post, self._post = self._post, None
        if post is not None:
            post.dead = True
        self._drop()
        self.html, self.state = html, 'new'
        self.start()

    def _seen(self) -> bool:
        return self.isVisible() and not self.visibleRegion().isEmpty()

    def _watch_visibility(self):
        if self.page is not None and self.state == 'live':
            self.page.pause(not self._seen())

    def _resize_page(self):
        if self.state == 'new' and self.isVisible():
            self.start()
        elif self.page is not None:
            self.page.resize(self.css_width(), self._scale())

    # -- Qt
    def sizeHint(self):
        return QSize(round(560 * self.zoom), self._css_height or round(120 * self.zoom))

    def event(self, event):
        if event.type() in (QEvent.Type.DevicePixelRatioChange, QEvent.Type.ScreenChangeInternal):
            self._settle.start()
        elif event.type() == QEvent.Type.DeferredDelete:
            self.finish()
        return super().event(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._settle.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.state == 'new':
            QTimer.singleShot(0, self.start)
        self._watch_visibility()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._watch_visibility()

    def paintEvent(self, _event):
        if self.image.isNull():
            return
        painter = QPainter(self)
        ratio = self.devicePixelRatioF()
        size = self.image.size()
        whole = QSize(round(self.width() * ratio), round(self.height() * ratio))
        if abs(size.width() - whole.width()) <= 1:       # exactly its own pixels: nothing to soften
            painter.drawImage(QRectF(0, 0, size.width() / ratio, size.height() / ratio), self.image)
        else:                                            # the page is still catching up with a new width
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(QRectF(0, 0, self.width(), self.width() * size.height() / max(1, size.width())), self.image)

    def _point(self, event) -> QPointF:
        return event.position() / self.zoom

    def mousePressEvent(self, event):
        if self.state == 'still':                        # it slept: this click wakes it
            self.start()
            return
        if self.page is None:
            return super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            at = self._point(event)
            self.page.mouse('press', at.x(), at.y(), 'left', 1)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if self.page is not None and event.button() == Qt.MouseButton.LeftButton:
            at = self._point(event)
            self.page.mouse('press', at.x(), at.y(), 'left', 2)

    def mouseReleaseEvent(self, event):
        if self.page is not None and event.button() == Qt.MouseButton.LeftButton:
            at = self._point(event)
            self.page.mouse('release', at.x(), at.y(), 'left', 1)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.page is not None:
            at = self._point(event)
            self.page.mouse('move', at.x(), at.y(), 'left' if event.buttons() & Qt.MouseButton.LeftButton else 'none')

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.page is not None:
            self.page.mouse('leave', 0, 0)

    def wheelEvent(self, event):
        event.ignore()                                   # the wheel moves the conversation

    def _modifiers(self, event) -> int:
        held = event.modifiers()
        return (bool(held & Qt.KeyboardModifier.AltModifier) | bool(held & Qt.KeyboardModifier.ControlModifier) << 1
                | bool(held & Qt.KeyboardModifier.ShiftModifier) << 3)

    def _key(self, event, down):
        if self.page is None or event.key() == Qt.Key.Key_Escape:
            event.ignore()
            return
        known = _KEYS.get(event.key())
        if known:
            self.page.key(down, known[0], known[1], known[2], self._modifiers(event))
        elif event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            event.ignore()                               # the program's own shortcuts
        elif event.text() and event.text().isprintable():
            if down and ord(event.text()[0]) > 0x7f:
                self.page.text(event.text())
            else:
                self.page.key(down, event.text(), ord(event.text()[0].upper()), event.text(), self._modifiers(event))
        else:
            event.ignore()

    def keyPressEvent(self, event):
        self._key(event, True)

    def keyReleaseEvent(self, event):
        self._key(event, False)

    def focusNextPrevChild(self, _next):
        return False

    def inputMethodEvent(self, event):
        if self.page is not None and event.commitString():
            self.page.text(event.commitString())
        event.accept()

    def picture(self) -> QImage:
        return self.image


def close_drawings():
    """The program closes: no page and no browser stay behind."""
    for view in list(_live):
        view.finish()
    from ..rendering import page_browser
    page_browser.close_shared()


__all__ = ['DrawingView', 'close_drawings']
