"""「改名字」: a library's name, what it is about, the language of its words (2026-12-21)."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout

from ..design.main_ui_popup import FramelessPopupCombo
from ..i18n import bind_text, tr
from .glossary_plates import CARD_RADIUS, InkLabel, PageDim, Plate, PlateButton, SearchField, px
from .glossary_write_feedback import glossary_write_errors

KINDS = (('game', '游戏'), ('event', '活动 / 嘉年华'), ('series', '系列 / IP'), ('creator', '主播 / 创作者'),
         ('other', '其它内容'))
WIDTH, LABEL_WIDTH = 520, 110


class PageSheet(Plate):
    """A question on a card over the quiet page; a press beside it or 取消 closes it."""

    def __init__(self, page, name: str, *, left=None, spacing: int = 12):
        super().__init__(CARD_RADIUS, parent=page)
        self.page, self._left = page, left
        self.setObjectName(name + 'Sheet')
        self.dim = PageDim(page)
        self.dim.setObjectName(name + 'Dim')
        self.dim.pressed.connect(self.leave)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(26, 22, 26, 22)
        self.rows.setSpacing(spacing)

    def place(self, first, *, height: int = 0) -> None:
        """In the middle of the page; ``first`` has the keyboard."""
        from ..app.ui_zoom import apply_to
        apply_to(self)
        width = min(px(WIDTH), self.page.width() - 40)
        height = min(height or self.rows.totalHeightForWidth(width) or self.sizeHint().height(), self.page.height() - 40)
        self.setGeometry((self.page.width() - width) // 2, max(20, (self.page.height() - height) // 2), width, height)
        for widget in (self.dim, self):
            widget.show()
            widget.raise_()
        first.setFocus()

    def leave(self, *_args) -> None:
        for widget in (self.dim, self):
            widget.hide()
            widget.deleteLater()
        if self._left is not None:
            self._left()


class LibrarySheet(PageSheet):
    """Name, kind and language of the chosen library."""

    def __init__(self, page):
        super().__init__(page, 'termRename')
        from .multilingual_terms import default_language
        self.name_was, self.key = str(page.state['game']), page._library_key()
        self.built_in = page._game_identity(self.name_was) in page.protected_game_ids
        self.rows.addWidget(bind_text(InkLabel('', 20, heavy=True), '改这本词库'))
        self.name = SearchField(icon='', heavy=True, size=18)
        self.name.setText(self.name_was)
        self.name.setEnabled(not self.built_in)
        if self.built_in:
            bind_text(self.name, '软件自带的词库不能改名；想换名字可以新建一本', property='toolTip')
        self._line('名字', self.name)
        self.kind = FramelessPopupCombo()
        for value, text in KINDS:
            self.kind.addItem(str(tr(text)), value)
        self.kind_was = str(getattr(page.legacy, 'learned_content_type', lambda _name: 'game')(self.key or self.name_was))
        self.kind.setCurrentIndex(max(0, self.kind.findData(self.kind_was)))
        self._line('是什么', self.kind)
        from .multilingual_terms_ui import language_combo
        self.language = language_combo(self)
        self.language_was = default_language(page.legacy, self.key)
        self.language.setCurrentIndex(max(0, self.language.findData(self.language_was)))
        self._line('词的语言', self.language)
        for combo in (self.kind, self.language):
            combo.setObjectName('glossaryCombo')
        self._buttons()
        self._place()

    def _line(self, label: str, widget) -> None:
        line = QHBoxLayout()
        line.setSpacing(12)
        words = bind_text(InkLabel('', 16, heavy=True), label)
        words.setFixedWidth(LABEL_WIDTH)
        line.addWidget(words)
        line.addWidget(widget, 1)
        self.rows.addLayout(line)

    def _buttons(self) -> None:
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addStretch(1)
        self.cancel_button = PlateButton('取消')
        self.cancel_button.clicked.connect(self.leave)
        self.save_button = PlateButton('改好了', 'fa5s.check', role='main')
        self.save_button.clicked.connect(self.save)
        self.name.returnPressed.connect(self.save)
        line.addWidget(self.cancel_button)
        line.addWidget(self.save_button)
        self.rows.addSpacing(6)
        self.rows.addLayout(line)

    def _place(self) -> None:
        self.place(self.kind if self.built_in else self.name, height=self.sizeHint().height())
        self.name.selectAll()

    def _show_toast(self, text: str, ms: int) -> None:
        self.page._show_toast(text, ms)

    @glossary_write_errors
    def save(self) -> None:
        page, name = self.page, self.name.text().strip()
        if not name:
            self.name.setFocus()
            return
        if self.kind.currentData() != self.kind_was:
            target = self.key if str(self.key).startswith('library:') else self.name_was
            if not page.legacy.ensure_learned_content(target, self.kind.currentData()):
                raise OSError(page.legacy.LEARNED_TERMS_PATH)
        if self.language.currentData() != self.language_was:
            from .multilingual_terms import set_default_language
            set_default_language(page.legacy, self.key, self.language.currentData())
        if name != self.name_was and not self.built_in:
            page._rename_library(self.key, name)
        else:
            page._notify_library_changed()
            page.refresh_current_game()
        self.leave()

    def leave(self, *_args) -> None:
        super().leave()
        self.page.rename_sheet = None


def _words(name: str, words) -> QLabel:
    label = bind_text(QLabel(), words[0], **words[1])
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class ConfirmSheet(PageSheet):
    """「要删掉…吗」: only 「删掉」 changes anything."""

    def __init__(self, page, question, detail=None, *, do, left):
        super().__init__(page, 'termDel', left=left, spacing=10)
        self.rows.addWidget(_words('glossarySheetTitle', question))
        if detail:
            self.rows.addWidget(_words('glossaryNote', detail))
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addStretch(1)
        self.cancel_button = PlateButton('取消')
        self.cancel_button.clicked.connect(self.leave)
        self.do_button = PlateButton('删掉它', 'fa5s.trash-alt', role='main')
        self.do_button.clicked.connect(do)
        line.addWidget(self.cancel_button)
        line.addWidget(self.do_button)
        self.rows.addSpacing(8)
        self.rows.addLayout(line)
        self.place(self.cancel_button)


class NoteSheet(PageSheet):
    """「写给 AI 的说明」: sent to the AI together with this library (ADR 0124)."""

    def __init__(self, page, *, text: str, templates, limit: int, keep, left):
        super().__init__(page, 'termAiNote', left=left, spacing=10)
        self.limit = limit
        self.rows.addWidget(_words('glossarySheetTitle', ('写给 AI 的说明', {})))
        self.rows.addWidget(_words('glossaryNote', (
            'AI 校对用这本词库时，会把这段话一起发给 AI：写清这是什么内容、哪些写法要保持、名字怎么统一。AI 仍然只改错字，不会改写整句。', {})))
        self.editor = QPlainTextEdit(text)
        self.editor.setObjectName('termAiNoteEditor')
        bind_text(self.editor, '例如：这是数学科普，字幕里 $…$ 是公式，保持原样；人名按词库统一。', property='placeholderText')
        self.rows.addWidget(self.editor, 1)
        line = QHBoxLayout()
        line.setSpacing(12)
        self.examples = FramelessPopupCombo()
        self.examples.setObjectName('termAiNoteExamples')
        self.examples.addItem(str(tr('插入范例…')), '')
        for title, words in templates:
            self.examples.addItem(str(tr(title)), words)
        self.examples.currentIndexChanged.connect(self._insert)
        self.count = QLabel()
        self.count.setObjectName('glossaryNote')
        self.cancel_button, self.save_button = PlateButton('取消'), PlateButton('保存', 'fa5s.check', role='main')
        self.cancel_button.clicked.connect(self.leave)
        self.save_button.clicked.connect(lambda: keep(self.editor.toPlainText()) and self.leave())
        line.addWidget(self.examples)
        line.addWidget(self.count)
        line.addStretch(1)
        line.addWidget(self.cancel_button)
        line.addWidget(self.save_button)
        self.rows.addLayout(line)
        self.editor.textChanged.connect(self._counted)
        self._counted()
        self.place(self.editor, height=px(400))

    def _insert(self, index: int) -> None:
        if words := self.examples.itemData(index):
            before = self.editor.toPlainText().strip()
            self.editor.setPlainText((before + '\n' if before else '') + str(tr(words)))
            self.examples.setCurrentIndex(0)

    def _counted(self) -> None:
        used = len(self.editor.toPlainText().strip())
        self.count.setText(f'{used} / {self.limit}')
        self.save_button.setEnabled(used <= self.limit)


__all__ = ['KINDS', 'ConfirmSheet', 'LibrarySheet', 'NoteSheet', 'PageSheet']
