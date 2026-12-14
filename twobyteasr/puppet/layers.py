"""Layers of a drawn character, and the puppet document they make (no Qt, no engine).

Whatever reads a layered character (``psd.py``, ``spine_import.py``, ``dragonbones_import.py``, ``ai_layers.py``)
gives ``Layer``s or an ``Imported``; ``document_from`` makes the one from the other. ``studio/puppet_import.py`` puts an
``Imported`` on the timeline.

Layers are listed as they are drawn, the bottom one first. A document made here has one texture and one part for each
layer with something in it, cut to what is in it plus ``CLEAR`` transparent pixels, so that the engine's sampling
leaves a smooth edge where a part turns. Hidden layers stay as parts that are not visible. A layer's group is kept as
a tag ``group:<path>`` next to the tag that says what the part is (``auto_rig.TAGS``).

The app never draws a puppet larger than a still of ``STILL_IMAGE_MAX_SIDE``, stage and all, so textures carry no more
pixels than that shows, and never more than ``PIXELS`` together; a part's ``rect`` keeps its place on the canvas.
"""
from __future__ import annotations

import copy
import hashlib
import io
import math
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from ..i18n import tr
from . import document as documents

MARGIN = .25                        # of the canvas, on every side of it, as ``document.new_document`` has it
CLEAR = 2                           # transparent pixels around what a texture shows
PIXELS = 96_000_000                 # of all textures together: the engine keeps them decoded, 4 bytes each
SIDE = 16384                        # the engine's longest texture side (puppet/engine/png.ts)
GROUP = 'group:'                    # begins the tag that keeps a layer's group


class CannotImport(ValueError):
    """A character that cannot be read. Its text is a whole translated sentence for the user."""


@dataclass
class Layer:
    """One layer, cut to what is in it."""
    name: str
    rgba: np.ndarray                # (h, w, 4) uint8, straight alpha
    x: int                          # its top left corner on the canvas
    y: int
    opacity: float = 1.0
    visible: bool = True
    group: str = ''                 # the groups it is in, 'A/B'
    tag: str = ''                   # one of auto_rig.TAGS; '' while nobody knows


@dataclass
class Imported:
    document: dict                  # a whole 2bpuppet document, its textures' sha256 filled in
    textures: dict[str, bytes]      # texture id -> PNG
    name: str
    notes: list[str] = field(default_factory=list)      # what did not come along, sentences for the user


def document_from(layers, name, canvas=None, *, puppet_id=None, source='layers', notes=()) -> Imported:
    """The character of these layers, the bottom one first. ``canvas``: (width, height) in pixels, what lies outside it
    is cut off; None: as far as the layers reach from (0, 0). ``CannotImport`` when nothing is in any layer."""
    if canvas is None:
        canvas = (max((layer.x + layer.rgba.shape[1] for layer in layers), default=0),
                  max((layer.y + layer.rgba.shape[0] for layer in layers), default=0))
    width, height = int(canvas[0]), int(canvas[1])
    cuts = [] if min(width, height) < 1 else [(layer, _cut(layer, width, height)) for layer in layers]
    cuts = [(layer, cut) for layer, cut in cuts if cut is not None]
    if not cuts:
        raise CannotImport(tr('这份文件里没有能用的图层，图层都是空的'))
    stage = _stage(width, height)
    share = _texture_share(stage, [cut[0].shape for _layer, cut in cuts])
    document = {
        'format': documents.FORMAT, 'version': documents.VERSION, 'id': puppet_id or uuid.uuid4().hex, 'name': str(name),
        'canvas': {'width': width, 'height': height}, 'stage': stage,
        'textures': [], 'parts': [], 'meshes': [], 'pins': [], 'chains': [], 'provenance': {'source': source}}
    textures = {}
    for index, (layer, (rgba, x, y)) in enumerate(cuts):
        high, wide = rgba.shape[:2]
        png, size = _png(rgba, share)
        texture, sha = f't{index}', hashlib.sha256(png).hexdigest()
        textures[texture] = png
        document['textures'].append({'id': texture, 'file': f'textures/{sha}.png', 'sha256': sha,
                                     'width': size[0], 'height': size[1]})
        part = {'id': f'p{index}', 'name': layer.name or f'{index + 1}', 'texture': texture, 'rect': [x, y, wide, high],
                'origin': [x + wide / 2, y + high / 2], 'order': index, 'visible': bool(layer.visible),
                'tags': [tag for tag in (layer.tag, layer.group and GROUP + layer.group) if tag]}
        if layer.opacity < 1:
            part['opacity'] = round(max(0., float(layer.opacity)), 4)
        document['parts'].append(part)
    return Imported(documents.validate(document), textures, str(name), list(notes))


def group_of(part: Mapping) -> str:
    """The groups the part's layer was in, 'A/B'; '' without."""
    return next((tag[len(GROUP):] for tag in part.get('tags', ()) if tag.startswith(GROUP)), '')


def _stage(width, height) -> dict:
    across, down = round(width * MARGIN), round(height * MARGIN)
    return {'x': -across, 'y': -down, 'width': width + 2 * across, 'height': height + 2 * down}


def _cut(layer, width, height):
    """(what the layer shows on the canvas with clear pixels around it, its x, its y), or None when that is nothing."""
    rgba = layer.rgba
    left, top = max(0, -layer.x), max(0, -layer.y)
    right, bottom = min(rgba.shape[1], width - layer.x), min(rgba.shape[0], height - layer.y)
    if left >= right or top >= bottom:
        return None
    seen = rgba[top:bottom, left:right, 3] > 0
    rows, columns = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
    if not len(rows):
        return None
    shown = rgba[top + rows[0]:top + rows[-1] + 1, left + columns[0]:left + columns[-1] + 1]
    out = np.zeros((shown.shape[0] + 2 * CLEAR, shown.shape[1] + 2 * CLEAR, 4), np.uint8)
    out[CLEAR:-CLEAR, CLEAR:-CLEAR] = shown
    return out, int(layer.x + left + columns[0] - CLEAR), int(layer.y + top + rows[0] - CLEAR)


def _texture_share(stage, shapes) -> float:
    """How large the textures are kept, 1 for as drawn (see the module's text)."""
    from ..media.animated_gif import STILL_IMAGE_MAX_SIDE
    share = min(1., STILL_IMAGE_MAX_SIDE / max(stage['width'], stage['height']))
    pixels = sum(shape[0] * shape[1] for shape in shapes) * share * share
    return share * min(1., math.sqrt(PIXELS / max(pixels, 1)))


def _png(rgba, share=1.) -> tuple[bytes, tuple[int, int]]:
    from PIL import Image
    image = Image.frombuffer('RGBA', (rgba.shape[1], rgba.shape[0]), np.ascontiguousarray(rgba).tobytes(), 'raw', 'RGBA', 0, 1)
    if share < .95 or max(image.size) > SIDE:
        share = min(share, SIDE / max(image.size))
        # Pillow weighs the colours by alpha; a filter without negative parts leaves no bright rim.
        image = image.resize([max(1, round(side * share)) for side in image.size], Image.Resampling.HAMMING)
    encoded = io.BytesIO()
    image.save(encoded, 'PNG', compress_level=1)
    return encoded.getvalue(), image.size


def pixels(png: bytes) -> np.ndarray:
    """A texture's pixels, (h, w, 4) uint8, straight alpha."""
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        return np.asarray(image.convert('RGBA'))


def alphas(document: Mapping, textures: Mapping[str, bytes]) -> dict[str, np.ndarray]:
    """{part id: the alpha of its texture, (h, w) uint8}: what ``auto_rig.rigged`` goes by."""
    read = {}
    for part in document['parts']:
        if part['texture'] not in read:
            read[part['texture']] = pixels(textures[part['texture']])[..., 3].copy()
    return {part['id']: read[part['texture']] for part in document['parts']}


def stored_textures(document: Mapping) -> dict[str, bytes]:
    """The PNGs of a document that is in the library (``store.PuppetStoreError`` when one is not)."""
    from . import store
    return {texture['id']: store.texture_path(texture['sha256']).read_bytes() for texture in document['textures']}


# ---------------------------------------------------------------- the picture at rest

def flattened(document: Mapping, textures: Mapping[str, bytes], size=None) -> np.ndarray:
    """The character at rest on its whole stage, (h, w, 4) uint8 with straight alpha: what the engine draws while
    nothing moves. ``size``: (width, height), by default the one a still of it has in the app (``still.sheet``)."""
    import cv2
    if size is None:
        from .still import sheet
        size = sheet(document).shown
    stage, (width, height) = document['stage'], size
    across, down = width / stage['width'], height / stage['height']
    out = np.zeros((height, width, 4), np.float32)          # premultiplied, 0..1
    meshes = {mesh['part']: mesh for mesh in document['meshes'] if mesh['vertices']}
    last, source = None, None               # one texture is held at a time: they can be large
    for part in sorted(document['parts'], key=lambda part: part['order']):
        opacity = float(part.get('opacity', 1)) * _resting_opacity(document, part['id'])
        if not part['visible'] or opacity <= 0:
            continue
        if part['texture'] != last:
            last, source = part['texture'], pixels(textures[part['texture']]).astype(np.float32) / 255
            source[..., :3] *= source[..., 3:]
        if part['id'] in meshes:
            at, x, y = _mesh_map(meshes[part['id']], source.shape, stage, across, down, width, height)
        else:
            at, x, y = _rect_map(part['rect'], source.shape, stage, across, down, width, height)
        if at is None:
            continue
        shown, shrink = source, min(at[2], 1.)
        if shrink < .6:             # smaller than half: averaged first, as sampling alone would skip pixels
            small = [max(1, round(source.shape[1] * shrink)), max(1, round(source.shape[0] * shrink))]
            kx, ky = small[0] / source.shape[1], small[1] / source.shape[0]
            shown = cv2.resize(source, small, interpolation=cv2.INTER_AREA)
            at = (at[0] * kx, at[1] * ky, 1.)
        drawn = cv2.remap(shown, (at[0] - .5).astype(np.float32), (at[1] - .5).astype(np.float32), cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0)) * opacity
        area = out[y:y + drawn.shape[0], x:x + drawn.shape[1]]
        area *= 1 - drawn[..., 3:]
        area += drawn
    alpha = out[..., 3:]
    out[..., :3] = np.divide(out[..., :3], alpha, out=np.zeros_like(out[..., :3]), where=alpha > 0)
    return np.clip(out * 255 + .5, 0, 255).astype(np.uint8)


def _resting_opacity(document, part) -> float:
    """What the parameters make of a part's opacity at their defaults (a mouth that only shows when it opens)."""
    defaults = {param['id']: param['default'] for param in document.get('parameters', ())}
    share = 1.
    for form in document.get('keyforms', ()):
        if form['target'] == f'part:{part}' and form['param'] in defaults:
            steps = [(step['value'], step.get('opacity', 1.)) for step in form['at']]
            share *= float(np.interp(defaults[form['param']], *zip(*steps))) if steps else 1.
    return share


def _rect_map(rect, shape, stage, across, down, width, height):
    """((the texture's x for each output pixel, its y, output pixels per texture pixel), the output's left, its top)."""
    left, top = (rect[0] - stage['x']) * across, (rect[1] - stage['y']) * down
    wide, high = rect[2] * across, rect[3] * down
    x0, y0 = max(0, math.floor(left)), max(0, math.floor(top))
    x1, y1 = min(width, math.ceil(left + wide)), min(height, math.ceil(top + high))
    if x0 >= x1 or y0 >= y1:
        return None, 0, 0
    kx, ky = wide / shape[1], high / shape[0]
    across_, down_ = np.meshgrid((np.arange(x0, x1) + .5 - left) / kx, (np.arange(y0, y1) + .5 - top) / ky)
    return (across_, down_, min(kx, ky)), x0, y0


def _mesh_map(mesh, shape, stage, across, down, width, height):
    """As ``_rect_map``, for a mesh stored with its vertices: each triangle shows its own piece of the texture."""
    points = np.asarray(mesh['vertices'], np.float64).reshape(-1, 2)
    points = (points - [stage['x'], stage['y']]) * [across, down]
    uvs = np.asarray(mesh['uvs'], np.float64).reshape(-1, 2)
    x0, y0 = np.maximum(np.floor(points.min(axis=0)), 0).astype(int)
    x1, y1 = np.minimum(np.ceil(points.max(axis=0)), [width, height]).astype(int)
    if x0 >= x1 or y0 >= y1:
        return None, 0, 0
    u = np.full((y1 - y0, x1 - x0), -9., np.float64)        # outside every triangle: clear
    v = u.copy()
    shown = covered = 0.
    for corners in np.asarray(mesh['triangles'], int).reshape(-1, 3):
        a, b, c = points[corners]
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if abs(area) < 1e-9:
            continue
        ua, ub, uc = uvs[corners]
        shown += abs(area)
        covered += abs((ub[0] - ua[0]) * (uc[1] - ua[1]) - (ub[1] - ua[1]) * (uc[0] - ua[0]))
        low = np.maximum(np.floor(np.min([a, b, c], axis=0)).astype(int), [x0, y0])
        high = np.minimum(np.ceil(np.max([a, b, c], axis=0)).astype(int), [x1, y1])
        if low[0] >= high[0] or low[1] >= high[1]:
            continue
        px, py = np.meshgrid(np.arange(low[0], high[0]) + .5, np.arange(low[1], high[1]) + .5)
        wb = ((px - a[0]) * (c[1] - a[1]) - (py - a[1]) * (c[0] - a[0])) / area
        wc = ((b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0])) / area
        inside = (wb >= -1e-6) & (wc >= -1e-6) & (wb + wc <= 1 + 1e-6)
        place = np.s_[low[1] - y0:high[1] - y0, low[0] - x0:high[0] - x0]
        u[place][inside] = (ua[0] + wb * (ub[0] - ua[0]) + wc * (uc[0] - ua[0]))[inside]
        v[place][inside] = (ua[1] + wb * (ub[1] - ua[1]) + wc * (uc[1] - ua[1]))[inside]
    return (u, v, math.sqrt(shown / covered) if covered else 1.), x0, y0


def with_document(imported: Imported, document: Mapping) -> Imported:
    """The same character with another document for the same textures (rigged, say)."""
    return Imported(copy.deepcopy(dict(document)), imported.textures, imported.name, list(imported.notes))
