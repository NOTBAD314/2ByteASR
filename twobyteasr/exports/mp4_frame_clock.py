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
    return _grid(path, byte_size, rate, frames, recording=recording)


def playback_grid(path):
    """Presentation times of one ordinary MP4/MOV video. No payload scan.

    Qt's frame.endTime can contain the nominal interval even for a VFR
    hold. The next presentation, not the packet's nominal duration, ends
    that exposure. Reject ambiguous edit lists and multiple video tracks.
    This does not relax either of the export regularity checks.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return None
    return _grid(path, size, None, None, recording=False, playback=True)


def _grid(path, byte_size, rate, frames, *, recording, playback=False):
    import numpy as np
    if not playback and (not rate or not 0 < frames <= min(byte_size, 4_000_000)):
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
            first_edit = edit_length = None
            for edts in children(track,b'edts'):
                elst,_=one(edts,b'elst')
                file.seek(elst)
                version=file.read(4)[0]
                edits, = struct.unpack('>I',file.read(4))
                if edits not in ((1,2) if recording else (1,)) or version not in (0,1):
                    return None
                for i in range(edits):
                    fmt = '>Qqhh' if version else '>Iihh'
                    length, media, speed, frac = struct.unpack(fmt,file.read(struct.calcsize(fmt)))
                    if (speed,frac) != (1,0) or (media != -1 if i+1 < edits else media < 0):
                        return None
                    if playback:
                        if first_edit is not None:
                            return None
                        first_edit, edit_length = media, length
            mdhd,_ = one(mdia,b'mdhd')
            file.seek(mdhd)
            version=file.read(1)
            file.seek(mdhd+(20 if version==b'\x01' else 12))
            timescale, = struct.unpack('>I',file.read(4))
            stbl = one(one(mdia,b'minf'),b'stbl')
            if playback:
                start,end = one(stbl,b'stsz')
                if end-start < 12:
                    return None
                file.seek(start+4)
                width,frames = struct.unpack('>II',file.read(8))
                if (not 0 < frames <= min(byte_size, 4_000_000)
                        or end-start != 12 + (0 if width else frames*4)):
                    return None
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
            if not (recording or playback) and (duration.min()!=duration.max() or int(duration[0])*rate!=timescale):
                return None
            pts = duration.cumsum() - duration
            ctts = children(stbl,b'ctts')
            if ctts:
                table, = ctts
                pts += expand(table, True)
                pts.sort()
            if playback and int(pts[0]) != (first_edit or 0):
                return None
            pts -= pts[0]
            gaps = np.diff(pts)
            if playback:
                # A millisecond seek cannot distinguish closer samples.
                if np.any(gaps < (timescale+999)//1000):
                    return None
                end = int(duration.sum())
                if not len(pts) or pts[-1] >= end:
                    return None
                if edit_length is not None:
                    # A non-destructive tail edit leaves unused pictures in
                    # stts. Its length is expressed on the *movie* clock.
                    head,tail = one(moov,b'mvhd')
                    file.seek(head)
                    version = file.read(1)
                    if version not in (b'\x00', b'\x01'):
                        return None
                    at = head + (20 if version == b'\x01' else 12)
                    if at+4 > tail:
                        return None
                    file.seek(at)
                    movie_scale, = struct.unpack('>I',file.read(4))
                    if not movie_scale or not edit_length:
                        return None
                    span = edit_length * timescale
                    if span > end*movie_scale + timescale:
                        return None
                    if span < end*movie_scale:
                        # The edit can end between media ticks. VFR with
                        # reordered pictures may have a longer decode table
                        # than the movie (e.g. 49/60 s vs 784/1000 s).
                        # Keep only starts strictly before the rational end.
                        from math import gcd
                        bound = (span + movie_scale - 1) // movie_scale
                        pts = pts[:pts.searchsorted(bound)]
                        common = gcd(span, movie_scale)
                        factor = movie_scale // common
                        end = span // common
                        if end > np.iinfo(np.int64).max:
                            return None
                        if factor > 1:
                            pts = pts * factor
                            timescale *= factor
                if not len(pts) or end - int(pts[-1]) < (timescale+999)//1000:
                    return None
                timing = np.append(pts, end)
                timing.flags.writeable = False
                return timescale, timing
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
