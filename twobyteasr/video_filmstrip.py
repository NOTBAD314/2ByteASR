"""Viewport-owned, one-second filmstrip cache. No decoding or disk I/O in paint."""
from collections import OrderedDict
import hashlib
import math
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject,QRectF,Qt,Signal,QTimer
from PySide6.QtGui import QImage,QPixmap,QColor,QPen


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
    _ready=Signal(str,object)

    def __init__(self,parent=None,*,cache_root=None,memory_bytes=32*1024*1024):
        super().__init__(parent)
        from .studio_project import studio_data_root
        self.root=Path(cache_root) if cache_root else studio_data_root()/'filmstrip-v1'
        self.limit=memory_bytes;self.bytes=0;self.memory=OrderedDict();self.identities={}
        self.condition=threading.Condition();self.wanted={};self.completed=set();self.failed=set()
        self.closed=False;self.paused=False;self.generation=0;self.view_key=None
        self.last_source=''
        self.metrics=dict(decoded=0,disk_hits=0,memory_hits=0,cancelled=0,batches=0,errors=0)
        self._ready.connect(self._accept)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(90)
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
        return f'{self.identity(source)}-{max(0,int(source_ms))//1000}-{width}-srgb1'

    def get(self,source,source_ms,width=128,*,request_missing=True):
        key=self.key(source,source_ms,128)
        image=self.memory.get(key)
        if image is not None:
            self.memory.move_to_end(key);self.metrics['memory_hits']+=1
        elif request_missing and not self.paused:
            # Visible drawn cells outrank background fill, including when a
            # zoomed-out view uses a sparser working set of source-second keys.
            with self.condition:
                if key not in self.wanted:
                    self.wanted[key]=(-1,source,max(0,int(source_ms))//1000,128)
                    self.condition.notify()
        return image

    def set_view(self,spans):
        # Stats are refreshed at most once a second, never ffprobe or decode.
        view_key=tuple((self.identity(path),int(a),int(b),priority) for path,a,b,priority in spans)
        if view_key==self.view_key:return
        wanted={}
        for source,a,b,priority in spans:
            identity=self.identity(source)
            # A fit-to-window hour must not decode the entire hour at startup.
            # Keep the one-second cache grid, retain previous dense entries,
            # and fill a bounded background working set; actual drawn cells
            # are requested at higher priority in get(). Zooming in restores
            # every-second generation without changing cache identities.
            stride=max(1,math.ceil((b-a)/1000/180))
            for second in range(max(0,int(a)//1000),max(0,math.ceil(b/1000)),stride):
                key=f'{identity}-{second}-128-srgb1'
                value=(priority,source,second,128)
                if key not in wanted or priority<wanted[key][0]:wanted[key]=value
        with self.condition:
            self.view_key=view_key;self.wanted=wanted;self.generation+=1
            self.failed.intersection_update(wanted)
            self.completed.intersection_update(self.memory)
            self.condition.notify_all()

    def set_paused(self,paused):
        with self.condition:
            self.paused=bool(paused);self.condition.notify_all()
        if not paused:self.updated.emit('resume')

    def _accept(self,key,image):
        if self.closed:return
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
        self._ready.emit(key,image)

    def _work(self):
        # Decode thread owns libavcodec + disk cache; one codec thread avoids
        # competing with playback and repeated ffmpeg processes per second.
        import ctypes,sys
        if sys.platform=='win32':
            kernel=ctypes.WinDLL('kernel32');kernel.GetCurrentThread.restype=ctypes.c_void_p
            kernel.SetThreadPriority.argtypes=[ctypes.c_void_p,ctypes.c_int]
            kernel.SetThreadPriority(kernel.GetCurrentThread(),0x10000)
        import av
        from PIL import Image
        self.root.mkdir(parents=True,exist_ok=True)
        while True:
            with self.condition:
                jobs=[(key,value) for key,value in self.wanted.items() if key not in self.completed and key not in self.failed]
                if self.closed:return
                if self.paused or not jobs:self.condition.wait(.1);continue
                jobs.sort(key=lambda item:item[1]);priority=jobs[0][1][0]
                sources=sorted({v[1] for k,v in jobs if v[0]==priority})
                next_source=next((source for source in sources if source>self.last_source),sources[0])
                first=next(v for k,v in jobs if v[0]==priority and v[1]==next_source)
                self.last_source=next_source;generation=self.generation
                batch=[(k,v) for k,v in jobs if v[0]==first[0] and v[1]==first[1] and first[2]<=v[2]<first[2]+8]
            pending=[]
            for key,value in batch:
                if self._cancelled(generation):break
                path=self.root/(key+'.jpg')
                if path.is_file():
                    image=QImage(str(path))
                    if not image.isNull():
                        self.metrics['disk_hits']+=1;self._deliver(key,image,generation);continue
                pending.append((key,value))
            if not pending:continue
            try:
                if self._cancelled(generation):continue
                self.metrics['batches']+=1
                with av.open(first[1],timeout=(3.,3.)) as container:
                    stream=container.streams.video[0];stream.codec_context.thread_count=1
                    origin=container.start_time or 0
                    container.seek(int((pending[0][1][2]+origin/1e6)/stream.time_base),stream=stream,backward=True)
                    index=0
                    for frame in container.decode(stream):
                        if self._cancelled(generation):self.metrics['cancelled']+=1;break
                        if frame.pts is None:continue
                        seconds=float(frame.pts*frame.time_base)-origin/1e6
                        if seconds+.001<pending[index][1][2]:continue
                        key,job=pending[index]
                        # Reuse display-matrix / SAR semantics with the preview decoder.
                        from .video_decode_worker import display_bgra
                        w,h,pixels=display_bgra(frame,float(stream.sample_aspect_ratio or 1),(128,72))
                        image=QImage(pixels,w,h,w*4,QImage.Format_ARGB32).copy()
                        destination=self.root/(key+'.jpg');temporary=self.root/(key+'.part')
                        rgb=Image.frombytes('RGBA',(w,h),pixels,'raw','BGRA').convert('RGB')
                        rgb.save(temporary,format='JPEG',quality=82);temporary.replace(destination)
                        self.metrics['decoded']+=1;self._deliver(key,image,generation)
                        index+=1
                        if index>=len(pending):break
                    else:
                        with self.condition:self.failed.update(key for key,value in pending[index:])
            except Exception:
                self.metrics['errors']+=1
                with self.condition:self.failed.update(key for key,value in pending)

    def paint(self,painter,block,source,left,right,source_in,source_out):
        painter.save();painter.setClipRect(block,Qt.ClipOperation.IntersectClip)
        for x,end,source_ms in filmstrip_tiles(left,right,block.left(),block.right(),source_in,source_out,block.height()):
            pixmap=self.get(source,source_ms)
            cell=QRectF(x,block.top(),max(1,end-x),block.height())
            if pixmap is not None:painter.drawPixmap(cell.toRect(),pixmap,pixmap.rect())
            painter.setPen(QPen(QColor(0,0,0,55),1));painter.drawLine(round(end),round(block.top()),round(end),round(block.bottom()))
        painter.restore()
