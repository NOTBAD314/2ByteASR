"""The left「AI」page beside 字幕列表 (2026-12-03, user approved 合并版 ③).

Top to bottom: 「对哪些字幕做」with 整个工程 / 选中 N 条 / 入点到出点; the actions in three
groups (文字 / 时间与识别 / 画面); a status area for the running or last job and a missing model.
2026-12-04 (user: too many words in one flat list, nothing told the parts apart): each group is
a card of its own colour with a headline saying what it is for, and every action is a two-line
tile -- a coloured icon block, a bold name, what it does underneath. Rows that
cannot run in the picked scope stay, muted, with the reason in place of the description.
The catalog and its handlers are ``ai_actions``; colours come from the active theme.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from . import ai_actions as catalog
from .ai_actions import INOUT, PROJECT, SELECTED

REFRESH_MS = 800
# group -> (tone for the stylesheet, icon colour role, what the group is for)
GROUP_TONES = {"文字": ("text", "accent", "改错字、清口癖、断句、翻译"),
               "时间与识别": ("time", "zone_content", "对齐时间、重新听这段声音"),
               "画面": ("picture", "warning", "读画面里的字、给字幕做设计")}
GROUP_ICONS = {"文字": "fa5s.font", "时间与识别": "fa5s.wave-square", "画面": "fa5s.image"}


def theme_qss(theme=None) -> str:
    from ..design.studio_theme import _active_theme
    t = _active_theme(theme)
    return f"""
QWidget#aiActionsPage {{ background: {t.panel}; }}
QWidget#aiActionsList {{ background: transparent; }}
QScrollArea#aiActionsScroll {{ background: transparent; border: 0; }}
QLabel#aiScopeCaption {{ color: {t.text_muted}; font-size: 11px; }}
QFrame#aiGroupCard {{ background: transparent; border: 0; }}
QFrame#aiGroupHead {{ background: transparent; border: 0; }}
QLabel#aiGroupHeader {{ color: {t.text}; font-size: 13px; font-weight: 800; background: transparent; }}
QLabel#aiGroupHint {{ color: {t.text_secondary}; font-size: 11px; background: transparent; }}
QFrame#aiActionRow {{ background: {t.surface_elevated}; border: 1px solid transparent; border-radius: 10px; }}
QFrame#aiActionRow:hover {{ background: {t.selected}; border-color: {t.accent}; }}
QFrame#aiActionRow[current="true"] {{ background: {t.selected}; border-color: {t.accent}; }}
QLabel#aiActionIcon {{ border-radius: 9px; }}
QLabel#aiActionIcon[tone="text"] {{ background: {t.accent_soft}; }}
QLabel#aiActionIcon[tone="time"] {{ background: {t.info_soft}; }}
QLabel#aiActionIcon[tone="picture"] {{ background: {t.warning_soft}; }}
QLabel#aiActionIcon[off="true"] {{ background: {t.input_surface}; }}
QFrame#aiActionRow QLabel#aiActionTitle {{ color: {t.text}; font-size: 13px; font-weight: 700; background: transparent; }}
QFrame#aiActionRow QLabel#aiActionCaption {{ color: {t.text_muted}; font-size: 11px; background: transparent; }}
QFrame#aiActionRow QLabel#aiActionTitle[off="true"] {{ color: {t.text_muted}; font-weight: 600; }}
QLabel#aiActionGo {{ color: {t.text_muted}; background: transparent; }}
QToolButton#aiActionMore {{ background: transparent; border: 0; border-radius: 6px; color: {t.text_muted}; padding: 0 4px; }}
QToolButton#aiActionMore:hover {{ background: {t.accent_soft}; color: {t.text}; }}
QFrame#aiStatusArea {{ background: transparent; border-top: 1px solid {t.border}; }}
QLabel#aiStatusText {{ color: {t.text_secondary}; font-size: 12px; }}
QPushButton#aiStatusButton {{ background: {t.accent_soft}; color: {t.accent_text or t.text}; border: 0;
    border-radius: 10px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}
QPushButton#aiStatusButton:hover {{ background: {t.accent}; color: {t.text_on_accent or t.text}; }}
"""


def _icon_pixmap(name: str, role: str, size: int = 16):
    from ..design.themed_icons import themed_icon
    return themed_icon(name, role).pixmap(QSize(size, size))


class AiActionRow(QFrame):
    """One action: icon, title, one line of description; click runs it."""

    activated = Signal(str)

    def __init__(self, action: catalog.AiAction, parent=None):
        super().__init__(parent)
        from ..design.elided_label import ElidedLabel
        self.action = action
        self.setObjectName("aiActionRow")
        self.setFixedHeight(48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tone = GROUP_TONES.get(action.group, ("text", "accent", ""))
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 6, 0)
        row.setSpacing(10)
        self.icon = QLabel(self)
        self.icon.setObjectName("aiActionIcon")
        self.icon.setProperty("tone", self.tone[0])
        self.icon.setFixedSize(32, 32)
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon)
        words = QVBoxLayout()
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(1)
        words.addStretch(1)
        self.title = QLabel(action.title, self)
        self.title.setObjectName("aiActionTitle")
        words.addWidget(self.title)
        self.caption = ElidedLabel(action.caption, self, mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.caption.setObjectName("aiActionCaption")
        words.addWidget(self.caption)
        words.addStretch(1)
        row.addLayout(words, 1)
        self.more = None
        if action.variants is not None:
            self.more = QToolButton(self)
            self.more.setObjectName("aiActionMore")
            self.more.setText("⋯")
            self.more.setToolTip("更多做法")
            self.more.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(self.more)
        self.reason = ""
        self.paint_icon()

    def paint_icon(self):
        self.icon.setPixmap(_icon_pixmap(self.action.icon, "muted" if self.reason else self.tone[1]))
        # On the labels themselves: Qt does not restyle a child when only its parent's
        # :disabled state changes, which left every title grey once a row had been off.
        off = bool(self.reason)
        for label in (self.icon, self.title):
            if label.property("off") != off:
                label.setProperty("off", off)
                label.style().unpolish(label)
                label.style().polish(label)

    def set_reason(self, reason: str):
        if reason == self.reason and self.isEnabled() == (not reason):
            return
        self.reason = reason
        self.setEnabled(not reason)
        if self.more is not None:
            self.more.setEnabled(True)   # the variants keep their own availability
        self.caption.setText(reason or self.action.caption)
        self.setToolTip(f"{self.action.title}：{reason}" if reason else f"{self.action.title} — {self.action.caption}")
        self.paint_icon()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(
                event.position().toPoint()):
            self.activated.emit(self.action.id)
            event.accept()
            return
        super().mouseReleaseEvent(event)


def variants_menu(page, action: catalog.AiAction, parent):
    """The row's 更多 menu: the rare variants, each disabled with its reason."""
    from ..design.rich_menu import add_rich
    from ..design.studio_theme import create_studio_menu
    from ..design.themed_icons import themed_icon
    menu = create_studio_menu(parent, theme_on_show=True)
    menu.setObjectName("aiVariantsMenu")
    for variant in action.variants(page):
        try:
            reason = variant.available(page) or ""
        except Exception as exc:  # noqa: BLE001
            reason = str(exc) or "暂时不能运行"
        item = add_rich(menu, themed_icon(action.icon, "accent"), variant.title, reason or variant.caption,
                        lambda run=variant.run: (catalog.remember(page, action, SELECTED), run()))
        item.setEnabled(not reason)
    return menu


class AiActionsPage(QWidget):
    """Scope first, then the grouped actions, then the job status."""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName("aiActionsPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        head = QVBoxLayout()
        head.setContentsMargins(10, 8, 10, 8)
        head.setSpacing(6)
        caption = QLabel("对哪些字幕做", self)
        caption.setObjectName("aiScopeCaption")
        head.addWidget(caption)
        from ..design.soft_widgets import SegmentedControl
        self.scope_combo = QComboBox(self)
        for scope in catalog.SCOPES:
            self.scope_combo.addItem(catalog.scope_label(page, scope), scope)
        self.scope_segments = SegmentedControl(self.scope_combo, self)
        self.scope_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        head.addWidget(self.scope_segments)
        layout.addLayout(head)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("aiActionsScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("aiActionsList")
        cards = QVBoxLayout(body)
        cards.setContentsMargins(10, 2, 10, 10)
        cards.setSpacing(12)
        self.rows: dict[str, AiActionRow] = {}
        self.group_cards: dict[str, QFrame] = {}
        self._group_icons: list[tuple] = []
        for group, actions in catalog.grouped():
            tone, role, hint = GROUP_TONES.get(group, ("text", "accent", ""))
            card = QFrame(body)
            card.setObjectName("aiGroupCard")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            rows = QVBoxLayout(card)
            # 2026-12-04 (user, twice): each action sits on its own plate, and the group around
            # them has no box of its own -- a frame holding framed rows read as boxes in boxes.
            rows.setContentsMargins(0, 0, 0, 0)
            rows.setSpacing(5)
            head = QFrame(card)
            head.setObjectName("aiGroupHead")
            head.setProperty("tone", tone)
            head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            head.setFixedHeight(26)
            line = QHBoxLayout(head)
            line.setContentsMargins(4, 0, 4, 0)
            line.setSpacing(8)
            glyph = QLabel(head)
            glyph.setFixedSize(14, 14)
            self._group_icons.append((glyph, GROUP_ICONS.get(group, "fa5s.magic"), role))
            line.addWidget(glyph)
            header = QLabel(group, head)
            header.setObjectName("aiGroupHeader")
            line.addWidget(header)
            from ..design.elided_label import ElidedLabel
            words = ElidedLabel(hint, head, mode=Qt.TextElideMode.ElideRight, minimum=20)
            words.setObjectName("aiGroupHint")
            line.addWidget(words, 1)
            rows.addWidget(head)
            for action in actions:
                row = AiActionRow(action, card)
                row.activated.connect(self.run)
                if row.more is not None:
                    row.more.clicked.connect(lambda _checked=False, row=row: self.show_variants(row))
                holder = QHBoxLayout()
                holder.setContentsMargins(0, 0, 0, 0)
                holder.addWidget(row)
                rows.addLayout(holder)
                self.rows[action.id] = row
            cards.addWidget(card)
            self.group_cards[group] = card
        cards.addStretch(1)
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)

        self.status_area = QFrame(self)
        self.status_area.setObjectName("aiStatusArea")
        self.status_layout = QVBoxLayout(self.status_area)
        self.status_layout.setContentsMargins(12, 6, 10, 8)
        self.status_layout.setSpacing(4)
        layout.addWidget(self.status_area)
        self._status_rows: list[tuple] = []

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self.apply_theme()
        self.refresh()

    # -------------------------------------------------------------- state
    def scope(self) -> str:
        return str(self.scope_combo.currentData() or PROJECT)

    def set_scope(self, scope: str) -> None:
        index = self.scope_combo.findData(scope)
        if index >= 0:
            self.scope_combo.setCurrentIndex(index)

    def refresh(self) -> None:
        page = self.page
        # The count in 「选中 N 条」 changes with the selection. SegmentedControl rebuilds
        # (deletes) its buttons when an item's text changes, which crashes when it happens
        # inside a show or a click on one of them; so the model stays quiet and the
        # button gets the new words directly.
        model = self.scope_combo.model()
        for index, scope in enumerate(catalog.SCOPES):
            text = catalog.scope_label(page, scope)
            if self.scope_combo.itemText(index) != text:
                blocked = model.blockSignals(True)
                try:
                    self.scope_combo.setItemText(index, text)
                finally:
                    model.blockSignals(blocked)
                buttons = self.scope_segments.buttons
                if index < len(buttons):
                    buttons[index].setText(text)
        scope = self.scope()
        for action_id, row in self.rows.items():
            row.set_reason(catalog.availability(page, catalog.BY_ID[action_id], scope))
        self._refresh_status()

    def _refresh_status(self) -> None:
        lines = catalog.status_lines(self.page)
        if [(text, label) for text, label, _ in lines] == [(row[0], row[1]) for row in self._status_rows]:
            # Same words: keep the widgets, take the fresh callbacks.
            self._status_rows = [(text, label, callback, row[3])
                                 for (text, label, callback), row in zip(lines, self._status_rows)]
            return
        while self.status_layout.count():
            item = self.status_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:   # hide now: deleteLater alone left the old line painted
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._status_rows = []
        for text, label, callback in lines:
            holder = QWidget(self.status_area)
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            words = QLabel(text, holder)
            words.setObjectName("aiStatusText")
            line.addWidget(words, 1)
            button = None
            if label and callback is not None:
                button = QPushButton(label, holder)
                button.setObjectName("aiStatusButton")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _checked=False, index=len(self._status_rows): self._status_clicked(index))
                line.addWidget(button)
            self.status_layout.addWidget(holder)
            self._status_rows.append((text, label, callback, button))
        self.status_area.setVisible(bool(lines))

    def _status_clicked(self, index: int) -> None:
        if 0 <= index < len(self._status_rows):
            callback = self._status_rows[index][2]
            if callback is not None:
                callback()
                QTimer.singleShot(0, self.refresh)

    # -------------------------------------------------------------- actions
    def run(self, action_id: str) -> bool:
        action = catalog.BY_ID[action_id]
        done = catalog.run_action(self.page, action, self.scope())
        QTimer.singleShot(0, self.refresh)
        return done

    def show_variants(self, row: AiActionRow):
        menu = variants_menu(self.page, row.action, row)
        menu.aboutToHide.connect(lambda: QTimer.singleShot(0, self.refresh))
        menu.popup(row.more.mapToGlobal(row.more.rect().bottomLeft()))
        return menu

    # -------------------------------------------------------------- Qt
    def apply_theme(self) -> None:
        self.setStyleSheet(theme_qss())
        for row in self.rows.values():
            row.paint_icon()
        for glyph, name, role in self._group_icons:
            glyph.setPixmap(_icon_pixmap(name, role, 14))

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()
        QTimer.singleShot(0, self._shown)   # never change widgets inside the show cascade

    def _shown(self):
        if not self.isVisible():
            return
        if self.scope() == PROJECT and catalog.default_scope(self.page) == SELECTED:
            self.set_scope(SELECTED)
        self.refresh()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not getattr(self, "_theming", False):
            self._theming = True
            try:
                self.apply_theme()
            finally:
                self._theming = False


def show_ai_actions_page(page, scope: str | None = None) -> None:
    """Open the left AI page (the「AI 工具」button and the palette's 打开 AI 页 use it)."""
    panel = getattr(page, "ai_actions_page", None)
    tabs = getattr(page, "source_tabs", None)
    if panel is None or tabs is None:
        return
    setter = getattr(page, "_set_major_panel_visible", None)
    if callable(setter) and not tabs.isVisible():
        setter("cue_list", True)
    tabs.setCurrentWidget(panel)
    if scope in catalog.SCOPES:
        panel.set_scope(scope)
    panel.refresh()


__all__ = ["AiActionsPage", "AiActionRow", "show_ai_actions_page", "variants_menu", "INOUT"]
