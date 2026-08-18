"""Shared visual tokens for the 2ByteASR desktop interface.

The application has several independently rendered surfaces (main workbench,
model workshop and project-owned dialogs).  Keeping the palette, radii and
spacing here prevents those surfaces from drifting into separate themes.
"""

from __future__ import annotations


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

CONTROL_HEIGHT = 40
HEADER_HEIGHT = 58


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
