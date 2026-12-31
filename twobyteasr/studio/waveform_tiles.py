"""Prepare waveform geometry on one worker, with one replaceable viewport job."""
from __future__ import annotations

from collections import OrderedDict
import copy
import time
import weakref

from PySide6.QtCore import QObject, QPointF, Signal
from PySide6.QtGui import QPainterPath, QPolygonF

from ..playback.waveform_cache import WaveformCache
from ..rendering.latest_work import LatestWork
from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR, ResourceKind


def window_complete(cache, level, start, end, count):
    """A completed source can have valid silence beyond its decoded audio tail."""
    if hasattr(level,'index_complete'):
        return level.index_complete
    metadata = getattr(cache, 'metadata', None)
    if metadata is not None and not bool(getattr(metadata, 'incomplete', True)):
        return True
    origin = float(getattr(metadata, 'sample_timeline_origin_ms', 0.0) or 0.0)
    span = float(end)-max(float(start), origin)
    if span <= 0:
        return True
    expected = max(1.0, span/level.milliseconds_per_frame)
    return count >= expected*.98


def bucket_geometry(cache, level, start, end, width, count, indices):
    """x of each bucket group's middle and of the window's outer bucket edges, in [0, width].

    Buckets sit at their own source time (2026-12-18): the first one read starts at
    ``window_first_ms``, up to one bucket before ``start`` or at a late stream's
    origin. Drawing it at ``start`` and each value at its bucket's start put peaks
    up to a bucket (16 ms at the finest level) away from where they are heard.
    """
    import numpy as np
    span = max(1e-6, float(end) - float(start))
    px_per_ms = max(1.0, width) / span
    first_ms = getattr(cache, 'window_first_ms', None)
    if callable(first_ms):
        first = float(first_ms(level, start))
    else:
        origin = float(getattr(getattr(cache, 'metadata', None), 'sample_timeline_origin_ms', 0.0) or 0.0)
        first = max(float(start), origin)
    bucket = float(level.milliseconds_per_frame)
    offset = first - float(start)
    stops = np.append(indices[1:], count)
    xs = np.clip((offset + (indices + stops) * 0.5 * bucket) * px_per_ms, 0.0, max(1.0, width))
    left = min(max(1.0, width), max(0.0, offset * px_per_ms))
    right = min(max(1.0, width), max(0.0, (offset + count * bucket) * px_per_ms))
    return xs, left, right


def build_envelope(cache, start, end, pixels, width):
    """No widgets or pixmaps; a path is private to this job until publication."""
    import numpy as np
    began=time.perf_counter()
    level,pairs=cache.read_window(start,end,pixels)
    complete = window_complete(cache, level, start, end, len(pairs))
    if not len(pairs):
        if complete:
            return QPainterPath(),dict(level=level.level,
                milliseconds_per_bucket=level.milliseconds_per_frame,
                buckets=0,vertices=0,render_ms=(time.perf_counter()-began)*1000),True
        return None
    def heights(values):
        value=np.abs(values)
        return np.clip((20.0*np.log10(np.maximum(value,1e-5))+48.0)/48.0,0.0,1.0)
    stride=max(1,int(np.ceil(len(pairs)/max(1,pixels/2))))
    indices=np.arange(0,len(pairs),stride)
    highs=heights(np.maximum.reduceat(pairs[:,1],indices)).tolist()
    lows=heights(np.minimum.reduceat(pairs[:,0],indices)).tolist()
    middles,first,last=bucket_geometry(cache,level,start,end,width,len(pairs),indices)
    # The outer buckets have edges too; without them every tile stopped short and the gap to the next
    # one looked like a cut in the sound (2026-12-18).
    xs=[first,*middles.tolist(),last]
    highs=[highs[0],*highs,highs[-1]];lows=[lows[0],*lows,lows[-1]]
    points=[QPointF(x,-v) for x,v in zip(xs,highs)]
    points.extend(QPointF(x,v) for x,v in reversed(list(zip(xs,lows))))
    path=QPainterPath();path.addPolygon(QPolygonF(points));path.closeSubpath()
    stats=dict(level=level.level,milliseconds_per_bucket=level.milliseconds_per_frame,
        buckets=len(pairs),vertices=len(points),render_ms=(time.perf_counter()-began)*1000)
    return path,stats,complete


class WaveformTileWorker(QObject):
    ready=Signal(object,object,object,object)

    def __init__(self,parent):
        super().__init__(parent)
        owner = getattr(getattr(parent, "_fx_page", None), "_resource_governor", None)
        self.governor = owner if hasattr(owner, "wait_for_refinement") else GLOBAL_RESOURCE_GOVERNOR
        self.work=LatestWork('timeline-waveform-tiles')
        self.serial=0;self.signature=None;self.closed=False
        self.readers=OrderedDict()
        weak=weakref.ref(self)
        def retired(*_):
            worker=weak()
            if worker is not None:worker.close()
        parent.destroyed.connect(retired)

    def submit(self,jobs,epoch):
        signature=(id(epoch),tuple((key,id(job[0])) for key,job in jobs.items()))
        if self.closed or signature==self.signature:
            return
        self.signature=signature;self.serial+=1;serial=self.serial
        frozen=tuple(jobs.items())
        # The running job keeps its own reference through its last native read.
        readers = self.readers
        def run():
            try:
                def retired():
                    return self.closed or serial != self.serial

                # Keep the first visible response immediate. Other geometry
                # yields in small groups, never while a native read is open.
                for index, (key, (cache, start, end, pixels, width)) in enumerate(frozen):
                    if retired():
                        return
                    if index % 4 == 1 and not self.governor.wait_for_refinement(
                            ResourceKind.WAVEFORM_TILE, cancelled=retired):
                        return
                    try:
                        reader=cache
                        if isinstance(cache,WaveformCache):
                            # The GUI and the worker never mutate the same mmap/
                            # bucket caches. Retain the real owner and its leases.
                            row=readers.get(id(cache))
                            if row is None or row[0] is not cache:
                                reader=copy.copy(cache)
                                reader._maps={};reader._tiles=OrderedDict()
                                reader.stats={'hits':0,'misses':0,'points':0};reader._storage_leases=[]
                                readers[id(cache)]=(cache,reader)
                            else:reader=row[1]
                            readers.move_to_end(id(cache))
                            while len(readers)>8:readers.popitem(last=False)
                        result=build_envelope(reader,start,end,pixels,width)
                    except (OSError,ValueError):result=None
                    if self.closed or serial != self.serial:return
                    try:self.ready.emit(epoch,key,cache,result)
                    except RuntimeError:return
            finally:
                # Even a failing decode must not suppress a later retry.
                if serial == self.serial:
                    self.signature = None
        self.work.submit(run)

    def retire_project(self):
        # Invalidate waiting work, but never mutate the map in use by a
        # native read. Its callback owns that map until the read returns.
        self.serial += 1
        self.signature = None
        self.readers = OrderedDict()
        with self.work.condition:
            self.work.pending = None

    def close(self):
        self.closed = True
        self.retire_project()
        self.work.close()
