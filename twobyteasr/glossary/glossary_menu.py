"""The menus of the term library page (2026-12-21, draft 甲「一个框」): a rounded plate under its button,
captions, painted rows with an icon, a tick on what is chosen.

``ActionPopup`` (``glossary_page_parts``) places and closes them; the rows are the page's own buttons, so
their handlers and enabled states work whether the menu is open or not.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QWidget

from ..design import page_paint as paint
from ..design.page_paint import InkLabel, body_font, draw_glyph
from ..design.home_colours import home_colours
from ..design.themed_icons import install_themed_icon
from ..design.ui_widgets import AnimatedButton
from ..i18n import bind_text
from .glossary_page_parts import ActionPopup
from .glossary_plates import px

ROW_HEIGHT, ROW_SIZE = 38, 15
MANY = 9        # more choices than this stand in two columns


class MenuRow(AnimatedButton):
    """One line of a menu. ``setBadge`` puts a small number behind it."""

    def __init__(self, text: str = "", icon: str = "", *, choice: bool = False, parent=None):
        super().__init__("", parent)
        self.badge_text = ""
        self.choice = choice
        self.setCheckable(choice)
        self.setProperty("uiZoomOwnSize", True)
        self.setProperty("pressMotion", False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if text:
            bind_text(self, text)
        if icon:
            install_themed_icon(self, icon)

    icon_name = paint.ThickButton.icon_name

    def set_badge(self, text: str, _tone: str = "") -> None:
        if text != self.badge_text:
            self.badge_text = text
            self.updateGeometry()
            self.update()

    def _lead(self) -> int:
        return px(30) if self.icon_name() or self.choice else 0

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        font = QFontMetricsF(body_font(ROW_SIZE, heavy=True))
        width = font.horizontalAdvance(self.text()) + self._lead() + px(28)
        if self.badge_text:
            width += font.horizontalAdvance(self.badge_text) + px(26)
        return QSize(round(width), px(ROW_HEIGHT))

    minimumSizeHint = sizeHint

    def apply_ui_zoom(self, _factor) -> None:
        self.updateGeometry()
        self.update()

    def enterEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        chosen = self.choice and self.isChecked()
        if chosen or (self.isEnabled() and (self.underMouse() or self.hasFocus())):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.chosen.face if chosen else home.calm.cell))
            painter.drawRoundedRect(rect, px(12), px(12))
        ink = home.chosen.ink if chosen else home.ink
        if not self.isEnabled():
            painter.setOpacity(0.45)
        icon = "fa5s.check" if chosen else self.icon_name()
        if icon:
            draw_glyph(painter, icon, ink if chosen else home.calm.link, QPointF(px(22), rect.center().y()), px(ROW_SIZE))
        font = body_font(ROW_SIZE, heavy=True)
        metrics = QFontMetricsF(font)
        right = rect.right() - px(14)
        painter.setFont(font)
        if self.badge_text:
            width = metrics.horizontalAdvance(self.badge_text) + px(14)
            badge = QRectF(right - width, rect.center().y() - px(12), width, px(24))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.chosen.face))
            painter.drawRoundedRect(badge, px(9), px(9))
            painter.setPen(QColor(home.chosen.ink))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, self.badge_text)
            right = badge.left() - px(8)
        painter.setPen(QColor(ink))
        left = px(14) + self._lead()
        painter.drawText(QRectF(left, 0, right - left, rect.height()),
                         int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, right - left))
        painter.end()


class PlateMenu(ActionPopup):
    """``fill(menu)``: puts the rows in each time it opens (for choices that change with the library).
    ``opens``: a click on the anchor opens it; else only ``show_below`` does."""

    def __init__(self, anchor, *, min_width: int = 230, fill: Callable[[PlateMenu], None] | None = None,
                 opens: bool = True):
        super().__init__(anchor, "glossaryMenu", min_width=min_width)
        if not opens:
            anchor.clicked.disconnect(self.toggle)
        self.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._fill = fill
        self._layout.setContentsMargins(12, 12, 12, 12)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint.paint_plate(painter, QRectF(self.rect()), home.calm.ground, home.calm.line, 20)
        painter.end()

    def add_caption(self, text: str) -> InkLabel:
        first = self._layout.count() == 0
        label = InkLabel("", 14, lambda home: home.calm.soft, heavy=True)
        bind_text(label, text)
        label.setIndent(px(14))
        if not first:
            self._layout.addSpacing(8)
        self._layout.addWidget(label)
        return label

    def add_row(self, row: MenuRow) -> MenuRow:
        self._layout.addWidget(row)
        row.clicked.connect(self.hide)
        return row

    def add_choices(self, choices, chosen, answer: Callable) -> list[MenuRow]:
        """``choices``: (text, value) pairs, ``chosen``: the ticked value; two columns when there are many."""
        rows = []
        host, grid = self, None
        if len(choices) > MANY:
            host = QWidget()
            grid = QGridLayout(host)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(2)
            self._layout.addWidget(host)
        for index, (text, value) in enumerate(choices):
            row = MenuRow("", choice=True, parent=host)
            row.setText(text)
            row.setChecked(value == chosen)
            row.clicked.connect(lambda _checked=False, value=value: (self.hide(), answer(value)))
            grid.addWidget(row, index // 2, index % 2) if grid is not None else self._layout.addWidget(row)
            rows.append(row)
        return rows

    def clear_items(self) -> None:
        while self._layout.count():
            widget = self._layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def show_below(self):
        if self._fill is not None:
            self.clear_items()
            self._fill(self)
            from ..app.ui_zoom import apply_to
            apply_to(self)
        super().show_below()


__all__ = ['MenuRow', 'PlateMenu']
