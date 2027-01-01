"""Plain captions laid on the picture inside the NVIDIA card, drawn once per distinct caption picture.

The usual route decodes every frame on the CPU and lets libass draw on it. Here
the card decodes, composites and encodes; the CPU only draws each distinct
caption picture once before the export starts.

How the result stays equal to libass on the CPU (measured 2026-12-09, see
docs/exec-plans/active/2026-12-09-export-gpu-captions.md):

- libass draws each picture twice, with the same ``ass`` filter as the usual
  route, on two flat YUV frames (dark and bright). From the two results every
  luma and chroma sample gives its own transmittance and colour: libass on the
  CPU is exactly ``picture * T + K`` per sample.
- ``overlay_cuda`` uses one alpha for luma and chroma and takes chroma's alpha
  from the top-left luma pixel, while libass on 4:2:0 uses the 2x2 average. So
  the picture is first enlarged twice with nearest neighbour; there every
  chroma sample sits on one original luma pixel. After the overlay a bilinear
  half-size step averages each 2x2 block: chroma gets the block average. Of
  the four copies of a luma pixel, the one chroma reads carries the block's
  real chroma alpha and the other three make up the luma.
- ``overlay_cuda`` copies its main frame into a frame of the pool's padded size
  (1080 rows -> 1088) and everything after it, the encoder included, takes
  that size. The picture is therefore padded to that size first; the encoder
  codes it and ``h264_metadata`` / ``hevc_metadata`` crop the padding in the
  bitstream, the way every 1080p H.264 stream is coded anyway.

Measured on 600 frames: luma differs by at most 2 levels; chroma by up to 23
on a handful of samples per frame (overlapping partial outline and shadow);
PSNR 79.8 dB. Any doubt (more distinct pictures than MAX_STATES, a caption
rectangle over half the frame, a missing filter, an encoder whose bitstream
cannot be cropped, a failed start) keeps or restores the usual route.
"""
from contextlib import closing
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import math
import os
import subprocess
import threading
import time

import numpy as np

from .export_acceleration import card_route_rests, note_card_failure

SWITCH = 'TWOBYTEASR_CAPTION_LAYERS'     # 0 / 1 overrides the default for a measurement
DEFAULT_ENABLED = True
MAX_STATES = 1500
ALIGN = 32                               # the CUDA scaler's and padder's pool alignment
BACKGROUNDS = ((16, 16, 16), (235, 240, 240))
CROP_FILTERS = {'h264_nvenc': 'h264_metadata', 'hevc_nvenc': 'hevc_metadata'}
_MATRIX = {1: 'bt709', 5: 'bt470bg', 6: 'smpte170m', 9: 'bt2020nc'}
_failed = {}

INPUT = ['-init_hw_device', 'cuda=capgpu:0,primary_ctx=1', '-filter_hw_device', 'capgpu', '-hwaccel_device', 'capgpu',
         '-threads', '1', '-hwaccel', 'cuda', '-hwaccel_output_format', 'cuda']


def enabled(job):
    choice = job.export_context.get('caption_layers')
    if choice is None:
        value = os.environ.get(SWITCH, '').strip().lower()
        choice = DEFAULT_ENABLED if not value else value in ('1', 'true', 'on', 'yes')
    return bool(choice)


def _tools_present(binary, mtime_ns):
    try:
        return _read_tools(binary, mtime_ns)
    except (OSError, subprocess.SubprocessError):
        return False        # not remembered: only an answer is


@lru_cache(maxsize=8)
def _read_tools(binary, mtime_ns):
    from ..system.processes import run_hidden_subprocess
    names = set()
    for option in ('-filters', '-bsfs'):
        listing = run_hidden_subprocess([binary, '-hide_banner', option], purpose='caption layer filter check',
                                        capture_output=True, timeout=10).stdout.decode('utf8', 'replace')
        names |= {word for row in listing.splitlines() for word in row.split()[:2]}
    return {'overlay_cuda', 'scale_cuda', 'pad_cuda', 'hwupload', 'h264_metadata', 'hevc_metadata'} <= names


def remember_failure(ffmpeg):
    note_card_failure(_failed, ffmpeg)


def padded(size):
    return -(-int(size) // ALIGN) * ALIGN


def colour_tags(signature):
    """setparams text that gives synthetic frames the decoded picture's matrix and range."""
    colour_range, matrix = signature[0], signature[1]
    parts = []
    if matrix in _MATRIX:
        parts.append(f'colorspace={_MATRIX[matrix]}')
    if colour_range == 1:
        parts.append('range=tv')
    return f"setparams={':'.join(parts)}," if parts else ''


def _transmittance(dark, bright, low, high):
    t = np.clip((bright - dark) / float(high - low), 0, 1)
    return t, dark - low * t


def _chroma_alpha(ay, ac):
    """Alpha for the copy of each luma pixel that chroma reads, so each 2x2 block averages to ``ac``.

    The other three copies carry (4*ay - a)/3, which must stay inside [0, 1].
    """
    h, w = ay.shape
    # A 2x2 chroma block whose four luma alphas are all 0 or 1 is
    # already fixed: lo == hi at every pixel. Only redistribute coverage
    # in blocks containing a partially covered pixel. Keep the row-pair
    # reduction order of mean(axis=(1, 3)) and all six clipping passes.
    blocks = ay.reshape(h // 2, 2, w // 2, 2).transpose(0, 2, 1, 3).reshape(-1, 4)
    active = ((blocks > 0) & (blocks < 1)).any(axis=1)
    if not active.any():
        return ay

    def total(values):
        if w == 2:  # both reduced axes are contiguous in the original view
            return values.sum(axis=1, keepdims=True)
        return ((values[:, 0] + values[:, 1]) + (values[:, 2] + values[:, 3]))[:, None]

    y = blocks[active]
    target = ac.reshape(-1, 1)[active]
    lo = np.clip(4 * y - 3, 0, 1)
    hi = np.clip(4 * y, 0, 1)
    a = np.clip(y + (target - total(y) * .25), lo, hi)
    for _ in range(6):
        need = target - total(a) * .25
        room = np.where(need > 0, hi - a, a - lo)
        available = total(room)
        a = np.clip(a + np.where(available > 1e-9, need * 4 * room / np.maximum(available, 1e-9), 0), lo, hi)
    if np.shares_memory(blocks, ay):
        blocks = blocks.copy()
    blocks[active] = a
    return blocks.reshape(h // 2, w // 2, 2, 2).transpose(0, 2, 1, 3).reshape(h, w)


def layer_planes(dark, bright):
    """(y, u, v, a) uint8 planes of the double-size overlay from libass on the two backgrounds.

    ``dark`` and ``bright`` are (y, u, v) float arrays of the caption rectangle.
    """
    (yd, ud, vd), (yb, ub, vb) = dark, bright
    (ly, lu, lv), (hy, hu, hv) = BACKGROUNDS
    ty, ky = _transmittance(yd, yb, ly, hy)
    tu, ku = _transmittance(ud, ub, lu, hu)
    tv, kv = _transmittance(vd, vb, lv, hv)
    ay = 1 - ty
    ac = 1 - (tu + tv) / 2
    colour = np.where(ay > 1e-6, ky / np.maximum(ay, 1e-6), 0)
    reader = _chroma_alpha(ay, ac)
    h, w = ay.shape
    mean = reader.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    su = np.where(mean > 1e-6, ku / np.maximum(mean, 1e-6), 128)
    sv = np.where(mean > 1e-6, kv / np.maximum(mean, 1e-6), 128)
    up = lambda a: np.repeat(np.repeat(a, 2, 0), 2, 1)
    alpha = up(np.clip((4 * ay - reader) / 3, 0, 1))
    alpha[0::2, 0::2] = reader
    q = lambda a: np.clip(np.rint(a), 0, 255).astype(np.uint8)
    return q(up(colour)), q(up(su)), q(up(sv)), q(alpha * 255)


SILENT_SECONDS = 45.        # libass gives a picture in milliseconds; one that stays away this long will not come


def drawn_pictures(process, size, count, cancelled):
    """Yield ``count`` raw pictures of ``size`` bytes from a program of ours, and end it."""
    from .export_resources import stop_program
    asked, ended = [None], threading.Event()

    def watch():
        """A read cannot be interrupted, so its program is: when the export was cancelled, or when nothing comes."""
        while not ended.wait(.2):
            since = asked[0]
            if (cancelled and cancelled()) or (since is not None and time.monotonic() - since > SILENT_SECONDS):
                process.kill()
                return
    threading.Thread(target=watch, name='caption-layer-watch', daemon=True).start()
    try:
        for _ in range(count):
            asked[0] = time.monotonic()
            data = process.stdout.read(size)
            asked[0] = None             # between two reads it waits for us
            if cancelled and cancelled():
                raise InterruptedError('caption layers cancelled')
            if len(data) < size:
                raise OSError('libass stopped before every caption picture was drawn')
            yield data
    finally:
        ended.set()
        process.kill()
        process.stdout.close()
        stop_program(process, 10)


def _render(binary, ass_filter, start, rate, unique, width, height, box, folder, background, signature, cancelled):
    """Yield (y, u, v) float planes of the caption rectangle for each distinct frame, in order."""
    from ..system.processes import popen_hidden_subprocess
    from .native_frame_windows import _caption_clock
    from .gpu_caption_strip import any_of
    from itertools import groupby
    x, y, w, h = box
    lo = unique[0]
    ranges = []
    for _, group in groupby(enumerate(unique), key=lambda pair: pair[1] - pair[0]):
        run = [i - lo for _, i in group]
        ranges.append(f'between(n,{run[0]},{run[-1]})' if len(run) > 1 else f'eq(n,{run[0]})')
    ly, lu, lv = background
    graph = (f"{_caption_clock(start + lo / rate, rate)},select='{any_of(ranges)}',"
             f"scale={width}:{height}:flags=neighbor,setsar=1,format=yuv420p,lutyuv=y={ly}:u={lu}:v={lv},"
             f"{colour_tags(signature)}{ass_filter},crop={w}:{h}:{x}:{y}")
    script = Path(folder) / f'layers-{ly}.ffgraph'
    script.write_text(graph, encoding='utf-8', newline='\n')
    command = [str(binary), '-hide_banner', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
               f'color=black:s=16x16:r={rate},format=yuv420p', '-/filter:v', str(script),
               '-frames:v', str(len(unique)), '-fps_mode', 'passthrough', '-threads', '1',
               '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-']
    process = popen_hidden_subprocess(command, purpose='caption layer drawing', stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)
    with closing(drawn_pictures(process, w * h * 3 // 2, len(unique), cancelled)) as drawn:
        for data in drawn:
            flat = np.frombuffer(data, np.uint8).astype(np.float64)
            yield (flat[:w * h].reshape(h, w), flat[w * h:w * h * 5 // 4].reshape(h // 2, w // 2),
                   flat[w * h * 5 // 4:].reshape(h // 2, w // 2))


def build(binary, job, spec, ass_filter, folder, cancelled=None):
    """Draw the distinct caption pictures and write the overlay stream. Returns the plan or None."""
    import av
    from .gpu_caption_strip import rectangle
    from .gpu_caption_tiles import samples
    rate = Fraction(str(spec['fps'])).limit_denominator(100100)
    start = Fraction(str(job.start_seconds or 0))
    count = int(-(-Fraction(str(job.duration_seconds)) * rate // 1))
    width, height = spec['width'], spec['height']
    mapping = samples(job.ass_path, start, rate, count)
    unique = sorted({i for i in mapping if i is not None})
    if not unique or len(unique) > MAX_STATES:
        return None
    box = rectangle(binary, job.ass_path, ass_filter, start, rate, count, width, height)
    if not box:
        return None
    x, y, w, h = box
    path = Path(folder) / 'caption-layers.nut'
    signature = spec['color_signature']
    darks = _render(binary, ass_filter, start, rate, unique, width, height, box, folder, BACKGROUNDS[0], signature, cancelled)
    brights = _render(binary, ass_filter, start, rate, unique, width, height, box, folder, BACKGROUNDS[1], signature, cancelled)
    packets = {}
    # Both drawings end with this block. A cancelled one would otherwise run on for as long as the error is kept.
    with closing(darks), closing(brights), av.open(str(path), 'w', format='nut') as out:
        stream = out.add_stream('ffv1', rate=rate)
        stream.width, stream.height, stream.pix_fmt = 2 * w, 2 * h, 'yuva420p'
        stream.codec_context.time_base = 1 / rate
        stream.codec_context.gop_size = 1      # every picture decodes alone: they are shown out of order and repeated

        def encode(planes):
            frame = av.VideoFrame(2 * w, 2 * h, 'yuva420p')
            for array, plane in zip(planes, frame.planes):
                view = np.frombuffer(plane, np.uint8).reshape(plane.height, plane.line_size)
                view[:, :array.shape[1]] = array
            frame.pts = 0
            return [bytes(p) for p in stream.encode(frame)]

        empty = np.zeros((2 * h, 2 * w), np.uint8)
        packets[None] = encode((empty, np.full((h, w), 128, np.uint8), np.full((h, w), 128, np.uint8), empty))
        for index, dark, bright in zip(unique, darks, brights):
            packets[index] = encode(layer_planes(dark, bright))
        changes = [(f, value) for f, value in enumerate(mapping) if f == 0 or value != mapping[f - 1]]
        for frame_number, value in changes:
            if not packets[value]:
                raise OSError('caption layer encoder returned no picture')
            _mux(out, stream, packets[value][0], frame_number, rate)
    from ..system.cache_identity import digest_file
    return dict(path=str(path), sha256=digest_file(path), box=(x, y, w, h), rate=str(rate), frames=count,
                changes=[f for f, _ in changes], width=padded(width), height=padded(height), distinct=len(unique))


def _short_static_clip(job, spec):
    """Keep libass at delivery resolution for short 1080p60 H.264 windows."""
    if (job.settings.encoder != 'h264_nvenc' or not spec.get('regular')
            or (spec.get('width'), spec.get('height'), spec.get('fps')) != (1920, 1080, 60)
            or not 0 < (job.duration_seconds or 0) <= 16
            or any(job.export_context.get(key) is not None for key in ('caption_strip', 'caption_layers'))
            or SWITCH in os.environ or 'TWOBYTEASR_CAPTION_STRIP' in os.environ):
        return False
    # Animated samples own a different image at each instant. Leave their
    # scheduling, explicit overrides and any unrecognised clocks alone.
    import re
    body = Path(job.ass_path).read_text(encoding='utf-8-sig')
    if re.search(r'\\(?:t\(|fad[e]?\(|move\(|k[oft]?\d)|,(?:Banner|Scroll)\s*;', body, re.I):
        return False
    from .gpu_caption_tiles import samples
    count = math.ceil(Fraction(str(job.duration_seconds)) * 60)
    mapping = samples(job.ass_path, Fraction(str(job.start_seconds or 0)), Fraction(60), count)
    return any(x is not None for x in mapping) and len(set(mapping)) <= max(2, count // 4)



def planned(job, spec, ass_filter, folder, cancelled=None):
    """Decide once per export; every parallel part reads the same overlay stream. Never raises.

    The decision and, for the CPU route, the reason go to
    ``job.completion_metadata['caption_route']`` for the export page.
    """
    from .export_run_log import note_export
    from .native_frame_windows import NativeRouteUnavailable
    binary = Path(spec['device_key'][0])
    reason = code = ''
    try:
        if not enabled(job):
            reason, code = 'switched off', 'off'
        elif card_route_rests(_failed, binary):
            reason, code = 'a recent start of this route failed', 'recent_failure'
        elif job.settings.encoder not in CROP_FILTERS:
            reason, code = f'{job.settings.encoder} output cannot be cropped in the bitstream', 'encoder'
        elif not spec.get('regular') or spec['color_signature'][0] not in (0, 1):
            reason, code = 'irregular frame clock or full-range source', 'source'
        elif _short_static_clip(job, spec):
            spec['native_caption_colour'] = colour_tags(spec['color_signature'])
            reason, code = 'short static window at native resolution', 'short_native'
        elif not _tools_present(str(binary), binary.stat().st_mtime_ns):
            reason, code = 'this FFmpeg build has no CUDA overlay/pad filters or metadata bitstream filters', 'ffmpeg'
        else:
            began = time.perf_counter()
            plan = build(binary, job, spec, ass_filter, folder, cancelled)
            if plan:
                note_export('caption_layers', dict(plan, seconds=round(time.perf_counter() - began, 3), changes=len(plan['changes'])))
                job.completion_metadata['caption_route'] = dict(route='card')
                return plan
            reason, code = 'no usable caption rectangle (none shown, too many distinct pictures, or too large)', 'pictures'
    except InterruptedError:
        raise
    except NativeRouteUnavailable as error:
        reason, code = str(error), 'layout'
    except Exception as error:            # PyAV and FFmpeg raise their own types; the usual route stays available
        reason, code = f'{type(error).__name__}: {error}', 'error'
    note_export('caption_layers_skipped', dict(reason=reason))
    job.completion_metadata['caption_route'] = dict(route='cpu', reason=code)
    return None


def note_cpu_route(job, code):
    """Keep the first reason: planning itself records the more precise one."""
    job.completion_metadata.setdefault('caption_route', dict(route='cpu', reason=code))


def route_text(route):
    """One line for the export page: where the captions were drawn, and why not on the card."""
    from ..i18n import tr
    if not route:
        return None
    if route.get('route') == 'card' and route.get('static'):
        if route.get('qt_intervals'):
            return tr('字幕：静态图片在显卡上叠加（CUDA，{count} 路），局部画面变换保留原始绘制',
                      count=route['segments'])
        return tr('字幕：静态图片在显卡上叠加（CUDA，{count} 路）', count=route['segments'])
    if route.get('route') == 'card':
        return tr('字幕：在显卡上叠加')
    reason = {
        'memory': tr('显存或可用内存不足'),
        'disk': tr('临时磁盘空间不足'),
        'decoder_pool': tr('FFmpeg 显卡解码需要同时打开超过 16 段素材'),
        'stream': tr('无法验证素材视频流或首帧'),
        'dimensions': tr('素材尺寸或宽高比不匹配'),
        'rate': tr('素材帧率与输出帧率不同'),
        'vfr': tr('素材显示时间不连续或帧间隔变化过大'),
        'subframe': tr('切点附近找不到对应画面'),
        'range': tr('起点或时长超出素材范围'),
        'end': tr('片段末尾超出素材时长'),
        'surface': tr('画面尺寸超出显卡合成范围'),
        'mixed': tr('同时有普通和高级字幕'),
        'static_failed': tr('静态字幕显卡合成失败，已用原路线重试'),
        'short_native': tr('短片字幕按输出分辨率直接绘制'),
        'off': tr('显卡叠加已关闭'),
        'recent_failure': tr('显卡叠加连续两次没有成功，十分钟内先用 CPU'),
        'encoder': tr('所选编码器不支持在显卡上叠加'),
        'source': tr('素材帧率不固定或是全范围色彩'),
        'ffmpeg': tr('当前 FFmpeg 缺少显卡叠加需要的滤镜'),
        'pictures': tr('字幕画面变化太多或占画面太大'),
        'layout': tr('字幕格式需要逐帧绘制'),
        'error': tr('准备字幕图层时出错'),
        'mask': tr('工程有蒙版或前景遮挡'),
        'geometry': tr('工程有关键帧或画面变换'),
        'range_clock': tr('保留原有画面帧对齐'),
        'cut': tr('工程剪成了多段'),
        'static_cut': tr('片段有空隙、重叠或转场'),
        'start_failed': tr('显卡叠加没有启动成功，已改用 CPU 重新压制'),
    }.get(route.get('reason')) or tr('其他原因')
    return tr('字幕：CPU 绘制（{reason}）', reason=reason)


def _mux(out, stream, data, frame_number, rate):
    """One picture shown from ``frame_number`` on.

    The time stamp sits half a frame early, so the picture is picked for exactly
    that frame even after the container rounds it to its own time base.
    """
    import av
    packet = av.Packet(data)
    packet.stream = stream
    packet.time_base = 1 / (2 * rate)
    packet.pts = packet.dts = max(0, 2 * frame_number - 1)
    packet.is_keyframe = True
    out.mux(packet)


def segment_stream(plan, first, count, folder):
    """The overlay stream for project frames [first, first+count), its clock starting at 0."""
    import av
    from ..system.cache_identity import digest_file, checksum
    from .native_frame_windows import NativeRouteUnavailable
    whole = first == 0 and count >= plan['frames']
    # A whole-stream input can be wired by the command planner before its
    # producer starts. No derived file is looked up in that case.
    if whole and 'sha256' not in plan:
        return plan['path']
    try:
        master = digest_file(plan['path'])
    except OSError as exc:
        raise NativeRouteUnavailable('caption layer source is unavailable') from exc
    if master != plan.get('sha256', master):
        raise NativeRouteUnavailable('caption layer source changed')
    if whole:
        return plan['path']
    key = checksum([master, plan['rate'], first, count])
    target = Path(folder) / f'caption-layers-{key}.nut'
    receipt = target.with_suffix('.sha256')
    try:
        if receipt.read_text('ascii') == checksum([key, digest_file(target)]):
            return str(target)
    except (OSError, UnicodeError):
        pass
    rate = Fraction(plan['rate'])
    shown = []
    with av.open(plan['path']) as source:
        for packet in source.demux(source.streams.video[0]):
            if packet.pts is not None and packet.size:
                start = math.ceil(packet.pts * packet.time_base * rate)
                shown.append((start, bytes(packet)))
    held = [data for start, data in shown if start <= first][-1:]
    later = [(start - first, data) for start, data in shown if first < start < first + count]
    partial = target.with_name(f'{target.stem}.{os.getpid()}.{id(target)}.partial')
    with av.open(plan['path']) as source, av.open(str(partial), 'w', format='nut') as out:
        stream = out.add_stream_from_template(source.streams.video[0])
        for start, data in [(0, held[0])] + later if held else later:
            _mux(out, stream, data, start, rate)
    note = partial.with_suffix('.stamp')
    try:
        note.write_text(checksum([key, digest_file(partial)]), encoding='ascii')
        os.replace(partial, target)
        os.replace(note, receipt)
    finally:
        note.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    return str(target)


def chain(index, plan, frames, signature, clock, *, primary=None, overlay=None):
    """Filter text for one window: (filters, output chain). The output has the padded size.

    ``clock`` numbers the window's frames from 0, the overlay stream's clock.
    """
    x, y, w, h = plan['box']
    width, height = plan['width'], plan['height']
    tag = f'cl{index}'
    primary = primary or f'[{index}:v:0]'
    overlay = overlay or f'[{index+1}:v:0]'
    # overlay_cuda takes two pictures of one colour. A film without tags says so here as well, with the matrix its captions got.
    colour = colour_tags(signature)
    return [
        f'{primary}{colour}trim=end_frame={frames},{clock},scale_cuda=format=yuv420p,'
        f'pad_cuda=w={width}:h={height}:x=0:y=0,'
        f'scale_cuda=w={2 * width}:h={2 * height}:interp_algo=nearest:use_filters=0[{tag}big]',
        f'{overlay}{colour}hwupload[{tag}layer]',
    ], (f'[{tag}big][{tag}layer]overlay_cuda=x={2 * x}:y={2 * y}:eval=init,'
        # Padding changes SAR to keep DAR. After the bitstream crops off
        # those rows we must restore the original square-pixel geometry.
        f'scale_cuda=w={width}:h={height}:interp_algo=bilinear:use_filters=0,setsar=1')


def bitstream_filter(encoder, plan, width, height):
    right, bottom = plan['width'] - width, plan['height'] - height
    if not right and not bottom:
        return []
    parts = [f'crop_right={right}'] if right else []
    parts += [f'crop_bottom={bottom}'] if bottom else []
    return ['-bsf:v', f"{CROP_FILTERS[encoder]}={':'.join(parts)}"]
