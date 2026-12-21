"""The colours of 问问兔白's column (2026-12-21, frame 甲), worked out from the home page's.

One place for the frame and for her drawings: the drawings get the same values as CSS variables, so a card she
draws sits on the page like the rest of it. Nothing here knows a theme by name. No Qt.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from .home_colours import READABLE, WHITE, BLACK, Face, HomeColours, _move, home_colours, lch, mix, unlch
from .ui_theme import contrast_ratio


@dataclass(frozen=True)
class ChatColours:
    light: bool
    frame: str          # the thick picture frame, her side of the header
    frame_ink: str
    frame_side: str
    hair: str           # the fine line inside the frame
    pill: Face          # 新对话, 以前的 ... on the frame
    sheet: str          # the page her answers are written on
    ink: str
    soft: str
    link: str           # accent-coloured words on ``sheet`` and ``cell``
    cell: str           # cards and quiet buttons
    cell_side: str
    accent: Face        # the button that matters
    rose: Face          # the first of her suggestions, the chosen thing
    me: str             # the user's own words
    me_ink: str
    done: str           # finished steps, ticked boxes
    done_ink: str
    field: str          # where one types
    field_soft: str
    mark: str           # the highlighter
    hot: str            # the one thing a chart is about
    hot_ink: str
    cool: str           # the rest of the chart

    def css(self) -> str:
        """The names ``assets/bunny-draw`` and the drawing guide use."""
        values = {'sheet': self.sheet, 'cell': self.cell, 'cellside': self.cell_side, 'ink': self.ink, 'soft': self.soft,
                  'acc': self.accent.face, 'accside': self.accent.side, 'onacc': self.accent.ink, 'link': self.link,
                  'rose': self.rose.face, 'roseside': self.rose.side, 'onrose': self.rose.ink, 'theme': self.me,
                  'ontheme': self.me_ink, 'deep': self.done, 'ondeep': self.done_ink, 'input': self.field, 'mark': self.mark,
                  'hot': self.hot, 'onhot': self.hot_ink, 'cool': self.cool, 'oncool': _ink_on(self.cool, self.ink if self.light else BLACK), 'grid': mix(self.cell, self.ink, 0.17)}
        return ':root{' + ';'.join(f'--{name}:{value}' for name, value in values.items()) + '}'


def _side(colour: str, drop: float = 0.13) -> str:
    lightness, chroma, hue = lch(colour)
    return unlch(lightness + 0.17, chroma, hue) if lightness < 0.3 else unlch(lightness - drop, chroma * 1.02, hue)


def _ink_on(colour: str, dark: str) -> str:
    return WHITE if contrast_ratio(colour, WHITE) >= contrast_ratio(colour, dark) else dark


def _reads(colour: str, grounds, toward: str, least: float = READABLE) -> str:
    return _move(colour, toward, lambda value: min(contrast_ratio(value, ground) for ground in grounds) >= least, 0.05, 40)


def chat_colours(home: HomeColours | None = None) -> ChatColours:
    return _from(home or home_colours())


@lru_cache(maxsize=4)                                # asked for by every repaint of the column
def _from(home: HomeColours) -> ChatColours:
    light, ink = home.light, home.ink
    away = BLACK if light else WHITE
    dark = ink if light else mix(home.window, BLACK, 0.45)
    sheet, cell = home.work.ground, home.work.cell
    # 主题装饰「无」 has a header as quiet as the page: the frame takes the accent's own tint there.
    framed = home.header == home.main.face
    frame, frame_ink = (home.header, home.header_ink) if framed else home.first
    frame_side = home.main.side if framed else _side(frame, 0.1)
    link = _reads(home.work.link, (sheet, cell), away)
    field = home.raised if light else mix(home.window, sheet, 0.32)
    field = _move(field, home.window, lambda value: contrast_ratio(ink, value) >= 7, 0.2, 5)
    # A chart has one loud colour and one quiet one; the quiet one still has to be seen on the card.
    hot = _reads(home.main.face, (cell,), away, 3.4)
    cool = _move(mix(cell, hot, 0.34), hot, lambda value: contrast_ratio(value, cell) >= 1.45, 0.06, 12)
    done = home.theme if framed else home.main.face
    lightness, chroma, hue = lch(done)
    for _ in range(60):
        if contrast_ratio(done, _ink_on(done, dark)) >= READABLE:
            break
        lightness -= 0.01
        done = unlch(lightness, max(chroma, 0.05), hue)
    # The highlighter is a yellow on light pages (it has to look like one); on dark pages the accent, held back.
    mark = '#f3d27a' if light else mix(sheet, hot, 0.42)
    mark = _move(mark, sheet, lambda value: contrast_ratio(ink, value) >= READABLE, 0.08, 12)
    rose = home.chosen
    me, me_ink = (home.theme, home.theme_ink) if framed else home.second
    return ChatColours(
        light=light, frame=frame, frame_ink=frame_ink, frame_side=frame_side,
        hair=mix(frame, rose.face if light else home.nav.icon, 0.62), pill=home.nav,
        sheet=sheet, ink=ink, soft=_reads(home.work.soft, (sheet, cell), away), link=link, cell=cell, cell_side=home.script.side,
        accent=home.main, rose=rose, me=me, me_ink=me_ink, done=done, done_ink=_ink_on(done, dark),
        field=field, field_soft=_reads(home.ink_soft, (field,), away),
        mark=mark, hot=hot, hot_ink=_ink_on(hot, dark), cool=cool)


__all__ = ['ChatColours', 'chat_colours']
