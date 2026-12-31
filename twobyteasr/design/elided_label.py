"""Labels that end in an ellipsis instead of clipping or widening their parent."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QLabel, QSizePolicy


class ElidedLabel(QLabel):
    """``text()`` keeps the full string; the painted text is elided to fit.

    The full text doubles as the tooltip, so long project or file names stay
    readable on hover without pushing toolbar or form widths.
    """

    def __init__(self, text: str = "", parent=None, *,
                 mode: Qt.TextElideMode = Qt.TextElideMode.ElideMiddle, minimum: int = 80):
        super().__init__(parent)
        self._full_text = ""
        self._mode = mode
        self._minimum = int(minimum)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)

    def text(self) -> str:  # noqa: D401 - Qt override
        return self._full_text

    def setText(self, text) -> None:  # noqa: N802 - Qt override
        self._full_text = str(text)
        self.setToolTip(self._full_text)
        self._elide()
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        margins = self.contentsMargins()
        width = self.fontMetrics().horizontalAdvance(self._full_text) + margins.left() + margins.right() + 4
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(min(self.sizeHint().width(), self._minimum), super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full_text, self._mode, max(20, self.contentsRect().width()))
        if shown != super().text():
            super().setText(shown)


class ClampLabel(QLabel):
    """Wrapped text cut to a few lines with an ellipsis; ``text()`` and the
    tooltip keep the whole string, so a very long video title stays two lines
    instead of pushing the ticket taller."""

    def __init__(self, text="", parent=None, *, lines=2):
        super().__init__(parent)
        self._full = ""
        self._lines = int(lines)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def text(self) -> str:
        return self._full

    def setText(self, text):  # noqa: N802 - Qt override
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._clamp()

    def set_lines(self, lines):
        self._lines = int(lines)
        self._clamp()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._clamp()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._clamp()

    def _clamp(self):
        from PySide6.QtGui import QTextLayout
        width = max(40, self.contentsRect().width())
        layout = QTextLayout(self._full, self.font())
        layout.beginLayout()
        ends = []
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            ends.append(line.textStart() + line.textLength())
        layout.endLayout()
        if len(ends) <= self._lines:
            shown = self._full
        else:
            start = ends[self._lines - 2] if self._lines > 1 else 0
            tail = self.fontMetrics().elidedText(self._full[start:], Qt.TextElideMode.ElideRight, width)
            shown = self._full[:start] + tail
        if shown != super().text():
            super().setText(shown)
