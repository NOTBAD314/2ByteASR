"""Moving redaction boxes (mosaic / blur / solid) on a video clip.

2026-11-30. Contract (project format, user-approved): a video clip's
``effects["redactions"]`` is a list of boxes. Each box belongs to the clip's
*source* media: keyframe times are source milliseconds and rectangles are
normalized to the source frame, so splitting, moving or retiming the clip keeps
every box on the content it covers. Older builds keep the key untouched
(``normalize_clip_effects`` preserves unknown keys) and simply do not draw it.

One FFmpeg filter chain draws the boxes for both the mpv preview (``vf``) and
the direct FFmpeg export, so the two show the same pixels. The numpy version
serves the Qt compositor and raster-export routes, which hold decoded images.
"""
from __future__ import annotations

import math
import uuid
from typing import Any, Iterable, Mapping, Sequence

KINDS = ("pixelate", "blur", "solid")
DEFAULT_KIND = "pixelate"
DEFAULT_STRENGTH = 40
DEFAULT_COLOR = "#000000"
# Tracker keyframes are reduced to the points that matter before rendering:
# straight runs need no keyframe between their ends.
SIMPLIFY_TOLERANCE = 0.0015
# Pixel rounding slack shared by the FFmpeg commands and the numpy route.
EPS = 0.01


def new_redaction_id() -> str:
    return "redact-" + uuid.uuid4().hex[:12]


def _unit(value: object, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _color(value: object) -> str:
    text = str(value or "").strip()
    if len(text) == 7 and text.startswith("#"):
        try:
            int(text[1:], 16)
            return text.upper()
        except ValueError:
            pass
    return DEFAULT_COLOR


def normalize_keyframe(item: object) -> dict[str, float] | None:
    if not isinstance(item, Mapping):
        return None
    t = int(round(_unit(item.get("t"), -1.0)))
    if t < 0:
        return None
    w = max(0.002, min(1.0, _unit(item.get("w"), 0.0)))
    h = max(0.002, min(1.0, _unit(item.get("h"), 0.0)))
    x = max(-w, min(1.0, _unit(item.get("x"), 0.0)))
    y = max(-h, min(1.0, _unit(item.get("y"), 0.0)))
    return {"t": t, "x": round(x, 6), "y": round(y, 6), "w": round(w, 6), "h": round(h, 6)}


def normalize_redaction(item: object) -> dict[str, Any] | None:
    """One box, all fields clamped; None when it has no usable keyframe."""
    if not isinstance(item, Mapping):
        return None
    frames: dict[int, dict[str, float]] = {}
    for raw in item.get("keyframes") or ():
        frame = normalize_keyframe(raw)
        if frame is not None:
            frames[frame["t"]] = frame
    if not frames:
        return None
    keyframes = [frames[t] for t in sorted(frames)]
    kind = str(item.get("kind") or DEFAULT_KIND)
    if kind not in KINDS:
        kind = DEFAULT_KIND
    start = int(round(_unit(item.get("start_ms"), keyframes[0]["t"])))
    end = int(round(_unit(item.get("end_ms"), keyframes[-1]["t"])))
    start = max(0, min(start, keyframes[0]["t"]))
    end = max(end, keyframes[-1]["t"], start + 1)
    result = dict(item)
    result.update(
        id=str(item.get("id") or new_redaction_id()),
        kind=kind,
        strength=int(max(1, min(100, round(_unit(item.get("strength"), DEFAULT_STRENGTH))))),
        color=_color(item.get("color")),
        enabled=bool(item.get("enabled", True)),
        start_ms=start,
        end_ms=end,
        keyframes=keyframes,
    )
    return result


def normalize_redactions(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    seen: set[str] = set()
    result = []
    for item in value:
        box = normalize_redaction(item)
        if box is None:
            continue
        while box["id"] in seen:
            box["id"] = new_redaction_id()
        seen.add(box["id"])
        result.append(box)
    return result


_ACTIVE_CACHE: dict[int, tuple[object, list]] = {}


def active_redactions(effects: object) -> list[dict[str, Any]]:
    """Enabled boxes of a clip ``effects`` mapping (already normalized or not).

    Playback asks for the same list on every tick; results are remembered per
    list object (held by the cache, so its id cannot be reused meanwhile).
    """
    if not isinstance(effects, Mapping):
        return []
    raw = effects.get("redactions")
    if not raw:
        return []
    cached = _ACTIVE_CACHE.get(id(raw))
    if cached is not None and cached[0] is raw:
        return cached[1]
    result = [box for box in normalize_redactions(raw) if box["enabled"]]
    if len(_ACTIVE_CACHE) >= 64:
        _ACTIVE_CACHE.clear()
    _ACTIVE_CACHE[id(raw)] = (raw, result)
    return result


def boxes_on_timeline(entries) -> list[dict[str, Any]]:
    """Map clips' source-time boxes onto project time.

    ``entries``: (boxes, source_in_ms, source_out_ms, timeline_in_ms, rate)
    per clip. Each box is cut to the clip's source range; keyframes at the cut
    points keep the interpolated position. Used where one file plays the
    edited timeline (the cut preview).
    """
    result = []
    for index, (boxes, source_in, source_out, timeline_in, rate) in enumerate(entries):
        rate = float(rate or 1.0)

        def project(ms):
            return int(round(timeline_in + (ms - source_in) / rate))

        for box in boxes:
            start = max(int(box["start_ms"]), int(source_in))
            end = min(int(box["end_ms"]), int(source_out))
            if end <= start:
                continue
            frames = [f for f in box["keyframes"] if start < f["t"] < end]
            for edge in (start, end - 1):
                rect = rect_at(box, edge)
                if rect is not None:
                    frames.append(dict(t=edge, x=rect[0], y=rect[1], w=rect[2], h=rect[3]))
            mapped = [dict(f, t=project(f["t"])) for f in frames]
            moved = normalize_redaction(dict(box, id=f"{box['id']}@{index}", keyframes=mapped,
                                             start_ms=project(start), end_ms=project(end)))
            if moved is not None:
                result.append(moved)
    return result


def rect_at(box: Mapping[str, Any], source_ms: float) -> tuple[float, float, float, float] | None:
    """Normalized (x, y, w, h) at a source time, linear between keyframes."""
    if source_ms < box["start_ms"] or source_ms >= box["end_ms"]:
        return None
    frames = box["keyframes"]
    if source_ms <= frames[0]["t"]:
        f = frames[0]
        return f["x"], f["y"], f["w"], f["h"]
    for a, b in zip(frames, frames[1:]):
        if source_ms < b["t"]:
            k = (source_ms - a["t"]) / max(1, b["t"] - a["t"])
            return tuple(a[n] + (b[n] - a[n]) * k for n in ("x", "y", "w", "h"))  # type: ignore[return-value]
    f = frames[-1]
    return f["x"], f["y"], f["w"], f["h"]


def set_keyframe(box: Mapping[str, Any], source_ms: int, rect: Sequence[float]) -> dict[str, Any]:
    """Copy of ``box`` with a keyframe placed (or replaced) at ``source_ms``."""
    x, y, w, h = (float(v) for v in rect)
    frames = [dict(f) for f in box["keyframes"] if f["t"] != int(source_ms)]
    frames.append(dict(t=int(source_ms), x=x, y=y, w=w, h=h))
    updated = dict(box, keyframes=sorted(frames, key=lambda f: f["t"]))
    updated["start_ms"] = min(int(box["start_ms"]), int(source_ms))
    updated["end_ms"] = max(int(box["end_ms"]), int(source_ms) + 1)
    return normalize_redaction(updated) or dict(box)


def places(effects: object, source_ms: float) -> tuple:
    """Where the clip's boxes are at a source time, None for one that is not there: what a picture of one frame,
    which says nothing of the time, has to be drawn anew for."""
    return tuple(rect_at(box, source_ms) for box in active_redactions(effects))


def simplify_keyframes(frames: Sequence[Mapping[str, float]], tolerance: float = SIMPLIFY_TOLERANCE) -> list[dict]:
    """Douglas-Peucker over time: drop keyframes linear interpolation reproduces."""
    frames = [dict(f) for f in frames]
    if len(frames) <= 2:
        return frames
    keep = [False] * len(frames)
    keep[0] = keep[-1] = True
    stack = [(0, len(frames) - 1)]
    while stack:
        first, last = stack.pop()
        a, b = frames[first], frames[last]
        span = max(1, b["t"] - a["t"])
        worst, index = 0.0, -1
        for i in range(first + 1, last):
            k = (frames[i]["t"] - a["t"]) / span
            error = max(abs(a[n] + (b[n] - a[n]) * k - frames[i][n]) for n in ("x", "y", "w", "h"))
            if error > worst:
                worst, index = error, i
        if index >= 0 and worst > tolerance:
            keep[index] = True
            stack.extend(((first, index), (index, last)))
    return [f for f, kept in zip(frames, keep) if kept]


# ----------------------------------------------------------------- strengths

def pixel_block(strength: int, width: int, height: int) -> int:
    base = min(max(2, int(width)), max(2, int(height)))
    return max(2, int(round(base * (0.004 + 0.056 * max(1, min(100, int(strength))) / 100.0))))


def blur_radius(strength: int, width: int, height: int) -> int:
    base = min(max(2, int(width)), max(2, int(height)))
    radius = int(round(base * (0.002 + 0.038 * max(1, min(100, int(strength))) / 100.0)))
    # boxblur's chroma radius is limited by the half-size chroma plane.
    return max(1, min(radius, base // 4 - 1))


# ------------------------------------------------------- FFmpeg filter chain
#
# drawbox evaluates x/y/w/h once at start-up (``t`` is NaN there), so a moving
# box is driven by ``sendcmd``: for every keyframe segment an ``[expr]``
# command re-sends the interpolated rectangle to a named drawbox on each frame
# (TI runs 0..1 across the segment). The expressions contain no commas
# (sendcmd's command separator); ``ceil`` keeps sizes at least 1 px because
# drawbox reads 0 as "the full frame".

def _num(value: float) -> str:
    text = f"{value:.9g}"
    return "0" if text in {"-0", "0"} else text


def _segment_commands(box, target: str, time_offset_s: float) -> list[str]:
    """sendcmd intervals for one box; coordinates scale with the frame (W/H).

    Positions use ``floor(v + EPS)`` and sizes ``ceil(v - EPS)``, the same
    rounding as ``_pixel_rect``, so stored 6-digit fractions such as 0.166667
    of 720 px give 120 px in both renderers.
    """
    frames = box["keyframes"]
    first, last = frames[0], frames[-1]

    def seconds(ms):
        return ms / 1000.0 - time_offset_s

    spans = []
    if box["start_ms"] < first["t"]:
        spans.append((seconds(box["start_ms"]), seconds(first["t"]), first, first))
    for a, b in zip(frames, frames[1:]):
        spans.append((seconds(a["t"]), seconds(b["t"]), a, b))
    if last["t"] < box["end_ms"]:
        spans.append((seconds(last["t"]), seconds(box["end_ms"]), last, last))
    pieces = []
    for begin, finish, a, b in spans:
        if finish <= max(0.0, begin):
            continue
        va = [a[n] for n in ("x", "y", "w", "h")]
        vb = [b[n] for n in ("x", "y", "w", "h")]
        if begin < 0:
            # A span cut by the input's seek point restarts from its value at 0.
            k = -begin / (finish - begin)
            va = [p + (q - p) * k for p, q in zip(va, vb)]
            begin = 0.0
        commands = []
        for name, axis, p, q in zip(("x", "y", "w", "h"), "WHWH", va, vb):
            delta = q - p
            inner = f"{_num(p)}{'-' if delta < 0 else '+'}{_num(abs(delta))}*TI" if abs(delta) > 1e-9 else _num(p)
            if name in ("x", "y"):
                value = f"floor({axis}*({inner})+{EPS})"
            else:
                value = f"ceil({axis}*({inner})-{EPS})"
            commands.append(f"[expr] {target} {name} {value}")
        pieces.append(f"{_num(begin)}-{_num(finish)} " + ", ".join(commands))
    return pieces


def _drawbox(target: str, color: str, box, time_offset_s: float) -> str:
    start = box["start_ms"] / 1000.0 - time_offset_s
    end = box["end_ms"] / 1000.0 - time_offset_s
    # Parked off-frame until each frame's first command arrives.
    return (f"{target}=x=-8:y=-8:w=1:h=1:color={color}:t=fill:"
            f"enable='gte(t,{_num(start - 0.0005)})*lt(t,{_num(end - 0.0005)})'")


def _group_key(box, width, height):
    if box["kind"] == "pixelate":
        return ("pixelate", pixel_block(box["strength"], width, height))
    if box["kind"] == "blur":
        return ("blur", blur_radius(box["strength"], width, height))
    return ("solid", box["color"])


def ffmpeg_redaction_filters(boxes: Iterable[Mapping[str, Any]], width: int, height: int, *,
                             in_label: str, out_label: str, tag: str = "r",
                             time_offset_s: float = 0.0) -> list[str]:
    """Filtergraph statements taking ``[in_label]`` to ``[out_label]``.

    ``time_offset_s`` is added to the filter's ``t`` to get source seconds
    (an input opened with ``-ss`` starts its timestamps at the seek point).
    Boxes with the same effect share one effect pass and one mask.
    """
    boxes = [b for b in boxes if b.get("enabled", True)]
    width, height = max(2, int(width)), max(2, int(height))
    if not boxes:
        return [f"[{in_label}]null[{out_label}]"]
    groups: dict[tuple, list] = {}
    for box in boxes:
        groups.setdefault(_group_key(box, width, height), []).append(box)
    commands: list[str] = []
    statements = []
    current = in_label
    for index, (key, members) in enumerate(groups.items()):
        target = out_label if index == len(groups) - 1 else f"{tag}s{index}"
        named = []
        for number, box in enumerate(members):
            name = f"drawbox@{tag}{index}n{number}"
            commands.extend(_segment_commands(box, name, time_offset_s))
            named.append((name, box))
        if key[0] == "solid":
            color = "0x" + key[1][1:]
            chain = ",".join(_drawbox(name, color, box, time_offset_s) for name, box in named)
            statements.append(f"[{current}]{chain}[{target}]")
        else:
            effect = (f"pixelize=w={key[1]}:h={key[1]}" if key[0] == "pixelate" else
                      f"boxblur=lr={key[1]}:lp=2:cr={max(1, key[1] // 2)}:cp=2")
            masks = ",".join(_drawbox(name, "white", box, time_offset_s) for name, box in named)
            statements.append(f"[{current}]split=3[{tag}b{index}][{tag}f{index}][{tag}m{index}]")
            statements.append(f"[{tag}f{index}]{effect}[{tag}e{index}]")
            # scale decouples format negotiation: without it "gray" propagates
            # through split and turns the whole picture gray.
            statements.append(f"[{tag}m{index}]scale,format=gray,lut=c0=0,{masks}[{tag}k{index}]")
            statements.append(f"[{tag}e{index}][{tag}k{index}]alphamerge[{tag}a{index}]")
            statements.append(f"[{tag}b{index}][{tag}a{index}]overlay=x=0:y=0:format=auto[{target}]")
        current = target
    # One sendcmd ahead of every branch: each frame's rectangles are set
    # before any drawbox in the graph receives that frame.
    label = f"[{in_label}]"
    statements[0] = f"{label}sendcmd=c='" + ";".join(commands) + "'," + statements[0][len(label):]
    return statements


def mpv_redaction_filter(boxes: Iterable[Mapping[str, Any]], width: int, height: int) -> str:
    """mpv ``vf`` entries drawing ``boxes`` on the playing source ("" for none).

    mpv's ``format`` filter downloads hardware frames first, so the same graph
    runs under d3d11va and software decoding (2026-11-30, bundled mpv 0.41).
    """
    boxes = [b for b in boxes if b.get("enabled", True)]
    if not boxes:
        return ""
    statements = ffmpeg_redaction_filters(boxes, width, height, in_label="in", out_label="out", tag="m")
    # mpv's lavfi wrapper binds the single unlabeled input and output pads.
    graph = ";".join(statements)
    graph = graph.replace("[in]", "", 1)
    if graph.endswith("[out]"):
        graph = graph[: -len("[out]")]
    return f"format=fmt=nv12,lavfi=[{graph}]"


# --------------------------------------------------------------- numpy route

def _pixel_rect(rect, width, height):
    x, y, w, h = rect
    # The FFmpeg commands' rounding: floor the position, ceil the size.
    left = int(math.floor(x * width + EPS))
    top = int(math.floor(y * height + EPS))
    right = left + max(1, int(math.ceil(w * width - EPS)))
    bottom = top + max(1, int(math.ceil(h * height - EPS)))
    return max(0, left), max(0, top), min(width, right), min(height, bottom)


def _pixelize(region, block, origin_x, origin_y):
    import numpy as np
    height, width = region.shape[:2]
    if not height or not width:
        return region.copy()
    # Preserve the full-frame block origin and the mean of partial edge cells.
    def edges(length, origin):
        first = block - origin % block
        return np.r_[0, np.arange(first, length, block), length].astype(np.intp)
    xs, ys = edges(width, origin_x), edges(height, origin_y)
    sums = np.add.reduceat(region, xs[:-1], axis=1, dtype=np.uint64)
    sums = np.add.reduceat(sums, ys[:-1], axis=0)
    widths, heights = np.diff(xs), np.diff(ys)
    means = np.rint(sums / (heights[:, None] * widths)[..., None]).astype(np.uint8)
    return means.repeat(heights, axis=0).repeat(widths, axis=1)


def _box_blur(region, radius):
    import numpy as np
    data = region.astype(np.float32)
    for _ in range(2):
        for axis in (0, 1):
            pad = [(0, 0)] * data.ndim
            pad[axis] = (radius + 1, radius)
            padded = np.pad(data, pad, mode="edge")
            summed = np.cumsum(padded, axis=axis)
            size = data.shape[axis]
            upper = np.take(summed, np.arange(2 * radius + 1, 2 * radius + 1 + size), axis=axis)
            lower = np.take(summed, np.arange(0, size), axis=axis)
            data = (upper - lower) / (2 * radius + 1)
    return np.clip(data.round(), 0, 255).astype(np.uint8)


def apply_redactions_array(pixels, source_ms: float, boxes: Iterable[Mapping[str, Any]],
                           source_width: int, source_height: int, *, channel_order: str = "BGRA") -> bool:
    """Draw active boxes into an (H, W, 3|4) uint8 array in place; True if any.

    The array may be a scaled decode of the source: block sizes and blur radii
    follow the array's size relative to ``source_width``/``source_height``.
    """
    height, width = pixels.shape[:2]
    if width <= 0 or height <= 0:
        return False
    scale = width / max(1.0, float(source_width or width))
    drawn = False
    for box in boxes:
        if not box.get("enabled", True):
            continue
        rect = rect_at(box, source_ms)
        if rect is None:
            continue
        left, top, right, bottom = _pixel_rect(rect, width, height)
        if right <= left or bottom <= top:
            continue
        drawn = True
        if box["kind"] == "solid":
            color = box["color"]
            r, g, b = int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
            values = {"R": r, "G": g, "B": b, "A": 255}
            for channel, name in enumerate(channel_order[: pixels.shape[2]]):
                pixels[top:bottom, left:right, channel] = values.get(name, 255)
            continue
        colors = min(3, pixels.shape[2])
        if box["kind"] == "pixelate":
            block = max(1, int(round(pixel_block(box["strength"], source_width, source_height) * scale)))
            # Whole cells along the frame grid, so edge cells average the
            # same pixels as a full-frame pixelize.
            gl = left - left % block
            gt = top - top % block
            gr = min(width, right + (-right) % block)
            gb = min(height, bottom + (-bottom) % block)
            done = _pixelize(pixels[gt:gb, gl:gr, :colors], block, gl, gt)
            pixels[top:bottom, left:right, :colors] = done[top - gt:bottom - gt, left - gl:right - gl]
        else:
            radius = max(1, int(round(blur_radius(box["strength"], source_width, source_height) * scale)))
            margin = radius * 2 + 2
            gl, gt = max(0, left - margin), max(0, top - margin)
            gr, gb = min(width, right + margin), min(height, bottom + margin)
            done = _box_blur(pixels[gt:gb, gl:gr, :colors], radius)
            pixels[top:bottom, left:right, :colors] = done[top - gt:bottom - gt, left - gl:right - gl]
    return drawn
