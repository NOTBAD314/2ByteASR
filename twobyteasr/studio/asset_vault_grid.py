"""本机素材库 as a picture grid (2026-12-10).

User: the local library is to be seen, not read as a dry list — big pictures about three a row, the
preview in the source monitor on the left instead of under the list. One model over the index (a
page of rows at a time, so a library of thousands scrolls without making a widget per file), one
delegate that paints only the visible cards, and a picture worker that makes a card's picture once
(a frame of a video, the picture itself, a waveform for sound) and keeps it in the index.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QBuffer, QByteArray, QEvent, QIODevice, QModelIndex, QObject, QPoint,
                            QPersistentModelIndex, QPointF, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from ..design.theme_manager import theme_key
from ..design.tray_colours import tray_colours
from ..design.ui_theme import theme_definition
from ..i18n import tr
from .asset_card_look import (detail_font, kind_tints, name_font, paint_card, picture_clip, plate_colour, plate_ink,
                              tray_sheet)
from .media_pool_view import (CARD_IDEAL, card_columns, card_frame, card_height, duration_text, grid_row_width,
                              paint_chip, paint_plus, plus_rect_in)

ROLE = Qt.ItemDataRole.UserRole
BADGES = {'sfx': '音效', 'bgm': '配乐', 'sticker': '贴纸', 'green': '绿幕', 'video': '视频', 'image': '图片'}
GLYPHS = {'sfx': 'fa5s.volume-up', 'bgm': 'fa5s.music', 'sticker': 'fa5s.smile', 'green': 'fa5s.film',
          'video': 'fa5s.film', 'image': 'fa5s.image'}
SOUND, MOVING, STILL = ('sfx', 'bgm'), ('video', 'green'), ('image', 'sticker')
PICTURE_TAG = 'twobyteasr-vault-picture'      # PNG text key: 'frame', 'image' or 'wave'
POSTER = QSize(384, 216)
PAGE = 120
STAR = '#f2c14e'


def sample_seconds(duration_ms):
    """Where a video's card picture is taken: a fifth in, at most 10 s, never the very end."""
    duration = max(0, int(duration_ms or 0))
    return max(0, min(max(0, duration - 100), round(duration * .2), 10_000)) / 1000


def wave_picture(levels, size=QSize(384, 120)):
    """A white waveform on transparent ground; the card tints it with the theme's accent."""
    image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    if not len(levels):
        return image
    top = max(max(levels), 1e-4)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('#ffffff'), 2))
    middle, reach = size.height() / 2, size.height() * .46
    columns = size.width() // 3
    for column in range(columns):
        start = column * len(levels) // columns
        end = max(start + 1, (column + 1) * len(levels) // columns)
        value = max(levels[start:end]) / top
        half = max(1., value * reach)
        x = column * 3 + 1.5
        painter.drawLine(QPointF(x, middle - half), QPointF(x, middle + half))
    painter.end()
    return image


def png_bytes(image):
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(data)


class VaultPictures(QObject):
    """Card pictures: read from the index, else made off the GUI thread and written back to it.

    Only what the grid shows is asked for; a newer ask replaces the older one. Two workers at below
    normal priority, each FFmpeg call with a time limit; closing kills what still runs."""
    updated = Signal(int)
    _made = Signal(object)          # (asset id, modified ns, QImage, duration ms): ns overflow a Qt int

    def __init__(self, vault, parent=None, workers=2):
        super().__init__(parent)
        self.vault = vault
        self.memory = OrderedDict()                 # id -> (modified, QPixmap, kind of picture)
        self.durations = {}
        self.failed = {}
        self.condition = threading.Condition()
        self.wanted = OrderedDict()
        self.active = set()
        self.processes = set()
        self.closed = False
        self._made.connect(self._made_ready)          # a bound method: Qt queues it onto the GUI thread
        self.threads = [threading.Thread(target=self._work, name=f'vault-picture-{index}', daemon=True)
                        for index in range(workers)]
        for thread in self.threads:
            thread.start()

    def get(self, row):
        entry = self.memory.get(row['id'])
        if entry is not None and entry[0] == row['modified']:
            self.memory.move_to_end(row['id'])
            return entry[1], entry[2]
        return None, ''

    def duration(self, row):
        return int(row.get('duration_ms') or self.durations.get(row['id']) or 0)

    def want(self, rows):
        with self.condition:
            self.wanted = OrderedDict((row['id'], dict(row)) for row in rows if self.get(row)[0] is None
                                      and self.failed.get(row['id']) != row['modified'])
            self.condition.notify_all()

    def close(self):
        with self.condition:
            self.closed = True
            self.wanted.clear()
            self.condition.notify_all()
            for process in tuple(self.processes):
                try:
                    process.kill()
                except OSError:
                    pass

    def _made_ready(self, made):
        self._accept(*made)

    def _accept(self, asset_id, modified, image, duration):
        if duration:
            self.durations[asset_id] = duration
        if image is None or image.isNull():
            self.failed[asset_id] = modified
        else:
            self.memory[asset_id] = (modified, QPixmap.fromImage(image), image.text(PICTURE_TAG))
            while len(self.memory) > 600:
                self.memory.popitem(last=False)
        self.updated.emit(asset_id)

    def _work(self):
        if sys.platform == 'win32':
            kernel = ctypes.WinDLL('kernel32')
            kernel.GetCurrentThread.restype = ctypes.c_void_p
            kernel.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
            kernel.SetThreadPriority(kernel.GetCurrentThread(), -1)
        while True:
            with self.condition:
                while not self.closed and all(key in self.active for key in self.wanted):
                    self.condition.wait()
                if self.closed:
                    return
                asset_id = next(key for key in self.wanted if key not in self.active)
                row = self.wanted.pop(asset_id)
                self.active.add(asset_id)
            try:
                image, duration = self._picture(row)
            except Exception:  # noqa: BLE001 - a damaged file must not stop the other cards' pictures
                image, duration = QImage(), 0           # an empty picture: the card is marked failed
            finally:
                with self.condition:
                    self.active.discard(asset_id)
                    self.wanted.pop(asset_id, None)     # asked again while it was being made
            if self.closed:
                return
            try:
                self._made.emit((asset_id, row['modified'], image, int(duration or 0)))
            except RuntimeError:
                return

    # ---- making one picture (worker thread)
    def _picture(self, row):
        cached = self.vault.thumbnail(row['id'])
        if cached:
            image = QImage.fromData(cached)
            if not image.isNull() and image.text(PICTURE_TAG):
                return image, int(row.get('duration_ms') or 0)
        path, kind, duration = row['path'], row['kind'], 0
        if kind in STILL:
            image, tag = self._still(path), 'image'
            if image.isNull():
                image = self._frame(path, 0)
        elif kind in MOVING:
            duration = self._duration(path)
            image, tag = self._frame(path, sample_seconds(duration)), 'frame'
        else:
            levels, duration = self._levels(path)
            image, tag = (wave_picture(levels) if levels else QImage()), 'wave'
        if image.isNull():
            raise ValueError('no picture')
        image.setText(PICTURE_TAG, tag)
        self.vault.cache(row['id'], row['modified'], duration_ms=duration or None, thumbnail=png_bytes(image))
        return image, duration

    @staticmethod
    def _still(path):
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid() and (size.width() > POSTER.width() or size.height() > POSTER.height()):
            reader.setScaledSize(size.scaled(POSTER, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        return image.convertToFormat(QImage.Format.Format_ARGB32) if not image.isNull() else image

    @staticmethod
    def _duration(path):
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        try:
            return int(GLOBAL_MEDIA_SERVICE.metadata(path).duration_ms or 0)
        except (OSError, ValueError, RuntimeError):
            return 0

    def _ffmpeg(self):
        from ..media.media_service import GLOBAL_MEDIA_SERVICE
        return str(GLOBAL_MEDIA_SERVICE.ffmpeg_path)

    def _start(self, command):
        from ..system.processes import popen_hidden_subprocess
        process = popen_hidden_subprocess(command, purpose='vault card picture', stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        with self.condition:
            if self.closed:
                process.kill()
            self.processes.add(process)
        return process

    def _finish(self, process):
        with self.condition:
            self.processes.discard(process)
        if process.poll() is None:
            process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        if process.stdout is not None:
            process.stdout.close()

    def _frame(self, path, seconds):
        for at in dict.fromkeys((seconds, 0.)):
            process = self._start([self._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-nostdin', '-ss', f'{at:.3f}',
                                   '-i', str(path), '-frames:v', '1', '-an', '-sn', '-vf',
                                   f'scale=w={POSTER.width()}:h={POSTER.height()}:force_original_aspect_ratio=decrease',
                                   '-f', 'image2pipe', '-c:v', 'png', '-'])
            try:
                data, _ = process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                data = b''
            finally:
                self._finish(process)
            image = QImage.fromData(data, 'PNG') if data else QImage()
            if not image.isNull():
                return image
        return QImage()

    def _levels(self, path, rate=8000, per_second=50):
        """Peak level per 1/50 s over at most 20 minutes; (levels, duration ms)."""
        import numpy as np
        process = self._start([self._ffmpeg(), '-hide_banner', '-loglevel', 'error', '-nostdin', '-i', str(path),
                               '-t', '1200', '-vn', '-ac', '1', '-ar', str(rate), '-threads', '1', '-f', 'f32le', '-'])
        bucket, levels, carry, count = rate // per_second, [], np.empty(0, dtype=np.float32), 0
        deadline = time.monotonic() + 30
        try:
            while not self.closed and time.monotonic() < deadline:
                data = process.stdout.read(65536 * 4)
                if not data:
                    break
                samples = np.concatenate((carry, np.abs(np.frombuffer(data[:len(data) // 4 * 4], dtype='<f4'))))
                count += len(data) // 4
                whole = len(samples) // bucket
                if whole:
                    levels.extend(samples[:whole * bucket].reshape(whole, bucket).max(axis=1).tolist())
                carry = samples[whole * bucket:].copy()
            if carry.size:
                levels.append(float(carry.max()))
        finally:
            self._finish(process)
        return levels, round(count * 1000 / rate)


class VaultModel(QAbstractListModel):
    """The rows the grid shows: a typed query's best matches, or the whole library a page at a time."""

    def __init__(self, vault, parent=None):
        super().__init__(parent)
        self.vault = vault
        self.rows, self.total = [], 0
        self.query, self.kind, self.favorite = '', None, False

    @property
    def browsing(self):
        return not self.query.strip()

    def load(self, query='', kind=None, favorite=False, keep=0):
        self.beginResetModel()
        self.query, self.kind, self.favorite = str(query or ''), kind or None, bool(favorite)
        if self.browsing:
            self.total = self.vault.count(kind=self.kind, favorite=self.favorite)
            self.rows = self.vault.browse(kind=self.kind, favorite=self.favorite, limit=max(PAGE, int(keep)))
        else:
            self.rows = self.vault.search(self.query, kind=self.kind, favorite=self.favorite, limit=200)
            self.total = len(self.rows)
        self.endResetModel()

    def canFetchMore(self, parent=QModelIndex()):
        return not parent.isValid() and self.browsing and len(self.rows) < self.total

    def fetchMore(self, parent=QModelIndex()):
        if not self.canFetchMore(parent):
            return
        more = self.vault.browse(kind=self.kind, favorite=self.favorite, offset=len(self.rows), limit=PAGE)
        if not more:
            self.total = len(self.rows)
            return
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(more) - 1)
        self.rows.extend(more)
        self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        row = self.rows[index.row()]
        if role == ROLE:
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            return Path(row['path']).name
        if role == Qt.ItemDataRole.ToolTipRole:
            tags = ' · '.join(row['tags'])
            hint = tr('单击在源素材里预览、标入出点 · 双击或点 + 加到播放头 · 拖到时间线任意位置')
            return '\n'.join(part for part in (row['path'], tags, hint) if part)
        return None

    def flags(self, index):
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled

    def row_of(self, asset_id):
        return next((number for number, row in enumerate(self.rows) if row['id'] == asset_id), -1)

    def changed(self, asset_id, **values):
        number = self.row_of(asset_id)
        if number >= 0:
            self.rows[number].update(values)
            index = self.index(number, 0)
            self.dataChanged.emit(index, index)


class VaultCard(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        return QSize(self.view.card_width, card_height(self.view.card_width))

    def paint(self, painter, option, index):
        row = index.data(ROLE)
        if row is None:
            return
        view = self.view
        theme = theme_definition(theme_key())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        colours, tint = tray_colours(theme), kind_tints(theme).get(row['kind'])
        rect, thumb = card_frame(option.rect)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = QPersistentModelIndex(index) == view.hover_index
        # 2026-12-20 (user): a card stands off its tray: lighter than it, a fine edge and a darker
        # lower edge; the chosen one's edge is the accent; a sound's waveform in its kind's colour on
        # a near-black ground.
        paint_card(painter, rect, colours, selected=selected, hovered=hovered)
        painter.save()
        painter.setClipPath(picture_clip(thumb))
        painter.fillRect(thumb, QColor(plate_colour(row['kind'], colours, theme)))
        picture, tag = view.pictures.get(row)
        if picture is not None and tag == 'wave':
            target = QRectF(thumb.left() + 8, thumb.top() + thumb.height() * .2, thumb.width() - 16, thumb.height() * .6)
            tinted = QPixmap(picture.size())
            tinted.fill(Qt.GlobalColor.transparent)
            tinter = QPainter(tinted)
            tinter.drawPixmap(0, 0, picture)
            tinter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            tinter.fillRect(tinted.rect(), QColor(tint.wave if tint else theme.accent))
            tinter.end()
            painter.drawPixmap(target, tinted, QRectF(tinted.rect()))
        elif picture is not None:
            size = picture.size().scaled(thumb.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(thumb.center().x() - size.width() / 2, thumb.center().y() - size.height() / 2,
                            size.width(), size.height())
            painter.drawPixmap(target, picture, QRectF(picture.rect()))
        else:
            from ..design.themed_icons import colored_icon
            glyph = QRectF(thumb.center().x() - 13, thumb.center().y() - 13, 26, 26)
            colored_icon(GLYPHS.get(row['kind'], 'fa5s.file'), plate_ink(row['kind'], colours, theme)).paint(painter, glyph.toRect())
        painter.restore()
        paint_chip(painter, thumb, tr(BADGES.get(row['kind'], '素材')), 'tl', fill=tint.fill if tint else None,
                   color=tint.text if tint else '#ffffff')
        star = view.star_rect(option.rect)
        if row['favorite'] or hovered:
            on_star = hovered and view.hover_part == 'star'
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 175 if on_star else 140))
            painter.drawEllipse(star)
            font = painter.font()
            font.setPixelSize(14)
            painter.setFont(font)
            painter.setPen(QColor(STAR if row['favorite'] else '#ffffff'))
            painter.drawText(star.adjusted(0, -1, 0, 0), Qt.AlignmentFlag.AlignCenter, '★' if row['favorite'] else '☆')
            painter.setFont(option.font)
        plus_shown = hovered or selected
        duration = view.pictures.duration(row)
        if row['kind'] in SOUND + MOVING and duration > 0:
            corner = QRectF(thumb.left(), thumb.top(), thumb.width() - (34 if plus_shown else 0), thumb.height())
            paint_chip(painter, corner, duration_text(duration) if duration >= 1000 else f'{duration / 1000:.1f}s', 'br',
                       mono=True)
        if plus_shown:
            paint_plus(painter, view.plus_rect(option.rect), theme, hovered and view.hover_part == 'plus')
        name_rect = QRectF(rect.left() + 8, thumb.bottom() + 4, rect.width() - 16, 23)
        painter.setFont(name_font(option.font))
        painter.setPen(QColor(colours.ink))
        name = Path(row['path']).name
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, int(name_rect.width())))
        painter.setFont(detail_font(option.font))
        painter.setPen(QColor(colours.ink_mute))
        detail = '  '.join('#' + tag for tag in row['tags']) or Path(row['path']).parent.name
        painter.drawText(name_rect.translated(0, 23), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(detail, Qt.TextElideMode.ElideRight, int(name_rect.width())))
        painter.restore()


class VaultGrid(QListView):
    """Cards about three a row (two to four with the width). Click: preview in the source monitor;
    double click, Enter or "+": add at the playhead; drag: onto the timeline; the star: 收藏."""
    preview_requested = Signal(object)
    insert_requested = Signal(object)
    favorite_requested = Signal(object)
    menu_requested = Signal(object, QPoint)

    def __init__(self, pictures, parent=None):
        super().__init__(parent)
        self.pictures = pictures
        self.card_width = self.ideal_width = CARD_IDEAL
        self.hover_index, self.hover_part = QPersistentModelIndex(), ''
        self._pressed = (QPersistentModelIndex(), '')
        self.empty_text = ''
        self.setObjectName('vaultGrid')
        self.setMouseTracking(True)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setDragEnabled(True)            # after setMovement: Qt turns dragging off for static items
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setItemDelegate(VaultCard(self))
        self.setMinimumHeight(140)
        self.publish = QTimer(self, singleShot=True, interval=60)
        self.publish.timeout.connect(self._publish)
        self.repaint_timer = QTimer(self, singleShot=True, interval=30)
        self.repaint_timer.timeout.connect(self.viewport().update)
        pictures.updated.connect(lambda *_: self.repaint_timer.start())
        self.verticalScrollBar().valueChanged.connect(lambda *_: self.publish.start())
        self.keyboard_preview = QTimer(self, singleShot=True, interval=250)
        self.keyboard_preview.timeout.connect(self._preview_current)
        self.clicked.connect(self._clicked)
        self.doubleClicked.connect(lambda index: self.insert_requested.emit(index.data(ROLE)))
        self._dressed = None
        self._dress()

    def _dress(self):
        """The grid is a tray (2026-12-20, user: the cards were not told apart from the ground): its floor
        one step darker than the page, a fine line round it, the cards painted on it by the delegate."""
        colours = tray_colours()
        if colours != self._dressed:
            self._dressed = colours
            self.setStyleSheet(tray_sheet('QListView#vaultGrid', colours))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and getattr(self, '_dressed', None) is not None:
            self._dress()             # the theme changed while the page is open

    def setModel(self, model):
        super().setModel(model)
        model.modelReset.connect(self.publish.start)
        model.rowsInserted.connect(lambda *_: self.publish.start())
        self._fit()

    # ---- layout
    def _fit(self):
        _columns, width = card_columns(grid_row_width(self), self.ideal_width)
        grid = QSize(width, card_height(width))
        if grid != self.gridSize():
            self.card_width = width
            self.setGridSize(grid)
        self.publish.start()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def showEvent(self, event):
        super().showEvent(event)
        self._dress()
        self._fit()

    def hideEvent(self, event):
        self.pictures.want(())
        super().hideEvent(event)

    def visible_rows(self, extra_screens=1):
        """Rows on screen first, then the next screen's (prefetch)."""
        model = self.model()
        if model is None or not model.rowCount():
            return []
        height = self.viewport().height()
        low, high = 0, model.rowCount() - 1
        while low < high:                            # first card whose bottom is on screen
            middle = (low + high) // 2
            if self.visualRect(model.index(middle, 0)).bottom() < 0:
                low = middle + 1
            else:
                high = middle
        rows, limit = [], height * (1 + extra_screens)
        for number in range(low, model.rowCount()):
            rect = self.visualRect(model.index(number, 0))
            if rect.top() > limit:
                break
            rows.append(model.rows[number])
        return rows

    def _publish(self):
        if not self.isVisible() or self.model() is None:
            self.pictures.want(())
            return
        self.pictures.want(self.visible_rows())

    # ---- hit parts of a card
    def star_rect(self, item_rect):
        _rect, thumb = card_frame(item_rect)
        return QRectF(thumb.right() - 27, thumb.top() + 5, 22, 22)

    def plus_rect(self, item_rect):
        return plus_rect_in(item_rect, True)

    def part_at(self, point):
        index = self.indexAt(point)
        if not index.isValid():
            return index, ''
        rect = self.visualRect(index)
        if self.star_rect(rect).contains(QPointF(point)):
            return index, 'star'
        if self.plus_rect(rect).contains(QPointF(point)):
            return index, 'plus'
        return index, 'card'

    def _hover(self, index, part):
        index = QPersistentModelIndex(index)
        if index != self.hover_index or part != self.hover_part:
            self.hover_index, self.hover_part = index, part
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if part in ('star', 'plus')
                                      else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    # ---- pointer and keys
    def mouseMoveEvent(self, event):
        if self._pressed[0].isValid():
            return                                   # a press on the star or "+" is a click, not a drag
        self._hover(*self.part_at(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover(QModelIndex(), '')
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        index, part = self.part_at(event.position().toPoint())
        if event.button() == Qt.MouseButton.LeftButton and part in ('star', 'plus'):
            self.setCurrentIndex(index)
            self._pressed = (QPersistentModelIndex(index), part)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, part = self._pressed
        if pressed.isValid():
            self._pressed = (QPersistentModelIndex(), '')
            index, now = self.part_at(event.position().toPoint())
            if now == part and QPersistentModelIndex(index) == pressed:
                (self.favorite_requested if part == 'star' else self.insert_requested).emit(index.data(ROLE))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.part_at(event.position().toPoint())[1] in ('star', 'plus'):
            self.mousePressEvent(event)              # a quick second click on the star or "+" is a click again
            return
        super().mouseDoubleClickEvent(event)

    def _clicked(self, index):
        if index.isValid():
            self.preview_requested.emit(index.data(ROLE))

    def _preview_current(self):
        if self.currentIndex().isValid():
            self.preview_requested.emit(self.currentIndex().data(ROLE))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.insert_requested.emit(self.currentIndex().data(ROLE))
            event.accept()
            return
        before = QPersistentModelIndex(self.currentIndex())
        super().keyPressEvent(event)
        if self.currentIndex().isValid() and QPersistentModelIndex(self.currentIndex()) != before:
            self.keyboard_preview.start()

    def contextMenuEvent(self, event):
        index = self.indexAt(event.pos())
        if index.isValid():
            self.setCurrentIndex(index)
        self.menu_requested.emit(index.data(ROLE) if index.isValid() else None, event.globalPos())

    def startDrag(self, actions):
        index = self.currentIndex()
        if not index.isValid():
            return
        from .asset_vault_ui import drag_file
        drag_file(self, index.data(ROLE)['path'], picture=self.viewport().grab(self.visualRect(index)))

    def paintEvent(self, event):
        super().paintEvent(event)
        model = self.model()
        if self.empty_text and (model is None or not model.rowCount()):
            painter = QPainter(self.viewport())
            painter.setPen(QColor(theme_definition(theme_key()).text_muted))
            area = self.viewport().rect().adjusted(16, 16, -16, -16)
            area.setHeight(min(area.height(), 120))
            painter.drawText(area, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                             self.empty_text)
            painter.end()
