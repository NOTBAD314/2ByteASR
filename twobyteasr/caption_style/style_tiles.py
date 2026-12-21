"""The plates of the 样式 tab (2026-12-20, user's pick: 工具面板 B).

No white boxes and no column of captions any more: every control is a filled
plate in the panel's own tone with its caption inside.  ``StyleTile`` holds a
few buttons side by side, ``StyleCell`` one dropdown or box under its caption,
``StepCell`` a number with − and +.  The controls themselves stay the objects
the rest of Studio reads and connects to; colours come from
:func:`twobyteasr.design.soft_qss.tile_tokens` through the style sheet.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QSizePolicy, QToolButton, QWidget

from ..design.soft_widgets import CaptionField
from ..i18n import bind_text

#: Space between two plates.
TILE_GAP = 8
#: A plate with a caption over its value.
CELL_HEIGHT = 54
#: One button inside a plate, and the plate around a row of them.
OPTION_HEIGHT = 34
OPTION_INSET = 4
#: A property of 外观: ink, name, value and switch in one plate.
BAR_HEIGHT = 48
TILE_RADIUS = 13.0


class StyleTile(QFrame):
    """A plate that holds a row of choices."""

    def __init__(self, parent: QWidget | None = None, *, name: str = "styleTile"):
        super().__init__(parent)
        self.setObjectName(name)
        self.setProperty("styleTile", True)
        row = QHBoxLayout(self)
        row.setContentsMargins(OPTION_INSET, OPTION_INSET, OPTION_INSET, OPTION_INSET)
        row.setSpacing(OPTION_INSET)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._heading = None

    def set_heading(self, label: QWidget) -> None:
        """A word before the choices; it gives way when a long translation
        needs the whole plate (Russian cut 「С положением и масштабом」)."""
        self._heading = label
        self.layout().insertWidget(0, label)

    def _fit_heading(self) -> None:
        if self._heading is None:
            return
        row = self.layout()
        items = [row.itemAt(index).widget() for index in range(row.count())]
        need = sum(item.sizeHint().width() for item in items if item is self._heading or not item.isHidden())
        need += OPTION_INSET * (len(items) + 1)
        self._heading.setVisible(need <= self.width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_heading()

    def event(self, event):
        done = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:
            self._fit_heading()
        return done


class StyleCell(CaptionField):
    """A plate with its caption over one control; a click anywhere reaches it.

    The list of a dropdown opens under the whole plate, when the button is
    released: opened on the press, the same click's release closed it again.
    """

    def __init__(self, caption: str, field: QWidget, parent: QWidget | None = None, *, trailing: QWidget | None = None):
        super().__init__(caption, field, parent)
        self.setProperty("tile", True)
        self.layout().setContentsMargins(13, 7, 11, 7)
        self.setFixedHeight(CELL_HEIGHT)
        if trailing is not None:
            self.layout().removeWidget(field)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(field, 1)
            row.addWidget(trailing, 0, Qt.AlignmentFlag.AlignVCenter)
            self.layout().addLayout(row)
        if isinstance(field, QComboBox):
            field.popup_anchor = self
        self._pressed = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.field.isEnabled() and isinstance(self.field, QComboBox):
            self._pressed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, False
        if pressed and event.button() == Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):
                self.field.showPopup()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class StepCell(StyleCell):
    """A number with − and + beside it; dragging over the number still works."""

    def __init__(self, caption: str, spin, parent: QWidget | None = None):
        steps = QWidget()
        row = QHBoxLayout(steps)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.minus, self.plus = QToolButton(), QToolButton()
        for button, sign, tip, step in ((self.minus, "−", "减小", spin.stepDown), (self.plus, "+", "增大", spin.stepUp)):
            button.setObjectName("styleStep")
            button.setText(sign)
            button.setFixedSize(QSize(22, 22))
            button.setAutoRepeat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            bind_text(button, tip, property="toolTip")
            bind_text(button, tip, property="accessibleName")
            button.clicked.connect(step)
            row.addWidget(button)
        super().__init__(caption, spin, parent, trailing=steps)
        self.setCursor(Qt.CursorShape.ArrowCursor)


def side_by_side(*cells, spacing: int = TILE_GAP) -> QHBoxLayout:
    """Plates in one row; ``(cell, stretch)`` pairs set who takes the width."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    for item in cells:
        cell, stretch = item if isinstance(item, tuple) else (item, 1)
        row.addWidget(cell, stretch)
    return row
