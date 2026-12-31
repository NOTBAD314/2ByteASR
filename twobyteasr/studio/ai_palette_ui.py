"""AI 指令框: the centered AI command palette (2026-12-03, user approved 合并版 ③).

Opened anywhere in Studio with its own key (``ai_palette`` in the shortcut registry,
default Ctrl+/; 万能秒搜 is another window, Ctrl+Space). A search box (「想让 AI 做什么？」, pinyin and aliases
match), the scope chip (Tab / Shift+Tab switch it), 最近使用 and the same grouped actions
as the left AI page; ↑ ↓ choose, Enter runs, Esc or a click outside closes. Running an
action closes the palette first, then calls the same handler the left page calls.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..i18n import tr
from . import ai_actions as catalog
from .ai_actions_page import AiActionRow, theme_qss as page_qss

CARD_WIDTH = 600
LIST_HEIGHT = 380


def palette_qss(theme=None) -> str:
    from ..design.studio_theme import _active_theme
    t = _active_theme(theme)
    return page_qss(t) + f"""
QFrame#aiPaletteCard {{ background: {t.surface_elevated}; border: 1px solid {t.border_strong}; border-radius: 14px; }}
QLineEdit#aiPaletteQuery {{ background: transparent; border: 0; color: {t.text}; font-size: 15px; padding: 4px 2px; }}
QFrame#aiPaletteSearchRow {{ border-bottom: 1px solid {t.border}; }}
QPushButton#aiPaletteScope {{ background: {t.accent_soft}; color: {t.accent_text or t.text}; border: 0;
    border-radius: 11px; padding: 3px 10px; font-size: 12px; font-weight: 600; }}
QPushButton#aiPaletteScope:hover {{ background: {t.accent}; color: {t.text_on_accent or t.text}; }}
QLabel#aiPaletteKeycap {{ color: {t.text_muted}; border: 1px solid {t.border_strong}; border-radius: 5px;
    padding: 1px 6px; font-size: 11px; }}
QWidget#aiPaletteList {{ background: transparent; }}
QScrollArea#aiPaletteScroll {{ background: transparent; border: 0; }}
QLabel#aiPaletteFooter {{ color: {t.text_muted}; font-size: 11px; }}
QLabel#aiPaletteEmpty {{ color: {t.text_muted}; font-size: 12px; padding: 18px 8px; }}
QFrame#aiPaletteFooterRow {{ border-top: 1px solid {t.border}; }}
"""


class AiCommandPalette(QWidget):
    """A frameless popup covering the Studio window: dim scrim plus the centered card."""

    def __init__(self, page, scope: str | None = None):
        super().__init__(page.window() if page is not None else None,
                         Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.page = page
        self.setObjectName("aiCommandPalette")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._scope = scope if scope in catalog.SCOPES else self._initial_scope()
        self.card = QFrame(self)
        self.card.setObjectName("aiPaletteCard")
        self.card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.card.setFixedWidth(CARD_WIDTH)
        card = QVBoxLayout(self.card)
        card.setContentsMargins(0, 0, 0, 0)
        card.setSpacing(0)

        search_row = QFrame(self.card)
        search_row.setObjectName("aiPaletteSearchRow")
        search = QHBoxLayout(search_row)
        search.setContentsMargins(14, 10, 12, 10)
        search.setSpacing(8)
        icon = QLabel(search_row)
        from ..design.themed_icons import themed_icon
        icon.setPixmap(themed_icon("fa5s.magic", "accent").pixmap(16, 16))
        search.addWidget(icon)
        self.query = QLineEdit(search_row)
        self.query.setObjectName("aiPaletteQuery")
        self.query.setPlaceholderText("想让 AI 做什么？例如：断句、翻译、修轴")
        self.query.setClearButtonEnabled(False)
        search.addWidget(self.query, 1)
        self.scope_chip = QPushButton(search_row)
        self.scope_chip.setObjectName("aiPaletteScope")
        self.scope_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.scope_chip.setToolTip("Tab 换范围")
        self.scope_chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scope_chip.clicked.connect(lambda: self.cycle_scope(1))
        search.addWidget(self.scope_chip)
        self.keycap = QLabel(self._key_text(), search_row)
        self.keycap.setObjectName("aiPaletteKeycap")
        search.addWidget(self.keycap)
        card.addWidget(search_row)

        self.scroll = QScrollArea(self.card)
        self.scroll.setObjectName("aiPaletteScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setFixedHeight(LIST_HEIGHT)
        card.addWidget(self.scroll)

        footer_row = QFrame(self.card)
        footer_row.setObjectName("aiPaletteFooterRow")
        footer = QHBoxLayout(footer_row)
        footer.setContentsMargins(14, 7, 12, 8)
        footer.setSpacing(10)
        self.footer = QLabel("↑ ↓ ← → 选择　Enter 运行　Tab 换范围　Esc 关闭", footer_row)
        self.footer.setObjectName("aiPaletteFooter")
        footer.addWidget(self.footer, 1)
        self.status_button = QPushButton(footer_row)
        self.status_button.setObjectName("aiStatusButton")
        self.status_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.status_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_text = QLabel(footer_row)
        self.status_text.setObjectName("aiStatusText")
        footer.addWidget(self.status_text)
        footer.addWidget(self.status_button)
        self._status_callback = None
        self.status_button.clicked.connect(self._status_clicked)
        card.addWidget(footer_row)

        self.rows: list[AiActionRow] = []
        self.current = -1
        self.query.installEventFilter(self)
        self.query.textChanged.connect(self.rebuild)
        self.setStyleSheet(palette_qss())
        self._update_scope_chip()
        self._refresh_status()
        self.rebuild()

    # -------------------------------------------------------------- facts
    def _initial_scope(self) -> str:
        panel = getattr(self.page, "ai_actions_page", None)
        if panel is not None and panel.isVisible():
            return panel.scope()
        return catalog.default_scope(self.page)

    def _key_text(self) -> str:
        getter = getattr(self.page, "_shortcut_key_text", None)
        try:
            text = getter("ai_palette") if callable(getter) else ""
        except Exception:  # noqa: BLE001
            text = ""
        return str(text or "Ctrl+/")

    def scope(self) -> str:
        return self._scope

    def cycle_scope(self, step: int) -> None:
        index = catalog.SCOPES.index(self._scope)
        self._scope = catalog.SCOPES[(index + step) % len(catalog.SCOPES)]
        self._update_scope_chip()
        self._refresh_reasons()

    def _update_scope_chip(self) -> None:
        self.scope_chip.setText(str(tr("范围：{scope}", scope=catalog.scope_label(self.page, self._scope))))

    def _refresh_status(self) -> None:
        lines = catalog.status_lines(self.page)
        text, label, callback = lines[0] if lines else ("", "", None)
        self.status_text.setText(text)
        self.status_text.setVisible(bool(text))
        self.status_button.setText(label)
        self.status_button.setVisible(bool(label and callback))
        self._status_callback = callback

    def _status_clicked(self) -> None:
        callback = self._status_callback
        self.close()
        if callback is not None:
            QTimer.singleShot(0, callback)

    # -------------------------------------------------------------- list
    def rebuild(self, *_):
        """Typed text: one list of results. Empty: 最近使用 (full rows) above the three groups
        side by side (design ③: compact rows, the description in the tooltip)."""
        body = QWidget()
        body.setObjectName("aiPaletteList")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 2, 8, 8)
        layout.setSpacing(2)
        self.rows = []
        text = self.query.text().strip()

        def add_row(action, target, column=-1, compact=False):
            row = AiActionRow(action, body)
            if row.more is not None:   # variants live on the left page's row
                row.more.hide()
            row.column, row.hint = column, None
            if compact:
                row.setProperty("compact", True)
                row.caption.hide()
                row.setFixedHeight(30)
            else:
                row.hint = QLabel("↵ 运行", row)
                row.hint.setObjectName("aiRunHint")
                row.hint.hide()
                row.layout().addWidget(row.hint)
            row.activated.connect(self.run)
            target.addWidget(row)
            self.rows.append(row)

        def header(title, target):
            label = QLabel(title, body)
            label.setObjectName("aiGroupHeader")
            target.addWidget(label)

        if text:
            results = catalog.search(text)
            if results:
                header("结果", layout)
            for action in results:
                add_row(action, layout)
        else:
            recent = catalog.recent_actions(self.page)
            if recent:
                header("最近使用", layout)
                for action in recent:
                    add_row(action, layout)
                divider = QFrame(body)
                divider.setObjectName("aiPaletteDivider")
                divider.setFixedHeight(1)
                layout.addSpacing(4)
                layout.addWidget(divider)
            columns = QHBoxLayout()
            columns.setSpacing(10)
            for index, groups in enumerate(catalog.columns()):
                column = QVBoxLayout()
                column.setSpacing(2)
                for title, actions in groups:
                    header(title, column)
                    for action in actions:
                        add_row(action, column, index, compact=True)
                column.addStretch(1)
                columns.addLayout(column, 1)
            layout.addLayout(columns)
        if not self.rows:
            empty = QLabel("没有找到对应的 AI 功能；换个说法试试，例如「修轴」「翻译」", body)
            empty.setObjectName("aiPaletteEmpty")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        layout.addStretch(1)
        self.scroll.setWidget(body)
        self._refresh_reasons()
        self.current = -1
        self._move(1, start=-1)

    def _move_column(self, step: int) -> bool:
        """← → between the three group columns, keeping the row position."""
        if self.query.text() or not (0 <= self.current < len(self.rows)):
            return False
        row = self.rows[self.current]
        columns = sorted({item.column for item in self.rows if item.column >= 0})
        if not columns:
            return False
        if row.column < 0:
            wanted, position = columns[0 if step > 0 else -1], 0
        else:
            wanted = columns[(columns.index(row.column) + step) % len(columns)]
            position = [item for item in self.rows if item.column == row.column].index(row)
        targets = [index for index, item in enumerate(self.rows) if item.column == wanted and item.isEnabled()]
        if not targets:
            return True
        same = [index for index in targets if [i for i, item in enumerate(self.rows)
                                                 if item.column == wanted].index(index) >= position]
        self._set_current(same[0] if same else targets[-1])
        return True

    def _refresh_reasons(self) -> None:
        for row in self.rows:
            row.set_reason(catalog.availability(self.page, row.action, self._scope))
        if 0 <= self.current < len(self.rows) and not self.rows[self.current].isEnabled():
            self._move(1, start=-1)   # the first row that can run in the new scope

    def _move(self, step: int, start: int | None = None) -> None:
        if not self.rows:
            self.current = -1
            return
        index = self.current if start is None else start
        for _ in range(len(self.rows)):
            index = (index + step) % len(self.rows)
            if self.rows[index].isEnabled():
                break
        else:
            index = max(0, min(len(self.rows) - 1, (self.current if self.current >= 0 else 0)))
        self._set_current(index)

    def _set_current(self, index: int) -> None:
        for position, row in enumerate(self.rows):
            wanted = position == index
            if bool(row.property("current")) != wanted:
                row.setProperty("current", wanted)
                row.style().unpolish(row)
                row.style().polish(row)
        for position, row in enumerate(self.rows):
            if getattr(row, "hint", None) is not None:
                row.hint.setVisible(position == index)
        self.current = index
        if 0 <= index < len(self.rows):
            self.scroll.ensureWidgetVisible(self.rows[index], 0, 8)

    def current_action(self):
        return self.rows[self.current].action if 0 <= self.current < len(self.rows) else None

    def run(self, action_id: str | None = None) -> bool:
        action = catalog.BY_ID.get(action_id) if action_id else self.current_action()
        if action is None:
            return False
        reason = catalog.availability(self.page, action, self._scope)
        if reason:
            self.footer.setText(f"{action.title}：{reason}")
            return False
        page, scope = self.page, self._scope
        self.close()
        QTimer.singleShot(0, lambda: catalog.run_action(page, action, scope))
        return True

    # -------------------------------------------------------------- Qt
    def open_over(self) -> None:
        host = self.page.window() if self.page is not None else None
        if host is not None:
            geometry = host.frameGeometry() if host.isWindow() else QRect(host.mapToGlobal(QPoint()), host.size())
            self.setGeometry(geometry)
        else:
            self.resize(1200, 800)
        self._place_card()
        self.show()
        self.raise_()
        self.activateWindow()
        self.query.setFocus(Qt.FocusReason.PopupFocusReason)

    def _place_card(self) -> None:
        self.card.adjustSize()
        width = min(CARD_WIDTH, max(360, self.width() - 32))
        self.card.setFixedWidth(width)
        x = (self.width() - width) // 2
        y = max(16, round(self.height() * 0.14))
        self.card.move(x, y)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_card()

    def paintEvent(self, event):
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        color = QColor(theme.overlay_scrim or "#000000")
        if color.alpha() == 255:
            color.setAlpha(110)
        painter = QPainter(self)
        painter.fillRect(self.rect(), color)

    def mousePressEvent(self, event):
        if not self.card.geometry().contains(event.position().toPoint()):
            self.close()
            event.accept()
            return
        super().mousePressEvent(event)

    def eventFilter(self, watched, event):
        if watched is self.query and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                self._move(1)
            elif key == Qt.Key.Key_Up:
                self._move(-1)
            elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self._move_column(
                    1 if key == Qt.Key.Key_Right else -1):
                pass
            elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run()
            elif key == Qt.Key.Key_Escape:
                self.close()
            elif key == Qt.Key.Key_Tab and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.cycle_scope(1)
            elif key == Qt.Key.Key_Backtab or (key == Qt.Key.Key_Tab
                                               and event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.cycle_scope(-1)
            else:
                return False
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


def open_ai_palette(page, scope: str | None = None) -> AiCommandPalette:
    existing = getattr(page, "_ai_palette", None)
    try:
        if existing is not None and existing.isVisible():
            existing.close()
    except RuntimeError:
        pass
    palette = AiCommandPalette(page, scope)
    page._ai_palette = palette
    palette.open_over()
    return palette
