"""Lines for text to run along (2026-12-11, motion workbench M2): an arc, a circle, a wave made to fit the
words, or the path of a shape layer copied into the text layer's own pixels. No widgets."""
from __future__ import annotations

import math

from ..i18n import tr
from ..timeline import content_shapes as cs
from .shape_card_widgets import shown_name


def _arc(left, right, y, rise):
    """One curve, ``rise`` above its ends in the middle."""
    reach, lift = (right - left) * .28, rise * 4 / 3
    return dict(type='path', closed=False, pts=[[left, y, left, y, left + reach, y - lift], [right, y, right - reach, y - lift, right, y]])


def _wave(left, right, y, rise):
    middle, reach = (left + right) / 2, (right - left) * .16
    return dict(type='path', closed=False, pts=[[left, y, left, y, left + reach, y - rise * 1.8],
                                                [middle, y, middle - reach, y - rise * 1.8, middle + reach, y + rise * 1.8],
                                                [right, y, right - reach, y + rise * 1.8, right, y]])


def new_source(kind, box, size, picture):
    """A path of ``kind`` round the middle of ``box`` (the text's, x y w h), long enough for the words."""
    x, y, width, height = box
    cx, cy = x + width / 2, y + height / 2
    if kind == 'circle':
        radius = max(width * 1.15 / (2 * math.pi), size * 1.2, min(picture) * .16)
        return dict(type='ellipse', cx=cx, cy=cy, rx=radius, ry=radius)
    wide = max(width * 1.12, size * 2.5)
    if kind == 'wave':
        return _wave(cx - wide / 2, cx + wide / 2, cy + size * .3, size * .45)
    return _arc(cx - wide / 2, cx + wide / 2, cy + size * .3 + wide * .08, wide * .16)


def top_of_circle(source, width, align):
    """The offset that puts the middle of a line ``width`` wide at the top of the circle."""
    round_trip = cs_length(source)
    return {'center': round_trip / 2, 'end': width / 2}.get(align, -width / 2)


def cs_length(source):
    path, total = cs.source_to_path(source), 0.
    for index in range(cs.segment_count(path)):
        curve = cs._segment(path['pts'], index, path['closed'])
        points = [cs.cubic_point(curve, step / 24) for step in range(25)]
        total += sum(math.dist(a, b) for a, b in zip(points, points[1:]))
    return total


def kind_of(path):
    """The tile a path belongs to: the ones made here keep their shape however they are moved."""
    if path is None:
        return 'line'
    source = path['source']
    if source['type'] == 'ellipse':
        return 'circle'
    if source['type'] != 'path' or source['closed'] or source.get('keys'):
        return 'shape'
    points = source['pts']
    for count, make, kind in ((2, _arc, 'arc'), (3, _wave, 'wave')):
        if len(points) == count:
            left, right, y = points[0][0], points[-1][0], points[0][1]
            rise = (y - points[0][5]) / (4 / 3 if kind == 'arc' else 1.8)
            made = make(left, right, y, rise)['pts']
            slack = max(1e-3, abs(right - left) * 1e-4)
            if all(abs(one - two) <= slack for row, other in zip(points, made) for one, two in zip(row, other)):
                return kind
    return 'shape'


def shape_paths(project):
    """(what the menu says, clip, the shape's index) for every shape of the project that has a path."""
    found = []
    for track in project.video_tracks if project is not None else ():
        for clip in track.clips:
            layer = cs.layer_of(clip.effects or {}) if cs.has_shapes(clip.effects or {}) else None
            for index, item in enumerate(layer['doc']['items'] if layer else ()):
                if item['paths']:
                    at = int(clip.timeline_in_ms)
                    found.append((tr('{name}（{time}）', name=shown_name(item['name']), time=f'{at // 60000}:{at % 60000 // 1000:02d}'), clip, index))
    return found


def borrowed(page, clip, index, own, size):
    """The first path of shape ``index`` of ``clip`` as a pen path in the pixels of the text layer ``own``
    (``size``). Where both layers are on the picture now the path stays where it is seen; else it is scaled."""
    layer = cs.layer_of(clip.effects or {})
    source = layer['doc']['items'][index]['paths'][0]
    path = cs.source_to_path({key: value for key, value in source.items() if key != 'keys'})
    across, down = size[0] / layer['doc']['size'][0], size[1] / layer['doc']['size'][1]
    move = lambda x, y: (x * across, y * down)
    scene = getattr(page, 'video_compositor', None)
    rows = {str(row.get('clip_id')): row for row in getattr(scene, '_layers', ())}
    if clip.id in rows and own.id in rows:
        from .shape_canvas_geometry import Space
        spaces = []
        for identity, pixels in ((clip.id, layer['doc']['size']), (own.id, size)):
            row = rows[identity]
            spaces.append(Space(*scene._layer_geometry(row, float(row.get('source_w') or 0.), float(row.get('source_h') or 0.)), pixels))
        if all(space.affine for space in spaces):
            def move(x, y):
                return spaces[1].layer(*spaces[0].screen(x, y))
    points = [[value for at in (0, 2, 4) for value in move(row[at], row[at + 1])] for row in path['pts']]
    return dict(type='path', closed=path['closed'], pts=points)
