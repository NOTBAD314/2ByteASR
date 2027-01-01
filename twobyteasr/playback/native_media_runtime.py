"""Local W15 loader and immutable Studio → GPU scene projection.

The only host payloads are scene descriptions, clocks, source addresses and
font paths. Playback, export and precise seeks consume the same projection.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from fractions import Fraction
from functools import lru_cache
from importlib.machinery import ExtensionFileLoader
from importlib.util import module_from_spec, spec_from_file_location
import itertools
import json
import logging
import os
from pathlib import Path
import sys

SWITCH = "TWOBYTEASR_MEDIA_RUNTIME"
_ids = itertools.count(1)
log = logging.getLogger(__name__)


def enabled():
    return os.environ.get(SWITCH) == "1"


def artifact_dir():
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "native"
    return Path(__file__).resolve().parents[2] / "native" / "tb_media_runtime" / "target" / "release"


@lru_cache(maxsize=1)
def extension():
    if sys.platform != "win32":
        raise ImportError("DX12 runtime requires Windows")
    name = "tb_media_runtime"
    for suffix in (".pyd", ".dll"):
        path = artifact_dir() / (name + suffix)
        if not path.is_file():
            continue
        loader = ExtensionFileLoader(name, str(path))
        spec = spec_from_file_location(name, path, loader=loader)
        if spec is None:
            continue
        module = module_from_spec(spec)
        loader.exec_module(module)
        if getattr(module, "API_VERSION", None) != 1 or not hasattr(module, "open_playback"):
            raise ImportError("tb_media_runtime ABI mismatch")
        return module
    raise ImportError("Build the W15 runtime and HEVC worker for this checkout")


def _key_times(row, fps):
    from ..timeline.video_keyframes import MODIFIERS, MOTION
    from ..timeline import parenting, layer3d
    from .color_grading_engine import GRADE

    def edge(ms):
        # The W10 control EDL uses ceil((ms - 0.5) * fps / 1000).
        return max(0, -(-((2 * int(ms) - 1) * fps.numerator) // (2000 * fps.denominator)))

    first, end = map(edge, (row["timeline_in_ms"], row["timeline_out_ms"]))
    effects = row["effects"]
    if (any(effects.get(kind) for kind in (MOTION, MODIFIERS, layer3d.KEY, parenting.KEY))
            or (effects.get(GRADE) or {}).get("keyframes")):
        yield from range(first, max(first + 1, end))
        return
    # A static layer with a short fade needs keys only for the fade itself.
    yield first
    last = first
    for envelope in sorted(row["envelopes"], key=lambda e: e["start_ms"]):
        start = max(last + 1, edge(envelope["start_ms"]))
        stop = min(end, edge(envelope["end_ms"]) + 2)
        yield from range(start, stop)
        last = max(last, stop - 1)


def _compile_clip(clip, row, meta, window, size, rate, previous, pending):
    from .render_frame_ir import ColorSpec, deferred_effects, evaluate_frame
    effects = getattr(clip, "effects", None) or {}
    blocked = deferred_effects(effects)
    if blocked or row.get("style", {}).get("protected") or row.get("style", {}).get("covers"):
        raise ValueError("unavailable source operations: " + ",".join(sorted(blocked)))
    if meta.get("hdr") or meta.get("bit_depth", 8) not in (None, 8, "8"):
        raise ValueError("only 8-bit SDR sources are supported")
    location = str(meta.get("chroma_location") or "left").lower()
    transform = getattr(clip, "transform", None)
    transform = asdict(transform) if is_dataclass(transform) else dict(transform or {})
    for field in ("timeline_in_ms", "timeline_out_ms", "source_in_ms", "source_out_ms"):
        row[field] = window.get(field, row[field])
    if row["source_in_ms"] < 0:
        raise ValueError("transition needs preroll before media start")
    paint = dict(row, effects=effects, transform=transform, envelopes=window.get("envelopes", ()),
                 source_w=meta.get("width"), source_h=meta.get("height"),
                 grade_origin_ms=clip.timeline_in_ms, hold_tail=window.get("hold_tail", False),
                 color_spec=ColorSpec(chroma_location=location))
    # Keep only the most recent projection per visible clip. A text-only edit
    # must not resample hundreds of unchanged video keyframes on the GUI thread.
    key = row["track_id"], row["id"]
    identity = None
    if previous is not None:
        identity = json.dumps([size, rate.numerator, rate.denominator,
                               {k:v for k,v in paint.items() if k != "color_spec"}, location],
                              ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        hit = previous.get(key)
        if hit and hit[0] == identity:
            pending[key] = hit
            return hit[1]
    keys = []
    last = None
    for frame in _key_times(paint, rate):
        t = max(Fraction(row["timeline_in_ms"]), frame * 1000 / rate)
        # A collapsed sliver can have no visible frames. W10 will not paint it.
        t = min(t, Fraction(row["timeline_out_ms"]) - Fraction(1, 1000))
        sampled = evaluate_frame(size, t, [paint])
        if len(sampled.layers) != 1 or sampled.layers[0].deferred:
            raise ValueError("W8 could not evaluate the complete video layer")
        layer = sampled.layers[0]
        pose, ops = layer.node(), layer.operators()
        ops["source_us"] = 0  # Decoder selects the actual source time for this request.
        if last != (pose, ops):
            # A rounded cut can admit the first frame one tick early.
            keys.append(dict(at=frame if keys else 0, layer=pose, input=ops))
            last = pose, ops
    result = dict(track_id=row["track_id"], clip_id=row["id"], keys=keys)
    if previous is not None:
        pending[key] = identity, result
    return result


def compile_edl(project, plan=None, *, size=None, subtitles=True, fps=None, video_cache=None):
    """Freeze transition windows, W8 poses and W12 phases as one EDL revision."""
    from .native_plan import project_edl, encode, rational_rate
    from .playback_plan import playback_plan
    from ..rendering.caption_fx_compiler import compile_caption_fx_project
    from ..rendering.native_caption_fx import font_sources
    plan = plan or playback_plan(project)
    edl = project_edl(project, plan)
    if fps:
        edl["fps"] = rational_rate(fps)
    rate = Fraction(*edl["fps"])
    width, height = size or (int(project.media.width or 0), int(project.media.height or 0))
    if not 0 < min(width, height) <= max(width, height) <= 8192 or not edl["video"]:
        raise ValueError("GPU preview requires a video canvas")
    if getattr(plan, "mattes", None):
        raise ValueError("tracked mattes require the original compositor")
    clips = {(t.id, c.id): c for t in project.video_tracks for c in t.clips}
    rows, pending = [], {}
    for row in edl["video"]:
        key = row["track_id"], row["id"]
        win = plan.windows.get(key, plan.windows.get(row["id"], {}))
        asset = plan.assets[row["asset_id"]]
        rows.append(_compile_clip(clips[key], row, asset.video_metadata or {}, win, (width, height),
                                  rate, video_cache, pending))
    scene = None
    if subtitles:
        ir = compile_caption_fx_project(project, width=width, height=height, fps=rate,
                                        duration_ms=edl["duration_ms"])
        if ir.reason:
            raise ValueError(ir.reason)
        if ir.cues:
            scene = ir.to_json()
    edl["runtime_scene"] = encode(dict(version=1, width=width, height=height, fps=edl["fps"], clips=rows,
                                       captions=scene, fonts=font_sources() if scene else []))
    edl["warnings"] = []
    if video_cache is not None:
        video_cache.clear()
        video_cache.update(pending)
    return edl


class Playback:
    """The same W10 transport interface, with an independent diagnostics reader."""

    def __init__(self, ffmpeg):
        self.ffmpeg = ffmpeg
        self.session_id = next(_ids)
        self.engine, self.traces = extension().open_playback(ffmpeg)
        self.video_cache = {}

    def __getattr__(self, name):
        return getattr(self.engine, name)

    def drain_traces(self):
        return json.loads(self.traces.drain())

    def notify_timeline(self, timeline, state, fps):
        canvas = getattr(timeline, "canvas", None)
        notify = getattr(canvas, "on_presented_frame", None)
        if not notify:
            return
        if (not state.get("ready") or not state.get("presented_window") or state.get("error")
                or state["epoch"] != state["presented_epoch"]
                or state["plan_epoch"] != state["presented_revision"]):
            canvas.release_playhead()
            timeline._presented_dissolves = False
            return
        stamp = [self.session_id, state["presented_project"], state["presented_revision"],
                 state["presented_epoch"], state["presented"]]
        accepted = notify(stamp, state["frame"], state["pts_us"], state["presented_frame"], list(fps),
                          bool(state["playing"] and not getattr(timeline, "_scrub_drag", False)))
        if not accepted or not hasattr(canvas, "presented_seams"):
            return
        transitions = getattr(getattr(timeline, "project", None), "studio_state", {}).get("clip_transitions", ())
        if transitions and all(isinstance(t, dict) and t.get("media") == "video"
                               and t.get("type") == "cross_dissolve" and t.get("edge") == "seam"
                               and t.get("track_id") and t.get("end_ms", 0) > t.get("start_ms", 0)
                               for t in transitions):
            windows = [("v:" + str(t["track_id"]), int(t["start_ms"]), int(t["end_ms"])) for t in transitions]
            follow = canvas.presented_seams(windows)
        else:
            canvas.presented_seams([])
            follow = False
        if follow != getattr(timeline, "_presented_dissolves", False):
            timeline._presented_dissolves = follow
            timeline.update()
