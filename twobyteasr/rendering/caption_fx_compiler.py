"""Lower the existing caption contracts to the browser-free CaptionFxSceneIR v1.

Positions are output pixels, unit displacements are ems and character indices
are Python Unicode offsets. A cut keeps the original clock of the cue. The
compiler never evaluates supplied code or forwards markup to the renderer.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from html import unescape
import json
import math
import re
from collections.abc import Mapping
from operator import itemgetter
from typing import NamedTuple

from ..caption_style.style_recipe import (
    FillSpec, StyleRecipe, VisualStyleRecipe, background_padding, normalize_glow_contract,
    normalize_shadow_contract, normalize_stroke_alignment,
)
from ..caption_style.text_marks import boundaries, heading_scale, runs


class Capability(NamedTuple):
    supported: bool
    reason: str = ""

    def __bool__(self):
        return self.supported


@dataclass(frozen=True)
class CaptionFxSceneIR:
    """Serializable compiled value. Failures contain no partially compiled cues."""

    width: int
    height: int
    fps_num: int
    fps_den: int
    duration_us: int
    cues: tuple[dict, ...]
    reason: str = ""
    version: int = 1
    phase: int = 0  # fractional origin, in units of 1/fps_num microseconds

    def frame_time_us(self, frame: int) -> int:
        if type(frame) is not int or frame < 0:
            raise ValueError("negative or non-integer frame index")
        return (frame * 1_000_000 * self.fps_den + self.phase + self.fps_num // 2) // self.fps_num

    def _wire(self) -> dict:
        """Private read-only view. Exported dictionaries must own their contents."""
        if self.reason:
            raise ValueError(self.reason)
        return dict(version=self.version, phase=self.phase, width=self.width, height=self.height,
                    fps_num=self.fps_num, fps_den=self.fps_den,
                    duration_us=self.duration_us, cues=list(self.cues))

    def to_dict(self) -> dict:
        return deepcopy(self._wire())

    def to_json(self) -> str:
        return json.dumps(self._wire(), sort_keys=True, ensure_ascii=False,
                          allow_nan=False, separators=(",", ":"))


def _only(keys, allowed, location):
    extra = set(keys) - set(allowed)
    if extra:
        raise ValueError(f"{location} 暂不支持 {', '.join(sorted(map(str, extra)))}")


def _bounded(value, low, high, label):
    n = float(value)
    if not low <= n <= high:
        raise ValueError(f"{label} 超出范围或非有限值")
    return n


def _guard(value, where="scene", depth=0):
    # Validate before legacy normalizers have a chance to drop unknown fields.
    if depth > 32:
        raise ValueError("场景嵌套过深")
    if type(value) in (int, bool, str) or value is None:
        return
    if isinstance(value, Mapping):
        for k, v in value.items():
            if k == "frames" and where.endswith(".units") and isinstance(v, (list, tuple)):
                # One bulk finite-number check per row. Never turn every number
                # into a recursive Mapping type check on the playback thread.
                for frame in v:
                    if not isinstance(frame, (list, tuple)) or not frame:
                        raise ValueError("动效帧格式无效")
                    if len(frame) == 2 and isinstance(frame[1], (list, tuple)):
                        finite = math.isfinite(frame[0]) and all(map(math.isfinite, frame[1]))
                    else:
                        finite = all(map(math.isfinite, frame))
                    if not finite:
                        raise ValueError("动效帧包含非有限值")
                continue
            key = str(k).casefold().replace("_", "").replace("-", "")
            markup_field = where == "scene.webTheme" or where == "scene" and ("cueHtml" in value or "cue_html" in value)
            if key in {"cuecss", "stagecss", "cuehtml", "stagehtml"} and markup_field:
                if not isinstance(v, str):
                    raise ValueError(f"{where}.{k} 网页字段无效")
                continue
            if key in {"code", "javascript", "js", "script", "customjs", "customcss",
                       "dom", "html", "css", "rawhtml", "rawcss", "typescript",
                       "component", "react", "expression", "shader", "wgsl"} or key.startswith("on") or key.endswith(
                           ("javascript", "script", "js", "dom", "html", "css", "scriptcode", "htmlcode")):
                raise ValueError(f"{where}.{k} 含自定义脚本或 DOM")
            _guard(v, f"{where}.{k}", depth+1)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _guard(v, where, depth+1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{where} 非有限值")
    elif value is not None and not isinstance(value, (str, float, int, bool)):
        raise ValueError(f"{where} 不是纯数据")


def _rgba(color, opacity=1.0):
    raw = str(color).lstrip("#")
    if len(raw) not in (6, 8) or not re.fullmatch("[a-fA-F0-9]+", raw):
        raise ValueError(f"颜色无效 {color!r}")
    a, r, g, b = bytes.fromhex(raw if len(raw) == 8 else "ff"+raw)
    return [r, g, b, round(a * _bounded(opacity, 0, 1, "opacity"))]


def _paint(value, opacity=1.0):
    if isinstance(value, Mapping):
        kind = value.get("type") or value.get("kind") or "solid"
        _only([kind], {"solid", "linear", "radial", "linear-gradient", "radial-gradient"}, "填充")
    fill = FillSpec.from_value(value)
    if fill.kind == "solid":
        return dict(kind="solid", colors=[_rgba(fill.color, opacity)], stops=[0.0], angle=0., radius=1.)
    stops = sorted(fill.to_dict()["stops"], key=lambda s: s["position"])
    if len(stops) > 8:
        raise ValueError("渐变色标多于 8 个")
    return dict(kind=fill.kind.split("-")[0], colors=[_rgba(s["color"], opacity) for s in stops],
                stops=[s["position"] for s in stops], angle=fill.angle, radius=fill.radius)


def _layer(kind, paint, radius=0., blur=0., x=0., y=0., opacity=1.):
    return dict(kind=kind, paint=_paint(paint, opacity), radius=radius,
                blur=blur, offset=[x, y])


def _layers(strokes, shadows, glow, scale):
    layers = []
    for shadow in shadows:
        s = normalize_shadow_contract(shadow)
        if s["enabled"]:
            layers.append(_layer("shadow", s.get("paint") or s["color"], s["spread"]*scale,
                                 s["blur"]*scale, s["offset_x"]*scale, s["offset_y"]*scale, s["opacity"]))
    g = normalize_glow_contract(glow)
    if g["enabled"]:
        layers.append(_layer("glow", g.get("paint") or g["color"], g["spread"]*scale,
                             g["radius"]*scale, opacity=min(1., g["opacity"]*g["intensity"])))
    for s in sorted(strokes, key=lambda item: float(item.get("width", 0)), reverse=True):
        normalize_stroke_alignment(s.get("alignment"))
        if s.get("enabled", True) and float(s.get("width", 0)) > 0:
            layers.append(_layer("stroke", s.get("paint") or s.get("color", "#000000"),
                                 float(s["width"])*scale, opacity=float(s.get("opacity", 1))))
    if len(layers) > 12:
        raise ValueError("描边与柔影合计多于 12 层")
    return layers


_PANELS = {
    "solid": "round", "rectangle": "round", "rounded_panel": "round", "rounded": "round", "round": "round",
    "cut": "cut", "bevel": "cut", "slanted": "cut", "slanted_panel": "cut",
    "cut_corner_panel": "cut", "cut_corner": "cut", "angled_plate": "cut", "label_strip": "cut", "paper": "paper",
    "pixel_panel": "pixel", "neon_frame": "neon", "hud": "hud",
}
_DECO = {
    "particle_lite": "particles", "particles": "particles", "scanline": "scan",
    "scanlines": "scan", "scan_sweep": "scan", "pixel_tiles": "tiles",
    "corner_brackets": "corners", "accent_line": "underline", "underline": "underline",
    "left_bracket": "left", "right_bracket": "right", "side_line": "left", "tape": "tape",
}


def _panel(bg, scale, base="#B0000000"):
    if not bg or not bg.get("enabled", False):
        return None
    kind = str(bg.get("type", bg.get("style", "solid"))).lower()
    _only([kind], _PANELS, "底板")
    _only(bg, {"enabled", "type", "style", "color", "fill", "paint", "opacity", "border", "marks",
               "padding", "padding_x", "padding_y", "paddingX", "paddingY", "radius", "gradient",
               "borderColor", "borderWidth", "texture", "shadow", "transform"}, "底板字段")
    if (bg.get("texture") or {}).get("type", "none") != "none" or bg.get("transform") or bg.get("shadow"):
        raise ValueError("底板纹理、变换或投影需网页合成")
    gradient = bg.get("gradient") or {}
    colors = gradient.get("colors", [])
    fill = bg.get("paint") or bg.get("fill") or bg.get("color") or base
    if len(colors) >= 2:
        fill = dict(type="linear", angle=90-float(gradient.get("angle", 0)),
                    stops=[dict(position=i/(len(colors)-1), color=c) for i, c in enumerate(colors)])
    border = bg.get("border") or {}
    return dict(kind=_PANELS[kind], paint=_paint(fill, bg.get("opacity", 1)),
                padding=[s*scale for s in background_padding(bg)],
                radius=float(bg.get("radius", 8))*scale,
                border=_rgba(border.get("color", bg.get("borderColor", "#00000000"))),
                border_width=float(border.get("width", bg.get("borderWidth", 0)))*scale)


def _particles(value):
    if not value or value.get("mode") == "off" or not value.get("count", 0):
        return None
    from ..caption_design.theme_motion import validate_atmosphere
    p = validate_atmosphere(dict(value))
    return {**p, "color": _rgba(p["color"]), "accent": _rgba(p["accent"])}


def _ranges(text, marks, family, px, bold, italic, spacing, focus=(), focus_color=None, zoom=1.):
    expanded = list(marks or ())
    for word in focus:
        if word:
            for m in re.finditer(re.escape(word), text):
                expanded.append(dict(start=m.start(), end=m.end(), highlight=True))
    result = []
    for a, b, attrs in runs(text, expanded) if expanded else [(0, len(text), {})]:
        if a == b:
            continue
        emphasis = bool(attrs.get("highlight"))
        color = attrs.get("color") or ((focus_color or "#FFD166") if emphasis else None)
        result.append(dict(start=a, end=b, family=str(attrs.get("font", family)),
                           bold=bool(attrs.get("bold", bold or attrs.get("heading"))),
                           italic=bool(attrs.get("italic", italic)),
                           size=px*heading_scale(attrs)*(zoom if emphasis else 1.),
                           spacing=spacing, color=_rgba(color) if color else None,
                           strike=bool(attrs.get("strike")), focus=emphasis))
    return result


# Decode only the explicit karaoke interchange form. Ordinary project text
# (including literal braces) is never treated as a program or as ASS.
_KTAG = re.compile(r"\{\\(?:k|K|kf)([0-9]{1,6})\}")


def karaoke_text(source: str) -> tuple[str, dict]:
    """Return plain text and centisecond-timed sweep regions, without guessing onsets."""
    tokens = _KTAG.split(source)
    if len(tokens) < 3 or any("{" in s or "}" in s for s in tokens[::2]):
        raise ValueError(r"仅接受 {\k数字} 或 {\kf数字} 逐段计时")
    result, spans, ms = tokens[0], [], 0
    for count, part in zip(tokens[1::2], tokens[2::2]):
        end = ms + int(count)*10
        if part:
            spans.append(dict(char_start=len(result), char_end=len(result)+len(part),
                              start_ms=ms, end_ms=end))
            result += part
        ms = end
    return result, dict(mode="karaoke_wipe", spans=spans, color="#FFD166")


def _us(ms):
    return math.floor(float(ms)*1000 + .5)


_LOOPS = {"loop_breathe", "loop_float", "loop_sway", "loop_swing", "loop_wave",
          "loop_heartbeat", "loop_bounce", "loop_shake", "loop_shine", "loop_halo", "loop_flicker"}
_MODES = {"line_motion", "word_pop", "word_current_pop", "word_punch", "karaoke_wipe",
          "karaoke_highlight", "word_current", "word_reveal", "word_float"}
_INK = {"karaoke_wipe", "karaoke_highlight", "word_current", "word_current_pop"}


def _unit_frames(plan, text):
    """Keep musical/word timing separate from presentation-only animation."""
    from ..caption_style.motion_catalog import strength_factor
    from ..caption_style.letter_motion import CHANNELS
    if not plan:
        return []
    mode = plan.get("mode", "line_motion")
    _only([mode], _MODES, "逐字效果")
    channels = list(plan.get("channels", CHANNELS))
    _only(channels, CHANNELS, "动效通道")
    if len(set(channels)) != len(channels):
        raise ValueError("动效通道重复")
    metadata = ("trail", "dust", "split", "outline", "scatter", "rgb", "ghost",
                "gx", "gy", "gs", "slice", "strips", "door")
    # Gather by channel name once per plan. Do not allocate a 31-entry
    # dictionary for every keyframe of every letter.
    order = ("opacity", "x", "y", "sx", "sy", "rotation", "blur", "halo", "ink",
             "reveal", "cut", "flash", "shine", "skew", "caret", "scale", "glow", *metadata)
    columns = {name: i for i, name in enumerate(channels, 1)}
    defaults = tuple(1. if k in {"opacity", "scale", "reveal", "sx", "sy"}
                     else -9. if k == "shine" else 0. for k in order)
    gather = itemgetter(*(columns.get(k, i+len(channels)+1) for i, k in enumerate(order)))
    complete = columns.keys() >= set(order)
    result = []
    units = plan.get("units") or plan.get("spans") or ()
    # Qt supplies visual order for bidi runs. Keep the timestamps and loops
    # attached to each unit; validate overlap in logical character order.
    import os
    if os.environ.get("TWOBYTEASR_MEDIA_RUNTIME") == "1":
        units = sorted(units, key=lambda unit: int(unit["char_start"]))
    for item in units:
        a, b = int(item["char_start"]), int(item["char_end"])
        if not 0 <= a < b <= len(text) or result and result[-1]["end"] > a:
            raise ValueError("逐字范围无效或重叠")
        cycle = None
        loop = item.get("loop")
        if loop:
            _only([loop["type"]], _LOOPS, "循环效果")
            cycle = dict(kind=loop["type"], period=max(120000, _us(loop.get("duration", 1200))),
                         start=_us(loop["start"])-_us(loop.get("offset", 0)),
                         end=_us(loop["end"])-_us(loop.get("offset", 0)),
                         amount=strength_factor(loop.get("k", loop.get("strength", "medium"))),
                         a=loop.get("a", 0), b=loop.get("b", 1))
        frames = {}
        for row in item.get("frames", []):
            if len(row) != len(channels)+1:
                raise ValueError("关键帧长度与通道不符")
            values = gather(row if complete else tuple(row)+defaults)
            if any(values[17:]):
                key = next(k for k, v in zip(metadata, values[17:]) if v)
                raise ValueError(f"逐字通道 {key} 需要旧合成器")
            # Fixed v1 order, shared with src/motion.rs. Fractions, em, degrees.
            pose = list(values[:15])
            pose[3] *= values[15]
            pose[4] *= values[15]
            pose[7] = max(pose[7], values[16])
            if mode not in _INK:
                pose[8] = 0
            frames[_us(row[0])] = pose
        if not frames:
            start, end = _us(item["start_ms"]), _us(item["end_ms"])
            if mode not in _INK | {"word_reveal"} or end < start:
                raise ValueError("逐字时间或动作无效")
            rest = [1, 0, 0, 1, 1, 0, 0, 0, 0, 1, 0, 0, -9, 0, 0]
            before, active = rest.copy(), rest.copy()
            if mode == "word_reveal":
                before[0] = 0
            else:
                active[8] = 1
            if mode == "karaoke_wipe":
                frames = {start: before, max(start+1, end): active}
            else:
                frames = {start-1: before, start: active}
                if mode == "word_current":
                    frames.update({end-1: active, end: before})
        result.append(dict(start=a, end=b, frames=[[k, frames[k]] for k in sorted(frames)], cycle=cycle))
    return result


def _phase_keyframes(parts, duration):
    """MotionRecipe t is local to a phase. Anchor the last exit key at EOF."""
    lanes = {}
    cursor = 0.
    for phase, part in parts.items():
        points = part.get("keyframes", [])
        if not points:
            if part.get("type", "none") != "none":
                raise ValueError("预设与局部关键帧混排")
            continue
        _only(part, {"type", "keyframes", "duration", "duration_ms"}, "关键帧段")
        if part.get("type", "none") not in ("keyframes", "none"):
            raise ValueError("关键帧与其他动画不可同时驱动一个段")
        times = [_bounded(point["t"], 0, 30000, "keyframe.t") for point in points]
        if any(a >= b for a, b in zip(times, times[1:])):
            raise ValueError("关键帧时间需要严格递增")
        length = max(times[-1], float(part.get("duration_ms", part.get("duration", 0))))
        start = duration-length if phase == "exit" else cursor
        if start < cursor or start+length > duration:
            raise ValueError("动效关键帧超出原句时间")
        cursor = start+length
        for point, local in zip(points, times):
            _only(point, {"t", "easing", "x", "y", "rotation", "scale", "scaleX", "scaleY",
                          "opacity", "blur"}, "关键帧属性")
            for prop, value in point.items():
                if prop in ("t", "easing"):
                    continue
                name = {"scaleX": "scale_x", "scaleY": "scale_y"}.get(prop, prop)
                time_ms = start+local
                lane = lanes.setdefault(name, {})
                v = _bounded(value, -100000., 100000., prop)
                if time_ms in lane and lane[time_ms]["value"] != v:
                    raise ValueError("同一时刻的关键帧冲突")
                lane[time_ms] = dict(timeMs=time_ms, value=v, easing=point.get("easing", "linear"))
    if not lanes:
        raise ValueError("没有可采样的关键帧")
    return dict(tracks=[dict(target="group", property=key, keyframes=list(lane.values()))
                        for key, lane in lanes.items()])


def _catalog(text, motion, duration):
    from ..caption_style.motion_catalog import RICH_ENTRY, RICH_EXIT
    from ..caption_style.letter_motion import choreograph
    from ..caption_style.effect_dsl import validate_effect
    from ..caption_style.motion_application import native_motion_graph
    if not motion or motion.get("mode") == "none":
        return {}, {}
    if motion.get("graph"):
        return {}, motion["graph"]
    if motion.get("preset") not in (None, "", "none"):
        from ..caption_style.effect_dsl import builtin_effects
        if motion["preset"] not in builtin_effects():
            raise ValueError(f"动效预设 {motion['preset']} 需网页合成")
        from ..caption_style.style_recipe import _apply_motion_controls
        motion = _apply_motion_controls(builtin_effects()[motion["preset"]], motion)
    parts = {k: motion.get(k) or {} for k in ("entrance", "hold", "exit")}
    parts["entrance"] = motion.get("entry") or parts["entrance"]
    if any(isinstance(p, Mapping) and p.get("keyframes") for p in parts.values()):
        return {}, _phase_keyframes(parts, duration)
    raw = {}
    for stage, alias in (("entry", "entrance"), ("exit", "exit"), ("loop", "hold")):
        part = motion.get(stage) or motion.get(alias) or {"type": "none"}
        if isinstance(part, str):
            part = {"type": part}
        if part.get("keyframes"):
            raise ValueError("循环关键帧需转换为 motionGraph")
        if "duration_ms" in part:
            part = dict(part)
            part["duration"] = part.pop("duration_ms")
        if part.get("type", "none") != "none":
            raw[stage] = part
    if not raw:
        return {}, {}
    effect = validate_effect(raw)
    entry, leave = effect["entry"], effect["exit"]
    loop = effect.get("loop") or {}
    data = dict(mode="line_motion", text=text, duration_ms=duration, spans=[],
                entry_ms=entry.get("duration", 0) if entry["type"] != "none" else 0,
                exit_ms=leave.get("duration", 0) if leave["type"] != "none" else 0,
                composed_loop=loop.get("type", "none") != "none", loop_effect=loop)
    if entry["type"] in RICH_ENTRY:
        data["rich_entry"] = entry
    if leave["type"] in RICH_EXIT:
        data["rich_exit"] = leave
    from ..caption_style.word_animation import WORD_MODES
    if entry["type"] in WORD_MODES | {"emphasis"}:
        raise ValueError("逐词效果缺少语音时序")
    _only([entry["type"]], RICH_ENTRY | {"none", "pop", "scale", "fade", "slide", "soft_fade",
          "soft_pop", "float_up", "drop_in", "slide_soft", "blur_reveal", "punch", "bounce_lite"}, "入场")
    _only([leave["type"]], RICH_EXIT | {"none", "scale", "pop", "soft_pop", "punch", "bounce_lite",
          "fade", "soft_fade"}, "退场")
    return (choreograph(data) if data.get("rich_entry") or data.get("rich_exit")
            or data["composed_loop"] else {}), native_motion_graph(effect, duration)


def _segment(target, prop, begin, end, v0, v1, ease, *, repeat=0, yoyo=False,
             stagger=None, cycle=0, initial=False):
    return dict(target=target, prop=prop, begin=begin, end=end, v0=v0, v1=v1,
                ease=ease, repeat=repeat, yoyo=yoyo, cycle=cycle, initial=initial,
                stagger=_us((stagger or {}).get("amountMs", 0)),
                group=(stagger or {}).get("groupSize", 1), order=(stagger or {}).get("order", "forward"))


_GRAPH_EASE = {
    "linear": "none", "step": "steps(1)", "glitch": "steps(1)", "ease-in": "power1.in",
    "ease-out": "power1.out", "easeoutexpo": "expo.out", "ease-out-expo": "expo.out",
    "ease-in-out": "power2.inOut", "easeinoutcubic": "power2.inOut", "ease-in-out-cubic": "power2.inOut",
    "overshoot": "back.out", "easeoutback": "back.out", "ease-out-back": "back.out",
    "impact": "impact", "impactcurve": "impact", "spring": "spring", "damped-spring": "spring",
    "dampedspring": "spring",
}


def _graph_segments(graph, motion, scale, duration):
    if graph and graph.get("motionGraph", {}).get("tracks"):
        from ..caption_design.visual_design_graph import normalize_motion_graph_to_cue
        motion = normalize_motion_graph_to_cue(graph, duration).to_dict()["motionGraph"]
    if motion.get("staggerMs"):
        raise ValueError("图层独立延迟未迁移")
    result = []
    targets = {"group": "group", graph.get("textLayer", {}).get("id", "text"): "text",
               graph.get("panelLayer", {}).get("id", "panel"): "panel"}
    for t in motion.get("tracks", []):
        _only([t["target"]], targets, "图层目标")
        prop = t["property"]
        _only([prop], {"x", "y", "scale", "rotation", "opacity", "blur", "scale_x", "scale_y"}, "图层属性")
        factor = scale if prop in ("x", "y", "blur") else 1.
        prop = {"scale_x": "sx", "scale_y": "sy"}.get(prop, prop)
        points = t["keyframes"]
        if not points:
            raise ValueError("空关键帧")
        for a, b in zip(points, points[1:] or points):
            ease = str(b.get("easing", "linear")).lower().replace("_", "-")
            _only([ease], _GRAPH_EASE, "缓动曲线")
            result.append(_segment(targets[t["target"]], prop, _us(a["timeMs"]), _us(b["timeMs"]),
                                   a["value"]*factor, b["value"]*factor, _GRAPH_EASE[ease]))
        if t.get("postBehavior") == "RESET":
            ms = _us(points[-1]["timeMs"])+1
            rest = float(prop in ("opacity", "scale", "sx", "sy"))
            result.append(_segment(targets[t["target"]], prop, ms, ms, rest, rest, "none"))
    return result


_KIT_TARGETS = {
    ".kit-body": "group", ".kit-shake": "group", ".cap-type": "text",
    ".cap-type .wt-w": "words", ".cap-type .wt-focus": "focus",
    ".kit-box": "panel", ".kit-paper": "panel", ".kit-haze": "panel", ".kit-panel": "panel",
    ".kit-dither": "tiles", ".kit-cursor": "cursor", ".kit-scan": "scan",
    ".kit-tape-a": "tape_l", ".kit-tape-b": "tape_r", ".kit-edge": "edge",
    ".kit-tube-a": "left", ".kit-tube-b": "right",
    ".kit-corner-a": "left", ".kit-corner-b": "right",
    ".kit-tick-a": "tick_l", ".kit-tick-b": "tick_r",
    ".kit-ticks": "ticks", ".kit-chip": "chip",
}
_WEB_PROPS = {
    "opacity": "opacity", "x": "x", "y": "y", "rotation": "rotation",
    "scaleX": "sx", "scaleY": "sy", "--caption-reveal": "reveal",
    "--caption-glow": "halo", "--caption-sheen": "shine", "--caption-progress": "ink",
    "skewX": "skew", "backgroundPositionX": "x", "clipPath": "clip_y",
    "--pixel-progress": "pixel",
}


def _web_tracks(cue, spec, targets, scale, duration):
    from ..caption_design.motion_ownership import motion_schedule
    if spec.get("template"):
        raise ValueError("MotionSpec 动态模板需要浏览器")
    seen = set()
    timetable = motion_schedule(spec, duration)
    for schedule in sorted(timetable, key=lambda s: s["start_tick"]):
        t = spec["tracks"][schedule["track_index"]]
        _only([t["selector"]], targets, "DOM 选择器")
        target = targets[t["selector"]]
        if t.get("wiggle") or (t.get("stagger") and target != "words"):
            raise ValueError("未迁移的扰动或分组动画")
        _only(t["from"], _WEB_PROPS, "MotionSpec 属性")
        if target not in {"group", "text", "panel", "words", "focus", *cue["decorations"]}:
            raise ValueError(f"主题中没有 {target} 图层")
        for prop, v0 in t["from"].items():
            v1 = t["to"][prop]
            key = _WEB_PROPS[prop]
            if key in {"reveal", "ink", "shine", "pixel", "halo"} and target not in ("group", "text"):
                raise ValueError(f"{target} 尚不支持 {prop}")
            if prop == "clipPath" and target != "panel":
                raise ValueError("仅已知底板支持裁剪路径")
            if prop == "clipPath":
                supported = {"inset(50% 0% 50% 0%)": 0., "inset(0% 0% 0% 0%)": 1.}
                _only([v0, v1], supported, "裁剪路径")
                v0, v1 = supported[v0], supported[v1]
            if prop == "backgroundPositionX" and target != "scan":
                raise ValueError("仅扫描光支持背景位移")
            if key == "pixel":
                p = t["pixels"]
                if target not in ("text", "group") or p.get("surface", "text") not in ("whole", "text"):
                    raise ValueError("仅支持文字像素聚散")
                params = dict(mode=p["mode"], block=p["blockSize"]*scale, seed=p["seed"],
                              intensity=p["intensity"], direction=p.get("direction", 1))
                if cue["pixels"] and params != cue["pixels"]:
                    raise ValueError("像素聚散参数不一致")
                cue["pixels"] = params
                if t["phase"] == "resolve":
                    v0, v1 = 1., 0.
            factor = scale if key in ("x", "y") else .01 if key == "shine" else 1.
            begin, end = schedule["start_tick"], schedule["end_tick"]
            if schedule["short_cue_settled"] or schedule.get("omitted_for_duration"):
                if schedule["short_cue_settled"] and (target, key) in seen and t["phase"] != "build":
                    continue
                v0 = v1 = v1 if t["phase"] == "build" else v0
                begin = end = 0
            cue["tracks"].append(_segment(
                target, key, begin, end, v0*factor, v1*factor,
                t["ease"], repeat=schedule["repeat"], yoyo=schedule["yoyo"],
                cycle=_us(schedule.get("cycle_ms", 0)), stagger=t.get("stagger"),
                initial=(target, key) not in seen))
            seen.add((target, key))
    exits = [s["end_tick"] for s in timetable if s["phase"] == "resolve"
             and not s["short_cue_settled"] and not s.get("omitted_for_duration")]
    if spec["version"] >= 2 and exits:
        # Clear the entire web root, including atmosphere and decorations.
        end = max(exits)
        cue["tracks"].append(_segment("group", "opacity", end, end, 0., 0., "none"))
    cue["particles"] = _particles(spec.get("atmosphere"))


def _simple_web(markup, css):
    """Recognize one semantic element with token-only typography, never arbitrary CSS."""
    match = re.fullmatch(r'<(div|span) class="([\w-]+)"(?: data-semantic-text="true")?>'
                         r'\{\{(text|words)\}\}</\1>', markup)
    if not match:
        raise ValueError("自定义 DOM 结构需保留网页渲染")
    selector = "."+match[2]
    rules = re.fullmatch(re.escape(selector)+r"\s*\{([^{}]*)\}", css)
    allowed = {"font-family:var(--wt-font)", "font-size:var(--wt-size)", "font-weight:var(--wt-weight)",
               "font-style:var(--wt-slant)", "color:var(--wt-color)", "text-align:center",
               "letter-spacing:var(--wt-spacing)", "white-space:pre-wrap"}
    if not rules or any(re.sub(r"\s+", "", x) not in allowed for x in rules[1].split(";") if x.strip()):
        raise ValueError("自定义 CSS 需保留网页渲染")
    targets = {selector: "text"}
    if match[3] == "words":
        targets.update({selector+" .wt-w": "words", ".wt-w": "words"})
    return targets


def _web(cue, raw, width, height, marks, placement, duration):
    from ..caption_design.caption_kits import compose
    from ..caption_design.web_theme import WebThemeDocument
    _only(raw, {"schema", "version", "name", "id", "concept", "palette", "stageHtml", "stageCss",
                "cueHtml", "cueCss", "notes", "appearance", "motionSpec",
                "cue_html", "cue_css", "stage_html", "stage_css"}, "WebTheme")
    theme = WebThemeDocument.from_dict(deepcopy(raw)).to_dict()
    if theme["stageHtml"] or theme["stageCss"] or not theme.get("motionSpec"):
        raise ValueError("自定义舞台或 CSS 动画需要网页渲染")
    if any(raw.get(k, theme[k]).strip() != theme[k].strip() for k in ("cueHtml", "cueCss")):
        raise ValueError("DOM/CSS 清洗会改变原场景")
    app = theme.get("appearance", {})
    p = theme["palette"]
    scale = height/1080
    px = app.get("fontSize", 60)*scale
    html, css = theme["cueHtml"], theme["cueCss"]
    match = re.match(r'<div class="kit-layout kit-([\w-]+)">', html)
    kit, focus, tilt = "", [], 0.
    accent = p.get("accent") or p.get("primary") or "#FFD166"
    secondary = p.get("secondary") or "#4FCFFF"
    ink, base = p.get("text") or "#FFFFFF", p.get("background") or "#121420"
    layers, decor, bg = [], [], None
    spacing = float(app.get("letterSpacing", 0))*scale
    if match:
        kit = match[1]
        _only([kit], {"neon", "pixel", "hud", "sticker", "variety"}, "设计套件")
        emphasis = re.search(r'data-emphasis="([^"]*)"', html)
        focus = unescape(emphasis[1]).split("|") if emphasis else []
        angle = re.search(r"\.kit-tilt\{transform:rotate\(([-\d.]+)deg\)\}", css)
        tilt = float(angle[1]) if angle else 0.
        reference = compose(dict(version=11, kit=kit, palette=dict(ink=ink, base=base,
            accent=accent, accent2=secondary), fontSize=app["fontSize"], tilt=tilt, emphasis=focus))
        # The name, id and class alone are never proof of an unmodified kit.
        if html != reference["cueHtml"] or css != reference["cueCss"].strip():
            raise ValueError(f"{kit} 有自定义 DOM/CSS")
        targets = _KIT_TARGETS
        spacing = px*{"neon": .06, "hud": .045, "pixel": .04, "variety": .08, "sticker": .03}[kit]
        if kit == "neon":
            layers = [_layer("glow", accent, blur=px*r, opacity=a)
                      for r, a in ((.65, .55), (.28, .8), (.11, 1.))]
            bg = ("neon", base, .22, .7, .32, 0., .75)
            decor = ["left", "right"]
        elif kit == "variety":
            layers = [_layer("shadow", secondary, .09*px, 0, .06*px, .085*px),
                      _layer("stroke", "#FFFFFF", .09*px), _layer("stroke", base, .06*px)]
            decor = ["tick_l", "tick_r"]
        elif kit == "pixel":
            bg = ("pixel", base, .32, .65, .15, .05, 1.)
            layers = [_layer("shadow", "#000000", 0, 0, 0, .06*px)]
            decor = ["tiles", "cursor"]
        elif kit == "hud":
            bg = ("hud", base, .3, .72, .24, .022, .93)
            layers = [_layer("shadow", secondary, x=-.024*px),
                      _layer("shadow", accent, x=.024*px)]
            decor = ["edge", "left", "right", "ticks", "chip", "scan"]
        elif kit == "sticker":
            bg = ("paper", base, .32, .8, .1, .075, 1.)
            decor = ["tape_l", "tape_r"]
    else:
        targets = _simple_web(html, css)
        ink = app.get("color", ink)
        for field in ("stroke2", "stroke"):
            radius = float(app.get(field+"Width", 0))*scale
            if radius:
                layers.append(_layer("stroke", app.get(field+"Color", "#000000"), radius))
    if bg:
        kind, color, py, pad, r, edge, opacity = bg
        cue["panel"] = dict(kind=kind, paint=_paint(color, opacity), padding=[py*px, pad*px]*2,
                            radius=r*px, border_width=edge*px,
                            border=_rgba("#FFFFFF" if kit == "sticker" else accent))
    x = .5 + placement.get("x", .5)-placement.get("originX", .5)
    y = .924 + placement.get("y", .5)-placement.get("originY", .5)
    family = str(app.get("fontFamily") or "Source Han Sans SC Medium").split(",")[0].strip(" '\"")
    cue.update(kit=kit or "text", accent=_rgba(accent), secondary=_rgba(secondary), paint=_paint(ink),
               layers=layers, decorations=decor, position=[x*width, y*height], anchor=[.5, 1.],
               transform=[placement.get("scaleX", 1.), placement.get("scaleY", 1.),
                          tilt+placement.get("rotation", 0.)],
               line_height=px*1.34, max_width=.77*width,
               runs=_ranges(cue["text"], marks, family, px, app.get("fontWeight", 700) >= 700,
                            app.get("italic", False), spacing, focus,
                            {"neon": "#FFFFFF", "sticker": ink, "hud": base}.get(kit, accent),
                            {"sticker": 1.14, "variety": 1.30}.get(kit, 1.)))
    _web_tracks(cue, theme["motionSpec"], targets, scale, duration)


def _theme_marks(rows):
    flags = {"wt-b": "bold", "wt-i": "italic", "wt-hl": "highlight", "wt-s": "strike"}
    for a, b, classes, color, family in rows or ():
        mark = dict(start=a, end=b)
        for name in classes.split():
            if name in flags:
                mark[flags[name]] = True
            elif name.startswith("wt-h"):
                mark["heading"] = int(name[4:])
        if color:
            mark["color"] = color
        if family:
            mark["font"] = family
        yield mark


def _cue(source, width, height, text, duration, marks, plan, motion, karaoke, *, prepared_units=None):
    from ..caption_style.visual_snapshot import VisualCueSnapshot
    from ..caption_design.web_theme import WebThemeDocument
    snap = source if isinstance(source, VisualCueSnapshot) else None
    if snap:
        if snap.onscreen_plate or snap.caption_keys or snap.caption_opacity != 1.:
            raise ValueError("画面文字底板或独立字幕变换需由原合成器处理")
        source, text, marks = snap.style_recipe, snap.text, snap.text_marks
        duration = snap.end_ms-snap.start_ms
        plan, motion = snap.word_animation, snap.motion_recipe
    elif isinstance(source, VisualStyleRecipe):
        source = deepcopy(source).to_style_recipe().to_dict()
    elif isinstance(source, StyleRecipe):
        source = source.to_dict(validate=False)
    elif isinstance(source, WebThemeDocument):
        source = deepcopy(source).to_dict()
    if not isinstance(source, Mapping):
        raise ValueError("请输入配方、网页主题或字幕快照")
    _guard(source)
    if "engine_requirement" in source:
        source = VisualStyleRecipe(**deepcopy(dict(source))).to_style_recipe().to_dict()
    if source.get("schema") == "2byte.web-visual-theme" or "cueHtml" in source or "cue_html" in source:
        source = {"name": "Web", "webTheme": source}
    _guard(motion)
    if prepared_units is None:
        _guard(plan)
    if source.get("webTheme"):
        # Inspect the unmodified document, before any sanitization.
        raw = source["webTheme"]
    else:
        raw = None
    recipe = StyleRecipe.from_dict(source)
    typ, layout = recipe.typography, recipe.layout
    if duration <= 0:
        raise ValueError("字幕时长需为正")
    if karaoke:
        if marks or plan:
            raise ValueError("带标签的时间源不可覆盖已有时序或标记")
        text, plan = karaoke_text(text)
    if recipe.ass.enabled and recipe.ass.tags:
        if plan or not all(str(t["name"]).lstrip("\\").lower() in ("k", "kf") for t in recipe.ass.tags):
            raise ValueError("ASS 覆盖与现有动作不兼容")
        edges = boundaries(text)
        if len(edges)-1 != len(recipe.ass.tags):
            raise ValueError("ASS k 时值与可见字簇数不符")
        times = [0.]
        for tag in recipe.ass.tags:
            times.append(times[-1] + 10*float(tag["value"]))
        plan = dict(mode="karaoke_wipe", color="#FFD166", spans=[
            dict(char_start=a, char_end=b, start_ms=t0, end_ms=t1)
            for a, b, t0, t1 in zip(edges, edges[1:], times, times[1:])])
    if len(text) > 4096:
        raise ValueError("单条超过 4096 字")
    cue = dict(id=str(snap.cue_id if snap else "caption"), text=text, start_us=0, end_us=_us(duration),
               duration_us=_us(duration), offset_us=0, panel=None, decorations=[], particles=None,
               pixels=None, units=[], tracks=[], kit="", accent=_rgba("#FFD166"),
               secondary=_rgba("#31DCFF"), ink=_rgba("#FFD166"))
    if raw:
        if plan:
            raise ValueError("网页主题和独立逐字计时不可混合")
        if snap and snap.theme_marks:
            marks = list(_theme_marks(snap.theme_marks))
        _web(cue, raw, width, height, marks, layout.get("webPlacement") or {}, duration)
        return cue
    graph, fx = recipe.visual_graph, recipe.effects
    if graph.get("effectLayers") or fx.get("visualEffects"):
        raise ValueError("额外特效图层需要网页渲染")
    _only(fx, {"glow", "shadow", "shadows", "visualEffects", "decorations", "atmosphere",
               "blur", "texture", "mask"}, "效果")
    if (fx.get("blur") or (fx.get("mask") or {}).get("type", "none") != "none"
            or (fx.get("texture") or {}).get("type", "none") != "none" or typ.get("underline")):
        raise ValueError("自定义遮罩、模糊、纹理或下划线尚未原生化")
    res_x = snap.playres_x if snap else int(layout.get("playResX", 1920))
    res_y = snap.playres_y if snap else int(layout.get("playResY", 1080))
    scale = width/res_x
    if snap:
        x, y, ax, ay = snap.position_x, snap.position_y, snap.anchor_x, snap.anchor_y
        sx, sy, rotation = snap.scale_x, snap.scale_y, snap.rotation
        family, size, bold = snap.font_family, snap.font_size, snap.font_weight >= 700
        italic, spacing = snap.italic, snap.letter_spacing
        strokes, shadow, glow = snap.strokes, snap.shadow, snap.glow
        paint = snap.fill
    else:
        row, col = divmod(int(layout.get("alignment", 2))-1, 3)
        ax, ay = col*.5, 1-row*.5
        x = layout.get("positionX", [layout.get("marginL", 50), res_x/2, res_x-layout.get("marginR", 50)][col])
        y = layout.get("positionY", [res_y-layout.get("marginV", 80), res_y/2, layout.get("marginV", 80)][row])
        sx, sy = (float(typ.get(k, 100))/100 for k in ("scaleX", "scaleY"))
        rotation = float(layout.get("rotation", 0))
        family, size = typ.get("fontFamily", "Source Han Sans SC Medium"), float(typ.get("fontSize", 60))
        bold = typ.get("bold", typ.get("fontWeight", 400) >= 700)
        italic, spacing = typ.get("italic", False), float(typ.get("spacing", 0))
        strokes = recipe.outline.get("layers") or [dict(recipe.outline,
            color=recipe.outline.get("color", recipe.colors.get("outline", "#000000")))]
        shadow, glow = recipe.outline.get("shadow", fx.get("shadow", 0)), fx.get("glow", {})
        paint = recipe.colors.get("fill", "#FFFFFF")
    px = size*scale
    bg = recipe.background
    panel = graph.get("panelLayer") or {}
    if panel:
        primitive = panel["primitive"].lower()
        if primitive == "none":
            bg = {}
        else:
            bg = dict(panel.get("params") or {}, enabled=True, type=primitive)
    decor = list(recipe.background.get("marks", [])) + list(fx.get("decorations", []))
    decor += [d["primitive"] for d in graph.get("decorationLayers", [])]
    for item in decor:
        key = str(item["type"] if isinstance(item, Mapping) else item).lower()
        _only([key], _DECO, "装饰")
        if _DECO[key] not in cue["decorations"]:
            cue["decorations"].append(_DECO[key])
    particles = fx.get("atmosphere")
    if "particles" in cue["decorations"]:
        cue["decorations"].remove("particles")
        particles = particles or dict(mode="dust", count=28, wind=.15, seed=17,
                                     color="#FFFFFF", accent="#FFC16B")
    if graph.get("motionGraph", {}).get("tracks"):
        graph_motion = graph["motionGraph"]
    else:
        extra, graph_motion = _catalog(text, motion or recipe.motion, duration)
        if plan and extra:
            raise ValueError("重复的逐字动画来源")
        plan = plan or extra
    highlight = recipe.word_highlight
    terms = highlight.get("terms") or []
    if highlight.get("mode", "none") not in ("none", "terms", "keyword", "keywords"):
        raise ValueError("高级关键词动画需原渲染器")
    cue.update(
        position=[float(x)*scale, float(y)*height/res_y], anchor=[ax, ay],
        transform=[sx, sy, rotation], paint=_paint(paint),
        line_height=float(layout.get("lineHeightPx") or size*typ.get("lineSpacing", 1.28))*scale,
        max_width=float(layout.get("maxWidthPx") or res_x*.92)*scale,
        runs=_ranges(text, marks, family, px, bold, italic, spacing*scale, terms, highlight.get("color")),
        layers=_layers(strokes, [shadow, *(fx.get("shadows") or ())], glow, scale),
        panel=_panel(bg, scale, recipe.colors.get("background", "#B0000000")),
        tracks=_graph_segments(graph, graph_motion, scale, duration),
        units=prepared_units if prepared_units is not None else _unit_frames(plan, text),
        ink=_rgba((plan or {}).get("color", "#FFD166")),
        particles=_particles(particles),
    )
    return cue


def _scene(width, height, fps, duration_ms, cues, origin_ms=0):
    width, height = int(width), int(height)
    if not (0 < width <= 8192 and 0 < height <= 8192 and width*height <= 33_554_432):
        raise ValueError("原生画幅上限为 8192 边长与 32M 像素")
    rate = Fraction(str(fps)).limit_denominator(1_000_000)
    if not 0 < rate <= 240 or not 0 < duration_ms <= 86_400_000:
        raise ValueError("帧率或时长无效")
    for cue in cues:
        if any(not 1 <= r["size"] <= 768 for r in cue["runs"]):
            raise ValueError("字形字号超出 1–768 px")
        if any(l["radius"] > 128 or l["blur"] > 192 for l in cue["layers"]):
            raise ValueError("描边或柔影超出图集支持范围")
        if len({(l["blur"], l["radius"]) for l in cue["layers"] if l["blur"] > 0}) > 4:
            raise ValueError("单条字幕超过四种独立高斯核")
        if len(cue["units"]) > 4096 or len(cue["tracks"]) > 4096:
            raise ValueError("动效轨道数过多")
    # Round once on the absolute timeline. Keeping the sub-microsecond
    # remainder avoids a one-tick drift when a clip starts on e.g. frame 2/60.
    origin = _us(origin_ms)
    phase = math.floor((Fraction(str(origin_ms))*1000-origin)*rate.numerator+Fraction(1, 2))
    phase = min((rate.numerator-1)//2, max(-(rate.numerator//2), phase))
    return CaptionFxSceneIR(width, height, rate.numerator, rate.denominator,
                            _us(origin_ms+duration_ms)-origin, tuple(cues), phase=phase)


def _rejected(error):
    return CaptionFxSceneIR(0, 0, 1, 1, 0, (), str(error) or type(error).__name__)


_INVALID = (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, RecursionError)


def compile_caption_fx_scene(source, *, width=None, height=None, fps=None, text="",
                             duration_ms=3000, marks=(), word_animation=None, motion=None,
                             translation="", karaoke=False) -> CaptionFxSceneIR:
    """Compile one *cue-local* scene. An explicit second line follows the same clock.

    Accepts a VisualCueSnapshot, StyleRecipe, WebThemeDocument or their recipe
    dictionaries. A project uses its already materialized language companions.
    """
    try:
        resolution = getattr(source, "resolution", (1920, 1080))
        w = int(resolution[0] if width is None else width)
        h = int(resolution[1] if height is None else height)
        rate = (getattr(source, "fps", 60) or 60) if fps is None else fps
        cue = _cue(source, w, h, str(text), duration_ms, marks, word_animation, motion, karaoke)
        if translation:
            if cue["kit"] or not cue["runs"]:
                raise ValueError("请使用项目的独立双语图层")
            a = len(cue["text"])+1
            cue["text"] += "\n"+str(translation)
            cue["runs"].append(dict(cue["runs"][0], start=a-1, end=len(cue["text"]),
                                    size=cue["runs"][0]["size"]*.72, strike=False, color=None, focus=False))
        return _scene(w, h, rate, cue["duration_us"]/1000, [cue])
    except _INVALID as exc:
        return _rejected(exc)


def compile_caption_fx_project(project, *, width, height, fps, start_ms=0,
                               duration_ms=None, advanced_only=False) -> CaptionFxSceneIR:
    """Freeze visible intervals once, sharing Studio's collision and bilingual layout."""
    from copy import copy
    from ..caption_style.bilingual_layout import materialize_display_project
    from ..caption_style.caption_parents import Carriers
    from ..caption_style.collision_layout import project_layout_schedule, shifted_snapshot, visible_subtitle_cues
    from ..caption_style.style_recipe import route_recipe
    from ..caption_style.style_resolution import recipe_for_cue
    from ..caption_style.visual_snapshot import build_visual_cue_snapshot
    try:
        project = copy(materialize_display_project(project))
        project.cues = visible_subtitle_cues(project)
        schedule = project_layout_schedule(project)
        carriers = Carriers(project).among(project.cues)
        if duration_ms is None:
            duration_ms = project.media.duration_ms-start_ms
        end_ms = start_ms+duration_ms
        cues = []
        for row in project.cues:
            if row.end_ms <= start_ms or row.start_ms >= end_ms:
                continue
            payload = recipe_for_cue(project.style_recipes, row)
            if advanced_only and (not payload or route_recipe(payload).engine != "remotion"):
                continue
            if carriers.get(row.id):
                raise ValueError("跟随父图层的字幕需原合成器")
            _guard(payload)
            snap = build_visual_cue_snapshot(project, row.id, resolved_cue=row, width=width, height=height, fps=fps)
            for a, b, offset in schedule.get(row.id, [(row.start_ms, row.end_ms, 0.)]):
                a, b = max(a, start_ms), min(b, end_ms)
                if a < b:
                    cue = _cue(shifted_snapshot(snap, offset), width, height, "", b-a, (), None, None, False)
                    cue.update(start_us=_us(a)-_us(start_ms), end_us=_us(b)-_us(start_ms),
                               offset_us=_us(a)-_us(row.start_ms))
                    cues.append(cue)
        return _scene(width, height, fps, duration_ms, cues, origin_ms=start_ms)
    except _INVALID as exc:
        return _rejected(exc)


def _validate_ir(data):
    _only(data, {"version", "phase", "width", "height", "fps_num", "fps_den", "duration_us", "cues"}, "IR")
    if data["version"] != 1:
        raise ValueError(f"不支持 CaptionFxSceneIR v{data['version']}")
    _guard(data)
    _scene(data["width"], data["height"], Fraction(data["fps_num"], data["fps_den"]),
           data["duration_us"]/1000, data["cues"])
    for c in data["cues"]:
        _only(c, {"id", "text", "start_us", "end_us", "offset_us", "duration_us", "position",
                  "anchor", "transform", "line_height", "max_width", "runs", "paint", "layers",
                  "panel", "decorations", "particles", "pixels", "units", "tracks", "kit", "accent",
                  "secondary", "ink"}, "字幕场景")
        if not 0 <= c["start_us"] < c["end_us"] <= data["duration_us"]:
            raise ValueError("字幕可见区间无效")
        _only([c["kit"]], {"", "text", "neon", "pixel", "hud", "sticker", "variety"}, "套件")
        _only(c["decorations"], {*_DECO.values(), *_KIT_TARGETS.values()}, "装饰")
        for layer in c["layers"]:
            _only([layer["kind"]], {"shadow", "stroke", "glow"}, "文字层")
        if c.get("panel"):
            _only([c["panel"]["kind"]], set(_PANELS.values()), "底板")
        for t in c["tracks"]:
            _only([t["target"]], {"group", "panel", "text", "words", "focus", *c["decorations"]}, "目标")
            _only([t["prop"]], {"scale", "blur", *_WEB_PROPS.values()}, "动画")
        for u in c["units"]:
            if u.get("cycle"):
                _only([u["cycle"]["kind"]], _LOOPS, "循环")


def supports_native_caption_fx(scene, **options) -> Capability:
    """Usable both as a predicate and as a (supported, reason) result."""
    try:
        if isinstance(scene, Mapping) and "cues" in scene:
            _validate_ir(scene)
        else:
            if not isinstance(scene, CaptionFxSceneIR):
                scene = compile_caption_fx_scene(scene, **options)
            if scene.reason:
                return Capability(False, scene.reason)
            _validate_ir(scene._wire())
        return Capability(True)
    except _INVALID as exc:
        return Capability(False, str(exc) or type(exc).__name__)


def compile_caption_fx_snapshots(snapshots, *, width, height) -> CaptionFxSceneIR:
    return _placed(snapshots, width, height, [None]*len(snapshots))


def _placed(snapshots, width, height, prepared):
    """Compile an already placed Studio playback set on its absolute clock.

    Stack order is the caller's paint order. Materialization, movement of
    parents and collision decisions are intentionally not repeated here.
    """
    try:
        cues = []
        for snapshot, prior in zip(snapshots, prepared):
            if prior is not None and (prior.width, prior.height) == (width, height):
                cues.append(prior.cues[0])
                continue
            # The catalog's unit distances are ems. A viewport change can
            # rebind the geometry without rebaking thousands of numeric keys.
            units = prior.cues[0]["units"] if prior is not None else None
            cue = _cue(snapshot, width, height, "", 1, (), None, None, False, prepared_units=units)
            cue.update(start_us=_us(snapshot.start_ms), end_us=_us(snapshot.end_ms))
            cues.append(cue)
        return _scene(width, height, snapshots[0].fps or 60, max(s.end_ms for s in snapshots), cues)
    except _INVALID as exc:
        return _rejected(exc)
