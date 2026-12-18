"""Check MP4 sample timing without reading compressed picture payloads."""
import struct


def _boxes(file, start, end):
    while start + 8 <= end:
        file.seek(start)
        size, kind = struct.unpack('>I4s', file.read(8))
        header = 8
        if size == 1:
            size, = struct.unpack('>Q', file.read(8))
            header = 16
        elif size == 0:
            size = end-start
        if size < header or start+size > end:
            raise ValueError('invalid box bounds')
        yield kind,start+header,start+size
        start += size


def regular_video_samples(path, byte_size, rate, frames):
    """Strict grid for effect routes which do not resample timestamps."""
    return sample_grid(path, byte_size, rate, frames) is not None


def sample_grid(path, byte_size, rate, frames, *, recording=False):
    """Return sorted presentation ticks relative to the first displayed sample.

    Validate table bounds and total run lengths before expanding. Bound working
    memory by samples (over 18 hours at 60 Hz), independently of B-frame runs.
    """
    import numpy as np
    if not rate or not 0 < frames <= min(byte_size, 4_000_000):
        return None
    try:
        with open(path,'rb') as file:
            def children(parent, kind):
                return [(a,b) for tag,a,b in _boxes(file,*parent) if tag==kind]
            def one(parent,kind):
                item, = children(parent,kind)
                return item
            moov = one((0,byte_size), b'moov')
            video = []
            for track in children(moov,b'trak'):
                mdia = one(track,b'mdia')
                file.seek(one(mdia,b'hdlr')[0]+8)
                if file.read(4)==b'vide':
                    video.append((track,mdia))
            (track,mdia), = video
            for edts in children(track,b'edts'):
                elst,_=one(edts,b'elst')
                file.seek(elst)
                version=file.read(4)[0]
                edits, = struct.unpack('>I',file.read(4))
                if edits not in ((1,2) if recording else (1,)) or version not in (0,1):
                    return None
                for i in range(edits):
                    fmt = '>Qqhh' if version else '>Iihh'
                    _, media, speed, frac = struct.unpack(fmt,file.read(struct.calcsize(fmt)))
                    if (speed,frac) != (1,0) or (media != -1 if i+1 < edits else media < 0):
                        return None
            mdhd,_ = one(mdia,b'mdhd')
            file.seek(mdhd)
            version=file.read(1)
            file.seek(mdhd+(20 if version==b'\x01' else 12))
            timescale, = struct.unpack('>I',file.read(4))
            stbl = one(one(mdia,b'minf'),b'stbl')
            def expand(box, composition=False):
                begin,end = box
                file.seek(begin)
                version, runs = struct.unpack('>II', file.read(8))
                if (version not in ((0, 1<<24) if composition else (0,)) or
                        not 0 < runs <= frames or end-begin != 8+8*runs):
                    raise ValueError('invalid timing table')
                data = np.frombuffer(file.read(8*runs), dtype='>u4').reshape(runs,2)
                lengths = data[:,0].astype(np.int64)
                if lengths.sum() != frames or not lengths.all():
                    raise ValueError('invalid sample count')
                values = data[:,1].view('>i4') if version else data[:,1]
                if not composition and not values.all():
                    raise ValueError('invalid duration')
                return np.repeat(values.astype(np.int64), lengths)

            if not timescale:
                return None
            duration = expand(one(stbl,b'stts'))
            if not recording and (duration.min()!=duration.max() or int(duration[0])*rate!=timescale):
                return None
            pts = duration.cumsum() - duration
            ctts = children(stbl,b'ctts')
            if ctts:
                table, = ctts
                pts += expand(table, True)
                pts.sort()
            pts -= pts[0]
            gaps = np.diff(pts)
            if not recording:
                if np.any(gaps != duration[0]):
                    return None
            else:
                # Real gaps and duplicate PTS are not encoder rounding noise.
                period = timescale / float(rate)
                if np.any(gaps < period*.5) or np.any(gaps > period*1.5):
                    return None
            pts.flags.writeable = False
            return timescale, pts
    except (OSError,ValueError,struct.error,IndexError,ZeroDivisionError,OverflowError):
        return None
