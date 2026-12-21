"""Style rules for the few ordinary controls of the project library's shelf (2026-12-20).

The shelf's trays, cards and buttons are painted (``studio/hub_shelf_page``); these are its labels, the
search field and the order box, in the same colours (``tray_colours``).
"""
from __future__ import annotations

from .tray_colours import tray_colours
from .typography import MONO_FONT_STACK, PLAYFUL_FONT_STACK


def build_shelf_qss(theme) -> str:
    c = tray_colours(theme)
    plain = "background: transparent; border: 0;"
    return f"""
QListView#projectShelf {{ background: {c.ground}; border: 0; outline: 0; }}
QLabel#shelfBrand {{ {plain} color: {c.ink}; font-family: {PLAYFUL_FONT_STACK}; font-size: 28px; font-weight: 400; }}
QLabel#shelfBrandMeta {{ {plain} color: {c.ink_soft}; font-size: 13px; }}
QLabel#shelfSection {{ {plain} color: {c.ink_mute}; font-size: 12px; font-weight: 800; }}
QLabel#shelfNote {{ {plain} color: {c.ink}; font-size: 13px; font-weight: 800; }}
QLabel#shelfPathCaption {{ {plain} color: {c.ink_mute}; font-size: 12px; }}
QLabel#shelfPath {{ {plain} color: {c.ink_soft}; font-family: {MONO_FONT_STACK}; font-size: 12px; }}
QLabel#shelfDetailName {{ {plain} color: {c.ink}; font-family: {PLAYFUL_FONT_STACK}; font-size: 24px; font-weight: 400; }}
QLabel#shelfDetailSource {{ {plain} color: {c.ink_soft}; font-size: 13px; }}
QLabel#shelfHeading {{ {plain} color: {c.ink}; font-size: 14px; font-weight: 800; }}
QLabel#shelfHeadingCount {{ {plain} color: {c.ink_mute}; font-family: {MONO_FONT_STACK}; font-size: 12px; }}
QFrame#shelfDetailCoverBox {{ background: {c.picture}; border: 0; border-radius: 10px; }}
QLabel#shelfDetailCover {{ {plain} }}
QFrame#shelfSide QLabel, QFrame#shelfDetail QLabel {{ background: transparent; }}
QLineEdit#projectLibrarySearch {{
    background: {c.card}; color: {c.ink}; border: 2px solid {c.button_line}; border-radius: 12px;
    min-height: 36px; max-height: 36px; padding: 0 10px; font-size: 13px;
    selection-background-color: {c.accent}; selection-color: {c.on_accent}; }}
QLineEdit#projectLibrarySearch:hover {{ border-color: {c.capsule_line}; }}
QLineEdit#projectLibrarySearch:focus {{ border-color: {c.accent}; }}
QComboBox#projectSort {{
    background: {c.card}; color: {c.ink}; border: 1px solid {c.button_line}; border-bottom: 3px solid {c.lip};
    border-radius: 12px; min-height: 36px; max-height: 36px; padding: 0 12px; font-size: 13px; font-weight: 800; }}
QComboBox#projectSort:hover {{ border-color: {c.accent}; border-bottom-color: {c.lip}; }}
QFrame#libraryManageBar {{ background: {c.accent_wash}; border: 1px solid {c.accent}; border-radius: 12px; }}
QLabel#libraryManageCount {{ {plain} color: {c.ink}; font-size: 13px; font-weight: 800; }}
QFrame#shelfTray QLabel#projectLibrarySubtitle {{ {plain} color: {c.ink_mute}; font-size: 14px; }}
"""
