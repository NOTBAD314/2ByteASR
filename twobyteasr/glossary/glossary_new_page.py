"""A new library on one page: its name, the same green box, one button (2026-12-21, draft 甲「一个框」)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QVBoxLayout

from ..design.page_paint import InkLabel, body_font
from ..i18n import bind_text
from .glossary_menu import PlateMenu
from .glossary_plates import CARD_RADIUS, MiniSwitch, Plate, PlateButton, SearchField, px
from .glossary_word_box import WordBox

PLACEHOLDER = ('把词贴进来，一行一个最清楚：\n\n今夕 -> 今汐\n声骸（生还、声海）\n守岸人、折枝、漂泊者\n\n'
               '先空着也行，以后随时能加')
LABEL_WIDTH = 116


class _Title(InkLabel):
    def text_font(self):
        return body_font(self.text_size, playful=True)


class _FormLabel(InkLabel):
    """The words in front of a field, all of one width."""

    def __init__(self, text: str):
        super().__init__("", 19, heavy=True)
        bind_text(self, text)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, factor) -> None:
        super().apply_ui_zoom(factor)
        self.setFixedWidth(max(px(LABEL_WIDTH), self.text_width()))


class NewLibraryPage(Plate):
    """``page``: the term library page; it makes the library (``create_game``)."""

    def __init__(self, page):
        super().__init__(CARD_RADIUS)
        self.page = page
        rows = QVBoxLayout(self)
        rows.setContentsMargins(30, 24, 30, 22)
        rows.setSpacing(16)
        rows.addLayout(self._top())
        rows.addLayout(self._name_row())
        rows.addLayout(self._words_row(), 1)
        rows.addLayout(self._bottom())
        self.name.textChanged.connect(self._named)
        self.box.changed.connect(self.refresh)
        self.refresh()

    def _top(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(12)
        title = _Title("", 30)
        bind_text(title, '新建词库')
        line.addWidget(title, 1)
        self.restore_button = PlateButton('恢复自带词库', "fa5s.undo")
        self.restore_menu = PlateMenu(self.restore_button)
        self.restore_button.hide()
        line.addWidget(self.restore_button)
        self.cancel_button = PlateButton('先不做了', "fa5s.times")
        self.cancel_button.clicked.connect(self.page.leave_new_library)
        line.addWidget(self.cancel_button)
        return line

    def _name_row(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(_FormLabel('叫什么'))
        self.name = SearchField('游戏、主播或节目的名字', icon="", height=54, size=18, heavy=True)
        self.name.returnPressed.connect(lambda: self.box.text.setFocus())
        line.addWidget(self.name, 1)
        self.name_note = InkLabel("", 15, lambda home: home.calm.soft)
        self.name_note.hide()
        line.addWidget(self.name_note)
        return line

    def _words_row(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addWidget(_FormLabel('里面有什么'), 0, Qt.AlignmentFlag.AlignTop)
        box = self.box = WordBox(existing=self._words_there, placeholder=PLACEHOLDER, fills=True, remember=False)
        box.pick_with_ai = self.page._pick_words_with_ai
        box.may_pick = self.page._may_pick_with_ai
        hub = PlateButton('用别人做好的', "fa5s.cloud-download-alt", role="nav", width=216, ground="theme")
        hub.clicked.connect(lambda: self.page.show_page("hub"))
        box.add_side_button(hub)
        self.hub_button = hub
        box.web_requested.connect(self.page.find_words_for_new_library)
        box.file_requested.connect(lambda: self.page.choose_word_file(box))
        box.file_dropped.connect(lambda path: self.page.read_word_file(path, box))
        box.details_requested.connect(lambda: self.page._show_toast('看不懂的那几行会留在框里，改一改就行', 3200))
        box.remember_requested.connect(lambda _words: self.done_button.click())     # Ctrl+Enter
        line.addWidget(box, 1)
        return line

    def _bottom(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setSpacing(12)
        line.addSpacing(LABEL_WIDTH + 12)
        self.use_switch = MiniSwitch()
        bind_text(self.use_switch, '做好就给下一次识别用')
        self.use_switch.setChecked(True)
        line.addWidget(self.use_switch)
        line.addStretch(1)
        self.done_button = PlateButton('做好了', "fa5s.check", role="main", height=54, size=18, radius=17, depth=4,
                                       pad=26)
        self.done_button.clicked.connect(self.page.create_game)
        line.addWidget(self.done_button)
        return line

    # -- what is written
    def _library(self) -> str:
        """The library that has this name already, or ''."""
        name = self.page._canonical(self.name.text())
        return self.page.library_called(name) if name else ''

    def _words_there(self):
        key = self._library()
        return self.page.legacy.learned_mappings_for_game(key) if key else ()

    def _named(self) -> None:
        self.box.refresh()          # what is new depends on the library of that name
        self.refresh()

    def refresh(self) -> None:
        there = bool(self._library())
        bind_text(self.name_note, '已经有这本了，词会加进去' if there else '')
        self.name_note.setVisible(there)
        count = len(self.box.found.chosen)
        if count:
            bind_text(self.done_button, '做好了，记住 {count} 个词', count=count)
        else:
            bind_text(self.done_button, '做好了')
        self.done_button.setEnabled(bool(self.page._canonical(self.name.text())))

    def start(self) -> None:
        """Empty, with the cursor in the name."""
        self.name.clear()
        self.box.clear()
        self.use_switch.setChecked(True)
        self.refresh()

    def has_words(self) -> bool:
        return self.box.has_text()


__all__ = ['NewLibraryPage', 'PLACEHOLDER']
