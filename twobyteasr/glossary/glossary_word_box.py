"""The one box words go into (2026-12-21, draft 甲「一个框」).

One field takes a word, a list, a whole guide, a table or a file; the words it understood appear under the
text as chips, a click takes one out, one button remembers the rest. ``glossary_words`` does the reading.
The box writes nothing itself: the page saves on ``remember_requested`` and empties the box.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from PySide6.QtCore import QEvent, QSize, Qt, QThread, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QFontMetricsF, QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..design.page_paint import body_font
from ..design.motion_tokens import PAGE_CROSSFADE, easing_curve
from ..design.ui_motion import reduced_motion
from ..i18n import bind_text, tr
from .glossary_plates import BOX_RADIUS, FIELD_RADIUS, InkLabel, LinkButton, Plate, PlateButton, field_colour, px
from .glossary_word_chips import WordChips
from .glossary_words import Found, keep_choices, read_words, readable, words_as_lines
from .term_import_ui import local_file

PLACEHOLDER = '写一个词，或者贴一大段。攻略、更新公告、表格都行，也能把文件拖进来'
READ_AFTER_MS = 120
SIDE_WIDTH, CHIP_ROWS, CHIP_ROWS_TALL = 216, 3, 6


class WordText(QPlainTextEdit):
    """The text. Ctrl+Enter remembers; a file dropped on it goes to the page."""

    enter_pressed = Signal()
    file_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("wordBoxText")
        self.setProperty("uiZoomOwnSize", True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.setFont(body_font(17))

    def apply_ui_zoom(self, _factor) -> None:
        self.setFont(body_font(17))

    def lines_height(self, least: int, most: int) -> int:
        """The height of its lines, between ``least`` and ``most`` of them."""
        lines = int(self.document().size().height() + 0.5)       # a plain document counts its height in lines
        return round(max(least, min(most, lines)) * QFontMetricsF(self.font()).lineSpacing()) + px(6)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.enter_pressed.emit()
            return
        super().keyPressEvent(event)

    def canInsertFromMimeData(self, source) -> bool:  # noqa: N802 - Qt override
        return source is not None and (source.hasUrls() or source.hasText())

    def insertFromMimeData(self, source):  # noqa: N802 - Qt override: pasted text arrives as plain text
        path = local_file(source)
        if path:
            self.file_dropped.emit(path)
        elif source is not None and source.hasText():
            self.insertPlainText(source.text())

    def dropEvent(self, event):  # noqa: N802 - Qt override
        path = local_file(event.mimeData())
        if not path:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        self.file_dropped.emit(path)


class _Picker(QThread):
    """The text AI reads a guide and names its words."""

    done = Signal(object, str)

    def __init__(self, pick, text, parent=None):
        super().__init__(parent)
        self._pick, self._text = pick, text

    def run(self) -> None:
        try:
            self.done.emit(list(self._pick(self._text, self.isInterruptionRequested)), '')
        except Exception as exc:  # noqa: BLE001 - said in the box
            self.done.emit([], ' '.join(str(exc).split())[:200] or type(exc).__name__)


class WordBox(Plate):
    """``existing()``: the library's rows, for what is there already. ``pick_with_ai(text, cancelled)``: the
    words of running text, or None when the page has no AI. ``fills``: takes the height it is given."""

    remember_requested = Signal(object)     # the words that are on
    web_requested = Signal()
    file_requested = Signal()
    file_dropped = Signal(str)
    details_requested = Signal()
    changed = Signal()                      # its text or its words

    def __init__(self, *, existing: Callable[[], Iterable[Mapping]] = tuple, placeholder: str = PLACEHOLDER,
                 fills: bool = False, remember: bool = True, parent=None):
        super().__init__(BOX_RADIUS, lambda home: (home.theme, home.theme_line), parent)
        self.existing, self.fills = existing, fills
        self.pick_with_ai: Callable | None = None
        self.may_pick: Callable[[], bool] = lambda: True        # asked first: is there an AI to do it
        self.found, self.categories, self._picker, self._failed = Found(), {}, None, ''
        self.setObjectName("wordBox")
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding if fills else QSizePolicy.Policy.Fixed)
        self.row = QHBoxLayout(self)
        self._build_field(placeholder)
        self._build_buttons(remember)
        self._read_soon = QTimer(self)
        self._read_soon.setSingleShot(True)
        self._read_soon.setInterval(READ_AFTER_MS)
        self._read_soon.timeout.connect(self.settle)
        self._grow = QVariantAnimation(self)
        self._grow.valueChanged.connect(lambda value: self.setFixedHeight(round(value)))
        self.text.textChanged.connect(self._typed)
        self.text.enter_pressed.connect(self.remember_now)
        self.text.file_dropped.connect(self.file_dropped)
        self.text.installEventFilter(self)
        self.chips.changed.connect(self._chosen)
        self.apply_ui_zoom(1)
        self._show_found()

    # -- its parts
    def _build_field(self, placeholder: str) -> None:
        self.field = Plate(FIELD_RADIUS, self._field_colours)
        self.field_rows = QVBoxLayout(self.field)
        self.text = WordText()
        bind_text(self.text, placeholder, property="placeholderText")
        self.field_rows.addWidget(self.text, 1)
        self.found_area = QWidget()
        self._found_rows = QVBoxLayout(self.found_area)
        self._found_rows.setContentsMargins(0, 0, 0, 0)
        self._head = QHBoxLayout()
        self.found_title = InkLabel("", 15, heavy=True)
        self.found_hint = InkLabel("", 14, lambda home: home.calm.soft)
        self._head.addWidget(self.found_title)
        self._head.addWidget(self.found_hint, 1)
        self.unread_link, self.pick_link, self.stop_link = LinkButton(), LinkButton(), LinkButton()
        bind_text(self.stop_link, '停下')
        for link, answer in ((self.unread_link, self.details_requested.emit), (self.pick_link, self.pick),
                             (self.stop_link, self.stop_picking)):
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.clicked.connect(lambda _checked=False, answer=answer: answer())
            link.hide()
            self._head.addWidget(link)
        self._found_rows.addLayout(self._head)
        self.chips = WordChips()
        self.chip_scroll = QScrollArea()
        self.chip_scroll.setObjectName("wordBoxChips")
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.viewport().setAutoFillBackground(False)
        self.chip_scroll.setWidget(self.chips)
        self.chips.setAutoFillBackground(False)
        self._found_rows.addWidget(self.chip_scroll)
        self.found_area.hide()
        self.field_rows.addWidget(self.found_area)
        self.row.addWidget(self.field, 1)

    def _build_buttons(self, remember: bool) -> None:
        self.side = QVBoxLayout()
        self.remember_button = PlateButton('记住', "fa5s.check", height=54, size=18, radius=17, depth=4, pad=12,
                                           width=SIDE_WIDTH)
        self.web_button = PlateButton('让 AI 上网找', "fa5s.globe-asia", role="nav", width=SIDE_WIDTH, ground="theme")
        self.file_button = PlateButton('选一个文件', "fa5s.folder-open", role="nav", width=SIDE_WIDTH, ground="theme")
        bind_text(self.remember_button, '把打勾的词都记进这本词库（Ctrl+Enter）', property="toolTip")
        bind_text(self.web_button, '联网找官方写法，或者从零整理一整本；找到的词要你点头才算数', property="toolTip")
        bind_text(self.file_button, 'TXT、CSV、Excel、JSON 都行，读进来先给你看', property="toolTip")
        self.side_buttons: list[PlateButton] = []
        for button in (self.remember_button, self.web_button, self.file_button):
            self.add_side_button(button)
        self.remember_button.setVisible(remember)
        self.side.addStretch(1)
        self.row.addLayout(self.side)
        self.remember_button.clicked.connect(lambda: self.remember_now())
        self.web_button.clicked.connect(lambda: self.web_requested.emit())
        self.file_button.clicked.connect(lambda: self.file_requested.emit())

    def add_side_button(self, button: PlateButton) -> None:
        self.side.insertWidget(len(self.side_buttons), button)
        self.side_buttons.append(button)

    # -- sizes
    def _field_colours(self, home):
        return field_colour(home), home.calm.link if self.text.hasFocus() else home.theme_line

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.field.update()
        return super().eventFilter(watched, event)

    def apply_ui_zoom(self, _factor) -> None:
        self.row.setContentsMargins(px(14), px(14), px(14), px(12))
        self.row.setSpacing(px(14))
        self.field_rows.setContentsMargins(px(16), px(12), px(10), px(12))
        self.field_rows.setSpacing(px(8))
        self._head.setContentsMargins(0, 0, px(6), 0)
        self._head.setSpacing(px(10))
        self._found_rows.setSpacing(px(8))
        self.side.setSpacing(px(9))
        self._fit(now=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(900), self.wanted_height())

    def wanted_height(self) -> int:
        """Its height with what is in it now: the buttons' height at least, three rows of chips at most."""
        shown = [button for button in self.side_buttons if not button.isHidden()]
        inner = sum(button.sizeHint().height() for button in shown) + px(9) * max(0, len(shown) - 1)
        if not self.found_area.isHidden():
            chips = self.chips.rows_height(CHIP_ROWS)
            inner = max(inner, px(24) + self.text.lines_height(2, 4) + px(8) + px(30) + (px(8) + chips if chips else 0))
        return inner + px(26)

    def _fit(self, *, now: bool = False) -> None:
        chips = self.chips.rows_height(CHIP_ROWS_TALL if self.fills else CHIP_ROWS)
        self.chip_scroll.setFixedHeight(chips)
        self.chip_scroll.setVisible(bool(chips))
        if self.fills:
            return
        goal = self.wanted_height()
        self._grow.stop()
        if now or reduced_motion() or not self.isVisible():
            self.setFixedHeight(goal)
        elif goal != self.height():
            self._grow.setDuration(PAGE_CROSSFADE.ms)
            self._grow.setEasingCurve(easing_curve(PAGE_CROSSFADE))
            self._grow.setStartValue(float(self.height()))
            self._grow.setEndValue(float(goal))
            self._grow.start()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width() and not self.found_area.isHidden():
            QTimer.singleShot(0, self, lambda: self._fit(now=True))

    # -- what is in it
    def has_text(self) -> bool:
        return bool(self.text.toPlainText().strip())

    def take_text(self, text: str, categories: Mapping[str, str] | None = None) -> None:
        """Text from outside (a drop, a file): tables become lines a person can read."""
        lines, named = readable(text)
        self.categories = {**named, **(categories or {})}
        self._replace(lines)
        self.settle()
        self.text.setFocus()

    def add_text(self, text: str) -> None:
        """More words under the ones that are there."""
        old, lines = self.text.toPlainText().rstrip(), readable(text)
        self.take_text(f'{old}\n{lines[0]}' if old else lines[0], {**self.categories, **lines[1]})

    def _replace(self, text: str) -> None:
        cursor = self.text.textCursor()         # Ctrl+Z brings the old text back
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)

    def clear(self) -> None:
        self.stop_picking()
        self.categories, self._failed = {}, ''
        self.text.clear()
        self.settle()

    def refresh(self) -> None:
        """The library changed, and with it what is there already."""
        if self.has_text():
            self.settle()

    def _typed(self) -> None:
        self._failed = ''
        if self.has_text() and self.found_area.isVisible():
            self._read_soon.start()
        else:
            self.settle()       # the first letter and the last one are answered at once

    def settle(self) -> None:
        """Read the text now."""
        self._read_soon.stop()
        text = self.text.toPlainText()
        self.found = (keep_choices(self.found, read_words(text, self.existing(), categories=self.categories))
                      if text.strip() else Found())
        self.chips.set_words(self.found.words)
        self._chosen()

    def _chosen(self) -> None:
        self._show_found()
        self.changed.emit()

    def _show_found(self) -> None:
        words, chosen = self.found.words, self.found.chosen
        if chosen:
            bind_text(self.remember_button, '记住这 {count} 个', count=len(chosen))
        else:
            bind_text(self.remember_button, '记住')
        self.remember_button.set_role('main' if chosen else 'quiet')
        self.remember_button.setEnabled(bool(chosen) and not self.picking)
        new = [word for word in words if word.can_turn_on]
        self._title(words, new)
        unread = len(self.found.unread)
        bind_text(self.unread_link, '有 {count} 行没看懂', count=unread)
        self.unread_link.setVisible(bool(unread) and not self.picking)
        bind_text(self.pick_link, '剩下的话让 AI 挑' if new else '让 AI 从这段话里挑词')
        self.pick_link.setVisible(bool(self.found.prose) and self.pick_with_ai is not None and not self.picking)
        self.stop_link.setVisible(self.picking)
        self.found_area.setVisible(self.has_text())
        self._fit()

    def _title(self, words, new) -> None:
        hint = ''
        if self.picking:
            bind_text(self.found_title, 'AI 正在这段文字里挑词…')
        elif self._failed:
            bind_text(self.found_title, 'AI 没挑成：{reason}', reason=self._failed)
        elif new:
            bind_text(self.found_title, '看懂了 {count} 个词', count=len(new))
            hint = '不要的点一下就去掉'
        elif words:
            known = all(word.state == 'known' for word in words)
            bind_text(self.found_title, '这些词都已经记住了' if known else '这些写法已经给了别的词')
        elif self.found.prose:
            bind_text(self.found_title, '这是一段话，没看到单独的词')
        else:
            bind_text(self.found_title, '还没看懂')
        bind_text(self.found_hint, hint)

    def remember_now(self) -> None:
        if self._read_soon.isActive():
            self.settle()
        if self.found.chosen and not self.picking:
            self.remember_requested.emit(self.found.chosen)

    # -- the AI reads the running text
    @property
    def picking(self) -> bool:
        return self._picker is not None

    def pick(self) -> None:
        if self.picking or self.pick_with_ai is None or not self.has_text() or not self.may_pick():
            return
        self._failed = ''
        self._picker = _Picker(self.pick_with_ai, self.text.toPlainText(), self)
        self._picker.done.connect(self._picked)
        self.text.setReadOnly(True)
        self._picker.start()
        self._show_found()

    def stop_picking(self) -> None:
        worker, self._picker = self._picker, None
        if worker is not None:
            worker.done.disconnect(self._picked)
            worker.finished.connect(worker.deleteLater)
            worker.requestInterruption()
            self.text.setReadOnly(False)
            self._show_found()

    def _picked(self, words, reason: str) -> None:
        worker, self._picker = self._picker, None
        if worker is not None:
            worker.finished.connect(worker.deleteLater)
        self.text.setReadOnly(False)
        self._failed = reason or ('' if words else str(tr('这段话里没有专门的词')))
        if not words:
            self._show_found()
            return
        self.categories.update({word.target: word.category for word in words})
        before = self.found.words
        there = {word.target.casefold() for word in before}
        self._replace(words_as_lines([*before, *(word for word in words if word.target.casefold() not in there)]))
        self.settle()

    # -- drops beside the text
    def dragEnterEvent(self, event):  # noqa: N802 - Qt override
        if local_file(event.mimeData()) or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802 - Qt override
        path = local_file(event.mimeData())
        event.acceptProposedAction()
        if path:
            self.file_dropped.emit(path)
        elif event.mimeData().hasText():
            self.add_text(event.mimeData().text())


__all__ = ['PLACEHOLDER', 'WordBox', 'WordText']
