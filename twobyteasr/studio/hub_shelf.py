"""The project library's shelf: every project is one painted item of a list (2026-12-20).

User (2026-12-20): scrolling the library down twitched and flickered, and it had too much empty space;
of three drafts they picked 二「书架」 (a column of filters, the shelf, the chosen project's details).

Measured before this (60 projects, six columns): every project was a card made of widgets, built while
the user scrolled; each new row took ~45 ms of the GUI thread in the middle of the glide and the scroll
range grew eight times on the way down. Here a project is a row of a model and the view paints its
card, so nothing is built while scrolling and the range is final as soon as the records are set. The
viewport is opaque (it paints its own ground), so a scroll moves the pixels already drawn and only the
new strip is painted.

This module holds what can be said without the page: which projects a filter shows, how a source file's
name becomes a group, the model, the painting and the view. ``hub_shelf_page`` builds the page round it.
"""
from __future__ import annotations

import re
from collections import Counter, OrderedDict
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import PureWindowsPath

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFrame, QListView, QStyle, QStyledItemDelegate

from ..design.tray_colours import tray_colours
from ..design.typography import MONO_FONT_FAMILIES, heavy_font
from ..i18n import current_language, tr
from ..projects.project_display_name import display_project_name
from .studio_helpers import _library_duration

GAP = 12                 # between cards, and between the cards and the tray's edge
CARD_TARGET = 216        # a column is never narrower than this
PAD = 8                  # a card's own padding round its cover
LIP = 2                  # the darker lower edge under a card
CARD_RADIUS, COVER_RADIUS = 13, 9
ROW_HEIGHT, ROW_GAP = 66, 8
ROW_COVER = QSize(96, 54)
DRAWN_BYTES = 64 * 1024 * 1024      # drawn cards kept for repainting (ShelfCard._drawn)
COVERS_KEPT = 240        # shaped pictures held at once; the rest are asked for again when seen
WHEEL_STEP = 40          # pixels per scroll-bar step (a wheel notch is three)

FILTERS = ('all', 'recent', 'cues', 'empty')
RECENT_DAYS = 7
GROUPS_SHOWN = 4


# ---------------------------------------------------------------- which projects, which group

_DATE = r'(?:19|20)\d{2}[-_.年/]?\d{1,2}[-_.月/]?\d{1,2}日?'
_CLOCK = r'(?:\d{1,2}[-_.:：时]\d{2}(?:[-_.:：分]\d{2}秒?)?|\d{6}|\d{4})'
_STAMP = re.compile(rf'{_DATE}(?:[ _T-]*{_CLOCK})?')
_CLOCK3 = re.compile(r'(?<!\d)\d{1,2}[-_.:：]\d{2}[-_.:：]\d{2}(?!\d)')
_LEAD = re.compile(r'^(?:录制|錄製|录屏|錄屏|录像|錄像|recording|record|rec)[\s\-_]+', re.IGNORECASE)
_TAIL = re.compile(r'[\s\-_]*(?:[(（]\d+[)）]|part\s*\d+|p\d+|第\s*\d+\s*[段集部话話回]|[-_ ]\d{1,3})$', re.IGNORECASE)
_EDGE = ' \t-_.,，。!！?？~～·'


@lru_cache(maxsize=4096)
def material_name(source: str) -> str:
    """What a source file is about: its name without the recorder's date, clock time, prefix and piece number.

    ``2026-12-19 22-50-04 蓝色星原剧情！.flv`` and ``2026-12-19 23-50-05 蓝色星原剧情！.flv`` are both
    「蓝色星原剧情」, so the hourly pieces of one recording stand in one group. Empty without a source.
    """
    raw = str(source or '').strip()
    if not raw:
        return ''
    stem = PureWindowsPath(raw).stem
    text = _CLOCK3.sub(' ', _STAMP.sub(' ', stem)).strip(_EDGE)
    text = re.sub(r'\s+', ' ', _LEAD.sub('', text)).strip(_EDGE)
    return _TAIL.sub('', text).strip(_EDGE) or text or stem


def group_key(record: dict) -> str:
    """``none`` for a project without a source file, else ``group:`` and its material name, case folded."""
    name = material_name(str(record.get('source_media') or ''))
    return 'group:' + name.casefold() if name else 'none'


def edited_at(record: dict) -> datetime | None:
    for key in ('last_opened', 'modified', 'updated_at'):
        raw = str(record.get(key) or '')
        if not raw:
            continue
        try:
            return datetime.fromisoformat(raw).astimezone()
        except ValueError:
            continue
    return None


def is_empty_project(record: dict, presence: dict | None) -> bool:
    """No captions and no usable source, judged from what is already known (never asks the disk).

    Like ``StudioHubMixin._library_record_is_empty``: a record whose summary was not read is not called
    empty. A source file counts as gone only once the background check has said so.
    """
    if not record.get('_summary_loaded') or int(record.get('cue_count', 0) or 0):
        return False
    if not str(record.get('source_media') or '').strip():
        return True
    known = (presence or {}).get(str(record.get('path', '')))
    return bool(known) and known[1] is False


def shelf_summary(records, presence=None, now: datetime | None = None, top: int = GROUPS_SHOWN) -> dict:
    """The counts beside the filters and the groups offered under 「按素材」.

    ``groups`` is ``[(key, name, count)]`` for the ``top`` most common materials that have at least two
    projects; ``other`` counts projects with a source outside those groups, ``none`` those without one.
    """
    now = now or datetime.now().astimezone()
    since = now - timedelta(days=RECENT_DAYS)
    counts, names = Counter(), {}
    summary = {'all': 0, 'recent': 0, 'cues': 0, 'empty': 0, 'none': 0}
    for record in records:
        summary['all'] += 1
        stamp = edited_at(record)
        summary['recent'] += bool(stamp is not None and stamp >= since)
        summary['cues'] += bool(int(record.get('cue_count', 0) or 0))
        summary['empty'] += is_empty_project(record, presence)
        key = group_key(record)
        if key == 'none':
            summary['none'] += 1
        else:
            counts[key] += 1
            names.setdefault(key, material_name(str(record.get('source_media') or '')))
    groups = [(key, names[key], count) for key, count in counts.most_common() if count >= 2][:max(0, top)]
    summary['groups'] = groups
    summary['counts'] = {key: (names[key], count) for key, count in counts.items()}
    summary['other'] = sum(counts.values()) - sum(count for _key, _name, count in groups)
    return summary


def shelf_matches(record: dict, key: str, *, presence=None, now: datetime | None = None,
                  named=frozenset()) -> bool:
    """Whether ``record`` stands on the shelf under filter ``key`` (``named`` are the offered group keys)."""
    if key == 'recent':
        stamp = edited_at(record)
        return stamp is not None and stamp >= (now or datetime.now().astimezone()) - timedelta(days=RECENT_DAYS)
    if key == 'cues':
        return bool(int(record.get('cue_count', 0) or 0))
    if key == 'empty':
        return is_empty_project(record, presence)
    if key == 'none':
        return group_key(record) == 'none'
    if key == 'other':
        own = group_key(record)
        return own != 'none' and own not in named
    if key.startswith('group:'):
        return group_key(record) == key
    return True


# ---------------------------------------------------------------- sizes

def shelf_columns(width: int) -> tuple[int, int]:
    """(columns, width of one cell) for a shelf ``width`` wide; a cell is a card and the gap beside it."""
    width = max(CARD_TARGET + GAP, int(width))
    columns = max(1, width // (CARD_TARGET + GAP))
    return columns, width // columns


def card_height(card_width: int) -> int:
    return PAD + round((card_width - 2 * PAD) * 9 / 16) + 8 + 21 + 18 + 4 + 22 + PAD


def shape_cover(pixmap: QPixmap, width: int, height: int, radius: int, ratio: float) -> QPixmap:
    """``pixmap`` cut to ``width`` x ``height`` (centre kept) with round corners, ready to be drawn as it is."""
    out = QPixmap(max(1, round(width * ratio)), max(1, round(height * ratio)))
    out.setDevicePixelRatio(ratio)
    out.fill(Qt.GlobalColor.transparent)
    source = QPixmap(pixmap)
    source.setDevicePixelRatio(1.0)
    wide, tall = max(1, source.width()), max(1, source.height())
    aspect = width / max(1, height)
    if wide / tall > aspect:
        part = QRectF((wide - tall * aspect) / 2, 0, tall * aspect, tall)
    else:
        part = QRectF(0, (tall - wide / aspect) / 2, wide, wide / aspect)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
    painter.setClipPath(shape)
    painter.drawPixmap(QRectF(0, 0, width, height), source, part)
    painter.end()
    return out


# ---------------------------------------------------------------- the model

class CoverSlot(QObject):
    """Where the library's cover worker delivers one project's picture.

    The worker and its cache were written for labels (``StudioHubMixin._enqueue_library_cover`` keeps its
    request on the label and calls ``setPixmap``); a slot takes a label's place, so the shelf needs no
    widget per project. It keeps only the picture cut for the card, not the decoded one.
    """

    def __init__(self, model, path: str):
        super().__init__(model)
        self.path = path
        self.asked = None        # (size and corner, cover stamp) last asked for
        self.have = None         # the same key, for ``shaped``
        self.shaped = None
        self.quiet = False       # the answer came inside the request: the caller is painting this row
        self._project_cover = None

    def setPixmap(self, pixmap: QPixmap) -> None:
        self._project_cover = None      # the page's cache holds the decoded image; one copy is enough
        key = self.asked
        if key is None or pixmap.isNull():
            return
        (width, height, radius, ratio), _stamp = key
        self.shaped = shape_cover(pixmap, width, height, radius, ratio / 100)
        self.have = key
        self.parent()._cover_arrived(self)


class ShelfModel(QAbstractListModel):
    """The projects on the shelf, in order. The page sets the three callables."""

    # A card looks different now: its row, or -1 for all of them. Not ``dataChanged``: for that a list view
    # lays every item out again and paints the whole view, which in the middle of a wheel glide is a
    # 36 ms stop each time a picture or a name arrives (measured on 300 projects, 2026-12-20).
    card_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._records: list[dict] = []
        self._paths: list[str] = []
        self._rows: dict[str, int] = {}
        self._slots: dict[str, CoverSlot] = {}
        self._lit: OrderedDict[str, CoverSlot] = OrderedDict()
        self._names: dict[str, str] = {}        # exact names read from the project files
        self._plain: dict[str, str] = {}        # names as the records give them
        self._seen: set[str] = set()
        self._fresh: list[dict] = []
        self.status_of = lambda record: ('', 'ready')      # -> (text, ready / offline / missing / checking)
        self.cover_wanted = None                            # (record, width, height, slot)
        self.first_shown = None                             # (record): a project came on screen for the first time
        self._tell = QTimer(self)
        self._tell.setSingleShot(True)
        self._tell.setInterval(0)
        self._tell.timeout.connect(self._tell_fresh)

    # -- records
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._records)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._records):
            return None
        record = self._records[index.row()]
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return self.name(record)
        if role == Qt.ItemDataRole.ToolTipRole:
            source = str(record.get('source_media') or '') or tr('没有素材')
            return '\n'.join((self.name(record), source, str(record.get('path', ''))))
        return None

    def flags(self, index):
        return (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable) if index.isValid() else Qt.ItemFlag.NoItemFlags

    def set_records(self, records) -> bool:
        """Show ``records``. True when the projects or their order changed (the view was reset)."""
        records = list(records)
        paths = [str(record.get('path', '')) for record in records]
        self._plain.clear()
        if paths == self._paths:
            self._records = records
            self.card_changed.emit(-1)
            return False
        self.beginResetModel()
        self._records, self._paths = records, paths
        self._rows = {path: row for row, path in enumerate(paths)}
        for path in [path for path in self._slots if path not in self._rows]:
            slot = self._slots.pop(path)
            self._lit.pop(path, None)
            slot.deleteLater()
        self._seen &= set(paths)
        self._names = {path: name for path, name in self._names.items() if path in self._rows}
        self.endResetModel()
        return True

    def records(self) -> list[dict]:
        return self._records

    def record(self, row: int) -> dict | None:
        return self._records[row] if 0 <= row < len(self._records) else None

    def path(self, row: int) -> str:
        return self._paths[row] if 0 <= row < len(self._paths) else ''

    def row_of(self, path: str) -> int:
        return self._rows.get(str(path), -1)

    def refresh(self, path: str | None = None) -> None:
        """Paint again: one project, or all of them (their state, not their order, changed)."""
        if path is None:
            self.card_changed.emit(-1)
            return
        row = self.row_of(path)
        if row >= 0:
            self.card_changed.emit(row)

    # -- names
    def name(self, record: dict) -> str:
        path = str(record.get('path', ''))
        exact = self._names.get(path)
        if exact:
            return exact
        plain = self._plain.get(path)
        if plain is None:
            plain = self._plain[path] = str(display_project_name(record, read=False))
        return plain

    def set_name(self, path: str, value: str) -> None:
        if value and self._names.get(path) != value:
            self._names[path] = value
            self.refresh(path)

    # -- covers
    def cover(self, row: int, size: QSize, radius: int, ratio: float = 1.0) -> QPixmap | None:
        """The project's picture cut for ``size``, or what there is of it (an older cut, or nothing yet).

        A picture not held is asked for; when it arrives the row is painted again.
        """
        record = self.record(row)
        if record is None or not str(record.get('cover_path') or ''):
            return None
        path = self._paths[row]
        slot = self._slots.get(path)
        if slot is None:
            slot = self._slots[path] = CoverSlot(self, path)
        key = ((size.width(), size.height(), radius, round(ratio * 100)),
               (record.get('cover_mtime_ns'), record.get('cover_size')))
        if slot.have == key:
            self._lit.move_to_end(path)
            return slot.shaped
        if slot.asked != key and self.cover_wanted is not None:
            slot.asked = key
            # Decoded sizes go in steps of 32, so dragging the window's edge does not ask the worker for
            # every width on the way; the cut above makes the exact size.
            wide = -(-size.width() // 32) * 32
            slot.quiet = True
            try:
                self.cover_wanted(record, wide, round(wide * size.height() / max(1, size.width())), slot)
            finally:
                slot.quiet = False
        return slot.shaped

    def lend_cover(self, path: str, image, view) -> None:
        """Show ``image`` (a QImage the loading page has already read) until the project's own picture, cut
        for the card, has arrived: the card that flies here must not land on an empty frame."""
        if image is None or image.isNull() or self.row_of(path) < 0:
            return
        slot = self._slots.get(path)
        if slot is None:
            slot = self._slots[path] = CoverSlot(self, path)
        if slot.shaped is not None:
            return
        size = view.cover_size()
        slot.shaped = shape_cover(QPixmap.fromImage(image), size.width(), size.height(),
                                  7 if view.mode == 'list' else COVER_RADIUS, view.devicePixelRatioF())
        slot.have = ('lent',)
        self._lit[path] = slot
        self.refresh(path)

    def _cover_arrived(self, slot: CoverSlot) -> None:
        self._lit[slot.path] = slot
        self._lit.move_to_end(slot.path)
        while len(self._lit) > COVERS_KEPT:
            _path, old = self._lit.popitem(last=False)
            old.shaped = old.have = old.asked = None
        if not slot.quiet:
            self.refresh(slot.path)

    def cover_request(self, path: str):
        """The key under which the page's cache holds this project's decoded picture, if it was asked for."""
        slot = self._slots.get(str(path))
        return getattr(slot, '_library_cover_request', None) if slot is not None else None

    def recheck_cover(self, path: str) -> None:
        """The cover file changed on disk: ask again the next time the project is painted."""
        slot = self._slots.get(str(path))
        if slot is not None:
            slot.asked = None
            slot.have = None if slot.shaped is None else ('stale', slot.have)
            self.refresh(path)

    # -- first time on screen
    def mark_shown(self, row: int) -> None:
        path = self.path(row)
        if path in self._seen:
            return
        self._seen.add(path)
        if self.first_shown is not None:
            self._fresh.append(self._records[row])
            self._tell.start()      # not from inside a paint

    def _tell_fresh(self) -> None:
        fresh, self._fresh = self._fresh, []
        for record in fresh:
            if self.first_shown is not None and self.row_of(str(record.get('path', ''))) >= 0:
                self.first_shown(record)


# ---------------------------------------------------------------- painting

class ShelfCard(QStyledItemDelegate):
    """Draws a project as a card (cover on top) or, in the compact list, as a row."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._fonts = None
        self._cut: dict[tuple, str] = {}
        # Each card as it was last drawn, by project path: (what it was drawn for, the picture). Drawing a
        # card is about a millisecond of Python; a whole view of them is a visible stop. Painting one from
        # here is a copy. ``forget`` drops what changed.
        self._drawn: OrderedDict[str, tuple] = OrderedDict()
        self.shared = None      # ``frame()`` while the view paints, so it is worked out once a repaint

    def sizeHint(self, option, index):
        return self.view.gridSize()

    def fonts(self) -> dict:
        base = QApplication.font()
        key = base.toString()
        if self._fonts is None or self._fonts['key'] != key:
            def sized(font, pixels):
                font.setPixelSize(pixels)
                return font
            mono = QFont(base)
            mono.setFamilies(list(MONO_FONT_FAMILIES))
            self._fonts = {
                'key': key,
                'name': sized(heavy_font(QFont(base)), 15),
                'body': sized(QFont(base), 13),
                'strong': sized(heavy_font(QFont(base)), 13),
                'small': sized(QFont(base), 12),
                'mono': sized(mono, 12),
                'tag': sized(heavy_font(QFont(base)), 11),
            }
            self._cut.clear()
        return self._fonts

    def cut(self, text: str, font: QFont, width: float, mode=Qt.TextElideMode.ElideRight) -> str:
        key = (text, font.pixelSize(), font.weight(), round(width), mode)
        found = self._cut.get(key)
        if found is None:
            if len(self._cut) > 4000:
                self._cut.clear()
            found = self._cut[key] = QFontMetricsF(font).elidedText(text, mode, width)
        return found

    def forget(self, path: str | None = None) -> None:
        """A card (or every card) has to be drawn afresh: its name, picture or state changed."""
        if path is None:
            self._drawn.clear()
        else:
            self._drawn.pop(path, None)

    def frame(self) -> tuple:
        """What all the cards of one repaint share: the colours, the screen's scale, and what a drawn card
        depends on besides its own project (theme, interface font, language)."""
        colours = tray_colours()
        ratio = self.view.devicePixelRatioF()
        return colours, ratio, (ratio, id(colours), colours.ground, colours.accent, self.fonts()['key'],
                                current_language())

    def _kept(self, cell: QRect, ratio: float) -> int:
        """How many drawn cards to keep: three screens of them, within about 64 MB."""
        view = self.view.viewport()
        screen = max(1, view.width() // max(1, cell.width())) * (view.height() // max(1, cell.height()) + 2)
        one = cell.width() * cell.height() * 4 * ratio * ratio
        return max(screen + 2, min(3 * screen, int(DRAWN_BYTES // max(1.0, one))))

    def paint(self, painter, option, index):
        view = self.view
        model = view.shelf
        row = index.row()
        record = model.record(row)
        if record is None:
            return
        model.mark_shown(row)
        colours, ratio, look = self.shared or self.frame()
        path = model.path(row)
        picked = view.manage and path in view.picked
        chosen = picked or (not view.manage and view.currentIndex().row() == row and view.shows_choice)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        cell = option.rect
        key = (chosen, hovered, picked, view.manage, view.mode, cell.width(), cell.height(), look)
        held = self._drawn.get(path)
        if held is not None and held[0] == key:
            self._drawn.move_to_end(path)
            painter.drawPixmap(cell.topLeft(), held[1])
            return
        picture = QPixmap(round(cell.width() * ratio), round(cell.height() * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(QColor(colours.ground))        # opaque, like the view's own ground under it
        brush = QPainter(picture)
        brush.setRenderHint(QPainter.RenderHint.Antialiasing)
        brush.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        whole = QRectF(0, 0, cell.width(), cell.height())
        if view.mode == 'list':
            self._row(brush, whole, record, row, colours, chosen, hovered, picked)
        else:
            self._card(brush, whole, record, row, colours, chosen, hovered, picked)
        brush.end()
        self._drawn[path] = (key, picture)
        self._drawn.move_to_end(path)
        keep = self._kept(cell, ratio)
        while len(self._drawn) > keep:
            self._drawn.popitem(last=False)
        painter.drawPixmap(cell.topLeft(), picture)

    @staticmethod
    def _plate(painter, rect: QRectF, radius: float, colours, chosen: bool, hovered: bool) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours.accent_deep if chosen else colours.lip))
        painter.drawRoundedRect(rect.translated(0, LIP), radius, radius)
        width = 2.0 if chosen else 1.5 if hovered else 1.0
        painter.setBrush(QColor(colours.accent_wash if chosen else colours.card))
        painter.setPen(QPen(QColor(colours.accent if chosen or hovered else colours.card_line), width))
        half = width / 2
        painter.drawRoundedRect(rect.adjusted(half, half, -half, -half), radius - half, radius - half)

    def _card(self, painter, cell, record, row, colours, chosen, hovered, picked):
        fonts = self.fonts()
        card = QRectF(cell.x() + GAP / 2, cell.y() + GAP / 2, cell.width() - GAP, cell.height() - GAP - LIP)
        self._plate(painter, card, CARD_RADIUS, colours, chosen, hovered)
        cover = QRectF(card.x() + PAD, card.y() + PAD, card.width() - 2 * PAD, round((card.width() - 2 * PAD) * 9 / 16))
        self._cover(painter, cover, record, row, colours, COVER_RADIUS, picked)
        left, width = cover.left() + 2, cover.width() - 4
        top = cover.bottom() + 8
        cues = int(record.get('cue_count', 0) or 0)
        painter.setFont(fonts['name'])
        painter.setPen(QColor(colours.ink if cues else colours.ink_soft))
        painter.drawText(QRectF(left, top, width, 21), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.cut(self.view.shelf.name(record), fonts['name'], width))
        top += 21
        source = PureWindowsPath(str(record.get('source_media') or '')).name or tr('没有素材')
        painter.setFont(fonts['body'])
        painter.setPen(QColor(colours.ink_soft))
        painter.drawText(QRectF(left, top, width, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.cut(source, fonts['body'], width, Qt.TextElideMode.ElideMiddle))
        top += 18 + 4
        line = QRectF(left, top, width, 22)
        edited = self.view.edited_text(record)
        if edited:
            painter.setFont(fonts['mono'])
            painter.setPen(QColor(colours.ink_mute))
            painter.drawText(line, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), edited)
            line.setRight(line.right() - QFontMetricsF(fonts['mono']).horizontalAdvance(edited) - 8)
        self._count(painter, line, cues, colours)

    def _count(self, painter, line: QRectF, cues: int, colours) -> None:
        """「5 条字幕」 with the number in the heavy face."""
        fonts = self.fonts()
        text = tr('{count} 条字幕', count=cues)
        number = str(cues)
        before, found, after = text.partition(number)
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        x = line.left()
        for piece, font, colour in ((before, fonts['small'], colours.ink_mute),
                                    (number if found else '', fonts['strong'], colours.ink if cues else colours.ink_mute),
                                    (after, fonts['small'], colours.ink_mute)):
            if not piece:
                continue
            painter.setFont(font)
            painter.setPen(QColor(colour))
            painter.drawText(QRectF(x, line.top(), max(0.0, line.right() - x), line.height()), flags, piece)
            x += QFontMetricsF(font).horizontalAdvance(piece)

    def _cover(self, painter, rect: QRectF, record, row, colours, radius, picked, chips: bool = True) -> None:
        view = self.view
        picture = view.shelf.cover(row, rect.size().toSize(), radius, view.devicePixelRatioF())
        if picture is not None:
            if picture.deviceIndependentSize() == rect.size():
                painter.drawPixmap(rect.topLeft(), picture)
            else:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(rect, picture, QRectF(picture.rect()))
        elif str(record.get('cover_path') or ''):
            painter.setPen(Qt.PenStyle.NoPen)       # not read yet: a quiet place for it, not a black one
            painter.setBrush(QColor(colours.well))
            painter.drawRoundedRect(rect, radius, radius)
        else:
            self._no_picture(painter, rect, colours, radius, words=chips)
        if not chips:
            return
        fonts = self.fonts()
        duration = max(0, int(record.get('duration_ms', 0) or 0))
        if duration and str(record.get('cover_path') or ''):
            text = _library_duration(duration)
            painter.setFont(fonts['mono'])
            wide = QFontMetricsF(fonts['mono']).horizontalAdvance(text) + 14
            chip = QRectF(rect.right() - 6 - wide, rect.bottom() - 6 - 20, wide, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(20, 14, 10, 200))
            painter.drawRoundedRect(chip, 6, 6)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), text)
        self._status(painter, QPoint(round(rect.left() + 6), round(rect.top() + 6)), record, colours)
        if view.manage:
            self._tick(painter, QRectF(rect.right() - 6 - 24, rect.top() + 6, 24, 24), picked, colours)

    def _status(self, painter, corner: QPoint, record, colours) -> float:
        """A tag for a project that cannot simply be continued; a ready one has none. Returns its width."""
        text, key = self.view.shelf.status_of(record)
        if key not in ('offline', 'missing') or not text:
            return 0.0
        fonts = self.fonts()
        painter.setFont(fonts['tag'])
        wide = QFontMetricsF(fonts['tag']).horizontalAdvance(text) + 16
        tag = QRectF(corner.x(), corner.y(), wide, 21)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours.warn if key == 'offline' else colours.bad))
        painter.drawRoundedRect(tag, 6, 6)
        painter.setPen(QColor(colours.on_vivid))
        painter.drawText(tag, int(Qt.AlignmentFlag.AlignCenter), text)
        return wide

    def _no_picture(self, painter, rect: QRectF, colours, radius, words: bool) -> None:
        painter.setBrush(QColor(colours.well))
        pen = QPen(QColor(colours.button_line), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(rect.adjusted(.75, .75, -.75, -.75), radius, radius)
        from ..design.themed_icons import colored_icon
        size = 22 if words else 16
        glyph = QRect(round(rect.center().x() - size / 2), round(rect.center().y() - size / 2 - (9 if words else 0)), size, size)
        painter.setOpacity(.55)
        colored_icon('fa5s.film', colours.ink_mute).paint(painter, glyph)
        painter.setOpacity(1.0)
        if words:
            painter.setFont(self.fonts()['small'])
            painter.setPen(QColor(colours.ink_mute))
            painter.drawText(QRectF(rect.left(), glyph.bottom() + 5, rect.width(), 18),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), tr('没有画面'))

    @staticmethod
    def _tick(painter, box: QRectF, picked: bool, colours) -> None:
        painter.setPen(QPen(QColor(colours.accent_deep if picked else colours.button_line), 1.5))
        painter.setBrush(QColor(colours.accent if picked else colours.card))
        painter.drawRoundedRect(box.adjusted(.75, .75, -.75, -.75), 7, 7)
        if picked:
            pen = QPen(QColor(colours.on_accent), 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            mark = QPainterPath()
            mark.moveTo(box.left() + 6.5, box.center().y() + .5)
            mark.lineTo(box.left() + 10.5, box.bottom() - 7.5)
            mark.lineTo(box.right() - 6, box.top() + 7.5)
            painter.drawPath(mark)

    def _row(self, painter, cell, record, row, colours, chosen, hovered, picked):
        fonts = self.fonts()
        plate = QRectF(cell.x() + GAP / 2, cell.y(), cell.width() - GAP, ROW_HEIGHT - LIP)
        self._plate(painter, plate, 12, colours, chosen, hovered)
        left = plate.left() + 6
        if self.view.manage:
            self._tick(painter, QRectF(left + 4, plate.center().y() - 12, 24, 24), picked, colours)
            left += 36
        cover = QRectF(left, plate.top() + (plate.height() - ROW_COVER.height()) / 2, ROW_COVER.width(), ROW_COVER.height())
        self._cover(painter, cover, record, row, colours, 7, picked, chips=False)
        text_left = cover.right() + 14
        right = plate.right() - 14
        edited = self.view.edited_text(record)
        if edited:
            painter.setFont(fonts['mono'])
            painter.setPen(QColor(colours.ink_mute))
            painter.drawText(QRectF(text_left, plate.top(), right - text_left, plate.height()),
                             int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), edited)
            right -= QFontMetricsF(fonts['mono']).horizontalAdvance(edited) + 16
        text, key = self.view.shelf.status_of(record)
        if key in ('offline', 'missing') and text:
            wide = QFontMetricsF(fonts['tag']).horizontalAdvance(text) + 16
            self._status(painter, QPoint(round(right - wide), round(plate.center().y() - 10.5)), record, colours)
            right -= wide + 14
        width = max(40.0, right - text_left)
        cues = int(record.get('cue_count', 0) or 0)
        painter.setFont(fonts['name'])
        painter.setPen(QColor(colours.ink if cues else colours.ink_soft))
        painter.drawText(QRectF(text_left, plate.top() + 10, width, 22), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.cut(self.view.shelf.name(record), fonts['name'], width))
        line = QRectF(text_left, plate.top() + 34, width, 20)
        self._count(painter, line, cues, colours)
        used = QFontMetricsF(fonts['small']).horizontalAdvance(tr('{count} 条字幕', count=cues)) + 14
        rest = [_library_duration(int(record.get('duration_ms', 0) or 0)),
                PureWindowsPath(str(record.get('source_media') or '')).name or tr('没有素材')]
        painter.setFont(fonts['small'])
        painter.setPen(QColor(colours.ink_mute))
        painter.drawText(QRectF(line.left() + used, line.top(), max(0.0, width - used), line.height()),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         self.cut('　'.join(rest), fonts['small'], max(0.0, width - used), Qt.TextElideMode.ElideMiddle))


# ---------------------------------------------------------------- the view

class ShelfView(QListView):
    """The shelf. A click chooses a project, a double click or Enter opens it; in 管理 a click ticks it."""

    open_requested = Signal(str)
    menu_requested = Signal(str, QPoint)
    choice_changed = Signal(str)
    pick_toggled = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.shelf = ShelfModel(self)
        self.mode = 'card'
        self.manage = False
        self.picked: set[str] = set()
        self.shows_choice = True        # false while the details are hidden: then a click opens
        self.click_opens = False
        self.edited_text = lambda record: ''
        self._pressed = -1
        self.setObjectName('projectShelf')
        self.setModel(self.shelf)
        self.setItemDelegate(ShelfCard(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Set by hand, or the view makes one step a whole card and a wheel notch three of them.
        self.verticalScrollBar().setSingleStep(WHEEL_STEP)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        # The view paints its own ground over every pixel, so Qt may move what is drawn when scrolling.
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.viewport().setAutoFillBackground(False)
        self.selectionModel().currentChanged.connect(self._choice)
        self.shelf.modelReset.connect(self._after_reset)
        self.shelf.card_changed.connect(self._card_changed)
        self.verticalScrollBar().valueChanged.connect(lambda _value: self._warm.start())
        self._warm = QTimer(self)
        self._warm.setSingleShot(True)
        self._warm.setInterval(0)
        self._warm.timeout.connect(self.warm_covers)
        self.fit()

    # -- geometry
    def shelf_width(self) -> int:
        """The width the cards are laid out in: the view's, less a gutter kept for the scroll bar.

        The gutter is kept whether or not the bar shows, so the bar appearing never changes the columns.
        It is the wider of what the bar says it needs and what it takes while it shows.
        """
        inside = self.width() - 2 * self.frameWidth()
        taken = inside - self.viewport().width() if self.verticalScrollBar().isVisible() else 0
        self._gutter = max(getattr(self, '_gutter', 0), self.verticalScrollBar().sizeHint().width(), taken)
        return max(1, inside - self._gutter)

    def gutter(self) -> int:
        self.shelf_width()
        return self._gutter

    def columns(self) -> int:
        return 1 if self.mode == 'list' else shelf_columns(self.shelf_width())[0]

    def fit(self) -> None:
        if self.mode == 'list':
            size = QSize(max(240, self.shelf_width()), ROW_HEIGHT + ROW_GAP)
        else:
            _columns, cell = shelf_columns(self.shelf_width())
            size = QSize(cell, card_height(cell - GAP) + LIP + GAP)
        if size != self.gridSize():
            self.setGridSize(size)
            self.verticalScrollBar().setSingleStep(WHEEL_STEP)
            self._warm.start()

    def set_mode(self, mode: str) -> None:
        mode = 'list' if mode == 'list' else 'card'
        if mode == self.mode:
            return
        self.mode = mode
        self.setFlow(QListView.Flow.TopToBottom if mode == 'list' else QListView.Flow.LeftToRight)
        self.setWrapping(mode != 'list')
        self.fit()
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def cover_size(self) -> QSize:
        if self.mode == 'list':
            return QSize(ROW_COVER)
        width = self.gridSize().width() - GAP - 2 * PAD
        return QSize(width, round(width * 9 / 16))

    def cover_rect(self, path: str) -> QRect:
        """Where the project's picture is on screen (global), empty when it is scrolled out of view."""
        row = self.shelf.row_of(path)
        if row < 0 or not self.isVisible():
            return QRect()
        cell = self.visualRect(self.shelf.index(row))
        size = self.cover_size()
        if self.mode == 'list':
            left = cell.x() + GAP // 2 + 6 + (36 if self.manage else 0)
            rect = QRect(left, cell.y() + (ROW_HEIGHT - LIP - size.height()) // 2, size.width(), size.height())
        else:
            rect = QRect(cell.x() + GAP // 2 + PAD, cell.y() + GAP // 2 + PAD, size.width(), size.height())
        rect = rect.intersected(self.viewport().rect())
        if rect.isEmpty():
            return QRect()
        return QRect(self.viewport().mapToGlobal(rect.topLeft()), rect.size())

    def card_at(self, point: QPoint) -> QModelIndex:
        """The project whose card (not the gap round it) is under ``point``."""
        index = self.indexAt(point)
        if not index.isValid():
            return index
        cell = self.visualRect(index)
        if self.mode == 'list':
            card = QRect(cell.x() + GAP // 2, cell.y(), cell.width() - GAP, ROW_HEIGHT)
        else:
            card = QRect(cell.x() + GAP // 2, cell.y() + GAP // 2, cell.width() - GAP, cell.height() - GAP)
        return index if card.contains(point) else QModelIndex()

    # -- covers ahead of the eye
    def warm_covers(self) -> None:
        """Ask for the pictures of the rows around the view, so they are there before they are scrolled to."""
        count = self.shelf.rowCount()
        grid = self.gridSize()
        if not count or grid.height() <= 0 or not self.isVisible():
            return
        per_row = self.columns()
        top, tall = self.verticalScrollBar().value(), max(1, self.viewport().height())
        first = max(0, (top - tall) // grid.height()) * per_row
        last = min(count, ((top + 3 * tall) // grid.height() + 1) * per_row)
        size, radius = self.cover_size(), (7 if self.mode == 'list' else COVER_RADIUS)
        ratio = self.devicePixelRatioF()
        for row in range(first, last):
            self.shelf.cover(row, size, radius, ratio)

    # -- choosing
    def shown(self) -> list[dict]:
        """What the shelf says about each project, in order: its path, the name on the card and the state
        tag (``status`` the words, ``key`` ready / offline / missing / checking). For checks and audits:
        the cards are painted, so there are no labels to read."""
        model = self.shelf
        out = []
        for row in range(model.rowCount()):
            record = model.record(row)
            text, key = model.status_of(record)
            out.append(dict(path=model.path(row), name=model.name(record), status=text, key=key))
        return out

    def choice(self) -> str:
        return self.shelf.path(self.currentIndex().row()) if self.currentIndex().isValid() else ''

    def choose(self, path: str, *, reveal: bool = False) -> bool:
        row = self.shelf.row_of(path)
        if row < 0:
            return False
        index = self.shelf.index(row)
        if self.currentIndex() != index:
            self.setCurrentIndex(index)
        if reveal:
            self.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        return True

    def _choice(self, current, _previous) -> None:
        self.choice_changed.emit(self.shelf.path(current.row()) if current.isValid() else '')

    def _after_reset(self) -> None:
        self._pressed = -1
        self.itemDelegate().forget()
        self._warm.start()

    def _card_changed(self, row: int) -> None:
        """Draw one card again (all of them for -1): only its own place on screen is repainted."""
        if row < 0:
            self.itemDelegate().forget()
            self.viewport().update()
            return
        self.itemDelegate().forget(self.shelf.path(row))
        place = self.visualRect(self.shelf.index(row))
        if place.intersects(self.viewport().rect()):
            self.viewport().update(place)

    def set_picked(self, picked: set, manage: bool) -> None:
        self.picked = picked
        if self.manage != bool(manage):
            self.manage = bool(manage)
        self.viewport().update()

    def _toggle(self, index) -> None:
        """Ask for a project's tick to be turned; the page keeps the set and gives it back (``set_picked``)."""
        path = self.shelf.path(index.row())
        self.pick_toggled.emit(path, path not in self.picked)
        self.update(index)

    # -- events
    def paintEvent(self, event):
        cards = self.itemDelegate()
        cards.shared = cards.frame()
        try:
            painter = QPainter(self.viewport())
            painter.fillRect(event.rect(), QColor(cards.shared[0].ground))
            painter.end()
            super().paintEvent(event)
        finally:
            cards.shared = None

    def mousePressEvent(self, event):
        index = self.card_at(event.position().toPoint())
        self._pressed = index.row() if index.isValid() and event.button() == Qt.MouseButton.LeftButton else -1
        if not index.isValid():
            event.accept()      # the ground between cards chooses nothing
            return
        if self.manage and event.button() == Qt.MouseButton.LeftButton:
            self._toggle(index)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        index = self.card_at(event.position().toPoint())
        pressed, self._pressed = self._pressed, -1
        super().mouseReleaseEvent(event)
        if (self.click_opens and not self.manage and event.button() == Qt.MouseButton.LeftButton
                and index.isValid() and index.row() == pressed):
            self.open_requested.emit(self.shelf.path(index.row()))

    def mouseDoubleClickEvent(self, event):
        index = self.card_at(event.position().toPoint())
        if index.isValid() and event.button() == Qt.MouseButton.LeftButton:
            if self.manage:
                self._toggle(index)
            elif not self.click_opens:      # with ``click_opens`` the first click has opened it already
                self.open_requested.emit(self.shelf.path(index.row()))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        over = self.card_at(event.position().toPoint()).isValid()
        shape = Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor
        if self.viewport().cursor().shape() != shape:
            self.viewport().setCursor(shape)
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if index.isValid() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.manage:
            self.open_requested.emit(self.shelf.path(index.row()))
            event.accept()
            return
        if index.isValid() and event.key() == Qt.Key.Key_Space and self.manage:
            self._toggle(index)
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        index = self.card_at(event.pos())
        if not index.isValid():
            return
        if not self.manage:
            self.setCurrentIndex(index)
        self.menu_requested.emit(self.shelf.path(index.row()), event.globalPos())
        event.accept()
