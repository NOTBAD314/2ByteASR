"""Where on a character what can be moved is: her ears, hair, head, eyes, mouth, hands and body (no Qt, no engine).

The card's portrait and the handles on the picture both go by this, so a place clicked in one is the same in the other.
It reads what the automatic rig wrote down (the layers' and bones' tags, the agreed names of the parameters); for a
document of another origin it gives what it can find. Places are canvas pixels of the picture at rest.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

# kind: (title in Chinese, the first words of its layers' tags, its parameters)
PLACES = {
    'hair': ('头发', ('hair_front', 'hair_side', 'hair_back', 'hair'), ()),
    'ear': ('耳朵', ('ear',), ()),
    'head': ('头', ('face', 'head'), ('head_x', 'head_y', 'head_tilt')),
    'eyes': ('眼睛', ('eye', 'eyewhite', 'iris', 'lash'), ('eye_open', 'brow_y', 'eye_x', 'eye_y')),
    'mouth': ('嘴', ('mouth', 'mouth_open'), ('mouth_open', 'mouth_form')),
    'hands': ('手', ('hand',), ()),
    'body': ('身体', ('body',), ('body_x', 'breath')),
    'skirt': ('裙子', ('skirt',), ()),
    'tail': ('尾巴', ('tail',), ()),
    'other': ('其他', (), ())}
ARMS = 'hand', 'forearm', 'arm'         # the bone whose end is the hand: the first of these a side has


@dataclass(frozen=True)
class Place:
    kind: str                               # a key of PLACES
    boxes: tuple = ()                       # (left, top, right, bottom) of each thing of it: two for a pair of eyes
    params: tuple = ()                      # ids
    chains: tuple = ()                      # ids
    bones: tuple = ()                       # ids: for the hands the bones whose ends they are
    layers: tuple = field(default=())       # ids

    @property
    def title(self) -> str:
        """In Chinese, to be given to ``tr``."""
        return PLACES[self.kind][0]

    @property
    def middle(self):
        """The middle of the first thing; None when nothing is drawn of it."""
        if not self.boxes:
            return None
        left, top, right, bottom = self.boxes[0]
        return (left + right) / 2, (top + bottom) / 2


def _items(document, section) -> list:
    found = document.get(section) if isinstance(document, Mapping) else None
    return [item for item in found or () if isinstance(item, Mapping) and isinstance(item.get('id'), str)]


def _side(tag: str) -> tuple[str, str]:
    """('eye', 'l') of 'eye_l'; ('mouth_open', '') of 'mouth_open'."""
    name, _line, side = tag.rpartition('_')
    return (name, side) if side in ('l', 'r') and name else (tag, '')


def _union(boxes) -> tuple:
    return tuple(pick(box[k] for box in boxes) for k, pick in enumerate((min, min, max, max)))


def _rect(part) -> tuple | None:
    """(left, top, right, bottom) of a layer that is drawn."""
    rect = part.get('rect')
    if part.get('visible') is False or not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return None
    x, y, width, height = map(float, rect)
    return (x, y, x + width, y + height) if width > 0 and height > 0 else None


def hands(document) -> tuple[str, ...]:
    """The bones whose ends are the character's hands, left and right of those there are."""
    tagged = {}
    for bone in _items(document, 'bones'):
        for tag in bone.get('tags') or ():
            tagged.setdefault(tag, bone['id'])
    out = []
    for side in 'lr':
        found = next((tagged[f'{name}_{side}'] for name in ARMS if f'{name}_{side}' in tagged), None)
        if found is not None:
            out.append(found)
    return tuple(out)


def places(document) -> list[Place]:
    """What the character has, in the order of ``PLACES``; every parameter and chain is in exactly one of them."""
    kinds = {name: kind for kind, (_title, names, _params) in PLACES.items() for name in names}
    layers, sides, owner = {}, {}, {}
    for part in _items(document, 'parts'):
        rect = _rect(part)
        for tag in part.get('tags') or ():
            name, side = _side(tag)
            kind = kinds.get(name)
            if kind is None:
                continue
            owner.setdefault(part['id'], kind)
            layers.setdefault(kind, []).append(part['id'])
            if rect is not None:
                sides.setdefault(kind, {}).setdefault(side, []).append(rect)
    meshes = {mesh['id']: mesh.get('part') for mesh in _items(document, 'meshes')}
    pins = {pin['id']: meshes.get(pin.get('mesh')) for pin in _items(document, 'pins')}
    chains, params = {}, {}
    for chain in _items(document, 'chains'):
        nodes = chain.get('nodes') or ()
        chains.setdefault(owner.get(pins.get(nodes[0])) if nodes else None, []).append(chain['id'])
    chains['other'] = [*chains.pop(None, ()), *chains.pop('head', ()), *chains.pop('body', ()), *chains.pop('eyes', ()),
                       *chains.pop('mouth', ()), *chains.pop('hands', ())]
    known = {name: kind for kind, (_title, _names, ids) in PLACES.items() for name in ids}
    for item in _items(document, 'parameters'):
        params.setdefault(known.get(item['id'], 'other'), []).append(item['id'])
    for kind, (_title, _names, ids) in PLACES.items():
        if kind != 'other' and kind in params:
            params[kind].sort(key=ids.index)
    held, out = hands(document), []
    bones = {bone['id']: bone for bone in _items(document, 'bones')}
    for kind in PLACES:
        mine = dict(params=tuple(params.get(kind, ())), chains=tuple(chains.get(kind, ())), bones=held if kind == 'hands' else ())
        if not any(mine.values()):
            continue
        boxes = [_union(found) for _name, found in sorted(sides.get(kind, {}).items())]
        if kind == 'hands' and not boxes:
            boxes = [_about(bones[bone]['tail'], document) for bone in held]
        if kind in ('head', 'mouth', 'hair', 'body', 'skirt', 'tail') and boxes:
            boxes = [_union(boxes)]
        if kind == 'head' and not boxes:
            head = next((bone for bone in bones.values() if 'head' in (bone.get('tags') or ())), None)
            boxes = [] if head is None else [_about([(a + b) / 2 for a, b in zip(head['head'], head['tail'])], document)]
        out.append(Place(kind, tuple(boxes), layers=tuple(dict.fromkeys(layers.get(kind, ()))), **mine))
    return out


def _about(spot, document) -> tuple:
    """A box round a place, a twentieth of the canvas a side."""
    canvas = document.get('canvas') or {}
    half = .025 * max(float(canvas.get('width') or 0), float(canvas.get('height') or 0), 1.)
    return spot[0] - half, spot[1] - half, spot[0] + half, spot[1] + half


def face_box(document) -> tuple | None:
    """(left, top, right, bottom) round the character's face with a little air, for a small picture of it; None: there is
    no telling."""
    found = {place.kind: place.boxes for place in places(document)}
    features = [*found.get('eyes', ()), *found.get('mouth', ())]        # what a face shows: they fill the picture
    boxes = features or list(found.get('head', ()))
    if not boxes:
        return None
    left, top, right, bottom = _union(boxes)
    side = max(right - left, bottom - top) * (1.36 if features else 1.16)
    x, y = (left + right) / 2, (top + bottom) / 2 - (.07 * side if features else 0.)
    return x - side / 2, y - side / 2, x + side / 2, y + side / 2


def drawn_box(document) -> tuple:
    """(left, top, right, bottom) round everything that is drawn."""
    boxes = [rect for part in _items(document, 'parts') if 'background' not in (part.get('tags') or ())
             and (rect := _rect(part)) is not None]
    canvas = document['canvas']
    return _union(boxes) if boxes else (0., 0., float(canvas['width']), float(canvas['height']))


def place_at(document, places_, at, reach: float = 0.) -> str | None:
    """The kind of the place a canvas point of the picture at rest is on: the smallest box that has it, ``reach`` canvas
    pixels round it counted in; None: none of them."""
    found = []
    for place in places_:
        for left, top, right, bottom in place.boxes:
            if left - reach <= at[0] <= right + reach and top - reach <= at[1] <= bottom + reach:
                found.append(((right - left) * (bottom - top), place.kind))
    return min(found)[1] if found and all(map(math.isfinite, at)) else None
