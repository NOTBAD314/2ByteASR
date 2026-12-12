"""「本片术语收割」 in the product's own rounded window (2026-12-10, series folder draft 2).

User, 12-10 (screenshot 4): 「圖四術語收割的彈窗不要win自帶的 而且現在本身這界面不好看要重新設計。」 They
picked draft 2 (``tmp/studio-feedback-20261210/drafts-terms/draft-2.png``): the shell of 「自动开关」
and 「随手贴」 (``RoundedDialogShell``) with 「收进 · <方案名>」 beside the title; a list on the left
grouped 高置信 / 待判断 with a dot per category and a search box; on the right the chosen word: the
wrong and right spellings to type over, category chips, where it goes (the scheme's own library by
default), the episode's sentences with their time codes (a click jumps there), and what AI said.
At the bottom 「AI 帮我筛」, 「略过勾选」 and 「收下 N 个」. With nothing to collect yet, 兔白 (the
app's own picture) says how words get here.

Reading and writing stay in ``glossary/glossary_harvest_ui.py`` (``HarvestService``, ``accept_cards``);
where words go and what a click does are in ``series_folder_flow``.
"""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..design.soft_qss import control_icons, soft_tokens
from ..design.theme_manager import theme_key
from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
from ..design.ui_theme import blend_hex, theme_definition
from ..glossary.ai_term_distiller import CATEGORIES
from ..i18n import tr
from . import series_folder_flow as flow

#: The window's content size (the shell adds its shadow margin), as drawn in draft 2.
SIZE = (720, 572)
LIST_WIDTH = 244  # the left list; the detail keeps ~430 px for the pair, chips and sentences
#: Short names under the list's dots.
SHORT = {'角色名': '角色', '技能名': '技能', '装备名': '装备', '地名': '地名', '梗词': '梗词', '固定误识': '误识', '其他': '其他'}


def _theme():
    return theme_definition(theme_key())


def category_color(t, category: str) -> str:
    """One dot colour per category, from the theme's own colours (so every theme keeps them apart)."""
    return {
        '角色名': blend_hex(t.danger, '#ff9ec4', 0.45),
        '技能名': t.focus,
        '装备名': t.warning,
        '地名': t.success,
        '梗词': t.accent_text,
        '固定误识': t.text_secondary,
    }.get(category, t.text_muted)


def _time(ms: int) -> str:
    seconds = max(0, int(ms) // 1000)
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


def _icon(name: str, color: str, size: int = 14):
    import qtawesome as qta
    from ..design.themed_icons import _prime_platform_font_fallback
    _prime_platform_font_fallback()
    return qta.icon(name, color=color).pixmap(QSize(size, size))


def _qss(t) -> str:
    k = soft_tokens(t)
    icon = control_icons(t)
    pane = blend_hex(t.surface, t.text, 0.035 if t.is_light else 0.05)
    row_on = blend_hex(t.surface, t.accent, 0.16 if t.is_light else 0.24)
    well = blend_hex(t.surface, t.text, 0.06 if t.is_light else 0.075)
    ai_bg = blend_hex(t.surface, t.focus, 0.10 if t.is_light else 0.16)
    will = blend_hex(t.surface, t.success, 0.12 if t.is_light else 0.18)
    return f"""
    QFrame#termHarvestBody {{ background: transparent; border: 0; }}
    QFrame#termHarvestBody QLabel {{ background: transparent; color: {t.text}; font-family: {UI_FONT_STACK}; }}
    QFrame#termHarvestBody QFrame#harvestListPane {{ background: {pane}; border: 0; border-radius: 16px; }}
    QFrame#termHarvestBody QScrollArea, QFrame#termHarvestBody QWidget#harvestListHost,
    QFrame#termHarvestBody QWidget#harvestListViewport, QFrame#termHarvestBody QWidget#harvestDetail,
    QFrame#termHarvestBody QStackedWidget#harvestPages, QFrame#termHarvestBody QWidget#harvestPage
        {{ background: transparent; border: 0; }}
    QFrame#termHarvestBody QLineEdit {{ background: {k.fill}; color: {t.text}; border: 1px solid transparent;
        border-radius: 10px; padding: 0 10px; min-height: 30px; font-family: {UI_FONT_STACK}; font-size: 13px;
        selection-background-color: {t.accent}; selection-color: {t.text_on_accent}; }}
    QFrame#termHarvestBody QLineEdit:focus {{ border: 1px solid {t.accent}; }}
    QFrame#termHarvestBody QLineEdit#harvestAliasEdit {{ color: {t.danger}; font-family: {TITLE_FONT_STACK};
        font-size: 17px; font-weight: 800; min-height: 40px; border-radius: 11px; }}
    QFrame#termHarvestBody QLineEdit#harvestTermEdit {{ color: {t.success}; font-family: {TITLE_FONT_STACK};
        font-size: 17px; font-weight: 800; min-height: 40px; border-radius: 11px; border: 1.5px solid {t.accent}; }}
    QFrame#termHarvestBody QLabel#harvestGroupHead {{ color: {t.text_muted}; font-family: {TITLE_FONT_STACK};
        font-size: 11px; font-weight: 800; letter-spacing: 0.5px; padding: 6px 4px 2px 4px; }}
    QFrame#termHarvestBody QFrame#harvestRow {{ background: transparent; border: 0; border-radius: 11px; }}
    QFrame#termHarvestBody QFrame#harvestRow:hover {{ background: {k.fill}; }}
    QFrame#termHarvestBody QFrame#harvestRow[selected="true"] {{ background: {row_on}; border-left: 3px solid {t.accent}; }}
    QFrame#termHarvestBody QLabel#harvestRowTerm {{ font-family: {TITLE_FONT_STACK}; font-size: 14px; font-weight: 800; }}
    QFrame#termHarvestBody QLabel#harvestRowSub {{ color: {t.text_muted}; font-size: 11px; }}
    QFrame#termHarvestBody QCheckBox {{ background: transparent; color: {t.text}; spacing: 6px; }}
    QFrame#termHarvestBody QCheckBox#harvestRowCheck::indicator {{ width: 18px; height: 18px; border: 0; border-radius: 5px;
        background: {k.fill_strong}; image: none; }}
    QFrame#termHarvestBody QCheckBox#harvestRowCheck::indicator:checked {{ background: {t.accent}; image: url({icon['check']}); }}
    QFrame#termHarvestBody QLabel#harvestLegend, QFrame#termHarvestBody QLabel#harvestSummary {{ color: {t.text_muted};
        font-size: 11px; }}
    QFrame#termHarvestBody QLabel#harvestKicker, QFrame#termHarvestBody QLabel#harvestFieldHead {{ color: {t.text_muted};
        font-family: {TITLE_FONT_STACK}; font-size: 11px; font-weight: 800; letter-spacing: 0.5px; }}
    QFrame#termHarvestBody QLabel#harvestArrow {{ color: {t.text_muted}; font-size: 16px; }}
    QFrame#termHarvestBody QPushButton#harvestCategoryChip {{ background: {k.fill}; color: {t.text_secondary}; border: 0;
        border-radius: 12px; min-height: 24px; padding: 0 8px; font-family: {TITLE_FONT_STACK}; font-size: 12px;
        font-weight: 700; }}
    QFrame#termHarvestBody QPushButton#harvestCategoryChip:hover {{ background: {k.fill_hover}; color: {t.text}; }}
    QFrame#termHarvestBody QPushButton#harvestCategoryChip:checked {{ background: {t.accent}; color: {t.text_on_accent}; }}
    QFrame#termHarvestBody QRadioButton#harvestDestination {{ background: transparent; color: {t.text};
        font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 700; spacing: 8px; }}
    QFrame#termHarvestBody QRadioButton#harvestDestination::indicator {{ width: 12px; height: 12px; border-radius: 8px;
        border: 2px solid {t.border_strong}; background: transparent; image: none; }}
    QFrame#termHarvestBody QRadioButton#harvestDestination::indicator:checked {{ width: 6px; height: 6px;
        border: 5px solid {t.accent}; border-radius: 8px; background: {t.text_on_accent}; image: none; }}
    QFrame#termHarvestBody QLabel#harvestDestTag {{ background: {k.chip}; color: {t.accent_text}; border-radius: 7px;
        padding: 1px 7px; font-family: {TITLE_FONT_STACK}; font-size: 11px; font-weight: 700; }}
    QFrame#termHarvestBody QLabel#harvestDestNote {{ color: {t.text_muted}; font-size: 11px; }}
    QFrame#termHarvestBody QFrame#harvestContexts {{ background: {well}; border: 0; border-radius: 12px; }}
    QFrame#termHarvestBody QFrame#harvestContextRow {{ background: transparent; border: 0; border-radius: 8px; }}
    QFrame#termHarvestBody QFrame#harvestContextRow:hover {{ background: {k.fill_hover}; }}
    QFrame#termHarvestBody QLabel#harvestTime {{ background: {k.fill_strong}; color: {t.text_secondary}; border-radius: 6px;
        padding: 1px 6px; font-family: Consolas, {UI_FONT_STACK}; font-size: 11px; font-weight: 700; }}
    QFrame#termHarvestBody QLabel#harvestSentence {{ font-size: 13px; }}
    QFrame#termHarvestBody QLabel#harvestJumpHint {{ color: {t.text_muted}; font-size: 11px; }}
    QFrame#termHarvestBody QFrame#harvestAiNote {{ background: {ai_bg}; border: 0; border-radius: 12px; }}
    QFrame#termHarvestBody QLabel#harvestAiText {{ font-size: 12px; }}
    QFrame#termHarvestBody QCheckBox#harvestAiSwitch {{ font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 800; }}
    QFrame#termHarvestBody QCheckBox#harvestAiSwitch::indicator {{ width: 36px; height: 20px; border: 0; border-radius: 0;
        background: transparent; image: url({icon['switch_off']}); }}
    QFrame#termHarvestBody QCheckBox#harvestAiSwitch::indicator:checked {{ image: url({icon['switch_on']}); }}
    QFrame#termHarvestBody QLabel#harvestAiPrivacy {{ color: {t.text_muted}; font-size: 11px; }}
    QFrame#termHarvestBody QLabel#harvestNotice {{ color: {t.text_secondary}; font-size: 12px; }}
    QFrame#termHarvestBody QPushButton#harvestSkip {{ background: transparent; color: {t.text_secondary}; border: 0;
        border-radius: 11px; min-height: 38px; padding: 0 14px; font-family: {TITLE_FONT_STACK}; font-size: 14px;
        font-weight: 800; }}
    QFrame#termHarvestBody QPushButton#harvestSkip:hover {{ background: {k.fill}; color: {t.text}; }}
    QFrame#termHarvestBody QPushButton#harvestAccept, QFrame#termHarvestBody QPushButton#harvestCheckGlossary {{
        background: {t.accent}; color: {t.text_on_accent}; border: 0; border-radius: 12px; min-height: 38px;
        padding: 0 18px; font-family: {TITLE_FONT_STACK}; font-size: 14px; font-weight: 800; }}
    QFrame#termHarvestBody QPushButton#harvestAccept:hover, QFrame#termHarvestBody QPushButton#harvestCheckGlossary:hover {{
        background: {t.accent_hover}; }}
    QFrame#termHarvestBody QPushButton#harvestAccept:disabled {{ background: {k.primary_disabled}; color: {t.text_on_accent}; }}
    QFrame#termHarvestBody QPushButton#harvestCheckGlossary {{ background: {k.chip}; color: {t.accent_text};
        min-height: 32px; font-size: 13px; }}
    QFrame#termHarvestBody QPushButton#harvestCheckGlossary:hover {{ background: {k.chip_hover}; }}
    QFrame#termHarvestBody QFrame#harvestEmptyList {{ background: transparent; border: 1.5px dashed {t.border_strong};
        border-radius: 16px; }}
    QFrame#termHarvestBody QLabel#harvestEmptyListText {{ color: {t.text_muted}; font-size: 13px; }}
    QFrame#termHarvestBody QLabel#harvestBubble {{ background: {well}; border-radius: 14px; padding: 12px 14px;
        font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 700; }}
    QFrame#termHarvestBody QFrame#harvestWillBox {{ background: {will}; border: 0; border-radius: 12px; }}
    QFrame#termHarvestBody QFrame#harvestWontBox {{ background: {well}; border: 0; border-radius: 12px; }}
    QFrame#termHarvestBody QLabel#harvestBoxHead {{ font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 800; }}
    QFrame#termHarvestBody QFrame#harvestWillBox QLabel#harvestBoxHead {{ color: {t.success}; }}
    QFrame#termHarvestBody QFrame#harvestWontBox QLabel#harvestBoxHead {{ color: {t.text_muted}; }}
    QFrame#termHarvestBody QLabel#harvestBoxText {{ font-size: 12px; }}
    QFrame#termHarvestBody QFrame#harvestWontBox QLabel#harvestBoxText {{ color: {t.text_secondary}; }}
    """


class _Clickable(QFrame):
    """A frame that calls ``on_click`` when pressed (rows and sentences)."""

    def __init__(self, name: str, on_click, parent=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.on_click = on_click
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and callable(self.on_click):
            self.on_click()
            event.accept()
            return
        super().mousePressEvent(event)


class HarvestRow(_Clickable):
    """One word in the left list: a check (take it), the word, its wrong spelling and count, a dot."""

    def __init__(self, card, window):
        super().__init__('harvestRow', lambda: window.select_card(card))
        self.card = card
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 10, 6)
        lay.setSpacing(9)
        self.check = QCheckBox()
        self.check.setObjectName('harvestRowCheck')
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check.setToolTip(tr('勾上的会在「收下」时收进术语库'))
        lay.addWidget(self.check, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(0)
        self.term = QLabel()
        self.term.setObjectName('harvestRowTerm')
        self.term.setTextFormat(Qt.TextFormat.PlainText)
        self.sub = QLabel()
        self.sub.setObjectName('harvestRowSub')
        self.sub.setTextFormat(Qt.TextFormat.PlainText)
        text.addWidget(self.term)
        text.addWidget(self.sub)
        lay.addLayout(text, 1)
        self.dot = QLabel()
        self.dot.setFixedSize(8, 8)
        lay.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)

    def paint(self, state, selected: bool) -> None:
        t = _theme()
        self.term.setText(state['term'])
        bits = ['、'.join(state['aliases']), f'×{self.card.hits}']
        if self.card.visuals:
            bits.append(tr('画面也有'))
        self.sub.setText(' · '.join(bits))
        self.dot.setStyleSheet(f'background: {category_color(t, state["category"])}; border-radius: 4px;')
        self.dot.setToolTip(state['category'])
        if self.check.isChecked() != state['checked']:
            self.check.blockSignals(True)
            self.check.setChecked(state['checked'])
            self.check.blockSignals(False)
        if self.property('selected') != ('true' if selected else 'false'):
            self.setProperty('selected', 'true' if selected else 'false')
            self.style().unpolish(self)
            self.style().polish(self)


class TermHarvestWindow(QDialog):
    """The review window ``HarvestService`` opens (``install`` passes this class as its factory)."""

    def __init__(self, service):
        super().__init__(service.page if isinstance(service.page, QWidget) else None)
        self.service = service
        self.page = service.page
        self.result = None
        self.catalog = {}
        self.cards = []
        self.state: dict[tuple, dict] = {}
        self.current = None
        self.rows: list[HarvestRow] = []
        self.destination_buttons: list[tuple[str, QRadioButton]] = []
        self.category_buttons: dict[str, QPushButton] = {}
        self.alias_edits: list[QLineEdit] = []
        self.context_rows: list[tuple[str, QFrame]] = []
        self._choice_cache: dict[tuple, list] = {}

        self.body = QFrame()
        self.body.setObjectName('termHarvestBody')
        outer = QVBoxLayout(self.body)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(10)
        self.pages = QStackedWidget()
        self.pages.setObjectName('harvestPages')
        self.pages.addWidget(self._build_main())
        self.pages.addWidget(self._build_empty())
        outer.addWidget(self.pages, 1)
        outer.addLayout(self._build_bottom())

        from ..app.rounded_dialog import RoundedDialogShell
        self.shell = RoundedDialogShell(self, self.body, title=str(tr('本片术语收割')), chip='',
                                        size=SIZE, margins=(22, 14, 18, 16))
        self.refresh_theme()

    # ------------------------------------------------------------ building
    def _build_main(self) -> QWidget:
        host = QWidget()
        host.setObjectName('harvestPage')
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        pane = QFrame()
        pane.setObjectName('harvestListPane')
        pane.setFixedWidth(LIST_WIDTH)
        side = QVBoxLayout(pane)
        side.setContentsMargins(10, 10, 10, 10)
        side.setSpacing(4)
        self.search = QLineEdit()
        self.search.setObjectName('harvestSearch')
        self.search.setPlaceholderText(tr('搜索误识或规范词'))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self._render_list())
        side.addWidget(self.search)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_scroll.viewport().setObjectName('harvestListViewport')
        self.list_host = QWidget()
        self.list_host.setObjectName('harvestListHost')
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 4, 0, 4)
        self.list_layout.setSpacing(2)
        self.list_layout.addStretch(1)
        self.list_scroll.setWidget(self.list_host)
        side.addWidget(self.list_scroll, 1)
        self.summary = QLabel()
        self.summary.setObjectName('harvestSummary')
        self.summary.setWordWrap(True)
        side.addWidget(self.summary)
        self.legend = QLabel()
        self.legend.setObjectName('harvestLegend')
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        side.addWidget(self.legend)
        lay.addWidget(pane)

        detail = QWidget()
        detail.setObjectName('harvestDetail')
        self.detail_layout = QVBoxLayout(detail)
        self.detail_layout.setContentsMargins(0, 2, 0, 0)
        self.detail_layout.setSpacing(8)
        self.kicker = QLabel()
        self.kicker.setObjectName('harvestKicker')
        self.detail_layout.addWidget(self.kicker)

        pair = QGridLayout()
        pair.setContentsMargins(0, 0, 0, 0)
        pair.setHorizontalSpacing(8)
        pair.setVerticalSpacing(4)
        wrong_head = QLabel(tr('误识（字幕里原来写的）'))
        wrong_head.setObjectName('harvestFieldHead')
        right_head = QLabel(tr('规范词（以后都写成）'))
        right_head.setObjectName('harvestFieldHead')
        pair.addWidget(wrong_head, 0, 0)
        pair.addWidget(right_head, 0, 2)
        self.alias_host = QVBoxLayout()
        self.alias_host.setContentsMargins(0, 0, 0, 0)
        self.alias_host.setSpacing(4)
        pair.addLayout(self.alias_host, 1, 0)
        arrow = QLabel('→')
        arrow.setObjectName('harvestArrow')
        pair.addWidget(arrow, 1, 1, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.term_edit = QLineEdit()
        self.term_edit.setObjectName('harvestTermEdit')
        self.term_edit.setPlaceholderText(tr('规范词'))
        self.term_edit.textEdited.connect(self._edited)
        pair.addWidget(self.term_edit, 1, 2, Qt.AlignmentFlag.AlignTop)
        pair.setColumnStretch(0, 1)
        pair.setColumnStretch(2, 1)
        self.detail_layout.addLayout(pair)

        head = QLabel(tr('分类'))
        head.setObjectName('harvestFieldHead')
        self.detail_layout.addWidget(head)
        from ..caption_style.motion_inspector_ui import FlowLayout
        chip_host = QWidget()
        chip_host.setObjectName('harvestDetail')
        chips = FlowLayout(chip_host, spacing=5)  # seven chips wrap instead of running over each other
        self.category_group = QButtonGroup(self)
        self.category_group.setExclusive(True)
        for name in CATEGORIES:
            chip = QPushButton(tr(name))
            chip.setObjectName('harvestCategoryChip')
            chip.setCheckable(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, value=name: self._set_category(value))
            self.category_group.addButton(chip)
            self.category_buttons[name] = chip
            chips.addWidget(chip)
        self.detail_layout.addWidget(chip_host)

        head = QLabel(tr('收进'))
        head.setObjectName('harvestFieldHead')
        self.detail_layout.addWidget(head)
        self.destination_host = QVBoxLayout()
        self.destination_host.setContentsMargins(0, 0, 0, 0)
        self.destination_host.setSpacing(3)
        self.destination_group = QButtonGroup(self)
        self.destination_group.setExclusive(True)
        self.detail_layout.addLayout(self.destination_host)

        self.contexts = QFrame()
        self.contexts.setObjectName('harvestContexts')
        self.context_layout = QVBoxLayout(self.contexts)
        self.context_layout.setContentsMargins(8, 7, 10, 7)
        self.context_layout.setSpacing(1)
        self.detail_layout.addWidget(self.contexts)

        self.ai_note = QFrame()
        self.ai_note.setObjectName('harvestAiNote')
        note = QHBoxLayout(self.ai_note)
        note.setContentsMargins(10, 7, 10, 7)
        note.setSpacing(7)
        self.ai_icon = QLabel()
        note.addWidget(self.ai_icon, 0, Qt.AlignmentFlag.AlignTop)
        self.ai_text = QLabel()
        self.ai_text.setObjectName('harvestAiText')
        self.ai_text.setTextFormat(Qt.TextFormat.RichText)
        self.ai_text.setWordWrap(True)
        note.addWidget(self.ai_text, 1)
        self.detail_layout.addWidget(self.ai_note)
        self.detail_layout.addStretch(1)
        lay.addWidget(detail, 1)
        return host

    def _build_empty(self) -> QWidget:
        host = QWidget()
        host.setObjectName('harvestPage')
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        blank = QFrame()
        blank.setObjectName('harvestEmptyList')
        blank.setFixedWidth(LIST_WIDTH)
        inner = QVBoxLayout(blank)
        inner.addStretch(1)
        self.empty_icon = QLabel()
        self.empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(self.empty_icon)
        text = QLabel(tr('这里会列出\n本片学到的专名'))
        text.setObjectName('harvestEmptyListText')
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(text)
        inner.addStretch(1)
        lay.addWidget(blank)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(12)
        talk = QHBoxLayout()
        talk.setSpacing(10)
        self.bunny = QLabel()
        self.bunny.setObjectName('harvestBunny')
        self.bunny.setFixedWidth(104)
        self.bunny.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        talk.addWidget(self.bunny, 0, Qt.AlignmentFlag.AlignTop)
        self.bubble = QLabel()
        self.bubble.setObjectName('harvestBubble')
        self.bubble.setWordWrap(True)
        self.bubble.setTextFormat(Qt.TextFormat.RichText)
        talk.addWidget(self.bubble, 1, Qt.AlignmentFlag.AlignTop)
        right.addLayout(talk)
        boxes = QHBoxLayout()
        boxes.setSpacing(10)
        for name, head, body in (
            ('harvestWillBox', tr('会出现'), tr('角色、技能、装备、地名\n反复认错的固定写法')),
            ('harvestWontBox', tr('不会出现'), tr('标点、语气词、断句\n只改一次的普通词')),
        ):
            box = QFrame()
            box.setObjectName(name)
            stack = QVBoxLayout(box)
            stack.setContentsMargins(12, 9, 12, 10)
            stack.setSpacing(3)
            title = QLabel(head)
            title.setObjectName('harvestBoxHead')
            stack.addWidget(title)
            words = QLabel(body)
            words.setObjectName('harvestBoxText')
            words.setWordWrap(True)
            stack.addWidget(words)
            boxes.addWidget(box, 1)
        right.addLayout(boxes)
        check_row = QHBoxLayout()
        check_row.addStretch(1)
        self.check_button = QPushButton(tr('先用术语库检查本片'))
        self.check_button.setObjectName('harvestCheckGlossary')
        self.check_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_button.setToolTip(tr('打开 AI 词库校对，按本片的术语库逐句找错词'))
        self.check_button.clicked.connect(self._check_with_glossary)
        check_row.addWidget(self.check_button)
        right.addLayout(check_row)
        right.addStretch(1)
        lay.addLayout(right, 1)
        return host

    def _build_bottom(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)
        self.ai_switch = QCheckBox(tr('AI 帮我筛'))
        self.ai_switch.setObjectName('harvestAiSwitch')
        self.ai_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ai_switch.setToolTip(tr('用「AI 校对」的服务删掉不像专名的、补分类和释义；只发词对和次数，不发字幕原句。只对本片有效'))
        self.ai_switch.setChecked(bool(self.service.allow_ai))
        self.ai_switch.toggled.connect(self.service.set_ai)
        bar.addWidget(self.ai_switch)
        self.ai_privacy = QLabel()
        self.ai_privacy.setObjectName('harvestAiPrivacy')
        bar.addWidget(self.ai_privacy)
        self.notice = QLabel()
        self.notice.setObjectName('harvestNotice')
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.notice, 1)
        self.skip_button = QPushButton(tr('略过勾选'))
        self.skip_button.setObjectName('harvestSkip')
        self.skip_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_button.setToolTip(tr('勾上的词本片不再提；不改术语库'))
        self.skip_button.clicked.connect(self.skip_checked)
        bar.addWidget(self.skip_button)
        self.accept_button = QPushButton()
        self.accept_button.setObjectName('harvestAccept')
        self.accept_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.accept_button.clicked.connect(self.accept_checked)
        bar.addWidget(self.accept_button)
        return bar

    # ------------------------------------------------------------ state
    def _state(self, card) -> dict:
        key = tuple(card.ids)
        state = self.state.get(key)
        if state is None:
            choices = self._choices(card)
            state = self.state[key] = {
                'checked': bool(card.high), 'category': card.category if card.category in CATEGORIES else '其他',
                'aliases': list(card.aliases), 'term': card.term,
                'destination': choices[0]['id'] if choices else '',
            }
        return state

    def _choices(self, card) -> list:
        """Where ``card`` may go (cached per reading: cards recorded the same way share the answer)."""
        key = (str(getattr(card, 'binding', '') or ''), tuple(getattr(card, 'options', ()) or ()))
        if key not in self._choice_cache:
            self._choice_cache[key] = flow.harvest_destinations(self.page, card)
        return self._choice_cache[key]

    def render(self, result, catalog) -> None:
        """Show the service's latest reading (called after every refresh)."""
        self._store_edits()
        self._choice_cache = {}
        self.result, self.catalog = result, dict(catalog or {})
        self.cards = list(getattr(result, 'cards', ()) or ())
        keys = {tuple(card.ids) for card in self.cards}
        self.state = {key: value for key, value in self.state.items() if key in keys}
        target = flow.harvest_target_name(self.page)
        self.shell.chip.setText(str(tr('收进 · {name}', name=target)) if target else str(tr('还没有词库')))
        self.shell.chip.setVisible(True)
        empty = not self.cards
        self.pages.setCurrentIndex(1 if empty else 0)
        for widget in (self.ai_switch, self.ai_privacy, self.skip_button, self.accept_button):
            widget.setVisible(not empty)
        if empty:
            self._paint_empty()
            self.current = None
            return
        if self.current is None or tuple(self.current.ids) not in keys:
            self.current = self.cards[0]
        else:
            self.current = next(card for card in self.cards if tuple(card.ids) == tuple(self.current.ids))
        self._render_list()
        self._render_detail()

    def show_notice(self, text: str) -> None:
        self.notice.setText(str(text or ''))
        self.notice.setToolTip(str(text or ''))

    def select_card(self, card) -> None:
        wanted = tuple(getattr(card, 'ids', ()) or ())
        match = next((item for item in self.cards if wanted and tuple(item.ids) == wanted), None)
        if match is None:
            return
        self._store_edits()
        self.current = match
        self._render_list()
        self._render_detail()

    def checked_cards(self) -> list:
        return [card for card in self.cards if self._state(card)['checked']]

    # ------------------------------------------------------------ the list
    def _render_list(self) -> None:
        t = _theme()
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.rows = []
        needle = self.search.text().strip().casefold()
        shown = [card for card in self.cards
                 if not needle or needle in card.term.casefold() or any(needle in alias.casefold() for alias in card.aliases)
                 or needle in self._state(card)['term'].casefold()]
        for high, title in ((True, '高置信'), (False, '待判断')):
            group = [card for card in shown if bool(card.high) == high]
            if not group:
                continue
            head = QLabel(tr('{group} · {n}', group=tr(title), n=len(group)))
            head.setObjectName('harvestGroupHead')
            self.list_layout.insertWidget(self.list_layout.count() - 1, head)
            for card in group:
                row = HarvestRow(card, self)
                row.paint(self._state(card), self.current is not None and tuple(card.ids) == tuple(self.current.ids))
                row.check.toggled.connect(lambda on, item=card: self._set_checked(item, on))
                self.list_layout.insertWidget(self.list_layout.count() - 1, row)
                self.rows.append(row)
        present = list(dict.fromkeys(self._state(card)['category'] for card in self.cards))
        self.legend.setText('&nbsp;&nbsp;'.join(
            f'<span style="color:{category_color(t, name)};">●</span>&nbsp;{escape(str(tr(SHORT.get(name, name))))}'
            for name in present))
        accepted = int(getattr(self.result, 'accepted', 0) or 0)
        dismissed = int(getattr(self.result, 'dismissed', 0) or 0)
        self.summary.setText(str(tr('本片已收 {a} 个 · 略过 {d} 个', a=accepted, d=dismissed))
                             if accepted or dismissed else '')
        self.summary.setVisible(bool(accepted or dismissed))
        self.summary.setToolTip(str(getattr(self.result, 'summary', '') or ''))
        self._paint_accept()

    def _set_checked(self, card, on: bool) -> None:
        self._state(card)['checked'] = bool(on)
        self._paint_accept()

    def _paint_accept(self) -> None:
        count = len(self.checked_cards())
        self.accept_button.setText(str(tr('✓ 收下 {n} 个', n=count)))
        self.accept_button.setEnabled(count > 0)
        self.skip_button.setEnabled(count > 0)

    # ------------------------------------------------------------ the detail
    def _render_detail(self) -> None:
        card = self.current
        if card is None:
            return
        t = _theme()
        state = self._state(card)
        counts = ' · '.join(f'{tr(label)} {count}' for label, count in (getattr(card, 'origin_counts', ()) or ()))
        self.kicker.setText(str(tr('本片 {n} 次', n=card.hits)) + (f' · {counts}' if counts else ''))
        _clear(self.alias_host)
        self.alias_edits = []
        for alias in state['aliases']:
            field = QLineEdit(alias)
            field.setObjectName('harvestAliasEdit')
            field.setPlaceholderText(tr('误识写法'))
            field.textEdited.connect(self._edited)
            self.alias_host.addWidget(field)
            self.alias_edits.append(field)
        self.term_edit.setText(state['term'])
        for name, chip in self.category_buttons.items():
            chip.setChecked(name == state['category'])
        self._render_destinations(card, state)
        self._render_contexts(card, state)
        ai = str(getattr(card, 'ai_note', '') or '')
        self.ai_icon.setPixmap(_icon('fa5s.robot' if ai else 'fa5s.info-circle', t.focus if ai else t.text_muted, 14))
        if ai:
            text = escape(str(tr('AI：保留，{note}', note=ai)) if ai != '保留' else str(tr('AI：保留')))
            sent = escape(str(tr('只发了「{pair}」', pair=f"{'、'.join(card.aliases)}→{card.term} · {card.hits}")))
            self.ai_text.setText(f'<b>{text}</b>&nbsp;&nbsp;<span style="color:{t.text_muted};">{sent}</span>')
        else:
            self.ai_text.setText(f'<span style="color:{t.text_secondary};">{escape(str(card.definition))}</span>')
        self.ai_note.setVisible(True)

    def _render_destinations(self, card, state) -> None:
        _clear(self.destination_host)
        for button in self.destination_group.buttons():
            self.destination_group.removeButton(button)
        self.destination_buttons = []
        choices = self._choices(card)
        if state['destination'] not in {choice['id'] for choice in choices} and choices:
            state['destination'] = choices[0]['id']
        for choice in choices:
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(7)
            radio = QRadioButton(choice['name'])
            radio.setObjectName('harvestDestination')
            radio.setCursor(Qt.CursorShape.PointingHandCursor)
            radio.setChecked(choice['id'] == state['destination'])
            radio.toggled.connect(lambda on, value=choice['id']: on and self._set_destination(value))
            self.destination_group.addButton(radio)
            line.addWidget(radio)
            if choice['kind'] == 'scheme':
                tag = QLabel(tr(choice['tag']))
                tag.setObjectName('harvestDestTag')
            else:
                tag = QLabel(tr(choice['tag']))
                tag.setObjectName('harvestDestNote')
            line.addWidget(tag)
            line.addStretch(1)
            self.destination_host.addLayout(line)
            self.destination_buttons.append((choice['id'], radio))

    def _render_contexts(self, card, state) -> None:
        t = _theme()
        _clear(self.context_layout)
        self.context_rows = []
        refs = list(getattr(card, 'cue_refs', ()) or ()) or [('', text) for text in card.contexts]
        starts = flow.cue_starts(self.page, [cue for cue, _text in refs if cue])
        term = state['term'] or card.term
        for cue, text in refs[:3]:
            row = _Clickable('harvestContextRow', (lambda cid=cue: flow.jump_to_cue(self.page, cid)) if cue in starts else None)
            line = QHBoxLayout(row)
            line.setContentsMargins(4, 3, 4, 3)
            line.setSpacing(8)
            stamp = QLabel(_time(starts[cue]) if cue in starts else '--:--')
            stamp.setObjectName('harvestTime')
            line.addWidget(stamp, 0, Qt.AlignmentFlag.AlignVCenter)
            sentence = QLabel()
            sentence.setObjectName('harvestSentence')
            sentence.setTextFormat(Qt.TextFormat.RichText)
            mark = blend_hex(t.surface, t.accent, 0.30 if t.is_light else 0.38)
            shown = escape(str(text)).replace(escape(term), f'<span style="background:{mark}; color:{t.accent_text};">'
                                                             f'{escape(term)}</span>') if term else escape(str(text))
            sentence.setText(shown)
            sentence.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            sentence.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            line.addWidget(sentence, 1)
            if cue not in starts:
                row.setCursor(Qt.CursorShape.ArrowCursor)
            self.context_layout.addWidget(row)
            self.context_rows.append((cue, row))
        if starts:
            hint = QLabel(tr('点时间码跳过去'))
            hint.setObjectName('harvestJumpHint')
            hint.setAlignment(Qt.AlignmentFlag.AlignRight)
            self.context_layout.addWidget(hint)
        self.contexts.setVisible(bool(refs))

    def _store_edits(self) -> None:
        card = self.current
        if card is None or tuple(card.ids) not in self.state:
            return
        state = self.state[tuple(card.ids)]
        if self.alias_edits and len(self.alias_edits) == len(state['aliases']):
            state['aliases'] = [field.text().strip() for field in self.alias_edits]
        if self.term_edit.text().strip():
            state['term'] = self.term_edit.text().strip()

    def _edited(self, _text: str = '') -> None:
        self._store_edits()
        for row in self.rows:
            if self.current is not None and tuple(row.card.ids) == tuple(self.current.ids):
                row.paint(self._state(row.card), True)

    def _set_category(self, name: str) -> None:
        if self.current is not None:
            self._state(self.current)['category'] = name
            self._render_list()

    def _set_destination(self, value: str) -> None:
        if self.current is not None:
            self._state(self.current)['destination'] = value

    # ------------------------------------------------------------ actions
    def accept_checked(self) -> None:
        self._store_edits()
        rows = []
        for card in self.checked_cards():
            state = self._state(card)
            if not state['term'] or not all(state['aliases']):
                self.select_card(card)
                self.show_notice(tr('请填写「{term}」的误识写法和规范词。', term=card.term))
                return
            rows.append((card, state['destination'], state['category'], tuple(state['aliases']), state['term']))
        if not rows:
            return
        try:
            started = flow.accept_harvest(self.page, rows)
        except (OSError, ValueError) as exc:
            self.show_notice(tr('没收下：{error}', error=str(exc)[:120]))
            return
        if not started:
            self.show_notice(tr('上一步还没写完，稍等再点。'))

    def skip_checked(self) -> None:
        cards = self.checked_cards()
        if cards and not flow.dismiss_harvest(self.page, cards):
            self.show_notice(tr('上一步还没写完，稍等再点。'))

    def _check_with_glossary(self) -> None:
        from .studio_finish_flow import check_with_glossaries
        check_with_glossaries(self.page)

    # ------------------------------------------------------------ look
    def _paint_empty(self) -> None:
        t = _theme()
        self.empty_icon.setPixmap(_icon('fa5s.inbox', t.text_muted, 26))
        # The library the words would go to (the chip names the scheme; the bubble names its library).
        choices = flow.harvest_destinations(self.page)
        target = choices[0]['name'] if choices else (flow.harvest_target_name(self.page) or str(tr('还没有词库')))
        accepted = int(getattr(self.result, 'accepted', 0) or 0)
        dismissed = int(getattr(self.result, 'dismissed', 0) or 0)
        if accepted or dismissed:
            # Everything of this episode is handled: say so instead of explaining from the start.
            text = tr('这一片的新词都处理好了：收下 {a} 个，略过 {d} 个。再把认错的名字改对，它们会出现在左边。',
                      a=accepted, d=dismissed)
        else:
            text = tr('把认错的名字改对试试：同一个词改过两次，或者画面里也写着它，我就把它放到左边，等你收进「{target}」。',
                      target=target)
        self.bubble.setText(escape(str(text)))
        self.bubble.setToolTip(str(getattr(self.result, 'summary', '') or '') if accepted or dismissed else '')
        try:
            from ..design.bunny_mascot import bunny_head_pixmap
            ratio = self.devicePixelRatioF()
            self.bunny.setPixmap(bunny_head_pixmap(118, ratio))
        except Exception:  # noqa: BLE001 - no picture: the bubble alone
            self.bunny.clear()

    def refresh_theme(self) -> None:
        t = _theme()
        self.shell.refresh_theme()
        self.body.setStyleSheet(_qss(t))
        self.ai_privacy.setText('🔒 ' + str(tr('只发词对和次数')))
        if self.pages.currentIndex() == 1:
            self._paint_empty()
        elif getattr(self, 'result', None) is not None:
            self.render(self.result, self.catalog)  # the dots and the marked word are painted inline

    # The theme manager calls this on every widget when the theme changes.
    refresh_theme_palette = refresh_theme


def _clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


def install(page):
    """The Studio page's 「本片术语」 service, opening this window."""
    from ..glossary.glossary_harvest_ui import install as install_service
    return install_service(page, TermHarvestWindow)


__all__ = ['HarvestRow', 'TermHarvestWindow', 'category_color', 'install']
