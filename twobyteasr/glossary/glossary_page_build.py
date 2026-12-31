"""Puts the term library page together (2026-12-21, draft 甲「一个框」).

Left: 新建词库, 找词库, the libraries, 用别人做好的. Right, one card at a time: the chosen library
(name, green box, words waiting for a nod, words), the online libraries, a new library, the words
waiting for a nod one by one. What is used less is in 「⋯」. ``glossary_page_flow`` answers the clicks.

``build_steps`` yields between pieces: the page is made while it is hidden, a slice at a time.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QListWidget,
                               QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..design.page_paint import InkLabel, body_font
from ..design.main_ui_popup import FramelessPopupCombo
from ..i18n import bind_text
from .glossary_menu import MenuRow, PlateMenu
from .glossary_plates import (CARD_RADIUS, STRIP_RADIUS, CountBadge, MiniSwitch, Plate, PlateButton, SearchField, px,
                              quiet_ground)
from .glossary_word_box import WordBox

LIST_WIDTH, LIST_WIDTH_LEAST = 290, 214


class NameLabel(InkLabel):
    """A library's or a page's name, in the playful face."""

    def text_font(self):
        return body_font(self.text_size, playful=True)


class ListCard(Plate):
    """The left card: narrower when the window is."""

    def __init__(self, page):
        super().__init__(CARD_RADIUS)
        self.page = page
        self.apply_ui_zoom(1)

    def fit(self) -> None:
        room = self.page.width()
        self.setFixedWidth(max(px(LIST_WIDTH_LEAST), min(px(LIST_WIDTH), round(room * 0.24))) if room else px(LIST_WIDTH))

    def apply_ui_zoom(self, _factor) -> None:
        self.fit()


def build_steps(page, games):
    row = QHBoxLayout(page)
    row.setContentsMargins(24, 18, 24, 22)
    row.setSpacing(18)
    row.addWidget(_left_card(page))
    yield
    page.page_stack = QStackedWidget()
    page.page_stack.setObjectName("termPageStack")
    row.addWidget(page.page_stack, 1)
    page.mine_page = QWidget()
    mine = QHBoxLayout(page.mine_page)
    mine.setContentsMargins(0, 0, 0, 0)
    mine.setSpacing(18)
    page.library_card = Plate(CARD_RADIUS)
    card = QVBoxLayout(page.library_card)
    card.setContentsMargins(6, 0, 6, 0)
    page.library_content_scroll = QScrollArea()          # only a very small window scrolls the card
    page.library_content_scroll.setObjectName("termContentScroll")
    page.library_content_scroll.setWidgetResizable(True)
    page.library_content_scroll.setFrameShape(QFrame.Shape.NoFrame)
    page.library_content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.library_content_scroll.viewport().setAutoFillBackground(False)
    page.library_content = QWidget()
    page.library_content.setObjectName("termLibraryInside")
    page.library_content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
    rows = QVBoxLayout(page.library_content)
    rows.setContentsMargins(16, 16, 16, 18)
    rows.setSpacing(14)
    rows.addLayout(_header(page))
    _build_box(page, rows)
    yield
    _notes(page, rows)
    _build_try(page, rows)
    rows.addWidget(_status_area(page))
    rows.addWidget(_nod_strip(page))
    yield
    rows.addLayout(_wall_head(page))
    yield from _wall(page, rows)
    page.library_content_scroll.setWidget(page.library_content)
    page.library_content.setAutoFillBackground(False)
    card.addWidget(page.library_content_scroll)
    mine.addWidget(page.library_card, 1)
    mine.addWidget(_drawer(page))
    page.page_stack.addWidget(page.mine_page)
    yield
    _hub_page(page)
    _other_pages(page)
    yield
    _more_menu(page)
    _ai_menu(page)
    yield
    page.refresh_learning_suggestions()
    yield
    page._refresh_ai_choices()
    yield
    for index, name in enumerate(games):
        page.add_game_item(name)
        if index % 8 == 7:
            yield
    page._apply_cached_hub_counts()


# ---- left ----------------------------------------------------------------------------
def _left_card(page) -> ListCard:
    side = page.library_sidebar = ListCard(page)
    rows = QVBoxLayout(side)
    rows.setContentsMargins(16, 16, 16, 16)
    rows.setSpacing(14)
    page.sidebar_new_button = PlateButton('新建词库', "fa5s.plus", role="main", height=54, size=18, radius=17, depth=4,
                                          pad=12, width=180)
    page.sidebar_new_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    page.sidebar_new_button.clicked.connect(page._focus_new_game)
    rows.addWidget(page.sidebar_new_button)
    page.game_search = SearchField('找词库')
    page._game_search_timer = _pause(page, lambda: page._filter_games(page.game_search.text()))
    page.game_search.textChanged.connect(
        lambda: page._schedule_search(page.game_search, page._game_search_timer, page._filter_games))
    rows.addWidget(page.game_search)
    page.game_list = QListWidget()
    page.game_list.setObjectName("termGameList")
    page.game_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
    page.game_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.game_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    page.game_list.currentItemChanged.connect(page.select_game)
    rows.addWidget(page.game_list, 1)
    def memory():
        from .adaptive_ui import open_memory
        open_memory(page)

    page.memory_button = PlateButton('兔白记忆', "fa5s.brain", width=180, pad=12)
    page.memory_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    bind_text(page.memory_button, '查看纠错证据、管理本地学习和应用记录', property='toolTip')
    page.memory_button.clicked.connect(memory)
    rows.addWidget(page.memory_button)
    page.hub_button = PlateButton('用别人做好的', "fa5s.cloud-download-alt", width=180, pad=12)
    page.hub_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    bind_text(page.hub_button, '网上有别人整理好的词库，先看再装；也能把你的投稿上去', property='toolTip')
    page.hub_button.clicked.connect(lambda: page.show_page("hub"))
    rows.addWidget(page.hub_button)
    return side


def _pause(page, answer) -> QTimer:
    timer = QTimer(page)
    timer.setSingleShot(True)
    timer.setInterval(100)
    timer.timeout.connect(answer)
    return timer


# ---- the chosen library ----------------------------------------------------------------
def _header(page) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(16)
    page.selected_title = NameLabel("", 26)
    bind_text(page.selected_title, '先选一本词库')
    page.selected_title.setMinimumWidth(80)
    row.addWidget(page.selected_title)
    page.selected_stats = InkLabel("", 15, lambda home: home.calm.soft)
    row.addWidget(page.selected_stats, 1)
    page.use_game = page.batch_toggle = MiniSwitch()
    bind_text(page.use_game, '识别时用这本')
    page.use_game.setObjectName("termBatchSwitch")
    page.use_game.setEnabled(False)
    page.use_game.clicked.connect(page._on_batch_switch)
    row.addWidget(page.use_game)
    page.share_button = page.submit_terms = PlateButton('分享', "fa5s.share-alt", pad=16)
    bind_text(page.share_button, '把这本词库投稿给别人用：先检查，再打开投稿页', property='toolTip')
    page.share_button.clicked.connect(page.open_glossary_submit)
    row.addWidget(page.share_button)
    page.more_button = PlateButton("", "fa5s.ellipsis-h", width=46, pad=4)
    page.more_button.setAccessibleName("⋯")
    bind_text(page.more_button, '改名字、存成文件、外语名、试一句……', property='toolTip')
    row.addWidget(page.more_button)
    return row


def _build_box(page, rows) -> None:
    box = page.word_box = WordBox(existing=page._words_there)
    box.pick_with_ai = page._pick_words_with_ai
    box.may_pick = page._may_pick_with_ai
    box.remember_requested.connect(page._remember_words)
    box.file_requested.connect(lambda: page.choose_word_file(box))
    box.file_dropped.connect(lambda path: page.read_word_file(path, box))
    box.details_requested.connect(page._show_word_details)
    box.changed.connect(page._refresh_nod_strip)
    rows.addWidget(box)
    page.setAcceptDrops(True)       # a file or a list dropped anywhere on the page goes into the box


def _notes(page, rows) -> None:
    """Said only when there is something to say."""
    page.batch_warning = QLabel()
    page.batch_warning.setObjectName('statusWarn')
    page.batch_warning.setWordWrap(True)
    page.batch_warning.hide()
    rows.addWidget(page.batch_warning)
    page.share_nudge = _strip(lambda home: (quiet_ground(home), home.calm.line))
    line = page.share_nudge.layout()
    page.share_nudge_text = InkLabel("", 15)
    line.addWidget(page.share_nudge_text, 1)
    page.share_nudge_later = PlateButton('以后再说', height=38)
    page.share_nudge_later.clicked.connect(page._dismiss_share_nudge)
    line.addWidget(page.share_nudge_later)
    page.share_nudge_button = PlateButton('分享', "fa5s.share-alt", role="main", height=38)
    page.share_nudge_button.clicked.connect(page.open_glossary_submit)
    line.addWidget(page.share_nudge_button)
    page.share_nudge.hide()
    rows.addWidget(page.share_nudge)


def _strip(colours) -> Plate:
    strip = Plate(STRIP_RADIUS, colours)
    strip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    line = QHBoxLayout(strip)
    line.setContentsMargins(16, 7, 10, 7)
    line.setSpacing(12)
    return strip


def _nod_strip(page) -> Plate:
    """The words waiting for a nod: how many, where from, one button."""
    strip = page.nod_strip = _strip(lambda home: (home.pale, home.calm.line))
    line = strip.layout()
    page.nod_badge = CountBadge()
    line.addWidget(page.nod_badge)
    page.nod_title = InkLabel("", 16, lambda home: home.pale_ink, heavy=True)
    bind_text(page.nod_title, '个词等你点头')
    page.nod_title.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    line.addWidget(page.nod_title)
    page.nod_note = InkLabel("", 14, lambda home: home.pale_soft)
    line.addWidget(page.nod_note, 1)
    page.nod_button = PlateButton('一个一个看', "fa5s.arrow-right", role="main", height=40, ground="pale")
    page.nod_button.clicked.connect(lambda: page.show_page("ask"))
    line.addWidget(page.nod_button)
    strip.hide()
    from .learning_review_ui import LearningReviewPanel
    page.learning_panel = LearningReviewPanel(page)
    page.learning_panel.changed.connect(page._refresh_nod_strip)
    return strip


def _build_try(page, rows) -> None:
    """试一句: write a caption line, see what this library makes of it."""
    panel = page.term_try_panel = Plate(STRIP_RADIUS, lambda home: (quiet_ground(home), home.calm.line))
    inside = QVBoxLayout(panel)
    inside.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    inside.setContentsMargins(16, 12, 12, 12)
    inside.setSpacing(8)
    top = QHBoxLayout()
    top.setSpacing(10)
    page.term_try_input = SearchField('写一句字幕，看看会被改成什么', icon="")
    page.term_try_input.returnPressed.connect(page.try_sentence)
    top.addWidget(page.term_try_input, 1)
    check = PlateButton('试试看', role="main", height=39)
    check.clicked.connect(page.try_sentence)
    top.addWidget(check)
    page.term_try_close = PlateButton('收起', height=39)
    page.term_try_close.clicked.connect(page._toggle_try_panel)
    top.addWidget(page.term_try_close)
    inside.addLayout(top)
    under = QHBoxLayout()
    under.setSpacing(10)
    page.term_try_expected = SearchField('本来该写成什么（可以不填，填了更好找原因）', icon="")
    under.addWidget(page.term_try_expected, 1)
    page.term_association_button = PlateButton('把听错的写法记给它', height=39)
    page.term_association_button.clicked.connect(page._show_association_sheet)
    under.addWidget(page.term_association_button)
    inside.addLayout(under)
    page.term_try_result = QLabel()
    page.term_try_result.setObjectName("glossaryNote")
    page.term_try_result.setWordWrap(True)
    page.term_try_result.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    inside.addWidget(page.term_try_result)
    panel.hide()
    rows.addWidget(panel)


class FoldingArea(QWidget):
    """Takes no place (and no gap round it) while nothing in it is shown."""

    def childEvent(self, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.ChildAdded and event.child().isWidgetType():
            event.child().installEventFilter(self)
        super().childEvent(event)

    def eventFilter(self, _child, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent):
            self.setVisible(any(not one.isHidden() for one in self.findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)))
        return False


def _status_area(page) -> QWidget:
    """What the AI is doing for the libraries; its task list is put in on first use."""
    page.ai_status_area = FoldingArea()
    rows = QVBoxLayout(page.ai_status_area)
    rows.setContentsMargins(0, 0, 0, 0)
    rows.setSpacing(4)
    page.ai_task_strip = None
    page.ai_update_status = QLabel("")
    page.ai_update_status.setObjectName("glossaryNote")
    page.ai_update_status.setWordWrap(True)
    page.ai_update_status.hide()
    rows.addWidget(page.ai_update_status)
    page.ai_status_area.hide()
    return page.ai_status_area


# ---- the words -------------------------------------------------------------------------
class TitleLabel(InkLabel):
    """Whole while the row has room for it: the search field beside it gives way first."""

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(min(self.text_width(), px(240)), super().minimumSizeHint().height())


def _wall_head(page) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(12)
    page.wall_title = TitleLabel("", 20, heavy=True)
    bind_text(page.wall_title, '已经记住的')
    row.addWidget(page.wall_title, 1)
    page.search = SearchField('找词')
    page.search.setMinimumWidth(110)
    page.search.setMaximumWidth(260)
    page._term_search_timer = _pause(page, page.apply_filter)
    page.search.textChanged.connect(
        lambda: page._schedule_search(page.search, page._term_search_timer, page.apply_filter))
    row.addWidget(page.search, 2)
    page.filter_button = PlateButton('全部分类', "fa5s.chevron-down", height=39)
    page.filter_menu = PlateMenu(page.filter_button, fill=page._fill_filter_menu)
    row.addWidget(page.filter_button)
    page.language_button = PlateButton('只看原文', "fa5s.chevron-down", height=39)
    bind_text(page.language_button, '在词的下面显示这种语言的名字', property='toolTip')
    page.language_menu = PlateMenu(page.language_button, fill=page._fill_language_menu)
    row.addWidget(page.language_button)
    # The two menus set these; they hold what is shown.
    page.filter_category, page.filter_status = FramelessPopupCombo(page), FramelessPopupCombo(page)
    page.filter_category.addItem("全部分类", "")
    for value in ("", "confirmed", "reference", "hidden", "conflict"):
        page.filter_status.addItem(value, value)
    for combo in (page.filter_category, page.filter_status):
        combo.hide()
        combo.currentIndexChanged.connect(page.apply_filter)
        combo.currentIndexChanged.connect(page._name_filter)
    return row


def _wall(page, rows):
    from .glossary_term_cards import TermCardView
    from .main_ui_glossary import _TermMappingsModel
    page.listing = TermCardView()
    page._term_model = _TermMappingsModel(page)
    page.listing.setModel(page._term_model)
    page.listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    page.listing.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    page.listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    page.listing.setFrameShape(QFrame.Shape.NoFrame)
    page.listing.setMinimumHeight(150)
    page.listing.doubleClicked.connect(page._on_table_double_click)
    page.listing.edit_requested.connect(page._on_card_clicked)
    page.listing.action_requested.connect(page._on_card_action)
    page.listing.set_overlay(_selection_bar(page))
    page.listing.selectionModel().selectionChanged.connect(page.update_remove_action)
    yield
    stage = QWidget()
    grid = QGridLayout(stage)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.addWidget(page.listing, 0, 0)
    grid.addWidget(_empty_state(page), 0, 0)
    page.listing_empty.raise_()
    rows.addWidget(stage, 1)


def _selection_bar(page) -> QFrame:
    """Ctrl + click chose some words: over the wall, so choosing never moves the cards."""
    page.selection_bar = Plate(STRIP_RADIUS, lambda home: (home.pale, home.calm.line))
    line = QHBoxLayout(page.selection_bar)
    line.setContentsMargins(18, 8, 10, 8)
    line.setSpacing(8)
    page.selection_label = InkLabel("", 15, lambda home: home.pale_ink, heavy=True)
    line.addWidget(page.selection_label, 1)
    page.bulk_confirm = PlateButton('都记住', "fa5s.check", role="main", height=38, ground="pale")
    page.bulk_confirm.clicked.connect(page.confirm_selected_references)
    page.bulk_hide = PlateButton('藏起来', height=38, ground="pale")
    page.bulk_hide.clicked.connect(page.hide_selected_references)
    page.remove_terms = PlateButton('删掉选中的', "fa5s.trash-alt", height=38, ground="pale")
    page.remove_terms.clicked.connect(page.remove_selected_terms)
    page.clear_selection = PlateButton('不选了', height=38, ground="pale")
    page.clear_selection.clicked.connect(lambda: page.listing.clearSelection())
    for button in (page.bulk_confirm, page.bulk_hide, page.remove_terms, page.clear_selection):
        line.addWidget(button)
    for button in (page.bulk_confirm, page.bulk_hide, page.remove_terms):
        button.setEnabled(False)
    page.selection_bar.hide()
    return page.selection_bar


def _empty_state(page) -> QWidget:
    """No words yet: three ways to get some besides the box. Nothing found: only that."""
    page.listing_empty = QWidget()
    page.listing_empty.setObjectName("termMappingEmpty")
    rows = QVBoxLayout(page.listing_empty)
    rows.setContentsMargins(12, 12, 12, 12)
    rows.setSpacing(8)
    rows.addStretch(1)
    page.listing_empty_title = InkLabel("", 22, heavy=True)
    page.listing_empty_label = InkLabel("", 15, lambda home: home.calm.soft)
    for label in (page.listing_empty_title, page.listing_empty_label):
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        rows.addWidget(label)
    page.start_cards = QWidget()
    line = QHBoxLayout(page.start_cards)
    line.setContentsMargins(0, 8, 0, 0)
    line.setSpacing(12)
    line.addStretch(1)
    page.listing_empty_hub = PlateButton('用别人做好的', "fa5s.cloud-download-alt", height=46, size=16)
    page.listing_empty_hub.clicked.connect(lambda: page.show_page("hub"))
    page.listing_empty_web = PlateButton('让 AI 上网找', "fa5s.globe-asia", height=46, size=16)
    page.listing_empty_web.clicked.connect(lambda: page.word_box.web_button.click())
    page.listing_empty_web_prompt = PlateButton('复制提示词去问网页 AI', "fa5s.copy", height=46, size=16)
    bind_text(page.listing_empty_web_prompt, '贴到 ChatGPT 或 Gemini 的网页里问，把它的回答整段贴进上面的框就行', property='toolTip')
    page.listing_empty_web_prompt.clicked.connect(page.copy_web_ai_prompt)
    for button in (page.listing_empty_hub, page.listing_empty_web, page.listing_empty_web_prompt):
        line.addWidget(button)
    line.addStretch(1)
    rows.addWidget(page.start_cards)
    rows.addStretch(1)
    page.listing_empty.hide()
    return page.listing_empty


def _drawer(page) -> QFrame:
    """「名称与译名」 opens beside the card; its content scrolls inside."""
    from .main_ui_glossary import _DrawerFrame
    drawer = page.names_drawer = _DrawerFrame()
    drawer.setObjectName("termNamesDrawer")
    drawer.setProperty("uiZoomOwnSize", False)      # 440 px and the texts inside grow with the interface zoom
    drawer.setFixedWidth(440)
    drawer.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
    drawer.setMinimumHeight(0)
    rows = QVBoxLayout(drawer)
    rows.setContentsMargins(0, 0, 0, 0)
    rows.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
    drawer.hide()
    return drawer


# ---- the other pages ---------------------------------------------------------------------
def _hub_page(page) -> None:
    page.hub_page = Plate(CARD_RADIUS)
    rows = QVBoxLayout(page.hub_page)
    rows.setContentsMargins(26, 20, 26, 18)
    rows.setSpacing(14)
    top = QHBoxLayout()
    page.hub_back_button = PlateButton('回到词库', "fa5s.arrow-left")
    page.hub_back_button.clicked.connect(lambda: page.show_page("mine"))
    top.addWidget(page.hub_back_button)
    top.addStretch(1)
    rows.addLayout(top)
    page.hub_page_layout = rows
    page.hub_panel = None       # built on first open (glossary_hub_ui.HubPanel)
    page.page_stack.addWidget(page.hub_page)


def _other_pages(page) -> None:
    from .glossary_ask_page import AskPage
    from .glossary_new_page import NewLibraryPage
    new = page.new_library_panel = NewLibraryPage(page)
    page.game_input, page.add_game_button = new.name, new.done_button
    page.restore_builtin_button, page.restore_builtin_popup = new.restore_button, new.restore_menu
    page.page_stack.addWidget(new)
    page.ask_page = AskPage()
    page.ask_page.back_requested.connect(lambda: page.show_page("mine"))
    page.ask_page.answered.connect(page._answer_question)
    page.ask_page.all_wanted.connect(page._want_all_the_rest)
    page.ask_page.edit_requested.connect(page._edit_question)
    page.page_stack.addWidget(page.ask_page)


# ---- menus -------------------------------------------------------------------------------
def _ai_menu(page) -> None:
    """「让 AI 上网找」: three ways, and which AI does it."""
    from .glossary_page_parts import AIMenuEntry
    page.ai_update_button = AIMenuEntry(icon="fa5s.seedling", tone="new")
    bind_text(page.ai_update_button, '补上最近版本的新词')
    bind_text(page.ai_update_button, '已有词库：查最近更新里新出现的词', property='subtitle')
    page.ai_update_button.clicked.connect(lambda: page._start_ai_update("incremental"))
    page.ai_full_button = AIMenuEntry(icon="fa5s.book-open", tone="full")
    bind_text(page.ai_full_button, '从零整理一整个词库')
    bind_text(page.ai_full_button, '新词库或想大扫除：查资料、AI 梳理去重，你勾选后加入', property='subtitle')
    page.ai_full_button.clicked.connect(lambda: page._start_ai_update("full"))
    page.smart_build_button = AIMenuEntry(icon="fa5s.paste", tone="text")
    bind_text(page.smart_build_button, '从一段文字里挑词')
    bind_text(page.smart_build_button, '粘贴攻略、wiki 或用内置资料挑出专有名词，不用上网', property='subtitle')
    page.smart_build_button.clicked.connect(page.open_smart_build)
    page.ai_popup = PlateMenu(page.word_box.web_button, min_width=400)
    page.ai_popup.setMaximumWidth(440)
    for entry in (page.ai_update_button, page.ai_full_button, page.smart_build_button):
        page.ai_popup.add_entry(entry)
    page.ai_service_combo = FramelessPopupCombo()
    bind_text(page.ai_service_combo, '用哪个 AI 来找（用你填过的登录或密钥，不改别处的设置）', property='toolTip')
    page.ai_service_combo.currentIndexChanged.connect(page._on_ai_service_changed)
    page.ai_model_combo = FramelessPopupCombo()
    page.ai_model_combo.setEditable(True)
    page.ai_model_combo.currentIndexChanged.connect(page._refresh_ai_capability_label)
    page.ai_capability_label = QLabel()
    page.ai_capability_label.setObjectName("termAiCapability")
    page.ai_bar = QFrame()
    page.ai_bar.setObjectName("termAiBar")
    page.ai_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    bar = QVBoxLayout(page.ai_bar)
    bar.setContentsMargins(12, 10, 12, 12)
    bar.setSpacing(6)
    caption = bind_text(QLabel(), "用哪个 AI")
    caption.setObjectName("termAiBarCaption")
    for combo in (page.ai_service_combo, page.ai_model_combo):
        combo.setObjectName("glossaryCombo")
    for widget in (caption, page.ai_service_combo, page.ai_model_combo, page.ai_capability_label):
        bar.addWidget(widget)
    page.ai_popup.add_widget(page.ai_bar)


def _more_menu(page) -> None:
    """「⋯」: everything that is not needed every day."""
    menu = page.more_popup = PlateMenu(page.more_button, min_width=292)

    def row(text, icon, answer, tip='') -> MenuRow:
        button = menu.add_row(MenuRow(text, icon))
        button.clicked.connect(lambda _checked=False: answer())
        if tip:
            bind_text(button, tip, property='toolTip')
        return button

    menu.add_caption('这本词库')
    page.rename_game_button = row('改名字', "fa5s.pen", page.rename_current_game, '也能改它是什么内容、里面的词是哪种语言')
    page.export_terms = row('存成文件', "fa5s.file-export", page.export_current_library)
    page.ai_note_button = row('写给 AI 的说明', "fa5s.sticky-note", page.edit_ai_note,
                              'AI 校对时，把你写的这段说明和这本词库一起发给 AI')
    page.delete_game_button = row('删掉这本', "fa5s.trash-alt", page.delete_current_game)
    page.delete_game_button.setEnabled(False)
    menu.add_caption('外语名')
    page.name_completion_button = row('让 AI 查外语官方名', "fa5s.globe-asia", page._look_up_names,
                                      '国际服、各地区的官方写法；AI 查到后等你确认才算数')
    page.name_review_button = row('确认查到的外语名', "fa5s.check-double", page._review_names)
    menu.add_caption('查资料')
    page.official_dictionary_button = row('官方辞典', "fa5s.book", page.show_official_dictionary,
                                          '只读的游戏官方名称资料：搜到了就能加进这本词库')
    page.knowledge_base_button = row('主播和游戏资料', "fa5s.user-friends", page.show_knowledge_base,
                                     '主播、游戏、节目的资料：AI 校对和翻译会带上对得上的那几段')
    menu.add_caption('其他')
    page.term_try_toggle = row('试一句', "fa5s.comment-dots", page._toggle_try_panel, '写一句字幕，看看会被改成什么')
    page.ai_batch_button = row('一次更新几本', "fa5s.layer-group", page._open_batch_update)
    page.ai_history_button = row('AI 更新记录', "fa5s.history", page._open_update_history)
    page.old_words_button = row('检查以前自动记下的词', "fa5s.search", page.learning_panel.open_history,
                                '以前的版本会自己记词；不要的可以挑出来')


__all__ = ['ListCard', 'NameLabel', 'build_steps']
