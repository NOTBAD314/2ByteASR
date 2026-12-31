"""The colours of the home page and the window header, worked out from a theme (2026-12-20).

User (design rounds 4 - 9): the theme colour and one accent carry the page together; the three model
cards go from the accent to pale; the frames are flat plates with a fine line; only what can be pressed,
and what is chosen, has a side. ``HomeColours`` holds every colour of that drawing by its job.

All steps are taken in OKLCH, so a step keeps its colourfulness instead of turning grey, and every text
colour is moved until it reads on its ground (4.6 : 1). ``SIGNATURES`` are the palettes tuned by hand in
the drafts; any other theme (a user's picture too) is worked out from its tokens.

``decorated=False`` is 主题装饰「无」: the same page in the theme's own quiet surfaces.
No Qt here: the numbers are compared with the approved drafts in ``tests/test_home_colours.py``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from .ui_theme import THEMES, ThemeDefinition, contrast_ratio, hex_luminance, theme_definition

WHITE, BLACK = "#ffffff", "#000000"
READABLE = 4.6


# ---- colour arithmetic -------------------------------------------------------
def _round(value: float) -> int:
    return math.floor(value + 0.5)


def mix(base: str, over: str, amount: float) -> str:
    pairs = zip(_channels(base), _channels(over))
    return "#" + "".join(f"{_round(a + (b - a) * amount):02x}" for a, b in pairs)


def _channels(value: str) -> tuple[int, int, int]:
    return tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))


def oklab(value: str) -> tuple[float, float, float]:
    red, green, blue = ((c / 255) / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4
                        for c in _channels(value))
    long = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    medium = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    return (0.2104542553 * long + 0.793617785 * medium - 0.0040720468 * short,
            1.9779984951 * long - 2.428592205 * medium + 0.4505937099 * short,
            0.0259040371 * long + 0.7827717662 * medium - 0.808675766 * short)


def lch(value: str) -> tuple[float, float, float]:
    """(lightness 0..1, colourfulness, hue in degrees)."""
    lightness, a, b = oklab(value)
    return lightness, math.hypot(a, b), math.degrees(math.atan2(b, a))


def unlch(lightness: float, chroma: float, hue: float) -> str:
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3

    def channel(value: float) -> str:
        value = max(0.0, min(1.0, value))
        value = 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
        return f"{_round(value * 255):02x}"
    return "#" + (channel(4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short)
                  + channel(-1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short)
                  + channel(-0.0041960863 * long - 0.7034186147 * medium + 1.707614701 * short))


def _turn(start: float, end: float) -> float:
    """Degrees from one hue to another the short way round (-180..180)."""
    return ((end - start + 540) % 360) - 180


def _between(a: str, b: str, lightness: float) -> str:
    """Half way from ``a`` to ``b``, keeping the colourfulness."""
    x, y = lch(a), lch(b)
    hue, turn = x[2], _turn(x[2], y[2])
    if x[1] < 0.02:
        hue, turn = y[2], 0.0
    return unlch(lightness, (x[1] + (y[1] - x[1]) * 0.5) * 0.94, hue + turn * 0.5)


def _move(colour: str, toward: str, done, step: float, limit: int = 60) -> str:
    """Mix ``toward`` into ``colour`` until ``done(colour)``."""
    for _ in range(limit):
        if done(colour):
            break
        colour = mix(colour, toward, step)
    return colour


def _darken(colour: tuple[float, float, float], done, step: float, limit: int) -> str:
    lightness, chroma, hue = colour
    value = unlch(lightness, chroma, hue)
    for _ in range(limit):
        if done(value):
            break
        lightness += step
        value = unlch(lightness, chroma, hue)
    return value


# ---- the palettes tuned by hand ------------------------------------------------
@dataclass(frozen=True)
class Signature:
    card: str      # a calm surface (popups, the pairing book)
    raised: str    # one step up from it
    theme: str     # the theme colour: drop zone, AI block
    step: str      # between the theme colour and the accent
    accent: str    # header, main buttons, first model card
    pale: str      # last model card, header buttons


SIGNATURES: dict[str, Signature] = {
    "bunny_day": Signature("#fdf9ff", "#ede2f5", "#8a67ab", "#c76a98", "#dd2f45", "#ffe6ea"),
    # 2026-12-20 (user): the dark 兔白 theme wears the 葡萄紫 / 酒红 colours.
    "bunny_night": Signature("#34253b", "#47334f", "#7b4c80", "#97406f", "#c74a70", "#fbdfe6"),
    "bunny_ear": Signature("#fffafb", "#fbe6ec", "#e79bb2", "#a06aa8", "#b8365f", "#f3e6f6"),
    "grape_red": Signature("#3b2c4b", "#4d3a61", "#7f5ba3", "#b4527f", "#ff5a68", "#ffe1e4"),
    "old_plum": Signature("#443047", "#5a4260", "#855f93", "#b9606f", "#f47c68", "#ffe6dc"),
    "royal": Signature("#24308f", "#3341ac", "#4c67e6", "#1f9ac0", "#ffe34f", "#fff6c9"),
    "emerald": Signature("#14392f", "#1d4c40", "#2c7d68", "#b97a4e", "#ebc679", "#fbf0d4"),
    "lavender": Signature("#3b3650", "#4d4768", "#7a6db0", "#a774bd", "#d3b0f5", "#f1e6fd"),
    "crimson": Signature("#43161f", "#5a212c", "#96303f", "#c9563a", "#ff5450", "#ffe3d8"),
    "peacock": Signature("#0d3f51", "#165367", "#1f7d92", "#d4725a", "#ffb14a", "#ffeccd"),
    "taro": Signature("#4a3f86", "#5c509c", "#8272c4", "#c77fb0", "#f7dc8a", "#fff4d2"),
    "sakura": Signature("#fff7f9", "#fbe3ea", "#eb9db6", "#d9774f", "#c01f58", "#ffe9de"),
    "vermilion": Signature("#fffaf5", "#f7e8dc", "#dfa67e", "#d9663c", "#cf2a1c", "#ffe7d6"),
    "mint": Signature("#f6fffb", "#d9f1e7", "#6fbfa2", "#e0a350", "#c8452a", "#fff0da"),
    "sky": Signature("#f7fbff", "#dcebfb", "#86b5ea", "#6b8be0", "#1d4fd0", "#e6e9ff"),
    "lemon": Signature("#fffdf2", "#f8efc4", "#ecd271", "#8f86c9", "#3d36a8", "#ece9fb"),
    "matcha": Signature("#fbfdf3", "#e6efd2", "#a3bd75", "#c08a5a", "#8e2539", "#f8e8de"),
}
# 2026-12-20 (user, round 9): near-white frames stand out on a pale page. Green and warm pages put an
# oat colour between the ground and the red; the other pale pages keep every frame in their own colour.
OAT_FRAMES = frozenset({"matcha", "mint", "warm", "vermilion"})


def _signature(theme: ThemeDefinition) -> Signature:
    if theme.key in SIGNATURES:
        return SIGNATURES[theme.key]
    light = theme.is_light
    _, chroma, hue = lch(theme.app_background if light else theme.surface_elevated)
    chroma = min(max(chroma * 1.5, 0.012), 0.1)
    colour = unlch(0.76, min(chroma * 1.5, 0.1), hue) if light else unlch(0.52, chroma * 1.25, hue)
    raised = mix(theme.surface, unlch(0.86, chroma, hue), 0.55) if light else theme.surface_elevated
    return Signature(theme.surface, raised, colour, _between(colour, theme.accent, 0.68 if light else 0.56),
                     theme.accent, mix(WHITE, theme.accent, 0.14))


# ---- what the page uses ----------------------------------------------------------
@dataclass(frozen=True)
class Face:
    """Something pressable: its face, what is written on it and its side."""
    face: str
    ink: str
    side: str
    icon: str = ""


@dataclass(frozen=True)
class Plate:
    """A flat frame: ground, fine line, the cells on it, quiet text and links on it."""
    ground: str
    line: str
    cell: str
    soft: str
    link: str
    cell_soft: str


@dataclass(frozen=True)
class HomeColours:
    light: bool
    window: str
    ink: str            # text on the window and on every calm surface
    ink_window: str     # quiet text straight on the window
    card: str           # popups and the pairing book
    raised: str
    ink_soft: str       # quiet text on ``raised``
    accent_text: str    # the accent as text on ``card``
    line: str
    header: str
    header_ink: str
    nav: Face           # the header's buttons
    ask: Face           # 问问兔白
    main: Face          # 选择素材, 开始生成字幕, 连接 AI
    theme: str          # drop zone and AI block
    theme_ink: str
    theme_line: str
    enter: Face         # 进入字幕工作台
    link: Face          # 链接下载
    ai: Face            # AI 设置
    ai_ring: str        # keeps 连接 AI apart from the theme colour ("" = not needed)
    ready: str          # 已连接 on ``pale``
    problem: str        # 未连接 / 测试没通过 on ``pale``
    first: tuple[str, str]      # the three model cards: ground, ink
    second: tuple[str, str]
    third: tuple[str, str]
    third_line: str             # a line round the pale card on a pale page ("" = none)
    pale: str
    pale_ink: str
    pale_soft: str
    pale_accent: str
    chosen: Face        # the chosen language, glossary, output
    chosen_soft: str    # the second line on it
    work: Plate         # 字幕工作台 and 推荐搭配
    calm: Plate         # 内容与术语, 字幕语言与输出, the bottom bar
    script: Face        # 匹配文稿
    pill: Face          # 高级设置


def _colours(theme: ThemeDefinition) -> HomeColours:
    light, signature = theme.is_light, _signature(theme)
    window, pale = theme.app_background, signature.pale
    card, raised = signature.card, signature.raised
    dark = theme.text if light else mix(window, BLACK, 0.42)
    away = dark if light else WHITE          # where a colour goes to read better on this theme

    def ink_on(colour: str) -> str:
        on_white = contrast_ratio(colour, WHITE)
        return WHITE if on_white >= 3.3 or on_white >= contrast_ratio(colour, dark) else dark

    def firm(colour: str, ink: str | None = None) -> str:
        """The colour, moved in lightness until its ink reads on it."""
        ink = ink or ink_on(colour)
        return _darken(lch(colour), lambda value: contrast_ratio(value, ink) >= READABLE,
                       -0.008 if ink == WHITE else 0.008, 60)

    def read(colour: str, ground: str, toward: str, step: float = 0.08, limit: int = 24) -> str:
        return _move(colour, toward, lambda value: contrast_ratio(value, ground) >= READABLE, step, limit)

    pure = signature.accent
    base = firm(signature.theme)
    middle = firm(signature.step)
    accent = firm(pure)
    base_ink, middle_ink, accent_ink = ink_on(base), ink_on(middle), ink_on(accent)
    pale_ink = mix(dark, BLACK, 0.1)
    ink = theme.text
    soft = mix(ink, raised, 0.26)
    for _ in range(20):
        if contrast_ratio(soft, raised) >= READABLE:
            break
        soft = mix(soft, ink, 0.12)
    accent_text = read(pure, card, dark if hex_luminance(card) > 0.35 else WHITE)
    pale_accent = read(pure, pale, dark if hex_luminance(pale) > 0.35 else WHITE)

    # The three model cards: the accent, half way, pale.
    here, there, end = lch(pure), lch(signature.step), lch(pale)
    far = abs(_turn(there[2], here[2])) > 48
    lead = firm(unlch(here[0], here[1] * 0.9, here[2]) if far else mix(pure, signature.step, 0.2), accent_ink)
    turn = 0.0 if here[1] < 0.03 else _turn(here[2], end[2])
    near, start = end[0] - here[0] < 0.13, here
    if near:                                  # a very light accent: begin lower, so there is a step
        drawn = lch(accent)
        start = (end[0] - 0.16 if drawn[1] < 0.03 else min(drawn[0], end[0] - 0.1), drawn[1],
                 drawn[2] - (0 if drawn[1] < 0.03 else 9))
    half = unlch(start[0] + (end[0] - start[0]) * 0.54, (start[1] + (end[1] - start[1]) * 0.5) * 1.04,
                 start[2] + turn * 0.35)
    half_ink = ink_on(half)
    first = (unlch(*start), ink_on(unlch(*start))) if near else (lead, accent_ink)
    second = (firm(half, half_ink), half_ink)
    chosen, chosen_ink = second if light else (pale, pale_ink)

    # AI 设置 must stand out on the theme colour: pale where that is clear, else a deep shade of it.
    def deep() -> str:
        lightness, chroma, hue = lch(base)
        value = base
        for _ in range(70):
            if contrast_ratio(value, base) >= 3.2 and contrast_ratio(value, WHITE) >= 5:
                break
            lightness -= 0.01
            value = unlch(lightness, max(chroma, 0.07), hue)
        return value
    pale_stands_out = contrast_ratio(pale, base) >= 2.4
    ai_face = pale if pale_stands_out else deep()

    def side(colour: str, drop: float = 0.13) -> str:
        """The side of a button: its own colour, deeper; a nearly black face gets a lighter one."""
        lightness, chroma, hue = lch(colour)
        return unlch(lightness + 0.17, chroma, hue) if lightness < 0.3 else unlch(lightness - drop, chroma * 1.02, hue)

    # The plates. Opposite hues mix to mud: then the frame stays with the theme colour.
    tinted = mix(card, pure, 0.035 if light else 0.13)
    if not light and lch(card)[1] > 0.05 and lch(tinted)[1] < lch(card)[1] * 0.8:
        tinted = mix(card, base, 0.2)
    themed = mix(card, base, 0.09 if light else 0.34)

    def plate(ground: str, hue_from: str) -> Plate:
        cell = mix(ground, hue_from, 0.15) if light else mix(ground, WHITE, 0.09)
        if light:
            _, chroma, hue = lch(hue_from)
            lightness, line = lch(window)[0], window
            for _ in range(70):
                if contrast_ratio(line, window) >= 1.6:
                    break
                lightness -= 0.01
                line = unlch(lightness, min(chroma, 0.11), hue)
        else:
            line = _move(mix(ground, WHITE, 0.1), away, lambda value: contrast_ratio(value, window) >= 1.9, 0.03)
        return on_plate(ground, line, cell)

    def on_plate(ground: str, line: str, cell: str, step: float = 0.04) -> Plate:
        return Plate(ground, line, cell, read(soft, ground, away, step, 60), read(accent_text, ground, away, step, 60),
                     read(soft, cell, away, step, 60))

    work, calm = plate(tinted, pure), plate(themed, base)
    script_side, pill_side = side(calm.cell, 0.13 if light else 0.12), side(calm.ground, 0.13 if light else 0.11)
    if light and theme.key in OAT_FRAMES:
        work = calm = oat = _oat_plate(window, pure, on_plate)
        lightness, chroma, hue = lch(oat.cell)
        script_side = unlch(lightness - 0.13, chroma + 0.01, hue)
        lightness, chroma, hue = lch(oat.ground)
        pill_side = unlch(lightness - 0.13, chroma + 0.02, hue)
    elif light:
        work = calm

    amount, nav_side = 0.42, mix(pale, pale_accent, 0.42)
    while contrast_ratio(nav_side, accent) < 1.2 and amount + 0.04 < 0.95 + 0.04:
        amount += 0.04
        nav_side = mix(pale, pale_accent, amount)
    link_face = mix(base, BLACK, 0.2) if contrast_ratio(base_ink, WHITE) < 1.5 else mix(base, WHITE, 0.4)
    ai_side = side(ai_face, 0.2 if lch(ai_face)[0] > 0.85 else 0.13)
    if light and lch(ai_face)[0] > 0.85:
        ai_side = mix(pale, pale_accent, 0.42)

    def status(lightness: float, chroma: float, hue: float) -> str:
        return _darken((lightness, chroma, hue), lambda value: contrast_ratio(value, pale) >= READABLE, -0.01, 40)
    return HomeColours(
        light=light, window=window, ink=ink, ink_window=read(soft, window, away), card=card, raised=raised,
        ink_soft=soft, accent_text=accent_text, line=mix(card, ink, 0.12),
        header=accent, header_ink=accent_ink,
        nav=Face(pale, pale_ink, nav_side, pale_accent),
        ask=Face(window, ink, side(window, 0.16 if light else 0.1)),
        main=Face(accent, accent_ink, side(accent), accent_ink),
        theme=base, theme_ink=base_ink, theme_line=side(base, 0.07) if light else mix(base, WHITE, 0.2),
        enter=Face(middle, middle_ink, side(middle), middle_ink),
        link=Face(link_face, base_ink, side(link_face, 0.12), base_ink),
        ai=Face(ai_face, pale_ink if pale_stands_out else WHITE, ai_side, pale_accent if pale_stands_out else WHITE),
        ai_ring="" if contrast_ratio(accent, base) >= 1.5 else ai_face,
        ready=status(0.56, 0.15, 152), problem=status(0.55, 0.17, 35),
        first=first, second=second, third=(pale, pale_ink), third_line=mix(pale, second[0], 0.55) if light else "",
        pale=pale, pale_ink=pale_ink, pale_soft=mix(dark, pale, 0.28), pale_accent=pale_accent,
        chosen=Face(chosen, chosen_ink, side(chosen, 0.15) if light else mix(pale, pale_accent, 0.42)),
        chosen_soft=chosen_ink if light else mix(dark, pale, 0.28),
        work=work, calm=calm,
        script=Face(calm.cell, ink, script_side, ink), pill=Face(calm.ground, ink, pill_side, ink),
    )


def _oat_plate(window: str, accent: str, on_plate) -> Plate:
    """An oat ground between the page and the accent: the greener the page the yellower, the pinker the warmer."""
    lightness, chroma, hue = lch(window)
    if chroma < 0.012:
        oat = 84
    elif abs(_turn(130, hue)) < 60:
        oat = 88
    elif abs(_turn(0, hue)) < 55:
        oat = 78
    else:
        oat = 82 if abs(_turn(60, hue)) < 25 else 84
    level, tint = (0.947, 0.030) if lightness > 0.945 else (0.935, 0.040)
    step = level - 0.1
    line = unlch(step, 0.062, oat)
    step -= 0.01
    while contrast_ratio(line, window) < 1.5 and step > 0.4:
        line = unlch(step, 0.062, oat)
        step -= 0.01
    return on_plate(unlch(level, tint, oat), line, unlch(level - 0.045, tint + 0.012, oat))


def _plain(theme: ThemeDefinition) -> HomeColours:
    """主题装饰「无」: the same page in the theme's own surfaces; the accent stays on what matters."""
    full, light = _colours(theme), theme.is_light

    def wash(amount: float, over: str = theme.accent, ground: str = theme.surface) -> str:
        """A tint of the accent, held back until the text reads on it."""
        return _move(mix(ground, over, amount), ground, lambda value: contrast_ratio(theme.text, value) >= READABLE, 0.1)

    def side(face: str) -> str:
        lightness, chroma, hue = lch(face)
        return unlch(lightness + 0.17, chroma, hue) if lightness < 0.3 else unlch(lightness - 0.1, chroma, hue)
    cell, well = (wash(0.07), wash(0.05)) if light else (theme.surface_elevated, wash(0.05, theme.text))
    frame = Plate(theme.surface, theme.border, cell, theme.text_secondary, theme.accent_text, theme.text_secondary)
    quiet = mix(theme.shell, theme.text, 0.07 if light else 0.09)
    accent = Face(theme.accent, theme.text_on_accent, side(theme.accent), theme.text_on_accent)
    chosen = wash(0.2 if light else 0.3, ground=theme.surface_elevated)
    return HomeColours(
        light=light, window=theme.app_background, ink=theme.text, ink_window=theme.text_secondary, card=theme.surface,
        raised=theme.surface_elevated, ink_soft=theme.text_secondary, accent_text=theme.accent_text, line=theme.border,
        header=theme.shell, header_ink=theme.text, nav=Face(quiet, theme.text, side(quiet), theme.accent_text),
        ask=accent, main=accent, theme=theme.surface, theme_ink=theme.text, theme_line=theme.border,
        enter=Face(cell, theme.text, side(cell), theme.accent_text), link=Face(cell, theme.text, side(cell), theme.text),
        ai=Face(cell, theme.text, side(cell), theme.accent_text), ai_ring="", ready=full.ready, problem=full.problem,
        first=(wash(0.22 if light else 0.34), theme.text), second=(wash(0.13 if light else 0.2), theme.text),
        third=(well, theme.text), third_line=theme.border, pale=full.pale, pale_ink=full.pale_ink,
        pale_soft=full.pale_soft, pale_accent=full.pale_accent,
        chosen=Face(chosen, theme.text, side(chosen)), chosen_soft=theme.text,
        work=frame, calm=frame, script=Face(cell, theme.text, side(cell), theme.text),
        pill=Face(cell, theme.text, side(cell), theme.text),
    )


@lru_cache(maxsize=96)
def _cached(_tokens: tuple, key: str, decorated: bool) -> HomeColours:
    theme = theme_definition(key)
    return _colours(theme) if decorated else _plain(theme)


def home_colours(theme: ThemeDefinition | None = None, *, decorated: bool | None = None) -> HomeColours:
    """The home page's colours in ``theme`` (the active one by default)."""
    if theme is None or decorated is None:
        from .theme_manager import theme_decorated, theme_key
        theme = theme or theme_definition(theme_key())
        decorated = theme_decorated() if decorated is None else decorated
    if theme.key not in THEMES:
        # A picture's theme that is being worked out right now asks for these (``raised_colour``). Looked up by its key it
        # was worked out again, without an end: a light one could neither be chosen nor be there at the next start (2026-12-23).
        return _colours(theme) if decorated else _plain(theme)
    # The tokens are part of the key: the picture theme keeps its name while its colours change.
    return _cached((theme.app_background, theme.surface, theme.accent, theme.text), theme.key, bool(decorated))


__all__ = ["Face", "HomeColours", "OAT_FRAMES", "Plate", "SIGNATURES", "Signature", "home_colours", "lch", "mix", "unlch"]
