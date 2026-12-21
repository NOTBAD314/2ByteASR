# SPDX-License-Identifier: GPL-3.0-only
"""Theme cards: a small picture of the home page in each theme, its name below.

2026-10-14 (user: "下拉列表裡是否可以有更直觀的視覺預覽"): the plain theme combo became cards.
2026-12-20 (user, approved draft): up to five in a row under 兔白, 经典配色, 色卡 and the fifteen from before;
兔白 and the classics share the first row. Each card paints the header, the drop zone, the workbench frame, the
three model cards and the main button in the colours the home page really has in that theme.

The gallery keeps the small combo-like API the settings code and audits use
(``currentData``, ``currentText``, ``findData``, ``setCurrentIndex``). A theme that is not in the list (the user's
own picture) leaves every card unchosen.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QLabel, QSizePolicy, QWidget

from .home_colours import home_colours
from .theme_manager import theme_decorated, theme_key
from .ui_theme import (THEME_COLLECTIONS, ThemeDefinition, ordered_themes, theme_collection_label, theme_definition,
                       theme_display_label)
from ..app.ui_zoom import px
from .typography import weighted_font

CARD_MIN_WIDTH = 128
CARD_GAP = 10
MAX_COLUMNS = 5


def _color(value: str, alpha: int | None = None) -> QColor:
    color = QColor(value)
    if alpha is not None:
        color.setAlpha(alpha)
    return color


def paint_theme_miniature(painter: QPainter, rect: QRectF, theme: ThemeDefinition) -> None:
    """The home page in ``theme``, small: header, drop zone, workbench frame, three model cards, main button."""
    colours = home_colours(theme, decorated=theme_decorated())
    unit = rect.height() / 78.0

    def block(x, y, width, height, radius, colour):
        painter.setBrush(_color(colour))
        painter.drawRoundedRect(QRectF(rect.left() + x, rect.top() + y, width, height), radius * unit, radius * unit)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addRoundedRect(rect, 9 * unit, 9 * unit)
    painter.setClipPath(clip)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.fillRect(rect, _color(colours.window))
    painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), 11 * unit), _color(colours.header))
    edge, width = 5 * unit, rect.width()
    block(edge, 15 * unit, width - 2 * edge, 10 * unit, 3, colours.theme)
    left = min(49 * unit, width * 0.34)
    block(edge, 29 * unit, left, 44 * unit, 3.5, colours.work.ground)
    right = edge * 2 + left
    block(right, 29 * unit, width - right - edge, 44 * unit, 3.5, colours.work.ground)
    inner = width - right - 3 * edge
    tile = (inner - 2 * edge) / 3
    for index, (ground, _ink) in enumerate((colours.first, colours.second, colours.third)):
        block(right + edge + index * (tile + edge), 34 * unit, tile, 14 * unit, 3, ground)
    block(right + edge + inner - 37 * unit, 58 * unit, 37 * unit, 10 * unit, 5, colours.main.face)
    if theme.collection == "bunny":
        from .bunny_mascot import bunny_head_pixmap
        ratio = painter.device().devicePixelRatioF()
        head = bunny_head_pixmap(round(42 * unit), ratio)
        if not head.isNull():
            size = head.deviceIndependentSize()
            scale = min(1.0, (left - 4 * unit) / size.width())
            size *= scale
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(QRectF(rect.left() + edge + (left - size.width()) / 2, rect.top() + 73 * unit - size.height(),
                                      size.width(), size.height()), head, QRectF(head.rect()))
    painter.restore()


class ThemeCard(QAbstractButton):
    """One checkable theme card: miniature on top, the name below.

    2026-10-17 (user: four-character poetic names felt machine-written): the
    name is just "base / accent colour" and the one-line description is gone.
    """

    def __init__(self, theme: ThemeDefinition, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.setObjectName("themeCard")
        self.setProperty("themeKey", theme.key)
        self.setProperty("i18nUserText", True)  # retranslate_ui owns the name
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        name = theme_display_label(self.theme)
        self.setText(name)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.update()

    def keyPressEvent(self, event) -> None:
        # Arrows only move focus (the gallery handles them); Qt's exclusive
        # buttons would click each neighbour and re-theme the app per key.
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            event.ignore()
            return
        super().keyPressEvent(event)

    def _preview_height(self) -> int:
        return px(78)

    def _ring(self) -> int:
        return px(5)                      # room for the ring round the chosen one

    def _name_font(self) -> QFont:
        name_font = QFont(self.font())
        name_font.setPixelSize(px(13))
        weighted_font(name_font, QFont.Weight.DemiBold)
        return name_font

    def _text_height(self) -> int:
        # From the real font metrics: CJK UI fonts run taller than 1.2x size.
        return round(QFontMetricsF(self._name_font()).height())

    def sizeHint(self) -> QSize:
        return QSize(px(CARD_MIN_WIDTH), 2 * self._ring() + self._preview_height() + px(4) + self._text_height() + px(4))

    def minimumSizeHint(self) -> QSize:
        return QSize(px(CARD_MIN_WIDTH - 20), self.sizeHint().height())

    def paintEvent(self, event) -> None:
        host = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        ring, radius = self._ring(), px(9)
        preview = QRectF(ring, ring, self.width() - 2 * ring, self._preview_height())
        paint_theme_miniature(painter, preview, self.theme)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_color(host.text, 46), 1))
        painter.drawRoundedRect(preview.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        checked, near = self.isChecked(), self.underMouse() or self.isDown() or self.hasFocus()
        if checked or near:
            out = ring - px(1) - 0.5
            painter.setPen(QPen(_color(host.accent if checked else host.control_border_hover), px(2)))
            painter.drawRoundedRect(preview.adjusted(-out, -out, out, out), radius + out, radius + out)
        if checked:                        # a check mark on the miniature's corner
            size = px(20)
            badge = QRectF(preview.right() - size - px(4), preview.top() + px(4), size, size)
            painter.setPen(QPen(_color(host.surface_elevated), 2))
            painter.setBrush(_color(host.accent))
            painter.drawEllipse(badge)
            tick = QPainterPath(QPointF(badge.left() + size * 0.28, badge.top() + size * 0.52))
            tick.lineTo(badge.left() + size * 0.44, badge.top() + size * 0.68)
            tick.lineTo(badge.left() + size * 0.73, badge.top() + size * 0.35)
            painter.setPen(QPen(_color(host.text_on_accent), max(1.6, size * 0.11), Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(tick)
        font = self._name_font()
        painter.setFont(font)
        painter.setPen(_color(host.text))
        metrics = QFontMetricsF(font)
        width = self.width() - 2 * ring
        painter.drawText(QRectF(ring, preview.bottom() + px(6), width, metrics.height()),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, width))


class ThemeGallery(QWidget):
    """Grouped theme cards with an exclusive selection and a combo-like API."""

    currentIndexChanged = Signal(int)
    themeChosen = Signal(str)  # user picked a different theme (click / keys)
    languageRefreshed = Signal()

    def __init__(self, current_key: str | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("themeGallery")
        self._themes = [theme for theme in ordered_themes() if theme.collection in dict(THEME_COLLECTIONS)]
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._cards: list[ThemeCard] = []
        self._sections: list[tuple[str, QLabel, list[ThemeCard]]] = []
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setSizeConstraint(QGridLayout.SizeConstraint.SetNoConstraint)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(px(CARD_GAP))
        self._grid.setVerticalSpacing(px(4))
        for collection, _labels in THEME_COLLECTIONS:
            header = QLabel(theme_collection_label(collection), self)
            header.setObjectName("themeFamilyTitle")
            header.setProperty("i18nUserText", True)  # retranslate_ui owns this text
            cards = []
            for theme in self._themes:
                if theme.collection != collection:
                    continue
                card = ThemeCard(theme, self)
                self._group.addButton(card)
                card.clicked.connect(lambda _checked=False, key=theme.key: self._chosen(key))
                cards.append(card)
            self._cards.extend(cards)
            self._sections.append((collection, header, cards))
        self._relayout(MAX_COLUMNS)
        self.setCurrentKey(current_key or theme_key())

    # -- combo-like API --------------------------------------------------
    def count(self) -> int:
        return len(self._cards)

    def itemData(self, index: int) -> str | None:
        return self._cards[index].theme.key if 0 <= index < len(self._cards) else None

    def itemText(self, index: int) -> str:
        return theme_display_label(self._cards[index].theme) if 0 <= index < len(self._cards) else ""

    def findData(self, key) -> int:
        return next((index for index, card in enumerate(self._cards) if card.theme.key == key), -1)

    def currentIndex(self) -> int:
        return next((index for index, card in enumerate(self._cards) if card.isChecked()), -1)

    def currentData(self) -> str | None:
        return self.itemData(self.currentIndex())

    def currentText(self) -> str:
        return self.itemText(self.currentIndex())

    def setCurrentIndex(self, index: int) -> None:
        if not 0 <= index < len(self._cards) or index == self.currentIndex():
            return
        self._cards[index].setChecked(True)
        self.currentIndexChanged.emit(index)

    def setCurrentKey(self, key: str) -> None:
        index = self.findData(key)
        if index >= 0:
            self.setCurrentIndex(index)
            return
        self._group.setExclusive(False)      # the user's own picture is not one of the cards
        for card in self._cards:
            card.setChecked(False)
        self._group.setExclusive(True)

    def card(self, key: str) -> ThemeCard | None:
        index = self.findData(key)
        return self._cards[index] if index >= 0 else None

    # -- behaviour --------------------------------------------------------
    def _chosen(self, key: str) -> None:
        self.currentIndexChanged.emit(self.findData(key))
        self.themeChosen.emit(key)

    def keyPressEvent(self, event) -> None:
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -max(1, self._columns),
                 Qt.Key.Key_Right: 1, Qt.Key.Key_Down: max(1, self._columns)}
        focused = next((index for index, card in enumerate(self._cards) if card.hasFocus()), -1)
        if event.key() in steps and focused >= 0:
            target = max(0, min(len(self._cards) - 1, focused + steps[event.key()]))
            self._cards[target].setFocus(Qt.FocusReason.TabFocusReason)
            event.accept()
            return
        super().keyPressEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self, "_revealed", False):
            self._revealed = True
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self.reveal_current)

    def reveal_current(self) -> None:
        """Scroll the page so the chosen card is visible (themes low in the list)."""
        from PySide6.QtWidgets import QScrollArea
        index = self.currentIndex()
        node = self.parentWidget()
        while node is not None and not isinstance(node, QScrollArea):
            node = node.parentWidget()
        if node is not None and index >= 0:
            node.ensureWidgetVisible(self._cards[index], 0, px(24))

    def minimumSizeHint(self) -> QSize:
        # Not the grid's own (five cards wide): that would keep it from ever going down to fewer columns.
        return QSize(px(CARD_MIN_WIDTH), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        columns = max(1, min(MAX_COLUMNS, (event.size().width() + px(CARD_GAP)) // (px(CARD_MIN_WIDTH) + px(CARD_GAP))))
        if columns != self._columns:
            self._relayout(columns)

    def _relayout(self, columns: int) -> None:
        self._columns = columns
        grid = self._grid
        while grid.count():
            grid.takeAt(0)
        row, shared = 0, None                # shared: (header row, column) next to a short section
        for _collection, header, cards in self._sections:
            beside = shared is not None and shared[1] + len(cards) <= columns
            top, start = shared if beside else (row, 0)
            header.setContentsMargins(px(5), 0 if top == 0 else px(12), 0, 0)
            grid.addWidget(header, top, start, 1, len(cards) if beside or len(cards) < columns else columns)
            for index, card in enumerate(cards):
                grid.addWidget(card, top + 1 + index // columns, start + index % columns)
            if not beside:
                row += 1 + (len(cards) + columns - 1) // columns
                shared = (top, len(cards)) if len(cards) < columns else None
            else:
                shared = None
        for column in range(MAX_COLUMNS):
            grid.setColumnStretch(column, 1 if column < columns else 0)

    def retranslate_ui(self) -> None:
        for collection, header, cards in self._sections:
            header.setText(theme_collection_label(collection))
            for card in cards:
                card.retranslate_ui()
        self.languageRefreshed.emit()
