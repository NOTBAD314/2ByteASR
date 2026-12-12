"""Parts shared by the 调色 page and the Looks studio: the grid of looks, its thumbnails, the large picture.

Pictures are drawn on worker threads by ``looks_engine``; the window only paints finished ones.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

import numpy as np
from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QWidget

from ..i18n import tr
from ..playback import color_grading_engine as color
from ..playback import looks_engine as looks

ORIGINAL = 'none'           # the cell that takes the look away
NAME_HEIGHT = 22
GAP = 6


class LookPicture(NamedTuple):
    """What a look is laid over: the layer's graded picture, and where in time it is."""
    pixels: np.ndarray      # RGBA, straight alpha
    local_ms: float = 0.
    masks: object = None
    source_ms: float = 0.

    def scaled(self, width, height=0):
        """At most ``width`` wide (and ``height`` high), never enlarged."""
        have_h, have_w = self.pixels.shape[:2]
        ratio = min(1., width/have_w, *([height/have_h] if height else ()))
        if ratio == 1:
            return self
        image = color.rgba_image(self.pixels).scaled(max(1, round(have_w*ratio)), max(1, round(have_h*ratio)),
                                                     Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return self._replace(pixels=color.rgba_array(image))

    def with_look(self, spec):
        if not spec:
            return color.rgba_image(self.pixels)
        return color.rgba_image(looks.render(self.pixels, spec, self.local_ms, masks=self.masks, source_ms=self.source_ms))


def look_title(spec, library):
    """「荒漠公路」, 「荒漠公路（已改）」 or 「自定义外观」; '' without a look."""
    if not spec:
        return ''
    known = library.get(spec.get('preset', ''))
    if known is None:
        return tr('自定义外观')
    try:
        same = looks.look_spec(spec)['tools'] == library.spec_of(known.id)['tools']
    except (ValueError, TypeError):
        same = False
    return tr(known.name) if same else tr('{name}（已改）', name=tr(known.name))


# ---- worker threads

class LookThumbnails(QObject):
    """Draws one small picture per look, newest request only."""
    drawn = Signal(str, QImage)
    _done = Signal(int, str, QImage)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._round, self._closed = 0, False
        self._pool = pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='look-thumbnails')
        self._done.connect(self._arrived)
        self.destroyed.connect(lambda *_: pool.shutdown(wait=False, cancel_futures=True))

    def start(self, picture, specs, width=160):
        """``specs``: {look id: look}, drawn in this order after the picture without a look."""
        if self._closed:
            return                          # a picture that arrives after the window closed
        self._round += 1
        self._pool.submit(self._draw, self._round, picture, dict(specs), width)

    def _draw(self, number, picture, specs, width):
        if number != self._round:
            return
        small = picture.scaled(width)
        for look_id, spec in ((ORIGINAL, None), *specs.items()):
            if number != self._round:
                return
            try:
                image = small.with_look(spec)
            except (ValueError, OSError, RuntimeError, KeyError, TypeError):
                image = QImage()            # a missing .cube file: the cell stays without a picture
            try:
                self._done.emit(number, look_id, image)
            except RuntimeError:            # the window was closed meanwhile
                return

    def _arrived(self, number, look_id, image):
        if number == self._round:
            self.drawn.emit(look_id, image)

    def close(self):
        self._round += 1
        self._closed = True
        self._pool.shutdown(wait=False, cancel_futures=True)


class LookRenderer(QObject):
    """Draws the large picture; while one is being drawn, only the newest settings wait."""
    rendered = Signal(QImage, object)
    failed = Signal(str)
    _done = Signal(QImage, object)
    _error = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock, self._wanted, self._running, self._closed = threading.Lock(), None, False, False
        self._pool = pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='look-preview')
        self._done.connect(self.rendered)
        self._error.connect(self.failed)
        self.destroyed.connect(lambda *_: pool.shutdown(wait=False, cancel_futures=True))

    def request(self, picture, spec):
        with self._lock:
            if self._closed:
                return
            self._wanted = picture, spec
            if self._running:
                return
            self._running = True
        self._pool.submit(self._work)

    def _work(self):
        while True:
            with self._lock:
                if self._wanted is None or self._closed:
                    self._running = False
                    return
                (picture, spec), self._wanted = self._wanted, None
            try:
                try:
                    image = picture.with_look(spec)
                except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
                    self._error.emit(str(exc))
                else:
                    self._done.emit(image, spec)
            except RuntimeError:            # the window was closed meanwhile
                with self._lock:
                    self._running = False
                return

    def close(self):
        with self._lock:
            self._closed, self._wanted = True, None
        self._pool.shutdown(wait=False, cancel_futures=True)


# ---- the grid

class _Model(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.looks = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.looks)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        look_id, name, hint = self.looks[index.row()]
        return {Qt.DisplayRole: name, Qt.AccessibleTextRole: name, Qt.ToolTipRole: hint, Qt.UserRole: look_id}.get(role)

    def replace(self, rows):
        self.beginResetModel()
        self.looks = rows
        self.endResetModel()


class _Cell(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().cell

    def paint(self, painter, option, index):
        grid = self.parent()
        look_id = index.data(Qt.UserRole)
        hover, current = bool(option.state & QStyle.State_MouseOver), look_id == grid.current
        box = grid.picture_rect(option.rect)
        painter.save()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(box, 7, 7)
        painter.fillPath(shape, grid.colours['media'])
        if (pixmap := grid.thumbs.get(look_id)) is not None:
            painter.setClipPath(shape)
            scale = max(box.width()/pixmap.width(), box.height()/pixmap.height())
            size = pixmap.width()*scale, pixmap.height()*scale
            painter.drawPixmap(QRectF(box.center().x()-size[0]/2, box.center().y()-size[1]/2, *size), pixmap,
                               QRectF(pixmap.rect()))
            painter.setClipping(False)
        focused = index == grid.currentIndex() and grid.hasFocus()
        if current or hover or focused:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(grid.colours['accent' if current or focused else 'border'], 2))
            painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 6, 6)
        star = grid.star_rect(index)
        if not star.isEmpty() and (look_id in grid.favourites or hover or focused):
            marked = look_id in grid.favourites
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 120))
            painter.drawEllipse(star)
            painter.setBrush(QColor('#ffc83d') if marked else Qt.NoBrush)
            painter.setPen(QPen(QColor('#ffc83d') if marked else QColor(255, 255, 255, 220), 1.3))
            painter.drawPath(_star(star.center(), star.width()*.30))
        font = option.font
        font.setPixelSize(12)
        font.setBold(current)
        painter.setFont(font)
        painter.setPen(grid.colours['text' if current or hover else 'secondary'])
        name = QRectF(box.left(), box.bottom()+2, box.width(), NAME_HEIGHT-2)
        painter.drawText(name, Qt.AlignCenter, painter.fontMetrics().elidedText(index.data(), Qt.ElideRight, int(name.width())))
        painter.restore()


def _star(centre, radius):
    path = QPainterPath()
    for step in range(10):
        reach, angle = radius*(1 if step % 2 == 0 else .46), np.pi*(step/5-.5)
        point = QPointF(centre.x()+reach*np.cos(angle), centre.y()+reach*np.sin(angle))
        path.lineTo(point) if step else path.moveTo(point)
    path.closeSubpath()
    return path


class LookGrid(QListView):
    """Cells with a picture, the name below and a star; ``chosen`` applies a look, ``starred`` marks it.

    ``strip``: one row of cells ``cell_width`` wide that scrolls sideways (the studio's film strip); ``hovered``
    names the look under the mouse ('' when it leaves) so the large picture can show it before a click."""
    chosen = Signal(str)
    starred = Signal(str)
    menu_wanted = Signal(str, object)
    hovered = Signal(str)

    def __init__(self, parent=None, *, columns=0, cell_width=132, strip=False):
        super().__init__(parent)
        self.columns, self.cell_width, self.strip = columns, cell_width, strip
        self.cell = QSize(cell_width, cell_width*9//16+NAME_HEIGHT)
        self.thumbs, self.favourites, self.current, self.under = {}, set(), '', ''
        self.colours = {}
        self.setObjectName('looksGrid')
        self.setModel(_Model(self))
        self.setItemDelegate(_Cell(self))
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setFrameShape(QListView.NoFrame)
        if strip:
            self.setFlow(QListView.LeftToRight)
            self.setWrapping(False)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.setHorizontalScrollMode(QListView.ScrollPerPixel)
            self.horizontalScrollBar().setSingleStep(24)
            self._fit()
        else:
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setAccessibleName(tr('外观列表'))
        self.apply_theme()

    def apply_theme(self, theme=None):
        if theme is None:
            from ..design.theme_manager import theme_key
            from ..design.ui_theme import theme_definition
            theme = theme_definition(theme_key())
        self.colours = {name: QColor(value) for name, value in dict(
            media=theme.media, accent=theme.accent, border=theme.border_strong, text=theme.text, secondary=theme.text_secondary).items()}
        self.setStyleSheet('QListView#looksGrid{background:transparent;border:none;outline:0}')
        self.viewport().update()

    # -- content
    def set_looks(self, found, *, favourites=(), original=False):
        rows = [(ORIGINAL, tr('原片'), tr('不套用外观'))] if original else []
        for look in found:
            name = tr(look.name) if look.category != 'custom' else look.name
            rows.append((look.id, name, name if not look.english or look.english == name else f'{name} · {look.english}'))
        self.favourites = set(favourites)
        if rows != self.model().looks:
            self.model().replace(rows)
        self.viewport().update()

    def ids(self):
        return [row[0] for row in self.model().looks]

    def index_of(self, look_id):
        ids = self.ids()
        return self.model().index(ids.index(look_id), 0) if look_id in ids else QModelIndex()

    def set_current(self, look_id, *, reveal=False):
        self.current = look_id
        index = self.index_of(look_id)
        if index.isValid():
            self.setCurrentIndex(index)
            if reveal:
                self.scrollTo(index)
        self.viewport().update()

    def set_thumbnail(self, look_id, image):
        if image.isNull():
            self.thumbs.pop(look_id, None)
        else:
            self.thumbs[look_id] = QPixmap.fromImage(image)
        index = self.index_of(look_id)
        if index.isValid():
            self.viewport().update(self.visualRect(index))

    # -- geometry
    def _fit(self):
        if self.strip:
            cell = QSize(self.cell_width, round((self.cell_width-GAP)*9/16)+NAME_HEIGHT+4)
            if cell != self.cell or self.gridSize() != cell:
                self.cell = cell
                self.setGridSize(cell)
            bar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, self.horizontalScrollBar())
            self.setFixedHeight(cell.height()+bar+4)
            return
        # Qt lays the cells out in the width that is left beside a scroll bar, shown or not.
        width = self.maximumViewportSize().width()-2-self.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, self.verticalScrollBar())
        columns = self.columns or max(1, width//self.cell_width)
        wide = max(48, width//columns)
        cell = QSize(wide, round((wide-GAP)*9/16)+NAME_HEIGHT+4)
        if cell != self.cell or self.gridSize() != cell:
            self.cell = cell
            self.setGridSize(cell)

    def resizeEvent(self, event):
        self._fit()
        super().resizeEvent(event)

    def picture_rect(self, cell):
        return QRectF(cell.left()+GAP/2, cell.top()+2, cell.width()-GAP, cell.height()-NAME_HEIGHT-4)

    def star_rect(self, index):
        if not index.isValid() or index.data(Qt.UserRole) == ORIGINAL:
            return QRectF()
        box = self.picture_rect(QRect(self.visualRect(index)))
        return QRectF(box.right()-25, box.top()+5, 20, 20)

    # -- input
    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and index.isValid():
            look_id = index.data(Qt.UserRole)
            if self.star_rect(index).adjusted(-3, -3, 3, 3).contains(event.position()):
                self.starred.emit(look_id)
            else:
                self.setCurrentIndex(index)
                self.chosen.emit(look_id)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        self._hover(index.data(Qt.UserRole) if index.isValid() else '')
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover('')
        super().leaveEvent(event)

    def _hover(self, look_id):
        if look_id != self.under:
            self.under = look_id
            self.hovered.emit(look_id)

    def wheelEvent(self, event):
        if self.strip and not event.angleDelta().x():
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value()-event.angleDelta().y())
            event.accept()
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and index.isValid():
            self.chosen.emit(index.data(Qt.UserRole))
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        index = self.indexAt(event.pos())
        if index.isValid() and index.data(Qt.UserRole) != ORIGINAL:
            self.menu_wanted.emit(index.data(Qt.UserRole), event.globalPos())
            event.accept()


# ---- the large picture

class LookCanvas(QWidget):
    """The picture with the look; compared, the original is left of a line that can be dragged."""
    centre_moved = Signal(float, float)
    centre_released = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.before = self.after = None
        self.compare, self.divider = False, .5
        self.ring = None            # (x, y, radius, stretch, feather) of the radial matte being edited
        self.message = ''
        self.tag = ''               # 「预览：…」 while a look or a tool is shown before it is chosen
        self.names = (tr('原片'), tr('外观'))
        self.original = False       # the eye of the strength pill is held down
        self._drag = ''
        self.background, self.accent = QColor('#101013'), QColor('#f06597')
        self.setMinimumSize(320, 200)
        self.setMouseTracking(True)
        self.setAccessibleName(tr('外观预览'))

    def set_colours(self, background, accent):
        self.background, self.accent = QColor(background), QColor(accent)
        self.update()

    def set_pictures(self, before, after):
        self.before, self.after = before, after
        self.update()

    def set_compare(self, on):
        self.compare = bool(on)
        self.update()

    def set_ring(self, ring):
        self.ring = ring
        self.update()

    def set_message(self, text):
        self.message = text
        self.update()

    def set_tag(self, text):
        self.tag = text
        self.update()

    def set_names(self, before, after):
        self.names = (before, after)
        self.update()

    def set_original(self, on):
        self.original = bool(on)
        self.update()

    def picture_rect(self):
        image = self.after or self.before
        if image is None or image.isNull():
            return QRectF(self.rect())
        scale = min(self.width()/image.width(), self.height()/image.height())
        width, height = image.width()*scale, image.height()*scale
        return QRectF((self.width()-width)/2, (self.height()-height)/2, width, height)

    def _centre(self, box):
        return QPointF(box.left()+self.ring[0]*box.width(), box.top()+self.ring[1]*box.height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.fillRect(self.rect(), self.background)
        box = self.picture_rect()
        after = self.after if self.after is not None and not self.original else self.before
        if after is not None and not after.isNull():
            painter.drawImage(box, after)
            if self.original:
                self._tag(painter, box.left()+10, box.top()+10, self.names[0])
            elif self.compare and self.before is not None:
                line = box.left()+self.divider*box.width()
                painter.save()
                painter.setClipRect(QRectF(box.left(), box.top(), line-box.left(), box.height()))
                painter.drawImage(box, self.before)
                painter.restore()
                painter.setPen(QPen(QColor(255, 255, 255, 230), 2))
                painter.drawLine(QPointF(line, box.top()), QPointF(line, box.bottom()))
                painter.setBrush(QColor(255, 255, 255, 240))
                painter.drawEllipse(QPointF(line, box.center().y()), 7, 7)
                self._tag(painter, box.left()+10, box.top()+10, self.names[0])
                self._tag(painter, box.right()-10, box.top()+10, self.names[1], right=True)
            if self.tag and not self.original:
                self._tag(painter, box.center().x(), box.top()+10, self.tag, centre=True, accent=True)
        if self.ring is not None:
            centre, (outer, inner) = self._centre(box), self.ring_radii(box)
            painter.save()
            painter.setClipRect(box)
            painter.setBrush(Qt.NoBrush)
            for pen in (QPen(QColor(0, 0, 0, 150), 3.5), QPen(self.accent, 1.6)):
                painter.setPen(pen)
                painter.drawEllipse(centre, *outer)
                painter.drawEllipse(centre, 6, 6)
            painter.setPen(QPen(self.accent, 1.2, Qt.DashLine))
            painter.drawEllipse(centre, *inner)
            painter.restore()
        if self.message:
            painter.setPen(QColor(255, 255, 255, 210))
            painter.drawText(QRectF(self.rect()).adjusted(24, 0, -24, 0), Qt.AlignCenter | Qt.TextWordWrap, self.message)
        painter.end()

    def _tag(self, painter, x, y, text, *, right=False, centre=False, accent=False):
        width = painter.fontMetrics().horizontalAdvance(text)+20
        box = QRectF(x-width if right else x-width/2 if centre else x, y, width, 24)
        painter.setPen(Qt.NoPen)
        fill = QColor(self.accent) if accent else QColor(0, 0, 0)
        fill.setAlpha(225 if accent else 140)
        painter.setBrush(fill)
        painter.drawRoundedRect(box, 12, 12)
        painter.setPen(Qt.white)
        painter.drawText(box, Qt.AlignCenter, text)

    def ring_radii(self, box):
        """Where the matte ends, and where it is still whole, as ``looks_engine`` measures them."""
        _x, _y, radius, stretch, feather = self.ring
        return [(radius*stretch*box.height()*part, radius*box.height()*part) for part in (1., 1-feather)]

    # -- dragging
    def _hit(self, point):
        box = self.picture_rect()
        if self.ring is not None and (self._centre(box)-point).manhattanLength() < 18:
            return 'ring'
        return 'divider' if self.compare and abs(box.left()+self.divider*box.width()-point.x()) < 10 else ''

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = self._hit(event.position())

    def mouseMoveEvent(self, event):
        box = self.picture_rect()
        x, y = (event.position().x()-box.left())/max(1, box.width()), (event.position().y()-box.top())/max(1, box.height())
        x, y = min(1., max(0., x)), min(1., max(0., y))
        if self._drag == 'divider':
            self.divider = x
            self.update()
        elif self._drag == 'ring':
            self.centre_moved.emit(x, y)
        kind = self._drag or self._hit(event.position())
        self.setCursor({'divider': Qt.SplitHCursor, 'ring': Qt.SizeAllCursor}.get(kind, Qt.ArrowCursor))

    def mouseReleaseEvent(self, event):
        if self._drag == 'ring':
            self.centre_released.emit()
        self._drag = ''
