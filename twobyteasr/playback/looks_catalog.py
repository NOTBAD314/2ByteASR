"""Built-in looks for ``looks_engine`` and the user's own library (favourites, recent, saved looks).

A look is a set of tools; applying one writes an ordinary ``looksV1`` value into the clip, so a project
never depends on this list. All values here are our own: no third-party LUT or film scan is bundled.
"""
from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from .looks_engine import active, look_spec

CATEGORIES = (('cinema', '电影大片'), ('film', '胶片仿真'), ('vintage', '复古做旧'), ('fresh', '日系清新'), ('cyber', '赛博与 MV'),
              ('mono', '黑白胶片'), ('portrait', '人像柔光'), ('utility', '实用校准'))
RECENT = 12


@dataclass(frozen=True)
class Look:
    id: str
    name: str
    english: str
    category: str
    tools: dict
    strength: float = 1.

    def __hash__(self):
        return hash((self.id, self.name))


# The grades of the seven looks the 调色 page had before looks became tools of their own.
_OLD = {
    'film-warm': {'temperature': .25, 'tint': .04, 'contrast': .12, 'highlights': -.15, 'shadows': .1, 'blacks': .06,
        'saturation': -.08, 'lift': [.025, .012, -.01]},
    'teal-orange': {'temperature': .08, 'contrast': .2, 'saturation': .08, 'lift': [-.02, .01, .045], 'gain': [1.06, 1.0, .92],
        'hsl': {'yellow': [0, .12, 0], 'cyan': [0, .15, 0], 'blue': [-10, .05, 0]}},
    'faded-vintage': {'temperature': .15, 'contrast': -.2, 'blacks': .2, 'saturation': -.3, 'lift': [.06, .05, .03],
        'curves': {'blue': [[0., .06], [1., .93]]}},
    'cold-blue': {'temperature': -.35, 'tint': -.05, 'contrast': .15, 'saturation': -.15, 'gain': [.96, 1.0, 1.06]},
    'mono-punch': {'saturation': -1., 'vibrance': -1., 'contrast': .4, 'whites': .15, 'blacks': -.15},
    'fresh-japan': {'exposure': .3, 'contrast': -.15, 'highlights': -.1, 'shadows': .25, 'saturation': -.15, 'temperature': -.08,
        'tint': -.05, 'lift': [0., .02, .03], 'hsl': {'green': [15, -.1, .05]}},
    'cyber-neon': {'tint': .25, 'contrast': .25, 'vibrance': .4, 'saturation': .2, 'lift': [.02, -.02, .06], 'gain': [1.05, .95,
        1.1], 'hsl': {'blue': [0, .3, 0], 'magenta': [0, .3, 0]}},
}


def _grade(**values):
    return dict(grade=values)


def _look(look_id, name, english, category, **tools):
    return Look(look_id, name, english, category, tools)


LOOKS = (
    # ---- 电影大片
    _look('teal-orange', '青橙电影', 'Teal & Orange', 'cinema', grade=dict(grade=_OLD['teal-orange']),
          print=dict(stock='neutral', amount=.35), vignette=dict(amount=.28), grain=dict(amount=.16)),
    _look('blockbuster', '夏日大片', 'Summer Blockbuster', 'cinema',
          grade=_grade(contrast=.12, vibrance=.25, lift=[-.015, .008, .03], gain=[1.07, 1.01, .93]), print=dict(stock='warm', amount=.55),
          anamorphic=dict(amount=.35, threshold=.88), clarity=dict(amount=.25), vignette=dict(amount=.3), grain=dict(amount=.14)),
    _look('night-city', '都市夜色', 'Night City', 'cinema',
          grade=_grade(temperature=-.12, contrast=.1, shadows=.06, lift=[.0, .012, .035], gain=[1.05, 1., .98]), print=dict(stock='cool', amount=.5),
          diffusion=dict(amount=.35, blacks=.8), halation=dict(amount=.5), anamorphic=dict(amount=.3), grain=dict(amount=.25)),
    _look('desert', '荒漠公路', 'Desert Road', 'cinema',
          grade=_grade(temperature=.28, contrast=.15, saturation=-.06, hsl=dict(yellow=[-8, .12, .02], blue=[-12, -.25, 0])),
          print=dict(stock='warm', amount=.6), gradient=dict(angle=0, softness=.8, offset=.45, exposure=-.5, hue=28, color=.35),
          clarity=dict(amount=.3), vignette=dict(amount=.3), grain=dict(amount=.2)),
    _look('thriller', '悬疑惊悚', 'Thriller', 'cinema',
          grade=_grade(temperature=-.18, tint=-.12, contrast=.12, saturation=-.28, gain=[.97, 1.02, .98]), print=dict(stock='cool', amount=.6),
          vignette=dict(amount=.55, midpoint=.3), clarity=dict(amount=.2), grain=dict(amount=.28)),
    _look('epic', '史诗战场', 'Epic Battle', 'cinema',
          grade=_grade(saturation=-.22, contrast=.1, temperature=.06), print=dict(stock='bleach', amount=.6), clarity=dict(amount=.45),
          vignette=dict(amount=.4), grain=dict(amount=.3, size=1.9)),
    # ---- 胶片仿真
    _look('film-warm', '胶片暖调', 'Warm Film', 'film', grade=dict(grade=_OLD['film-warm']), halation=dict(amount=.35), grain=dict(amount=.3)),
    _look('print-warm', '暖调印片', 'Warm Print', 'film', print=dict(stock='warm', amount=.85), halation=dict(amount=.3), grain=dict(amount=.28)),
    _look('print-cool', '冷调印片', 'Cool Print', 'film', print=dict(stock='cool', amount=.85), halation=dict(amount=.25), grain=dict(amount=.28)),
    _look('slide', '浓郁反转片', 'Vivid Slide', 'film', print=dict(stock='vivid', amount=.75), grain=dict(amount=.16, size=1.2)),
    _look('negative', '柔和负片', 'Soft Negative', 'film', print=dict(stock='portrait', amount=.9), halation=dict(amount=.3),
          diffusion=dict(amount=.18), grain=dict(amount=.35, color=.4)),
    _look('tungsten', '灯光片', 'Tungsten Night', 'film', grade=_grade(temperature=-.2, tint=.04, shadows=.08), print=dict(stock='neutral', amount=.6),
          halation=dict(amount=.85, threshold=.66, radius=.4), grain=dict(amount=.42, size=1.8, color=.4)),
    _look('cross-process', '交叉冲洗', 'Cross Process', 'film', print=dict(stock='cross', amount=.75), vignette=dict(amount=.25), grain=dict(amount=.3)),
    # ---- 复古做旧
    _look('faded-vintage', '褪色复古', 'Faded Vintage', 'vintage', grade=dict(grade=_OLD['faded-vintage']), vignette=dict(amount=.2), grain=dict(amount=.35)),
    _look('instant', '即时成像', 'Instant Photo', 'vintage', print=dict(stock='instant', amount=.9), diffusion=dict(amount=.3, blacks=.2),
          vignette=dict(amount=.3, roundness=.4), leak=dict(amount=.16, speed=.2), grain=dict(amount=.22)),
    _look('home-movie', '家庭小胶片', 'Home Movie', 'vintage', grade=_grade(temperature=.2, saturation=.08, contrast=.08),
          print=dict(stock='warm', amount=.6), fade=dict(amount=.35, hue=32, color=.4), leak=dict(amount=.4, speed=.8),
          aberration=dict(amount=.45), vignette=dict(amount=.5, midpoint=.35), grain=dict(amount=.5, size=2.6, roughness=.6, color=.4)),
    _look('seventies', '七十年代', 'Seventies', 'vintage', grade=_grade(temperature=.22, tint=-.05, saturation=-.1, hsl=dict(green=[-18, -.1, 0], blue=[-14, -.2, 0])),
          fade=dict(amount=.45, hue=36, color=.5), diffusion=dict(amount=.3, blacks=.3), grain=dict(amount=.4, size=2.1)),
    _look('old-tape', '旧录像带', 'Old Tape', 'vintage', grade=_grade(saturation=.12, contrast=-.08, tint=.06), aberration=dict(amount=.9),
          clarity=dict(amount=-.55, radius=.1), fade=dict(amount=.3, hue=250, color=.4), grain=dict(amount=.3, size=2.4, color=.9)),
    # ---- 日系清新
    _look('fresh-japan', '日系清新', 'Fresh Japan', 'fresh', grade=dict(grade=_OLD['fresh-japan']), diffusion=dict(amount=.2, blacks=.4), grain=dict(amount=.1)),
    _look('airy', '空气感', 'Airy', 'fresh', grade=_grade(exposure=.25, contrast=-.14, highlights=-.18, shadows=.22, saturation=-.08, temperature=-.05),
          bloom=dict(amount=.3, threshold=.72), fade=dict(amount=.25, hue=205, color=.3)),
    _look('sakura', '樱花粉', 'Sakura', 'fresh', grade=_grade(exposure=.18, contrast=-.1, tint=.12, shadows=.14, hsl=dict(red=[-6, .08, .05], magenta=[0, .15, .05])),
          diffusion=dict(amount=.35, blacks=.4), fade=dict(amount=.2, hue=340, color=.4)),
    _look('seaside', '海边夏天', 'Seaside', 'fresh', grade=_grade(exposure=.15, temperature=-.1, vibrance=.25, shadows=.12, hsl=dict(cyan=[6, .18, .04], blue=[-12, .12, .05])),
          bloom=dict(amount=.25), print=dict(stock='portrait', amount=.35)),
    _look('milk-tea', '奶茶色', 'Milk Tea', 'fresh', grade=_grade(temperature=.14, contrast=-.14, saturation=-.22, shadows=.14, hsl=dict(yellow=[-8, -.15, .04])),
          fade=dict(amount=.35, hue=28, color=.45), grain=dict(amount=.12)),
    # ---- 赛博与 MV
    _look('cyber-neon', '赛博霓虹', 'Cyber Neon', 'cyber', grade=dict(grade=_OLD['cyber-neon']), bloom=dict(amount=.5, warmth=-.2),
          aberration=dict(amount=.4), vignette=dict(amount=.3)),
    _look('synthwave', '合成波', 'Synthwave', 'cyber', grade=_grade(tint=.1, contrast=.1, vibrance=.2, lift=[.02, -.005, .06], gain=[1.05, .96, 1.06]),
          gradient=dict(angle=0, softness=1., offset=.2, hue=285, color=.3, exposure=-.15), bloom=dict(amount=.55), anamorphic=dict(amount=.45, hue=300)),
    _look('rain-street', '雨夜霓虹', 'Rainy Street', 'cyber', grade=_grade(temperature=-.15, contrast=.12, vibrance=.3, lift=[-.005, .012, .04]),
          diffusion=dict(amount=.5, blacks=.7), halation=dict(amount=.6), anamorphic=dict(amount=.5, hue=190), grain=dict(amount=.22)),
    _look('stage', '舞台追光', 'Stage Light', 'cyber', grade=_grade(contrast=.14, vibrance=.2),
          radial=dict(radius=.75, feather=.85, invert=True, exposure=-1.3, saturation=-.1), bloom=dict(amount=.5, threshold=.62), clarity=dict(amount=.2)),
    _look('acid', '迷幻撞色', 'Acid Pop', 'cyber', grade=_grade(contrast=.1, saturation=.25, hsl=dict(green=[30, .2, 0], blue=[28, .2, 0], red=[-12, .1, 0])),
          print=dict(stock='cross', amount=.4), aberration=dict(amount=.6), grain=dict(amount=.2, color=.6)),
    # ---- 黑白胶片
    _look('mono-punch', '黑白高反', 'Punchy Mono', 'mono', grade=dict(grade=dict(_OLD['mono-punch'], contrast=.22, blacks=-.05, whites=.06)), clarity=dict(amount=.25), grain=dict(amount=.28, color=0.)),
    _look('silver', '银盐经典', 'Classic Silver', 'mono', print=dict(stock='silver', amount=1.), halation=dict(amount=.15, hue=30), grain=dict(amount=.4, color=0.)),
    _look('red-filter', '红滤镜天空', 'Red Filter', 'mono', print=dict(stock='silver_red', amount=1.), clarity=dict(amount=.35), grain=dict(amount=.35, color=0.)),
    _look('noir', '黑色电影', 'Film Noir', 'mono', print=dict(stock='silver', amount=1., contrast=.25), diffusion=dict(amount=.35, blacks=.8),
          vignette=dict(amount=.6, midpoint=.25), grain=dict(amount=.5, size=2., color=0.)),
    _look('selenium', '暖棕相纸', 'Warm Tone Paper', 'mono', print=dict(stock='silver', amount=1.), fade=dict(amount=.35, hue=30, color=.65), grain=dict(amount=.25, color=0.)),
    # ---- 人像柔光
    _look('soft-portrait', '柔光人像', 'Soft Portrait', 'portrait', skin=dict(smooth=.55, even=.45, glow=.15), diffusion=dict(amount=.35, blacks=.6), print=dict(stock='portrait', amount=.4)),
    _look('golden-hour', '金色时刻', 'Golden Hour', 'portrait', grade=_grade(temperature=.24, highlights=-.1, shadows=.1), skin=dict(smooth=.35, even=.3),
          bloom=dict(amount=.45, warmth=.6, threshold=.62), leak=dict(amount=.28, hue=32, angle=50, speed=.15), vignette=dict(amount=.2)),
    _look('beauty', '棚拍美妆', 'Studio Beauty', 'portrait', primary=_grade(exposure=.12), skin=dict(smooth=.75, even=.6, glow=.2),
          grade=_grade(vibrance=.1, contrast=.04), bloom=dict(amount=.2, threshold=.78)),
    _look('spotlight-face', '主体提亮', 'Lift the Subject', 'portrait', radial=dict(radius=.6, stretch=1.1, feather=.9, exposure=.45, temperature=.05),
          vignette=dict(amount=.35, midpoint=.35), skin=dict(smooth=.3, even=.3)),
    _look('dreamy', '梦境', 'Dreamy', 'portrait', grade=_grade(exposure=.1, contrast=-.12, saturation=-.06), diffusion=dict(amount=.85, radius=.6, blacks=.2),
          bloom=dict(amount=.4), fade=dict(amount=.2, hue=270, color=.3)),
    # ---- 实用校准
    _look('cold-blue', '冷峻蓝调', 'Cold Blue', 'utility', grade=dict(grade=_OLD['cold-blue'])),
    _look('clean-pop', '通透清晰', 'Clean Pop', 'utility', grade=_grade(contrast=.06, vibrance=.18, highlights=-.1, shadows=.1), clarity=dict(amount=.4)),
    _look('log-to-video', '灰片还原', 'Log to Video', 'utility', grade=_grade(contrast=.32, saturation=.35, blacks=-.08, whites=.06)),
    _look('low-light', '暗光补救', 'Low Light Rescue', 'utility', grade=_grade(exposure=.5, shadows=.3, highlights=-.22, saturation=.06), clarity=dict(amount=.15)),
    _look('warm-indoor', '室内黄光校正', 'Indoor White Balance', 'utility', primary=_grade(temperature=-.32, tint=.04, exposure=.08)),
)
_BY_ID = {look.id: look for look in LOOKS}


def _spec(look):
    return dict(look_spec(dict(strength=look.strength, tools=look.tools)), preset=look.id)


def spec_of(look_id):
    """The ``looksV1`` value that applies a built-in look."""
    return _spec(_BY_ID[look_id])


# ---- search

def _fold(text):
    return ''.join(char for char in unicodedata.normalize('NFKC', str(text)).casefold() if char.isalnum())


@lru_cache(maxsize=512)
def _words(look_id, name, english, category):
    from pypinyin import lazy_pinyin
    def spoken(text):
        syllables = lazy_pinyin(''.join(char for char in text if '㐀' <= char <= '鿿'))
        return ''.join(syllables), ''.join(part[0] for part in syllables)
    title = dict(CATEGORIES).get(category, '自定义')
    return tuple(filter(None, map(_fold, (look_id, name, english, *spoken(name), title, *spoken(title)))))


def search(query='', category='', looks=LOOKS):
    """Looks of a category whose name, English name, pinyin or category contains the words."""
    needle = _fold(query)
    return [look for look in looks if (not category or look.category == category)
            and (not needle or any(needle in word for word in _words(look.id, look.name, look.english, look.category)))]


# ---- the user's library

def user_library_path():
    from ..runtime_paths import user_data_root
    return user_data_root()/'custom_looks.json'


class Library:
    """``custom_looks.json``: every change reads the file again first, so two windows do not undo each other."""

    def __init__(self, path=None):
        self.path = Path(path or user_library_path())
        self._load()

    def _load(self):
        self._raw, self._damaged = {}, False
        try:
            data = json.loads(self.path.read_text('utf-8'))
            self._raw = data if isinstance(data, dict) else {}
            self._damaged = not isinstance(data, dict)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self._damaged = True
        self.favourites, self.recent = ([key for key in self._raw.get(name) or () if isinstance(key, str)] for name in ('favourites', 'recent'))
        self._rows = [row for row in self._raw.get('looks') or () if isinstance(row, dict)]
        self._own = {}
        for row in self._rows:
            try:
                spec = look_spec(row['spec'])
                self._own[row['id']] = Look(row['id'], str(row['name']), '', 'custom', spec['tools'], spec['strength'])
            except (KeyError, TypeError, ValueError):
                continue                                # of a newer version: kept in the file, not shown
        self.favourites = [key for key in self.favourites if self.get(key)]
        self.recent = [key for key in self.recent if self.get(key)]

    def _store(self):
        import shutil
        from ..storage.atomic_files import write_text_atomic
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self._damaged and self.path.exists():
            shutil.copy2(self.path, self.path.with_name(f'{self.path.name}.{uuid4().hex[:8]}'))
            self._damaged = False
        self._raw = dict(self._raw, version=1, favourites=self.favourites, recent=self.recent, looks=self._rows)
        write_text_atomic(self.path, json.dumps(self._raw, ensure_ascii=False, indent=1))

    def get(self, look_id):
        return _BY_ID.get(look_id) or self._own.get(look_id)

    def spec_of(self, look_id):
        return _spec(self.get(look_id))

    def looks(self, group='', query=''):
        """``group``: '', 'favourites', 'recent', 'custom' or a category."""
        if group in ('favourites', 'recent'):
            return search(query, looks=[self.get(key) for key in getattr(self, group)])
        return search(query, group, (*self._own.values(), *LOOKS))

    def toggle_favourite(self, look_id):
        self._load()
        if look_id in self.favourites:
            self.favourites.remove(look_id)
        elif self.get(look_id):
            self.favourites.append(look_id)
        self._store()
        return look_id in self.favourites

    def used(self, look_id):
        self._load()
        if self.get(look_id):
            self.recent = [look_id, *(key for key in self.recent if key != look_id)][:RECENT]
            self._store()

    def _free_name(self, name, besides=''):
        name = ' '.join(str(name).split())[:60]
        if not name:
            raise ValueError('请填写外观名称')
        taken = {look.name for look in (*LOOKS, *self._own.values()) if look.id != besides}
        number, free = 2, name
        while free in taken:
            free, number = f'{name} {number}', number+1
        return free

    def save(self, name, spec):
        spec = look_spec(spec)
        if not active(spec):
            raise ValueError('当前外观没有任何效果，不能保存')
        spec['tools'].get('object', {}).pop('mask_id', None)        # an object of this clip only
        self._load()
        look = Look('custom-'+uuid4().hex[:12], self._free_name(name), '', 'custom', spec['tools'], spec['strength'])
        self._rows.append(dict(id=look.id, name=look.name, spec={key: value for key, value in spec.items() if key != 'preset'}))
        self._own[look.id] = look
        self._store()
        return look

    def rename(self, look_id, name):
        self._load()
        look = replace(self._own[look_id], name=self._free_name(name, look_id))
        next(row for row in self._rows if row.get('id') == look_id)['name'] = look.name
        self._own[look_id] = look
        self._store()
        return look

    def delete(self, look_id):
        self._load()
        self._rows = [row for row in self._rows if row.get('id') != look_id]
        self._own.pop(look_id, None)
        self.favourites = [key for key in self.favourites if key != look_id]
        self.recent = [key for key in self.recent if key != look_id]
        self._store()
