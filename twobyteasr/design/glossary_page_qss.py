"""Stylesheet of the term library page (2026-10-17; 2026-12-21: draft 甲「一个框」).

The page's own frames, buttons, fields and rows are painted (``glossary_plates``); here are the text
fields inside them, the online libraries, the submission pages, the names drawer and the sheets. Every
color is a role of the active theme or of ``home_colours``.  Appended to the window sheet by
``theme_manager.apply_theme``, so its rules also override the older page rules in ``main_ui_theme.APP_QSS``.
"""
from __future__ import annotations

from .home_colours import home_colours, mix
from .ui_theme import ThemeDefinition, hex_luminance
from .typography import emphasized


def _mix(first: str, second: str, amount: float) -> str:
    a = [int(first.lstrip("#")[index:index + 2], 16) for index in (0, 2, 4)]
    b = [int(second.lstrip("#")[index:index + 2], 16) for index in (0, 2, 4)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


@emphasized
def build_glossary_page_qss(theme: ThemeDefinition) -> str:
    t, home = theme, home_colours(theme)
    # What is written into, as ``glossary_plates.field_colour`` paints it.
    quiet = mix(home.calm.ground, home.calm.cell, 0.5)     # ``glossary_plates.quiet_ground``
    field = mix(home.calm.ground, "#ffffff", 0.6) if home.light else mix(home.window, home.calm.ground, 0.5)
    hair = _mix(t.surface, t.border, 0.55)
    hover = _mix(t.surface, t.selected, 0.5)
    on_accent = "#ffffff" if hex_luminance(t.accent) < 0.45 else t.app_background
    accent_text = t.accent if t.is_light else _mix(t.accent, "#ffffff", 0.35)
    accent_edge = _mix(t.accent_soft, t.accent, 0.45)
    # A calm fill one step off the card: elevated on dark themes, the input tone on light ones.
    notice = t.input_surface if t.is_light else t.surface_elevated
    from .typography import TITLE_FONT_STACK
    title_stack = TITLE_FONT_STACK
    # Translation state blue (draft C): soft fill, ink and a faint row wash.
    info = "#2b5c9a" if t.is_light else "#7aa7e0"
    info_base = "#ffffff" if t.is_light else t.surface
    info_soft = _mix(info_base, info, 0.13 if t.is_light else 0.22)
    info_ink = _mix(info, t.text, 0.25)
    pending_ink = _mix(t.warning, t.text, 0.4)
    return f"""
QWidget#termLibraryInside, QScrollArea#termContentScroll, QScrollArea#termContentScroll > QWidget,
QStackedWidget#termPageStack, QWidget#termMappingEmpty, QScrollArea#wordBoxChips, QScrollArea#wordBoxChips > QWidget {{
    background: transparent; border: 0;
}}
QPlainTextEdit#wordBoxText {{
    background: transparent; border: 0; padding: 0; color: {home.ink}; font-size: 17px;
    selection-background-color: {home.chosen.face}; selection-color: {home.chosen.ink};
}}
QLineEdit#glossaryField {{
    background: transparent; border: 0; padding: 0; min-height: 0; max-height: 16777215px;
    color: {home.ink}; font-size: 15px;
    selection-background-color: {home.chosen.face}; selection-color: {home.chosen.ink};
}}
QLineEdit#glossaryField[big="true"] {{ font-size: 18px; font-weight: 800; }}
QLineEdit#glossaryField:disabled {{ color: {home.calm.soft}; }}
QComboBox#glossaryCombo, QComboBox#termAiNoteExamples {{
    background: {field}; color: {home.ink}; border: 1px solid {home.calm.line}; border-radius: 12px;
    padding: 0 12px; min-height: 36px; max-height: 36px; font-size: 14px;
}}
QComboBox#glossaryCombo:focus, QComboBox#glossaryCombo:hover {{ border-color: {home.calm.link}; }}
QComboBox#glossaryCombo QLineEdit {{ background: transparent; border: 0; color: {home.ink}; }}
QLabel#glossaryRichLine {{ background: transparent; border: 0; font-size: 22px; }}
QLabel#glossaryRichLine[big="true"] {{ font-size: 30px; font-weight: 800; }}
QLabel#glossarySheetTitle {{ background: transparent; border: 0; color: {home.ink}; font-size: 20px; font-weight: 800; }}
QPlainTextEdit#termAiNoteEditor {{
    background: {field}; border: 1px solid {home.calm.line}; border-radius: 14px; padding: 8px 10px; color: {home.ink}; font-size: 15px;
    selection-background-color: {home.chosen.face}; selection-color: {home.chosen.ink};
}}
QPlainTextEdit#termAiNoteEditor:focus {{ border-color: {home.calm.link}; }}
QLabel#glossaryNote {{ background: transparent; border: 0; color: {home.calm.soft}; font-size: 14px; }}
QListView#termCardView {{ background: transparent; border: 0; outline: 0; padding: 0; margin: 0; }}
QFrame#glossaryMenu {{ background: transparent; border: 0; }}
QWidget#termHubGrid, QScrollArea#termHubScroll {{ background: transparent; border: 0; }}
QFrame#termHubCard {{ background: {home.calm.cell}; border: 1px solid {home.calm.cell}; border-radius: 18px; }}
QFrame#termHubCard:hover {{ border-color: {home.calm.soft}; }}
QFrame#termHubAddCard {{ background: transparent; border: 1px dashed {home.calm.soft}; border-radius: 18px; }}
QListWidget#termGameList {{ background: transparent; border: 0; outline: 0; padding: 0; }}
QListWidget#termGameList::item, QListWidget#termGameList::item:hover, QListWidget#termGameList::item:selected {{
    background: transparent; border: 0; padding: 0; margin: 0;
}}
QFrame#termLibraryContent {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 18px; }}
QLabel#termLibraryName {{ color: {t.text}; font-size: 19px; font-weight: 800; background: transparent; }}
QLabel#termMeta {{ color: {t.text_muted}; font-size: 13px; font-weight: 400; background: transparent; }}
QLabel#termHint {{ color: {t.text_muted}; font-size: 12px; font-weight: 400; background: transparent; }}
QPushButton#termSegmentButton {{
    background: transparent; color: {t.text_muted}; border: 0; border-radius: 14px;
    padding: 0 12px; min-height: 28px; font-size: 13px; font-weight: 600;
}}
QPushButton#termSegmentButton:hover {{ color: {t.text}; }}
QPushButton#termSegmentButton::menu-indicator {{ image: none; width: 0; }}
QPushButton#termSegmentButton:checked {{ background: {t.accent}; color: {on_accent}; }}
QPushButton#termSegmentButton:disabled {{ color: {t.disabled}; }}
QListView#termCardView::item, QListView#termCardView::item:hover, QListView#termCardView::item:selected {{
    background: transparent; border: 0;
}}
QPushButton#termAccentButton {{
    background: {home.main.face}; color: {home.main.ink}; border: 0; border-radius: 12px;
    padding: 0 18px; min-height: 36px; font-size: 14px; font-weight: 700;
}}
QPushButton#termAccentButton:hover {{ background: {t.accent_hover}; }}
QPushButton#termAccentButton:pressed {{ background: {home.main.side}; }}
QPushButton#termAccentButton:disabled {{ background: {home.calm.cell}; color: {home.calm.soft}; }}
QPushButton#termToolButton {{
    background: {home.calm.cell}; color: {home.ink}; border: 1px solid {home.calm.cell}; border-radius: 12px;
    padding: 0 14px; min-height: 34px; font-size: 14px; font-weight: 600;
}}
QPushButton#termToolButton:hover {{ border-color: {home.calm.soft}; }}
QPushButton#termToolButton:disabled {{ color: {home.calm.soft}; }}
QPushButton#termGhostButton {{
    background: transparent; color: {t.text_secondary}; border: 0; border-radius: 8px;
    padding: 0 10px; min-height: 32px; font-size: 13px; font-weight: 500;
}}
QPushButton#termGhostButton:hover {{ background: {hover}; color: {t.text}; }}
QPushButton#termGhostButton:disabled {{ color: {t.disabled}; }}
QPushButton#termDangerButton {{
    background: transparent; color: {t.danger}; border: 1px solid {t.danger}; border-radius: 8px;
    padding: 0 12px; min-height: 32px; font-size: 13px; font-weight: 600;
}}
QPushButton#termDangerButton:hover {{ background: {t.danger_soft}; }}
QPushButton#termDangerButton:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
QDialog#multilingualNamesEditor {{ background: {t.panel}; }}
QDialog#multilingualNamesEditor[embedded="true"] {{ background: transparent; border: 0; border-radius: 0; }}
QWidget#termDrawerHead {{ background: transparent; border: 0; border-bottom: 1px solid {home.calm.line}; }}
QDialog#multilingualNamesEditor QWidget#termDrawerBody, QScrollArea#termDrawerScroll {{ background: transparent; border: 0; }}
QLabel#termDrawerCaption {{ color: {home.calm.soft}; font-size: 12px; background: transparent; }}
QPushButton#termDrawerNav {{
    background: {field}; color: {home.calm.soft}; border: 1px solid {home.calm.line}; border-radius: 8px;
    padding: 0; font-size: 15px;
}}
QPushButton#termDrawerNav:hover {{ border-color: {home.calm.soft}; color: {home.ink}; }}
QLabel#termDrawerTitle {{ color: {home.ink}; font-family: {title_stack}; font-size: 27px; font-weight: 800; background: transparent; }}
QPushButton#termDrawerCategory {{ background: {home.calm.cell}; color: {home.ink}; border: 0; border-radius: 9px; padding: 2px 10px; font-size: 12px; font-weight: 600; }}
QPushButton#termDrawerCategory::menu-indicator {{ width: 0; image: none; }}
QWidget#termDrawerBanner {{ background: {info_soft}; border: 0; border-radius: 10px; }}
QWidget#termDrawerBanner[state="confirmed"] {{ background: {notice}; }}
QLabel#termDrawerBannerText {{ color: {info_ink}; font-size: 13px; background: transparent; }}
QWidget#termDrawerBanner[state="confirmed"] QLabel#termDrawerBannerText {{ color: {home.calm.soft}; }}
QPushButton#termDrawerBannerButton {{
    background: {info_ink}; color: #ffffff; border: 0; border-radius: 8px; padding: 0 14px; min-height: 32px;
    font-size: 13px; font-weight: 600;
}}
QPushButton#termDrawerBannerButton:hover {{ background: {info}; }}
QLabel#termDrawerSection {{ color: {home.calm.soft}; font-size: 13px; font-weight: 700; background: transparent; }}
QLabel#termDrawerCount {{ color: {home.calm.soft}; font-size: 12px; background: transparent; }}
QLabel#termDrawerBadge {{
    background: {home.calm.link}; color: {on_accent}; border-radius: 8px; padding: 0 7px; font-size: 11px; font-weight: 700;
}}
QLabel#termDrawerChipLabel {{ color: {home.calm.soft}; font-size: 13px; background: transparent; padding: 0 4px 0 0; }}
QPushButton#termDrawerChip {{
    background: {field}; color: {home.ink}; border: 1px solid {home.calm.line}; border-radius: 7px;
    padding: 0 12px; font-size: 13px;
}}
QPushButton#termDrawerChip:hover {{ border-color: {t.danger}; color: {t.danger}; text-decoration: line-through; }}
QPushButton#termDrawerChipAdd {{
    background: transparent; color: {home.calm.soft}; border: 1px dashed {home.calm.soft}; border-radius: 7px;
    padding: 0; font-size: 14px;
}}
QPushButton#termDrawerChipAdd:hover {{ color: {home.calm.link}; border-color: {home.calm.link}; }}
QLineEdit#termDrawerInlineInput, QLineEdit#termDrawerField, QLineEdit#termStandardName, QLineEdit#termDrawerNote {{
    background: {field}; color: {home.ink}; border: 1px solid {home.calm.line}; border-radius: 8px;
    padding: 0 10px; min-height: 30px; font-size: 13px;
}}
QLineEdit#termDrawerInlineInput:focus, QLineEdit#termDrawerField:focus, QLineEdit#termStandardName:focus, QLineEdit#termDrawerNote:focus {{ border-color: {home.calm.link}; }}
QFrame#termDrawerList {{ background: {field}; border: 1px solid {home.calm.line}; border-radius: 12px; }}
QFrame#termDrawerRow {{ background: {field}; border: 0; border-top: 1px solid {home.calm.line}; }}
QFrame#termDrawerRow[first="true"] {{ border-top: 0; border-top-left-radius: 11px; border-top-right-radius: 11px; }}
QFrame#termDrawerRow[last="true"] {{ border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }}
QFrame#termDrawerRow[display="true"] {{ background: {field}; }}
QFrame#termDrawerRow[selected="true"] {{ background: {home.calm.cell}; }}
QFrame#termDrawerRow:hover {{ background: {quiet}; }}
QFrame#termDrawerRow QLabel {{ background: transparent; }}
QLabel#termDrawerTag {{ color: {home.calm.soft}; font-size: 11px; font-weight: 700; }}
QLabel#termDrawerTagSource {{ color: {home.calm.link}; font-size: 11px; font-weight: 700; }}
QLabel#termDrawerTagShown {{ color: {info_ink}; font-size: 11px; font-weight: 700; }}
QLabel#termDrawerRowSource {{ color: {home.ink}; font-size: 15px; font-weight: 700; }}
QLabel#termDrawerRowName {{ color: {home.ink}; font-size: 15px; }}
QLabel#termDrawerRowEmpty {{ color: {home.calm.soft}; font-size: 14px; }}
QLabel#termDrawerRowLang {{ color: {home.calm.soft}; font-size: 11px; }}
QLabel#termDrawerCheck {{ color: {t.success}; font-size: 15px; font-weight: 800; }}
QLabel#termDrawerPending {{ background: {t.warning_soft}; color: {pending_ink}; border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 600; }}
QLabel#termDrawerAI {{ background: {info_soft}; color: {info_ink}; border-radius: 8px; padding: 1px 7px; font-size: 11px; font-weight: 600; }}
QPushButton#termDrawerSmall {{
    background: {field}; color: {home.ink}; border: 1px solid {home.calm.line}; border-radius: 7px;
    padding: 0 10px; min-height: 26px; font-size: 12px;
}}
QPushButton#termDrawerSmall:hover {{ border-color: {home.calm.soft}; }}
QFrame#termDrawerEdit {{ background: {field}; border: 1px solid {home.calm.soft}; border-radius: 10px; }}
QFrame#termDrawerEdit QLabel {{ background: transparent; color: {home.calm.soft}; font-size: 12px; }}
QLabel#termDrawerEditTitle {{ color: {home.ink}; font-size: 13px; font-weight: 700; }}
QPushButton#termDrawerLink {{
    background: transparent; color: {home.calm.link}; border: 0; padding: 2px 0; font-size: 13px; font-weight: 600; text-align: left;
}}
QPushButton#termDrawerLink:hover {{ text-decoration: underline; }}
QFrame#termDrawerCandidate {{ background: {field}; border: 1px solid {home.calm.line}; border-radius: 10px; }}
QFrame#termDrawerCandidate QLabel {{ background: transparent; }}
QLabel#termDrawerCandidateName {{ color: {home.ink}; font-size: 14px; }}
QLabel#termDrawerCandidateNote {{ color: {home.calm.soft}; font-size: 12px; }}
QWidget#termDrawerFoot {{
    background: transparent; border: 0; border-top: 1px solid {home.calm.line};
}}
QLabel#termDrawerStatus {{ color: {home.calm.soft}; font-size: 12px; background: transparent; }}
QWidget#termHubPanel {{ background: transparent; }}
QFrame#termHubCard QLabel, QFrame#termHubAddCard QLabel {{ background: transparent; }}
QLabel#termHubCardTitle {{ color: {t.text}; font-size: 16px; font-weight: 700; }}
QLabel#termHubCardNote {{ color: {t.text_secondary}; font-size: 13px; }}
QLabel#termHubCardMeta {{ color: {t.text_muted}; font-size: 12px; }}
QFrame#termHubCardDivider {{ background: {hair}; border: 0; }}
QLabel#termHubPillInstalled {{ color: {t.success}; font-size: 12px; font-weight: 600; }}
QLabel#termHubPillUpdate {{
    background: {t.accent_soft}; color: {accent_text}; border-radius: 6px; padding: 1px 8px; font-size: 12px; font-weight: 600;
}}
QPushButton#termHubAction {{
    background: {home.calm.cell}; color: {home.ink}; border: 1px solid {home.calm.cell}; border-radius: 12px;
    padding: 0 16px; min-height: 34px; font-size: 14px; font-weight: 600;
}}
QFrame#termHubCard QPushButton#termHubAction {{ background: {home.calm.ground}; border-color: {home.calm.line}; }}
QPushButton#termHubAction:hover {{ border-color: {home.calm.soft}; }}
QPushButton#termHubAction:disabled {{ color: {home.calm.soft}; }}
QPushButton#termHubActionStrong {{
    background: {home.main.face}; color: {home.main.ink}; border: 0; border-radius: 12px;
    padding: 0 16px; min-height: 34px; font-size: 14px; font-weight: 700;
}}
QPushButton#termHubActionStrong:hover {{ background: {t.accent_hover}; }}
QPushButton#termHubActionStrong:pressed {{ background: {home.main.side}; }}
QPushButton#termHubActionStrong:disabled {{ background: {home.calm.cell}; color: {home.calm.soft}; }}
QPushButton#termHubQuiet {{
    background: transparent; color: {t.text_muted}; border: 0; border-radius: 8px;
    padding: 0 8px; min-height: 30px; font-size: 13px;
}}
QPushButton#termHubQuiet:hover {{ color: {t.text}; background: {hover}; }}
QPushButton#termHubLink {{ background: transparent; color: {accent_text}; border: 0; padding: 2px 0; font-size: 13px; font-weight: 600; }}
QPushButton#termHubLink:hover {{ text-decoration: underline; }}
QStackedWidget#termSubmitStack, QWidget#termSubmitPage {{ background: transparent; }}
QPushButton#termSubmitLink {{
    background: transparent; color: {home.calm.link}; border: 0; padding: 0; min-width: 0; min-height: 0;
    font-size: 13px; font-weight: 600; text-align: left;
}}
QPushButton#termSubmitLink:hover {{ text-decoration: underline; }}
QLabel#termSubmitTitle {{ color: {home.ink}; font-size: 16px; font-weight: 700; background: transparent; }}
QLabel#termSubmitText {{ color: {home.calm.soft}; font-size: 13px; background: transparent; }}
QLabel#termSubmitStepNumber {{
    background: transparent; color: {home.calm.soft}; border: 1px solid {home.calm.soft}; border-radius: 10px;
    font-size: 11px; font-weight: 600;
}}
QFrame#termSubmitStep {{ background: transparent; border: 0; }}
QFrame#termSubmitStep[state="on"] QLabel#termSubmitStepNumber {{ background: {home.main.face}; color: {home.main.ink}; border-color: {home.main.face}; }}
QFrame#termSubmitStep[state="done"] QLabel#termSubmitStepNumber {{ background: {home.calm.cell}; color: {t.success}; border-color: {home.calm.cell}; }}
QLabel#termSubmitStepText {{ color: {home.calm.soft}; font-size: 13px; background: transparent; }}
QFrame#termSubmitStep[state="on"] QLabel#termSubmitStepText {{ color: {home.ink}; font-weight: 700; }}
QFrame#termSubmitStep[state="done"] QLabel#termSubmitStepText {{ color: {home.calm.soft}; text-decoration: underline; }}
QFrame#termSubmitStepLine {{ background: {home.calm.soft}; border: 0; }}
QFrame#termSubmitLibrary {{ background: {quiet}; border: 1px solid {home.calm.line}; border-radius: 10px; }}
QFrame#termSubmitLibrary[available="true"]:hover {{ border-color: {home.calm.soft}; }}
QFrame#termSubmitLibrary[selected="true"] {{ background: {t.accent_soft}; border-color: {accent_edge}; }}
QFrame#termSubmitLibrary QLabel, QFrame#termSubmitLibrary QRadioButton {{ background: transparent; }}
QRadioButton#termSubmitLibraryName {{ color: {home.ink}; font-size: 14px; font-weight: 600; spacing: 8px; }}
QRadioButton#termSubmitLibraryName:disabled {{ color: {t.disabled}; }}
QLabel#termSubmitLibraryMeta {{ color: {home.calm.soft}; font-size: 12px; }}
QLabel#termSubmitPill {{ color: {home.calm.link}; border: 1px solid {accent_edge}; border-radius: 9px; padding: 0 8px; font-size: 12px; }}
QLabel#termSubmitPillQuiet {{ color: {home.calm.soft}; border: 1px solid {home.calm.soft}; border-radius: 9px; padding: 0 8px; font-size: 12px; }}
QFrame#termSubmitNotice {{ background: {t.warning_soft}; border: 0; border-radius: 10px; }}
QFrame#termSubmitNotice[level="block"] {{ background: {t.danger_soft}; }}
QFrame#termSubmitNotice QLabel {{ background: transparent; }}
QFrame#termSubmitNotice QLabel#termSubmitNoticeIcon {{
    background: {t.warning}; color: {t.warning_soft}; border-radius: 9px; font-size: 12px; font-weight: 700;
}}
QFrame#termSubmitNotice[level="block"] QLabel#termSubmitNoticeIcon {{ background: {t.danger}; color: {t.danger_soft}; }}
QLabel#termSubmitNoticeText {{ color: {home.ink}; font-size: 13px; font-weight: 600; }}
QLabel#termSubmitNoticeMore {{ color: {home.calm.soft}; font-size: 13px; }}
QPushButton#termSubmitChip {{
    background: transparent; color: {home.calm.soft}; border: 1px solid {home.calm.line}; border-radius: 13px;
    padding: 0 12px; min-height: 26px; font-size: 12px;
}}
QPushButton#termSubmitChip:hover {{ border-color: {home.calm.soft}; color: {home.ink}; }}
QPushButton#termSubmitChip:checked {{ background: {home.calm.cell}; color: {home.ink}; border-color: {home.calm.soft}; font-weight: 600; }}
QTableView#termSubmitTable {{
    background: {field}; border: 1px solid {home.calm.line}; border-radius: 10px; outline: 0; font-size: 13px;
    selection-background-color: {home.calm.cell}; selection-color: {home.ink};
}}
QTableView#termSubmitTable::item {{ background: transparent; border: 0; border-bottom: 1px solid {home.calm.line}; padding: 0 8px; }}
QTableView#termSubmitTable::item:hover {{ background: {quiet}; }}
QTableView#termSubmitTable::item:selected {{ background: {home.calm.cell}; color: {home.ink}; }}
QTableView#termSubmitTable QHeaderView {{ background: transparent; border: 0; }}
QTableView#termSubmitTable QHeaderView::section, QTableView#termSubmitTable QTableCornerButton::section {{
    background: {quiet}; color: {home.calm.soft}; border: 0; border-bottom: 1px solid {home.calm.line};
    padding: 4px 8px; font-size: 12px; font-weight: 600;
}}
QLabel#termSubmitStatus {{ color: {t.danger}; font-size: 12px; background: transparent; }}
QFrame#termSubmitSummary {{ background: {quiet}; border: 1px solid {home.calm.line}; border-radius: 10px; }}
QFrame#termSubmitSummary QLabel {{ background: transparent; }}
QLabel#termSubmitSummaryTitle {{ color: {home.ink}; font-size: 14px; font-weight: 700; }}
QLineEdit#termSubmitField, QPlainTextEdit#termSubmitField {{
    background: {field}; color: {home.ink}; border: 1px solid {home.calm.soft}; border-radius: 8px;
    padding: 6px 10px; font-size: 13px;
}}
QLineEdit#termSubmitField:focus, QPlainTextEdit#termSubmitField:focus {{ border-color: {t.focus}; }}
QCheckBox#termSubmitConsent {{ color: {home.ink}; font-size: 13px; spacing: 8px; background: transparent; }}
QPushButton#termPopupItem, QPushButton#termPopupItemDanger {{
    text-align: left; padding: 7px 12px; border: 0; border-radius: 6px;
    background: transparent; color: {t.text}; font-weight: 500;
}}
QPushButton#termPopupItemDanger {{ color: {t.danger}; }}
QPushButton#termPopupItem:hover, QPushButton#termPopupItemDanger:hover {{ background: {t.selected}; }}
QPushButton#termPopupItem:disabled, QPushButton#termPopupItemDanger:disabled {{ color: {t.disabled}; background: transparent; }}
QLabel#termPopupCaption {{ color: {t.text_muted}; font-size: 12px; padding: 4px 8px 0 8px; background: transparent; }}
QFrame#termPopupSeparator {{ background: {t.border}; border: 0; margin: 4px 2px; }}
QPushButton#termAiEntry {{ background: transparent; border: 0; border-radius: 12px; text-align: left; padding: 0; }}
QPushButton#termAiEntry:hover {{ background: {quiet}; }}
QPushButton#termAiEntry QLabel {{ background: transparent; }}
QLabel#termAiEntryIcon {{ border-radius: 11px; background: {home.calm.cell}; }}
QLabel#termAiEntryTitle {{ color: {t.text}; font-size: 14px; font-weight: 700; }}
QLabel#termAiEntrySub {{ color: {t.text_secondary}; font-size: 12px; }}
QLabel#termAiEntryTitle[dim="true"], QLabel#termAiEntrySub[dim="true"] {{ color: {t.disabled}; }}
QLabel#termAiEntryBadge {{ border-radius: 9px; padding: 1px 8px; font-size: 11px; font-weight: 700;
    color: {t.warning}; background: {t.warning_soft}; }}
QLabel#termAiEntryBadge[tone="count"] {{ color: {t.text_on_accent if hasattr(t, 'text_on_accent') else '#ffffff'};
    background: {t.accent}; }}
QFrame#termAiBar {{ background: {quiet}; border: 0; border-radius: 14px; }}
QFrame#termAiBar QLabel {{ background: transparent; }}
QLabel#termAiBarCaption {{ color: {t.text_muted}; font-size: 12px; font-weight: 600; }}
QLabel#termAiCapability {{ color: {t.text_secondary}; font-size: 12px; }}
"""
