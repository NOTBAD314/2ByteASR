"""Overlap bounded recording checks with layout. Normal preflight remains authoritative."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import time


def start_warmup(graph, ffmpeg, cancelled):
    """Read a single fixed-disk MP4 only when repeated cuts can benefit from its index."""
    from .cuda_effect_route import _fixed_disk
    clips = [c for track in graph.get('video_tracks', ()) for c in track.get('clips', ())]
    if len(clips) < 2:
        return None
    used = {clip['asset_id'] for clip in clips}
    sources = {asset['canonical_source'] for asset in graph.get('media_pool', ())
               if asset['asset_id'] in used and asset.get('canonical_source')}
    if len(sources) != 1:
        return None
    path = Path(sources.pop())
    if path.suffix.lower() not in ('.mp4', '.mov') or not _fixed_disk(path):
        return None
    return _Warmup(path, ffmpeg, cancelled)


class _Warmup:
    def __init__(self, path, ffmpeg, cancelled):
        self.stop = Event()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='export-recording')
        self.future = self.pool.submit(_observe, path, ffmpeg,
            lambda: self.stop.is_set() or bool(cancelled and cancelled()))

    def finish(self):
        began = time.perf_counter()
        try:
            result = self.future.result()
        except Exception as exc:
            # The normal preflight checks the actual resolved source and reports any errors.
            result = dict(status='unavailable', reason=type(exc).__name__)
        return dict(result, wait_seconds=time.perf_counter()-began)

    def close(self):
        self.stop.set()
        self.pool.shutdown(wait=True)


def _observe(path, ffmpeg, cancelled):
    from .export_media import _probe, _check_cancel, truncated_recording
    from .native_frame_windows import _stream_shape
    timings = {}
    started = time.perf_counter()
    path = path.resolve()
    before = path.stat()
    _check_cancel(cancelled)
    if truncated_recording(path):
        return dict(status='check_selected_ranges')
    timings['source_lookup_seconds'] = time.perf_counter()-started
    clock = time.perf_counter()
    index = _probe(str(ffmpeg), str(path), before.st_size, before.st_mtime_ns, cancelled, warm=timings)
    timings['timestamp_index_seconds'] = time.perf_counter()-clock
    if index is None:
        return dict(timings, status='check_selected_ranges')
    _check_cancel(cancelled)
    clock = time.perf_counter()
    _stream_shape(str(path), before.st_size, before.st_mtime_ns, infer_matrix=False, recording=True)
    timings['source_shape_seconds'] = time.perf_counter()-clock
    return dict(timings, status='ready', frames=len(index.pts), seconds=time.perf_counter()-started)
