"""One virtualized asset model/view for list and thumbnail presentations."""
from __future__ import annotations

from PySide6.QtCore import (QAbstractListModel, QEvent, QModelIndex, QPersistentModelIndex, QPointF, QSize, Qt, QTimer,
                            Signal, QRectF)
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QListView, QStyledItemDelegate, QStyle)

from ..design.theme_manager import theme_key
from ..design.tray_colours import tray_colours
from ..design.ui_theme import theme_definition
from ..i18n import tr
from ..media.animated_gif import is_frame_image, is_still_image
from ..timeline.source_selection import SourceSelection, source_capabilities
from ..timeline.studio_media_pool import media_usage
from .asset_card_look import (detail_font, kind_tints, name_font, paint_card, picture_clip, plate_colour, plate_ink,
                              tray_sheet)
from .studio_source_monitor import source_mime
from .video_filmstrip import FilmstripCache, FilmstripView

CARD_MIN, CARD_IDEAL = 128, 156      # 2026-12-09: cards stretch between these to fill each row
CARD_MOST = 4                         # 2026-12-10 (user): big pictures, about three a row, never more than four


def card_columns(width, ideal=CARD_IDEAL, least=CARD_MIN, most=CARD_MOST):
    """Cards per row and each card's width, so cards ``ideal`` px wide fill a row ``width`` px wide edge to edge.

    A wide panel makes the cards bigger rather than adding a fifth column."""
    ideal = max(least, int(ideal))
    columns = max(1, min(int(most), round(width / ideal)))
    while columns > 1 and width // columns < least:
        columns -= 1
    return columns, max(least, width // columns)


def grid_row_width(view):
    """The width Qt lays a row of cards into. Like Qt it keeps the scroll bar's room whether the bar
    shows or not (so the columns do not jump when it comes), and a card wraps unless it ends 1 px short."""
    style, bar = view.style(), view.verticalScrollBar()
    room = 0
    if (view.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
            and not style.pixelMetric(QStyle.PixelMetric.PM_ScrollView_ScrollBarOverlap, None, bar)):
        room = style.pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, bar)
        if style.styleHint(QStyle.StyleHint.SH_ScrollView_FrameOnlyAroundContents, None, view):
            room += 2 * style.pixelMetric(QStyle.PixelMetric.PM_DefaultFrameWidth, None, view)
    return view.maximumViewportSize().width() - room - 1


def card_frame(item_rect):
    """(card, picture) rectangles of a thumbnail card: the picture fills the card's top less 6 px insets."""
    rect = QRectF(item_rect).adjusted(3, 3, -3, -3)
    return rect, QRectF(rect.left() + 6, rect.top() + 6, rect.width() - 12, max(24, rect.height() - 58))


def paint_chip(painter, area, text, corner, *, fill=None, color='#ffffff', inset=4, mono=False):
    """A small label on a card's picture (2026-12-10): ``corner`` is 'tl', 'tr', 'bl' or 'br'.
    Returns the chip's rectangle so a neighbour can sit beside it. ``mono``: a length, in the
    figures face (2026-12-20, with the kind's own colour passed as ``fill``)."""
    font = painter.font()
    if mono:
        from ..design.typography import MONO_FONT_FAMILIES
        font.setFamilies(list(MONO_FONT_FAMILIES))
    font.setPixelSize(11); font.setBold(not mono)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setFont(font)
    width = painter.fontMetrics().horizontalAdvance(text) + 12
    height = 18
    x = area.left() + inset if corner in ('tl', 'bl') else area.right() - inset - width
    y = area.top() + inset if corner in ('tl', 'tr') else area.bottom() - inset - height
    chip = QRectF(x, y, min(width, max(10., area.width() - 2 * inset)), height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(fill) if fill is not None else QColor(15, 10, 8, 204))
    painter.drawRoundedRect(chip, 5, 5)
    painter.setPen(QColor(color))
    painter.drawText(chip, Qt.AlignmentFlag.AlignCenter,
                     painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(chip.width()) - 6))
    painter.restore()
    return chip


def paint_plus(painter, plus, theme, pressed=False):
    """The round "+" (add at the playhead) of a hovered or chosen card."""
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.accent_hover if pressed else theme.accent))
    painter.drawEllipse(plus)
    painter.setPen(QPen(QColor(theme.surface), 2))
    center, arm = plus.center(), plus.width() * .24
    painter.drawLine(QPointF(center.x() - arm, center.y()), QPointF(center.x() + arm, center.y()))
    painter.drawLine(QPointF(center.x(), center.y() - arm), QPointF(center.x(), center.y() + arm))
    painter.restore()


def plus_rect_in(item_rect, thumbnails=True):
    """The round "+" of a card: bottom right of the thumbnail / right end of a list row."""
    rect = QRectF(item_rect).adjusted(3, 3, -3, -3)
    if thumbnails:
        thumb_bottom = rect.top() + 6 + max(24, rect.height() - 58)
        return QRectF(rect.right() - 36, thumb_bottom - 30, 26, 26)
    return QRectF(rect.right() - 32, rect.center().y() - 12, 24, 24)


def card_height(width):
    """A card ``width`` px wide: a 16:9 picture (the card less its 9 px insets) and two lines under it."""
    return round((width - 18) * 9 / 16) + 64


def duration_text(ms):
    seconds = max(0, int(ms))//1000
    hours, seconds = divmod(seconds, 3600); minutes, seconds = divmod(seconds, 60)
    return f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}'


def asset_kind(asset):
    generator = asset.video_metadata.get('generator', {}).get('kind')
    if generator in ('adjustment', 'matte', 'shape', 'text', 'paint'):
        return generator
    if is_frame_image(asset.canonical_source):
        return 'image'
    return 'video' if source_capabilities(asset)[0] else 'audio'


from PySide6.QtCore import QSortFilterProxyModel


class BinFilter(QSortFilterProxyModel):
    kind = ''
    bin_id = ''
    organization = None

    def filterAcceptsRow(self, row, parent):
        asset = self.sourceModel().index(row, 0, parent).data(Qt.ItemDataRole.UserRole+1)
        return bool(asset and (not self.kind or asset_kind(asset) == self.kind)
                    and (not self.bin_id or (self.organization or {}).get('members', {}).get(asset.asset_id) == self.bin_id)
                    and super().filterAcceptsRow(row, parent))


class MediaPoolModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []; self.usage = {}; self.signature = None

    def refresh(self, project):
        items = list(project.media_pool) if project else []
        usage = media_usage(project) if project else {}
        signature = tuple((a.asset_id, a.display_name, a.canonical_source, a.duration_ms, a.offline,
                           repr(a.video_metadata), repr(a.audio_metadata), usage.get(a.asset_id)) for a in items)
        if signature == self.signature:
            return
        self.beginResetModel()
        self.items, self.usage, self.signature = items, usage, signature
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        asset = self.items[index.row()]
        state = '文件缺失' if asset.offline else '已使用' if self.usage.get(asset.asset_id) else '未使用'
        video, audio = source_capabilities(asset)
        kind = '视频+音频' if video and audio else '视频 · 无音轨' if video else '音频'
        if is_frame_image(asset.canonical_source):
            kind = '图片' if is_still_image(asset.canonical_source) else 'GIF 动图'
        kind = {'adjustment': '调整图层', 'matte': '色块', 'shape': '形状图层', 'text': '文字图层', 'paint': '画笔图层'}.get(asset_kind(asset), kind)
        ref = (asset.video_metadata or {}).get('projectReference')
        if isinstance(ref, dict):
            kind = ('引用序列' if ref.get('kind') == 'sequence' else '引用原片') + ' · ' + kind
        if role == Qt.ItemDataRole.DisplayRole:
            return asset.display_name
        if role == Qt.ItemDataRole.UserRole:
            return asset.asset_id
        if role == Qt.ItemDataRole.UserRole+1:
            return asset
        if role == Qt.ItemDataRole.UserRole+2:
            return f'{kind} · {duration_text(asset.duration_ms)} · {state}'
        if role == Qt.ItemDataRole.ToolTipRole:
            return (f'{asset.display_name}\n{kind} · {duration_text(asset.duration_ms)} · {state}\n{asset.canonical_source}\n'
                    + (f"只读来源：{ref.get('project')} · {ref.get('source_id') or '主序列'}\n" if isinstance(ref, dict) else '')
                    + tr('单击在源素材里预览、标入出点 · 双击或点 + 加到播放头 · 拖到时间线任意位置'))
        if role == Qt.ItemDataRole.UserRole+3:
            return ' '.join((asset.display_name, asset.canonical_source, kind, state))

    def flags(self, index):
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled


class MediaPoolDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view); self.view = view

    def sizeHint(self, option, index):
        width = self.view.card_width
        return QSize(width, card_height(width)) if self.view.thumbnail_mode else QSize(180, 55)

    def paint(self, painter, option, index):
        asset = index.data(Qt.ItemDataRole.UserRole+1)
        if asset is None:
            return
        painter.save(); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = theme_definition(theme_key())
        colours, tints = tray_colours(theme), kind_tints(theme)
        cards = self.view.thumbnail_mode
        rect, thumb = card_frame(option.rect)
        if not cards:
            thumb = QRectF(rect.left()+6, rect.top()+6, 65, rect.height()-12)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = QPersistentModelIndex(index) == self.view.hover_index
        # 2026-12-20 (user): a card stands off its tray: lighter than it, a fine edge and a darker
        # lower edge; the chosen one's edge is the accent. The same painter as 素材库.
        paint_card(painter, rect, colours, selected=selected, hovered=hovered)
        kind = asset_kind(asset)
        plate_kind = kind if kind in ('audio', 'video') else 'still'
        ink = plate_ink(plate_kind, colours, theme)
        painter.save()
        painter.setClipPath(picture_clip(thumb))
        painter.fillRect(thumb, QColor(plate_colour(plate_kind, colours, theme)))
        video, audio = source_capabilities(asset)
        image = self.view.thumbnails.get(asset.canonical_source, self.view.sample_time(asset)) if video else None
        if image is not None and not image.isNull():
            size = image.size().scaled(thumb.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(thumb.center().x()-size.width()/2, thumb.center().y()-size.height()/2, size.width(), size.height())
            painter.drawPixmap(target, image, QRectF(image.rect()))
        elif video:
            painter.setPen(QColor(ink))
            painter.drawText(thumb, Qt.AlignmentFlag.AlignCenter, '文件缺失' if asset.offline else '▶ 视频')
        else:
            key = self.view.wave_keys.get(asset.asset_id, '')
            peaks = self.view.wave_cache.memory.get(key)
            painter.setPen(QPen(QColor(tints['audio'].wave), 1))
            if peaks is not None and len(peaks):
                stride = max(1, len(peaks)//max(1, round(thumb.width())))
                samples = peaks[::stride]
                for i, (lo, hi) in enumerate(samples):
                    x = thumb.left()+i/max(1,len(samples)-1)*thumb.width()
                    painter.drawLine(round(x), round(thumb.center().y()-float(hi)*thumb.height()*.4),
                                     round(x), round(thumb.center().y()-float(lo)*thumb.height()*.4))
            else:
                # A card's corner chip already says 音频; the middle only says the waveform is coming.
                painter.setPen(QColor(ink))
                painter.drawText(thumb, Qt.AlignmentFlag.AlignCenter, tr('波形加载中…') if cards else '♫ 音频')
        painter.restore()
        # List rows keep 30 px at the right end for the "+".
        name_rect = QRectF(rect.left()+8, thumb.bottom()+4, rect.width()-16, 23) if cards else QRectF(thumb.right()+8, rect.top()+5, rect.right()-thumb.right()-44, 23)
        state = '文件缺失' if asset.offline else '已使用' if self.view.page.media_pool_panel.model.usage.get(asset.asset_id) else ''
        plus_shown = (hovered or selected) and not asset.offline
        still = is_frame_image(asset.canonical_source)
        if cards:
            # 2026-12-10 (user: a picture grid like 本机素材库): the kind in the top-left corner, the
            # state in the top-right one, the length in the bottom-right one (left of the "+").
            label = ({'adjustment': '调整图层', 'matte': '色块', 'shape': '形状图层', 'text': '文字图层', 'paint': '画笔图层', 'audio': '音频', 'video': '视频'}.get(kind)
                     or ('图片' if is_still_image(asset.canonical_source) else 'GIF'))
            # 2026-12-20: each kind's tag has its own colour (a GIF takes the sticker's); made layers keep the dark chip.
            tint = tints.get(kind if kind != 'image' or is_still_image(asset.canonical_source) else 'sticker')
            paint_chip(painter, thumb, tr(label), 'tl', fill=tint.fill if tint else None, color=tint.text if tint else '#ffffff')
            if state:
                paint_chip(painter, thumb, tr(state), 'tr', fill=theme.danger if asset.offline else theme.accent,
                           color=theme.text_on_accent)
            if not still and kind in ('video', 'audio') and asset.duration_ms > 0:
                corner = QRectF(thumb.left(), thumb.top(), thumb.width() - (34 if plus_shown else 0), thumb.height())
                paint_chip(painter, corner, duration_text(asset.duration_ms), 'br', mono=True)
        elif state:
            badge = QRectF(thumb.left()+3, thumb.top()+3, min(thumb.width()-6, 62), 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.danger if asset.offline else theme.accent))
            painter.drawRoundedRect(badge, 4, 4)
            painter.setPen(QColor(theme.surface))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, state)
        organization = getattr(self.view.model(), 'organization', None) or {}
        tag = organization.get('tags', {}).get(asset.asset_id)
        if tag and QColor(tag).isValid():
            painter.fillRect(QRectF(rect.left(), rect.top()+5, 4, rect.height()-10), QColor(tag))
        if plus_shown:
            # 2026-11-18: one click adds the source at the playhead (as in 剪映).
            paint_plus(painter, self.view.plus_rect(option.rect), theme, hovered and self.view.hover_plus)
        painter.setPen(QColor(colours.ink))
        painter.setFont(name_font(option.font))
        name = painter.fontMetrics().elidedText(asset.display_name, Qt.TextElideMode.ElideRight, int(name_rect.width()))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.setPen(QColor(colours.ink_mute))
        painter.setFont(detail_font(option.font))
        kind = '视+音' if video and audio else '视频' if video else '音频'
        meta = f'{kind}   {duration_text(asset.duration_ms)}'
        if still:
            # Their length is whatever the clip is dragged to; "00:00" for a
            # half-second GIF said nothing.
            meta = '图片   可拉长' if is_still_image(asset.canonical_source) else 'GIF   拉长会循环'
        painter.drawText(name_rect.translated(0, 23), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(meta, Qt.TextElideMode.ElideRight, int(name_rect.width())))
        painter.restore()


class MediaPoolView(QListView):
    visible_assets = Signal(object)
    add_requested = Signal(str, str)      # asset id, 'auto' / 'video' / 'audio'
    preview_requested = Signal(str)
    relink_requested = Signal(str)
    keyboard_moved = Signal()             # 2026-12-10: arrow keys moved the chosen card (its preview follows)

    def __init__(self, page, wave_cache, parent=None):
        super().__init__(parent)
        self.page, self.wave_cache = page, wave_cache
        self.card_width = self.ideal_width = CARD_IDEAL; self.thumbnail_mode = True
        self.hover_index = QPersistentModelIndex(); self.hover_plus = False
        self._plus_press = QPersistentModelIndex()
        self.setMouseTracking(True)
        self.scrub = None
        self.wave_keys = {}
        self.thumbnails = FilmstripCache(self, memory_bytes=16*1024*1024)
        self.thumbnails.updated.connect(lambda *_: self.viewport().update())
        wave_cache.ready.connect(lambda *_: self.viewport().update())
        self.setObjectName('mediaPoolAssets'); self.setMinimumHeight(140)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragEnabled(True); self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setItemDelegate(MediaPoolDelegate(self))
        self.setUniformItemSizes(True); self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(60)
        self.timer.timeout.connect(self._publish_visible)
        self.verticalScrollBar().valueChanged.connect(lambda *_: self.timer.start())
        self._dressed = None
        self._dress()
        self.set_presentation(True, CARD_IDEAL)

    def _dress(self):
        """The view is a tray (2026-12-20, user: the cards were not told apart from the ground): its floor
        one step darker than the page, a fine line round it, the cards painted on it by the delegate."""
        colours = tray_colours()
        if colours != self._dressed:
            self._dressed = colours
            self.setStyleSheet(tray_sheet('QListView#mediaPoolAssets', colours))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and self._dressed is not None:
            self._dress()             # the theme changed while the page is open

    def dragEnterEvent(self, event):
        self.page.media_pool_panel.dragEnterEvent(event)

    def dragMoveEvent(self, event):
        self.page.media_pool_panel.dragMoveEvent(event)

    def dropEvent(self, event):
        # The pool owns an external-file drop even when it lands on a card.
        # Do not forward it to Studio's explicit timeline insertion route.
        self.page.media_pool_panel.dropEvent(event)

    def set_presentation(self, thumbnails, size):
        """``size`` is the card width asked for (Ctrl+wheel); cards stretch from it to fill each row."""
        self.thumbnail_mode, self.ideal_width = bool(thumbnails), int(size)
        self.setViewMode(QListView.ViewMode.IconMode if thumbnails else QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.LeftToRight if thumbnails else QListView.Flow.TopToBottom)
        self.setWrapping(bool(thumbnails))
        self.setMovement(QListView.Movement.Static)
        # Qt turns dragging off whenever the view mode or the movement is set to one whose items stay
        # put, so until 2026-12-09 no card could be dragged to the timeline at all: only "+" worked.
        self.setDragEnabled(True)
        if not self._fit():
            self.setGridSize(QSize())
        self.doItemsLayout(); self.viewport().update(); self.timer.start()

    def row_width(self):
        return grid_row_width(self)

    def _fit(self):
        """Thumbnails: pick the columns and stretch the cards to fill the row. False in list mode."""
        if not self.thumbnail_mode:
            return False
        _columns, width = card_columns(self.row_width(), self.ideal_width)
        grid = QSize(width, card_height(width))
        if grid != self.gridSize():
            self.card_width = width
            self.setGridSize(grid)
        return True

    def sample_time(self, asset):
        if self.scrub and self.scrub[0] == asset.asset_id:
            return round(max(0, asset.duration_ms-1)*self.scrub[1]/32)
        return max(0, min(max(0, asset.duration_ms-100), round(asset.duration_ms*.2), 10000))

    def _publish_visible(self):
        if not self.isVisible() or self.model() is None:
            self.thumbnails.set_view(())
            return
        views, assets = [], []
        viewport = self.viewport().rect()
        for row in range(self.model().rowCount()):
            index = self.model().index(row, 0)
            if not self.visualRect(index).intersects(viewport):
                continue
            asset = index.data(Qt.ItemDataRole.UserRole+1)
            assets.append(asset)
            if not asset.offline and source_capabilities(asset)[0]:
                sample = self.sample_time(asset)
                views.append(FilmstripView(asset.canonical_source, (sample,), owner=asset.asset_id,
                    source_in_ms=0, source_out_ms=asset.duration_ms, lod_ms=1000))
            elif not asset.offline and self.thumbnail_mode:
                key, _ = self.wave_cache.request(asset.canonical_source, 0, 0, asset.duration_ms)
                self.wave_keys[asset.asset_id] = key
        self.thumbnails.set_view(views)
        self.visible_assets.emit(assets)

    def resizeEvent(self, event):
        super().resizeEvent(event); self._fit(); self.timer.start()

    def showEvent(self, event):
        super().showEvent(event); self._dress(); self.timer.start()

    def hideEvent(self, event):
        self.thumbnails.set_view(()); super().hideEvent(event)

    def plus_rect(self, item_rect):
        """The round "+" of a card: bottom right of the thumbnail / right end of a row."""
        return plus_rect_in(item_rect, self.thumbnail_mode)

    def _on_plus(self, point):
        index = self.indexAt(point)
        asset = index.data(Qt.ItemDataRole.UserRole+1) if index.isValid() else None
        return index, bool(asset is not None and not asset.offline
                           and self.plus_rect(self.visualRect(index)).contains(QPointF(point)))

    def _set_hover(self, index, on_plus):
        index = QPersistentModelIndex(index)
        if index != self.hover_index or on_plus != self.hover_plus:
            self.hover_index, self.hover_plus = index, on_plus
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if on_plus else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def mouseMoveEvent(self, event):
        if self._plus_press.isValid():
            return  # a press on "+" is a click, never the start of a drag
        point = event.position().toPoint()
        index, plus = self._on_plus(point)
        self._set_hover(index, plus)
        asset = index.data(Qt.ItemDataRole.UserRole+1)
        scrub = None
        if asset and not plus and asset_kind(asset) == 'video':
            rect = self.visualRect(index)
            scrub = (asset.asset_id, round(32*max(0., min(1., (point.x()-rect.left())/max(1, rect.width()-1)))))
        if scrub != self.scrub:
            self.scrub = scrub
            if not self.timer.isActive(): self.timer.start(45)
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.scrub = None
        self.timer.start(60)
        self._set_hover(QModelIndex(), False)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        index, on_plus = self._on_plus(event.position().toPoint())
        if on_plus and event.button() == Qt.MouseButton.LeftButton:
            self.setCurrentIndex(index)
            self._plus_press = QPersistentModelIndex(index)
            self._set_hover(index, True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._plus_press.isValid():
            pressed, self._plus_press = self._plus_press, QPersistentModelIndex()
            index, on_plus = self._on_plus(event.position().toPoint())
            if on_plus and QPersistentModelIndex(index) == pressed:
                self.add_requested.emit(str(index.data(Qt.ItemDataRole.UserRole) or ''), 'auto')
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self._on_plus(event.position().toPoint())[1]:
            # A fast second click on "+" adds again; it is not "open the preview".
            self.mousePressEvent(event)
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentIndex().isValid():
            self.add_requested.emit(str(self.currentIndex().data(Qt.ItemDataRole.UserRole) or ''), 'auto')
            event.accept()
            return
        before = QPersistentModelIndex(self.currentIndex())
        super().keyPressEvent(event)
        if self.currentIndex().isValid() and QPersistentModelIndex(self.currentIndex()) != before:
            self.keyboard_moved.emit()

    def contextMenuEvent(self, event):
        # 2026-12-03 (合并版 ③): one menu for a card and for empty space —
        # the panel adds 新建 ▸ / 导入 / 移除未使用 to the card's own actions.
        index = self.indexAt(event.pos())
        asset = index.data(Qt.ItemDataRole.UserRole+1) if index.isValid() else None
        if asset is not None:
            self.setCurrentIndex(index)
        panel = getattr(self.page, 'media_pool_panel', None)
        if panel is not None and hasattr(panel, 'show_context_menu'):
            panel.show_context_menu(asset, event.globalPos())
            return
        if asset is None:
            return
        from ..design.studio_theme import create_studio_menu
        from ..i18n import tr
        from .studio_widgets import _icon
        menu = create_studio_menu(self)
        menu.addAction(_icon('fa5s.plus'), tr('加到时间线（播放头处）'),
                       lambda: self.add_requested.emit(asset.asset_id, 'auto')).setEnabled(not asset.offline)
        menu.addAction(_icon('fa5s.play'), tr('预览 / 选段'), lambda: self.preview_requested.emit(asset.asset_id))
        menu.addAction(_icon('fa5s.link'), tr('重新定位…'), lambda: self.relink_requested.emit(asset.asset_id))
        menu.exec(event.globalPos())

    def startDrag(self, actions):
        project, index = self.page.project, self.currentIndex()
        if project is None or not index.isValid():
            return
        try:
            selection = SourceSelection.capture(project, index.data(Qt.ItemDataRole.UserRole))
            drag = QDrag(self); drag.setMimeData(source_mime(project, selection))
            from .drag_ghost import dress
            dress(drag, self.viewport().grab(self.visualRect(index)), self.devicePixelRatioF())
            drag.exec(Qt.DropAction.CopyAction)
        except (ValueError, KeyError) as exc:
            self.setToolTip(str(exc))

    def shutdown(self):
        self.timer.stop(); self.thumbnails.close()
