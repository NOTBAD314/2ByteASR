"""Shared visual tokens for the 2ByteASR desktop interface.

The application has several independently rendered surfaces (main workbench,
model workshop and project-owned dialogs).  Keeping the palette, radii and
spacing here prevents those surfaces from drifting into separate themes.
"""

from __future__ import annotations

from dataclasses import dataclass


# Warm neutral surfaces -----------------------------------------------------
BACKGROUND = "#faf7f1"
BACKGROUND_ALT = "#f5f0e7"
SURFACE = "#fffefa"
SURFACE_MUTED = "#f7f3eb"
SURFACE_RAISED = "#ffffff"

# Borders -------------------------------------------------------------------
BORDER = "#e1d7c8"
BORDER_STRONG = "#d2c3ae"
BORDER_ACTIVE = "#9fbd9f"

# Content -------------------------------------------------------------------
INK = "#292a27"
INK_SOFT = "#494943"
MUTED = "#65645d"
MUTED_LIGHT = "#87837a"

# Accents -------------------------------------------------------------------
GREEN = "#4f8557"
GREEN_HOVER = "#43754b"
GREEN_PRESSED = "#396641"
GREEN_SOFT = "#e6efe2"
GREEN_SUBTLE = "#f1f6ee"
AMBER = "#bd8535"
AMBER_SOFT = "#f7edd9"
CORAL = "#b86555"

# Legacy stage names intentionally remain available to the progress UI, but
# use warm, low-saturation values instead of a blue/purple SaaS palette.
BLUE = "#728878"
PURPLE = "#8a7972"
MINT = "#dce9d8"
CHARCOAL = "#3d403a"

# Component geometry --------------------------------------------------------
RADIUS_SM = 8
RADIUS_CONTROL = 10
RADIUS_CARD = 16
RADIUS_SHELL = 18
RADIUS_DIALOG = 20

SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 20
SPACE_6 = 24
SPACE_7 = 32

CONTROL_HEIGHT = 40
HEADER_HEIGHT = 58


@dataclass(frozen=True)
class ThemeDefinition:
    """Application-wide semantic colors shared by every desktop surface."""

    key: str
    label: str
    labels: dict[str, str]
    app_background: str
    surface: str
    surface_elevated: str
    panel: str
    input_surface: str
    selected: str
    timeline: str
    media: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    success: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str
    shell: str
    shell_border: str
    focus: str
    disabled: str

    # Canonical semantic contract. The legacy names above remain available
    # while independently styled surfaces migrate to role-based tokens.
    @property
    def surface_muted(self) -> str:
        return self.panel

    @property
    def surface_input(self) -> str:
        return self.input_surface

    @property
    def text_on_accent(self) -> str:
        return "#ffffff" if self.key == "warm" else self.app_background

    @property
    def primary_role(self) -> str:
        return self.accent

    @property
    def secondary_role(self) -> str:
        return self.success

    @property
    def tertiary_role(self) -> str:
        return self.warning

    @property
    def timeline_background(self) -> str:
        return self.timeline

    @property
    def timeline_grid(self) -> str:
        return self.border_strong

    @property
    def timeline_playhead(self) -> str:
        return self.accent

    @property
    def control_background(self) -> str:
        return self.surface_elevated

    @property
    def control_hover(self) -> str:
        return self.selected

    @property
    def control_checked(self) -> str:
        return self.accent_soft

    @property
    def overlay_scrim(self) -> str:
        return {
            "warm": "rgba(41, 42, 39, 92)",
            "plum": "rgba(18, 10, 20, 150)",
            "lavender": "rgba(15, 14, 28, 150)",
            "slate": "rgba(9, 14, 16, 150)",
        }.get(self.key, "rgba(0, 0, 0, 140)")

    @property
    def drop_surface(self) -> str:
        return self.surface_elevated

    # P9A aliases. Not dataclass fields — TOKEN_FIELDS must stay frozen.
    @property
    def bg_app(self) -> str:
        return self.app_background

    @property
    def bg_panel(self) -> str:
        return self.panel

    @property
    def bg_card(self) -> str:
        return self.surface

    @property
    def bg_control(self) -> str:
        return self.surface_elevated

    @property
    def bg_control_hover(self) -> str:
        return self.selected

    @property
    def bg_control_pressed(self) -> str:
        return self.accent_soft

    @property
    def bg_popup(self) -> str:
        return self.surface_elevated

    @property
    def bg_modal(self) -> str:
        return self.surface

    @property
    def border_subtle(self) -> str:
        return self.border

    @property
    def border_default(self) -> str:
        return self.border_strong

    @property
    def border_focus(self) -> str:
        return self.accent

    @property
    def text_primary(self) -> str:
        return self.text

    @property
    def text_disabled(self) -> str:
        return self.disabled

    @property
    def accent_primary(self) -> str:
        return self.accent

    @property
    def info(self) -> str:
        return self.focus


THEMES = {
    "warm": ThemeDefinition(
        key="warm", label="Warm Cream / Green", labels={"zh": "暖奶油 / 绿色", "en": "Warm Cream / Green", "ja": "ウォームクリーム / グリーン"},
        app_background=BACKGROUND, surface=SURFACE, surface_elevated=SURFACE_RAISED,
        panel=SURFACE_MUTED, input_surface="#f3eee5", selected=GREEN_SOFT,
        timeline="#f5f0e7", media="#30332f", border=BORDER, border_strong=BORDER_STRONG,
        text=INK, text_secondary=INK_SOFT, text_muted=MUTED, accent=GREEN, accent_hover=GREEN_HOVER,
        accent_pressed=GREEN_PRESSED, accent_soft=GREEN_SUBTLE, success=GREEN,
        warning=AMBER, warning_soft=AMBER_SOFT, danger=CORAL, danger_soft="#f7e8e3", shell=SURFACE, shell_border=BORDER,
        focus=BORDER_ACTIVE, disabled="#99958d",
    ),
    "plum": ThemeDefinition(
        key="plum", label="Plum + Coral", labels={"zh": "梅紫 / 珊瑚", "en": "Plum + Coral", "ja": "プラム / コーラル"},
        app_background="#2b202e", surface="#4b354c", surface_elevated="#60465d",
        panel="#3b2a3d", input_surface="#563f57", selected="#795978",
        timeline="#352638", media="#17131b", border="#82647e", border_strong="#9a7894",
        text="#fff5f1", text_secondary="#e7d8e0", text_muted="#d1bfcb", accent="#f47c68", accent_hover="#ff927c",
        accent_pressed="#dd6957", accent_soft="#6a4b63", success="#90c6a0",
        warning="#f1bf73", warning_soft="#6c5054", danger="#ef816f", danger_soft="#6c4453", shell="#2b202e", shell_border="#82647e",
        focus="#9a7894", disabled="#8a7587",
    ),
    "lavender": ThemeDefinition(
        key="lavender", label="Lavender Workspace", labels={"zh": "薰衣草工作区", "en": "Lavender Workspace", "ja": "ラベンダー・ワークスペース"},
        app_background="#29263a", surface="#49445f", surface_elevated="#5a5474",
        panel="#353149", input_surface="#514b6a", selected="#716b91",
        timeline="#302d43", media="#171725", border="#817aa4", border_strong="#9b93bf",
        text="#f9f7ff", text_secondary="#e4e0f0", text_muted="#d0cbe2", accent="#c19bea", accent_hover="#d0b2f4",
        accent_pressed="#a97fda", accent_soft="#625a80", success="#96d0b3",
        warning="#efc47d", warning_soft="#6a5e65", danger="#ee8a86", danger_soft="#6a5267", shell="#29263a", shell_border="#817aa4",
        focus="#9b93bf", disabled="#8d88a6",
    ),
    "slate": ThemeDefinition(
        key="slate", label="Slate / Editorial", labels={"zh": "岩灰 / 编辑风格", "en": "Slate / Editorial", "ja": "スレート / エディトリアル"},
        app_background="#20272b", surface="#303b41", surface_elevated="#3c4a51",
        panel="#273238", input_surface="#37454c", selected="#4c626c",
        timeline="#202a2f", media="#10171a", border="#5d747d", border_strong="#76909a",
        text="#f2f5f4", text_secondary="#ccd7d9", text_muted="#b8c6c8", accent="#e39a73", accent_hover="#f0ae8c",
        accent_pressed="#c77c58", accent_soft="#485b62", success="#8bc6a3",
        warning="#e5c37b", warning_soft="#54564d", danger="#ed8a7e", danger_soft="#564b4d", shell="#20272b", shell_border="#5d747d",
        focus="#76909a", disabled="#7d929b",
    ),
}

DEFAULT_THEME_KEY = "warm"


def hex_luminance(value: str) -> float:
    raw = str(value or "").lstrip("#")
    if len(raw) != 6:
        return 0.0
    red, green, blue = (int(raw[0:2], 16) / 255.0, int(raw[2:4], 16) / 255.0, int(raw[4:6], 16) / 255.0)

    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)


def contrast_ratio(first: str, second: str) -> float:
    left, right = hex_luminance(first), hex_luminance(second)
    lighter, darker = max(left, right), min(left, right)
    return (lighter + 0.05) / (darker + 0.05)


def theme_definition(key: str | None = None) -> ThemeDefinition:
    return THEMES.get(str(key or DEFAULT_THEME_KEY), THEMES[DEFAULT_THEME_KEY])


WORKSHOP_TOKENS = {
    "page": BACKGROUND,
    "sidebar": SURFACE_MUTED,
    "content": SURFACE,
    "surface": SURFACE_RAISED,
    "detail": "#faf5ea",
    "border": BORDER,
    "border_warm": BORDER_STRONG,
    "green": GREEN,
    "green_hover": GREEN_HOVER,
    "green_soft": GREEN_SOFT,
    "green_subtle": GREEN_SUBTLE,
    "ink": INK,
    "muted": MUTED,
    "icon": "#858177",
    "score_track": "#e8e2d8",
    "score_low": CORAL,
    "score_low_2": "#c77a6c",
    "score_mid": "#be914b",
    "score_high": "#64875b",
    "score_top": "#587e52",
}


def theme_display_label(theme: ThemeDefinition, language: str | None = None) -> str:
    """Localized theme name; the stable ``label`` stays as the English fallback."""
    if language is None:
        from .i18n import current_language

        language = current_language()
    return theme.labels.get(str(language), theme.label)
