"""Looks: a chain of tools in five stages (Subject, Matte, Lens, Camera, Post), stored as ``clip.effects['looksV1']``.

``color_grading_engine.color_image`` runs it after the clip's own grade, so the paused monitor, the
playback thread, the scopes and the export all draw it with the same call.

Contract: ``{'version': 1, 'on': True, 'preset': id, 'strength': 0..1, 'tools': {tool: {'on', 'strength', parameter…}}}``.
A tool appears at most once, values at their default are left out, unknown names are refused instead
of being drawn wrongly. Lengths are fractions of the picture's height, so a small preview and a large
export show the same look.

This file is the reference (NumPy and OpenCV). ``looks_shaders`` repeats the arithmetic for Direct3D.
Both read the same tables: every tool that maps one colour to another is baked into one 3D table per
stage, and the grain is cut from one fixed tile of noise. The glows work on squared values, which is
close enough to the light itself for a lamp to outshine its surroundings.
"""
from __future__ import annotations

import colorsys
import json
import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .color_grading_engine import LUMA, evaluate, grade_spec, load_cube, number

KEY = 'looksV1'
STAGES = (('subject', '主体'), ('matte', '蒙版'), ('lens', '镜头'), ('camera', '色彩与胶片'), ('post', '质感'))
TILE = 512                  # side of the noise tile, in grains
GPU_PIXELS = 1 << 16        # smaller pictures (thumbnails) are done sooner than they travel
TICK_MS = 16                # a new grain pattern at least once per frame up to 60 fps


@dataclass(frozen=True)
class Param:
    key: str
    name: str
    low: float = 0.
    high: float = 1.
    default: float = 0.
    unit: str = '%'         # '%': shown times 100; '°', 'EV', '×': shown as it is

    def check(self, value):
        return number(value, self.low, self.high)


@dataclass(frozen=True)
class Choice:
    key: str
    name: str
    options: tuple          # (id, name)
    default: str

    def check(self, value):
        if value not in [key for key, _name in self.options]:
            raise ValueError(f'未知选项：{value}')
        return value


@dataclass(frozen=True)
class Switch:
    key: str
    name: str
    default: bool = False

    def check(self, value):
        return bool(value)


@dataclass(frozen=True)
class Grade:
    """A whole grade: basic values, wheels, hue ranges and curves of the colour page."""
    key: str = 'grade'
    name: str = '调色'
    default: None = None

    def check(self, value):
        if set(value or {}) & {'keyframes', 'lut'}:
            raise ValueError('外观里的调色不含关键帧和 LUT')
        spec = grade_spec(value or {})
        return {key: item for key, item in spec.items() if key != 'version'} or None


@dataclass(frozen=True)
class Text:
    key: str
    name: str
    default: str = ''

    def check(self, value):
        return str(value or '')


@dataclass(frozen=True)
class Tool:
    id: str
    stage: str
    name: str
    hint: str
    params: tuple

    def default(self, key):
        return next(param.default for param in self.params if param.key == key)

    def values(self, raw):
        """Every parameter, with defaults filled in."""
        return {param.key: raw.get(param.key, param.default) for param in self.params}


def _colour(exposure=0.):
    return (Param('exposure', '曝光', -4, 4, exposure, 'EV'), Param('temperature', '色温', -1, 1), Param('tint', '色调', -1, 1),
            Param('saturation', '饱和度', -1, 1), Param('contrast', '对比度', -1, 1))


# Film prints, described by their curves (steepness and speed per layer), the colour of the blacks and
# whites, colour density and, for silver films, the sensitivity to red, green and blue.
STOCKS = {
    'warm': ('暖调印片', dict(curve=(1.30, 1.27, 1.20), speed=(-.05, .0, .08), black=(.012, .012, .020), white=(1., .985, .945), saturation=1.04, density=.14)),
    'cool': ('冷调印片', dict(curve=(1.22, 1.26, 1.30), speed=(.08, .0, -.06), black=(.008, .014, .028), white=(.965, .985, 1.), saturation=.96, density=.12)),
    'neutral': ('中性印片', dict(curve=(1.26, 1.26, 1.26), speed=(.0, .0, .0), black=(.010, .010, .012), white=(1., 1., .99), saturation=1.02, density=.10)),
    'portrait': ('柔和人像负片', dict(curve=(1.06, 1.06, 1.03), speed=(-.14, -.09, -.04), black=(.035, .032, .036), white=(1., .985, .955), saturation=.94, density=.05)),
    'vivid': ('浓郁反转片', dict(curve=(1.40, 1.38, 1.42), speed=(.0, .02, .0), black=(.0, .002, .010), white=(1., .995, .985), saturation=1.22, density=.20)),
    'instant': ('即时成像', dict(curve=(.96, 1.02, .92), speed=(-.08, -.05, -.02), black=(.070, .075, .105), white=(.975, .965, .900), saturation=.84, density=.06)),
    'cross': ('交叉冲洗', dict(curve=(1.55, 1.40, 1.00), speed=(.04, -.08, .04), black=(.0, .018, .085), white=(1., 1., .86), saturation=1.10, density=.14)),
    'bleach': ('漂白跳过', dict(curve=(1.55, 1.55, 1.55), speed=(.0, .0, .0), black=(.0, .0, .004), white=(.985, .99, .985), saturation=.48, density=.06)),
    'silver': ('银盐黑白', dict(curve=(1.28,)*3, speed=(.0,)*3, black=(.012,)*3, white=(.985,)*3, saturation=1., density=0., mono=(.30, .55, .15))),
    'silver_red': ('红滤镜黑白', dict(curve=(1.45,)*3, speed=(.04,)*3, black=(.004,)*3, white=(.985,)*3, saturation=1., density=0., mono=(.85, .20, -.05))),
}

TOOLS = {tool.id: tool for tool in (
    Tool('primary', 'subject', '主体校正', '进入外观之前，先把曝光、白平衡和肤色调正', (Grade(),)),
    Tool('skin', 'subject', '肤色', '让肤色更均匀、更柔和，不影响头发和衣服的细节', (
        Param('smooth', '柔化', default=.5), Param('even', '均匀', default=.4), Param('glow', '提亮', -1, 1, .1))),
    Tool('object', 'matte', '对象蒙版', '用这个片段已有的对象蒙版，只调主体或只调背景', (
        Text('mask_id', '蒙版'), Choice('side', '作用于', (('subject', '主体'), ('background', '背景')), 'background'),
        Switch('whole', '整个外观只作用在这里'), Param('feather', '羽化', default=.15), *_colour())),
    Tool('radial', 'matte', '径向遮罩', '椭圆范围内或范围外单独调色', (
        Param('x', '中心 X', default=.5), Param('y', '中心 Y', default=.5), Param('radius', '半径', .02, 2, .6),
        Param('stretch', '宽高比', .2, 5, 1.4, '×'), Param('feather', '羽化', default=.7), Switch('invert', '反选'), *_colour())),
    Tool('gradient', 'matte', '渐变滤镜', '像镜头前的渐变镜，从一侧压暗或染色', (
        Param('angle', '角度', -180, 180, 0, '°'), Param('offset', '偏移', -1, 1, 0), Param('softness', '柔边', default=.6),
        Param('hue', '颜色', 0, 360, 215, '°'), Param('color', '染色', default=0.), *_colour())),
    Tool('qualifier', 'matte', '选区限定', '只调某个颜色或某段明暗', (
        Param('hue', '色相', 0, 360, 210, '°'), Param('hue_width', '色相范围', 0, 180, 180, '°'), Param('low', '最暗'),
        Param('high', '最亮', default=1.), Param('softness', '柔边', .01, 1, .15), Param('hue_shift', '偏移色相', -180, 180, 0, '°'), *_colour())),
    Tool('aberration', 'lens', '边缘色散', '越靠近边缘，红蓝越分开', (Param('amount', '强度', default=.35),)),
    Tool('diffusion', 'lens', '柔光镜', '黑柔镜：高光晕开，反差变柔，可保住暗部', (
        Param('amount', '强度', default=.4), Param('radius', '扩散', default=.35), Param('blacks', '保留暗部', default=.6))),
    Tool('bloom', 'lens', '高光辉光', '亮处向四周发光', (
        Param('amount', '强度', default=.4), Param('threshold', '阈值', default=.7), Param('radius', '扩散', default=.4),
        Param('warmth', '冷暖', -1, 1, .1))),
    Tool('anamorphic', 'lens', '宽银幕眩光', '亮点拉出横向光条', (
        Param('amount', '强度', default=.5), Param('threshold', '阈值', default=.82), Param('length', '长度', default=.5),
        Param('hue', '颜色', 0, 360, 212, '°'))),
    Tool('vignette', 'lens', '暗角', '负值变成亮角', (
        Param('amount', '强度', -1, 1, .4), Param('midpoint', '中点', default=.45), Param('roundness', '圆度', -1, 1, 0.),
        Param('feather', '羽化', default=.7))),
    Tool('grade', 'camera', '色彩', '基础校正、色轮、曲线和 HSL', (Grade(),)),
    Tool('print', 'camera', '胶片印片', '印片的 S 曲线、色偏和颜色密度', (
        Choice('stock', '片型', tuple((key, name) for key, (name, _curve) in STOCKS.items()), 'neutral'),
        Param('amount', '强度', default=.7), Param('contrast', '反差', -1, 1, 0.))),
    Tool('lut', 'camera', '3D LUT', '.cube 文件', (Text('path', '文件'), Text('sha256', '指纹'))),
    Tool('halation', 'post', '红色光晕', '胶片高光边缘的红橙色光晕', (
        Param('amount', '强度', default=.45), Param('threshold', '阈值', default=.72), Param('radius', '扩散', default=.3),
        Param('hue', '颜色', 0, 60, 14, '°'))),
    Tool('clarity', 'post', '清晰度', '中间调的局部反差；负值更柔', (Param('amount', '强度', -1, 1, .3), Param('radius', '范围', default=.35))),
    Tool('leak', 'post', '漏光', '相机漏进来的暖色光，会慢慢移动', (
        Param('amount', '强度', default=.5), Param('hue', '颜色', 0, 360, 22, '°'), Param('angle', '方向', -180, 180, 35, '°'),
        Param('size', '大小', default=.5), Param('speed', '移动', default=.4))),
    Tool('fade', 'post', '褪色', '抬起黑位、压低白位，可以染色', (
        Param('amount', '强度', default=.35), Param('hue', '颜色', 0, 360, 220, '°'), Param('color', '染色', default=.2))),
    Tool('grain', 'post', '胶片颗粒', '随明暗变化，每一帧都不同', (
        Param('amount', '强度', default=.35), Param('size', '大小', .5, 6, 1.6, '×'), Param('roughness', '粗糙度', default=.35),
        Param('shadows', '暗部', default=.7), Param('midtones', '中间调', default=1.), Param('highlights', '亮部', default=.35),
        Param('color', '彩色', default=.25))),
)}


# ---- contract

def look_spec(raw=None):
    """The sparse, JSON-safe form; ValueError for anything this version cannot draw."""
    raw = {} if raw is None else raw
    if not isinstance(raw, dict) or raw.get('version', 1) != 1:
        raise ValueError('不支持此外观版本')
    if unknown := set(raw)-{'version', 'on', 'preset', 'strength', 'tools'}:
        raise ValueError(f'未知外观参数：{unknown}')
    tools = raw.get('tools', {})
    if not isinstance(tools, dict) or set(tools)-set(TOOLS):
        raise ValueError('未知外观工具')
    result = dict(version=1, strength=number(raw.get('strength', 1.), 0, 1), tools={})
    if raw.get('on', True) is False:
        result['on'] = False
    if raw.get('preset'):
        result['preset'] = str(raw['preset'])
    for name, tool in TOOLS.items():                    # the chain's order, however it was written
        if name not in tools:
            continue
        values = tools[name]
        params = {param.key: param for param in tool.params}
        if not isinstance(values, dict) or set(values)-set(params)-{'on', 'strength'}:
            raise ValueError(f'未知参数：{tool.name}')
        kept = {'on': False} if values.get('on', True) is False else {}
        if (strength := number(values.get('strength', 1.), 0, 1)) != 1:
            kept['strength'] = strength
        for key, param in params.items():
            if key in values and (value := param.check(values[key])) != param.default:
                kept[key] = value
        result['tools'][name] = kept
    return result


def _working(spec):
    """[(tool, every value, strength)] of the tools that change something, in the order of the chain."""
    if spec.get('on', True) is False or not spec['strength']:
        return []
    found = []
    for name, raw in spec['tools'].items():
        strength, values = raw.get('strength', 1.), TOOLS[name].values(raw)
        if raw.get('on', True) is False or not strength or values.get('amount') == 0:
            continue
        if name in ('primary', 'grade') and not values['grade'] or name == 'lut' and not values['path']:
            continue
        found.append((name, values, strength))
    return found


def _read(raw):
    """The working tools of a stored look; None when this version cannot read it."""
    try:
        return _working(look_spec(raw)) if raw else []
    except (ValueError, TypeError):
        return None


def active(raw):
    """True when the look changes the picture, or cannot be read: then drawing it says so."""
    return _read(raw) != []


def dynamic(raw):
    """True when the look changes from frame to frame although its settings do not."""
    return any(name == 'grain' or name == 'leak' and values['speed'] for name, values, _s in _read(raw) or ())


def uses_masks(raw):
    return any(name == 'object' for name, _values, _s in _read(raw) or ())


# ---- tables

def _print(rgb, values, strength):
    curve = STOCKS[values['stock']][1]
    base = np.clip(rgb, 0, 1)
    out = base
    if 'mono' in curve:
        out = np.repeat(np.clip(out @ np.asarray(curve['mono'], 'f4'), 0, 1)[:, None], 3, 1)
    steep = np.asarray(curve['curve'], 'f4')*2**(.5*values['contrast'])
    out = out**np.exp2(np.asarray(curve['speed'], 'f4'))             # a slower layer comes out darker
    out = out**steep/np.maximum(out**steep+(1-out)**steep, 1e-6)     # an S with black and white fixed
    grey = (out @ LUMA)[:, None]
    chroma = np.ptp(out, axis=1)[:, None]
    out = (grey+(out-grey)*curve['saturation'])*(1-curve['density']*chroma)      # dyes get darker, not brighter
    black, white = np.asarray(curve['black'], 'f4'), np.asarray(curve['white'], 'f4')
    out = np.clip(black+out*(white-black), 0, 1)
    return rgb+strength*values['amount']*(out-rgb)


@lru_cache(maxsize=96)
def _baked(serialized):
    """(N, N, N, 3) float table of the colour tools of one stage, red fastest."""
    steps = json.loads(serialized)
    cubes = {values['path']: load_cube(values['path'], values['sha256'])[1] for name, values, _s in steps if name == 'lut'}
    side = 65 if any(len(cube.table) > 33 for cube in cubes.values()) else 33
    axis = np.linspace(0, 1, side, dtype='f4')
    blue, green, red = np.meshgrid(axis, axis, axis, indexing='ij')
    rgb = np.stack([red, green, blue], -1).reshape(-1, 3)
    for name, values, strength in steps:
        if name == 'print':
            rgb = _print(rgb, values, strength)
        elif name == 'lut':
            rgb = rgb+strength*(cubes[values['path']].sample(np.clip(rgb, 0, 1)[None])[0]-rgb)
        else:
            rgb = rgb+strength*(evaluate(rgb[None], dict(values['grade'], version=1))[0]-rgb)
    table = rgb.astype('f4').reshape(side, side, side, 3)
    table.flags.writeable = False
    return table


def baked(steps):
    if any(name == 'lut' for name, _values, _s in steps):       # a changed file is noticed, not served from memory
        for name, values, _strength in steps:
            if name == 'lut':
                load_cube(values['path'], values['sha256'])
    return _baked(json.dumps(steps, sort_keys=True))


@lru_cache(maxsize=1)
def noise_tile():
    """Normal noise as bytes (128 is none, 32 one deviation): one grey plane and three for the colours."""
    values = np.random.default_rng(20261209).standard_normal((TILE, TILE, 4))
    tile = np.clip(np.rint(128+32*values), 0, 255).astype(np.uint8)
    tile.flags.writeable = False
    return tile


def grain_numbers(values, strength, height, local_ms):
    """(pixels per grain, places of the two layers in the tile, weights of the layers, amplitude)."""
    size = values['size']*height/1080
    seed = np.random.default_rng([int(max(0, local_ms)//TICK_MS), 77]).integers(0, TILE, 4).tolist()
    rough = values['roughness']*.8
    norm = math.hypot(1-rough, rough)
    # Grains smaller than a pixel average out, as they do when the full-size picture is made smaller.
    return max(1., size), seed, ((1-rough)/norm, rough/norm), .13*strength*values['amount']*min(1., size)


def hue_rgb(degrees, saturation=1.):
    return np.array(colorsys.hsv_to_rgb(degrees % 360/360, saturation, 1.), 'f4')


def tint_gain(degrees, amount):
    """A coloured filter that keeps the lightness of a grey."""
    tone = hue_rgb(degrees, .75)
    return 1+amount*(tone/float(tone @ LUMA)-1)


def colour_gain(values):
    warm, tint = values['temperature'], values['tint']
    return np.exp2(values['exposure']+np.array([warm*.5+tint*.2, -tint*.4, -warm*.5+tint*.2], 'f4')).astype('f4')


def changes_colour(values):
    return any(values[key] for key in ('exposure', 'temperature', 'tint', 'saturation', 'contrast'))


def reduction(length, sigma):
    """(reduced length, pixels per reduced pixel): a wide blur is done on a small copy."""
    factor = 1
    while sigma/(2*factor) >= 2 and length/(2*factor) >= 8:
        factor *= 2
    reduced = max(1, math.ceil(length/factor))
    return reduced, length/reduced


def leak_numbers(values, aspect, local_ms):
    """Two soft lights at the edge: (x, y, 1/radius²) each, in heights from the centre."""
    angle = math.radians(values['angle'])
    drift = values['speed']*local_ms/1000
    reach = .35+.75*values['size']
    found = []
    for turn, pace, wide in ((0., .61, 1.), (.75, -.43, .62)):
        way = angle+turn+.35*math.sin(drift*pace+turn*3)
        place = aspect*.5+.12+.10*math.sin(drift*.9*pace+1.7+turn)
        found.append((math.sin(way)*place, -math.cos(way)*(.62+.08*math.cos(drift*pace)), 1/(reach*wide)**2))
    return found


# ---- the picture

def _smooth(value):
    value = np.clip(value, 0, 1)
    return value*value*(3-2*value)


@lru_cache(maxsize=1)
def _pool():
    import os
    from ..system.idle_pool import IdlePool
    return IdlePool(min(8, max(2, (os.cpu_count() or 4)-2)), thread_name_prefix='looks')


@lru_cache(maxsize=8)
def _noise(color):
    """The tile as floats: one plane for grey grain, three for coloured."""
    tile = (noise_tile().astype('f4')-128)/32
    return tile[..., 0].copy() if not color else tile[..., :1]*(1-np.float32(color))+tile[..., 1:]*np.float32(color)


class _Picture:
    """One frame on its way through the chain: RGB floats (0..1, lights may exceed it) and the alpha plane.

    Work on single pixels is done in strips on a few threads (NumPy lets go of the interpreter while it
    computes, and a strip fits the processor's cache); OpenCV spreads the blurs by itself.
    """

    @property
    def cv(self):
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError('此外观工具需要 OpenCV') from exc
        return cv2

    def __init__(self, frame, local_ms, masks, source_ms):
        self.height, self.width = frame.shape[:2]
        self.rgb = np.empty((self.height, self.width, 3), 'f4')
        alpha = frame[..., 3] if frame.shape[2] == 4 else None
        self.alpha = None if alpha is None or alpha.min() == 255 else alpha.astype('f4')/255
        self.ms, self.masks, self.source_ms = local_ms, masks, source_ms
        self.limit = None
        x = (np.arange(self.width, dtype='f4')+.5-self.width/2)/self.height      # pixel centres from the middle, in heights
        y = (np.arange(self.height, dtype='f4')+.5-self.height/2)/self.height
        self.x, self.y = x[None], y[:, None]

        def part(rows):
            np.multiply(frame[rows, :, :3], np.float32(1/255), out=self.rgb[rows], dtype='f4')
        self.each(part)

    # -- helpers
    def each(self, part):
        """``part(rows)`` for every strip of the picture."""
        if self.height*self.width < 60000:
            return part(slice(0, self.height))
        step = max(24, -(-self.height//16))
        list(_pool().map(part, [slice(top, min(self.height, top+step)) for top in range(0, self.height, step)]))

    def plane(self, part, channels=0):
        """A new plane filled by ``part(rows)``."""
        out = np.empty((self.height, self.width, channels) if channels else (self.height, self.width), 'f4')

        def fill(rows):
            out[rows] = part(rows)
        self.each(fill)
        return out

    def light(self, rgb):
        return self.cv.transform(rgb, LUMA[None]).reshape(rgb.shape[:2])

    def blur(self, image, sx, sy=None):
        """Gaussian blur; ``sx`` / ``sy`` in heights. Past the edge the edge repeats."""
        cv = self.cv
        sx, sy = (max(.01, s*self.height) for s in (sx, sx if sy is None else sy))
        (w, fx), (h, fy) = reduction(self.width, sx), reduction(self.height, sy)
        small = cv.resize(image, (w, h), interpolation=cv.INTER_AREA) if (w, h) != (self.width, self.height) else image
        size = tuple(2*max(1, math.ceil(3*s))+1 for s in (sx/fx, sy/fy))
        small = cv.GaussianBlur(small, size, sx/fx, sigmaY=sy/fy, borderType=cv.BORDER_REPLICATE)
        if small.shape[:2] != image.shape[:2]:
            small = cv.resize(small, (self.width, self.height), interpolation=cv.INTER_LINEAR)
        return small.reshape(image.shape)

    def mean(self, image, sigma):
        """The surroundings of every pixel; transparent ones do not count."""
        if self.alpha is None:
            return self.blur(image, sigma)
        weight = self.alpha if image.ndim == 2 else self.alpha[..., None]
        around, seen = self.blur(image*weight, sigma), self.blur(self.alpha, sigma)
        seen = seen if image.ndim == 2 else seen[..., None]
        return np.where(seen > 1e-3, around/np.maximum(seen, 1e-3), image)

    def lights(self, threshold, grey=False):
        """The squared picture where it is brighter than ``threshold``; transparent pixels give no light."""
        def part(rows):
            rgb = self.rgb[rows]
            share = _smooth((self.light(np.minimum(rgb, 1))-threshold*.92)/.16)
            if self.alpha is not None:
                share *= self.alpha[rows]
            squared = np.minimum(rgb, 1.5)**2
            return self.light(squared)*share if grey else squared*share[..., None]
        return self.plane(part, 0 if grey else 3)

    def add_light(self, glow, colour):
        def part(rows):
            extra = glow[rows] if glow.ndim == 3 else glow[rows][..., None]
            rgb = np.maximum(self.rgb[rows], 0)
            self.rgb[rows] = np.sqrt(rgb*rgb+extra*colour)
        self.each(part)

    def adjust(self, values, share, extra=1.):
        """The tool's own exposure, balance, contrast and saturation where ``share(rows)`` is 1."""
        gain = (colour_gain(values)*extra).astype('f4')
        steep = np.float32(2**(1.5*values['contrast']))

        def part(rows):
            rgb = self.rgb[rows]
            out = rgb*gain
            if values['contrast']:
                out = (out-np.float32(.5))*steep+np.float32(.5)
            if values['saturation']:
                grey = self.light(out)[..., None]
                out = grey+(out-grey)*np.float32(1+values['saturation'])
            rgb += share(rows)[..., None]*(np.maximum(out, 0)-rgb)
        self.each(part)

    def table(self, steps):
        """Trilinear look-up: two bilinear samples in an atlas of the table's blue planes."""
        cv, atlas = self.cv, atlas_of(baked(steps))
        side = len(atlas)

        def part(rows):
            red, green, blue = cv.split(np.clip(self.rgb[rows], 0, 1)*np.float32(side-1))
            plane = np.minimum(np.floor(blue), side-2)
            x = red+plane*side
            first = cv.remap(atlas, x, green, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
            second = cv.remap(atlas, x+side, green, cv.INTER_LINEAR, borderMode=cv.BORDER_REPLICATE)
            self.rgb[rows] = first+(second-first)*(blue-plane)[..., None]
        self.each(part)

    # -- Subject
    def skin(self, v, strength):
        around = self.mean(self.rgb, .0065)

        def part(rows):
            rgb = self.rgb[rows]
            grey = self.light(rgb)
            cb, cr = (rgb[..., 2]-grey)/1.8556, (rgb[..., 0]-grey)/1.5748
            along, across = cr*.839-cb*.545, cb*.839+cr*.545
            share = strength*_smooth((along-.012)/.05)*_smooth(2-np.abs(across)/np.maximum(along*.42, 1e-4))
            detail = rgb-around[rows]
            soft = np.clip(1.25-np.abs(self.light(detail))/.06, 0, 1)
            shift = -v['even']*.8*share*across
            blue, red = shift*.839*1.8556, shift*.545*1.5748
            out = rgb-(v['smooth']*share*soft)[..., None]*detail
            out += np.dstack([red, -(red*LUMA[0]+blue*LUMA[2])/LUMA[1], blue])
            self.rgb[rows] = out*(1+.25*v['glow']*share)[..., None]
        self.each(part)

    # -- Matte
    def object(self, v, strength):
        share = object_share(self.masks, v, self.source_ms, (self.width, self.height))
        share = np.zeros((self.height, self.width), 'f4') if share is None else share.astype('f4')/255
        if v['feather']:
            share = self.blur(share, v['feather']*OBJECT_FEATHER)
        if v['side'] == 'background':
            share = 1-share
        if v['whole']:
            self.limit = share
        if changes_colour(v):
            self.adjust(v, lambda rows: strength*share[rows])

    def radial(self, v, strength):
        x = (self.x-(v['x']-.5)*self.width/self.height)/(v['radius']*v['stretch'])
        y = (self.y-(v['y']-.5))/v['radius']
        x, y, soft = x*x, y*y, max(v['feather'], .004)

        def share(rows):
            inside = 1-_smooth((np.sqrt(x+y[rows])-(1-v['feather']))/soft)
            return strength*(1-inside if v['invert'] else inside)
        self.adjust(v, share)

    def gradient(self, v, strength):
        angle, soft = math.radians(v['angle']), max(v['softness'], .004)
        x, y = self.x*math.sin(angle)-v['offset']*.5, self.y*math.cos(angle)      # 0°: from above, 90°: from the right
        self.adjust(v, lambda rows: strength*_smooth((x-y[rows])/soft+.5), tint_gain(v['hue'], v['color']))

    def qualifier(self, v, strength):
        cv, soft = self.cv, v['softness']

        def part(rows):
            base = np.clip(self.rgb[rows], 0, 1)
            grey = self.light(base)
            share = _smooth((grey-v['low'])/soft+1)*_smooth((v['high']-grey)/soft+1)
            if v['hue_width'] < 180:
                hue, saturation, _value = cv.split(cv.cvtColor(base, cv.COLOR_RGB2HSV))
                away = np.abs((hue-v['hue']+540) % 360-180)
                share *= _smooth((v['hue_width']-away)/(soft*90)+1)*_smooth(saturation/.15)
            return strength*share
        share = self.plane(part)
        if v['hue_shift']:
            turn = hue_matrix(v['hue_shift'])

            def shift(rows):
                rgb = self.rgb[rows]
                rgb += share[rows][..., None]*(cv.transform(rgb, turn)-rgb)
            self.each(shift)
        if changes_colour(v):
            self.adjust(v, lambda rows: share[rows])

    # -- Lens
    def aberration(self, v, strength):
        cv = self.cv
        spread = ABERRATION*v['amount']*strength
        parts = list(cv.split(self.rgb))
        for channel, scale in ((0, 1-spread), (2, 1+spread)):
            turn = np.array([[scale, 0, (self.width-1)/2*(1-scale)], [0, scale, (self.height-1)/2*(1-scale)]], 'f8')
            parts[channel] = cv.warpAffine(parts[channel], turn, (self.width, self.height),
                                           flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP, borderMode=cv.BORDER_REPLICATE)
        self.rgb = cv.merge(parts)

    def diffusion(self, v, strength):
        around = self.mean(self.plane(lambda rows: np.maximum(self.rgb[rows], 0)**2, 3), .006+.05*v['radius'])

        def part(rows):
            near, squared = around[rows], np.maximum(self.rgb[rows], 0)**2
            share = .55*v['amount']*strength*(1-v['blacks']*(1-_smooth(self.light(np.sqrt(near))/.4)))
            self.rgb[rows] = np.sqrt(squared+share[..., None]*(near-squared))
        self.each(part)

    def bloom(self, v, strength):
        lights, reach = self.lights(v['threshold']), .006+.05*v['radius']
        glow = self.cv.addWeighted(self.blur(lights, reach), .6, self.blur(lights, reach*3.5), .4, 0)
        self.add_light(glow, bloom_colour(v)*np.float32(1.5*v['amount']*strength))

    def anamorphic(self, v, strength):
        lights, reach = self.lights(v['threshold'], grey=True), .04+.36*v['length']
        streak = self.cv.addWeighted(self.blur(lights, reach, .0022), .5, self.blur(lights, reach*.3, .0014), .5, 0)
        self.add_light(streak, streak_colour(v)*np.float32(5*v['amount']*strength))

    def vignette(self, v, strength):
        half_x, half_y, power = vignette_shape(v, self.width/self.height)
        x, y = (np.abs(self.x)/half_x)**power/2, (np.abs(self.y)/half_y)**power/2
        soft = .06+.94*v['feather']

        def part(rows):
            share = strength*v['amount']*_smooth(((x+y[rows])**(1/power)-v['midpoint'])/soft)[..., None]    # the corners are 1 away
            rgb = self.rgb[rows]
            rgb -= share*(rgb if v['amount'] >= 0 else np.maximum(1-rgb, 0))
        self.each(part)

    # -- Post
    def halation(self, v, strength):
        lights, reach = self.lights(v['threshold'], grey=True), .003+.028*v['radius']
        glow = self.cv.addWeighted(self.blur(lights, reach), .65, self.blur(lights, reach*3), .35, 0)

        def room(rows):                                         # the light itself stays white
            return glow[rows]*(1-_smooth((self.light(np.clip(self.rgb[rows], 0, 1))-.55)/.45))
        self.add_light(self.plane(room), hue_rgb(v['hue'], .96)*np.float32(1.6*v['amount']*strength))

    def clarity(self, v, strength):
        grey = self.plane(lambda rows: self.light(np.clip(self.rgb[rows], 0, 1)))
        around = self.mean(grey, .004+.045*v['radius'])

        def part(rows):
            tone = grey[rows]
            detail = tone-around[rows]
            self.rgb[rows] += (5.6*v['amount']*strength*detail/(1+3*np.abs(detail))*tone*(1-tone))[..., None]
        self.each(part)

    def leak(self, v, strength):
        colours = hue_rgb(v['hue'], .82), .8*hue_rgb(v['hue']+22, .62)
        spots = [(np.exp(-2.2*a*(self.x-x)**2), np.exp(-2.2*a*(self.y-y)**2)) for x, y, a in leak_numbers(v, self.width/self.height, self.ms)]

        def part(rows):
            light = sum((across*down[rows])[..., None]*colour for (across, down), colour in zip(spots, colours))
            rgb = self.rgb[rows]
            rgb += np.float32(v['amount']*strength)*np.minimum(light, 1)*np.maximum(1-rgb, 0)
        self.each(part)

    def fade(self, v, strength):
        black, white = fade_ends(v)

        def part(rows):
            rgb = self.rgb[rows]
            rgb += np.float32(strength)*(black+np.clip(rgb, 0, 1)*(white-black)-rgb)
        self.each(part)

    def grain(self, v, strength):
        pixels, (ax, ay, bx, by), (fine, coarse), amplitude = grain_numbers(v, strength, self.height, self.ms)
        tile = _noise(v['color'])

        def part(rows):
            noise = np.float32(fine)*self._tile(tile, pixels, ax, ay, rows)
            if coarse:
                noise += np.float32(coarse)*self._tile(tile, pixels*COARSE, bx, by, rows)
            rgb = self.rgb[rows]
            grey = self.light(np.clip(rgb, 0, 1))
            dark = 1-grey
            share = amplitude*(v['shadows']*dark*dark+2*v['midtones']*grey*dark+v['highlights']*grey*grey)
            rgb += share[..., None]*noise.reshape(*share.shape, -1)
        self.each(part)

    def _tile(self, tile, pixels, left, top, rows):
        """The strip ``rows`` of the tile at ``pixels`` per grain, repeated past its sides."""
        first, last = math.floor((rows.start+.5)/pixels), math.floor((rows.stop-.5)/pixels)+1
        wide = math.floor((self.width-.5)/pixels)+2
        part = tile[np.arange(top+first, top+last+1) % TILE][:, np.arange(left, left+wide) % TILE]
        if pixels == 1:
            return part[:rows.stop-rows.start, :self.width]
        turn = np.array([[1/pixels, 0, .5/pixels], [0, 1/pixels, (rows.start+.5)/pixels-first]], 'f8')
        return self.cv.warpAffine(part, turn, (self.width, rows.stop-rows.start), flags=self.cv.INTER_LINEAR | self.cv.WARP_INVERSE_MAP,
                                  borderMode=self.cv.BORDER_REPLICATE)


ABERRATION, OBJECT_FEATHER, COARSE = .009, .06, 2.6


def atlas_of(table):
    """The blue planes of a table side by side: (side, side * side, 3)."""
    side = len(table)
    return np.ascontiguousarray(table.transpose(1, 0, 2, 3).reshape(side, side*side, 3))


def bloom_colour(values):
    warm = .35*values['warmth']
    return np.array([1+warm, 1., 1-warm], 'f4')


def streak_colour(values):
    return .25+.75*hue_rgb(values['hue'], .85)


def vignette_shape(values, aspect):
    """Half axes of the oval in heights, and the power that squares its corners."""
    half, circle = aspect/2, math.hypot(aspect/2, .5)/math.sqrt(2)
    share = max(0., values['roundness'])
    return half+(circle-half)*share, .5+(circle-.5)*share, 2+4*max(0., -values['roundness'])


def hue_matrix(degrees):
    """Turn every hue, keep the lightness."""
    turn, (r, g, b) = math.radians(degrees), LUMA.tolist()
    c, s = math.cos(turn), math.sin(turn)
    return np.array([[r+c*(1-r)-s*r, g-c*g-s*g, b-c*b+s*(1-b)],
                     [r-c*r+s*.143, g+c*(1-g)+s*.140, b-c*b-s*.283],
                     [r-c*r-s*(1-r), g-c*g+s*g, b+c*(1-b)+s*b]], 'f4')


def fade_ends(values):
    black = .17*values['amount']*tint_gain(values['hue'], values['color'])
    return black.astype('f4'), np.float32(1-.07*values['amount'])


_parsed = {}                # id of a list of mask records -> (the list, its masks); an edit makes a new list


def _object_masks(records):
    from ..timeline.object_masks import ObjectMask
    known = _parsed.get(id(records))
    if known is None or known[0] is not records or len(known[1]) != len(records):
        known = records, tuple(ObjectMask.from_dict(row) for row in records)
        while len(_parsed) >= 4:
            _parsed.pop(next(iter(_parsed), None), None)
        _parsed[id(records)] = known
    return known[1]


def object_share(masks, values, source_ms, size):
    """The chosen masks (all of them without a choice) at one moment, as bytes; None when there are none."""
    found = None
    for mask in _object_masks(masks) if masks else ():
        if values['mask_id'] and mask.id != values['mask_id']:
            continue
        if mask.active_at(source_ms or 0):
            alpha = mask.alpha(source_ms or 0, size)
            found = alpha if found is None else np.maximum(found, alpha)
    return found


def chain(work):
    """The tools as steps: neighbouring colour tools share one table."""
    steps = []
    for item in work:
        if item[0] not in ('primary', 'grade', 'print', 'lut'):
            steps.append(item)
        elif steps and steps[-1][0] == 'table':
            steps[-1][1].append(item)
        else:
            steps.append(('table', [item]))
    return steps


def render(frame, raw, local_ms=0, *, masks=None, source_ms=None, backend='auto', session=None):
    """``frame`` (RGB or RGBA bytes, straight alpha) with the look; always a new array, alpha untouched.

    ``backend``: 'numpy', 'gpu' (RuntimeError when it cannot), or 'auto': the GPU once its process answers.
    """
    if backend not in ('auto', 'numpy', 'gpu'):
        raise ValueError('未知调色后端')
    if frame.ndim != 3 or frame.shape[-1] not in (3, 4) or frame.dtype != np.uint8:
        raise ValueError('需要 RGB24 或 RGBA32 uint8 帧')
    spec = look_spec(raw)
    work = _working(spec)
    result = np.array(frame)
    if not work or not frame.size:
        return result
    if backend == 'gpu' or backend == 'auto' and frame.shape[0]*frame.shape[1] >= GPU_PIXELS:
        from . import effect_gpu
        session = session or effect_gpu.shared()
        if session.ready():
            from .looks_shaders import draw
            drawn = draw(session, frame, spec, work, local_ms, masks, source_ms)
            if drawn is not None:
                return drawn
        if backend == 'gpu':
            raise RuntimeError(getattr(session, 'error', '') or 'GPU 尚未就绪')
    picture = _Picture(frame, local_ms, masks, source_ms)
    for name, *rest in chain(work):
        getattr(picture, name)(*rest)

    def finish(rows):
        share = np.float32(spec['strength'])
        if picture.limit is not None:
            share = share*picture.limit[rows][..., None]
        before = frame[rows, :, :3].astype('f4')
        out = np.clip(picture.rgb[rows], 0, 1)
        out *= 255
        out -= before
        out *= share
        out += before
        result[rows, :, :3] = np.rint(out, out=out)
    picture.each(finish)
    return result
