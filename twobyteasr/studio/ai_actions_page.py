"""The left「AI」page beside 字幕列表 (2026-12-03, user approved 合并版 ③).

Top to bottom: 「对哪些字幕做」with 整个工程 / 选中 N 条 / 入点到出点; the actions in four groups
(文字处理 / 时间与识别 / 画面与素材 / 其他); a status area for the running or last job and a missing model.

2026-12-23 (user: a stack of big white plates with empty space): a group is one quiet panel in the
theme's own tone, and an action is a 38 px row in it with no plate of its own -- an icon, the name
and a few words (``catalog.SHORT``); the whole sentence is the row's tooltip. Where every name and its
few words fit twice, the rows stand in two columns; a narrow list or a long interface language keeps
one. Rows that cannot run in the picked scope stay, muted, with the reason in place of the words; a
row whose job is running says so in the accent. The catalog and its handlers are ``ai_actions``;
colours come from the active theme.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)

from . import ai_actions as catalog
from .ai_actions import INOUT, PROJECT, SELECTED
from ..design.elided_label import ElidedLabel
from ..i18n import bind_text, tr

REFRESH_MS = 800
ROW, PALETTE_ROW = 38, 48                 # px: a row of this page; a result in the AI 指令框, which has room for the sentence
ICON = 24
EDGE, GAP, INSET = 10, 8, 6               # px: beside the groups, between them, inside them
# group -> (tone for the stylesheet, icon colour role, what the group is for)
GROUP_TONES = {catalog.TEXT: ("text", "accent", "改错字、清口癖、断句、翻译"),
               catalog.TIME: ("time", "zone_content", "对齐时间、重新听这段声音"),
               catalog.PICTURE: ("picture", "warning", "读画面里的字、配画面、给字幕做设计"),
               catalog.OTHER: ("other", "secondary", "整理资料和选片，不改字幕")}
GROUP_ICONS = {catalog.TEXT: "fa5s.font", catalog.TIME: "fa5s.wave-square", catalog.PICTURE: "fa5s.image",
               catalog.OTHER: "fa5s.shapes"}


def theme_qss(theme=None) -> str:
    from ..design.studio_theme import _active_theme
    from ..design.tray_colours import tray_colours
    from ..design.ui_theme import blend_hex
    t = _active_theme(theme)
    c = tray_colours(t)
    group = blend_hex(t.panel, t.surface, 0.55)
    hover, down = blend_hex(group, t.text, 0.07), blend_hex(group, t.text, 0.13)
    return f"""
QWidget#aiActionsPage {{ background: {t.panel}; }}
QWidget#aiActionsList {{ background: transparent; }}
QScrollArea#aiActionsScroll {{ background: transparent; border: 0; }}
QLabel#aiScopeCaption {{ color: {t.text_muted}; font-size: 11px; }}
QFrame#aiGroupCard {{ background: {group}; border: 1px solid {c.card_line}; border-radius: 12px; }}
QFrame#aiGroupHead {{ background: transparent; border: 0; }}
QLabel#aiGroupHeader {{ color: {t.text}; font-size: 13px; font-weight: 800; background: transparent; }}
QFrame#aiGroupCard QLabel#aiGroupHeader {{ color: {t.text_secondary}; font-size: 12px; }}
QFrame#aiActionRow {{ background: transparent; border: 1px solid transparent; border-radius: 9px; }}
QFrame#aiActionRow:hover {{ background: {hover}; }}
QFrame#aiActionRow:focus {{ border-color: {t.focus}; }}
QFrame#aiActionRow[pressed="true"] {{ background: {down}; }}
QFrame#aiActionRow:disabled {{ background: transparent; }}
QFrame#aiActionRow[current="true"] {{ background: {t.selected}; border-color: {t.accent}; }}
QFrame#aiActionRow[busy="true"] {{ background: {t.accent_soft}; }}
QLabel#aiActionIcon {{ border-radius: 8px; }}
QLabel#aiActionIcon[tone="text"] {{ background: {t.accent_soft}; }}
QLabel#aiActionIcon[tone="time"] {{ background: {t.info_soft}; }}
QLabel#aiActionIcon[tone="picture"] {{ background: {t.warning_soft}; }}
QLabel#aiActionIcon[tone="other"] {{ background: {t.input_surface}; }}
QLabel#aiActionIcon[off="true"] {{ background: transparent; }}
QFrame#aiActionRow QLabel#aiActionTitle {{ color: {t.text}; font-size: 13px; font-weight: 700; background: transparent; }}
QFrame#aiActionRow QLabel#aiActionCaption {{ color: {t.text_muted}; font-size: 11px; background: transparent; }}
QFrame#aiActionRow QLabel#aiActionTitle[off="true"] {{ color: {t.text_muted}; font-weight: 600; }}
QFrame#aiActionRow[busy="true"] QLabel#aiActionCaption {{ color: {t.accent_text or t.text}; font-weight: 700; }}
QToolButton#aiActionMore {{ background: transparent; border: 0; border-radius: 6px; color: {t.text_muted}; padding: 0 4px; }}
QToolButton#aiActionMore:hover {{ background: {t.accent_soft}; color: {t.text}; }}
QFrame#aiStatusArea {{ background: transparent; border-top: 1px solid {t.border}; }}
QLabel#aiStatusText {{ color: {t.text_secondary}; font-size: 12px; }}
QPushButton#aiStatusButton {{ background: {t.accent_soft}; color: {t.accent_text or t.text}; border: 0;
    border-radius: 9px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}
QPushButton#aiStatusButton:hover {{ background: {t.accent}; color: {t.text_on_accent or t.text}; }}
"""


def _icon_pixmap(name: str, role: str, size: int = 16):
    from ..design.themed_icons import themed_icon
    return themed_icon(name, role).pixmap(QSize(size, size))


class _Words(ElidedLabel):
    """Cut with 「…」 where it does not fit; the tooltip is the row's, which has the whole sentence."""

    def __init__(self, text, parent, minimum):
        super().__init__("", parent, mode=Qt.TextElideMode.ElideRight, minimum=minimum)
        bind_text(self, text)

    def setText(self, text) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self.setToolTip("")


class AiActionRow(QFrame):
    """One action: icon, name, a line under it; click (or Enter) runs it. ``brief``: this page's short row."""

    activated = Signal(str)

    def __init__(self, action: catalog.AiAction, parent=None, *, brief=False):
        super().__init__(parent)
        self.action = action
        self.words = (catalog.SHORT.get(action.id) if brief else "") or action.caption
        self.setObjectName("aiActionRow")
        self.setFixedHeight(ROW if brief else PALETTE_ROW)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if brief:
            self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.tone = GROUP_TONES.get(action.group, ("text", "accent", ""))
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 0, 4, 0)
        row.setSpacing(8 if brief else 10)
        self.icon = QLabel(self)
        self.icon.setObjectName("aiActionIcon")
        self.icon.setProperty("tone", self.tone[0])
        self.icon.setFixedSize(*((ICON, ICON) if brief else (32, 32)))
        self.icon_size = 14 if brief else 16
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.icon)
        words = QVBoxLayout()
        words.setContentsMargins(0, 0, 0, 0)
        words.setSpacing(0 if brief else 1)
        words.addStretch(1)
        self.title = _Words(action.title, self, 60)
        self.title.setObjectName("aiActionTitle")
        words.addWidget(self.title)
        self.caption = _Words(self.words, self, 40)
        self.caption.setObjectName("aiActionCaption")
        words.addWidget(self.caption)
        words.addStretch(1)
        row.addLayout(words, 1)
        self.more = None
        if action.variants is not None:
            self.more = QToolButton(self)
            self.more.setObjectName("aiActionMore")
            self.more.setText("⋯")
            bind_text(self.more, "更多做法", property="toolTip")
            bind_text(self.more, "更多做法", property="accessibleName")
            self.more.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(self.more)
        self.reason = self.running = ""
        self._said = None
        self.paint_icon()

    def _set(self, name: str, value, widget=None) -> None:
        widget = widget or self
        if widget.property(name) != value:
            widget.setProperty(name, value)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def paint_icon(self):
        role = "accent" if self.running else "muted" if self.reason else self.tone[1]
        name = "fa5s.hourglass-half" if self.running else self.action.icon
        self.icon.setPixmap(_icon_pixmap(name, role, self.icon_size))
        # On the labels themselves: Qt does not restyle a child when only its parent's
        # :disabled state changes, which left every title grey once a row had been off.
        off = bool(self.reason) and not self.running
        for label in (self.icon, self.title):
            self._set("off", off, label)

    def set_reason(self, reason: str, running: str = ""):
        """``reason``: why it cannot run in the picked scope, '' when it can. ``running``: what its job is doing now."""
        from ..i18n import current_language
        said = (reason, running, current_language())
        if said == self._said and self.isEnabled() == (not reason):
            return
        self._said, self.reason, self.running = said, reason, running
        self.setEnabled(not reason)
        if self.more is not None:
            self.more.setEnabled(True)   # the variants keep their own availability
        bind_text(self.caption, running or reason or self.words)
        now = running or reason
        self.setToolTip(f"{tr(self.action.title)}\n{tr(self.action.caption)}" + (f"\n{tr(now)}" if now else ""))
        self.setAccessibleName(str(tr(self.action.title)))
        self.setAccessibleDescription(str(tr(now or self.action.caption)))
        self._set("busy", bool(running))
        if running:
            self.caption.style().unpolish(self.caption); self.caption.style().polish(self.caption)
        self.paint_icon()

    def needed_width(self) -> int:
        """The width that shows the name and its few words whole."""
        self.title.ensurePolished(); self.caption.ensurePolished()
        words = max(self.title.fontMetrics().horizontalAdvance(self.title.text()),
                    self.caption.fontMetrics().horizontalAdvance(str(tr(self.words)))) + 6
        margins, spacing = self.layout().contentsMargins(), self.layout().spacing()
        more = self.more.sizeHint().width() + spacing if self.more is not None else 0
        return margins.left() + margins.right() + self.icon.width() + spacing + words + more + 2

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._set("pressed", True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._set("pressed", False)
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled() and self.rect().contains(
                event.position().toPoint()):
            self.activated.emit(self.action.id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.isEnabled() and self.hasFocus():
            self.activated.emit(self.action.id)
            event.accept()
            return
        super().keyPressEvent(event)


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
        item = add_rich(menu, themed_icon(action.icon, "accent"), str(tr(variant.title)), str(tr(reason or variant.caption)),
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
        head.setContentsMargins(EDGE, 6, EDGE, 6)
        head.setSpacing(4)
        caption = bind_text(QLabel(self), "对哪些字幕做")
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
        cards.setContentsMargins(EDGE, 2, EDGE, EDGE)
        cards.setSpacing(GAP)
        self.rows: dict[str, AiActionRow] = {}
        self.group_cards: dict[str, QFrame] = {}
        self.columns = 0
        self._grids: list[tuple] = []
        self._group_icons: list[tuple] = []
        for group, actions in catalog.grouped():
            tone, role, hint = GROUP_TONES.get(group, ("text", "accent", ""))
            card = QFrame(body)
            card.setObjectName("aiGroupCard")
            card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            inside = QVBoxLayout(card)
            # 2026-12-04 (user, twice): framed rows inside a frame read as boxes in boxes. The group has the only
            # frame here; its rows are flat and take a ground when they are pointed at.
            inside.setContentsMargins(INSET, 4, INSET, INSET)
            inside.setSpacing(1)
            head = QFrame(card)
            head.setObjectName("aiGroupHead")
            head.setProperty("tone", tone)
            head.setFixedHeight(22)
            bind_text(head, hint, property="toolTip")
            line = QHBoxLayout(head)
            line.setContentsMargins(6, 0, 6, 0)
            line.setSpacing(6)
            glyph = QLabel(head)
            glyph.setFixedSize(12, 12)
            self._group_icons.append((glyph, GROUP_ICONS.get(group, "fa5s.magic"), role))
            line.addWidget(glyph)
            header = bind_text(QLabel(head), group)
            header.setObjectName("aiGroupHeader")
            line.addWidget(header)
            line.addStretch(1)
            inside.addWidget(head)
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(1)
            inside.addLayout(grid)
            made = []
            for action in actions:
                row = AiActionRow(action, card, brief=True)
                row.activated.connect(self.run)
                if row.more is not None:
                    row.more.clicked.connect(lambda _checked=False, row=row: self.show_variants(row))
                made.append(row)
                self.rows[action.id] = row
            self._grids.append((grid, made))
            cards.addWidget(card)
            self.group_cards[group] = card
        cards.addStretch(1)
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)

        self.status_area = QFrame(self)
        self.status_area.setObjectName("aiStatusArea")
        self.status_layout = QVBoxLayout(self.status_area)
        self.status_layout.setContentsMargins(EDGE + 2, 5, EDGE, 6)
        self.status_layout.setSpacing(4)
        layout.addWidget(self.status_area)
        self._status_rows: list[tuple] = []

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self.apply_theme()
        self.refresh()
        self.reflow()

    # -------------------------------------------------------------- one or two columns
    def columns_for(self, width: int) -> int:
        """Two when every row shows its name and words whole in half of ``width``, else one."""
        half = (width - 2 * EDGE - 2 * INSET - 2 - 1) // 2
        return 2 if self.rows and max(row.needed_width() for row in self.rows.values()) <= half else 1

    def reflow(self) -> None:
        # The page's own width less the scroll bar, shown or not: the list has its width only after this event, and a
        # bar that comes and goes must not swing the answer.
        columns = self.columns_for(self.width() - self.scroll.verticalScrollBar().sizeHint().width())
        if columns == self.columns:
            return
        self.columns = columns
        for grid, rows in self._grids:
            for row in rows:
                grid.removeWidget(row)
            for index, row in enumerate(rows):
                grid.addWidget(row, index // columns, index % columns)
            for column in range(2):
                grid.setColumnStretch(column, 1 if column < columns else 0)
                grid.setColumnMinimumWidth(column, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.reflow()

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
            action = catalog.BY_ID[action_id]
            row.set_reason(catalog.availability(page, action, scope), catalog.busy(page, action))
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
            words = ElidedLabel(str(tr(text)), holder, mode=Qt.TextElideMode.ElideRight, minimum=40)
            words.setObjectName("aiStatusText")
            line.addWidget(words, 1)
            button = None
            if label and callback is not None:
                button = QPushButton(str(tr(label)), holder)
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
            glyph.setPixmap(_icon_pixmap(name, role, 12))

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
        elif event.type() == QEvent.Type.LanguageChange:
            QTimer.singleShot(0, self._new_language)    # after the pass has changed the words

    def _new_language(self):
        self.refresh()
        self.reflow()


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
