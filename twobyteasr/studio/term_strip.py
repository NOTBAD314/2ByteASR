"""「本片术语」 beside the subtitle list (2026-12-20, position 甲 the user picked).

User, 12-20: 「本片術語也應該在更重要的地方 現在卻很難找到」 (it was four small characters in the title
bar), and on picking 甲: 「改後要確定就算不收下也不會擋住字幕列表這些預覽」.

Two widgets, both ordinary items of the list's own layouts (nothing floats over the list):

- ``TermStrip``: one 36 px row under the search box, shown only while this project has newly learned
  names: her head, 「本片术语」, 「新学到 N 个」 and 「去收下 ›」. The whole row opens the review window; × puts
  it away for this project until the number changes.
- ``TermChip``: a small button in the title row, there whenever a project is open: 「术语」, with the
  number when there is one. It opens the same window.

``TermEntry`` keeps the two in step; the harvest service (``glossary.glossary_harvest_ui``) tells it the
number through ``show_count``.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QObject, QRectF, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton

from ..design.tray_colours import tray_colours
from ..design.typography import UI_FONT_STACK

STRIP_HEIGHT = 36                 # with its lower edge; the user's limit for this row
LIP = 2
CLOSED_KEY = 'studio/term_strip_closed'   # UI state (QSettings), not the settings schema: {project id: count}
CLOSED_KEPT = 200                 # projects remembered


def _closed_counts() -> dict:
    try:
        value = json.loads(str(QSettings('2ByteASR', '2ByteASR').value(CLOSED_KEY, '') or '{}'))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _remember_closed(project_id: str, count: int | None) -> None:
    """``count`` None forgets the project (the number changed, so the row is back)."""
    rows = _closed_counts()
    rows.pop(project_id, None)
    if count is not None:
        rows[project_id] = int(count)             # newest last
    while len(rows) > CLOSED_KEPT:
        rows.pop(next(iter(rows)))
    QSettings('2ByteASR', '2ByteASR').setValue(CLOSED_KEY, json.dumps(rows, ensure_ascii=False))


class TermStrip(QFrame):
    """The row under the search box. A click anywhere but × asks to open the review window."""

    open_requested = Signal()
    close_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('termStrip')
        self.setFixedHeight(STRIP_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName('本片术语收割')
        self.setToolTip('查看本片学到的专名；不会自动修改词库或字幕。')
        self.count = 0
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 5, LIP)
        row.setSpacing(7)
        self.head = QLabel(self)
        self.head.setObjectName('termStripHead')
        row.addWidget(self.head)
        self.title = QLabel('本片术语', self)
        self.title.setObjectName('termStripTitle')
        row.addWidget(self.title)
        self.pill = QLabel(self)
        self.pill.setObjectName('termStripCount')
        self.pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.pill)
        row.addStretch(1)
        self.go = QLabel('去收下 ›', self)
        self.go.setObjectName('termStripGo')
        row.addWidget(self.go)
        self.close_button = QToolButton(self)
        self.close_button.setObjectName('termStripClose')
        self.close_button.setText('×')
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setAccessibleName('收起本片术语这一条')
        self.close_button.setToolTip('先收起这一条：标题旁的「术语」还在；本片学到的专名有变化时它会再出现。')
        self.close_button.clicked.connect(lambda _checked=False: self.close_requested.emit())
        row.addWidget(self.close_button)
        for label in (self.head, self.title, self.pill, self.go):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pressed = False
        self.set_count(0)
        self.refresh_theme_palette()

    def set_count(self, count: int) -> None:
        self.count = max(0, int(count))
        self.pill.setText(f'新学到 {self.count} 个')
        self._fit()

    def refresh_theme_palette(self) -> None:
        c = tray_colours()
        try:                                       # her own head, never a drawn stand-in
            from ..design.bunny_mascot import bunny_head_pixmap
            ratio = self.devicePixelRatioF()
            head = bunny_head_pixmap(STRIP_HEIGHT - LIP - 6, ratio)
        except Exception:  # noqa: BLE001 - no picture: the row keeps its words
            head = None
        if head is not None and not head.isNull():
            self.head.setPixmap(head)
            self.head.setFixedSize(head.deviceIndependentSize().toSize())
        else:
            self.head.setFixedSize(QSize(0, 0))
        self.setStyleSheet(f"""
            QFrame#termStrip {{ background: transparent; border: 0; }}
            QFrame#termStrip QLabel {{ background: transparent; font-family: {UI_FONT_STACK}; }}
            QFrame#termStrip QLabel#termStripTitle {{ color: {c.ink}; font-size: 14px; font-weight: 800; }}
            QFrame#termStrip QLabel#termStripCount {{ background: {c.accent}; color: {c.on_accent}; border-radius: 10px;
                min-height: 20px; max-height: 20px; padding: 0 9px; font-size: 12px; font-weight: 800; }}
            QFrame#termStrip QLabel#termStripGo {{ color: {c.accent_text}; font-size: 13px; font-weight: 800; }}
            QToolButton#termStripClose {{ background: transparent; color: {c.ink_mute}; border: 0; border-radius: 10px;
                min-width: 20px; max-width: 20px; min-height: 20px; max-height: 20px; padding: 0 0 2px 0;
                font-family: {UI_FONT_STACK}; font-size: 16px; font-weight: 500; }}
            QToolButton#termStripClose:hover {{ background: {c.accent}; color: {c.on_accent}; }}
        """)
        self._fit()
        self.update()

    def _fit(self) -> None:
        """A narrow list drops 「去收下 ›」, then the title; her head, the number and × always stay."""
        row = self.layout()
        if row is None or not hasattr(self, 'close_button'):
            return
        margins = row.contentsMargins()
        gap = row.spacing()
        fixed = (margins.left() + margins.right() + self.head.width() + gap + self.pill.sizeHint().width()
                 + gap + self.close_button.sizeHint().width())
        title = self.title.sizeHint().width() + gap
        go = self.go.sizeHint().width() + gap
        width = self.width()
        show_title = width >= fixed + title
        show_go = width >= fixed + title + go
        if self.title.isHidden() == show_title:
            self.title.setVisible(show_title)
        if self.go.isHidden() == show_go:
            self.go.setVisible(show_go)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._fit()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        c = tray_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -LIP - 0.75)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(c.accent_deep))
        painter.drawRoundedRect(body.translated(0, LIP), 12, 12)
        painter.setPen(QPen(QColor(c.accent), 1.5))
        painter.setBrush(QColor(c.accent_wash))
        painter.drawRoundedRect(body, 12, 12)
        if self.hasFocus():
            painter.setPen(QPen(QColor(c.accent_deep), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(body.adjusted(2.5, 2.5, -2.5, -2.5), 9.5, 9.5)
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._pressed = event.button() == Qt.MouseButton.LeftButton
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        pressed, self._pressed = self._pressed, False
        if pressed and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit()
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class TermChip(QPushButton):
    """The small entry in the title row: 「术语」, with the number of newly learned names when there is one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('termChip')
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('本片术语收割')
        self.setToolTip('查看本片学到的专名；不会自动修改词库或字幕。')
        self.count = 0
        self.compact = False
        self._retext()
        self.refresh_theme_palette()

    def set_count(self, count: int) -> None:
        count = max(0, int(count))
        if count == self.count:
            return
        fresh_changed = bool(count) != bool(self.count)
        self.count = count
        self._retext()
        if fresh_changed:
            self.refresh_theme_palette()

    def set_compact(self, compact: bool) -> None:
        """A narrow list keeps the book and the number and drops the word."""
        if bool(compact) != self.compact:
            self.compact = bool(compact)
            self._retext()
            self.refresh_theme_palette()

    def _retext(self) -> None:
        word = '' if self.compact else '术语'
        self.setText(f'{word} {self.count}'.strip() if self.count else word)

    def refresh_theme_palette(self) -> None:
        c = tray_colours()
        fresh = self.count > 0
        try:
            from ..design.themed_icons import colored_icon
            self.setIcon(colored_icon('fa5s.book', c.accent_text if fresh else c.ink_soft))
            self.setIconSize(QSize(13, 13))
        except Exception:  # noqa: BLE001 - no icon font: the word alone
            pass
        edge, lip, face, ink = ((c.accent, c.accent_deep, c.accent_wash, c.accent_text) if fresh
                                else (c.button_line, c.lip, c.button, c.ink))
        pad = '0 7px' if self.compact else '0 10px'
        self.setStyleSheet(f"""
            QPushButton#termChip {{ background: {face}; color: {ink}; border: 1px solid {edge};
                border-bottom: 3px solid {lip}; border-radius: 10px; min-height: 28px; max-height: 28px;
                min-width: 16px; padding: {pad}; font-family: {UI_FONT_STACK}; font-size: 12px; font-weight: 800; }}
            QPushButton#termChip:hover {{ border-color: {c.accent}; border-bottom-color: {c.accent_deep}; }}
            QPushButton#termChip:pressed {{ background: {c.accent_wash}; }}
            QPushButton#termChip:focus {{ border-color: {c.accent}; border-bottom-color: {c.accent_deep}; }}
        """)


class TermEntry(QObject):
    """The strip and the chip of one Studio page. ``show_count`` is the only thing the service calls."""

    open_requested = Signal()

    def __init__(self, page):
        super().__init__(page)
        self.strip = TermStrip()
        self.chip = TermChip()
        self.count = 0
        self.project_id = ''
        self.strip.setVisible(False)
        self.chip.setVisible(False)
        self.strip.open_requested.connect(self.open_requested)
        self.chip.clicked.connect(lambda _checked=False: self.open_requested.emit())
        self.strip.close_requested.connect(self.close_strip)

    def show_count(self, count: int, project_id: str | None, settled: bool = True) -> None:
        """``project_id`` None: no project is open, so neither shows. ``settled`` False: the project's
        names are still being read (the number is a placeholder), so a remembered × is not judged yet."""
        self.count = max(0, int(count))
        self.project_id = str(project_id or '')
        has_project = project_id is not None
        self.chip.set_count(self.count)
        self.chip.setVisible(has_project)
        self.strip.set_count(self.count)
        closed_at = _closed_counts().get(self.project_id) if self.project_id else None
        if settled and closed_at is not None and closed_at != self.count:
            _remember_closed(self.project_id, None)     # the number moved: the row comes back
            closed_at = None
        self.strip.setVisible(has_project and self.count > 0 and closed_at is None)

    def close_strip(self) -> None:
        """× on the strip: away for this project until its number changes; the chip stays."""
        if self.project_id:
            _remember_closed(self.project_id, self.count)
        self.strip.setVisible(False)


__all__ = ['CLOSED_KEY', 'STRIP_HEIGHT', 'TermChip', 'TermEntry', 'TermStrip']
