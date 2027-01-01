"""Private libavcodec follower. Only received project demands advance video.

stdin: latest JSON demand; stdout: length-prefixed JSON + owned BGRA bytes.
Each direction has one replaceable slot. Native decode-ahead is bounded to
16 frames; conversion happens only for the newest frame at/before demand.
No Qt, audio endpoint, project state, or independent playback clock lives here.
"""
from __future__ import annotations

import json
import math
import os
import struct
import sys
import threading
import time
from collections import deque

_conversion = threading.local()


def decode_skipping_damaged(container, stream, rejected):
    """Decode like the FFmpeg CLI and mpv: drop a packet the decoder rejects.

    Recorded VODs can hold a few damaged packets; container.decode() stops at
    the first one (2026-10-23 user report: one bad packet failed an export).
    With frame threads the error surfaces on a later send, whose packet was
    still accepted, so only the damaged packet's own picture is lost. Each
    rejection appends the reporting packet's PTS to ``rejected``.
    """
    import av
    for packet in container.demux(stream):
        try:
            frames = packet.decode()
        except av.error.InvalidDataError:
            rejected.append(packet.pts)
            continue
        yield from frames


def open_decoder(path, backend='auto'):
    """Probe one real frame before committing to hardware; retain CPU fallback.

    CUDA surfaces stay on the device until display_bgra selects a visible frame.
    Unsupported codecs/adapters fail here rather than freezing the follower.
    """
    import av
    from av.codec.hwaccel import HWAccel
    errors=[]
    modes=['cuda','cpu'] if backend=='auto' and sys.platform=='win32' else [backend if backend!='auto' else 'cpu']
    preview=str(path).lower().endswith(('.preview.mkv','.preview.ffconcat'))
    if preview:
        # Never silently soft-decode a green preview. Probe on this device first.
        modes={'win32':['cuda','d3d11va'],'darwin':['videotoolbox']}.get(sys.platform,['cuda','vaapi'])
    elif modes[-1]!='cpu':modes.append('cpu')
    for mode in modes:
        container=None
        try:
            kwargs={} if mode=='cpu' else dict(hwaccel=HWAccel(mode,allow_software_fallback=False,is_hw_owned=True))
            container=av.open(path,timeout=(4.,4.),**kwargs)
            stream=container.streams.video[0]
            stream.codec_context.thread_count=8 if mode=='cpu' else 1
            stream.codec_context.thread_type='FRAME' if mode=='cpu' else 'SLICE'
            # Hardware stays strict so an unsupported surface falls back to CPU
            # at once instead of scanning the whole file for a decodable frame.
            first=next(decode_skipping_damaged(container,stream,[]) if mode=='cpu' else container.decode(stream))
            # Epoch initialization seeks again; this only checks the actual
            # codec/device and its transfer path, including unsupported formats.
            if preview and first.format.name not in ('cuda','d3d11','vaapi','videotoolbox_vld'):
                raise ValueError('未取得硬件视频帧')
            display_bgra(first,float(stream.sample_aspect_ratio or 1),(128,72),
                         src_colorspace='ITU709' if preview else None,src_color_range='MPEG' if preview else None)
            return container,stream,dict(backend={'cpu':'libavcodec-process','cuda':'nvdec-process'}.get(mode,mode+'-process'),
                hardware_frame_format=first.format.name,hardware_fallback='; '.join(errors))
        except Exception as exc:
            if container is not None:container.close()
            errors.append(f'{mode}: {type(exc).__name__}: {exc}')
    raise RuntimeError('; '.join(errors))


def next_publication_deadline(previous, now, interval=1/60):
    """Advance the existing conversion budget without accumulating wake latency.

    This never selects source time: demand/PTS still do that. A late worker
    skips missed deadlines instead of queueing catch-up conversions.
    """
    import math
    if previous <= 0:
        return now + interval
    return previous + max(1, math.floor((now-previous)/interval)+1)*interval


def source_frame_identity(frame):
    """Keep the decoded integer PTS and its exact clock before output retiming."""
    if frame.pts is None or frame.time_base is None:
        raise ValueError('decoded frame has no timestamp')
    return int(frame.pts), frame.time_base


def without_alpha(frame):
    """The pixel format cannot hold transparency (no need to look at the pixels)."""
    return not frame.format.has_palette and not any(part.is_alpha for part in frame.format.components)


def source_pts_ms(frame, container_start_us=0):
    return round(_presentation_ms(frame, container_start_us))


def _within_cut(request, target_ms):
    # Extrapolation can run beyond an authored cut while the GUI is busy.
    # The PTS search is monotone for this epoch. A later pause cannot restore
    # a discarded last frame. Clip the demand before dequeuing any samples.
    end = request.get('source_out_ms')
    # The last legal VFR or NTSC picture can be shorter than one ms.
    return min(target_ms, math.nextafter(end, -math.inf)) if end is not None and end > 0 else target_ms


def _presentation_ms(frame, container_start_us=0):
    """Keep sub-ms PTS until selection. Rounding first can show a future frame."""
    if frame.pts is None or frame.time_base is None:
        raise ValueError('decoded frame has no timestamp')
    # Only the container timeline origin is removed. stream.start_time is
    # diagnostic information, not an extra offset to add to ClipTimeMapper.
    return float(frame.pts * frame.time_base * 1000) - container_start_us / 1000


def sdr_matrix(tag, source_height):
    """AVColorSpace value for source YUV. Preserve declared matrices; infer only unspecified."""
    return (1 if source_height >= 720 else 5) if tag == 2 else tag


EXACT = 0x42002     # SWS_BILINEAR | SWS_FULL_CHR_H_INT | SWS_ACCURATE_RND; only both of the last two leave the fast path


def exact(frame):
    """The ``reformat`` options every picture shown or painted is converted with.

    swscale's fast path rounds down: each pass costs about one luma level and a second pass costs another. It also
    reads a film without a colour tag as BT.601 whatever its size."""
    untagged = frame.colorspace == 2 and not frame.format.is_rgb
    return dict(interpolation=EXACT, **(dict(src_colorspace='ITU709' if sdr_matrix(2, frame.height) == 1 else 'ITU601') if untagged else {}))


def display_matrix(frame):
    """The frame's DISPLAYMATRIX as nine integers, or None, read without tying the frame into a reference cycle.

    PyAV 17 caches ``frame.side_data`` on the frame and the cached container points back at the frame, so a frame
    read that way is freed only by the cycle collector: the follower decoder held up to 146 shown 4K pictures and
    grew from 0.4 to 2.3 GB while a 4K60 layer played (2026-12-14). A container made here is not cached, and the
    frame goes as soon as its last user drops it.
    """
    from av.sidedata.sidedata import SideDataContainer
    matrix = SideDataContainer(frame).get('DISPLAYMATRIX')
    return struct.unpack('=9i', bytes(matrix)) if matrix is not None else None


def display_bgra(frame, sar, max_size, *, costs=None, copy=True,
                 src_colorspace=None, src_color_range=None):
    """``copy=False`` may return a memoryview of the converted plane (in-process use)."""
    return _display_bgra(frame, sar, max_size, costs=costs, copy=copy,
                         src_colorspace=src_colorspace, src_color_range=src_color_range)


def _display_bgra(frame, sar, max_size, *, costs=None, copy=True,
                  src_colorspace=None, src_color_range=None):
    """Apply container display geometry after bounded conversion, like autorotate.

    Ordinary landscape frames keep the zero-array fast path. DISPLAYMATRIX also
    carries reflections, which cannot be reconstructed from frame.rotation.
    """
    values = display_matrix(frame)
    a, b, c, d = ([values[i] / 65536 for i in (0, 1, 3, 4)]
                  if values else (1., 0., 0., 1.))
    source_width = max(2, round(frame.width * sar))
    display_width = abs(a)*source_width + abs(c)*frame.height
    display_height = abs(b)*source_width + abs(d)*frame.height
    if callable(max_size):
        # Callers that paint the frame smaller choose the box from its display size.
        max_size = max_size(max(2, display_width), max(2, display_height))
    factor = min(1., max_size[0]/max(2, display_width), max_size[1]/max(2, display_height))
    width, height = max(2, round(source_width*factor)), max(2, round(frame.height*factor))
    # VideoFrame.reformat creates a per-frame SwsContext. Its default thread
    # count is the entire machine, causing repeated thread creation and long
    # spikes. Reuse one context per decoder thread with a bounded worker count.
    if not hasattr(_conversion,'reformatter'):
        from av.video.reformatter import VideoReformatter
        _conversion.reformatter=VideoReformatter()
        _conversion.packer=VideoReformatter()
    options = dict(exact(frame), src_color_range=src_color_range, threads=2)
    if src_colorspace is not None:
        options['src_colorspace'] = src_colorspace
    reformat_started = time.perf_counter()
    if frame.format.is_rgb or not without_alpha(frame) or width * height >= frame.width * frame.height:
        converted = _conversion.reformatter.reformat(frame, width=width, height=height, format='bgra', **options)
    else:       # the same bytes by way of planar RGB, which swscale writes with SIMD: half the time for a smaller picture
        planar = _conversion.reformatter.reformat(frame, width=width, height=height, format='gbrp', **options)
        converted = _conversion.packer.reformat(planar, format='bgra', threads=2)
    reformatted = time.perf_counter()
    plane = converted.planes[0]
    # Arbitrary viewport widths often have a padded libav stride. Calling
    # to_ndarray here lazily loads NumPy/OpenBLAS in the frozen child and can
    # block its first frame beyond the heartbeat deadline. Pack rows directly.
    view = memoryview(plane)
    unrotated = values is None or (a, b, c, d) == (1., 0., 0., 1.)
    if not copy and unrotated and plane.line_size == width*4:
        # The view keeps the converted frame alive; each reformat allocates anew.
        packed = view
    else:
        packed = (bytes(view) if plane.line_size == width*4 else
                  b''.join(view[y*plane.line_size:y*plane.line_size+width*4] for y in range(height)))
    if costs is not None:
        costs.update(input_pixels=[frame.width, frame.height], input_format=frame.format.name,
            raster_pixels=[width, height], pixel_bytes=len(packed),
            reformat_ms=(reformatted-reformat_started)*1000,
            pack_copy_ms=(time.perf_counter()-reformatted)*1000,
            reformat_scope='device download, scaling and BGRA conversion combined by PyAV',
            gpu_download_ms=None, gpu_download_status='not_separately_exposed',
            rotation_copy_ms=0.)
    if (a, b, c, d) == (1., 0., 0., 1.):
        return width, height, packed
    rotation_started = time.perf_counter()
    from PIL import Image
    # Only move pixels: channel names do not matter, the byte order stays BGRA.
    image = Image.frombytes('RGBA', (width, height), packed)
    rounded = tuple(round(x) for x in (a, b, c, d))
    orthogonal = all(abs(x-y)<.0001 for x,y in zip((a,b,c,d),rounded))
    if orthogonal and b == c == 0 and abs(a) == abs(d) == 1:
        if a < 0: image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if d < 0: image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    elif orthogonal and a == d == 0 and abs(b) == abs(c) == 1:
        image = image.transpose(Image.Transpose.TRANSPOSE)
        if c < 0: image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if b < 0: image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    else:
        corners = [(a*x+c*y,b*x+d*y) for x,y in ((0,0),(width,0),(0,height),(width,height))]
        low_x,low_y = min(x for x,y in corners),min(y for x,y in corners)
        size = (max(2,round(max(x for x,y in corners)-low_x)),
                max(2,round(max(y for x,y in corners)-low_y)))
        determinant = a*d-b*c
        if abs(determinant)<1e-10:raise ValueError('singular video display matrix')
        ia,ic,ib,id_ = d/determinant,-c/determinant,-b/determinant,a/determinant
        image = image.transform(size, Image.Transform.AFFINE,
            (ia,ic,ia*low_x+ic*low_y,ib,id_,ib*low_x+id_*low_y),
            resample=Image.Resampling.BICUBIC)
    packed = image.tobytes()
    if costs is not None:
        costs.update(raster_pixels=[image.width, image.height], pixel_bytes=len(packed),
                     rotation_copy_ms=(time.perf_counter()-rotation_started)*1000)
    return image.width, image.height, packed


def main():
    if "--rolling-revisions-v1" in getattr(sys, "argv", ())[1:]:
        from .rolling_transport import main as rolling_main
        return rolling_main()
    import av
    import ctypes
    multimedia = ctypes.WinDLL('winmm') if sys.platform == 'win32' else None
    if multimedia: multimedia.timeBeginPeriod(1)
    demand_condition = threading.Condition()
    output_condition = threading.Condition()
    ring = None
    stride = 0
    free_slots = deque((0, 1))
    if '--pixel-ring' in sys.argv:
        from multiprocessing.shared_memory import SharedMemory
        pos = sys.argv.index('--pixel-ring')
        ring = SharedMemory(name=sys.argv[pos+1])
        stride = int(sys.argv[pos+2])
        if stride <= 0 or stride*2 > ring.size:
            raise ValueError('invalid shared pixel capacity')
        slot_count=min(3,ring.size//stride)
        free_slots=deque(range(slot_count))
    latest = [None]
    outgoing = [None]
    closed = threading.Event()
    stats = dict(backend='libavcodec-process', decoded=0, converted=0, skipped=0,
                 replaced=0, seeks=0, opens=0, state='IDLE', queue_frames=0,
                 decode_ms=0., convert_ms=0., write_ms=0., error='')

    def reader():
        try:
            for line in sys.stdin.buffer:
                value = json.loads(line)
                if 'release_slot' in value:
                    with output_condition:
                        slot = value['release_slot']
                        if ring is not None and 0<=slot<slot_count and slot not in free_slots:
                            free_slots.append(slot)
                            output_condition.notify_all()
                    continue
                with demand_condition:
                    latest[0] = value
                    demand_condition.notify_all()
        finally:
            closed.set()
            with demand_condition: demand_condition.notify_all()
            with output_condition: output_condition.notify_all()

    def publish(header, pixels=b''):
        with output_condition:
            if outgoing[0] is not None:
                # A blocked pipe can keep the last paused raster pending.
                # Heartbeats must not discard it: unchanged PTS is never
                # converted again until another demand arrives.
                if header.get('heartbeat') and outgoing[0][1]:
                    return
                stats['replaced'] += 1
            outgoing[0] = ({**header, 'stats':dict(stats), 'pixel_bytes':len(pixels)}, pixels)
            output_condition.notify()

    def writer():
        try:
            while not closed.is_set():
                with output_condition:
                    output_condition.wait_for(lambda: outgoing[0] is not None or closed.is_set())
                    item, outgoing[0] = outgoing[0], None
                if item is None: continue
                header, pixels = item
                start = time.perf_counter()
                header['write_started_at'] = start
                if ring is not None and pixels and len(pixels) <= stride:
                    with output_condition:
                        output_condition.wait_for(lambda: free_slots or closed.is_set())
                        if closed.is_set():
                            return
                        slot = free_slots.popleft()
                    ring.buf[slot*stride:slot*stride+len(pixels)] = pixels
                    header['pixel_slot'] = slot
                    pixels = b''
                encoded = json.dumps(header, separators=(',', ':')).encode('utf8')
                sys.stdout.buffer.write(struct.pack('!I', len(encoded)))
                sys.stdout.buffer.write(encoded)
                if pixels: sys.stdout.buffer.write(pixels)
                sys.stdout.buffer.flush()
                stats['write_ms'] = (time.perf_counter()-start)*1000
        except (BrokenPipeError, OSError):
            closed.set()

    threading.Thread(target=reader, daemon=True, name='video-demands').start()
    writing = threading.Thread(target=writer, daemon=True, name='video-latest-frame')
    writing.start()
    container = stream = decoder = None
    path = ''
    epoch = -1
    frames = deque()
    head = -1
    published_pts = -1
    next_publish = last_heartbeat = 0.
    failed_epoch = None
    coded = None
    previous_transport = None
    gif = None
    gif_path = ''
    gif_epoch = None
    gif_published = None
    # GIFs and pictures: frames from the shared cache, not from a video decoder.
    from twobyteasr.media.animated_gif import is_frame_image
    try:
        while not closed.is_set():
            with demand_condition:
                request = latest[0]
                if not request or request.get('cancel') or request['epoch'] == failed_epoch:
                    if request and request.get('cancel') and container is not None:
                        # A canceled follower must release its native decode
                        # surfaces/context, even while its bounded process is
                        # retained for reuse. Keeping CUDA frames pinned while
                        # mpv owns both lanes wastes the previous backend.
                        frames.clear();candidates=[];frame=None
                        decoder=stream=None
                        container.close();container=None;path=''
                        stats.update(state='IDLE',queue_frames=0,
                                     decoder_releases=stats.get('decoder_releases',0)+1)
                    if request and time.perf_counter()-last_heartbeat > .5:
                        publish(dict(epoch=request['epoch'], heartbeat=True))
                        last_heartbeat = time.perf_counter()
                    demand_condition.wait(.05)
                    continue
            try:
                transport = (bool(request['paused']), float(request['rate']))
                if transport != previous_transport:
                    # A paused raster or another rate must not choose the
                    # phase of the next continuous conversion budget. Rebase
                    # at its first eligible source frame; preserve decoder,
                    # source PTS, epoch and the existing PlaybackClock demand.
                    next_publish = 0.
                    previous_transport = transport
                    stats['publication_transport_resets'] = stats.get('publication_transport_resets', 0) + 1
                if is_frame_image(request['path']):
                    from twobyteasr.media.animated_gif import GifFrames
                    if (gif is None or gif_path != request['path']
                            or (gif_epoch != request['epoch'] and not gif.current())):
                        if gif is not None: gif.close()
                        if container is not None: container.close(); container = None
                        def preparing():
                            nonlocal last_heartbeat
                            if time.perf_counter()-last_heartbeat > .5:
                                publish(dict(epoch=request['epoch'], heartbeat=True))
                                last_heartbeat = time.perf_counter()
                            return closed.is_set()
                        gif = GifFrames(request['path'], cancelled=preparing)
                        gif_path = request['path']
                        gif_published = None
                        stats.update(backend='gif-indexed-rgba', opens=stats['opens']+1)
                    gif_epoch = request['epoch']
                    target_ms = request['source_ms']
                    if not request['paused'] and request.get('clock_observed_at'):
                        target_ms += max(0, min(.5, time.perf_counter()-request['clock_observed_at']))*1000*request['rate']
                    target_ms = _within_cut(request, target_ms)
                    pixels, pts, end, index = gif.frame_at(target_ms, request.get('max_size'))
                    key = (request['epoch'], request['generation'], pts, pixels[:2])
                    if key != gif_published:
                        now = time.perf_counter()
                        width, height, bgra = pixels
                        publish(dict(epoch=request['epoch'], generation=request['generation'], path=request['path'],
                            requested_ms=target_ms, pts_ms=pts, frame_end_ms=end, raw_pts=pts, raw_dts=None,
                            time_base='1/1000', width=width, height=height, decoded_at=now,
                            codec_decoded_at=now, published_at=now), bgra)
                        gif_published = key
                        stats.update(state='READY', decoded=gif.loads, cache_bytes=gif.cached_bytes)
                    if time.perf_counter()-last_heartbeat > .5:
                        publish(dict(epoch=request['epoch'], heartbeat=True))
                        last_heartbeat = time.perf_counter()
                    with demand_condition:
                        demand_condition.wait(.008 if not request['paused'] else .04)
                    continue
                if gif is not None:
                    gif.close(); gif = None; gif_path = ''
                new_epoch = epoch != request['epoch']
                if path != request['path'] or container is None:
                    if container is not None: container.close()
                    start = time.perf_counter()
                    container,stream,backend_stats=open_decoder(request['path'],os.environ.get('TWOBYTEASR_VIDEO_DECODE_BACKEND','auto'))
                    coded = None
                    stats.update(backend_stats)
                    path = request['path']
                    stats.update(opens=stats['opens']+1, open_ms=(time.perf_counter()-start)*1000,
                        stream_start_time=stream.start_time, time_base=str(stream.time_base),
                        container_start_us=container.start_time or 0, codec=stream.codec_context.name)
                    new_epoch = True
                origin = container.start_time or 0
                if new_epoch:
                    epoch = request['epoch']
                    start = time.perf_counter()
                    # Seek on the integer interior edge, then select at full
                    # precision. Seeking an exact out-keyframe loses preroll.
                    anchor = int(_within_cut(request, request['source_ms']))
                    target = max(0, int((anchor/1000 + origin/1e6)/stream.time_base))
                    container.seek(target, stream=stream, backward=True, any_frame=False)
                    decoder = iter(container.decode(stream))
                    frames.clear()
                    head = published_pts = -1
                    next_publish = 0.
                    stats.update(seeks=stats['seeks']+1, seek_ms=(time.perf_counter()-start)*1000,
                                 eof=False, error='', state='PREROLL')
                target_ms = request['source_ms']
                target_computed_at = None
                if not request['paused'] and request.get('clock_observed_at'):
                    # Extrapolate the received PlaybackClock anchor, never a
                    # separate playback clock. Cover a bounded GUI cue swap
                    # while audio/native V1 keep running; explicit pause/seek
                    # arrives on the control channel and cancels this anchor.
                    target_computed_at = time.perf_counter()
                    age=max(0,min(.5,target_computed_at-request['clock_observed_at']))
                    target_ms+=age*1000*request['rate']
                target_ms = _within_cut(request, target_ms)
                # Retain one latest past frame plus a bounded native lookahead.
                while len(frames) > 1 and frames[1][0] <= target_ms:
                    frames.popleft()
                    stats['skipped'] += 1
                ahead_ms = 20 if request['paused'] else 60*request['rate']
                if head < target_ms + ahead_ms and len(frames) < 16 and not stats.get('eof'):
                    started = time.perf_counter()
                    try: frame = next(decoder)
                    except StopIteration:
                        stats.update(eof=True, state='EOF')
                        continue
                    stats['decode_ms'] = (time.perf_counter()-started)*1000
                    stats['last_decoded_at'] = time.perf_counter()
                    pts = _presentation_ms(frame, origin)
                    stats['decoded'] += 1
                    stats['raw_pts'] = frame.pts
                    stats['raw_dts'] = frame.dts
                    if head < 0:
                        stats.update(first_decoded_pts_ms=round(pts), first_decoded_raw_pts=frame.pts,
                                     first_decoded_dts=frame.dts, first_decoded_at=time.perf_counter())
                    head = pts
                    if frames and pts <= target_ms:
                        while frames and frames[-1][0] <= target_ms:
                            frames.pop()
                            stats['skipped'] += 1
                    frames.append((pts, frame, stats['last_decoded_at']))
                    stats['queue_frames'] = len(frames)
                    # Decode through preroll without converting or publishing
                    # its old frames; demand may change at every packet.
                    if pts < target_ms: continue
                now = time.perf_counter()
                candidates = [item for item in frames if item[0] <= target_ms]
                # A stream can begin a fraction of a frame after container zero.
                # Show its true first image, without claiming a fabricated PTS=0.
                planes_requested = bool(request.get('render_planes'))
                first = False
                if not candidates and frames and (target_ms == 0 or planes_requested and (
                        target_ms <= .54 or frames[0][1].pts == stream.start_time)):
                    candidates = [frames[0]]
                    first = True
                if candidates and (candidates[-1][0], request.get("max_size"), planes_requested) != published_pts and (
                        request['paused'] or now >= next_publish):
                    pts, frame, codec_decoded_at = candidates[-1]
                    sar = float(stream.sample_aspect_ratio or 1)
                    started = time.perf_counter()
                    costs = {}
                    preview=str(request['path']).lower().endswith(('.preview.mkv','.preview.ffconcat'))
                    width, height, pixels = display_bgra(frame, sar, request.get('max_size') or (frame.width, frame.height), costs=costs,
                        src_colorspace='ITU709' if preview else None,src_color_range='MPEG' if preview else None)
                    converted_at = time.perf_counter()
                    stats.update(converted=stats['converted']+1, convert_ms=(converted_at-started)*1000,
                                 pixel_costs=costs,
                                 queue_frames=len(frames), state='READY')
                    due_before = next_publish
                    due_after = (now+1/60 if request['paused'] else
                                 next_publication_deadline(due_before,now))
                    render = {}
                    if planes_requested:
                        stop = next((item[0] for item in frames if item[0] > pts), None)
                        if stop is None and getattr(frame, 'duration', 0) and frame.time_base:
                            stop = pts + float(frame.duration * frame.time_base * 1000)
                        render['render_info'] = dict(pts=pts, end=stop, first=first,
                                                     matrix=sdr_matrix(frame.colorspace, frame.height),
                                                     full=frame.color_range == 2)
                        if (not preview and (width, height) == (frame.width, frame.height)
                                and width*height*6 <= 64*1024*1024):
                            from twobyteasr.playback.unified_planes import location, stream_metadata, pack
                            try:
                                if coded is None:
                                    coded = stream_metadata(path)
                                phase = location(coded)
                                if phase not in ('left', 'center', 'topleft') or not coded:
                                    raise ValueError('unknown chroma location')
                                raw = pack(frame, sar, coded=coded.get('pix_fmt'))
                                if raw is not None:
                                    pixels += raw.pixels
                                    render['render_info']['layout'] = raw.layout
                                    render['render_info']['chroma_location'] = phase
                            except (ValueError, OSError, RuntimeError) as error:
                                # An optional download must never take the fallback image with it.
                                render['render_info']['plane_error'] = str(error)[:200]
                    publish(dict(epoch=epoch, generation=request['generation'], path=path,
                        **render,
                        requested_ms=target_ms, pts_ms=round(pts), raw_pts=frame.pts, raw_dts=frame.dts,
                        time_base=str(frame.time_base), width=width, height=height, opaque=without_alpha(frame),
                        decoded_at=now, codec_decoded_at=codec_decoded_at,
                        published_at=time.perf_counter(),
                        costs={**costs, 'convert_started_at': started, 'converted_at': converted_at,
                               'selection': dict(source_anchor_ms=request['source_ms'],
                                   clock_observed_at=request.get('clock_observed_at'),
                                   target_computed_at=target_computed_at, target_ms=target_ms,
                                   selection_checked_at=now, selected_pts_ms=pts,
                                   next_candidate_pts_ms=next((item[0] for item in frames if item[0]>pts),None),
                                   budget_due_before=due_before, budget_due_after=due_after,
                                   paused=bool(request['paused']), rate=request['rate'])}
                              if request.get('capture_pixel_costs') else None), pixels)
                    published_pts = (pts, request.get("max_size"), planes_requested)
                    next_publish = due_after
                elif now-last_heartbeat > .5:
                    publish(dict(epoch=epoch, heartbeat=True))
                    last_heartbeat = now
                with demand_condition:
                    # Fill the bounded native lookahead without sleeping per
                    # source frame (4x needs 240 source frames per wall second).
                    # Old frames are discarded before GPU download/BGRA work.
                    if head < target_ms+ahead_ms and len(frames)<16 and not stats.get('eof'):
                        continue
                    if latest[0] is request:
                        demand_condition.wait(max(.001,min(.01,next_publish-time.perf_counter())))
            except Exception as exc:
                failed_epoch = request['epoch']
                stats.update(error=f'{type(exc).__name__}: {exc}', state='FAILED', failures=1)
                publish(dict(epoch=failed_epoch, heartbeat=True))
                print(stats['error'], file=sys.stderr, flush=True)
    finally:
        closed.set()
        with output_condition:
            output_condition.notify_all()
        writing.join(0.5)
        if ring is not None and not writing.is_alive():
            ring.close()
        if gif is not None: gif.close()
        if container is not None: container.close()
        if multimedia: multimedia.timeEndPeriod(1)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
