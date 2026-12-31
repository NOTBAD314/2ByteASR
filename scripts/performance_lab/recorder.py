"""Bounded in-process flight recorder. No arbitrary strings or locals on disk."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import gc
import itertools
import json
import math
from pathlib import Path
import sys
import threading
from time import perf_counter_ns as now
from zipfile import ZipFile, ZIP_DEFLATED
from .flight import FRAMES, OPEN

LEVELS = (50, 100, 250, 500, 1000)
STAGES = frozenset("""begin input command transaction ipc reply worker core lock projection refresh layout
timeline list paint seek desktop mpv_video switch ffmpeg background cache save autosave gc stall
resource stack timer queued update operation dispatch readback frame encode playback""".split())
FIELDS = frozenset("""pixels count cpu system_cpu free_mb rss_mb faults read write disk_ms
threads active_threads child_cpu child_mb children gpu vram_mb live_bytes request_bytes
response_bytes generation collected hits misses bytes dropped failed threshold partial""".split())
MODULES = FRAMES + ('list_map','studio_video_flow','studio_cut_preview','timeline_paint','studio_workspace',
           'timeline_media_lanes','persistence_queue','studio_save','studio_ui', 'document_client', 'native_projection', 'native_intent', 'studio_playback_flow',
           'studio_mpv', 'studio_cue_table', 'waveform_timeline', 'studio_project_controller',
           'unified_document', 'studio_project', 'studio_export_workspace', 'studio_video',
           'studio_timeline', 'studio_latency_ledger', 'studio_page', 'studio_cue_controller')


def numeric(x):
    return type(x) in (int, float) and -1e18 < x < 1e18 and math.isfinite(x)


def clean(e):
    # Reconstruct rather than redact. Never export arbitrary keys or metadata.
    if not isinstance(e, dict) or e.get('stage') not in STAGES:
        raise ValueError('unknown stage')
    data = {k: v for k, v in e.items() if k in FIELDS and numeric(v)}
    for k in ('start', 'end', 'trace', 'rev', 'lane', 'id', 'parent'):
        v = e.get(k, 0)
        if type(v) is not int or not 0 <= v < 2**63:
            raise ValueError('invalid event')
        data[k] = v
    if data['end'] < data['start']:
        raise ValueError('clock reversal')
    data['stage'] = e['stage']
    if e.get('frames'):
        data['frames'] = [[m, n] for m, n in e['frames'][:24]
                          if m in (*MODULES, 'other') and type(n) is int and 0 < n < 100000]
    return data


def export(events, path):
    rows = sorted(map(clean, events), key=lambda e: e['start'])
    origin = rows[0]['start'] if rows else 0
    chrome = []
    for e in rows:
        e['start'] -= origin
        e['end'] -= origin
        chrome.append(dict(name=e['stage'], ph='X', pid=2 if e['lane']==2 else 1, tid=e['lane'],
                           ts=e['start']/1000, dur=(e['end']-e['start'])/1000,
                           args={k:v for k,v in e.items() if k not in ('start','end','stage')}))
    with ZipFile(path, 'x', ZIP_DEFLATED) as z:
        z.writestr('events.json', json.dumps(rows))
        z.writestr('chrome.json', json.dumps(dict(traceEvents=chrome)))


class Recorder:
    def __init__(self, folder, capacity=16000, pre=3, post=.5, detailed=False, journal=False, adaptive=False):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.ring = deque(maxlen=capacity)
        self.pre, self.post = int(pre*1e9), int(post*1e9)
        self.context = ContextVar('lab', default=(0,0,0))
        self.serial = itertools.count(1)
        self.ui = threading.get_ident()
        self.lanes = {self.ui:1}
        self.stop = threading.Event()
        self.pending = deque(maxlen=32)
        self.detailed = detailed
        self.gc_starts = {}
        self.active = (0,0,0)
        self.errors = 0
        self.adaptive = adaptive
        self.sample_until = 0
        self.resources = None
        self.journal = None
        if journal:
            from .flight import Journal
            self.journal_path=self.folder/f'flight-{now()}.bin'
            self.journal=Journal(self.journal_path)
        self.timer = self.thread = None
        self.last = now()

    def emit(self, stage, start=None, end=None, *, context=None, lane=None, ident=None, **fields):
        t = now()
        trace, rev, parent = context or self.context.get()
        if lane is None:
            tid = threading.get_ident()
            lane = self.lanes.setdefault(tid, len(self.lanes)+3)
        start=t if start is None else start
        end=t if end is None else end
        ident=ident or next(self.serial)
        if self.journal:
            self.journal.append(stage,start,end,trace,rev,lane,ident,parent)
            if stage=='stack':
                self.journal.stack(ident,start,fields.get('frames',()))
        self.ring.append(dict(fields,stage=stage,start=start,end=end,trace=trace,rev=rev,lane=lane,
                              parent=parent,id=ident))

    @contextmanager
    def span(self, stage, revision=None, **fields):
        parent = self.context.get()
        ident = next(self.serial)
        trace = ident if revision is not None else parent[0]
        rev = int(revision) if revision is not None else parent[1]
        token = self.context.set((trace,rev,ident))
        ui = threading.get_ident()==self.ui
        if ui:
            self.active = self.context.get()
        start = now()
        if self.journal and (stage=='operation' or stage in OPEN):
            lane=self.lanes.setdefault(threading.get_ident(),len(self.lanes)+3)
            self.journal.append('begin' if stage=='operation' else 'open_'+stage,start,start,
                                trace,rev,lane,ident,0 if revision is not None else parent[2])
        try:
            yield trace
        except BaseException:
            fields['failed'] = 1
            raise
        finally:
            self.emit(stage, start, context=(trace,rev,0 if revision is not None else parent[2]),
                      ident=ident, **fields)
            self.context.reset(token)
            if ui:
                self.active = parent

    def wrap(self, fn, stage='background'):
        ctx = copy_context()
        def run(*a, **kw):
            with self.span(stage):
                return fn(*a, **kw)
        return lambda *a, **kw: ctx.copy().run(run, *a, **kw)

    def beat(self):
        t, start = now(), self.last
        self.last = t
        if t-start >= 50_000_000:
            self.pending.append((start,t,self.active))

    def _gc(self, phase, info):
        i = threading.get_ident()
        if phase=='start':
            self.gc_starts[i] = now()
        elif i in self.gc_starts:
            self.emit('gc', self.gc_starts.pop(i), generation=info['generation'], collected=info['collected'])

    def _save(self, start, end, context, before, partial=False, window_start=None):
        try:
            level = max(x for x in LEVELS if end-start >= x*1000000)
            self.emit('stall', start, end, context=context, lane=3, threshold=level, partial=int(partial))
            rows = {e['id']:e for e in (*before,*self.ring.copy())
                    if e['end']>=(window_start or start)-self.pre and e['start']<=end+self.post}
            export(rows.values(), self.folder/f'gap-{start}-{level}-{int(partial)}.zip')
        except (ValueError, OSError):
            self.errors += 1

    def _watch(self):
        last, level, before, ctx, queued = 0, 0, (), None, deque()
        while True:
            closing = self.stop.wait(.008 if level else .025)
            t, start = now(), self.last
            while self.pending:
                a,b,c = self.pending.popleft()
                snapshot = before if a==last else self.ring.copy()
                context = ctx if a==last and ctx else c
                if queued and a-queued[-1][1]<self.post and b-queued[-1][0]<3_000_000_000:
                    first,prev,old,window = queued.pop()
                    level_at_end = max(x for x in LEVELS if prev-old[0]>=x*1000000)
                    self.emit('stall',old[0],prev,context=old[1],lane=3,threshold=level_at_end,partial=0)
                    queued.append((first,b,(a,context),window))
                else:
                    queued.append((a,b,(a,context),snapshot))
            while queued and (closing or t >= queued[0][1]+self.post):
                first,b,(a,context),window = queued.popleft()
                self._save(a,b,context,window,window_start=first)
            if closing:
                break
            if level>=250 and self.adaptive and start==last:
                self.sample_until=t+3_000_000_000
            if start != last:
                last, level, before, ctx = start, 0, (), None
            gap = (t-start)/1e6
            mark = max((x for x in LEVELS if gap>=x), default=0)
            if mark > level:
                if not level:
                    before, ctx = self.ring.copy(), self.active
                level = mark
                if mark>=250 and self.adaptive and not self.detailed:
                    self.sample_until = now()+3_000_000_000
                    if self.resources is None or not self.resources.is_alive():
                        self._start_resources()
                frame = sys._current_frames().get(self.ui)
                stack = []
                while frame and len(stack)<24:
                    m = Path(frame.f_code.co_filename).stem
                    stack.append((m if m in MODULES else 'other',frame.f_lineno))
                    frame = frame.f_back
                self.emit('stack',context=ctx,frames=stack,threshold=level,lane=3)
                if mark==1000:
                    self._save(start,t,ctx,before,True)

    def start(self, app=None):
        if self.thread:
            raise RuntimeError('already started')
        if app is not None:
            from PySide6.QtCore import QTimer, Qt
            self.timer = QTimer(app)
            self.timer.setTimerType(Qt.PreciseTimer)
            self.timer.timeout.connect(self.beat)
            self.timer.start(12)
        gc.callbacks.append(self._gc)
        self.last = now()
        self.thread = threading.Thread(target=self._watch,daemon=True)
        self.thread.start()
        if self.detailed:
            self._start_resources()
        return self

    def _start_resources(self):
        from .resources import monitor
        self.resources = threading.Thread(target=monitor,args=(self,),daemon=True)
        self.resources.start()

    def close(self):
        if self.timer:
            self.timer.stop()
        if self.thread:
            gc.callbacks.remove(self._gc)
            self.beat()
            self.stop.set()
            self.thread.join(5)
            if self.resources:
                self.resources.join(6)
                if self.resources.is_alive():
                    self.errors+=1
            if self.journal:
                self.journal.close()
            if self.thread.is_alive() or self.errors:
                raise RuntimeError('trace flush incomplete')
