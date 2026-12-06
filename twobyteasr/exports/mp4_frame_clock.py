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
    """One video track, constant sample duration and a gapless presentation grid."""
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
                if struct.unpack('>I',file.read(4))[0]!=1 or version not in (0,1):
                    return False
                span=20 if version else 12
                entry=file.read(span)
                if len(entry)!=span or entry[-4:]!=struct.pack('>hh',1,0):
                    return False
            mdhd,_ = one(mdia,b'mdhd')
            file.seek(mdhd)
            version=file.read(1)
            file.seek(mdhd+(20 if version==b'\x01' else 12))
            timescale, = struct.unpack('>I',file.read(4))
            stbl = one(one(mdia,b'minf'),b'stbl')
            begin,end = one(stbl,b'stts')
            if end-begin!=16:
                return False
            file.seek(begin+4)
            entries,count,delta=struct.unpack('>III',file.read(12))
            if entries!=1 or count!=frames or delta*rate!=timescale:
                return False
            ctts = children(stbl,b'ctts')
            if not ctts:
                return True
            # An average frame rate cannot distinguish duplicate/hollow PTS.
            # Composition offset runs only translate contiguous DTS intervals.
            (begin,end), = ctts
            file.seek(begin)
            signed = file.read(4)[0] == 1
            runs, = struct.unpack('>I',file.read(4))
            if runs>100000 or 8+runs*8!=end-begin:
                return False
            spans=[]
            index=0
            for length,offset in struct.iter_unpack('>Ii' if signed else '>II',file.read(runs*8)):
                if not length or offset % delta:
                    return False
                first=index+offset//delta
                spans.append((first,first+length))
                index+=length
            spans.sort()
            return index==frames and all(a[1]==b[0] for a,b in zip(spans,spans[1:]))
    except (OSError,ValueError,struct.error,IndexError,ZeroDivisionError):
        return False
