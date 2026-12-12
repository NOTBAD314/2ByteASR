"""The 「专名与方案」 scheme card as a series folder (2026-12-10, draft 2 picked by the user).

Bound project: 「系列方案 · 第 N 集 / <方案名>」 with 「换」, four pages — 本片新词 (this episode's harvest:
收下 / × one by one, 全部收下, 逐个细看 opens the harvest window), 术语 (the scheme's own term library:
search, 「加一个词」, × with 撤销, words taken from this episode marked 「本片新收」), 人名, 样式 — and
「新片自动套用」 / 「现在套用到本片」 at the bottom.

No scheme yet: 「给这个系列建一份方案」 (name, its term library — new or an existing one —, the
episode's named speakers, its style, the 新一集 reminder; 「建好并用在本片」), existing schemes as chips
(one click uses it), and a line saying the home page's 「识别方案」 is something else.

Both cards only build widgets and emit the owning ``FinishChecklistPanel``'s signals; the panel's
stylesheet carries ``folder_qss``.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..design.soft_qss import control_icons, soft_tokens
from ..design.typography import PLAYFUL_FONT_STACK, TITLE_FONT_STACK, UI_FONT_STACK
from ..design.ui_theme import blend_hex
from ..i18n import tr

TABS = (("new", "本片新词"), ("terms", "术语"), ("cast", "人名"), ("style", "样式"))
#: Rows the 术语 page lists before 「在术语库打开」 takes over (a series library can hold thousands).
TERM_ROWS = 60
#: Cards the 本片新词 page lists before 「逐个细看」.
NEW_ROWS = 6


def folder_qss(t) -> str:
    k = soft_tokens(t)
    icon = control_icons(t)
    inner = blend_hex(t.surface, t.text, 0.05 if t.is_light else 0.07)
    track = blend_hex(t.surface, t.text, 0.06 if t.is_light else 0.09)
    tab_on = t.surface if t.is_light else blend_hex(t.surface, t.text, 0.16)
    scope = "QFrame#finishChecklistPanel"
    return f"""
    {scope} QFrame#folderTabTrack {{ background: {track}; border: 0; border-radius: 12px; }}
    {scope} QPushButton#folderTab {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 9px;
        min-height: 28px; padding: 0 6px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 700; }}
    {scope} QPushButton#folderTab:hover {{ color: {t.text}; }}
    {scope} QPushButton#folderTab:checked {{ background: {tab_on}; color: {t.text}; font-weight: 800; }}
    {scope} QFrame#folderPage {{ background: {inner}; border: 0; border-radius: 14px; }}
    {scope} QLabel#folderPageKicker {{ color: {t.text_muted}; font-family: {TITLE_FONT_STACK}; font-size: 11px;
        font-weight: 700; }}
    {scope} QLabel#folderWord {{ font-family: {TITLE_FONT_STACK}; font-size: 14px; font-weight: 800; }}
    {scope} QLabel#folderWordSub {{ color: {t.text_muted}; font-size: 11px; }}
    {scope} QLabel#folderTag {{ background: {blend_hex(t.surface, t.warning, 0.18 if t.is_light else 0.26)};
        color: {t.warning}; border-radius: 6px; padding: 1px 6px; font-family: {TITLE_FONT_STACK}; font-size: 10px;
        font-weight: 800; }}
    {scope} QLabel#folderNewTag {{ background: {k.chip}; color: {t.accent_text}; border-radius: 6px; padding: 1px 7px;
        font-family: {TITLE_FONT_STACK}; font-size: 10px; font-weight: 800; }}
    {scope} QLabel#folderCategory {{ color: {t.text_muted}; font-size: 11px; }}
    {scope} QLabel#folderAlias {{ color: {t.danger}; font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 700; }}
    {scope} QLabel#folderTerm {{ color: {t.success}; font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 800; }}
    {scope} QPushButton#folderAccept, {scope} QPushButton#finishTermAdd, {scope} QPushButton#finishCreateLibrary {{
        background: {k.chip}; color: {t.accent_text}; border: 0; border-radius: 8px; min-height: 26px; padding: 0 10px;
        font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
    {scope} QPushButton#folderAccept:hover, {scope} QPushButton#finishTermAdd:hover,
    {scope} QPushButton#finishCreateLibrary:hover {{ background: {k.chip_hover}; }}
    {scope} QPushButton#folderLook {{ background: transparent; color: {t.text}; border: 0; border-radius: 8px;
        min-height: 26px; padding: 0 8px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
    {scope} QPushButton#folderLook:hover {{ background: {k.fill}; }}
    {scope} QPushButton#folderDismiss, {scope} QPushButton#finishTermDelete {{ background: transparent;
        color: {t.text_muted}; border: 0; border-radius: 11px; min-width: 22px; max-width: 22px; min-height: 22px;
        max-height: 22px; font-size: 14px; font-weight: 700; padding: 0; }}
    {scope} QPushButton#folderDismiss:hover, {scope} QPushButton#finishTermDelete:hover {{ background: {k.fill_hover};
        color: {t.danger}; }}
    {scope} QPushButton#folderAcceptAll {{ background: {t.accent}; color: {t.text_on_accent}; border: 0;
        border-radius: 9px; min-height: 30px; padding: 0 12px; font-family: {TITLE_FONT_STACK}; font-size: 12px;
        font-weight: 800; }}
    {scope} QPushButton#folderAcceptAll:hover {{ background: {t.accent_hover}; }}
    {scope} QPushButton#folderMore, {scope} QPushButton#finishManageGlossary, {scope} QPushButton#finishCheckWithGlossary,
    {scope} QPushButton#finishSchemeSwitch, {scope} QPushButton#finishTermUndo {{ background: transparent;
        color: {t.accent_text}; border: 0; border-radius: 8px; min-height: 26px; padding: 0 8px;
        font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
    {scope} QPushButton#folderMore:hover, {scope} QPushButton#finishManageGlossary:hover,
    {scope} QPushButton#finishCheckWithGlossary:hover, {scope} QPushButton#finishSchemeSwitch:hover,
    {scope} QPushButton#finishTermUndo:hover {{ background: {k.fill}; }}
    {scope} QPushButton#finishSchemeSwitch {{ background: {blend_hex(t.surface, t.text, 0.07)}; color: {t.text}; }}
    {scope} QLineEdit#finishTermSearch, {scope} QLineEdit#finishTermAddWrong, {scope} QLineEdit#finishTermAddRight,
    {scope} QLineEdit#finishNewSchemeName {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
        border-radius: 8px; min-height: 26px; padding: 0 8px; font-family: {UI_FONT_STACK}; font-size: 12px;
        selection-background-color: {t.accent}; selection-color: {t.text_on_accent}; }}
    {scope} QLineEdit#finishTermSearch:focus, {scope} QLineEdit#finishTermAddWrong:focus,
    {scope} QLineEdit#finishTermAddRight:focus, {scope} QLineEdit#finishNewSchemeName:focus {{ border: 1px solid {t.accent}; }}
    {scope} QComboBox#finishNewSchemeGlossary {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border};
        border-radius: 8px; min-height: 26px; padding: 0 8px; font-size: 12px; }}
    {scope} QLabel#folderFormLabel {{ color: {t.text_secondary}; font-family: {TITLE_FONT_STACK}; font-size: 12px;
        font-weight: 700; }}
    {scope} QLabel#folderFormValue {{ font-size: 12px; }}
    {scope} QLabel#folderFormHint, {scope} QLabel#folderFootnote {{ color: {t.text_muted}; font-size: 11px; }}
    {scope} QCheckBox#folderFormCheck::indicator {{ width: 16px; height: 16px; border: 0; border-radius: 5px;
        background: {k.fill_strong}; image: none; }}
    {scope} QCheckBox#folderFormCheck::indicator:checked {{ background: {t.accent}; image: url({icon['check']}); }}
    {scope} QCheckBox#folderFormCheck::indicator:checked:disabled {{ background: {k.primary_disabled}; }}
    {scope} QFrame#finishNewSchemeCard {{ background: transparent; border: 1.5px dashed {blend_hex(t.border_strong, t.accent, 0.45)};
        border-radius: 18px; }}
    {scope} QLabel#folderNewTitle {{ font-family: {PLAYFUL_FONT_STACK}; font-size: 18px; }}
    {scope} QPushButton#finishSchemeChip {{ background: {k.fill}; color: {t.text}; border: 0; border-radius: 9px;
        min-height: 26px; padding: 0 10px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 700; }}
    {scope} QPushButton#finishSchemeChip:hover {{ background: {k.chip}; color: {t.accent_text}; }}
    {scope} QLabel#folderCastDot {{ border-radius: 5px; }}
    """


def _button(text, name, tip="", slot=None) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tip:
        button.setToolTip(tip)
    if slot is not None:
        button.clicked.connect(lambda _c=False: slot())
    return button


def _label(text, name, *, wrap=False, rich=False) -> QLabel:
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    return label


def _row_layout(spacing=6) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(spacing)
    return row


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


class SchemeFolderCard(QFrame):
    """The bound scheme: header, four pages, auto switch and 「现在套用到本片」."""

    def __init__(self, panel, view: dict, *, harvest_cards=(), theme=None):
        super().__init__()
        self.panel = panel
        self.view = view
        self.theme = theme
        self.cards = [card for card in harvest_cards if hasattr(card, "term")]
        self.setObjectName("finishSchemeCard")
        self.setAccessibleName("seriesFolderCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 12)
        lay.setSpacing(9)
        lay.addLayout(self._header())
        lay.addWidget(self._tabs())
        self.page_host = QVBoxLayout()
        self.page_host.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.page_host)
        lay.addLayout(self._footer())
        self.show_tab(panel._folder_tab)

    # ------------------------------------------------------------ frame
    def _header(self) -> QHBoxLayout:
        top = _row_layout()
        names = QVBoxLayout()
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(0)
        kicker = _label(tr("系列方案 · 第 {n} 集", n=self.view.get("episode", 1)), "finishSchemeKicker")
        kicker.setToolTip(tr("方案 = 这个系列的档案：自己的术语库、人名和字幕样式。首页「识别方案」管识别模型，不在这里"))
        names.addWidget(kicker)
        name = _label(self.view["name"], "finishSchemeName", wrap=True)
        names.addWidget(name)
        top.addLayout(names, 1)
        switch = _button(tr("换") + " ▾", "finishSchemeSwitch", tr("给本片换一份方案，或关掉「新一集」提醒"),
                         self._open_switch_menu)
        top.addWidget(switch, 0, Qt.AlignmentFlag.AlignTop)
        gear = self.panel.pipeline_btn
        gear.setParent(self)
        gear.setToolTip(tr("自动开关：套用时带哪几样（术语库、人名、样式），或立即试跑"))
        gear.show()
        top.addWidget(gear, 0, Qt.AlignmentFlag.AlignTop)
        return top

    def _tabs(self) -> QFrame:
        track = QFrame()
        track.setObjectName("folderTabTrack")
        row = QHBoxLayout(track)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        counts = {"new": len(self.cards), "terms": len(self.panel._folder_rows()), "cast": len(self.view.get("cast", ()))}
        self.tab_buttons = {}
        for key, title in TABS:
            text = f"{tr(title)} {counts[key]}" if key in counts else str(tr(title))
            tab = _button(text, "folderTab")
            tab.setCheckable(True)
            tab.setProperty("folderTab", key)
            tab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            tab.clicked.connect(lambda _c=False, value=key: self.show_tab(value))
            row.addWidget(tab, 1)
            self.tab_buttons[key] = tab
        return track

    def _footer(self) -> QHBoxLayout:
        row = _row_layout(8)
        switch = QCheckBox(tr("新片自动套用"))
        switch.setObjectName("finishAutoSwitch")
        switch.setCursor(Qt.CursorShape.PointingHandCursor)
        switch.setChecked(bool(self.view.get("auto")))
        switch.setToolTip(tr("开着：新片识别完就自动套用这个方案（⚙ 里选带哪几样）；关着：只在你点「现在套用到本片」时套"))
        switch.toggled.connect(self.panel._on_auto_toggled)
        self.panel._auto_switch = switch
        row.addWidget(switch)
        row.addStretch(1)
        now = _button("⟳ " + tr("现在套用到本片"), "finishCardTint", tr("按方案现在就对本片套用一次：术语库、人名、样式"),
                      self.panel.apply_now_requested.emit)
        row.addWidget(now)
        return row

    def show_tab(self, key: str) -> None:
        key = key if key in dict(TABS) else "new"
        self.panel._folder_tab = key
        for name, tab in self.tab_buttons.items():
            tab.setChecked(name == key)
        _clear(self.page_host)
        builder = {"new": self._page_new, "terms": self._page_terms, "cast": self._page_cast, "style": self._page_style}[key]
        page = QFrame()
        page.setObjectName("folderPage")
        page.setProperty("folderPage", key)
        box = QVBoxLayout(page)
        box.setContentsMargins(11, 9, 10, 10)
        box.setSpacing(6)
        builder(box)
        self.page_host.addWidget(page)

    # ------------------------------------------------------------ 本片新词
    def _page_new(self, box: QVBoxLayout) -> None:
        t = self.theme
        target = self.panel._harvest_target_text()
        box.addWidget(_label("▤ " + target, "folderPageKicker", wrap=True))
        if not self.cards:
            box.addWidget(_label(tr("本片还没有新词。把认错的名字改对两次，或画面里也写着它，就会出现在这里。"),
                                 "finishSub", wrap=True))
        for card in self.cards[:NEW_ROWS]:
            line = _row_layout(6)
            words = QVBoxLayout()
            words.setContentsMargins(0, 0, 0, 0)
            words.setSpacing(0)
            word = _label("", "folderWord", rich=True)
            aliases = "、".join(card.aliases)
            text = (f'<span style="color:{t.danger}; font-weight:600;">{escape(aliases)}</span>'
                    f'&nbsp;→&nbsp;<span style="color:{t.success};">{escape(card.term)}</span>')
            word.setText(text)
            word.setAccessibleName(f"{aliases} → {card.term}")
            head = _row_layout(5)
            head.addWidget(word)
            if not card.high:
                head.addWidget(_label(tr("待判断"), "folderTag"))
            head.addStretch(1)
            words.addLayout(head)
            sub = [str(tr(card.category)), str(tr("本片 {n} 次", n=card.hits))]
            if card.visuals:
                sub.append(str(tr("画面也写着")))
            words.addWidget(_label(" · ".join(sub), "folderWordSub"))
            line.addLayout(words, 1)
            if card.high:
                line.addWidget(_button(tr("收下"), "folderAccept", tr("收进上面写的术语库"),
                                       lambda item=card: self.panel.harvest_accept_requested.emit((item,))),
                               0, Qt.AlignmentFlag.AlignVCenter)
            else:
                line.addWidget(_button(tr("看看"), "folderLook", tr("在收割窗口里看原句再决定"),
                                       lambda item=card: self.panel.harvest_open_requested.emit(item)),
                               0, Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(_button("×", "folderDismiss", tr("本片不收这个词（不改术语库）"),
                                   lambda item=card: self.panel.harvest_dismiss_requested.emit(item)),
                           0, Qt.AlignmentFlag.AlignVCenter)
            box.addLayout(line)
        foot = _row_layout(6)
        more = _button(tr("逐个细看") + " ›", "folderMore", tr("打开本片术语收割：改写法、换分类、听原句"),
                       lambda: self.panel.harvest_open_requested.emit(None))
        foot.addWidget(more)
        foot.addStretch(1)
        sure = [card for card in self.cards if card.high]
        if sure:
            foot.addWidget(_button("✓ " + tr("全部收下 {n} 个", n=len(sure)), "folderAcceptAll",
                                   tr("把高置信的词都收进上面写的术语库；待判断的留着"),
                                   lambda items=tuple(sure): self.panel.harvest_accept_requested.emit(items)))
        box.addLayout(foot)

    # ------------------------------------------------------------ 术语
    def _page_terms(self, box: QVBoxLayout) -> None:
        # The scheme's own library may have been deleted in the term library: offer a new one then.
        own = self.view.get("own") if not self.view.get("own_missing") else None
        if not own:
            box.addWidget(_label(tr("这个方案还没有自己的术语库。收下新词或加一个词时会新建「{name}」。",
                                    name=self.view.get("new_library", "")), "finishSub", wrap=True))
            box.addWidget(_button(tr("现在新建"), "finishCreateLibrary", tr("新建一本空的术语库，作为这个方案自己的"),
                                  self.panel.library_create_requested.emit), 0, Qt.AlignmentFlag.AlignLeft)
        search = QLineEdit(self.panel._term_query)
        search.setObjectName("finishTermSearch")
        search.setClearButtonEnabled(True)
        search.setPlaceholderText(tr("在「{name}」里找", name=own[1]) if own else tr("找词"))
        box.addWidget(search)
        add = _row_layout(5)
        wrong = QLineEdit()
        wrong.setObjectName("finishTermAddWrong")
        wrong.setPlaceholderText(tr("误识（可空）"))
        right = QLineEdit()
        right.setObjectName("finishTermAddRight")
        right.setPlaceholderText(tr("规范词"))
        arrow = _label("→", "folderCategory")
        go = _button(tr("加一个词"), "finishTermAdd", tr("加进这个方案的术语库"))

        def submit() -> None:
            if right.text().strip():
                self.panel.term_add_requested.emit(wrong.text().strip(), right.text().strip())
        go.clicked.connect(lambda _c=False: submit())
        right.returnPressed.connect(submit)
        add.addWidget(wrong, 1)
        add.addWidget(arrow)
        add.addWidget(right, 1)
        add.addWidget(go)
        box.addLayout(add)
        if self.panel._term_undo_text:
            undo = _row_layout(6)
            undo.addWidget(_label(self.panel._term_undo_text, "folderWordSub", wrap=True), 1)
            undo.addWidget(_button(tr("撤销"), "finishTermUndo", tr("把刚删的词放回去"), self.panel.term_undo_requested.emit))
            box.addLayout(undo)
        self.term_list = QVBoxLayout()
        self.term_list.setContentsMargins(0, 2, 0, 0)
        self.term_list.setSpacing(3)
        box.addLayout(self.term_list)
        self._fill_terms(search.text())
        search.textChanged.connect(self._query_changed)
        foot = QVBoxLayout()
        foot.setContentsMargins(0, 4, 0, 0)
        foot.setSpacing(2)
        rows = self.panel._folder_rows()
        shared = self.view.get("shared") or []
        note = str(tr("共 {n} 条", n=len(rows)))
        if shared:
            count = sum(len(self.panel._rows_of(gid)) for gid, _name in shared)
            names = "、".join(name for _gid, name in shared[:2]) + (str(tr(" 等 {n} 本", n=len(shared))) if len(shared) > 2 else "")
            note += " · " + str(tr("另外引用共用词库「{names}」{n} 条", names=names, n=count))
        foot.addWidget(_label(note, "folderFootnote", wrap=True))
        actions = _row_layout(2)
        actions.addWidget(_button(tr("用术语库检查本片"), "finishCheckWithGlossary",
                                  tr("打开 AI 词库校对，按本片的术语库逐句找错词"), self.panel.check_with_glossary_requested.emit))
        actions.addStretch(1)
        actions.addWidget(_button(tr("在术语库打开"), "finishManageGlossary", tr("打开术语库，增删改词条"),
                                  self.panel.manage_glossaries_requested.emit))
        foot.addLayout(actions)
        box.addLayout(foot)

    def _query_changed(self, text: str) -> None:
        self.panel._term_query = text
        self._fill_terms(text)

    def _fill_terms(self, query: str) -> None:
        _clear(self.term_list)
        needle = str(query or "").strip().casefold()
        fresh = self.panel._folder_new_terms
        rows = [row for row in self.panel._folder_rows()
                if not needle or needle in row["term"].casefold() or any(needle in a.casefold() for a in row["aliases"])]
        rows.sort(key=lambda row: row["term"] not in fresh)
        for row in rows[:TERM_ROWS]:
            host = QWidget()
            host.setObjectName("folderTermRow")
            line = QHBoxLayout(host)
            line.setContentsMargins(0, 1, 0, 1)
            line.setSpacing(6)
            # A word kept as written has no wrong spelling: a quiet dash, not a red one.
            alias = _label("、".join(row["aliases"]) or "—", "folderAlias" if row["aliases"] else "folderCategory")
            alias.setToolTip("、".join(row["aliases"]))
            alias.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            line.addWidget(alias, 5)
            term = _label(row["term"], "folderTerm")
            term.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            line.addWidget(term, 4)
            if row["term"] in fresh:
                tag = _label(tr("本片新收"), "folderNewTag")
            else:
                tag = _label(tr(row.get("category") or "其他"), "folderCategory")
            line.addWidget(tag, 0)
            line.addWidget(_button("×", "finishTermDelete", tr("从这个方案的术语库删掉「{term}」（可撤销）", term=row["term"]),
                                   lambda item=row: self.panel.term_remove_requested.emit(item)))
            self.term_list.addWidget(host)
        if not rows:
            self.term_list.addWidget(_label(tr("没有找到。") if needle else tr("术语库里还没有词。"), "finishSub"))
        elif len(rows) > TERM_ROWS:
            self.term_list.addWidget(_label(tr("只列前 {n} 条，其余在术语库里看。", n=TERM_ROWS), "folderFootnote"))

    # ------------------------------------------------------------ 人名 / 样式
    def _page_cast(self, box: QVBoxLayout) -> None:
        cast = self.view.get("cast") or []
        if not cast:
            box.addWidget(_label(tr("还没记住人名。在说话人管理里起好名字，再从下面「本片要处理」收进方案。"),
                                 "finishSub", wrap=True))
            return
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        for index, (name, color) in enumerate(cast[:24]):
            dot = QLabel()
            dot.setObjectName("folderCastDot")
            dot.setFixedSize(10, 10)
            dot.setStyleSheet(f"background: {color or self.theme.text_muted}; border-radius: 5px;")
            cell = _row_layout(6)
            cell.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            cell.addWidget(_label(name, "folderWord"), 1)
            grid.addLayout(cell, index // 2, index % 2)
        box.addLayout(grid)
        box.addWidget(_label(tr("套用时只给还没起名的说话人起名，不会改你起好的名字。"), "folderFootnote", wrap=True))

    def _page_style(self, box: QVBoxLayout) -> None:
        style = self.view.get("style") or ""
        if style:
            box.addWidget(_label(tr("字幕样式「{name}」", name=style), "folderWord", wrap=True))
            box.addWidget(_label(tr("套用时整片换成这个样式，可撤销。"), "folderFootnote", wrap=True))
        else:
            box.addWidget(_label(tr("还没存字幕样式（本片用默认样式）。在下面「本片要处理」里把本片样式收进方案。"),
                                 "finishSub", wrap=True))
        if self.view.get("style_overrides"):
            box.addWidget(_label(tr("另有从兔白配方带来的样式微调。"), "folderFootnote", wrap=True))

    # ------------------------------------------------------------ 换
    def _open_switch_menu(self) -> None:
        menu = self.switch_menu()
        button = self.findChild(QPushButton, "finishSchemeSwitch")
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def switch_menu(self) -> QMenu:
        """「换」: the other schemes (each action's data is its id) and the 新一集 reminder."""
        menu = QMenu(self)
        for sid, name in self.view.get("schemes") or []:
            action = menu.addAction(name)
            action.setData(sid)
            action.triggered.connect(lambda _c=False, value=sid: self.panel.bind_scheme_requested.emit(value))
        if not self.view.get("schemes"):
            empty = menu.addAction(tr("还没有别的方案"))
            empty.setEnabled(False)
        menu.addSeparator()
        remind = menu.addAction(tr("打开同系列的新工程时提醒我套用"))
        remind.setCheckable(True)
        remind.setChecked(bool(self.view.get("prompt", True)))
        remind.toggled.connect(lambda on: self.panel.episode_prompt_toggled.emit(bool(on)))
        return menu


class NewSchemeCard(QFrame):
    """「给这个系列建一份方案」, in place of the old picker."""

    def __init__(self, panel, view: dict):
        super().__init__()
        self.panel = panel
        self.view = view
        self.setObjectName("finishNewSchemeCard")
        self.setAccessibleName("seriesNewSchemeCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 12, 12)
        lay.setSpacing(7)
        lay.addWidget(_label(tr("系列方案"), "finishSchemeKicker"))
        lay.addWidget(_label(tr("给这个系列建一份方案"), "folderNewTitle", wrap=True))
        form = QGridLayout()
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(7)
        self.checks = {}

        def check(key, row, *, locked=False, on=True):
            box = QCheckBox()
            box.setObjectName("folderFormCheck")
            box.setChecked(on)
            box.setEnabled(not locked)
            box.setCursor(Qt.CursorShape.PointingHandCursor)
            self.checks[key] = box
            form.addWidget(box, row, 0, Qt.AlignmentFlag.AlignTop)
            return box

        check("name", 0, locked=True)
        form.addWidget(_label(tr("名字"), "folderFormLabel"), 0, 1, Qt.AlignmentFlag.AlignTop)
        self.name = QLineEdit(view.get("name") or "")
        self.name.setObjectName("finishNewSchemeName")
        self.name.setPlaceholderText(tr("比如：洛克王国直播"))
        self.name.textChanged.connect(self._name_changed)
        form.addWidget(self.name, 0, 2)

        check("glossary", 1)
        form.addWidget(_label(tr("术语库"), "folderFormLabel"), 1, 1, Qt.AlignmentFlag.AlignTop)
        library = QVBoxLayout()
        library.setContentsMargins(0, 0, 0, 0)
        library.setSpacing(3)
        self.glossary = QComboBox()
        self.glossary.setObjectName("finishNewSchemeGlossary")
        # A long library name must not widen the card past the panel.
        self.glossary.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.glossary.setMinimumContentsLength(10)
        self.glossary.addItem("", "new")
        for gid, name in view.get("glossaries") or []:
            self.glossary.addItem("▤ " + name, gid)
        library.addWidget(self.glossary)
        existing = [name for _gid, name in (view.get("glossaries") or [])[:1]]
        hint = (tr("本片收割的专名会进这里；也可以选已有的「{name}」", name=existing[0]) if existing
                else tr("本片收割的专名会进这里"))
        library.addWidget(_label(hint, "folderFormHint", wrap=True))
        form.addLayout(library, 1, 2)

        cast = list(view.get("cast") or [])
        check("cast", 2, on=bool(cast))
        self.checks["cast"].setEnabled(bool(cast))
        form.addWidget(_label(tr("人名"), "folderFormLabel"), 2, 1)
        form.addWidget(_label(tr("本片已命名 {n} 位：{names}", n=len(cast), names="、".join(cast[:4]) + ("…" if len(cast) > 4 else ""))
                              if cast else tr("本片还没有起好名字的说话人"), "folderFormValue", wrap=True), 2, 2)

        style = str(view.get("style") or "")
        check("style", 3, on=bool(style))
        self.checks["style"].setEnabled(bool(style))
        form.addWidget(_label(tr("样式"), "folderFormLabel"), 3, 1)
        form.addWidget(_label(style or tr("本片用默认样式"), "folderFormValue", wrap=True), 3, 2)

        check("prompt", 4, on=bool(view.get("prompt", True)))
        form.addWidget(_label(tr("提醒"), "folderFormLabel"), 4, 1, Qt.AlignmentFlag.AlignTop)
        form.addWidget(_label(tr("打开同系列的新工程时问我要不要套用"), "folderFormValue", wrap=True), 4, 2)
        form.setColumnStretch(2, 1)
        lay.addLayout(form)

        foot = _row_layout(8)
        note = _label(tr("首页「识别方案」管识别模型，不在这里"), "folderFootnote", wrap=True)
        foot.addWidget(note, 1)
        create = _button(tr("建好并用在本片"), "finishSaveAsScheme",
                         tr("建一份方案（术语库、人名、样式），绑定到这个工程"), self._create)
        foot.addWidget(create, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(foot)

        schemes = list(view.get("schemes") or [])
        if schemes:
            line = QFrame()
            line.setObjectName("finishDivider")
            line.setFixedHeight(1)
            lay.addWidget(line)
            # The chips wrap in a narrow panel; one row would make the card wider than the panel.
            from ..caption_style.motion_inspector_ui import FlowLayout
            chip_host = QWidget()
            chip_host.setObjectName("folderChipHost")
            chips = FlowLayout(chip_host, spacing=5)
            chips.addWidget(_label(tr("已有方案："), "folderFootnote"))
            borrowed = str(view.get("borrowed") or "")
            for sid, name in schemes[:4]:
                chip = _button(f"{name} · {tr('上次用')}" if sid == borrowed else name, "finishSchemeChip",
                               tr("给本片用「{name}」并现在套用一次（上次用的就是它）", name=name) if sid == borrowed
                               else tr("给本片用「{name}」并现在套用一次", name=name),
                               lambda value=sid: self.panel.scheme_use_requested.emit(value))
                chip.setProperty("seriesId", sid)
                chip.setProperty("seriesName", name)
                chips.addWidget(chip)
            if len(schemes) > 4:
                more = _button(tr("更多 ▾"), "folderMore", "", self._more_menu)
                chips.addWidget(more)
            else:
                chips.addWidget(_label(tr("点一个直接用"), "folderFootnote"))
            lay.addWidget(chip_host)
        self._name_changed(self.name.text())

    def _name_changed(self, text: str) -> None:
        name = " ".join(str(text or "").split()) or str(tr("这个系列"))
        self.glossary.setItemText(0, str(tr("新建「{name} · 专名」", name=name)))

    def form(self) -> dict:
        return {
            "name": self.name.text().strip(),
            "glossary": str(self.glossary.currentData() or "new"),
            "use_glossary": self.checks["glossary"].isChecked(),
            "cast": self.checks["cast"].isChecked(),
            "style": self.checks["style"].isChecked(),
            "prompt": self.checks["prompt"].isChecked(),
        }

    def _create(self) -> None:
        if not self.name.text().strip():
            self.name.setFocus()
            return
        self.panel.scheme_create_requested.emit(self.form())

    def _more_menu(self) -> None:
        menu = QMenu(self)
        for sid, name in (self.view.get("schemes") or [])[4:]:
            action = menu.addAction(name)
            action.triggered.connect(lambda _c=False, value=sid: self.panel.scheme_use_requested.emit(value))
        button = self.findChild(QPushButton, "folderMore")
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))


__all__ = ["NewSchemeCard", "SchemeFolderCard", "TABS", "folder_qss"]
