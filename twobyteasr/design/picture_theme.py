"""A theme made from the user's own picture (2026-12-20).

User: 「讓用戶自定義圖片」. The picture gives five colours; one of them leads. Its theme is a normal
``ThemeDefinition`` with the key ``photo-<hash of its choices>``: every cache in the app is keyed by the theme
key, so a changed choice is simply another theme and nothing needs to be thrown away.

The picture itself lies behind the home page, the recognition records and the settings; the workbench stays
plain, so colours in the video are judged on a calm ground and playback costs nothing more. ``glass`` makes a
card see-through there; how far is worked out from the lightest and darkest parts of the picture, so that text
always reads (``READABLE``).

Files: ``<user data>/appearance/picture.json`` and a bounded copy of the picture next to it.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .home_colours import READABLE, lch, mix, unlch
from .ui_theme import THEME_TRAITS, THEMES, ThemeDefinition, ThemeTraits, contrast_ratio

PREFIX = "photo-"
LONG_EDGE = 2560                 # the copy kept for the background
SETS = 3                         # how many groups of colours 「换一组」 goes through
_LABELS = {"zh": "我的图片 / 取色", "zh-Hant": "我的圖片 / 取色", "en": "My picture / Its colours", "ja": "自分の画像 / 抽出色",
           "ko": "내 그림 / 추출 색", "es": "Mi imagen / Sus colores", "de": "Mein Bild / Seine Farben",
           "fr": "Mon image / Ses couleurs", "pt": "Minha imagem / Suas cores", "it": "La mia immagine / I suoi colori",
           "ru": "Моя картинка / Ее цвета"}


@dataclass(frozen=True)
class PictureChoice:
    picture: str                     # file name inside the appearance folder
    colours: tuple[str, ...]         # five, dark to light
    main: int = 3                    # the one that leads
    group: int = 0                   # which group of colours (换一组)
    clarity: int = 72                # 0 blurred .. 100 sharp
    solidity: int = 60               # 0 see-through .. 100 solid cards
    brightness: int = 30             # 0 dark .. 100 light; the theme is a light one from 50
    darkest: str = "#000000"         # of the picture as it is shown (blurred, veiled)
    lightest: str = "#ffffff"

    @property
    def light(self) -> bool:
        return self.brightness >= 50

    @property
    def key(self) -> str:
        text = json.dumps(asdict(self), sort_keys=True)
        return PREFIX + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def is_picture_theme(key: str | None) -> bool:
    return str(key or "").startswith(PREFIX)


# ---- files ---------------------------------------------------------------------
def folder() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / "appearance"


def load() -> PictureChoice | None:
    try:
        raw = json.loads((folder() / "picture.json").read_text("utf-8"))
        choice = PictureChoice(**{name: raw[name] for name in PictureChoice.__dataclass_fields__ if name in raw})
        choice = replace(choice, colours=tuple(choice.colours))
        for value in (*choice.colours, choice.darkest, choice.lightest):
            int(value[1:], 16)
        if len(choice.colours) != 5 or not 0 <= choice.main < 5 or not picture_path(choice).is_file():
            return None
        return choice
    except (OSError, ValueError, TypeError, KeyError):
        return None


def save(choice: PictureChoice) -> None:
    folder().mkdir(parents=True, exist_ok=True)
    target = folder() / "picture.json"
    part = target.with_suffix(".part")
    part.write_text(json.dumps(asdict(choice), ensure_ascii=False, indent=1), "utf-8", newline="\n")
    os.replace(part, target)


def picture_path(choice: PictureChoice) -> Path:
    return folder() / Path(choice.picture).name


def drop_other_pictures(choice: PictureChoice) -> None:
    """Keep only the picture in use; the folder holds nothing but this module's own copies."""
    for path in folder().glob("picture-*.jpg"):
        if path.name != choice.picture:
            path.unlink(missing_ok=True)


# ---- the theme ---------------------------------------------------------------------
def _until(value: str, toward: str, done, step: float = 0.04) -> str:
    start = value
    for index in range(1, round(1 / step) + 1):
        if done(value):
            break
        value = mix(start, toward, min(1.0, index * step))
    return value


def palette(choice: PictureChoice) -> tuple[ThemeDefinition, ThemeTraits]:
    """The 29 tokens, all from the picture's colours; the readability bar is the catalog's."""
    light, amount = choice.light, choice.brightness
    lead = lch(choice.colours[choice.main])
    ground = lch(choice.colours[0] if not light else choice.colours[4])
    hue = ground[2] if ground[1] > 0.02 else lead[2]
    tint = min(ground[1], 0.045 if light else 0.06)
    if light:
        level = 0.90 + (amount - 50) / 50 * 0.06
        window, surface, raised = unlch(level, tint, hue), unlch(0.985, tint * 0.25, hue), "#ffffff"
        text = unlch(0.25, min(tint + 0.02, 0.05), hue)
    else:
        level = 0.16 + amount / 50 * 0.14
        window, surface, raised = (unlch(level + step, tint, hue) for step in (0, 0.06, 0.11))
        text = unlch(0.965, 0.012, hue)

    def ink_on(colour: str) -> str:
        dark = mix(window if not light else text, "#000000", 0.4)
        return "#ffffff" if contrast_ratio("#ffffff", colour) >= contrast_ratio(dark, colour) else dark
    # The leading colour must stand out from the cards and carry its own words.
    lightness = min(lead[0], 0.56) if light else max(lead[0], 0.6)
    accent = unlch(lightness, max(lead[1], 0.07), lead[2])
    for _ in range(60):
        if contrast_ratio(accent, surface) >= 3.4 and contrast_ratio(ink_on(accent), accent) >= READABLE:
            break
        lightness += -0.008 if light else 0.008
        accent = unlch(lightness, max(lead[1], 0.07), lead[2])
    ink = ink_on(accent)
    field = mix(surface, window, 0.55) if light else mix(window, "#000000", 0.12)
    grounds = (surface, raised, window, field)

    def reads(colour: str, *on: str, need: float = READABLE) -> str:
        return _until(colour, text, lambda value: all(contrast_ratio(value, item) >= need for item in on))
    border = _until(mix(surface, accent, 0.16), text, lambda value: contrast_ratio(value, surface) >= 1.25, 0.02)
    good, warn, bad = ("#1d7a45", "#93590a", "#bd2f2a") if light else ("#6fd6a0", "#f2c063", "#ff8f85")
    warn_soft, bad_soft = mix(surface, warn, 0.15), mix(surface, bad, 0.14)
    others = [unlch(min(max(lch(value)[0], 0.4), 0.56) if light else max(lch(value)[0], 0.7), max(lch(value)[1], 0.06), lch(value)[2])
              for index, value in enumerate(choice.colours) if index != choice.main][1:3]
    roles = [reads(value, surface, need=3.2) for value in (accent, *others)]
    muted = reads(mix(text, surface, 0.42), *grounds)
    selected = _until(mix(surface, accent, 0.17 if light else 0.24), text, lambda value: contrast_ratio(value, surface) >= 1.17, 0.03)
    theme = ThemeDefinition(
        key=choice.key, label=_LABELS["en"], labels=dict(_LABELS), app_background=window, surface=surface, surface_elevated=raised,
        panel=mix(window, surface, 0.5), input_surface=field,
        selected=_until(selected, surface, lambda value: contrast_ratio(text, value) >= 6.05, 0.04), timeline=mix(window, surface, 0.25),
        media="#15131a" if light else mix(window, "#000000", 0.6), border=border,
        border_strong=_until(mix(border, accent, 0.2), text, lambda value: min(contrast_ratio(value, surface), contrast_ratio(value, field)) >= 2.3, 0.03),
        text=text, text_secondary=reads(mix(text, surface, 0.2), *grounds, need=6.2), text_muted=muted, accent=accent,
        accent_hover=_until(mix(accent, "#000000" if light else "#ffffff", 0.12), accent, lambda value: contrast_ratio(ink, value) >= READABLE),
        accent_pressed=_until(mix(accent, "#000000", 0.2), accent, lambda value: contrast_ratio(ink, value) >= READABLE),
        accent_soft=_until(mix(surface, accent, 0.12 if light else 0.2), surface, lambda value: contrast_ratio(text, value) >= 6.05),
        success=reads(good, surface), warning=reads(warn, surface, warn_soft), warning_soft=warn_soft, danger=reads(bad, surface, bad_soft),
        danger_soft=bad_soft, shell=mix(surface, window, 0.35) if light else mix(window, "#000000", 0.18), shell_border=border,
        focus=reads(accent, surface, need=3.1), disabled=mix(muted, surface, 0.4))
    if light:                                    # never a white box: the raised ground every light theme uses
        from dataclasses import replace
        from .control_tokens import raised_colour
        raised = _until(raised_colour(theme), surface, lambda value: all(
            contrast_ratio(each, value) >= READABLE for each in (theme.text_muted, theme.text_secondary)))
        theme = replace(theme, surface_elevated=raised)
    names = ("primary", "timeline", "review"), ("studio", "ai", "content")
    return theme, ThemeTraits(collection="photo", text_on_accent=ink, log_text="#ece6ea",
                              role_colors=dict(zip(names[0], roles)), zone_colors=dict(zip(names[1], roles)))


_choices: dict[str, PictureChoice] = {}


def register(choice: PictureChoice) -> str:
    """Make the theme known to the app and return its key. The last few stay: the old one is in use until the app has changed over."""
    key = choice.key
    if key not in _choices:
        theme, traits = palette(choice)
        for old in list(_choices)[:-3]:
            for table in (_choices, THEMES, THEME_TRAITS):
                table.pop(old, None)
        THEMES[key], THEME_TRAITS[key], _choices[key] = theme, traits, choice
    return key


def stored_key() -> str:
    """The theme of the stored picture ("" without one); the first question of a run reads it."""
    choice = load()
    return register(choice) if choice is not None else ""


def ensure(key: str) -> bool:
    return key in THEMES or stored_key() == key


def choice_of(key: str | None) -> PictureChoice | None:
    return _choices.get(str(key or "")) if is_picture_theme(key) and ensure(str(key)) else None


# ---- see-through cards ---------------------------------------------------------------
def veil(choice: PictureChoice) -> tuple[str, float]:
    """What lies over the picture: (colour, strength 0..1). Dark themes darken it, light ones lighten it."""
    theme_ground = palette(choice)[0].app_background if choice.key not in THEMES else THEMES[choice.key].app_background
    return theme_ground, 0.5 - 0.2 * (abs(choice.brightness - 50) / 50 if choice.light else choice.brightness / 50)


def card_alpha(choice: PictureChoice, card: str, ink: str, need: float = READABLE) -> float:
    """How solid a card has to be: the slider's wish, raised until ``ink`` reads over the whole picture."""
    alpha = 0.5 + 0.5 * choice.solidity / 100
    while alpha < 1.0 and min(contrast_ratio(ink, mix(under, card, alpha)) for under in (choice.darkest, choice.lightest)) < need:
        alpha += 0.02
    return min(1.0, alpha)


def glass(key: str, card: str, ink: str) -> str:
    """``card`` as a style-sheet colour: see-through on a picture theme, as it is on every other."""
    choice = choice_of(key)
    if choice is None:
        return card
    red, green, blue = (int(card[index:index + 2], 16) for index in (1, 3, 5))
    return f"rgba({red}, {green}, {blue}, {round(card_alpha(choice, card, ink) * 255)})"


def readable(choice: PictureChoice) -> bool:
    theme, _traits = palette(choice)
    pairs = ((theme.text, theme.surface, 7.0), (theme.text_secondary, theme.surface, READABLE), (theme.text_on_accent, theme.accent, 4.5))
    return all(contrast_ratio(a, b) >= need for a, b, need in pairs)


# ---- the picture -----------------------------------------------------------------------
def pick_colours(rgb, group: int = 0) -> tuple[tuple[str, ...], int]:
    """(five colours dark to light, which one leads) of an ``(n, 3)`` array of 0..255 values.

    The same picture and group always give the same colours. Group 0 follows how much of the picture a colour
    fills, 1 keeps to the vivid half of it, 2 takes the most vivid colour of five steps from dark to light; each
    group also lets another colour lead.
    """
    group %= SETS
    import numpy as np
    points = np.asarray(rgb, dtype=np.float64).reshape(-1, 3)
    cells, counts = np.unique((points // 12).astype(np.int64), axis=0, return_counts=True)
    values = [lch("#" + "".join(f"{min(255, int(c) * 12 + 6):02x}" for c in cell)) for cell in cells]
    light, chroma, hue = (np.array([value[i] for value in values]) for i in range(3))
    lab = np.stack([light, chroma * np.cos(np.radians(hue)), chroma * np.sin(np.radians(hue))], axis=1)
    weight = counts / counts.sum()
    if group == 1 and len(cells) > 12:
        keep = chroma >= np.median(chroma)
        light, chroma, lab, weight = light[keep], chroma[keep], lab[keep], weight[keep]
    if group == 2 and len(cells) > 12:
        edges = np.quantile(light, (0.0, 0.2, 0.4, 0.6, 0.8, 1.0))
        bands = [np.flatnonzero((light >= low) & (light <= high)) for low, high in zip(edges, edges[1:])]
        centres = [lab[band[np.argmax(chroma[band] + 0.02 * weight[band] / weight.max())]] for band in bands]
    else:
        centres = _clusters(lab, weight ** 0.7)
    colours = [unlch(float(a), float(np.hypot(b, c)), float(np.degrees(np.arctan2(c, b))))
               for a, b, c in sorted(centres, key=lambda value: value[0])]
    while len(colours) < 5:                      # a picture of one or two colours
        colours.append(mix(colours[-1], "#ffffff", 0.35))
    vivid = [lch(value)[1] * (0.4 if not 0.3 < lch(value)[0] < 0.9 else 1.0) for value in colours]
    return tuple(colours), sorted(range(5), key=lambda index: -vivid[index])[group]


def _clusters(lab, weight):
    """Five centres: the heaviest cell, then always the one farthest from those taken, then settled (k-means)."""
    import numpy as np
    space = lab * np.array([1.0, 1.6, 1.6])
    picked = [int(np.argmax(weight))]
    while len(picked) < min(5, len(space)):
        gap = np.min(((space[:, None, :] - space[picked][None, :, :]) ** 2).sum(axis=2), axis=1)
        picked.append(int(np.argmax(gap * weight)))
    centres = space[picked]
    for _ in range(12):
        owner = np.argmin(((space[:, None, :] - centres[None, :, :]) ** 2).sum(axis=2), axis=1)
        centres = np.array([np.average(space[owner == i], axis=0, weights=weight[owner == i]) if (owner == i).any() else centres[i]
                            for i in range(len(centres))])
    return list(centres / np.array([1.0, 1.6, 1.6]))


def take_picture(source: Path) -> PictureChoice:
    """Copy ``source`` (bounded, upright) into the appearance folder and take its colours. ValueError: not a picture."""
    from PySide6.QtCore import QSize, Qt
    from PySide6.QtGui import QImageReader
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > LONG_EDGE:
        reader.setScaledSize(size.scaled(QSize(LONG_EDGE, LONG_EDGE), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString())
    image = _flat(image)
    folder().mkdir(parents=True, exist_ok=True)
    part = folder() / "picture.part"
    if not image.save(str(part), "JPG", 92):
        raise OSError(str(part))
    name = f"picture-{hashlib.sha1(part.read_bytes()).hexdigest()[:10]}.jpg"
    os.replace(part, folder() / name)
    return recoloured(PictureChoice(name, ("#000000",) * 5), 0)


def _flat(image):
    """No transparency: a picture with holes would show the window's own black."""
    from PySide6.QtGui import QColor, QImage, QPainter
    if not image.hasAlphaChannel():
        return image
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor("#ffffff"))
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    return flat


def _pixels(image, edge: int = 160):
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    small = image.scaled(edge, edge, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(small.constBits(), np.uint8, small.bytesPerLine() * small.height()).reshape(small.height(), small.bytesPerLine())
    return rows[:, :small.width() * 3].reshape(-1, 3).copy()


def recoloured(choice: PictureChoice, group: int) -> PictureChoice:
    """「换一组」: other colours of the same picture."""
    from PySide6.QtGui import QImage
    colours, main = pick_colours(_pixels(QImage(str(picture_path(choice)))), group)
    return measured(replace(choice, colours=colours, main=main, group=group % SETS))


def measured(choice: PictureChoice) -> PictureChoice:
    """With the lightest and darkest parts of the picture as it will be shown."""
    import numpy as np
    from PySide6.QtCore import QSize
    pixels = _pixels(backdrop(choice, QSize(480, 300)))
    order = np.argsort(pixels @ np.array([0.2126, 0.7152, 0.0722]))
    ends = [pixels[order[round((len(order) - 1) * part)]] for part in (0.01, 0.99)]
    darkest, lightest = ("#" + "".join(f"{int(c):02x}" for c in value) for value in ends)
    return replace(choice, darkest=darkest, lightest=lightest)


def backdrop(choice: PictureChoice, size):
    """The picture as it lies behind a page of ``size``: filling it, blurred and veiled (a QImage)."""
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    smooth = Qt.TransformationMode.SmoothTransformation
    source = QImage(str(picture_path(choice)))
    out = QImage(size, QImage.Format.Format_RGB32)
    ground, strength = veil(choice)
    out.fill(QColor(ground))
    if source.isNull() or size.isEmpty():
        return out
    filled = source.scaled(size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, smooth)
    filled = filled.copy(QRect(QPoint((filled.width() - size.width()) // 2, (filled.height() - size.height()) // 2), size))
    blur = (100 - choice.clarity) / 100
    if blur > 0.02:                              # shrink and grow again: a soft blur at no cost
        least = max(6, round(max(size.width(), size.height()) / (1 + blur * blur * 90)))
        tiny = filled.scaled(least, least, Qt.AspectRatioMode.KeepAspectRatio, smooth)
        while tiny.width() * 2 < size.width():
            tiny = tiny.scaled(tiny.width() * 2, tiny.height() * 2, Qt.AspectRatioMode.IgnoreAspectRatio, smooth)
        filled = tiny.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio, smooth)
    painter = QPainter(out)
    painter.drawImage(0, 0, filled)
    over = QColor(ground)
    over.setAlphaF(strength)
    painter.fillRect(out.rect(), over)
    painter.end()
    return out


__all__ = ["PictureChoice", "backdrop", "card_alpha", "choice_of", "ensure", "glass", "is_picture_theme", "load", "measured", "palette",
           "pick_colours", "picture_path", "readable", "recoloured", "register", "save", "stored_key", "take_picture"]
