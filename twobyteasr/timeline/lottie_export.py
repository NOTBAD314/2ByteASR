"""Timeline layers as a Lottie animation, ``.json`` or ``.lottie`` (2026-12-11, motion workbench M4).

The way back from ``lottie_import``: ``export`` writes the chosen clips as one composition the size of the
canvas, its first frame where the first chosen clip starts. Shape layers, plain colour mattes, still pictures,
text layers and control layers have a Lottie layer of their own; everything else is named in ``notes``, in
the same two kinds the import uses. What both directions know comes back as it was: the same shapes, keys
and curves (``normalised`` says what "the same" means).

* A layer keeps the pixels of its own document as its Lottie space; the fit, the scale and the anchor of the
  clip go into the Lottie transform. Keys are written as fractional frames, so none moves.
* ``ease-in-out`` is two quadratics and has no exact Lottie handles: it becomes ``ease-in`` and ``ease-out``
  around a key in the middle, which the import joins again.
* A parent that was not chosen comes along as an invisible null layer, so that its children still follow it.
  Lottie has no pose at rest: where it is not the identity, a still null between the two undoes it.
* Physics on keys (bounce, wiggle, loops) is written as sampled keys.

A few values only this app knows (the size of a shape document and of its picture) are kept under one extra
key, ``x2byteasr``; other programs skip it. Pure Python, no Qt.
"""
from __future__ import annotations

import base64
import json
import math
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from ..storage.half_characters import whole
from . import content_shapes as cs
from . import easing, keyframe_modifiers, layer3d, parenting, shape_operators
from .layer_placement import GEOMETRY, IDENTITY, inverse, is_adjustment, picture_box, placement, then
from .lottie_import import (BLENDS, CAPS, GLOW_NAME, JOINS, LottieError, MARK, MAX_CLIPS, MAX_IMAGE, MAX_MS, MERGES, Notes, PATHS_OVERSHOOT, _picture, _thin,
                            canonical, first_line, merged, overshoots)
from .video_keyframes import MOTION, sampled_transform

FORMAT = '5.7.0'                # the version of the Lottie format the written fields belong to
STILLS = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
HELD = 'rest'                   # marks the null that undoes a parent's pose at rest
JOIN = .01                      # ms before a jump where a value that does not jump gets a key

LOST = {'fxStack': '效果', 'object_masks': '跟踪蒙版', 'chromaKey': '抠像', 'redactions': '打码', 'puppet': '木偶', 'glow': '发光',
        'shadow': '阴影', 'dropShadow': '阴影', 'stroke': '描边', 'strokes': '描边', 'skew': '倾斜', 'arc': '弧形', 'camera3d': '摄像机',
        'colorAdjustmentV1': '调色', 'looksV1': '滤镜', 'trackMatte': '遮罩'}
TEXT_LOST = {'features': '字体特性', 'axes': '可变字重'}


@dataclass
class Exported:
    """A finished animation: the Lottie document, its name, and what it could not carry."""
    data: dict
    name: str
    notes: Notes = field(default_factory=Notes)

    @property
    def layers(self):
        return sum(1 for layer in self.data['layers'] if layer['ty'] != 3)

    @property
    def skipped(self):
        return [note for note in self.notes if note.kind == 'skipped']

    @property
    def changed(self):
        return [note for note in self.notes if note.kind != 'skipped']

    @property
    def matters(self):
        return any(note.kind != 'detail' for note in self.notes)


def can_export(project, clip_ids) -> bool:
    """Whether any of the clips has a Lottie layer of its own."""
    wanted, assets = set(clip_ids), {asset.asset_id: asset for asset in project.media_pool}
    return any(clip.id in wanted and kind_of(clip, assets.get(clip.asset_id)) in ('shape', 'text', 'solid', 'image')
               for track in project.video_tracks for clip in track.clips)


def kind_of(clip, asset):
    """shape, text, solid, image or null; None for a clip Lottie has nothing for (video, an adjustment layer)."""
    effects = clip.effects or {}
    if cs.layer_of(effects) is not None:
        return 'shape'
    if isinstance(effects.get(cs.KEY), dict) and effects[cs.KEY].get('kind') == 'text':
        from . import content_text
        return 'text' if content_text.layer_of(effects) is not None else None
    if is_adjustment(effects):
        return 'null' if effects.get('fxLayer') == 'adjustment' and effects.get('affectBelow') is False else None
    if asset is None or effects.get('puppet'):
        return None
    generator = asset.video_metadata.get('generator') if isinstance(asset.video_metadata, dict) else None
    if isinstance(generator, dict):
        return 'solid' if generator.get('kind') == 'matte' else None
    return 'image' if Path(str(asset.canonical_source)).suffix.lower() in STILLS else None


def export(project, clip_ids, fps=None, measure=None) -> Exported:
    """The clips of ``clip_ids`` as one animation. ``measure`` as for ``lottie_import.convert``."""
    return _Exporter(project, clip_ids, fps, measure).run()


def save(exported, path):
    """Writes ``path`` as ``.lottie`` or, for any other name, as JSON."""
    path = Path(path)
    temporary = path.with_name(path.name + '.part')
    try:
        if path.suffix.lower() == '.lottie':
            _pack(exported, temporary)
        else:
            temporary.write_text(_text(exported.data), encoding='utf-8', newline='\n')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _text(data):
    return whole(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False))


def _pack(exported, path):
    """A dotLottie 1 archive: manifest, the animation, its pictures as files. The same bytes every time."""
    data = dict(exported.data, assets=[dict(asset) for asset in exported.data['assets']])
    entries = []
    for number, asset in enumerate(data['assets'], 1):
        head, _, body = str(asset.get('p') or '').partition(',')
        if head.startswith('data:image/'):
            name = f'img_{number}.' + ('png' if 'png' in head else 'jpg')
            entries.append((f'images/{name}', base64.b64decode(body)))
            asset.update(u='/images/', p=name, e=0)
    manifest = dict(version='1', generator='2ByteASR', animations=[dict(id='animation', loop=False, autoplay=True)])
    entries = [('manifest.json', _text(manifest).encode()), ('animations/animation.json', _text(data).encode()), *entries]
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries:
            archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), content, zipfile.ZIP_DEFLATED)


# ---------------------------------------------------------------- numbers and keys

def _r(value, digits=5):
    value = round(float(value), digits)
    return int(value) if value == int(value) else value


def _rgb(color):
    return [_r(int(color[start:start + 2], 16) / 255, 6) for start in (1, 3, 5)] + [1]


def _still(value):
    return dict(a=0, k=value)


def _halves(rows):
    """Rows with every ``ease-in-out`` written as its two quadratics."""
    out = []
    for index, (ms, value, curve) in enumerate(rows):
        if curve == 'ease-in-out' and index + 1 < len(rows):
            end, target = rows[index + 1][:2]
            middle = (cs.interpolate(value, target, .5) if isinstance(value, dict)
                      else tuple((a + b) / 2 for a, b in zip(value, target)) if isinstance(value, tuple) else (value + target) / 2)
            out += [[ms, value, 'ease-in'], [(ms + end) / 2, middle, 'ease-out']]
        else:
            out.append([ms, value, curve])
    return out


def _constant(rows):
    return not rows or all(row[1] == rows[0][1] for row in rows)


def _value_at(rows, ms, before=False):
    """One lane at ``ms``; ``before``: what it comes to there, not what it jumps to."""
    if before:
        index = next((number for number, row in enumerate(rows) if row[0] >= ms), len(rows))
        if 0 < index < len(rows) and rows[index][0] == ms and rows[index - 1][2] == easing.HOLD:
            return rows[index - 1][1]
    return cs.sample_number(rows, ms, 0.)


def _part(rows, start, end):
    """The curve a lane follows between two moments of one of its stretches, as handles of its own."""
    index = max((number for number, row in enumerate(rows) if row[0] <= start), default=None)
    if index is None or index + 1 >= len(rows):
        return 'linear'
    (t0, v0, curve), (t1, v1, _curve) = rows[index], rows[index + 1]
    if curve == easing.HOLD or v0 == v1 or (start <= t0 and end >= t1):
        return curve
    shape = easing.handles(curve)
    if shape is None or curve == 'linear':
        return 'linear'
    x1, y1, x2, y2 = shape
    a, b = (easing._solve_s(x1, x2, (ms - t0) / (t1 - t0)) if t0 < ms < t1 else float(ms >= t1) for ms in (start, end))

    def between(c1, c2):                        # the same cubic from s = a to s = b (its polar form)
        def polar(u, v, w):
            return ((1 - u) * (1 - v) * w + (1 - u) * v * (1 - w) + u * (1 - v) * (1 - w)) * c1 + (
                (1 - u) * v * w + u * (1 - v) * w + u * v * (1 - w)) * c2 + u * v * w
        first, last = polar(a, a, a), polar(b, b, b)
        span = last - first
        return None if abs(span) < 1e-9 else ((polar(a, a, b) - first) / span, (polar(a, b, b) - first) / span)
    across, up = between(x1, x2), between(y1, y2)
    return 'linear' if across is None or up is None else (min(1., max(0., across[0])), up[0], min(1., max(0., across[1])), up[1])


def _together(lanes):
    """Several lanes as rows ``[ms, (values), (curves)]`` on one set of times. Lanes with the same times keep
    their keys; otherwise each stretch is cut at the others' keys without changing its course."""
    if all([row[0] for row in rows] == [row[0] for row in lanes[0]] for rows in lanes):
        held = [{rows[index][2] == easing.HOLD for rows in lanes} for index in range(len(lanes[0]) - 1)]
        if all(len(kinds) == 1 for kinds in held):
            return [[lanes[0][index][0], tuple(rows[index][1] for rows in lanes), tuple(rows[index][2] for rows in lanes)]
                    for index in range(len(lanes[0]))]
    stamps = sorted({row[0] for rows in lanes for row in rows})
    out = []
    for start, end in zip(stamps, stamps[1:]):
        curves = [_part(rows, start, end) for rows in lanes]
        now = tuple(_value_at(rows, start) for rows in lanes)
        if all(curve == easing.HOLD for curve in curves):
            out.append([start, now, tuple(curves)])
            continue
        jumps = any(curve == easing.HOLD and _value_at(rows, end) != value for curve, rows, value in zip(curves, lanes, now))
        out.append([start, now, tuple('linear' if curve == easing.HOLD else curve for curve in curves)])
        if jumps:
            out.append([end - min(JOIN, (end - start) / 2), tuple(_value_at(rows, end, True) for rows in lanes), (easing.HOLD,) * len(lanes)])
    out.append([stamps[-1], tuple(_value_at(rows, stamps[-1]) for rows in lanes), ('linear',) * len(lanes)])
    return out


def _handles(curves):
    """The ``o`` and ``i`` of a key whose dimensions leave it with these curves."""
    shapes = [curve if isinstance(curve, tuple) else easing.handles(curve) or easing.LINEAR_HANDLES for curve in curves]
    if all(shape == shapes[0] for shape in shapes):
        shapes = shapes[:1]
    x1, y1, x2, y2 = ([_r(shape[index], 6) for shape in shapes] for index in range(4))
    return dict(o=dict(x=x1, y=y1), i=dict(x=x2, y=y2))


# ---------------------------------------------------------------- one animation

@dataclass
class _Space:
    """A clip and the pixels its Lottie layer counts in: ``size`` covers the clip's picture, ``origin`` is
    where the layer's (0, 0) lies on it."""
    clip: object
    asset: object
    kind: str | None
    size: tuple
    picture: tuple
    name: str
    origin: tuple = (0., 0.)
    index: int = 0


class _Exporter:
    def __init__(self, project, clip_ids, fps, measure):
        self.project, self.measure = project, measure
        self.shutters = set()
        self.width = max(1., float(project.media.width or 1920))
        self.height = max(1., float(project.media.height or 1080))
        if fps is None:
            from ..playback.playback_plan import project_fps
            fps = project_fps(project)
        fps = float(fps or 0)
        self.fps = fps if math.isfinite(fps) and 1 <= fps <= 1000 else 30.
        self.notes, self.assets, self.fonts = Notes(), [], {}
        self.family = parenting.Family.of(project)
        self.wanted = list(dict.fromkeys(clip_ids))

    def run(self) -> Exported:
        stacked = sorted(self.project.video_tracks, key=lambda track: (track.z_index, track.id))
        wanted = set(self.wanted)
        rows = [clip for track in stacked for clip in track.clips if clip.id in wanted]
        chosen = [self._space(clip, track_on=self.family.tracks[clip.id].enabled) for clip in rows]
        drawn = [space for space in chosen if space.kind is not None]
        if not any(space.kind != 'null' for space in drawn):
            raise LottieError('选中的图层都没法导出成 Lottie：只支持形状、文字、纯色色块和图片')
        if len(drawn) > MAX_CLIPS:
            from ..i18n import tr
            raise LottieError(tr('一次最多导出 {count} 个图层', count=MAX_CLIPS))
        self.start = min(space.clip.timeline_in_ms for space in drawn)
        self.length = max(space.clip.timeline_out_ms for space in drawn) - self.start
        if self.length > MAX_MS:
            raise LottieError('选中的图层太长了')
        spaces = {space.clip.id: space for space in drawn}
        for space in drawn:                                 # parents that were not chosen, up to the root
            clip_id = space.clip.id
            for _step in range(parenting.DEPTH):
                ref = self.family.parent_of(clip_id)
                if ref is None or ref['kind'] != 'clip' or ref['clip_id'] not in self.family.clips or ref['clip_id'] in spaces:
                    break
                clip_id = ref['clip_id']
                spaces[clip_id] = self._space(self.family.clips[clip_id], stand_in=True)
        top_first = list(spaces.values())[len(drawn):] + drawn[::-1]
        for number, space in enumerate(top_first, 1):
            space.index = number
        layers = [self._layer(space) for space in top_first]
        self.rests, count = {}, len(layers)
        for space, layer in zip(top_first, layers):
            count = self._hang(space, layer, spaces, layers, count)
        self._transitions({space.clip.id: space for space in drawn})
        title = drawn[-1].name if len(drawn) == 1 else (getattr(self.project, 'name', '') or 'Lottie')
        data = dict(v=FORMAT, fr=_r(self.fps, 6), ip=0, op=self._frame(self.start + self.length), w=_r(self.width), h=_r(self.height),
                    nm=str(title)[:80], ddd=0, assets=self.assets, layers=layers)
        if self.shutters:
            data['mb'] = dict(sa=_r(max(self.shutters)), sp=_r(-max(self.shutters)/2), s=16, asl=128)
        if self.fonts:
            data['fonts'] = dict(list=list(self.fonts.values()))
        return Exported(data, str(title)[:80], self.notes)

    def _frame(self, timeline_ms):
        return _r((timeline_ms - self.start) * self.fps / 1000, 6)

    def _space(self, clip, stand_in=False, track_on=True):
        asset = self.family.media.get(clip.asset_id)
        name = (asset.display_name if asset is not None else '') or clip.id
        meta = asset.video_metadata if asset is not None and isinstance(asset.video_metadata, dict) else {}
        picture = float(meta.get('width') or self.width), float(meta.get('height') or self.height)
        if is_adjustment(clip.effects):
            picture = self.width, self.height
        kind = kind_of(clip, asset)
        if stand_in:
            return _Space(clip, asset, 'null', picture, picture, name)
        if kind is None:
            self.notes.add(name, '调整图层没有导出' if is_adjustment(clip.effects) else '视频没有导出，Lottie 里放不了')
        elif not clip.enabled or not track_on:
            self.notes.add(name, '已停用，没有导出')
            kind = None
        size = picture
        if kind in ('shape', 'text'):
            size = tuple(clip.effects[cs.KEY]['doc']['size'])
        return _Space(clip, asset, kind, size, picture, name)

    # ---- where a layer stands
    def _ks(self, space):
        clip = space.clip
        values, lanes = self._lanes(space)
        geometry = dict(vars(clip.transform), **values)
        left, top, wide, high = picture_box(self.width, self.height, dict(geometry, scale_x=1., scale_y=1.), clip.effects or {}, *space.picture)
        per_x, per_y = wide / space.size[0], high / space.size[1]
        position = [[[ms, value * side, curve] for ms, value, curve in lanes.get(name, ())]
                    for name, side in (('position_x', self.width), ('position_y', self.height))]
        scale = [[[ms, value * per * 100, curve] for ms, value, curve in lanes.get(name, ())]
                 for name, per in (('scale_x', per_x), ('scale_y', per_y))]
        fixed = geometry['position_x'] * self.width, geometry['position_y'] * self.height
        return dict(a=_still([_r(-left / per_x - space.origin[0]), _r(-top / per_y - space.origin[1]), 0]),
                    p=self._place(space, position, fixed),
                    s=self._several(space, scale, (geometry['scale_x'] * per_x * 100, geometry['scale_y'] * per_y * 100), (100,), 6),
                    r=self._one(space, lanes.get('rotation'), geometry['rotation']),
                    o=self._one(space, lanes.get('opacity'), geometry['opacity'], 100))

    def _lanes(self, space):
        """(values of lanes that never change, the lanes that do) with the keys' physics written out."""
        clip, effects = space.clip, space.clip.effects or {}
        lanes = effects.get(MOTION) if isinstance(effects.get(MOTION), dict) else {}
        lanes = {name: [list(row) for row in rows] for name, rows in lanes.items() if rows and name in (*GEOMETRY, 'opacity')}
        if keyframe_modifiers.modifiers_of(effects):
            self.notes.detail(space.name, '关键帧上的回弹、摆动或循环：按每帧取点写成了普通关键帧')
            step = 1000 / self.fps * (clip.playback_rate or 1.)
            count = max(2, math.ceil((clip.source_out_ms - clip.source_in_ms) / step))
            stamps = [clip.source_in_ms + (clip.source_out_ms - clip.source_in_ms) * number / count for number in range(count + 1)]
            values = [sampled_transform(vars(clip.transform), effects, ms) for ms in stamps]
            lanes = {}
            for name in ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation', 'opacity'):
                rows = [[ms, (float(value[name]),), 'linear'] for ms, value in zip(stamps, values)]
                lanes[name] = [[ms, value[0], curve] for ms, value, curve in _thin(rows, .02 if name == 'rotation' else 2e-5)]
        still = {name: rows[0][1] for name, rows in lanes.items() if _constant(rows)}
        return still, {name: rows for name, rows in lanes.items() if name not in still}

    def _time(self, space, source_ms):
        clip = space.clip
        return self._frame(clip.timeline_in_ms + (source_ms - clip.source_in_ms) / (clip.playback_rate or 1.))

    def _keys(self, space, rows, write):
        """Rows as Lottie keyframes; ``write`` turns a value into the key's ``s``."""
        out = []
        for index, (ms, value, curve) in enumerate(rows):
            key = dict(t=self._time(space, ms), s=write(value))
            curves = curve if isinstance(curve, tuple) else (curve,)
            if index < len(rows) - 1:
                key.update(dict(h=1) if curves[0] == easing.HOLD else _handles(curves))
            out.append(key)
        return dict(a=1, k=out)

    def _one(self, space, rows, value, scale=1., digits=5):
        if _constant(rows):
            return _still(_r((rows[0][1] if rows else value) * scale, digits))
        return self._keys(space, _halves(rows), lambda number: [_r(number * scale, digits)])

    def _several(self, space, lanes, values, more=(), digits=5):
        """Numbers that Lottie keeps in one list, each keyed on its own."""
        if all(map(_constant, lanes)):
            return _still([*(_r(rows[0][1] if rows else value, digits) for rows, value in zip(lanes, values)), *more])
        moving = [_halves(rows) for rows in lanes if not _constant(rows)]
        others = moving[0]
        full = [_halves(rows) if not _constant(rows) else [[ms, rows[0][1] if rows else value, curve] for ms, _value, curve in others]
                for rows, value in zip(lanes, values)]
        return self._keys(space, _together(full), lambda numbers: [*(_r(number, digits) for number in numbers), *more])

    def _place(self, space, lanes, values):
        """A position: one property when X and Y share their keys, otherwise X and Y apart."""
        if all(map(_constant, lanes)):
            return self._several(space, lanes, values, (0,))
        if not any(map(_constant, lanes)) and [row[::2] for row in lanes[0]] == [row[::2] for row in lanes[1]]:
            return self._several(space, lanes, values, (0,))
        x, y = (self._one(space, rows, value) for rows, value in zip(lanes, values))
        return dict(s=True, x=x, y=y)

    def _matrix(self, space, transform, effects, carried=None):
        """The layer's pixels -> canvas pixels for one pose."""
        aspect = self.width / self.height
        matrix = placement(aspect, transform, effects, *space.picture)
        if carried:
            a, b, c, d, e, f = carried
            matrix = then(matrix, (a, b, c, d, e * aspect, f))
        wide, high = space.size
        own = 1 / wide, 0., 0., 1 / high, space.origin[0] / wide, space.origin[1] / high
        return then(then(own, matrix), (self.height, 0., 0., self.height, 0., 0.))

    def _hang(self, space, layer, spaces, layers, count):
        """Writes the layer's parent, with the still null that undoes the parent's pose at rest."""
        ref = self.family.parent_of(space.clip.id)
        if ref is None:
            return count
        parent = spaces.get(ref['clip_id'])
        if ref['kind'] != 'clip':
            self.notes.add(space.name, '跟随跟踪物体的移动没有导出')
            return count
        if parent is None:
            return count
        if ref.get('pieces'):           # a Lottie layer has one parent for its whole life
            self.notes.changed(space.name, '父级被剪成了几段，只导出了跟随第一段的移动')
        rest = ref['rest']
        pose = {**vars(parent.clip.transform), **GEOMETRY, **rest['transform']}
        matrix = self._matrix(parent, pose, {**(parent.clip.effects or {}), 'crop': rest.get('crop')}, rest.get('carried'))
        layer['parent'] = parent.index
        if all(abs(a - b) < tolerance for a, b, tolerance in zip(matrix, IDENTITY, (1e-6,) * 4 + (1e-3,) * 2)):
            return count
        key = parent.index, tuple(round(value, 7) for value in matrix)
        if key not in self.rests:
            count += 1
            self.rests[key] = count
            layers.append(dict(ty=3, nm=parent.name, ind=count, parent=parent.index, ip=0, op=self._frame(self.start + self.length), st=0, sr=1,
                               ks=_decomposed(inverse(matrix)), **{MARK: {HELD: True}}))
        layer['parent'] = self.rests[key]
        return count

    # ---- layers
    def _layer(self, space):
        clip, kind = space.clip, space.kind
        stand_in = kind == 'null' and clip.id not in self.wanted
        begin, end = (0, self._frame(self.start + self.length)) if stand_in else map(self._frame, (clip.timeline_in_ms, clip.timeline_out_ms))
        layer = dict(ty={'shape': 4, 'text': 5, 'solid': 1, 'image': 2, 'null': 3}[kind], nm=space.name, ind=space.index, ip=begin, op=end, st=0, sr=1)
        effects = clip.effects or {}
        body = {}
        if kind == 'shape':
            document = cs.layer_of(effects)
            body['shapes'] = [self._item(space, item) for item in reversed(document['doc']['items']) if item['paths']]
            body[MARK] = dict(size=[_r(side) for side in space.size], picture=[_r(side) for side in space.picture])
        elif kind == 'text':
            body = self._text(space)
        elif kind == 'solid':
            generator = space.asset.video_metadata['generator']
            body = dict(sw=_r(space.size[0]), sh=_r(space.size[1]), sc=generator['first'])
            if generator.get('second'):
                self.notes.changed(space.name, '渐变色块换成了它的第一个颜色')
        elif kind == 'image' and (found := self._image(space)) is not None:
            body = dict(refId=found)
        elif kind == 'image':
            layer['ty'] = 3
        layer['ks'] = self._ks(space)
        layer.update(body)
        shutter = cs.shutter_of(effects[cs.KEY]['doc']).get('shutter') if kind in ('shape', 'text') else None
        if shutter:
            layer['mb'] = 1
            if self.shutters and shutter not in self.shutters:
                self.notes.changed(space.name, '运动模糊的快门角度一个 Lottie 只能有一个，用了最大的')
            self.shutters.add(shutter)
        if effects.get(layer3d.KEY):
            self.notes.changed(space.name, '3D 没有导出，按平面放置')
        if not stand_in and kind != 'null':
            self._look(space, layer, effects)
        return layer

    def _look(self, space, layer, effects):
        """Blend mode, crop, and the names of everything else the clip has."""
        blend = effects.get('blendMode') or 'normal'
        if blend in BLENDS:
            if blend != 'normal':
                layer['bm'] = BLENDS.index(blend)
        else:
            self.notes.add(space.name, '混合模式 Lottie 里没有，按正常导出')
        from ..playback import layer_crop
        crop = layer_crop.of({layer_crop.KEY: effects.get(layer_crop.KEY)})
        if crop is not None and crop.cuts:
            layer['hasMask'] = True
            layer['masksProperties'] = [self._mask(space, crop)]
            if crop.feather > 0:
                self.notes.add(space.name, '裁剪的羽化没有导出，边缘是硬的')
        lost = [title for key, title in LOST.items() if (value := effects.get(key)) and not (isinstance(value, dict) and value.get('enabled') is False)]
        if lost:
            self.notes.add(space.name, '这些没有导出：{names}', names='、'.join(dict.fromkeys(lost)))

    def _mask(self, space, crop):
        left, top, right, bottom = crop.outline or (crop.left, crop.top, crop.right, crop.bottom)
        if crop.shape == 'pen':
            rows = [list(row) for row in crop.path]
        elif crop.shape == 'ellipse':
            rows = cs.source_to_path(dict(type='ellipse', cx=(left + right) / 2, cy=(top + bottom) / 2, rx=(right - left) / 2, ry=(bottom - top) / 2))['pts']
        else:
            rows = [[x, y, x, y, x, y] for x, y in ((left, top), (right, top), (right, bottom), (left, bottom))]
        points = [[number * space.size[index % 2] - space.origin[index % 2] for index, number in enumerate(row)] for row in rows]
        # A hole is a mask that subtracts; ``inv`` says the same, but not every player reads it.
        return dict(mode='s' if crop.invert else 'a', inv=False, nm='裁剪', pt=_still(_path(dict(closed=True, pts=points), 6)), o=_still(100), x=_still(0))

    def _image(self, space):
        try:
            raw = Path(str(space.asset.canonical_source)).read_bytes()
            if len(raw) > MAX_IMAGE:
                raise ValueError
            picture = _picture(raw)
        except (OSError, ValueError):
            self.notes.add(space.name, '图片读不出来，没有导出')
            return None
        kind = 'png' if picture.suffix == '.png' else 'jpeg'
        data = f'data:image/{kind};base64,' + base64.b64encode(picture.data).decode('ascii')
        for asset in self.assets:
            if asset['p'] == data:
                return asset['id']
        identity = f'image_{len(self.assets) + 1}'
        self.assets.append(dict(id=identity, w=_r(space.size[0]), h=_r(space.size[1]), u='', p=data, e=1))
        return identity

    def _transitions(self, spaces):
        records = (self.project.studio_state or {}).get('clip_transitions')
        for record in records if isinstance(records, list) else ():
            if isinstance(record, dict):
                for side in ('left_clip_id', 'right_clip_id', 'clip_id'):
                    if record.get(side) in spaces:
                        self.notes.add(spaces[record[side]].name, '转场没有导出')

    # ---- shapes
    def _item(self, space, item):
        """One shape of the document as a Lottie group: its paths, trim, line, fill and glow, topmost first."""
        keys, fill, stroke, trim = item['keys'], item['fill'], item['stroke'], item['trim']
        if item.get('feather'):
            self.notes.add(space.name, '形状的羽化没有导出，边缘是硬的')

        def number(name, value, scale=1., rows=None):
            return self._one(space, rows if rows is not None else keys.get(name), value, scale, 6)
        parts = [dict(self._source(space, source), **({MARK: dict(part=True)} if source.get('part') else {})) for source in item['paths']]
        ops, copies = self._effects(space, item)
        parts += ops
        if trim != cs.DEFAULT_TRIM or any(name.startswith('trim.') for name in keys):
            parts.append(dict(ty='tm', nm='修剪', s=number('trim.start', trim['start'], 100), e=number('trim.end', trim['end'], 100),
                              o=number('trim.offset', trim['offset'], 360), m=2 if trim['mode'] == 'individual' else 1))

        def line(width, width_rows, opacity, cap, join):
            made = dict(**self._ink(space, item, 'stroke'), o=number('stroke.opacity', stroke['opacity'], opacity),
                        w=number('stroke.width', width, rows=width_rows), lc=_code(CAPS, cap), lj=_code(JOINS, join), ml=_r(stroke['miter']))
            if stroke['dash']:
                made['d'] = [dict(n='dg'[index % 2], nm='虚线', v=_still(_r(length))) for index, length in enumerate(stroke['dash'])]
                made['d'].append(dict(n='o', nm='偏移', v=number('stroke.dash_offset', stroke['dash_offset'])))
            return made
        parts.append(dict(line(stroke['width'], None, 100, stroke['cap'], stroke['join']), nm='描边', hd=not stroke['on']))
        parts.append(dict(**self._ink(space, item, 'fill'), nm='填充', o=number('fill.opacity', fill['opacity'], 100),
                          r=2 if fill['rule'] == 'evenodd' else 1, hd=not fill['on']))
        if stroke['glow'] > 0:
            wider = [[ms, width + stroke['glow'], curve] for ms, width, curve in keys.get('stroke.width') or ()]
            parts.append(dict(line(stroke['width'] + stroke['glow'], wider, 100 * cs.GLOW_OPACITY, 'round', 'round'), nm=GLOW_NAME, hd=not stroke['on']))
        still = dict(ty='tr', nm='变换', a=_still([0, 0]), p=_still([0, 0]), s=_still([100, 100]), r=_still(0), o=_still(100), sk=_still(0), sa=_still(0))
        made = dict(ty='gr', nm=item['name'], it=[*parts, still], hd=not item['visible'])
        # A repeater under the group copies the painted shape, as it does here; one among the paths would only copy those.
        return dict(made, it=[made, *copies, still], hd=False) if copies else made

    def _ink(self, space, item, part):
        """A fill's or stroke's kind and colour, or its gradient between two points."""
        paint = item[part]
        gradient = paint.get('gradient')
        if gradient is None:
            return dict(ty='fl' if part == 'fill' else 'st', c=_still(_rgb(paint['color'])))
        own = 'box' not in gradient
        x, y, width, height = gradient['box'] if not own else _drawn_box(item, paint.get('width', 0.))
        if own and any(source.get('keys') for source in item['paths']):
            self.notes.changed(space.name, '渐变按第一个形状的范围铺，不跟着路径动画变大小')
        x, y = x + width / 2, y + height / 2
        if gradient['type'] == 'radial':
            ends = [x, y], [x + max(width, height) / 2, y]
        else:
            turn = math.radians(gradient['angle'])
            reach = (abs(width * math.sin(turn)) + abs(height * math.cos(turn))) / 2
            along = math.sin(turn) * reach, -math.cos(turn) * reach
            ends = [x - along[0], y - along[1]], [x + along[0], y + along[1]]
        ramp = [number for at, color, _alpha in gradient['stops'] for number in (_r(at, 6), *_rgb(color)[:3])]
        if any(alpha < 1 for _at, _color, alpha in gradient['stops']):
            ramp += [number for at, _color, alpha in gradient['stops'] for number in (_r(at, 6), _r(alpha, 6))]
        return {'ty': 'gf' if part == 'fill' else 'gs', 't': 2 if gradient['type'] == 'radial' else 1, 'g': dict(p=len(gradient['stops']), k=_still(ramp)),
                's': _still([_r(value, 6) for value in ends[0]]), 'e': _still([_r(value, 6) for value in ends[1]]),
                MARK: dict(color=paint['color'], angle=gradient['angle'], own=own)}

    def _effects(self, space, item):
        """(path effects that stand among the paths, the repeaters that copy the painted shape), in order."""
        ops = [op for op in item.get('ops') or () if op['on']]
        tail = len(ops)
        while tail and ops[tail - 1]['type'] == 'repeater':
            tail -= 1
        for number, op in enumerate(ops[:tail]):
            if op['type'] == 'repeater' and not _one_after(ops, number) and (op['start_opacity'] < 1 or op['end_opacity'] < 1 or any(name.endswith('_opacity') for name in op.get('keys') or ())
                                             or any(item[part]['on'] and (item[part].get('gradient') or item[part]['opacity'] < 1) for part in ('fill', 'stroke'))):
                self.notes.changed(space.name, '中继器后面还接着别的效果：别的程序里各份会当成一整片来上色')
        if tail < len(ops) and item['trim']['mode'] == 'individual' and (
                item['trim'] != dict(cs.DEFAULT_TRIM, mode='individual') or any(name.startswith('trim.') for name in item['keys'])):
            self.notes.changed(space.name, '修剪和中继器：别的程序里每一份单独修剪，不是连起来修剪')
        middle = shape_operators.bounds_of([cs.sample_path(source, source['keys'][0][0]) | dict(type='path') if source.get('keys') else source
                                            for source in item['paths']]) or (0., 0., 0., 0.)
        middle = (middle[0] + middle[2]) / 2, (middle[1] + middle[3]) / 2
        made = [self._operator(space, op, op.get('origin') or middle, number < tail and not _one_after(ops, number)) for number, op in enumerate(ops)]
        return [part for part in made[:tail] if part], made[tail:]

    def _operator(self, space, op, origin, inside):
        kind, keys = op['type'], op.get('keys') or {}

        def number(name, scale=1.):
            return self._one(space, keys.get(name), op[name], scale, 6)

        def pair(first, second, scale=1., at=(0., 0.)):
            rows = [[[ms, (value + start) * scale, curve] for ms, value, curve in keys.get(name) or ()] for name, start in zip((first, second), at)]
            return self._several(space, rows, [(op[name] + start) * scale for name, start in zip((first, second), at)], digits=6)
        title = shape_operators.TITLES[kind]
        if kind == 'round':
            return dict(ty='rd', nm=title, r=number('radius'))
        if kind == 'pucker':
            return dict(ty='pb', nm=title, a=number('amount', 100))
        if kind == 'zigzag':
            return dict(ty='zz', nm=title, s=number('size'), r=number('ridges'), pt=_still(2 if op['smooth'] else 1))
        if kind == 'twist':
            return dict(ty='tw', nm=title, a=number('angle'), c=pair('center_x', 'center_y', at=origin))
        if kind == 'merge':
            return {'ty': 'mm', 'nm': title, 'mm': _code(MERGES, op['mode']), MARK: dict(kept=True)}
        if kind == 'offset':
            if op['copies'] != 1 or keys.get('copies'):
                self.notes.add(space.name, '偏移路径的份数没有导出，只导出了一份')
            return dict(ty='op', nm=title, a=number('amount'), lj=_code(JOINS, op['join']), ml=number('miter'))
        if kind != 'repeater':
            self.notes.add(space.name, '「{operator}」没有导出，Lottie 里没有它', operator=title)
            return None
        return {'ty': 'rp', 'nm': title, 'c': number('copies'), 'o': number('offset'), 'm': 1 if op['above'] else 2, MARK: dict(copies=inside or None),
                'tr': dict(ty='tr', p=pair('x', 'y'), a=pair('anchor_x', 'anchor_y', at=origin), s=pair('scale_x', 'scale_y', 100), r=number('rotation'),
                           so=number('start_opacity', 100), eo=number('end_opacity', 100))}

    def _source(self, space, source):
        kind, turn = source['type'], 3 if source.get('reverse') else 1
        if kind == 'rect':
            return dict(ty='rc', nm='矩形', d=turn, p=_still([_r(source['cx']), _r(source['cy'])]), s=_still([_r(source['w']), _r(source['h'])]), r=_still(_r(source['r'])))
        if kind == 'ellipse':
            return dict(ty='el', nm='椭圆', d=turn, p=_still([_r(source['cx']), _r(source['cy'])]), s=_still([_r(source['rx'] * 2), _r(source['ry'] * 2)]))
        if kind == 'star':
            return {'ty': 'sr', 'nm': '多角星', 'd': turn, 'sy': 2 if source['polygon'] else 1, 'p': _still([_r(source['cx']), _r(source['cy'])]),
                    'pt': _still(source['points']), 'r': _still(_r(source['rotation'])), 'or': _still(_r(source['outer'])), 'ir': _still(_r(source['inner'])),
                    'os': _still(_r(source['outer_round'] * 100)), 'is': _still(_r(source['inner_round'] * 100))}
        turned = cs.reversed_path if source.get('reverse') else (lambda path: path)         # a pen path has no direction switch everywhere
        rows = source.get('keys') or []
        if len(rows) < 2 or _constant(rows):
            return dict(ty='sh', nm='路径', ks=_still(_path(turned(rows[0][1] if rows else source))))
        if not PATHS_OVERSHOOT and any(overshoots(row[2]) for row in rows[:-1]):
            self.notes.detail(space.name, '路径关键帧的回弹缓动：按每帧取点写成了普通关键帧')
            rows = self._stopped(space, rows)
        return dict(ty='sh', nm='路径', ks=self._keys(space, _halves([[ms, turned(path), curve] for ms, path, curve in rows]), lambda path: [_path(path)]))

    def _stopped(self, space, rows):
        """Path keys without curves that pass the next key: the app stops there, other programs would not."""
        out = []
        for (start, path, curve), (end, _path_, _next) in zip(rows, rows[1:]):
            if not overshoots(curve):
                out.append([start, path, curve])
                continue
            count = max(2, math.ceil((end - start) * self.fps / 1000 / (space.clip.playback_rate or 1.)))
            held = dict(closed=path['closed'], pts=path['pts'], keys=rows)
            out += [[ms, cs.sample_path(held, ms), 'linear'] for ms in (start + (end - start) * step / count for step in range(count))]
        return [*out, rows[-1]]

    # ---- text
    def _text(self, space):
        from . import content_text as ct
        layer = ct.layer_of(space.clip.effects)
        doc = layer['doc']
        style, para, frame, paint = doc['style'], doc['para'], doc['frame'], doc['paint']
        lost = [title for name, title in TEXT_LOST.items() if style[name]]
        lost += ['局部样式'] if doc['spans'] else []
        lost += ['沿路径排列'] if doc['path'] else []
        lost += ['竖排'] if doc['para'].get('dir') == 'vertical' else []
        lost += ['字形缩放'] if style['scale_x'] != 1 or style['scale_y'] != 1 else []
        lost += ['阴影'] if paint['shadow']['on'] else []
        lost += ['发光'] if paint['glow']['on'] else []
        lost += ['背景框'] if paint['plate']['on'] else []
        lost += ['字号等数值的关键帧'] if doc['keys'] else []
        strokes = [stroke for stroke in paint['strokes'] if stroke['on'] and stroke['width'] > 0]
        lost += ['最里面一层以外的描边'] if len(strokes) > 1 else []
        lost += ['渐变'] if any(part['on'] and part['gradient'] for part in (paint['fill'], *strokes[:1])) else []
        lost += ['半透明的填充'] if paint['opacity'] * (paint['fill']['opacity'] if paint['fill']['on'] else 1) < 1 or any(s['opacity'] < 1 for s in strokes[:1]) else []
        if lost:
            self.notes.add(space.name, '文字的这些没有导出：{names}（先转成形状再导出，能保住样子）', names='、'.join(lost))
        self.notes.changed(space.name, '文字按字体名导出，播放的地方要装有同一个字体')
        name = f'{style["font"]["family"]}-{style["font"]["style"]}'.rstrip('-')
        self.fonts[name] = dict(fName=name, fFamily=style['font']['family'], fStyle=style['font']['style'] or 'Regular', ascent=75)
        down, block = first_line(layer, self.measure)
        above = {'top': 0., 'middle': block / 2, 'bottom': block}[frame['valign']]
        words = dict(s=_r(style['size']), f=name, t=doc['text'].replace('\n', '\r'), j={'start': 0, 'end': 1, 'center': 2, 'justify': 3}[para['align']],
                     tr=_r(style['tracking']), lh=_r(style['size'] * para['leading'], 6), ls=_r(style['baseline']))
        if paint['fill']['on']:
            words['fc'] = _rgb(paint['fill']['color'])[:3]
        if strokes:
            words.update(sc=_rgb(strokes[0]['color'])[:3], sw=_r(strokes[0]['width'] * 2), of=False)
        mark = dict(size=[_r(side) for side in space.size], picture=[_r(side) for side in space.picture], valign=frame['valign'])
        if frame['w'] is None:
            space.origin = frame['x'], frame['y'] - above + down
        else:
            words.update(sz=[_r(frame['w']), _r(frame['h'] or max(1., block))], ps=[_r(frame['x']), _r(frame['y'])])
        mark['origin'] = [_r(value, 6) for value in space.origin]
        return dict(t=dict(d=dict(k=[dict(s=words, t=0)]), p={}, m=dict(g=1, a=_still([0, 0])), a=[self._animator(space, item) for item in doc['animators'] if item['on']]),
                    **{MARK: mark})

    def _animator(self, space, item):
        from . import content_text as ct
        keys, chosen, props = item['keys'], item['range'], item['props']

        def number(name, values, scale=1.):
            return self._one(space, keys.get(name), values[name], scale)
        ranged = dict(t=0, b=ct.BASED_ON.index(chosen['based_on']) + 1, sh=ct.SHAPES.index(chosen['shape']) + 1, rn=int(chosen['random']),
                      r=ct.UNITS.index(chosen['units']) + 1, s=number('start', chosen), e=number('end', chosen), o=number('offset', chosen),
                      a=number('amount', chosen), xe=_still(_r(chosen['ease_high'])), ne=_still(_r(chosen['ease_low'])), sm=_still(_r(chosen['smoothness'])))
        look = {}
        for field_name, names, scale in (('p', ('x', 'y'), 1.), ('s', ('scale_x', 'scale_y'), 100.)):
            if any(name in keys or props[name] != ct.DEFAULT_PROPS[name] for name in names):
                lanes = [[[ms, value * scale, curve] for ms, value, curve in keys.get(name) or ()] for name in names]
                look[field_name] = self._several(space, lanes, [props[name] * scale for name in names])
        for field_name, name, scale in (('r', 'rotation', 1.), ('o', 'opacity', 100.), ('t', 'tracking', 1.)):
            if name in keys or props[name] != ct.DEFAULT_PROPS[name]:
                look[field_name] = number(name, props, scale)
        if props['color']:
            look['fc'] = _still(_rgb(props['color']))
        if item['wiggle']:
            self.notes.add(space.name, '逐字动画的摆动别的程序读不到')
        mark = dict(pivot=item['pivot'], seed=chosen['seed'])
        if item['wiggle']:
            mark['wiggle'] = item['wiggle']
        return dict(nm=item['name'], s=ranged, a=look, **{MARK: mark})


def _decomposed(matrix):
    """A still transform with this matrix: scale, then skew, then turn, then move."""
    a, b, c, d, e, f = matrix
    wide = math.hypot(a, b)
    high = (a * d - b * c) / wide
    lean = (a * c + b * d) / wide / high
    found = dict(a=_still([0, 0, 0]), p=_still([_r(e, 6), _r(f, 6), 0]), s=_still([_r(wide * 100, 7), _r(high * 100, 7), 100]),
                 r=_still(_r(math.degrees(math.atan2(b, a)), 7)), o=_still(100))
    if abs(lean) > 1e-9:
        found.update(sk=_still(_r(-math.degrees(math.atan(lean)), 7)), sa=_still(0))
    return found


def _one_after(ops, number):
    """Whether what a repeater makes becomes one path later on, as it does everywhere for a fill under it."""
    return any(op['type'] == 'merge' for op in ops[number + 1:])


def _drawn_box(item, width):
    """[x, y, w, h] a gradient without a box of its own spans: the paths' exact bounds, at least as wide as the line."""
    xs, ys = [], []
    for source in item['paths']:
        if source.get('keys'):
            source = dict(source['keys'][0][1], type='path')
        path = cs.source_to_path(source)
        rows = path['pts']
        for index in range(len(rows) if path['closed'] else len(rows) - 1):
            one, two = rows[index], rows[(index + 1) % len(rows)]
            for axis, found in ((0, xs), (1, ys)):
                p = one[axis], one[4 + axis], two[2 + axis], two[axis]
                found += p[0], p[3]
                a, b, c = p[3] - 3 * p[2] + 3 * p[1] - p[0], 2 * (p[2] - 2 * p[1] + p[0]), p[1] - p[0]     # the curve's slope / 3
                inner = b * b - 4 * a * c
                turns = [-c / b] if abs(a) < 1e-12 and abs(b) > 1e-12 else [
                    (-b + side * math.sqrt(inner)) / (2 * a) for side in (-1, 1)] if abs(a) >= 1e-12 and inner >= 0 else []
                found += [p[0] * (1 - t) ** 3 + 3 * p[1] * t * (1 - t) ** 2 + 3 * p[2] * t * t * (1 - t) + p[3] * t ** 3 for t in turns if 0 < t < 1]
    if not xs:
        return 0., 0., 0., 0.
    left, top, wide, high = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    more_x, more_y = max(0., width - wide), max(0., width - high)
    return left - more_x / 2, top - more_y / 2, wide + more_x, high + more_y


def _code(names, value):
    return next(code for code, name in names.items() if name == value)


def _path(path, digits=4):
    rows = path['pts']
    return dict(c=bool(path['closed']), v=[[_r(row[0], digits), _r(row[1], digits)] for row in rows],
                i=[[_r(row[2] - row[0], digits), _r(row[3] - row[1], digits)] for row in rows],
                o=[[_r(row[4] - row[0], digits), _r(row[5] - row[1], digits)] for row in rows])


# ---------------------------------------------------------------- the same or not

def normalised(project, clip_ids):
    """What an export and import of these clips must give back unchanged: plain data, bottom layer first.

    Left out are identities (ids, asset files, where on the timeline the import was put, control layers'
    tracks) and different spellings of one thing: a value keyed but never changing is that value, a pen path drawn in reverse is the
    path turned round, curves have one name each, keys are measured from the clip's start, a parent is
    the movement it gives its child at a few moments."""
    from ..playback import layer_crop
    family, wanted = parenting.Family.of(project), set(clip_ids)
    start = min(family.clips[clip_id].timeline_in_ms for clip_id in wanted)
    aspect = float(project.media.width or 1920) / float(project.media.height or 1080)
    out = []

    def rows(keys, clip, value=lambda number: round(number, 4)):
        made = merged([[clip.timeline_in_ms - start + (ms - clip.source_in_ms) / (clip.playback_rate or 1.), held, canonical(curve)] for ms, held, curve in keys])
        return [[round(ms, 3), value(held), curve if index < len(made) - 1 else ''] for index, (ms, held, curve) in enumerate(made)]

    def keyed(value, keys, clip):
        return round(value, 4) if not keys else round(keys[0][1], 4) if _constant(keys) else rows(keys, clip)

    def shape(path):
        return dict(closed=path['closed'], pts=[[round(number, 3) for number in row] for row in path['pts']])

    def source(value, clip):
        if value['type'] != 'path':
            return {name: round(number, 3) if isinstance(number, float) else number for name, number in value.items()}
        turned = cs.reversed_path if value.get('reverse') else (lambda path: path)
        keys = [[ms, turned(path), curve] for ms, path, curve in value.get('keys') or ()]
        if len(keys) < 2 or _constant(keys):
            return shape(turned(dict(closed=value['closed'], pts=value['pts'])) if not keys else keys[0][1])
        return rows(keys, clip, shape)

    def gradient(value):
        """Its line or circle: boxes of different shapes can give the same one."""
        made = dict(type=value['type'], stops=[[round(at, 4), color, round(alpha, 4)] for at, color, alpha in value['stops']])
        if value['type'] == 'linear':
            made['angle'] = round(value['angle'] % 360, 2)
        if 'box' in value:
            x, y, width, height = value['box']
            turn = math.radians(value['angle'])
            reach = max(width, height) if value['type'] == 'radial' else abs(width * math.sin(turn)) + abs(height * math.cos(turn))
            made['over'] = [round(number, 2) for number in (x + width / 2, y + height / 2, reach)]
        return made

    def operator(op, item, clip):
        """A repeater's anchor and a twist's centre on the layer, wherever they are counted from."""
        origin = [0., 0.]
        if op['type'] in ('repeater', 'twist'):
            left, top, right, bottom = shape_operators.bounds_of([dict(path['keys'][0][1], type='path') if path.get('keys') else path for path in item['paths']])
            origin = op.get('origin') or [(left + right) / 2, (top + bottom) / 2]
        start = dict(anchor_x=origin[0], center_x=origin[0], anchor_y=origin[1], center_y=origin[1])
        return {name: value if name not in shape_operators.NUMBERS[op['type']] else round(
                    keyed(value + start.get(name, 0.), None, clip), 3) if not (op.get('keys') or {}).get(name) else keyed(
                    value, [[ms, number + start.get(name, 0.), curve] for ms, number, curve in op['keys'][name]], clip)
                for name, value in op.items() if name not in ('id', 'keys', 'origin')}

    for track in sorted(project.video_tracks, key=lambda track: (track.z_index, track.id)):
        for clip in track.clips:
            if clip.id not in wanted:
                continue
            effects, asset = clip.effects or {}, family.media[clip.asset_id]
            kind = kind_of(clip, asset)
            if kind in (None, 'null'):
                continue
            meta = asset.video_metadata
            lanes = effects.get(MOTION) or {}
            entry = dict(kind=kind, name=asset.display_name, time=[clip.timeline_in_ms - start, clip.timeline_out_ms - start],
                         size=[meta.get('width'), meta.get('height')], blend=effects.get('blendMode') or 'normal',
                         crop=layer_crop.stored(effects.get('crop')),
                         transform={name: keyed(getattr(clip.transform, name), lanes.get(name), clip)
                                    for name in ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation', 'anchor_x', 'anchor_y', 'opacity')})
            if entry['crop']:
                entry['crop'] = json.loads(json.dumps(entry['crop']), parse_float=lambda text: round(float(text), 3))
            rig = family.rig(effects.get(parenting.KEY)) if effects.get(parenting.KEY) else None
            if rig:
                moments = [clip.timeline_in_ms + (clip.timeline_out_ms - clip.timeline_in_ms) * part / 4 for part in range(5)]
                entry['parent'] = [[round(number, 3) for number in parenting.carry(rig, ms, aspect)] for ms in moments]
            if kind == 'solid':
                entry['color'] = meta['generator']['first'].lower()
            elif kind == 'image':
                entry['picture'] = asset.fingerprint
            elif kind == 'shape':
                doc = cs.layer_of(effects)['doc']
                entry['doc'] = [doc['size'], [dict(
                    name=item['name'], visible=item['visible'], paths=[source(path, clip) for path in item['paths']],
                    **{part: {name: gradient(value) if name == 'gradient' else keyed(value, item['keys'].get(f'{part}.{name}'), clip)
                              if f'{part}.{name}' in cs.SCALARS else round(value, 4) if isinstance(value, float) else value
                              for name, value in item[part].items()} for part in ('fill', 'stroke', 'trim')},
                    ops=[operator(op, item, clip) for op in item.get('ops') or () if op['on']]) for item in doc['items'] if item['paths']]]
            elif kind == 'text':
                from . import content_text as ct
                doc = ct.layer_of(effects)['doc']
                entry['doc'] = [doc['size'], doc['text'], {name: value for name, value in doc['style'].items() if name != 'font'},
                                [doc['style']['font']['family'], doc['style']['font']['style']], doc['para']['align'], round(doc['para']['leading'], 4),
                                {name: round(value, 2) if isinstance(value, float) else value for name, value in doc['frame'].items()}, doc['paint'],
                                [dict(name=item['name'], pivot=item['pivot'], wiggle=item['wiggle'], range=item['range'], props=item['props'],
                                      keys={name: rows(keys, clip) for name, keys in sorted(item['keys'].items())}) for item in doc['animators'] if item['on']]]
            out.append(entry)
    return out
