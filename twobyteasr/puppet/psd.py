"""Read the layers of a Photoshop file (PSD and PSB), as a drawing program saves a character (no Qt).

Written from Adobe's published format ("Adobe Photoshop File Formats Specification"). Read are 8 bit and 16 bit (made
8) pictures in RGB or greyscale, raw, RLE and ZIP channels, each layer's place, opacity, fill and visibility, groups
(``lsct``: a hidden or faint group hides or fades its layers), names (``luni``), layer masks, also a group's, and
clipping layers. A file without layers gives its one picture.

Clipping. A clipped layer shows only where its base does. One that says by its name what part it is (an iris clipped
to the white of the eye) stays a layer of its own, its alpha multiplied with its base's. Any other (a shadow, a
highlight) is painted into what it lies on, its base and such layers, with its blend mode: it has to move with them.

What cannot come along is said in ``Drawing.notes``: another blend mode than normal on a layer that is not painted into
its base is drawn as normal, effects (strokes, glows) and adjustment layers are left out. A sheet of one colour under
everything is kept hidden: it is the paper the character was drawn on.

``CannotImport`` says in a sentence what is wrong with a file that cannot be read. Sizes in the file are checked
against its length and against ``PIXELS`` before anything is decoded, so a damaged file is neither a crash nor gigabytes.
"""
from __future__ import annotations

import logging
import mmap
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..i18n import tr
from .layers import CannotImport, Imported, Layer, document_from

PIXELS = 400_000_000                # of all layers together, 4 bytes each while they are read
LAYERS = 2000
_log = logging.getLogger(__name__)
_GREY, _RGB, _DUOTONE = 1, 3, 8
_LONG_IN_PSB = {b'LMsk', b'Lr16', b'Lr32', b'Layr', b'Mt16', b'Mt32', b'Mtrn', b'Alph', b'FMsk', b'lnk2', b'FEid',
                b'FXid', b'PxSD', b'cinf'}                      # their lengths have 8 bytes in a PSB
_ADJUSTMENTS = {b'levl', b'curv', b'brit', b'blnc', b'hue ', b'hue2', b'selc', b'thrs', b'nvrt', b'post', b'mixr',
                b'grdm', b'expA', b'vibA', b'phfl', b'clrL', b'blwh', b'CgEd', b'SoCo', b'GdFl', b'PtFl'}
_NORMAL = b'norm', b'pass', b'diss'
_PAINTED = {                        # what the blend modes make of the base's colour b and the layer's s, 0..1
    b'mul ': lambda b, s: b * s,
    b'scrn': lambda b, s: b + s - b * s,
    b'lddg': lambda b, s: np.minimum(b + s, 1),
    b'over': lambda b, s: np.where(b <= .5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s)),
    b'hLit': lambda b, s: np.where(s <= .5, 2 * b * s, 1 - 2 * (1 - b) * (1 - s)),
    b'sLit': lambda b, s: (1 - 2 * s) * b * b + 2 * s * b,
    b'dark': np.minimum, b'lite': np.maximum,
    b'lbrn': lambda b, s: np.maximum(b + s - 1, 0),
}


@dataclass
class Drawing:
    layers: list[Layer]             # the bottom one first
    canvas: tuple[int, int]         # width, height
    notes: list[str] = field(default_factory=list)


def load(path) -> Imported:
    """The character in the file, its parts tagged (``auto_rig.tags_of``), not rigged."""
    from .auto_rig import tags_of
    path = Path(path)
    found = read(path)
    return document_from(tags_of(found.layers), path.stem, found.canvas, source='psd', notes=found.notes)


def read(path) -> Drawing:
    """The layers of the file, or ``CannotImport``; ``OSError`` when it cannot be opened."""
    damaged = tr('这份 PSD 读不出来，文件可能不完整。请在画图软件里打开它，重新存一份再导入')
    with open(path, 'rb') as stream:
        if stream.seek(0, 2) < 30:
            raise CannotImport(damaged)
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            try:
                return _read(data)
            except (struct.error, IndexError, ValueError, OverflowError, zlib.error) as exc:
                if isinstance(exc, CannotImport):
                    raise
                _log.warning('a PSD cannot be read: %s', exc)
                raise CannotImport(damaged) from exc


@dataclass
class _Record:
    """A layer as the file lists it."""
    box: tuple[int, int, int, int]                              # top, left, bottom, right
    channels: list[tuple[int, int]]                             # id, bytes
    blend: bytes
    opacity: float
    clipped: bool
    hidden: bool
    name: str = ''
    mask: tuple | None = None                                   # ((top, left, bottom, right), what it is outside)
    divider: int = 0                                            # 1 or 2: a group's own record, 3: where the group ends
    adjustment: bool = False
    effects: bool = False
    at: int = 0                                                 # where its channels' bytes begin

    @property
    def size(self):
        return max(0, self.box[2] - self.box[0]), max(0, self.box[3] - self.box[1])


def _read(data) -> Drawing:
    if data[:4] != b'8BPS':
        raise CannotImport(tr('这不是 PSD 文件'))
    version, channels, height, width, depth, mode = struct.unpack_from('>H6xHIIHH', data, 4)
    if version not in (1, 2) or not (0 < width <= 300000 and 0 < height <= 300000):
        raise ValueError(f'version {version}, {width} x {height}')
    if mode not in (_GREY, _RGB, _DUOTONE):
        raise CannotImport(tr('只能读 RGB 或灰度的 PSD，请先在画图软件里把颜色模式转成 RGB'))
    if depth not in (8, 16):
        raise CannotImport(tr('只能读每通道 8 位或 16 位的 PSD，请先在画图软件里转成 8 位'))
    if width * height > PIXELS:
        raise _too_large()
    large, at = version == 2, 26
    for _section in ('colour table', 'resources'):
        at += 4 + struct.unpack_from('>I', data, at)[0]
    length = _length(data, at, large)
    at += 8 if large else 4
    end = at + length
    if end > len(data):
        raise ValueError('the layers reach past the end of the file')
    records = _records(data, *_layer_info(data, at, end, large), large) if length else []
    if not any(record.channels and all(record.size) for record in records):
        return Drawing([Layer(tr('图层 {n}', n=1), _merged(data, end, large, channels, height, width, depth, mode), 0, 0)],
                       (width, height), [tr('这份文件没有分图层，按一张图导入')])
    return _drawing(data, records, large, depth, mode, width, height)


def _too_large():
    return CannotImport(tr('图层太多太大，读不进来。请先在画图软件里把画布缩小到长边 8000 像素以内，或删掉不用的图层'))


def _length(data, at, large) -> int:
    return struct.unpack_from('>Q' if large else '>I', data, at)[0]


# ---------------------------------------------------------------- what the file lists

def _blocks(data, at, end, large):
    """(key, its first byte, its length) of each block of additional information between ``at`` and ``end``."""
    while at + 12 <= end:
        if data[at:at + 4] not in (b'8BIM', b'8B64'):
            at += 1                                             # lengths are rounded up, to 2 or 4 bytes
            continue
        key = data[at + 4:at + 8]
        wide = large and key in _LONG_IN_PSB
        size = _length(data, at + 8, wide)
        at += 16 if wide else 12
        if at + size > end:
            return
        yield key, at, size
        at += size


def _layer_info(data, at, end, large) -> tuple[int, int]:
    """Where the layer records are: at the front, or for a 16 bit file in a block of their own behind."""
    step = 8 if large else 4
    size = _length(data, at, large)
    if size:
        return at + step, at + step + size
    at += step
    if at + 4 <= end:
        at += 4 + struct.unpack_from('>I', data, at)[0]         # the mask that covers all layers
    for key, place, size in _blocks(data, at, end, large):
        if key in (b'Lr16', b'Layr'):
            return place, place + size
    return end, end


def _records(data, at, end, large) -> list[_Record]:
    if at + 2 > end:
        return []
    count = abs(struct.unpack_from('>h', data, at)[0])
    if count > LAYERS:
        raise _too_large()
    at += 2
    out = []
    for _index in range(count):
        box = struct.unpack_from('>4i', data, at)
        many, at = struct.unpack_from('>H', data, at + 16)[0], at + 18
        if many > 60:
            raise ValueError(f'a layer of {many} channels')
        channels = []
        for _channel in range(many):
            number = struct.unpack_from('>h', data, at)[0]
            channels.append((number, _length(data, at + 2, large)))
            at += 10 if large else 6
        blend, opacity, clipping, flags, extra = struct.unpack_from('>4x4sBBBxI', data, at)
        at += 16
        if at + extra > end:
            raise ValueError('a layer reaches past the end of the layers')
        record = _Record(box, channels, blend, opacity / 255, clipping == 1, bool(flags & 2))
        _more(data, at, at + extra, large, record)
        at += extra
        out.append(record)
    for record in out:
        record.at = at
        at += sum(size for _number, size in record.channels)
    if at > end + 3:
        raise ValueError('the channels reach past the end of the layers')
    return out


def _more(data, at, end, large, record) -> None:
    """The mask, the name and the blocks a layer's record ends with."""
    size = struct.unpack_from('>I', data, at)[0]
    if size >= 18:
        box, outside, flags = struct.unpack_from('>4i', data, at + 4), data[at + 20], data[at + 21]
        if not flags & 2:                                       # 2: the mask is switched off
            record.mask = box, outside / 255
    at += 4 + size
    at += 4 + struct.unpack_from('>I', data, at)[0]             # blending ranges
    length = data[at]
    record.name = _text(data[at + 1:at + 1 + length])
    at += (length + 4) // 4 * 4
    for key, place, size in _blocks(data, at, end, large):
        if key == b'luni' and size >= 4:
            many = min(struct.unpack_from('>I', data, place)[0], (size - 4) // 2)
            record.name = data[place + 4:place + 4 + 2 * many].decode('utf-16-be', 'replace')
        elif key in (b'lsct', b'lsdk') and size >= 4:
            record.divider = struct.unpack_from('>I', data, place)[0]
        elif key == b'iOpa' and size:
            record.opacity *= data[place] / 255
        elif key in (b'lfx2', b'lrFX', b'lfxs'):
            record.effects = True
        elif key in _ADJUSTMENTS:
            record.adjustment = True
    record.name = record.name.replace('\0', '').strip()


def _text(raw) -> str:
    for encoding in ('utf-8', 'gb18030', 'cp932'):
        try:
            return bytes(raw).decode(encoding)
        except UnicodeDecodeError:
            pass
    return bytes(raw).decode('latin-1')


# ---------------------------------------------------------------- pixels

def _plane(data, at, size, rows, columns, large, depth) -> np.ndarray:
    """One channel, (rows, columns) uint8."""
    how, wide = struct.unpack_from('>H', data, at)[0], columns * depth // 8
    raw = data[at + 2:at + size]
    if how == 1:
        raw = _unpacked(raw[rows * (4 if large else 2):], rows, wide)
    elif how in (2, 3):
        raw = zlib.decompressobj().decompress(raw, rows * wide)
    elif how != 0:
        raise ValueError(f'channel compression {how}')
    if len(raw) < rows * wide:
        raise ValueError('a channel ends early')
    plane = np.frombuffer(raw, np.uint8 if depth == 8 else '>u2', rows * columns).reshape(rows, columns)
    if how == 3:                                                # each pixel as the step from the one before
        plane = np.cumsum(plane, axis=1, dtype=np.uint8 if depth == 8 else np.uint16)
    return plane if depth == 8 else (plane >> 8).astype(np.uint8)


def _unpacked(raw, rows, wide) -> bytes:
    from PIL import Image
    if not rows or not wide:
        return b''
    return Image.frombytes('L', (wide, rows), bytes(raw), 'packbits', 'L').tobytes()


def _pixels(data, record, large, depth, mode) -> np.ndarray:
    """The layer's own pixels with its mask, (h, w, 4) uint8."""
    rows, columns = record.size
    out = np.zeros((rows, columns, 4), np.uint8)
    out[..., 3] = 255
    at, mask = record.at, None
    for number, size in record.channels:
        if size > 2 and number == -2 and record.mask is not None:
            (top, left, bottom, right), _outside = record.mask
            if bottom > top and right > left:
                mask = _plane(data, at, size, bottom - top, right - left, large, depth)
        elif size > 2 and -1 <= number <= 2 and not (number > 0 and mode != _RGB):
            plane = _plane(data, at, size, rows, columns, large, depth)
            if number >= 0 and mode != _RGB:
                out[..., :3] = plane[..., None]
            else:
                out[..., number if number >= 0 else 3] = plane
        at += size
    if record.mask is not None:
        _masked(out, record.box, record.mask, mask)
    return out


def _mask_plane(data, record, large, depth):
    """A group's mask, or None: its record has no pixels of its own."""
    at = record.at
    for number, size in record.channels:
        if number == -2 and size > 2 and record.mask is not None:
            top, left, bottom, right = record.mask[0]
            if bottom > top and right > left:
                return _plane(data, at, size, bottom - top, right - left, large, depth)
        at += size
    return None


def _masked(rgba, box, mask, plane) -> None:
    """Multiply the alpha of a layer at ``box`` by a mask, which is ``outside`` where its plane does not reach."""
    (top, left, bottom, right), outside = mask
    shown = np.full(rgba.shape[:2], outside, np.float32)
    if plane is not None:
        t, l, b, r = max(top, box[0]), max(left, box[1]), min(bottom, box[2]), min(right, box[3])
        if t < b and l < r:
            shown[t - box[0]:b - box[0], l - box[1]:r - box[1]] = plane[t - top:b - top, l - left:r - left] / np.float32(255)
    rgba[..., 3] = (rgba[..., 3] * shown + .5).astype(np.uint8)


def _merged(data, at, large, channels, rows, columns, depth, mode) -> np.ndarray:
    """The one picture of a file without layers: the planes one after another, behind a single table of row lengths."""
    used = min(channels, 4 if mode == _RGB else 2)
    wide, how = columns * depth // 8, struct.unpack_from('>H', data, at)[0]
    if how == 0:
        raw = data[at + 2:at + 2 + used * rows * wide]
    elif how == 1:
        raw = _unpacked(data[at + 2 + channels * rows * (4 if large else 2):], rows * used, wide)
    else:
        raise ValueError(f'picture compression {how}')
    planes = np.frombuffer(raw, np.uint8 if depth == 8 else '>u2', used * rows * columns).reshape(used, rows, columns)
    planes = planes if depth == 8 else (planes >> 8).astype(np.uint8)
    out = np.full((rows, columns, 4), 255, np.uint8)
    if mode == _RGB:
        out[..., :used] = np.moveaxis(planes, 0, -1)
    else:
        out[..., :3] = planes[0][..., None]
        if used == 2:
            out[..., 3] = planes[1]
    return out


# ---------------------------------------------------------------- the drawing

def _drawing(data, records, large, depth, mode, width, height) -> Drawing:
    """The layers as they are drawn: groups followed, masks and clipping applied."""
    from .auto_rig import tag_of
    groups = _groups(records)
    wanted = [record for record in records if not record.divider and record.channels and all(record.size)]
    hidden = {id(record): record.hidden or any(group.hidden for group in groups[id(record)]) for record in wanted}
    notes, dropped = [], []
    if sum(a * b for a, b in (record.size for record in wanted)) > PIXELS:
        dropped = [record for record in wanted if hidden[id(record)]]
        wanted = [record for record in wanted if not hidden[id(record)]]
        if sum(a * b for a, b in (record.size for record in wanted)) > PIXELS:
            raise _too_large()
    layers, modes, base = [], [], None                          # base: (its layer, its alpha before anything, its box)
    under = []                                                  # (layer, box): the base and the clipped layers that were kept
    masks = {id(group): _mask_plane(data, group, large, depth) for chain in groups.values() for group in chain}
    kept = {id(record) for record in wanted}
    for record in records:
        if record.divider:
            base = None                                         # clipped to a whole group: shown unclipped
            continue
        if id(record) not in kept:
            if not record.clipped:
                base = None
            continue
        chain, rgba = groups[id(record)], _pixels(data, record, large, depth, mode)
        for group in chain:
            if group.mask is not None:
                _masked(rgba, record.box, group.mask, masks[id(group)])
        opacity = record.opacity
        if not record.clipped:
            for group in chain:
                opacity *= group.opacity
        layer = Layer(record.name, rgba, record.box[1], record.box[0], opacity, not hidden[id(record)],
                      '/'.join(group.name.replace('/', ' ') for group in chain))
        if not record.clipped:
            base, under = (layer, rgba[..., 3].copy(), record.box), [(layer, record.box)]
        elif base is not None:
            _clipped_to(layer, record.box, base)
            own = tag_of(record.name)
            if not own or own == tag_of(base[0].name):
                if layer.visible:
                    for below, box in under:
                        _painted(below, box, layer, record)
                continue
            under.append((layer, record.box))
            layer.opacity *= base[0].opacity
            layer.visible = layer.visible and base[0].visible
        layers.append(layer)
        if record.blend not in _NORMAL and layer.visible:
            modes.append(record.name)
    if modes:
        notes.append(tr('这些图层的混合模式没有导入，按普通图层显示：{names}', names=_names(modes)))
    effects = [record.name for record in records if record.effects and not record.hidden]
    if effects:
        notes.append(tr('图层样式（描边、发光、投影）没有导入：{names}。要保留就先在画图软件里栅格化', names=_names(effects)))
    adjusted = [record.name for record in records if record.adjustment and not record.hidden and not all(record.size)]
    if adjusted:
        notes.append(tr('调整图层和填充图层没有导入：{names}', names=_names(adjusted)))
    if dropped:
        notes.append(tr('文件很大，隐藏的 {count} 个图层没有导入', count=len(dropped)))
    paper = _paper(layers, width, height)
    if paper is not None:
        paper.visible = False
        notes.append(tr('最下面的纯色底图「{name}」已隐藏', name=paper.name))
    return Drawing(layers, (width, height), notes)


def _groups(records) -> dict[int, list[_Record]]:
    """{id of a record: the groups it is in, the outermost first}. Records go from the bottom up, so a group's own
    record comes after its layers; read from the top it opens the group, and its divider closes it."""
    out, chain = {}, []
    for record in reversed(records):
        if record.divider == 3:
            chain = chain[:-1]
        elif record.divider in (1, 2):
            out[id(record)] = chain
            chain = [*chain, record]
        else:
            out[id(record)] = chain
    return out


def _overlap(box, other):
    """(the part of an array at ``box`` that lies in ``other``, the same part of one at ``other``), or None."""
    t, l, b, r = max(box[0], other[0]), max(box[1], other[1]), min(box[2], other[2]), min(box[3], other[3])
    if t >= b or l >= r:
        return None
    return (np.s_[t - box[0]:b - box[0], l - box[1]:r - box[1]], np.s_[t - other[0]:b - other[0], l - other[1]:r - other[1]])


def _clipped_to(layer, box, base) -> None:
    _below, alpha, around = base
    shown, places = np.zeros(layer.rgba.shape[:2], np.uint16), _overlap(box, around)
    if places is not None:
        shown[places[0]] = alpha[places[1]]
    layer.rgba[..., 3] = (layer.rgba[..., 3] * shown + 127) // 255


def _painted(below, box, layer, record) -> None:
    """Paint a clipped layer (its alpha already the base's share) into one below it, whose alpha stays."""
    places = _overlap(box, record.box)
    if places is None:
        return
    target, source = below.rgba[places[0]], layer.rgba[places[1]].astype(np.float32) / 255
    under = target[..., :3].astype(np.float32) / 255
    base_alpha = np.maximum(target[..., 3:].astype(np.float32) / 255, 1 / 255)
    share = np.minimum(source[..., 3:] / base_alpha, 1) * layer.opacity
    mixed = _PAINTED[record.blend](under, source[..., :3]) if record.blend in _PAINTED else source[..., :3]
    target[..., :3] = np.clip((under + (mixed - under) * share) * 255 + .5, 0, 255).astype(np.uint8)


def _paper(layers, width, height):
    """The bottom layer when it is one colour all over the canvas, and not all there is."""
    shown = [layer for layer in layers if layer.visible]
    if len(shown) < 2:
        return None
    low = shown[0]
    part = low.rgba[max(0, -low.y):height - low.y, max(0, -low.x):width - low.x]
    if low.x > 0 or low.y > 0 or part.shape[:2] != (height, width):
        return None
    small = part[::max(1, height // 200), ::max(1, width // 200)].reshape(-1, 4).astype(int)
    return low if (np.ptp(small, axis=0) <= 3).all() and small[0, 3] > 250 else None


def _names(names) -> str:
    names = list(dict.fromkeys(name or tr('没有名字的图层') for name in names))
    return tr('、').join(names[:5]) + (tr('等 {count} 个', count=len(names)) if len(names) > 5 else '')
