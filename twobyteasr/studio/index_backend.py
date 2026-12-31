"""Optional Studio media backend. Only tile/filmstrip workers may block on the pipe."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
from collections import OrderedDict
import math
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import weakref

from PySide6.QtCore import QObject, Signal, QTimer

ENGINE = Path(__file__).parents[2]/'native'/'media_index'/'engine.py'


def enabled():
    return (os.getenv('TWOBYTE_MEDIA_INDEX') == '1' and os.name == 'nt'
            and not getattr(sys, 'frozen', False))


def launch():
    import uuid
    import win32job as job
    from ..projects.studio_project import studio_data_root
    handle = job.CreateJobObject(None, "TubaiIndex-"+uuid.uuid4().hex)
    info = job.QueryInformationJobObject(handle, job.JobObjectExtendedLimitInformation)
    limits = info['BasicLimitInformation']
    limits['LimitFlags'] |= (job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
                             job.JOB_OBJECT_LIMIT_JOB_MEMORY | job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
    limits['ActiveProcessLimit'] = 3  # venv redirector, PyAV and Rust
    info['JobMemoryLimit'] = 768*1024*1024
    job.SetInformationJobObject(handle, job.JobObjectExtendedLimitInformation, info)
    env = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    p = subprocess.Popen([sys.executable, '-B', '-u', str(ENGINE)], env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        job.AssignProcessToJobObject(handle, int(p._handle))
        root = os.getenv('TWOBYTE_INDEX_CACHE') or str(studio_data_root()/'media-index-v3')
        config = dict(root=root, mb=int(os.getenv('TWOBYTE_INDEX_MIB','2048')),
                      delay=float(os.getenv('TWOBYTE_INDEX_SIM_DELAY','0')),
                      rate=int(os.getenv('TWOBYTE_INDEX_SIM_RATE','0')))
        p.stdin.write(json.dumps(config).encode()+b'\n')
        p.stdin.flush()
        return handle,p
    except Exception:
        p.kill()
        handle.Close()
        raise


class Service:
    """A serial decoder shared by the source bin and timeline. No unbounded request queue."""
    def __init__(self):
        self.lock = threading.Lock()
        self.owners = weakref.WeakSet()
        self.current = None
        self.last = {}
        self.restarts = 0
        self.playing = weakref.WeakSet()
        self.closed = False
        self.last_request = 0.
        self.deadline = 0.
        self.pending = None
        self.guard = threading.Thread(target=self.watch,daemon=True,name='index-watch')
        self.guard.start()
        self.maintenance=threading.Thread(target=self.maintain,daemon=True,name='index-idle')
        self.maintenance.start()

    def abort(self):
        current,self.current = self.current,None
        if current:
            current[0].Close()

    def watch(self):
        while not self.closed:
            time.sleep(.25)
            now = time.monotonic()
            pending = self.pending
            if pending and now-self.last_request>.4 and pending():
                self.abort()
            if self.deadline and now>self.deadline:
                self.abort()
        self.abort()

    def maintain(self):
        # Import the decoder while Studio constructs the rest of the page.
        # Pipe reads must never occupy the watchdog itself.
        with self.lock:
            if not self.closed and not self.current:
                try:
                    self.exchange(dict(op='idle'))
                except Exception:
                    self.abort()
        while not self.closed:
            time.sleep(.25)
            now = time.monotonic()
            busy = self.playing or any(o.film.interacting for o in list(self.owners))
            if self.current and not busy and now-self.last_request>.4 and self.lock.acquire(False):
                try:
                    if self.current and not self.closed:
                        result = self.exchange(dict(op='idle'))
                        if result.get('changed'):
                            self.changed(result['changed'])
                except Exception:
                    self.abort()
                finally:
                    self.lock.release()
        self.abort()

    def changed(self,path):
        for owner in list(self.owners):
            try:
                owner.invalid.emit(path)
            except RuntimeError:
                pass

    def exchange(self,q):
        self.deadline = time.monotonic()+8
        try:
            if not self.current:
                self.current = launch()
                self.restarts += 1
            p = self.current[1]
            p.stdin.write(json.dumps(q).encode()+b'\n')
            p.stdin.flush()
            line = p.stdout.readline()
            if not line:
                raise BrokenPipeError('index worker stopped')
            return json.loads(line)
        finally:
            self.deadline = 0.

    def ask(self, q, stale):
        with self.lock:
            for attempt in range(2):
                if self.closed or stale():
                    raise InterruptedError('retired index request')
                self.last_request = time.monotonic()
                try:
                    self.pending = stale
                    try:
                        value = self.exchange(q)
                    finally:
                        self.pending = None
                except Exception as exc:
                    self.abort()
                    if attempt:
                        raise OSError(str(exc)) from exc
                    continue
                if 'error' in value:
                    if 'changed' in value['error'] or 'replaced' in value['error']:
                        self.changed(q['path'])
                    raise OSError(value['error'])
                if stale():
                    raise InterruptedError('retired index reply')
                self.last[q['op']] = {k:v for k,v in value.items() if k not in ('images','bins')}
                return value


_service = None


def verified_identity(path):
    """Proxy decoder thread only. No extra service or full-file read for a miss."""
    service = _service
    if service is None or not enabled() or threading.current_thread() is threading.main_thread():
        return None
    if not service.lock.acquire(False):
        return None
    try:
        if service.closed or not service.current:
            return None
        response = service.exchange(dict(op='verified_identity', path=str(path)))
        if 'error' in response:
            service.changed(str(path))
            return None
        digest = response.get('digest')
        if not isinstance(digest, str) or len(digest) != 64:
            return None
        return response
    except (OSError, ValueError, BrokenPipeError):
        service.abort()
        return None
    finally:
        service.lock.release()


class Link(QObject):
    invalid = Signal(str)
    failed = Signal(str)
    preview = Signal(object,object)
    def __init__(self, film):
        super().__init__(film)
        global _service
        if _service is None or _service.closed:
            _service = Service()
        self.pool = _service
        self.pool.owners.add(self)
        self.film = film
        self.direction = 1
        self.focus = {}
        self.epoch = 0
        self.closed = False
        self.invalid.connect(self.reset)
        self.failed.connect(self.fallback)
        film.destroyed.connect(self.release)
        self.request = self.label = None
        self.running = False
        if os.getenv('TWOBYTE_INDEX_HOVER')=='1' and hasattr(film.parent(),'_video_track_at'):
            self.preview.connect(self.show_frame)
            film.parent().installEventFilter(self)
            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.timeout.connect(self.fetch)

    def cancel_hover(self):
        self.request = None
        if self.label:
            self.label.hide()

    def eventFilter(self,t,e):
        from PySide6.QtCore import QEvent, Qt
        if self.closed:
            return False
        if e.type() in (QEvent.Leave,QEvent.Hide,QEvent.MouseButtonRelease):
            self.cancel_hover()
        if e.type()!=QEvent.MouseMove:
            return False
        self.cancel_hover()
        if not t.project or self.film._playing or (e.buttons() and not t._scrub_drag):
            return False
        point=e.position().toPoint()
        if point.x()<t.TRACK_HEADER_WIDTH:
            return False
        ms=t._x_to_time(point.x())
        lane=t._video_track_at(point)
        if not lane and t._scrub_drag:
            lane=next((v.id for v in reversed(t.project.video_tracks)
                       if v.enabled and t._video_clip_at(v.id,ms)),None)
        clip=t._video_clip_at(lane,ms) if lane else None
        if clip is not None and clip.enabled:
            asset=next((v for v in t.project.media_pool if v.asset_id==clip.asset_id),None)
            if asset and not asset.offline:
                from ..timeline.clip_time_mapper import project_to_source
                self.request=(asset.canonical_source,int(project_to_source(clip,ms)),ms,point.x(),point.y(),clip.id)
                if not self.timer.isActive():
                    self.timer.start(45 if t._scrub_drag else 120)
        return False

    def fetch(self):
        req=self.request
        if not req or self.running or self.closed:
            return
        self.running=True
        def run():
            data=None
            try:
                value=self.pool.ask(dict(op='video',path=req[0],times=[req[1]],tile=[192,108]),
                                    lambda:self.closed or req!=self.request or self.film._playing)
                data=base64.b64decode(value['images'][str(req[1])])
            except (OSError,KeyError,ValueError):
                pass
            try:self.preview.emit(req,data)
            except RuntimeError:pass
        threading.Thread(target=run,daemon=True,name='index-hover').start()

    def show_frame(self,req,data):
        from PySide6.QtGui import QImage,QPixmap,QPainter,QColor
        from PySide6.QtWidgets import QLabel
        from PySide6.QtCore import Qt
        self.running=False
        if self.closed:
            return
        if req!=self.request:
            self.timer.start(45)
            return
        if not data or self.film._playing:
            return
        t=self.film.parent()
        if not self.label:
            self.label=QLabel(t)
            self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.label.resize(192,130)
        pix=QPixmap(192,130)
        pix.fill(QColor('#16181e'))
        painter=QPainter(pix)
        painter.drawImage(0,0,QImage(data,192,108,576,QImage.Format_RGB888))
        painter.setPen(Qt.white)
        painter.drawText(4,124,f'工程 {req[2]/1000:.3f}   来源 {req[1]/1000:.3f}')
        painter.end()
        self.label.setPixmap(pix)
        self.label.move(max(0,min(req[3]-96,t.width()-192)),max(0,req[4]-138))
        self.label.raise_()
        self.label.show()

    def release(self,*_):
        global _service
        if self.closed:
            return
        self.cancel_hover()
        self.closed = True
        self.epoch += 1
        self.pool.playing.discard(self)
        self.pool.owners.discard(self)
        if not self.pool.owners:
            self.pool.closed = True
            if _service is self.pool:
                _service = None
            self.pool.abort()

    def reset(self,path=''):
        if self.closed:
            return
        self.cancel_hover()
        self.epoch += 1
        f = self.film
        with f.condition:
            f.generation += 1
            f.identities.clear()
            f.wanted.clear()
            f.view_key = None
            f.completed.clear()
            f.refined.clear()
            f.samples.clear()
            f._sample_index.clear()
            f._samples_version.clear()
            f.memory.clear()
            f.bytes = 0
            f.changed_sources.add(None)
        t = f.parent()
        if hasattr(t,'waveform_caches'):
            for name in ('_waveform_tile_cache','_waveform_tile_shown','_waveform_partial_tiles','_waveform_envelope_cache'):
                getattr(t,name,{}).clear()
            for slot,c in tuple(t.waveform_caches.items()):
                if isinstance(c,Wave):
                    meta=c.metadata
                    new=Wave(self,meta.source_path,meta.audio_stream,meta.duration_ms)
                    t.waveform_caches[slot]=new
                    if t.cache is c:
                        t.cache=new
            t.update()
        f.updated.emit('reset')

    def fallback(self,why):
        if self.closed:
            return
        f = self.film
        self.reset()
        f.index_link = None
        self.release()
        t = f.parent()
        page = getattr(t,'_index_page',lambda:None)()
        if page and not page._close_requested:
            t.waveform_caches.clear()
            t.set_cache(None)
            t.setToolTip('媒体索引不可用，使用兼容波形。'+why)
            page._generate_project_waveforms()

    def identity(self,source):
        entry = self.film.identities.get(source)
        if entry is None:
            digest = hashlib.sha256(f'{id(self)}:{self.epoch}:{source}'.encode()).hexdigest()[:24]
            entry = self.film.identities[source] = (time.monotonic(),digest)
        return entry[1]

    def priorities(self,views):
        current={v.owner or v.source:v.visible[0] for v in views if v.visible}
        for owner,t in current.items():
            previous=self.focus.get(owner,t)
            if t!=previous:
                self.direction=1 if t>previous else -1
                break
        self.focus=current

    def batch(self,key,job,generation):
        from PySide6.QtGui import QImage
        f = self.film
        with f.condition:
            pending = [(key,job)]+[(k,v) for k,v in f.wanted.items() if k!=key and k not in f.completed
                                    and v[1]==job[1] and v[0]<=max(job[0],1)]
        items = sorted(pending,key=lambda pair:(pair[1][0],abs(pair[1][2]-job[2])))[:6]
        w,h = f.tile
        stale = lambda:self.closed or f._cancelled(generation)
        result = self.pool.ask(dict(op='video',path=job[1],tile=f.tile,times=[j[2] for _,j in items]),stale)
        for k,j in items:
            rgb = base64.b64decode(result['images'][str(j[2])])
            if len(rgb)!=w*h*3:
                raise ValueError('invalid preview bytes')
            image = QImage(rgb,w,h,w*3,QImage.Format_RGB888).copy()
            f.refined.add(k)
            f.metrics['decoded'] += 1
            f._deliver(k,image,generation)
        f.metrics['opens'] = result['opens']
        f.metrics['batches'] += 1


class Wave:
    published_stage = 'indexed'
    def __init__(self, link, path, ordinal, duration):
        self.link = link
        self.epoch = link.epoch
        self.metadata = SimpleNamespace(source_path=path,audio_stream=ordinal,duration_ms=duration,
            sample_timeline_origin_ms=0.,coverage_end_ms=0,incomplete=True)
        self.windows = OrderedDict()

    def window_first_ms(self, level, start):
        return level.first

    def read_window(self,start,end,pixels):
        if threading.current_thread() is threading.main_thread():
            raise ValueError('asynchronous index')
        import numpy as np
        meta,epoch = self.metadata,self.epoch
        stale = lambda:self.link.closed or epoch!=self.link.epoch
        if stale():
            raise InterruptedError('retired tile')
        # A fixed clip often covers the same buckets at many zoom ratios.
        # Cache only exact windows at the same dyadic resolution.
        def key(origin):
            a=max(0,math.floor(start-origin))
            b=max(a,math.ceil(end-origin))
            px=max(1,min(8192,round(pixels*(b-a)/max(1,end-start))))
            step=1<<(min(8192,max(1,(b-a)//px)).bit_length()-1)
            return a,b,step
        k=key(meta.sample_timeline_origin_ms)
        hit=self.windows.get(k)
        if hit is not None and time.monotonic()-hit[0]<.5:
            return hit[1:]
        try:
            value = self.link.pool.ask(dict(op='wave',path=meta.source_path,ordinal=meta.audio_stream,
                start=start,end=end,pixels=pixels),stale)
        except InterruptedError:
            raise
        except OSError as exc:
            if any(x in str(exc) for x in ('not found','WinError','disconnected','replaced','changed','No such file')):
                self.link.invalid.emit(meta.source_path)
            else:
                self.link.failed.emit(str(exc))
            raise
        meta.sample_timeline_origin_ms = value['origin']
        arr = np.frombuffer(base64.b64decode(value['bins']),dtype=[('pair','<i2',2),('rms','<f4')])
        step = value['step']
        meta.coverage_end_ms = value['start']+len(arr)*step
        level = SimpleNamespace(level=step.bit_length()-1,milliseconds_per_frame=step,
                                first=value['start'],index_complete=value['complete'])
        pairs=arr['pair'].astype('f4')/32768
        k=key(value['origin'])
        if value['complete'] and k[2]==step and len(pairs)<=2048:
            self.windows[k]=(time.monotonic(),level,pairs)
            while len(self.windows)>8:
                self.windows.popitem(last=False)
        return level,pairs


def attach(page,source,ordinal):
    t = page.timeline
    link = getattr(t._thumbnails,'index_link',None)
    if link is None or link.closed:
        return False
    t._index_page = weakref.ref(page)
    if not isinstance(t.waveform_cache_for_source(source,ordinal),Wave):
        asset = next((a for a in page.project.media_pool if os.path.normcase(os.path.abspath(a.canonical_source))==
                      os.path.normcase(os.path.abspath(source))),None)
        if asset is None:
            return False
        t.set_cache(Wave(link,source,ordinal,asset.duration_ms))
        t.set_waveform_state('LOADING','读取可见波形…')
    return True
