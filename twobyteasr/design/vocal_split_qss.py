"""Styles of the vocal-separation window (``studio/vocal_separation_ui.MixDialog``)."""
from __future__ import annotations

from .typography import emphasized


@emphasized
def build_vocal_split_qss(t) -> str:
    from .ui_theme import blend_hex
    root = 'QDialog#vocalSplit'
    on_accent = getattr(t, 'text_on_accent', '') or '#ffffff'
    chosen, ink = blend_hex(t.surface, t.accent, .28), blend_hex(t.text, t.accent, .55)
    well = blend_hex(t.input_surface, t.app_background, .5)
    return f"""
{root} {{ background: transparent; color: {t.text}; }}
{root} QFrame#splitRoot {{ background: {t.surface}; border: none; }}
{root} QFrame#splitTop {{ background: {t.panel}; border: none; border-bottom: 1px solid {t.border}; }}
{root} QFrame#splitFoot {{ background: {t.panel}; border: none; border-top: 1px solid {t.border}; }}
{root} QWidget#splitPage, {root} QStackedWidget#splitTabs {{ background: transparent; }}
{root} QLabel {{ background: transparent; color: {t.text_secondary}; font-size: 13px; }}
{root} QPushButton#splitTab {{ background: transparent; color: {t.text_secondary}; border: none; border-radius: 16px;
    min-height: 32px; max-height: 32px; padding: 0 16px; font-size: 14px; }}
{root} QPushButton#splitTab:hover {{ color: {t.text}; background: {blend_hex(t.panel, t.text, .06)}; }}
{root} QPushButton#splitTab:checked {{ background: {chosen}; color: {ink}; font-weight: 700; }}
{root} QPushButton#splitTab:disabled {{ color: {t.text_muted}; }}
{root} QLabel#splitMuted {{ color: {t.text_muted}; font-size: 12px; }}
{root} QLabel#splitSection {{ color: {t.text}; font-size: 13px; font-weight: 700; }}
{root} QLineEdit#splitTime {{ background: transparent; color: {ink}; border: 1px solid transparent; border-radius: 6px;
    padding: 0 3px; min-height: 22px; max-height: 22px; font-size: 13px; font-weight: 700; }}
{root} QLineEdit#splitTime:hover {{ border-color: {t.border_strong}; }}
{root} QLineEdit#splitTime:focus {{ border-color: {t.accent}; background: {t.input_surface}; }}
{root} QFrame#splitLane {{ background: {well}; border: 1px solid {t.border}; border-radius: 9px; }}
{root} QFrame#splitLaneHead {{ background: {blend_hex(t.surface, t.text, .07)}; border: none;
    border-top-left-radius: 8px; border-bottom-left-radius: 8px; }}
{root} QLabel#splitLaneName {{ color: {t.text}; font-size: 13px; font-weight: 700; }}
{root} QLabel#splitLaneDetail {{ color: {t.text_muted}; font-size: 12px; }}
{root} QPushButton#splitLaneSolo, {root} QPushButton#splitLaneMute {{ background: {t.app_background}; color: {t.text_secondary};
    border: 1px solid {t.border}; border-radius: 6px; padding: 0; min-width: 24px; max-width: 24px;
    min-height: 19px; max-height: 19px; font-size: 11px; font-weight: 700; }}
{root} QPushButton#splitLaneSolo:hover, {root} QPushButton#splitLaneMute:hover {{ border-color: {t.accent}; color: {t.text}; }}
{root} QPushButton#splitLaneSolo:checked {{ background: {t.accent}; border-color: {t.accent}; color: {on_accent}; }}
{root} QPushButton#splitLaneMute:checked {{ background: {t.warning}; border-color: {t.warning}; color: {t.app_background}; }}
{root} QPushButton#splitLaneSolo:disabled, {root} QPushButton#splitLaneMute:disabled {{ background: transparent;
    color: {t.disabled}; border-color: {t.border}; }}
{root} QPushButton#splitPlay, {root} QPushButton#splitOptions {{ background: {blend_hex(t.surface, t.text, .07)}; border: 1px solid {t.border};
    border-radius: 8px; padding: 0; min-height: 0; }}
{root} QPushButton#splitPlay {{ min-width: 28px; max-width: 28px; min-height: 22px; max-height: 22px; }}
{root} QPushButton#splitOptions {{ min-width: 32px; max-width: 32px; min-height: 28px; max-height: 28px; }}
{root} QPushButton#splitPlay:hover, {root} QPushButton#splitOptions:hover {{ border-color: {t.accent}; }}
{root} QPushButton#splitPlay:disabled {{ background: transparent; }}
{root} QPushButton#splitQuiet, {root} QPushButton#splitMain {{ border: none; border-radius: 18px; min-height: 36px; max-height: 36px;
    padding: 0 20px; font-size: 13px; font-weight: 700; }}
{root} QPushButton#splitQuiet {{ background: {blend_hex(t.panel, t.text, .09)}; color: {t.text}; }}
{root} QPushButton#splitQuiet:hover {{ background: {blend_hex(t.panel, t.text, .15)}; }}
{root} QPushButton#splitMain {{ background: {t.accent}; color: {on_accent}; }}
{root} QPushButton#splitMain:hover {{ background: {t.accent_hover}; }}
{root} QPushButton#splitMain:pressed {{ background: {t.accent_pressed}; }}
{root} QPushButton#splitQuiet:disabled, {root} QPushButton#splitMain:disabled {{ background: {blend_hex(t.panel, t.text, .05)};
    color: {t.disabled}; }}
{root} QLabel#splitStatus {{ color: {t.text_muted}; font-size: 12px; }}
{root} QLabel#splitStatus[tone="error"] {{ color: {t.danger}; }}
{root} QProgressBar#splitProgress {{ background: {blend_hex(t.panel, t.text, .09)}; border: none; border-radius: 2px;
    min-height: 4px; max-height: 4px; }}
{root} QProgressBar#splitProgress::chunk {{ background: {t.accent}; border-radius: 2px; }}
"""


__all__ = ['build_vocal_split_qss']
