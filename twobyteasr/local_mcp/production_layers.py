"""MCP tools for layers (2026-12-09): read the layer stack; crop, transform, motion presets, adjustment
layers, parents, looks and grades of video clips; edit plans that combine them.

Every write is one undo step under the existing edit permission and revision check
(``ProductionCore.require_project``). A write first runs on a detached copy of the project; only
when it passes there does it run on the project, inside one undo macro. An edit plan does the same
with all of its steps, so it applies all of them or none, and a failed step leaves nothing in the
undo list or the history journal.

The tools write the same ``clip.effects`` keys with the same commands as the Studio's own controls,
so what they make looks, saves and undoes like a hand edit. Times are timeline seconds.
"""
from __future__ import annotations

import copy
import dataclasses
import math
import re

from .mcp_bridge import BridgeError

READS = frozenset({"inspect_timeline_layers", "list_looks_presets"})
WRITES = frozenset({"set_clip_crop", "set_clip_transform", "set_motion_modifier", "create_adjustment_layer",
                    "set_parent", "clear_parent", "bind_to_mask_anchor", "apply_looks_preset",
                    "configure_looks_toolchain", "grade_clip"})
LAYER_OPERATIONS = READS | WRITES | {"run_edit_plan"}
LABELS = {"set_clip_crop": "AI 裁剪", "set_clip_transform": "AI 变换", "set_motion_modifier": "AI 动画预设",
          "create_adjustment_layer": "AI 新建调整图层", "set_parent": "AI 绑定父级", "clear_parent": "AI 解除父级",
          "bind_to_mask_anchor": "AI 绑定到蒙版", "apply_looks_preset": "AI 套用外观",
          "configure_looks_toolchain": "AI 调整外观", "grade_clip": "AI 调色"}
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
                 crop=layer_crop.stored(effects.get(layer_crop.KEY)) if effects.get(layer_crop.KEY) else None,
                 keyframes=keyframes, modifiers=keyframe_modifiers.modifiers_of(effects),
                 parent=_short_ref(effects.get(parenting.KEY)), grade=effects.get(GRADE) or None, looks=None,
                 masks=[dict(mask_id=mask.get("id"), kind=((mask.get("keys") or [{}])[0].get("shape") or {}).get("kind", ""))
                        for mask in effects.get("object_masks") or () if isinstance(mask, dict)])
    if effects.get(looks_engine.KEY):
        try:
            spec = looks_engine.look_spec(effects[looks_engine.KEY])
            layer["looks"] = dict(preset=spec.get("preset", ""), strength=spec["strength"], on=spec.get("on", True),
                                  tools=spec["tools"])
        except (ValueError, TypeError):
            layer["looks"] = dict(unreadable=True)
    if adjustment:
        layer["adjustment"] = dict(affect_below=effects.get(adjustment_transform.BELOW) is not False,
                                   **adjustment_transform.settings(effects))
    return layer


def inspect(project, caption_offset=0, caption_limit=200):
    """The video layers, the captions and who follows whom, in one JSON-safe answer."""
    from ..caption_style import caption_parents
    from ..timeline.studio_clip_edit import video_track_locked
    assets = {asset.asset_id: asset for asset in project.media_pool}
    parents = {}

    def follow(ref, kind, child):
        if ref:
            parents.setdefault(ref["clip_id"], {"clips": [], "captions": []})[kind].append(child)
    tracks = []
    for track in project.video_tracks:
        layers = [_layer(track, clip, assets.get(clip.asset_id)) for clip in track.clips]
        for layer in layers:
            follow(layer["parent"], "clips", layer["clip_id"])
        tracks.append(dict(track_id=track.id, name=track.name, z_index=track.z_index, enabled=bool(track.enabled),
                           locked=bool(video_track_locked(project, track)), clips=layers))
    offset, limit = max(0, int(caption_offset or 0)), max(0, min(2000, int(caption_limit if caption_limit is not None else 200)))
    captions = []
    for index, cue in enumerate(project.cues):
        ref = caption_parents.ref_of(project, cue.id)
        follow(_short_ref(ref), "captions", cue.id)
        if offset <= index < offset + limit:
            captions.append(dict(cue_id=cue.id, start_s=_seconds(cue.start_ms), end_s=_seconds(cue.end_ms),
                                 text=str(cue.text or "")[:60], parent=_short_ref(ref)))
    media = project.media
    return dict(canvas=dict(width=int(media.width or 0), height=int(media.height or 0)),
                video_tracks=tracks, captions=captions, captions_total=len(project.cues), caption_offset=offset,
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

def _detached(project, captions):
    """A copy for rehearsal: its own media graph and state, none of the project's runtime objects."""
    trial = copy.copy(project)
    fields = {item.name for item in dataclasses.fields(project)} if dataclasses.is_dataclass(project) else set()
    for name in [name for name in vars(trial) if name.startswith("_") and name not in fields]:
        delattr(trial, name)
    for name in ("media_pool", "video_tracks", "audio_tracks", "av_track_groups", "studio_state"):
        setattr(trial, name, copy.deepcopy(getattr(project, name)))
    trial.cues = copy.deepcopy(project.cues) if captions else list(project.cues)
    return trial


class _Run:
    """Steps applied to one project: the real one, or the detached copy that rehearses them."""

    def __init__(self, project, push, playhead_ms, changed=None):
        self.project, self.push, self.playhead_ms, self.changed = project, push, int(playhead_ms), changed
        self.done = []

    def step(self, tool, args):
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
    def _clip(self, track_id, clip_id):
        from ..timeline.studio_clip_edit import video_track_locked
        track, clip = _find(self.project, clip_id, track_id)
        if video_track_locked(self.project, track):
            raise BridgeError("locked", "轨道已锁定，请先在 Studio 里解锁")
        return track, clip

    def _graph(self, label, mutate):
        from ..timeline.studio_media_commands import media_graph_command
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
                      zoom_to_fill=None, reset=False):
        from ..playback import layer_crop
        track, clip = self._clip(track_id, clip_id)
        crop = dict(layer_crop.DEFAULT) if reset else layer_crop.normalized((clip.effects or {}).get(layer_crop.KEY))
        for name, value in dict(left=left, right=right, top=top, bottom=bottom, feather=feather).items():
            if value is not None:
                crop[name] = _number(value, name, 0., 100.)
        if zoom_to_fill is not None:
            crop["zoom_to_fill"] = bool(zoom_to_fill)
        if crop["left"] + crop["right"] >= 100 or crop["top"] + crop["bottom"] >= 100:
            raise _bad("裁剪后画面不能为空：左右之和、上下之和都要小于 100")
        stored = layer_crop.stored(crop)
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
            duration_ms=end - start), start, ""))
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


def _discard_last(stack):
    """Undo the macro just closed and drop it, so a failure leaves no redo entry."""
    command = stack.command(stack.index() - 1)
    if command is not None:
        command.setObsolete(True)
        stack.undo()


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

    def op_inspect_timeline_layers(self, project_id="", revision=None, caption_offset=0, caption_limit=200):
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        return {**self.snapshot(page, project), **inspect(project, caption_offset, caption_limit)}

    def op_list_looks_presets(self, project_id="", revision=None, category="", query=""):
        self.require_access()
        return list_presets(category, query)

    def op_run_edit_plan(self, project_id, revision, steps, label=""):
        plan = _plan(steps)
        page, project = self.require_project(project_id, revision)
        done = self._layer_steps(page, project, str(label or "").strip()[:60] or PLAN_LABEL, plan, numbered=True)
        return {**self.snapshot(page, project), "steps": done, "undoable": True}

    def _layer_edit(self, project_id, revision, tool, args):
        page, project = self.require_project(project_id, revision)
        done = self._layer_steps(page, project, LABELS[tool], [(tool, args)])
        return {**self.snapshot(page, project), **done[0], "undoable": True}

    def _layer_steps(self, page, project, label, plan, numbered=False):
        from ..i18n import tr
        playhead = int(getattr(getattr(page, "timeline", None), "playhead_ms", 0) or 0)
        captions = any("cue_ids" in args for _tool, args in plan)
        trial = _Run(_detached(project, captions), lambda command: command.redo(), playhead)
        for number, (tool, args) in enumerate(plan, 1):
            try:
                trial.step(tool, copy.deepcopy(args))
            except BridgeError as error:
                if not numbered:
                    raise
                raise BridgeError("plan_failed", f"第 {number} 步（{tool}）没有通过：{error}。整个计划都没有应用。") from None
        stack = page.undo_stack
        run = _Run(project, stack.push, playhead, getattr(page, "_changed", None))
        stack.beginMacro(tr(label))
        try:
            for tool, args in plan:
                run.step(tool, copy.deepcopy(args))
        except BaseException:
            stack.endMacro()
            _discard_last(stack)
            raise
        stack.endMacro()
        _refresh(page, playhead, any(tool == "create_adjustment_layer" for tool, _args in plan))
        return run.done


def _writer(tool):
    def operation(self, project_id, revision, **args):
        return self._layer_edit(project_id, revision, tool, args)
    operation.__name__ = "op_" + tool
    return operation


for _tool in sorted(WRITES):
    setattr(LayerOperations, "op_" + _tool, _writer(_tool))
del _tool
