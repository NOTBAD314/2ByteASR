"""Parents: a layer or caption carried by another layer or by a tracked object.

``clip.effects['parentRef']`` (2026-12-09)::

    {kind: 'clip', clip_id, rest}
    {kind: 'mask_anchor', clip_id, mask_id, follow_size, rest}

``rest`` is the parent's pose at the moment of binding. The child keeps its own transform values
untouched; on screen it is additionally moved by ``parent now x inverse(parent at rest)``. At the
moment of binding that product is the identity, so nothing jumps, and the number boxes keep
meaning "place on the canvas when the parent is at rest". ``release`` does the reverse: it writes
the movement of that moment into the child's values and keyframes.

``rest`` stores transform values, not a matrix: a project that later changes from 16:9 to 9:16
re-evaluates both poses on the new canvas. Only when the parent was itself being carried at that
moment, that movement is stored as six numbers (``carried``).

A child that is on screen with several pieces of a parent that was cut has ``pieces`` as well: a
reference to each later piece. From the start of a piece on, that piece carries the child.
``Handover`` keeps these names right when clips are cut.

A mask anchor is the middle and the size of the mask's outline over time, in the picture of the
clip that owns the mask. It therefore moves with that clip and with that clip's own parents.

``Family`` reads a project or an export graph and freezes ancestors into a *rig*: plain lists and
dicts, nearest parent first. Painters, worker threads and export processes only need the rig and
a project time. ``resolve_world_transforms`` is the one solver. Opacity is not inherited.

A 3D child (``layer3d``) is carried in space: ``carry_in_space`` is the same solver with 4x4
matrices, in which a flat parent is a matrix that leaves depth alone. A flat child is carried by
the flat solver whatever its parents are, exactly as before 3D layers existed. ``rest`` then also
holds the parent's depth and turns (``space``) and, when the parent was being carried in space,
that movement as sixteen numbers (``carried_in_space``).
"""
from __future__ import annotations

from bisect import bisect_left
import math

from . import layer3d, space_math
from .layer_placement import GEOMETRY, IDENTITY, inverse, is_adjustment, placement, point, then
from .video_keyframes import FIELD_BY_KEY, MODIFIERS, MOTION, sample, sampled_transform

KEY = 'parentRef'
FOLLOW = 'follow'               # in a sampled transform: (rig, project time)
KINDS = ('clip', 'mask_anchor')
DEPTH = 32                      # ancestors; more than this is a damaged file
_POSE = (*GEOMETRY, 'fit_mode')
_EFFECTS = (MOTION, MODIFIERS, 'crop', 'fxLayer', 'colorAdjustmentV1', layer3d.KEY)


def _get(item, name, default=None):
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)


def _values(transform):
    return transform if isinstance(transform, dict) else dict(vars(transform))


def _plain(value):
    """Detached JSON data (tuples become lists, so a rig survives JSON unchanged)."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    return [_plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def _numbers(values, count):
    try:
        numbers = [float(value) for value in values]
    except (TypeError, ValueError):
        return None
    return numbers if len(numbers) == count and all(map(math.isfinite, numbers)) else None


def ref_of(raw):
    """A stored reference made safe, or None when it names no parent."""
    result = _named(raw)
    pieces = raw.get('pieces') if result is not None else None
    if isinstance(pieces, (list, tuple)) and (pieces := [ref for item in pieces if (ref := _named(item))]):
        result['pieces'] = pieces
    return result


def one_of(refs):
    """One reference for these, the first piece first."""
    first, *later = refs
    return dict(first, pieces=later) if later else first


def each_of(ref):
    """The references ``ref`` stands for: one to each piece of the parent."""
    return [{name: value for name, value in ref.items() if name != 'pieces'}, *ref.get('pieces', ())]


def _named(raw):
    if not isinstance(raw, dict) or raw.get('kind') not in KINDS or not raw.get('clip_id'):
        return None
    if raw['kind'] == 'mask_anchor' and not raw.get('mask_id'):
        return None
    given = raw.get('rest') if isinstance(raw.get('rest'), dict) else {}
    pose = given.get('transform') if isinstance(given.get('transform'), dict) else {}
    rest = dict(transform={})
    for name, value in pose.items():
        if name == 'fit_mode':
            rest['transform'][name] = str(value)
        elif name in GEOMETRY and (number := _numbers([value], 1)):
            rest['transform'][name] = number[0]
    if isinstance(given.get('crop'), dict):
        rest['crop'] = dict(given['crop'])
    if (anchor := _numbers(given.get('anchor') or (), 3)) and anchor[2] > 0:
        rest['anchor'] = anchor
    if carried := _numbers(given.get('carried') or (), 6):
        rest['carried'] = carried
    space = given.get('space') if isinstance(given.get('space'), dict) else {}
    depth = _numbers([space.get('z'), space.get('rx'), space.get('ry')], 3) if space else None
    facing = _numbers(space.get('q') or (), 4) if space else None
    if depth and facing:
        rest['space'] = dict(z=depth[0], rx=depth[1], ry=depth[2], q=list(space_math.normalised(facing)))
    if carried := _numbers(given.get('carried_in_space') or (), 16):
        rest['carried_in_space'] = carried
    result = dict(kind=raw['kind'], clip_id=str(raw['clip_id']), rest=rest)
    if raw['kind'] == 'mask_anchor':
        result.update(mask_id=str(raw['mask_id']), follow_size=raw.get('follow_size') is not False)
    return result


# ---- tracked objects

_anchors = {}                   # id(list of keys) -> (that list, curves): tracking runs have thousands of keys


def anchor_curves(row):
    """{x, y, size: [[source ms, value, easing]]} of a stored mask: middle and size of its outline."""
    from .object_masks import Shape, _shape_bounds
    keys = row.get('keys') or []
    held = _anchors.get(id(keys))
    if held is not None and held[0] is keys and held[2] == len(keys):
        return held[1]
    found = []
    for key in keys:
        try:
            shape = Shape.from_dict(key['shape'])
            left, top, right, bottom = map(float, _shape_bounds(shape))
        except (KeyError, TypeError, ValueError):
            continue
        if right > left and bottom > top:       # a frame where the object was lost says nothing
            found.append((int(key['ms']), (left+right)/2, (top+bottom)/2, math.sqrt((right-left)*(bottom-top)),
                          key.get('ease', 'linear')))
    curves = {name: [[ms, value, ease] for (ms, *_rest, ease), value in zip(found, _steadied(found, index))]
              for index, name in enumerate(('x', 'y', 'size'), 1)} if found else None
    if len(_anchors) >= 64:
        _anchors.clear()
    _anchors[id(keys)] = keys, curves, len(keys)
    return curves


def _steadied(found, index, reach=120):
    """One channel with per-frame tracking noise averaged out.

    The window is symmetric in time and shrinks towards both ends, so steady movement is neither
    delayed nor shortened. Keys further apart than ``reach`` ms were set by hand and stay exact.
    """
    stamps = [row[0] for row in found]
    result = []
    for here, stamp in enumerate(stamps):
        side = 0
        while (here-side-1 >= 0 and here+side+1 < len(found) and stamp-stamps[here-side-1] <= reach
               and stamps[here+side+1]-stamp <= reach
               and abs((stamp-stamps[here-side-1])-(stamps[here+side+1]-stamp)) <= 2):
            side += 1
        weights = [side+1-abs(step) for step in range(-side, side+1)]
        result.append(sum(weight*found[here+step][index] for weight, step in zip(weights, range(-side, side+1)))/sum(weights))
    return result


def anchor_at(curves, source_ms):
    return tuple(sample(curves[name], source_ms, 0.) for name in ('x', 'y', 'size'))


def _anchored(matrix, anchor, sized):
    x, y, size = anchor
    size = size if sized else 1.
    return then((size, 0., 0., size, x, y), matrix)


# ---- solving

def lines(rig):
    """Every plain line of ancestors in ``rig``, whichever piece of a cut parent has its turn."""
    for index, link in enumerate(rig or ()):
        if link.get('pieces'):
            plain = {name: value for name, value in link.items() if name != 'pieces'}
            return [line for rest in ([plain, *rig[index+1:]], *(piece for _start, piece in link['pieces']))
                    for line in lines([*rig[:index], *rest])]
    return [list(rig or ())]


def turns(rig):
    """The project times at which another piece of a cut ancestor takes over."""
    return {time for link in rig or () for start, piece in link.get('pieces') or () for time in (start, *turns(piece))}


def _line_at(rig, project_ms):
    """The ancestors that carry a child at this moment, nearest first."""
    if not any('pieces' in link for link in rig):
        return rig
    line, index = list(rig), 0
    while index < len(line):
        turn = next((piece for start, piece in reversed(line[index].get('pieces') or ()) if project_ms >= start), None)
        if turn is not None:
            line[index:] = turn
        index += 1
    return line


def resolve_world_transforms(rig, project_ms, aspect):
    """Canvas placement of every ancestor's frame at a project time, nearest parent first."""
    worlds, _carries = _solved(rig, project_ms, aspect)
    return worlds


def carry(rig, project_ms, aspect):
    """The movement a child of ``rig`` gets on top of its own transform (canvas units)."""
    return _solved(rig, project_ms, aspect)[1][0] if rig else IDENTITY


def _solved(rig, project_ms, aspect):
    worlds, carries, above = [], [], IDENTITY
    for link in reversed(_line_at(rig, project_ms)):
        timeline_in, source_in, rate = link['clock']
        source_ms = source_in+(float(project_ms)-timeline_in)*rate
        effects, rest = link['effects'], link['rest']
        now = placement(aspect, sampled_transform(link['transform'], effects, source_ms), effects, *link['source'])
        rest_effects = {**effects, 'crop': rest.get('crop')}
        then_ = placement(aspect, {**link['transform'], **GEOMETRY, **rest['transform']}, rest_effects, *link['source'])
        if link.get('anchor'):
            anchor = anchor_at(link['anchor'], source_ms)
            now = _anchored(now, anchor, link['follow_size'])
            then_ = _anchored(then_, rest.get('anchor') or anchor, link['follow_size'])
        world = then(now, above)
        if rest.get('carried'):
            a, b, c, d, e, f = rest['carried']
            then_ = then(then_, (a, b, c, d, e*aspect, f))
        above = then(inverse(then_), world)
        worlds.append(world)
        carries.append(above)
    return worlds[::-1], carries[::-1]


class _PreviewRig(list):
    """Detached links owned by one preview revision. The value memo is never serialized."""
    def __deepcopy__(self,memo):
        from copy import deepcopy
        return deepcopy(list(self),memo)


def carry_in_space(rig, project_ms, aspect):
    if isinstance(rig,_PreviewRig):
        prior=getattr(rig,'_matrix',None)
        if prior is not None and prior[:2]==(project_ms,aspect):
            return prior[2]
        matrix=_carry_in_space(rig,project_ms,aspect)
        rig._matrix=(project_ms,aspect,matrix)
        return matrix
    return _carry_in_space(rig,project_ms,aspect)


def _carry_in_space(rig, project_ms, aspect):
    """The movement a 3D child of ``rig`` gets on top of its own transform: a 4x4 in canvas units.

    The flat solver above with one more dimension. Each link's picture is placed with its depth
    and turns of the moment (none for a flat parent), so a child follows a parent that tips
    over or moves away, and a tracked object's anchor moves it within the parent's own plane.
    """
    above = space_math.IDENTITY
    for link in reversed(_line_at(rig or (), project_ms)):
        timeline_in, source_in, rate = link['clock']
        source_ms = source_in+(float(project_ms)-timeline_in)*rate
        effects, rest = link['effects'], link['rest']
        now = layer3d.placement(aspect, sampled_transform(link['transform'], effects, source_ms), effects, *link['source'])
        resting = {**link['transform'], **GEOMETRY, **rest['transform']}
        if rest.get('space'):
            resting[layer3d.SPACE] = rest['space']
        then_ = layer3d.placement(aspect, resting, {**effects, 'crop': rest.get('crop')}, *link['source'])
        if link.get('anchor'):
            def anchored(matrix, anchor, sized=link['follow_size']):
                x, y, size = anchor
                size = size if sized else 1.
                return space_math.multiply(matrix, space_math.translation(x, y), space_math.scaling(size, size, size))
            anchor = anchor_at(link['anchor'], source_ms)
            now, then_ = anchored(now, anchor), anchored(then_, rest.get('anchor') or anchor)
        world = space_math.multiply(above, now)
        if rest.get('carried_in_space'):
            held = list(rest['carried_in_space'])
            held[12] *= aspect
            then_ = space_math.multiply(tuple(held), then_)
        elif rest.get('carried'):
            a, b, c, d, e, f = rest['carried']
            then_ = space_math.multiply(space_math.from_2d((a, b, c, d, e*aspect, f)), then_)
        above = space_math.multiply(world, space_math.affine_inverse(then_))
    return above


def space_matrix_of(transform, width, height):
    """The parents' movement of a carried 3D layer as a 4x4 in pixels of this canvas, or None."""
    follow = transform.get(FOLLOW)
    if not follow:
        return None
    return space_math.resized(carry_in_space(*follow, width/height), height)


def carried(transform, rig, project_ms):
    """``transform`` for a painter: ``layer_geometry`` adds the parents' movement at ``project_ms``."""
    return dict(transform, **{FOLLOW: (rig, float(project_ms))}) if rig else transform


def at(transform, project_ms):
    """A sampled transform whose parents (and cameras, ``camera3d``) are taken at ``project_ms``;
    untouched without either."""
    follow, camera = transform.get(FOLLOW), transform.get(layer3d.CAMERA)
    if not follow and not camera:
        return transform
    result = dict(transform)
    if follow:
        result[FOLLOW] = (follow[0], float(project_ms))
    if camera:
        result[layer3d.CAMERA] = (camera[0], float(project_ms))
    return result


def later(transform, offset_ms):
    """The same transform with its parents and cameras ``offset_ms`` further on the project clock."""
    follow, camera = transform.get(FOLLOW), transform.get(layer3d.CAMERA)
    if not follow and not camera:
        return transform
    result = dict(transform)
    if follow:
        result[FOLLOW] = (follow[0], follow[1]+offset_ms)
    if camera:
        result[layer3d.CAMERA] = (camera[0], camera[1]+offset_ms)
    return result


def matrix_of(transform, width, height):
    """The parents' movement held by a carried transform, in pixels of this canvas, or None."""
    follow = transform.get(FOLLOW)
    if not follow:
        return None
    a, b, c, d, e, f = carry(*follow, width/height)
    return a, b, c, d, e*height, f*height


def on_canvas(transform, width, height):
    """The transform with the position its anchor has on the canvas, parents included."""
    matrix = matrix_of(transform, width, height)
    if matrix is None:
        return dict(transform)
    x, y = point(matrix, float(transform.get('position_x', .5))*width, float(transform.get('position_y', .5))*height)
    return dict(transform, position_x=x/width, position_y=y/height)


def from_canvas(transform, width, height):
    """The reverse of ``on_canvas``: a position taken from the canvas becomes the child's own."""
    matrix = matrix_of(transform, width, height)
    if matrix is None:
        return dict(transform)
    x, y = point(inverse(matrix), float(transform['position_x'])*width, float(transform['position_y'])*height)
    return dict(transform, position_x=x/width, position_y=y/height)


def own(transform):
    """Only the clip's own values, as they are stored."""
    return {name: value for name, value in transform.items() if name not in (FOLLOW, layer3d.SPACE, layer3d.CAMERA)}


def freeze_tracks(tracks, media_pool):
    """Tracks of an export graph with each child's ancestors inside its transform.

    Later steps drop control layers, unused masks and clips outside the exported range; the
    children keep what they need. A child without a readable parent becomes an ordinary clip.
    """
    family = Family(tracks, media_pool)

    def frozen(clip):
        effects = clip.get('effects') or {}
        if KEY not in effects:
            return clip
        rig = family.rig(effects[KEY])
        if rig is None:
            return dict(clip, effects={name: value for name, value in effects.items() if name != KEY})
        return dict(clip, transform=carried(clip.get('transform') or {}, rig, clip.get('timeline_in_ms') or 0))

    return [dict(track, clips=[frozen(clip) for clip in track.get('clips') or ()]) for track in tracks]


# ---- reading a project

from collections import OrderedDict

_detached = OrderedDict()                  # clip id -> (stored values, plain copy)


class Family:
    """Clips by id. ``live`` / ``live_effects`` hold values the user is dragging, not stored yet."""

    def __init__(self, tracks, media_pool, *, live=None, live_effects=None):
        self.clips = {_get(clip, 'id'): clip for track in tracks for clip in _get(track, 'clips') or ()}
        self.tracks = {_get(clip, 'id'): track for track in tracks for clip in _get(track, 'clips') or ()}
        self.media = {_get(asset, 'asset_id'): asset for asset in media_pool}
        self.live, self.live_effects = live or {}, live_effects or {}

    @classmethod
    def of(cls, project, **live):
        return cls(project.video_tracks, project.media_pool, **live)

    def effects(self, clip_id):
        return {**(_get(self.clips[clip_id], 'effects') or {}), **self.live_effects.get(clip_id, {})}

    def parent_of(self, clip_id):
        return self.find(self.effects(clip_id).get(KEY)) if clip_id in self.clips else None

    def find(self, raw):
        """The stored reference; a mask that was moved to a layer of its own is found there."""
        ref = ref_of(raw)
        if ref is not None and 'pieces' in ref:
            there = [one for one in each_of(ref) if (self._has_mask(one['clip_id'], one['mask_id']) if one['kind'] == 'mask_anchor'
                                                     else one['clip_id'] in self.clips)]
            there.sort(key=lambda one: _get(self.clips[one['clip_id']], 'timeline_in_ms') or 0)
            ref = one_of(there or each_of(ref)[:1])
        if ref is None or ref['kind'] != 'mask_anchor' or self._has_mask(ref['clip_id'], ref['mask_id']):
            return ref
        return dict(ref, clip_id=next((key for key in self.clips if self._has_mask(key, ref['mask_id'])), ref['clip_id']))

    def _has_mask(self, clip_id, mask_id):
        return clip_id in self.clips and any(row.get('id') == mask_id
                                             for row in self.effects(clip_id).get('object_masks') or ())

    def children_of(self, clip_id):
        if getattr(self,'indexed',False) and not self.live_effects:
            if not hasattr(self,'_children'):
                children = {}
                for child in self.clips:
                    if ref := self.parent_of(child):
                        for one in each_of(ref):
                            children.setdefault(one['clip_id'],[]).append(child)
                self._children = children
            return list(self._children.get(clip_id,()))
        return [child for child in self.clips
                if (ref := self.parent_of(child)) and any(one['clip_id'] == clip_id for one in each_of(ref))]

    def may_adopt(self, child_id, parent_id):
        """Whether ``child_id`` may hang on ``parent_id`` without hanging on itself."""
        seen, above = set(), [parent_id]
        while above:
            parent_id = above.pop()
            if parent_id == child_id:
                return False
            if parent_id not in seen:
                seen.add(parent_id)
                if ref := self.parent_of(parent_id):
                    above += [one['clip_id'] for one in each_of(ref)]
        return True

    def _kept(self, clip_id, effects):
        """Detached copy of what moves this clip. Reused while the stored values are the same objects."""
        values = tuple(effects.get(name) for name in _EFFECTS)
        held = _detached.get(clip_id)
        if held is None or any(new is not old for new, old in zip(values, held[0])):
            if len(_detached) >= 256:
                _detached.popitem(last=False)
            kept = {name: _plain(value) if name != 'colorAdjustmentV1' else True
                    for name, value in zip(_EFFECTS, values) if value}
            if MOTION in kept:
                kept[MOTION] = {name: points for name, points in kept[MOTION].items() if name in GEOMETRY and points}
            held = _detached[clip_id] = values, kept
        _detached.move_to_end(clip_id)
        return held[1]

    def _link(self, ref):
        clip = self.clips.get(ref['clip_id'])
        if clip is None:
            return None
        effects = self.effects(ref['clip_id'])
        transform = {name: value for name, value in _values(_get(clip, 'transform') or {}).items() if name in _POSE}
        live = self.live.get(ref['clip_id']) or {}
        transform.update({name: value for name, value in live.items() if name in _POSE})
        kept = self._kept(ref['clip_id'], effects)
        if live and MOTION in kept:     # a value being dragged wins over its keyframes
            kept = {**kept, MOTION: {name: points for name, points in kept[MOTION].items() if name not in live}}
        meta = _get(self.media.get(_get(clip, 'asset_id')), 'video_metadata') or {}
        source = [float(meta.get('width') or 0), float(meta.get('height') or 0)]
        if int(meta.get('rotation') or 0) % 180:
            source.reverse()
        link = dict(clip_id=ref['clip_id'], transform=transform, effects=kept, source=source if all(source) else [0., 0.],
                    clock=[float(_get(clip, 'timeline_in_ms') or 0), float(_get(clip, 'source_in_ms') or 0),
                           float(_get(clip, 'playback_rate') or 1.)],
                    rest=_plain(ref['rest']), follow_size=ref.get('follow_size', True))
        if ref['kind'] == 'mask_anchor':
            row = next((row for row in effects.get('object_masks') or () if row.get('id') == ref['mask_id']), None)
            curves = anchor_curves(row) if row else None
            if not curves:
                return None
            link['anchor'] = curves
        return link

    def rig(self, raw):
        """Frozen ancestors of a child with this reference, nearest first; None when there is no parent."""
        cache=getattr(self,'rigs',None) if not self.live_effects and not self.live else None
        if cache is not None:
            held=cache.get(id(raw))
            if held is not None and held[0] is raw:
                return held[1]
        links = self._line(self.find(raw), frozenset())
        result=(_PreviewRig(links) if getattr(self,'indexed',False) else links) if links else None
        if cache is not None:
            if len(cache)>=256:cache.pop(next(iter(cache)))
            cache[id(raw)]=raw,result
        return result

    def _line(self, ref, seen):
        links = []
        while ref is not None and len(seen) < DEPTH:
            link = self._link(ref)
            if link is None or ref['clip_id'] in seen:
                break
            later = [[piece[0]['clock'][0], piece] for one in ref.get('pieces', ()) if (piece := self._line(one, seen))]
            if later:
                link['pieces'] = later
            seen = seen | {ref['clip_id']}
            links.append(link)
            ref = self.parent_of(ref['clip_id'])
        return links

    def reference(self, parent_id, project_ms, aspect, *, mask_id='', follow_size=True):
        """A new reference with the parent's pose of this moment as its rest."""
        if parent_id not in self.clips:
            raise KeyError(parent_id)
        # A newly chosen cutout carries the tracked outline. Stored clip
        # references keep their original meaning, including legacy projects.
        if not mask_id:
            candidates = [row for row in self.effects(parent_id).get('object_masks') or ()
                          if row.get('use') == 'cutout' and len(row.get('keys') or ()) > 1
                          and anchor_curves(row)]
            if len(candidates) == 1:
                mask_id = candidates[0]['id']
        ref = dict(kind='mask_anchor', clip_id=parent_id, mask_id=mask_id, follow_size=bool(follow_size), rest={}) \
            if mask_id else dict(kind='clip', clip_id=parent_id, rest={})
        link = self._link(ref_of(ref))
        if link is None:
            raise ValueError('这个对象还没有可以跟随的蒙版')
        timeline_in, source_in, rate = link['clock']
        source_ms = source_in+(float(project_ms)-timeline_in)*rate
        pose = sampled_transform(link['transform'], link['effects'], source_ms)
        ref['rest'] = dict(transform={**GEOMETRY, **{name: pose[name] for name in _POSE if name in pose}})
        if link['effects'].get('crop'):
            ref['rest']['crop'] = link['effects']['crop']
        if link.get('anchor'):
            ref['rest']['anchor'] = list(anchor_at(link['anchor'], source_ms))
        ancestors = self.rig(self.effects(parent_id).get(KEY))
        above = carry(ancestors, project_ms, aspect)
        if not still(above):
            ref['rest']['carried'] = [*above[:4], above[4]/aspect, above[5]]
        if layer3d.is_space(pose):
            ref['rest']['space'] = dict(pose[layer3d.SPACE], q=list(pose[layer3d.SPACE]['q']))
        if layer3d.is_space(pose) or any(layer3d.enabled(link['effects']) for link in ancestors or ()):
            # Only where some ancestor lies in space: flat families keep the references they always had.
            deep = carry_in_space(ancestors, project_ms, aspect)
            if not space_math.is_identity(deep):
                ref['rest']['carried_in_space'] = [*deep[:12], deep[12]/aspect, *deep[13:]]
        return ref


def still(matrix, tolerance=1e-7):
    return all(abs(value-rest) <= tolerance for value, rest in zip(matrix, IDENTITY))


# ---- changing a project

def canvas_aspect(project):
    return float(project.media.width or 1920)/float(project.media.height or 1080)


def _child(family, child_id):
    if child_id not in family.clips:
        raise KeyError(child_id)
    if _get(family.tracks[child_id], 'locked'):
        raise ValueError('轨道已锁定，请先解锁')
    return family.clips[child_id]


def bind(project, child_id, parent_id, project_ms, *, mask_id='', follow_size=True):
    """Hang a clip on another clip or on one of its masks; its picture stays where it is."""
    family = Family.of(project)
    child = _child(family, child_id)
    if not family.may_adopt(child_id, parent_id):
        raise ValueError('不能绑定：会形成父子级循环')
    aspect = canvas_aspect(project)
    ref = family.reference(parent_id, project_ms, aspect, mask_id=mask_id, follow_size=follow_size)
    _let_go(child, family.rig((child.effects or {}).get(KEY)), project_ms, aspect)
    child.effects = {**(child.effects or {}), KEY: ref}
    return ref


def release(project, child_id, project_ms):
    """Remove a clip's parent; its picture stays where it is at ``project_ms``."""
    family = Family.of(project)
    child = _child(family, child_id)
    aspect = canvas_aspect(project)
    _let_go(child, family.rig((child.effects or {}).get(KEY)), project_ms, aspect)


def remap(refs, copies):
    """New references for copies: a child copied together with its parent follows the copied parent."""
    return {key: one_of(there) for key, raw in refs.items() if (ref := ref_of(raw))
            and (there := [dict(one, clip_id=copies[one['clip_id']]) for one in each_of(ref) if one['clip_id'] in copies])}


class Handover:
    """What the children of a clip follow once an edit has cut it.

    The razor leaves the name of a clip on one of its pieces, and a ripple may take exactly that piece
    away. So a child is given the piece, or the pieces, it is on screen with. ``before`` and ``after``
    are the video tracks; ``lineage`` says which clip a piece was cut from, nearest first."""

    def __init__(self, before, after, lineage):
        self.before, self.lineage = Family(before, ()), lineage
        self.after = {clip.id: clip for track in after for clip in track.clips}
        self.left, self._refs, self._pieces, self._kin = {}, {}, {}, {}     # left: clip of ``before`` -> its pieces, in time order
        for clip in sorted(self.after.values(), key=lambda clip: (clip.timeline_in_ms, clip.id)):
            origin = next((key for key in (clip.id, *lineage.get(clip.id, ())) if key in self.before.clips), None)
            if origin is not None:
                self.left.setdefault(origin, []).append(clip)

    @property
    def handed(self):
        """Clips that are gone while pieces of them play on: their children are not orphans."""
        return frozenset(key for key in self.left if key not in self.after)

    def _as_one(self, clip):
        """The other pieces of the same first clip that, before this edit, moved on as if never cut from ``clip``."""
        def first(key):
            return (self.lineage.get(key) or (key,))[-1]
        if not self._kin:
            for key, other in self.before.clips.items():
                self._kin.setdefault(first(key), []).append(other)
        return [other for other in self._kin[first(clip.id)] if other is not clip and self._alike(other, clip)]

    def _all_pieces(self, named):
        """(piece, index in ``named`` of the clip it stands for) of these clips, in time order."""
        if named not in self._pieces:
            owner = {key: index for index, key in enumerate(named) if key in self.before.clips}
            for key, index in list(owner.items()):
                for clip in self._as_one(self.before.clips[key]):
                    owner.setdefault(clip.id, index)
            self._pieces[named] = sorted(((clip, index) for key, index in owner.items() for clip in self.left.get(key, ())),
                                         key=lambda pair: (pair[0].timeline_in_ms, pair[0].id))
        return self._pieces[named]

    def ref(self, raw, start_ms, end_ms):
        """The reference of a child that is now on screen from ``start_ms`` to ``end_ms``: ``raw`` itself
        when that still says the right thing."""
        found = self.before.find(raw)
        if found is None:
            return raw
        stored = each_of(found)
        named = tuple(one['clip_id'] for one in stored)
        pieces = self._all_pieces(named)
        if not pieces:
            return raw
        near = [pair for pair in pieces if (len(named) > 1 and pair[0].id in named)
                or (pair[0].timeline_in_ms < end_ms and pair[0].timeline_out_ms > start_ms)]
        if not near:
            near = [min(pieces, key=lambda pair: max(pair[0].timeline_in_ms-end_ms, start_ms-pair[0].timeline_out_ms))]
        chosen = near[:1]
        for pair in near[1:]:
            if not self._alike(pair[0], chosen[-1][0], self.of_clip):
                chosen.append(pair)
        now = tuple(clip.id for clip, _index in chosen)
        if now == named or (len(now) == len(named) == 1 and named[0] in self.after
                            and self._alike(chosen[0][0], self.after[named[0]], self.of_clip)):
            return raw
        return one_of([dict(stored[index], clip_id=clip.id) for clip, index in chosen])

    def of_clip(self, clip):
        """The reference a clip of ``after`` has now, or None."""
        raw = (clip.effects or {}).get(KEY)
        if raw is None:
            return None
        if clip.id not in self._refs:
            self._refs[clip.id] = raw               # a damaged file may hang a clip on itself
            self._refs[clip.id] = self.ref(raw, clip.timeline_in_ms, clip.timeline_out_ms)
        return self._refs[clip.id]

    @staticmethod
    def _alike(clip, other, ref=lambda clip: (clip.effects or {}).get(KEY)):
        """Whether both pieces move a child in the same way at every moment."""
        rate = clip.playback_rate
        shift = (clip.source_in_ms-clip.timeline_in_ms*rate)-(other.source_in_ms-other.timeline_in_ms*rate)
        mine, others = clip.effects or {}, other.effects or {}
        return clip is other or (rate == other.playback_rate and abs(shift) < 1.5 and clip.asset_id == other.asset_id
                                 and clip.transform == other.transform and ref(clip) == ref(other)
                                 and all(mine.get(name) == others.get(name) for name in (*_EFFECTS, 'object_masks')))


def hand_over(project, before):
    """Give the layers of cut clips the pieces they are on screen with now, and say what became of each
    clip. ``before``: the project the edit started from."""
    from .studio_edit_sequence import sequence_of
    handover = Handover(before.video_tracks, project.video_tracks, sequence_of(project).segment_lineage)
    for clip in handover.after.values():
        if (ref := handover.of_clip(clip)) is not (clip.effects or {}).get(KEY):
            clip.effects = {**clip.effects, KEY: ref}
    return handover


def release_orphans(project, before, project_ms):
    """Free the children of clips (or masks) that are gone. ``before`` is the Family with them."""
    family, aspect, freed = Family.of(project), canvas_aspect(project), []
    for clip_id, clip in family.clips.items():
        ref = family.parent_of(clip_id)
        if ref is None or family._link(ref) is not None or before._link(ref) is None:
            continue
        _let_go(clip, before.rig(ref), project_ms, aspect)
        freed.append(clip_id)
    return freed


def _let_go(clip, rig, project_ms, aspect):
    """Drop the clip's parent, writing the parents' movement of this moment into its own values."""
    effects = {key: value for key, value in (clip.effects or {}).items() if key != KEY}
    if layer3d.enabled(effects):
        movement = carry_in_space(rig, project_ms, aspect)
        values, effects = (baked_in_space(_values(clip.transform), effects, movement, aspect)
                           if not space_math.is_identity(movement) else ({}, effects))
    else:
        movement = carry(rig, project_ms, aspect)
        values, effects = baked(_values(clip.transform), effects, movement, aspect) if not still(movement) else ({}, effects)
    for name, value in values.items():
        setattr(clip.transform, name, value)
    clip.effects = effects


def spun(matrix, rotation):
    """(rotation, x factor, y factor) of a picture turned by ``rotation`` after ``matrix``.

    Exact for a parent scaled evenly. Uneven scale plus rotation is a shear, which a transform
    cannot hold; width and direction are then exact and the height keeps the area.
    """
    a, b, c, d = matrix[:4]
    angle = math.radians(rotation)
    cos, sin = math.cos(angle), math.sin(angle)
    along = a*cos+c*sin, b*cos+d*sin
    wide = math.hypot(*along)
    turned = math.degrees(math.atan2(along[1], along[0]))
    # Nearest equivalent angle: a clip keyed to 720 degrees keeps its turns.
    turned += 360*round((rotation-turned)/360)
    return turned, wide, abs(a*d-b*c)/wide if wide else 1.


def baked(transform, effects, movement, aspect):
    """(geometry values, effects) with ``movement`` written into the values and every key."""
    def moved(pose):
        x, y = point(movement, float(pose.get('position_x', .5))*aspect, float(pose.get('position_y', .5)))
        rotation, wide, high = spun(movement, float(pose.get('rotation', 0.)))
        return dict(position_x=x/aspect, position_y=y, rotation=rotation, scale_x=float(pose.get('scale_x', 1.))*wide,
                    scale_y=float(pose.get('scale_y', 1.))*high)

    def clean(name, value):
        return FIELD_BY_KEY[name].clean(value)

    values = {name: clean(name, value) for name, value in moved(transform).items()}
    curves = (effects or {}).get(MOTION) or {}
    if not any(curves.get(name) for name in values):
        return values, effects
    updated = dict(curves)
    turns = abs(movement[1]) > 1e-9 or abs(movement[2]) > 1e-9

    def stamps(*names):
        return sorted({point_[0] for name in names for point_ in curves.get(name) or ()})

    def easing(names, ms):
        """Easing that leaves ``ms``: the key's own, else the one of the segment it cuts."""
        for name in names:
            points = curves.get(name) or ()
            index = bisect_left(points, ms, key=lambda item: item[0])
            if index < len(points) and points[index][0] == ms:
                return points[index][2]
        return 'linear'

    base = {name: transform.get(name, GEOMETRY[name]) for name in values}
    for names in (('position_x', 'position_y'), ('scale_x',), ('scale_y',), ('rotation',)):
        # A turn mixes x and y, so both need a key wherever one has one.
        mixed = turns and len(names) > 1 and any(curves.get(name) for name in names)
        for name in names:
            times = stamps(*names) if mixed else [item[0] for item in curves.get(name) or ()]
            if times:
                updated[name] = [[ms, clean(name, moved(sampled_transform(base, effects, ms, modifiers=False))[name]),
                                  easing((name, *names), ms)] for ms in times]
    return values, {**effects, MOTION: updated}


def baked_in_space(transform, effects, movement, aspect):
    """(geometry values, effects) of a 3D layer with the 4x4 ``movement`` written into them.

    The position moves with the matrix, depth included. The turn goes into the orientation, so
    the three rotations keep their values, their whole turns and their keys. The scale takes
    what the movement does to the picture's own two axes.
    """
    turned, _factors = space_math.turn_of(movement)
    stored = effects[layer3d.KEY]
    keys = stored.get('keys') or {}
    curves = (effects or {}).get(MOTION) or {}

    def moved(pose):
        space = layer3d.space_of(pose)
        x, y, z = space_math.point(movement, float(pose.get('position_x', .5))*aspect, float(pose.get('position_y', .5)), space['z'])
        facing = space_math.multiply(tuple(0. if index >= 12 else value for index, value in enumerate(movement[:15]))+(1.,),
                                     layer3d.turn(pose))
        wide = math.sqrt(sum(value*value for value in facing[0:3]))
        high = math.sqrt(sum(value*value for value in facing[4:7]))
        return dict(position_x=x/aspect, position_y=y, position_z=z, scale_x=float(pose.get('scale_x', 1.))*wide,
                    scale_y=float(pose.get('scale_y', 1.))*high,
                    orientation=list(space_math.normalised(space_math.quaternion_product(turned, space['q']))))

    def clean(name, value):
        if name in layer3d.SCALARS:
            return max(layer3d.SCALARS[name][0], min(layer3d.SCALARS[name][1], float(value)))
        return value if name == layer3d.ORIENTATION else FIELD_BY_KEY[name].clean(value)

    def points_of(name):
        return (keys if name in layer3d.SCALARS or name == layer3d.ORIENTATION else curves).get(name) or ()

    def easing(names, ms):
        for name in names:
            points = points_of(name)
            index = bisect_left(points, ms, key=lambda item: item[0])
            if index < len(points) and points[index][0] == ms:
                return points[index][2]
        return 'linear'

    base = {name: value for name, value in transform.items() if name not in (FOLLOW, layer3d.SPACE)}

    def at(ms):
        return moved(sampled_transform(base, effects, ms, modifiers=False))

    now = moved(dict(base, **{layer3d.SPACE: layer3d.sampled(dict(effects, **{layer3d.KEY: dict(stored, keys={})}), 0., sample)}))
    values = {name: clean(name, now[name]) for name in ('position_x', 'position_y', 'scale_x', 'scale_y')}
    space = dict(stored, position_z=clean('position_z', now['position_z']), orientation=now['orientation'])
    updated, deep = dict(curves), dict(keys)
    # Moving in space mixes the three axes, so all three get a key wherever one of them has one.
    position = ('position_x', 'position_y', 'position_z')
    times = sorted({item[0] for name in position for item in points_of(name)})
    for name in position if times else ():
        (deep if name in layer3d.SCALARS else updated)[name] = [
            [ms, clean(name, at(ms)[name]), easing((name, *position), ms)] for ms in times]
    for name in ('scale_x', 'scale_y'):
        if curves.get(name):
            updated[name] = [[item[0], clean(name, at(item[0])[name]), item[2]] for item in curves[name]]
    if keys.get(layer3d.ORIENTATION):
        deep[layer3d.ORIENTATION] = [[item[0], list(space_math.normalised(space_math.quaternion_product(turned, item[1]))), item[2]]
                                     for item in keys[layer3d.ORIENTATION]]
    if deep:
        space['keys'] = deep
    result = {**effects, layer3d.KEY: space}
    if updated:
        result[MOTION] = updated
    return values, result
