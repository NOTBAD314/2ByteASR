"""Camera moves, effects and transitions as steps of an edit plan (2026-12-22).

The three writers leave what the window's own panels leave: keyframes on the clip (运镜), an ``fxStack`` row on the
clip or on a short adjustment layer (画面效果), a look on the cut's transition (过渡). A person opens, changes and
undoes them like their own. Times given and returned are timeline seconds; what is stored runs on the clip's source.
"""
from __future__ import annotations

import math
import re
from functools import lru_cache
from itertools import islice
from pathlib import Path
from uuid import uuid4

from .effect_search import _bad, _easings, _preset, _range, _title, list_effects
from .mcp_bridge import BridgeError

EFFECT_WRITES = {"camera_move": "AI 运镜", "add_effect": "AI 加效果", "add_transition": "AI 加转场"}
EFFECT_READS = frozenset({"list_effects"})
EFFECT_TRACK = "AI 效果"
LANES = ("position_x", "position_y", "scale_x", "scale_y")
LANE_WORDS = {"position_x": "横向位置", "position_y": "纵向位置", "scale_x": "大小", "scale_y": "大小"}
MOST_ZOOM = 10.
SHORTEST_MS = 40                # a frame
SEAM_REACH_MS = 500
AGAIN_MS = 300                  # the same effect this close to another one counts as the same moment
COVERS, LARGE = .7, .3          # of the frame: a picture that hides the one below it; one that is not a sticker
GRID = 20
SETTLES = "sine-inout"          # the way back when the way there shoots over: it must stop at the resting place
CLOSE = .002                    # two framings this near are the same one
EDGE = 1e-4                     # of the frame's height: a tenth of a pixel in a 1080p film
SOFTEST = 64.                   # pixels: the most the edge of a mask is ever softened (object_masks.style_alpha)
AREA = 160, 90                  # the raster two regions are compared on
REGION = ("x", "y", "w", "h", "shape", "outside", "feather")


def _say(ms):
    """A time as the messages write it: 「4.25」."""
    return f"{ms / 1000:.3f}".rstrip("0").rstrip(".")


def _span(start_s, end_s):
    from .production_layers import _ms
    start, end = _ms(start_s, "start_s"), _ms(end_s, "end_s")
    if end - start < SHORTEST_MS:
        raise _bad("end_s 须大于 start_s，至少长 0.04 秒")
    return start, end


# ---------------------------------------------------------------- values

def _values(preset, params):
    """Every parameter of the preset, as the window stores them; a wrong one is refused with the right ones."""
    fields = {field.key: field for field in preset.parameters}
    listed = "；".join(f"{key}（{field.label}）{_range(field)}" for key, field in fields.items())
    if params is not None and not isinstance(params, dict):
        raise _bad(f"params 须是对象。{preset.id} 的参数：{listed}")
    for name, value in (params or {}).items():
        field = fields.get(name)
        if field is None:
            raise _bad(f"{preset.id}（{_title(preset)}）没有参数 {name}；可用的参数：{listed}")
        if field.control == "text":
            good = isinstance(value, str) and len(value) <= 64
        elif field.control == "color":
            good = isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value)
        else:
            good = (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and field.minimum <= value <= field.maximum)
        if not good:
            raise _bad(f"{name} 不能是 {value}；{preset.id} 的参数：{listed}")
    return {key: field.clean((params or {}).get(key, field.default)) for key, field in fields.items()}


def _curve(ease):
    """The stored curve of an easing's name, or of the four numbers of one's own."""
    from ..timeline import easing
    known = _easings()
    if isinstance(ease, str) and ease in known:
        return known[ease][2]
    low, high = easing.Y_LIMIT
    if isinstance(ease, (list, tuple)) and len(ease) == 4 and all(
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and (0 <= value <= 1 if index % 2 == 0 else low <= value <= high) for index, value in enumerate(ease)):
        return easing.bezier(*ease)
    raise _bad(f"ease 须是 {'、'.join(known)} 之一，或 [x1, y1, x2, y2]（x 在 0–1，y 在 {low:g}–{high:g}）")


def _region(project, region):
    """``(region, mask)``: the part of the frame an effect is for with nothing left out, and the mask that keeps it there."""
    from ..projects.caption_canvas import picture_size
    from ..timeline.object_masks import LEGACY_END, Key, ObjectMask, Shape
    from .production_layers import _number
    whole = {"shape": "ellipse", "outside": False, "feather": .3, **region} if isinstance(region, dict) else {}
    if set(whole) != set(REGION):
        wrong = "、".join(str(name) for name in whole if name not in REGION)
        raise _bad((f"region 没有 {wrong}；" if wrong else "") + 'region 须是 {"x", "y": 中心, "w", "h": 宽和高, "shape": "ellipse" 或 "rect", '
                   '"outside": true 是只盖圈外, "feather": 边缘多软}，位置和大小按整个画面的 0–1 写')
    if whole["shape"] not in ("ellipse", "rect"):
        raise _bad("region.shape 须是 ellipse（椭圆）或 rect（方形）")
    if not isinstance(whole["outside"], bool):
        raise _bad("region.outside 须是 true 或 false")
    whole.update({name: _number(whole[name], f"region.{name}", low, 1.) for name, low in
                  (("x", 0.), ("y", 0.), ("w", .01), ("h", .01), ("feather", 0.))})
    x, y, w, h = (whole[name] for name in "xywh")
    # A part of the region's own size: at the softest the middle of it is still covered, or a hidden face would show.
    width, height = picture_size(project) or (1920, 1080)
    softest = min(w * width, h * height) / 8
    feather = min(SOFTEST, whole["feather"] * softest)
    whole["feather"] = round(feather / softest, 4)
    box = Shape.box(whole["shape"], (x - w / 2, y - h / 2, x + w / 2, y + h / 2))
    return whole, ObjectMask(uuid4().hex, (Key(0, box),), use="adjust", feather=round(feather, 2), invert=whole["outside"],
                             start_ms=0, end_ms=LEGACY_END).to_dict()


def _area(masks):
    """Where in the frame an adjustment layer with these masks works, on a coarse raster."""
    import numpy as np

    from ..timeline.object_masks import ObjectMask
    found = [ObjectMask.from_dict(mask) for mask in masks or () if mask.get("use") == "adjust"]
    if not found:
        return np.ones(AREA[::-1], bool)
    return np.logical_or.reduce([(mask.alpha(mask.start_ms, AREA, styled=False) > 127) != mask.invert for mask in found])


def _same_place(one, other):
    """Two effects on these areas would pile up: they share more than half of the smaller one."""
    return (one & other).sum() > .5 * min(one.sum(), other.sum())


def effects_on(effects) -> list:
    """The effects a clip carries, as ``add_effect`` takes them."""
    from ..playback.video_effects_catalog import CATALOG
    from ..timeline.video_keyframes import FX
    listed = []
    for entry in effects.get(FX) or ():
        if isinstance(entry, dict):
            known = CATALOG.get(entry.get("id"))
            listed.append(dict(effect=entry.get("id", ""), name=_title(known) if known else "",
                               on=entry.get("enabled", True) is not False, params=entry.get("params") or {},
                               animated=sorted(entry.get("keyframes") or {})))
    return listed


def transitions_on(project) -> list:
    """The transitions on the cuts, as ``add_transition`` takes them, and the fades at single ends of clips, as
    ``set_fade`` does; a plain dissolve and a fade have no look."""
    from ..timeline.studio_transitions import KEY
    from .production_layers import _seconds
    listed = []
    for record in project.studio_state.get(KEY) or ():
        look = record.get("look") or {}
        listed.append(dict(transition_id=record.get("id", ""), track_id=record.get("track_id", ""),
                           media=record.get("media", ""), edge=record.get("edge", "seam"),
                           left_clip_id=record.get("left_clip_id", ""), right_clip_id=record.get("right_clip_id", ""),
                           start_s=_seconds(record.get("start_ms", 0)), end_s=_seconds(record.get("end_ms", 0)),
                           look=look.get("id", ""), name=_look_name(record), params=look.get("params") or {}))
    return sorted(listed, key=lambda row: row["start_s"])


# ---------------------------------------------------------------- the picture under the camera

def _generator(asset):
    return ((asset.video_metadata or {}).get("generator") or {}).get("kind", "")


def _layers(project, start, end):
    """``[(track, clip, asset)]``: the layers with something of their own to see in this time, the topmost first."""
    from ..projects.studio_project import asset_has_video
    from ..timeline.clip_matte import can_cut
    from ..timeline.object_masks import is_adjustment
    assets = {asset.asset_id: asset for asset in project.media_pool}
    return [(track, clip, asset) for track in sorted(project.video_tracks, key=lambda item: -item.z_index) if track.enabled
            for clip in track.clips if clip.enabled and clip.timeline_in_ms < end and start < clip.timeline_out_ms
            for asset in (assets.get(clip.asset_id),) if asset is not None and asset_has_video(asset)
            and can_cut(clip.effects) and not is_adjustment(clip, asset)]


@lru_cache(maxsize=128)
def _see_through(path, codec, _changed):
    """A picture with holes in it, or a film with an alpha channel."""
    from ..media.animated_gif import is_frame_image
    if is_frame_image(path):
        from PIL import Image, ImageStat
        with Image.open(path) as image:
            clear = "A" in image.getbands() or "transparency" in image.info
            return clear and ImageStat.Stat(image.convert("RGBA").getchannel("A")).mean[0] < 230
    if Path(path).suffix.lower() not in (".mov", ".mkv", ".avi", ".webm") or codec in ("h264", "hevc", "av1", "vp8", "vp9"):
        return False
    from ..timeline.cut_compile import probe
    return (probe(path) or {}).get("alpha") == "yes"


def _hides(shot, asset):
    """Nothing of what is below shows through the picture itself. Its opacity is that of its middle: it may fade in."""
    from ..playback import layer_crop
    from ..timeline import clip_matte
    effects, crop = shot.clip.effects or {}, layer_crop.of(shot.clip.effects)
    if (shot.pose((shot.clip.timeline_in_ms + shot.clip.timeline_out_ms) / 2)["opacity"] < .99
            or (effects.get("blendMode") or "normal") != "normal" or (effects.get("chromaKey") or {}).get("enabled")
            or clip_matte.any_in(effects) or crop and crop.shaped
            or any(mask.get("use") == "cutout" for mask in effects.get("object_masks") or ())):
        return False
    if _generator(asset):
        return True
    try:
        path = Path(asset.canonical_source)
        return not _see_through(str(path), (asset.video_metadata or {}).get("codec", ""), path.stat().st_mtime_ns)
    except (OSError, ValueError):       # nothing is drawn for a file that is gone or cannot be read
        return False


def _seen(project, ms):
    """``(track, clip)`` of the picture people see at a time: the topmost one that hides what is below it, else the main
    track's, else the largest. None when there is only a small one, or none. Stickers, titles and a picture in the
    corner hide nothing."""
    from ..timeline import layer3d
    from ..timeline.studio_media_pool import primary_video_track_id
    main, largest, found = primary_video_track_id(project), LARGE, None
    for track, clip, asset in _layers(project, ms, ms + 1):
        if track.id == main:
            return track, clip
        if _generator(asset) in ("text", "shape", "paint") or layer3d.enabled(clip.effects):
            continue
        shot = _Shot(project, track, clip)
        share = shot.share(ms)
        if share >= COVERS and _hides(shot, asset):
            return track, clip
        if share > largest:
            largest, found = share, (track, clip)
    return found


def _one_picture(left, right):
    """The next clip shows the recording running on, framed the same: a razor cut nobody can see."""
    from ..playback import layer_crop
    from ..timeline.edit_ledger import SLACK_MS
    return (left.timeline_out_ms == right.timeline_in_ms and left.asset_id == right.asset_id
            and left.playback_rate == right.playback_rate and abs(right.source_in_ms - left.source_out_ms) <= SLACK_MS
            and left.transform == right.transform and left.effects.get(layer_crop.KEY) == right.effects.get(layer_crop.KEY))


def _in_order(track):
    return sorted((clip for clip in track.clips if clip.enabled), key=lambda clip: clip.timeline_in_ms)


class _Shot:
    """One uncut picture, a clip with whatever a razor cut off it, placed as the painters place it."""

    def __init__(self, project, track, clip):
        from ..playback import layer_crop
        from ..timeline import parenting
        from ..timeline.video_keyframes import MOTION
        clips = _in_order(track)
        first = last = next(index for index, item in enumerate(clips) if item.id == clip.id)
        while first and _one_picture(clips[first - 1], clips[first]):
            first -= 1
        while last + 1 < len(clips) and _one_picture(clips[last], clips[last + 1]):
            last += 1
        self.track, self.clip, self.pieces = track, clip, clips[first:last + 1]
        self.start_ms, self.stop_ms = self.pieces[0].timeline_in_ms, self.pieces[-1].timeline_out_ms
        self.after = next((item for item in clips[last + 1:last + 2] if item.timeline_in_ms == self.stop_ms), None)
        self.lanes = {piece.id: dict(piece.effects.get(MOTION) or {}) for piece in self.pieces}
        self.rest = {lane: getattr(clip.transform, lane) for lane in LANES}
        meta = next((asset.video_metadata for asset in project.media_pool if asset.asset_id == clip.asset_id), None) or {}
        self.size = [float(meta.get("width") or 0), float(meta.get("height") or 0)]
        if int(meta.get("rotation") or 0) % 180:
            self.size.reverse()
        crop = layer_crop.of(clip.effects)
        self.seen = (crop.left, crop.top, crop.right, crop.bottom) if crop else (0., 0., 1., 1.)
        self.aspect = parenting.canvas_aspect(project)
        self.rig = parenting.Family.of(project).rig(clip.effects.get(parenting.KEY))

    def at(self, ms):
        return next((piece for piece in self.pieces if ms < piece.timeline_out_ms), self.pieces[-1])

    @staticmethod
    def source(piece, ms):
        return round(piece.source_in_ms + (ms - piece.timeline_in_ms) * piece.playback_rate)

    @staticmethod
    def timeline(piece, source_ms):
        return piece.timeline_in_ms + (source_ms - piece.source_in_ms) / piece.playback_rate

    def pose(self, ms, lanes=None, modifiers=False):
        """The clip's transform at a time, with ``lanes`` (by piece) instead of the keyframes it has."""
        from ..timeline.video_keyframes import MOTION, sampled_transform
        piece = self.at(ms)
        keyed = (lanes or {}).get(piece.id, self.lanes[piece.id])
        source_ms = piece.source_in_ms + (ms - piece.timeline_in_ms) * piece.playback_rate
        return sampled_transform(dict(vars(piece.transform)), {**piece.effects, MOTION: keyed}, source_ms, modifiers=modifiers)

    def carried(self, ms):
        from ..timeline import parenting
        return parenting.carry(self.rig, ms, self.aspect)

    def matrix(self, ms, pose):
        """The picture's unit square -> canvas units (the canvas is ``aspect`` wide and 1 high)."""
        from ..timeline.layer_placement import placement, then
        return then(placement(self.aspect, pose, self.clip.effects, *self.size), self.carried(ms))

    def resting(self, ms):
        return dict(self.pose(ms), **self.rest)

    def framed(self, ms, zoom, focus, centre):
        """The four lanes that show the picture ``zoom`` times its resting size with ``focus`` (a point of the frame
        at rest) where it was, or in the middle."""
        from ..timeline.layer_placement import inverse, placement, point
        rest, (x, y) = self.resting(ms), focus
        spot = point(inverse(self.matrix(ms, rest)), x * self.aspect, y)
        seat = point(inverse(self.carried(ms)), *((self.aspect / 2, .5) if centre else (x * self.aspect, y)))
        scale = {name: self.rest[name] * zoom for name in ("scale_x", "scale_y")}
        off = point(placement(self.aspect, dict(rest, position_x=0., position_y=0., **scale), self.clip.effects,
                              *self.size), *spot)
        return dict(position_x=(seat[0] - off[0]) / self.aspect, position_y=seat[1] - off[1], **scale)

    def open_sides(self, ms, pose):
        """The sides of the frame where the background shows beside the picture."""
        from ..timeline.layer_placement import inverse, point
        matrix = self.matrix(ms, pose)
        back, (a, b, c, d) = inverse(matrix), matrix[:4]
        wide, high = EDGE / math.hypot(a, b), EDGE / math.hypot(c, d)       # as parts of the picture
        across, down = zip(*(point(back, x, y) for x in (0., self.aspect) for y in (0., 1.)))
        left, top, right, bottom = self.seen
        return {("左边" if x < 0 else "右边") if abs(x) >= abs(y) else ("上边" if y < 0 else "下边")
                for outside, x, y in ((min(across) < left - wide, -a, -b), (max(across) > right + wide, a, b),
                                      (min(down) < top - high, -c, -d), (max(down) > bottom + high, c, d)) if outside}

    def share(self, ms):
        """How much of the frame the picture takes, 0–1."""
        from ..timeline.layer_placement import inverse, point
        back, (left, top, right, bottom) = inverse(self.matrix(ms, self.pose(ms, modifiers=True))), self.seen
        spots = [point(back, self.aspect * (x + .5) / GRID, (y + .5) / GRID) for x in range(GRID) for y in range(GRID)]
        return sum(left <= x <= right and top <= y <= bottom for x, y in spots) / len(spots)

    def sides_during(self, moments, lanes=None):
        """The sides that are open at any time between the first and the last of ``moments``."""
        return set().union(*(self.open_sides(ms, self.pose(ms, lanes, modifiers=True))
                             for first, last in zip(moments, moments[1:])
                             for ms in (first + (last - first) * step / 96 for step in range(97))))

    def visible(self, ms, pose):
        """What of the frame at rest is seen with this pose: [left, top, right, bottom], 0–1."""
        from ..timeline.layer_placement import inverse, point
        back, rest = inverse(self.matrix(ms, pose)), self.matrix(ms, self.resting(ms))
        across, down = zip(*(point(back, x, y) for x in (0., self.aspect) for y in (0., 1.)))
        left, top, right, bottom = self.seen
        corners = [point(rest, x, y) for x in (max(min(across), left), min(max(across), right))
                   for y in (max(min(down), top), min(max(down), bottom))]
        xs, ys = [x / self.aspect for x, _y in corners], [y for _x, y in corners]
        return [round(value, 4) for value in (min(xs), min(ys), max(xs), max(ys))]

    def with_keys(self, start, stop, keys, final):
        """``{piece id: lanes}``: the shot's keyframes with ``keys`` ({lane: [[ms, value, curve]]}) from start to stop.

        A move that does not come back goes on through the pieces after it, up to the first that shows its end
        already or the end of the shot."""
        result = {}
        for piece in self.pieces:
            if piece.timeline_out_ms <= start:
                continue
            if piece.timeline_in_ms >= stop:
                shown = self.pose(piece.timeline_in_ms)
                if all(abs(shown[lane] - final[lane]) < CLOSE for lane in LANES):
                    break
            lanes = result[piece.id] = dict(self.lanes[piece.id])
            for lane, points in keys.items():
                new = [[self.source(piece, ms), value, curve] for ms, value, curve in points]
                old = lanes.get(lane) or ()
                # Something that starts where this one ends keeps the key it leaves from, and so its curve.
                new[-1] = next((key for key in old if key[0] == new[-1][0] and abs(key[1] - new[-1][1]) < CLOSE), new[-1])
                lanes[lane] = [*(key for key in old if key[0] < new[0][0]), *new, *(key for key in old if key[0] > new[-1][0])]
        return result


class _Move:
    """One camera move on a shot: there, a hold that may drift on, and perhaps back to the resting place."""

    def __init__(self, shot, start, end, hold, back, focus, centre, drift, curve):
        from ..timeline import easing
        self.shot, self.start, self.end, self.hold, self.back = shot, start, end, hold, back
        self.focus, self.centre, self.drift, self.curve = focus, centre, drift, curve
        self.stop, self.now = end + hold + back, {lane: shot.pose(start)[lane] for lane in LANES}
        shoots_over = any(not -1e-6 <= value <= 1 + 1e-6 for _at, value in easing.sample_points(curve))
        self.homeward = _curve(SETTLES) if shoots_over else curve

    def frames(self, zoom):
        """``(time, framing, the curve that leaves it)`` of each key."""
        there, tight = self.end, self.end + self.hold
        made = [(self.start, self.now, self.curve), (there, self._framed(there, zoom), "linear")]
        if self.hold:
            made.append((tight, self._framed(tight, zoom + self.drift), "linear"))
        if self.back:
            made[-1] = (*made[-1][:2], self.homeward)
            made.append((self.stop, self.shot.rest, "linear"))
        return made

    def _framed(self, ms, zoom):
        return self.shot.framed(ms, zoom, self.focus, self.centre)

    def lanes(self, zoom):
        """The shot's keyframes with this move in them. Only what moves, or has keyframes already, gets keys: the
        other values stay plain numbers in the panel."""
        made, pieces = self.frames(zoom), self.shot.lanes.values()
        keys = {lane: [[ms, round(pose[lane], 6), leaving] for ms, pose, leaving in made] for lane in LANES
                if any(lanes.get(lane) for lanes in pieces)
                or any(abs(pose[lane] - self.now[lane]) > 1e-6 for _ms, pose, _leaving in made)}
        return self.shot.with_keys(self.start, self.stop, keys, made[-1][1])

    def checked(self, zoom):
        """``lanes``, or why this move cannot be made."""
        made = self.frames(zoom)
        if all(abs(pose[lane] - self.now[lane]) < 1e-4 for _ms, pose, _leaving in made for lane in LANES):
            raise _bad("画面在这段时间里不会动：它已经是这个倍数和位置")
        self._in_reach(made)
        self._covered(zoom, [ms for ms, _pose, _leaving in made])
        lanes = self.lanes(zoom)
        self._joins(lanes, made[-1][1])
        return lanes

    @staticmethod
    def _in_reach(made):
        """The panel and the painters take positions and sizes only in their ranges."""
        from ..timeline.video_keyframes import FIELD_BY_KEY
        for _ms, pose, _leaving in made:
            for lane in LANES:
                field = FIELD_BY_KEY[lane]
                if not field.minimum <= pose[lane] <= field.maximum:
                    raise _bad(f"这样{LANE_WORDS[lane]}要到 {pose[lane]:.2f}，超出 {_range(field)}；请把 zoom 改小")

    def _covered(self, zoom, moments):
        """Refuse a move that lets the background in at a side the picture covered, with the zoom that would not."""
        shot = self.shot
        free = shot.open_sides(self.start, shot.resting(self.start)) | shot.sides_during(moments)

        def opened(amount):
            return shot.sides_during(moments, self.lanes(amount)) - free
        sides = opened(zoom)
        if not sides:
            return
        said, high = f"画面{'、'.join(sorted(sides))}会露出背景。", zoom
        while high < 1000 and opened(high):
            high *= 2
        if high >= 1000:
            raise BridgeError("edge_shown", said + "加大 zoom 也没有用：这条缓动会冲过头，换成 expo-out、quart-out 或 sine-inout")
        low = zoom
        for _ in range(24):
            middle = (low + high) / 2
            low, high = (middle, high) if opened(middle) else (low, middle)
        least = math.ceil(high * 100 - 1e-4) / 100
        raise BridgeError("edge_shown", said + f"这样取景至少要 {least:g} 倍"
                          + (f"，超过了上限 {MOST_ZOOM:g} 倍" if least > MOST_ZOOM else "")
                          + "；或把 x、y 往画面里面移，或用 centre=false 停在原位放大")

    def _joins(self, lanes, final):
        """Refuse to end anywhere but where the next move starts: the picture would slide there all the time between."""
        shot = self.shot
        for piece in shot.pieces:
            for lane in LANES:
                ends = shot.source(piece, self.stop)
                following = next((key for key in lanes.get(piece.id, {}).get(lane, ()) if key[0] > ends), None)
                if following and abs(following[1] - final[lane]) > CLOSE:
                    value = (f"{following[1] / shot.rest[lane]:.3g} 倍" if lane.startswith("scale")
                             else f"{LANE_WORDS[lane]} {following[1]:.3g}")
                    raise BridgeError("refused", f"和 {_say(shot.timeline(piece, following[0]))} 秒的下一个运镜接不上：那里从 {value} 开始。"
                                                 "给 back_s 让画面先回到原位，或先撤掉后面那一个再重排")


# ---------------------------------------------------------------- writing

class EffectSteps:
    """Mixed into production_layers._Run: one method per writing tool.

    ``self.mine`` holds what this run's own steps wrote ({(clip id, lane): (keys, lane)}, {transition id: values}):
    the table of the AI's edits gets it only when the whole plan is done."""

    # ---- the camera
    def camera_move(self, start_s, end_s, zoom, x=.5, y=.5, ease="expo-out", centre=False, drift=0., back_s=None,
                    hold_s=0., clip_id="", asked=False):
        from ..timeline import edit_ledger
        from ..timeline.studio_media_pool import set_clip_effect_keys
        from ..timeline.video_keyframes import MOTION
        from .production_layers import _number, _seconds
        start, end = _span(start_s, end_s)
        zoom, drift = _number(zoom, "zoom", .1, MOST_ZOOM), _number(drift, "drift", -1., 1.)
        focus, curve = (_number(x, "x", 0., 1.), _number(y, "y", 0., 1.)), _curve(ease)
        hold = round(_number(hold_s, "hold_s", 0., 3600.) * 1000)
        back = 0 if back_s is None else round(_number(back_s, "back_s", SHORTEST_MS / 1000, 3600.) * 1000)
        if drift and not hold:
            raise _bad("drift 是停留时继续慢慢推近的倍数，要同时给 hold_s")
        shot, stop = self._shot(clip_id, start), end + hold + back
        self._uncut(shot, start, stop)
        self._wanted("camera", start, asked)
        table = edit_ledger.read(self.project)
        self._rest(shot, table, start)
        if not asked:
            self._not_theirs(shot, table, start, stop)
        move = _Move(shot, start, end, hold, back, focus, centre, drift, curve)
        lanes = move.checked(zoom)
        was, visible = move.now["scale_x"] / shot.rest["scale_x"], shot.visible(end + hold, shot.pose(end + hold, lanes))

        def mutate(working):
            for piece_id, value in lanes.items():
                set_clip_effect_keys(working, shot.track.id, piece_id, {MOTION: value})
        self._graph(EFFECT_WRITES["camera_move"], mutate)
        for piece_id, value in lanes.items():
            for lane in LANES:
                ours, _last = self.mine.get((piece_id, lane), ([], None))
                had = shot.lanes[piece_id].get(lane) or ()
                self.mine[piece_id, lane] = [*ours, *(key for key in value.get(lane, ()) if key not in had)], value.get(lane)
        told = ("移到画面" + _place(focus) if abs(zoom - was) < .005 else
                f"{'推近' if zoom > was else '拉远'}到 {zoom:g} 倍")
        self.told.update(what=told, about="camera", span=(start, stop))
        later = None if clip_id else _seen(self.project, end - 1)
        notes = [] if later is None or later[0].id == shot.track.id else [
            f"{_say(end)} 秒之前画面就被「{later[0].name}」盖住了，后面的动作看不到"]
        notes += self._left_behind(shot, start, stop if back else shot.stop_ms)
        return dict(track_id=shot.track.id, track=shot.track.name, clip_id=next(iter(lanes)), clip_ids=list(lanes),
                    start_s=_seconds(start), end_s=_seconds(stop), zoom=zoom, visible=visible,
                    **({"note": "；".join(notes)} if notes else {}))

    def _left_behind(self, shot, start, stop) -> list:
        """An effect on one part of the frame stays there while the picture moves under it: a name it hid comes out."""
        from ..timeline.object_masks import EFFECT_KEY, is_adjustment
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        found = [(clip, assets.get(clip.asset_id)) for track in self.project.video_tracks
                 if track.enabled and track.z_index > shot.track.z_index for clip in track.clips
                 if clip.enabled and clip.timeline_in_ms < stop and clip.timeline_out_ms > start
                 and (clip.effects or {}).get(EFFECT_KEY) and is_adjustment(clip, assets.get(clip.asset_id))]
        if not found:
            return []
        first = max(start, min(clip.timeline_in_ms for clip, _asset in found))
        last = min(stop, max(clip.timeline_out_ms for clip, _asset in found))
        names = "、".join(dict.fromkeys(row["name"] or row["effect"] for clip, _asset in found for row in effects_on(clip.effects)))
        return [f"{_say(first)}–{_say(last)} 秒有只盖一块地方的效果{f'（{names}）' if names else ''}，它不跟着镜头走，"
                "镜头动了以后盖的不是原来那里：看一眼那几秒，必要时拿掉它、按新的位置重放"]

    def _shot(self, clip_id, start):
        """The picture to move: the named clip, or the one people see at this time."""
        from ..projects.studio_project import asset_has_video
        from ..timeline import layer3d
        from ..timeline.object_masks import is_adjustment
        if clip_id:
            track, clip = self._clip("", clip_id)
            if not clip.enabled:
                raise BridgeError("refused", "这个片段停用了，看不到")
        else:
            found = _seen(self.project, start)
            if found is None:
                small = "、".join(asset.display_name for _track, _clip, asset in _layers(self.project, start, start + 1)[:4])
                raise _bad(f"{_say(start)} 秒没有画面可以移动" + (f"，那里只有小图或文字：{small}。要动它就给 clip_id" if small else ""))
            track, clip = self._clip(found[0].id, found[1].id)
        asset = next((item for item in self.project.media_pool if item.asset_id == clip.asset_id), None)
        if asset is not None and not asset_has_video(asset):
            raise BridgeError("refused", "这个片段只有声音，没有画面")
        if not clip_id and _generator(asset) == "matte":
            raise BridgeError("refused", f"{_say(start)} 秒的画面被「{track.name}」上的纯色盖住了，没有东西可以推近；要动下面的画面就给 clip_id")
        if is_adjustment(clip, asset):              # zoomed only as long as it lasts, then the picture jumps back
            raise BridgeError("refused", "这是调整图层，不是画面；不给 clip_id，就推看到的画面")
        if layer3d.enabled(clip.effects):
            raise BridgeError("refused", "这个片段是 3D 图层，camera_move 不能推它；请用户在 3D 面板里改")
        shot = _Shot(self.project, track, clip)
        if not shot.start_ms <= start < shot.stop_ms:
            raise _bad(f"start_s 不在这个片段里（{_say(shot.start_ms)}–{_say(shot.stop_ms)} 秒）")
        return shot

    def _uncut(self, shot, start, stop):
        """Refuse a move that runs over the end of the shot: the next picture would start in the middle of it."""
        cut = shot.stop_ms
        if stop <= cut:
            return
        if shot.after is None:
            raise BridgeError("cut_inside", f"画面到 {_say(cut)} 秒就没有了，从 {_say(start)} 秒开始最多 {_say(cut - start)} 秒"
                                            "（包括 hold_s 和 back_s）")
        following = _Shot(self.project, shot.track, shot.after)
        raise BridgeError("cut_inside", f"{_say(cut)} 秒有剪接点，运镜不能跨过去。剪接点之前最多 {_say(cut - start)} 秒"
                                        f"（{_say(start)}–{_say(cut)} 秒，包括 hold_s 和 back_s）；剪接点之后从 {_say(cut)} 秒起最多 "
                                        f"{_say(following.stop_ms - cut)} 秒")

    def _ai_keys(self, table, clip_id, lane):
        """The keys the AI's tools gave a clip's lane, and those of them it should still have."""
        from ..timeline import edit_ledger
        from ..timeline.studio_edit_sequence import sequence_of
        name, lineage = f"kf.{lane}", sequence_of(self.project).segment_lineage
        keys, last = edit_ledger.lane_keys(table, lineage, clip_id, lane)
        more, latest = self.mine.get((clip_id, lane), ((), None))
        if not keys and not more:           # placed with its keyframes by a cut sheet: the table has only their digest
            from ..timeline.video_keyframes import MOTION
            from .production_layers import _find
            points = (_find(self.project, clip_id)[1].effects.get(MOTION) or {}).get(lane)
            if points and edit_ledger.written(table, lineage, clip_id).get(name) == edit_ledger.sealed(points):
                keys = points
        return [*keys, *more], last if latest is None else latest

    def _rest(self, shot, table, start):
        """A lane that a person keyed at one value all along rests there, not at the number under the keyframes."""
        piece = shot.at(start)
        for lane in LANES:
            points = shot.lanes[piece.id].get(lane)
            if points:
                ours, _last = self._ai_keys(table, piece.id, lane)
                values = {key[1] for key in points if key not in ours}
                if len(values) == 1:
                    shot.rest[lane] = values.pop()

    def _not_theirs(self, shot, table, start, stop):
        """Refuse when a person's keyframes move the picture in this span, or the AI's were taken out by hand."""
        theirs = {}
        for piece in shot.pieces:
            if piece.timeline_out_ms <= start or piece.timeline_in_ms >= stop:
                continue
            low, high = (shot.source(piece, ms) for ms in (max(start, piece.timeline_in_ms), min(stop, piece.timeline_out_ms)))
            for lane in LANES:
                points = shot.lanes[piece.id].get(lane) or []
                ours, last = self._ai_keys(table, piece.id, lane)
                here = [key for key in points if low < key[0] < high]
                here += [key for left, right in zip(points, points[1:]) if left[1] != right[1] and left[0] < high and right[0] > low
                         for key in (left, right)]
                for key in here:
                    if key not in ours:
                        theirs[round(shot.timeline(piece, key[0])), LANE_WORDS[lane]] = key[1]
                if not theirs and any(low < key[0] <= high and key not in points for key in last or ()):
                    raise BridgeError("not_wanted", f"用户改过或删掉了 {_say(start)}–{_say(stop)} 秒原来的运镜，不要自己加回来；"
                                                    "用户点名要才加（asked=true）")
        if theirs:
            listed = "；".join(f"{_say(ms)} 秒{word} {value:.3g}" for (ms, word), value in sorted(theirs.items())[:6])
            raise BridgeError("not_wanted", f"这段时间有用户自己的运镜，不要替换：{listed}。避开它，用户点名要才改（asked=true）")

    # ---- effects
    def add_effect(self, effect, start_s, end_s, params=None, fade_in_s=0., fade_out_s=0., clip_id="", region=None,
                   asked=False):
        from ..timeline.object_masks import EFFECT_KEY
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from ..timeline.video_keyframes import FX
        from .production_layers import _ms, _seconds
        preset = _preset(effect, "effect")
        (start, end), notes = _span(start_s, end_s), []
        if region is not None and clip_id:
            raise _bad("region 只能在不给 clip_id 时用：它盖的是整个画面里的一块地方")
        region, mask = (None, None) if region is None else _region(self.project, region)
        if not clip_id:
            film = timeline_duration_ms(self.project)
            if start > film - SHORTEST_MS:
                raise _bad(f"start_s 不在片子里（0–{_say(film)} 秒）。剪掉过内容的话，后面的时间都提前了，请重新读时间")
            if end > film:
                end = film
                notes.append(f"片子到 {_say(film)} 秒就结束，效果只到那里")
            if not _layers(self.project, start, end):
                notes.append("这段时间没有画面，效果看不到")
        values, fade_in, fade_out = _values(preset, params), _ms(fade_in_s, "fade_in_s"), _ms(fade_out_s, "fade_out_s")
        if fade_in + fade_out > end - start:
            raise _bad(f"淡入加淡出不能长过效果本身（{_say(end - start)} 秒）")
        entry = dict(id=preset.id, params=values, keyframes={}, instance=uuid4().hex)
        if clip_id:
            track, clip = self._clip("", clip_id)
            if not clip.enabled:
                raise BridgeError("refused", "这个片段停用了，看不到")
            if not clip.timeline_in_ms <= start < end <= clip.timeline_out_ms:
                raise _bad(f"这个片段在 {_say(clip.timeline_in_ms)}–{_say(clip.timeline_out_ms)} 秒，效果要在这段时间里")
            entry.update(start_ms=_Shot.source(clip, start), end_ms=_Shot.source(clip, end))
            if "speed" in values and clip.timeline_out_ms - clip.timeline_in_ms > 1.5 * (end - start):
                notes.append("这个效果的动作按整个片段的长度走，这么短的一段里几乎看不出来：不给 clip_id 就只按这一段走")
        self._wanted(f"effect:{preset.id}", start, asked)
        if not asked:
            self._not_twice(preset, start, end, clip_id, _area([mask] if mask else None))
        if not clip_id:
            track, clip = self._effect_layer(start, end)
        if fade_in or fade_out:
            full = values["mix"]
            keys = {**({start: 0., start + fade_in: full} if fade_in else {}),
                    **({end - fade_out: full, end: 0.} if fade_out else {})}
            entry["source_keys"] = {"mix": [[_Shot.source(clip, ms), value, "linear"] for ms, value in sorted(keys.items())]}
        layer = {} if clip_id else {"fxLayer": "adjustment", **({EFFECT_KEY: [mask]} if mask else {})}
        self._effects(EFFECT_WRITES["add_effect"], track, clip, {**layer, FX: [*(clip.effects.get(FX) or ()), entry]})
        where = "" if region is None else "，只盖" + (
            ("圈外" if region["shape"] == "ellipse" else "框外") if region["outside"] else _place((region["x"], region["y"])) + "一块")
        self.told.update(what=f"{_title(preset)} {_say(end - start)} 秒{where}", about=f"effect:{preset.id}", span=(start, end))
        return dict(track_id=track.id, clip_id=clip.id, effect=preset.id, start_s=_seconds(start), end_s=_seconds(end),
                    params=values, **({"region": region} if region else {}), **({"note": "；".join(notes)} if notes else {}))

    def _not_twice(self, preset, start, end, clip_id, area):
        """Refuse an effect the picture has at this moment and in this area already: two of them multiply."""
        from ..timeline.object_masks import EFFECT_KEY, is_adjustment
        from ..timeline.video_keyframes import FX
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        for clip in (clip for track in self.project.video_tracks if track.enabled for clip in track.clips if clip.enabled):
            for entry in clip.effects.get(FX) or ():
                if entry.get("id") != preset.id or entry.get("enabled", True) is False:
                    continue
                first = max(clip.timeline_in_ms, round(_Shot.timeline(clip, entry.get("start_ms", clip.source_in_ms))))
                last = min(clip.timeline_out_ms, round(_Shot.timeline(clip, entry.get("end_ms", clip.source_out_ms))))
                if first - end >= AGAIN_MS or start - last >= AGAIN_MS or first >= last:
                    continue
                adjusts = is_adjustment(clip, assets.get(clip.asset_id))
                if adjusts and not _same_place(area, _area(clip.effects.get(EFFECT_KEY))):
                    continue
                if clip.id != clip_id and not adjusts:
                    seen = None if clip_id else _seen(self.project, min(max(start, first), last - 1))
                    if seen is None or seen[1].id != clip.id:
                        continue
                raise BridgeError("already_there", self._whose(clip, entry, _title(preset), first, last))

    def _whose(self, clip, entry, title, first, last):
        """Who put this effect there, and what to do about it."""
        from ..timeline import edit_ledger
        from ..timeline.studio_edit_sequence import sequence_of
        there, name = f"在 {_say(first)}–{_say(last)} 秒加了{title}", f"fx.{entry.get('instance')}"
        for number, done in enumerate(self.done, 1):
            if (done.get("clip_id"), done.get("effect")) == (clip.id, entry["id"]) and abs(done["start_s"] * 1000 - first) < 2:
                return f"第 {number} 步已经{there}，两个会叠在一起；只留一个，用户点名要叠才用 asked=true"
        table, lineage = edit_ledger.read(self.project), sequence_of(self.project).segment_lineage
        if name not in edit_ledger.written(table, lineage, clip.id):
            return f"用户自己已经{there}，留着它；用户点名要再加一个才用 asked=true"
        ours = next((change["id"] for change in reversed(table["changes"]) if change["state"] == "on" for part in change["parts"]
                     if part["field"] in ("", name) and edit_ledger.carries(part, lineage, clip.id)), "")
        hand = next((row["hand"] for row in edit_ledger.rows(self.project) if row["id"] == ours), "")
        return f"{ours or '你'} 已经{there}，" + (
            f"用户后来改过：{hand}。留着它；用户点名要再加一个才用 asked=true" if hand else
            "再加一个会叠在一起。要换就先用 withdraw_edits 撤掉它；用户点名要叠才用 asked=true")

    def _effect_layer(self, start, end):
        """A new adjustment layer from ``start`` to ``end`` above every picture of that time: on a track the AI's
        effects already have, when it is free there and nothing is above it, else on a new one at the top."""
        from ..timeline.media_generators import GeneratorSpec
        from ..timeline.studio_clip_edit import video_track_locked
        from ..timeline.studio_media_pool import add_video_clip, create_video_track, primary_video_track_id
        from .production_layers import _find
        project, main, made = self.project, primary_video_track_id(self.project), []
        if all(track.id != main for track in project.video_tracks):
            raise BridgeError("refused", "片子里还没有画面，加不了效果")

        def busy(track):
            return any(clip.timeline_in_ms < end and start < clip.timeline_out_ms for clip in track.clips)
        highest = max((track.z_index for track in project.video_tracks if busy(track)), default=-1)
        lane = next((track.id for track in project.video_tracks if track.name == EFFECT_TRACK and track.enabled and track.id != main
                     and track.z_index > highest and not video_track_locked(project, track)), None)

        def mutate(working):
            track = next((item for item in working.video_tracks if item.id == lane), None)
            if track is None:
                top = 1 + max(item.z_index for item in working.video_tracks)
                track = create_video_track(working, EFFECT_TRACK)
                track.z_index = top
            asset = GeneratorSpec("adjustment", width=int(project.media.width or 1920), height=int(project.media.height or 1080),
                                  duration_ms=end - start).asset(self.beside())
            working.media_pool.append(asset)
            made.append(add_video_clip(working, track.id, asset.asset_id, timeline_in_ms=start, audio_enabled=False).id)
        self._graph(EFFECT_WRITES["add_effect"], mutate)
        return _find(project, made[-1])

    # ---- transitions
    def add_transition(self, at_s, look, duration_s=.5, params=None, track_id="", asked=False):
        from ..timeline.studio_transitions import KEY, set_transition
        from .production_layers import _ms, _number, _seconds
        preset = _preset(look, "transition")
        values, at = _values(preset, params), _ms(at_s, "at_s")
        duration = round(_number(duration_s, "duration_s", SHORTEST_MS / 1000, 10.) * 1000)
        track, left, right = self._seam(track_id, at)
        seam = left.timeline_out_ms
        self._wanted(f"transition:{preset.id}", seam, asked)

        def there():
            return next((row for row in self.project.studio_state.get(KEY) or () if row.get("media") == "video"
                         and row.get("edge") == "seam" and row.get("track_id") == track.id
                         and row.get("left_clip_id") == left.id and row.get("right_clip_id") == right.id), None)
        before = there()
        if before and not asked and not self._ai_transition(before):
            raise BridgeError("not_wanted", f"{_say(seam)} 秒的剪接点已经有用户自己的转场：{_look_name(before)} "
                                            f"{_say(before['duration_ms'])} 秒。不要换掉它；用户点名要才换（asked=true）")
        notices = []

        def mutate(working):
            record = set_transition(working, "video", track.id, left.id, right.id, "seam", duration, notices=notices)
            record["look"] = dict(id=preset.id, params=values, keyframes={})
        self._graph(EFFECT_WRITES["add_transition"], mutate)
        record = there()
        self.mine[record["id"]] = {"look": record["look"], "duration": record["duration_ms"]}
        length = record["duration_ms"]
        self.told.update(what=f"转场：{_title(preset)} {_say(length)} 秒", about=f"transition:{preset.id}",
                         span=(record["start_ms"], record["end_ms"]))
        return dict(track_id=track.id, track=track.name, transition_id=record["id"], look=preset.id, at_s=_seconds(seam),
                    duration_s=_seconds(length), params=values, **({"note": notices[0]} if notices else {}))

    def _seam(self, track_id, at):
        """(track, left clip, right clip) of the cut nearest to a time, where the picture people see really changes."""
        from ..timeline.studio_clip_edit import video_track_locked
        project = self.project
        tracks = [item for item in project.video_tracks if (item.id == str(track_id) if track_id else item.enabled)]
        if track_id and not tracks:
            raise BridgeError("not_found", f"找不到轨道 {track_id}；请先用 inspect_timeline_layers 读取当前图层")
        if track_id and not tracks[0].enabled:
            raise BridgeError("locked", "轨道已锁定或停用，请先在 Studio 里打开")
        pictures = {clip.id for _track, clip, _asset in _layers(project, 0, math.inf)}
        seams = sorted(((track, left, right) for track in tracks for clips in (_in_order(track),)
                        for left, right in zip(clips, clips[1:])
                        if left.timeline_out_ms == right.timeline_in_ms and {left.id, right.id} <= pictures),
                       key=lambda seam: abs(seam[2].timeline_in_ms - at))

        def shows(seam):
            cut = seam[2].timeline_in_ms
            return bool(track_id) or [found and found[1].id for found in (_seen(project, cut - 1), _seen(project, cut))] == [
                seam[1].id, seam[2].id]
        near = [seam for seam in seams if abs(seam[2].timeline_in_ms - at) <= SEAM_REACH_MS]
        cuts = [seam for seam in near if not _one_picture(*seam[1:])]
        found = next(filter(shows, cuts), None)
        changes = None if found else self._changes_scene(at)         # a film that was cut before it came here
        if changes:
            found = next((seam for seam in near if abs(seam[2].timeline_in_ms - changes[1]) <= 34), None)
        if found:
            if video_track_locked(project, found[0]):
                raise BridgeError("locked", f"轨道「{found[0].name}」已锁定，请先在 Studio 里解锁")
            return found
        others = islice((seam for seam in seams if not _one_picture(*seam[1:]) and shows(seam)), 4)
        listed = "、".join(f"{_say(seam[2].timeline_in_ms)} 秒" for seam in others)
        listed = f"；最近的剪接点在 {listed}" if listed else "；没有别的剪接点"
        if cuts:
            track, _left, right = cuts[0]
            over = _seen(project, right.timeline_in_ms) or _seen(project, right.timeline_in_ms - 1)
            raise BridgeError("refused", f"{_say(right.timeline_in_ms)} 秒的剪接点在「{track.name}」上，那时看到的不是它"
                              + (f"，是「{over[0].name}」" if over and over[0].id != track.id else "") + f"，加了转场也看不到{listed}")
        if changes:
            clip, cut = changes
            raise BridgeError("refused", f"这段录像自己在 {_say(cut)} 秒换了画面，但那里还没有切开；先 split_clip（clip_id={clip.id}，"
                                         f"at_s={cut / 1000:.3f}），再加转场")
        if near:
            raise BridgeError("refused", f"{_say(near[0][2].timeline_in_ms)} 秒那里只是把同一段画面切开了，画面没有变，不需要转场{listed}")
        raise _bad(f"{_say(at)} 秒附近没有剪接点{listed}")

    def _changes_scene(self, at):
        """``(clip, ms)`` where the recording people see at a time changes to another scene of its own, else None."""
        from ..media.shot_detection import change_near
        seen = _seen(self.project, at)
        asset = next((item for item in self.project.media_pool if seen and item.asset_id == seen[1].asset_id), None)
        if asset is None or _generator(asset) or not seen[1].playback_rate or seen[1].playback_rate < 0:
            return None
        clip, rate = seen[1], seen[1].playback_rate
        there = change_near(asset.canonical_source, (clip.source_in_ms + (at - clip.timeline_in_ms) * rate) / 1000,
                            reach_s=SEAM_REACH_MS / 1000 * rate)
        if there is None:
            return None
        cut = clip.timeline_in_ms + (there * 1000 - clip.source_in_ms) / rate
        return next((item for item in _in_order(seen[0]) if item.timeline_in_ms - 34 <= cut < item.timeline_out_ms), clip), round(cut)

    def _ai_transition(self, record):
        """This transition is as the AI's tools last left it."""
        from ..timeline import edit_ledger
        wrote = self.mine.get(record["id"])
        if wrote is None:
            wrote = edit_ledger.written(edit_ledger.read(self.project), {}, record["id"])
            return bool(wrote) and all(wrote.get(name) == edit_ledger.sealed(value) for name, value in (
                ("look", record.get("look")), ("duration", record["duration_ms"])))
        return edit_ledger.same(wrote, {"look": record.get("look"), "duration": record["duration_ms"]})


def _place(focus):
    """A point of the frame in words: 「右下」, 「中间」."""
    across = "左" if focus[0] < .4 else "右" if focus[0] > .6 else ""
    down = "上" if focus[1] < .4 else "下" if focus[1] > .6 else ""
    return across + down if across and down else (across or down) + "边" if across or down else "中间"


def _look_name(record):
    """A transition's look as the window calls it; one without a look is the plain dissolve, or a fade at one end."""
    from ..playback.video_effects_catalog import CATALOG
    look = (record.get("look") or {}).get("id")
    return _title(CATALOG[look]) if look in CATALOG else look or {"in": "淡入", "out": "淡出"}.get(record.get("edge"), "叠化")


class EffectOperations:
    """Mixed into the production service: the reading tools."""

    def op_list_effects(self, project_id="", revision=None, kind="", query=""):
        self.require_access()
        return list_effects(kind, query)
