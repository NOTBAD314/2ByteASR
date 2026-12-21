"""The launch screen: 「掛在播放頭上」, picked by the user on 2026-12-21.

User (2026-12-21): the animation at start was plain, and only sound did not suit a program that makes
videos and subtitles. Of three drafts (``tmp/splash-glossary-20261221``) they picked this one and asked for
four changes: 兔白 belongs in the lower right corner of the window, not on the title; the captions simply say
that a part is loaded; the pictures are the covers of the user's own projects, the drawn ones only stand in
for a missing cover; captions lie over the pictures, as on the workbench.

The wordmark 「2ByteASR 兔白字幕」 stands over a timeline of three tracks: captions, pictures, sound. The
playhead moves on with the start's stages; what it has passed lights up, and a caption drops in as each stage
completes. 兔白 hangs from it by her key ring and swings after it. At the end (``draw_landing``) the wordmark
flies to Home's title, the timeline shrinks into the cover on the 字幕工作台 card and she jumps to her place in the
corner, where she stays.

Everything is a function of the time since the start (``LaunchScreen.draw(painter, t)``), so the
in-process thread, the helper process (``launch_motion``) and the still picture agree. Text is
drawn from pictures made once in the main process (``Sprites``): the helper process has no
QGuiApplication and so no fonts. Durations and curves come from ``design/motion_tokens.py``; the
waveform's shape is fixed (seeded), so every start looks the same.

No application imports at module level: it runs before the heavy imports.
"""
from __future__ import annotations

import bisect
import json
import math
import os

# The drawing's own coordinates: the window of the approved draft. ``unit_for`` scales them.
FRAME_W, FRAME_H = 1640, 912
UNIT_MAX = 1.5
MIDDLE_SHARE = 0.47                    # a little above the middle, where the eye expects it
WORDMARK_BASE = 148
WORDMARK_EN_PX, WORDMARK_ZH_PX = 76, 66
WORDMARK_GAP = 23
CARD_X, CARD_Y, CARD_W, CARD_H = 330, 206, 980, 322
CARD_RADIUS = 26
TRACK_X, TRACK_W = CARD_X + 78, CARD_W - 98
CAPTIONS = (CARD_Y + 42, 54)           # (top, height) of each track
PICTURES = (CARD_Y + 108, 104)
SOUND = (CARD_Y + 224, 78)
CLIPS = ((0.0, .19), (.2, .4), (.41, .58), (.59, .8), (.81, 1.0))
STAND_IN = (0, 1, 3, 2, 0)             # launch_art.scene for a clip without a cover
WAVE_BARS = 92
IDLE_HEIGHT, IDLE_SWAY = 0.17, 0.05    # bars the playhead has not reached breathe softly
SWAY_PERIOD_S = 2.4
HOOK_Y = CARD_Y + CARD_H + 24          # the playhead's lower end
BUNNY_HEIGHT = 250
STATUS_Y = 833                         # top of the stage text
STATUS_HEIGHT = 34
STATUS_PX, CUE_PX = 25, 21
CARD_DELAY_MS = 80                     # the timeline comes in a little after the wordmark
TABLE_STEP_S = 0.01                    # the progress table used to find when a place was passed
HANG_S = 4.0                           # her swing is worked out this long past the last stage; idle after

STAGE_TEXT = {
    'zh': ('正在读取设置', '正在载入界面', '正在建立首页', '准备好了'),
    'zh-Hant': ('正在讀取設定', '正在載入介面', '正在建立首頁', '準備好了'),
    'ja': ('設定を読み込み中', '画面を準備中', 'ホームを作成中', '準備できました'),
    'en': ('Reading settings', 'Loading the interface', 'Building Home', 'Ready'),
}
CUE_TEXT = {
    'zh': ('设置加载完', '界面加载完', '首页加载完'),
    'zh-Hant': ('設定載入完', '介面載入完', '首頁載入完'),
    'ja': ('設定 完了', '画面 完了', 'ホーム 完了'),
    'en': ('Settings loaded', 'Interface loaded', 'Home loaded'),
}
WORDMARK = ('2ByteASR', '兔白字幕')


def language_key(language) -> str:
    text = str(language or 'zh')
    if text.startswith('zh'):
        return 'zh-Hant' if ('Hant' in text or text.endswith(('TW', 'HK', 'MO'))) else 'zh'
    return text if text in STAGE_TEXT else 'en'


def palette(theme_key, decorated: bool = True) -> dict:
    """Home's colours in this theme, by their job on the launch screen."""
    try:
        from ..design.home_colours import home_colours, mix
        from ..design.ui_theme import theme_definition
        home = home_colours(theme_definition(str(theme_key or '')), decorated=bool(decorated))
        dark = '#000000'
        return dict(background=home.window, card=home.calm.ground, border=home.calm.line, cell=home.calm.cell,
                    idle=mix(home.calm.cell, home.ink, .16), text=home.ink, muted=home.ink_window,
                    accent=home.main.face, accent_ink=home.main.ink,
                    wordmark=home.accent_text if home.light else home.second[0],
                    pale=home.pale, theme=home.theme, rose=home.second[0], first=home.first[0],
                    deep=mix(home.theme, dark, .42), dusk=mix(home.first[0], dark, .3))
    except Exception:  # noqa: BLE001
        return dict(background='#211826', card='#4c3252', border='#5e4763', cell='#5c4462', idle='#74607a',
                    text='#fff1f6', muted='#cfc0cb', accent='#c4476e', accent_ink='#ffffff', wordmark='#eb99ae',
                    pale='#fbdfe6', theme='#7b4c80', rose='#eb99ae', first='#bd4870', deep='#472c4a', dusk='#84324e')


def waveform() -> list:
    """Speech-like bar heights (0..1), the same at every start."""
    seed, heights = 7, []
    for index in range(WAVE_BARS):
        seed = (seed * 9301 + 49297) % 233280
        envelope = 0.35 + 0.65 * abs(math.sin(index / 8.5) * math.sin(index / 3.3 + 1))
        heights.append(0.16 + 0.84 * envelope * (0.55 + 0.45 * seed / 233280))
    return heights


def _settle(spring, ms: float) -> float:
    """A critically damped spring from 0 to 1, ``ms`` after it started."""
    if ms <= 0:
        return 0.0
    omega = 2 * math.pi / spring.response
    t = ms / 1000
    return 1.0 - (1.0 + omega * t) * math.exp(-omega * t)


def _share(value: float) -> float:
    return max(0.0, min(1.0, value))


# ---------------------------------------------------------------------------- text as pictures
class Sprites:
    """Every text the screen shows, drawn once into one picture (``atlas``) at the screen's scale.

    ``items``: name -> (x, y, width, height) in the atlas's device pixels, plus the logical
    advance used to place glyphs one after another."""

    def __init__(self, atlas, items: dict, scale: float):
        self.atlas = atlas
        self.items = items
        self.scale = float(scale) or 1.0

    @classmethod
    def build(cls, colors: dict, language, scale: float, font_family: str | None = None):
        """Main process, with a QGuiApplication (fonts)."""
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter
        key = language_key(language)
        family = font_family or _loading_family()
        entries = []                                           # (name, text, px, colour)
        for index, char in enumerate(WORDMARK[0]):
            entries.append((f'en{index}', char, WORDMARK_EN_PX, colors['text']))
        for index, char in enumerate(WORDMARK[1]):
            entries.append((f'zh{index}', char, WORDMARK_ZH_PX, colors['wordmark']))
        for index, text in enumerate(STAGE_TEXT[key]):
            entries.append((f'stage{index}', text + ('…' if index < 3 else ''), STATUS_PX, colors['muted']))
        for index, text in enumerate(CUE_TEXT[key]):
            entries.append((f'cue{index}', text, CUE_PX, colors['accent_ink']))
        for char in '0123456789%':
            entries.append((f'digit{char}', char, STATUS_PX, colors['muted']))
        prepared, y, widest = [], 0, 1
        for name, text, px, colour in entries:
            font = QFont(family) if family else QFont()
            font.setPixelSize(px)
            metrics = QFontMetricsF(font)
            advance = metrics.horizontalAdvance(text)
            pad = 2.0
            width, height = advance + 2 * pad, metrics.height()
            w, h = math.ceil(width * scale) + 1, math.ceil(height * scale) + 1
            prepared.append((name, text, font, colour, pad, metrics.ascent(), advance, width, height, y, w, h))
            y += h + 8                                  # apart, so scaled copies never pick up a neighbour
            widest = max(widest, w)
        atlas = QImage(widest, max(1, y), QImage.Format.Format_ARGB32_Premultiplied)
        atlas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(atlas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        items = {}
        for name, text, font, colour, pad, ascent, advance, width, height, top, w, h in prepared:
            painter.save()
            painter.translate(0, top)
            painter.scale(scale, scale)
            painter.setFont(font)
            painter.setPen(QColor(colour))
            painter.drawText(QPointF(pad, ascent), text)
            painter.restore()
            items[name] = (0, top, w, h, advance, pad, width, height, ascent)
        painter.end()
        return cls(atlas, items, scale)

    def save(self, folder: str) -> str:
        path = os.path.join(folder, 'sprites.png')
        self.atlas.save(path, 'PNG')
        with open(os.path.join(folder, 'sprites.json'), 'w', encoding='utf-8') as handle:
            json.dump(dict(items=self.items, scale=self.scale), handle)
        return path

    @classmethod
    def load(cls, folder: str):
        from PySide6.QtGui import QImage
        atlas = QImage(os.path.join(folder, 'sprites.png')).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        with open(os.path.join(folder, 'sprites.json'), encoding='utf-8') as handle:
            data = json.load(handle)
        return cls(atlas, {name: tuple(value) for name, value in data['items'].items()}, data['scale'])

    def size(self, name: str):
        """(advance, logical width, logical height, pad) of ``name``."""
        advance, pad, width, height = self.items[name][4:8]
        return advance, width, height, pad

    def ascent(self, name: str) -> float:
        return self.items[name][8]

    def draw(self, painter, name: str, x: float, y: float, scale: float = 1.0) -> None:
        """``name`` with its text's left edge at ``x`` and its top at ``y`` (logical)."""
        from PySide6.QtCore import QRectF
        sx, sy, w, h, _advance, pad = self.items[name][:6]
        target = QRectF(x - pad * scale, y, w / self.scale * scale, h / self.scale * scale)
        painter.drawImage(target, self.atlas, QRectF(sx, sy, w, h))


def _back(k: float) -> float:
    """0..1 with a small overshoot: something put down with a little swing."""
    k = _share(k) - 1.0
    return 1.0 + 2.7 * k ** 3 + 1.7 * k ** 2


def unit_for(width: float, height: float) -> float:
    """The drawing's scale in a window of ``width`` x ``height`` logical px."""
    return max(0.2, min(UNIT_MAX, float(width) / FRAME_W, float(height) / FRAME_H))


def _loading_family():
    try:
        from ..design.loading_font import loading_font
        return loading_font().family()
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------- the screen
class LaunchScreen:
    """The drawing laid out for a window of ``width`` x ``height`` logical px at ``scale`` device px each.

    ``covers``: pictures of recent projects (``launch_art.covers``), one for each clip; clips without one get
    a drawing. ``bunny``: a ``launch_art.Bunny``, or None (her pictures are missing)."""

    def __init__(self, width: float, height: float, colors: dict, sprites: Sprites, language=None,
                 expected_s: float | None = None, *, scale: float = 1.0, covers=()):
        from PySide6.QtGui import QColor
        from ..design import motion_tokens as tokens
        from . import launch_art
        from .launch_motion import EXPECTED_S, STAGE_AT, progress_at
        self.width, self.height = float(width), float(height)
        self.sprites = sprites
        self.colors = {name: QColor(value) for name, value in colors.items()}
        self.expected_s = float(expected_s or EXPECTED_S)
        self.stage_at = [share * self.expected_s for share in STAGE_AT]
        self.covers = list(covers)[:len(CLIPS)]
        self.unit = unit_for(self.width, self.height)
        self.left = (self.width - FRAME_W * self.unit) / 2
        self.top = (self.height - FRAME_H * self.unit) * MIDDLE_SHARE
        self.page_in = tokens.easing_curve(tokens.PAGE_IN)
        self.page_in_ms = tokens.PAGE_IN.ms
        self.shift = tokens.PAGE_SHIFT_PX
        self.stagger = tokens.STAGGER_MS
        self.small = tokens.SMALL
        self.heights = waveform()
        # The wordmark, centred: one glyph after another on one baseline.
        glyphs, x, spans = [], 0.0, {}
        for prefix, text in (('en', WORDMARK[0]), ('zh', WORDMARK[1])):
            if prefix == 'zh':
                x += WORDMARK_GAP
            begin = x
            for index in range(len(text)):
                name = f'{prefix}{index}'
                glyphs.append((name, x, WORDMARK_BASE - sprites.ascent(name)))
                x += sprites.size(name)[0]
            spans[prefix] = (begin, x - begin)
        start = (FRAME_W - x) / 2
        self.glyphs = [(name, start + gx, gy) for name, gx, gy in glyphs]
        tops = min(gy for _name, _gx, gy in self.glyphs)
        bottoms = max(gy + sprites.size(name)[2] for name, _gx, gy in self.glyphs)
        self.wordmark_rect = (start, tops, x, bottoms - tops)
        self.spans = {prefix: (start + begin, wide) for prefix, (begin, wide) in spans.items()}
        # When the playhead passes each place, from a table of the progress (both drawers agree).
        steps = int((self.stage_at[-1] + HANG_S) / TABLE_STEP_S)
        self._table = [progress_at(i * TABLE_STEP_S, self.expected_s) for i in range(steps)]
        self.bars_at = [self._passed((TRACK_X + 10 + (TRACK_W - 20) * (index + .5) / WAVE_BARS - TRACK_X) / TRACK_W)
                        for index in range(WAVE_BARS)]
        self.clips_at = [self._passed(begin + .004) for begin, _end in CLIPS]
        self._swing = self._hang()
        # A caption for every completed stage, where the playhead was then, never over the one before.
        self.cues, right = [], TRACK_X
        for index in range(3):
            at = self.stage_at[index + 1]
            wide = sprites.size(f'cue{index}')[0] + 34
            x = TRACK_X + progress_at(at, self.expected_s) * TRACK_W - wide * .9
            x = max(right + 6, min(TRACK_X + TRACK_W - wide - 6, x))
            self.cues.append((f'cue{index}', at, x, wide))
            right = x + wide
        # Pictures made for exactly the pixels they fill.
        dense = float(scale) * self.unit
        self.pictures = []
        for index, (begin, end) in enumerate(CLIPS):
            wide, high = round((TRACK_W * (end - begin) - 6) * dense), round((PICTURES[1] - 10) * dense)
            image = (launch_art.filled(self.covers[index], wide, high) if index < len(self.covers)
                     else launch_art.scene(STAND_IN[index], wide, high, colors))
            self.pictures.append(launch_art.rounded(image, 10 * dense))
        self.sheet = self._empty_timeline(dense)
        try:
            # Never smaller than she stands in the corner at the end, however small the window.
            self.bunny = launch_art.Bunny(launch_art.bunny_folder(), max(BUNNY_HEIGHT * dense, 180 * float(scale)))
        except (OSError, ValueError, KeyError):
            self.bunny = None

    def _passed(self, share: float) -> float:
        at = bisect.bisect_left(self._table, share)
        return at * TABLE_STEP_S if at < len(self._table) else math.inf

    def _hang(self) -> list:
        """(angle, speed) of her swing every TABLE_STEP_S: a damped pendulum pushed by the playhead."""
        angle, speed, out = -.42, 0.0, []
        pull = (2 * math.pi / 1.02) ** 2
        parts, step = 4, TABLE_STEP_S / 4
        for index in range(len(self._table)):
            before, now = self._table[max(0, index - 1)], self._table[index]
            after = self._table[min(len(self._table) - 1, index + 1)]
            push = (after - 2 * now + before) / TABLE_STEP_S ** 2 * TRACK_W * .0042
            for _part in range(parts):
                speed += (-pull * math.sin(angle) - 1.9 * speed - push) * step
                angle += speed * step
            out.append((angle, speed))
        return out

    # ------------------------------------------------------------ timing
    def progress(self, t: float) -> float:
        from .launch_motion import progress_at
        return progress_at(t, self.expected_s)

    def stage(self, t: float) -> int:
        return max(0, bisect.bisect_right(self.stage_at, t) - 1)

    def head(self, progress: float) -> float:
        """The playhead's x (design px)."""
        return TRACK_X + TRACK_W * progress

    def _rise(self, ms: float) -> float:
        return self.page_in.valueForProgress(_share(ms / self.page_in_ms))

    def at(self, x: float, y: float) -> tuple[float, float]:
        """A place of the drawing in the window (logical px)."""
        return self.left + x * self.unit, self.top + y * self.unit

    def area(self):
        """The logical rect every frame may change (the wordmark down to the stage text)."""
        from PySide6.QtCore import QRectF
        reach = BUNNY_HEIGHT * .55 if self.bunny is not None else 24
        x0 = min(self.wordmark_rect[0], CARD_X, TRACK_X - reach) - 12
        x1 = max(sum(self.wordmark_rect[::2]), CARD_X + CARD_W, TRACK_X + TRACK_W + reach) + 12
        y0, y1 = self.wordmark_rect[1] - 6, STATUS_Y + STATUS_HEIGHT + self.shift
        left, top = self.at(x0, y0)
        return QRectF(left, top, (x1 - x0) * self.unit, (y1 - y0) * self.unit).intersected(
            QRectF(0, 0, self.width, self.height))

    # ------------------------------------------------------------ drawing
    def _begin(self, painter) -> None:
        from PySide6.QtGui import QPainter
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.translate(self.left, self.top)
        painter.scale(self.unit, self.unit)

    def draw(self, painter, t: float) -> None:
        """The screen at ``t`` s over an already painted background."""
        ms = t * 1000
        painter.save()
        self._begin(painter)
        for index, (name, x, y) in enumerate(self.glyphs):
            k = self._rise(ms - index * self.stagger)
            if k > 0:
                painter.setOpacity(k)
                self.sprites.draw(painter, name, x, y + (1 - k) * self.shift)
        k = self._rise(ms - CARD_DELAY_MS)
        if k > 0:
            progress = self.progress(t)
            painter.setOpacity(k)
            painter.translate(0, (1 - k) * self.shift)
            self._draw_timeline(painter, t, progress, k)
            self._draw_hanging(painter, t, progress)
            self._draw_status(painter, self.stage(t), progress)
        painter.restore()

    def draw_still(self, painter) -> None:
        """The screen without motion: Home being built, she hanging straight down."""
        swing, self._swing = self._swing, [(0.0, 0.0)]
        try:
            self.draw(painter, self.stage_at[-1] - .02)
        finally:
            self._swing = swing

    def _empty_timeline(self, dense: float):
        """The timeline before anything has been passed, as one picture."""
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPen
        from .launch_art import track_sign
        image = QImage(max(1, round(CARD_W * dense)), max(1, round(CARD_H * dense)),
                       QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        colors = self.colors
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(dense, dense)
            painter.translate(-CARD_X, -CARD_Y)
            painter.setPen(QPen(colors['border'], 1.5))
            painter.setBrush(colors['card'])
            painter.drawRoundedRect(QRectF(CARD_X + 1, CARD_Y + 1, CARD_W - 2, CARD_H - 2), CARD_RADIUS, CARD_RADIUS)
            painter.setPen(Qt.PenStyle.NoPen)
            for tick in range(25):
                long = tick % 4 == 0
                painter.fillRect(QRectF(TRACK_X + TRACK_W * tick / 24 - .75, CARD_Y + (16 if long else 21), 1.5,
                                        12 if long else 7), colors['border'])
            painter.setBrush(colors['cell'])
            for (y, high), sign in ((CAPTIONS, 'caption'), (PICTURES, 'picture'), (SOUND, 'sound')):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(colors['cell'])
                painter.drawRoundedRect(QRectF(TRACK_X, y, TRACK_W, high), 13, 13)
                track_sign(painter, sign, CARD_X + 41, y + high / 2, colors['wordmark'], colors['card'])
            waiting = QColor(colors['idle'])
            waiting.setAlphaF(.45)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(waiting)
            for begin, end in CLIPS:
                painter.drawRoundedRect(QRectF(TRACK_X + TRACK_W * begin + 3, PICTURES[0] + 5,
                                               TRACK_W * (end - begin) - 6, PICTURES[1] - 10), 10, 10)
        return image

    def _draw_timeline(self, painter, t: float, progress: float, opacity: float) -> None:
        from PySide6.QtCore import QPointF, QRectF, Qt
        from PySide6.QtGui import QPen, QPolygonF
        colors, head = self.colors, self.head(progress)
        painter.drawImage(QRectF(CARD_X, CARD_Y, CARD_W, CARD_H), self.sheet)
        # Pictures: each jumps up as the playhead reaches it and is uncovered by it.
        y, high = PICTURES
        for (begin, end), at, picture in zip(CLIPS, self.clips_at, self.pictures):
            left = self.head(begin) + 3
            since = t - at if t >= at else (1.0 if progress > begin + .004 else -1.0)
            if since < 0 or head <= left:
                continue
            painter.save()
            painter.setOpacity(opacity * _share(since / .12))
            painter.setClipRect(QRectF(left - 2, y - 16, head - left + 2, high + 34))
            painter.drawImage(QRectF(left, y + 5 + (1 - _back(since / .34)) * 22, TRACK_W * (end - begin) - 6, high - 10), picture)
            painter.restore()
        # Sound: lit and grown where the playhead has passed, breathing ahead of it.
        painter.setPen(Qt.PenStyle.NoPen)
        y, high = SOUND
        middle, step = y + high / 2, (TRACK_W - 20) / WAVE_BARS
        for index, (full, at) in enumerate(zip(self.heights, self.bars_at)):
            share = IDLE_HEIGHT + IDLE_SWAY * math.sin(t * 2 * math.pi / SWAY_PERIOD_S + index * .7)
            x = TRACK_X + 10 + step * (index + .5)
            since = t - at if t >= at else (1.0 if x <= head else -1.0)
            if since >= 0:
                share += (full - share) * _settle(self.small, since * 1000)
            tall = max(5.0, share * (high - 16))
            painter.setBrush(colors['accent' if since >= 0 else 'idle'])
            painter.drawRoundedRect(QRectF(x - 2.6, middle - tall / 2, 5.2, tall), 2.6, 2.6)
        # Captions drop in as the stages complete.
        y, high = CAPTIONS
        painter.setBrush(colors['accent'])
        for name, at, x, wide in self.cues:
            since = (t - at) / .36
            if since <= 0:
                continue
            top = y + 7 - (1 - _back(since)) * 26
            painter.setOpacity(opacity * _share(since * 3))
            painter.drawRoundedRect(QRectF(x, top, wide, high - 14), 11, 11)
            advance, _w, tall, _pad = self.sprites.size(name)
            self.sprites.draw(painter, name, x + (wide - advance) / 2, top + (high - 14 - tall) / 2)
        # The playhead.
        painter.setOpacity(opacity)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colors['accent'])
        painter.drawRect(QRectF(head - 1.5, CARD_Y + 20, 3, HOOK_Y - CARD_Y - 20))
        painter.setPen(QPen(colors['accent'], 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPolygon(QPolygonF([QPointF(head + dx, CARD_Y + dy) for dx, dy in
                                       ((-12, 4), (12, 4), (12, 19), (0, 33), (-12, 19))]))
        painter.setPen(Qt.PenStyle.NoPen)

    def _pose(self, t: float) -> tuple[float, float]:
        """(angle, ears) of her swing at ``t``; a slow small sway once she has come to rest."""
        place = max(0.0, min(len(self._swing) - 1, t / TABLE_STEP_S))
        index = min(int(place), max(0, len(self._swing) - 2))
        (angle, speed), after = self._swing[index], self._swing[min(index + 1, len(self._swing) - 1)]
        angle += (after[0] - angle) * (place - index)        # between two steps: an even swing at 60 frames a second
        speed += (after[1] - speed) * (place - index)
        slow = _share((t - 1.2) / 1.5)
        angle += .045 * slow * math.sin(t * 2 * math.pi / 2.9)
        speed += .10 * slow * math.cos(t * 2 * math.pi / 2.9)
        return angle, -speed * .42

    def _draw_hanging(self, painter, t: float, progress: float) -> None:
        from PySide6.QtCore import QPointF, Qt
        head = self.head(progress)
        if self.bunny is not None:
            from .launch_art import HOOK
            angle, ears = self._pose(t)
            since = t - self.stage_at[self.stage(t)]
            self.bunny.draw(painter, head, HOOK_Y, BUNNY_HEIGHT, hold=HOOK, angle=angle, ears=ears,
                            blink=t % 1.7 > 1.55, mouth=self.stage(t) > 0 and since < .16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.colors['accent'])
        painter.drawEllipse(QPointF(head, HOOK_Y), 6, 6)

    def _draw_status(self, painter, stage: int, progress: float) -> None:
        names = [f'stage{stage}'] + [f'digit{char}' for char in f'{round(progress * 100)}%']
        widths = [self.sprites.size(name)[0] for name in names]
        x = (FRAME_W - sum(widths) - 20) / 2
        for name, wide in zip(names, widths):
            self.sprites.draw(painter, name, x, STATUS_Y)
            x += wide + (20 if name == names[0] else 0)

    # ------------------------------------------------------------ the end
    def landing_ms(self) -> int:
        from ..design import motion_tokens as tokens
        return tokens.LAUNCH_LAND.ms + tokens.LAUNCH_SETTLE_MS

    def _without_title(self, picture, at, targets: dict):
        """Home's picture without the words the wordmark is flying to: a half is painted over in the colour
        of its ground where that is one colour."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPainter
        ratio = float(picture.devicePixelRatio()) or 1.0
        bare = picture.copy()
        bare.setDevicePixelRatio(1.0)
        with QPainter(bare) as painter:
            for prefix in ('en', 'zh'):
                if prefix not in targets:
                    continue
                x, y, wide, high = targets[prefix]
                box = QRect(round((x - at[0]) * ratio), round((y - at[1]) * ratio), round(wide * ratio) + 1,
                            round(high * ratio)).intersected(bare.rect())
                if box.isEmpty():
                    continue
                grounds = [bare.pixelColor(point) for point in (box.topLeft(), box.topRight(), box.bottomLeft(), box.bottomRight())]
                if max(abs(getattr(one, part)() - getattr(grounds[0], part)()) for one in grounds
                       for part in ('red', 'green', 'blue')) <= 6:
                    painter.fillRect(box, grounds[0])
        bare.setDevicePixelRatio(ratio)
        return bare

    def draw_landing(self, painter, ms: float, picture, at, targets: dict, t: float) -> None:
        """The end: Home (``picture``, the real window as it has just painted, its top left at ``at``) comes
        in under the screen; each half of the wordmark flies onto its own label in Home's header (``targets``
        'en' / 'zh'), the timeline shrinks into the cover on the 字幕工作台 card ('card') and 兔白 jumps to her
        place in the corner ('bunny'); logical rects, the last two may be missing. The last frame is Home's
        picture with her standing on it, as the real window shows her from then on."""
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QPainter
        from ..design import motion_tokens as tokens
        land = tokens.LAUNCH_LAND.ms
        moved = tokens.easing_curve(tokens.LAUNCH_LAND).valueForProgress(_share(ms / land))
        shown = tokens.easing_curve(tokens.LAUNCH_HANDOFF).valueForProgress(_share((ms / land - .2) / .55))
        settled = _share((ms - land) / tokens.LAUNCH_SETTLE_MS)
        if getattr(self, '_bare_of', None) is not picture:
            self._bare_of, self._bare = picture, self._without_title(picture, at, targets)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.fillRect(QRectF(0, 0, self.width, self.height), self.colors['background'])
        if shown > 0:
            painter.setOpacity(shown)
            painter.drawImage(QPointF(*at), self._bare)
        now = t + ms / 1000
        progress = self.progress(t)
        progress += (1 - progress) * self._rise(ms * 1.6)
        self._land_timeline(painter, now, progress, moved, 1 - _share((ms / land - .55) / .35), targets.get('card'))
        quiet = 1 - _share(ms / land * 3)
        if quiet > 0:
            painter.save()
            self._begin(painter)
            painter.setOpacity(quiet)
            self._draw_status(painter, len(self.stage_at) - 1, progress)
            painter.restore()
        self._land_wordmark(painter, moved, targets)
        if settled > 0:
            painter.setOpacity(settled)                 # Home's own words, once the wordmark lies on them
            painter.drawImage(QPointF(*at), picture)
        self._land_bunny(painter, ms, t, targets.get('bunny'))
        painter.restore()

    def _land_timeline(self, painter, now: float, progress: float, moved: float, opacity: float, target) -> None:
        if opacity <= 0:
            return
        painter.save()
        if target is not None:
            x, y, wide, high = target
            size = 1 + (wide / (CARD_W * self.unit) - 1) * moved
            middle = self.at(CARD_X + CARD_W / 2, CARD_Y + CARD_H / 2)
            to = (x + wide / 2, y + high / 2)
            painter.translate(middle[0] + (to[0] - middle[0]) * moved, middle[1] + (to[1] - middle[1]) * moved)
            painter.scale(size, size)
            painter.translate(-middle[0], -middle[1])
        self._begin(painter)
        painter.setOpacity(opacity)
        self._draw_timeline(painter, now, progress, opacity)
        painter.restore()

    def _land_wordmark(self, painter, moved: float, targets: dict) -> None:
        u = self.unit
        painter.setOpacity(1.0)
        for prefix, (left, wide) in self.spans.items():
            target = targets.get(prefix)
            if not target:
                continue
            tx, ty, tw, th = target
            top, high = self.wordmark_rect[1], self.wordmark_rect[3]
            from_x, from_y = self.at(left, top)
            scale = u + (tw / max(1.0, wide) - u) * moved
            x = from_x + (tx - from_x) * moved
            y = from_y + (ty + th / 2 - high * tw / max(1.0, wide) / 2 - from_y) * moved
            for name, gx, gy in self.glyphs:
                if name.startswith(prefix):
                    self.sprites.draw(painter, name, x + (gx - left) * scale, y + (gy - top) * scale, scale)

    def _land_bunny(self, painter, ms: float, t: float, target) -> None:
        """She lets go of the playhead and jumps to her corner, or fades with the timeline without one."""
        from .launch_art import FEET, HOOK
        if self.bunny is None:
            return
        from ..design import motion_tokens as tokens
        whole = self.landing_ms()
        flight = whole * .72
        angle, ears = self._pose(t)
        head = self.head(self.progress(t))
        if target is None:
            opacity = 1 - _share(ms / tokens.LAUNCH_LAND.ms / .55)
            if opacity > 0:
                painter.save()
                self._begin(painter)
                painter.setOpacity(opacity)
                self.bunny.draw(painter, head, HOOK_Y, BUNNY_HEIGHT, hold=HOOK, angle=angle, ears=ears)
                painter.restore()
            return
        x, y, _wide, high = target
        k = tokens.easing_curve(tokens.LAUNCH_LAND).valueForProgress(_share(ms / flight))
        hop = math.sin(math.pi * k)
        # Her feet while she hangs: the hook, turned by her swing.
        reach = BUNNY_HEIGHT * self.unit / self.bunny.size[1]
        dx, dy = (FEET[0] - HOOK[0]) * reach, (FEET[1] - HOOK[1]) * reach
        hook = self.at(head, HOOK_Y)
        start = (hook[0] + dx * math.cos(angle) - dy * math.sin(angle), hook[1] + dx * math.sin(angle) + dy * math.cos(angle))
        stand = high / self.bunny.size[1]
        end = (x + FEET[0] * stand, y + FEET[1] * stand)
        touch = _share((ms - flight) / max(1.0, whole - flight))
        way = max(-1.0, min(1.0, (end[0] - start[0]) / (200 * self.unit)))
        painter.setOpacity(1.0)
        self.bunny.draw(painter, start[0] + (end[0] - start[0]) * k, start[1] + (end[1] - start[1]) * k - hop * 130 * self.unit,
                        BUNNY_HEIGHT * self.unit + (high - BUNNY_HEIGHT * self.unit) * k, hold=FEET,
                        angle=angle * (1 - k) + .22 * way * hop, ears=ears * (1 - k) - .9 * way * hop,
                        mouth=.02 < k < .8, stretch=.05 * hop - .13 * math.sin(math.pi * touch) * (1 - touch))


__all__ = ['LaunchScreen', 'Sprites', 'language_key', 'palette', 'unit_for', 'waveform']
