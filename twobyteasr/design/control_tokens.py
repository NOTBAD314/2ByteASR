"""One set of colours and sizes for every control and everything that floats (2026-12-23).

User: the home page looks designed, then the workbench shows default white dropdowns, white menus and
buttons of several kinds. Each sheet had worked its own out from ``surface_elevated``, which is
``#ffffff`` in most light themes, and open menus were lifted another 70 % towards white.

``control_tokens(theme)`` answers for all of them, from the theme alone:

* what floats (menus, open lists, tips): sheet, edge, the row under the pointer or the keyboard, the
  chosen row, headings, separators, text that cannot be chosen, the shadow;
* boxes to type or choose in, and buttons by their job (main, second, danger);
* ``METRICS``: the row height, corners, icon and text columns and paddings of what floats.

Light themes take these from the home page's family (``home_colours``: oat in matcha, mint and cream,
the theme's own tint elsewhere), never pure white. Dark themes keep the lifted sheet of 2026-12-10.
``menu_qss`` and ``list_qss`` are the only places that write the look of a menu or an open list; a page
that needs a denser menu adds sizes under its own object name, never colours.
``tests/test_control_look_20261223.py`` keeps it that way. No Qt here.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import wraps
from types import SimpleNamespace

from .ui_theme import blend_hex, contrast_ratio

READABLE = 4.5            # text on its ground
READABLE_OFF = 3.0        # text of something that cannot be chosen: quiet, still readable


@dataclass(frozen=True)
class Metrics:
    row: int = 34             # a menu or list row, at 100 % interface zoom
    row_padding: int = 2      # above and below the text inside a menu row
    menu_padding: int = 6
    menu_radius: int = 8      # what Windows 11 gives the menu's own window
    list_radius: int = 12
    row_radius: int = 8
    icon: int = 16
    icon_left: int = 8        # icons and check marks start here in a row ...
    text_left: int = 14       # ... and text here, plus the icon column when the menu has one
    row_right: int = 30       # room for the submenu arrow
    separator_margin: int = 5


METRICS = Metrics()


@dataclass(frozen=True)
class PopupTokens:
    """An opened dropdown list, menu or tip (2026-12-10, user: 「这下拉窗口颜色没跟背景区分」).

    Dark themes lift the sheet towards the text colour. Light themes used to have a white one
    (2026-12-23, user: white boxes); now it is the home page's soft ground, and the edge and the
    shadow set it off from the panel."""
    sheet: str          # the list / menu background
    edge: str           # its 1 px border
    hover: str          # the row under the pointer or the keyboard
    ring: str           # the fine line round that row: where the keyboard is
    current: str        # the chosen row
    current_text: str
    check: str          # the check mark beside the chosen row
    separator: str
    heading: str        # a group title inside a menu
    disabled: str       # a row that cannot be chosen
    shadow: tuple       # r, g, b, a of the shadow under a list


@dataclass(frozen=True)
class ControlTokens:
    popup: PopupTokens
    field: str              # a box to type or choose in
    field_edge: str
    raised: str             # a control standing on a panel: chosen segment, small button
    second: str             # the second button beside the main one
    second_edge: str
    second_hover: str
    second_pressed: str
    danger_edge: str
    disabled: str           # text of a control that is switched off


def _once_per_theme(work):
    """One answer for one set of colours: a user's picture theme keeps its name while they change."""
    answers: dict = {}

    @wraps(work)
    def answer(t):
        key = tuple(value for value in vars(t).values() if isinstance(value, str))
        if key not in answers:
            if len(answers) > 96:
                answers.clear()
            answers[key] = work(t)
        return answers[key]
    return answer


def _until(colour: str, toward: str, ground: str, least: float, step: float = 0.06) -> str:
    """``colour`` moved towards ``toward`` until it has ``least`` contrast on ``ground``."""
    for index in range(int(1 / step) + 1):
        moved = blend_hex(colour, toward, min(1.0, index * step))
        if contrast_ratio(moved, ground) >= least:
            return moved
    return toward


def _calm(t):
    from .home_colours import home_colours
    calm = home_colours(t, decorated=True).calm
    if t.is_light and contrast_ratio(calm.ground, t.surface) > 1.6:
        # A picture theme: Home's cells lie on the photo as dark glass there, which made light menus grey.
        ground = blend_hex(t.app_background, t.accent, 0.04)
        return SimpleNamespace(ground=ground, cell=blend_hex(ground, t.accent, 0.10), line=blend_hex(ground, t.accent, 0.24))
    return calm


def raised_colour(t) -> str:
    """The ground of a card or a control that stands on a panel in a light theme (``surface_elevated``)."""
    if not t.is_light:
        return t.surface_elevated
    return blend_hex(t.surface, _calm(t).ground, 0.55)


@_once_per_theme
def popup_tokens(t) -> PopupTokens:
    light = t.is_light
    if light:
        calm = _calm(t)
        # What floats: the raised ground, a shade further off the panel; where the home page's cells are too
        # pale for that, towards its lines. Only menus and lists: on a whole page the buttons drown in it.
        sheet = _until(raised_colour(t), calm.cell, t.panel, 1.055, 0.04)
        sheet = _until(sheet, calm.line, t.panel, 1.055, 0.02)
        edge = _until(calm.line, t.text, sheet, 1.6)
        hover = _until(blend_hex(sheet, calm.cell, 0.75), t.text, sheet, 1.14, 0.02)
        separator = blend_hex(sheet, calm.line, 0.7)
    else:
        sheet = blend_hex(t.surface_elevated, t.text, 0.11)
        edge = blend_hex(sheet, t.text, 0.26)
        hover = blend_hex(sheet, t.text, 0.11)
        separator = blend_hex(sheet, t.text, 0.18)
    # The chosen row: an accent wash as strong as the text on it allows (4.5 : 1). The accent's own
    # text colour reads on it in some themes only (2.4 : 1 in Midnight); the others use the text colour.
    for share in ((0.18, 0.14, 0.1, 0.07) if light else (0.26, 0.22, 0.18, 0.14, 0.1)):
        current = blend_hex(sheet, t.accent, share)
        if contrast_ratio(t.text, current) >= READABLE:
            break
    if not light and contrast_ratio(current, sheet) < 1.3:
        # A pale accent turns to grey on the lifted sheet (yellow on violet in 香芋): the chosen row is
        # then a well in the panel's own dark, where the accent reads as text.
        current = blend_hex(blend_hex(sheet, t.panel, 0.8), t.accent, 0.06)
    current_text = t.accent_text if contrast_ratio(t.accent_text, current) >= READABLE else t.text
    return PopupTokens(
        sheet=sheet, edge=edge, hover=hover,
        ring=_until(blend_hex(hover, t.accent, 0.4), t.text, hover, 1.35),
        current=current, current_text=current_text, check=_until(t.accent_text, t.text, sheet, READABLE_OFF),
        separator=separator, heading=_until(t.text_muted, t.text, sheet, READABLE),
        disabled=_until(t.disabled, t.text, sheet, READABLE_OFF),
        shadow=(40, 30, 20, 70) if light else (0, 0, 0, 150),
    )


@_once_per_theme
def control_tokens(t) -> ControlTokens:
    if t.is_light:
        calm = _calm(t)
        second = blend_hex(t.surface, calm.cell, 0.5)
        return ControlTokens(
            popup=popup_tokens(t),
            field=t.input_surface, field_edge=t.border_strong, raised=raised_colour(t),
            second=second, second_edge=blend_hex(second, calm.line, 0.75),
            second_hover=blend_hex(second, t.text, 0.05), second_pressed=blend_hex(second, t.text, 0.11),
            danger_edge=blend_hex(t.surface, t.danger, 0.55),
            disabled=_until(t.disabled, t.text, t.panel, READABLE_OFF),
        )
    return ControlTokens(
        popup=popup_tokens(t), field=t.input_surface, field_edge=t.border_strong, raised=t.surface_elevated,
        second=t.surface_elevated, second_edge=t.border_strong, second_hover=t.selected, second_pressed=t.border,
        danger_edge=blend_hex(t.surface, t.danger, 0.55),
        disabled=_until(t.disabled, t.text, t.surface, READABLE_OFF),
    )


def menu_qss(t, scope: str = "") -> str:
    """The look of every menu. ``scope`` is an ancestor selector for a window with a sheet of its own."""
    from .soft_qss import popup_check_icon
    p, m = popup_tokens(t), METRICS
    at = f"{scope} " if scope else ""
    return f"""
{at}QMenu {{
    background: {p.sheet}; color: {t.text}; border: 1px solid {p.edge}; border-radius: {m.menu_radius}px;
    padding: {m.menu_padding}px; menu-scrollable: 1;
}}
{at}QMenu::item {{
    background: transparent; color: {t.text}; min-height: {m.row - 2 * m.row_padding - 2}px;
    padding: {m.row_padding}px {m.row_right}px {m.row_padding}px {m.text_left}px;
    border: 1px solid transparent; border-radius: {m.row_radius}px;
}}
{at}QMenu::item:selected {{ background: {p.hover}; color: {t.text}; border-color: {p.ring}; }}
{at}QMenu::item:disabled {{ background: transparent; color: {p.disabled}; border-color: transparent; }}
{at}QMenu::separator {{ height: 1px; background: {p.separator}; margin: {m.separator_margin}px {m.icon_left}px; }}
{at}QMenu::icon {{ left: {m.icon_left}px; }}
{at}QMenu::indicator {{ width: {m.icon}px; height: {m.icon}px; left: {m.icon_left}px; }}
{at}QMenu::indicator:checked {{ image: url({popup_check_icon(t)}); }}
"""


def list_qss(t, view: str, *, row: int, padding: int, radius: int) -> str:
    """The look of an open dropdown list; ``view`` is one or more selectors of the list itself."""
    p = popup_tokens(t)
    views = [part.strip() for part in view.split(",")]

    def rows(state: str = "") -> str:
        return ", ".join(f"{part}::item{state}" for part in views)
    return f"""
{", ".join(views)} {{
    background: {p.sheet}; color: {t.text}; border: 1px solid {p.edge}; border-radius: {radius}px;
    padding: {padding}px; outline: 0; selection-background-color: {p.current}; selection-color: {p.current_text};
}}
{rows()} {{
    min-height: {row}px; padding: 0 10px; margin: 0; border: 0; border-radius: {METRICS.row_radius}px;
    background: transparent; color: {t.text};
}}
{rows(":hover")} {{ background: {p.hover}; color: {t.text}; }}
{rows(":selected")} {{ background: {p.current}; color: {p.current_text}; font-weight: 700; }}
{rows(":disabled")} {{ background: transparent; color: {p.disabled}; }}
"""


def notice_qss(t) -> str:
    """A short notice laid over a page: declarations only, for the label itself."""
    p = popup_tokens(t)
    return (f"background: {p.sheet}; color: {t.text}; border: 1px solid {p.edge};"
            f" border-radius: 10px; padding: 8px 12px;")
