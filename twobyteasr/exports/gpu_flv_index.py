"""Create a job-private MP4 index for a millisecond-quantized CFR FLV stream."""
from fractions import Fraction

from .native_frame_windows import NativeRouteUnavailable


def index_video(source, target, rate, cancelled):
    import av
    rate=Fraction(str(rate)).limit_denominator(100100)
    tick=1/rate
    try:
        with av.open(str(source),timeout=5) as decoder, av.open(str(target),'w') as output:
            if not decoder.streams.video:
                raise NativeRouteUnavailable('FLV has no video stream')
            stream=decoder.streams.video[0]
            if stream.codec_context.name not in ('h264','hevc') or not stream.time_base:
                raise NativeRouteUnavailable('unsupported FLV video stream')
            origin=(stream.start_time or 0)*stream.time_base
            delay=origin-Fraction(decoder.start_time or 0,1_000_000)
            if delay<0: raise NativeRouteUnavailable('negative FLV video lead')
            writer=output.add_stream_from_template(stream)
            writer.time_base=tick
            seen=bytearray()
            previous=None
            for packet in decoder.demux(stream):
                if cancelled and cancelled():
                    raise InterruptedError('已取消 FLV 索引')
                if not packet.size:
                    continue
                if packet.pts is None or packet.dts is None:
                    raise NativeRouteUnavailable('FLV packet has no presentation or decode clock')
                pts=packet.pts*packet.time_base-origin
                dts=packet.dts*packet.time_base-origin
                p,d=round(pts*rate),round(dts*rate)
                if (p<0 or abs(pts-p*tick)>Fraction(1,1000)
                        or abs(dts-d*tick)>Fraction(1,1000) or (previous is not None and d!=previous+1)
                        or p>len(seen)+256):
                    raise NativeRouteUnavailable('FLV timestamps do not follow the CFR lattice')
                if p>=len(seen):
                    seen.extend(bytes(p+1-len(seen)))
                if seen[p]:
                    raise NativeRouteUnavailable('FLV has duplicate presentation samples')
                seen[p]=1
                previous=d
                packet.stream=writer
                packet.time_base=tick
                packet.pts,packet.dts,packet.duration=p,d,1
                output.mux(packet)
            if not seen or not all(seen):
                raise NativeRouteUnavailable('FLV has missing presentation samples')
    except (av.FFmpegError,ValueError,OverflowError) as exc:
        raise NativeRouteUnavailable('FLV compressed stream could not be indexed') from exc
    return len(seen),delay


def sources_to_index(job, graph):
    if (not job.settings.encoder.endswith('_nvenc') or job.export_context.get('effects_prepared')
            or job.export_context.get('native_windows_disabled') or '_gpu_input_indexes' in job.export_context
            or job.export_context.get('decode_backend')=='software'):
        return ()
    from pathlib import Path
    used={c['asset_id'] for t in graph['video_tracks'] for c in t['clips']}
    return sorted({Path(a['canonical_source']).resolve() for a in graph['media_pool']
                  if a['asset_id'] in used and Path(a['canonical_source']).suffix.lower()=='.flv'})


def prepare_indexes(paths, folder, rate, cancelled):
    from pathlib import Path
    from time import perf_counter
    from .export_run_log import note_export
    indexes={}
    for i,path in enumerate(paths):
        if not path.is_file():
            continue
        dest=Path(folder)/f'video-{i}.mp4'
        before=path.stat()
        started=perf_counter()
        try:
            frames,delay=index_video(path,dest,rate,cancelled)
        except NativeRouteUnavailable as error:
            note_export('gpu_index_fallback',dict(reason=str(error)))
            continue
        after=path.stat()
        if (after.st_size,after.st_mtime_ns)!=(before.st_size,before.st_mtime_ns):
            raise RuntimeError('建立索引期间源媒体已改变')
        indexes[str(path)]=dict(path=str(dest),delay=delay,identity=(before.st_size,before.st_mtime_ns))
        note_export('gpu_flv_index',dict(frames=frames,seconds=perf_counter()-started,video_delay=str(delay),
                                         method='compressed packet copy on verified CFR grid'))
    return indexes
