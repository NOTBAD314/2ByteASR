"""P9A surface / color / spacing aliases over ThemeDefinition.

Do not add dataclass fields to ThemeDefinition: TOKEN_FIELDS in
tests/test_theme_manager.py is the frozen contract. Aliases live here
and as properties on ThemeDefinition.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..ui_theme import ThemeDefinition

# Spec scale. ui_theme still has SPACE_5 = 20 for legacy callers.
SPACE_SCALE = (4, 8, 12, 16, 24, 32)

# Pixel sizes only. Brand typeface stays the project Chinese UI font.
TYPE_SCALE = {
    "display": 28,
    "heading1": 22,
    "heading2": 18,
    "section": 14,
    "body": 13,
    "small": 12,
    "caption": 11,
    "mono": 12,
}


def p9a_tokens(theme: ThemeDefinition) -> dict[str, str]:
    """Canonical P9A token map used by generated control QSS."""
    return {
        "bg.app": theme.app_background,
        "bg.panel": theme.panel,
        "bg.card": theme.surface,
        "bg.control": theme.surface_elevated,
        "bg.control_hover": theme.selected,
        "bg.control_pressed": theme.accent_soft,
        "bg.popup": theme.surface_elevated,
        "bg.modal": theme.surface,
        "border.subtle": theme.border,
        "border.default": theme.border_strong,
        "border.focus": theme.accent,
        "text.primary": theme.text,
        "text.secondary": theme.text_secondary,
        "text.muted": theme.text_muted,
        "text.disabled": theme.disabled,
        "accent.primary": theme.accent,
        "accent.hover": theme.accent_hover,
        "accent.soft": theme.accent_soft,
        "success": theme.success,
        "warning": theme.warning,
        "danger": theme.danger,
        "info": theme.focus,
    }
