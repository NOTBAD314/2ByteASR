"""内容与术语 on the home page (2026-12-20): two switches and six tiles, one per content and its glossary.

User: the old section did not belong to the page, and its dropdown, chips and two buttons said little. A
tile is a content name with its glossary: a click uses it for this batch, another click puts it back. The
last tile opens a list with everything else, where a new name can be typed too.

The window keeps the facts (content name, chosen glossaries, switches); ``ContentTiles`` only shows them.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import (QAbstractButton, QFrame, QLabel, QLineEdit, QListWidget, QListWidgetItem, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..design.home_colours import home_colours, mix
from ..i18n import bind_text, tr
from .home_paint import (CARD_RADIUS, InkLabel, PlateFrame, body_font, columns, draw_glyph, paint_chosen, paint_focus)
from .ui_zoom import px

TILES = 6
LETTER_FROM = 138       # 100% px: a narrower tile gives its letter's place to the name


@dataclass(frozen=True)
class ContentEntry:
    """``count``: words in its glossary that count; None = not counted yet, -1 = it has no glossary."""
    identity: str
    name: str
    count: int | None = None
    chosen: bool = False


class _Tile(QAbstractButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("homeContentTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("pressMotion", False)
        self.setProperty("flexibleWidth", True)
        self.entry: ContentEntry | None = None      # None: the 别的内容 tile
        self.note, self.warns = "", False

    def show_entry(self, entry: ContentEntry | None, note: str, warns: bool = False) -> None:
        self.entry, self.note, self.warns = entry, note, warns
        name = entry.name if entry is not None else tr("别的内容")
        self.setText(name)
        self.setAccessibleName(f"{name} {note}")
        self.setToolTip(name)
        self.update()

    @property
    def chosen(self) -> bool:
        return self.entry is not None and self.entry.chosen

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(162), px(54))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        plate, rect, radius = home.calm, QRectF(self.rect()), px(CARD_RADIUS)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.chosen:
            paint_chosen(painter, rect, home.chosen, radius)
            ink, soft = home.chosen.ink, home.chosen_soft
            letter, letter_ink = (home.main.face, home.main.ink)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            face = mix(plate.cell, home.ink, 0.07) if self.underMouse() or self.isDown() else plate.cell
            painter.setBrush(QColor(face))
            painter.drawRoundedRect(rect, radius, radius)
            ink, soft = home.ink, plate.cell_soft
            letter = mix(plate.cell, home.ink, 0.1 if home.light else 0.12)
            letter_ink = plate.cell_soft
        scale = max(1.0, min(1.3, rect.height() / px(54), rect.width() / px(162)))
        body = rect.adjusted(0, 0, 0, -px(3)) if self.chosen else rect
        left = px(12 if rect.width() < px(150) else 16)
        if rect.width() >= px(LETTER_FROM):
            side = px(32) * scale
            square = QRectF(left, body.center().y() - side / 2, side, side)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(letter))
            painter.drawRoundedRect(square, px(9) * scale, px(9) * scale)
            if self.entry is None:
                draw_glyph(painter, "fa5s.plus", letter_ink, square.center(), px(12) * scale)
            else:
                painter.setFont(body_font(17 * scale, playful=True))
                painter.setPen(QColor(letter_ink))
                painter.drawText(square, Qt.AlignmentFlag.AlignCenter, (self.entry.name.strip() or "?")[0].upper())
            left = square.right() + px(8)
        room = rect.width() - left - px(8)
        name_font, note_font = body_font(14 * scale, heavy=True), body_font(12.5 * scale)
        name_high, note_high = QFontMetricsF(name_font).height(), QFontMetricsF(note_font).height()
        one_line = body.height() < name_high + note_high - px(4)
        top = body.center().y() - (name_high if one_line else name_high + note_high - px(3)) / 2
        self._line(painter, name_font, ink, self.text(), QRectF(left, top, room, name_high))
        if not one_line:
            tone = (home.problem if self.chosen and not home.light else ink) if self.warns else soft
            self._line(painter, note_font, tone, self.note, QRectF(left, top + name_high - px(3), room, note_high))
        if self.hasFocus():
            paint_focus(painter, body, ink, radius)
        painter.end()

    @staticmethod
    def _line(painter, font, ink, text, rect) -> None:
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, rect.width()))


class ContentTiles(QWidget):
    """Five contents and 别的内容. ``order`` keeps every tile where it is while they are switched."""

    toggled = Signal(object)        # ContentEntry
    more_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("homeContentTiles")
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tiles = [_Tile(self) for _ in range(TILES)]
        for tile in self.tiles[:-1]:
            tile.clicked.connect(lambda _checked=False, source=tile: source.entry and self.toggled.emit(source.entry))
        self.tiles[-1].clicked.connect(self.more_requested.emit)
        self.order: list[str] = []

    @property
    def more(self) -> _Tile:
        return self.tiles[-1]

    def show_entries(self, entries: list[ContentEntry], *, applied: bool = True) -> None:
        """``entries``: the chosen first, then the recent ones. A tile already shown keeps its place."""
        known = {entry.identity: entry for entry in entries}
        shown = [identity for identity in self.order if identity in known][:TILES - 1]
        for entry in entries:
            if entry.identity in shown:
                continue
            if len(shown) < TILES - 1:
                shown.append(entry.identity)
            elif entry.chosen:
                # One that is in use must be seen: it takes the place of the last one that is not.
                spare = next((identity for identity in reversed(shown) if not known[identity].chosen), None)
                if spare is None:
                    break
                shown[shown.index(spare)] = entry.identity
        self.order = shown
        for tile, identity in zip(self.tiles, shown):
            entry = known[identity]
            tile.show_entry(entry, *self._note(entry, applied))
            tile.show()
        for tile in self.tiles[len(shown):-1]:
            tile.entry = None
            tile.hide()
        hidden = sum(entry.chosen and entry.identity not in shown for entry in entries)
        self.more.show_entry(None, tr("还选了 {count} 个", count=hidden) if hidden else tr("搜索或新建"))
        self._arrange()

    @staticmethod
    def _note(entry: ContentEntry, applied: bool) -> tuple[str, bool]:
        if entry.count is None:
            return " ", False
        if entry.count < 0:
            return tr("还没有词库"), False
        if entry.count == 0:
            return tr("词库是空的"), entry.chosen
        if entry.chosen and not applied:
            return tr("校对没开"), False
        return tr("词库 {count} 条", count=entry.count), False

    def _arrange(self) -> None:
        shown = [tile for tile in self.tiles if not tile.isHidden()]
        for tile, (left, width) in zip(shown, columns(self.width(), TILES, 0)):
            tile.setGeometry(left, 0, width, self.height())

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(900), px(54))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(40))


class ContentPanel(PlateFrame):
    """The frame: title, the two switches and the link on one row; the tiles under it."""

    def __init__(self, terms, search, links, tiles: ContentTiles, parent=None):
        super().__init__("calm", parent)
        self.setObjectName("homeContentProfile")
        self.setProperty("uiZoomOwnSize", True)
        self.title = InkLabel("", 19, heavy=True, parent=self)
        bind_text(self.title, "内容与术语")
        # What just changed, in words (empty most of the time): beside the title, up to the first switch.
        self.receipt = InkLabel("", 13.5, lambda home: home.calm.soft, parent=self)
        self.receipt.hide()
        self.terms, self.search, self.links, self.tiles = terms, search, tuple(links), tiles
        for part in (terms, search, *self.links, tiles):
            part.setParent(self)
        self.head, self.tile, self.pad = 46, 54, 12

    def set_rows(self, head: float, tile: float, pad: float) -> None:
        self.head, self.tile, self.pad = head, tile, pad
        self._arrange()

    def rows_height(self) -> int:
        return px(self.head) + px(self.tile) + px(self.pad)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(700), self.rows_height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(420), self.rows_height())

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._arrange()

    def apply_ui_zoom(self, _factor) -> None:
        self._arrange()
        self.updateGeometry()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._arrange()
        return super().event(event)

    def _arrange(self) -> None:
        thirds, head, inset = columns(self.width(), 3), px(self.head), px(16)
        top = max(0, (self.height() - self.rows_height()) // 2)
        left = thirds[0][0] + inset
        width = min(self.title.text_width(), thirds[0][1] - inset)
        self.title.setGeometry(left, top, width, head)
        start = left + width + px(14)
        self.receipt.setGeometry(start, top, max(0, thirds[1][0] + inset - px(10) - start), head)
        link = next((part for part in self.links if not part.isHidden()), None)
        end = thirds[2][0] + thirds[2][1] - inset
        if link is not None:
            size = link.sizeHint()
            link.setGeometry(end - size.width() + px(4), top + (head - size.height()) // 2, size.width(), size.height())
            end -= size.width() + px(8)
        free = thirds[1][0]
        for part, (x, w), limit in ((self.terms, thirds[1], thirds[2][0]), (self.search, thirds[2], end)):
            size = part.sizeHint()
            # On its column; longer words (other languages, a narrow window) begin further left.
            x = max(free, min(x, end - inset - size.width())) if part is self.search else x
            free = x + min(size.width(), max(0, limit - x - inset)) + px(6)
            part.setGeometry(x + inset - px(2), top + (head - size.height()) // 2,
                             min(size.width(), max(0, limit - x - inset)), size.height())
        first, last = thirds[0][0], thirds[2][0] + thirds[2][1]
        self.tiles.setGeometry(first, top + head, last - first, px(self.tile))


class ContentPicker(QFrame):
    """Every content and glossary, with a search line; a name that is not there can be used as a new one."""

    picked = Signal(str, str)       # identity ("" = a new name), name

    def __init__(self, parent, footer: QWidget | None = None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName("comboPopupWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.sheet = QFrame(self)
        self.sheet.setObjectName("homeContentPicker")
        outer.addWidget(self.sheet)
        column = QVBoxLayout(self.sheet)
        column.setContentsMargins(10, 10, 10, 10)
        column.setSpacing(8)
        self.search = QLineEdit()
        bind_text(self.search, "搜索，或输入新的名字", property="placeholderText")
        column.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.listing.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        column.addWidget(self.listing, 1)
        self.empty = QLabel()
        self.empty.setObjectName("muted")
        self.empty.setWordWrap(True)
        bind_text(self.empty, "还没有用过的内容。输入游戏或节目的名字，按回车就用它")
        column.addWidget(self.empty)
        if footer is not None:
            footer.setParent(self.sheet)
            column.addWidget(footer, 0, Qt.AlignmentFlag.AlignLeft)
            footer.show()  # Home keeps the button explicitly hidden until the picker borrows it.
        self._entries: list[ContentEntry] = []
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        self.listing.itemClicked.connect(self._choose)
        self.listing.itemActivated.connect(self._choose)

    def open_at(self, anchor: QWidget, entries: list[ContentEntry]) -> None:
        from ..design.combo_popup import below_rect, style_popup
        from ..design.soft_qss import popup_tokens
        from ..design.theme_manager import theme_definition, theme_key
        from . import ui_zoom
        style_popup(self)
        theme = theme_definition(theme_key())
        tokens = popup_tokens(theme)
        ui_zoom.set_sheet(self.sheet, f"QFrame#homeContentPicker {{ background: {tokens.sheet}; "
                                      f"border: 1px solid {tokens.edge}; border-radius: 13px; }}"
                                      "QListWidget { background: transparent; border: 0; padding: 0; }")
        self._entries = list(entries)
        self.search.clear()
        self._filter("")
        rows = max(3, min(8, len(entries) or 3))
        self.setGeometry(below_rect(anchor, max(anchor.width(), px(320)), px(34) * rows + px(118), px(240)))
        self.show()
        self.search.setFocus(Qt.FocusReason.PopupFocusReason)

    def _filter(self, text: str) -> None:
        wanted = text.strip().casefold()
        self.listing.clear()
        exact = False
        for entry in self._entries:
            if wanted and wanted not in entry.name.casefold():
                continue
            exact = exact or entry.name.casefold() == wanted
            item = QListWidgetItem(("✓  " if entry.chosen else "") + entry.name)
            item.setData(Qt.ItemDataRole.UserRole, (entry.identity, entry.name))
            self.listing.addItem(item)
        if wanted and not exact:
            item = QListWidgetItem(tr("新的内容：{name}", name=text.strip()))
            item.setData(Qt.ItemDataRole.UserRole, ("", text.strip()))
            self.listing.insertItem(0, item)
        if self.listing.count():
            self.listing.setCurrentRow(0)
        self.empty.setVisible(not self._entries and not wanted)

    def _choose(self, item) -> None:
        if not self.isVisible():
            return      # itemClicked and itemActivated may both come for one press
        identity, name = item.data(Qt.ItemDataRole.UserRole)
        self.hide()
        self.picked.emit(identity, name)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.listing.count():
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                self.listing.setCurrentRow(max(0, min(self.listing.count() - 1, self.listing.currentRow() + step)))
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.listing.currentItem() is not None:
                    self._choose(self.listing.currentItem())
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)


__all__ = ["ContentEntry", "ContentPanel", "ContentPicker", "ContentTiles"]
