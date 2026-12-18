"""Map global output frames to verified MP4 presentation samples."""
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path
import math

from .cuda_effect_route import Unsupported


@dataclass(frozen=True)
class Presentation:
    scale: int
    ticks: object = field(repr=False)
    first: Fraction
    mux: Fraction

    @property
    def delay(self):
        return self.first - self.mux

    def nearest(self, seconds):
        tick = (seconds - self.delay) * self.scale
        pos = bisect_left(self.ticks, math.ceil(tick))
        if pos and (pos == len(self.ticks) or
                    2*tick < int(self.ticks[pos-1]) + int(self.ticks[pos])):
            pos -= 1
        return pos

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


def aligned_clock(shape, w, h, rate, origin, duration, *, resample=False, tail=False):
    """A rounded start never shifts the output clock or the audio mix."""
    from .export_run_log import note_export
    grid = shape[7] if shape and len(shape) > 7 else None
    delay = grid.delay if grid else 0
    first = grid.nearest(origin) if grid else round(origin * rate)
    aligned = grid.stamp(first) if grid else first / rate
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
    elif not resample and origin >= delay and abs(aligned-origin)*rate > Fraction(3,5):
        reason = 'subframe'
    if reason:
        note_export('static_cuda_clock', dict(condition=reason, shape=str(shape), width=w, height=h,
                    rate=str(rate), start_plus_offset=str(origin), duration=str(duration), nearest=str(aligned)))
        raise Unsupported('clock', 'clock: ' + reason)
    samples = len(grid.ticks) if grid else round(shape[2]*shape[4])
    return aligned, min(math.ceil(duration*rate), samples-first + max(0, round((delay-origin)*rate)))


def _clips(job, binary, start, end):
    from .native_frame_windows import candidate, _stream_shape
    graph = job.direct_video_graph
    if not graph:
        path = Path(job.media_path).resolve()
        stat = path.stat()
        shape = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns, infer_matrix=False, recording=True)
        yield start, end, str(path), shape, 0
        return
    tracks = graph['video_tracks']
    if len(tracks)!=1 or graph.get('clip_transitions') or not tracks[0].get('enabled',True):
        raise Unsupported('static_cut')
    cursor = start
    for clip in sorted(tracks[0]['clips'], key=lambda c: c['timeline_in_ms']):
        left = max(start, Fraction(clip['timeline_in_ms'],1000))
        right = min(end, Fraction(clip['timeline_out_ms'],1000))
        if right <= left:
            continue
        if (left != cursor or not clip.get('enabled',True) or clip.get('envelopes')
                or abs(clip['source_out_ms'] - clip['source_in_ms'] -
                       (clip['timeline_out_ms'] - clip['timeline_in_ms'])) > 1):
            raise Unsupported('static_cut')
        local = replace(job, start_seconds=left, duration_seconds=right-left)
        single = dict(graph, video_tracks=[dict(tracks[0], clips=[clip])])
        shapes = []
        def check(shape, origin, length):
            if not shape:
                raise Unsupported('clock','clock: stream')
            shapes.append(shape)
        spec = candidate(local, single, binary, static_clock=check)
        if (not spec or spec['geometry'] or spec['masks'] or spec['shader_gpu'] or spec.get('static_grade')):
            raise Unsupported('geometry')
        yield left, right, spec['path'], shapes[0], spec['offset']
        cursor = right
    if cursor != end:
        raise Unsupported('static_cut')


def windows(job, binary, rate, *, resample=False):
    from .cuda_effect_route import _fixed_disk
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    result = []
    checked = set()
    for left, right, path, shape, offset in _clips(job, binary, start, end):
        if Path(path).suffix.lower() not in ('.mp4','.mov') or not _fixed_disk(Path(path)):
            raise Unsupported('source')
        first = math.ceil((left-start)*rate)
        last = math.ceil((right-start)*rate)
        if first >= last:
            continue
        origin = start + first/rate + offset
        aligned, available = aligned_clock(shape, job.settings.width, job.settings.height, rate,
                                           origin, right+offset-origin, resample=resample, tail=right == end and bool(shape and len(shape)>7))
        if shape[6][1] not in (1,2,5,6) or shape[6][3] not in (1,2,5,6,13):
            raise Unsupported('source')
        if result and shape[6][1:] != result[0].shape[6][1:]:
            raise Unsupported('source')
        grid = shape[7] if len(shape)>7 else None
        source = grid.nearest(origin) if grid else round(aligned*shape[4])
        lead = max(0, round((grid.delay-origin)*rate)) if grid else 0
        if not resample:
            if grid and path not in checked:
                # Tiny average-rate error is fine only if it never accumulates
                # into a dropped/duplicated frame. Otherwise use FFmpeg fps.
                import numpy as np
                phase = grid.ticks * (float(rate)/grid.scale) - np.arange(len(grid.ticks))
                if np.max(np.abs(phase)) > .20:
                    raise Unsupported('clock','clock: vfr')
                checked.add(path)
            if available < last-first:
                if not grid or not available or last-first-available > 2:
                    raise Unsupported('clock','clock: end')
        result.append(Window(first,last,path,shape,source,origin,lead))
    if not result:
        raise Unsupported('static_cut')
    return result
