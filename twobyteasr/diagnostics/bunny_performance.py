"""Bounded counters for the Qt raster mascot and its GUI watchdog."""
from collections import Counter, deque
import math
import time

from .editor_diagnostics import latency_stats, record

_frames = deque(maxlen=300)
_recoveries = Counter()
_rasters = (0, 0)
_last_summary = 0.0
_latest = ()
_observer_installed = False


def observe(app):
    """Install the existing independent watchdog before the resident appears."""
    global _observer_installed
    if _observer_installed:
        return
    from .gui_stall_watchdog import install
    watcher = install(app)
    if watcher is None:
        return
    watcher.add_context('bunny', snapshot)
    watcher.add_native_probe('bunny_last_frames', snapshot)
    app.aboutToQuit.connect(watcher.stop)
    _observer_installed = True


def raster_lifetime(created=0, destroyed=0):
    global _rasters
    _rasters = (_rasters[0] + created, _rasters[1] + destroyed)


def recovery(reason):
    _recoveries[reason] += 1


def snapshot():
    # Plain Python data read from either thread. No Qt access during a stall.
    return dict(latest=_latest, recent_frames=tuple(_frames)[-8:], raster_instances_created=_rasters[0],
                raster_instances_destroyed=_rasters[1], recoveries=dict(_recoveries))


def frame(*, elapsed_ms, simulation_ms, simulation, layers, width, height, pending, cache_bytes, interval_ms):
    global _last_summary, _latest
    reason, raw_dt, applied_dt, steps = simulation
    if reason and reason != 'clock_rebased':
        recovery(reason)
    raw_ms = round(raw_dt * 1000, 3) if math.isfinite(raw_dt) else None
    sample = (round(elapsed_ms, 3), round(simulation_ms, 3), raw_ms, round(applied_dt * 1000, 3), steps)
    _frames.append(sample)
    _latest = (layers, width, height, pending, cache_bytes, interval_ms, *sample)
    now = time.monotonic()
    if now - _last_summary >= 30:
        _last_summary = now
        samples = tuple(_frames)
        from .gui_stall_watchdog import instance
        watcher = instance()
        record('bunny.performance', module='bunny', raster_backend='qt_raster',
               drawn_layers=layers, viewport=[width, height], pending=pending,
               cache_bytes=cache_bytes, interval_ms=interval_ms,
               gui_paint=latency_stats(row[0] for row in samples),
               simulation=latency_stats(row[1] for row in samples),
               frame_gap=latency_stats(row[2] for row in samples if row[2] is not None and row[2] > 0),
               gui_heartbeat=watcher.lag_stats(30)['percentiles'] if watcher is not None else {},
               max_substeps=max(row[4] for row in samples),
               tail=samples[-8:], recovery_counts=dict(_recoveries),
               created=_rasters[0], destroyed=_rasters[1])
