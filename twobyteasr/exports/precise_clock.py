"""A project frame samples the source picture already visible at that instant."""
from dataclasses import dataclass
from fractions import Fraction
from math import floor

from .cut_frames import frame_index, on_grid, snap_subframe_gap, snapped_source


def source_frame(stamp, rate):
    return floor(stamp * rate)


@dataclass(frozen=True)
class Retime:
    """Select from an already verified CFR source, relative to the first sample."""
    phase: Fraction
    speed: Fraction
    count: int

    def sample(self, n):
        return floor(self.phase + n * self.speed)


def quantize(parts, rate, *, placements_ms=None):
    return quantize_edits(parts, rate, placements_ms=placements_ms)[0]


def quantize_edits(parts, rate, *, placements_ms=None, timing=None, start=Fraction(0)):
    """Half-open film intervals. Only the video is quantized, never PCM/cues. ``start``: the project time the export begins at."""
    retimes = {}
    rate = Fraction(rate).limit_denominator(100100)
    if rate <= 0:
        raise ValueError('帧率无效')
    cursor = Fraction(0)
    result, take, played = [], None, None

    def frame(at):
        return max(0, frame_index((start+at)*1000, start, rate))

    for i, (path, first, stop) in enumerate(parts):
        a, b = Fraction(str(first)), Fraction(str(stop))
        if not 0 <= a < b:
            raise ValueError('素材范围无效')
        origin = cursor if placements_ms is None else Fraction(placements_ms[i], 1000)
        output = frame(cursor)
        if origin != cursor:
            # The ordinary renderer may cover a sub-frame gap with the
            # incoming picture. Neither sound nor project positions move.
            if (origin < cursor or origin-cursor >= 1/rate or
                    snap_subframe_gap(frame(origin), output, start*1000+placements_ms[i], start, rate) != output):
                raise ValueError('有需要保留的画面空隙')
        duration, speed = timing[i] if timing else (b - a, Fraction(1))
        end = origin + duration
        count = frame(end) - output
        # A razor cut that takes nothing away keeps the clock of its take.
        if played != (path, a, origin, 1) or speed != 1:
            take = dict(timeline_in_ms=(start+origin)*1000, source_in_ms=a*1000)
        played = path, b, end, speed
        if count:
            # Project boundaries are rounded only once, after accumulating
            # time. Keep the fractional source phase across NTSC cuts.
            at = on_grid(start, rate) + output/rate
            shown, ahead = snapped_source(take, dict(canonical_source=path, video_metadata=dict(fps=rate)), at, rate, speed, at)
            stamp = shown + ahead
            first = source_frame(stamp, rate)
            stop = first + count
            if speed != 1:
                warp = Retime(stamp * rate - first, speed, count)
                retimes[len(result)] = warp
                stop = first + warp.sample(count - 1) + 1
            left, right = float(first / rate), float(stop / rate)
            # A razor mark is still transparent after the last speed edit
            # is reset. Join only adjacent samples of the same source. Keep
            # audio cuts independent and the untimed quantize API one-to-one.
            if (timing is not None and speed == 1 and result and len(result)-1 not in retimes
                    and result[-1][0] == path and result[-1][2] == left):
                result[-1] = (path, result[-1][1], right)
            else:
                result.append((path, left, right))
        cursor = end
    return result, retimes


def aligned_stamp(path, stamp, fps):
    """Use sample-table evidence, never a nominal FPS guess for VFR or edit lists."""
    from pathlib import Path
    from .native_frame_windows import _stream_shape
    path = Path(path)
    if path.suffix.lower() != '.mp4' or stamp < 0:
        return None
    try:
        st = path.stat()
        shape = _stream_shape(str(path), st.st_size, st.st_mtime_ns, infer_matrix=False)
    except (ImportError, OSError, ValueError, IndexError, RuntimeError, StopIteration):
        return None
    if shape and shape[5] and shape[4] == fps and stamp < shape[2]:
        return source_frame(stamp, fps) / fps
    return None


def reference_rate(graph, media_path):
    """Recover an NTSC clock only for a rounded display rate and verified CFR."""
    from pathlib import Path
    value = graph.get('fps')
    if value not in (23.976, 29.97, 59.94):
        return value
    rate = Fraction(round(value * 1001), 1001)
    reference = next((a for a in graph.get('media_pool', ())
                      if a.get('canonical_source') == media_path), None)
    if reference and aligned_stamp(Path(media_path), Fraction(0), rate) is not None:
        return float(rate)
    return value
