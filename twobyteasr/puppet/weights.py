"""Which bone carries which piece of a picture: meshes that bend with bones, and the weights of their vertices
(numpy; no Qt, no engine).

A mesh's ``weights`` are ``{"bones": [id, ...], "data": [...]}``, data for each vertex in turn how many bones hold it
and for each its index into ``bones`` and its weight. Only a mesh that is stored with its vertices has them. Here a
vertex has at most ``MOST`` bones and its weights add up to 1.

``auto_weights`` gives a part a mesh that bends: a grid over what is visible (``grid_mesh``) in place of no mesh or of
one the engine generates, and weights by how near each vertex lies to each bone. A grid's cells are fine enough for
the part's pins, so that each still has a vertex to itself and a bend pin its ring (``puppet/engine/arap.ts``); the
pins themselves stay where they are. ``painted`` is one dab of the weight brush. Documents go in as they are and come
out as new ones; what cannot be done is a ``RigError`` (the codes are in ``rig.py``'s text).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

import numpy as np

from .skeleton import RigError

CELLS = 14                      # of a grid along its longer side
FINEST = 96                     # cells along the longer side that pins may ask for
PER_CANVAS = 36                 # auto_weights: a cell is no larger than this share of the canvas's longer side
MOST = 4                        # bones that hold one vertex
FAINT = .01                     # of a vertex: weights below are left out when they are made anew
_CUT = .75                      # of a dab's effect where the pointer is between the vertices


# ---------------------------------------------------------------- the grid

def grid_mesh(alpha, rect, cells: int = CELLS) -> dict[str, list]:
    """``{'vertices', 'uvs', 'triangles'}`` of a grid over what is visible in a picture, as a document stores a mesh.

    ``alpha``: the picture's, (H, W) uint8; ``rect``: ``[x, y, width, height]`` where the canvas has it; ``cells``: along
    its longer side. Vertices are canvas pixels, uvs pixels of ``alpha``. A cell is kept when a pixel that shows lies in
    it or right beside it, so nothing is cut off; where two kept cells would meet in a corner only, a cell between them
    is kept too, so that a pin never turns a piece about one vertex. A picture with nothing to see keeps every cell."""
    alpha = np.asarray(alpha)
    alpha = alpha[..., -1] if alpha.ndim == 3 else alpha
    high, wide = alpha.shape
    x, y, width, height = (float(value) for value in rect)
    size = max(width, height) / max(1, int(cells))
    columns, rows = max(1, round(width / size)), max(1, round(height / size))
    us, vs = np.linspace(0, wide, columns + 1), np.linspace(0, high, rows + 1)
    seen = np.zeros((high + 1, wide + 1), np.int64)             # how many visible pixels lie above and left
    seen[1:, 1:] = (alpha > 0).cumsum(0).cumsum(1)
    left, right = np.clip(np.floor(us[:-1]).astype(int) - 1, 0, wide), np.clip(np.ceil(us[1:]).astype(int) + 1, 0, wide)
    top, bottom = np.clip(np.floor(vs[:-1]).astype(int) - 1, 0, high), np.clip(np.ceil(vs[1:]).astype(int) + 1, 0, high)
    kept = (seen[np.ix_(bottom, right)] - seen[np.ix_(top, right)] - seen[np.ix_(bottom, left)] + seen[np.ix_(top, left)]) > 0
    if not kept.any():
        kept[:] = True
    while True:
        a, b, c, d = kept[:-1, :-1], kept[:-1, 1:], kept[1:, :-1], kept[1:, 1:]
        falling, rising = a & d & ~b & ~c, b & c & ~a & ~d
        if not (falling.any() or rising.any()):
            break
        b |= falling
        a |= rising
    corner = np.zeros((rows + 1, columns + 1), bool)
    for part in (corner[:-1, :-1], corner[:-1, 1:], corner[1:, :-1], corner[1:, 1:]):
        part |= kept
    number = np.cumsum(corner).reshape(corner.shape) - 1
    j, i = np.nonzero(corner)
    uvs = np.stack([us[i], vs[j]], 1)
    vertices = np.stack([x + width * i / columns, y + height * j / rows], 1)
    j, i = np.nonzero(kept)
    a, b, c, d = number[j, i], number[j, i + 1], number[j + 1, i + 1], number[j + 1, i]
    one = np.stack([a, b, c, a, c, d], 1)                       # split from the top left to the bottom right
    other = np.stack([a, b, d, b, c, d], 1)
    triangles = np.where(((i + j) % 2 == 0)[:, None], one, other)
    return {'vertices': np.round(vertices, 3).ravel().tolist(), 'uvs': np.round(uvs, 3).ravel().tolist(),
            'triangles': triangles.ravel().tolist()}


def _edges(triangles) -> np.ndarray:
    """(E, 2), each edge of the mesh once."""
    corners = np.asarray(triangles, int).reshape(-1, 3)
    pairs = np.sort(np.concatenate([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]]), axis=1)
    return np.unique(pairs, axis=0)


def _hold(mesh: Mapping, pins) -> bool:
    """Whether the engine can hold the mesh by these pins: a vertex each, and a bend pin its neighbours to itself."""
    if not pins:
        return True
    points = np.reshape(np.asarray(mesh['vertices'], float), (-1, 2))
    at = [int(np.argmin(((points - pin['position']) ** 2).sum(1))) for pin in pins]
    if len(set(at)) < len(at):
        return False
    edges, rings = _edges(mesh['triangles']), {}
    for vertex, pin in zip(at, pins):
        if pin['kind'] == 'bend':
            rings[vertex] = set(edges[(edges == vertex).any(1)].ravel().tolist()) - {vertex}
    taken = set()
    for vertex, ring in rings.items():
        if ring & set(at) or ring & taken:
            return False
        taken |= ring
    return True


# ---------------------------------------------------------------- weights

def _mesh_of(document: Mapping, part: str) -> dict | None:
    return next((mesh for mesh in document['meshes'] if mesh['part'] == part), None)


def weights_of(mesh: Mapping) -> np.ndarray:
    """(vertices, bones) float64: the weights of a mesh that has some."""
    names, data = mesh['weights']['bones'], mesh['weights']['data']
    table, at = np.zeros((len(mesh['vertices']) // 2, len(names))), 0
    for row in table:
        held = int(data[at])
        for k in range(at + 1, at + 1 + 2 * held, 2):
            row[int(data[k])] += data[k + 1]
        at += 1 + 2 * held
    return table


def _data(table: np.ndarray, faint: float = 0., always: int | None = None) -> list:
    """``weights.data`` of the table: the ``MOST`` largest weights of each vertex (and the bone ``always``), none below
    ``faint`` of the vertex, adding up to 1."""
    data = []
    for row in table.tolist():
        order = sorted((k for k, weight in enumerate(row) if weight > 0), key=lambda k: (k != always, -row[k]))[:MOST]
        total = sum(row[k] for k in order)
        order = [k for k in order if row[k] >= faint * total]
        total = sum(row[k] for k in order)
        pairs = [(k, round(row[k] / total, 4)) for k in sorted(order)]
        pairs = [pair for pair in pairs if pair[1] > 0]
        data.append(len(pairs))
        for pair in pairs:
            data.extend(pair)
    return data


def _distances(points: np.ndarray, bones) -> np.ndarray:
    """(points, bones): how far each point is from each bone, the line from its head to its tail, at rest."""
    out = np.empty((len(points), len(bones)))
    for k, bone in enumerate(bones):
        head = np.asarray(bone['head'], float)
        along = np.asarray(bone['tail'], float) - head
        length = float(along @ along)
        share = np.clip((points - head) @ along / length, 0, 1) if length > 0 else np.zeros(len(points))
        out[:, k] = np.hypot(*(points - head - share[:, None] * along).T)
    return out


def _bones(document: Mapping, names: Iterable[str]) -> list[dict]:
    known = {bone['id']: bone for bone in document.get('bones') or ()}
    names = list(dict.fromkeys(names))
    if any(name not in known for name in names):
        raise RigError('missing')
    return [known[name] for name in names]


def _with_mesh(document: Mapping, mesh: dict) -> dict:
    meshes = [mesh if other['id'] == mesh['id'] else other for other in document['meshes']]
    if all(other['id'] != mesh['id'] for other in document['meshes']):
        meshes.append(mesh)
    return {**document, 'meshes': meshes}


def _stored(document: Mapping, part: Mapping, alpha) -> dict:
    """The part's mesh with vertices of its own; the one it has when that is stored already."""
    mesh = _mesh_of(document, part['id'])
    if mesh is not None and mesh['vertices']:
        return dict(mesh)
    taken = {other['id'] for other in document['meshes']}
    name = mesh['id'] if mesh is not None else next(f'm{n}' for n in range(len(taken) + 1) if f'm{n}' not in taken)
    pins = [pin for pin in document['pins'] if pin['mesh'] == name]
    texture = next(texture for texture in document['textures'] if texture['id'] == part['texture'])
    alpha = np.full((1, 1), 255, np.uint8) if alpha is None else np.asarray(alpha)
    canvas, rect = document['canvas'], part['rect']
    cells = int(np.clip(np.ceil(max(rect[2:]) * PER_CANVAS / max(canvas['width'], canvas['height'])), CELLS // 2, PER_CANVAS))
    while True:
        grid = grid_mesh(alpha, rect, cells)
        if _hold(grid, pins):
            break
        if cells >= FINEST:
            raise RigError('too_close')
        cells = min(FINEST, cells * 4 // 3 + 1)
    high, wide = alpha.shape[:2]
    if (wide, high) != (texture['width'], texture['height']):
        scale = np.array([texture['width'] / wide, texture['height'] / high])
        grid['uvs'] = np.round(np.reshape(grid['uvs'], (-1, 2)) * scale, 3).ravel().tolist()
    kept = {key: value for key, value in (mesh or {}).items() if key not in ('generator', 'weights')}
    return {**kept, 'id': name, 'part': part['id'], **grid}


def auto_weights(document: Mapping, part: str, bones: Iterable[str], alpha=None) -> dict:
    """The document with the part's picture held by these bones (their ids), each vertex by those nearest to it.

    ``part``: its id in ``parts``. ``alpha``: its texture's, (H, W) uint8; None: opaque. A weight is one over the square
    of the distance to the bone, evened out once with the vertices beside it. Without bones the weights go and the part's
    mesh stays. ``RigError``: ``missing`` for a part or bone the document has not, ``too_close`` when the part's pins are
    nearer to each other than any grid can hold."""
    this = next((item for item in document['parts'] if item['id'] == part), None)
    if this is None:
        raise RigError('missing')
    found = _bones(document, bones)
    if not found:
        mesh = _mesh_of(document, part)
        if mesh is None or mesh.get('weights') is None:
            return dict(document)
        return _with_mesh(document, {key: value for key, value in mesh.items() if key != 'weights'})
    mesh = _stored(document, this, alpha)
    points = np.reshape(np.asarray(mesh['vertices'], float), (-1, 2))
    near = 1 / np.maximum(_distances(points, found), .5) ** 2           # nearer than half a pixel is on the bone
    table = near / near.sum(1, keepdims=True)
    edges = _edges(mesh['triangles'])
    if len(edges):
        around, count = np.zeros_like(table), np.zeros(len(table))
        for one, other in ((0, 1), (1, 0)):
            np.add.at(around, edges[:, one], table[edges[:, other]])
            np.add.at(count, edges[:, one], 1)
        table = np.where(count[:, None] > 0, (table + around / np.maximum(count, 1)[:, None]) / 2, table)
    mesh['weights'] = {'bones': [bone['id'] for bone in found], 'data': _data(table, FAINT)}
    return _with_mesh(document, mesh)


def painted(document: Mapping, part: str, bone: str, at, radius: float, strength: float) -> dict:
    """One dab of the weight brush: the bone gains ``strength`` (below 0: loses) at ``at``, less and less towards
    ``radius`` around it, and the vertex's other bones share what is left as they did before.

    ``at`` and ``radius`` are canvas pixels of the picture at rest. Between the vertices of a coarse mesh the nearest
    takes the dab. What a vertex loses that no other bone held goes to the nearest other bone of the mesh; held by this
    one alone and with no other there, it keeps it. ``document`` itself when nothing changes; ``RigError('missing')`` for
    a part without weights (``auto_weights`` first) or a bone the document has not."""
    mesh = _mesh_of(document, part)
    if mesh is None or not mesh['vertices'] or not mesh.get('weights'):
        raise RigError('missing')
    names = list(mesh['weights']['bones'])
    known = _bones(document, [*names, bone])
    if bone not in names:
        if strength <= 0:
            return document
        names.append(bone)
    this = names.index(bone)
    points = np.reshape(np.asarray(mesh['vertices'], float), (-1, 2))
    away = np.hypot(*(points - np.asarray(at, float)).T)
    dab = np.clip(1 - (away / max(float(radius), 1e-6)) ** 2, 0, 1) ** 2
    if not dab.any():
        nearest, edges = int(np.argmin(away)), _edges(mesh['triangles'])
        beside = points[edges[:, 0]] - points[edges[:, 1]]
        if not len(edges) or away[nearest] > np.hypot(*beside.T).max():
            return document
        dab[nearest] = _CUT
    touched = np.flatnonzero(dab)
    table = weights_of(mesh)
    if table.shape[1] < len(names):
        table = np.pad(table, ((0, 0), (0, len(names) - table.shape[1])))
    total = table.sum(1, keepdims=True)
    table = np.divide(table, total, out=np.zeros_like(table), where=total > 0)
    rows = table[touched]
    wanted = np.clip(rows[:, this] + strength * dab[touched], 0, 1)
    rows[:, this] = 0
    others = rows.sum(1)
    if len(names) > 1:                                                  # held by this bone alone, or by none
        far = _distances(points[touched], known[:len(names)])
        far[:, this] = np.inf
        alone = others <= 0
        rows[alone, np.argmin(far, 1)[alone]] = 1
        others = np.where(alone, 1., others)
        rows *= ((1 - wanted) / others)[:, None]
        rows[:, this] = wanted
    else:
        rows[:, this] = 1
    table[touched] = rows
    data = _data(table, always=this)
    if data == mesh['weights']['data']:
        return document
    return _with_mesh(document, {**mesh, 'weights': {**mesh['weights'], 'bones': names, 'data': data}})
