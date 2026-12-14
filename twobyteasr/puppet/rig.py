"""The parts of a puppet, and every change the tools make to them (no Qt, no engine).

A part is one sway chain (id ``chain:<chain id>``) or one pin that is on no chain (``pin:<pin id>``). The document
(``document.py``) says where they are at rest and how they sway; the clip's puppet record (``clip_binding``) has
their keyframes. Functions take both as they are and return new ones; what they are given is never changed, so the
undo history, the painters and the caches may go on holding it.

A layered puppet's bones (``bone:<bone id>``) and parameters (``param:<id>``) are listed as parts too when ``parts`` is
asked for their ``groups``: they have a name and keys like the others (``renamed``, ``cleared``, ``remove``,
``key_moved``, ``key_removed``) but no pins; ``skeleton.py`` and ``parameters.py`` do the rest. "Part" here is never one
of the document's ``parts``, the pictures a layered puppet is put together from: those are called layers below. A pin
belongs to the mesh of one layer, and what adds one takes ``layer``, its id; without it the first, the only one of a
puppet made from one picture.

Places are canvas pixels of the document, y down, turns in degrees, clockwise on screen. ``at``, ``stroke`` and a
pin's ``position`` are places in the picture at rest. ``handles`` gives the pins where the picture at a moment has
them: the keys sampled, pins that follow carried along (``pose.py``), then the whole puppet's root applied; ``dragged``
takes the same places, turns them back and writes the pin's own keys that put it there. Swaying is in neither: a
handle sits on the target the chain swings behind. A layer that a bone or a parameter moves takes its pins along, in
both.

A change that cannot be made raises ``RigError`` with a ``code`` for the caller to put into words:

    outside     nothing visible within reach of that spot
    too_close   another pin is too near: the engine could not hold both
    too_short   a stroke too short for two nodes, or a bone shorter than a pixel
    too_many    more bones than a document may have
    cycle       the part would follow itself, or a bone hang on itself, perhaps over others
    unfollowable  a fixed pin or a chain is not followed, and a fixed pin follows nothing
    baked       the chain's motion was baked into keys; its nodes are not moved one key at a time any more
    missing     no such part, or not one this can be done to
    scattered   the picture is in too many pieces, or too ragged, for the engine's mesh at any threshold

When a key is written. The engine takes a frame's pose from that frame's time, the nearest to the moment asked for,
so a key at the playhead may lie after the moment that is drawn, and then the picture falls short of the handle.
``frame_time`` gives the whole millisecond that belongs to the frame: keys go there, and ``handles`` and ``dragged``
are asked with it (``PuppetSession.source_ms`` is it). A later drag in the same frame then replaces the key.

What goes with what (``follow``). Adding a part never moves what is there. A new chain or position pin goes with the
nearest bend pin, or with nothing when a fixed pin is nearer. What follows something already keeps it, and what
follows nothing takes to a new bend pin alone, when that is the nearest: it is still at rest and moves nothing. The
followers of a pin that is removed choose again among what is left. Switching off changes nobody's choice, and what a
person chose (``follow_by``) is left alone while it is there.

Where a pin fits. The engine makes the mesh from the picture's outline, with a vertex at each pin, and holds a bend
pin by that vertex and all its neighbours; it refuses the whole picture when two pins would hold one vertex. How far
neighbours are depends on the outline near the pin, so ``min_gap`` keeps the farthest there can be, in spacings of the
mesh: ``RING`` from a bend pin to any other pin (measured over some 150 000 random outlines: 1.7 for all but one in
ten thousand; 2.24 is the worst a search for bad outlines found, and an empty circle between outline edges of at most
1.5 spacings and grid points one spacing apart spans no more than 2.41), ``RINGS`` between two bend pins (the same
measurements: 3.2 and 3.72). Pins of the other kinds only need a vertex each; ``APART`` leaves triangles between them.
In a mesh stored with its vertices (``weights.py``) a pin gets no vertex of its own but holds the nearest there is, so
two pins must be farther apart than one vertex can be the nearest: ``APART_STORED``, of its longest edge.

What the mesh covers. The first part settles, for good, the alpha from which on a pixel counts as visible: the lowest of
``THRESHOLDS`` at which the engine surely takes the mesh; 1, all there is to see, for an ordinary picture. Stray pixels
too faint to notice (a cut-out made by a program leaves them) would each get an outline of its own, and over 20 000
vertices the engine refuses the whole picture. Above threshold 1, what is fainter is drawn no more unless it lies next
to something visible. The number of pieces does not tell: 300 strands of hair, 10 pieces, were refused. So the corners
of the outlines are counted, as the engine traces them (grown by a margin, holes too) and roughly as it simplifies
them. Measured with the engine's mesh on 460 pictures from 400 x 400 to 8192 x 2048 (specks, confetti, holes, hair,
smoke): with at most 10 000 corners (``CORNERS``) none had more than 12 800 vertices, with 16 000 none more than 17 400.
Counting takes some 25 ms for an ordinary 4096 x 4096 picture, 60 to 400 ms for one full of specks, 0.9 s for noise that
is refused; the answer is kept for the alpha array last asked about.

Ids are ``c<n>`` (its nodes ``c<n>_<k>``) and ``q<n>``, n counting up over both, so a part keeps its colour (n modulo
``COLOURS``) when others go.
"""
from __future__ import annotations

import math
import re
import weakref
from collections.abc import Mapping
from dataclasses import dataclass, replace

from . import parameters, physics, skeleton
from .document import PIN_KINDS
from .clip_binding import frame_rate
from .parameters import channels as _channels, rows as _rows, with_keys as _with_keys, whole_ms as _ms
from .pose import _FIELDS, carried, links, place_matrix, pose_at, state_at, uncarried
from .skeleton import RigError

COLOURS = 8
RING, RINGS, APART = 2.42, 4.0, 0.5         # mesh spacings, see above
APART_STORED = 1.2
VERTICES = 1200                             # about what an opaque picture's mesh has, whatever its size
THRESHOLDS = 1, 4, 8, 16, 32                # of the mesh: the lowest that leaves at most CORNERS outline corners
CORNERS = 10000
REACH, REACH_SHARE = 24.0, 0.015            # how far a spot moves to something visible: px, or of the longer side
NODES, NODE_SHARE = (3, 6), 0.12            # a drawn chain's nodes: one per this share of the canvas diagonal
LEAST_SCALE = 0.01
_counted = None                             # (weak reference to an alpha, simplify, its threshold or None: scattered)
GROUPS = 'chain', 'pin', 'bone', 'param'    # where a card lists a part

# The engine's presets (puppet/engine/presets.ts), copied: tests/test_puppet_rig.py reads that file and compares.
PRESETS = {name: {'stiffness': stiffness, 'damping': damping, 'gravity': 0,
                  'wind': dict(zip(('strength', 'direction', 'frequency', 'gust'), wind)),
                  'breath': dict(zip(('period_s', 'amplitude'), breath)),
                  'stretch': stretch, 'falloff': falloff, 'settle_s': settle_s}
           for name, stiffness, damping, wind, breath, stretch, falloff, settle_s in (
               ('breeze', 120, 16, (4, 0, 0.7, 0.7), (0, 0), 0, 0.5, 6),
               ('gale', 200, 16, (30, 0, 1.5, 0.7), (0, 0), 0, 0.5, 4),
               ('long_hair', 30, 10, (0, 0, 1, 0), (0, 0), 0, 0.3, 12),
               ('ahoge', 500, 18, (0, 0, 1, 0), (0, 0), 0, 0.3, 5),
               ('skirt', 50, 10, (0, 0, 1, 0), (0, 0), 0, 0.2, 8),
               ('breath', 400, 40, (0, 0, 1, 0), (4, 0.03), 0, 0, 3),
               ('inertia', 2000, 100, (0, 0, 1, 0), (0, 0), 0, 0, 1.5))}


@dataclass(frozen=True)
class Part:
    id: str
    kind: str                               # 'chain' | 'position' | 'bend' | 'fixed' | 'bone' | 'param'
    name: str                               # '' when it has none
    off: bool
    follow: str | None                      # the id of the part it goes with; a bone's parent
    pins: tuple[str, ...]                   # a chain's root first; a bone and a parameter have none
    preset: str | None                      # a chain's
    changed: bool                           # a chain whose numbers are no longer its preset's
    baked: bool                             # a chain the clip has baked into keys
    key_times: tuple                        # source ms of its keys, ascending; not those baking wrote
    colour: int                             # 0 .. COLOURS - 1, by the order the parts were added in
    group: str = 'pin'                      # one of GROUPS


# ---------------------------------------------------------------- reading

def _chains(document) -> list[Mapping]:
    return [chain for chain in physics._items(document, 'chains') if chain.get('kind') == 'pins']


def _owners(document) -> dict[str, str]:
    """{pin id: the id of the part it belongs to}; a pin on two chains belongs to the first."""
    out = {node: f'chain:{chain["id"]}' for chain in reversed(_chains(document)) for node in chain['nodes']}
    for pin in document['pins']:
        out.setdefault(pin['id'], f'pin:{pin["id"]}')
    return out


def _number(item_id: str) -> int | None:
    found = re.fullmatch(r'[cq](\d{1,9})(?:_\d+)?', item_id)
    return int(found[1]) if found else None


def _part_channels(part: Part) -> list[str]:
    """The channels that hold the part's own keys: not the positions baking wrote for a chain's nodes."""
    if part.group == 'param':
        return [part.id]
    if part.group == 'bone':
        return [f'{part.id}.{field}' for field in skeleton.BONE_FIELDS]
    drives = [f'{part.id}.{key}' for key in physics.DRIVE_MAX] if part.kind == 'chain' and not part.baked else []
    return drives + [f'pin:{pin}.{field}' for k, pin in enumerate(part.pins) for field in _FIELDS
            if not (part.baked and k and field in ('x', 'y'))]


def _rigged_parts(document, record, group) -> list[Part]:
    """The bones or the parameters, in the document's order."""
    keys, out = _channels(record), []
    items = skeleton.bones(document) if group == 'bone' else parameters.parameters(document)
    for index, item in enumerate(items):
        name, parent = item.get('name'), item.get('parent') if group == 'bone' else None
        part = Part(id=f'{group}:{item["id"]}', kind=group, name=name if isinstance(name, str) else '', off=False,
                    follow=None if parent is None else f'bone:{parent}', pins=(), preset=None, changed=False, baked=False,
                    key_times=(), colour=index % COLOURS, group=group)
        times = {row[0] for channel in _part_channels(part) for row in _rows(keys.get(channel))}
        out.append(replace(part, key_times=tuple(sorted(times))))
    return out


def parts(document, record, groups=('chain', 'pin')) -> list[Part]:
    """Every part of the puppet in these of ``GROUPS``: chains and pins in the order they were added, then bones, then
    parameters, as the document has them."""
    out = _pinned_parts(document, record) if {'chain', 'pin'} & set(groups) else []
    for group in ('bone', 'param'):
        if group in groups:
            out += _rigged_parts(document, record, group)
    return [part for part in out if part.group in groups]


def _pinned_parts(document, record) -> list[Part]:
    owners, baked, keys = _owners(document), set(physics.baked(record)), _channels(record)
    found = [(f'chain:{chain["id"]}', 'chain', chain, tuple(chain['nodes'])) for chain in _chains(document)]
    found += [(f'pin:{pin["id"]}', pin['kind'], pin, (pin['id'],)) for pin in document['pins']
              if owners[pin['id']] == f'pin:{pin["id"]}']
    out = []
    for index, (part_id, kind, item, pins) in enumerate(found):
        number, chain, name = _number(item['id']), kind == 'chain', item.get('name')
        order = index if number is None else number
        part = Part(id=part_id, kind=kind, name=name if isinstance(name, str) else '', off=item.get('off') is True,
                    follow=owners.get(item.get('follow')), pins=pins, preset=item['preset'] if chain else None,
                    changed=chain and not _same(_numbers(item), PRESETS[item['preset']]),
                    baked=chain and item['id'] in baked, key_times=(), colour=order % COLOURS,
                    group='chain' if chain else 'pin')
        times = {row[0] for channel in _part_channels(part) for row in _rows(keys.get(channel))}
        out.append((order, index, replace(part, key_times=tuple(sorted(times)))))
    return [part for _order, _index, part in sorted(out, key=lambda row: row[:2])]


def part_of(document, record, part: str) -> Part:
    """The part with this id, or ``RigError('missing')``."""
    for found in parts(document, record, (part.partition(':')[0],)):
        if found.id == part:
            return found
    raise RigError('missing')


def drawn_document(document) -> dict:
    """The document without the parts that are switched off, what the engine opens; the very object when none is.
    A part that follows a pin left out follows nothing here, so it stays where its own keys put it."""
    off_chains = [chain['id'] for chain in _chains(document) if chain.get('off') is True]
    off = {pin['id'] for pin in physics._items(document, 'pins') if pin.get('off') is True}
    if not off_chains and not off:
        return document
    kept = [chain for chain in document['chains'] if chain['id'] not in off_chains]
    off |= ({node for chain in _chains(document) if chain['id'] in off_chains for node in chain['nodes']}
            - {node for chain in _chains({'chains': kept}) for node in chain['nodes']})

    def freed(item):
        if item.get('follow') not in off:
            return item
        return {key: value for key, value in item.items() if key not in ('follow', 'follow_by')}
    return dict(document, pins=[freed(pin) for pin in document['pins'] if pin['id'] not in off],
                chains=[freed(chain) for chain in kept])


# ---------------------------------------------------------------- where a pin fits

def _threshold(alpha, simplify: float) -> int:
    """The lowest of THRESHOLDS at which the engine surely takes the mesh, or ``RigError('scattered')``; see the
    module's text. A tool asks at every move of the pointer, with the same array, which nobody writes into."""
    global _counted
    known = _counted
    if known is None or known[0]() is not alpha or known[1] != simplify:
        known = _counted = weakref.ref(alpha), simplify, _lowest_threshold(alpha, simplify)
    if known[2] is None:
        raise RigError('scattered')
    return known[2]


def _lowest_threshold(alpha, simplify: float) -> int | None:
    import cv2
    import numpy as np
    margin = math.ceil(simplify) + 1
    grown = cv2.dilate(cv2.copyMakeBorder(alpha, *[margin] * 4, cv2.BORDER_CONSTANT, value=0),
                       np.ones([2 * margin + 1] * 2, np.uint8))
    if not grown.any():
        return THRESHOLDS[0]                # nothing to see: no spot will be found
    for threshold in THRESHOLDS:
        outlines = cv2.findContours((grown >= threshold).view(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)[0]
        if not outlines:
            return None                     # all of it is fainter than that
        corners = 3 * len(outlines)         # each keeps at least three
        if corners <= CORNERS:
            corners = sum(max(3, len(cv2.approxPolyDP(outline, min(.35 * simplify, .7), True))) for outline in outlines)
        if corners <= CORNERS:
            return threshold
    return None


def _generator(width: float, height: float, alpha, canvas: float = 0.) -> dict:
    """How the engine makes the mesh of a picture this size: everything visible covered (``_threshold``), about
    VERTICES vertices when it is opaque, its outline followed within a pixel (two on a 4096 px side). A layer that is a
    small part of the canvas (``canvas``: its area) gets fewer, at most twice as dense as the canvas's own would be."""
    spacing = max(4.0, math.sqrt(2 * width * height / (math.sqrt(3) * VERTICES)),
                  math.sqrt(2 * canvas / (math.sqrt(3) * VERTICES)) / 2)
    simplify = round(max(1.0, max(width, height) / 2048), 2)
    return {'kind': 'alpha_contour', 'threshold': 1 if alpha is None else _threshold(alpha, simplify),
            'spacing': round(spacing, 2), 'simplify': simplify}


def _layer(document, layer: str | None) -> Mapping:
    """The picture with this id among the document's ``parts``; the first without one."""
    if layer is None:
        return document['parts'][0]
    for item in document['parts']:
        if item['id'] == layer:
            return item
    raise RigError('missing')


def _mesh_of(document, alpha=None, layer: str | None = None) -> dict:
    """The mesh new pins go on: the one the layer has, or the one its first pin will add (for ``alpha``)."""
    part = _layer(document, layer)
    for mesh in document['meshes']:
        if mesh['part'] == part['id']:
            return mesh
    taken = {mesh['id'] for mesh in document['meshes']}
    return {'id': next(name for name in (f'm{n}' for n in range(len(taken) + 1)) if name not in taken),
            'part': part['id'], 'vertices': [], 'uvs': [], 'triangles': [],
            'generator': _generator(*part['rect'][2:], alpha, document['canvas']['width'] * document['canvas']['height'])}


def _spacing(mesh) -> float:
    """The mesh's spacing; of a mesh stored with its vertices its longest edge, which no neighbour exceeds."""
    if not mesh['vertices']:
        return mesh['generator']['spacing']
    at = list(zip(mesh['vertices'][::2], mesh['vertices'][1::2]))
    corners = mesh['triangles']
    return max((math.dist(at[corners[k]], at[corners[k + step]]) for k in range(0, len(corners), 3)
                for step in (1, 2)), default=1.0)


def min_gap(document, kind: str, other: str = 'bend', layer: str | None = None) -> float:
    """The least distance in canvas pixels between a new pin of this kind ('chain' for a chain's nodes) and one
    of kind ``other`` its layer has; by default to a bend pin, which needs the most room."""
    mesh = _mesh_of(document, layer=layer)
    apart = APART_STORED if mesh['vertices'] else APART
    return (apart, RING, RINGS)[(kind == 'bend') + (other == 'bend')] * _spacing(mesh)


def _visible_spot(document, mesh, at, alpha) -> tuple[float, float]:
    """``at``, or the nearest place within reach of it that the mesh covers, or ``RigError('outside')``."""
    from_x, from_y, width, height = _layer(document, mesh['part'])['rect']
    x, y = float(at[0]) - from_x, float(at[1]) - from_y             # in the layer's picture from here on
    if not (math.isfinite(x) and math.isfinite(y)):
        raise RigError('outside')
    reach = max(REACH, REACH_SHARE * max(document['canvas']['width'], document['canvas']['height']))
    if alpha is None:
        spot = min(max(x, 0.), width), min(max(y, 0.), height)
        if math.dist(spot, (x, y)) > reach:
            raise RigError('outside')
        return round(spot[0] + from_x, 3), round(spot[1] + from_y, 3)
    import numpy as np
    rows, columns = alpha.shape
    kx, ky = columns / width, rows / height
    left, right = max(0, math.floor((x - reach) * kx)), min(columns, math.ceil((x + reach) * kx) + 1)
    top, bottom = max(0, math.floor((y - reach) * ky)), min(rows, math.ceil((y + reach) * ky) + 1)
    if left >= right or top >= bottom:
        raise RigError('outside')
    # The window with one more pixel all round. In a picture of another size than the canvas a pixel only counts
    # when its neighbours are visible too: scaling blurs the outline, and the mesh must cover the spot.
    around = alpha[np.ix_(np.clip(np.arange(top - 1, bottom + 1), 0, rows - 1),
                          np.clip(np.arange(left - 1, right + 1), 0, columns - 1))]
    around = around >= (mesh.get('generator') or {}).get('threshold', 1)
    visible = around[1:-1, 1:-1]
    if (columns, rows) != (width, height):
        visible = np.logical_and.reduce([around[1 + dy:around.shape[0] - 1 + dy, 1 + dx:around.shape[1] - 1 + dx]
                                         for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    if 0 <= x <= width and 0 <= y <= height:
        if visible[min(int(y * ky), rows - 1) - top, min(int(x * kx), columns - 1) - left]:
            return round(x + from_x, 3), round(y + from_y, 3)
    ys, xs = np.nonzero(visible)
    if not len(xs):
        raise RigError('outside')
    spots_x, spots_y = (xs + left + .5) / kx, (ys + top + .5) / ky
    distance = np.hypot(spots_x - x, spots_y - y)
    nearest = int(np.argmin(distance))
    if distance[nearest] > reach:
        raise RigError('outside')
    return round(float(spots_x[nearest]) + from_x, 3), round(float(spots_y[nearest]) + from_y, 3)


def _check_gaps(document, kind, spots, mesh) -> None:
    """``RigError('too_close')`` when a pin of the same mesh is too near; a switched-off one too, it may be switched on
    again."""
    there = [pin for pin in document['pins'] if pin['mesh'] == mesh['id']]
    gaps = {other: min_gap(document, kind, other, mesh['part']) for other in {pin['kind'] for pin in there}}
    for pin in there:
        if any(math.dist(spot, pin['position']) < gaps[pin['kind']] for spot in spots):
            raise RigError('too_close')


def check_spot(document, kind: str, at, alpha=None, layer: str | None = None) -> tuple[float, float]:
    """Where a new pin of this kind ('chain': a chain's node) aimed at ``at`` goes, or a ``RigError``. ``alpha``:
    the layer's alpha, (H, W) uint8, scaled to its ``rect`` (a single picture's is the canvas), exact when it has that
    size; None: opaque. Before there is a part, give it in the picture's own size: the mesh is chosen by it
    (``_threshold``)."""
    mesh = _mesh_of(document, alpha, layer)
    spot = _visible_spot(document, mesh, at, alpha)
    _check_gaps(document, kind, [spot], mesh)
    return spot


# ---------------------------------------------------------------- the document

def _copied(document) -> dict:
    """A document whose pins and chains may be changed without touching ``document``."""
    return dict(document, pins=[dict(pin) for pin in document['pins']],
                chains=[dict(chain) for chain in document['chains']])


def _item(document, part: str) -> dict:
    """The pin or chain of a part, in ``document`` itself."""
    kind, _, name = part.partition(':')
    found = None                                                # a bone or a parameter is no item to change here
    if kind == 'chain':
        found = next((chain for chain in _chains(document) if chain['id'] == name), None)
    elif kind == 'pin':
        found = next((pin for pin in document['pins'] if pin['id'] == name), None)
        if found is not None and _owners(document)[name] != part:
            found = None                                        # a chain's node is no part of its own
    if found is None:
        raise RigError('missing')
    return found


def _chain(document, part: str) -> dict:
    if not part.startswith('chain:'):
        raise RigError('missing')
    return _item(document, part)


def _goes_round(document, pin: str) -> bool:
    """Whether what the pin follows leads round in a ring."""
    found, at, seen = links(document), pin, set()
    while at in found:
        if at in seen:
            return True
        seen.add(at)
        at = found[at]
    return False


def _willing(document) -> list[tuple[dict, str]]:
    """(item, the pin it is judged by) of what goes with a pin by itself: chains, by their root, and position pins."""
    owners = _owners(document)
    return [(chain, chain['nodes'][0]) for chain in _chains(document)] + [
        (pin, pin['id']) for pin in document['pins']
        if pin['kind'] == 'position' and owners[pin['id']] == f'pin:{pin["id"]}']


def _choose(document, item, at: str, only: str | None = None) -> None:
    """Let ``item``, which follows nothing, go with the nearest bend pin of its layer; not when a fixed pin is nearer,
    or it would lead round in a ring, or the nearest is not ``only``. ``document`` is a copy of our own, changed here;
    switched-off pins are not looked at."""
    owners, places = _owners(document), {pin['id']: pin['position'] for pin in document['pins']}
    mesh = next(pin['mesh'] for pin in document['pins'] if pin['id'] == at)
    anchors = [pin for pin in document['pins'] if pin['mesh'] == mesh and pin['kind'] != 'position'
               and pin.get('off') is not True and owners[pin['id']] == f'pin:{pin["id"]}']
    nearest = min(anchors, key=lambda pin: math.dist(pin['position'], places[at]), default=None)
    if nearest is None or nearest['kind'] != 'bend' or only not in (None, nearest['id']):
        return
    item['follow'] = nearest['id']
    if _goes_round(document, at):
        del item['follow']


def _extended(document, mesh) -> tuple[dict, int]:
    """(a copy to add to, with the mesh; the number of the next part)."""
    out = _copied(document)
    if all(mesh['id'] != known['id'] for known in out['meshes']):
        out['meshes'] = [*out['meshes'], mesh]
    numbers = [_number(item['id']) for section in ('pins', 'chains') for item in out[section]]
    return out, max((number for number in numbers if number is not None), default=-1) + 1


def add_pin(document, kind: str, at, *, name: str, alpha=None, layer: str | None = None) -> tuple[dict, str]:
    """(the document with one more pin, its part id); ``at``: in the picture at rest, moved as ``check_spot`` does."""
    if kind not in PIN_KINDS:
        raise ValueError(f'图钉的种类必须是 {"、".join(PIN_KINDS)} 之一（现在是 {kind!r}）')
    mesh = _mesh_of(document, alpha, layer)
    spot = _visible_spot(document, mesh, at, alpha)
    _check_gaps(document, kind, [spot], mesh)
    out, number = _extended(document, mesh)
    out['pins'].append({'id': f'q{number}', 'mesh': mesh['id'], 'position': list(spot), 'kind': kind, 'name': name})
    if kind == 'position':
        _choose(out, out['pins'][-1], f'q{number}')
    elif kind == 'bend':
        for item, at in _willing(out):
            if 'follow' not in item and item.get('follow_by') != 'user':
                _choose(out, item, at, only=f'q{number}')
    return out, f'pin:q{number}'


def _along(points, count: int) -> list[tuple[float, float]]:
    """``count`` points at equal steps along the stroke, its two ends included."""
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    step, out, k, before = sum(lengths) / (count - 1), [points[0]], 0, 0.
    for n in range(1, count - 1):
        while k < len(lengths) - 1 and before + lengths[k] < n * step:
            before += lengths[k]
            k += 1
        share = (n * step - before) / lengths[k] if lengths[k] else 0.
        (ax, ay), (bx, by) = points[k:k + 2]
        out.append((ax + share * (bx - ax), ay + share * (by - ay)))
    return [*out, points[-1]]


def add_chain(document, stroke, *, name: str, preset: str = 'breeze', alpha=None,
              layer: str | None = None) -> tuple[dict, str]:
    """(the document with a sway chain along ``stroke``, its part id): the stroke's first point is the root. Nodes
    at equal steps, one per NODE_SHARE of the canvas diagonal within NODES, fewer (at least 2) where they would
    be too close to each other."""
    if preset not in PRESETS:
        raise ValueError(f'没有这种摆法：{preset!r}')
    points = [(float(x), float(y)) for x, y in stroke]
    length = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    apart = min_gap(document, 'chain', 'position', layer)
    if not apart <= length < math.inf:
        raise RigError('too_short')
    mesh, diagonal = _mesh_of(document, alpha, layer), math.hypot(document['canvas']['width'], document['canvas']['height'])
    least, most = NODES
    for count in range(min(most, max(least, round(length / (NODE_SHARE * diagonal)))), 1, -1):
        spots = [_visible_spot(document, mesh, at, alpha) for at in _along(points, count)]
        if all(math.dist(a, b) >= apart for k, a in enumerate(spots) for b in spots[:k]):
            break
    else:
        raise RigError('too_short')
    _check_gaps(document, 'chain', spots, mesh)
    out, number = _extended(document, mesh)
    nodes = [f'c{number}_{k}' for k in range(len(spots))]
    out['pins'] += [{'id': node, 'mesh': mesh['id'], 'position': list(spot), 'kind': 'position'}
                    for node, spot in zip(nodes, spots)]
    out['chains'].append({'id': f'c{number}', 'name': name, 'kind': 'pins', 'nodes': nodes, 'preset': preset,
                          'seed': number})
    _choose(out, out['chains'][-1], nodes[0])
    return out, f'chain:c{number}'


def remove(document, record, part: str) -> tuple[dict, dict]:
    """The document and the record without the part and its keys. What followed it chooses again, or follows nothing;
    of a bone and a parameter see ``skeleton.remove_bone`` and ``parameters.param_removed``."""
    group, _, name = part.partition(':')
    if group == 'bone':
        return skeleton.remove_bone(document, record, name)
    if group == 'param':
        return parameters.param_removed(document, record, name)
    out, gone = _copied(document), _item(document, part)
    if part.startswith('chain:'):
        out['chains'] = [chain for chain in out['chains'] if chain['id'] != gone['id']]
        pins = set(gone['nodes']) - {node for chain in _chains(out) for node in chain['nodes']}
        record = without_drives(_unbaked(record, gone['id']), part)
    else:
        pins = {gone['id']}
    out['pins'] = [pin for pin in out['pins'] if pin['id'] not in pins]
    bereft = [item for item in (*_chains(out), *out['pins']) if item.get('follow') in pins]
    for item in bereft:
        del item['follow']
        item.pop('follow_by', None)
    for item, at in _willing(out):
        if any(item is other for other in bereft):
            _choose(out, item, at)
    return out, _without_keys(record, pins)


def _with(document, part: str, **fields) -> dict:
    """The document with these fields of the part's pin or chain set, or taken away when None."""
    out = _copied(document)
    item = _item(out, part)
    for key, value in fields.items():
        item.pop(key, None)
        if value is not None:
            item[key] = value
    return out


def renamed(document, part: str, name: str) -> dict:
    group, _, item = part.partition(':')
    if group == 'bone':
        return skeleton.bone_renamed(document, item, name)
    if group == 'param':
        return parameters.param_renamed(document, item, name)
    return _with(document, part, name=str(name))


def switched(document, part: str, off: bool) -> dict:
    """Switched off: kept, but left out of the drawing (``drawn_document``). Its followers stay its followers and are
    carried again once it is on."""
    return _with(document, part, off=True if off else None)


def following(document, part: str, target: str | None) -> dict:
    """The part goes with the part ``target`` (a bend pin, or a position pin on no chain), or with nothing (None),
    because a person says so: it is not chosen automatically any more."""
    item = _item(document, part)
    if target is None:
        return _with(document, part, follow=None, follow_by='user')
    followed = _item(document, target)
    if target.startswith('chain:') or followed['kind'] == 'fixed' or item['kind'] == 'fixed':
        raise RigError('unfollowable')
    out = _with(document, part, follow=followed['id'], follow_by='user')
    if _goes_round(out, item['nodes'][0] if part.startswith('chain:') else item['id']):
        raise RigError('cycle')
    return out


# ---------------------------------------------------------------- how a chain sways

def _numbers(chain) -> dict:
    """The chain's numbers as the engine resolves them: its preset's with ``params`` laid over them."""
    out = dict(PRESETS[chain['preset']])
    for key, value in (chain.get('params') or {}).items():
        out[key] = {**out[key], **value} if isinstance(value, Mapping) else value
    return out


def _same(numbers, preset) -> bool:
    """Whether a chain with these numbers sways as the preset does: the other numbers of a wind or a breath that
    is nothing in both do not count."""
    def near(a, b):
        return math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-9)

    def nothing(values):
        return 0 in (values.get('strength', 1), values.get('period_s', 1), values.get('amplitude', 1))
    for key, value in preset.items():
        if not isinstance(value, Mapping):
            if not near(numbers[key], value):
                return False
        elif not (nothing(value) and nothing(numbers[key])) and not all(near(numbers[key][k], value[k]) for k in value):
            return False
    return True


def _clamped(value, low, high) -> float:
    return min(max(float(value), low), high)


def with_preset(document, part: str, preset: str) -> dict:
    """The chain sways as the preset says, its own numbers gone."""
    if preset not in PRESETS:
        raise ValueError(f'没有这种摆法：{preset!r}')
    _chain(document, part)
    return _with(document, part, preset=preset, params=None)


def feel(document, part: str) -> dict:
    """What the card's sliders show for a chain: ``soft`` and ``bounce`` 0..1, and ``wind`` 0..1 with ``wind_left``
    (it blows to the left); for the preset 'breath' instead of the wind ``depth``, the share of its length the chain
    stretches by (0..0.5), and ``period``, the seconds one breath takes.

    stiffness = 2000 * 0.01^soft, damping = 2 (1.2 - 1.1 bounce) sqrt(stiffness), wind.strength = 40 wind^2."""
    chain = _chain(document, part)
    numbers = _numbers(chain)
    stiffness, out = numbers['stiffness'], {'soft': 1., 'bounce': 0.}
    if stiffness > 0:
        out = {'soft': _clamped(math.log(stiffness / 2000) / math.log(.01), 0, 1),
               'bounce': _clamped((1.2 - numbers['damping'] / (2 * math.sqrt(stiffness))) / 1.1, 0, 1)}
    if chain['preset'] == 'breath':
        return {**out, 'depth': float(numbers['breath']['amplitude']), 'period': float(numbers['breath']['period_s'])}
    return {**out, 'wind': _clamped(math.sqrt(max(0., numbers['wind']['strength']) / 40), 0, 1),
            'wind_left': math.cos(numbers['wind']['direction']) < 0}


def without_drives(record, part):
    return parameters.without_channels(record, {f'{part}.{field}' for field in physics.DRIVE_MAX}.__contains__)


def feel_at(document, record, part, ms):
    values = feel(document, part)
    for field, limit in physics.DRIVE_MAX.items():
        if field in values:
            keyed = parameters._sampled(_channels(record).get(f'{part}.{field}'), ms)
            if keyed is not None:
                values[field] = _clamped(keyed, 0., limit)
    return values


def tune(document, record, part, ms, **values):
    # A diamond starts a track. Until then the slider still edits the static preset.
    keyed = {f'{part}.{field}': values.pop(field) for field in physics.DRIVE_MAX
             if field in values and _channels(record).get(f'{part}.{field}')}
    if keyed:
        record = parameters.channels_keyed(record, ms, keyed)
    if values:
        document = with_feel(document, part, **values)
    return document, record


def toggle_drive(document, record, parts, field, ms):
    # For a group, keep each chain's own value rather than keying their average.
    values = {}
    for part in parts:
        now = feel_at(document, record, part, ms)
        if field in now:
            values[f'{part}.{field}'] = now[field]
    keys = _channels(record)
    if values and all(any(row[0] == ms for row in _rows(keys.get(k))) for k in values):
        for channel in values:
            keys[channel] = [row for row in _rows(keys[channel]) if row[0] != ms]
            if not keys[channel]:
                del keys[channel]
        return _with_keys(record, keys)
    return parameters.channels_keyed(record, ms, values) if values else record


def with_feel(document, part: str, **values) -> dict:
    """The chain with some of ``feel``'s values set, the others as they show. Changing ``soft`` changes the damping
    with the stiffness, so ``bounce`` goes on showing the same; the engine takes a damping of at most 100, so near
    ``soft`` 0 the least bounce is 0.07. A wind on a chain whose preset has none comes in the gusts of 'breeze':
    without them it would only push the chain aside."""
    unknown = set(values) - {'soft', 'bounce', 'wind', 'wind_left', 'depth', 'period'}
    if unknown:
        raise ValueError(f'不认识的手感：{"、".join(sorted(unknown))}')
    chain, shown = _chain(document, part), feel(document, part)
    numbers = _numbers(chain)
    params = {key: dict(value) if isinstance(value, Mapping) else value
              for key, value in (chain.get('params') or {}).items()}
    if 'soft' in values:
        params['stiffness'] = numbers['stiffness'] = 2000 * .01 ** _clamped(values['soft'], 0, 1)
    if 'soft' in values or 'bounce' in values:
        bounce = _clamped(values.get('bounce', shown['bounce']), 0, 1)
        params['damping'] = _clamped(2 * (1.2 - 1.1 * bounce) * math.sqrt(numbers['stiffness']), .1, 100)
    wind, breath = params.pop('wind', {}), params.pop('breath', {})
    if 'wind' in values:
        wind['strength'] = 40 * _clamped(values['wind'], 0, 1) ** 2
        if wind['strength'] > 0 and numbers['wind']['gust'] == 0 and 'gust' not in wind:
            wind.update({key: PRESETS['breeze']['wind'][key] for key in ('frequency', 'gust')})
    if 'wind_left' in values:
        wind['direction'] = math.pi if values['wind_left'] else 0
    if 'depth' in values:
        breath['amplitude'] = _clamped(values['depth'], 0, .5)
    if 'period' in values:
        breath['period_s'] = _clamped(values['period'], .5, 60)
    params.update({key: value for key, value in (('wind', wind), ('breath', breath)) if value})
    return _with(document, part, params=params or None)


# ---------------------------------------------------------------- the clip's keys

def _without_keys(record, pins) -> dict:
    gone = {f'pin:{pin}.{field}' for pin in pins for field in _FIELDS}
    return _with_keys(record, {name: rows for name, rows in _channels(record).items() if name not in gone})


def _unbaked(record, chain: str) -> dict:
    out, left = dict(record), [name for name in physics.baked(record) if name != chain]
    out.pop(physics.BAKED, None)
    return {**out, physics.BAKED: left} if left else out


def frame_time(record, source_ms) -> int:
    """Where a key goes for the puppet's frame that is drawn at ``source_ms``: that frame's time in whole ms, rounded
    down, so never after it (see the module's text)."""
    from .picture import frame_index
    fps = frame_rate(record)
    return math.floor(physics.frame_ms(frame_index(source_ms, fps), fps))


def keyed(record, pin: str | None, source_ms, **values) -> dict:
    """The record with the pin's own ``x``, ``y`` (canvas pixels), ``rotation`` (degrees) or ``scale`` keyed at
    ``source_ms``: the numbers as they are stored, before following and the root. ``pin`` None: the root's, its x
    and y how far the whole puppet is moved. A key there is replaced and keeps its curve."""
    start, given = 'root' if pin is None else f'pin:{pin}', {}
    for field, value in values.items():
        if field not in _FIELDS:
            raise ValueError(f'不认识的通道：{field}')
        given[f'{start}.{field}'] = max(float(value), LEAST_SCALE) if field == 'scale' else value
    return parameters.channels_keyed(record, source_ms, given)


def own_values(document, record, pin: str | None, source_ms) -> dict:
    """``{x, y, rotation, scale}`` the pin's own keys give at ``source_ms`` (``keyed``'s numbers): its rest position,
    0 and 1 without keys. ``pin`` None: the root's."""
    alone = [{'id': item['id'], 'position': item['position']} for item in document['pins'] if item['id'] == pin]
    if pin is not None and not alone:
        raise RigError('missing')
    pose = pose_at({'pins': alone, 'animations': document.get('animations')}, record, source_ms)
    if pin is None:
        found = pose['root']
    else:
        x, y = alone[0]['position']
        found = pose['pins'].get(pin) or {'x': x, 'y': y, 'rotation': 0., 'scale': 1.}
    return {**found, 'rotation': math.degrees(found['rotation'])}


def _root_of(document, root) -> tuple[dict, tuple[float, float]]:
    """(the root as a pose that carries the canvas centre, the centre): ``carried`` and ``uncarried`` take them."""
    centre = document['canvas']['width'] / 2, document['canvas']['height'] / 2
    return {**root, 'x': centre[0] + root['x'], 'y': centre[1] + root['y']}, centre


def handles(document, record, source_ms) -> dict:
    """``{pin id: (x, y, rotation, scale)}`` of every pin that is drawn, as a picture whose pose is taken at
    ``source_ms`` has them (``frame_time`` gives the moment for a playhead):
    canvas pixels after following and the root, with the root's turn and scale in theirs; and ``'root'``: where the
    canvas centre is now, the root's turn and its scale."""
    drawn = drawn_document(document)
    state = state_at(drawn, record, source_ms)
    root, centre = _root_of(drawn, state.root)
    out = {'root': (root['x'], root['y'], math.degrees(root['rotation']), root['scale'])}
    still = out['root'] == (*centre, 0, 1)
    for pin in drawn['pins']:
        own = state.pins.get(pin['id']) if pin['kind'] != 'fixed' else None
        own = own or {'x': pin['position'][0], 'y': pin['position'][1], 'rotation': 0., 'scale': 1.}
        place, turned, grown = (own['x'], own['y']), own['rotation'] + root['rotation'], own['scale'] * root['scale']
        m = place_matrix(drawn, state, pin.get('mesh'), pin['position'])
        if m is not None:
            place, turned, grown = skeleton.moved(m, place), turned + math.atan2(m[1], m[0]), grown * skeleton.growth(m)
        x, y = place if still else carried(root, centre, place)
        out[pin['id']] = (x, y, math.degrees(turned), grown)
    return out


def unrooted(document, record, source_ms, at) -> tuple[float, float]:
    """The place in the canvas before the root moved it that is shown at ``at`` at ``source_ms``: where to add a pin
    aimed at ``at`` when only the whole puppet was moved."""
    root, centre = _root_of(document, state_at(document, record, source_ms).root)
    return uncarried(root, centre, at)


class _Skinned:
    """A moment's bones without what moves the layers whole."""

    def __init__(self, state):
        self.skins, self.parts = state.skins, {}


def resting_place(document, record, source_ms, layer: str, at, *, _state=None) -> tuple[float, float] | None:
    """The place in the picture at rest that this layer shows at ``at`` at ``source_ms``: the root, its bones and what
    parameters move undone (not its pins', its warp and its sway). None when the layer is not there."""
    state = state_at(document, record, source_ms) if _state is None else _state
    root, centre = _root_of(document, state.root)
    place = uncarried(root, centre, at)
    found = state.parts.get(layer)
    if found is not None and found[0] is not None:
        undone = skeleton.inverse(found[0])
        if undone is None:
            return None
        place = skeleton.moved(undone, place)
    mesh = next((mesh for mesh in document['meshes'] if mesh['part'] == layer and mesh.get('weights')), None)
    if mesh is None or not any(state.skins):
        return place
    import numpy as np
    rest, bones = np.array(mesh['vertices'], float).reshape(-1, 2), _Skinned(state)
    skinned = [spot if (skin := place_matrix(document, bones, mesh['id'], spot)) is None else skeleton.moved(skin, spot)
               for spot in map(tuple, rest)]
    corners = np.array(mesh['triangles'], int).reshape(-1, 3)
    a, b, c = (np.array(skinned, float)[corners[:, k]] for k in range(3))
    (bx, by), (cx, cy), (px, py) = (b - a).T, (c - a).T, (np.array(place) - a).T
    size = bx * cy - by * cx
    with np.errstate(divide='ignore', invalid='ignore'):
        u, v = (px * cy - py * cx) / size, (bx * py - by * px) / size
    inside = np.flatnonzero((u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9))
    if not len(inside):
        return None
    k = inside[-1]                                              # drawn last
    a, b, c = rest[corners[k]]
    x, y = a + u[k] * (b - a) + v[k] * (c - a)
    return float(x), float(y)


def layer_at(document, record, source_ms, at, alphas: Mapping | None = None) -> str | None:
    """The id of the topmost layer (one of the document's ``parts``) that shows something at ``at`` at ``source_ms``,
    None when there is none. ``alphas``: {layer id: its alpha, (H, W) uint8, scaled to its ``rect``}; one that is not
    there counts as opaque."""
    document = drawn_document(document)
    state = state_at(document, record, source_ms)
    for layer in sorted((item for item in document['parts'] if item['visible']), key=lambda item: item['order'],
                        reverse=True):
        found = state.parts.get(layer['id'])
        opacity = layer.get('opacity', 1) if found is None or found[1] is None else found[1]
        place = resting_place(document, record, source_ms, layer['id'], at, _state=state) if opacity > 0 else None
        if place is None:
            continue
        left, top, width, height = layer['rect']
        across, down = (place[0] - left) / width, (place[1] - top) / height
        if not (0 <= across < 1 and 0 <= down < 1):
            continue
        alpha = (alphas or {}).get(layer['id'])
        if alpha is None or alpha[int(down * alpha.shape[0]), int(across * alpha.shape[1])] > 8:
            return layer['id']
    return None


def dragged(document, record, part: str, source_ms, *, pin: str | None = None, to=None, rotation=None,
            scale=None) -> dict:
    """The record with keys at ``source_ms`` that put a handle where it is dragged: at ``to``, turned to
    ``rotation`` degrees, at ``scale``, all as ``handles`` gives them. A chain held by its root (or ``pin`` None)
    moves as a whole, another node alone; a chain is not turned or scaled (``ValueError``). A fixed pin does not
    move: the record as it is."""
    found = part_of(document, record, part)
    held = pin if pin is not None or not found.pins else found.pins[0]
    if found.off or held not in found.pins:                     # a bone and a parameter have no pin to hold
        raise RigError('missing')
    if found.kind == 'chain' and (rotation is not None or scale is not None):
        raise ValueError('摆动链没有自己的旋转和大小')
    if found.baked:
        raise RigError('baked')
    if found.kind == 'fixed':
        return record
    ms, drawn = _ms(source_ms), drawn_document(document)
    state, shown = state_at(drawn, record, ms), handles(drawn, record, ms)
    root, centre = _root_of(drawn, state.root)
    places = {item['id']: item for item in drawn['pins']}
    moves = {node: place_matrix(drawn, state, places[node].get('mesh'), places[node]['position']) for node in found.pins}
    undone = {node: skeleton.inverse(m) for node, m in moves.items() if m is not None}
    if None in undone.values():
        return record                                           # its layer has no width at this moment
    followed = links(drawn).get(held)                           # the same for every node of a chain
    carrier = state.pins.get(followed)                          # None: nothing carries it, or that is at rest
    rest = places[followed]['position'] if followed in places else None
    if to is not None:
        by = to[0] - shown[held][0], to[1] - shown[held][1]
        for node in found.pins if held == found.pins[0] else (held,):
            at = uncarried(root, centre, to if node == held else (shown[node][0] + by[0], shown[node][1] + by[1]))
            at = skeleton.moved(undone[node], at) if node in undone else at
            if carrier is not None:
                at = uncarried(carrier, rest, at)
            record = keyed(record, node, ms, x=at[0], y=at[1])
    turned, grown = root['rotation'], root['scale']
    if moves[held] is not None:
        turned, grown = turned + math.atan2(moves[held][1], moves[held][0]), grown * skeleton.growth(moves[held])
    if carrier is not None:
        turned, grown = turned + carrier['rotation'], grown * carrier['scale']
    if rotation is not None:
        record = keyed(record, held, ms, rotation=rotation - math.degrees(turned))
    if scale is not None:
        record = keyed(record, held, ms, scale=scale / grown)
    return record


def root_dragged(record, source_ms, *, x=None, y=None, rotation=None, scale=None) -> dict:
    """The record with the whole puppet's keys at ``source_ms``: ``x`` and ``y`` how far it is moved (canvas pixels,
    0 at rest: ``handles``'s root less the canvas centre), ``rotation`` in degrees, ``scale``."""
    given = {'x': x, 'y': y, 'rotation': rotation, 'scale': scale}
    return keyed(record, None, source_ms, **{field: value for field, value in given.items() if value is not None})


def _rekeyed(record, part_pins, change) -> dict:
    """The record with ``change(rows)`` for each channel of these pins that has keys; one it does not change stays
    as it is, damaged keys and all."""
    keys = _channels(record)
    for channel in (_part_channels(part_pins) if isinstance(part_pins, Part) else
                    [f'pin:{pin}.{field}' for pin in part_pins for field in _FIELDS]):
        rows = _rows(keys.get(channel))
        changed = change(rows)
        if changed != rows:
            keys[channel] = changed
            if not changed:
                del keys[channel]
    return _with_keys(record, keys)


def key_moved(record, part_pins, from_ms, to_ms) -> dict:
    """The keys at ``from_ms`` of these pins moved to ``to_ms``, in every channel that has one, in place of a key
    there. ``part_pins``: pin ids, or a ``Part``, whose keys written by baking are then left alone."""
    to_ms = max(0, _ms(to_ms))

    def moved(rows):
        if from_ms == to_ms or all(row[0] != from_ms for row in rows):
            return rows
        return sorted([[to_ms, *row[1:]] if row[0] == from_ms else row for row in rows if row[0] != to_ms],
                      key=lambda row: row[0])
    return _rekeyed(record, part_pins, moved)


def key_removed(record, part_pins, ms) -> dict:
    """Without the keys at ``ms`` of these pins (as in ``key_moved``)."""
    return _rekeyed(record, part_pins, lambda rows: [row for row in rows if row[0] != ms])


def cleared(document, record, part: str) -> dict:
    """The record without any key of the part: it is as drawn again. A baked chain sways again."""
    found = part_of(document, record, part)
    if found.group in ('bone', 'param'):
        return parameters.without_channels(record, set(_part_channels(found)).__contains__)
    record = _without_keys(record, found.pins)
    if found.kind == 'chain':
        record = without_drives(record, part)
    return _unbaked(record, part.partition(':')[2]) if found.baked else record
