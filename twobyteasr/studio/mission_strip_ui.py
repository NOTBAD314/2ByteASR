"""Left-tab Studio ``专名与方案`` panel + Action-First ``MicroUpgradePill``.

One scrolling page, top to bottom (2026-12-10, series folder draft 2):
  - Title 「专名与方案」 and one status line saying what the last click did.
  - A bound scheme: its folder card (``series_folder_card.SchemeFolderCard``: 「系列方案 · 第 N 集」,
    「换」 and ⚙, the pages 本片新词 / 术语 / 人名 / 样式, 「新片自动套用」 and 「现在套用到本片」), then
    what 「现在套用到本片」 just did. No bound scheme: 「本片词库」 (the glossaries this episode checks).
  - 「本片要处理」: repeated wrong words as cards (「改 N 处」 / 「跳过」), the 「本片术语」 link when no
    scheme is bound, 「N 句待确认」 (to the subtitle list) and the new changes to keep in the scheme.
  - No bound scheme: 「给这个系列建一份方案」 (``series_folder_card.NewSchemeCard``) at the bottom.
"""
from __future__ import annotations

from html import escape
from typing import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..app.micro_upgrade import MicroUpgradeOffer
from ..design.soft_qss import control_icons, soft_tokens
from ..design.theme_manager import theme_key
from ..design.typography import PLAYFUL_FONT_STACK, TITLE_FONT_STACK, UI_FONT_STACK
from ..design.ui_theme import blend_hex, theme_definition
from ..i18n import tr
from ..projects.auto_pipeline import AutoPipelineConfig
from ..projects.mission_plan import MissionItem, MissionPlan
from .series_folder_card import NewSchemeCard, SchemeFolderCard, folder_qss


def _theme():
    return theme_definition(theme_key())


def _divider() -> QFrame:
    line = QFrame()
    line.setObjectName("finishDivider")
    line.setFixedHeight(1)
    return line


def _panel_qss(t) -> str:
    k = soft_tokens(t)
    icon = control_icons(t)
    card_bg = blend_hex(t.surface, t.text, 0.045 if t.is_light else 0.065)
    scheme_bg = blend_hex(t.surface, t.accent, 0.13 if t.is_light else 0.22)
    scheme_edge = blend_hex(t.border, t.accent, 0.40)
    warn_bg = blend_hex(t.surface, t.warning, 0.14 if t.is_light else 0.22)
    ok_bg = blend_hex(t.surface, t.success, 0.14 if t.is_light else 0.22)
    pill_bg = blend_hex(t.surface, t.danger, 0.14 if t.is_light else 0.24)
    return f"""
    QFrame#finishChecklistPanel {{ background: {t.surface}; border: 0; }}
    QFrame#finishChecklistPanel QLabel {{ background: transparent; color: {t.text}; font-family: {UI_FONT_STACK}; }}
    QFrame#finishChecklistPanel QCheckBox {{ background: transparent; color: {t.text}; font-family: {UI_FONT_STACK};
        font-size: 13px; spacing: 7px; }}
    QFrame#finishChecklistPanel QCheckBox::indicator {{ width: 17px; height: 17px; border: 0; border-radius: 5px;
        background: {k.fill_strong}; image: none; }}
    QFrame#finishChecklistPanel QCheckBox::indicator:hover {{ background: {blend_hex(k.fill_strong, t.text, 0.08)}; }}
    QFrame#finishChecklistPanel QCheckBox::indicator:checked {{ background: {t.accent}; image: url({icon['check']}); }}
    QFrame#finishChecklistPanel QScrollArea, QWidget#finishCardsViewport, QWidget#finishCardsHost {{
        background: transparent; border: 0; }}
    QFrame#finishChecklistPanel QFrame#finishDivider {{ background: {t.border}; border: 0; }}
    QFrame#finishChecklistPanel QLabel#finishPanelTitle {{ font-family: {PLAYFUL_FONT_STACK}; font-size: 18px; }}
    QFrame#finishChecklistPanel QLabel#finishSectionHead {{ font-family: {TITLE_FONT_STACK}; font-size: 15px;
        font-weight: 800; }}
    QFrame#finishChecklistPanel QLabel#finishCountPill {{ background: {pill_bg}; color: {t.danger}; border-radius: 10px;
        padding: 1px 8px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 700; }}
    QFrame#finishChecklistPanel QLabel#finishSub {{ color: {t.text_secondary}; font-size: 13px; }}
    QFrame#finishChecklistPanel QFrame#finishFeedCard {{ background: {card_bg}; border: 0; border-radius: 14px; }}
    QFrame#finishChecklistPanel QFrame#finishFeedCard[done="true"] QLabel {{ color: {t.text_muted}; }}
    QFrame#finishChecklistPanel QLabel#finishKicker {{ color: {t.text_muted}; font-family: {TITLE_FONT_STACK};
        font-size: 11px; font-weight: 700; letter-spacing: 0.5px; }}
    QFrame#finishChecklistPanel QLabel#finishWord {{ font-family: {TITLE_FONT_STACK}; font-size: 15px; font-weight: 800; }}
    QFrame#finishChecklistPanel QLabel#finishDonePill {{ background: {ok_bg}; color: {t.success}; border-radius: 10px;
        padding: 2px 9px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 700; }}
    QFrame#finishChecklistPanel QLabel#finishEmptyTick {{ background: {ok_bg}; border-radius: 13px; }}
    QFrame#finishChecklistPanel QFrame#finishEmpty {{ background: {card_bg}; border: 0; border-radius: 14px; }}
    QFrame#finishChecklistPanel QPushButton#finishCardPrimary, QFrame#finishChecklistPanel QPushButton#finishCardSecondary,
    QFrame#finishChecklistPanel QPushButton#finishCardTint {{ border: 0; border-radius: 9px; min-height: 30px;
        padding: 0 12px; font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 700; }}
    QFrame#finishChecklistPanel QPushButton#finishCardPrimary {{ background: {t.accent}; color: {t.text_on_accent}; }}
    QFrame#finishChecklistPanel QPushButton#finishCardPrimary:hover {{ background: {t.accent_hover}; }}
    QFrame#finishChecklistPanel QPushButton#finishCardSecondary {{ background: transparent; color: {t.text_secondary}; }}
    QFrame#finishChecklistPanel QPushButton#finishCardSecondary:hover {{ background: {k.fill}; color: {t.text}; }}
    QFrame#finishChecklistPanel QPushButton#finishCardTint {{ background: {k.chip}; color: {t.accent_text}; }}
    QFrame#finishChecklistPanel QPushButton#finishCardTint:hover {{ background: {k.chip_hover}; }}
    QFrame#finishChecklistPanel QPushButton#finishLinkBtn {{ background: {warn_bg}; color: {t.warning}; border: 0;
        border-radius: 12px; padding: 9px 12px; text-align: left; font-family: {TITLE_FONT_STACK}; font-size: 13px;
        font-weight: 700; }}
    QFrame#finishChecklistPanel QPushButton#finishLinkBtn:hover {{ background: {blend_hex(warn_bg, t.warning, 0.10)}; }}
    QFrame#finishChecklistPanel QLabel#finishTag {{ background: {k.fill}; color: {t.text_muted}; border-radius: 6px;
        padding: 1px 6px; font-family: {TITLE_FONT_STACK}; font-size: 11px; font-weight: 700; }}
    QFrame#finishChecklistPanel QFrame#finishSchemeCard {{ background: {scheme_bg}; border: 1px solid {scheme_edge};
        border-radius: 18px; }}
    QFrame#finishChecklistPanel QLabel#finishSchemeKicker {{ color: {t.accent_text}; font-family: {TITLE_FONT_STACK};
        font-size: 11px; font-weight: 800; letter-spacing: 1px; }}
    QFrame#finishChecklistPanel QLabel#finishSchemeName {{ font-family: {PLAYFUL_FONT_STACK}; font-size: 19px; }}
    QFrame#finishChecklistPanel QCheckBox#finishAutoSwitch::indicator {{ width: 36px; height: 20px; border: 0;
        border-radius: 0; background: transparent; image: url({icon['switch_off']}); }}
    QFrame#finishChecklistPanel QCheckBox#finishAutoSwitch::indicator:checked {{ image: url({icon['switch_on']}); }}
    QFrame#finishChecklistPanel QCheckBox#finishAutoSwitch {{ font-family: {TITLE_FONT_STACK}; font-size: 13px;
        font-weight: 700; spacing: 8px; }}
    QFrame#finishChecklistPanel QPushButton#finishGear {{ background: transparent; border: 0; border-radius: 13px;
        min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; }}
    QFrame#finishChecklistPanel QPushButton#finishGear:hover {{ background: {blend_hex(scheme_bg, t.text, 0.08)}; }}
    QFrame#finishChecklistPanel QLabel#finishGlossaryChip {{ background: {k.chip}; color: {t.accent_text};
        border-radius: 8px; padding: 2px 8px; font-family: {TITLE_FONT_STACK}; font-size: 12px; font-weight: 700; }}
    QFrame#finishChecklistPanel QPushButton#finishCheckWithGlossary, QFrame#finishChecklistPanel QPushButton#finishSwitchGlossary,
    QFrame#finishChecklistPanel QPushButton#finishManageGlossary, QFrame#finishChecklistPanel QPushButton#finishSaveAsScheme,
    QFrame#finishChecklistPanel QPushButton#finishHitApply {{
        border: 0; border-radius: 9px; min-height: 28px; padding: 0 10px; font-family: {TITLE_FONT_STACK};
        font-size: 12px; font-weight: 700; background: {k.chip}; color: {t.accent_text}; }}
    QFrame#finishChecklistPanel QPushButton#finishCheckWithGlossary:hover, QFrame#finishChecklistPanel QPushButton#finishSwitchGlossary:hover,
    QFrame#finishChecklistPanel QPushButton#finishManageGlossary:hover, QFrame#finishChecklistPanel QPushButton#finishSaveAsScheme:hover,
    QFrame#finishChecklistPanel QPushButton#finishHitApply:hover {{
        background: {k.chip_hover}; }}
    QFrame#finishChecklistPanel QPushButton#finishCheckWithGlossary:disabled {{ background: {k.fill}; color: {t.text_muted}; }}
    QFrame#finishChecklistPanel QPushButton#finishSaveAsScheme {{ background: {t.accent}; color: {t.text_on_accent}; }}
    QFrame#finishChecklistPanel QPushButton#finishSaveAsScheme:hover {{ background: {t.accent_hover}; }}
    QFrame#finishChecklistPanel QPushButton#finishHarvestLink {{ background: {ok_bg}; color: {t.success}; border: 0;
        border-radius: 12px; padding: 9px 12px; text-align: left; font-family: {TITLE_FONT_STACK}; font-size: 13px;
        font-weight: 700; }}
    QFrame#finishChecklistPanel QPushButton#finishHarvestLink:hover {{ background: {blend_hex(ok_bg, t.success, 0.10)}; }}
    QFrame#finishChecklistPanel QLabel#finishStatus {{ background: {ok_bg}; color: {t.text}; border-radius: 10px;
        padding: 6px 10px; font-size: 12px; }}
    """


SAVE_TAGS = {
    "term_entry": "新词", "glossary_link": "词库", "cast_add": "人名", "cast_update": "人名",
    "visual": "样式", "break_rule": "断句", "export": "导出", "trust_graduate": "自动改",
}


class FinishChecklistPanel(QFrame):
    """The left 「专名与方案」 tab (layout in the module docstring).

    ``set_plan`` hands it everything to show; ``_render`` rebuilds the cards. The folder card and the
    「建一份方案」 card are built by ``series_folder_card`` and emit this panel's signals, which
    ``studio_finish_flow`` / ``series_folder_flow`` connect.
    """

    item_action_requested = Signal(str, object)   # ("apply" | "skip", MissionItem)
    save_to_plan_requested = Signal(list)         # checked items to add to saved scheme
    open_review_requested = Signal()              # switch to 字幕列表 + start review
    open_proofread_requested = Signal()           # jump to AI 词库校对
    open_pipeline_config_requested = Signal()     # open 自动开关 dialog
    pipeline_config_changed = Signal(object)      # AutoPipelineConfig from the card's switches
    apply_now_requested = Signal()                # 「现在套用到本片」
    # 2026-12-09: enabled glossaries, choosing a scheme, and the apply receipt
    check_with_glossary_requested = Signal()      # 「用这些词库检查本片」
    glossary_toggle_requested = Signal(str, bool)  # (glossary id, use it in this episode)
    manage_glossaries_requested = Signal()        # open the term library
    open_harvest_requested = Signal()             # open 「本片术语」
    bind_scheme_requested = Signal(str)           # series id
    apply_hit_requested = Signal(str, str)        # (wrong, right) from the receipt
    # 2026-12-10 (series folder): the folder card's pages and the 「建一份方案」 card
    harvest_accept_requested = Signal(object)     # harvest cards to accept into their default library
    harvest_dismiss_requested = Signal(object)    # one harvest card this episode stops offering
    harvest_open_requested = Signal(object)       # open the harvest window (a card to select, or None)
    term_add_requested = Signal(str, str)         # 「加一个词」 (wrong, right)
    term_remove_requested = Signal(object)        # a row of the scheme's library
    term_undo_requested = Signal()                # put the last removed row back
    library_create_requested = Signal()           # give the scheme its own (empty) library
    scheme_create_requested = Signal(object)      # the 「建一份方案」 form
    scheme_use_requested = Signal(str)            # an existing scheme's chip
    episode_prompt_toggled = Signal(bool)         # 「打开同系列的新工程时提醒我套用」

    def __init__(self, parent: QWidget | None = None, *, deferred=False):
        super().__init__(parent)
        self.setObjectName("finishChecklistPanel")
        self._plan: MissionPlan | None = None
        self._save_items: list[dict] = []
        self._save_checks: list[tuple[QCheckBox, dict]] = []
        self._pipeline_config: AutoPipelineConfig = AutoPipelineConfig()
        self._scheme_borrowed = False
        self._glossaries: list[tuple[str, str]] = []
        self._glossary_source = "none"
        self._term_target = ""
        self._harvest_count = 0
        self._schemes: list[tuple[str, str]] = []
        self._receipt: dict | None = None
        self._receipt_card: QFrame | None = None
        self._reveal_pending = False
        self._status_text = ""
        # Set by the flow: () -> [(glossary id, name)] for 「换词库」 (read when the menu opens).
        self.glossary_catalog_provider = None
        # 2026-12-10 series folder: the bound scheme's view, the 「建一份方案」 prefill, this episode's
        # harvest cards, the open page, and (set by the flow) glossary id -> the library's rows.
        self._folder_view: dict | None = None
        self._create_view: dict | None = None
        self._harvest_cards: list = []
        self._folder_new_terms: set[str] = set()
        self._folder_tab = "new"
        self._term_query = ""
        self._term_undo_text = ""
        self.folder_rows_provider = None
        self._auto_switch: QCheckBox | None = None

        self._controls_ready = False
        if not deferred:
            self._build_controls()

    def _build_controls(self):
        self._controls_ready = True
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        self.head_label = QLabel(tr("专名与方案"))
        self.head_label.setObjectName("finishPanelTitle")
        head_row.addWidget(self.head_label, 1)
        root.addLayout(head_row)
        self.status_label = QLabel(self._status_text)
        self.status_label.setObjectName("finishStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(bool(self._status_text))
        root.addWidget(self.status_label)
        # The full 自动开关 dialog: the ⚙ on the scheme card (kept as an attribute for callers).
        self.pipeline_btn = QPushButton()
        self.pipeline_btn.setObjectName("finishGear")
        self.pipeline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pipeline_btn.setToolTip(tr("自动开关：设置套常用词库、人名、样式，或立即试跑"))
        self.pipeline_btn.clicked.connect(self.open_pipeline_config_requested.emit)
        self.pipeline_btn.hide()

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setObjectName("finishCardsViewport")
        self.cards_host = QWidget()
        self.cards_host.setObjectName("finishCardsHost")
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(0, 2, 2, 4)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch(1)
        self.scroll.setWidget(self.cards_host)
        root.addWidget(self.scroll, 1)

        self.refresh_theme()

    # ------------------------------------------------------------ building
    def _clear_cards(self) -> None:
        self._receipt_card = None
        self._save_checks.clear()
        self._auto_switch = None
        if self.pipeline_btn.parent() is not self:
            self.pipeline_btn.setParent(self)
            self.pipeline_btn.hide()
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _insert(self, widget: QWidget) -> None:
        self.cards_layout.insertWidget(self.cards_layout.count() - 1, widget)

    def set_plan(
        self,
        plan: MissionPlan | None,
        *,
        save_items: Sequence[dict] = (),
        pipeline_config: AutoPipelineConfig | None = None,
        scheme_borrowed: bool = False,
        glossaries: Sequence[tuple[str, str]] = (),
        glossary_source: str = "none",
        term_target: str = "",
        harvest_count: int = 0,
        schemes: Sequence[tuple[str, str]] = (),
        receipt: dict | None = None,
        scheme_view: dict | None = None,
        create_view: dict | None = None,
        harvest_cards: Sequence | None = None,
        new_terms: Sequence[str] = (),
    ) -> None:
        self._plan = plan
        self._scheme_borrowed = bool(scheme_borrowed)
        self._glossaries = [(str(gid), str(name)) for gid, name in glossaries]
        self._glossary_source = str(glossary_source or "none")
        self._term_target = str(term_target or "")
        self._harvest_count = max(0, int(harvest_count or 0))
        if harvest_cards is not None:
            self._harvest_cards = list(harvest_cards)
            self._harvest_count = len(self._harvest_cards)
        self._schemes = [(str(sid), str(name)) for sid, name in schemes]
        self._folder_view = dict(scheme_view) if isinstance(scheme_view, dict) else None
        self._create_view = dict(create_view) if isinstance(create_view, dict) else None
        self._folder_new_terms = {str(term) for term in new_terms}
        self._receipt = dict(receipt) if isinstance(receipt, dict) else None
        self._save_items = [dict(x) for x in save_items]
        if pipeline_config is not None:
            self._pipeline_config = pipeline_config
        self._render()

    def update_harvest(self, result) -> None:
        """Follow the harvest's latest reading: the count, the 本片新词 page and 「本片新收」 tags."""
        cards = list(getattr(result, "cards", ()) or ())
        def key(items):
            return [(tuple(getattr(card, "ids", ()) or ()), getattr(card, "term", card)) for card in items]
        terms = {str(term) for term in (getattr(result, "accepted_terms", ()) or ())}
        if key(cards) == key(self._harvest_cards) and terms <= self._folder_new_terms:
            self._harvest_cards = cards
            return
        self._harvest_cards = cards
        self._harvest_count = len(cards)
        self._folder_new_terms |= terms
        self._render()

    # ------------------------------------------------------------ the series folder's helpers
    def _rows_of(self, glossary_id: str) -> list:
        provider = self.folder_rows_provider
        if not glossary_id or not callable(provider):
            return []
        return list(provider(glossary_id))

    def _folder_rows(self) -> list:
        own = (self._folder_view or {}).get("own")
        return self._rows_of(own[0]) if own and not (self._folder_view or {}).get("own_missing") else []

    def _harvest_target_text(self) -> str:
        view = self._folder_view or {}
        own = view.get("own")
        if own and not view.get("own_missing"):
            return str(tr("收进本方案的术语库「{name}」", name=own[1]))
        return str(tr("收下时新建本方案的术语库「{name}」", name=view.get("new_library") or ""))

    def show_status(self, text: str) -> None:
        """One line saying what the last click did (stays until the next one)."""
        self._status_text = str(text or "")
        if self._controls_ready:
            self.status_label.setText(self._status_text)
            self.status_label.setVisible(bool(self._status_text))

    def showEvent(self, event):
        if not self._controls_ready:
            self._build_controls()
            self._render()
        super().showEvent(event)

    def _render(self) -> None:
        if not self._controls_ready:
            return
        self._clear_cards()
        plan = self._plan
        if plan is None:
            empty = QLabel(tr("打开工程后将自动列出重复错词与系列方案设置。"))
            empty.setObjectName("finishSub")
            empty.setWordWrap(True)
            self._insert(empty)
            return

        terms_st = plan.station("terms")
        term_items = list(terms_st.items) if terms_st is not None else []
        pending = terms_st.remaining if terms_st is not None else 0
        # 2026-12-10: a bound scheme is the folder on top (draft 2); the borrowed last-used one is
        # offered as a chip on 「建一份方案」 instead of being shown as if it were this project's.
        bound = bool(plan.series_name) and not self._scheme_borrowed

        if bound:
            view = self._folder_view or {"id": plan.series_id, "name": plan.series_name, "episode": 1,
                                         "auto": self._pipeline_config.enabled}
            self.pipeline_btn.setIcon(_icon_qicon("fa5s.cog", _theme().text_secondary))
            self._insert(SchemeFolderCard(self, view, harvest_cards=self._harvest_cards, theme=_theme()))
            if self._receipt:
                self._receipt_card = self._build_receipt_card(self._receipt)
                self._insert(self._receipt_card)
                if self._reveal_pending:
                    self._schedule_reveal()
        else:
            self._insert(self._build_glossary_card())

        # 本片要处理
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        title = QLabel(tr("本片要处理"))
        title.setObjectName("finishSectionHead")
        head.addWidget(title)
        if pending > 0:
            cnt = QLabel(str(pending))
            cnt.setObjectName("finishCountPill")
            head.addWidget(cnt)
        head.addStretch(1)
        head_host = QWidget()
        head_host.setLayout(head)
        self._insert(head_host)

        if not term_items and not self._save_items:
            self._insert(self._empty_row())
        for item in term_items:
            self._insert(self._build_term_card(item))
        if self._harvest_count > 0 and not bound:
            link = QPushButton(tr("✨ 本片新学到 {n} 个专名　去「本片术语」收下 ›", n=self._harvest_count))
            link.setObjectName("finishHarvestLink")
            link.setCursor(Qt.CursorShape.PointingHandCursor)
            link.setToolTip(tr("和右上角「本片术语」是同一份：在那里改对、勾选后收进词库"))
            link.clicked.connect(self.open_harvest_requested.emit)
            self._insert(link)
        if plan.review_issue_count > 0:
            jump = QPushButton(tr("{n} 句待确认　去字幕列表 ›", n=plan.review_issue_count))
            jump.setObjectName("finishLinkBtn")
            jump.setCursor(Qt.CursorShape.PointingHandCursor)
            jump.setToolTip(tr("切回字幕列表并进入待确认视图逐句确认"))
            jump.clicked.connect(self.open_review_requested.emit)
            self._insert(jump)
        if self._save_items:
            self._insert(self._build_save_card())

        if not bound:
            # No scheme yet: 「给这个系列建一份方案」, below what this episode needs.
            self._insert(_divider())
            view = self._create_view or {"name": "", "schemes": self._schemes,
                                         "borrowed": plan.series_id if self._scheme_borrowed else ""}
            self._insert(NewSchemeCard(self, view))

    def reveal_receipt(self) -> None:
        """Scroll the apply receipt into view (it sits under the scheme card), after layout."""
        self._reveal_pending = True
        if self._receipt_card is not None and self._controls_ready:
            self._schedule_reveal()

    def _schedule_reveal(self, attempt: int = 0) -> None:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(60, self, lambda: self._do_reveal(attempt))

    def _do_reveal(self, attempt: int = 0) -> None:
        from shiboken6 import isValid
        card = self._receipt_card
        if (card is None or not self._reveal_pending or not isValid(card)
                or not isValid(self.scroll) or not isValid(self.cards_host)):
            return
        # The new card is laid out (and the scroll range grown) over the next few event-loop passes.
        bar = self.scroll.verticalScrollBar()
        wanted = max(0, card.mapTo(self.cards_host, card.rect().topLeft()).y() - 12)
        bar.setValue(min(wanted, bar.maximum()))
        if bar.value() >= wanted or attempt >= 8:
            self._reveal_pending = False
        else:
            self._schedule_reveal(attempt + 1)

    def _build_glossary_card(self) -> QFrame:
        """本片词库: which glossaries this episode checks against, and where they come from."""
        card = QFrame()
        card.setObjectName("finishFeedCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 10, 10)
        lay.setSpacing(6)
        source = {"project": tr("本片设置"), "global": tr("全局启用")}.get(self._glossary_source, tr("未启用"))
        kicker = QLabel(tr("本片词库 · {origin}", origin=source))
        kicker.setObjectName("finishKicker")
        kicker.setToolTip(tr("本片设置：这个工程自己选的词库；全局启用：首页术语库里启用的词库"))
        lay.addWidget(kicker)
        if self._glossaries:
            chips = QHBoxLayout()
            chips.setContentsMargins(0, 0, 0, 0)
            chips.setSpacing(5)
            for gid, name in self._glossaries[:4]:
                chip = QLabel(name)
                chip.setObjectName("finishGlossaryChip")
                chip.setToolTip(gid)
                chips.addWidget(chip)
            if len(self._glossaries) > 4:
                more = QLabel(tr("等 {n} 本", n=len(self._glossaries)))
                more.setObjectName("finishSub")
                chips.addWidget(more)
            chips.addStretch(1)
            lay.addLayout(chips)
        else:
            none = QLabel(tr("还没有启用词库：改错词只改本片，不会记进词库。"))
            none.setObjectName("finishSub")
            none.setWordWrap(True)
            lay.addWidget(none)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(5)
        for name, text, tip, slot in (
            ("finishCheckWithGlossary", tr("用这些词库检查本片"), tr("打开 AI 词库校对，按上面的词库逐句找错词"),
             self.check_with_glossary_requested.emit),
            ("finishSwitchGlossary", tr("换词库"), tr("勾选本片要用的词库（只改这个工程）"), self._open_switch_menu),
            ("finishManageGlossary", tr("管理词条"), tr("打开术语库，增删改词条"), self.manage_glossaries_requested.emit),
        ):
            btn = QPushButton(text)
            btn.setObjectName(name)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _c=False, fn=slot: fn())
            if name == "finishCheckWithGlossary":
                btn.setEnabled(bool(self._glossaries))
            actions.addWidget(btn)
        actions.addStretch(1)
        lay.addLayout(actions)
        return card

    def _open_switch_menu(self) -> None:
        provider = self.glossary_catalog_provider
        catalog = list(provider()) if callable(provider) else list(self._glossaries)
        menu = QMenu(self)
        used = {gid for gid, _name in self._glossaries}
        if not catalog:
            empty = menu.addAction(tr("还没有词库，先在术语库里建一个"))
            empty.setEnabled(False)
        for gid, name in catalog:
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(gid in used)
            action.toggled.connect(lambda on, g=gid: self.glossary_toggle_requested.emit(g, bool(on)))
        button = self.findChild(QPushButton, "finishSwitchGlossary")
        anchor = button.mapToGlobal(button.rect().bottomLeft()) if button is not None else self.mapToGlobal(self.rect().center())
        menu.exec(anchor)

    def _build_receipt_card(self, receipt: dict) -> QFrame:
        """What 「现在套用到本片」 just did, with the glossary's replaceable words."""
        t = _theme()
        card = QFrame()
        card.setObjectName("finishFeedCard")
        card.setProperty("receipt", "true")
        card.setAccessibleName("finishReceiptCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 10, 10)
        lay.setSpacing(5)
        kicker = QLabel(tr("刚才套用了"))
        kicker.setObjectName("finishKicker")
        lay.addWidget(kicker)
        for line in receipt.get("lines", ()):
            lbl = QLabel(str(line))
            lbl.setObjectName("finishSub")
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
        hits = list(receipt.get("hits", ()))
        if hits:
            head = QLabel(tr("词库建议改（点了才改，可撤回）"))
            head.setObjectName("finishKicker")
            lay.addWidget(head)
        for row in hits:
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(6)
            word = QLabel()
            word.setObjectName("finishWord")
            word.setTextFormat(Qt.TextFormat.RichText)
            source, target = str(row.get("from") or ""), str(row.get("to") or "")
            word.setText(f'<span style="color:{t.danger}; font-weight:500; text-decoration:line-through;">'
                         f'{escape(source)}</span>&nbsp;→&nbsp;<span style="color:{t.success};">{escape(target)}</span>'
                         f'<span style="color:{t.text_muted}; font-size:12px; font-weight:500;">'
                         f'&nbsp;&nbsp;{int(row.get("count", 0) or 0)} 处</span>')
            word.setAccessibleName(f"{source} → {target}")
            line.addWidget(word, 1)
            fix = QPushButton(tr("改"))
            fix.setObjectName("finishHitApply")
            fix.setCursor(Qt.CursorShape.PointingHandCursor)
            fix.setToolTip(tr("把本片所有「{a}」改成「{b}」，可 Ctrl+Z 撤回", a=source, b=target))
            fix.clicked.connect(lambda _c=False, a=source, b=target: self.apply_hit_requested.emit(a, b))
            line.addWidget(fix)
            lay.addLayout(line)
        if not hits and receipt.get("lines"):
            ok = QLabel(tr("词库里的词本片都没有写错。"))
            ok.setObjectName("finishSub")
            lay.addWidget(ok)
        return card

    def _empty_row(self) -> QFrame:
        row = QFrame()
        row.setObjectName("finishEmpty")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(12, 10, 10, 10)
        lay.setSpacing(10)
        tick = QLabel()
        tick.setObjectName("finishEmptyTick")
        tick.setFixedSize(26, 26)
        tick.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tick.setPixmap(_icon("fa5s.check", _theme().success, 12))
        lay.addWidget(tick)
        text = QLabel(tr("没有重复错词，也没有新改动"))
        text.setObjectName("finishSub")
        text.setWordWrap(True)
        lay.addWidget(text, 1)
        pbtn = QPushButton(tr("词库校对"))
        pbtn.setObjectName("finishCardTint")
        pbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        pbtn.setToolTip(tr("打开 AI 词库校对，支持随手贴词条"))
        pbtn.clicked.connect(self.open_proofread_requested.emit)
        lay.addWidget(pbtn)
        return row

    def _build_term_card(self, item: MissionItem) -> QFrame:
        t = _theme()
        card = QFrame()
        card.setObjectName("finishFeedCard")
        card.setProperty("done", "true" if item.done else "false")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(12, 9, 10, 9)
        lay.setSpacing(8)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        kicker = QLabel(tr("重复错词 · {n} 处", n=item.count))
        kicker.setObjectName("finishKicker")
        text.addWidget(kicker)
        src = str(item.payload.get("from") or "")
        dst = str(item.payload.get("to") or "") or item.title
        word = QLabel()
        word.setObjectName("finishWord")
        word.setTextFormat(Qt.TextFormat.RichText)
        word.setWordWrap(True)
        if src and src != dst and not item.done:
            word.setText(f'<span style="color:{t.danger}; font-weight:500; text-decoration:line-through;">'
                         f'{escape(src)}</span>&nbsp;→&nbsp;<span style="color:{t.success};">{escape(dst)}</span>')
        else:
            word.setText(escape(dst))
        text.addWidget(word)
        lay.addLayout(text, 1)
        if item.done:
            done = QLabel(tr("已改"))
            done.setObjectName("finishDonePill")
            done.setToolTip(tr("已全片替换，可 Ctrl+Z 撤回"))
            lay.addWidget(done, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            act = QPushButton(tr("改 {n} 处", n=item.count))
            act.setObjectName("finishCardPrimary")
            act.setCursor(Qt.CursorShape.PointingHandCursor)
            act.setToolTip(tr("一键全片替换 {n} 处并加入「{name}」，可 Ctrl+Z 撤回", n=item.count, name=self._term_target)
                           if self._term_target else
                           tr("一键全片替换 {n} 处（本片没有启用词库，只改本片），可 Ctrl+Z 撤回", n=item.count))
            act.clicked.connect(lambda _c=False, it=item: self.item_action_requested.emit("apply", it))
            lay.addWidget(act, 0, Qt.AlignmentFlag.AlignVCenter)
            skip = QPushButton(tr("跳过"))
            skip.setObjectName("finishCardSecondary")
            skip.setCursor(Qt.CursorShape.PointingHandCursor)
            skip.setToolTip(tr("本片暂不替换此词"))
            skip.clicked.connect(lambda _c=False, it=item: self.item_action_requested.emit("skip", it))
            lay.addWidget(skip, 0, Qt.AlignmentFlag.AlignVCenter)
        return card

    def _build_save_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("finishFeedCard")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 10, 10)
        lay.setSpacing(5)
        kicker = QLabel(tr("新改动 · 收进方案卡"))
        kicker.setObjectName("finishKicker")
        lay.addWidget(kicker)
        for row in self._save_items:
            line = QHBoxLayout()
            line.setContentsMargins(0, 1, 0, 1)
            line.setSpacing(7)
            cb = QCheckBox("")
            cb.setChecked(bool(row.get("checked", True)))
            cb.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            line.addWidget(cb, 0, Qt.AlignmentFlag.AlignTop)
            tag_text = SAVE_TAGS.get(str(row.get("kind") or ""), "")
            if tag_text:
                tag = QLabel(tr(tag_text))
                tag.setObjectName("finishTag")
                line.addWidget(tag, 0, Qt.AlignmentFlag.AlignTop)
            lbl = QLabel(str(row.get("label") or ""))
            lbl.setObjectName("finishSub")
            lbl.setWordWrap(True)
            lbl.setCursor(Qt.CursorShape.PointingHandCursor)
            lbl.mousePressEvent = lambda _e, box=cb: box.toggle()
            line.addWidget(lbl, 1)
            lay.addLayout(line)
            self._save_checks.append((cb, row))
        commit = QPushButton(tr("收进方案卡"))
        commit.setObjectName("finishCardTint")
        commit.setCursor(Qt.CursorShape.PointingHandCursor)
        commit.setToolTip(tr("将勾选的新词、说话人或样式保存到系列方案，下次同系列直接套用"))
        commit.clicked.connect(self._emit_save)
        lay.addWidget(commit)
        return card

    # ------------------------------------------------------------ changes
    def _on_auto_toggled(self, checked: bool) -> None:
        """「新片自动套用」 on the folder card; which parts a run applies stays in the ⚙ dialog."""
        from dataclasses import replace
        updated = replace(self._pipeline_config, enabled=bool(checked))
        self._pipeline_config = updated
        self.pipeline_config_changed.emit(updated)

    def _emit_save(self) -> None:
        chosen = []
        for cb, row in self._save_checks:
            copy_row = dict(row)
            copy_row["checked"] = cb.isChecked()
            chosen.append(copy_row)
        self.save_to_plan_requested.emit(chosen)

    def refresh_theme(self) -> None:
        t = _theme()
        self.setStyleSheet(_panel_qss(t) + folder_qss(t))
        if self._controls_ready and self.cards_layout.count() > 1:
            self._render()  # the folder card paints a few colours inline (word pairs, cast dots)

    # The theme manager calls this on every widget when the theme changes (2026-12-10: before, the
    # panel kept the old theme's sheet until the program restarted).
    refresh_theme_palette = refresh_theme


def _icon(name: str, color: str, size: int = 14):
    from PySide6.QtCore import QSize
    return _icon_qicon(name, color).pixmap(QSize(size, size))


def _icon_qicon(name: str, color: str):
    import qtawesome as qta
    from ..design.themed_icons import _prime_platform_font_fallback
    _prime_platform_font_fallback()
    return qta.icon(name, color=color)


class MicroUpgradePill(QFrame):
    """Non-blocking inline Action-First micro-upgrade pill + post-click insight line."""

    action_clicked = Signal(object)     # MicroUpgradeOffer
    dismissed = Signal(str)             # offer.kind

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("microUpgradePill")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._offer: MicroUpgradeOffer | None = None

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(8)

        self.message_label = QLabel("")
        self.message_label.setWordWrap(True)
        row.addWidget(self.message_label, 1)

        self.action_button = QPushButton("")
        self.action_button.setObjectName("microUpgradeAction")
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_button.clicked.connect(self._on_action)
        row.addWidget(self.action_button)

        self.close_button = QPushButton("×")
        self.close_button.setObjectName("microUpgradeClose")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self._on_close)
        row.addWidget(self.close_button)

        self.refresh_theme()
        self.hide()

    def show_offer(self, offer: MicroUpgradeOffer) -> None:
        self._offer = offer
        self.setProperty("mode", "offer")
        self.message_label.setText(offer.message)
        self.action_button.setText(offer.action_label)
        self.action_button.show()
        self.refresh_theme()
        self.show()

    def show_insight(self, text: str) -> None:
        self._offer = None
        self.setProperty("mode", "insight")
        self.message_label.setText(f"💡 {text}")
        self.action_button.hide()
        self.refresh_theme()
        self.show()

    def _on_action(self) -> None:
        if self._offer is not None:
            offer = self._offer
            self.action_clicked.emit(offer)
            self.show_insight(offer.insight_after)

    def _on_close(self) -> None:
        kind = self._offer.kind if self._offer is not None else ""
        self._offer = None
        self.hide()
        if kind:
            self.dismissed.emit(kind)

    def refresh_theme(self) -> None:
        t = _theme()
        is_insight = self.property("mode") == "insight"
        bg = t.success_soft if is_insight else blend_hex(t.surface, t.accent, 0.14 if t.is_light else 0.22)
        self.setStyleSheet(f"""
            QFrame#microUpgradePill {{
                background: {bg};
                border: 0;
                border-radius: 12px;
                min-height: 36px;
            }}
            QFrame#microUpgradePill QLabel {{
                background: transparent;
                color: {t.text};
                font-family: {UI_FONT_STACK};
                font-size: 12px;
            }}
            QFrame#microUpgradePill QPushButton#microUpgradeAction {{
                background: {t.accent};
                color: {t.text_on_accent};
                border: 0;
                border-radius: 9px;
                padding: 4px 11px;
                font-family: {UI_FONT_STACK};
                font-size: 12px;
                font-weight: 600;
            }}
            QFrame#microUpgradePill QPushButton#microUpgradeAction:hover {{ background: {t.accent_hover}; }}
            QPushButton#microUpgradeClose {{
                background: transparent;
                color: {t.text_muted};
                border: 0;
                min-width: 22px; max-width: 22px;
                min-height: 22px; max-height: 22px;
                font-size: 14px;
            }}
        """)


MissionFocusPanel = FinishChecklistPanel

__all__ = ["FinishChecklistPanel", "MicroUpgradePill", "MissionFocusPanel"]
