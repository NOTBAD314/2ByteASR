"""Pictures on a clock: which frame is on screen at a given source time, and how it was coded.

A frame is shown from its own PTS until the next frame's PTS. Frame *durations* written in a
container are only used for the last frame. Source time zero is the container's presentation
start (the earliest stream), the convention of ``ffmpeg -ss`` and of mpv.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from math import lcm
import random

from .timebase import NEAR_AWAY, as_fraction, ceil, floor, rescale, to_int


@dataclass(frozen=True)
class VideoTrack:
    """Presentation timestamps (ticks) in display order. ``origin`` is the container start in seconds.

    The origin may come from another stream's clock, so it need not be a whole tick here.
    """
    time_base: Fraction
    pts: tuple
    end: int
    origin: Fraction = Fraction(0)
    rate: Fraction | None = None         # the constant rate the file declares, if it does

    def __post_init__(self):
        object.__setattr__(self, 'origin', as_fraction(self.origin))
        if not self.pts:
            raise ValueError('a video track needs at least one frame')
        if any(b <= a for a, b in zip(self.pts, self.pts[1:])) or self.end <= self.pts[-1]:
            raise ValueError('presentation times must strictly increase')

    def __len__(self):
        return len(self.pts)

    def edge(self, index: int) -> Fraction:
        """Source time at which frame ``index`` appears; ``edge(len)`` is where the last one ends."""
        tick = self.end if index == len(self.pts) else self.pts[index]
        return tick * self.time_base - self.origin

    def interval(self, index: int):
        return self.edge(index), self.edge(index + 1)

    @property
    def start(self) -> Fraction:
        return self.edge(0)

    @property
    def stop(self) -> Fraction:
        return self.edge(len(self.pts))

    def at(self, source: Fraction) -> int | None:
        """The frame on screen at ``source``: None before the first frame and after the last."""
        tick = floor((source + self.origin) / self.time_base)
        if tick < self.pts[0] or tick >= self.end:
            return None
        return bisect_right(self.pts, tick) - 1

    def held(self, source: Fraction) -> int:
        """``at``, holding the first picture before the stream and the last one after it."""
        index = self.at(source)
        if index is not None:
            return index
        return 0 if source < self.start else len(self.pts) - 1

    def first_from(self, source: Fraction) -> int | None:
        """The first frame that *starts* at or after ``source`` (what ``trim=start`` keeps)."""
        tick = ceil((source + self.origin) / self.time_base)
        index = bisect_left(self.pts, tick)
        return index if index < len(self.pts) else None

    def nearest_edge(self, source: Fraction) -> int:
        """Index of the closest frame edge (``len`` = the end of the last frame)."""
        tick = (source + self.origin) / self.time_base
        edges = self.pts + (self.end,)
        right = bisect_left(edges, tick)
        if right == 0:
            return 0
        if right == len(edges):
            return len(edges) - 1
        return right if edges[right] - tick <= tick - edges[right - 1] else right - 1

    def rebased(self, origin) -> 'VideoTrack':
        return replace(self, origin=origin)

    def in_base(self, base: Fraction, rounding: str = NEAR_AWAY) -> 'VideoTrack':
        """The same pictures after a container stored their PTS in another time base."""
        move = lambda tick: rescale(tick, self.time_base, base, rounding)
        return replace(self, time_base=base, pts=tuple(move(t) for t in self.pts), end=move(self.end))

    def true(self) -> 'VideoTrack':
        """The times the pictures had before a container rounded them to whole milliseconds.

        Matroska, WebM and FLV keep only those, so at 30 fps the distances read 33, 34, 33 ms and a cut
        would repeat one picture and lose the next. The declared rate gives the real times back, but only
        if rounding them reproduces every stored one; otherwise (variable rate) the stored times stand.
        """
        return _unrounded(self) if self.rate and self.time_base == Fraction(1, 1000) else self


@lru_cache(maxsize=64)
def _unrounded(track: VideoTrack) -> VideoTrack:
    step, half = 1000 / track.rate, Fraction(1, 2)
    offsets = [tick - i * step for i, tick in enumerate(track.pts)]
    low, high = max(offsets) - half, min(offsets) + half
    if low > high:
        return track
    first = min(max(Fraction(track.pts[0]), low), high)
    fine = 1000 * lcm(first.denominator, step.denominator)
    ticks = [int((first + i * step) * fine / 1000) for i in range(len(track.pts) + 1)]
    end = ticks.pop()
    if abs(Fraction(end * 1000, fine) - track.end) > 1:                 # the last picture is held longer or shorter
        end = track.end * fine // 1000
    return replace(track, time_base=Fraction(1, fine), pts=tuple(ticks), end=end)


def cfr(rate, count: int, *, base: Fraction | None = None, start=0) -> VideoTrack:
    """Constant rate. ``start`` is the first PTS in seconds; the exact base is 1/numerator."""
    rate, start = as_fraction(rate), as_fraction(start)
    exact = [start + Fraction(i) / rate for i in range(count + 1)]
    return replace(from_times(exact, base or Fraction(1, rate.numerator)), rate=rate)


def from_times(times, base: Fraction, rounding: str = NEAR_AWAY) -> VideoTrack:
    """``times`` are exact seconds; the last one is where the last frame ends."""
    ticks = [to_int(as_fraction(t) / base, rounding) for t in times]
    return VideoTrack(base, tuple(ticks[:-1]), ticks[-1])


# ---------------------------------------------------------------- variable frame rates

def vfr_times(pattern: str, seconds, seed: int = 0) -> list:
    """Exact display edges of a named variable-rate pattern, about ``seconds`` long."""
    seconds, out, now = as_fraction(seconds), [Fraction(0)], Fraction(0)
    rng = random.Random(f'{pattern}:{seed}')
    steps = {
        'pulldown': lambda i: Fraction(3 if i % 2 == 0 else 2, 60),          # 24 fps shown as 3:2 on 60 Hz
        'switch': lambda i: Fraction(1, (30, 60, 24)[(i // 20) % 3]),        # rate changes every 20 frames
        'dropped': lambda i: Fraction(rng.choices((1, 2, 5), (86, 11, 3))[0], 60),   # a 60 fps recorder losing frames
        'jitter': lambda i: Fraction(rng.randint(12, 21), 1000),             # screen capture, ms clock
        'hold': lambda i: Fraction(1, 30) if i % 25 else Fraction(4, 5),     # slides: a long still now and then
    }
    if pattern not in steps:
        raise ValueError(f'unknown VFR pattern {pattern!r}')
    index = 0
    while now < seconds:
        now += steps[pattern](index)
        out.append(now)
        index += 1
    return out


VFR_PATTERNS = ('pulldown', 'switch', 'dropped', 'jitter', 'hold')


# ---------------------------------------------------------------- coding order

def coded_order(count: int, gop: int, b_frames: int, *, pyramid: bool = False, ends_on_anchor: bool = False) -> list:
    """Display indices in decoding order for closed GOPs with a fixed B-frame pattern.

    Returns ``[(display index, 'I'|'P'|'B')]``. The last picture of a GOP is always coded
    forward, because a closed GOP may not refer to the next one. x264 turns that picture into
    a P; FFmpeg's own MPEG encoders (``ends_on_anchor``) start the next GOP early instead,
    unless the stream ends within one B run: then they extend the GOP to the last picture.
    """
    out = []
    if ends_on_anchor:
        gop = (gop - 1) // (b_frames + 1) * (b_frames + 1) + 1
    first, last = 0, -1
    while last + 1 < count:
        first = last + 1
        last = min(first + gop, count) - 1
        if ends_on_anchor and 0 < count - 1 - last <= b_frames:
            last = count - 1
        out.append((first, 'I'))
        previous = first
        while previous < last:
            anchor = min(previous + b_frames + 1, last)
            out.append((anchor, 'P'))
            inner = list(range(previous + 1, anchor))
            if pyramid and len(inner) >= 3:             # one referenced B in the middle
                middle = inner[len(inner) // 2]
                inner = [middle] + [i for i in inner if i != middle]
            out.extend((i, 'B') for i in inner)
            previous = anchor
    return out


def reorder_depth(order) -> int:
    """How many pictures a decoder must hold back so that display order comes out right."""
    depth = 0
    for position, (index, _) in enumerate(order):
        depth = max(depth, position - index)
    return depth


def decode_times(track: VideoTrack, order, depth: int | None = None) -> list:
    """DTS of every coded picture: display times reused in order, moved ``depth`` pictures ahead.

    The first ``depth`` stamps come from before the first PTS, by the distance the reordering
    needs. DTS never decreases and never exceeds the picture's own PTS.
    """
    depth = reorder_depth(order) if depth is None else depth
    pts = track.pts
    if not depth or len(pts) <= depth:
        return list(pts)
    lead = pts[depth] - pts[0]
    return [pts[i] - lead if i < depth else pts[i - depth] for i in range(len(pts))]
