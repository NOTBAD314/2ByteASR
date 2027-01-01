"""MCP tools for layers (2026-12-09): read the layer stack; crop, transform, motion presets, adjustment
layers, parents, looks and grades of video clips; edit plans that combine them. Camera moves, effects
and transitions are steps of the same kind and live in ``production_effects``.

Every write is one undo step under the existing edit permission and revision check
(``ProductionCore.require_known``). A write runs on a detached copy of the project; only when it
passes there, and the user changed nothing it goes by since the AI read it (``_goes_by``), does the
project get the copy's media graph, as one command. An edit plan does the same
with all of its steps, so it applies all of them or none, and a failed step leaves nothing in the
undo list or the history journal.

The tools write the same ``clip.effects`` keys with the same commands as the Studio's own controls,
so what they make looks, saves and undoes like a hand edit. Times are timeline seconds.
"""
from __future__ import annotations

import copy
import math
import re
from inspect import signature
from pathlib import Path

from .mcp_bridge import BridgeError
from .production_blend import BLEND_WRITES, BlendSteps
from .production_clips import CLIP_WRITES, ClipSteps
from .production_code import CODE_WRITES, CodeSteps
from .production_effects import EFFECT_WRITES, EffectSteps

READS = frozenset({"inspect_timeline_layers", "list_looks_presets"})
WRITES = frozenset({"set_clip_crop", "set_clip_transform", "set_motion_modifier", "create_adjustment_layer",
                    "set_parent", "clear_parent", "bind_to_mask_anchor", "apply_looks_preset",
                    "configure_looks_toolchain", "grade_clip", *EFFECT_WRITES, *BLEND_WRITES, *CLIP_WRITES, *CODE_WRITES})
LAYER_OPERATIONS = READS | WRITES | {"run_edit_plan"}
LABELS = {"set_clip_crop": "AI 裁剪", "set_clip_transform": "AI 变换", "set_motion_modifier": "AI 动画预设",
          "create_adjustment_layer": "AI 新建调整图层", "set_parent": "AI 绑定父级", "clear_parent": "AI 解除父级",
          "bind_to_mask_anchor": "AI 绑定到蒙版", "apply_looks_preset": "AI 套用外观",
          "configure_looks_toolchain": "AI 调整外观", "grade_clip": "AI 调色", **EFFECT_WRITES, **BLEND_WRITES, **CLIP_WRITES, **CODE_WRITES}
DID = {"set_clip_crop": "裁剪画面", "set_clip_transform": "调整位置和大小", "set_motion_modifier": "加动画预设",
       "create_adjustment_layer": "加调整图层", "set_parent": "绑定跟随", "clear_parent": "解除跟随",
       "bind_to_mask_anchor": "跟随蒙版", "apply_looks_preset": "套用外观",
       "configure_looks_toolchain": "调整外观", "grade_clip": "调色",
       **{tool: label.removeprefix("AI ") for tool, label in {**EFFECT_WRITES, **BLEND_WRITES, **CLIP_WRITES, **CODE_WRITES}.items()}}    # as the list of the AI's edits says it
PLAN_LABEL = "AI 编排"
MOST_STEPS = 64
GRADE = "colorGradeV1"
TRANSFORM = {"position_x": (-4., 5.), "position_y": (-4., 5.), "scale_x": (.01, 20.), "scale_y": (.01, 20.),
             "rotation": (-36000., 36000.), "opacity": (0., 1.), "anchor_x": (0., 1.), "anchor_y": (0., 1.)}
FITS = ("contain", "cover", "stretch")
_STEP_REF = re.compile(r"@(\d+)")


def _bad(message):
    return BridgeError("bad_params", message)


def _number(value, name, low, high):
    if isinstance(value, bool):
        raise _bad(f"{name} 必须是数字")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise _bad(f"{name} 必须是数字") from None
    if not (math.isfinite(number) and low <= number <= high):
        raise _bad(f"{name} 须在 {low:g} 至 {high:g} 之间")
    return number


def _ms(value, name):
    return round(_number(value, name, 0., 86400.) * 1000)


def _seconds(ms):
    return round(ms / 1000, 3)


def _stretch(start_s, end_s):
    """``(from, to)`` in ms of a part of the film to read, the whole film when neither is given."""
    first = -math.inf if start_s is None else _ms(start_s, "start_s")
    last = math.inf if end_s is None else _ms(end_s, "end_s")
    if last <= first:
        raise _bad("end_s 须大于 start_s")
    return first, last


def _find(project, clip_id, track_id=""):
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.id == str(clip_id) and (not track_id or track.id == str(track_id)):
                return track, clip
    raise BridgeError("not_found", f"找不到片段 {clip_id}；请先用 inspect_timeline_layers 读取当前图层")


def _short_ref(raw):
    from ..timeline import parenting
    ref = parenting.ref_of(raw)
    if ref is None:
        return None
    short = dict(kind=ref["kind"], clip_id=ref["clip_id"])
    if ref["kind"] == "mask_anchor":
        short.update(mask_id=ref.get("mask_id", ""), follow_size=bool(ref.get("follow_size", True)))
    return short


def _transform_values(values, keyed=False):
    from ..timeline.video_keyframes import FIELD_BY_KEY
    clean = {}
    for name, value in values.items():
        if value is None:
            continue
        if name == "fit_mode":
            if keyed:
                raise _bad("适配方式不能做关键帧")
            if value not in FITS:
                raise _bad(f"fit_mode 须是 {' / '.join(FITS)}")
            clean[name] = value
        elif name in TRANSFORM:
            if keyed and name not in FIELD_BY_KEY:
                raise _bad("锚点不能做关键帧")
            clean[name] = _number(value, name, *TRANSFORM[name])
        else:
            raise _bad(f"没有变换属性 {name}")
    return clean


# ---------------------------------------------------------------- reading

def _mask(record):
    """A mask on a layer: what it is for, which side of its shape it works on, and where a simple shape is."""
    shape = (record.get("keys") or [{}])[0].get("shape") or {}
    mask = dict(mask_id=record.get("id"), kind=shape.get("kind", ""), use=record.get("use", "none"),
                outside=bool(record.get("invert")))
    if shape.get("kind") in ("rect", "ellipse"):            # as add_effect's region: the middle, the width and height
        left, top, right, bottom = shape["coords"]
        mask.update(x=round((left + right) / 2, 4), y=round((top + bottom) / 2, 4), w=round(right - left, 4), h=round(bottom - top, 4))
    return mask


def _layer(track, clip, asset):
    from ..playback import adjustment_transform, layer_crop, looks_engine
    from ..timeline import keyframe_modifiers, parenting
    from ..timeline.object_masks import is_adjustment
    from ..timeline.video_keyframes import MOTION
    effects = clip.effects or {}
    generator = ((getattr(asset, "video_metadata", None) or {}).get("generator") or {}) if asset else {}
    adjustment = is_adjustment(clip, asset)
    if adjustment:
        kind = "control" if effects.get(adjustment_transform.BELOW) is False else "adjustment"
    else:
        kind = "matte" if generator.get("kind") == "matte" else "video"
    rate = float(clip.playback_rate or 1.)

    def at(source_ms):
        return _seconds(clip.timeline_in_ms + (float(source_ms) - clip.source_in_ms) / rate)
    keyframes = {name: [[at(point[0]), point[1], point[2] if len(point) > 2 else "linear"] for point in points]
                 for name, points in (effects.get(MOTION) or {}).items() if points}
    layer = dict(clip_id=clip.id, track_id=track.id, kind=kind, name=getattr(asset, "display_name", "") or "",
                 enabled=bool(clip.enabled), start_s=_seconds(clip.timeline_in_ms), end_s=_seconds(clip.timeline_out_ms),
                 source_in_s=_seconds(clip.source_in_ms), rate=rate,
                 transform={**{name: getattr(clip.transform, name) for name in TRANSFORM}, "fit_mode": clip.transform.fit_mode},
                 blend=effects.get("blendMode") or "normal",
                 crop=layer_crop.stored(effects.get(layer_crop.KEY)) if effects.get(layer_crop.KEY) else None,
                 keyframes=keyframes, modifiers=keyframe_modifiers.modifiers_of(effects),
                 parent=_short_ref(effects.get(parenting.KEY)), grade=effects.get(GRADE) or None, looks=None,
                 masks=[_mask(mask) for mask in effects.get("object_masks") or () if isinstance(mask, dict)])
    if effects.get(looks_engine.KEY):
        try:
            spec = looks_engine.look_spec(effects[looks_engine.KEY])
            layer["looks"] = dict(preset=spec.get("preset", ""), strength=spec["strength"], on=spec.get("on", True),
                                  tools=spec["tools"])
        except (ValueError, TypeError):
            layer["looks"] = dict(unreadable=True)
    from .production_effects import effects_on
    layer["effects"] = effects_on(effects)
    if adjustment:
        layer["adjustment"] = dict(affect_below=effects.get(adjustment_transform.BELOW) is not False,
                                   **adjustment_transform.settings(effects))
    return layer


def inspect(project, caption_offset=0, caption_limit=200, start_s=None, end_s=None):
    """The video layers, the captions and who follows whom, in one JSON-safe answer; with a time, only what is there
    between ``start_s`` and ``end_s``."""
    from ..caption_style import caption_parents
    from ..timeline.studio_clip_edit import video_track_locked
    assets = {asset.asset_id: asset for asset in project.media_pool}
    parents = {}
    first, last = _stretch(start_s, end_s)
    volumes = {clip.linked_video_clip_id: clip.gain_db for track in project.audio_tracks for clip in track.clips
               if clip.linked_video_clip_id}

    def there(start_ms, end_ms):
        return start_ms < last and end_ms > first

    def follow(ref, kind, child):
        if ref:
            parents.setdefault(ref["clip_id"], {"clips": [], "captions": []})[kind].append(child)
    tracks = []
    for track in project.video_tracks:
        layers = [_layer(track, clip, assets.get(clip.asset_id)) for clip in track.clips
                  if there(clip.timeline_in_ms, clip.timeline_out_ms)]
        for layer in layers:
            follow(layer["parent"], "clips", layer["clip_id"])
            if layer["clip_id"] in volumes:
                layer["volume_db"] = volumes[layer["clip_id"]]
        tracks.append(dict(track_id=track.id, name=track.name, z_index=track.z_index, enabled=bool(track.enabled),
                           locked=bool(video_track_locked(project, track)), clips=layers))
    offset, limit = max(0, int(caption_offset or 0)), max(0, min(2000, int(caption_limit if caption_limit is not None else 200)))
    captions, cues = [], [cue for cue in project.cues if there(cue.start_ms, cue.end_ms)]
    for index, cue in enumerate(cues):
        ref = caption_parents.ref_of(project, cue.id)
        follow(_short_ref(ref), "captions", cue.id)
        if offset <= index < offset + limit:
            captions.append(dict(cue_id=cue.id, start_s=_seconds(cue.start_ms), end_s=_seconds(cue.end_ms),
                                 text=str(cue.text or "")[:60], parent=_short_ref(ref)))
    media = project.media
    from .production_effects import transitions_on
    return dict(canvas=dict(width=int(media.width or 0), height=int(media.height or 0)),
                video_tracks=tracks, transitions=[row for row in transitions_on(project)
                                                  if there(row["start_s"] * 1000, row["end_s"] * 1000)],
                captions=captions, captions_total=len(cues), caption_offset=offset,
                parents=parents, drawing_order="higher z_index draws above")


def list_presets(category="", query=""):
    """Built-in looks and the tool chain they are made of, with every parameter's range."""
    from ..playback import looks_catalog, looks_engine

    def param(item):
        row = dict(key=item.key, name=item.name, default=item.default)
        if isinstance(item, looks_engine.Param):
            row.update(type="number", low=item.low, high=item.high, unit=item.unit)
        elif isinstance(item, looks_engine.Choice):
            row.update(type="choice", options=[key for key, _name in item.options])
        elif isinstance(item, looks_engine.Switch):
            row.update(type="bool")
        elif isinstance(item, looks_engine.Grade):
            row.update(type="grade", note="same keys as grade_clip, without keyframes and lut")
        else:
            row.update(type="text")
        return row
    looks = looks_catalog.search(str(query or ""), str(category or ""))
    return dict(
        presets=[dict(id=look.id, name=look.name, english=look.english, category=look.category,
                      strength=look.strength, tools=[name for name in looks_engine.TOOLS if name in look.tools])
                 for look in looks],
        categories=[dict(id=key, name=name) for key, name in looks_catalog.CATEGORIES],
        stages=[dict(id=stage, name=name, tools=[dict(id=tool.id, name=tool.name, hint=tool.hint,
                                                      params=[param(item) for item in tool.params])
                                                 for tool in looks_engine.TOOLS.values() if tool.stage == stage])
                for stage, name in looks_engine.STAGES])


# ---------------------------------------------------------------- writing

class _Run(EffectSteps, BlendSteps, ClipSteps, CodeSteps):
    """Steps applied to one project: a detached copy, or the real one with its undo stack's ``push``."""

    def __init__(self, project, playhead_ms, push=None, changed=None, *, saved=None, locked_speakers=()):
        self.project, self.playhead_ms, self.changed = project, int(playhead_ms), changed
        self.locked_speakers = locked_speakers      # whose captions a cut may not move
        self.saved = saved              # the project's file
        self.push, self.detached = push or (lambda command: command.redo()), push is None
        self.done = []
        self.told = {}                  # what the running step did, for the list of the AI's edits (Writing.note)
        self.mine = {}                  # what the steps wrote so far: the list gets it only when all are done
        self.writing = None             # the list as the steps left it so far; a cut asks it whose a clip is

    def beside(self):
        """Where a made layer's file goes: next to the project, like the title cards' files, so the film opens whole on
        another computer. None (the program's own folder) for a project that is not saved or cannot be written there."""
        folder = Path(self.saved).parent / "generated-media" if self.saved else None
        try:
            if folder:
                folder.mkdir(exist_ok=True)
        except OSError:
            return None
        return folder

    def step(self, tool, args):
        why = args.pop("why", "")
        self.told = {"what": DID.get(tool, ""), "why": str(why or "").strip()[:200]}
        known = list(signature(getattr(self, tool)).parameters)
        if unknown := sorted(set(args) - set(known)):
            raise _bad(f"{tool} 没有参数 {'、'.join(unknown)}；可用的参数：{', '.join([*known, 'why'])}")
        try:
            result = getattr(self, tool)(**self._resolved(args))
        except BridgeError:
            raise
        except TypeError as error:
            raise _bad(str(error)) from None
        except KeyError as error:
            raise BridgeError("not_found", f"找不到 {error.args[0] if error.args else ''}") from None
        except ValueError as error:
            raise BridgeError("refused", str(error.args[0]) if error.args else "无法完成这一步") from None
        self.done.append(result)
        return result

    def _resolved(self, args):
        """``"@2"`` is the layer that step 2 made or changed (its clip, or its track for track_id)."""
        result = {}
        for key, value in args.items():
            found = _STEP_REF.fullmatch(value) if isinstance(value, str) else None
            if found:
                number = int(found.group(1))
                if not 1 <= number <= len(self.done):
                    raise _bad(f"{value} 指向的步骤还没有执行")
                field = "track_id" if key == "track_id" else "clip_id"
                if field not in self.done[number - 1]:
                    raise _bad(f"第 {number} 步没有产生图层，{key} 不能用 {value}")
                value = self.done[number - 1][field]
            result[key] = value
        return result

    # ---- helpers
    def note(self, writing):
        """Put what the last step did on the list of the AI's edits; the step's result gets its id."""
        told = {"span": (self.playhead_ms, self.playhead_ms), **self.told}
        change = writing.note(**self.told)
        if change is None and self.done[-1].get("cue_ids"):     # what captions follow is not one of the clips' values
            change = writing.note(**told, fixed=True)
        if change is not None:
            self.done[-1]["edit_id"] = change["id"]
        return change

    def _wanted(self, about, at_ms, asked):
        """Refuse what a person took away here, unless they asked for it now."""
        from ..timeline import edit_ledger
        table = edit_ledger.read(self.project)
        if asked or all(item.get("about") != about for item in (*table["unwanted"], *table["objects"].values())):
            return
        why_not = edit_ledger.refusal(self.project, table, about, at_ms)
        if why_not:
            raise BridgeError("not_wanted", why_not)

    def _clip(self, track_id, clip_id):
        from ..timeline.studio_clip_edit import video_track_locked
        track, clip = _find(self.project, clip_id, track_id)
        if video_track_locked(self.project, track):
            raise BridgeError("locked", "轨道已锁定，请先在 Studio 里解锁")
        return track, clip

    def _graph(self, label, mutate):
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import validate_media_graph
        if self.detached:           # as a command leaves it, without copying the whole graph ten times for each step
            mutate(self.project)
            validate_media_graph(self.project)
        else:
            self.push(media_graph_command(self.project, label, mutate))

    def _effects(self, label, track, clip, values):
        from ..timeline.studio_media_pool import set_clip_effect_keys
        self._graph(label, lambda working: set_clip_effect_keys(working, track.id, clip.id, values))

    def _cues(self, cue_ids):
        if isinstance(cue_ids, str) or not isinstance(cue_ids, (list, tuple)) or not cue_ids:
            raise _bad("cue_ids 须是字幕 id 的列表")
        known = {cue.id for cue in self.project.cues}
        ids = [str(item) for item in cue_ids]
        if missing := [item for item in ids if item.removesuffix("__translation") not in known]:
            raise BridgeError("not_found", f"找不到字幕 {', '.join(missing[:5])}")
        return ids

    def _at(self, at_s):
        return self.playhead_ms if at_s is None else _ms(at_s, "at_s")

    # ---- tools
    def set_clip_crop(self, clip_id, track_id="", left=None, right=None, top=None, bottom=None, feather=None,
                      zoom_to_fill=None, reset=False, shape=None, invert=None):
        from ..playback import layer_crop
        from ..timeline.object_masks import is_adjustment
        track, clip = self._clip(track_id, clip_id)
        if is_adjustment(clip, next((asset for asset in self.project.media_pool if asset.asset_id == clip.asset_id), None)):
            raise BridgeError("refused", "调整图层不能裁剪；要让效果只盖画面的一块地方，用 add_effect 的 region")
        crop = dict(layer_crop.DEFAULT) if reset else layer_crop.normalized((clip.effects or {}).get(layer_crop.KEY))
        if shape is not None:
            if shape not in ("rect", "ellipse"):
                raise _bad("shape 须是 rect（方形）或 ellipse（椭圆）")
            crop.pop("path", None)
            crop["shape"] = shape
        elif crop.get("shape") == "pen" and any(edge is not None for edge in (left, right, top, bottom)):
            raise BridgeError("refused", "这个片段的裁剪是用户用钢笔画的形状，左右上下改不了它；用户要换成别的形状才给 shape")
        if invert is not None:
            crop["invert"] = bool(invert)
        for name, value in dict(left=left, right=right, top=top, bottom=bottom, feather=feather).items():
            if value is not None:
                crop[name] = _number(value, name, 0., 100.)
        if zoom_to_fill is not None:
            crop["zoom_to_fill"] = bool(zoom_to_fill)
        if crop["left"] + crop["right"] >= 100 or crop["top"] + crop["bottom"] >= 100:
            raise _bad("裁剪后画面不能为空：左右之和、上下之和都要小于 100")
        stored = layer_crop.stored(crop)
        if crop.get("invert") and stored is None:
            raise _bad("这样整个画面都会被挖掉：invert 要和 left、right、top、bottom 或 shape=ellipse 一起用")
        self._effects(LABELS["set_clip_crop"], track, clip, {layer_crop.KEY: stored})
        return dict(track_id=track.id, clip_id=clip.id, crop=stored)

    def set_clip_transform(self, clip_id, track_id="", at_s=None, ease="linear", position_x=None, position_y=None,
                           scale_x=None, scale_y=None, rotation=None, opacity=None, anchor_x=None, anchor_y=None,
                           fit_mode=None):
        from ..timeline.clip_time_mapper import project_to_source
        from ..timeline.object_masks import EASINGS
        from ..timeline.studio_media_pool import update_video_clip_transform
        from ..timeline.video_keyframes import FIELD_BY_KEY, MOTION
        track, clip = self._clip(track_id, clip_id)
        values = _transform_values(dict(position_x=position_x, position_y=position_y, scale_x=scale_x, scale_y=scale_y,
                                        rotation=rotation, opacity=opacity, anchor_x=anchor_x, anchor_y=anchor_y,
                                        fit_mode=fit_mode), keyed=at_s is not None)
        if not values:
            raise _bad("没有给出要改的变换属性")
        curves = (clip.effects or {}).get(MOTION) or {}
        if at_s is None:
            if keyed := [name for name in values if curves.get(name)]:
                raise BridgeError("keyed", f"{', '.join(keyed)} 已有关键帧：请给出 at_s 在那个时间写关键帧，"
                                           "或先在 Studio 里清除这些关键帧")
            self._graph(LABELS["set_clip_transform"],
                        lambda working: update_video_clip_transform(working, track.id, clip.id, values))
            return dict(track_id=track.id, clip_id=clip.id, transform=values)
        if ease not in EASINGS:
            raise _bad(f"ease 须是 {' / '.join(EASINGS)}")
        source = project_to_source(clip, _ms(at_s, "at_s"))
        if source is None:
            raise _bad(f"at_s 不在这个片段里（{_seconds(clip.timeline_in_ms)}–{_seconds(clip.timeline_out_ms)} 秒）")
        updated = {name: [list(point) for point in points] for name, points in curves.items()}
        for name, value in values.items():
            points = [point for point in updated.get(name, ()) if point[0] != source]
            updated[name] = sorted([*points, [source, FIELD_BY_KEY[name].clean(value), ease]], key=lambda point: point[0])
        self._effects(LABELS["set_clip_transform"], track, clip, {MOTION: updated})
        return dict(track_id=track.id, clip_id=clip.id, at_s=_seconds(_ms(at_s, "at_s")), keyframes=values)

    def set_motion_modifier(self, clip_id, group, kind, track_id="", params=None):
        from ..timeline import keyframe_modifiers as physics
        from ..timeline.video_keyframes import MOTION
        track, clip = self._clip(track_id, clip_id)
        if group not in physics.GROUPS:
            raise _bad(f"group 须是 {' / '.join(physics.GROUPS)}")
        records = dict((clip.effects or {}).get(physics.KEY) or {})
        record, note = None, ""
        if kind in (None, "", "none"):
            records.pop(group, None)
        else:
            if kind not in physics.KINDS:
                raise _bad(f"kind 须是 {' / '.join(physics.KINDS)} 或 none")
            params = dict(params or {})
            numbers, choices = physics.parameters(kind, group), physics.CHOICES.get(kind, {})
            if unknown := set(params) - set(numbers) - set(choices):
                raise _bad(f"{kind} 没有参数 {', '.join(sorted(unknown))}；可用：{', '.join([*numbers, *choices])}")
            for name, (_default, low, high) in numbers.items():
                if name in params:
                    _number(params[name], name, low, high)
            for name, options in choices.items():
                if name in params and params[name] not in options:
                    raise _bad(f"{name} 须是 {' / '.join(options)}")
            record = physics.clean({"kind": kind, **params}, group)
            records[group] = record
            curves = (clip.effects or {}).get(MOTION) or {}
            if kind in physics.NEEDS_KEYS and not any(curves.get(name) for name in physics.GROUPS[group]):
                note = f"这一组还没有关键帧：{kind} 要有关键帧才会动"
        self._effects(LABELS["set_motion_modifier"], track, clip, {physics.KEY: records or None})
        return dict(track_id=track.id, clip_id=clip.id, group=group, modifier=record, **({"note": note} if note else {}))

    def create_adjustment_layer(self, start_s, end_s, affect_below=True, edge_mode="black", shutter_angle=0.,
                                transform=None):
        from ..playback import adjustment_transform
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        from ..timeline.studio_media_pool import set_clip_effect_keys, update_video_clip_transform
        start, end = _ms(start_s, "start_s"), _ms(end_s, "end_s")
        if end <= start:
            raise _bad("end_s 须大于 start_s")
        if edge_mode not in adjustment_transform.EDGES:
            raise _bad(f"edge_mode 须是 {' / '.join(adjustment_transform.EDGES)}")
        angle = _number(shutter_angle, "shutter_angle", 0., 360.)
        if transform is not None and not isinstance(transform, dict):
            raise _bad("transform 须是对象")
        values = _transform_values(transform or {})
        project = self.project
        known = {clip.id for track in project.video_tracks for clip in track.clips}
        self.push(CreateGeneratorCommand(project, GeneratorSpec(
            "adjustment", width=int(project.media.width or 1920), height=int(project.media.height or 1080),
            duration_ms=end - start), start, "", directory=self.beside()))
        track, clip = next((track, clip) for track in project.video_tracks for clip in track.clips if clip.id not in known)
        effects = {"fxLayer": "adjustment", adjustment_transform.BELOW: None if affect_below else False,
                   adjustment_transform.KEY: adjustment_transform.stored(dict(edge_mode=edge_mode, shutter_angle=angle))}

        def mutate(working):
            set_clip_effect_keys(working, track.id, clip.id, effects)
            if values:
                update_video_clip_transform(working, track.id, clip.id, values)
        self._graph(LABELS["create_adjustment_layer"], mutate)
        return dict(track_id=track.id, clip_id=clip.id, start_s=_seconds(start), end_s=_seconds(end),
                    affect_below=bool(affect_below))

    def _parent(self, tool, parent_id, mask_id, follow_size, clip_id, track_id, cue_ids, at_s):
        from ..caption_style import caption_parents
        from ..timeline import parenting
        if bool(clip_id) == bool(cue_ids):
            raise _bad("clip_id 和 cue_ids 要给其中一个")
        _find(self.project, parent_id)
        stamp, label = self._at(at_s), LABELS[tool]
        if clip_id:
            track, clip = self._clip(track_id, clip_id)
            self._graph(label, lambda working: parenting.bind(working, clip.id, str(parent_id), stamp, mask_id=mask_id,
                                                              follow_size=bool(follow_size)))
            ref = _find(self.project, clip.id)[1].effects.get(parenting.KEY)
            return dict(track_id=track.id, clip_id=clip.id, parent=_short_ref(ref))
        ids = self._cues(cue_ids)
        self.push(caption_parents.bind_command(self.project, ids, str(parent_id), stamp, mask_id=mask_id,
                                               follow_size=bool(follow_size), changed=self.changed, text=label))
        return dict(cue_ids=ids, parent=_short_ref(caption_parents.ref_of(self.project, ids[0])))

    def set_parent(self, parent_clip_id, clip_id="", track_id="", cue_ids=None, at_s=None):
        return self._parent("set_parent", parent_clip_id, "", True, clip_id, track_id, cue_ids, at_s)

    def bind_to_mask_anchor(self, mask_clip_id, mask_id, clip_id="", track_id="", cue_ids=None, follow_size=True,
                            at_s=None):
        if not mask_id or not isinstance(mask_id, str):
            raise _bad("mask_id 须是蒙版 id（inspect_timeline_layers 的 masks）")
        return self._parent("bind_to_mask_anchor", mask_clip_id, mask_id, follow_size, clip_id, track_id, cue_ids, at_s)

    def clear_parent(self, clip_id="", track_id="", cue_ids=None, at_s=None):
        from ..caption_style import caption_parents
        from ..timeline import parenting
        if bool(clip_id) == bool(cue_ids):
            raise _bad("clip_id 和 cue_ids 要给其中一个")
        stamp, label = self._at(at_s), LABELS["clear_parent"]
        if clip_id:
            track, clip = self._clip(track_id, clip_id)
            if parenting.ref_of((clip.effects or {}).get(parenting.KEY)) is None:
                raise BridgeError("no_parent", "这个图层没有父级")
            self._graph(label, lambda working: parenting.release(working, clip.id, stamp))
            return dict(track_id=track.id, clip_id=clip.id, parent=None)
        ids = self._cues(cue_ids)
        if all(caption_parents.ref_of(self.project, item) is None for item in ids):
            raise BridgeError("no_parent", "这些字幕没有父级")
        self.push(caption_parents.release_command(self.project, ids, stamp, changed=self.changed, text=label))
        return dict(cue_ids=ids, parent=None)

    def apply_looks_preset(self, clip_id, preset_id, track_id="", strength=None):
        from ..playback import looks_catalog, looks_engine
        track, clip = self._clip(track_id, clip_id)
        try:
            spec = looks_catalog.spec_of(str(preset_id))
        except KeyError:
            raise _bad(f"没有外观 {preset_id}；请先用 list_looks_presets 查看") from None
        if strength is not None:
            spec = looks_engine.look_spec(dict(spec, strength=_number(strength, "strength", 0., 1.)))
        self._effects(LABELS["apply_looks_preset"], track, clip, {looks_engine.KEY: spec})
        return dict(track_id=track.id, clip_id=clip.id, looks=spec)

    def configure_looks_toolchain(self, clip_id, tools=None, track_id="", strength=None, on=None, replace=False):
        from ..playback import looks_engine
        track, clip = self._clip(track_id, clip_id)
        if tools is not None and not isinstance(tools, dict):
            raise _bad('tools 须是 {工具 id: {参数: 值} 或 null}')
        stored = {} if replace else (clip.effects or {}).get(looks_engine.KEY) or {}
        try:
            current = looks_engine.look_spec(copy.deepcopy(stored))
        except (ValueError, TypeError):
            raise BridgeError("refused", "这个片段的外观来自更新版本的兔白字幕，这里不能修改") from None
        chain = copy.deepcopy(current["tools"])
        for name, values in (tools or {}).items():
            if values is None:
                chain.pop(name, None)
            elif isinstance(values, dict):
                chain[name] = {**chain.get(name, {}), **values}
            else:
                raise _bad(f"{name} 的参数须是对象，或 null 表示移除")
        raw = dict(current, tools=chain)
        if tools:
            raw.pop("preset", None)          # changed by hand: no longer the built-in look
        if strength is not None:
            raw["strength"] = _number(strength, "strength", 0., 1.)
        if on is not None:
            raw["on"] = bool(on)
        try:
            spec = looks_engine.look_spec(raw)
        except (ValueError, TypeError) as error:
            raise _bad(str(error)) from None
        spec = spec if spec["tools"] else None
        self._effects(LABELS["configure_looks_toolchain"], track, clip, {looks_engine.KEY: spec})
        return dict(track_id=track.id, clip_id=clip.id, looks=spec)

    def grade_clip(self, clip_id, grade=None, track_id="", merge=False):
        from ..playback.color_grading_engine import grade_spec
        track, clip = self._clip(track_id, clip_id)
        if grade is not None and not isinstance(grade, dict):
            raise _bad("grade 须是对象")
        raw = {**((clip.effects or {}).get(GRADE) or {}), **(grade or {})} if merge else dict(grade or {})
        try:
            spec = grade_spec(raw)
        except (ValueError, TypeError) as error:
            raise _bad(str(error)) from None
        spec = spec if len(spec) > 1 else None
        self._effects(LABELS["grade_clip"], track, clip, {GRADE: spec})
        return dict(track_id=track.id, clip_id=clip.id, grade=spec)


def _refresh_cut(page):
    """The window after an edit that moved, cut or removed clips: its length, its lanes and what is played."""
    for name in ("_ensure_timeline_lane_space", "_sync_video_empty_state", "_refresh_edit_playback_state"):
        if hasattr(page, name):
            getattr(page, name)()
    timeline = getattr(page, "timeline", None)
    if timeline is not None and hasattr(timeline, "refresh_media_graph"):
        timeline.refresh_media_graph()


def _refresh(page, playhead_ms, lanes):
    if lanes and hasattr(page, "_ensure_timeline_lane_space"):
        page._ensure_timeline_lane_space()
    if hasattr(page, "_refresh_video_transform_panel"):
        page._refresh_video_transform_panel()
    if hasattr(page, "_sync_video_compositor"):
        page._sync_video_compositor(playhead_ms)
    card = getattr(page, "parent_card", None)
    if card is not None:
        card.refresh()


AT_A_TIME = {"camera_move", "add_effect", "split_clip", "set_clip_transform"}     # go by one time of the clip they name
WITH_SOUND = {*CLIP_WRITES, "set_fade"}         # change a clip's own sound as well


def _goes_by(project, tool, args, now, span=None) -> dict:
    """What a step changes or goes by, for ``Seen.clashes``: the clips and captions it names, or what is seen at its time.
    ``now``: a time of the step -> that time on ``project``; ``span``: ``(start, end)`` the step says it is about."""
    from ..timeline.studio_media_pool import primary_video_track_id
    ids = [str(args[name]) for name in ("clip_id", "parent_clip_id", "mask_clip_id")
           if args.get(name) and not _STEP_REF.fullmatch(str(args[name]))]
    result = dict(cue_ids=args.get("cue_ids") or (), sound=tool in WITH_SOUND and args.get("what") != "picture")
    at, start, end = (None if args.get(name) is None else now(_ms(args[name], name)) for name in ("at_s", "start_s", "end_s"))
    if tool == "cut_out":
        return dict(result, cut=[(start, end)])
    if tool in ("delete_clip", "trim_clip"):
        main = next((track for track in project.video_tracks if track.id == primary_video_track_id(project)), None)
        for clip in (clip for clip in (main.clips if main else ()) if clip.id in ids):      # that time goes out of the film
            first, last = clip.timeline_in_ms, clip.timeline_out_ms
            result["cut"] = [(first, last)] if tool == "delete_clip" else [
                (low, high) for low, high in ((first, start or first), (last if end is None else end, last)) if high > low]
    if ids and not (tool in AT_A_TIME and (at, start) != (None, None)) or result["cue_ids"]:
        return dict(result, clip_ids=ids)
    if at is None:
        start, end = span or (start, end)
        return dict(result, spans=[(start, end, *ids[:1])]) if None not in (start, end) else result
    near = 1 if tool == "add_transition" else 0             # both pictures that meet there
    return dict(result, spans=[(at - near, at + near, *(ids[:1] or [""]), str(args.get("track_id") or "") if near else "")])


def _plan(steps):
    if not isinstance(steps, list) or not steps:
        raise _bad('steps 须是非空列表：[{"tool": "set_clip_crop", "args": {...}}, ...]')
    if len(steps) > MOST_STEPS:
        raise _bad(f"一个计划最多 {MOST_STEPS} 步")
    plan = []
    for number, step in enumerate(steps, 1):
        tool = step.get("tool") if isinstance(step, dict) else None
        args = step.get("args", {}) if isinstance(step, dict) else None
        if tool not in WRITES:
            raise _bad(f"第 {number} 步：tool 须是这些写入工具之一：{', '.join(sorted(WRITES))}")
        if not isinstance(args, dict) or {"project_id", "revision"} & set(args):
            raise _bad(f"第 {number} 步：args 须是对象，且不带 project_id / revision")
        plan.append((tool, args))
    return plan


class LayerOperations:
    """Mixed into the production service next to the media, recognition and text operations."""

    def op_inspect_timeline_layers(self, project_id="", revision=None, caption_offset=0, caption_limit=200, start_s=None,
                                   end_s=None):
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        found = {**self.snapshot(page, project), **inspect(project, caption_offset, caption_limit, start_s, end_s)}
        (first, last), listed = _stretch(start_s, end_s), found["captions"]
        seen = self.bridge.book.read(project, found["revision"])
        seen.shown(first, last, ("place", "look", "sound"), sounds=False)
        if len(listed) < found["captions_total"]:           # a page of them
            first, last = (listed[0]["start_s"] * 1000, listed[-1]["end_s"] * 1000) if listed else (0, 0)
        seen.listed([row["cue_id"] for row in listed], first, last)
        return found

    def op_list_looks_presets(self, project_id="", revision=None, category="", query=""):
        self.require_access()
        return list_presets(category, query)

    def op_run_edit_plan(self, project_id, revision, steps, label=""):
        plan = _plan(steps)
        page, project, seen = self.require_known(project_id, revision)
        meanwhile = self.meanwhile(seen, project)
        done = self._layer_steps(page, project, str(label or "").strip()[:60] or PLAN_LABEL, plan, seen, numbered=True)
        return {**self.snapshot(page, project), "steps": done, "undoable": True, **meanwhile}

    def _layer_edit(self, project_id, revision, tool, args):
        page, project, seen = self.require_known(project_id, revision)
        meanwhile = self.meanwhile(seen, project)
        done = self._layer_steps(page, project, LABELS[tool], [(tool, args)], seen)
        return {**self.snapshot(page, project), **done[0], "undoable": True, **meanwhile}

    def _layer_steps(self, page, project, label, plan, seen, numbered=False):
        from ..i18n import tr
        from ..projects.document_read import EDIT_JOURNAL_KEY
        from ..timeline import edit_ledger
        from ..timeline.edit_ledger_commands import NEWER, Writing
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        from ..timeline.studio_edit_sequence import sequence_of
        from ..timeline.studio_media_commands import MediaGraphCommand, detached
        if edit_ledger.newer(project):
            raise BridgeError("newer_edits", NEWER)
        playhead = int(getattr(getattr(page, "timeline", None), "playhead_ms", 0) or 0)
        captions = any("cue_ids" in args or tool in CLIP_WRITES for tool, args in plan)
        locked = locked_caption_speakers(project, page)
        clashes, film = [], edit_ledger.recording_spans(project)

        def compare(number, tool, args, spans, change=None, whole=False):
            """What the user changed of the things this step goes by; ``spans``: the recording as the steps before left it."""
            if not seen.unread:
                return

            def now(ms):
                at = ms if spans == film else edit_ledger.from_source(film, edit_ledger.to_source(spans, ms))
                return ms if at is None else round(at)
            try:
                goes_by = _goes_by(project, tool, args, now, change and (now(change["start_ms"]), now(change["end_ms"])))
            except (BridgeError, TypeError, ValueError):        # its own mistake is told instead
                return
            if whole:
                goes_by["clip_ids"] = [args[name] for name in ("clip_id", "parent_clip_id", "mask_clip_id") if args.get(name)]
            clashes.extend((f"第 {number} 步（{tool}）：" if numbered else "") + said for said in seen.clashes(project, **goes_by))

        def checked(run):
            grouped = None if seen.unread else run.grouped_cuts(plan)
            if grouped is not None:
                try:
                    run.cut_together(grouped)
                except (BridgeError, ValueError) as error:
                    raise BridgeError("plan_failed", f"批量删除没有通过：{error}。整个计划都没有应用。") from None
                return grouped
            for number, (tool, args) in enumerate(plan, 1):
                spans = film if number == 1 or not seen.unread else edit_ledger.recording_spans(run.project)
                try:
                    run.step(tool, copy.deepcopy(args))
                except BridgeError as error:
                    compare(number, tool, args, spans, whole=True)          # perhaps it failed because of what the user did
                    self.refuse_clashes(clashes)
                    if not numbered:
                        raise
                    raise BridgeError("plan_failed", f"第 {number} 步（{tool}）没有通过：{error}。整个计划都没有应用。") from None
                change = run.note(run.writing)
                compare(number, tool, args, spans, change)
            self.refuse_clashes(clashes)

        # Studio already has an isolated draft and an atomic Rust acceptance
        # barrier. Validate the same commands there exactly once. A plain Qt
        # stack still needs a disposable trial to preserve its redo branch.
        trying = getattr(page.undo_stack, "trying", None)
        trial = (trying(project, tr(label)) if captions and trying and getattr(page.undo_stack, "step", None) is None
                 else None)
        if trial is not None:
            with trial as step:
                run = _Run(step.project, playhead, step.push, getattr(page, "_changed", None),
                           saved=page.session.project_path, locked_speakers=locked)
                run.writing = Writing(step.project, step.push)
                checked(run)
                run.writing.close()
                if step.refused:
                    raise BridgeError("refused", "时间轴已变化或有锁定的内容，整个计划都没有应用。")
        else:
            copied = detached(project, captions)
            run = _Run(copied, playhead, saved=page.session.project_path, locked_speakers=locked)
            writing = run.writing = Writing(copied, run.push)
            grouped = checked(run)
            if captions or sequence_of(copied) != sequence_of(project):     # more than the media graph changes
                writing.guard.check(copied)                     # a refusal after the first push would cost the user what they can redo
                run = self._step_by_step(page, project, tr(label), plan, playhead, locked, grouped)
            else:
                writing.close()
                if EDIT_JOURNAL_KEY in project.studio_state:
                    copied.studio_state[EDIT_JOURNAL_KEY] = project.studio_state[EDIT_JOURNAL_KEY]
                page.undo_stack.push(MediaGraphCommand(
                    project, copied.media_pool, copied.video_tracks, copied.audio_tracks, copied.av_track_groups, tr(label),
                    after_state=copied.studio_state))
        if any(tool in CLIP_WRITES for tool, _args in plan):
            _refresh_cut(page)
        _refresh(page, playhead, any(tool in ("create_adjustment_layer", "add_effect") for tool, _args in plan))
        return run.done

    @staticmethod
    def _step_by_step(page, project, text, plan, playhead, locked=(), grouped=None):
        """The same steps as commands, all in one step of the history."""
        from ..studio.rehearsal import one_step
        from ..timeline.edit_ledger_commands import Writing
        with one_step(page.undo_stack, project, text) as step:
            run = _Run(step.project, playhead, step.push, getattr(page, "_changed", None), saved=page.session.project_path,
                       locked_speakers=locked)
            writing = run.writing = Writing(step.project, step.push)
            if grouped is not None:
                run.cut_together(grouped)
            else:
                for tool, args in plan:
                    run.step(tool, copy.deepcopy(args))
                    run.note(writing)
            writing.close()
        return run


def _writer(tool):
    def operation(self, project_id, revision, **args):
        return self._layer_edit(project_id, revision, tool, args)
    operation.__name__ = "op_" + tool
    return operation


for _tool in sorted(WRITES):
    setattr(LayerOperations, "op_" + _tool, _writer(_tool))
del _tool
