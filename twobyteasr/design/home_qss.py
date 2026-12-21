"""The AI settings window's sheet, and the start hint's (the home page paints itself since 2026-12-20).

What the home page looks like is in ``design/home_colours.py`` (colours) and ``app/home_paint.py`` (shapes).
"""
from .typography import emphasized

# 2026-10-22 (user): without a connected AI the AI parts are blue-grey (the first draft's sand
# "跟紫色背景不搭"): a steel blue mixed into each theme's own surface.
AI_LOCK_HUE = "#7c9cbd"


def ai_lock_palette(t) -> dict[str, str]:
    """The blue-grey of a part that waits for the AI, for theme ``t``."""
    from .ui_theme import blend_hex
    light = t.is_light
    return {
        "chip": blend_hex(t.surface, AI_LOCK_HUE, 0.28 if light else 0.25),
        # 2026-11-10 (user: too light to read): more ink, less hue.
        "title": blend_hex(t.text, AI_LOCK_HUE, 0.30 if light else 0.26),
    }


@emphasized
def build_home_qss(t):
    from .ui_theme import blend_hex
    light = t.is_light
    lock = ai_lock_palette(t)
    good = blend_hex(t.surface, t.success, 0.18 if light else 0.16)
    return f"""
QDialog#aiSettingsDialog QFrame#aiDialogHeader {{ background: {t.surface}; border: 0; border-bottom: 1px solid {t.border}; }}
QDialog#aiSettingsDialog QLabel#aiDialogTitle {{ color: {t.text}; font-size: 20px; font-weight: 600; background: transparent; }}
QDialog#aiSettingsDialog QLabel#aiDialogSubtitle {{ color: {t.text_secondary}; font-size: 13px; background: transparent; }}
QDialog#aiSettingsDialog QScrollArea#aiDialogScroll, QDialog#aiSettingsDialog QWidget#aiDialogBody {{ background: {t.surface}; border: 0; }}
QDialog#aiSettingsDialog QFrame#accordion {{ background: transparent; border: 0; }}
QDialog#groupingPromptDialog {{ background: {t.surface}; }}
QDialog#groupingPromptDialog QFrame#aiDialogHeader {{ background: {t.surface}; border: 0; border-bottom: 1px solid {t.border}; }}
QDialog#groupingPromptDialog QFrame#aiDialogFooter {{ background: {t.surface}; border: 0; border-top: 1px solid {t.border}; }}
QDialog#groupingPromptDialog QLabel#aiDialogTitle {{ color: {t.text}; font-size: 20px; font-weight: 600; background: transparent; }}
QDialog#groupingPromptDialog QLabel#aiDialogSubtitle {{ color: {t.text_secondary}; font-size: 13px; background: transparent; }}
QDialog#groupingPromptDialog QWidget#aiDialogBody {{ background: {t.surface}; border: 0; }}
QDialog#groupingPromptDialog QPlainTextEdit#groupingPromptEditor, QDialog#groupingPromptDialog QPlainTextEdit#groupingPromptFixed {{
    font-size: 14px; border: 1px solid {t.border}; border-radius: 8px; padding: 6px; }}
QDialog#groupingPromptDialog QPlainTextEdit#groupingPromptFixed {{ color: {t.text_secondary}; }}
QToolButton#endpointAdvancedToggle {{ background: transparent; border: 0; color: {t.text_secondary};
    font-size: 13px; font-weight: 600; padding: 6px 0; }}
QToolButton#endpointAdvancedToggle:hover {{ color: {t.text}; }}
QDialog#aiSettingsDialog QLabel#aiDialogState {{ border-radius: 7px; padding: 2px 10px; font-size: 12px; font-weight: 700; }}
QDialog#aiSettingsDialog QLabel#aiDialogState[state="ready"] {{ background: {good}; color: {t.success}; }}
QDialog#aiSettingsDialog QLabel#aiDialogState[state="lock"] {{ background: {lock['chip']}; color: {lock['title']}; }}
QDialog#aiSettingsDialog QLabel#aiDialogState[state="warn"] {{ background: {t.warning_soft}; color: {t.warning}; }}
QDialog#aiSettingsDialog QLabel#aiSectionTitle {{ color: {t.text}; font-size: 15px; font-weight: 700; background: transparent; padding-top: 2px; }}
QDialog#aiSettingsDialog QFrame#aiAdvancedBox {{
    background: {blend_hex(t.surface, t.text, 0.03 if light else 0.025)}; border: 1px solid {t.border}; border-radius: 12px; }}
QDialog#aiSettingsDialog QFrame#aiAdvancedRule {{ background: {t.border}; border: 0; }}
QFrame#aiGuide {{ background: {blend_hex(t.surface, t.accent, 0.12 if light else 0.10)}; border: 1px solid {blend_hex(t.surface, t.accent, 0.4 if light else 0.32)}; border-radius: 12px; }}
QFrame#aiGuide[state="untested"], QFrame#aiGuide[state="failed"], QFrame#aiGuide[state="off"] {{
    background: {blend_hex(t.surface, t.text, 0.04 if light else 0.03)}; border-color: {t.border}; }}
QFrame#aiGuide[state="ready"] {{ background: {blend_hex(t.surface, t.success, 0.12 if light else 0.09)}; border-color: {blend_hex(t.surface, t.success, 0.4 if light else 0.3)}; }}
QFrame#aiGuide QLabel {{ background: transparent; }}
QLabel#aiGuideEyebrow {{ color: {t.accent_text}; font-size: 12px; font-weight: 700; }}
QFrame#aiGuide[state="ready"] QLabel#aiGuideEyebrow {{ color: {t.success}; }}
QFrame#aiGuide[state="failed"] QLabel#aiGuideEyebrow {{ color: {t.warning}; }}
QLabel#aiGuideHeading {{ color: {t.text}; font-size: 16px; font-weight: 700; }}
QLabel#aiGuideText {{ color: {t.text_secondary}; font-size: 13px; }}
QLabel#aiGuideStep {{ color: {t.text}; font-size: 13px; }}
QLabel#aiGuideStep[step="next"] {{ color: {t.text_muted}; }}
QLabel#aiGuideBadge {{ border-radius: 10px; font-size: 11px; font-weight: 700; }}
QLabel#aiGuideBadge[step="now"] {{ background: {t.accent}; color: {t.text_on_accent}; }}
QLabel#aiGuideBadge[step="next"] {{ background: {blend_hex(t.surface, t.text, 0.12)}; color: {t.text_muted}; }}
QLabel#aiGuideBadge[step="done"] {{ background: {t.success}; }}
QLabel#aiGuideBadge[step="plain"] {{ background: transparent; }}
QFrame#aiGuide QWidget#aiGuideSteps, QFrame#aiGuide QWidget#aiWin {{ background: transparent; }}
QLabel#aiWinEyebrow {{ color: {t.success}; font-size: 12px; font-weight: 700; }}
QLabel#aiWinHeading {{ color: {t.text}; font-size: 17px; font-weight: 700; }}
QLabel#aiWinMeta {{ color: {t.text_secondary}; font-size: 12px; }}
QLabel#aiWinCaption {{ color: {t.text_secondary}; font-size: 12px; font-weight: 700; }}
QFrame#aiWinTile {{ background: {blend_hex(t.surface, t.success, 0.17 if light else 0.14)};
    border: 1px solid {blend_hex(t.surface, t.success, 0.4 if light else 0.32)}; border-radius: 10px; }}
QFrame#aiWinTile[on="false"] {{ background: transparent; border: 1px dashed {t.border}; }}
QLabel#aiWinTileIcon {{ background: {blend_hex(t.surface, t.success, 0.28 if light else 0.24)}; border-radius: 7px; }}
QFrame#aiWinTile[on="false"] QLabel#aiWinTileIcon {{ background: {blend_hex(t.surface, t.text, 0.08)}; }}
QLabel#aiWinTileName {{ color: {t.text}; font-size: 13px; font-weight: 650; }}
QFrame#aiWinTile[on="false"] QLabel#aiWinTileName {{ color: {t.text_muted}; font-weight: 500; }}
QLabel#aiWinTileUse {{ color: {t.text_secondary}; font-size: 12px; }}
QFrame#aiWinTile[on="false"] QLabel#aiWinTileUse {{ color: {t.text_muted}; }}
QFrame#aiWinNext {{ background: transparent; border: 0; border-top: 1px solid {blend_hex(t.surface, t.success, 0.32)}; }}
QLabel#aiWinNextText {{ color: {t.text}; font-size: 13px; }}
QDialog#aiSettingsDialog QPushButton[aiDialogAction="true"] {{ min-height: 46px; max-height: 46px; padding: 0 20px;
    font-size: 14px; font-weight: 650; }}
QDialog#aiSettingsDialog QPushButton#helpLink[emphasis="primary"] {{ color: {t.text_on_accent}; background: {t.accent};
    border: 1px solid {t.accent}; border-radius: 10px; min-height: 42px; padding: 0 14px; font-size: 14px; font-weight: 650; }}
QDialog#aiSettingsDialog QPushButton#helpLink[emphasis="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QDialog#aiSettingsDialog QPushButton#helpLink[emphasis="secondary"] {{ color: {t.text}; background: {t.control_background};
    border: 1px solid {t.border}; border-radius: 10px; min-height: 42px; padding: 0 14px; font-size: 14px; font-weight: 600; }}
QDialog#aiSettingsDialog QPushButton#helpLink[emphasis="secondary"]:hover {{ background: {t.control_hover}; border-color: {t.border_strong}; }}
QDialog#aiSettingsDialog QLabel#aiAdvancedSummary {{ color: {t.text_muted}; font-size: 13px; background: transparent; }}
QDialog#aiSettingsDialog QLabel#aiDutyNote {{ color: {t.text_muted}; font-size: 12px; background: transparent; }}
QDialog#aiSettingsDialog QToolButton#endpointAdvancedToggle {{ font-size: 14px; color: {t.text}; }}
QPushButton#startHint {{ font-size: 14px; font-weight: 600; color: {t.accent_text}; background: transparent;
    border: 1px solid transparent; border-radius: 15px; padding: 0 12px; min-height: 30px; max-height: 30px; }}
QPushButton#startHint:hover {{ background: {t.accent_tint}; border-color: {blend_hex(t.surface, t.accent_text, 0.4)}; }}
QPushButton#startHint[tone="warn"] {{ color: {t.warning}; }}
QPushButton#startHint[tone="warn"]:hover {{ background: {t.warning_soft}; border-color: {blend_hex(t.surface, t.warning, 0.4)}; }}
"""
