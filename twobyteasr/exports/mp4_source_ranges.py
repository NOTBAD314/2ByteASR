"""Map an export to source samples and check them against physically present MP4 packets."""
from fractions import Fraction
from functools import lru_cache
import math
import os
from pathlib import Path

from .cut_frames import frame_index


def path_key(path):
    return os.path.normcase(os.path.abspath(path))


def source_ranges(graph, job):
    """Per (source, stream type, ordinal) reads, in seconds on the container clock."""
    from ..timeline.studio_transitions import transition_windows
    from ..timeline.clip_time_mapper import project_to_source_exact
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds)) if job.duration_seconds else Fraction(graph['duration_ms'], 1000)
    fps = Fraction(str(job.settings.fps or graph.get('fps') or 0))
    assets = {a['asset_id']: a for a in graph.get('media_pool', ())}
    windows = transition_windows(graph, 'video')
    result = {}

    def add(path, kind, ordinal, lo, hi, step):
        result.setdefault(path_key(path), {}).setdefault((kind, ordinal), []).append((lo, hi, step))

    for track in graph.get('video_tracks', ()):
        if not track.get('enabled',True):
            continue
        for c in track.get('clips', ()):
            asset = assets[c['asset_id']]
            if not c.get('enabled',True) or (asset.get('video_metadata') or {}).get('has_video') is False:
                continue
            clip = {**c, **windows.get((track['id'], c['id']), windows.get(c['id'], {}))}
            a = max(start, Fraction(clip['timeline_in_ms'], 1000))
            b = min(end, Fraction(clip['timeline_out_ms'], 1000))
            if a >= b:
                continue
            if fps:
                first, last = max(0, frame_index(a*1000, start, fps)), frame_index(b*1000, start, fps)-1
                if last < first:
                    continue
                lo = project_to_source_exact(clip, max(start+first/fps, a))      # its first frame may start a fraction of a millisecond earlier
                hi = project_to_source_exact(clip, start+last/fps)
            else:
                lo = project_to_source_exact(clip, a)
                hi = lo + (b-a)*Fraction(str(clip.get('playback_rate',1)))
            step = Fraction(str(clip.get('playback_rate') or 1))/fps if fps else None
            add(asset['canonical_source'], 'video', 0, lo, hi, step)
    if getattr(job.settings, 'audio_codec', None) != 'none':
        for layer in graph.get('audio_mix') or ():
            a = max(start, Fraction(layer['timeline_in_ms'], 1000))
            b = min(end, Fraction(layer['timeline_out_ms'], 1000))
            if b <= a:
                continue
            rate = Fraction(str(layer.get('playback_rate',1)))
            lo = Fraction(layer['source_in_ms'],1000) + (a-Fraction(layer['timeline_in_ms'],1000))*rate
            hi = lo+(b-a)*rate
            lo = max(lo, Fraction(str(layer.get('stream_start_ms') or 0))/1000)
            if hi > lo:
                add(layer['source_path'], 'audio', int(layer.get('stream_index',0)), lo, hi, None)
    return result


@lru_cache(maxsize=128)
def _damaged_streams(path, size, mtime, revision=None):
    """For each truncated stream, keep its intact prefix and any reordered tail pictures.

    The MP4 index uses decode time. Earlier complete packets may have presentation
    times beyond the first missing DTS (B frames). Consult the packets near that
    boundary without treating a short read of a broken packet as a whole frame.
    """
    import av
    bad = {}
    try:
        with av.open(path, timeout=4) as mux:
            if 'mov' not in mux.format.name.split(','):
                return bad
            origin = Fraction(mux.start_time or 0, 1_000_000)
            for kind in ('video','audio'):
                for ordinal,stream in enumerate(getattr(mux.streams,kind)):
                    missing = next(((i,e.timestamp) for i,e in enumerate(stream.index_entries)
                                    if e.pos >= 0 and e.size > 0 and e.pos+e.size > size), None)
                    if missing is None:
                        continue
                    index, dts = missing
                    spans = []
                    bad[kind,ordinal] = spans
                    if not index:
                        continue
                    tick = stream.time_base
                    cutoff = dts*tick-origin
                    spans.append((None, cutoff))
                    try:
                        mux.seek(stream.index_entries[index-1].timestamp, stream=stream, backward=True)
                        extra = []
                        for packet in mux.demux(stream):
                            if packet.dts is None or packet.dts >= dts:
                                break
                            if packet.pts is None or packet.pos is None or packet.pos+packet.size > size or not packet.duration:
                                continue
                            a = packet.pts*tick-origin
                            if a+packet.duration*tick > cutoff:
                                extra.append((a, a+packet.duration*tick))
                        for a,b in sorted(extra):
                            prev,end = spans[-1]
                            if a<=end:
                                spans[-1] = prev,max(end,b)
                            else:
                                spans.append((a,b))
                    except (ValueError, OSError, EOFError):
                        pass  # only the intact prefix is proven
    except (OSError, ValueError, EOFError):
        pass  # other opening and decoding errors go through ordinary preflight
    return bad


def _covered(spans, lo, hi, step):
    # Audio needs a continuous half-open span. A video asks for discrete
    # source PTS. A lower output rate or faster clip may jump over a hole.
    if step is None:
        return any((a is None or lo >= a) and hi <= b for a,b in spans)
    next_sample = lo
    for a,b in spans:
        if next_sample >= b:
            continue
        if a is not None and next_sample < a:
            return False
        if hi < b:
            return True
        next_sample = lo + math.ceil((b-lo)/step)*step
        if next_sample > hi:
            return True
    return False


def truncated_recording(source, ranges=None):
    path = Path(source)
    if path.suffix.lower() not in {'.mp4','.mov','.m4v','.m4a','.3gp','.3g2'}:
        return False
    stat = path.stat()
    from ..system.cache_identity import file_revision
    try:
        revision = file_revision(path, allow_scan=False)
    except OSError:
        # Keep checking the index when a trustworthy change clock is unavailable.
        damaged = _damaged_streams.__wrapped__(str(path.absolute()), stat.st_size, stat.st_mtime_ns)
    else:
        damaged = _damaged_streams(str(path.absolute()), stat.st_size, stat.st_mtime_ns, revision)
    if ranges is None:
        return bool(damaged)
    return any(not _covered(spans, lo, hi, step)
               for stream,spans in damaged.items() for lo,hi,step in ranges.get(stream, ()))


def truncation_check(graph, job):
    # Ordinary intact files use only the cached index check. Compute timeline
    # and transition ranges once, and only for a job containing a truncated file.
    ranges = None
    def missing(path):
        nonlocal ranges
        if not truncated_recording(path):
            return False
        if ranges is None:
            ranges = source_ranges(graph, job)
        return truncated_recording(path, ranges.get(path_key(path), {}))
    return missing
