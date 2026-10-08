"""Home (recognition setup) page look, 2026-10-08.

One card family for the four home blocks, 18px section titles, 13px field
labels, taller primary controls, a centred hero drop zone while no media is
loaded, and read-only state chips for the AI / output facts. Appended after
the surface sheet so it owns these selectors.
"""
from ..typography import UI_FONT_STACK


def build_home_qss(t):
    from ..ui_theme import blend_hex
    hero = blend_hex(t.surface, t.accent, 0.07)
    hero_hover = blend_hex(t.surface, t.accent, 0.11)
    hero_edge = blend_hex(t.surface, t.accent_text, 0.5)
    panel = blend_hex(t.surface, t.app_background, 0.45)
    return f"""
QFrame#homeContentProfile, QFrame#homeProcessCard, QFrame#studioEntryCard {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 14px; }}
QFrame#studioEntryCard:hover {{ background: {t.surface}; border-color: {t.border_strong}; }}
QFrame#studioEntryCard:focus {{ border: 1px solid {t.focus}; }}
QLabel#homeSectionTitle {{ color: {t.text}; font-family: {UI_FONT_STACK}; font-size: 18px;
    font-weight: 600; background: transparent; border: 0; }}
QLabel#homeSectionHint {{ color: {t.text_secondary}; font-size: 13px; font-weight: 500; background: transparent; }}
QLabel#homeFieldLabel, QWidget#homePlanBlock QLabel#fieldLabel {{ color: {t.text_secondary};
    font-size: 13px; font-weight: 500; background: transparent; }}
QLabel#homeCardIcon {{ background: {t.accent_tint}; border-radius: 11px; }}
QPushButton#homeHeaderAction {{ background: transparent; color: {t.text_secondary};
    border: 1px solid {t.border}; border-radius: 8px; padding: 0 12px; min-height: 32px;
    font-size: 13px; font-weight: 500; }}
QPushButton#homeHeaderAction:hover {{ background: {t.selected}; color: {t.text}; border-color: {t.border_strong}; }}
QPushButton#homeHeaderAction:focus {{ border-color: {t.focus}; }}
QFrame#homeContentProfile QComboBox#homeContentCombo {{ min-height: 40px; font-size: 15px;
    padding: 0 12px; border-radius: 10px; }}
QWidget#homePlanBlock QComboBox#recognitionPlanCombo, QWidget#homePlanBlock QComboBox#projectProfileCombo {{
    min-height: 36px; font-size: 14px; padding: 0 10px; border-radius: 8px; }}
QFrame#homeContentProfile QFrame#homeBatchGlossary {{ background: {panel}; border: 1px solid {t.border};
    border-radius: 12px; }}
QLabel#homeTermState {{ font-size: 13px; font-weight: 500; color: {t.text_secondary}; background: transparent; }}
QLabel#homeTermState[tone="warn"] {{ color: {t.warning}; }}
QLabel#homeTermState[tone="off"] {{ color: {t.text_muted}; }}
QFrame#homeProcessCard QFrame#settingTile, QFrame#homeProcessCard QFrame#settingTile[checked="true"] {{
    background: transparent; border: 0; border-radius: 14px; }}
QFrame#homeProcessCard QFrame#settingTile:hover {{ background: {t.selected}; border: 0; }}
QFrame#homeProcessCard QLabel#settingTileIcon {{ background: {t.accent_tint}; border-radius: 11px; }}
QFrame#homeProcessCard QLabel#settingTileTitle {{ color: {t.text}; font-size: 18px; font-weight: 600; }}
QFrame#homeProcessCard QLabel#settingTileSummary {{ color: {t.text_secondary}; font-size: 13px; font-weight: 500; }}
QFrame#homeProcessCard QLabel#settingTileChevron {{ color: {t.text_muted}; font-size: 22px; }}
QFrame#homeBatchGlossary QPushButton#glossaryChip {{ min-height: 26px; max-height: 26px; padding: 0 10px;
    border-radius: 13px; font-size: 13px; }}
QLabel#homeFactChip {{ border-radius: 8px; padding: 4px 10px; font-size: 13px; font-weight: 500; }}
QLabel#homeFactChip[state="on"] {{ background: {t.accent_tint}; color: {t.accent_text}; }}
QLabel#homeFactChip[state="off"] {{ background: {t.surface_elevated}; color: {t.text_muted}; border: 1px solid {t.border}; }}
QFrame#homeFactDivider {{ background: {t.border}; border: 0; }}
QLabel#homeFactCaption {{ color: {t.text_secondary}; font-size: 13px; font-weight: 600; background: transparent; }}
QPushButton#homeLinkButton {{ background: transparent; border: 0; color: {t.accent_text};
    font-size: 13px; font-weight: 500; padding: 2px 4px; min-height: 0; }}
QPushButton#homeLinkButton:hover {{ background: transparent; color: {t.text}; text-decoration: underline; }}
QFrame#studioEntryCard QPushButton#studioEntryPrimary {{ background: {t.surface_elevated}; color: {t.text};
    border: 1px solid {t.border_strong}; border-radius: 10px; min-height: 38px; max-height: 38px;
    padding: 0 16px; font-size: 14px; font-weight: 600; }}
QFrame#studioEntryCard QPushButton#studioEntryPrimary:hover {{ background: {t.selected}; border-color: {t.accent_text}; }}
QFrame#studioEntryCard QPushButton#studioEntryPrimary:focus {{ border-color: {t.focus}; }}
QFrame#mediaRow[empty="true"] {{ background: {hero}; border: 2px dashed {hero_edge}; border-radius: 16px; }}
QFrame#mediaRow[empty="true"]:hover {{ background: {hero_hover}; border-color: {t.accent_text}; }}
QFrame#mediaRow[empty="true"] QLabel#mediaIcon {{ border-radius: 18px; background: {t.accent_tint}; }}
QFrame#mediaRow[empty="false"] {{ border-radius: 12px; }}
QLabel#mediaFormats {{ color: {t.text_muted}; font-size: 12px; font-weight: 500; background: transparent; }}
QFrame#mediaRow QPushButton#softAction[heroAction="true"] {{ background: {t.accent}; color: {t.text_on_accent};
    border: 1px solid {t.accent}; border-radius: 10px; min-height: 44px; padding: 0 24px;
    font-size: 15px; font-weight: 600; }}
QFrame#mediaRow QPushButton#softAction[heroAction="true"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QFrame#mediaRow QPushButton#softAction[heroAction="true"]:pressed {{ background: {t.accent_pressed}; }}
QLabel#homeQuickCaption {{ color: {t.text_muted}; font-size: 12px; font-weight: 500; background: transparent; }}
QPushButton#contentQuickChip {{ background: {t.surface_elevated}; color: {t.text_secondary};
    border: 1px solid {t.border}; border-radius: 14px; padding: 0 12px; min-height: 28px; max-height: 28px;
    font-size: 13px; font-weight: 500; }}
QPushButton#contentQuickChip:hover {{ color: {t.text}; border-color: {t.border_strong}; background: {t.selected}; }}
QPushButton#contentQuickChip:checked {{ background: {t.accent_tint}; color: {t.accent_text}; border-color: transparent; }}
QFrame#actionBar QLabel#statusGood, QFrame#actionBar QLabel#statusWarn {{ font-size: 14px; }}
"""
