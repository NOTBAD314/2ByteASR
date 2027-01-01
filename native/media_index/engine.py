"""Private stdio service. One serial decoder slot, no GPU or Studio imports."""
import base64
from collections import OrderedDict
from fractions import Fraction
import json
import math
import sys

from bridge import BLOCK, Client, Media
from source import Blocks


class Engine:
    def __init__(self, root, mb, **simulation):
        self.db = Client(root, mb)
        self.sources = OrderedDict()
        self.simulation = simulation
        self.video = None
        self.decoded = self.opens = self.seeks = 0

    def drop_video(self):
        if self.video:
            self.video[1].close()
            self.video = None

    def drop(self, path):
        media = self.sources.pop(path, None)
        if media:
            if self.video and self.video[0] is media:
                self.drop_video()
            media.blocks.close()

    def close(self):
        for path in list(self.sources):
            self.drop(path)
        self.db.close()

    def source(self, path):
        if path not in self.sources:
            layer = Blocks(path, **self.simulation)
            try:
                m = Media(self.db, path, blocks=layer)
                layer.check()
            except Exception:
                layer.close()
                raise
            self.sources[path] = m
            if len(self.sources)>4:
                self.drop(next(iter(self.sources)))
        self.sources.move_to_end(path)
        m = self.sources[path]
        m.check()
        m.blocks.check()
        return m

    def idle(self):
        # At most one 256 KiB block per idle tick. The parent suppresses
        # this command while playing, scrubbing or closing.
        for path,m in list(self.sources.items()):
            try:
                m.check()
            except OSError:
                self.drop(path)
                return path
        for m in reversed(self.sources.values()):
            if not m.blocks.verified:
                verified = m.blocks.advance()
                if verified:
                    m.check()
                    self.db.id = verified
                    saved = self.db.get("meta/session")
                    if saved and len(saved)==64:
                        m.id = saved.decode('ascii')
                    else:
                        self.db.put("meta/session", m.id.encode('ascii'))
                    self.db.id = m.id
                    self.db.put("meta", json.dumps(m.info).encode())
                return

    def wave(self, m, q):
        s = [x for x in m.info['streams'] if x['type']=='audio'][q['ordinal']]
        track = s['index']
        base = Fraction(s['time_base'])*1000
        origin = float((s['start_pts'] or 0)*base - Fraction(m.info['origin_us'],1000))
        length = math.ceil(s['duration_ticks']*base) if s['duration_ticks'] else math.ceil(
            (m.info['duration_us'] or q['end']*1000)/1000-origin)
        a = max(0,math.floor(q['start']-origin))
        b = min(86400000,length,math.ceil(q['end']-origin))
        if a>=b:
            return dict(start=origin,step=1,bins='',complete=True,origin=origin)
        first, last = a//BLOCK,(b-1)//BLOCK
        missing = self.db.call('missing',track=track,first=first,last=last)
        complete = True
        if missing<=last:
            finish = min(last+1,missing+2)
            made = list(m.audio(track, missing*BLOCK,finish*BLOCK))
            self.decoded += len(made)
            if finish<=last and len(made)==finish-missing:
                b = finish*BLOCK
                complete = False
        px = max(1,min(8192,round(q['pixels']*(b-a)/max(1,q['end']-q['start']))))
        def read():
            def channel(i):
                return self.db.call('view',track=track,channel=i,start=a,end=b,pixels=px)
            result=channel(0)
            if s['channels']>1:
                # Keep right-only and anti-phase transients visible. This is a
                # display envelope, not a replacement for the actual audio mix.
                import numpy as np
                fmt=np.dtype([('lo','<i2'),('hi','<i2'),('rms','<f4')])
                def bins(row):
                    return np.frombuffer(base64.b64decode(row['bins']),dtype=fmt)
                combined=bins(result).copy()
                for i in range(1,s['channels']):
                    other=bins(channel(i))
                    np.minimum(combined['lo'],other['lo'],out=combined['lo'])
                    for field in ('hi','rms'):
                        np.maximum(combined[field],other[field],out=combined[field])
                result['bins']=base64.b64encode(combined).decode('ascii')
            return result
        try:
            value = read()
        except OSError as exc:
            if 'corrupt block ' not in str(exc):
                raise
            block = int(str(exc).rsplit(' ',1)[1])
            list(m.audio(track,block*BLOCK,(block+1)*BLOCK,repair=True))
            value = read()
        value.update(start=value['start']+origin,complete=complete,origin=origin)
        return value

    def pictures(self,m,q):
        w,h = q['tile']
        if not (1<=w<=640 and 1<=h<=360):
            raise ValueError('tile')
        stream = next(x for x in m.info['streams'] if x['type']=='video')['index']
        key = f'thumb/{stream}/{w}/{h}/floor-v1'
        origin = m.info['origin_us']
        result = {}
        for t in sorted(set(q['times'][:8])):
            data = self.db.get(key,t)
            if data is None:
                if not self.video or self.video[0] is not m:
                    self.drop_video()
                    f = m.open()
                    s = f.streams[stream]
                    s.codec_context.thread_count = 2
                    self.video = [m,f,s,None,None,None]
                    self.opens += 1
                _,f,s,it,past,future = self.video
                target = Fraction(t*1000+origin,1000000)
                if it is None or past is None or not 0<=target-past.pts*past.time_base<=2:
                    page = m.packets(t,stream)
                    tick = math.floor(target/s.time_base)
                    anchor = self.db.get(f'gop/{stream}', t*1000, prev=True)
                    if page and anchor:
                        k = int.from_bytes(anchor,'little',signed=True)
                        if 0<=(tick-k)*s.time_base<=2:
                            tick = k
                    f.seek(tick,stream=s,backward=True)
                    self.seeks += 1
                    it,past,future = f.decode(s),None,None
                while True:
                    if future is None:
                        future = next(it,None)
                    if future is None:
                        break
                    if future.pts is None:
                        future = None
                        continue
                    if future.pts*future.time_base>target:
                        break
                    past,future = future,None
                frame = past if past is not None else future
                if frame is None:
                    raise ValueError('no picture')
                self.video[3:] = it,past,future
                data = frame.to_ndarray(width=w,height=h,format='rgb24').tobytes()
                m.check()
                self.db.put(key,data,t)
            result[t] = base64.b64encode(data).decode('ascii')
        return dict(images=result,opens=self.opens,seeks=self.seeks)

    def run(self,q):
        if q['op']=='idle':
            return dict(changed=self.idle())
        path = q['path']
        if q['op'] == 'verified_identity':
            # Never start another decode or trust the cache's private session ID.
            media = self.sources.get(path)
            if media is None or not media.blocks.verified:
                return {}
            media.check()
            media.blocks.check()
            return dict(digest=media.blocks.verified, info=media.info, stamp=media.blocks.token)
        try:
            m = self.source(path)
            if q['op']=='wave':
                result = self.wave(m,q)
            elif q['op']=='video':
                result = self.pictures(m,q)
            else:
                result = {}
            m.check()
            result.update(hint=m.blocks.hint, state='verified' if m.blocks.verified else 'private',
                          decoded=self.decoded, reads=m.blocks.reads, bytes=m.blocks.bytes)
            return result
        except Exception:
            self.drop(path)
            raise


if __name__=='__main__':
    # The first line is sent only after the parent assigned the Windows job.
    config = json.loads(sys.stdin.buffer.readline())
    engine = Engine(config['root'],config['mb'],delay=config.get('delay',0),rate=config.get('rate',0))
    try:
        for line in sys.stdin.buffer:
            try:
                ans = engine.run(json.loads(line))
            except Exception as error:
                ans = dict(error=str(error) or type(error).__name__)
            print(json.dumps(ans,separators=(',',':')),flush=True)
    finally:
        engine.close()
