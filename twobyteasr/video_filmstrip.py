"""Progressive viewport filmstrips, fair across clips and independent of playback."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject,QRectF,Qt,Signal,QTimer
from PySide6.QtGui import QImage,QPixmap,QColor,QPen


@dataclass(frozen=True)
class FilmstripView:
    source: str
    visible: tuple[int, ...]
    prefetch: tuple[int, ...] = ()
    focus_ms: int = 0
    owner: str = ''
    source_in_ms: int = 0
    source_out_ms: int = 0


def filmstrip_tiles(left,right,visible_left,visible_right,source_in,source_out,height):
    """Source-second aligned adaptive cells; trimmed/rate-changed clips map linearly."""
    scale=(right-left)/max(1,source_out-source_in)
    if scale<=0:return []
    step=max(1,math.ceil(height*16/9/max(.001,scale*1000)))*1000
    first=math.floor((source_in+(max(left,visible_left)-left)/scale)/step)*step
    result=[]
    for source in range(first,int(source_out)+step,step):
        x=left+(source-source_in)*scale
        if x>=min(right,visible_right):break
        end=min(right,x+step*scale)
        if end>visible_left:
            result.append((max(left,x),end,max(int(source_in),min(int(source_out)-1,source))//1000*1000))
    return result


class FilmstripCache(QObject):
    updated=Signal(str)
    _ready=Signal(str,object,int)

    def __init__(self,parent=None,*,cache_root=None,memory_bytes=32*1024*1024):
        super().__init__(parent)
        from .studio_project import studio_data_root
        self.root=Path(cache_root) if cache_root else studio_data_root()/'filmstrip-v2'
        self.limit=memory_bytes;self.bytes=0;self.memory=OrderedDict();self.identities={}
        self.condition=threading.Condition();self.wanted={};self.completed=set();self.failed=set()
        self.closed=False;self.paused=False;self.generation=0;self.view_key=None
        self.last_source=''
        self.trace=[];self.started=time.perf_counter();self.view_changed=self.started
        self.views=();self.refined=set();self.idle_cursor={};self.last_idle=0.;self.interacting=False
        self.metrics=dict(decoded=0,disk_hits=0,memory_hits=0,cancelled=0,batches=0,errors=0,opens=0,source_frames=0,refined=0,idle_generated=0)
        self._ready.connect(self._accept)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(16)
        self.timer.timeout.connect(lambda:self.updated.emit('batch'))
        self.thread=threading.Thread(target=self._work,daemon=True,name='viewport-filmstrip')
        self.thread.start();self.destroyed.connect(lambda *_:self.close())

    def identity(self,source):
        now=time.monotonic();entry=self.identities.get(source)
        if entry and now-entry[0]<1:return entry[1]
        try:
            path=Path(source);stat=path.stat()
            value=hashlib.sha256(f'{path.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|srgb-v1'.encode()).hexdigest()[:24]
        except OSError:value=hashlib.sha256(str(source).encode()).hexdigest()[:24]+'-missing'
        self.identities[source]=(now,value)
        return value

    def key(self,source,source_ms,width=128):
        return f'{self.identity(source)}-{max(0,int(source_ms))//1000}-{width}x72-srgb2'

    def get(self,source,source_ms,width=128,*,request_missing=True):
        key=self.key(source,source_ms,128)
        image=self.memory.get(key)
        if image is not None:
            self.memory.move_to_end(key);self.metrics['memory_hits']+=1
        # paint is a consumer only. The complete viewport demand is published
        # before drawing either track; V1 paint order cannot steal V2's turn.
        return image

    def set_view(self,views):
        # Compatibility for callers with explicit short source spans. Production
        # passes pixel-derived FilmstripView cells, never a whole second range.
        views=tuple(v if isinstance(v,FilmstripView) else FilmstripView(v[0],tuple(range(max(0,int(v[1])//1000)*1000,int(v[2]),1000))) for v in views)
        view_key=tuple((self.identity(v.source),v.visible,v.prefetch,v.owner,v.source_in_ms,v.source_out_ms) for v in views)
        if view_key==self.view_key:
            # A playhead move reprioritizes unfinished cells without throwing
            # away useful viewport work or restarting the decoder generation.
            with self.condition:
                if tuple(v.focus_ms for v in views)!=tuple(v.focus_ms for v in self.views):
                    focus={v.owner or v.source:v.focus_ms for v in views}
                    self.wanted={k:(*job[:5],abs(job[2]*1000-focus.get(job[4],0))) for k,job in self.wanted.items()}
                    self.views=views
            return
        wanted={}
        for view in views:
            visible=tuple(dict.fromkeys(view.visible))
            representatives={visible[i] for i in (0,len(visible)//2,len(visible)-1)} if visible else set()
            for source_ms in visible+view.prefetch:
                priority=0 if source_ms in representatives else 1 if source_ms in visible else 2
                key=self.key(view.source,source_ms)
                value=(priority,view.source,max(0,int(source_ms))//1000,128,view.owner or view.source,abs(source_ms-view.focus_ms))
                if key not in wanted or priority<wanted[key][0]:wanted[key]=value
        with self.condition:
            self.view_key=view_key;self.wanted=wanted;self.generation+=1
            self.views=views
            self.view_changed=time.perf_counter()
            self.failed.intersection_update(wanted)
            self.completed.intersection_update(self.memory)
            self.condition.notify_all()

    def set_paused(self,paused):
        with self.condition:
            self.paused=bool(paused);self.note_activity();self.condition.notify_all()
        if not paused:self.updated.emit('resume')

    def note_activity(self):
        self.view_changed=time.perf_counter()

    def set_interacting(self,active):
        self.interacting=bool(active)
        self.note_activity()

    def _accept(self,key,image,generation):
        if self.closed or generation!=self.generation or key not in self.wanted:
            with self.condition:self.completed.discard(key)
            return
        if image.isNull():return
        pixmap=QPixmap.fromImage(image)
        old=self.memory.pop(key,None)
        if old is not None:self.bytes-=old.width()*old.height()*4
        self.memory[key]=pixmap;self.bytes+=pixmap.width()*pixmap.height()*4
        while self.bytes>self.limit and len(self.memory)>1:
            previous,value=self.memory.popitem(last=False);self.bytes-=value.width()*value.height()*4
            self.completed.discard(previous)
        if not self.paused and not self.timer.isActive():self.timer.start()

    def close(self):
        with self.condition:self.closed=True;self.condition.notify_all()

    def _cancelled(self,generation):
        return self.closed or self.paused or generation!=self.generation

    def _deliver(self,key,image,generation):
        if self._cancelled(generation):return
        with self.condition:self.completed.add(key)
        self._ready.emit(key,image,generation)

    def _idle_job(self):
        """Lazy one-at-a-time refinement/seconds, never a startup prerequisite."""
        now=time.perf_counter()
        if self.interacting or now-self.view_changed<5 or now-self.last_idle<.2:return None
        # This thread owns its decoder. Don't spend even idle decode budget
        # while the machine is busy with rendering/recognition/other work.
        import psutil
        if psutil.cpu_percent()>40:return None
        self.last_idle=now
        pending=[(key,job) for key,job in self.wanted.items() if job[0]<2 and key not in self.refined and key not in self.failed]
        if pending:
            owners=sorted({job[4] for key,job in pending})
            owner=next((s for s in owners if s>self.last_source),owners[0])
            key,job=next(item for item in pending if item[1][4]==owner)
            return key,(3,*job[1:])
        if now-self.view_changed<10:return None
        ordered=sorted(self.views,key=lambda v:(v.owner<=self.last_source,v.owner))
        for view in ordered:
            if view.source_out_ms<=view.source_in_ms:continue
            second=max(view.source_in_ms//1000,self.idle_cursor.get(view.source,0))
            if second*1000>=view.source_out_ms:continue
            self.idle_cursor[view.source]=second+1
            key=self.key(view.source,second*1000)
            if key not in self.completed and key not in self.failed:
                return key,(4,view.source,second,128,view.owner,0)
        return None

    def _work(self):
        # Keep containers open across turns. Sparse viewport cells seek directly
        # to nearby keyframes; don't decode hundreds of invisible frames between
        # cells. This is a preview cache, not an exact frame extraction service.
        import ctypes,sys
        if sys.platform=='win32':
            kernel=ctypes.WinDLL('kernel32');kernel.GetCurrentThread.restype=ctypes.c_void_p
            kernel.SetThreadPriority.argtypes=[ctypes.c_void_p,ctypes.c_int]
            # Background mode also starves disk I/O and made cold first paint
            # take seconds. Below-normal CPU plus explicit playback suspension
            # is sufficient without globally throttling each media read.
            kernel.SetThreadPriority(kernel.GetCurrentThread(),-1)
        import av
        self.root.mkdir(parents=True,exist_ok=True)
        containers=OrderedDict()
        try:
            while True:
                with self.condition:
                    jobs=[(key,value) for key,value in self.wanted.items() if key not in self.completed and key not in self.failed]
                    if self.closed:return
                    if self.paused:self.condition.wait(.05);continue
                    if not jobs:
                        idle=self._idle_job()
                        if idle is None:self.condition.wait(.05);continue
                        key,job=idle;priority=job[0];owner=job[4]
                    else:
                        priority=min(v[0] for k,v in jobs)
                        owners=sorted({v[4] for k,v in jobs if v[0]==priority})
                        owner=next((s for s in owners if s>self.last_source),owners[0])
                        key,job=min((item for item in jobs if item[1][0]==priority and item[1][4]==owner),key=lambda item:(item[1][5],item[1][2]))
                    self.last_source=owner;generation=self.generation
                try:
                    destination=self.root/(key+'.jpg')
                    image=QImage(str(destination)) if priority<3 and destination.is_file() else QImage()
                    if not image.isNull():
                        metadata=destination.with_suffix('.json')
                        if metadata.is_file() and json.loads(metadata.read_text('utf8')).get('exact'):self.refined.add(key)
                        self.metrics['disk_hits']+=1;self._deliver(key,image,generation);continue
                    if self._cancelled(generation):continue
                    source=job[1]
                    identity=key.split('-')[0]
                    handle_key=(source,identity)
                    if handle_key not in containers:
                        container=av.open(source,timeout=(1.,1.))
                        stream=container.streams.video[0]
                        stream.codec_context.thread_count=2
                        stream.codec_context.thread_type='SLICE'
                        stream.codec_context.skip_frame='NONKEY'
                        containers[handle_key]=(container,stream)
                        self.metrics['opens']+=1
                        while len(containers)>4:containers.popitem(last=False)[1][0].close()
                    containers.move_to_end(handle_key)
                    container,stream=containers[handle_key]
                    stream.codec_context.skip_frame='DEFAULT' if priority>=3 else 'NONKEY'
                    origin=container.start_time or 0
                    self.metrics['batches']+=1
                    container.seek(int((job[2]+origin/1e6)/stream.time_base),stream=stream,backward=True)
                    decoder=container.decode(stream)
                    frame=next(decoder,None)
                    if priority>=3:
                        while frame is not None and frame.pts is not None and float(frame.pts*frame.time_base)-origin/1e6 < job[2]-.001:
                            if self._cancelled(generation) or self.interacting or time.perf_counter()-self.view_changed<5:break
                            self.metrics['source_frames']+=1
                            frame=next(decoder,None)
                    if self._cancelled(generation):self.metrics['cancelled']+=1;continue
                    if priority>=3 and (self.interacting or time.perf_counter()-self.view_changed<5):continue
                    if frame is None:
                        with self.condition:self.failed.add(key)
                        continue
                    self.metrics['source_frames']+=1
                    from .video_decode_worker import display_bgra
                    w,h,pixels=display_bgra(frame,float(stream.sample_aspect_ratio or 1),(128,72))
                    image=QImage(pixels,w,h,w*4,QImage.Format_ARGB32).copy()
                    # Deliver before JPEG/disk work, independently for each clip.
                    self.metrics['decoded']+=1
                    if priority==3:self.metrics['refined']+=1;self.refined.add(key)
                    if priority==4:self.metrics['idle_generated']+=1
                    if priority<4:self._deliver(key,image,generation)
                    else:self.completed.add(key)
                    if len(self.trace)<4096:self.trace.append(dict(ms=round((time.perf_counter()-self.started)*1000,2),owner=owner,
                        requested_ms=job[2]*1000,pts_ms=round(float(frame.pts*frame.time_base)*1000-origin/1000),priority=priority,generation=generation))
                    if not self._cancelled(generation):
                        temporary=self.root/(key+'.part')
                        if image.save(str(temporary),'JPG',82):
                            temporary.replace(destination)
                            destination.with_suffix('.json').write_text(json.dumps({'exact':priority>=3,
                                'pts_ms':round(float(frame.pts*frame.time_base)*1000-origin/1000)}),encoding='utf8')
                except Exception as exc:
                    self.metrics['errors']+=1
                    with self.condition:self.failed.add(key)
                    if len(self.trace)<4096:self.trace.append(dict(error=str(exc),key=key,generation=generation))
        finally:
            for container,stream in containers.values():container.close()

    def paint(self,painter,block,source,left,right,source_in,source_out):
        painter.save();painter.setClipRect(block,Qt.ClipOperation.IntersectClip)
        for x,end,source_ms in filmstrip_tiles(left,right,block.left(),block.right(),source_in,source_out,block.height()):
            pixmap=self.get(source,source_ms)
            cell=QRectF(x,block.top(),max(1,end-x),block.height())
            if pixmap is not None:painter.drawPixmap(cell.toRect(),pixmap,pixmap.rect())
            else:
                painter.fillRect(cell,QColor(255,255,255,12))
                painter.setPen(QPen(QColor(235,241,242,55),1))
                center=cell.center();painter.drawRect(QRectF(center.x()-7,center.y()-5,14,10))
            painter.setPen(QPen(QColor(0,0,0,55),1));painter.drawLine(round(end),round(block.top()),round(end),round(block.bottom()))
        painter.restore()
