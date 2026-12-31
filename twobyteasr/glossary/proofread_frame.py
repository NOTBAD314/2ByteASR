"""How the proofread page is put together (2026-12-22, draft 甲「一句一塊」).

One line of buttons, the sentences, the tools over their lower edge; the term library opens at the right and
the find bar at the top, both only when asked for. What is used once in a while stands in the menu 「⋯」.
``build_page`` makes the widgets and puts them in place, ``fit_page`` keeps them in the room there is.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QBoxLayout, QButtonGroup, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit, QProgressBar, QPushButton,
                               QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from ..design.home_colours import home_colours, mix
from ..design.interface_zoom import px
from ..design.page_paint import InkLabel, MiniSwitch
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from .glossary_menu import MenuRow, PlateMenu
from .glossary_plates import FIELD_RADIUS, Plate, PlateButton, SearchField, field_colour, quiet_ground
from .proofread_blocks import CaptionBlocks, page_look
from .proofread_parts import Dock, Stage, Strip, StripTab, TermDelegate, Toast, WordSlip, plain_field
from .proofread_term_list import TermList

DRAWER = 380
TIPS = {"all": "本工程全部字幕（条）", "suggested": "有修改建议的字幕条数；一条字幕可以有几处建议",
        "pending": "需要你看一眼的字幕条数：还没决定的建议，或疑似专名", "changed": "打开本页以来改过的字幕条数"}


def build_page(page) -> None:
    page.setProperty("uiZoomOwnSize", True)
    root = QVBoxLayout(page)
    page._root_layout = root
    root.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)      # fit_page makes room, not the window
    page.apply_button = QPushButton("应用修改", page)     # nothing is left to apply; audits still ask for it
    page.apply_button.hide()
    root.addWidget(_top_bar(page))
    page.ai_progress_bar = QProgressBar()
    page.ai_progress_bar.setFixedHeight(6)
    page.ai_progress_bar.setTextVisible(False)
    bind_text(page.ai_progress_bar, 'AI 校对进度', property='accessibleName')
    page.ai_progress_bar.hide()
    page.ai_review_outcome = ''
    root.addWidget(page.ai_progress_bar)
    _notices(page, root)
    body = QHBoxLayout()
    page._body_layout = body
    root.addLayout(body, 1)
    body.addWidget(_stage(page), 1)
    body.addWidget(_drawer(page), 0)
    _menu(page)
    _speakers(page)
    _keys(page)
    fit_page(page)


def _bar_button(text="", icon="", *, role="quiet", width=0, tip=""):
    button = PlateButton(text, icon, role=role, height=41, size=15.5, radius=14, depth=3, pad=16 if text else 13,
                         width=width, ground="window")
    if tip:
        bind_text(button, tip, property="toolTip")
        if not text:
            bind_text(button, tip, property="accessibleName")
    return button


def _top_bar(page):
    bar = QWidget()
    bar.setObjectName("proofreadHeader")
    row = page._bar_row = QHBoxLayout(bar)
    row.setContentsMargins(0, 0, 0, 0)
    page.back_button = _bar_button("返回", "fa5s.arrow-left")
    page.back_button.clicked.connect(page._back)
    row.addWidget(page.back_button)
    page.title_label = InkLabel("", 22, lambda home: home.ink, heavy=True)
    page.title_label.setObjectName("proofreadTitle")
    page.title_label.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    bind_text(page.title_label, "AI 词库校对")
    row.addWidget(page.title_label)
    page.file_label = QLabel(bar)       # the film's name is the title's tip
    page.file_label.hide()
    from .glossary_proofread import FILTER_SHORT, FILTERS
    strip = page.filter_strip = Strip()
    page.filter_group = QButtonGroup(page)
    page.filter_group.setExclusive(True)
    page.filter_buttons = {}
    for key, label in FILTERS:
        button = page.filter_buttons[key] = strip.add(StripTab(tr(FILTER_SHORT.get(key, label))))
        button.setProperty("filterKey", key)
        bind_text(button, TIPS[key], property="toolTip")
        page.filter_group.addButton(button)
    page.filter_buttons["all"].setChecked(True)
    page.filter_group.buttonClicked.connect(page._filter_clicked)
    row.addWidget(strip)
    page.speaker_button = _bar_button("所有人", "fa5s.user")
    row.addWidget(page.speaker_button)
    row.addStretch(1)
    page.undo_button = _bar_button("", "fa5s.undo", tip="撤销（Ctrl+Z）")
    page.redo_button = _bar_button("", "fa5s.redo", tip="重做（Ctrl+Y）")
    for button, handler in ((page.undo_button, page._undo), (page.redo_button, page._redo)):
        button.clicked.connect(handler)
        button.setEnabled(False)
        row.addWidget(button)
    page.find_button = _bar_button("查找替换", "fa5s.search", tip="在字幕里查找和替换（Ctrl+F）")
    page.find_button.clicked.connect(page._find_pressed)
    row.addWidget(page.find_button)
    page.library_button = _bar_button("词库", "fa5s.book", tip="打开词库：加词、改词、选这支片用哪几本")
    page.library_button.clicked.connect(lambda: page.show_library(page.left_panel.isHidden()))
    row.addWidget(page.library_button)
    page.more_button = _bar_button("", "fa5s.ellipsis-h", tip="更多")
    row.addWidget(page.more_button)
    page.ai_button = _bar_button("AI 校对", "fa5s.magic", role="nav")
    bind_text(page.ai_button, '用已配置的校对模型结合所选词库和上下文生成建议（会调用付费模型）；不会直接修改字幕',
              property='toolTip')
    page.ai_button.clicked.connect(page._run_ai)
    row.addWidget(page.ai_button)
    page.retry_ai_button = _bar_button("重试未完成项", "fa5s.redo", role="nav")
    page.retry_ai_button.clicked.connect(page._retry_failed_review)
    page.retry_ai_button.hide()
    row.addWidget(page.retry_ai_button)
    page.cancel_button = _bar_button("取消", "fa5s.times")
    page.cancel_button.clicked.connect(page._cancel_run)
    page.cancel_button.hide()
    row.addWidget(page.cancel_button)
    page.select_all = _bar_button("有把握的，全部改好", "fa5s.check", role="main")
    bind_text(page.select_all, '有把握的建议全部写回工程（一步，可撤销）；要你决定的留着，藏起来的说话人不动', property='toolTip')
    page.select_all.clicked.connect(page._main_pressed)
    row.addWidget(page.select_all)
    return bar


def _notices(page, root):
    """Lines that only stand there when there is something to say."""
    from .glossary_proofread import ConflictPanel
    page.hint_label = QLabel()
    page.hint_label.setObjectName("proofreadHint")
    page.hint_label.setWordWrap(True)
    page.hint_label.hide()
    root.addWidget(page.hint_label)
    page.scope_banner = QFrame()
    page.scope_banner.setObjectName("proofreadScope")
    row = QHBoxLayout(page.scope_banner)
    row.setContentsMargins(16, 5, 6, 5)
    page.scope_text = QLabel()
    page.scope_text.setObjectName("proofreadScopeText")
    page.scope_text.setWordWrap(True)
    row.addWidget(page.scope_text, 1)
    page.scope_use_home = PlateButton("用首页启用的词库检查", role="nav", height=32, size=14.5, radius=11, depth=2, pad=14)
    page.scope_use_home.clicked.connect(page._use_home_libraries)
    row.addWidget(page.scope_use_home)
    page.scope_add = PlateButton("添加词条", role="nav", height=32, size=14.5, radius=11, depth=2, pad=14)
    page.scope_add.clicked.connect(page._focus_term_input)
    row.addWidget(page.scope_add)
    page.scope_add.hide()
    page.scope_dismiss = PlateButton("知道了", role="quiet", height=32, size=14.5, radius=11, depth=2, pad=14)
    page.scope_dismiss.clicked.connect(page._dismiss_scope_banner)
    row.addWidget(page.scope_dismiss)
    page.scope_banner.hide()
    root.addWidget(page.scope_banner)
    page.conflicts = ConflictPanel()
    page.conflicts.changed.connect(page._conflict_chosen)
    root.addWidget(page.conflicts)
    page.conflicts.header.toggled.connect(lambda expanded: root.setStretchFactor(page.conflicts, 3 if expanded else 0))


# ---- the sentences and what floats over them ---------------------------------------
def _stage(page):
    page.list = CaptionBlocks()
    page.list.setProperty("uiZoomOwnSize", True)
    stage = page.stage = Stage(page.list)
    for signal, handler in ((page.list.play_requested, page._play), (page.list.edit_requested, page._edit),
                            (page.list.edit_committed, page._edit_committed), (page.list.issue_toggled, page._toggle_issue),
                            (page.list.adopt_requested, page._adopt_current_suggestion),
                            (page.list.remember_requested, page._remember), (page.list.revert_requested, page._revert),
                            (page.list.context_requested, page._context_menu),
                            (page.list.group_dismissed, page._dismiss_group), (page.list.group_ignored, page._ignore_group),
                            (page.list.group_manual, page._manual_group),
                            (page.list.term_flag_requested, page._term_flag_menu), (page.list.hit_toggled, page._toggle_hit),
                            (page.list.row_toggled, page._batch_toggle_row),
                            (page.list.rows_select_all, page._pick_all),
                            (page.list.next_pending_requested, page._jump_next_pending),
                            (page.list.adopt_option_requested, page._speed_adopt_and_advance),
                            (page.list.dismiss_current_requested, page._speed_dismiss_and_advance),
                            (page.list.tool_changed, page._tool_changed), (page.list.cut_requested, page._cut_at),
                            (page.list.join_requested, page._join), (page.list.join_blocked, page._set_status),
                            (page.list.neighbour_requested, page._join_neighbour),
                            (page.list.delete_requested, page._delete_captions),
                            (page.list.range_picked, page._pick_rows), (page.list.picks_cleared, page._batch_clear),
                            (page.list.move_answered, page._move_answered),
                            (page.list.selection_changed, page._words_selected),
                            (page.list.current_changed, page._current_changed)):
        signal.connect(handler)
    page.list.quick_capture_requested.connect(lambda: page._open_quick_capture())
    stage.find_bar = _find_bar(page, stage)
    stage.dock = page.dock = Dock(stage)
    page.dock.tool_picked.connect(page.list.set_tool)
    page.dock.delete.clicked.connect(page._delete_captions)
    page.dock.listen.clicked.connect(page._listen)
    stage.batch = _batch(page, stage)
    page.status_label = QLabel()
    page.status_label.setObjectName("proofreadStatus")
    stage.toast = page.toast = Toast(page.status_label, stage)
    page.toast.undo_requested.connect(page._take_back)
    stage.slip = page.word_slip = WordSlip(page.list)
    page.word_slip.learn_requested.connect(page._learn_words)
    page.word_slip.find_requested.connect(page._find_words)
    page.word_slip.cut_out_requested.connect(page._cut_out_words)
    page.word_slip.closed.connect(page._close_slip)
    page.word_slip.resized.connect(page._slip_resized)
    page.word_slip.library.clicked.connect(page._pick_slip_library)
    from .proofread_picture import FloatingPicture
    stage.picture = page.picture = FloatingPicture(page.list, page)
    return stage


def _batch(page, stage):
    """What can be done with the remarks of the sentences picked."""
    group = page.batch_group = Plate(23, parent=stage)
    row = QHBoxLayout(group)
    row.setContentsMargins(18, 6, 6, 8)
    row.setSpacing(8)
    page.batch_count = QLabel()
    page.batch_count.setObjectName("proofreadBatchCount")
    row.addWidget(page.batch_count)
    page.batch_adopt = PlateButton("采用所选", "fa5s.check", role="nav", height=34, size=15, radius=12, depth=2, pad=14)
    page.batch_ignore = PlateButton("忽略所选", role="quiet", height=34, size=15, radius=12, depth=2, pad=14)
    page.batch_clear = PlateButton("清空选择", role="quiet", height=34, size=15, radius=12, depth=2, pad=14)
    for button, handler in ((page.batch_adopt, page._batch_adopt), (page.batch_ignore, page._batch_ignore),
                            (page.batch_clear, page._batch_clear)):
        button.clicked.connect(handler)
        row.addWidget(button)
    group.hide()
    return group


def _find_bar(page, stage):
    bar = page.replace_bar = Plate(18, lambda home: (home.calm.ground, home.calm.line), stage)
    grid = QGridLayout(bar)
    grid.setHorizontalSpacing(8)
    grid.setVerticalSpacing(4)
    page.find_field, find = _field()
    page.search = plain_field(QLineEdit(), "proofreadFieldEdit")
    bind_text(page.search, "在字幕里找", property="placeholderText")
    install_themed_icon(page.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition), "fa5s.search", "muted")
    page.search.textChanged.connect(page._search_changed)
    page.search.installEventFilter(page)
    find.addWidget(page.search, 1)
    page.hit_label = QLabel()
    page.hit_label.setObjectName("proofreadHitCount")
    find.addWidget(page.hit_label)
    page.hit_prev = _round("fa5s.chevron-up", "上一处（Shift+Enter）", lambda: page._step_hit(-1))
    page.hit_next = _round("fa5s.chevron-down", "下一处（Enter）", lambda: page._step_hit(1))
    for button in (page.hit_prev, page.hit_next):
        button.setEnabled(False)
        find.addWidget(button)
    page.replace_field, replace = _field()
    page.replace_input = plain_field(QLineEdit(), "proofreadFieldEdit")
    bind_text(page.replace_input, "换成", property="placeholderText")
    install_themed_icon(page.replace_input.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition), "fa5s.exchange-alt",
                        "muted")
    page.replace_input.installEventFilter(page)
    page.replace_input.textChanged.connect(lambda *_: page._replace_input_changed())
    replace.addWidget(page.replace_input, 1)
    # Replacing never quietly grows to sentences that are not listed; the whole project is a choice.
    page.replace_scope = QComboBox()
    page.replace_scope.setObjectName("proofreadScopeCombo")
    page.replace_scope.addItem(tr("只换看得到的"), "list")
    page.replace_scope.addItem(tr("整个工程都换"), "project")
    page.replace_scope.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
    bind_text(page.replace_scope, '看得到的＝上面选的范围、查找结果和没有藏起来的说话人（包括还没滚动到的字幕）；整个工程＝全部字幕',
              property='toolTip')
    page.replace_scope.currentIndexChanged.connect(lambda *_: page._refresh_replace_count())
    page.replace_one = PlateButton("换这一处", role="quiet", height=38, size=15, radius=13, depth=2, pad=14)
    bind_text(page.replace_one, '替换带框的这一处，然后跳到下一处；可撤销', property='toolTip')
    page.replace_one.clicked.connect(page._replace_current)
    page.replace_one.setEnabled(False)
    page.replace_go = PlateButton("全换", role="main", height=38, size=15, radius=13, depth=2, pad=14)
    bind_text(page.replace_go, '按范围替换列出的命中（排除的不改）；一步完成，可撤销', property='toolTip')
    page.replace_go.clicked.connect(page._replace_enter)
    page.replace_go.setEnabled(False)
    page.find_close = _round("fa5s.times", "关闭查找（Esc）", lambda: page.show_find(False))
    page.replace_count = QLabel()
    page.replace_count.setObjectName("proofreadReplaceCount")
    page.replace_count.setWordWrap(True)
    page.replace_count.hide()
    bar.hide()
    return bar


class _Field(Plate):
    """The frame around a borderless field; it carries the ring while the field has the keyboard."""

    ring = False

    def __init__(self):
        super().__init__(FIELD_RADIUS, lambda home: (field_colour(home), home.calm.line))

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        if self.ring:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(home_colours().calm.link), 2))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), px(FIELD_RADIUS) - 1, px(FIELD_RADIUS) - 1)
            painter.end()


def _field():
    field = _Field()
    row = QHBoxLayout(field)
    row.setContentsMargins(6, 0, 6, 0)
    row.setSpacing(4)
    return field, row


def _round(icon, tip, handler):
    button = PlateButton("", icon, role="quiet", height=30, size=13, radius=15, depth=0, pad=9)
    bind_text(button, tip, property="toolTip")
    bind_text(button, tip, property="accessibleName")
    button.clicked.connect(lambda _checked=False: handler())
    return button


def place_find_bar(page) -> None:
    """The find bar in one line, or in two where the page is narrow."""
    bar, grid = page.replace_bar, page.replace_bar.layout()
    grid.setContentsMargins(px(10), px(9), px(10), px(9))
    narrow = page.stage.width() < px(900)
    for field, widest in ((page.find_field, 420), (page.replace_field, 360)):
        field.setFixedHeight(px(40))
        field.setMaximumWidth(16777215 if narrow else px(widest))
    if narrow == getattr(page, "_find_narrow", None):
        return
    page._find_narrow = narrow
    widgets = (page.find_field, page.replace_field, page.replace_scope, page.replace_one, page.replace_go, page.find_close,
               page.replace_count)
    for widget in widgets:
        grid.removeWidget(widget)
        if widget.parent() is not bar:
            widget.setParent(bar)
    for column in range(7):
        grid.setColumnStretch(column, 0)
    if narrow:
        grid.addWidget(page.find_field, 0, 0, 1, 4)
        grid.addWidget(page.find_close, 0, 4)
        grid.addWidget(page.replace_field, 1, 0)
        for column, widget in enumerate((page.replace_scope, page.replace_one, page.replace_go), 1):
            grid.addWidget(widget, 1, column)
        grid.addWidget(page.replace_count, 2, 0, 1, 5)
        grid.setColumnStretch(0, 1)
    else:
        for column, widget in enumerate(widgets[:5]):
            grid.addWidget(widget, 0, column)
        grid.addWidget(page.find_close, 0, 6)
        grid.addWidget(page.replace_count, 1, 0, 1, 7)
        grid.setColumnStretch(0, 50)
        grid.setColumnStretch(1, 40)
        grid.setColumnStretch(5, 1)     # what is left over stands before the ✕


# ---- the term library --------------------------------------------------------------
def _drawer(page):
    panel = page.left_panel = Plate(24, lambda home: (page_look().paper, home.calm.line))
    panel.setObjectName("proofreadSide")
    layout = page._drawer_layout = QVBoxLayout(panel)
    head = QHBoxLayout()
    head.setSpacing(10)
    title = InkLabel("", 21, lambda home: home.ink, heavy=True)
    bind_text(title, "词库")
    head.addWidget(title)
    head.addStretch(1)
    page.source_terms_enabled = MiniSwitch()
    bind_text(page.source_terms_enabled, '校对时用')
    bind_text(page.source_terms_enabled, '校对原文时用下面选的词库', property='toolTip')
    page.source_terms_enabled.setChecked(True)
    page.source_terms_enabled.toggled.connect(page._source_terms_toggled)
    head.addWidget(page.source_terms_enabled)
    head.addWidget(_round("fa5s.times", "收起词库", lambda: page.show_library(False)))
    layout.addLayout(head)
    page.library_card = panel
    tabs = Strip(wide=True)
    page.rail_tab_group = QButtonGroup(page)
    page.rail_tab_group.setExclusive(True)
    page.rail_tabs = []
    for index, label in enumerate(("原文", "译文")):
        tab = tabs.add(StripTab(height=34))
        bind_text(tab, label)
        tab.set_parts(tr(label), None)
        page.rail_tab_group.addButton(tab, index)
        page.rail_tabs.append(tab)
    page.rail_tabs[0].setChecked(True)
    layout.addWidget(tabs)
    page.rail_pages = QStackedWidget()
    page.rail_pages.setObjectName("proofreadRailPages")
    page.rail_tab_group.idClicked.connect(page.rail_pages.setCurrentIndex)
    layout.addWidget(page.rail_pages, 1)
    page.rail_pages.addWidget(_source_words(page))
    page.rail_pages.addWidget(_translation_words(page))
    panel.hide()
    return panel


def _page_of():
    widget = QWidget()
    widget.setObjectName("proofreadRailPage")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(9)
    return widget, layout


def _source_words(page):
    widget, layout = _page_of()
    page.library_choice = PlateButton("", "fa5s.book", role="quiet", height=40, size=15, radius=13, depth=2, width=120)
    page.library_choice.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    bind_text(page.library_choice, "这支片校对时用哪几本词库", property="toolTip")
    page.library_choice.clicked.connect(lambda: page.show_library_choices(page.library_list.isHidden()))
    layout.addWidget(page.library_choice)
    page.library_list = QListWidget()
    page.library_list.setObjectName("proofreadLibraries")
    page.library_list.setProperty("uiZoomOwnSize", True)     # whole rows: _fit_library_list
    page.library_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.library_list.itemChanged.connect(page._libraries_changed)
    page.library_list.hide()
    layout.addWidget(page.library_list)
    page.library_note = _note()
    page.library_note.hide()
    layout.addWidget(page.library_note)
    row = QHBoxLayout()
    row.setSpacing(8)
    page.term_input = QPlainTextEdit()
    page.term_input.setObjectName("proofreadInput")
    page.term_input.setFixedHeight(42)
    page.term_input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    bind_text(page.term_input, '风丹→枫丹', property='placeholderText')
    bind_text(page.term_input, "左边写常被听错的写法，右边写正确写法，用箭头、空格、“-”或 Tab 隔开；只写一个词就是正确写法。每行一个，"
                               "可以直接从表格粘贴。只想改一句字幕，双击那一句就行。", property="toolTip")
    page.term_input.textChanged.connect(page._preview_terms)
    row.addWidget(page.term_input, 1)
    page.add_button = PlateButton("加入", role="main", height=39, size=15, radius=13, depth=3, pad=16)
    bind_text(page.add_button, '把写好的词加入下面选的词库', property='toolTip')
    page.add_button.clicked.connect(page._add_terms)
    row.addWidget(page.add_button)
    layout.addLayout(row)
    page.term_preview = QLabel()
    page.term_preview.setObjectName("proofreadTermPreview")
    page.term_preview.setWordWrap(True)
    page.term_preview.setTextFormat(Qt.TextFormat.RichText)
    page.term_preview.linkActivated.connect(page._flip_term)
    page.term_preview.hide()
    layout.addWidget(page.term_preview)
    from .glossary_proofread import CATEGORIES
    row = QHBoxLayout()
    row.setSpacing(4)
    row.addWidget(_small("加到"))
    page.target_combo = QComboBox()
    page.target_combo.setEditable(True)
    page.target_combo.setObjectName("proofreadTinyCombo")
    bind_text(page.target_combo.lineEdit(), "词库（可输入新名称）", property="placeholderText")
    page.target_combo.currentIndexChanged.connect(page._target_changed)
    page.target_combo.editTextChanged.connect(page._target_changed)
    row.addWidget(page.target_combo, 1)
    row.addWidget(_small("分类"))
    page.category_combo = QComboBox()
    page.category_combo.setObjectName("proofreadTinyCombo")
    for category in CATEGORIES:
        page.category_combo.addItem(category, category)
    page.category_combo.setCurrentIndex(page.category_combo.findData("其他"))
    row.addWidget(page.category_combo)
    for combo, letters in ((page.target_combo, 6), (page.category_combo, 2)):    # not as wide as their longest entry
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(letters)
    layout.addLayout(row)
    page.target_note = _note()
    layout.addWidget(page.target_note)
    page.add_status = _note()
    page.add_status.hide()
    layout.addWidget(page.add_status)
    page.library_summary = QLabel(widget)       # the whole sentence, for its tip and the audits
    page.library_summary.hide()
    row = QHBoxLayout()
    row.setSpacing(6)
    page.term_filter = SearchField("找词", height=40)
    page.term_filter.setClearButtonEnabled(True)
    page.term_filter.textChanged.connect(page._fill_terms)
    row.addWidget(page.term_filter, 1)
    page.term_suspicious = PlateButton("", role="quiet", height=36, size=14, radius=12, depth=2, pad=12)
    page.term_suspicious.setCheckable(True)
    bind_text(page.term_suspicious, "只看可疑词条：只有一个字、是常用词、这次建议特别多，或你已多次拒绝它的建议", property="toolTip")
    page.term_suspicious.toggled.connect(page._show_suspicious_only)
    page.term_suspicious.toggled.connect(lambda on: page.term_suspicious.set_role("chosen" if on else "quiet"))
    page.term_suspicious.hide()
    row.addWidget(page.term_suspicious)
    layout.addLayout(row)
    row = QHBoxLayout()
    row.setContentsMargins(14, 2, 14, 0)
    row.addWidget(_small("正确写法"))
    row.addSpacing(8)
    row.addWidget(_small("常听错成"))
    row.addStretch(1)
    page.term_count = _small("")
    row.addWidget(page.term_count)
    layout.addLayout(row)
    page.term_list = TermList()
    page.term_list.setObjectName("proofreadTerms")
    page.term_list.setMinimumHeight(100)
    page.term_list.setItemDelegate(TermDelegate(page))
    page.term_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    page.term_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    page.term_list.itemDoubleClicked.connect(lambda *_: page._edit_current_term())
    page.term_list.selectionModel().selectionChanged.connect(lambda *_: page._sync_term_actions())
    layout.addWidget(page.term_list, 1)
    page.term_actions = QWidget()
    row = QHBoxLayout(page.term_actions)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    page.term_find = _word_button("在字幕里找", "fa5s.search", page._find_current_term)
    page.term_edit = _word_button("编辑", "", page._edit_current_term, "编辑词条")
    page.term_toggle = _word_button("停用", "", page._toggle_current_terms,
                                    "停用：词条留在词库里，但不再用来纠错，相关建议立即去掉；可撤销")
    page.term_delete = _word_button("删除", "", page._delete_current_term,
                                    "从词库删除所选词条及其别名（按住 Ctrl 或 Shift 可多选）；只删错误别名请点编辑。可撤销。")
    page.term_undo = _word_button("撤销修改", "", page._undo_term_edit, "撤销词库修改")
    for button in (page.term_find, page.term_edit, page.term_toggle, page.term_delete, page.term_undo):
        row.addWidget(button)
    row.addStretch(1)
    page.term_undo.setEnabled(False)
    page.term_undo.hide()
    layout.addWidget(page.term_actions)
    page.term_actions.hide()
    row = QHBoxLayout()
    row.setSpacing(8)
    page.quick_capture_button = PlateButton("随手贴", "fa5s.paste", role="quiet", height=39, size=15, radius=13, depth=3, width=90)
    bind_text(page.quick_capture_button, '贴上百科、人名表或错词清单，本机拆词或用文字 AI 整理并补易听错别名，加入后立刻重扫全片（快捷键 T）', property='toolTip')
    page.quick_capture_button.clicked.connect(lambda: page._open_quick_capture())
    page.variant_review = PlateButton('同音、近形变体', role="quiet", height=39, size=15, radius=13, depth=3, width=90)
    page.variant_review.clicked.connect(page._open_variant_review)
    for button in (page.quick_capture_button, page.variant_review):
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.addWidget(button, 1)
    layout.addLayout(row)
    return widget


def _translation_words(page):
    widget, layout = _page_of()
    page.translation_card = widget
    from .translation_terms import policy_of
    from .translation_terms_ui import TranslationTermsWidget, captions_of
    terms = page.translation_term_libraries = TranslationTermsWidget(
        lambda: policy_of(page._live_project()[0]), page._store_translation_terms, page,
        context=lambda: captions_of(page._live_project()[0]))
    terms.setObjectName("proofreadTranslationTerms")
    terms.layout().setDirection(QBoxLayout.Direction.TopToBottom)
    terms.layout().setSpacing(6)
    terms.summary.setObjectName("proofreadNote")
    terms.manage.setObjectName("proofreadSoft")
    terms.manage.setFixedHeight(36)
    layout.addWidget(terms)
    page.recheck_translation_button = PlateButton('用这些词重新校对译文', role="quiet", height=39, size=15, radius=13, depth=3,
                                                  width=90)

    def recheck_translation():
        page.text_targets.mode.setCurrentIndex(page.text_targets.mode.findData('translation'))
        page._restart_review(False)
    page.recheck_translation_button.clicked.connect(recheck_translation)
    page.term_conflicts_button = PlateButton('查看术语冲突…', role="quiet", height=39, size=15, radius=13, depth=3, width=90)
    page.term_conflicts_button.clicked.connect(page._show_term_conflicts)
    for button in (page.recheck_translation_button, page.term_conflicts_button):
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(button)
    page.term_conflicts_button.hide()
    layout.addStretch(1)
    return widget


def _word_button(text, icon, handler, tip=""):
    button = PlateButton(text, icon, role="quiet", height=30, size=14, radius=11, depth=0, pad=10)
    button.clicked.connect(handler)
    if tip:
        bind_text(button, tip, property="toolTip")
    return button


def _note(text=""):
    label = QLabel(text)
    label.setObjectName("proofreadNote")
    label.setWordWrap(True)
    return label


def _small(text):
    label = QLabel()
    label.setObjectName("proofreadTiny")
    if text:
        bind_text(label, text)
    return label


# ---- the two menus -----------------------------------------------------------------
def _menu(page):
    """What is not needed for every sentence."""
    from ..studio.text_target_widgets import TextTargetSelector
    menu = page.more_menu = PlateMenu(page.more_button, min_width=320)
    page.count_label = QLabel()
    page.count_label.setObjectName("proofreadCount")
    page.count_label.setWordWrap(True)
    page.count_label.setTextFormat(Qt.TextFormat.RichText)
    menu.add_widget(page.count_label)
    page.targets_caption = menu.add_caption("校对哪些字")
    page.text_targets = TextTargetSelector(page, compact=True)
    page.text_targets.changed.connect(page._text_scope_changed)
    menu.add_widget(page.text_targets)
    menu.add_caption("只看")
    page.menu_filters = {}
    for key, text in (("pending", "要我确认的"), ("changed", "改过的")):
        row = page.menu_filters[key] = menu.add_row(MenuRow(text, "fa5s.filter"))
        row.clicked.connect(lambda _checked=False, key=key: page.filter_buttons[key].click())
    menu.add_caption("检查")
    page.stutter_toggle = _switch("口吃整理", "列出同一人卡顿、起句重来的重复字（只改显示文字，不删音频）；采用后才写回")
    page.stutter_toggle.setChecked(page._stored_stutter())
    page.stutter_toggle.toggled.connect(page._stutter_toggled)
    page.punctuation_toggle = _switch('标点建议', '仅在工程已选择“添加标点”时允许标点建议；与口吃整理独立。')
    page.punctuation_toggle.toggled.connect(page._edit_policy_changed)
    page.auto_play_next = _switch("跳到下一处时自动听")
    for switch in (page.stutter_toggle, page.punctuation_toggle, page.auto_play_next):
        menu.add_widget(switch)
    page.local_button = menu.add_row(MenuRow("按词库重新检查", "fa5s.book"))
    bind_text(page.local_button, '只用所选词库里已确认的写法在本机匹配，不调用 AI', property='toolTip')
    page.local_button.clicked.connect(lambda: page._restart_review(False))
    menu.add_caption("这一页的建议")
    page.batch_all = menu.add_row(MenuRow("全部选上", "fa5s.check-double"))
    page.batch_all.clicked.connect(page._batch_select_all)
    page.select_none = menu.add_row(MenuRow("全部忽略", "fa5s.eye-slash"))
    bind_text(page.select_none, '列出的建议都标为不采用，字幕保持现在的文字（一步，可撤销）', property='toolTip')
    page.select_none.clicked.connect(lambda: page._set_all(False))
    page.list.stutter = page.stutter_toggle.isChecked()


def _switch(text, tip=""):
    switch = MiniSwitch()
    bind_text(switch, text)
    switch.setContentsMargins(12, 0, 0, 0)
    switch.setFixedHeight(px(34))
    if tip:
        bind_text(switch, tip, property="toolTip")
    return switch


def _speakers(page):
    menu = page.speaker_menu = PlateMenu(page.speaker_button, min_width=300)
    card = page.speaker_card = QWidget()
    layout = QVBoxLayout(card)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    page.speaker_rows = QVBoxLayout()
    page.speaker_rows.setSpacing(2)
    layout.addLayout(page.speaker_rows)
    page.hidden_note = _note()
    page.hidden_note.hide()
    layout.addWidget(page.hidden_note)
    page.speaker_note = _note()
    bind_text(page.speaker_note, "点名字只看这一个人。藏起来的人，全部改好、AI 校对和替换都不会动到。")
    layout.addWidget(page.speaker_note)
    menu.add_widget(card)
    page.show_speakers_button = menu.add_row(MenuRow("显示所有人", "fa5s.eye"))
    page.show_speakers_button.clicked.connect(lambda: page._reveal_speakers(None))
    page.show_speakers_button.hide()
    page._speaker_widgets = {}


def _keys(page):
    """The keys come from the shared registry, where they can be changed."""
    shortcuts = {}
    for action_id, keys, handler in (("proofread.find", "Ctrl+F", page._focus_find),
                                     ("proofread.replace", "Ctrl+H", page._open_replace),
                                     ("proofread.undo", "Ctrl+Z", page._undo),
                                     ("proofread.redo", "Ctrl+Y", page._redo),
                                     ("proofread.redo_alt", "Ctrl+Shift+Z", page._redo)):
        shortcut = QShortcut(QKeySequence(keys), page)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(handler)
        shortcuts[action_id] = shortcut
    from ..studio.shortcut_registry import keep_keys
    keep_keys(shortcuts)


# ---- room --------------------------------------------------------------------------
def fit_page(page) -> None:
    """Margins at this zoom; what the top line gives up when it gets narrow: first words, then the title."""
    side = px(12 if page.width() < px(700) else 24)
    page._root_layout.setContentsMargins(side, px(16), side, px(20))
    page._root_layout.setSpacing(px(11))
    page._body_layout.setSpacing(px(14))
    page._drawer_layout.setContentsMargins(px(18), px(16), px(18), px(16))
    page._drawer_layout.setSpacing(px(11))
    wide = page.width()
    page.left_panel.setFixedWidth(min(px(DRAWER), max(px(280), round(wide * .4))))
    room = wide - 2 * side
    words = {page.find_button: "查找替换", page.library_button: "词库", page.back_button: "返回"}
    icons = (page.undo_button, page.redo_button, page.more_button)
    for step in range(5):
        # At high DPI a window can be as narrow as 640 logical pixels. Use
        # the space between icons before Qt starts clipping the filter names.
        compact = step == 4
        page._bar_row.setSpacing(px(4 if compact else 9))
        for button, text in words.items():
            shown = step == 0 or step == 1 and button is page.back_button
            bind_text(button, text if shown else "")
        text_pad, icon_pad = (8, 6) if compact else (16, 13)
        for button in (*words, *icons, page.ai_button, page.select_all):
            pad = text_pad if button.text() else icon_pad
            if button.pad != pad:
                button.pad = pad
                button.updateGeometry()
        page.title_label.setVisible(step < 2)
        page.speaker_button.setMaximumWidth(16777215 if step < 3 else px(110))
        page._bar_row.invalidate()
        if page._bar_row.sizeHint().width() <= room:
            break
    place_find_bar(page)
    page.stage.lay_out()


def frame_qss() -> str:
    """The style sheet's part: words and the few native fields; the rest is painted."""
    from ..design.typography import TITLE_FONT_STACK as heavy
    home, look = home_colours(), page_look()
    field, quiet = field_colour(home), quiet_ground(home)
    warn = home.calm.link
    controls = Path(__file__).resolve().parents[2] / "assets" / "controls"
    chevron = (controls / f"chevron-{'dark' if home.light else 'light'}.svg").as_posix()
    check = (controls / f"check-{'light' if QColor(home.main.ink).lightnessF() > .5 else 'dark'}.svg").as_posix()
    box = mix(home.calm.ground, home.ink, 0.42)
    return f"""
QWidget#proofreadHeader, QStackedWidget#proofreadRailPages, QWidget#proofreadRailPage, QStackedWidget#proofreadSlipPages,
QStackedWidget#proofreadSlipPages > QWidget, QWidget#proofreadTranslationTerms {{ background: transparent; border: 0; }}
QLabel#proofreadTitle {{ background: {home.window}; color: {home.ink}; border-radius: 8px; }}
QLabel#proofreadStatus {{ color: {look.paper}; font-size: 15px; background: transparent; }}
QLabel#proofreadToastUndo {{ color: {look.paper}; font-size: 15px; font-family: {heavy}; font-weight: 800; background: transparent;
    text-decoration: underline; }}
QLabel#proofreadDockHint {{ color: {home.calm.soft}; font-size: 15px; background: transparent; padding: 0 8px; }}
QLabel#proofreadSlipWords {{ color: {home.ink}; font-size: 17px; font-family: {heavy}; font-weight: 800; background: transparent; }}
QLabel#proofreadSlipSmall, QLabel#proofreadTiny {{ color: {home.calm.soft}; font-size: 14px; background: transparent; }}
QLabel#proofreadNote {{ color: {home.calm.soft}; font-size: 14px; background: transparent; }}
QLabel#proofreadCount {{ color: {home.calm.soft}; font-size: 14px; background: transparent; padding: 4px 14px; }}
QLabel#proofreadBatchCount {{ color: {home.ink}; font-size: 15px; font-family: {heavy}; font-weight: 800; background: transparent; }}
QLabel#proofreadHitCount {{ color: {home.calm.soft}; font-size: 14px; background: transparent; padding: 0 4px; }}
QLabel#proofreadReplaceCount {{ color: {home.calm.soft}; font-size: 14px; background: transparent; padding: 0 6px; }}
QLabel#proofreadReplaceCount[warn="true"] {{ color: {warn}; font-family: {heavy}; font-weight: 800; }}
QFrame#proofreadDivider {{ background: {home.calm.line}; border: 0; }}
QLineEdit#proofreadFieldEdit {{ background: transparent; border: 0; padding: 0 2px; min-height: 0; color: {home.ink}; font-size: 16px;
    selection-background-color: {home.chosen.face}; selection-color: {home.chosen.ink}; }}
QTextEdit#proofreadInlineEditor {{ background: {field}; border: 2px solid {home.main.face}; border-radius: 9px; padding: 0 7px;
    color: {home.ink}; selection-background-color: {home.main.face}; selection-color: {home.main.ink}; }}
QPlainTextEdit#proofreadInput {{ background: {field}; border: 1.5px solid {home.calm.line}; border-radius: 13px; padding: 6px 10px;
    color: {home.ink}; font-size: 15px; selection-background-color: {home.chosen.face}; selection-color: {home.chosen.ink}; }}
QPlainTextEdit#proofreadInput:focus {{ border: 2px solid {home.calm.link}; }}
QComboBox#proofreadScopeCombo {{ background: {home.calm.cell}; color: {home.ink}; border: 0; border-radius: 12px; font-size: 15px;
    padding: 0 6px 0 12px; min-height: 38px; }}
QComboBox#proofreadTinyCombo {{ background: transparent; border: 0; color: {home.ink}; font-size: 15px; font-family: {heavy};
    font-weight: 800; padding: 0 2px; min-height: 26px; }}
QComboBox#proofreadTinyCombo QLineEdit {{ background: transparent; border: 0; color: {home.ink}; padding: 0; font-size: 15px; }}
QListWidget#proofreadLibraries {{ background: {quiet}; border: 0; border-radius: 14px; font-size: 15px; padding: 4px; outline: 0; }}
QListWidget#proofreadLibraries::item {{ padding: 0 8px; border-radius: 10px; min-height: 32px; color: {home.ink}; }}
QListWidget#proofreadLibraries::item:hover {{ background: {home.calm.cell}; }}
QListView#proofreadTerms {{ background: transparent; border: 0; outline: 0; }}
QListView#proofreadTerms::item, QListView#proofreadTerms::item:hover, QListView#proofreadTerms::item:selected {{
    background: transparent; border: 0; padding: 0; }}
QLabel#proofreadTermPreview {{ color: {home.ink}; font-size: 14px; background: {quiet}; border: 0; border-radius: 12px; padding: 7px 12px; }}
QLabel#proofreadHint, QFrame#proofreadScope {{ background: {home.calm.ground}; border: 1px solid {home.calm.line}; border-radius: 16px; }}
QLabel#proofreadHint {{ color: {home.ink}; font-size: 15px; padding: 8px 14px; }}
QLabel#proofreadScopeText {{ color: {home.ink}; font-size: 15px; background: transparent; }}
QPushButton#proofreadSoft {{ background: {home.calm.cell}; color: {home.ink}; border: 0; border-radius: 12px; font-size: 15px;
    font-family: {heavy}; font-weight: 800; padding: 0 12px; }}
QPushButton#proofreadSoft:hover {{ background: {mix(home.calm.cell, home.ink, 0.08)}; }}
QListWidget#proofreadLibraries::item:selected {{ background: transparent; color: {home.ink}; }}
QListWidget#proofreadLibraries::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 1.5px solid {box}; background: {field}; }}
QListWidget#proofreadLibraries::indicator:checked {{ background: {home.main.face}; border-color: {home.main.face}; image: url({check}); }}
QComboBox#proofreadScopeCombo::drop-down, QComboBox#proofreadTinyCombo::drop-down {{ border: 0; width: 20px; }}
QComboBox#proofreadScopeCombo::down-arrow, QComboBox#proofreadTinyCombo::down-arrow {{ image: url({chevron}); width: 10px; height: 10px; }}
QFrame#proofreadConflicts {{ background: {home.calm.ground}; border: 1px solid {home.calm.line}; border-radius: 16px; }}
QPushButton#proofreadConflictHeader {{ background: transparent; border: 0; color: {warn}; font-size: 15px; font-family: {heavy};
    font-weight: 800; text-align: left; padding: 4px 2px; }}
QPushButton#proofreadConflictHeader[resolved="true"] {{ color: {home.calm.soft}; }}
QLabel#proofreadConflictExplain {{ color: {home.calm.soft}; font-size: 14px; background: transparent; padding-top: 5px; }}
QScrollArea#proofreadConflictScroll, QWidget#proofreadConflictBody {{ background: transparent; border: 0; }}
QFrame#proofreadConflictRow {{ background: {quiet}; border: 0; border-radius: 12px; }}
QLabel#proofreadConflictTitle, QLabel#proofreadConflictValue {{ color: {home.ink}; font-size: 15px; font-family: {heavy};
    font-weight: 800; background: transparent; }}
QPushButton#proofreadConflictChoice {{ background: {home.calm.cell}; color: {home.ink}; border: 0; border-radius: 10px;
    font-size: 14px; padding: 4px 12px; min-height: 26px; }}
QPushButton#proofreadConflictChoice:checked {{ background: {home.chosen.face}; color: {home.chosen.ink}; font-family: {heavy};
    font-weight: 800; }}
/* Larger rows only: the colours are the shared menu's (design/control_tokens). */
QMenu#proofreadMenu {{ font-size: 15px; }}
"""


__all__ = ['build_page', 'fit_page', 'frame_qss', 'place_find_bar']
