"""Prepare immutable video-only work areas while paused. Audio keeps its project clock."""
from __future__ import annotations

from bisect import bisect_right, insort
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import fields
from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic,perf_counter_ns
from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence

from ..i18n import tr


def work_range(bounds,position,manual):
    lo,hi=bounds
    if manual:return lo,hi
    centre=max(lo,min(hi,position))
    return max(lo,centre-10000),min(hi,centre+60000)


def detached_record(value):
    """Detach GUI-owned containers incrementally, including mask point/bitmap arrays."""
    from dataclasses import is_dataclass
    steps=0
    def visit(obj):
        nonlocal steps
        steps+=1
        if steps%256==0:yield
        if obj is None or type(obj) in (str,bytes,int,float,bool):return obj
        if is_dataclass(obj):
            result={}
            for f in fields(obj):result[f.name]=yield from visit(getattr(obj,f.name))
            return result
        if isinstance(obj,dict):
            result={}
            for k,v in obj.items():result[k]=yield from visit(v)
            return result
        if isinstance(obj,(tuple,list)):
            result=[]
            for item in obj:result.append((yield from visit(item)))
            return tuple(result) if isinstance(obj,tuple) else result
        return deepcopy(obj)
    return (yield from visit(value))


def changed_video(graph, project):
    """Return edited clip IDs and their old/new spans, or None for a global change.

    Composite edits (including undo) can replace every clip object without
    declaring individual IDs. Compare the detached renderer inputs by value.
    Caption surfaces and audio remain live, independent of this video snapshot.
    """
    from dataclasses import asdict
    from ..exports.video_export import _canvas_background, _chapter_bar
    from ..playback.playback_plan import project_fps
    if not graph:
        return None
    header=dict(width=project.media.width or 1920,height=project.media.height or 1080,
                fps=str(project_fps(project) or 30),
                clip_transitions=project.studio_state.get('clip_transitions',[]),
                **_canvas_background(project),**_chapter_bar(project))
    if header!={k:v for k,v in graph.items() if k not in ('video_tracks','media_pool')}:
        return None
    assets={a['asset_id']:a for a in graph['media_pool']}
    changed_assets={a.asset_id for a in project.media_pool if assets.get(a.asset_id)!=asdict(a)}
    changed_assets.update(assets.keys()-{a.asset_id for a in project.media_pool})
    old={c['id']:(t['id'],t['enabled'],t['z_index'],t['kind'],c)
         for t in graph['video_tracks'] for c in t['clips']}
    changed=set()
    spans=[]
    for track in project.video_tracks:
        for clip in track.clips:
            prior=old.pop(clip.id,None)
            if (prior and prior[:4]==(track.id,track.enabled,track.z_index,track.kind)
                    and clip.asset_id not in changed_assets
                    and all(prior[4][field.name]==(asdict(clip.transform) if field.name=='transform'
                            else getattr(clip,field.name)) for field in fields(clip))):
                continue
            changed.add(clip.id)
            spans.append((clip.timeline_in_ms,clip.timeline_out_ms))
            if prior:
                spans.append((prior[4]['timeline_in_ms'],prior[4]['timeline_out_ms']))
    for identity,(*_,clip) in old.items():
        changed.add(identity)
        spans.append((clip['timeline_in_ms'],clip['timeline_out_ms']))
    return changed,spans


def snapshot(page):
    """Yield between copied records; the GUI owns the live objects for this step."""
    from ..exports.video_export import _canvas_background, _chapter_bar
    from ..playback.playback_plan import project_fps
    from ..projects.project_range import effective_range
    p = page.project
    graph = dict(width=p.media.width or 1920, height=p.media.height or 1080, fps=str(project_fps(p) or 30),
                 media_pool=[],video_tracks=[],clip_transitions=deepcopy(p.studio_state.get('clip_transitions', [])),
                 **_canvas_background(p), **_chapter_bar(p))
    for asset in p.media_pool:
        graph['media_pool'].append((yield from detached_record(asset)))
        yield
    for track in p.video_tracks:
        row = {f.name:deepcopy(getattr(track,f.name)) for f in fields(track) if f.name != 'clips'}
        row['clips'] = []
        graph['video_tracks'].append(row)
        for clip in track.clips:
            cached=page._render_work_area.records.get(clip.id)
            if cached is None or cached[0] is not clip:
                cached=page._render_work_area.records[clip.id]=clip,(yield from detached_record(clip))
            row['clips'].append(cached[1])
            yield
    return dict(graph=graph,range=effective_range(p),position=page.timeline.playhead_ms)


class CacheLeases:
    """Storage leases survive an interrupted render until the corresponding media is retired."""
    def __init__(self):
        from threading import Lock
        self.lock=Lock()
        self.held={}
        self.closed=False
        self.touched={}

    def keep(self,path,service,token=None):
        with self.lock:
            if self.closed or token is not None and token.is_set():return
            self.touched[path]=perf_counter_ns()
            if not self.closed and path not in self.held:
                stack=ExitStack()
                try:
                    for item in ((path,) if path.suffix=='.ffconcat' else (path,path.with_suffix('.json'))):
                        stack.enter_context(service.lease(item))
                except Exception:
                    stack.close()
                    raise
                self.held[path]=stack

    def discard(self,paths):
        cutoff=perf_counter_ns()
        def release():
            with self.lock:
                for path in paths:
                    if self.touched.get(path,0)<=cutoff:
                        stack=self.held.pop(path,None)
                        self.touched.pop(path,None)
                        if stack:stack.close()
        if paths:Thread(target=release,daemon=True,name='retire-render-blocks').start()

    def close(self):
        self.closed=True
        def release():
            with self.lock:
                for stack in self.held.values():
                    stack.close()
                self.held.clear()
        if self.held or self.lock.locked():
            Thread(target=release,daemon=True,name='release-render-cache').start()


def supervise(request, cancel, retire, leases, publish, finished):
    from ..storage.storage_service import StorageService
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    from ..projects.studio_project import studio_data_root
    root = (studio_data_root()/'render-cache').resolve()
    proc = None
    reported = False
    mode = 'lookup' if request.get('lookup') else 'automatic' if request.get('automatic') else 'manual'
    try:
        if mode=='automatic' and not request.get('slow_frames'):
            # No unmeasured rendering, codec probe or child process on opening.
            request=dict(request,lookup=True)
            mode='lookup'
        if mode == 'lookup':
            # Already in studio-prerender. Reuse the renderer's fingerprints
            # and receipt checks without importing a second desktop process.
            from ..exports.render_cache_worker import run
            def stopped():
                return cancel.is_set() or retire.is_set()
            def receive(row):
                if stopped():
                    return
                if row.get('path'):
                    path = Path(row['path']).resolve()
                    if not path.is_relative_to(root):
                        return
                    leases.keep(path, service, retire)
                if not stopped():
                    publish(row)
            if not stopped():
                service = StorageService()
                # Match the JSON boundary used by the renderer. Do not let
                # export_tracks mutate records retained by the GUI across edits.
                run(deepcopy(request), receive, stopped)
            finished(not stopped())
            return
        with TemporaryDirectory(prefix='2byte-render-') as tmp:
            spec, rows, marker = [Path(tmp)/name for name in ('request','results','stop')]
            spec.write_bytes(json.dumps(request,ensure_ascii=False).encode())
            frozen = getattr(sys,'frozen',False)
            cmd = [sys.executable] + (['--studio-render-cache'] if frozen else ['-m','twobyteasr.exports.render_cache_worker'])
            proc = popen_hidden_subprocess([*cmd,str(spec),str(rows),str(marker)], purpose='studio render cache',
                cwd=Path(sys.executable).parent if frozen else Path(__file__).resolve().parents[2],
                own_process_tree=True, creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
            position = 0
            stopping = None
            yield_marker = marker.with_name("yield")
            after_chunk = getattr(cancel, "after_chunk", None)
            leased = set()
            service = StorageService()
            while True:
                done = proc.poll() is not None
                if rows.exists() and not retire.is_set():
                    with rows.open('rb') as stream:
                        stream.seek(position)
                        for line in stream:
                            if not line.endswith(b'\n'):
                                break
                            position = stream.tell()
                            row = json.loads(line)
                            if row.get('path'):
                                path = Path(row['path']).resolve()
                                if not path.is_relative_to(root):
                                    continue
                                if path not in leased:
                                    leases.keep(path,service,retire)
                                    leased.add(path)
                            if row.get('error'):
                                reported = True
                                row['request_mode'] = mode
                            publish(row)
                if done:
                    break
                if after_chunk and after_chunk.is_set() and not yield_marker.exists():
                    yield_marker.touch()
                if cancel.is_set() or retire.is_set():
                    if stopping is None:
                        # Keep genuine child failures distinct from forced
                        # cancellation in the process.end diagnostic.
                        proc._cancellation_requested = True
                        marker.touch()
                        stopping = monotonic()
                    elif monotonic()-stopping > 1:
                        stop_process_tree(proc)
                from time import sleep
                sleep(.1)
            aborted = cancel.is_set() or retire.is_set()
            if proc.returncode and not aborted and not reported:
                publish(dict(error=f"预渲染进程异常退出（退出码 {proc.returncode}）", worker_exit=True, request_mode=mode))
            finished(not aborted and proc.returncode == 0 and not (after_chunk and after_chunk.is_set()))
    except Exception as exc:
        if not retire.is_set():
            if not reported and not cancel.is_set():
                publish(dict(error=str(exc), request_mode=mode))
            finished(False)
    finally:
        if proc is not None and proc.poll() is None:
            stop_process_tree(proc)


class WorkArea(QObject):
    progress = Signal(object,object)
    ended = Signal(object,bool)
    verified = Signal(object,str,float,float,float)

    def __init__(self,page):
        super().__init__(page)
        self.page = page
        from ..playback.render_cache_handoff import FrameHandoff
        self.handoff=FrameHandoff()
        self.project = None
        self.graph=None
        self.records = {}
        self.leases = CacheLeases()
        self.affected = {}
        self.rows = {}
        self.bar_dirty = False
        self.invalid_keys=set()
        self.auto_window=None
        self.auto_position=None
        self.preferences=None
        self.queued_manual=False
        self.blocked_at=None
        self.starts = []
        from ..playback.render_cache_demand import Observations
        self.observed=Observations()
        self.pending=set()
        self.pending_starts=[]
        self.slow = set()
        self.watched = set()
        self.checked_sources={}
        self.watch = QFileSystemWatcher(self)
        self.watch.fileChanged.connect(self._file_changed)
        self.retire = Event()
        self.cancel = Event()
        self.running = self.complete = self.manual = False
        # 2026-12-11: stored blocks are taken back without rendering, whatever 「暂停时自动预渲染」 says.
        # ``find``: '' nothing to look for, 'edit' blocks were in use, 'open' the store may have some.
        self.find = ''
        self.lookup = False             # the running (or last) pass only looks
        self.codec_info = {}
        self.proven = {}                # block key -> live playback of that picture was too slow
        self.reader = None
        self.last_busy = monotonic()
        self.input_until=0.
        self.resume_manual=False
        from PySide6.QtCore import QEvent
        from ..design.app_events import listen
        listen(self,(QEvent.KeyPress,QEvent.MouseButtonPress,QEvent.Wheel),self._input)
        self.progress.connect(self._progress,Qt.QueuedConnection)
        self.ended.connect(self._ended,Qt.QueuedConnection)
        self.verified.connect(self._verified,Qt.QueuedConnection)
        self.timer = QTimer(self,interval=250)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.destroyed.connect(lambda *_: (self.retire.set(),self.leases.close()))
        self.processing=None
        self.whole_project=False
        self.queued_whole=False
        self.pause_auto=QAction(tr('暂停自动预渲染'),page)
        self.pause_auto.setCheckable(True)
        self.pause_auto.toggled.connect(self._pause_changed)
        self.full_action=QAction(tr('预渲染整个时间轴'),page)
        self.full_action.triggered.connect(lambda: self.request(whole=True))
        self.action = QAction(tr('渲染工作区'),page)
        self.action.setStatusTip(tr('预渲染入点到出点，未设置时渲染整个时间轴'))
        self.action.setShortcut(QKeySequence('Ctrl+Alt+F12'))
        self.action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.action.triggered.connect(self.request)
        page.addAction(self.action)
        self.error = ''

    def _pause_changed(self,paused):
        if paused and not self.manual and not self.lookup:
            self.cancel.set()
            self.reader=None
        self.complete=False
        self.last_busy=monotonic()
        self.bar_dirty=True

    def edit(self,delta):
        from ..projects.studio_runtime_state import DirtyDomain
        from time import perf_counter
        scoped=delta.dirty==DirtyDomain.VIDEO_KEYFRAMES|DirtyDomain.AUTOSAVE and delta.affected_sequence_ids
        if scoped:
            affected,spans=set(delta.affected_sequence_ids),[]
        else:
            change=changed_video(getattr(self,'graph',None),getattr(self,'project',None))
            if change is None:
                self.invalid_keys.update(r['key'] for r in self.rows.values() if r.get('key'))
                self.invalidate()
                return
            affected,spans=change
            if not affected and delta.dirty & DirtyDomain.MEDIA_POOL:
                # A media refresh may replace the file in place without changing
                # any project fields. Recheck stamps before exposing it again.
                self.invalidate()
                return
            if not affected:
                # In particular, subtitle text is painted above the cached video.
                self.reader=None
                return
        if hasattr(self,'observed'):
            self.observed.cut(perf_counter())
        self.retire.set()
        self.cancel.set()
        self.retire,self.cancel = Event(),Event()
        self.reader=None
        self.running=self.complete=False
        self.processing=None
        self.last_busy=monotonic()
        WorkArea._look_again(self)
        obsolete=set()
        damaged=set()
        for identity in affected:
            self.records.pop(identity,None)
            damaged.update(self.affected.get(identity,()))
        if spans:
            from math import ceil
            merged=[]
            for start,end in sorted(spans):
                if merged and start<=merged[-1][1]:
                    merged[-1]=(merged[-1][0],max(merged[-1][1],end))
                else:
                    merged.append((start,end))
            evidence=sorted(self.observed.frames)
            for start,end in merged:
                low,high=ceil(start*self.fps/1000),ceil(end*self.fps/1000)
                at=max(0,bisect_right(self.starts,low)-1)
                while at<len(self.starts) and self.starts[at]<high:
                    n=self.starts[at]
                    if n+self.rows[n]['frames']>low:
                        damaged.add(n)
                    at+=1
                # Bound work by retained evidence, even on very long recordings.
                for f in evidence[bisect_right(evidence,low-1):bisect_right(evidence,high-1)]:
                    self.observed.frames.pop(f)
        for n in damaged:
            row=self.rows[n]
            if hasattr(self,'observed'):
                self.observed.invalidate(n,row['frames'])
                self.slow.discard(n)
            if row['path']:obsolete.add(Path(row['path']))
            if row.get('key'):self.invalid_keys.add(row['key'])
            row['path']=''
            row['wanted']=False
            if spans:
                # A split or rate change can move the next block boundary.
                for identity in row.get('editor_ids',()):
                    self.affected[identity].discard(n)
                self.rows.pop(n)
        if spans:self.starts=sorted(self.rows)
        if hasattr(self,'observed'):
            self.pending=self.observed.sets()[0]
            self.pending_starts=sorted({f-f%60 for f in self.pending})
        for row in self.rows.values():
            if run:=row.pop('run',None):obsolete.add(Path(run['path']))
        obsolete.difference_update(Path(r['path']) for r in self.rows.values() if r['path'])
        if obsolete:WorkArea._release_obsolete(self,obsolete)
        self.blocked_at=None
        if hasattr(self,'action'):self._reset_warning()
        self.bar_dirty=True

    def _look_again(self):
        """Blocks in use are about to leave the index: look for the ones that still match."""
        if any(row.get('path') for row in self.rows.values()):self.find='edit'

    def _stored(self):
        """Whether any project ever rendered into the store (one directory read, once per opened project)."""
        from ..projects.studio_project import studio_data_root
        try:
            with os.scandir(studio_data_root()/'render-cache') as entries:
                return any(entry.is_dir() for entry in entries)
        except OSError:
            return False

    def _sources_unread(self):
        """An older project's film is still being probed (studio_media_flow._schedule_project_media_probe).

        Its details are part of every block's key: blocks rendered before they arrive would never be found
        again, and a look before they arrive would find nothing."""
        probe=getattr(self.page,'_project_probe_thread',None)
        return probe is not None and probe.is_alive()

    def judge(self,n=None):
        """Whether each row (or row ``n``) needs its cached picture; True when a missing one just became needed.

        A measurement belongs to the picture it was taken from: it is kept under the block's key, so an edit
        elsewhere neither forgets it nor hands it to the new picture on the same frames."""
        from ..playback.render_cache_demand import measured,needed
        bad,good=self.observed.sets()
        missing=False
        for first,row in (self.rows.items() if n is None else ((n,self.rows[n]),)):
            key=row.get('key')
            use=measured(first,row['frames'],bad,good)
            if use is None:
                use=self.proven.get(key)
                if use is None:use=needed(first,row['frames'],row.get('estimate',0),bad,good)
            elif key:
                if len(self.proven)>=20000:self.proven.clear()
                self.proven[key]=use
            if use!=row.get('wanted',False):
                row['wanted']=use
                self.bar_dirty=True
                missing=missing or bool(use and not row.get('path') and key)
        return missing

    def _file_changed(self,path):
        if path not in self.watched:return
        # A missing cache file is not a change to the source or to its measured cost.
        lost=[n for n,row in self.rows.items() if row['path']==path]
        if not lost and not any(r.get('run',{}).get('path')==path for r in self.rows.values()):
            self.invalidate()
            return
        self.retire.set()
        self.cancel.set()
        self.retire,self.cancel=Event(),Event()
        self.reader=self.processing=None
        self.running=self.complete=False
        self.last_busy=monotonic()
        obsolete={Path(path)}
        for n in lost:
            self.rows[n]['path']=''
        for row in self.rows.values():
            if run:=row.pop('run',None):obsolete.add(Path(run['path']))
        self._release_obsolete(obsolete)
        self.bar_dirty=True

    def _release_obsolete(self,paths):
        if not paths:return
        watched=getattr(self,'watched',set())
        remove={str(p) for p in paths}&watched
        if remove:
            self.watch.removePaths(list(remove))
            watched.difference_update(remove)
        self.leases.discard(paths)

    def _reset_warning(self):
        self.error=''
        self.blocked_at=None
        self.action.setToolTip('')
        overlay=getattr(getattr(self.page,'timeline',None),'_transport_overlay',None)
        if overlay is not None:overlay.setToolTip('')

    def invalidate(self,*_):
        self.retire.set()
        self.cancel.set()
        self.retire, self.cancel = Event(), Event()
        self._look_again()
        self.resume_manual=False
        self.processing=None
        self.affected.clear()
        self.leases.close()
        self.leases=CacheLeases()
        self.graph=None
        self.records.clear()
        self.rows.clear()
        self.auto_position=None
        self.auto_window=None
        self.blocked_at=None
        self.watched.clear()
        self.checked_sources.clear()
        self.pending.clear()
        self.pending_starts.clear()
        self.slow.clear()
        from time import perf_counter
        self.observed.frames.clear()
        self.observed.cut(perf_counter())
        live=getattr(getattr(getattr(self.page,'video_compositor',None),'_async_compositor',None),'live',None)
        self.observed.losses=getattr(live,'quality_losses',0)
        self.starts.clear()
        if self.watch.files():
            self.watch.removePaths(self.watch.files())
        self.reader = None
        self.running = self.complete = False
        self.error=''
        overlay=getattr(getattr(self.page,'timeline',None),'_transport_overlay',None)
        if overlay is not None:overlay.setToolTip('')
        # An asynchronous probe can invalidate cache rows immediately after
        # a manual failure. Keep its explanation until retry or project switch.
        if self.project is not self.page.project:
            self._manual_error = ''
        self.action.setToolTip(getattr(self, '_manual_error', ''))
        self.last_busy = monotonic()
        self.bar_dirty = True

    def _paint(self):
        timeline = getattr(self.page,'timeline',None)
        overlay = getattr(timeline,'_transport_overlay',None)
        if overlay is not None:
            timeline._render_work_area = self
            if not self.error:overlay.setToolTip(tr('红色：需要预渲染　黄色：处理中　绿色：可用　蓝灰色：可用，实时播放流畅'))
            overlay.update(0,0,overlay.width(),19)

    def request(self, *, whole=False):
        if self.page.project:
            self._manual_error = ''
            self._reset_warning()
            if self.running:
                self.queued_whole=whole
                self.queued_manual=True
                self.cancel.set()
                return
            # A manual interval may begin on another frame grid than the automatic
            # window. Retire that index before admitting the new non-overlapping rows.
            evidence=self.observed
            from ..playback.render_cache_demand import Observations
            self.observed=Observations()
            self.invalidate()
            self.observed=evidence
            self.pending=evidence.sets()[0]
            self.pending_starts=sorted({f-f%60 for f in self.pending})
            self.reader=None
            self.find = ''              # the full pass reports every stored block itself
            self.whole_project=whole
            self.manual = True
            self.complete = False
            self.last_busy = 0
            self.poll()

    def _input(self,widget,event):
        from PySide6.QtWidgets import QWidget
        if isinstance(widget,QWidget) and (widget is self.page or self.page.isAncestorOf(widget)):
            self.input_until=monotonic()+.35
            self.reader=None
            if self.running:
                self.resume_manual=self.manual
                if self.manual:
                    self.cancel.after_chunk.set()
                else:
                    self.cancel.set()
        return False

    def _busy(self):
        p = self.page
        if monotonic()<self.input_until:return True
        timeline=getattr(p,'timeline',None)
        if timeline is not None and any(getattr(timeline,k,None) is not None for k in ('_range_drag','_clip_drag','_drag')):
            return True
        return (not p.isVisible() or not getattr(getattr(p,'video',None),'_paused',True)
                or getattr(p,'_video_effects_preview_overrides',None)
                or getattr(p,'_video_transform_preview_overrides',None))

    def poll(self):
        page = self.page
        if self.bar_dirty:
            self._paint()
            self.bar_dirty = False
        if self.project is not page.project:
            self.invalid_keys.clear()
            self.invalidate()
            self.proven.clear()
            self.project = page.project
            self.find = 'open' if self.project is not None and self._stored() else ''
            if self.project is not None:
                from ..playback.playback_plan import project_fps
                self.fps=Fraction(str(project_fps(self.project) or 30))
        from ..playback.render_cache_settings import options,profile,automatic
        enabled, _, disk = options()
        self.pause_auto.setEnabled(automatic())
        auto = automatic() and not self.pause_auto.isChecked()
        prefs=(enabled,disk,profile(),automatic())
        if self.preferences is not None and self.preferences!=prefs:
            if self.preferences[:3]!=prefs[:3]:
                self.invalidate()
            elif not self.manual:
                self.cancel.set()
                self.reader=None
                self._look_again()
                self.complete=False
        self.preferences=prefs
        if (not self.running and self.complete and self.auto_window and self.project
                and not self.manual and not self._busy()):
            position=page.timeline.playhead_ms
            if self.auto_position is not None and abs(position-self.auto_position)>=1000:
                from ..projects.project_range import effective_range
                bounds=work_range(effective_range(self.project),position,False)
                self.auto_position=position
                if bounds!=self.auto_window:
                    self._shift_window(bounds)
        self.action.setEnabled(enabled and self.project is not None)
        self.full_action.setEnabled(self.action.isEnabled())
        scene = getattr(page,'video_compositor',None)
        worker = getattr(scene,'_async_compositor',None)
        if enabled and self.project and worker is not None and worker.samples:
            from ..playback.playback_plan import project_fps
            fps=getattr(self,'fps',None) or project_fps(self.project) or 30
            uploads=getattr(page.video,'_video_upload_samples',None)
            changed=self.observed.acknowledgements(uploads,fps)
            if self.observed.collect(worker,fps) or changed:
                self.bar_dirty=True
                # Only the automatic route renders it; without that the finished blocks stay primed.
                missing=self.judge()
                bad,_=self.observed.sets()
                if auto and (missing or bad-self.pending):
                    self.complete=False
                self.pending=bad
                self.pending_starts=sorted({f-f%60 for f in bad})
                self.slow={n for n,row in self.rows.items() if any(f in bad for f in range(n,n+row['frames']))}
        if not enabled or not self.project or self._busy():
            if enabled and self.project and self.running and self.manual and self.resume_manual:
                self.cancel.after_chunk.set()
            else:
                self.cancel.set()
            self.reader = None
            self.last_busy = monotonic()
            if not enabled and self.rows:
                self.invalidate()
            return
        if self.complete:self._prime()
        if self.running or self.complete or monotonic()-self.last_busy < .7:
            return
        if not self.manual and not auto and not self.find:
            return
        if self._sources_unread():
            return
        if not self.reader:
            if not self.manual and not self.pending and self.find!='edit' and len(self.project.video_tracks) <= 1:
                # A simple primary film already plays directly in mpv. Explicit rendering remains available.
                layers = getattr(getattr(page,'video_compositor',None),'_layers',())
                if not layers:
                    return
            self.reader = snapshot(page)
        self._slice(disk)

    def _shift_window(self,bounds):
        # Seeking within a short project's already complete window needs no new plan.
        # On a long project keep overlapping ready blocks live while the new window is prepared.
        self.complete=False
        self._reset_warning()
        self.last_busy=monotonic()
        if not self.starts:return
        old_paths=set()
        still=set()
        for n,row in list(self.rows.items()):
            inside=n*1000/self.fps>=bounds[0] and (n+row['frames'])*1000/self.fps<=bounds[1]
            if row.get('path'):(still if inside else old_paths).add(Path(row['path']))
            if run:=row.pop('run',None):old_paths.add(Path(run['path']))
            if not inside:
                self.rows.pop(n)
                for identity in row.get('editor_ids',()):self.affected[identity].discard(n)
                self.slow.discard(n)
        self.starts=sorted(self.rows)
        self._release_obsolete(old_paths-still)
        self.bar_dirty=True

    def _slice(self,disk):
        if not self.reader or self._busy():
            self.reader = None
            return
        until = monotonic()+.003
        try:
            while monotonic()<until:
                next(self.reader)
        except StopIteration as result:
            self.reader = None
            if self.running:
                return
            self.running = True
            self.cancel = Event()
            self.cancel.after_chunk = Event()
            token = self.retire
            request = result.value
            self.graph=request["graph"]
            from ..playback.render_cache_settings import profile,automatic
            self.lookup=not self.manual and (not automatic() or self.pause_auto.isChecked())
            if self.manual and self.whole_project:
                from ..timeline.studio_edit_sequence import timeline_duration_ms
                request['range']=(0,timeline_duration_ms(self.project))
            # Reattach cached blocks across the entire manual work area.
            whole=self.manual or self.lookup
            request['range']=work_range(request['range'],request['position'],whole)
            self.auto_window=None if whole else request['range']
            self.auto_position=None if whole else request['position']
            request['invalid']=list(self.invalid_keys)
            request['profile']=profile()
            request['disk_gib'] = disk
            request['slow'] = sorted(self.slow)
            bad,good=self.observed.sets()
            request.update(automatic=not whole,lookup=self.lookup,slow_frames=sorted(bad),fast_frames=sorted(good))
            if self.lookup and self.codec_info.get('profile')==request['profile']:
                request['codec']=self.codec_info
            worker=getattr(getattr(self.page,'video_compositor',None),'_async_compositor',None)
            costs={}
            for (route,ids),value in dict(getattr(getattr(worker,'live',None),'costs',{})).items():
                costs[ids]=max(costs.get(ids,0),value)
            request['effect_costs']=list(costs.items())
            def emit(signal,*args):
                if not token.is_set():
                    try:
                        signal.emit(token,*args)
                    except RuntimeError:
                        token.set()
            Thread(target=supervise,args=(request,self.cancel,token,self.leases,lambda row:emit(self.progress,row),
                   lambda done:emit(self.ended,done)),daemon=True,name='studio-prerender').start()
            return
        QTimer.singleShot(0,self,lambda:self._slice(disk))

    def _prime(self):
        if self.error or self._busy() or not self.starts:return
        page=self.page
        layer=self.layer(page.timeline.playhead_ms)
        scene=getattr(page,'video_compositor',None)
        if scene is not None and layer:
            token=page.video.playback_position_snapshot().playback_generation
            self.handoff.stage(scene,layer,token,True,1.,float(self.fps))

    def _ended(self,token,done):
        if token is self.retire:
            resume=bool(self.resume_manual and not done)
            self.resume_manual=False
            self.processing=None
            self.bar_dirty=True
            self.running,self.complete,self.manual = False,done and not self.cancel.is_set(),resume
            if done or self.lookup and not self.cancel.is_set():
                self.find=''            # found what there is; a look that failed would only fail again
            if self.queued_manual:
                self.queued_manual=False
                self.request(whole=self.queued_whole)
                return
            self.last_busy = monotonic() if done or self.cancel.is_set() else monotonic()+10

    def _progress(self,token,row):
        if token is not self.retire or self.project is not self.page.project:
            return
        if 'processing' in row:
            self.processing=row['processing']
            self.bar_dirty=True
            return
        if 'codec_info' in row:
            self.codec_info=row['codec_info']
            return
        if 'error' in row:
            self.processing=None
            self.bar_dirty=True
            mode = row.get('request_mode') or ('lookup' if self.lookup else 'manual' if self.manual else 'automatic')
            if mode == 'lookup':
                return
            self.error = tr(row['error'])
            if mode == 'manual':
                self._manual_error = self.error
                hint = getattr(self.page, "_show_studio_hint", None)
                if callable(hint):
                    hint(self.error)
            if row.get('full'):
                self.blocked_at=row.get('first')
                timeline=getattr(self.page,'timeline',None)
                overlay=getattr(timeline,'_transport_overlay',None)
                if overlay is not None:overlay.setToolTip(self.error)
                self.bar_dirty=True
            self.action.setToolTip(self.error)
            return
        if row.get('run'):
            if all(self.rows.get(n,{}).get('path') for n in row['starts']) and (row['path'] in self.watched or self.watch.addPath(row['path'])):
                self.watched.add(row['path'])
                for n in row['starts']:
                    self.rows[n]['run'] = row
                    self.rows[n]['run_token'] = token
                self._prime()
            return
        first = row['first']
        if self.processing==first:self.processing=None
        if first not in self.rows:
            insort(self.starts,first)
        old=self.rows.get(first,{})
        for identity in old.get('editor_ids',()):
            self.affected[identity].discard(first)
        for identity in row.get('editor_ids',()):
            self.affected.setdefault(identity,set()).add(first)
        self.rows[first] = row
        if any(n in self.pending for n in range(first,first+row['frames'])):
            self.slow.add(first)
        self.judge(first)
        if row['path']:
            self.invalid_keys.discard(row['key'])
            missing = [p for p in (*row['deps'],row['path']) if p not in self.watched]
            failures = set(self.watch.addPaths(missing)) if missing else set()
            self.watched.update(set(missing)-failures)
            if failures:
                row['path'] = ''
            from ..exports.render_chunks import source_stamp
            try:
                # The source watcher invalidates this entire generation on replacement.
                # Thirty receipts for one video require one post-watch stat, not thirty.
                for path,stamp in row['stamps'].items():
                    if path not in self.checked_sources:self.checked_sources[path]=source_stamp(path)
                    if self.checked_sources[path]!=stamp:
                        row['path']='';break
            except OSError:
                row['path'] = ''  # cannot observe replacements; keep live playback
        self.fps = Fraction(str(row['fps']))
        self.bar_dirty = True

    def paint_bar(self,painter,timeline):
        from PySide6.QtGui import QColor
        from PySide6.QtCore import QRectF
        if self.project is None or self.project is not timeline.project:
            return
        left, right = timeline.TRACK_HEADER_WIDTH, timeline.width()
        lo = timeline._x_to_time(left)*self.fps/1000
        hi = timeline._x_to_time(right)*self.fps/1000
        # No disk index is required for a measured warning with automation off.
        pending=getattr(self,'pending_starts',())
        for n in pending[bisect_right(pending,lo-60):bisect_right(pending,hi)]:
            frames=[f for f in range(n,n+60) if f in self.pending]
            x=max(left,timeline._time_to_x(float(frames[0]*1000/self.fps)))
            end=min(right,timeline._time_to_x(float((frames[-1]+1)*1000/self.fps)))
            if end>x:
                painter.fillRect(QRectF(x,1,max(2,end-x),3),QColor('#d45d52'))
        at = max(0,bisect_right(self.starts,lo)-1)
        for i in range(at,len(self.starts)):
            n = self.starts[i]
            if n > hi:
                break
            row = self.rows[n]
            x = max(left,timeline._time_to_x(float(n*1000/self.fps)))
            end = min(right,timeline._time_to_x(float((n+row['frames'])*1000/self.fps)))
            if end > x:
                if row['path']:
                    color='#53bf85' if row.get('wanted') else '#7396b3'
                elif self.processing==n:
                    color='#e7bd59'
                elif n in self.slow or n==self.blocked_at or self.manual:
                    color='#d45d52'
                else:
                    continue
                painter.fillRect(QRectF(x,1,end-x,3),QColor(color))
        if self.blocked_at is not None:
            painter.save()
            painter.setPen(QColor('#df625c'))
            painter.drawText(left+4,16,tr('预渲染空间不足'))
            painter.restore()

    def upcoming_handoff(self,ms):
        """The first change of video source in the next 1.5 s; no early bind or audio change."""
        if not self.starts or self.project is not self.page.project or self._busy_overrides():
            return None
        from math import ceil
        from ..playback.render_cache_settings import options
        if not options()[0] or os.environ.get('TWOBYTEASR_RENDER_CACHE')=='verify':
            return None
        current=self.layer(ms)
        frame=int(ms*self.fps/1000)
        at=max(0,bisect_right(self.starts,frame)-1)
        for i in range(at,len(self.starts)):
            n=self.starts[i]
            if n*1000/self.fps>ms+1500:break
            for edge in (n,n+self.rows[n]['frames']):
                point=ceil(edge*1000/self.fps)
                if ms<point<=ms+1500:
                    following=self.layer(point)
                    if (following or {}).get('clip_id')!=(current or {}).get('clip_id'):
                        return point,following
        return None

    def layer(self,ms):
        from ..playback.render_cache_settings import options
        if (os.environ.get('TWOBYTEASR_RENDER_CACHE') == 'verify' or not self.starts or self.project is not self.page.project or not options()[0]
                or getattr(self.page,'_video_effects_preview_overrides',None)
                or getattr(self.page,'_video_transform_preview_overrides',None)):
            return None
        index = int(ms*self.fps/1000)
        at = bisect_right(self.starts,index)-1
        if at<0:
            return None
        first = self.starts[at]
        row = self.rows[first]
        if not row.get('wanted') and os.environ.get('TWOBYTEASR_RENDER_CACHE')!='tint':return None
        if not row['path'] or index >= first+row['frames'] or not Path(row['path']).is_file():
            return None
        end_frame = first+row['frames']
        if row.get('run') and row.get('run_token') is self.retire and Path(row['run']['path']).is_file():
            row = row['run']
            first,end_frame = row['first'],row['end']
        start = round(first*1000/self.fps)
        end = round(end_frame*1000/self.fps)
        follower=getattr(getattr(self.page,'video_compositor',None),'_players',{}).get('cache-'+row['key'])
        if row.get('profile')=='preview' and getattr(follower,'state',None)=='FAILED':
            self.error=tr('预览档没有可用的硬件解码组合，可切换到精确档')
            self.action.setToolTip(self.error)
            return None
        return dict(clip_id='cache-'+row['key'],track_id='render-cache',source_path=row['path'],
                    source_in_ms=0,source_ms=max(0,ms-start),source_out_ms=end-start,
                    timeline_in_ms=start,timeline_out_ms=end, playback_rate=1., transform={},effects={},
                    primary_media=False,render_cache_key=row['key'],cache_hwdec=row.get('hwdec',''))

    def verification_block(self,ms):
        if (os.environ.get('TWOBYTEASR_RENDER_CACHE')!='verify' or not self.starts
                or self.project is not self.page.project or self._busy_overrides()):
            return None
        frame=round(ms*self.fps/1000)
        i=bisect_right(self.starts,frame)-1
        if i<0:return None
        n=self.starts[i]; row=self.rows[n]
        if n<=frame<n+row['frames'] and row['path']:
            return row['path'],row['key'],n,row['frames'],float(self.fps),self.retire,self.verified.emit
        return None

    def _busy_overrides(self):
        return bool(getattr(self.page,'_video_transform_preview_overrides',None)
                    or getattr(self.page,'_video_effects_preview_overrides',None))

    def _verified(self,token,key,mean,psnr,maximum):
        if token is not self.retire or token.is_set():return
        from ..playback.render_cache_verify import acceptable
        info=next((row for row in self.rows.values() if row['key']==key and 'profile' in row),
                  getattr(self,'codec_info',{}))
        self.page._studio_trace('RENDER_CACHE_VERIFY',key=key,mean=mean,psnr=psnr,maximum=maximum)
        if acceptable(info.get('profile','exact'),info.get('encoder'),mean,psnr,maximum):return
        from ..playback.render_cache_verify import reject_receipt
        obsolete=set()
        for row in self.rows.values():
            if run:=row.pop('run',None):obsolete.add(Path(run['path']))
            if row['key']==key and row['path']:
                obsolete.add(Path(row['path']))
                self.invalid_keys.add(key)
                Thread(target=reject_receipt,args=(row['path'],key),daemon=True).start()
                row['path']=''
        self._release_obsolete(obsolete)
        self.bar_dirty=True
