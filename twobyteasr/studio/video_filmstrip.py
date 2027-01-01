"""Progressive viewport filmstrips, fair across clips and independent of playback."""
from bisect import bisect_left
from collections import OrderedDict
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject,QRectF,Qt,Signal,QTimer
from PySide6.QtGui import QImage,QPixmap,QColor,QPen,QPainter,QPainterPath

from ..system.cpu_load import CpuLoad
from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR, ResourceKind


@dataclass(frozen=True)
class FilmstripView:
    source: str
    visible: tuple[int, ...]
    prefetch: tuple[int, ...] = ()
    focus_ms: int = 0
    owner: str = ''
    source_in_ms: int = 0
    source_out_ms: int = 0
    lod_ms: int = 1000


FILMSTRIP_LODS_MS = (125,250,500,1000,2000,5000,10000,20000,30000,60000,120000,300000,600000)


def filmstrip_lod_ms(pixels_per_second, height=40):
    ideal = max(1, height*16/9*1000/max(.001,pixels_per_second))
    return min(FILMSTRIP_LODS_MS,key=lambda step:abs(math.log(step/ideal)))


def filmstrip_tiles(left,right,visible_left,visible_right,source_in,source_out,height):
    """Discrete source-time LOD cells; zoom requests real subsecond samples."""
    scale=(right-left)/max(1,source_out-source_in)
    if scale<=0:return []
    step=filmstrip_lod_ms(scale*1000,height)
    first=math.floor((source_in+(max(left,visible_left)-left)/scale)/step)*step
    result=[]
    for source in range(first,int(source_out)+step,step):
        x=left+(source-source_in)*scale
        if x>=min(right,visible_right):break
        end=min(right,x+step*scale)
        if end>visible_left:
            result.append((max(left,x),end,max(int(source_in),min(int(source_out)-1,source))))
    return result


class _FilmstripReader:
    """Owned by the viewport thread, including the last partially used iterator."""

    def __init__(self, av, source):
        from ..storage.storage_service import cache_lease

        self.decoder = self.previous = None
        with ExitStack() as stack:
            stack.enter_context(cache_lease(source))
            # Opening, stream selection or codec setup may fail independently.
            self.container = av.open(source, timeout=(3., 3.))
            stack.callback(self.container.close)
            self.stream = self.container.streams.video[0]
            self.stream.codec_context.thread_count = 4
            self.stream.codec_context.thread_type = 'AUTO'
            self.stream.codec_context.skip_frame = 'NONKEY'
            self.resources = stack.pop_all()

    def _end_decode(self):
        decoder, self.decoder = self.decoder, None
        self.previous = None
        if decoder is not None:
            decoder.close()

    def close(self):
        try:
            self._end_decode()
        finally:
            self.resources.close()

    def read(self, at_ms, exact, cache, generation):
        """Preserve the existing adjacent-frame reuse and source PTS selection."""
        from ..playback.video_decode_worker import display_bgra

        stream, container = self.stream, self.container
        stream.codec_context.skip_frame = 'DEFAULT' if exact else 'NONKEY'
        origin = (container.start_time or 0) / 1e6
        target = at_ms / 1000
        prior = self.previous if exact else None
        if prior and at_ms >= prior[1] and 0 <= target - prior[2] <= 2:
            frame = prior[0]
        else:
            self._end_decode()
            container.seek(int((target + origin) / stream.time_base), stream=stream, backward=True)
            self.decoder = container.decode(stream)
            frame = next(self.decoder, None)
        if exact:
            while frame is not None and frame.pts is not None and float(frame.pts * frame.time_base) - origin < target - .001:
                if cache._cancelled(generation):
                    break
                cache.metrics['source_frames'] += 1
                frame = next(self.decoder, None)
        if cache._cancelled(generation) or frame is None:
            self._end_decode()
            return None
        pts = float(frame.pts * frame.time_base) - origin
        if exact:
            self.previous = frame, at_ms, pts
        else:
            self._end_decode()
        cache.metrics['source_frames'] += 1
        stamp_ms = round(float(frame.pts * frame.time_base) * 1000 - (container.start_time or 0) / 1000)
        return stamp_ms, display_bgra(frame, float(stream.sample_aspect_ratio or 1), cache.tile)


class FilmstripCache(QObject):
    updated=Signal(str)
    image_failed = Signal(str, int, str)
    _ready=Signal(str,object,int)
    _cutout_ready = Signal(object, QImage)

    # 一次超时/EOF 不该把格子判死刑：有限次数退避重试后才是永久失败。
    MAX_FAILED_ATTEMPTS=3
    RETRY_DELAY_S=2.0

    def __init__(self,parent=None,*,cache_root=None,memory_bytes=32*1024*1024,tile_width=128):
        super().__init__(parent)
        self.tile=(tile_width,tile_width*9//16)     # px a picture is decoded to: larger where it is shown large
        from ..projects.studio_project import studio_data_root
        self.root=Path(cache_root) if cache_root else studio_data_root()/'filmstrip-v3'
        self.limit=memory_bytes;self.bytes=0;self.memory=OrderedDict();self.identities={}
        self.condition=threading.Condition();self.wanted={};self.completed=set();self.failed=set()
        self.attempts={};self.retry_after={}
        self.closed=False;self.paused=False;self.generation=0;self.view_key=None
        self._suspended=False;self._deferred_views=None
        self._playing=False;self._worker_paused=False
        self._reader_epoch = 0
        self.last_source=''
        self.trace=[];self.started=time.perf_counter();self.view_changed=self.started
        self.views=();self.refined=set();self.idle_cursor={};self.last_idle=0.;self.interacting=False
        owner = getattr(getattr(parent, "_fx_page", None), "_resource_governor", None)
        self.governor = owner if hasattr(owner, "wait_for_refinement") else GLOBAL_RESOURCE_GOVERNOR
        self.load=CpuLoad();self.load_asked=0.
        self.samples={}
        # Sorted per-source index over ``samples`` for nearest-cell lookups;
        # rebuilt after ``_samples_version`` changes (paint never rescans).
        self._samples_version={};self._sample_index={}
        # Sized cells are stable while the viewport moves. Keep their raster
        # (including placeholder/border) rather than rescaling and rebuilding
        # it on every follow/scroll paint. Native pixmap identity fences late
        # refinements; geometry, DPR and render hints are part of the key.
        self._cell_rasters=OrderedDict();self._cell_raster_bytes=0
        self._cell_raster_limit=8*1024*1024
        self.metrics=dict(decoded=0,disk_hits=0,memory_hits=0,cancelled=0,batches=0,errors=0,opens=0,source_frames=0,refined=0,idle_generated=0)
        self._cutout_pool = None
        self._cutout_revisions = OrderedDict()
        self._cutout_serial = 0
        self._cutout_images = OrderedDict()
        self._cutout_jobs = {}
        self._cutout_ready.connect(self._accept_cutout)
        self._ready.connect(self._accept)
        self.changed_sources = set()
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(16)
        self.timer.timeout.connect(lambda:self.updated.emit('batch'))
        self._quiet_timer=QTimer(self)
        self._quiet_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._quiet_timer.setSingleShot(True);self._quiet_timer.setInterval(250)
        self._quiet_timer.timeout.connect(self._resume_idle)
        from .index_backend import enabled, Link
        self.index_link = Link(self) if enabled() else None
        self.thread=threading.Thread(target=self._work,daemon=True,name='viewport-filmstrip')
        self.thread.start();self.destroyed.connect(lambda *_:self.close())

    def identity(self,source):
        if self.index_link:
            return self.index_link.identity(source)
        now=time.monotonic();entry=self.identities.get(source)
        if entry and now-entry[0]<1:return entry[1]
        if entry:
            # Known already: the painting goes on with it and another thread looks whether the file is still the same.
            # Looking here held the window for 0.4 s on a busy disk, once a second (2026-12-26).
            self.identities[source]=(now,entry[1])
            from ..projects import request_log
            request_log.run(lambda:self._look_again(source,entry[1]))
            return entry[1]
        value=self._read_identity(source)
        self.identities[source]=(now,value)
        return value

    def _look_again(self,source,known):
        value=self._read_identity(source)
        if value!=known and not self.closed:
            self.identities[source]=(time.monotonic(),value)
            self.updated.emit('batch')

    @staticmethod
    def _read_identity(source):
        try:
            from ..system.cache_identity import file_revision
            path=Path(source)
            value=hashlib.sha256(f'{path.resolve()}|{file_revision(path, allow_scan=False)}|srgb-v2'.encode()).hexdigest()[:24]
        except OSError:value=hashlib.sha256(str(source).encode()).hexdigest()[:24]+'-missing'
        return value

    def _decode_source(self,source):
        """FLV 抽帧一律走无损优化副本；remux 未就绪返回 None（退避等待）。

        key/身份永远基于原始（canonical）路径——绘制端查询的就是它；
        解码在 worker 内解析优化副本。此前 collect 侧把视图路由到
        optimized/proxy 身份、paint 侧查 canonical 身份，两者永不相等，
        解码出的格子永远画不上（FLV 缩略图长期占位的深层根因），
        且代理重建还会整批换 key。remux 失败时退回原始文件（慢但可用）。
        """
        if not source.lower().endswith('.flv'):
            return source
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        optimized = GLOBAL_INDEXED_MEDIA.optimized_target(source)
        if optimized is not None:
            return str(optimized)
        return source

    def key(self,source,source_ms,*,lod_ms=1000):
        return f'{self.identity(source)}-t{max(0,int(source_ms))}-{self.tile[0]}x{self.tile[1]}-lod{int(lod_ms)}-srgb3'

    def get(self,source,source_ms,*,request_missing=True,lod_ms=1000):
        if self._suspended:
            cached=self.identities.get(source)
            if cached is None:return None
            identity=cached[1]
        else:identity=self.identity(source)
        key=f'{identity}-t{max(0,int(source_ms))}-{self.tile[0]}x{self.tile[1]}-lod{int(lod_ms)}-srgb3'
        image=self.memory.get(key)
        if image is None:
            # Keep old coarse cells visible while the current LOD is filled.
            # This lookup never starts jobs and never reads the disk on paint.
            nearest=self._nearest_sample(identity,source_ms,lod_ms)
            if nearest is not None:
                key=nearest
                image=self.memory.get(key)
        if image is not None:
            self.memory.move_to_end(key);self.metrics['memory_hits']+=1
        # paint is a consumer only. The complete viewport demand is published
        # before drawing either track; V1 paint order cannot steal V2's turn.
        return image

    def _nearest_sample(self,identity,source_ms,lod_ms):
        """Closest decoded cell within its LOD window (bisect, not a full scan:
        at 4x every missing cell of every paint scanned all samples)."""
        entries=self.samples.get(identity)
        if not entries:return None
        version=self._samples_version.get(identity,0)
        index=self._sample_index.get(identity)
        if index is None or index[0]!=version or index[1]!=len(entries):
            ordered=sorted(entries,key=lambda sample:sample[0])
            index=(version,len(entries),[sample[0] for sample in ordered],ordered)
            self._sample_index[identity]=index
        times,ordered=index[2],index[3]
        position=bisect_left(times,source_ms)
        # Eviction removes the sample from this index. The predecessors and
        # successors at the insertion point therefore include the nearest.
        for ms, lod, key in sorted(ordered[max(0,position-1):position+1],
                                   key=lambda item: abs(item[0]-source_ms)):
            if key in self.memory:
                return key
        return None

    @staticmethod
    def _paint_zoom_cell(painter, cell, pixmap, empty, radius=0):
        if pixmap is None or pixmap.isNull():
            painter.fillRect(cell, empty)
            return
        bounds = QRectF(pixmap.rect())
        ratio = cell.width() / max(1., cell.height())
        w, h = min(bounds.width(), bounds.height()*ratio), min(bounds.height(), bounds.width()/ratio)
        painter.save()
        if radius:
            clip=QPainterPath(); clip.addRoundedRect(cell,radius,radius)
            painter.setClipPath(clip,Qt.ClipOperation.IntersectClip)
        painter.drawPixmap(cell,pixmap,QRectF((bounds.width()-w)/2,(bounds.height()-h)/2,w,h))
        painter.restore()

    def set_view(self,views, *, retain_identity=False):
        if self.closed:return
        if self._suspended:
            self._deferred_views=tuple(views)
            return
        # Compatibility for callers with explicit short source spans. Production
        # passes pixel-derived FilmstripView cells, never a whole second range.
        views=tuple(v if isinstance(v,FilmstripView) else FilmstripView(v[0],tuple(range(max(0,int(v[1])//1000)*1000,int(v[2]),1000))) for v in views)
        if not self.index_link and not retain_identity:
            for source in {v.source for v in views}:
                self.identities.pop(source, None)
        view_key=tuple((self.identity(v.source),v.visible,v.prefetch,v.owner,v.source_in_ms,v.source_out_ms,v.lod_ms) for v in views)
        if view_key==self.view_key:
            # A playhead move reprioritizes unfinished cells without throwing
            # away useful viewport work or restarting the decoder generation.
            with self.condition:
                if tuple(v.focus_ms for v in views)!=tuple(v.focus_ms for v in self.views):
                    focus={v.owner or v.source:v.focus_ms for v in views}
                    self.wanted={k:(*job[:5],abs(job[2]-focus.get(job[4],0)),job[6]) for k,job in self.wanted.items()}
                    self.views=views
            return
        for job in tuple(self._cutout_jobs.values()):
            job.cancel()
        wanted={}
        if self.index_link:
            self.index_link.priorities(views)
        for view in views:
            visible=tuple(dict.fromkeys(view.visible))
            representatives={visible[i] for i in (0,len(visible)//2,len(visible)-1)} if visible else set()
            has_prior=bool(self.samples.get(self.identity(view.source)))
            for source_ms in visible+view.prefetch:
                priority=0 if source_ms in representatives and not has_prior else 1 if source_ms in visible else 2
                if self.index_link and priority==2 and visible:
                    forward=source_ms>visible[-1]
                    if forward!=(self.index_link.direction>0):
                        continue
                key=self.key(view.source,source_ms,lod_ms=view.lod_ms)
                value=(priority,view.source,max(0,int(source_ms)),self.tile[0],view.owner or view.source,abs(source_ms-view.focus_ms),view.lod_ms)
                if key not in wanted or priority<wanted[key][0]:wanted[key]=value
        with self.condition:
            self.view_key=view_key;self.wanted=wanted;self.generation+=1
            self.views=views
            self.view_changed=time.perf_counter()
            self.failed.intersection_update(wanted)
            self.completed.intersection_update(self.memory)
            # 离开视口的格子重置重试预算（回滚回来时重新开始，而不是继承
            # 旧的失败计数），到期的重试项清掉避免无限增长。
            now=time.perf_counter()
            self.attempts={k:v for k,v in self.attempts.items() if k in wanted}
            self.retry_after={k:t for k,t in self.retry_after.items() if k in wanted and t>now}
            self.condition.notify_all()

    def _fail(self,key,reason=''):
        """Bounded backoff retry instead of a one-shot permanent failure."""
        with self.condition:
            count=self.attempts.get(key,0)+1
            self.attempts[key]=count
            permanent=count>=self.MAX_FAILED_ATTEMPTS
            if permanent:self.failed.add(key)
            else:self.retry_after[key]=time.perf_counter()+self.RETRY_DELAY_S
        # 解码失败必须可诊断：此前异常被静默吞掉，格子永久占位还无迹可查。
        try:
            from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
            GLOBAL_STUDIO_TRACE.emit('FilmstripDecode',{
                'key':key[-48:],'attempt':count,'permanent':permanent,
                'reason':str(reason)[-200:],
            })
        except Exception:
            pass

    def set_paused(self,paused):
        """Pause the decoder only; inspection tools can still supply images explicitly."""
        with self.condition:
            self._worker_paused=bool(paused)
            self.paused=self._worker_paused or self._playing
            self.note_activity();self.condition.notify_all()

    def set_playing(self,playing):
        if self.index_link:
            active = self.index_link.pool.playing
            (active.add if playing else active.discard)(self.index_link)
        self._set_busy('_playing',bool(playing))

    def note_activity(self):
        self.view_changed=time.perf_counter()

    def set_interacting(self,active):
        self._set_busy('interacting',bool(active))

    def _set_busy(self, field, active):
        with self.condition:
            if self.closed or getattr(self,field)==active:return
            setattr(self,field,active)
            self.note_activity()
            self.paused=self._worker_paused or self._playing
            if self._playing or self.interacting:
                self._quiet_timer.stop();self.timer.stop()
                if not self._suspended:
                    self._suspended=True;self.generation+=1
                    self.completed.intersection_update(self.memory)
                self.condition.notify_all()
            else:self._quiet_timer.start()

    def _resume_idle(self):
        with self.condition:
            if self.closed or self._playing or self.interacting or not self._suspended:return
            self._suspended=False
            views,self._deferred_views=self._deferred_views,None
            shown=self.view_key
            if views is not None:self.set_view(views)
            self.condition.notify_all()
        # No other cells were asked for and none arrived: the picture has every cell there is. A click used to
        # draw all visible filmstrips again here, a quarter of a second later.
        if self.view_key!=shown or self.changed_sources:
            self.changed_sources.add(None)
            self.updated.emit('resume')

    def _accept(self,key,image,generation):
        if self.closed or self._suspended or generation!=self.generation or key not in self.wanted:return
        if image.isNull():
            # 空图既不能显示也不能算成功（旧逻辑会把它留在 completed 里，
            # 该格子整会话占位且永不重试）。
            with self.condition:self.completed.discard(key)
            self._fail(key,'null_image')
            return
        with self.condition:
            self.attempts.pop(key,None)
            self.retry_after.pop(key,None)
        pixmap=QPixmap.fromImage(image)
        old=self.memory.pop(key,None)
        if old is not None:self.bytes-=old.width()*old.height()*4
        self.memory[key]=pixmap;self.bytes+=pixmap.width()*pixmap.height()*4
        job=self.wanted.get(key)
        if job:
            identity=key.split('-')[0]
            self.changed_sources.add(identity)
            self.samples.setdefault(identity,set()).add((job[2],job[6],key))
            self._samples_version[identity]=self._samples_version.get(identity,0)+1
        while self.bytes>self.limit and len(self.memory)>1:
            previous,value=self.memory.popitem(last=False);self.bytes-=value.width()*value.height()*4
            self.changed_sources.add(None)  # eviction can change nearest samples
            self.completed.discard(previous)
            identity=previous.split('-')[0]
            if identity in self.samples:
                self.samples[identity]={sample for sample in self.samples[identity] if sample[2]!=previous}
                self._samples_version[identity]=self._samples_version.get(identity,0)+1
        if not self.paused and not self.timer.isActive():self.timer.start()

    def retire_project(self):
        """Revoke source demand, including a deferred view during playback.

        Native readers are thread-affine. Invalidate now and wake that owner,
        even if paused. A new viewport must not defeat a pending retirement.
        Content-addressed pixmaps and their normal memory budget stay intact.
        """
        self.set_view(())
        with self.condition:
            self._deferred_views = None
            self.view_key = self.views = ()
            self.wanted = {}
            self.generation += 1
            self._reader_epoch += 1
            self.condition.notify_all()

    def close(self):
        with self.condition:
            self.closed = True
            link, self.index_link = self.index_link, None
            self.condition.notify_all()
        if link is not None:
            link.release()
        if self._cutout_pool is not None:
            self._cutout_pool.shutdown(wait=False, cancel_futures=True)

    def _cancelled(self,generation):
        return self.closed or self._suspended or self._worker_paused or generation!=self.generation

    def _deliver(self,key,image,generation):
        with self.condition:
            if self._cancelled(generation):return
            self.completed.add(key)
        self._ready.emit(key,image,generation)

    def _idle_job(self):
        """Lazy one-at-a-time refinement/seconds, never a startup prerequisite."""
        now=time.perf_counter()
        if self.interacting or now-self.view_changed<5 or now-self.last_idle<.2:return None
        pending=[(key,job) for key,job in self.wanted.items() if job[0]<2 and key not in self.refined and key not in self.failed]
        if pending:
            # This thread owns its decoder. Don't spend even idle decode budget
            # while the machine is busy with rendering/recognition/other work.
            if now-self.load_asked<.5:return None
            self.load_asked=now
            if self.load.percent()>40:return None
            self.last_idle=now
            owners=sorted({job[4] for key,job in pending})
            owner=next((s for s in owners if s>self.last_source),owners[0])
            key,job=next(item for item in pending if item[1][4]==owner)
            return key,(3,*job[1:])
        # No idle whole-source crawl. Only the current viewport and its bounded
        # prefetch region may own decode work, even after a long pause.
        return None

    def _work(self):
        # Keep containers open across turns. Sparse viewport cells seek directly
        # to nearby keyframes; don't decode hundreds of invisible frames between
        # cells. This is a preview cache, not an exact frame extraction service.
        # Never with a lower priority: on a busy machine the thread is then not scheduled while it
        # holds the interpreter lock, and the window stands still for seconds. It is suspended
        # during playback and refines only on an idle machine instead.
        import av
        self.root.mkdir(parents=True,exist_ok=True)
        readers = OrderedDict()
        epoch = self._reader_epoch

        def retire(key):
            reader = readers.pop(key, None)
            if reader is not None:
                try:
                    reader.close()
                except Exception as exc:
                    # Failure to close one source must not leak the others.
                    self.metrics['errors'] += 1
                    if len(self.trace) < 4096:
                        self.trace.append(dict(error=type(exc).__name__, stage='reader_close'))

        def retire_all():
            for key in tuple(readers):
                retire(key)

        try:
            while True:
                if epoch != self._reader_epoch:
                    epoch = self._reader_epoch
                    retire_all()  # no GUI lock held during PyAV or storage cleanup
                with self.condition:
                    while ((self._suspended or self._worker_paused) and not self.closed
                           and epoch == self._reader_epoch):
                        self.condition.wait()
                    if self.closed:return
                    if epoch != self._reader_epoch:
                        continue
                    now=time.perf_counter()
                    jobs=[(key,value) for key,value in self.wanted.items()
                          if key not in self.completed and key not in self.failed
                          and self.retry_after.get(key,0.0)<=now]
                    jobs.extend((key,(3,*value[1:])) for key,value in self.wanted.items()
                                if value[0]<2 and key in self.completed and key not in self.refined and key not in self.failed)
                    if not jobs:
                        idle=self._idle_job()
                        if idle is None:self.condition.wait(.05);continue
                        key,job=idle;priority=job[0];owner=job[4]
                    else:
                        # Refine the three coarse representatives in the same
                        # chronological pass as other visible exact samples.
                        # Deferring them until after prefetch caused backward
                        # GOP re-decodes and delayed completion of the viewport.
                        rank=lambda job:1 if job[0]==3 else job[0]
                        priority_rank=min(rank(v) for k,v in jobs)
                        owners=sorted({v[4] for k,v in jobs if rank(v)==priority_rank})
                        owner=next((s for s in owners if s>self.last_source),owners[0])
                        key,job=min((item for item in jobs if rank(item[1])==priority_rank and item[1][4]==owner),key=lambda item:(item[1][2],item[1][5]))
                        if self.index_link:
                            key,job=min((item for item in jobs if rank(item[1])==priority_rank and item[1][4]==owner),key=lambda item:item[1][5])
                        priority=job[0]
                    self.last_source=owner;generation=self.generation
                    # A pending call owns this link until it observes cancellation.
                    link = self.index_link
                # Only offscreen prefetch. Visible/exact samples and explicit
                # requests keep their current order. Hold no decoder/view lock.
                if priority == 2 and not self.governor.wait_for_refinement(
                        ResourceKind.THUMBNAIL_PREFETCH,
                        cancelled=lambda: self._cancelled(generation)):
                    continue
                job_started=time.perf_counter()
                try:
                    if link:
                        from ..media.animated_gif import is_frame_image
                        if not is_frame_image(job[1]):
                            try:
                                link.batch(key,job,generation)
                            except InterruptedError:
                                pass
                            except OSError as exc:
                                if not link.closed and 'worker stopped' in str(exc):
                                    link.failed.emit(str(exc))
                                raise
                            continue
                    destination=self.root/(key+'.jpg')
                    if destination.is_file():
                        from ..storage.storage_service import register_cache
                        register_cache(destination, 'thumbnail', producer='video_filmstrip', source=job[4])
                    if priority < 3 and destination.is_file():
                        from ..system.cache_identity import checksum
                        try:
                            record=json.loads(destination.with_suffix('.json').read_text('utf8'))
                            if (isinstance(record,dict) and record.get('key')==key
                                    and record.pop('proof',None)==checksum(record)):
                                data=destination.read_bytes()
                                if hashlib.sha256(data).hexdigest()==record.get('sha256'):
                                    image=QImage.fromData(data,'JPG')
                                    if not image.isNull():
                                        if record.get('exact'):self.refined.add(key)
                                        self.metrics['disk_hits']+=1
                                        self._deliver(key,image,generation)
                                        continue
                        except (OSError,ValueError,TypeError,RecursionError):
                            pass
                    if self._cancelled(generation):continue
                    source=job[1]
                    from ..media.animated_gif import is_frame_image
                    if is_frame_image(source):
                        # 2026-11-18: GIFs and pictures come from the frame
                        # cache, which answers any clip time. A video decoder
                        # ends after the last frame, so a picture card and the
                        # tiles of a stretched clip stayed empty.
                        from ..media.animated_gif import GifFrames, is_still_image, still_tile
                        tile = still_tile(source) if is_still_image(source) else None
                        if tile is None:
                            frames = GifFrames(source)
                            try:
                                tile = frames.frame_at(job[2], self.tile)[0]
                            finally:
                                frames.close()
                        w, h, pixels = tile
                        self.metrics['decoded']+=1;self.refined.add(key)
                        image=QImage(pixels,w,h,w*4,QImage.Format_ARGB32).copy()
                        if priority<4:self._deliver(key,image,generation)
                        else:self.completed.add(key)
                        continue
                    identity=key.split('-')[0]
                    decode_source=self._decode_source(source)
                    if decode_source is None:
                        # FLV 优化副本尚未就绪：不扫原始大文件、不计失败，
                        # 1s 退避等 remux 完成（worker 下轮自动重解析）。
                        with self.condition:self.retry_after[key]=time.perf_counter()+1.0
                        continue
                    handle_key=(decode_source,identity)
                    if handle_key not in readers:
                        readers[handle_key] = _FilmstripReader(av, decode_source)
                        self.metrics['opens'] += 1
                        if len(readers) > 4:
                            retire(next(iter(readers)))
                    readers.move_to_end(handle_key)
                    if self._cancelled(generation):
                        continue
                    exact = priority != 0
                    self.metrics['batches'] += 1
                    try:
                        result = readers[handle_key].read(job[2], exact, self, generation)
                    except Exception:
                        retire(handle_key)
                        raise
                    if self._cancelled(generation):
                        self.metrics['cancelled'] += 1
                        continue
                    if result is None:
                        self._fail(key,'eof_before_target')
                        continue
                    stamp_ms, (w, h, pixels) = result
                    image=QImage(pixels,w,h,w*4,QImage.Format_ARGB32).copy()
                    # Deliver before JPEG/disk work, independently for each clip.
                    self.metrics['decoded']+=1
                    if exact:self.metrics['refined']+=1;self.refined.add(key)
                    if priority==4:self.metrics['idle_generated']+=1
                    if priority<4:self._deliver(key,image,generation)
                    else:self.completed.add(key)
                    if len(self.trace)<4096:self.trace.append(dict(ms=round((time.perf_counter()-self.started)*1000,2),owner=owner,
                        requested_ms=job[2],pts_ms=stamp_ms,priority=priority,generation=generation,lod_ms=job[6],exact=exact,
                        job_ms=round((time.perf_counter()-job_started)*1000,2)))
                    if not self._cancelled(generation):
                        import uuid
                        from ..system.cache_identity import checksum, digest_file
                        temporary=self.root/(key+'.'+uuid.uuid4().hex+'.part')
                        note=temporary.with_suffix('.json.part')
                        try:
                            if image.save(str(temporary),'JPG',82):
                                row=dict(key=key,exact=exact,requested_ms=job[2],lod_ms=job[6],
                                         pts_ms=stamp_ms,sha256=digest_file(temporary))
                                note.write_text(json.dumps(dict(row,proof=checksum(row))),encoding='utf8')
                                if self._cancelled(generation):continue
                                temporary.replace(destination)
                                note.replace(destination.with_suffix('.json'))
                                from ..storage.storage_service import register_cache
                                register_cache(destination,'thumbnail',source=source,producer='video_filmstrip')
                                register_cache(destination.with_suffix('.json'), 'thumbnail', producer='video_filmstrip', source=job[4])
                        finally:
                            temporary.unlink(missing_ok=True)
                            note.unlink(missing_ok=True)
                except Exception as exc:
                    self.metrics['errors']+=1
                    if self._cancelled(generation):
                        continue
                    self._fail(key,exc)
                    from ..media.animated_gif import is_frame_image
                    if is_frame_image(job[1]) and not self._cancelled(generation):
                        try:
                            self.image_failed.emit(job[1], generation, str(exc))
                        except RuntimeError:
                            return
                    if len(self.trace)<4096:self.trace.append(dict(error=str(exc),key=key,generation=generation))
        finally:
            retire_all()

    def paint_cutout(self, painter, source, clip_id, records, cells):
        from concurrent.futures import ThreadPoolExecutor
        from PySide6.QtGui import QBrush
        from .cutout_thumbnail import checker_tile, cutout_sample
        if self._cutout_pool is None:
            self._cutout_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='cutout-thumbnail')
            self._checker = QBrush(QPixmap.fromImage(checker_tile()))
        revision = self._cutout_revisions.get(clip_id)
        if revision is None or revision[0] is not records:
            self._cutout_serial += 1
            revision = self._cutout_revisions[clip_id] = (records, self._cutout_serial)
            if len(self._cutout_revisions) > 128:
                self._cutout_revisions.popitem(last=False)
        self._cutout_revisions.move_to_end(clip_id)
        identity = self.identity(source)
        for cell, stamp in cells:
            painter.fillRect(cell, self._checker)
            key = (clip_id, revision[1], identity, stamp)
            image = self._cutout_images.get(key)
            if image is not None:
                self._cutout_images.move_to_end(key)
                if not image.isNull():
                    bounds = QRectF(image.rect())
                    ratio = cell.width()/cell.height()
                    w, h = min(bounds.width(), bounds.height()*ratio), min(bounds.height(), bounds.width()/ratio)
                    painter.drawImage(cell, image, QRectF((bounds.width()-w)/2, (bounds.height()-h)/2, w, h))
            elif (not self.closed and not self._suspended and not self._worker_paused
                  and key not in self._cutout_jobs and len(self._cutout_jobs) < 48):
                job = self._cutout_pool.submit(cutout_sample, source, records, stamp)
                self._cutout_jobs[key] = job
                job.add_done_callback(lambda result, k=key: self._finish_cutout(k, result))

    def _finish_cutout(self, key, job):
        try:
            image = job.result() if not job.cancelled() else QImage()
        except Exception:
            image = QImage()
        if not self.closed:
            try:
                self._cutout_ready.emit(key, image)
            except RuntimeError:  # widget was destroyed while the last seek finished
                pass

    def _accept_cutout(self, key, image):
        job = self._cutout_jobs.pop(key, None)
        if self.closed or job is None:
            return
        if not job.cancelled():
            self.changed_sources.add(None)
            self._cutout_images[key] = image
            if len(self._cutout_images) > 192:
                self._cutout_images.popitem(last=False)
        if not self.timer.isActive():
            self.timer.start()

    def paint(self,painter,block,source,left,right,source_in,source_out,cells=None,radius=0.0,placeholder=None):
        if cells is not None:
            return self._paint_cells(painter,block,source,left,right,source_in,source_out,cells,radius,placeholder)
        painter.save();painter.setClipRect(block,Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.SmoothPixmapTransform,True)
        lod=filmstrip_lod_ms((right-left)*1000/max(1,source_out-source_in),block.height())
        dpr=painter.device().devicePixelRatioF()
        hints=painter.renderHints()
        for x,end,source_ms in filmstrip_tiles(left,right,block.left(),block.right(),source_in,source_out,block.height()):
            pixmap=self.get(source,source_ms,lod_ms=lod)
            cell=QRectF(x,block.top(),max(1,end-x),block.height())
            width,height=max(1,round(cell.width())),max(1,round(cell.height()))
            key=(int(pixmap.cacheKey()) if pixmap is not None else None,width,height,dpr,hints.value)
            raster=self._cell_rasters.get(key)
            if raster is None and self._suspended:
                self._paint_zoom_cell(painter,cell,pixmap,QColor(255,255,255,12));continue
            if raster is None:
                raster=QPixmap(max(1,round(width*dpr)),max(1,round(height*dpr)))
                raster.setDevicePixelRatio(dpr);raster.fill(Qt.transparent)
                target=QPainter(raster);target.setRenderHints(hints)
                local=QRectF(0,0,width,height)
                if pixmap is not None:target.drawPixmap(local.toRect(),pixmap,pixmap.rect())
                else:
                    target.fillRect(local,QColor(255,255,255,12));target.setPen(QPen(QColor(235,241,242,55),1))
                    center=local.center();target.drawRect(QRectF(center.x()-7,center.y()-5,14,10))
                target.setPen(QPen(QColor(0,0,0,55),1));target.drawLine(width-1,0,width-1,height)
                target.end()
                self._cell_rasters[key]=raster
                self._cell_raster_bytes+=raster.width()*raster.height()*4
                while self._cell_raster_bytes>self._cell_raster_limit and len(self._cell_rasters)>1:
                    _,previous=self._cell_rasters.popitem(last=False)
                    self._cell_raster_bytes-=previous.width()*previous.height()*4
            else:self._cell_rasters.move_to_end(key)
            painter.drawPixmap(cell,raster,QRectF(raster.rect()))
        painter.restore()

    def _paint_cells(self,painter,block,source,left,right,source_in,source_out,cells,radius,placeholder):
        """Folder clips (2026-11-23): fixed 16:9 cells, centre-cropped, never stretched.

        Each cell is rasterised once per (frame, size, radius) with its rounded
        corners baked in, like the source-time tiles above.
        """
        if not cells:
            return
        painter.save();painter.setClipRect(block,Qt.ClipOperation.IntersectClip)
        lod=filmstrip_lod_ms((right-left)*1000/max(1,source_out-source_in),cells[0][0].height())
        dpr=painter.device().devicePixelRatioF()
        hints=painter.renderHints()|QPainter.Antialiasing|QPainter.SmoothPixmapTransform
        empty=QColor(placeholder) if placeholder is not None else QColor(255,255,255,26)
        for cell,source_ms in cells:
            pixmap=self.get(source,source_ms,lod_ms=lod)
            width,height=max(1,round(cell.width())),max(1,round(cell.height()))
            key=('cell',int(pixmap.cacheKey()) if pixmap is not None else empty.rgba(),width,height,dpr,round(float(radius)*4))
            raster=self._cell_rasters.get(key)
            if raster is None and self._suspended:
                painter.setRenderHints(hints)
                self._paint_zoom_cell(painter,cell,pixmap,empty,radius);continue
            if raster is None:
                raster=QPixmap(max(1,round(width*dpr)),max(1,round(height*dpr)))
                raster.setDevicePixelRatio(dpr);raster.fill(Qt.transparent)
                target=QPainter(raster);target.setRenderHints(hints)
                local=QRectF(0,0,width,height)
                if radius:
                    clip=QPainterPath();clip.addRoundedRect(local,radius,radius);target.setClipPath(clip)
                if pixmap is not None and not pixmap.isNull():
                    source_rect=QRectF(pixmap.rect())
                    want=width/height;have=source_rect.width()/max(1.0,source_rect.height())
                    if have>want:
                        crop=source_rect.height()*want;source_rect=QRectF(source_rect.left()+(source_rect.width()-crop)/2,source_rect.top(),crop,source_rect.height())
                    elif have<want:
                        crop=source_rect.width()/want;source_rect=QRectF(source_rect.left(),source_rect.top()+(source_rect.height()-crop)/2,source_rect.width(),crop)
                    target.drawPixmap(local,pixmap,source_rect)
                else:
                    target.fillRect(local,empty)
                target.end()
                self._cell_rasters[key]=raster
                self._cell_raster_bytes+=raster.width()*raster.height()*4
                while self._cell_raster_bytes>self._cell_raster_limit and len(self._cell_rasters)>1:
                    _,previous=self._cell_rasters.popitem(last=False)
                    self._cell_raster_bytes-=previous.width()*previous.height()*4
            else:self._cell_rasters.move_to_end(key)
            # It has the cell's size already: smoothing would only blur it and let the card
            # shine through its edges, a little differently in a partial repaint.
            painter.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform,False)
            painter.drawPixmap(cell,raster,QRectF(raster.rect()))
        painter.restore()
