"""Picture evidence for subtitle boundaries. Milliseconds are half-open throughout.

No OCR, project writes, downloads or Qt. On a worker, decode once in presentation
order. Keep only frame times, lightweight descriptors and a few small RGB arrays.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Iterable

import numpy as np


@dataclass(frozen=True)
class KeyFrame:
    at_ms: int
    source_ms: int
    luma: float
    sharpness: float
    motion: float
    transition: bool
    summary: str
    clip_id: str = ""
    scene_change: bool = False
    flash_return: bool = False


@dataclass(frozen=True)
class SafeZone:
    start_ms: int
    end_ms: int
    bottom_ratio: float  # clearance measured upwards from picture bottom


@dataclass(frozen=True)
class VisualContext:
    duration_ms: int = 0  # exclusive end on original clock, even for a range scan
    cuts_ms: tuple[int, ...] = ()
    keyframes: tuple[KeyFrame, ...] = ()
    safe_zones: tuple[SafeZone, ...] = ()
    pts_ms: tuple[int, ...] = field(default=(), repr=False)
    failed_clips: tuple[str, ...] = ()
    flashes: tuple[tuple[int, int], ...] = ()

    @property
    def frame_count(self) -> int:
        return len(self.pts_ms)


@dataclass(frozen=True)
class CaptionSpan:
    id: str
    start_ms: int
    end_ms: int
    lane: str = ""
    protected: bool = False


@dataclass(frozen=True)
class LayoutSuggestion:
    id: str
    start_ms: int
    end_ms: int
    bottom_ratio: float


def _near_edge(context, stamp, frames):
    """Use the real neighbouring frames, not a guessed constant frame rate."""
    i = bisect_left(context.cuts_ms, stamp)
    choices = context.cuts_ms[max(0, i-1):i+1]
    if not choices or not context.pts_ms:
        return stamp
    pts = context.pts_ms
    for cut in sorted(choices, key=lambda ms: abs(ms-stamp)):
        k = bisect_left(pts, cut)
        # Never jump a recording gap or snap a second-long still as "one frame".
        if k >= len(pts) or abs(stamp-cut) > 250:
            continue
        low = pts[max(0, k-frames)]
        high = pts[k+frames] if k+frames < len(pts) else context.duration_ms
        if low <= stamp <= high:
            return cut
    return stamp


def recommend_layout(context: VisualContext, captions: Iterable[CaptionSpan], *, frames=3):
    """Suggest timing / clearance without changing words, merging lanes or moving locked cues."""
    if frames not in (1, 2, 3):
        raise ValueError("Expected one to three frames")
    rows = tuple(captions)
    lanes = defaultdict(list)
    bounds = []
    for index, row in enumerate(rows):
        if row.start_ms < 0 or row.end_ms <= row.start_ms:
            raise ValueError("Expected a nonempty caption span")
        lanes[row.lane].append(index)
        start, end = row.start_ms, row.end_ms
        if not row.protected:
            a, b = (_near_edge(context, t, frames) for t in (start, end))
            if b-a >= min(100, end-start):
                start, end = a, b
        bounds.append([start, end])
    for indices in lanes.values():
        # A nested or overlapping group may represent intentional polyphony.
        # Protect the entire group, including a long cue enclosing short ones.
        groups = []
        for i in sorted(indices, key=lambda j: rows[j].start_ms):
            row = rows[i]
            if not groups or rows[groups[-1][1]].end_ms <= row.start_ms:
                groups.append((i, i))
                continue
            first, last = groups[-1]
            bounds[first] = [rows[first].start_ms, rows[first].end_ms]
            bounds[i] = [row.start_ms, row.end_ms]
            if row.end_ms > rows[last].end_ms:
                groups[-1] = (first, i)
        # Keep shared edges moving together. Reverting one cue can cause its
        # other edge to meet the previous cue, so walk back until conflict-free.
        for i in range(1, len(groups)):
            while i:
                left, right = groups[i-1][1], groups[i][0]
                if bounds[left][1] <= bounds[right][0]:
                    break
                for j in (left, right):
                    bounds[j] = [rows[j].start_ms, rows[j].end_ms]
                i -= 1

    ends = tuple(zone.end_ms for zone in context.safe_zones)
    result = []
    for row, (start, end) in zip(rows, bounds):
        clearance = 0.
        if not row.protected:
            for i in range(bisect_left(ends, start+1), len(ends)):
                zone = context.safe_zones[i]
                if zone.start_ms >= end:
                    break
                clearance = max(clearance, zone.bottom_ratio)
        result.append(LayoutSuggestion(row.id, start, end, clearance))
    return tuple(result)


def _is_cut(previous, current, motion, history):
    # A sudden camera pan can change many pixels without changing the palette.
    # Only build histograms on unusually large deltas. Compare each channel to
    # catch equal-luminance red/green shots too.
    if motion < .085:
        return False
    baseline = median(history) if history else 0.
    deviation = median(abs(m-baseline) for m in history) if history else 0.
    if motion < min(.42, baseline * 1.65 + deviation * 4 + .04):
        return False

    def hist(image):
        return np.concatenate([np.bincount(image[:, :, c].ravel() // 16, minlength=16) for c in range(3)])

    distance = np.abs(hist(previous)-hist(current)).sum() / (2 * current.size)
    return motion * .58 + min(distance, 3*motion) * .42 >= .16 and distance >= .12


def _lower_band(previous, current):
    """Find repeated text strokes or a pair of stationary horizontal HUD borders."""
    y = current.shape[0] * 3 // 5
    stationary = np.max(np.abs(previous[y:]-current[y:]), axis=2) < 16

    def stable_edges(axis):
        edge = np.max(np.abs(np.diff(current[y:], axis=axis)), axis=2) >= 55
        if axis == 1:
            return edge & stationary[:, :-1] & stationary[:, 1:]
        return edge & stationary[:-1] & stationary[1:]

    # A single letterbox edge or a black strip is insufficient.
    across = stable_edges(1).mean(axis=1)
    text = np.flatnonzero(np.convolve(((across >= .065) & (across < .5)).astype(int),
                                      [1, 1, 1], "valid") == 3)
    top = int(text[0]) if len(text) else None
    borders = stable_edges(0)
    strong = np.flatnonzero(borders.mean(axis=1) >= .16)
    if len(strong) > .7 * len(borders):
        return 0.  # Dense full-height texture rather than a localized overlay.
    for j, row in enumerate(strong):
        if any(other-row >= 2 and (borders[row] & borders[other]).mean() >= .16
               for other in strong[j+1:]):
            top = min(int(row), top) if top is not None else int(row)
            break
    return round(1.-(y+top)/current.shape[0]+.03, 3) if top is not None else 0.


class _BottomUI:
    """Sample at ~8 Hz. Require persistent edges across three observations."""
    def __init__(self):
        self.zones = []
        self.recent = deque(maxlen=2)

    def sample(self, at, rgb, cut, changed):
        if cut:
            self.finish(at)
            self.recent.clear()
        if not changed and self.recent and at-self.recent[-1][0] < 120:
            return
        if len(self.recent) == 2:
            (start, first), (_, middle) = self.recent
            ratio = _lower_band(first, rgb)
            if ratio and at-start <= 800 and abs(_lower_band(middle, rgb)-ratio) < .04:
                if self.zones and self.zones[-1].end_ms >= start:
                    last = self.zones.pop()
                    start, ratio = last.start_ms, max(last.bottom_ratio, ratio)
                self.zones.append(SafeZone(start, at, ratio))
        self.recent.append((at, rgb))

    def finish(self, stop):
        if self.zones and self.recent and self.zones[-1].end_ms == self.recent[-1][0]:
            last = self.zones[-1]
            self.zones[-1] = SafeZone(last.start_ms, min(last.end_ms+160, stop), last.bottom_ratio)
        return tuple(self.zones)


def _keyframe(at, image, motion, transition, cut, flash):
    r, g, b = image.mean(axis=(0, 1))
    luma = (.2126*r + .7152*g + .0722*b) / 255
    gray = image.mean(axis=2)
    laplace = (4*gray[1:-1, 1:-1] - gray[:-2, 1:-1] - gray[2:, 1:-1]
               - gray[1:-1, :-2] - gray[1:-1, 2:])
    sharp = min(1., float(laplace.std()) / 55)
    light = "暗场" if luma < .2 else "明亮" if luma > .72 else "中等亮度"
    colour = "暖色" if r-b > 24 else "冷色" if b-r > 24 else "中性色"
    action = "转场" if transition else "快速运动" if motion > .08 else "平稳画面"
    return KeyFrame(at, at, round(float(luma), 4), round(sharp, 4), round(float(motion), 4),
                    transition, "、".join((light, colour, action)), scene_change=cut, flash_return=flash)


def _local_change(delta, motion):
    """A small popup on a still background can be invisible in the global mean."""
    if not .0003 < motion < .07:
        return False
    tiles = delta.reshape(9, 10, 16, 10, 3).mean(axis=(1, 3, 4))
    return tiles.max() > 23 and (tiles > 14).mean() < .4


def analyze_video(source, *, start_ms=0, end_ms=None, cancelled=lambda: False,
                  keyframe_ms=1000, on_keyframe=None) -> VisualContext:
    """Scan one local video. on_keyframe(info, av_frame) runs on this worker only."""
    import av

    if start_ms < 0 or end_ms is not None and end_ms <= start_ms or keyframe_ms <= 0:
        raise ValueError("Invalid video range or sampling interval")
    if cancelled():
        raise InterruptedError()
    source = Path(source)
    before = source.stat()
    pts, cuts, frames, flashes = [], [], [], []
    history = deque(maxlen=30)
    ui = _BottomUI()
    previous = before_cut = last_key = last_image = None
    cut_index = -10
    scale = av.video.reformatter.VideoReformatter()
    with av.open(str(source), options={"protocol_whitelist": "file"}) as media:
        if not media.streams.video:
            raise ValueError("No video stream")
        stream = media.streams.video[0]
        stream.thread_count = 4
        stream.thread_type = "AUTO"
        origin = media.start_time
        if start_ms and origin is not None:
            media.seek(origin + start_ms * 1000, backward=True)
        for frame in media.decode(stream):
            if cancelled():
                raise InterruptedError()
            if frame.pts is None or frame.is_corrupt:
                raise ValueError("Corrupt video frame or missing timestamp")
            tick = round(frame.pts * frame.time_base * 1_000_000)
            if origin is None:
                origin = tick
            at = round((tick-origin)/1000)
            if at < start_ms:
                continue
            if end_ms is not None and at >= end_ms:
                break
            if pts and at <= pts[-1]:
                raise ValueError("Non-increasing presentation timestamps")
            pts.append(at)
            step = round((getattr(frame, "duration", 0) or 0) * frame.time_base * 1000)
            if step < 1:
                step = at-pts[-2] if len(pts) > 1 else round(1000 / (stream.average_rate or 25))
            rgb = scale.reformat(frame, width=160, height=90, format="rgb24",
                                 interpolation="FAST_BILINEAR").to_ndarray().astype(np.int16)
            cut = changed = flash = False
            motion = 0.
            if previous is not None:
                delta = np.abs(rgb-previous)
                motion = float(delta.mean()) / 255
                cut = _is_cut(previous, rgb, motion, history)
                if cut:
                    # A-B-A within three frames is a flash, not two edit points.
                    if (len(pts)-cut_index <= 3 and before_cut is not None
                            and np.abs(rgb-before_cut).mean() < 15):
                        flash = True
                        flashes.append((cuts.pop(), at))
                        before_cut = None
                    else:
                        cuts.append(at)
                        before_cut = previous
                    cut_index = len(pts)
                    history.clear()
                else:
                    history.append(motion)
                    if at-last_key >= 160:
                        local = np.abs(rgb-last_image)
                        changed = _local_change(local, local.mean()/255)
            ui.sample(at, rgb, cut, changed)
            # Include a settled frame after each cut so covers need not use the transition.
            settled = len(pts)-cut_index == 4
            if cut or changed or settled or last_key is None or at-last_key >= keyframe_ms:
                info = _keyframe(at, rgb, motion, len(pts)-cut_index <= 3, cut, flash)
                frames.append(info)
                last_key, last_image = at, rgb
                if on_keyframe is not None:
                    on_keyframe(info, frame)
            previous = rgb

    if cancelled():
        raise InterruptedError()
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise RuntimeError("Video changed during analysis")
    if not pts:
        raise ValueError("No video frames in range")
    stop = pts[-1] + max(1, step)
    if end_ms is not None:
        stop = min(stop, end_ms)
    return VisualContext(stop, tuple(cuts), tuple(frames), ui.finish(stop), tuple(pts), flashes=tuple(flashes))
