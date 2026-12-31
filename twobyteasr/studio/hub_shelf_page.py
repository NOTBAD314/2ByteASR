"""The project library page round the shelf: the column of filters, the tray of cards, the chosen project (2026-12-20).

Draft 二「书架」, picked by the user on 2026-12-20. Three framed trays side by side:

- left, what to look at: 新建 / 导入, the filters with their counts, the projects grouped by the material
  they were made from, 兔白's note about empty projects, where projects are kept;
- middle, the shelf (``hub_shelf.ShelfView``) under its search, order, view and 管理 controls;
- right, the chosen project: its picture, name, four facts, 继续编辑, and the other projects of the same
  material.

Everything here is drawn from ``design.tray_colours``, so it follows the theme without a style sheet of
its own; only the search field, the order box and the view switch are ordinary controls (``shelf_qss``).
"""
from __future__ import annotations

from pathlib import PureWindowsPath

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout,
                               QLineEdit, QSizePolicy, QVBoxLayout, QWidget)

from ..design.tray_colours import tray_colours
from ..design.typography import MONO_FONT_FAMILIES, heavy_font
from ..i18n import bind_text, tr, user_text
from .hub_shelf import GAP, LIP, ShelfView, group_key, material_name, shape_cover
from .studio_helpers import _library_duration

TRAY_RADIUS = 20
PLATE_RADIUS = 13
SIDE_WIDTH = 240
DETAIL_WIDTH = 384
DETAIL_FROM = 1180       # the page is at least this wide when the details show; under it a click opens
SAME_ROW = 56


def _font(pixels: int, *, heavy: bool = False, mono: bool = False) -> QFont:
    font = QFont(QApplication.font())
    if mono:
        font.setFamilies(list(MONO_FONT_FAMILIES))
    if heavy:
        heavy_font(font)
    font.setPixelSize(pixels)
    return font


def _glyph(painter, name: str, colour: str, box: QRect) -> None:
    from ..design.themed_icons import colored_icon
    colored_icon(name, colour).paint(painter, box)


class Tray(QFrame):
    """A framed floor one step darker than the window; cards and controls lie on it."""

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(colours.ground))
        painter.setPen(QPen(QColor(colours.tray_line), 1))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), TRAY_RADIUS, TRAY_RADIUS)


class Plate(QFrame):
    """A card on a tray: lighter than the floor, a fine edge, a darker lower edge."""

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(0, 0, 0, -LIP)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours.lip))
        painter.drawRoundedRect(body.translated(0, LIP), PLATE_RADIUS, PLATE_RADIUS)
        painter.setBrush(QColor(colours.card))
        painter.setPen(QPen(QColor(colours.card_line), 1))
        painter.drawRoundedRect(body.adjusted(.5, .5, -.5, -.5), PLATE_RADIUS - .5, PLATE_RADIUS - .5)


class LipButton(QAbstractButton):
    """A button with thickness: its face stands on a darker lower edge and sinks onto it when pressed.

    ``kind``: ``primary`` (the accent), ``plain``, or ``link`` (words in the accent, no face). A checked
    button shows the accent like a primary one.
    """

    SIZES = {'lg': (50, 16, 14, 20), 'md': (40, 14, 12, 14), 'sm': (32, 13, 10, 12)}   # height, text, corner, side padding

    def __init__(self, text: str = '', *, kind: str = 'plain', size: str = 'md', glyph: str = '', parent=None):
        super().__init__(parent)
        self.kind, self.size_key, self.glyph = kind, size, glyph
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        if text:
            bind_text(self, text)

    def setText(self, text):
        super().setText(text)
        self.updateGeometry()
        self.update()

    def _metrics(self):
        return self.SIZES[self.size_key]

    def sizeHint(self) -> QSize:
        height, pixels, _corner, side = self._metrics()
        if not self.text():
            return QSize(height, height + LIP)
        wide = QFontMetricsF(_font(pixels, heavy=True)).horizontalAdvance(self.text())
        if self.glyph:
            wide += pixels + 8
        return QSize(round(wide) + 2 * side, height + LIP)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event):
        colours = tray_colours()
        height, pixels, corner, _side = self._metrics()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        down = self.isDown()
        hover = self.underMouse() and self.isEnabled()
        strong = self.kind == 'primary' or (self.isCheckable() and self.isChecked())
        face = QRectF(0, LIP if down else 0, self.width(), height)
        ink = colours.on_accent if strong else colours.ink
        if self.kind == 'link':
            ink = colours.accent_text
            if hover or down:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colours.accent_wash))
                painter.drawRoundedRect(face, corner, corner)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            if not down:
                painter.setBrush(QColor(colours.accent_deep if strong else colours.lip))
                painter.drawRoundedRect(face.translated(0, LIP), corner, corner)
            from ..design.ui_theme import blend_hex
            fill = colours.accent if strong else colours.button
            if hover and not down:
                fill = blend_hex(fill, '#ffffff' if strong else colours.accent, .10 if strong else .07)
            painter.setBrush(QColor(fill))
            edge = colours.accent_deep if strong else colours.accent if hover else colours.button_line
            painter.setPen(QPen(QColor(edge), 1.5))
            painter.drawRoundedRect(face.adjusted(.75, .75, -.75, -.75), corner - .75, corner - .75)
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus and not self.underMouse():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colours.accent), 2, Qt.PenStyle.DotLine))
            painter.drawRoundedRect(face.adjusted(3, 3, -3, -3), max(2, corner - 3), max(2, corner - 3))
        font = _font(pixels, heavy=True)
        painter.setFont(font)
        text = self.text()
        text_wide = QFontMetricsF(font).horizontalAdvance(text) if text else 0
        icon = pixels if self.glyph else 0
        total = text_wide + icon + (8 if icon and text else 0)
        x = face.center().x() - total / 2
        if icon:
            _glyph(painter, self.glyph, ink, QRect(round(x), round(face.center().y() - icon / 2), icon, icon))
            x += icon + 8
        if text:
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(x, face.top(), text_wide + 2, face.height()),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)


class SegButton(QAbstractButton):
    """One side of the card / list switch: a sign that fills with the accent when it is the one in force."""

    def __init__(self, glyph: str, parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setFixedSize(38, 32)

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        if on or self.underMouse() or self.hasFocus():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colours.accent if on else colours.accent_wash))
            painter.drawRoundedRect(QRectF(self.rect()), 9, 9)
        _glyph(painter, self.glyph, colours.on_accent if on else colours.ink_soft,
               QRect(self.width() // 2 - 7, self.height() // 2 - 7, 14, 14))


class SegFrame(QFrame):
    """The frame round the switch: a button's face and lower edge, holding the two signs."""

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        face = QRectF(self.rect()).adjusted(0, 0, 0, -LIP)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours.lip))
        painter.drawRoundedRect(face.translated(0, LIP), 12, 12)
        painter.setBrush(QColor(colours.button))
        painter.setPen(QPen(QColor(colours.button_line), 1.5))
        painter.drawRoundedRect(face.adjusted(.75, .75, -.75, -.75), 11.25, 11.25)


class NavRow(QAbstractButton):
    """One line of the left column: a sign, what it shows and how many. The chosen one is filled."""

    def __init__(self, key: str, glyph: str, text: str = '', parent=None):
        super().__init__(parent)
        self.key, self.glyph, self.count = key, glyph, 0
        self.plain = False       # a name from the user's files, not application copy
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if text:
            bind_text(self, text)

    def set_count(self, count: int) -> None:
        if count != self.count:
            self.count = int(count)
            self.update()

    FACE = 36

    def sizeHint(self) -> QSize:
        return QSize(160, self.FACE + LIP)

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        face = QRectF(0, 0, self.width(), self.FACE)
        on = self.isChecked()
        painter.setPen(Qt.PenStyle.NoPen)
        if on:
            painter.setBrush(QColor(colours.accent_deep))
            painter.drawRoundedRect(face.translated(0, LIP), 11, 11)
            painter.setBrush(QColor(colours.accent))
            painter.drawRoundedRect(face, 11, 11)
        elif self.underMouse() or self.hasFocus():
            painter.setBrush(QColor(colours.card))
            painter.setPen(QPen(QColor(colours.card_line), 1))
            painter.drawRoundedRect(face.adjusted(.5, .5, -.5, -.5), 10.5, 10.5)
        ink = colours.on_accent if on else colours.ink_soft
        quiet = colours.on_accent if on else colours.ink_mute
        _glyph(painter, self.glyph, quiet, QRect(11, self.FACE // 2 - 7, 14, 14))
        number = str(self.count)
        mono = _font(12, mono=True)
        painter.setFont(mono)
        painter.setPen(QColor(quiet))
        painter.drawText(face.adjusted(0, 0, -11, 0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), number)
        room = face.width() - 35 - 11 - QFontMetricsF(mono).horizontalAdvance(number) - 8
        font = _font(14, heavy=True)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(QRectF(35, 0, room, self.FACE), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, room))


class FactGrid(QWidget):
    """Four facts of the chosen project, two by two, each a value over what it is."""

    CELL = 58

    def __init__(self, parent=None):
        super().__init__(parent)
        self.facts: list[tuple[str, str, str]] = []     # (value, what it is, tone: text / num / ok / warn / bad / quiet)
        self.setFixedHeight(2 * self.CELL + 1)

    def set_facts(self, facts) -> None:
        facts = list(facts)
        if facts != self.facts:
            self.facts = facts
            self.setAccessibleDescription(self.text())      # painted: say it for a screen reader too
            self.update()

    def text(self) -> str:
        """The facts in one line, 「128 条字幕 · 02:48:17 时长 · …」."""
        return ' · '.join(f'{value} {what}' for value, what, _tone in self.facts)

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        half = self.width() / 2
        painter.setPen(QPen(QColor(colours.line), 1))
        for y in (0.5, self.CELL + .5, 2 * self.CELL + .5):
            painter.drawLine(QPoint(0, int(y)), QPoint(self.width(), int(y)))
        painter.drawLine(QPoint(int(half), 0), QPoint(int(half), 2 * self.CELL))
        caption = _font(12)
        for place, (value, what, tone) in enumerate(self.facts[:4]):
            left = (place % 2) * half + (16 if place % 2 else 4)
            top = (place // 2) * self.CELL
            width = half - (20 if place % 2 else 12)
            ink = {'ok': colours.ok, 'warn': colours.warn, 'bad': colours.bad, 'quiet': colours.ink_mute}.get(tone, colours.ink)
            x = left
            sign = {'ok': 'fa5s.check-circle', 'warn': 'fa5s.exclamation-circle', 'bad': 'fa5s.times-circle'}.get(tone)
            if sign:
                _glyph(painter, sign, ink, QRect(round(x), top + 13, 16, 16))
                x += 22
            font = _font(17, mono=True) if tone == 'num' else _font(18 if tone in ('text', 'num') else 16, heavy=True)
            painter.setFont(font)
            painter.setPen(QColor(ink))
            room = left + width - x
            painter.drawText(QRectF(x, top + 8, room, 26), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                             QFontMetricsF(font).elidedText(value, Qt.TextElideMode.ElideRight, room))
            painter.setFont(caption)
            painter.setPen(QColor(colours.ink_mute))
            painter.drawText(QRectF(left, top + 33, width, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), what)


class SameRow(QAbstractButton):
    """Another project of the same material, in the details: its picture, name, captions and last edit."""

    COVER = QSize(72, 40)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = ''
        self.name = self.edited = ''
        self.cues = 0
        self.picture = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFixedHeight(SAME_ROW)

    def show_project(self, path: str, name: str, cues: int, edited: str) -> None:
        if path != self.path:
            self.picture = None
        self.path, self.name, self.cues, self.edited = path, name, int(cues), edited
        self.setAccessibleName(name)
        self.update()

    def setPixmap(self, pixmap: QPixmap) -> None:      # the cover worker's label contract
        self._project_cover = None
        if not pixmap.isNull():
            self.picture = shape_cover(pixmap, self.COVER.width(), self.COVER.height(), 6, self.devicePixelRatioF())
            self.update()

    def paintEvent(self, _event):
        colours = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(colours.line), 1))
        painter.drawLine(0, 0, self.width(), 0)
        cover = QRectF(0, (SAME_ROW - self.COVER.height()) / 2, self.COVER.width(), self.COVER.height())
        if self.picture is not None:
            painter.drawPixmap(cover.topLeft(), self.picture)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colours.well))
            painter.drawRoundedRect(cover, 6, 6)
            _glyph(painter, 'fa5s.film', colours.ink_mute, QRect(round(cover.center().x() - 7), round(cover.center().y() - 7), 14, 14))
        left = cover.right() + 11
        room = self.width() - left
        font = _font(13, heavy=True)
        painter.setFont(font)
        painter.setPen(QColor(colours.accent_text if self.underMouse() else colours.ink))
        painter.drawText(QRectF(left, 9, room, 20), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         QFontMetricsF(font).elidedText(self.name, Qt.TextElideMode.ElideRight, room))
        small = _font(12)
        painter.setFont(small)
        painter.setPen(QColor(colours.ink_mute))
        text = tr('{count} 条字幕', count=self.cues)
        painter.drawText(QRectF(left, 29, room, 18), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), text)
        if self.edited:
            painter.setFont(_font(12, mono=True))
            painter.drawText(QRectF(left + QFontMetricsF(small).horizontalAdvance(text) + 12, 29, room, 18),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.edited)


class _Head(QLabel):
    """兔白's own head (the app's art), ``height`` tall."""

    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self._tall = height
        self.setFixedHeight(height)
        self._load()

    def _load(self):
        from ..design.bunny_mascot import bunny_head_pixmap
        picture = bunny_head_pixmap(self._tall, self.devicePixelRatioF())
        if not picture.isNull():
            self.setPixmap(picture)
            self.setFixedWidth(round(picture.deviceIndependentSize().width()))


GROUPS_MOST = 8


class ShelfSidebar(Tray):
    """The left column. ``filter_chosen`` carries ``all`` / ``recent`` / ``cues`` / ``empty`` / ``other`` /
    ``none`` or a group's key."""

    filter_chosen = Signal(str)
    room_changed = Signal()             # a different number of material groups fits now

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shelfSide')
        self.setFixedWidth(SIDE_WIDTH)
        self.current = 'all'
        layout = self.column = QVBoxLayout(self)
        layout.setContentsMargins(12, 14, 12, 12)
        layout.setSpacing(4)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        self.brand_box = QFrame()
        brand = QHBoxLayout(self.brand_box)
        brand.setContentsMargins(2, 0, 0, 4)
        brand.setSpacing(10)
        brand.addWidget(_Head(62))
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addStretch(1)
        self.brand = bind_text(QLabel(), '工程库')
        self.brand.setObjectName('shelfBrand')
        words.addWidget(self.brand)
        self.brand_meta = QLabel()
        self.brand_meta.setObjectName('shelfBrandMeta')
        words.addWidget(self.brand_meta)
        words.addStretch(1)
        brand.addLayout(words, 1)
        layout.addWidget(self.brand_box)

        self.new_button = LipButton('新建工程', kind='primary', size='lg', glyph='fa5s.plus')
        self.new_button.setObjectName('hubPrimary')
        self.new_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.new_button)
        self.import_button = LipButton('导入工程', glyph='fa5s.folder-open')
        self.import_button.setObjectName('hubToolbarButton')
        self.import_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.import_button)

        self.rows: dict[str, NavRow] = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.look_title = self._section('看哪些')
        layout.addWidget(self.look_title)
        for key, glyph, text in (('all', 'fa5s.th-large', '全部工程'), ('recent', 'fa5s.history', '最近七天'),
                                 ('cues', 'fa5s.closed-captioning', '有字幕'), ('empty', 'fa5s.inbox', '空工程')):
            layout.addWidget(self._row(key, glyph, text))
        self.material_title = self._section('按素材')
        layout.addWidget(self.material_title)
        self.material_box = QWidget()
        self.material_rows = QVBoxLayout(self.material_box)
        self.material_rows.setContentsMargins(0, 0, 0, 0)
        self.material_rows.setSpacing(4)
        layout.addWidget(self.material_box)
        self.material_keys: list[str] = []
        layout.addStretch(1)

        self.note = Plate()
        note = QVBoxLayout(self.note)
        note.setContentsMargins(10, 10, 10, 12 + LIP)
        note.setSpacing(8)
        said = QHBoxLayout()
        said.setSpacing(8)
        said.addWidget(_Head(48), 0, Qt.AlignmentFlag.AlignTop)
        self.note_text = QLabel()
        self.note_text.setObjectName('shelfNote')
        self.note_text.setWordWrap(True)
        said.addWidget(self.note_text, 1)
        note.addLayout(said)
        self.note_button = LipButton('挑出空工程', size='sm')
        self.note_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        note.addWidget(self.note_button)
        layout.addWidget(self.note)

        self.path_box = QWidget()
        path = QVBoxLayout(self.path_box)
        path.setContentsMargins(10, 2, 10, 0)
        path.setSpacing(0)
        caption = bind_text(QLabel(), '工程放在')
        caption.setObjectName('shelfPathCaption')
        path.addWidget(caption)
        self.path_label = user_text(QLabel())
        self.path_label.setObjectName('shelfPath')
        path.addWidget(self.path_label)
        layout.addWidget(self.path_box)
        self.settings_button = LipButton('工程库设置', glyph='fa5s.cog')
        self.settings_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.settings_button)
        self.rows['all'].setChecked(True)
        self._empties = 0
        self._room = 0

    @staticmethod
    def _section(text: str) -> QLabel:
        label = bind_text(QLabel(), text)
        label.setObjectName('shelfSection')
        label.setContentsMargins(10, 8, 0, 0)
        return label

    def _row(self, key: str, glyph: str, text: str = '') -> NavRow:
        row = NavRow(key, glyph, text)
        self.rows[key] = row
        self.group.addButton(row)
        row.clicked.connect(lambda _checked=False, chosen=key: self._pick(chosen))
        return row

    def _pick(self, key: str) -> None:
        self.current = key
        self.filter_chosen.emit(key)

    def set_path(self, root: str) -> None:
        text = str(root or '')
        metrics = QFontMetricsF(_font(12, mono=True))
        self.path_label.setText(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, SIDE_WIDTH - 48))
        self.path_label.setToolTip(text)

    def set_summary(self, summary: dict, current: str) -> str:
        """Show the counts and the material groups. Returns the filter in force: ``current``, or ``all``
        when the group it named is gone."""
        bind_text(self.brand_meta, '{count} 个工程', count=int(summary.get('all', 0)))
        for key in ('all', 'recent', 'cues', 'empty'):
            self.rows[key].set_count(int(summary.get(key, 0)))
        groups = list(summary.get('groups') or [])
        counts = summary.get('counts') or {}
        if current.startswith('group:') and current not in {key for key, _name, _count in groups} and current in counts:
            groups.append((current, counts[current][0], counts[current][1]))    # opened from the details
        wanted = [(key, 'fa5s.film', name, count, True) for key, name, count in groups]
        if int(summary.get('other', 0)) and groups:
            wanted.append(('other', 'fa5s.film', '其他素材', int(summary['other']), False))
        if int(summary.get('none', 0)):
            wanted.append(('none', 'fa5s.unlink', '没有素材', int(summary['none']), False))
        keys = [item[0] for item in wanted]
        if keys != self.material_keys:
            for key in self.material_keys:
                row = self.rows.pop(key, None)
                if row is not None:
                    self.group.removeButton(row)
                    row.hide()
                    row.deleteLater()
            self.material_keys = keys
            for key, glyph, _name, _count, _plain in wanted:
                self.material_rows.addWidget(self._row(key, glyph))
        for key, _glyph_name, name, count, plain in wanted:
            row = self.rows[key]
            row.plain = plain
            if plain:
                if row.text() != name:
                    user_text(row).setText(name)
                    row.setToolTip(name)
            else:
                bind_text(row, name)
            row.set_count(count)
        self.material_title.setVisible(bool(wanted))
        self.material_box.setVisible(bool(wanted))
        if current not in self.rows:
            current = 'all'
        self.current = current
        self.rows[current].setChecked(True)
        self._empties = int(summary.get('empty', 0))
        if self._empties:
            bind_text(self.note_text, '有 {count} 个空工程：0 条字幕，也没有素材。', count=self._empties)
        self._fit()
        self._room = self.group_room()
        return current

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
        room = self.group_room()
        if room != self._room:
            self._room = room
            self.room_changed.emit()

    def group_room(self) -> int:
        """How many material groups there is room to name with everything else showing: two at least, eight
        at most. A tall window names more of them instead of leaving the column empty."""
        shown = [self.brand_box, self.new_button, self.import_button, self.look_title,
                 *(self.rows[key] for key in ('all', 'recent', 'cues', 'empty')), self.settings_button,
                 self.path_box, self.material_title]
        if self._empties:
            shown.append(self.note)
        row = NavRow.FACE + LIP + self.material_rows.spacing()
        base = sum(widget.sizeHint().height() for widget in shown) + 26 + self.column.spacing() * (len(shown) + 1)
        return max(2, min(GROUPS_MOST, (self.height() - base) // row - 2))     # 其他素材 and 没有素材 keep theirs

    def _fit(self) -> None:
        """Too short for everything: where projects are kept goes first, then material groups from the
        last one up until two are left, then 兔白's note, then the last groups. What is left never overlaps."""
        optional = [(self.note, bool(self._empties)), (self.path_box, True)]
        rows = [self.rows[key] for key in self.material_keys if key in self.rows]
        for widget, wanted in optional:
            widget.setVisible(wanted)
        for row in rows:
            row.setVisible(True)
        fixed = [self.brand_box, self.new_button, self.import_button, self.look_title,
                 *(self.rows[key] for key in ('all', 'recent', 'cues', 'empty')), self.settings_button]

        def needed() -> int:
            shown = list(fixed) + [widget for widget, _wanted in optional if not widget.isHidden()]
            live = [row for row in rows if not row.isHidden()]
            tall = sum(widget.sizeHint().height() for widget in shown) + 26 + self.column.spacing() * len(shown)
            if live:
                tall += self.material_title.sizeHint().height() + self.column.spacing() * 2
                tall += sum(row.sizeHint().height() for row in live) + self.material_rows.spacing() * (len(live) - 1)
            return tall

        for widget in [self.path_box, *reversed(rows[2:]), self.note, *reversed(rows[:2])]:
            if needed() <= self.height():
                break
            widget.setVisible(False)
        live = any(not row.isHidden() for row in rows)
        self.material_title.setVisible(live)
        self.material_box.setVisible(live)


class ShelfDetail(Tray):
    """The right column: the chosen project, and the other projects made from the same material."""

    project_chosen = Signal(str)        # one of the other projects was clicked
    group_wanted = Signal(str)          # 查看全部: the filter key of the material
    others_shown = Signal()             # the list of other projects changed: their pictures are wanted

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('shelfDetail')
        self.setFixedWidth(DETAIL_WIDTH)
        self.target = ''
        self.group_filter = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        self.card = Plate()
        self.card.setObjectName('shelfDetailCard')
        self.card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        card = QVBoxLayout(self.card)
        card.setContentsMargins(10, 10, 10, 10 + LIP)
        card.setSpacing(0)
        from ..cover.cover_label import CoverPreviewLabel
        self.cover_box = QFrame()
        self.cover_box.setObjectName('shelfDetailCoverBox')
        inner = QVBoxLayout(self.cover_box)
        inner.setContentsMargins(0, 0, 0, 0)
        self.cover = CoverPreviewLabel()
        self.cover.setObjectName('shelfDetailCover')
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.set_corner_radius(10)
        self.cover.set_fit_mode('contain')
        self.cover.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        inner.addWidget(self.cover)
        self.cover_box.setFixedHeight(round((DETAIL_WIDTH - 24 - 20) * 9 / 16))
        card.addWidget(self.cover_box)
        card.addSpacing(10)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        self.name_label = user_text(QLabel())
        self.name_label.setObjectName('shelfDetailName')
        self.name_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.name_label.setMinimumHeight(34)
        name_row.addWidget(self.name_label, 1)
        self.rename_button = LipButton(size='sm', glyph='fa5s.pen')
        bind_text(self.rename_button, '重命名', property='toolTip')
        self.rename_button.setAccessibleName(tr('重命名'))
        name_row.addWidget(self.rename_button, 0, Qt.AlignmentFlag.AlignVCenter)
        card.addLayout(name_row)
        self.source_label = user_text(QLabel())
        self.source_label.setObjectName('shelfDetailSource')
        self.source_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        card.addWidget(self.source_label)
        card.addSpacing(10)
        self.facts = FactGrid()
        card.addWidget(self.facts)
        card.addSpacing(12)
        self.continue_button = LipButton('继续编辑', kind='primary', size='lg', glyph='fa5s.play')
        self.continue_button.setObjectName('hubPrimary')
        self.continue_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        card.addWidget(self.continue_button)
        card.addSpacing(8)
        more = QHBoxLayout()
        more.setSpacing(8)
        self.folder_button = LipButton('打开文件夹', glyph='fa5s.folder-open')
        self.details_button = LipButton('工程详情', glyph='fa5s.info-circle')
        self.details_button.setObjectName('hubSecondary')
        for button in (self.folder_button, self.details_button):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            more.addWidget(button, 1)
        self.more_button = LipButton(glyph='fa5s.ellipsis-h')
        bind_text(self.more_button, '更多操作', property='toolTip')
        self.more_button.setAccessibleName(tr('更多操作'))
        more.addWidget(self.more_button)
        card.addLayout(more)
        layout.addWidget(self.card)

        self.same_card = Plate()
        self.same_card.setObjectName('shelfSameCard')
        same = self.same_column = QVBoxLayout(self.same_card)
        same.setContentsMargins(12, 12, 12, 4 + LIP)
        same.setSpacing(0)
        heading = QHBoxLayout()
        heading.setSpacing(8)
        self.same_title = QLabel()
        self.same_title.setObjectName('shelfHeading')
        self.same_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        heading.addWidget(self.same_title, 1)
        self.same_count = QLabel()
        self.same_count.setObjectName('shelfHeadingCount')
        heading.addWidget(self.same_count)
        same.addLayout(heading)
        same.addSpacing(10)
        self.same_rows: list[SameRow] = []
        for _ in range(8):
            row = SameRow()
            row.clicked.connect(lambda _checked=False, item=row: self.project_chosen.emit(item.path))
            row.hide()
            self.same_rows.append(row)
            same.addWidget(row)
        same.addStretch(1)
        self.all_button = LipButton(kind='link', size='md')
        self.all_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.all_button.clicked.connect(lambda: self.group_wanted.emit(self.group_filter))
        same.addWidget(self.all_button)
        layout.addWidget(self.same_card, 1)
        self._others: list[tuple] = []
        self._total = 0

    def rows_that_fit(self) -> int:
        """Rows of other projects that fit; 查看全部 takes its line only when there are more than that."""
        # From the column, not from what the card has now: that may have been squeezed by rows about to go,
        # and the project's name then lay over its picture until the next change.
        room = self.height() - 24 - 12 - self.card.sizeHint().height() - 12 - 4 - LIP - 26 - 10
        fit = max(1, min(len(self.same_rows), room // SAME_ROW))
        if self.group_filter and self._total > fit:
            fit = max(1, min(len(self.same_rows), (room - self.all_button.sizeHint().height()) // SAME_ROW))
        return fit

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._lay_others()

    def show_project(self, target: str, name: str, source: str, facts, *, enabled: bool) -> None:
        self.target = target
        self.name_label.setText(QFontMetricsF(self.name_label.font()).elidedText(
            name, Qt.TextElideMode.ElideRight, max(60, DETAIL_WIDTH - 24 - 20 - 44)))
        self.name_label.setToolTip(name)
        shown = PureWindowsPath(source).name if source else ''
        self.source_label.setText(QFontMetricsF(self.source_label.font()).elidedText(
            shown or tr('没有素材'), Qt.TextElideMode.ElideMiddle, DETAIL_WIDTH - 24 - 20 - 4))
        self.source_label.setToolTip(source)
        self.facts.set_facts(facts)
        for button in (self.continue_button, self.folder_button, self.details_button, self.more_button, self.rename_button):
            button.setEnabled(enabled)

    def show_others(self, title_source: str, title_arguments: dict, others, total: int, group_filter: str) -> None:
        """``others``: ``[(path, name, cues, edited, record)]``, the nearest first. ``total`` is how many there
        are in all; 查看全部 shows when not all of them fit."""
        bind_text(self.same_title, title_source, **title_arguments)
        self.same_count.setText(str(total) if total else '')
        self.group_filter = group_filter
        self._others = list(others)
        self._total = int(total)
        self._lay_others()

    def _lay_others(self) -> None:
        fit = self.rows_that_fit()
        shown = self._others[:fit]
        for place, row in enumerate(self.same_rows):
            if place < len(shown):
                path, name, cues, edited, _record = shown[place]
                row.show_project(path, name, cues, edited)
                row.show()
            else:
                row.hide()
        total = self._total
        more = bool(self.group_filter) and total > len(shown)
        self.all_button.setVisible(more)
        if more:
            bind_text(self.all_button, '查看全部 {count} 个 ›', count=total)
        self.same_card.setVisible(bool(self._others))
        if shown:
            self.others_shown.emit()

    def shown_others(self):
        """(row widget, record) of the other projects now visible, for their pictures."""
        fit = self.rows_that_fit()
        return [(self.same_rows[place], item[4]) for place, item in enumerate(self._others[:fit])]


class ShelfFrame(QFrame):
    """The library page. Under ``DETAIL_FROM`` wide the details go and a click on a card opens it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.detail = None
        self.view = None
        self.bar_right = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()

    def arrange(self) -> None:
        if self.detail is None or self.view is None:
            return
        roomy = self.width() >= DETAIL_FROM
        if self.detail.isHidden() == roomy:
            self.detail.setVisible(roomy)
        self.view.shows_choice = roomy
        self.view.click_opens = not roomy
        if self.bar_right is not None:
            # The controls end where the cards end: the view keeps a gutter for its scroll bar.
            gutter = self.view.gutter()
            margins = self.bar_right.contentsMargins()
            if margins.right() != GAP // 2 + gutter:
                self.bar_right.setContentsMargins(margins.left(), margins.top(), GAP // 2 + gutter, margins.bottom())


def build_steps(page, host, slice_, icon):
    """Create the library page on ``page`` (a generator: it yields between pieces, like the rest of the
    workspace). ``host`` is the parent of the page's layers, ``icon`` the workspace's icon maker.

    The names other code reaches for stay: ``studio_empty``, ``project_library_scroll`` (now the shelf),
    ``project_search``, ``project_sort``, the view and 管理 controls, ``hub_loading_label``,
    ``project_library_empty``, ``project_import_button``, ``project_new_button`` and the ``resume_*`` ones
    that the old "最近编辑" banner had, which now belong to the details on the right.
    """
    from ..design.studio_theme import StudioComboBox
    from ..design.themed_icons import install_themed_icon

    page.studio_empty = frame = ShelfFrame(host)
    frame.setObjectName('studioEmptyState')
    row = QHBoxLayout(frame)
    row.setContentsMargins(16, 14, 16, 16)
    row.setSpacing(12)
    yield from slice_.checkpoint()

    side = page.shelf_sidebar = ShelfSidebar()
    row.addWidget(side)
    page.project_library_header = side.brand_box
    page.project_library_brand = side.brand
    page.project_library_brand_meta = side.brand_meta
    page.project_new_button = side.new_button
    page.project_import_button = side.import_button
    side.new_button.clicked.connect(page._create_blank_studio)
    side.import_button.clicked.connect(page.open_project_dialog)
    side.settings_button.clicked.connect(page._show_hub_preferences)
    side.filter_chosen.connect(page._set_shelf_filter)
    side.room_changed.connect(page._shelf_room_changed)
    side.note_button.clicked.connect(page._shelf_pick_empties)
    yield from slice_.checkpoint()

    tray = page.shelf_tray = Tray()
    tray.setObjectName('shelfTray')
    middle = QVBoxLayout(tray)
    middle.setContentsMargins(GAP // 2, GAP, GAP // 2, GAP // 2)
    middle.setSpacing(GAP // 2)
    bar_box = QWidget()
    bar = QHBoxLayout(bar_box)
    bar.setContentsMargins(GAP // 2, 0, GAP // 2, 0)
    bar.setSpacing(10)
    frame.bar_right = bar
    page.project_search = QLineEdit()
    page.project_search.setObjectName('projectLibrarySearch')
    bind_text(page.project_search, '搜索工程名、素材名…', property='placeholderText')
    page.project_search.setClearButtonEnabled(True)
    page.project_search.setMinimumHeight(40)
    search_action = page.project_search.addAction(icon('fa5s.search'), QLineEdit.ActionPosition.LeadingPosition)
    install_themed_icon(search_action, 'fa5s.search', 'muted')
    page.project_search.textChanged.connect(lambda _text: page._refresh_studio_empty_state())
    bar.addWidget(page.project_search, 1)
    from PySide6.QtWidgets import QPushButton
    page.library_find_recordings = QPushButton("跨工程搜索")
    page.library_find_recordings.setObjectName("libraryFindRecordings")
    def find_recordings():
        from .recording_find_studio import show_search
        show_search(page, page.project_search)
    page.library_find_recordings.clicked.connect(find_recordings)
    bar.addWidget(page.library_find_recordings)
    yield from slice_.checkpoint()
    page.project_sort = StudioComboBox()
    page.project_sort.setObjectName('projectSort')
    page.project_sort.setMinimumHeight(40)
    page.project_sort.setMinimumWidth(138)
    page.project_sort.addItem('最近使用', 'recent')
    page.project_sort.addItem('最近创建', 'created')
    page.project_sort.addItem('名称', 'name')
    page.project_sort.currentIndexChanged.connect(lambda _index: page._refresh_studio_empty_state())
    bar.addWidget(page.project_sort)
    yield from slice_.checkpoint()
    page.project_view_group = QButtonGroup(page)
    page.project_view_group.setExclusive(True)
    switcher = page.project_view_switcher = SegFrame()
    switcher.setObjectName('shelfViewSwitch')
    switcher.setFixedHeight(40 + LIP)
    switch = QHBoxLayout(switcher)
    switch.setContentsMargins(4, 4, 4, 4 + LIP)
    switch.setSpacing(2)
    for name, glyph, tip, mode in (('project_card_view_button', 'fa5s.th-large', '卡片视图', 'card'),
                                   ('project_list_view_button', 'fa5s.list', '紧凑列表视图', 'list')):
        button = SegButton(glyph)
        button.setObjectName('shelfViewButton')
        bind_text(button, tip, property='toolTip')
        button.setAccessibleName(tr(tip))
        button.clicked.connect(lambda _checked=False, wanted=mode: page._set_project_library_view(wanted))
        page.project_view_group.addButton(button)
        switch.addWidget(button)
        setattr(page, name, button)
    page.project_card_view_button.setChecked(True)
    bar.addWidget(switcher)
    yield from slice_.checkpoint()
    page.project_manage_button = LipButton('管理', glyph='fa5s.tasks')
    page.project_manage_button.setObjectName('hubToolbarButton')
    page.project_manage_button.setCheckable(True)
    bind_text(page.project_manage_button, '批量选择工程，可一键清理空工程', property='toolTip')
    page.project_manage_button.clicked.connect(lambda checked=False: page._set_library_manage_mode(bool(checked)))
    bar.addWidget(page.project_manage_button)
    middle.addWidget(bar_box)
    yield from slice_.checkpoint()

    # 管理: shown only while projects are being ticked. Ticks are kept by project path, so the order,
    # the search and the filters stay live meanwhile.
    page.project_manage_bar = QWidget()
    manage_holder = QHBoxLayout(page.project_manage_bar)
    manage_holder.setContentsMargins(GAP // 2, 0, GAP // 2, 0)
    manage_frame = QFrame()
    manage_frame.setObjectName('libraryManageBar')
    manage = QHBoxLayout(manage_frame)
    manage.setContentsMargins(14, 6, 8, 6)
    manage.setSpacing(8)
    page.project_manage_count_label = QLabel('已选 0 项')
    page.project_manage_count_label.setObjectName('libraryManageCount')
    manage.addWidget(page.project_manage_count_label)
    manage.addStretch(1)
    page.project_select_empty_button = LipButton('选中空工程', size='sm')
    bind_text(page.project_select_empty_button, '选中 0 条字幕且无源媒体的工程', property='toolTip')
    page.project_select_empty_button.clicked.connect(lambda: page._library_select_empty_projects())
    manage.addWidget(page.project_select_empty_button)
    page.project_select_all_button = LipButton('全选', size='sm')
    page.project_select_all_button.clicked.connect(lambda: page._library_select_displayed(select_all=True))
    manage.addWidget(page.project_select_all_button)
    yield from slice_.checkpoint()
    page.project_delete_button = LipButton('删除所选', size='sm', glyph='fa5s.trash-alt')
    page.project_delete_button.setEnabled(False)
    page.project_delete_button.clicked.connect(lambda: page._delete_selected_library_projects())
    manage.addWidget(page.project_delete_button)
    page.project_manage_exit_button = LipButton('完成', kind='primary', size='sm')
    page.project_manage_exit_button.clicked.connect(lambda: page._set_library_manage_mode(False))
    manage.addWidget(page.project_manage_exit_button)
    page.project_manage_exit_button.hide()          # 管理 above reads 完成 while this bar shows: one way out
    page._library_manage_esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), page.project_manage_bar)
    page._library_manage_esc_shortcut.activated.connect(lambda: page._set_library_manage_mode(False))
    manage_holder.addWidget(manage_frame)
    page.project_manage_bar.hide()
    middle.addWidget(page.project_manage_bar)
    yield from slice_.checkpoint()

    page.hub_loading_label = QLabel()
    page.hub_loading_label.setObjectName('projectLibrarySubtitle')
    page.hub_loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page.hub_loading_label.hide()
    middle.addWidget(page.hub_loading_label)
    page.project_library_empty = QLabel('没有找到匹配的工程')
    page.project_library_empty.setObjectName('projectLibrarySubtitle')
    page.project_library_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
    page.project_library_empty.setMinimumHeight(120)
    page.project_library_empty.hide()
    middle.addWidget(page.project_library_empty)
    view = page.project_shelf = page.project_library_scroll = ShelfView()
    frame.view = view
    view.viewport().setObjectName('projectShelfViewport')
    middle.addWidget(view, 1)
    row.addWidget(tray, 1)
    yield from slice_.checkpoint()

    detail = page.shelf_detail = frame.detail = ShelfDetail()
    row.addWidget(detail)
    page.resume_hero = detail.card
    page.resume_preview = detail.cover_box
    page.resume_preview_image = detail.cover
    page.resume_title = detail.name_label
    page.resume_meta = detail.facts                 # its text() is the one-line summary the banner had
    page.resume_continue_button = detail.continue_button
    page.resume_details_button = detail.details_button
    yield from slice_.checkpoint()

    view.shelf.status_of = page._project_status
    view.shelf.cover_wanted = page._shelf_cover_wanted
    view.shelf.first_shown = page._shelf_first_shown
    view.edited_text = page._library_edited_time
    view.open_requested.connect(page._shelf_open)
    view.menu_requested.connect(page._shelf_menu)
    view.choice_changed.connect(page._shelf_chosen)
    view.pick_toggled.connect(page._set_library_item_selected)
    detail.continue_button.clicked.connect(lambda: page._shelf_open(detail.target, from_detail=True))
    detail.details_button.clicked.connect(lambda: page._shelf_action(detail.target, 'details'))
    detail.folder_button.clicked.connect(lambda: page._shelf_action(detail.target, 'reveal'))
    detail.rename_button.clicked.connect(lambda: page._shelf_action(detail.target, 'rename'))
    detail.more_button.clicked.connect(lambda: page._shelf_menu(detail.target, None))
    detail.project_chosen.connect(page._shelf_show_project)
    detail.group_wanted.connect(page._set_shelf_filter)
    detail.others_shown.connect(page._shelf_other_covers)
    # 兔白 hops between the page's cards: the two on the right are the ones that are widgets.
    page._hub_card_widgets = [detail.card, detail.same_card]
    frame.arrange()
