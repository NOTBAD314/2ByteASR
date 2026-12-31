"""Map global output frames to verified MP4 presentation samples."""
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path
import math

from .cuda_effect_route import Unsupported
from .cut_frames import GUARD, HALF, clip_frames, frame_count, in_slices, snap_subframe_gap, snapped_source


@dataclass(frozen=True)
class Presentation:
    scale: int
    ticks: object = field(repr=False)
    first: Fraction
    mux: Fraction

    @property
    def delay(self):
        return self.first - self.mux

    def on_screen(self, seconds, ahead, rate, count):
        """The sample on screen at ``seconds``: the last one that starts at most ``ahead`` later, as in ``cut_frames``.

        Below zero while the sound has begun and the picture has not. Recorders stamp pictures a little beside their
        grid. The ``count`` pictures of a clip keep one distance from the samples, so that none is lost or shown twice:
        the distance of most of them counts, and an edge the stamps scatter around has half a millisecond on each side.
        """
        import numpy as np
        place = (seconds - self.delay)*rate
        begin = min(max(0, math.floor(place)), len(self.ticks)-1)
        beside = np.asarray(self.ticks[begin:begin+count+1], dtype=np.float64)*(float(rate)/self.scale)
        beside -= np.arange(begin, begin+len(beside))
        distance = float(np.median(beside))
        if np.max(np.abs(beside-distance)) > float(GUARD*rate):
            ahead = max(ahead, HALF + GUARD)
        return math.floor(place + ahead*rate - Fraction(distance))

    def stamp(self, index):
        return self.delay + Fraction(int(self.ticks[index]), self.scale)


@dataclass(frozen=True)
class Window:
    first: int
    last: int
    path: str
    shape: tuple
    source: int
    origin: Fraction
    lead: int = 0
    ahead: Fraction = HALF + GUARD

    @property
    def grid(self):
        return self.shape[7] if len(self.shape) > 7 else None

    def stamp(self, index):
        if self.grid:
            # A rounded last cut or a slightly longer audio track may need
            # the last decoded sample twice. Do not shorten the project.
            # Hold the first frame while an earlier audio stream begins.
            sample = self.source + max(0, index - self.first - self.lead)
            return self.grid.stamp(min(sample, len(self.grid.ticks)-1))
        return (self.source + index - self.first) / self.shape[4]


@dataclass(frozen=True)
class BlackWindow:
    """Black canvas before, between or after pictures. Never requests a source PTS."""
    first: int
    last: int
    path: str
    identity: tuple = ()
    black = True
    paint = False


def opening(shape, origin, ahead, rate, count):
    """Index of the picture on screen at source time ``origin``. Below zero: that many frames before the first picture."""
    if len(shape) > 7 and shape[7]:
        return shape[7].on_screen(origin, ahead, rate, count)
    return math.floor((origin + ahead)*rate)


def aligned_clock(shape, w, h, rate, origin, duration, *, ahead=HALF+GUARD, resample=False, tail=False):
    """(time of the first picture, frames to show from there). A rounded start never shifts the output clock or the audio mix."""
    from .export_run_log import note_export
    grid = shape[7] if shape and len(shape) > 7 else None
    delay = grid.delay if grid else 0
    pace = shape[4] if resample and shape and shape[4] else rate
    first = opening(shape, origin, ahead, pace, max(1, math.ceil(duration*pace))) if shape else 0
    samples = len(grid.ticks) if grid else round(shape[2]*shape[4]) if shape and shape[4] else 0
    aligned = grid.stamp(min(max(0, first), samples-1)) if grid else first / pace
    reason = None
    if not shape or not shape[4]:
        reason = 'stream'
    elif (shape[0]*h != shape[1]*w if resample else shape[:2] != (w,h)):
        reason = 'dimensions'
    elif not resample and abs(shape[4]-rate) > rate/10000:
        reason = 'rate'
    elif not shape[5]:
        reason = 'vfr'
    elif any(x % 2 for x in (w,h,*shape[:2])) or max(w,h) > 4096:
        reason = 'surface'
    elif origin < 0 or duration <= 0 or origin >= shape[2]+delay:
        reason = 'range'
    elif origin + duration > shape[2]+delay + (1/rate if tail else Fraction(1,1000)):
        reason = 'end'
    if reason:
        note_export('static_cuda_clock', dict(condition=reason, shape=str(shape), width=w, height=h,
                    rate=str(rate), start_plus_offset=str(origin), duration=str(duration), on_screen=str(aligned)))
        raise Unsupported('clock', 'clock: ' + reason)
    return aligned, min(math.ceil(duration*rate), samples-first)


def _clips(job, binary, start, end, *, gap_rate=None):
    """(In, Out, file, shape, clip, asset) of the one picture track. A plain recording has no clip."""
    from .native_frame_windows import candidate, _stream_shape
    graph = job.direct_video_graph
    if not graph:
        path = Path(job.media_path).resolve()
        stat = path.stat()
        shape = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns, infer_matrix=False, recording=True)
        yield start, end, str(path), shape, None, None
        return
    tracks = graph['video_tracks']
    if (len(tracks)!=1 or any(t.get('media') != 'audio' for t in graph.get('clip_transitions') or ())
            or not tracks[0].get('enabled',True)):
        raise Unsupported('static_cut')
    assets = {asset['asset_id']: asset for asset in graph['media_pool']}
    cursor = start
    for clip in sorted(in_slices(tracks[0]['clips']), key=lambda c: c['timeline_in_ms']):
        left = max(start, Fraction(clip['timeline_in_ms'],1000))
        right = min(end, Fraction(clip['timeline_out_ms'],1000))
        if right <= left:
            continue
        # The direct FFmpeg graph snaps sub-frame slivers back to the
        # previous edge. Leave this clock to FFmpeg when the two disagree.
        if (left < cursor or (left > cursor and (not gap_rate or (left-cursor)*gap_rate < 1))
                or not clip.get('enabled',True) or clip.get('envelopes')
                or abs(clip['source_out_ms'] - clip['source_in_ms'] -
                       (clip['timeline_out_ms'] - clip['timeline_in_ms'])) > 1):
            raise Unsupported('static_cut')
        local = replace(job, start_seconds=left, duration_seconds=right-left)
        # Only audio seams survived the gate. The untouched graph continues
        # into the continuous audio mixer, never into the single-video probe.
        single = dict(graph, video_tracks=[dict(tracks[0], clips=[clip])], clip_transitions=[])
        shapes = []
        def check(shape, origin, length):
            if not shape:
                raise Unsupported('clock','clock: stream')
            shapes.append(shape)
        spec = candidate(local, single, binary, static_clock=check)
        if (not spec or spec['geometry'] or spec['masks'] or spec['shader_gpu'] or spec.get('static_grade')):
            raise Unsupported('geometry')
        yield left, right, spec['path'], shapes[0], clip, assets.get(clip['asset_id'], {})
        cursor = right
    if cursor != end and not gap_rate:
        raise Unsupported('static_cut')


def windows(job, binary, rate, *, resample=False):
    from .cuda_effect_route import _fixed_disk
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    total = frame_count(job.duration_seconds, rate)
    result = []
    loose, before = {}, None
    for left, right, path, shape, clip, asset in _clips(job, binary, start, end, gap_rate=None if resample else rate):
        if Path(path).suffix.lower() not in ('.mp4','.mov') or not _fixed_disk(Path(path)):
            raise Unsupported('source')
        first, last = clip_frames(clip, start, rate, total) if clip else (0, total)
        if clip and not resample:
            edge = result[-1].last if result else 0
            if first > edge and snap_subframe_gap(first, edge, clip['timeline_in_ms'], start, rate) != first:
                raise Unsupported('static_cut')
        if first >= last:
            continue
        at = start + first/rate
        delta = clip['source_in_ms'] - clip['timeline_in_ms'] if clip else 0
        pace = shape[4] if resample and shape and shape[4] else rate
        # FFmpeg opens a recording without a project on the first picture at or after the start, on the processor as well.
        origin, ahead = snapped_source(clip, asset, at, rate, 1) if clip else (start, 1/pace - GUARD)
        aligned, available = aligned_clock(shape, job.settings.width, job.settings.height, rate, origin, right-at,
                                           ahead=ahead, resample=resample, tail=right == end and bool(shape and len(shape)>7))
        if shape[6][1] not in (1,2,5,6) or shape[6][3] not in (1,2,5,6,13):
            raise Unsupported('source')
        if result and shape[6][1:] != result[0].shape[6][1:]:
            raise Unsupported('source')
        grid = shape[7] if len(shape)>7 else None
        source = opening(shape, origin, ahead, pace, math.ceil((last-first)*pace/rate))
        if not resample:
            if grid and path not in loose:
                # Tiny average-rate error is fine only if it never accumulates
                # into a dropped/duplicated frame. Otherwise use FFmpeg fps.
                import numpy as np
                phase = grid.ticks * (float(rate)/grid.scale) - np.arange(len(grid.ticks))
                if np.max(np.abs(phase)) > .20:
                    raise Unsupported('clock','clock: vfr')
                loose[path] = np.max(np.abs(phase)) > float(GUARD*rate)
            if loose.get(path) and before == (path, first, delta):
                # Razor slices of one recording: a stamp beside a frame edge is not judged anew for each of them.
                source = result[-1].source - result[-1].lead + first - result[-1].first
            if available < last-first:
                if not grid or not available or last-first-available > 2:
                    raise Unsupported('clock','clock: end')
        result.append(Window(first, last, path, shape, max(0, source), origin, max(0, -source), ahead))
        before = path, last, delta
    if not result:
        raise Unsupported('static_cut')
    if resample or not job.direct_video_graph:
        return result
    # Only insert whole black spans that the direct filtergraph would emit.
    windows, edge = [], 0
    for cut in result:
        if cut.first > edge:
            windows.append(BlackWindow(edge, cut.first, cut.path))
        windows.append(cut)
        edge = cut.last
    if edge < total:
        windows.append(BlackWindow(edge, total, result[-1].path))
    if len(windows) != len(result) and any(c.shape[6] != (1,1,1,1) for c in result):
        raise Unsupported('source', 'black window requires verified BT.709 limited colour')
    return windows
