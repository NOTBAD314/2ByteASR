"""In-process checks of seekable MP4/MOV exports with ordinary A/V streams."""
from fractions import Fraction
import time


def _checked_index(mux, byte_size, cancelled, audio_clocks=None):
    """Validate decode order per stream and the disjoint on-disk sample extents."""
    import heapq
    from .export_validation import _check_cancelled
    streams=list(mux.streams)
    if any(not s.frames or len(s.index_entries)!=s.frames for s in streams):
        return None
    video_index=mux.streams.video[0].index if mux.streams.video else None
    # Pack dense all-intra clocks rather than allocating millions of Python ints.
    from array import array
    total = sum(s.frames for s in streams)
    keys = array('q') if total > 100_000 else []
    def ranges(stream):
        last_stamp=None
        clock = None
        if audio_clocks is not None and stream.type == 'audio':
            codec = stream.codec_context
            # Fixed-size AAC packets carry a known number of samples. An edit
            # list or a forged duration cannot fill a hole between timestamps.
            if (codec.codec.canonical_name == 'aac' and codec.frame_size and codec.sample_rate
                    and stream.time_base * codec.sample_rate == 1):
                from .audio_validation import Coverage
                clock = audio_clocks[stream.index] = Coverage(codec.sample_rate, stream.time_base)
        for i,entry in enumerate(stream.index_entries):
            if i%1024==0:
                _check_cancelled(cancelled)
            pos,size,stamp=entry.pos,entry.size,entry.timestamp
            if (pos<0 or size<=0 or pos+size>byte_size or stamp is None or stamp<=-(1<<62)
                    or (last_stamp is not None and stamp<=last_stamp)):
                raise RuntimeError('导出成片检查失败：数据包越界、截断或解码时间戳无序')
            last_stamp=stamp
            if clock is not None:
                clock.add(stamp, codec.frame_size)
            if stream.index==video_index and entry.is_keyframe:
                keys.append(stamp)
            yield pos,pos+size
    # Normal MP4 interleaves tracks in media order. Keep only one extent per
    # track in memory. Legal edit layouts with backward offsets get a sorted pass.
    last_end=0
    for start,end in heapq.merge(*(ranges(stream) for stream in streams)):
        if start<last_end:
            if total > 250_000:
                raise RuntimeError('导出成片检查失败：大文件样本偏移无序，无法安全验证')
            del keys[:]
            ordered=sorted(extent for stream in streams for extent in ranges(stream))
            if any(a[1]>b[0] for a,b in zip(ordered,ordered[1:])):
                raise RuntimeError('导出成片检查失败：样本表中的数据包重叠')
            break
        last_end=end
    return keys,sum(s.frames for s in streams)


def read_metadata(path, *, segment=False, sample_index=False, opened=None, resources=None, cancelled=None):
    if path.suffix.lower() not in {'.mp4', '.mov'}:
        return None
    import os
    if os.name=='nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.resolve().anchor)!=3:
            return None
    try:
        import av
    except ImportError:
        return None
    try:
        from contextlib import nullcontext
        context = nullcontext(opened) if opened is not None else av.open(str(path),timeout=15)
        if resources is not None:
            context = nullcontext(resources.enter_context(context))
        with context as mux:
            if not mux.duration or not mux.streams or any(s.type not in {'video','audio'} for s in mux.streams):
                return None
            byte_size = path.stat().st_size
            rows = []
            keys,count=[],0
            audio_clocks = {}
            if sample_index:
                checked=_checked_index(mux,byte_size,cancelled,audio_clocks)
                if checked is None:return None
                keys,count=checked
            for stream in mux.streams:
                codec = stream.codec_context
                entries = stream.index_entries
                if len(entries) and entries[-1].pos+entries[-1].size > byte_size:
                    raise RuntimeError('导出成片检查失败：末尾数据包已截断')
                if not stream.duration or not stream.time_base or not codec.is_decoder:
                    return None
                row = dict(index=stream.index, codec_type=stream.type,
                           codec_name=codec.codec.canonical_name,     # av1, as ffprobe says; not the decoder, libdav1d
                           start_time=(str(float(stream.start_time * stream.time_base))
                                       if stream.start_time is not None else None),
                           duration=str(float(stream.duration * stream.time_base)), time_base=str(stream.time_base),
                           bit_rate=str(codec.bit_rate or 0), tags=dict(stream.metadata))
                if stream.type == 'video':
                    if segment:
                        import hashlib
                        if not codec.extradata or not stream.frames:
                            return None
                        row.update(profile=codec.profile,sample_aspect_ratio=str(stream.sample_aspect_ratio),
                                   parameters=hashlib.sha256(codec.extradata).hexdigest())
                    row.update(width=codec.width, height=codec.height, pix_fmt=codec.format.name,
                               avg_frame_rate=str(stream.average_rate or 0))
                if stream.type == 'audio':
                    row['sample_rate'] = codec.sample_rate
                if stream.frames:
                    row['nb_frames'] = str(stream.frames)
                rows.append(row)
            return dict(_sample_keys=keys,_sample_mux=mux if resources is not None else None,
                        _audio_clocks=audio_clocks,
                        indexed_packets=count,metadata_backend='pyav', streams=rows, format=dict(filename=str(path), format_name=mux.format.name,
                        start_time=str((mux.start_time or 0)/av.time_base),
                        duration=str(mux.duration/av.time_base), bit_rate=str(mux.bit_rate),
                        size=str(path.stat().st_size), tags=dict(mux.metadata)))
    except (ValueError, OSError, AttributeError):
        return None


def _sample_threads(distance,limit):
    return min(limit,max(1,int(distance)//10))


def _planned_interval(stream, start, end, audio_ranges):
    if audio_ranges is not None and stream.index in audio_ranges:
        low, high = audio_ranges[stream.index]
        return max(start, low), min(end, high)
    return start, end


def decode_sample(path, window, cancelled, *, max_threads=8, opened=None, strict_rate=None, audio_ranges=None):
    import av
    from .export_validation import _check_cancelled
    start, end = (Fraction(str(t)) for t in window)
    if strict_rate:
        from math import ceil
        first, stop = ceil(start * strict_rate), ceil(end * strict_rate)
    deadline = time.monotonic() + 30
    try:
        from contextlib import nullcontext
        with (nullcontext(opened) if opened is not None else av.open(str(path), timeout=30)) as mux:
            origin = Fraction(mux.start_time or 0, av.time_base)
            video = mux.streams.video[0]
            counts = {}
            video_packets = 0
            first_video = None
            for stream in (video, *mux.streams.audio):
                _check_cancelled(cancelled)
                low, high = _planned_interval(stream, start, end, audio_ranges)
                if high <= low:
                    continue
                codec = stream.codec_context
                if not codec.is_open:
                    codec.options = {'err_detect': 'explode'}
                    codec.thread_count = 1
                target = (origin+low)/stream.time_base
                seek_at = int(target)
                if stream.type=='video' and not strict_rate:
                    # Prefer an independently decodable picture in the requested window.
                    # The demuxer may land earlier; frame PTS still determines success.
                    entries = stream.index_entries
                    lo,hi = 0,len(entries)
                    limit = (origin+end)/stream.time_base
                    while lo<hi:
                        mid=(lo+hi)//2
                        if entries[mid].timestamp < target:
                            lo=mid+1
                        else:
                            hi=mid
                    first_entry = lo
                    while lo<len(entries) and entries[lo].timestamp<limit:
                        if entries[lo].is_keyframe:
                            seek_at=entries[lo].timestamp
                            break
                        lo+=1
                    if seek_at == int(target):
                        key = min(first_entry,len(entries)-1)
                        while key>=0 and (entries[key].timestamp>target or not entries[key].is_keyframe):
                            key -= 1
                            if first_entry-key>250:
                                break
                        distance = first_entry-key
                        if distance>8 and not codec.is_open:
                            codec.thread_count = _sample_threads(distance,max_threads)
                            codec.thread_type = 'FRAME'
                mux.seek(seek_at,stream=stream,backward=True)
                frames = 0
                # Decode all packets at and after the first target presentation
                # timestamp, even when a reordered B-frame has a smaller DTS.
                preroll = stream.type=='video' and start>0 and not strict_rate
                if preroll:
                    codec.skip_frame='NONREF'
                past_end = False
                for packet in mux.demux(stream):
                    _check_cancelled(cancelled)
                    if time.monotonic() > deadline:
                        raise RuntimeError('导出成片检查超时')
                    if stream.type=='video' and packet.size:
                        video_packets += 1
                    if packet.is_corrupt:
                        raise RuntimeError('导出成片检查遇到损坏的数据包')
                    if preroll and (packet.pts is None or packet.pts >= target):
                        preroll = False
                        codec.skip_frame = 'DEFAULT'
                    for frame in packet.decode():
                        if frame.is_corrupt or frame.pts is None:
                            raise RuntimeError('导出成片检查遇到损坏的帧或时间戳')
                        stamp = frame.pts * frame.time_base - origin
                        if stamp >= high:
                            past_end = True
                            break
                        if stream.type=='audio':
                            frames += stamp+Fraction(frame.samples,frame.sample_rate)>low
                        else:
                            if stamp >= start:
                                if strict_rate and stamp * strict_rate != first + frames:
                                    raise RuntimeError('智能渲染边界存在缺帧、重复帧或错误的显示时间')
                                frames += 1
                                if first_video is None:
                                    first_video = float(stamp)
                    enough = frames >= stop-first if strict_rate and stream.type == 'video' else frames
                    if enough or past_end or (packet.dts is not None and packet.dts*stream.time_base-origin >= end and stream.type=='audio'):
                        break
                if strict_rate and stream.type == 'video' and frames != stop - first:
                    raise RuntimeError('智能渲染边界视频帧不完整')
                counts[stream.index] = frames
                if stream.type == 'audio' and not frames:
                    raise RuntimeError('导出成片检查区间缺少可解码的音频')
            if not counts[video.index]:
                raise RuntimeError('导出成片检查区间没有可解码的视频帧')
            return dict(start_seconds=float(start), end_seconds=float(end), decoded_video_frames=counts[video.index],
                        first_video_seconds=first_video,video_packets_read=video_packets)
    except av.FFmpegError as error:
        raise RuntimeError('导出成片解码检查失败') from error

def decode_sample_batch(path, windows, cancelled, max_threads, *, strict_rate=None, audio_ranges=None):
    """Each worker owns one demuxer and checks the same video and audio intervals."""
    import av
    with av.open(str(path),timeout=30) as mux:
        video = mux.streams.video[0]
        video.codec_context.options = {'err_detect':'explode'}
        video.codec_context.thread_count = min(max_threads,4)
        video.codec_context.thread_type = 'FRAME'
        video.codec_context.open()
        return [decode_sample(path, window, cancelled, max_threads=max_threads, opened=mux,
                              strict_rate=strict_rate, audio_ranges=audio_ranges) for window in windows]


def decode_indexed_anchors(mux, keys, windows, pool, cancelled, audio_ranges=None):
    """Inspect each covering random-access point once. Keep packet DTS and frame PTS distinct."""
    from bisect import bisect_right
    from .export_validation import _check_cancelled
    import av
    video=mux.streams.video[0]
    origin=Fraction(mux.start_time or 0,av.time_base)
    codec_name=video.codec_context.name
    extradata=video.codec_context.extradata
    time_base=video.time_base
    reordered=bool(video.codec_context.has_b_frames)

    def decode(packets):
        codec=av.CodecContext.create(codec_name,'r')
        codec.extradata=extradata
        codec.thread_count=1
        codec.options={'err_detect':'explode'}
        frames=[]
        for packet in packets:
            _check_cancelled(cancelled)
            frames.extend(codec.decode(packet))
        frames.extend(codec.decode(None))
        if not frames or not frames[0].key_frame or len(frames)<min(2,len(packets)):
            raise RuntimeError('导出成片检查失败：关键帧或后续帧不可解码')
        if any(f.is_corrupt or f.pts is None for f in frames):
            raise RuntimeError('导出成片检查遇到损坏的视频帧或时间戳')
        return [float(f.pts*time_base-origin) for f in frames[:2]]

    def read_anchor(key):
        # The MP4 index uses DTS. With B frames a backward seek at the
        # exact DTS can land a whole GOP early. Ask for the next access
        # point instead, accepting only the original indexed DTS below.
        forward = reordered and key > 0
        if forward:
            try:
                mux.seek(key, stream=video, backward=False)
            except av.FFmpegError:
                return None
        else:
            mux.seek(key, stream=video, backward=True)
        packets=[]
        for packet in mux.demux(video):
            _check_cancelled(cancelled)
            if not packet.size:
                continue
            if packet.is_corrupt:
                raise RuntimeError('导出成片检查遇到损坏的视频包')
            if not packets and (not packet.is_keyframe or packet.dts!=key or packet.pts is None):
                return None
            packets.append(packet)
            if len(packets)>=(6 if reordered else 2):
                break
        if forward and not packets:
            return None  # no forward match: run the ordinary window decoder
        return packets

    pending={}
    groups={}
    try:
        first_pts={}
        for window in windows:
            tick=(origin+Fraction(str(window[0])))/time_base
            i=max(0,bisect_right(keys,tick)-1)
            while True:
                key=keys[i]
                if key not in pending:
                    packets=read_anchor(key)
                    if packets is None:
                        for future in pending.values():
                            future.result()
                        return None  # Nontrivial movie edits retain ordinary interval decoding.
                    if not packets:
                        raise RuntimeError('导出成片检查缺少索引对应的关键帧')
                    first_pts[key]=packets[0].pts
                    pending[key]=pool.submit(decode,packets)
                if first_pts[key]<=tick or not i:
                    break
                i-=1
            groups.setdefault(key,[]).append(window)
        anchors={key:f.result() for key,f in pending.items()}
        result=[]
        for key,targets in groups.items():
            for a,b in targets:
                result.append(dict(start_seconds=a,end_seconds=b,anchor_dts=key,
                    first_video_seconds=anchors[key][0],sampled_video_seconds=anchors[key],
                    decoded_video_frames=len(anchors[key])))
        for audio in mux.streams.audio:
            codec=audio.codec_context
            codec.options={'err_detect':'explode'}
            codec.thread_count=1
            for a,b in windows:
                _check_cancelled(cancelled)
                lo, hi = _planned_interval(audio, Fraction(str(a)), Fraction(str(b)), audio_ranges)
                if hi <= lo:
                    continue
                lo, hi = origin + lo, origin + hi
                mux.seek(int(lo/audio.time_base),stream=audio,backward=True)
                found=False
                for packet in mux.demux(audio):
                    _check_cancelled(cancelled)
                    if packet.is_corrupt:raise RuntimeError('导出成片检查遇到损坏的音频包')
                    for frame in packet.decode():
                        if frame.is_corrupt or frame.pts is None:raise RuntimeError('导出成片检查遇到损坏的音频帧')
                        stamp=frame.pts*frame.time_base
                        if stamp<hi and stamp+Fraction(frame.samples,frame.sample_rate)>lo:found=True
                    if found or packet.dts is not None and packet.dts*audio.time_base>=hi:break
                if not found:raise RuntimeError('导出成片检查区间缺少可解码的音频')
        return sorted(result,key=lambda r:r['start_seconds'])
    except av.FFmpegError as error:
        raise RuntimeError('导出成片解码检查失败') from error
