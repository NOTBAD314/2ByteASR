"""Colours of framed trays, the cards on them and edged buttons, worked out from a theme (2026-12-20).

User (project library and workbench drafts, 2026-12-20): cards were not told apart from their ground and
white boxes looked thin. The approved drafts put a tray one step darker than the window under the cards
and give every card and button a fine edge with a darker lower edge. These are the draft's colours
(``tmp/ui-library-studio-20261220/source/kit.js`` ``vars``), named by their job; every one is mixed from
the theme's own tokens, so each theme, light or dark, a user's picture too, gets its own set.

No Qt here.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .ui_theme import ThemeDefinition, blend_hex, theme_definition

BLACK = "#000000"


@dataclass(frozen=True)
class TrayColours:
    light: bool
    window: str         # the page under the trays
    ground: str         # a tray's floor, one step darker than the window
    tray_line: str      # the fine line round a tray
    card: str           # a card lying on a tray
    card_line: str
    lip: str            # the darker lower edge of a card, a button or a capsule
    button: str         # a quiet button's face
    button_line: str
    capsule: str        # a group of small controls in one frame
    capsule_line: str
    track: str          # the empty part of a slider or a progress track
    accent: str
    on_accent: str
    accent_deep: str    # the lower edge of an accent-filled button
    accent_wash: str    # the ground of the chosen card
    accent_text: str    # the accent as text on a card
    ink: str
    ink_soft: str
    ink_mute: str
    line: str           # a divider inside a card
    picture: str        # behind a thumbnail or a waveform: near black, in the theme's own hue
    ok: str
    warn: str
    bad: str
    well: str           # an inset ground on a card: a field, a place where a picture is missing
    on_vivid: str       # text on a solid ok / warn / bad tag


def _colours(theme: ThemeDefinition) -> TrayColours:
    light = theme.is_light
    window, surface, strong = theme.app_background, theme.surface, theme.border_strong
    return TrayColours(
        light=light,
        window=window,
        ground=blend_hex(window, theme.text, 0.06) if light else blend_hex(window, BLACK, 0.30),
        tray_line=blend_hex(window, strong, 0.60),
        # 2026-12-23 (user: white boxes in the workbench): in light themes the raised surface is pure white.
        card=surface if light else theme.surface_elevated,
        card_line=blend_hex(surface, strong, 0.45 if light else 0.50),
        lip=blend_hex(window, theme.text, 0.17) if light else blend_hex(window, BLACK, 0.55),
        button=theme.control_background,
        button_line=blend_hex(surface, strong, 0.80 if light else 0.85),
        capsule=surface,
        capsule_line=blend_hex(surface, strong, 0.62 if light else 0.70),
        track=blend_hex(window, theme.text, 0.22) if light else blend_hex(window, theme.text, 0.26),
        accent=theme.accent,
        on_accent=theme.text_on_accent,
        accent_deep=blend_hex(theme.accent, BLACK, 0.30 if light else 0.40),
        accent_wash=blend_hex(surface, theme.accent, 0.09 if light else 0.18),
        accent_text=theme.accent_text,
        ink=theme.text,
        ink_soft=theme.text_secondary,
        ink_mute=theme.text_muted,
        line=theme.border,
        picture=blend_hex("#16110e" if light else "#0c0a0d", theme.text if light else window, 0.08),
        ok=theme.success,
        warn=theme.warning,
        bad=theme.danger,
        well=theme.input_surface,
        on_vivid=theme.on_vivid,
    )


def tray_colours(theme: ThemeDefinition | None = None) -> TrayColours:
    """The colours for ``theme`` (the current one when omitted)."""
    if theme is None:
        from .theme_manager import theme_key
        theme = theme_definition(theme_key())
    return _cached(theme.key, _tokens(theme))


def _tokens(theme: ThemeDefinition) -> tuple:
    return (theme.app_background, theme.surface, theme.surface_elevated, theme.border, theme.border_strong,
            theme.text, theme.text_secondary, theme.text_muted, theme.accent, theme.text_on_accent,
            theme.accent_text, theme.success, theme.warning, theme.danger, theme.input_surface, theme.on_vivid)


@lru_cache(maxsize=64)
def _cached(key: str, _tokens: tuple) -> TrayColours:
    return _colours(theme_definition(key))
