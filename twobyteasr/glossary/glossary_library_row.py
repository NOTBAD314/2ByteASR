"""One library in the list on the left (2026-12-21, draft 甲「一个框」): its first letter, its name, how many words."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy

from ..design import page_paint as paint
from ..design.page_paint import body_font, draw_glyph
from ..design.home_colours import home_colours
from ..i18n import bind_text
from .glossary_plates import FIELD_RADIUS, InkLabel, px, quiet_ground

BADGE, PAD = 30, 12


class TermGameListRow(QFrame):
    """Fills its list item; the last ``GAP`` px are the space to the next one."""

    HEIGHT, GAP = 44, 7
    clicked = Signal()
    menu_requested = Signal(object)  # global QPoint of a right click

    def __init__(self, name: str, count, content_type: str, reference_count=0, parent=None):
        super().__init__(parent)
        self.setObjectName("termGameRow")
        self.setProperty("uiZoomOwnSize", True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.selected = self.in_use = self._counted = False
        self.name_label = InkLabel("", 15, self._ink, heavy=True)
        self.count_label = InkLabel("", 14, lambda home: self._ink(home) if self.selected else home.calm.soft)
        self.count_label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setSpacing(10)
        row.addWidget(self.name_label, 1)
        row.addWidget(self.count_label)
        for child in (self.name_label, self.count_label):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.apply_ui_zoom(1)
        self.update_content(name, count, content_type, reference_count)

    def _ink(self, home) -> str:
        return home.chosen.ink if self.selected else home.ink

    def apply_ui_zoom(self, _factor) -> None:
        self.setFixedHeight(px(self.HEIGHT) + px(self.GAP))
        self.layout().setContentsMargins(px(PAD) + px(BADGE) + px(PAD), 0, px(PAD), px(self.GAP))

    def update_content(self, name: str, count, content_type: str, reference_count=0) -> None:
        self.name_label.setText(name)
        self._kind = content_type
        if count == '…' or reference_count == '…':
            # 2026-12-21: a count shown before stays until the new one is there.
            if not self._counted:
                self.count_label.setText('…')
        else:
            self._counted = True
            self.count_label.setText(str(count + reference_count))
        self.update()

    def set_in_use(self, in_use: bool) -> None:
        self.in_use = bool(in_use)
        bind_text(self, '识别时会用这本' if in_use else '', property='toolTip')
        self.update()

    def set_selected(self, selected: bool) -> None:
        self.selected = bool(selected)
        self.name_label.update()
        self.count_label.update()
        self.update()

    def enterEvent(self, event):  # noqa: N802 - Qt API
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802 - Qt API
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802 - Qt API
        self.menu_requested.emit(event.globalPos())
        event.accept()

    def paintEvent(self, _event):  # noqa: N802 - Qt API
        home = home_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), px(self.HEIGHT))
        if self.selected:
            paint.paint_chosen(painter, rect, home.chosen, px(FIELD_RADIUS))
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(quiet_ground(home)))
            painter.drawRoundedRect(rect, px(FIELD_RADIUS), px(FIELD_RADIUS))
        middle = rect.center().y() - (px(1) if self.selected else 0)
        badge = QRectF(px(PAD), middle - px(BADGE) / 2, px(BADGE), px(BADGE))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(home.main.face if self.selected else home.calm.cell))
        painter.drawRoundedRect(badge, px(10), px(10))
        painter.setPen(QColor(home.main.ink if self.selected else home.ink))
        painter.setFont(body_font(15, heavy=True))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, (self.name_label.text() or '?')[:1])
        if self.in_use:                 # a small tick on the badge's corner: the next recognition uses it
            centre = QPointF(badge.right() - px(1), badge.bottom() - px(1))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.chosen.face if self.selected else home.calm.ground))
            painter.drawEllipse(centre, px(8), px(8))
            painter.setBrush(QColor(home.chosen.ink if self.selected else home.calm.link))
            painter.drawEllipse(centre, px(6.5), px(6.5))
            draw_glyph(painter, "fa5s.check", home.chosen.face if self.selected else home.calm.ground, centre, px(7))
        painter.end()


__all__ = ['TermGameListRow']
