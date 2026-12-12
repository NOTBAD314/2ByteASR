"""Lottie animations (``.json`` / ``.lottie``) as timeline layers (2026-12-11, motion workbench M4).

``load`` reads a file as untrusted data, ``convert`` turns it into a ``Plan``: one entry per timeline
layer, bottom first, with the clip's transform, keyframes, parent and drawing, and ``notes`` saying per
layer what was left out or done another way. ``import_command`` puts a plan on the timeline in one undo
step. Pure Python apart from that last step, no Qt; ``lottie_export`` is the way back and shares the
constants here.

How things map:

* A Lottie layer is one clip. Shape layers become shape layers (``content_shapes``), solids colour
  mattes, images pool pictures, text layers text layers (``content_text``), null layers the app's control
  layers. All clips read their keys on one clock, composition time, so nothing drifts.
* A layer's own transform stays on the clip with its curves. *Groups inside* a shape layer have no place of
  their own in a shape document, so their transforms are baked into the points: exactly, with the original
  curve, where the points move in straight lines (a moved or scaled group), as keys sampled per frame and
  thinned where they do not (a turning group). One clip per layer keeps the stacking order, trims and
  the layer's own opacity right; splitting a group off into a clip of its own would break all three.
* Parents: the app carries a child by ``parent now x inverse(parent at rest)``. ``rest`` is simply the
  parent's pose where its Lottie matrix is the identity, so a child keeps its Lottie values as they are. A
  mirrored layer (negative scale, which a clip cannot have) mirrors its drawing instead and hands the
  mirror on to its children; a layer whose anchor moves gets one control layer more.
* Precompositions are expanded: a nest in this app is a rendered video (``nested_sequences``), which would
  make an import wait for renders and freeze what is inside. A control layer holds the precomposition's own
  transform.
* Repeaters, offsets, rounded corners, zig zags, pucker, twist and merged paths become path effects of the item
  (``shape_operators``), their lengths and places taken to layer pixels like the points. An item trims last,
  Lottie in the order written; a gradient keeps its line or circle.
* Easing handles become ``bezier:`` curves per dimension, hold keys ``hold``; the three handles that are
  exactly a quadratic get their old names back. Movement along a curved spatial path is sampled per frame.

Limits (``MAX_*``) hold for every file; pictures are only taken from inside the file or from its own folder,
never from the network.
"""
from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import io
import json
import math
import re
import uuid
import zipfile
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import content_shapes as cs
from . import easing, shape_operators
from .layer_placement import IDENTITY, inverse, point, then

SUFFIXES = ('.json', '.lottie')
MARK = 'x2byteasr'                  # our own notes in a file we wrote; other programs skip unknown keys
GLOW_NAME = '2ByteASR glow'

MAX_BYTES = 96 * 2 ** 20            # the file itself, and everything unpacked from a .lottie
MAX_JSON = 48 * 2 ** 20
MAX_ENTRIES = 2000
MAX_RATIO = 400                     # unpacked / packed of one large entry
MAX_NODES = 3_000_000
MAX_NESTING = 80
MAX_CLIPS = 200
MAX_PRECOMP = 12                    # precompositions inside each other
MAX_GROUPS = 32                     # groups inside each other
MAX_MS = 6 * 3600 * 1000
MAX_IMAGE = 32 * 2 ** 20
MAX_IMAGE_SIDE = 16384
MAX_IMAGE_PIXELS = 64_000_000
STILL_SIDE = 4096                   # what the app keeps of a still picture
MAX_NUMBERS = 4_000_000             # numbers in baked path keys, whole file
MAX_SAMPLES = 1500                  # per baked stretch
MAX_STAGES = 12                     # colours of one animated colour
PICTURE_SIDE = 8192
PICTURE_PIXELS = 16_700_000
LEAST_SCALE = .01                   # what a clip's scale can hold
TOLERANCE = .05                     # px, thinning sampled keys

BLENDS = ('normal', 'multiply', 'screen', 'overlay', 'darken', 'lighten', 'colorDodge', 'colorBurn', 'hardLight',
          'softLight', 'difference', 'exclusion', 'hue', 'saturation', 'color', 'luminosity', 'addition', 'hardMix')
CAPS = {1: 'butt', 2: 'round', 3: 'square'}
JOINS = {1: 'miter', 2: 'round', 3: 'bevel'}
STYLES = ('fl', 'st', 'gf', 'gs')
PATHS = ('sh', 'rc', 'el', 'sr')
OPERATORS = {'rd': 'round', 'rp': 'repeater', 'op': 'offset', 'pb': 'pucker', 'zz': 'zigzag', 'tw': 'twist', 'mm': 'merge'}
MERGES = {1: 'merge', 2: 'add', 3: 'subtract', 4: 'intersect', 5: 'exclude'}


class LottieError(ValueError):
    """The file cannot be used at all; the text is for the user."""


@dataclass(frozen=True)
class Note:
    """Something that did not come over as it was. ``kind``: ``skipped`` (left out) or ``changed`` (done
    another way), ``detail`` (other keys, the same picture). ``text`` is a Chinese template for ``i18n.tr`` with ``values``."""
    layer: str
    text: str
    kind: str = 'skipped'
    values: tuple = ()

    @property
    def arguments(self):
        return dict(self.values)

    def plain(self):
        return self.text.format(**self.arguments)


class Notes(list):
    def add(self, layer, text, kind='skipped', **values):
        note = Note(str(layer or ''), text, kind, tuple(sorted(values.items())))
        if note not in self:
            self.append(note)

    def changed(self, layer, text, **values):
        self.add(layer, text, 'changed', **values)

    def detail(self, layer, text, **values):
        self.add(layer, text, 'detail', **values)


# ---------------------------------------------------------------- reading the file

@dataclass
class Source:
    """A parsed animation and a way to its pictures."""
    data: dict
    name: str
    folder: Path | None = None
    packed: dict = field(default_factory=dict)          # name in the .lottie -> bytes


def looks_like(data) -> bool:
    """Whether a parsed ``.json`` is a Lottie animation (any other JSON may be dropped on the app)."""
    return (isinstance(data, dict) and isinstance(data.get('layers'), list)
            and all(_is_number(data.get(key)) for key in ('w', 'h', 'fr', 'op')))


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse(raw: bytes):
    if len(raw) > MAX_JSON:
        raise LottieError('这个 Lottie 文件太大了')

    def whole(text):
        return int(text) if len(text) < 19 else float(text)

    def refuse(_text):
        raise ValueError('not a number')
    try:
        data = json.loads(raw.decode('utf-8-sig'), parse_int=whole, parse_constant=refuse)
    except RecursionError:
        raise LottieError('这个 Lottie 文件嵌套太深') from None
    except (ValueError, UnicodeDecodeError):
        raise LottieError('这个文件不是有效的 JSON') from None
    nodes, stack = 0, [(data, 1)]
    while stack:
        item, depth = stack.pop()
        children = item.values() if isinstance(item, dict) else item if isinstance(item, list) else ()
        nodes += len(children)
        if depth > MAX_NESTING:
            raise LottieError('这个 Lottie 文件嵌套太深')
        if nodes > MAX_NODES:
            raise LottieError('这个 Lottie 文件太大了')
        stack.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
    return data


def _unpack(raw: bytes):
    """The entries of a ``.lottie`` that matter, read into memory with every size checked while reading."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, ValueError, NotImplementedError, EOFError):
        raise LottieError('这个 .lottie 文件打不开（不是有效的压缩包）') from None
    entries, total = {}, 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            raise LottieError('这个 .lottie 里的文件太多')
        for info in infos:
            name = info.filename.replace('\\', '/')
            parts = PurePosixPath(name).parts
            if info.is_dir() or not parts or name.startswith('/') or '..' in parts or ':' in name:
                continue
            if parts[0] not in ('manifest.json', 'animations', 'a', 'images', 'i'):
                continue
            if info.flag_bits & 1:
                raise LottieError('这个 .lottie 加了密码，打不开')
            if info.file_size > MAX_JSON or total + info.file_size > MAX_BYTES or (
                    info.file_size > 2 ** 20 and info.file_size > MAX_RATIO * max(1, info.compress_size)):
                raise LottieError('这个 .lottie 解开后太大了')
            try:
                with archive.open(info) as stream:
                    content = stream.read(info.file_size + 1)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError) as error:
                raise LottieError('这个 .lottie 文件打不开（不是有效的压缩包）') from error
            except Exception as error:                  # zlib.error, lzma.LZMAError: not importable names everywhere
                raise LottieError('这个 .lottie 文件打不开（不是有效的压缩包）') from error
            if len(content) > info.file_size:
                raise LottieError('这个 .lottie 解开后太大了')
            total += len(content)
            entries[name] = content
    return entries


def _chosen(entries):
    """The animation a ``.lottie`` opens with: the manifest's, else the first."""
    files = [name for name in entries if name.endswith('.json') and name.split('/')[0] in ('animations', 'a')]
    if not files:
        raise LottieError('这个 .lottie 里没有动画')
    try:
        manifest = _parse(entries.get('manifest.json', b'{}'))
    except LottieError:
        manifest = {}
    wanted = []
    if isinstance(manifest, dict):
        initial = manifest.get('initial')
        wanted = [manifest.get('activeAnimationId'), initial.get('animation') if isinstance(initial, dict) else None]
        rows = manifest.get('animations')
        wanted += [row.get('id') for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    for identity in wanted:
        for name in files:
            if isinstance(identity, str) and PurePosixPath(name).stem == identity:
                return name
    return files[0]


def load(path) -> Source:
    """The animation in ``path``; ``LottieError`` with a reason for the user when it is none."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise LottieError('这个 Lottie 文件太大了')
        raw = path.read_bytes()
    except OSError:
        raise LottieError('这个文件读不出来') from None
    return read(raw, path.stem, path.parent)


def read(raw: bytes, name='Lottie', folder=None) -> Source:
    packed = {}
    if raw[:2] == b'PK':
        packed, folder = _unpack(raw), None
        raw = packed[_chosen(packed)]
    data = _parse(raw)
    if not looks_like(data):
        raise LottieError('这个文件不是 Lottie 动画')
    return Source(data, str(name)[:80] or 'Lottie', Path(folder) if folder is not None else None, packed)


@dataclass(frozen=True)
class Picture:
    """An image of the animation, checked: its bytes as the app will store them and its size in pixels."""
    data: bytes
    suffix: str
    width: int
    height: int


def _picture_bytes(source: Source, asset) -> bytes:
    """The bytes of an image asset: embedded, in the .lottie, or next to the file. Raises ValueError
    with the reason, a note template, when there are none."""
    name, folder = str(asset.get('p') or ''), str(asset.get('u') or '')
    if name.startswith('data:'):
        head, _, body = name.partition(',')
        if 'svg' in head[:64]:
            raise ValueError('图片是 SVG，读不了')
        if ';base64' not in head[:200] or len(body) > MAX_IMAGE * 4 // 3 + 4:
            raise ValueError('图片太大或格式不对')
        try:
            return base64.b64decode(body, validate=False)
        except (binascii.Error, ValueError):
            raise ValueError('图片太大或格式不对') from None
    if '://' in name or '://' in folder or name.startswith('//') or folder.startswith('//'):
        raise ValueError('图片在网上，不会自动下载')
    parts = PurePosixPath((folder.replace('\\', '/') + '/' + name.replace('\\', '/')).strip('/'))
    if not name or '..' in parts.parts or any(':' in part for part in parts.parts):
        raise ValueError('图片文件找不到')
    if source.packed:
        for candidate in (str(parts), f'images/{parts.name}', f'i/{parts.name}'):
            if candidate in source.packed:
                return source.packed[candidate]
        raise ValueError('图片文件找不到')
    if source.folder is None:
        raise ValueError('图片文件找不到')
    try:
        root = source.folder.resolve(strict=True)
        found = (root / Path(*parts.parts)).resolve(strict=True)
        found.relative_to(root)                         # links that lead out of the folder are not followed
        if not found.is_file() or found.stat().st_size > MAX_IMAGE:
            raise ValueError
        return found.read_bytes()
    except (OSError, ValueError, RuntimeError):
        raise ValueError('图片文件找不到') from None


def _picture(raw: bytes, flip=(False, False)) -> Picture:
    """The bytes checked as one still picture the app can keep, mirrored when asked."""
    from PIL import Image
    if len(raw) > MAX_IMAGE:
        raise ValueError('图片太大或格式不对')
    try:
        with Image.open(io.BytesIO(raw), formats=('PNG', 'JPEG', 'WEBP', 'BMP', 'GIF')) as image:
            width, height = image.size
            if not (1 <= width <= MAX_IMAGE_SIDE and 1 <= height <= MAX_IMAGE_SIDE and width * height <= MAX_IMAGE_PIXELS):
                raise ValueError('图片太大或格式不对')
            keep = image.format in ('PNG', 'JPEG') and max(width, height) <= STILL_SIDE and not any(flip)
            turned = image.format == 'JPEG' and (image.getexif().get(0x0112) or 1) != 1
            image.load()
            if keep and not turned:
                return Picture(raw, '.png' if image.format == 'PNG' else '.jpg', width, height)
            if turned:
                from PIL import ImageOps
                image = ImageOps.exif_transpose(image)
            image = image.convert('RGBA')
            if max(image.size) > STILL_SIDE:
                image.thumbnail((STILL_SIDE, STILL_SIDE), Image.Resampling.LANCZOS)
            if flip[0]:
                image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if flip[1]:
                image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            out = io.BytesIO()
            image.save(out, 'PNG')
            return Picture(out.getvalue(), '.png', *image.size)
    except ValueError:
        raise
    except Exception as error:                          # Pillow raises many kinds on a damaged picture
        raise ValueError('图片太大或格式不对') from error


# ---------------------------------------------------------------- values that move

def _number(value, default=0., low=-1e7, high=1e7):
    if isinstance(value, (list, tuple)):
        value = value[0] if value else default
    if not _is_number(value):
        return float(default)
    return min(high, max(low, float(value)))


def canonical(curve):
    """A curve as imports write it: the handles that are exactly one of the old quadratics by its name."""
    shape = easing.handles(curve)
    if shape is None or not str(curve).startswith(easing.PREFIX):
        return curve
    for name in ('ease-in', 'ease-out'):
        if all(abs(a - b) < 2e-4 for a, b in zip(shape, easing.LEGACY_HANDLES[name])):
            return name
    return easing.bezier(*shape)


def overshoots(curve):
    """Whether a curve leaves 0..1 on its way."""
    shape = easing.handles(curve)
    return shape is not None and not (0 <= shape[1] <= 1 and 0 <= shape[3] <= 1) and any(
        not -1e-4 <= easing.progress(step / 40, curve) <= 1.0001 for step in range(1, 40))


# Whether a path between two keys goes past the second one with such a curve (``content_shapes`` stops there).
PATHS_OVERSHOOT = cs.interpolate(dict(closed=False, pts=[[0.] * 6]), dict(closed=False, pts=[[1.] * 6]), 1.5)['pts'][0][0] > 1


@dataclass
class Key:
    ms: float
    value: tuple
    curves: tuple                           # one per dimension (or one for all)
    path: tuple | None = None               # spatial (out, in) tangents of the stretch that leaves this key

    def curve(self, dimension=0):
        return self.curves[min(dimension, len(self.curves) - 1)]


class Prop:
    """A Lottie property on the root clock: a still vector, or keys in milliseconds."""

    def __init__(self, value, keys=()):
        self.value = tuple(value)
        self.keys = list(keys)
        self._stamps = [key.ms for key in self.keys]
        self._lengths = {}

    @property
    def moves(self):
        return len(self.keys) > 1 and any(key.value != self.keys[0].value for key in self.keys) or any(
            key.path for key in self.keys)

    @property
    def curved(self):
        return any(key.path for key in self.keys)

    def values(self):
        return [key.value for key in self.keys] or [self.value]

    def at(self, ms, before=False):
        """The value at ``ms``; ``before``: just before it (a hold key at ``ms`` has not jumped yet)."""
        keys = self.keys
        if not keys:
            return self.value
        index = (bisect_left if before else bisect_right)(self._stamps, ms)
        if index == 0:
            return keys[0].value
        if index == len(keys):
            return keys[-1].value
        left, right = keys[index - 1], keys[index]
        if left.curve() == easing.HOLD:
            return left.value
        span = right.ms - left.ms
        fraction = (ms - left.ms) / span if span > 0 else 1.
        if left.path:
            return self._along(index - 1, easing.progress(fraction, left.curve()))
        return tuple(a + (b - a) * easing.progress(fraction, left.curve(number))
                     for number, (a, b) in enumerate(zip(left.value, right.value)))

    def _along(self, index, amount):
        """The point at ``amount`` of the arc length between key ``index`` and the next."""
        left, right = self.keys[index], self.keys[index + 1]
        (ox, oy), (ix, iy) = left.path
        (x0, y0), (x3, y3) = left.value[:2], right.value[:2]
        curve = (x0, y0), (x0 + ox, y0 + oy), (x3 + ix, y3 + iy), (x3, y3)
        lengths = self._lengths.get(index)
        steps = 128
        if lengths is None:
            lengths, last = [0.], curve[0]
            for step in range(1, steps + 1):
                here = cs.cubic_point(curve, step / steps)
                lengths.append(lengths[-1] + math.dist(last, here))
                last = here
            self._lengths[index] = lengths
        total = lengths[-1]
        if total <= 0 or amount <= 0 or amount >= 1:     # beyond the ends (an overshoot): on along the end's tangent
            end, other = (curve[0], curve[1]) if amount <= 0 else (curve[3], curve[2])
            run = math.dist(end, other)
            if total <= 0 or run < 1e-9 or amount in (0, 1):
                return tuple(end)
            over = (-amount if amount < 0 else amount - 1) * total / run
            return end[0] - (other[0] - end[0]) * over, end[1] - (other[1] - end[1]) * over
        target = amount * total
        slot = max(1, bisect_left(lengths, target))
        piece = lengths[slot] - lengths[slot - 1]
        t = (slot - 1 + ((target - lengths[slot - 1]) / piece if piece > 0 else 0)) / steps
        return cs.cubic_point(curve, t)

    def linear(self, scale, offset):
        """Every dimension times ``scale[i]`` plus ``offset[i]`` (missing ones unchanged)."""
        def moved(value):
            return tuple(number * (scale[i] if i < len(scale) else 1.) + (offset[i] if i < len(offset) else 0.)
                         for i, number in enumerate(value))

        def turned(tangent):
            return tuple(number * (scale[i] if i < len(scale) else 1.) for i, number in enumerate(tangent))
        return Prop(moved(self.value), [Key(key.ms, moved(key.value), key.curves,
                                            key.path and tuple(map(turned, key.path))) for key in self.keys])


class Split:
    """Position with X and Y keyed apart; quacks like a two-number ``Prop``."""
    curved = False

    def __init__(self, x: Prop, y: Prop):
        self.x, self.y = x, y
        self.value = x.value[0], y.value[0]
        self.keys = [*x.keys, *y.keys]

    @property
    def moves(self):
        return self.x.moves or self.y.moves

    def at(self, ms, before=False):
        return self.x.at(ms, before)[0], self.y.at(ms, before)[0]

    def linear(self, scale, offset):
        return Split(self.x.linear(scale[:1], offset[:1]), self.y.linear(scale[1:2], offset[1:2]))

    def part(self, dimension):
        return (self.x, self.y)[dimension]


def _still(*value):
    return Prop(value)


@dataclass
class Ks:
    """A layer's or a group's transform."""
    a: Prop = field(default_factory=lambda: _still(0., 0.))
    p: Prop | Split = field(default_factory=lambda: _still(0., 0.))
    s: Prop = field(default_factory=lambda: _still(100., 100.))
    r: Prop = field(default_factory=lambda: _still(0.))
    o: Prop = field(default_factory=lambda: _still(100.))
    sk: Prop = field(default_factory=lambda: _still(0.))
    sa: Prop = field(default_factory=lambda: _still(0.))

    @property
    def geometry(self):
        return [self.a, self.p, self.s, self.r, self.sk, self.sa]

    def matrix(self, ms=0., before=False):
        return affine(*(prop.at(ms, before) for prop in self.geometry))

    @property
    def plain(self):
        """No movement at all: the group is only a folder."""
        return not any(prop.moves for prop in self.geometry) and all(
            abs(a - b) < 1e-9 for a, b in zip(self.matrix(), IDENTITY))


def affine(anchor, position, scale, rotation, skew=(0.,), axis=(0.,)):
    """Lottie's layer matrix: away from the anchor, scaled, skewed, turned, moved to the position."""
    m = then((1, 0, 0, 1, -anchor[0], -anchor[1]), (scale[0] / 100, 0, 0, scale[1] / 100, 0, 0))
    if skew[0]:
        cos, sin = math.cos(math.radians(axis[0])), math.sin(math.radians(axis[0]))
        lean = math.tan(math.radians(max(-89.9, min(89.9, -skew[0]))))
        m = then(then(then(m, (cos, sin, -sin, cos, 0, 0)), (1, 0, lean, 1, 0, 0)), (cos, -sin, sin, cos, 0, 0))
    if rotation[0]:
        cos, sin = math.cos(math.radians(rotation[0])), math.sin(math.radians(rotation[0]))
        m = then(m, (cos, sin, -sin, cos, 0, 0))
    return then(m, (1, 0, 0, 1, position[0], position[1]))


def _thin(rows, tolerance):
    """Sampled rows ``[ms, vector, curve]`` without those a straight line between their neighbours gives."""
    if len(rows) < 3:
        return rows
    keep, stack = {0, len(rows) - 1}, [(0, len(rows) - 1)]
    while stack:
        first, last = stack.pop()
        (t0, v0, _c0), (t1, v1, _c1) = rows[first], rows[last]
        worst, where = tolerance, None
        for index in range(first + 1, last):
            ms, value, _curve = rows[index]
            fraction = (ms - t0) / (t1 - t0)
            error = max((abs(a + (b - a) * fraction - v) for a, b, v in zip(v0, v1, value)), default=0.)
            if error > worst:
                worst, where = error, index
        if where is not None:
            keep.add(where)
            stack += [(first, where), (where, last)]
    return [rows[index] for index in sorted(keep)]


def merged(rows):
    """Rows with ``ease-in`` then ``ease-out`` through the exact middle written as one ``ease-in-out``:
    the same motion by definition (an export writes it as the two halves, Lottie has no name for it)."""
    def middle(a, b, value):
        if isinstance(value, dict):
            return a['closed'] == value['closed'] and len(a['pts']) == len(b['pts']) == len(value['pts']) and all(
                middle(x, y, z) for x, y, z in zip(a['pts'], b['pts'], value['pts']))
        if isinstance(value, (list, tuple)):
            return all(middle(x, y, z) for x, y, z in zip(a, b, value))
        return abs((a + b) / 2 - value) <= 1e-3 * max(1., abs(b - a)) and (abs(b - a) < 1e-9 or abs((a + b) / 2 - value) <= 1e-3 * abs(b - a) + 1e-4)
    out, index = [], 0
    while index < len(rows):
        row = rows[index]
        if row[2] == 'ease-in' and index + 2 < len(rows):
            mid, end = rows[index + 1], rows[index + 2]
            if mid[2] == 'ease-out' and abs((row[0] + end[0]) / 2 - mid[0]) < .02 and middle(row[1], end[1], mid[1]):
                out.append([row[0], row[1], 'ease-in-out'])
                index += 2
                continue
        out.append(list(row))
        index += 1
    return out


def whole_ms(rows, shift):
    """Rows on whole milliseconds. Two keys in one millisecond are a jump: the first one ends 1 ms earlier."""
    rows = merged(rows)
    if len(rows) > cs.MAX_KEYS:
        step = len(rows) / cs.MAX_KEYS
        rows = [rows[int(index * step)] for index in range(cs.MAX_KEYS - 1)] + [rows[-1]]
    out = []
    for ms, value, curve in rows:
        ms = max(0, int(round(ms + shift)))
        if out and ms <= out[-1][0]:
            ms = out[-1][0]
            if len(out) > 1 and out[-2][0] < ms - 1 or len(out) == 1 and ms > 0:
                out[-1] = [ms - 1, out[-1][1], easing.HOLD]
            else:
                out.pop()
        out.append([ms, value, curve])
    return out


# ---------------------------------------------------------------- the plan

@dataclass
class Layer:
    """One clip to be. ``parent`` is another ``Layer``, ``rest`` its pose for the child."""
    kind: str                               # shape, text, null, solid, image
    name: str
    start: float = 0.                       # ms on the composition's clock
    end: float = 0.
    transform: dict = field(default_factory=dict)
    motion: dict = field(default_factory=dict)
    blend: str = 'normal'
    parent: 'Layer | None' = None
    rest: dict | None = None
    picture: tuple = (0, 0)                 # pixels of its generator picture
    content: dict | None = None
    color: str = '#000000'
    image: Picture | None = None
    crop: dict | None = None
    # for its children
    anchor: tuple = (0., 0.)                # px in the layer
    fraction: tuple = (.5, .5)              # the same, as the clip's anchor
    base: tuple = (1., 1.)                  # the clip scale that shows the layer at 100 %
    reach: float = 1.                       # largest scale, parents included


@dataclass
class Plan:
    name: str
    width: float
    height: float
    duration: int
    shift: int
    layers: list
    notes: Notes

    @property
    def skipped(self):
        return [note for note in self.notes if note.kind == 'skipped']

    @property
    def changed(self):
        return [note for note in self.notes if note.kind != 'skipped']

    @property
    def matters(self):
        """Whether the picture can differ, which is worth a message of its own."""
        return any(note.kind != 'detail' for note in self.notes)


@dataclass
class Carrier:
    """What a child hangs on: the parent layer, its pose for the child, and a mirror to pass on."""
    layer: Layer
    rest: dict
    flip: tuple = (False, False)
    anchor: tuple = (0., 0.)


@dataclass
class Scope:
    """A composition's clock (``ms = scale * frame + offset``), the window it shows in, and its size."""
    scale: float
    offset: float
    start: float
    end: float
    size: tuple

    def ms(self, frame):
        return self.scale * frame + self.offset


@dataclass
class _Path:
    raw: dict
    chain: list
    operators: list                         # ``_Operator``s, trims among them, the first applied first


@dataclass(eq=False)
class _Operator:
    raw: dict
    chain: list                             # the groups it is in
    below: frozenset                        # ids of the styles under it, which paint what it makes as one


@dataclass
class _Style:
    raw: dict
    chain: list
    name: str
    hidden: bool
    paths: list = field(default_factory=list)


def convert(source: Source, canvas=(1920, 1080), measure=None) -> Plan:
    """``source`` as timeline layers for a project of ``canvas`` pixels. ``measure(text layer)`` answers the
    kernel's ``layout_text`` as a dict, for where a title's first baseline is; without it that is estimated."""
    return _Importer(source, canvas, measure).run()


class _Importer:
    def __init__(self, source, canvas, measure):
        self.source, self.measure = source, measure
        self.canvas = max(1., float(canvas[0] or 1920)), max(1., float(canvas[1] or 1080))
        self.notes = Notes()
        self.numbers = 0
        self.count = 0
        self.name = ''                      # the layer being read, for notes
        self.scope = None
        data = source.data
        self.assets = {str(asset.get('id')): asset for asset in _dicts(data.get('assets')) if asset.get('id') is not None}
        self.slots = data.get('slots') if isinstance(data.get('slots'), dict) else {}
        self.version = _version(data.get('v'))
        blur = data.get('mb') if isinstance(data.get('mb'), dict) else {}
        self.shutter = min(360., max(0., _number(blur.get('sa'), 180.)))        # one shutter for the whole animation
        self.fonts = {str(row.get('fName')): row for row in _dicts((data.get('fonts') or {}).get('list')
                      if isinstance(data.get('fonts'), dict) else None)}

    # ---- the whole file
    def run(self):
        data = self.source.data
        width, height = _number(data['w']), _number(data['h'])
        rate, first, last = _number(data['fr']), _number(data.get('ip')), _number(data['op'])
        if not (1 <= width <= 16384 and 1 <= height <= 16384 and .1 <= rate <= 1000):
            raise LottieError('这个 Lottie 动画的画面尺寸或帧率不对')
        duration = (last - first) * 1000 / rate
        if not 1 <= duration <= MAX_MS:
            raise LottieError('这个 Lottie 动画的时长不对')
        self.frame = 1000 / rate
        wide, high = self.canvas
        scale = min(wide / width, high / height)
        self.fit = scale, (wide - width * scale) / 2, (high - height * scale) / 2
        scope = Scope(1000 / rate, -first * 1000 / rate, 0., duration, (width, height))
        layers = self._composition(data['layers'], scope, None, [], 0, ())
        if not layers:
            raise LottieError('这个 Lottie 动画里没有能带进来的图层')
        return self._finished(layers, duration, width, height)

    def _finished(self, layers, duration, width, height):
        lists = []
        for layer in layers:
            lists += [(layer.motion, name) for name in layer.motion]
            if layer.kind == 'shape':
                for item in layer.content['doc']['items']:
                    lists += [(item['keys'], name) for name in item['keys']]
                    lists += [(path, 'keys') for path in item['paths'] if path.get('keys')]
                    lists += [(op['keys'], name) for op in item.get('ops') or () for name in op['keys']]
            elif layer.kind == 'text':
                lists += [(item['keys'], name) for item in layer.content['doc'].get('animators', ()) for name in item['keys']]
        earliest = min((rows[0][0] for holder, name in lists if (rows := holder[name])), default=0.)
        # Keys before the composition starts: every clip's media starts that much earlier.
        shift = min(3_600_000, max(0, math.ceil(-earliest - 1e-6)))
        for holder, name in lists:
            holder[name] = whole_ms(holder[name], shift)
        duration = max(1, int(round(duration)))
        for layer in layers:
            layer.start = min(duration - 1, max(0, int(round(layer.start))))
            layer.end = min(duration, max(layer.start + 1, int(round(layer.end))))
            if layer.kind == 'shape':
                layer.content = cs.clean(layer.content)
            elif layer.kind == 'text':
                from . import content_text
                layer.content = content_text.clean(layer.content)
        return Plan(str(self.source.data.get('nm') or self.source.name)[:80], width, height, duration, shift, layers, self.notes)

    # ---- one composition
    def _composition(self, raws, scope, carrier, fades, depth, inside):
        """Its layers as ``Layer``s, bottom first, hanging on ``carrier``."""
        raws = _dicts(raws)
        by_index = {}
        for number, raw in enumerate(raws):
            if raw.get('ind') is not None:
                by_index.setdefault(raw.get('ind') if _is_number(raw.get('ind')) else None, number)
        parents = {by_index[raw['parent']] for raw in raws if _is_number(raw.get('parent')) and raw['parent'] in by_index}
        made, carriers, busy = {}, {}, set()
        from ..i18n import tr

        def build(number):
            if number in made:
                return carriers[number]
            raw = raws[number]
            name = _name(raw, str(tr('图层 {number}', number=number + 1)))
            busy.add(number)
            above = carrier
            if _is_number(raw.get('parent')) and raw['parent'] in by_index and len(busy) < MAX_GROUPS:
                parent = by_index[raw['parent']]
                if parent in busy:
                    self.notes.add(name, '父子级绕成了圈，父级没有带进来')
                else:
                    above = build(parent)
            busy.discard(number)
            self.name, self.scope = name, scope
            made[number], carriers[number] = self._layer(raw, name, scope, above, fades, depth, number in parents, inside)
            return carriers[number]

        for number in range(len(raws)):
            build(number)
        return [layer for number in reversed(range(len(raws))) for layer in made[number]]

    def _new(self, kind, name, scope, start=None, end=None):
        self.count += 1
        if self.count > MAX_CLIPS:
            raise LottieError('这个 Lottie 动画的图层太多，时间轴放不下')
        return Layer(kind, str(name)[:80], scope.start if start is None else start, scope.end if end is None else end)

    def _layer(self, raw, name, scope, carrier, fades, depth, is_parent, inside):
        """(clips bottom first, what children hang on) of one Lottie layer."""
        kind = raw.get('ty')
        start = max(scope.start, scope.ms(_number(raw.get('ip'), -1e7)))
        end = min(scope.end, scope.ms(_number(raw.get('op'), 1e7)))
        ks = self._transform(raw.get('ks'), name)
        mark = raw.get(MARK) if isinstance(raw.get(MARK), dict) else {}
        if mark.get('rest') and kind == 3 and carrier is not None and not any(prop.moves for prop in ks.geometry):
            folded = self._folded(ks, carrier)
            if folded is not None:
                return [], folded
        shown = end - start >= 1 and not raw.get('hd') and not raw.get('td') and kind != 3
        if shown:
            self._left_out(raw, name)
        if raw.get('td') and not raw.get('hd'):
            shown = False
        if not shown:
            if not is_parent:
                return [], carrier
            kind = 3
        if kind == 0:
            return self._precomposition(raw, name, ks, scope, carrier, fades, depth, is_parent, start, end, inside)
        extra = []
        if kind != 3 and kind in (1, 2, 4, 5):
            if ks.a.moves or kind in (1, 2, 5) and not self._holds(raw, kind, ks.a.value, scope):
                # A clip's anchor is a still place on its picture: a control layer carries the rest of the transform.
                null, carrier = self._null(name, Ks(p=ks.p, s=ks.s, r=ks.r, sk=ks.sk, sa=ks.sa), scope, carrier)
                extra, ks = null, Ks(p=ks.a.linear((-1., -1.), ()), o=ks.o)
                if ks.p.moves:
                    self.notes.detail(name, '锚点在动：多加了一个控制层来带动它')
            ks, flip = self._mirrored(ks, carrier, name)
            layer = {1: self._solid, 2: self._image, 4: self._shape, 5: self._text}[kind](raw, name, ks, flip, scope, carrier)
            if layer is not None:
                if raw.get('mb') and layer.kind in ('shape', 'text'):
                    layer.content['doc']['shutter'] = self.shutter
                layer.start, layer.end = start, end
                layer.blend = self._blend(raw.get('bm'), name)
                self._fade(layer, [ks.o, *fades])
                self._hide_when_tiny(layer, ks)
                return [*extra, layer], Carrier(layer, _rest(layer, self), flip, layer.anchor)
            if not is_parent:
                return [], carrier
        elif kind != 3:
            self.notes.add(name, {13: '摄像机没有带进来', 6: '声音没有带进来'}.get(kind, '这种图层（类型 {kind}）没有带进来'),
                           **({} if kind in (6, 13) else dict(kind=kind)))
            if not is_parent:
                return [], carrier
        null, carrier = self._null(name, ks, scope, carrier)
        return [*extra, *null], carrier

    def _left_out(self, raw, name):
        """Notes for what a layer has and this app does not, whatever kind of layer it is."""
        if raw.get('tt'):
            self.notes.add(name, '轨道遮罩没有带进来，图层完整显示')
        effects = [row for row in _dicts(raw.get('ef')) if row.get('en', 1) and _number(row.get('ty')) >= 20]
        if effects:
            self.notes.add(name, '效果没有带进来：{names}', names='、'.join(str(row.get('nm') or row.get('ty'))[:30] for row in effects[:6]))
        if any(not row.get('hd') for row in _dicts(raw.get('sy'))):
            self.notes.add(name, '图层样式（投影、发光等）没有带进来')
        if raw.get('ddd'):
            self.notes.changed(name, '3D 图层按平面放置')
        if raw.get('ao'):
            self.notes.add(name, '沿路径自动转向没有带进来')
        if raw.get('mb') and raw.get('ty') not in (4, 5):      # shapes and text have it (``playback/layer_shutter``)
            self.notes.add(name, '运动模糊没有带进来')
        if raw.get('tm') is not None:
            self.notes.add(name, '时间重映射没有带进来，按原速播放')

    def _blend(self, value, name):
        index = int(_number(value))
        if 0 <= index < len(BLENDS):
            return BLENDS[index]
        self.notes.add(name, '混合模式不认识，按正常显示')
        return 'normal'

    def _precomposition(self, raw, name, ks, scope, carrier, fades, depth, is_parent, start, end, inside):
        asset = self.assets.get(str(raw.get('refId')))
        identity = str(raw.get('refId'))
        if asset is None or not isinstance(asset.get('layers'), list) or depth >= MAX_PRECOMP or identity in inside:
            self.notes.add(name, '预合成的内容找不到' if asset is None or not isinstance(asset.get('layers'), list)
                           else '预合成嵌套太深，没有带进来')
            return self._null(name, ks, scope, carrier) if is_parent else ([], carrier)
        stretch = _number(raw.get('sr'), 1.)
        if not .001 <= stretch <= 1000:
            self.notes.add(name, '倒放或异常的速度没有带进来，按原速播放')
            stretch = 1.
        inner = Scope(scope.scale * stretch, scope.ms(_number(raw.get('st'))), start, end,
                      (max(1., _number(raw.get('w'), scope.size[0])), max(1., _number(raw.get('h'), scope.size[1]))))
        layers = []
        if is_parent or not ks.plain:
            layers, carrier = self._null(name, ks, scope, carrier)
        if raw.get('masksProperties') and any(row.get('mode') != 'n' for row in _dicts(raw['masksProperties'])):
            self.notes.add(name, '预合成上的蒙版没有带进来')
        contents = self._composition(asset['layers'], inner, carrier, [*fades, ks.o] if ks.o.moves or ks.o.value[0] != 100 else fades,
                                     depth + 1, (*inside, identity))
        blend = self._blend(raw.get('bm'), name)
        drawn = [layer for layer in contents if layer.kind != 'null']
        if blend != 'normal' and drawn:
            if len(drawn) == 1 and drawn[0].blend == 'normal':
                drawn[0].blend = blend
            else:
                self.notes.add(name, '预合成的混合模式没有带进来')
        if len(drawn) > 1 and (ks.o.moves or ks.o.value[0] != 100):
            self.notes.changed(name, '预合成的不透明度分给了里面每一层，重叠的地方会透出来')
        return [*layers, *contents], carrier

    # ---- properties
    def _raw(self, raw):
        """A property after its slot, when it has one."""
        for _step in range(4):
            if isinstance(raw, dict) and raw.get('sid') is not None and str(raw['sid']) in self.slots:
                slot = self.slots[str(raw['sid'])]
                raw = slot.get('p') if isinstance(slot, dict) else None
            else:
                break
        return raw

    def _keyframes(self, raw):
        """The key dicts of an animated property, else None."""
        k = raw.get('k') if isinstance(raw, dict) else None
        if isinstance(k, list) and k and isinstance(k[0], dict) and 't' in k[0]:
            return sorted((key for key in _dicts(k) if _is_number(key.get('t'))), key=lambda key: key['t'])
        return None

    def prop(self, raw, default, size=None):
        """A property as a ``Prop`` of ``size`` numbers (as many as ``default``)."""
        raw = self._raw(raw)
        default = tuple(float(value) for value in default)
        size = size or len(default)
        if isinstance(raw, dict) and isinstance(raw.get('x'), str):
            self.notes.add(self.name, '表达式没有带进来，用的是它旁边存的数值')

        def vector(value):
            value = value if isinstance(value, (list, tuple)) else [value]
            return tuple(_number(value[i], default[i]) if i < len(value) else default[i] for i in range(size))
        keys = self._keyframes(raw)
        if keys is None:
            value = raw.get('k') if isinstance(raw, dict) else raw
            return Prop(default if value is None or isinstance(value, dict) else vector(value))
        return self._timed(keys, vector, size)

    def _timed(self, keys, vector, size, spatial=True):
        rows, last = [], None
        if len(keys) > 20000:
            raise LottieError('这个 Lottie 文件太大了')
        for number, key in enumerate(keys):
            start = key.get('s')
            if start is None:
                previous = keys[number - 1].get('e') if number else None
                start = previous if previous is not None else key.get('e')
            value = vector(start) if start is not None else last
            if value is None:
                continue
            last = value
            curves = self._curves(key, size) if number < len(keys) - 1 else ('linear',)
            path = None
            if spatial and size >= 2 and number < len(keys) - 1 and curves[0] != easing.HOLD:
                out, into = (tuple(_number(v) for v in (key.get(side) or [])[:2]) if isinstance(key.get(side), list) else ()
                             for side in ('to', 'ti'))
                if len(out) == len(into) == 2 and (any(out) or any(into)):
                    path = out, into
            rows.append(Key(self.scope.ms(_number(key['t'])), value, curves, path))
        for left, right in zip(rows, rows[1:]):                 # tangents along the straight line change nothing but speed
            if left.path and _straight(left.value, right.value, left.path):
                left.path = None
        if not rows:
            return Prop(vector(None) if size else ())
        return Prop(rows[0].value, rows) if len(rows) > 1 else Prop(rows[0].value)

    def _curves(self, key, size):
        if key.get('h'):
            return (easing.HOLD,)
        out, into = key.get('o'), key.get('i')
        if not isinstance(out, dict) or not isinstance(into, dict):
            return ('linear',)

        def part(side, axis, number, default):
            value = side.get(axis)
            if isinstance(value, list):
                value = value[min(number, len(value) - 1)] if value else None
            return _number(value, default)
        count = max((len(side.get(axis)) for side in (out, into) for axis in 'xy' if isinstance(side.get(axis), list)), default=1)
        curves = []
        for number in range(min(count, max(1, size))):
            x1, y1, x2, y2 = (part(out, 'x', number, 0.), part(out, 'y', number, 0.), part(into, 'x', number, 1.),
                              part(into, 'y', number, 1.))
            low, high = easing.Y_LIMIT
            if not (low - 1e-6 <= y1 <= high + 1e-6 and low - 1e-6 <= y2 <= high + 1e-6):
                self.notes.changed(self.name, '有的缓动冲得太远，收到了程序能存的范围')
            curves.append(canonical(easing.bezier(x1, y1, x2, y2)))
        return tuple(curves)

    def _position(self, raw):
        raw = self._raw(raw)
        if isinstance(raw, dict) and (raw.get('s') is True or isinstance(raw.get('x'), dict)) and 'k' not in raw:
            return Split(self.prop(raw.get('x'), (0.,)), self.prop(raw.get('y'), (0.,)))
        return self.prop(raw, (0., 0.))

    def _transform(self, raw, name, layer=True):
        raw = raw if isinstance(raw, dict) else {}
        ks = Ks(a=self.prop(raw.get('a'), (0., 0.)), p=self._position(raw.get('p')), s=self.prop(raw.get('s'), (100., 100.)),
                r=self.prop(raw.get('r') if raw.get('r') is not None else raw.get('rz'), (0.,)), o=self.prop(raw.get('o'), (100.,)),
                sk=self.prop(raw.get('sk'), (0.,)), sa=self.prop(raw.get('sa'), (0.,)))
        return ks

    def bake(self, props, function, tolerance, check=.02, overshoot=True):
        """``function(ms, before)`` (a vector depending on ``props``) as rows ``[ms, vector, curve]``; None
        when nothing it depends on moves. A stretch keeps its curve where the vector follows it in a
        straight line; elsewhere it is sampled once per frame and thinned. Without ``overshoot`` (what the keys
        are for stops at the next key's value) curves that pass it are sampled too."""
        moving = [prop for prop in _apart(props) if prop.moves]
        if not moving:
            return None
        stamps = []
        for ms in sorted({key.ms for prop in moving for key in prop.keys}):
            if not stamps or ms - stamps[-1] > 1e-6:
                stamps.append(ms)
        rows = []
        for t0, t1 in zip(stamps, stamps[1:]):
            v0, v1 = function(t0, False), function(t1, True)
            curves = set()
            for prop in moving:
                if prop.at(t0) == prop.at(t1, True) and not prop.curved:
                    index = bisect_right(prop._stamps, t0 + 1e-6)
                    if not 0 < index < len(prop.keys) or prop.keys[index - 1].value == prop.keys[index].value \
                            or prop.keys[index - 1].curve() == easing.HOLD:
                        continue
                index = bisect_right(prop._stamps, t0 + 1e-6) - 1
                key = prop.keys[index]
                if abs(key.ms - t0) > 1e-6 or index + 1 >= len(prop.keys) or abs(prop.keys[index + 1].ms - t1) > 1e-6:
                    curves.add(None)
                else:
                    following = prop.keys[index + 1].value
                    curves |= {key.curve(number) for number, (a, b) in enumerate(zip(key.value, following)) if a != b}
                    if key.path:
                        curves.add(None)
            jumps = function(t1, False) != v1
            if not curves:
                rows.append([t0, v0, easing.HOLD if jumps else 'linear'])
                continue
            if len(curves) == 1 and None not in curves and not jumps and len(v0) == len(v1):
                (curve,) = curves
                if curve != easing.HOLD and (overshoot or not overshoots(curve)) and all(
                        max((abs(a + (b - a) * easing.progress(f, curve) - v) for a, b, v in
                             zip(v0, v1, function(t0 + (t1 - t0) * f, False))), default=0.) <= check for f in (.21, .5, .83)):
                    rows.append([t0, v0, curve])
                    continue
            count = max(2, min(MAX_SAMPLES, math.ceil((t1 - t0) / self.frame)))
            self.numbers += count * len(v0)
            if self.numbers > MAX_NUMBERS:
                raise LottieError('这个 Lottie 动画的路径太复杂')
            last = max(t0 + (t1 - t0) * .5, t1 - 1) if jumps else t1
            # Sampled on whole milliseconds, where the keys will be stored.
            inner = sorted({round(t0 + (last - t0) * step / count) for step in range(1, count)})
            samples = [[ms, function(ms, False), 'linear'] for ms in (t0, *(ms for ms in inner if t0 + .5 < ms < last - .5), last)]
            if not jumps:
                samples[-1][1] = v1
            samples = _thin(samples, tolerance)
            rows += [*samples[:-1], [last, samples[-1][1], easing.HOLD]] if jumps else samples[:-1]
            if len(samples) > 2:
                self.sampled = True
        rows.append([stamps[-1], function(stamps[-1], False), 'linear'])
        return rows

    def lane(self, prop, dimension=0, scale=1., offset=0.):
        """One dimension of a ``Prop`` without spatial tangents as key rows, its own curves kept."""
        return [[key.ms, key.value[dimension] * scale + offset, key.curve(dimension)] for key in prop.keys]

    # ---- where a layer stands
    def _mirrored(self, ks, carrier, name):
        """(transform without negative scales and without the parent's mirror, what is mirrored in the layer)."""
        fx, fy = carrier.flip if carrier is not None else (False, False)
        ax, ay = carrier.anchor if carrier is not None else (0., 0.)
        p, r, s = ks.p, ks.r, ks.s
        if fx or fy:
            p = p.linear((-1. if fx else 1., -1. if fy else 1.), (2 * ax if fx else 0., 2 * ay if fy else 0.))
            if fx != fy:
                r = r.linear((-1.,), ())
        flip = []
        signs = []
        for number, inherited in enumerate((fx, fy)):
            values = [value[number] for value in s.values()]
            negative = min(values) < 0
            if negative and max(values) > 0:
                self.notes.changed(name, '缩放从正翻到负，翻面的那一段没有带进来')
                negative = False
            signs.append(-1. if negative else 1.)
            flip.append(negative != inherited)
        return Ks(ks.a, p, s.linear(signs, ()), r, ks.o, ks.sk, ks.sa), tuple(flip)

    def _null(self, name, ks, scope, carrier):
        """A control layer (and one more when its anchor moves) with this transform: ([layers], carrier)."""
        layers = []
        if ks.a.moves:
            layers, carrier = self._null(name, Ks(p=ks.p, s=ks.s, r=ks.r, sk=ks.sk, sa=ks.sa), scope, carrier)
            ks = Ks(p=ks.a.linear((-1., -1.), ()))
        ks, flip = self._mirrored(ks, carrier, name)
        if ks.sk.moves or ks.sk.value[0]:
            self.notes.add(name, '倾斜没有带进来')
        layer = self._new('null', name, scope)
        self._place(layer, ks, None, carrier)
        return [*layers, layer], Carrier(layer, _rest(layer, self), flip, layer.anchor)

    def _place(self, layer, ks, box, carrier):
        """The clip values for transform ``ks``. ``box`` is what the clip's picture covers in the layer
        (x, y, w, h); None for a control layer, whose picture is the canvas."""
        k, ox, oy = self.fit
        wide, high = self.canvas
        ax, ay = ks.a.value
        if box is None:
            fraction = tuple(min(1., max(0., value)) for value in ((ax * k + ox) / wide, (ay * k + oy) / high))
            base = 1., 1.
        else:
            pw, ph = layer.picture
            fitted = min(wide / pw, high / ph)
            base = box[2] * k / (pw * fitted), box[3] * k / (ph * fitted)
            fraction = tuple(min(1., max(0., value)) for value in ((ax - box[0]) / box[2], (ay - box[1]) / box[3]))
        layer.anchor, layer.fraction, layer.base = (ax, ay), fraction, base
        largest = max((abs(number) for value in ks.s.values() for number in value[:2]), default=100.) / 100
        layer.reach = largest * (carrier.layer.reach if carrier is not None else 1.)
        if carrier is not None:
            layer.parent, layer.rest = carrier.layer, carrier.rest
        px, py = ks.p.value
        sx, sy = ks.s.value
        layer.transform = dict(position_x=(px * k + ox) / wide, position_y=(py * k + oy) / high, scale_x=sx / 100 * base[0],
                               scale_y=sy / 100 * base[1], rotation=ks.r.value[0], anchor_x=fraction[0], anchor_y=fraction[1],
                               opacity=1.)
        motion = {}
        if isinstance(ks.p, Split):
            motion['position_x'] = self.lane(ks.p.x, 0, k / wide, ox / wide)
            motion['position_y'] = self.lane(ks.p.y, 0, k / high, oy / high)
        elif ks.p.curved:
            self.notes.detail(layer.name, '沿曲线移动：按每帧取点，画面不变，关键帧多一些')
            rows = self.bake([ks.p], ks.p.at, TOLERANCE)
            motion['position_x'] = [[ms, (value[0] * k + ox) / wide, curve] for ms, value, curve in rows]
            motion['position_y'] = [[ms, (value[1] * k + oy) / high, curve] for ms, value, curve in rows]
        elif ks.p.keys:
            motion['position_x'] = self.lane(ks.p, 0, k / wide, ox / wide)
            motion['position_y'] = self.lane(ks.p, 1, k / high, oy / high)
        if ks.s.keys:
            for number, field_name in enumerate(('scale_x', 'scale_y')):
                values = {key.value[number] for key in ks.s.keys}
                if len(values) > 1 or not ks.s.moves:
                    motion[field_name] = self.lane(ks.s, number, base[number] / 100)
        if ks.r.keys:
            motion['rotation'] = self.lane(ks.r)
        self._clamped(layer, motion)

    def _clamped(self, layer, motion):
        from .video_keyframes import FIELD_BY_KEY
        for field_name in ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation'):
            parameter = FIELD_BY_KEY[field_name]
            held = layer.transform[field_name]
            layer.transform[field_name] = round(parameter.clean(held), 8)
            worst = abs(held - layer.transform[field_name])
            for row in motion.get(field_name) or ():
                value = parameter.clean(row[1])
                worst = max(worst, abs(value - row[1]))
                row[1] = round(value, 8)
            if worst > (.02 if field_name.startswith('scale') else 1e-3):
                self.notes.changed(layer.name, '位置离画面太远，收到了程序能存的范围' if field_name.startswith('position')
                                   else '缩放太大，收到了程序能存的范围')
        layer.motion = {name: rows for name, rows in motion.items() if rows}

    def _fade(self, layer, fades):
        """The layer's opacity: its own times those of the precompositions around it."""
        def product(ms, before=False):
            value = 1.
            for prop in fades:
                value *= min(100., max(0., prop.at(ms, before)[0])) / 100
            return (value,)
        layer.transform['opacity'] = round(product(-1e12)[0], 6)
        active = [prop for prop in fades if prop.keys]
        if not active:
            return
        if len(active) == 1:
            rest = math.prod(min(100., max(0., prop.value[0])) / 100 for prop in fades if not prop.keys)
            rows = [[ms, min(1., max(0., value / 100)) * rest, curve] for ms, value, curve in self.lane(active[0])]
        else:
            rows = self.bake(active, product, .002, .004)
            rows = rows and [[ms, value[0], curve] for ms, value, curve in rows]
        if rows:
            layer.motion['opacity'] = [[ms, round(value, 6), curve] for ms, value, curve in rows]

    def _hide_when_tiny(self, layer, ks):
        """A clip cannot be smaller than 1 %, a Lottie layer often starts at 0: hidden while it is."""
        lows = [min((value[number] for value in ks.s.values()), default=100.) / 100 * layer.base[number] for number in (0, 1)]
        if min(lows) >= LEAST_SCALE - 1e-5:
            return

        def seen(ms):
            value = ks.s.at(ms)
            return min(value[0] * layer.base[0], value[1] * layer.base[1]) / 100 >= LEAST_SCALE - 1e-5
        if not ks.s.keys:
            layer.transform['opacity'] = 0.
            layer.motion.pop('opacity', None)
            return
        if layer.motion.get('opacity'):
            return
        rows, state, value = [], None, layer.transform['opacity']
        first, last = ks.s.keys[0].ms, ks.s.keys[-1].ms
        steps = max(2, min(MAX_SAMPLES, math.ceil((last - first) / self.frame)))
        before = first
        for step in range(steps + 1):
            ms = first + (last - first) * step / steps
            now = seen(ms)
            if state is None:
                rows.append([ms, value if now else 0., easing.HOLD])
            elif now != state:
                low, high = before, ms
                while high - low > .25:
                    middle = (low + high) / 2
                    low, high = (low, middle) if seen(middle) == now else (middle, high)
                rows.append([high, value if now else 0., easing.HOLD])
            state, before = now, ms
        if len(rows) > 1:
            rows[-1][2] = 'linear'
            layer.motion['opacity'] = rows
        else:
            layer.transform['opacity'] = rows[0][1]

    def _folded(self, ks, carrier):
        """The marked still null our export writes for a parent's pose at rest, taken back as that pose."""
        try:
            pose = inverse(ks.matrix())
        except ValueError:
            return None
        a, b, c, d = pose[:4]
        wide = math.hypot(a, b)
        if wide < 1e-9 or abs(a * c + b * d) > 1e-5 * wide * math.hypot(c, d):
            return None
        rest = _rest(carrier.layer, self, point(pose, *carrier.layer.anchor), (wide, (a * d - b * c) / wide),
                     math.degrees(math.atan2(b, a)))
        return Carrier(carrier.layer, rest, carrier.flip, carrier.anchor)

    # ---- kinds of layers
    def _holds(self, raw, kind, anchor, scope):
        """Whether the anchor lies on the picture a solid or an image has."""
        if kind == 5:
            left, top, width, height = self._page(raw, scope)
            return left <= anchor[0] <= left + width and top <= anchor[1] <= top + height
        if kind == 1:
            size = _number(raw.get('sw')), _number(raw.get('sh'))
        else:
            asset = self.assets.get(str(raw.get('refId'))) or {}
            size = _number(asset.get('w')), _number(asset.get('h'))
        return all(-1e-6 <= value <= side + 1e-6 for value, side in zip(anchor, size))

    def _solid(self, raw, name, ks, flip, scope, carrier):
        width, height = _number(raw.get('sw')), _number(raw.get('sh'))
        color = raw.get('sc')
        if width < 1 or height < 1 or not isinstance(color, str) or not cs._COLOR.fullmatch(color):
            self.notes.add(name, '色块的尺寸或颜色不对，没有带进来')
            return None
        k = self.fit[0]
        small = min(width * k / self.canvas[0], height * k / self.canvas[1]) < .05
        masked = _dicts(raw.get('masksProperties'))
        if small or width > PICTURE_SIDE or height > PICTURE_SIDE or width * height > PICTURE_PIXELS or ks.sk.moves or ks.sk.value[0]:
            # A clip's scale is measured against the canvas, so a tiny matte could not be shown small enough.
            item = dict(name=name, paths=[dict(type='rect', cx=width / 2, cy=height / 2, w=width, h=height, r=0.)],
                        fill=dict(on=True, color=color, opacity=1.), stroke=dict(on=False), trim={}, keys={})
            return self._drawn([item], raw, name, ks, flip, scope, carrier)
        layer = self._new('solid', name, scope)
        layer.color = color.lower()
        layer.picture = max(1, round(width)), max(1, round(height))
        ax, ay = ks.a.value                                     # a mirrored solid is the same solid
        ks.a = _still(width - ax if flip[0] else ax, height - ay if flip[1] else ay)
        self._place(layer, ks, (0., 0., width, height), carrier)
        layer.anchor = ax, ay
        self._mask(layer, masked, (0., 0., width, height), name, flip)
        return layer

    def _image(self, raw, name, ks, flip, scope, carrier):
        asset = self.assets.get(str(raw.get('refId')))
        if asset is None:
            self.notes.add(name, '图片文件找不到')
            return None
        try:
            picture = _picture(_picture_bytes(self.source, asset), flip)
        except ValueError as error:
            self.notes.add(name, str(error))
            return None
        width, height = _number(asset.get('w')) or picture.width, _number(asset.get('h')) or picture.height
        if ks.sk.moves or ks.sk.value[0]:
            self.notes.add(name, '倾斜没有带进来')
        layer = self._new('image', name, scope)
        layer.image, layer.picture = picture, (picture.width, picture.height)
        # Lottie fits a picture of another shape into its box by filling it; nearly all are the box's own shape.
        if abs(width / height - picture.width / picture.height) > .02 * width / height:
            self.notes.changed(name, '图片的宽高比和动画里写的不一样，按写的拉伸')
        ax, ay = ks.a.value
        ks.a = _still(width - ax if flip[0] else ax, height - ay if flip[1] else ay)
        self._place(layer, ks, (0., 0., width, height), carrier)
        layer.anchor = ax, ay
        self._mask(layer, _dicts(raw.get('masksProperties')), (0., 0., width, height), name, flip)
        return layer

    def _mask(self, layer, masks, box, name, flip=(False, False), matrix=None):
        """One still, sharp mask becomes the clip's crop shape; anything more is left out."""
        masks = [mask for mask in masks if mask.get('mode') != 'n']
        if not masks:
            return
        mask = masks[0]
        shape = self.prop_path(mask.get('pt'))
        simple = (len(masks) == 1 and mask.get('mode') in ('a', 's', 'i', None) and shape is not None and not shape[0].moves
                  and not shape[0].keys[1:] and self.prop(mask.get('o'), (100.,)).values() == [(100.,)]
                  and self.prop(mask.get('x'), (0.,)).values() == [(0.,)])
        if not simple or len(shape[0].value) < 18:
            self.notes.add(name, '蒙版没有带进来（只支持一个不动的蒙版），图层完整显示')
            return
        if any(any(value) for value in self.prop(mask.get('f'), (0., 0.)).values()):
            self.notes.add(name, '蒙版的羽化没有带进来，边缘是硬的')
        points, rows = shape[0].value, []
        for start in range(0, len(points), 6):
            row = []
            for x, y in zip(points[start:start + 6:2], points[start + 1:start + 6:2]):
                if matrix is not None:
                    x, y = point(matrix, x, y)
                fraction = (x - box[0]) / box[2], (y - box[1]) / box[3]
                row += [1 - value if turned else value for value, turned in zip(fraction, flip)]
            rows.append(row)
        if any(not -1e-4 <= value <= 1.0001 for row in rows for value in row[:2]):
            self.notes.changed(name, '蒙版伸到了图层画面外面，边上可能差一点')
        layer.crop = dict(dict(left=0., right=0., top=0., bottom=0., feather=0., zoom_to_fill=False), **_outlined(rows))
        if bool(mask.get('inv')) != (mask.get('mode') == 's'):
            layer.crop['invert'] = True

    def _shape(self, raw, name, ks, flip, scope, carrier):
        ax, ay = ks.a.value
        outer = IDENTITY
        if ks.sk.moves or ks.sk.value[0]:
            if any(prop.moves for prop in (ks.sk, ks.sa, ks.s)):
                self.notes.add(name, '会动的倾斜没有带进来')
            else:                               # still: part of the drawing, with the scale it comes after
                outer = affine((ax, ay), (0., 0.), ks.s.value, (0.,), ks.sk.value, ks.sa.value)
                ks.s = _still(100., 100.)
                outer = then(outer, (1, 0, 0, 1, ax, ay))
        if any(flip):
            x, y = (-1. if flag else 1. for flag in flip)
            outer = then(outer, (x, 0, 0, y, ax - x * ax, ay - y * ay))
        self.sampled = False
        items = self._items(_dicts(raw.get('shapes')), outer, name)
        if self.sampled:
            self.notes.detail(name, '组的转动烘进了路径：按每帧取点，关键帧多一些')
        if not items:
            self.notes.add(name, '里面没有能画的形状')
            return None
        return self._drawn(items, raw, name, ks, (False, False), scope, carrier, outer)

    def _drawn(self, items, raw, name, ks, flip, scope, carrier, outer=None):
        """A shape layer of ``items`` (layer pixels), on a picture that holds all they draw."""
        ax, ay = ks.a.value
        if any(flip):
            x, y = (-1. if flag else 1. for flag in flip)
            outer = x, 0., 0., y, ax - x * ax, ay - y * ay
            for item in items:
                item['paths'] = [transformed(path, outer) for path in item['paths']]
        if len(items) > cs.MAX_ITEMS:
            self.notes.add(name, '形状太多，只带进了最上面 {count} 个', count=cs.MAX_ITEMS)
            items = items[-cs.MAX_ITEMS:]
        masks = _dicts(raw.get('masksProperties'))
        mark = raw.get(MARK) if isinstance(raw.get(MARK), dict) else {}
        size, picture = _pair(mark.get('size'), 16384), _pixel_pair(mark.get('picture'))
        width, height = scope.size
        box = (0., 0., *size) if size else (0., 0., width, height)
        bounds = _bounds(items)
        for mask in masks:
            if mask.get('mode') != 'n' and (shape := self.prop_path(mask.get('pt'))) is not None and shape[0].value:
                points = shape[0].value
                bounds = _hull(bounds, min(points[0::6]), min(points[1::6]), max(points[0::6]), max(points[1::6]))
        if not (0 <= ax <= box[2] and 0 <= ay <= box[3]) or not size and not (
                bounds[0] >= -.5 and bounds[1] >= -.5 and bounds[2] <= width + .5 and bounds[3] <= height + .5):
            size = picture = None
            # Not what a shape document of the composition's size can show: a picture around the drawing and its anchor.
            left, top, right, bottom = _hull(bounds, ax, ay, ax, ay)
            grow_x, grow_y = max(0., width / 4 - (right - left)) / 2, max(0., height / 4 - (bottom - top)) / 2
            left, top, right, bottom = left - grow_x - 1, top - grow_y - 1, right + grow_x + 1, bottom + grow_y + 1
            if right - left > 16384 or bottom - top > 16384:
                self.notes.changed(name, '图层比能画的最大画面还大，远处的部分被裁掉')
                left, right = max(left, ax - 8192), min(right, ax + 8192)
                top, bottom = max(top, ay - 8192), min(bottom, ay + 8192)
            box = math.floor(left), math.floor(top), math.ceil(right) - math.floor(left), math.ceil(bottom) - math.floor(top)
            for item in items:
                item['paths'] = [transformed(path, (1, 0, 0, 1, -box[0], -box[1])) for path in item['paths']]
                for op in item.get('ops') or ():
                    if 'origin' in op:
                        op['origin'] = [-float(box[0]), -float(box[1])]
                for part in ('fill', 'stroke'):
                    if (item[part].get('gradient') or {}).get('box'):
                        x, y, *sides = item[part]['gradient']['box']
                        item[part]['gradient'] = dict(item[part]['gradient'], box=[x - box[0], y - box[1], *sides])
        layer = self._new('shape', name, scope)
        layer.content = dict(kind=cs.KIND, doc=dict(version=cs.VERSION, size=[box[2], box[3]], items=items))
        layer.picture = picture or self._pixels(box[2], box[3], ks, carrier)
        self._place(layer, ks, box, carrier)
        self._mask(layer, masks, box, name, matrix=outer)
        return layer

    def _pixels(self, width, height, ks, carrier):
        """How many pixels a drawing gets: as many as it covers on the canvas, also where it is scaled up."""
        largest = max((abs(number) for value in ks.s.values() for number in value[:2]), default=100.) / 100
        reach = largest * (carrier.layer.reach if carrier is not None else 1.)
        density = self.fit[0] * min(4., max(1., reach if reach > 1.05 else 1.))
        density = min(density, PICTURE_SIDE / width, PICTURE_SIDE / height, math.sqrt(PICTURE_PIXELS / (width * height)))
        return max(1, round(width * density)), max(1, round(height * density))

    # ---- inside a shape layer
    def prop_path(self, raw):
        """(Prop of the vertices as flat numbers, whether it is closed per key) of a path property, or None."""
        raw = self._raw(raw)
        if isinstance(raw, dict) and isinstance(raw.get('x'), str):
            self.notes.add(self.name, '表达式没有带进来，用的是它旁边存的数值')
        keys = self._keyframes(raw)
        if keys is None:
            shape = _vertices(raw.get('k') if isinstance(raw, dict) else None)
            return None if shape is None else (Prop(_flat(shape)), [(-math.inf, shape['closed'])])
        shapes = []
        for number, key in enumerate(keys):
            start = key.get('s')
            if start is None and number:
                start = keys[number - 1].get('e')
            shape = _vertices(start)
            shapes.append(shape or (shapes[-1] if shapes else None))
        usable = [shape for shape in shapes if shape is not None]
        if not usable:
            return None
        shapes = [shape or usable[0] for shape in shapes]
        count = max(len(shape['pts']) for shape in shapes)
        if any(len(shape['pts']) != count for shape in shapes):
            if min(len(shape['pts']) for shape in shapes) < 2 or count > cs.MAX_POINTS:
                self.notes.changed(self.name, '路径动画的点数对不上，只用了第一个形状')
                return Prop(_flat(shapes[0])), [(-math.inf, shapes[0]['closed'])]
            self.notes.changed(self.name, '路径动画各帧的点数不一样：补了点，形状不变，中间过程可能差一点')
            shapes = [cs.with_points(shape, count) for shape in shapes]
        by_key = {id(key): _flat(shape) for key, shape in zip(keys, shapes)}
        timed = self._timed([dict(key, s=[key]) for key in keys], lambda value: by_key[id(value[0])], 1, spatial=False)
        return timed, [(self.scope.ms(_number(key['t'])), shape['closed']) for key, shape in zip(keys, shapes)]

    def _walk(self, elements, chain, styles, operators, name, hidden, depth):
        """Collects ``self.styles`` (bottom first) with the paths each one paints.

        A fill or stroke paints the paths above it in its group, groups included; a trim or another
        operator changes them for every style. Lottie lists the topmost first, so this goes backwards."""
        if depth > MAX_GROUPS:
            self.notes.add(self.name, '组嵌套太深，里面的没有带进来')
            return
        for element in elements:
            if element.get('ty') == 'tr':
                ks = self._transform(element, name, layer=False)
                if not ks.plain or ks.o.moves or ks.o.value[0] != 100:
                    chain = [*chain, ks]
                break
        styles, operators = list(styles), list(operators)
        for element in reversed(elements):
            kind, off = element.get('ty'), bool(element.get('hd'))
            if kind == 'gr':
                self._walk(_dicts(element.get('it')), chain, [] if off else styles, operators, _name(element, name), hidden or off, depth + 1)
            elif kind in STYLES:
                style = _Style(element, chain, name or _name(element, ''), hidden)
                styles.append(style)
                self.styles.append(style)
            elif kind in PATHS:
                if off:
                    continue
                path = _Path(element, chain, operators)
                for style in styles:
                    style.paths.append(path)
            elif kind in ('tm', *OPERATORS) and not off:
                operators = [_Operator(element, chain, frozenset(map(id, styles))), *operators]

    def _items(self, elements, outer, name):
        """The shape document's items for a layer's ``shapes``, bottom first, with unfinished key rows."""
        self.styles, self.repeated = [], {}
        self._walk(elements, [], [], [], '', False, 0)
        sources, items, index = {}, [], 0
        styles = [style for style in self.styles if style.paths]
        for style in styles:
            style.paths.reverse()

        def same(a, b):
            return (a.hidden == b.hidden and len(a.paths) == len(b.paths) and all(x is y for x, y in zip(a.paths, b.paths))
                    and len(a.chain) == len(b.chain) and all(x is y for x, y in zip(a.chain, b.chain))
                    and not any((id(a) in operator.below) != (id(b) in operator.below) for path in a.paths for operator in path.operators))

        def is_fill(style):
            return style.raw['ty'] in ('fl', 'gf')
        while index < len(styles):
            style = styles[index]
            fill = stroke = glow = None
            if style.raw.get('nm') == GLOW_NAME and index + 1 < len(styles) and not is_fill(style) and any(
                    same(style, other) and not is_fill(other) and other.raw.get('nm') != GLOW_NAME for other in styles[index + 1:index + 3]):
                glow = style
                index += 1
                style = styles[index]
            first, second = style, styles[index + 1] if index + 1 < len(styles) else None
            fill, stroke = (first, None) if is_fill(first) else (None, first)
            if second is not None and same(first, second) and is_fill(first) != is_fill(second) and (
                    is_fill(first) or first.raw.get('hd') or second.raw.get('hd')) and not (
                    self._recolored(first) or self._recolored(second)):
                fill, stroke = (first, second) if is_fill(first) else (second, first)
                index += 1
            index += 1
            if (fill is None or fill.raw.get('hd')) and (stroke is None or stroke.raw.get('hd')) and not (fill and stroke):
                continue
            items += self._painted(fill, stroke, glow, outer, sources, f'形状 {len(items) + 1}')
        if any(count > 1 for count in self.repeated.values()):
            self.notes.changed(self.name, '一个中继器重复了几个形状：带进来后各自重复，叠在一起的地方前后可能不同')
        return items

    def _recolored(self, style):
        return style.raw['ty'] in ('fl', 'st') and self.prop(style.raw.get('c'), (0., 0., 0., 1.)).moves

    def _painted(self, fill, stroke, glow, outer, sources, title):
        """The items for one fill and/or stroke: one, or one per trim when its paths are trimmed apart."""
        style = fill or stroke
        item = dict(name=(style.name or title)[:80], visible=not style.hidden, keys={})
        rows = {}
        if fill is not None:
            color, ramp = self._color(fill.raw)
            item['fill'] = dict(on=not fill.raw.get('hd'), color=color, rule='evenodd' if fill.raw.get('r') == 2 else 'nonzero',
                                opacity=self._opacity(fill, rows, 'fill.opacity'))
        else:
            item['fill'], ramp = dict(on=False), None
        if stroke is not None:
            color, ramp_stroke = self._color(stroke.raw)
            ramp = ramp or ramp_stroke
            item['stroke'] = self._line(stroke, rows, outer)
            item['stroke'].update(color=color, opacity=self._opacity(stroke, rows, 'stroke.opacity'))
            if glow is not None:
                wide = self.prop(glow.raw.get('w'), (0.,)).values()[0][0] * self._spread(glow.chain, outer)
                item['stroke']['glow'] = round(max(0., wide - item['stroke']['width']), 4)
        else:
            item['stroke'] = dict(on=False)
        item['keys'] = rows
        for part, source in (('fill', fill), ('stroke', stroke)):
            if source is not None and (gradient := self._gradient(source, outer)) is not None:
                item[part]['gradient'] = gradient
        groups = []                                             # paths that share a trim and the other operators
        for path in style.paths:
            if not groups or [id(operator) for operator in groups[-1][0]] != [id(operator) for operator in path.operators]:
                groups.append((path.operators, []))
            groups[-1][1].append(path)
        if len(groups) > 1:
            if any(operator.raw['ty'] == 'mm' and _choice(operator.raw.get('mm')) != 1 for operators, _paths in groups for operator in operators):
                self.notes.changed(self.name, '合并路径跨着几组效果不同的路径，各组只和自己的合并')
            self.notes.changed(self.name, '同一个颜色下的路径修剪或效果不同，拆成了几个形状')
        made = []
        for operators, paths in groups:
            converted = []
            for path in paths:
                key = id(path)
                if key not in sources:
                    sources[key] = self._source(path, outer)
                if sources[key] is not None:
                    part = _marks(path.raw).get('part') is True
                    converted.append(dict(sources[key], part=True) if part and converted else sources[key])
            if not converted:
                continue
            if len(converted) > cs.MAX_PATHS:
                self.notes.add(self.name, '一个形状里的路径太多，只带进了前 {count} 条', count=cs.MAX_PATHS)
                converted = converted[:cs.MAX_PATHS]
            part = dict(item, paths=[dict(path, **({'keys': [list(row) for row in path['keys']]} if path.get('keys') else {}))
                                     for path in converted], keys={key: [list(row) for row in rows] for key, rows in item['keys'].items()})
            part['trim'], part['ops'] = self._operated(operators, style, part, outer)
            made.append(part)
        return self._stages(made, ramp, 'fill' if fill is not None else 'stroke') if ramp else made

    def _color(self, raw):
        """(#rrggbb, its Prop when it changes) of a style; a gradient gives the colour at its middle."""
        if raw['ty'] in ('gf', 'gs'):
            held = _marks(raw).get('color')
            if isinstance(held, str) and re.fullmatch('#[0-9a-fA-F]{6}', held):
                return held.lower(), None
            stops = self._ramp(raw)
            return min(stops, key=lambda row: abs(row[0] - .5))[1] if stops else '#000000', None
        color = self.prop(raw.get('c'), (0., 0., 0., 1.))
        if max(number for value in color.values() for number in value[:3]) > 1 and self.version < (4, 1, 9):
            color = color.linear((1 / 255, 1 / 255, 1 / 255), ())
        return _hex(color.value), color if color.moves else None

    def _ramp(self, raw):
        """``[[0..1, '#rrggbb', opacity], ...]`` of a gradient's colours and its separate opacities."""
        gradient = raw.get('g') if isinstance(raw.get('g'), dict) else {}
        count = int(_number(gradient.get('p'), 0., 0., 256.))
        if count < 1:
            return []
        numbers = self.prop(gradient.get('k'), (-1.,) * (count * 4 + 512))
        if numbers.moves:
            self.notes.add(self.name, '渐变的动画没有带进来，用的是开头的样子')
        flat = numbers.value
        colors = sorted(([min(1., max(0., flat[at])), flat[at + 1:at + 4]] for at in range(0, count * 4, 4)
                         if flat[at:at + 4] != (-1.,) * 4), key=lambda row: row[0])
        if not colors:
            return []
        clear = []
        for at in range(count * 4, len(flat) - 1, 2):
            if flat[at] < 0 or flat[at + 1] < 0:
                break
            clear.append([min(1., flat[at]), (min(1., flat[at + 1]),)])
        clear.sort(key=lambda row: row[0])

        def sides(rows, at):
            """The values just before and just after ``at``."""
            here = [value for place, value in rows if place == at]
            if here:
                return here[0], here[-1]
            before, after = ([row for row in rows if row[0] < at] or rows[:1])[-1], ([row for row in rows if row[0] > at] or rows[-1:])[0]
            part = 0. if after[0] <= before[0] else (at - before[0]) / (after[0] - before[0])
            value = tuple(a + (b - a) * min(1., max(0., part)) for a, b in zip(before[1], after[1]))
            return value, value
        stops = []
        for at in sorted({row[0] for row in (*colors, *clear)}):
            (first, last), (faint, fainter) = sides(colors, at), sides(clear, at) if clear else ((1.,), (1.,))
            stops.append([round(at, 6), _hex(first), round(faint[0], 6)])
            if (_hex(last), fainter) != (_hex(first), faint):
                stops.append([round(at, 6), _hex(last), round(fainter[0], 6)])
        if len(stops) > shape_operators.MAX_STOPS:
            self.notes.changed(self.name, '渐变的颜色太多，留下了 {count} 个', count=shape_operators.MAX_STOPS)
            last = shape_operators.MAX_STOPS - 1
            stops = [stops[round(number * (len(stops) - 1) / last)] for number in range(last + 1)]
        return stops if len(stops) > 1 else [stops[0], [1., *stops[0][1:]]]

    def _gradient(self, style, outer):
        """A gradient style as a shape document's gradient, its line or circle in layer pixels; None for a colour."""
        raw = style.raw
        if raw['ty'] not in ('gf', 'gs') or not (stops := self._ramp(raw)):
            return None
        begin, end = self._position(raw.get('s')), self._position(raw.get('e'))
        if begin.moves or end.moves:
            self.notes.add(self.name, '渐变的动画没有带进来，用的是开头的样子')
        matrix, moving = self._grouped(style.chain, outer)
        a, b, c, d, _e, _f = now = matrix(-1e12)
        (x0, y0), (x1, y1) = begin.at(-1e12)[:2], end.at(-1e12)[:2]
        x, y = point(now, x0, y0)
        far_x, far_y = point(now, x1, y1)
        if raw.get('t') == 2:
            if abs(self.prop(raw.get('h'), (0.,)).value[0]) > 1e-6:
                self.notes.changed(self.name, '圆形渐变的亮点不在圆心，改成了在圆心')
            if not _even(now):
                self.notes.changed(self.name, '组的横竖缩放不一样，圆形渐变按平均大小画')
            side = 2 * math.hypot(x1 - x0, y1 - y0) * math.sqrt(abs(a * d - b * c))
            out = dict(type='radial', stops=stops, angle=90., box=[x - side / 2, y - side / 2, side, side])
        else:
            along_x, along_y = d * (x1 - x0) - b * (y1 - y0), a * (y1 - y0) - c * (x1 - x0)        # its stripes' normal, when the group is uneven
            square = along_x ** 2 + along_y ** 2
            part = ((far_x - x) * along_x + (far_y - y) * along_y) / square if square > 1e-12 else 0.
            along_x, along_y = along_x * part, along_y * part
            length = math.hypot(along_x, along_y)
            angle = math.degrees(math.atan2(along_x, -along_y)) if length > 1e-9 else 90.
            side = length / (abs(math.sin(math.radians(angle))) + abs(math.cos(math.radians(angle))))      # a square whose corners the line ends at
            out = dict(type='linear', stops=stops, angle=round(angle, 4),
                       box=[x + along_x / 2 - side / 2, y + along_y / 2 - side / 2, side, side])
        mark = _marks(raw)
        if mark.get('own') is True:
            del out['box']
            if _is_number(mark.get('angle')):           # a shape without width has no line to read it from
                out['angle'] = _number(mark['angle'], 90., -36000., 36000.)
        elif any(prop.moves for prop in moving):
            self.notes.changed(self.name, '渐变跟着会动的组走：按形状自己的范围铺开')
            del out['box']
        else:
            out['box'] = [round(number, 6) for number in out['box']]
        return out

    def _grouped(self, chain, outer):
        """(``matrix(ms, before)`` from inside a chain of groups to layer pixels, the properties it depends on)."""
        def matrix(ms, before=False):
            found = outer
            for ks in chain:
                found = then(ks.matrix(ms, before), found)
            return found
        return matrix, [prop for ks in chain for prop in ks.geometry]

    def _operated(self, operators, style, item, outer):
        """(trim, path effects) of an item. Trims come last there: where the order matters, that is said."""
        trims = [operator for operator in operators if operator.raw['ty'] == 'tm']
        if len(trims) > 1:
            self.notes.add(self.name, '一条路径上有几个修剪，只带进了最里面的')
        trim, ops, as_one, seen = trims[0].raw if trims else None, [], False, False
        for operator in operators:
            raw, kind = operator.raw, OPERATORS.get(operator.raw['ty'])
            mark = _marks(raw)
            if kind is None:
                seen = True
                continue
            if kind == 'merge' and _choice(raw.get('mm')) == 1 and not mark.get('kept') and not any(op['type'] == 'repeater' for op in ops):
                continue                                    # one path already
            if seen and not mark.get('copies') and (kind != 'repeater' or trim.get('m') == 2):
                self.notes.changed(self.name, '「{operator}」原来在修剪之后，现在先做它再修剪', operator=shape_operators.TITLES[kind])
            op = dict(shape_operators.new_op(kind), keys={})
            getattr(self, f'_op_{kind}')(op, operator, outer)
            if kind in ('round', 'offset', 'zigzag') and not _even(self._grouped(operator.chain, outer)[0](-1e12)):
                self.notes.changed(self.name, '组的横竖缩放不一样：「{operator}」在拉伸之后才做，边角会有一点不同', operator=shape_operators.TITLES[kind])
            if kind == 'repeater':
                if id(style) in operator.below and not mark.get('copies'):      # painted as one path, the copies' opacities do not count
                    op.update(start_opacity=1., end_opacity=1.)
                    op['keys'] = {name: rows for name, rows in op['keys'].items() if not name.endswith('_opacity')}
                    as_one = True
                else:
                    self.repeated[id(operator)] = self.repeated.get(id(operator), 0) + 1
                    if item['stroke'].get('on') and any(abs(row[1] - 1) > .01 for name in ('scale_x', 'scale_y')
                                                        for row in op['keys'].get(name) or [(0, op[name])]):
                        self.notes.changed(self.name, '中继器越重复越大或越小时，描边的粗细不跟着变')
            elif kind == 'merge':
                as_one = False
            for name, (_default, low, high) in shape_operators.NUMBERS[kind].items():
                if name in op:
                    op[name] = round(min(high, max(low, op[name])), 8)
                if rows := op['keys'].get(name):
                    op['keys'][name] = [[ms, round(min(high, max(low, value)), 8), curve] for ms, value, curve in rows]
            ops.append(op)
        if as_one and any(item[part].get('on') and (item[part].get('gradient') or item[part]['opacity'] < 1 or item['keys'].get(f'{part}.opacity'))
                          for part in ('fill', 'stroke')):
            ops.append(dict(type='merge', mode='merge', id=uuid.uuid4().hex[:8], on=True, keys={}))
        if len(ops) > shape_operators.MAX_OPS:
            self.notes.add(self.name, '路径效果太多，只带进了前 {count} 个', count=shape_operators.MAX_OPS)
            ops = ops[:shape_operators.MAX_OPS]
        return self._trim(trim, item['keys']), ops

    def _set(self, op, name, prop, scale=1., chain=None, outer=IDENTITY):
        """A number of an operator; with ``chain`` it is a length, as long as the groups make it."""
        scales = [part for ks in chain or () for part in (ks.s, ks.sk, ks.sa)]
        if any(part.moves for part in scales):
            rows = self.bake([prop, *scales], lambda ms, before=False: (
                prop.at(ms, before)[0] * scale * self._spread(chain, outer, ms, before),), .02)
            op[name], op['keys'][name] = rows[0][1][0], [[ms, value[0], curve] for ms, value, curve in rows]
            return
        if chain is not None:
            scale *= self._spread(chain, outer)
        op[name] = prop.value[0] * scale
        if prop.keys:
            op['keys'][name] = self.lane(prop, 0, scale)

    def _point(self, op, names, prop, operator, outer, direction=False):
        """A point of the operator's group (or a way to go) in layer pixels; its two numbers are ``names``."""
        matrix, moving = self._grouped(operator.chain, outer)

        def where(ms, before=False):
            now = matrix(ms, before)
            return point((*now[:4], 0., 0.) if direction else now, *prop.at(ms, before)[:2])
        op[names[0]], op[names[1]] = where(-1e12)
        if rows := self.bake([prop, *moving], where, .02):
            for index, name in enumerate(names):
                if any(abs(row[1][index] - rows[0][1][index]) > 1e-9 for row in rows):
                    op['keys'][name] = [[ms, value[index], curve] for ms, value, curve in rows]
                else:
                    op[name] = rows[0][1][index]

    def _turning(self, operator, outer):
        """-1 where the groups mirror, so that a turn goes the other way."""
        a, b, c, d, _e, _f = self._grouped(operator.chain, outer)[0](-1e12)
        return -1. if a * d - b * c < 0 else 1.

    def _op_round(self, op, operator, outer):
        self._set(op, 'radius', self.prop(operator.raw.get('r'), (0.,)), 1., operator.chain, outer)

    def _op_offset(self, op, operator, outer):
        raw = operator.raw
        self._set(op, 'amount', self.prop(raw.get('a'), (0.,)), 1., operator.chain, outer)
        op['join'] = JOINS.get(_choice(raw.get('lj')), 'miter')
        self._set(op, 'miter', self.prop(raw.get('ml'), (4.,)))

    def _op_pucker(self, op, operator, outer):
        self._set(op, 'amount', self.prop(operator.raw.get('a'), (0.,)), .01)

    def _op_zigzag(self, op, operator, outer):
        raw = operator.raw
        self._set(op, 'size', self.prop(raw.get('s'), (0.,)), self._turning(operator, outer), operator.chain, outer)
        self._set(op, 'ridges', self.prop(raw.get('r'), (0.,)))
        op['smooth'] = self.prop(raw.get('pt'), (1.,)).value[0] == 2

    def _op_twist(self, op, operator, outer):
        self._set(op, 'angle', self.prop(operator.raw.get('a'), (0.,)), self._turning(operator, outer))
        self._point(op, ('center_x', 'center_y'), self._position(operator.raw.get('c')), operator, outer)
        op['origin'] = [0., 0.]

    def _op_merge(self, op, operator, outer):
        op['mode'] = MERGES.get(_choice(operator.raw.get('mm')), 'merge')

    def _op_repeater(self, op, operator, outer):
        raw = operator.raw
        pose = raw.get('tr') if isinstance(raw.get('tr'), dict) else {}
        self._set(op, 'copies', self.prop(raw.get('c'), (1.,)))
        self._set(op, 'offset', self.prop(raw.get('o'), (0.,)))
        self._set(op, 'rotation', turn := self.prop(pose.get('r'), (0.,)), self._turning(operator, outer))
        size = self.prop(pose.get('s'), (100., 100.))
        for index, name in enumerate(('scale_x', 'scale_y')):
            op[name] = size.value[index] / 100
            if size.keys:
                op['keys'][name] = self.lane(size, index, .01)
        self._set(op, 'start_opacity', self.prop(pose.get('so'), (100.,)), .01)
        self._set(op, 'end_opacity', self.prop(pose.get('eo'), (100.,)), .01)
        self._point(op, ('anchor_x', 'anchor_y'), self._position(pose.get('a')), operator, outer)
        self._point(op, ('x', 'y'), self._position(pose.get('p')), operator, outer, direction=True)
        op['origin'], op['above'] = [0., 0.], _choice(raw.get('m')) == 1
        now = self._grouped(operator.chain, outer)[0](-1e12)
        level = abs(now[1]) < 1e-6 * abs(now[0]) and abs(now[2]) < 1e-6 * abs(now[3])
        turns, uneven = any(value[0] for value in turn.values()), any(abs(value[0] - value[1]) > 1e-6 for value in size.values())
        if not (level and not turns or _even(now) and (level or not uneven)):
            self.notes.changed(self.name, '中继器在拉歪或转过的组里，每份的大小和角度可能差一点')

    def _stages(self, items, color, part):
        """A colour that changes, as one copy of the shape per colour, each fading in over the last."""
        keys = color.keys
        if len(keys) > MAX_STAGES:
            self.notes.add(self.name, '颜色动画的关键帧太多，只用了第一个颜色')
            return items
        self.notes.changed(self.name, '颜色动画换成了几层颜色依次淡入')
        out = []
        for item in items:
            out.append(item)
            for number, (left, right) in enumerate(zip(keys, keys[1:]), 2):
                if left.value == right.value:
                    continue
                stage = dict(item, name=f'{item["name"]} {number}'[:80], ops=copy.deepcopy(item['ops']), keys={key: [list(row) for row in rows] for key, rows in item['keys'].items()},
                            paths=[dict(path, **({'keys': [list(row) for row in path['keys']]} if path.get('keys') else {})) for path in item['paths']])
                stage[part] = dict(item[part], color=_hex(right.value))
                name = f'{part}.opacity'
                own = Prop((item[part]['opacity'],), [Key(ms, (value,), (curve,)) for ms, value, curve in stage['keys'].get(name) or ()])
                ramp = Prop((0.,), [Key(left.ms, (0.,), (left.curve(),)), Key(right.ms, (1.,), ('linear',))])
                rows = self.bake([own, ramp], lambda ms, before=False: (own.at(ms, before)[0] * min(1., max(0., ramp.at(ms, before)[0])),), .002, .004)
                stage['keys'][name] = [[ms, value[0], curve] for ms, value, curve in rows]
                out.append(stage)
        return out

    def _opacity(self, style, rows, name):
        """The style's opacity times its groups'; keys go into ``rows``."""
        props = [self.prop(style.raw.get('o'), (100.,)), *(ks.o for ks in style.chain)]
        active = [prop for prop in props if prop.keys]

        def product(ms, before=False):
            return (math.prod(min(100., max(0., prop.at(ms, before)[0])) / 100 for prop in props),)
        if len(active) == 1:
            still = math.prod(min(100., max(0., prop.value[0])) / 100 for prop in props if not prop.keys)
            rows[name] = [[ms, round(min(1., max(0., value / 100)) * still, 6), curve] for ms, value, curve in self.lane(active[0])]
        elif active and (baked := self.bake(active, product, .002, .004)):
            rows[name] = [[ms, round(value[0], 6), curve] for ms, value, curve in baked]
        return round(product(-1e12)[0], 6)

    def _spread(self, chain, outer, ms=-1e12, before=False):
        """How much a chain of groups enlarges a line."""
        matrix = outer
        for ks in chain:
            matrix = then(ks.matrix(ms, before), matrix)
        return math.sqrt(abs(matrix[0] * matrix[3] - matrix[1] * matrix[2]))

    def _line(self, style, rows, outer):
        raw, width = style.raw, self.prop(style.raw.get('w'), (0.,))
        scales = [prop for ks in style.chain for prop in (ks.s, ks.sk, ks.sa)]
        still = not any(prop.moves for prop in scales)
        spread = self._spread(style.chain, outer)
        for ks in style.chain:
            if any(min(abs(value[0]), abs(value[1])) and max(abs(value[0]), abs(value[1])) / min(abs(value[0]), abs(value[1])) > 1.05
                   for value in ks.s.values()):
                self.notes.changed(self.name, '组的横竖缩放不一样，描边按平均粗细画')
        if still:
            if width.keys:
                rows['stroke.width'] = self.lane(width, 0, spread)
        else:
            baked = self.bake([width, *scales], lambda ms, before=False: (
                width.at(ms, before)[0] * self._spread(style.chain, outer, ms, before),), .02)
            rows['stroke.width'] = [[ms, value[0], curve] for ms, value, curve in baked]
        dash, offset = [], None
        for part in _dicts(raw.get('d')):
            length = self.prop(part.get('v'), (0.,))
            if part.get('n') == 'o':
                offset = length
                continue
            if length.moves:
                self.notes.add(self.name, '虚线长短的动画没有带进来（偏移的动画可以）')
            dash.append(round(max(0., length.value[0]) * spread, 4))
        if offset is not None and offset.keys:
            rows['stroke.dash_offset'] = self.lane(offset, 0, spread)
        if not any(dash):
            dash = []
            rows.pop('stroke.dash_offset', None)
        for name in ('stroke.width', 'stroke.dash_offset'):
            if name in rows:
                rows[name] = [[ms, round(value, 6), curve] for ms, value, curve in rows[name]]
        miter = raw.get('ml2') if raw.get('ml2') is not None else raw.get('ml')
        return dict(on=not raw.get('hd'), width=round(width.value[0] * spread, 6), cap=CAPS.get(_number(raw.get('lc')), 'round'),
                    join=JOINS.get(_number(raw.get('lj')), 'round'), miter=max(1., self.prop(miter, (4.,)).value[0]), dash=dash[:32],
                    dash_offset=round(offset.value[0] * spread, 6) if offset is not None and dash else 0.)

    def _trim(self, raw, rows):
        if raw is None:
            return {}
        out = {}
        for name, key, default, scale in (('start', 's', 0., 100.), ('end', 'e', 100., 100.), ('offset', 'o', 0., 360.)):
            prop = self.prop(raw.get(key), (default,))
            out[name] = round(prop.value[0] / scale, 8)
            if prop.keys:
                rows[f'trim.{name}'] = [[ms, round(value, 8), curve] for ms, value, curve in self.lane(prop, 0, 1 / scale)]
        return dict(out, mode='individual' if raw.get('m') == 2 else 'simultaneous')

    def _source(self, path, outer):
        """A path element as a shape document's path source, in layer pixels, its groups baked in."""
        raw, kind = path.raw, path.raw['ty']
        matrix, geometry = self._grouped(path.chain, outer)
        if kind == 'sh':
            shape = self.prop_path(raw.get('ks'))
            if shape is None:
                return None
            outline, closed = shape
            props, vector = [outline], outline.at
        else:
            own, build = self._parametric(raw, kind)
            if not any(prop.moves for prop in own):
                source = build(-1e12)
                if not any(prop.moves for prop in geometry):
                    return transformed(source, matrix(-1e12))
            props, closed = own, [(-math.inf, True)]

            def vector(ms, before=False):
                return _flat(_outline(build(ms, before)))
        if not any(prop.moves for prop in (*props, *geometry)) and kind == 'sh' and not props[0].keys:
            return dict(type='path', closed=closed[0][1], pts=_rows(_mapped(vector(-1e12), matrix(-1e12))))
        stamps = [ms for ms, _closed in closed]
        rows = self.bake([*props, *geometry], lambda ms, before=False: _mapped(vector(ms, before), matrix(ms, before)), TOLERANCE,
                         overshoot=PATHS_OVERSHOOT)
        if rows is None:                        # keys that all hold the same shape
            rows = [[key.ms, _mapped(key.value, matrix(key.ms)), key.curve()] for key in props[0].keys]
        keys = [[ms, dict(closed=closed[max(0, bisect_right(stamps, ms + 1e-6) - 1)][1], pts=_rows(value)), curve] for ms, value, curve in rows]
        return dict(type='path', closed=keys[0][1]['closed'], pts=keys[0][1]['pts'], keys=keys)

    def _parametric(self, raw, kind):
        """(its properties, ``build(ms)`` -> path source) of a rectangle, ellipse or star."""
        place = self._position(raw.get('p'))
        turned = {'reverse': True} if raw.get('d') == 3 else {}
        if kind in ('rc', 'el'):
            size, corner = self.prop(raw.get('s'), (0., 0.)), self.prop(raw.get('r'), (0.,)) if kind == 'rc' else _still(0.)
            rounded = corner.moves or size.moves and any(value[0] > 0 for value in corner.values())

            def build(ms, before=False):
                (x, y), (w, h) = place.at(ms, before)[:2], (abs(value) for value in size.at(ms, before)[:2])
                if kind == 'el':
                    return dict(type='ellipse', cx=x, cy=y, rx=w / 2, ry=h / 2, **turned)
                r = corner.at(ms, before)[0]
                if rounded:                     # always eight vertices, so that keys match
                    w, h, r = max(w, .001), max(h, .001), max(r, .0004)
                return dict(type='rect', cx=x, cy=y, w=w, h=h, r=max(0., r), **turned)
            return [place, size, corner], build
        points = self.prop(raw.get('pt'), (5.,))
        if points.moves:
            self.notes.add(self.name, '星形角数的动画没有带进来')
        names = dict(rotation=('r', 0.), outer=('or', 0.), outer_round=('os', 0.), inner=('ir', 0.), inner_round=('is', 0.))
        props = {name: self.prop(raw.get(key), (default,)) for name, (key, default) in names.items()}

        def build(ms, before=False):
            (x, y), now = place.at(ms, before)[:2], {name: prop.at(ms, before)[0] for name, prop in props.items()}
            return dict(type='star', cx=x, cy=y, points=max(3, min(100, math.floor(points.value[0]))), polygon=raw.get('sy') == 2,
                        rotation=now['rotation'], outer=abs(now['outer']), inner=abs(now['inner']),
                        outer_round=now['outer_round'] / 100, inner_round=now['inner_round'] / 100, **turned)
        return [place, *props.values()], build

    # ---- text
    def _text(self, raw, name, ks, flip, scope, carrier):
        try:
            from .content_text import KIND
        except ImportError:
            self.notes.add(name, '文字图层没有带进来')
            return None
        if any(flip):
            self.notes.add(name, '文字的镜像没有带进来')
        if ks.sk.moves or ks.sk.value[0]:
            self.notes.add(name, '倾斜没有带进来')
        document = self._words(raw.get('t') if isinstance(raw.get('t'), dict) else {}, name, scope)
        if document is None:
            return None
        mark = raw.get(MARK) if isinstance(raw.get(MARK), dict) else {}
        picture = _pixel_pair(mark.get('picture'))
        left, top, width, height = self._page(raw, scope)
        document['doc']['frame']['x'] -= left
        document['doc']['frame']['y'] -= top
        document['doc']['size'] = [width, height]
        self._baseline(document, mark)
        layer = self._new('text', name, scope)
        layer.content = dict(document, kind=KIND)
        layer.picture = picture or self._pixels(width, height, ks, carrier)
        self._place(layer, ks, (left, top, width, height), carrier)
        self._mask(layer, _dicts(raw.get('masksProperties')), (left, top, width, height), name)
        return layer

    def _page(self, raw, scope):
        """What a title's picture covers in its layer: (x, y, w, h). Lottie starts the first line at the layer's
        origin, so a picture of the composition's size at the origin would cut the words off; this one is a
        little larger and lies around them."""
        mark = raw.get(MARK) if isinstance(raw.get(MARK), dict) else {}
        size, origin = _pair(mark.get('size'), 16384), mark.get('origin')
        if size and isinstance(origin, list) and len(origin) == 2:
            return -_number(origin[0]), -_number(origin[1]), *size
        words = raw.get('t') if isinstance(raw.get('t'), dict) else {}
        rows = _dicts((words.get('d') or {}).get('k') if isinstance(words.get('d'), dict) else None)
        style = rows[0].get('s') if rows and isinstance(rows[0].get('s'), dict) else {}
        width, height = min(16000., scope.size[0] * 1.25), min(16000., scope.size[1] * 1.25)
        box, corner = _pair(style.get('sz'), 1e5), style.get('ps')
        if box:
            x, y = (_number(corner[0]), _number(corner[1])) if isinstance(corner, list) and len(corner) > 1 else (0., 0.)
            width, height = min(16000., max(width, box[0] * 1.1)), min(16000., max(height, box[1] * 1.1))
            return x + box[0] / 2 - width / 2, y + box[1] / 2 - height / 2, width, height
        across = {0: .08, 1: .92, 2: .5}.get(int(_number(style.get('j'))), .08)
        return -width * across, -height * .4, width, height

    def _words(self, raw, name, scope):
        """The text document of a Lottie text layer (its frame still measured from the first baseline)."""
        from . import content_text as ct
        rows = _dicts((raw.get('d') or {}).get('k') if isinstance(raw.get('d'), dict) else None)
        styles = [row.get('s') for row in rows if isinstance(row.get('s'), dict)]
        if not styles or not str(styles[0].get('t') or '').strip():
            self.notes.add(name, '文字图层里没有字')
            return None
        if len(styles) > 1 and any(style != styles[0] for style in styles):
            self.notes.add(name, '文字内容的变化没有带进来，用的是第一段文字')
        style = styles[0]
        words = str(style['t']).replace('\r\n', '\n').replace('\r', '\n').replace('\x03', '\n')
        if style.get('ca') == 1:
            words = words.upper()
        size = min(4000., max(1., _number(style.get('s'), 48.)))
        face = self.fonts.get(str(style.get('f'))) or {}
        family = str(face.get('fFamily') or style.get('f') or '').strip() or ct.DEFAULT_FONT['family']
        look = str(face.get('fStyle') or '')
        fill, line = style.get('fc'), style.get('sc')
        wide = _number(style.get('sw'))
        paint = dict(fill=dict(on=isinstance(fill, list) and bool(fill), color=_hex(fill), opacity=1.))
        if isinstance(line, list) and line and wide > 0:
            paint['strokes'] = [dict(on=True, color=_hex(line), opacity=1., width=wide / 2, join='round')]
            if style.get('of'):
                self.notes.changed(name, '文字描边在填充上面：只带进了外面一圈')
        justify = {0: 'start', 1: 'end', 2: 'center', 3: 'justify'}.get(int(_number(style.get('j'))), 'justify')
        box, corner = _pair(style.get('sz'), 1e5), style.get('ps')
        frame = dict(x=0., y=0., w=None, h=None, valign='top')
        if box:
            corner = corner if isinstance(corner, list) and len(corner) > 1 else (0., 0.)
            frame = dict(x=_number(corner[0]), y=_number(corner[1]), w=box[0], h=box[1], valign='top')
        if isinstance(raw.get('p'), dict) and raw['p'].get('m') is not None:
            self.notes.add(name, '沿路径排列的文字排成了直的')
        animators = [made for number, row in enumerate(_dicts(raw.get('a')), 1) if (made := self._animator(row, number, name)) is not None]
        return dict(doc=dict(version=ct.VERSION, size=list(scope.size), text=words[:ct.MAX_TEXT],
                             style=dict(font=dict(family=family, style=look), size=size, tracking=_number(style.get('tr')),
                                        baseline=_number(style.get('ls'))),
                             para=dict(align=justify, leading=min(10., max(.1, _number(style.get('lh'), size * 1.2) / size))),
                             frame=frame, paint=paint, animators=animators[:ct.MAX_ANIMATORS]))

    def _baseline(self, document, mark):
        """Moves the frame up from the first baseline, where Lottie measures, to the first line's top."""
        frame = document['doc']['frame']
        if mark.get('valign') in ('top', 'middle', 'bottom'):
            frame['valign'] = mark['valign']
        if frame['w'] is None:
            from . import content_text as ct
            down, block = first_line(ct.clean(dict(kind=ct.KIND, doc=dict(document['doc'], animators=[]))), self.measure)
            frame['y'] += {'top': 0., 'middle': block / 2, 'bottom': block}[frame['valign']] - down

    def _animator(self, raw, number, name):
        from . import content_text as ct
        ranged, look = raw.get('s') if isinstance(raw.get('s'), dict) else {}, raw.get('a') if isinstance(raw.get('a'), dict) else {}
        known = {'p', 's', 'r', 'o', 't', 'fc', 'a', 'fo'}
        if set(look) - known:
            self.notes.add(name, '逐字动画里的倾斜、描边、模糊等没有带进来')
        if 'a' in look and any(any(value) for value in self.prop(look['a'], (0., 0.)).values()):
            self.notes.add(name, '逐字动画的锚点没有带进来')
        if ranged.get('t') == 1:
            self.notes.add(name, '文字的表达式选择器没有带进来')
            return None
        keys = {}

        def take(source, key, target, default, scale=1., dimension=0, size=1):
            prop = self.prop(source.get(key), (default,) * size)
            if prop.keys:
                keys[target] = self.lane(prop, dimension, scale)
            return prop.value[dimension] * scale
        index = ranged.get('r') == 2
        selector = dict(based_on=ct.BASED_ON[min(3, max(0, int(_number(ranged.get('b'), 1)) - 1))], units=ct.UNITS[1 if index else 0],
                        shape=ct.SHAPES[min(5, max(0, int(_number(ranged.get('sh'), 1)) - 1))], random=bool(ranged.get('rn')),
                        start=take(ranged, 's', 'start', 0.), end=take(ranged, 'e', 'end', 100.), offset=take(ranged, 'o', 'offset', 0.),
                        amount=take(ranged, 'a', 'amount', 100.))
        for key, target, default in (('xe', 'ease_high', 0.), ('ne', 'ease_low', 0.), ('sm', 'smoothness', 100.)):
            prop = self.prop(ranged.get(key), (default,))
            if prop.moves:
                self.notes.add(name, '逐字动画选择器的缓动值动画没有带进来')
            selector[target] = prop.value[0]
        props = dict(ct.DEFAULT_PROPS)
        if 'p' in look:
            props.update(x=take(look, 'p', 'x', 0., 1., 0, 2), y=take(look, 'p', 'y', 0., 1., 1, 2))
        if 's' in look:
            props.update(scale_x=take(look, 's', 'scale_x', 100., .01, 0, 2), scale_y=take(look, 's', 'scale_y', 100., .01, 1, 2))
        for key, target, default, scale in (('r', 'rotation', 0., 1.), ('o', 'opacity', 100., .01), ('t', 'tracking', 0., 1.)):
            if key in look:
                props[target] = take(look, key, target, default, scale)
        if 'fc' in look:
            color = self.prop(look['fc'], (0., 0., 0., 1.))
            props['color'] = _hex(color.value)
            if color.moves:
                self.notes.add(name, '逐字动画的颜色变化只用了第一个颜色')
        mark = raw.get(MARK) if isinstance(raw.get(MARK), dict) else {}
        wiggle = mark.get('wiggle') if isinstance(mark.get('wiggle'), dict) else None
        if _is_number(mark.get('seed')):
            selector['seed'] = int(abs(mark['seed'])) % 2 ** 31
        try:
            return ct.clean_animator(dict(name=_name(raw, f'逐字动画 {number}'), range=selector, props=props, keys={}, wiggle=wiggle,
                                          pivot=mark.get('pivot') if mark.get('pivot') in ct.PIVOTS else 'char')) | dict(keys=keys)
        except (ValueError, TypeError):
            return None


def first_line(layer, measure=None):
    """(from the top of a title's lines to the first baseline, the height of all its lines) in its pixels:
    the kernel's numbers through ``measure``, else those of a usual font."""
    doc = layer['doc']
    size, leading = doc['style']['size'], doc['para']['leading']
    if measure is not None:
        try:
            layout = measure(layer)
            return layout['lines'][0]['baseline'] - layout['block'][1], layout['block'][3]
        except (KeyError, IndexError, TypeError, ValueError, RuntimeError, OSError):
            pass
    return size * ((leading - 1) / 2 + .88), size * leading * (doc['text'].count(chr(10)) + 1)


# ---------------------------------------------------------------- small helpers

def _dicts(value):
    """The objects of a list; one whose type is no name or number is none of ours."""
    return [item for item in value if isinstance(item, dict) and not isinstance(item.get('ty'), (list, dict))] if isinstance(value, list) else []


def _name(raw, default):
    value = raw.get('nm')
    return ''.join(letter for letter in str(value) if letter.isprintable())[:80].strip() or default if value else default


def _version(value):
    try:
        return tuple(int(part) for part in str(value).split('.')[:3]) or (5,)
    except ValueError:
        return (5,)


def _pair(value, most):
    if isinstance(value, list) and len(value) == 2 and all(_is_number(side) and 1 <= side <= most for side in value):
        return tuple(value)
    return None


def _pixel_pair(value):
    pair = _pair(value, PICTURE_SIDE)
    return (round(pair[0]), round(pair[1])) if pair and pair[0] * pair[1] <= PICTURE_PIXELS else None


def _marks(raw):
    return raw[MARK] if isinstance(raw.get(MARK), dict) else {}


def _choice(value):
    """A numbered choice, whatever a file has there."""
    return int(_number(value['k'] if isinstance(value, dict) and 'k' in value else 1 if value is None else value, 1.))


def _even(matrix):
    """Whether a matrix keeps circles round."""
    a, b, c, d = matrix[:4]
    size = math.hypot(a, b)
    return abs(size - math.hypot(c, d)) < 1e-3 * size and abs(a * c + b * d) < 1e-3 * size * size


def _hex(rgb):
    values = [_number(value) for value in (rgb if isinstance(rgb, (list, tuple)) else ())][:3]
    values += [0.] * (3 - len(values))
    return '#' + ''.join(f'{min(255, max(0, round(value * 255))):02x}' for value in values)


def _apart(props):
    return [part for prop in props for part in ((prop.x, prop.y) if isinstance(prop, Split) else (prop,))]


def _straight(start, end, path):
    """Whether spatial tangents lie on the straight line between the keys, pointing along it."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    for x, y in path[0], (-path[1][0], -path[1][1]):
        if length < 1e-9 and math.hypot(x, y) > 1e-6:
            return False
        if length >= 1e-9 and (abs(x * dy - y * dx) > 1e-3 * length or not -1e-3 * length <= (x * dx + y * dy) / length <= length * 1.001):
            return False
    return True


def _vertices(value):
    """``{'closed', 'pts'}`` (handles absolute) of a Lottie path value, None when it is none."""
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, dict) or not isinstance(value.get('v'), list):
        return None
    points, into, out = (value.get(key) if isinstance(value.get(key), list) else [] for key in 'vio')
    if len(points) > cs.MAX_POINTS:
        raise LottieError('这个 Lottie 动画的路径太复杂')

    def two(rows, index):
        row = rows[index] if index < len(rows) else None
        return (_number(row[0]), _number(row[1])) if isinstance(row, list) and len(row) > 1 else (0., 0.)
    rows = []
    for index in range(len(points)):
        (x, y), (ix, iy), (ox, oy) = two(points, index), two(into, index), two(out, index)
        rows.append([x, y, x + ix, y + iy, x + ox, y + oy])
    return dict(closed=bool(value.get('c')), pts=rows)


def _flat(shape):
    return tuple(float(number) for row in shape['pts'] for number in row)


def _rows(flat):
    return [[round(number, cs.DIGITS) for number in flat[start:start + 6]] for start in range(0, len(flat), 6)]


def _mapped(flat, matrix):
    if matrix == IDENTITY:
        return flat
    a, b, c, d, e, f = matrix
    out = []
    for index in range(0, len(flat), 2):
        x, y = flat[index], flat[index + 1]
        out += [a * x + c * y + e, b * x + d * y + f]
    return tuple(out)


def _outline(source):
    """A parametric source as a path, run the way it is drawn."""
    path = cs.source_to_path(source)
    return cs.reversed_path(path) if source.get('reverse') else path


def transformed(source, matrix):
    """A still or keyed path source under a still matrix: the same kind of shape where it stays one."""
    made = _transformed(source, matrix)
    return dict(made, part=True) if source.get('part') else made


def _transformed(source, matrix):
    a, b, c, d, e, f = matrix
    if all(abs(x - y) < 1e-12 for x, y in zip(matrix, IDENTITY)):
        kept = source
    elif source['type'] == 'path':
        kept = dict(source, pts=_rows(_mapped(_flat(source), matrix)))
        if source.get('keys'):
            kept['keys'] = [[ms, dict(value, pts=_rows(_mapped(_flat(value), matrix))), curve] for ms, value, curve in source['keys']]
        return kept
    else:
        upright = abs(b) < 1e-9 and abs(c) < 1e-9 and a > 0 and d > 0
        even = abs(a - d) < 1e-9 * max(1., abs(a)) and abs(b + c) < 1e-9 * max(1., abs(b)) and a * d - b * c > 0
        x, y = point(matrix, source['cx'], source['cy'])
        kind, size = source['type'], math.hypot(a, b)
        if kind == 'ellipse' and upright:
            kept = dict(source, cx=x, cy=y, rx=source['rx'] * a, ry=source['ry'] * d)
        elif kind == 'rect' and upright and (source['r'] == 0 or even):
            kept = dict(source, cx=x, cy=y, w=source['w'] * a, h=source['h'] * d, r=source['r'] * a)
        elif kind == 'star' and even:
            kept = dict(source, cx=x, cy=y, outer=source['outer'] * size, inner=source['inner'] * size,
                        rotation=source['rotation'] + math.degrees(math.atan2(b, a)))
        else:
            return dict(type='path', closed=True, pts=_rows(_mapped(_flat(_outline(source)), matrix)))
    if kept['type'] == 'star' and not (0 <= kept['outer_round'] <= 1 and 0 <= kept['inner_round'] <= 1):
        return dict(type='path', closed=True, pts=_outline(kept)['pts'])          # rounder than the card's slider goes
    return {name: round(value, 6) if isinstance(value, float) else value for name, value in kept.items()} if kept['type'] != 'path' else kept


def _outlined(rows):
    """A contour in picture fractions as a crop: the plain rectangle or ellipse when it is one, else a pen path."""
    if len(rows) == 4:
        left, top, right, bottom = min(row[0] for row in rows), min(row[1] for row in rows), max(row[0] for row in rows), max(row[1] for row in rows)
        edges = {name: round(min(100., max(0., value * 100)), 4) for name, value in
                 (('left', left), ('top', top), ('right', 1 - right), ('bottom', 1 - bottom))}

        def same(others):
            """Whether the rows are these, from any start and in either direction."""
            turned = [[row[0], row[1], row[4], row[5], row[2], row[3]] for row in reversed(others)]
            return any(all(abs(a - b) < 5e-4 for row, other in zip(rows, way[step:] + way[:step]) for a, b in zip(row, other))
                       for way in (others, turned) for step in range(4))
        if right > left and bottom > top:
            if same([[x, y] * 3 for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))]):
                return edges
            if same(cs.source_to_path(dict(type='ellipse', cx=(left + right) / 2, cy=(top + bottom) / 2, rx=(right - left) / 2, ry=(bottom - top) / 2))['pts']):
                return dict(edges, shape='ellipse')
    return dict(shape='pen', path=rows)


def _hull(bounds, left, top, right, bottom):
    return min(bounds[0], left), min(bounds[1], top), max(bounds[2], right), max(bounds[3], bottom)


def _bounds(items):
    """What the items can cover at any time: their control points and half their lines."""
    bounds = math.inf, math.inf, -math.inf, -math.inf
    for item in items:
        reach = 0.
        if item['stroke'].get('on'):
            widths = [item['stroke']['width'], *(row[1] for row in item['keys'].get('stroke.width') or ())]
            sharp = min(4., item['stroke'].get('miter', 4.)) if item['stroke'].get('join') == 'miter' else 1.
            reach = (max(widths) * sharp + item['stroke'].get('glow', 0.)) / 2
        own = math.inf, math.inf, -math.inf, -math.inf
        for path in item['paths']:
            shapes = [cs.source_to_path(path)] + [row[1] for row in path.get('keys') or ()]
            for shape in shapes:
                for row in shape['pts']:
                    own = _hull(own, min(row[0::2]), min(row[1::2]), max(row[0::2]), max(row[1::2]))
        if own[0] > own[2]:
            continue
        left, top, right, bottom = _spread_out(own, item.get('ops') or ())
        bounds = _hull(bounds, left - reach, top - reach, right + reach, bottom + reach)
    return bounds if bounds[0] <= bounds[2] else (0., 0., 1., 1.)


def _spread_out(bounds, ops):
    """The bounds after the path effects, at any time (looked at on their keys and half-way between)."""
    if not ops:
        return bounds
    stamps = sorted(shape_operators.key_times(ops)) or [0.]
    most = bounds
    for ms in (stamps + [(a + b) / 2 for a, b in zip(stamps, stamps[1:])])[:400]:
        now = bounds
        for op in shape_operators.frame_at(ops, ms, (), cs.sample_number):
            left, top, right, bottom = now
            kind = op['type']
            if kind == 'repeater':
                steps = [op['offset'] + number for number in range(min(300, math.ceil(op['copies'])))]
                for step in steps:
                    grown = [abs(scale) ** step if scale else 0. for scale in op['scale']]
                    (ax, ay), (px, py) = op['anchor'], op['position']
                    reach = affine((ax, ay), (ax + px * step, ay + py * step), [min(value, 1e3) * 100 for value in grown], (op['rotation'] * step,))
                    for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                        x, y = point(reach, x, y)
                        now = _hull(now, x, y, x, y)
                continue
            if kind == 'twist':
                x, y = op['center']
                far = max(math.hypot(a - x, b - y) for a in (left, right) for b in (top, bottom))
                now = _hull(now, x - far, y - far, x + far, y + far)
                continue
            grow = {'offset': lambda: max(0., op['amount']) * op['copies'] * (op['miter'] if op['join'] == 'miter' and op['miter'] < 5 else 1.),
                    'zigzag': lambda: abs(op['size']), 'wiggle': lambda: op['size'],
                    'pucker': lambda: abs(op['amount']) * math.hypot(right - left, bottom - top) / 2}.get(kind, lambda: 0.)()
            now = left - grow, top - grow, right + grow, bottom + grow
        most = _hull(most, *now)
    return most


def _rest(layer, importer, place=None, scale=(1., 1.), rotation=0.):
    """``layer``'s clip pose where its Lottie matrix is the identity (or puts its anchor at ``place``)."""
    k, ox, oy = importer.fit
    x, y = layer.anchor if place is None else place
    return dict(transform=dict(
        position_x=(x * k + ox) / importer.canvas[0], position_y=(y * k + oy) / importer.canvas[1],
        scale_x=layer.base[0] * scale[0], scale_y=layer.base[1] * scale[1], rotation=rotation,
        anchor_x=layer.fraction[0], anchor_y=layer.fraction[1], fit_mode='contain'))


# ---------------------------------------------------------------- onto the timeline

LABEL = '导入 Lottie 动画'


def lanes(layers):
    """A track number per layer, 0 the lowest: as few tracks as keep every pair that shows at the same
    time in order."""
    numbers = []
    for index, layer in enumerate(layers):
        numbers.append(max((numbers[below] + 1 for below in range(index)
                            if layers[below].start < layer.end and layer.start < layers[below].end), default=0))
    return numbers


def place(project, plan, position_ms, directory=None):
    """Adds ``plan`` to ``project`` (a working copy): its media in a bin of the pool, its layers on new
    tracks above all others. Returns [(track id, clip id)] bottom first."""
    from ..playback.adjustment_transform import BELOW
    from ..projects.studio_project import MediaAsset, VideoClip, VideoTransform, studio_data_root
    from .media_generators import GeneratorSpec
    from .studio_media_pool import create_video_track
    length = plan.duration + plan.shift
    start = max(0, int(position_ms))
    files, kept, placed, clips = {}, {}, [], {}
    folder = Path(directory) if directory is not None else studio_data_root() / 'generated-media'

    def picture_file(picture):
        digest = hashlib.sha256(picture.data).hexdigest()
        path = folder / f'lottie-{digest}{picture.suffix}'
        if not path.is_file():
            folder.mkdir(parents=True, exist_ok=True)
            temporary = folder / (uuid.uuid4().hex + '.tmp')
            temporary.write_bytes(picture.data)
            temporary.replace(path)
        return path, digest

    def asset_for(layer):
        wide, high = int(round(project.media.width or 1920)), int(round(project.media.height or 1080))
        key = {'null': ('adjustment', wide, high), 'image': ('image', id(layer.image)),
               'solid': ('matte', layer.color, *layer.picture)}.get(layer.kind, (layer.kind, *layer.picture))
        if key not in files:
            if layer.kind == 'image':
                path, digest = picture_file(layer.image)
                files[key] = MediaAsset('', str(path), '', digest, 5000,
                                        dict(width=layer.image.width, height=layer.image.height, fps=30., has_video=True), dict(has_audio=False))
            else:
                kind = {'null': 'adjustment', 'solid': 'matte'}.get(layer.kind, layer.kind)
                size = (wide, high) if layer.kind == 'null' else layer.picture
                files[key] = GeneratorSpec(kind, *((layer.color,) if kind == 'matte' else ()), width=size[0], height=size[1], duration_ms=length,
                                           **(dict(shape='path') if kind == 'shape' else {})).asset(directory)
        # One file, a pool entry per layer: the entry's name is what the timeline shows the clip by.
        base = files[key]
        found = kept.get((key, layer.name))
        if found is None:
            found = MediaAsset(('img-' if layer.kind == 'image' else 'gen-') + uuid.uuid4().hex, base.canonical_source, layer.name,
                               base.fingerprint, base.duration_ms, dict(base.video_metadata), dict(base.audio_metadata))
            found.validate()
            project.media_pool.append(found)
            kept[key, layer.name] = found
        return found

    if not project.video_tracks:
        create_video_track(project)                 # the main picture's own track stays the lowest
    numbers = lanes(plan.layers)
    tracks = [create_video_track(project, synchronize=False) for _number_ in range(max(numbers) + 1)]
    for layer, number in zip(plan.layers, numbers):
        clips[id(layer)] = 'clip-' + uuid.uuid4().hex[:12]
    for layer, number in zip(plan.layers, numbers):
        effects = {}
        if layer.kind == 'null':
            effects.update({'fxLayer': 'adjustment', BELOW: False})
        if layer.content is not None:
            effects[cs.KEY] = layer.content
        if layer.motion:
            effects['video_keyframes'] = layer.motion
        if layer.blend != 'normal':
            effects['blendMode'] = layer.blend
        if layer.crop:
            from ..playback import layer_crop
            if (crop := layer_crop.stored(layer.crop)) is not None:
                effects[layer_crop.KEY] = crop
        if layer.parent is not None:
            effects['parentRef'] = dict(kind='clip', clip_id=clips[id(layer.parent)], rest=layer.rest)
        clip = VideoClip(clips[id(layer)], asset_for(layer).asset_id, layer.start + plan.shift, layer.end + plan.shift,
                         start + layer.start, start + layer.end, audio_enabled=False, transform=VideoTransform(**layer.transform),
                         effects=effects)
        clip.validate()
        track = tracks[number]
        track.clips.append(clip)
        placed.append((track.id, clip.id))
    for track in tracks:
        track.clips.sort(key=lambda clip: clip.timeline_in_ms)
    from ..projects.studio_project import sync_linked_av_contract
    sync_linked_av_contract(project)
    organization = project.studio_state.setdefault('media_organization', {})
    bin_id = uuid.uuid4().hex
    organization.setdefault('bins', {})[bin_id] = plan.name
    organization.setdefault('members', {}).update({asset.asset_id: bin_id for asset in kept.values()})
    return placed


def import_command(project, plan, position_ms, directory=None):
    """(one undo step that adds ``plan`` at ``position_ms``, [(track id, clip id)] bottom first)."""
    from ..i18n import tr
    from .studio_media_commands import media_graph_command
    placed = []
    command = media_graph_command(project, tr(LABEL), lambda working: placed.extend(place(working, plan, position_ms, directory)))
    return command, placed
