"""Effect exports composited on the NVIDIA card with CUDA, where the Vulkan route cannot start.

Which projects: one clip filling a same-size canvas, with keyframed position,
scale, rotation and anchor, static object masks (replace colour, cover, grade)
and foreground masks over captions. Other projects keep the CPU route.

How a frame is made (all of it on the card; the CPU only plans):

1. PyAV decodes with NVDEC and keeps the frame in video memory.
2. ``cuda_effect_kernels.cu`` turns it into the same BGRA picture ``display_bgra``
   gives the CPU route (the conversion tables come from that PyAV converter),
   blends the masks like ``masked_picture``, places the picture like QPainter
   (``layer_geometry`` gives the matrix; Qt's 16.16 bilinear fetch and scan
   converter are copied), converts to Y'CbCr like the CPU route's FFmpeg, lays
   the captions libass drew (per sample ``picture * T + K``, from libass on two
   flat frames), applies the foreground guard and makes NV12.
3. PyAV's NVENC encodes the NV12 surface with the export's settings; the packets
   go to FFmpeg on stdin (NUT), which copies the video and mixes the audio.

Every doubt before the first frame returns None (CPU route). An error during the
export raises; ``studio_render`` then runs the same job on the CPU route.
"""
from contextlib import contextmanager
import ctypes
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
import math
import os
from pathlib import Path
import threading
import time
from uuid import uuid4

import numpy as np

SWITCH = 'TWOBYTEASR_CUDA_EFFECTS'          # 0 / 1 overrides the default for a measurement
RETRY_SECONDS = 600
CAPTION_BUDGET = 768 * 1024 ** 2            # caption pictures kept in video memory
MAX_STATES = 1500
MASK_USES = {'replace', 'cover', 'grade', 'foreground'}
CURVES = {'position_x', 'position_y', 'scale_x', 'scale_y', 'rotation', 'anchor_x', 'anchor_y'}
EFFECT_KEYS = {'video_keyframes', 'object_masks', 'blendMode', 'chromaKey', 'nestedSequence'}
KERNELS = ('nv12_to_bgra', 'blend_mask', 'shape_over', 'spans', 'composite', 'chroma_420')
_failed = {}


class Unsupported(Exception):
    """This project or machine stays on the CPU route; ``code`` names why."""
    def __init__(self, code, detail=''):
        super().__init__(detail or code)
        self.code = code


def enabled(job):
    choice = job.export_context.get('cuda_effects')
    if isinstance(choice, bool):
        return choice
    value = os.environ.get(SWITCH, '').strip().lower()
    return value not in ('0', 'off', 'false', 'no')


def remember_failure(ffmpeg):
    _failed[str(Path(ffmpeg).resolve())] = time.monotonic() + RETRY_SECONDS


# ------------------------------------------------------------------ eligibility
def eligible(job, graph, ffmpeg):
    """The plan for this export, or raises Unsupported."""
    from .export_filtergraph import _DEFAULTS
    from .native_frame_windows import _stream_shape, _transform
    if not enabled(job):
        raise Unsupported('off')
    if time.monotonic() < _failed.get(str(Path(ffmpeg).resolve()), 0):
        raise Unsupported('recent_failure')
    settings = job.settings
    fps = settings.fps or graph.get('fps')
    if (settings.encoder not in ('h264_nvenc', 'hevc_nvenc') or settings.pixel_format != 'yuv420p'
            or settings.container not in ('mp4', 'mov') or not job.duration_seconds or not fps
            or graph.get('audio_mix') is None or job.edit_segments or job.preview_url
            or job.export_context.get('decode_backend') == 'software'):
        raise Unsupported('settings')
    from ..playback.canvas_background import normalized, shows
    if shows(normalized(graph.get('canvas_background'))) or graph.get('chapter_bar') or graph.get('clip_transitions'):
        raise Unsupported('project')
    clips = [c for t in graph.get('video_tracks', ()) for c in t['clips']]
    overlays = []
    if len(clips) != 1:
        from .cuda_shape_layers import stack
        parts = stack(graph, settings.width or graph['width'], settings.height or graph['height'])
        if not parts:
            raise Unsupported('clips')
        clip, overlays = parts
    else:
        clip = clips[0]
    effects = clip.get('effects') or {}
    curves = effects.get('video_keyframes') or {}
    transform = _transform(clip)
    from ..timeline import parenting
    if (effects.get('blendMode','normal') != 'normal' or (effects.get('chromaKey') or {}).get('enabled')
            or effects.keys() - EFFECT_KEYS or curves.keys() - CURVES or float(clip.get('playback_rate', 1)) != 1
            or clip.get('envelopes') or (clip.get('transform') or {}).get(parenting.FOLLOW)
            or abs(float(transform.get('opacity', 1)) - 1) > 1e-9 or transform['fit_mode'] not in ('contain', 'cover', 'stretch')):
        raise Unsupported('effects')
    from ..timeline.object_masks import ObjectMask
    masks = []
    for row in effects.get('object_masks', ()):
        if row.get('use') == 'none':
            continue
        if row.get('use') not in MASK_USES or not row.get('keys'):
            raise Unsupported('mask')
        mask = ObjectMask.from_dict(row)
        if len({key.shape for key in mask.keys}) != 1:
            raise Unsupported('mask')        # a moving mask: drawn per frame on the CPU route
        masks.append(mask)
    if overlays and masks:
        raise Unsupported('shape_mask')
    if not (curves or transform != _DEFAULTS or masks or overlays):
        raise Unsupported('effects')
    asset = next((a for a in graph['media_pool'] if a['asset_id'] == clip['asset_id']), None)
    if not asset:
        raise Unsupported('source')
    path = Path(asset['canonical_source'])
    if not _fixed_disk(path):
        raise Unsupported('source')
    if path.suffix.lower() not in ('.mp4', '.mov'):
        raise Unsupported('source')
    width, height = settings.width or graph['width'], settings.height or graph['height']
    if width % 2 or height % 2 or width > 4096 or height > 4096:
        raise Unsupported('size')
    start = Fraction(str(job.start_seconds or 0))
    duration = Fraction(str(job.duration_seconds))
    if start * 1000 < clip['timeline_in_ms'] or (start + duration) * 1000 > clip['timeline_out_ms']:
        raise Unsupported('range')
    try:
        stat = path.stat()
        shape = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns)
    except (ImportError, OSError, ValueError, StopIteration, IndexError):
        shape = None
    rate = Fraction(str(fps)).limit_denominator(100100)
    offset = Fraction(clip['source_in_ms'] - clip['timeline_in_ms'], 1000)
    if not shape or shape[:2] != (width, height) or shape[4] != rate or not shape[5]:
        raise Unsupported('source')
    if start + duration + offset > shape[2] or start + offset < 0:
        raise Unsupported('range')
    signature = shape[6]
    if signature[0] != 1 or signature[1] != 1:
        raise Unsupported('colour')          # BT.709 limited range (the tables and coefficients here)
    count = int(-(-duration * rate // 1))
    return dict(path=str(path), identity=(stat.st_size, stat.st_mtime_ns), width=width, height=height,
                rate=rate, start=start, offset=offset, count=count, clip=clip, masks=masks, overlays=overlays,
                color_signature=signature)


# ------------------------------------------------------------------ conversion tables
@lru_cache(maxsize=2)
def conversion_tables(colorspace, color_range):
    """(R[v][y], G[u][v][y], B[u][y]) of PyAV's NV12/yuv420p -> BGRA converter, read off the converter.

    One 4096x4096 frame holds every (Y, U, V): 2x2 block ``b`` has U = b % 65536 // 256,
    V = b % 256 and luma 4 * (b // 65536) + {0, 1, 2, 3}, so the answer is a reshape.
    """
    import av
    from av.video.reformatter import VideoReformatter
    size, half = 4096, 2048
    blocks = np.arange(half * half, dtype=np.int64).reshape(half, half)
    quad = (4 * (blocks // 65536)).astype(np.uint8)
    luma = np.empty((size, size), np.uint8)
    luma[0::2, 0::2], luma[0::2, 1::2], luma[1::2, 0::2], luma[1::2, 1::2] = quad, quad + 1, quad + 2, quad + 3
    u = (blocks % 65536 // 256).astype(np.uint8)
    v = (blocks % 256).astype(np.uint8)
    frame = av.VideoFrame(size, size, 'yuv420p')
    for plane, data in zip(frame.planes, (luma, u, v)):
        padded = np.zeros((data.shape[0], plane.line_size), np.uint8)
        padded[:, :data.shape[1]] = data
        plane.update(padded)
    frame.colorspace = colorspace
    frame.color_range = color_range
    bgra = VideoReformatter().reformat(frame, width=size, height=size, format='bgra', threads=2).to_ndarray()
    # [by, dy, bx, dx, c] -> [rep, u, v, dy, dx, c] -> [u, v, y = 4 rep + 2 dy + dx, c]
    table = (bgra.reshape(half, 2, half, 2, 4).transpose(0, 2, 1, 3, 4).reshape(64, 256, 256, 2, 2, 4)
             .transpose(1, 2, 0, 3, 4, 5).reshape(256, 256, 256, 4))
    red, blue = table[0, :, :, 2], table[:, 0, :, 0]
    sample = slice(None, None, 17)
    if (not np.array_equal(table[sample, :, :, 2], np.broadcast_to(red, table[sample, :, :, 2].shape))
            or not np.array_equal(table[:, sample, :, 0], np.broadcast_to(blue[:, None, :], table[:, sample, :, 0].shape))):
        raise Unsupported('colour', 'the BGRA converter is not separable as expected')
    return np.ascontiguousarray(red), np.ascontiguousarray(table[..., 1]), np.ascontiguousarray(blue)


def warm_up(spec):
    """Start the CUDA context, load the kernels and build the tables on a thread while the export
    starts (captions, FFmpeg); ``Pump`` joins it."""
    def build():
        try:
            from .cuda_driver import Driver
            from .cuda_effect_ptx import PTX
            Driver.shared().functions(PTX, KERNELS)
            conversion_tables(spec['color_signature'][1], spec['color_signature'][0])
        except Exception:       # noqa: BLE001 - the export does the same steps again and reports
            pass
    thread = threading.Thread(target=build, name='cuda-effect-warm-up', daemon=True)
    thread.start()
    return thread


def _draws_effects(project):
    """The project has a clip this route draws: keyframes, object masks or a moved / scaled picture."""
    from ..projects.studio_project import VideoTransform
    return any(clip.effects.get('video_keyframes') or clip.effects.get('object_masks') or clip.transform != VideoTransform()
               for track in project.video_tracks for clip in track.clips if clip.enabled)


def _fixed_disk(path):
    """A local fixed disk: decoding reads the file in many small pieces, slow over a network or USB stick."""
    return os.name != 'nt' or (path.is_absolute() and len(path.drive)==2
                               and ctypes.windll.kernel32.GetDriveTypeW(path.anchor)==3)


def prewarm(ffmpeg, project):
    """The export page opened. Where this route will draw the project, start CUDA and load the kernels
    and tables now, while the settings are chosen, so the first export starts like a later one.

    The Vulkan route comes first when the NVIDIA card has a Vulkan device. Its device listing (read
    once per run, about a second) says so; it is read here too, so the export does not wait for it."""
    if os.name != 'nt' or os.environ.get(SWITCH, '').strip().lower() in ('0', 'off', 'false', 'no'):
        return None
    try:
        if not _draws_effects(project):
            return None
    except (AttributeError, TypeError):
        return None

    def run():
        try:
            import importlib
            for name in ('effect_stream', 'native_frame_windows', 'video_export', 'audio_export', 'export_validation',
                         'gpu_caption_layers', 'gpu_caption_strip', 'gpu_caption_tiles', 'foreground_ass'):
                importlib.import_module(f'{__package__}.{name}')     # what the first export imports on use
            from .gpu_vulkan_device import vulkan_index
            if vulkan_index(ffmpeg) is not None:
                return
            from .cuda_driver import Driver
            from .cuda_effect_ptx import PTX
            Driver.shared().functions(PTX, KERNELS)
            conversion_tables(1, 1)         # BT.709 limited range: the only colour eligible() takes
        except Exception:       # noqa: BLE001 - the export does the same steps again and reports
            pass
    thread = threading.Thread(target=run, name='cuda-effect-prewarm', daemon=True)
    thread.start()
    return thread


# ------------------------------------------------------------------ geometry
# QRasterPaintEngine::drawImage with SmoothPixmapTransform and no antialiasing, as effect_frames.paint
# draws each frame. Which pixels it covers depends on the painter matrix:
#   translated, picture not stretched:  a blit at the rounded offset;
#   scaled only:                        fillRect of the qRound-ed mapped rectangle;
#   uniform scale (rotated or not):     QRasterizer::rasterizeLine (vertices floored to 26.6);
#   anything else:                      QRasterizer::rasterize of the mapped rectangle (QScanConverter).
# Every pixel it covers samples the picture through QSpanData::setupMatrix's inverse in 16.16.
INT_MAX, INT_MIN = 2 ** 31 - 1, -2 ** 31


def _qround(value):
    return int(value + .5) if value >= 0 else int(value - .5)


def _fuzzy_equal(a, b):
    return abs(a - b) * 1000000000000. <= min(abs(a), abs(b))


def _uniform(matrix):
    """qt_scaleForTransform: the matrix scales x and y alike (it may rotate)."""
    from PySide6.QtGui import QTransform
    kind = matrix.type().value
    if kind <= QTransform.TransformationType.TxTranslate.value:
        return True
    if kind == QTransform.TransformationType.TxScale.value:
        return _fuzzy_equal(abs(matrix.m11()), abs(matrix.m22()))
    x1 = matrix.m11() * matrix.m11() + matrix.m21() * matrix.m21()
    y1 = matrix.m12() * matrix.m12() + matrix.m22() * matrix.m22()
    x2 = matrix.m11() * matrix.m11() + matrix.m12() * matrix.m12()
    y2 = matrix.m21() * matrix.m21() + matrix.m22() * matrix.m22()
    rotate = kind == QTransform.TransformationType.TxRotate.value
    return rotate and (_fuzzy_equal(x1, y1) if abs(x1 - y1) > abs(x2 - y2) else _fuzzy_equal(x2, y2))


def _safe_divide(x, y):
    return (1e20 if x > 0 else -1e20) if y == 0 else x / y


def _fixed(x):
    """qSafeFloatToQScFixed with a 64-bit QScFixed."""
    tmp = x * 65536
    if tmp > INT_MAX * 65536.:
        return INT_MAX * 65536
    if tmp < INT_MIN * 65536.:
        return INT_MIN * 65536
    return int(tmp)


def _clip_line(p1, p2, xmin, xmax, ymin, ymax):
    """qClipLine: the clipped (p1, p2), or None when nothing is left."""
    (x1, y1), (x2, y2) = p1, p2
    if not all(map(math.isfinite, (x1, y1, x2, y2))):
        return None
    if x1 < xmin:
        if x2 <= xmin:
            return None
        y1 += (y2 - y1) / (x2 - x1) * (xmin - x1)
        x1 = xmin
    elif x1 > xmax:
        if x2 >= xmax:
            return None
        y1 += (y2 - y1) / (x2 - x1) * (xmax - x1)
        x1 = xmax
    if x2 < xmin:
        y2 += (y2 - y1) / (x2 - x1) * (xmin - x2)
        x2 = xmin
    elif x2 > xmax:
        y2 += (y2 - y1) / (x2 - x1) * (xmax - x2)
        x2 = xmax
    if y1 < ymin:
        if y2 <= ymin:
            return None
        x1 += (x2 - x1) / (y2 - y1) * (ymin - y1)
        y1 = ymin
    elif y1 > ymax:
        if y2 >= ymax:
            return None
        x1 += (x2 - x1) / (y2 - y1) * (ymax - y1)
        y1 = ymax
    if y2 < ymin:
        x2 += (x2 - x1) / (y2 - y1) * (ymin - y2)
        y2 = ymin
    elif y2 > ymax:
        x2 += (x2 - x1) / (y2 - y1) * (ymax - y2)
        y2 = ymax
    return (x1, y1), (x2, y2)


def _same26(a, b):
    return int((b - a) * 64.) == 0


def _snap(point):
    return math.floor(point[0] * 64) * (1 / 64.), math.floor(point[1] * 64) * (1 / 64.)


def _line_segments(a, b, width, w, h):
    """QRasterizer::rasterizeLine (aliased, no cap): segments (first row, last row, left 16.16,
    left step, right 16.16, right step); a row covers [max(left >> 16, 0), min(right >> 16, w - 1)]."""
    from PySide6.QtCore import QPointF, QRectF
    if (a[0] == b[0] and a[1] == b[1]) or not width > 0:
        return []
    offs = (abs(b[1] - a[1]) * width * .5, abs(b[0] - a[0]) * width * .5)
    clip = QRectF(QPointF(0 - offs[0], 0 - offs[1]), QPointF(w + offs[0], h + offs[1]))
    clipped = _clip_line(a, b, clip.left(), clip.right(), clip.top(), clip.bottom())
    if clipped is None:
        return []
    pa, pb = clipped
    before = (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2
    after = (pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2
    if after == 0:
        return []
    width *= math.sqrt(before / after)
    if _same26(pa[1], pb[1]):
        x, dx, y = (pa[0] + pb[0]) * .5, abs(pb[0] - pa[0]) * .5, pa[1]
        pa, pb = (x, y - width * dx), (x, y + width * dx)
        width = 1 / width
    if _same26(pa[0], pb[0]):
        if pa[1] > pb[1]:
            pa, pb = pb, pa
        half = .5 * width * (pb[1] - pa[1])
        left, right = min(max(pa[0] - half, 0.), float(w)), min(max(pa[0] + half, 0.), float(w))
        ya, yb = min(max(pa[1], 0.), float(h)), min(max(pb[1], 0.), float(h))
        if _same26(left, right) or _same26(ya, yb):
            return []
        top, bottom = int(ya + .5), -1 if yb < .5 else int(yb - .5)
        x1, x2 = int(left + .5), -1 if right < .5 else int(right - .5)
        return [(top, bottom, x1 << 16, 0, x2 << 16, 0)] if x2 >= x1 and bottom >= top else []
    if pa[1] > pb[1]:
        pa, pb = pb, pa
    k = .5 * width
    perp = ((pb[1] - pa[1]) * k, -(pb[0] - pa[0]) * k)
    plus = lambda p: (p[0] + perp[0], p[1] + perp[1])
    minus = lambda p: (p[0] - perp[0], p[1] - perp[1])
    if pa[0] < pb[0]:
        top, left, right, bottom = plus(pa), minus(pa), plus(pb), minus(pb)
    else:
        top, left, right, bottom = minus(pa), minus(pb), plus(pa), plus(pb)
    top, bottom, left, right = _snap(top), _snap(bottom), _snap(left), _snap(right)
    top_left = _safe_divide(left[0] - top[0], left[1] - top[1])
    top_right = _safe_divide(right[0] - top[0], right[1] - top[1])
    bottom_left = _safe_divide(bottom[0] - left[0], bottom[1] - left[1])
    bottom_right = _safe_divide(bottom[0] - right[0], bottom[1] - right[1])
    i_top = int(top[1] + .5)
    i_left = -1 if left[1] < .5 else int(left[1] - .5)
    i_right = -1 if right[1] < .5 else int(right[1] - .5)
    i_bottom = -1 if bottom[1] < .5 else int(bottom[1] - .5)
    walk = {'la': _fixed(top[0] + .5 + (i_top + .5 - top[1]) * top_left),
            'lb': _fixed(left[0] + .5 + (i_left + 1.5 - left[1]) * bottom_left),
            'ra': _fixed(top[0] - .5 + (i_top + .5 - top[1]) * top_right),
            'rb': _fixed(right[0] - .5 + (i_right + 1.5 - right[1]) * bottom_right)}
    tl, tr, bl, br = _fixed(top_left), _fixed(top_right), _fixed(bottom_left), _fixed(bottom_right)
    segments, y = [], i_top
    for last, li, ri, ls, rs in ((min(i_left, i_right), 'la', 'ra', tl, tr), (i_right, 'lb', 'ra', bl, tr),
                                 (i_left, 'la', 'rb', tl, br), (i_bottom, 'lb', 'rb', bl, br)):
        skip = min(last + 1, 0)         # DO_SEGMENT: rows above the clip are walked, not drawn
        if y < skip:
            walk[li] += ls * (skip - y)
            walk[ri] += rs * (skip - y)
            y = skip
        last = min(last, h - 1)
        if y <= last:
            segments.append((y, last, walk[li], ls, walk[ri], rs))
            walk[li] += ls * (last - y + 1)
            walk[ri] += rs * (last - y + 1)
            y = last + 1
    return segments


def _scan_edges(local, matrix, h):
    """QRasterizer::rasterize(path * matrix) of the rectangle: QScanConverter lines (first row,
    last row, x of the first row 16.16, step); a row covers [min >> 16, max >> 16) within the frame."""
    from PySide6.QtGui import QPainterPath
    path = QPainterPath()
    path.addRect(local)
    mapped = matrix.map(path)
    bounds = mapped.controlPointRect()
    top_bound, bottom_bound = max(0, int(bounds.top() + .5)), min(h - 1, int(bounds.bottom() - .5))
    points = [(int(mapped.elementAt(i).x * 64), int(mapped.elementAt(i).y * 64)) for i in range(mapped.elementCount())]
    edges = []
    for a, b in zip(points, points[1:]):
        if a[1] > b[1]:
            a, b = b, a
        top, bottom = max(top_bound, (a[1] + 32) >> 6), min(bottom_bound, (b[1] - 32) >> 6)
        if top > bottom:
            continue
        start, step = 32768 + (a[0] << 10), 0
        if a[0] != b[0]:
            step = int((b[0] - a[0]) / float(b[1] - a[1]) * 65536.)
            start += (step * ((top << 16) + 32768 - (a[1] << 10))) >> 16
        edges.append((top, bottom, start, step))
    return edges


class Placement(ctypes.Structure):
    """``struct Placement`` of the .cu file: one frame's drawImage for the ``spans`` kernel."""
    _fields_ = [('seg', (ctypes.c_longlong * 6) * 4), ('m', ctypes.c_double * 6), ('count', ctypes.c_int),
                ('mode', ctypes.c_int), ('ox', ctypes.c_int), ('oy', ctypes.c_int), ('pw', ctypes.c_int),
                ('ph', ctypes.c_int)]


def placement(local, matrix, width, height, picture_w, picture_h):
    """``drawImage(local, picture)`` under ``matrix`` for the ``spans`` kernel: (Placement, fdx, fdy).

    Modes: 0 QScanConverter edges, 1 blit at (ox, oy), 2 nothing drawn, 3 row segments. Raises
    Unsupported where Qt would take its floating-point fetch, which the kernels do not repeat."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QTransform
    result = Placement(pw=picture_w, ph=picture_h)
    stretch = local.width() != picture_w or local.height() != picture_h
    kind = matrix.type().value
    if kind <= QTransform.TransformationType.TxTranslate.value and not stretch:
        result.mode = 1
        result.ox, result.oy = _qround(local.x() + matrix.dx()), _qround(local.y() + matrix.dy())
        return result, 65536, 0
    full = QTransform(matrix)
    full.translate(local.x(), local.y())
    if stretch:
        full.scale(local.width() / picture_w, local.height() / picture_h)
    inverse, invertible = (QTransform.fromTranslate(1. / 65536, 1. / 65536) * full).inverted()
    if not invertible or not local.width() or not local.height():
        result.mode = 2
        return result, 0, 0
    m11, m12, m21, m22, dx, dy = (inverse.m11(), inverse.m12(), inverse.m21(), inverse.m22(),
                                  inverse.dx(), inverse.dy())
    f1, f2 = m11 * m11 + m21 * m21, m12 * m12 + m22 * m22
    if not (f1 < 1e4 and f2 < 1e4 and f1 > 1. / 65536 and f2 > 1. / 65536 and abs(dx) < 1e4 and abs(dy) < 1e4):
        raise Unsupported('geometry', 'Qt samples this pose in floating point')
    result.m[:] = (m11, m12, m21, m22, dx, dy)
    if kind == QTransform.TransformationType.TxScale.value:
        rr = matrix.mapRect(local)
        x1, y1 = max(_qround(rr.x()), 0), max(_qround(rr.y()), 0)
        x2, y2 = min(_qround(rr.right()), width), min(_qround(rr.bottom()), height)
        segments = [(y1, y2 - 1, x1 << 16, 0, (x2 - 1) << 16, 0)] if x2 > x1 and y2 > y1 else []
        result.mode = 3
    elif _uniform(matrix):
        rect = local.normalized()
        middle = (rect.top() + rect.bottom()) * .5
        a = matrix.map(QPointF((rect.left() + rect.left()) * .5, middle))
        b = matrix.map(QPointF((rect.right() + rect.right()) * .5, middle))
        segments = _line_segments((a.x(), a.y()), (b.x(), b.y()), rect.height() / rect.width(), width, height)
        result.mode = 3
    else:
        segments = _scan_edges(local, matrix, height)
        result.mode = 0
    if len(segments) > 4:
        raise Unsupported('geometry', 'more edges than the kernel takes')
    result.count = len(segments)
    for row, segment in zip(result.seg, segments):
        row[:len(segment)] = segment
    return result, int(m11 * 65536.), int(m12 * 65536.)


def qt_rows(local, matrix, width, height, picture_w, picture_h):
    """What the ``spans`` kernel writes, in numpy (for checks): (rows int32 [height, 6], fdx, fdy)."""
    setup, fdx, fdy = placement(local, matrix, width, height, picture_w, picture_h)
    rows = np.zeros((height, 6), np.int64)
    if setup.mode == 1:
        ox, oy = setup.ox, setup.oy
        top, bottom = max(0, oy), min(height, oy + picture_h)
        left, right = max(0, ox), min(width, ox + picture_w)
        if right > left and bottom > top:
            ys = np.arange(top, bottom)
            rows[top:bottom, 0], rows[top:bottom, 1] = left, right
            rows[top:bottom, 2], rows[top:bottom, 3] = (left - ox) << 16, (ys - oy) << 16
            rows[top:bottom, 4], rows[top:bottom, 5] = (left + 2048 - ox) << 16, (ys - oy) << 16
        return rows.astype(np.int32), fdx, fdy
    if setup.mode not in (0, 3):
        return rows.astype(np.int32), fdx, fdy
    lefts, rights = np.zeros(height, np.int64), np.zeros(height, np.int64)
    segments = [tuple(row) for row in setup.seg[:setup.count]]
    if setup.mode == 0:
        lo, hi = np.full(height, 1 << 40, np.int64), np.full(height, -(1 << 40), np.int64)
        for top, bottom, first, step, _, _ in segments:
            xs = (first + step * np.arange(bottom - top + 1, dtype=np.int64)) >> 16
            lo[top:bottom + 1] = np.minimum(lo[top:bottom + 1], xs)
            hi[top:bottom + 1] = np.maximum(hi[top:bottom + 1], xs)
        lefts, rights = np.clip(lo, 0, width), np.clip(hi, 0, width)
    else:
        for top, bottom, li, ls, ri, rs in segments:
            n = np.arange(bottom - top + 1, dtype=np.int64)
            x1, x2 = np.maximum((li + ls * n) >> 16, 0), np.minimum((ri + rs * n) >> 16, width - 1)
            lefts[top:bottom + 1] = np.where(x2 >= x1, x1, 0)
            rights[top:bottom + 1] = np.where(x2 >= x1, x2 + 1, 0)
    m11, m12, m21, m22, dx, dy = setup.m
    cy = np.arange(height) + .5

    def fixed(start, a, b, c):
        return np.trunc((a * cy + b * (start + .5) + c) * 65536.).astype(np.int64) - 32768
    rows[:, 0], rows[:, 1] = lefts, rights
    rows[:, 2], rows[:, 3] = fixed(lefts, m21, m11, dx), fixed(lefts, m22, m12, dy)
    rows[:, 4], rows[:, 5] = fixed(lefts + 2048, m21, m11, dx), fixed(lefts + 2048, m22, m12, dy)
    rows[rights <= lefts, :2] = 0
    wrap = lambda value: ((value + 2 ** 31) % 2 ** 32) - 2 ** 31
    return wrap(rows).astype(np.int32), fdx, fdy


def frame_pose(spec, index):
    """(local, matrix, source seconds) of output frame ``index``, as effect_frames.paint computes them."""
    from ..playback.video_compositor import layer_geometry
    from ..timeline import parenting
    from ..timeline.clip_time_mapper import project_to_source_exact
    from ..timeline.video_keyframes import sampled_effects, sampled_transform
    clip = spec['clip']
    clock = spec['start'] + Fraction(index) / spec['rate']
    source = project_to_source_exact(clip, clock)
    source_ms = source * 1000
    effects = sampled_effects(clip.get('effects') or {}, source_ms)
    transform = parenting.at(sampled_transform(clip.get('transform') or {}, effects, source_ms), clock * 1000)
    layer = dict(clip, effects=effects, transform=transform)
    local, matrix = layer_geometry(spec['width'], spec['height'], layer, spec['width'], spec['height'])
    return local, matrix, source


# ------------------------------------------------------------------ captions
def _render444(binary, ass_filter, start, rate, unique, width, height, box, folder, background, signature, cancelled):
    """libass on flat yuv444p frames, as the CPU route draws on its yuv444p picture: (3, h, w) uint8 each."""
    import subprocess
    from itertools import groupby
    from ..system.processes import popen_hidden_subprocess
    from .gpu_caption_layers import colour_tags
    from .native_frame_windows import _caption_clock
    x, y, w, h = box
    first = unique[0]
    ranges = []
    for _, group in groupby(enumerate(unique), key=lambda pair: pair[1] - pair[0]):
        run = [i - first for _, i in group]
        ranges.append(f'between(n,{run[0]},{run[-1]})' if len(run) > 1 else f'eq(n,{run[0]})')
    low_y, low_u, low_v = background
    graph = (f"{_caption_clock(start + first / rate, rate)},select='{'+'.join(ranges)}',"
             f"scale={width}:{height}:flags=neighbor,setsar=1,format=yuv444p,lutyuv=y={low_y}:u={low_u}:v={low_v},"
             f"{colour_tags(signature)}{ass_filter},crop={w}:{h}:{x}:{y}")
    script = Path(folder) / f'cuda-captions-{low_y}.ffgraph'
    script.write_text(graph, encoding='utf-8', newline='\n')
    command = [str(binary), '-hide_banner', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
               f'color=black:s=16x16:r={rate},format=yuv444p', '-/filter:v', str(script),
               '-frames:v', str(len(unique)), '-fps_mode', 'passthrough', '-threads', '1',
               '-f', 'rawvideo', '-pix_fmt', 'yuv444p', '-']
    process = popen_hidden_subprocess(command, purpose='CUDA effect caption drawing', stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL)
    size = w * h * 3
    try:
        for _ in unique:
            if cancelled and cancelled():
                raise InterruptedError('已取消字幕准备')
            data = process.stdout.read(size)
            if len(data) < size:
                raise OSError('libass stopped before every caption picture was drawn')
            yield np.frombuffer(data, np.uint8).reshape(3, h, w)
    finally:
        process.kill()
        process.wait(timeout=10)


def plan_captions(binary, job, spec, folder, cancelled):
    """{'box', 'mapping', 'pictures': {state: (dark, bright)}} or None without captions."""
    if not job.ass_path:
        return None
    from .gpu_caption_layers import BACKGROUNDS, libass_edges
    from .gpu_caption_strip import rectangle
    from .gpu_caption_tiles import samples
    from .native_frame_windows import NativeRouteUnavailable
    from .studio_render import native_ass_filter
    start, rate, count = spec['start'], spec['rate'], spec['count']
    width, height = spec['width'], spec['height']
    try:
        mapping = libass_edges(job.ass_path, samples(job.ass_path, start, rate, count), start, rate)
    except NativeRouteUnavailable as error:
        raise Unsupported('captions', str(error)) from None
    unique = sorted({i for i in mapping if i is not None})
    if not unique:
        return dict(box=None, mapping=[None] * count, pictures={})
    if len(unique) > MAX_STATES:
        raise Unsupported('captions', 'too many distinct caption pictures')
    ass_filter = native_ass_filter(job)
    box = rectangle(binary, job.ass_path, ass_filter, start, rate, count, width, height)
    if not box:
        raise Unsupported('captions', 'no usable caption rectangle')
    if len(unique) * box[2] * box[3] * 6 > CAPTION_BUDGET:
        raise Unsupported('captions', 'caption pictures exceed the video memory budget')
    signature = spec['color_signature']
    darks = _render444(binary, ass_filter, start, rate, unique, width, height, box, folder, BACKGROUNDS[0], signature, cancelled)
    brights = _render444(binary, ass_filter, start, rate, unique, width, height, box, folder, BACKGROUNDS[1], signature, cancelled)
    pictures = {index: (dark.copy(), bright.copy()) for index, dark, bright in zip(unique, darks, brights)}
    if len(pictures) != len(unique):
        raise Unsupported('captions', 'libass drew fewer caption pictures than planned')
    return dict(box=box, mapping=mapping, pictures=pictures)


def caption_ranges(job):
    """effect_stream's visible-caption intervals (centiseconds) that decide when the guard applies."""
    from .foreground_ass import dialogue_intervals
    events = dialogue_intervals(job.ass_path) if job.ass_path else None
    if events is None:
        return None
    merged = []
    for low, high in sorted(events):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return merged


# ------------------------------------------------------------------ encoder options
def encoder_options(job):
    """The NVENC options build_render_command gives the CPU route, as an avcodec dictionary."""
    from .studio_render import _quality_arguments, encoder_preset
    settings = job.settings
    words = list(_quality_arguments(settings.encoder, settings))
    preset = encoder_preset(settings.encoder, settings.preset)
    if preset:
        words += ['-preset', preset]
    if settings.profile:
        words += ['-profile:v', settings.profile]
    if settings.level:
        words += ['-level:v', settings.level]
    if settings.gop > 0:
        words += ['-g', str(settings.gop)]
    if settings.b_frames >= 0:
        words += ['-bf', str(settings.b_frames)]
    names = {'-b:v': 'b', '-profile:v': 'profile', '-level:v': 'level'}
    return {names.get(key, key.lstrip('-')): value for key, value in zip(words[0::2], words[1::2])}


# ------------------------------------------------------------------ the frame pump
class _Decoder:
    """NVDEC frames in presentation order; ``at(seconds)`` keeps WindowDecoder's choice of frame."""
    def __init__(self, path, first_seconds, cancelled):
        import av
        from av.codec.hwaccel import HWAccel
        self.container = av.open(path, timeout=(4., 4.), hwaccel=HWAccel('cuda', allow_software_fallback=False,
                                                                          is_hw_owned=True))
        self.stream = self.container.streams.video[0]
        self.stream.codec_context.thread_count = 1
        self.stream.codec_context.thread_type = 'SLICE'
        self.origin = Fraction(self.container.start_time or 0, 1_000_000)
        self.cancelled = cancelled
        target = first_seconds + self.origin
        self.container.seek(int(max(self.origin, target) / self.stream.time_base), stream=self.stream, backward=True)
        from queue import Queue
        self.queue = Queue(maxsize=4)
        self.stop = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self._run, name='cuda-effect-decode', daemon=True)
        self.thread.start()
        self.eof = False
        self.current = self.future = None

    def _run(self):
        from queue import Full
        try:
            for frame in self.container.decode(self.stream):
                while not self.stop.is_set():
                    try:
                        self.queue.put(frame, timeout=.1)
                        break
                    except Full:
                        continue
                if self.stop.is_set():
                    return
        except BaseException as error:      # noqa: BLE001 - handed to the consumer thread
            self.error = error
        finally:
            while not self.stop.is_set():
                try:
                    self.queue.put(None, timeout=.1)
                    return
                except Full:
                    continue

    def _next(self):
        from queue import Empty
        if self.eof:
            return None
        while True:
            if self.cancelled and self.cancelled():
                raise InterruptedError('已取消画面合成')
            try:
                frame = self.queue.get(timeout=.2)
            except Empty:
                continue
            self.eof = frame is None
            if self.eof and self.error is not None:
                raise self.error
            return frame

    def at(self, seconds):
        target = seconds + self.origin
        if self.current is None and self.future is None:
            self.future = self._next()
            if self.future is not None and self.future.pts * self.future.time_base > target:
                raise RuntimeError('the first decoded frame lies after the export start')
        while True:
            if self.future is None:
                self.future = self._next()
            if self.future is None or self.future.pts * self.future.time_base > target:
                break
            self.current, self.future = self.future, None
        picture = self.current or self.future
        if picture is None:
            raise ValueError(f'无法读取视频帧 {float(seconds):.6f}s')
        return picture

    def close(self):
        self.stop.set()
        self.thread.join(5)
        self.current = self.future = None
        self.container.close()


class Pump:
    """Device state every lane reads: conversion tables, mask alphas, foreground guards, captions."""
    def __init__(self, spec, captions, guard_ranges, warming=None):
        from .cuda_driver import Buffers, Driver
        from .cuda_effect_ptx import PTX
        if warming is not None:
            warming.join()
        self.spec = spec
        self.driver = Driver.shared()
        self.driver.push()
        self.buffers = Buffers(self.driver)
        self.lock = threading.Lock()
        try:
            self.kernels = self.driver.functions(PTX, spec.get('kernels', KERNELS))
            self.pitch = -(-spec['width'] // 256) * 256
            self.tables = None
            self._masks(spec)
            self.captions = captions
            self.caption_memory = {}
            self.guard_ranges = guard_ranges
        except BaseException:
            self.close()
            raise

    def _masks(self, spec):
        size = (spec['width'], spec['height'])
        self.edits, self.guards, self.guard_memory = [], [], {}
        for mask in spec['masks']:
            if mask.use == 'foreground':
                self.guards.append((mask, np.ascontiguousarray(mask.alpha(mask.keys[0].ms, size))))
                continue
            (x, y, r, b), alpha, outside = mask.region_alpha(mask.keys[0].ms, size)
            if outside:
                full = np.full(size[::-1], outside, np.uint8)
                full[y:b, x:r] = alpha
                (x, y, r, b), alpha = (0, 0, *size), full
            if r <= x or b <= y:
                continue
            if mask.use == 'grade':
                mode, colour = 1, (0, 0, 0)
            else:
                rgb = bytes.fromhex(mask.replacement_color[1:]) if mask.use == 'replace' else bytes(3)
                mode, colour = 0, (rgb[2], rgb[1], rgb[0])
            self.edits.append((mask, (x, y, r - x, b - y), self.buffers.upload(np.ascontiguousarray(alpha)), mode, colour))

    def load_tables(self, picture):
        with self.lock:
            if self.tables is None:
                if picture.format.name != 'cuda':
                    raise RuntimeError('NVDEC returned a frame in system memory')
                from ..playback.video_decode_worker import sdr_matrix
                red, green, blue = conversion_tables(sdr_matrix(picture.colorspace, picture.height), picture.color_range)
                self.tables = tuple(self.buffers.upload(table) for table in (red, green, blue))
            return self.tables

    def guard(self, source_ms, index):
        """Device alpha of the active foreground masks when a caption is visible, else 0."""
        from bisect import bisect_right
        if not self.guards:
            return 0
        if self.guard_ranges is not None:
            clock = (self.spec['start'] + Fraction(index) / self.spec['rate']) * 100
            current = bisect_right(self.guard_ranges, clock, key=lambda span: span[0]) - 1
            if current < 0 or clock >= self.guard_ranges[current][1]:
                return 0
        active = tuple(i for i, (mask, _) in enumerate(self.guards) if mask.active_at(source_ms))
        if not active:
            return 0
        with self.lock:
            if active not in self.guard_memory:
                combined = np.maximum.reduce([self.guards[i][1] for i in active])
                self.guard_memory[active] = self.buffers.upload(np.ascontiguousarray(combined))
            return self.guard_memory[active]

    def caption(self, index):
        if not self.captions or self.captions['mapping'][index] is None:
            return None
        state = self.captions['mapping'][index]
        with self.lock:
            memory = self.caption_memory.get(state)
            if memory is None:
                dark, bright = self.captions['pictures'][state]
                memory = self.caption_memory[state] = (self.buffers.upload(dark), self.buffers.upload(bright))
            return memory

    def close(self):
        self.buffers.close()
        self.driver.pop()


class Lane:
    """Output frames ``first`` to ``last - 1``: their own decoder, CUDA stream, scratch, NV12 pool and NVENC session."""
    POOL_LIMIT = 48
    QUEUE = 4

    def __init__(self, pump, first, last):
        from queue import Queue
        self.pump, self.first, self.last = pump, first, last
        driver, buffers, spec = pump.driver, pump.buffers, pump.spec
        w, h = spec['width'], spec['height']
        from .cuda_shape_layers import Overlay
        self.overlays = [Overlay(self, clip) for clip in spec.get('overlays', ())]
        self.stream = driver.stream()
        self.bgra = buffers.alloc(w * h * 4)
        self.scratch_u = buffers.alloc(w * h)
        self.scratch_v = buffers.alloc(w * h)
        self.rows = buffers.alloc(h * 6 * 4)
        self.pool, self.free = [], []
        self.lock = threading.Lock()
        self.prepared = None
        self.calls = None
        self.decoder = None
        self.next = first
        self.first_pose = None
        self.pending = None
        self.ready = Queue(maxsize=self.QUEUE)
        self.worker = None
        self.failure = []
        self.stats = dict(compose_seconds=0., encode_seconds=0.)

    def open_decoder(self, halted):
        try:
            self.first_pose = frame_pose(self.pump.spec, self.first)
            self.decoder = _Decoder(self.pump.spec['path'], self.first_pose[2], halted)
        except BaseException as error:      # noqa: BLE001 - opened on a helper thread; raised by pump_frames
            self.failure.append(error)

    def slot(self):
        with self.lock:
            if self.free:
                return self.free.pop()
        if len(self.pool) >= self.POOL_LIMIT:
            raise RuntimeError('the encoder holds too many frames')
        pointer = self.pump.buffers.alloc(self.pump.pitch * self.pump.spec['height'] * 3 // 2)
        self.pool.append(pointer)
        return pointer

    def give_back(self, pointer):
        with self.lock:
            self.free.append(pointer)

    def submit_next(self):
        """Queue the kernels of this lane's next frame on its stream (``wait`` collects it)."""
        began = time.perf_counter()
        index = self.next
        local, matrix, source = self.first_pose if index == self.first else frame_pose(self.pump.spec, index)
        picture = self.decoder.at(source)
        self.pending = (index, self.submit(picture, index, source, local, matrix))
        self.next += 1
        self.stats['compose_seconds'] += time.perf_counter() - began

    def wait(self):
        began = time.perf_counter()
        self.pump.driver.synchronize(self.stream)
        item, self.pending = self.pending, None
        self.stats['compose_seconds'] += time.perf_counter() - began
        return item

    def _calls(self, tables):
        """Every kernel of this lane with its constant arguments in place."""
        from .cuda_driver import Launch, Pointer
        pump, stream = self.pump, self.stream
        k, w, h, pitch = pump.kernels, pump.spec['width'], pump.spec['height'], pump.pitch
        call = lambda name, width, height, *args, block=(32, 8): Launch(pump.driver, k[name], width, height, args,
                                                                        block=block, stream=stream)
        return dict(
            convert=call('nv12_to_bgra', w, h, Pointer(0), Pointer(0), 0, Pointer(self.bgra), w, h,
                         *(Pointer(t) for t in tables)),
            edits=[call('blend_mask', rw, rh, Pointer(self.bgra), w, x, y, rw, rh, Pointer(alpha), mode, *colour)
                   for _, (x, y, rw, rh), alpha, mode, colour in pump.edits],
            spans=call('spans', h, 1, Pointer(self.rows), w, h, Placement(), block=(128, 1)),
            composite=call('composite', w, h, Pointer(self.bgra), w, h, Pointer(self.rows), 0, 0, Pointer(0),
                           Pointer(0), pitch, Pointer(self.scratch_u), Pointer(self.scratch_v), 0, 0, 0, 0,
                           Pointer(0), Pointer(0)),
            chroma=call('chroma_420', w // 2, h // 2, Pointer(self.scratch_u), Pointer(self.scratch_v), w, h,
                        Pointer(0), pitch))

    def submit(self, picture, index, source, local, matrix):
        from .cuda_driver import Pointer
        pump = self.pump
        h = pump.spec['height']
        source_ms = float(source * 1000)
        edits = tuple(i for i, item in enumerate(pump.edits) if item[0].active_at(source_ms))
        key = (picture, edits, index if self.overlays else None)
        if self.prepared != key:
            if self.calls is None:
                self.calls = self._calls(pump.load_tables(picture))
            convert, luma, chroma = self.calls['convert'], picture.planes[0], picture.planes[1]
            convert.set(0, Pointer(luma.buffer_ptr))
            convert.set(1, Pointer(chroma.buffer_ptr))
            convert.set(2, luma.line_size)
            convert.run()
            for i in edits:
                self.calls['edits'][i].run()
            if self.overlays:
                clock = pump.spec['start'] + Fraction(index) / pump.spec['rate']
                for overlay in self.overlays:
                    overlay.draw(clock)
            self.prepared = key
        w = pump.spec['width']
        setup, fdx, fdy = placement(local, matrix, w, h, w, h)
        spans = self.calls['spans']
        spans.set(3, setup)
        spans.run()
        out = self.slot()
        caption = pump.caption(index)
        composite = self.calls['composite']
        composite.set(4, fdx)
        composite.set(5, fdy)
        composite.set(6, Pointer(pump.guard(source_ms, index) if caption else 0))
        composite.set(7, Pointer(out))
        for offset, value in enumerate(pump.captions['box'] if caption else (0, 0, 0, 0)):
            composite.set(11 + offset, value)
        composite.set(15, Pointer(caption[0] if caption else 0))
        composite.set(16, Pointer(caption[1] if caption else 0))
        composite.run()
        chroma = self.calls['chroma']
        chroma.set(4, Pointer(out + pump.pitch * h))
        chroma.run()
        return out

    def start_encoder(self, job, target, part, halted, counter):
        """Encode to a private segment or the shared (mux, stream) target."""
        self.worker = threading.Thread(target=self._encode, args=(job, target, part, halted, counter),
                                       name='cuda-effect-encode', daemon=True)
        self.worker.start()

    def _encode(self, job, target, part, halted, counter):
        import av
        from contextlib import nullcontext
        from queue import Empty
        from av.video.frame import CudaContext
        from .cuda_driver import device_capsule, share_frames_context
        spec, pitch = self.pump.spec, self.pump.pitch
        w, h = spec['width'], spec['height']
        shared = False
        cpu0 = time.thread_time()
        try:
            cuda_context = CudaContext(0, True)
            with (av.open(str(part), 'w', format=part.suffix[1:]) if part else nullcontext(target[0])) as mux:
                video = _video_stream(mux, job, spec) if part else target[1]
                while True:
                    try:
                        item = self.ready.get(timeout=.2)
                    except Empty:
                        if halted():
                            raise InterruptedError('已取消画面合成') from None
                        continue
                    if item is None:
                        break
                    began = time.perf_counter()
                    index, out = item
                    frame = av.VideoFrame.from_dlpack(
                        (device_capsule(out, h, w, pitch, lambda out=out: self.give_back(out)),
                         device_capsule(out + pitch * h, h // 2, w, pitch)),
                        format='nv12', width=w, height=h, cuda_context=cuda_context)
                    frame.pts = index - self.first if part and part.suffix == '.mp4' else index
                    if not shared:
                        share_frames_context(self.decoder.stream.codec_context, video.codec_context, frame)
                        shared = True
                    for packet in video.encode(frame):
                        mux.mux(packet)
                    del frame
                    self.stats['encode_seconds'] += time.perf_counter() - began
                    counter.add()
                began = time.perf_counter()
                for packet in video.encode(None):
                    mux.mux(packet)
                self.stats['encode_seconds'] += time.perf_counter() - began
        except BaseException as error:      # noqa: BLE001 - raised again on the composing thread
            self.failure.append(error)
        finally:
            self.stats['encode_cpu'] = time.thread_time() - cpu0

    def hand_over(self, item, halted):
        from queue import Full
        while True:
            if self.failure:
                raise self.failure[0]
            if not self.worker.is_alive():
                raise RuntimeError('the encoder thread stopped')
            try:
                self.ready.put(item, timeout=.2)
                return
            except Full:
                if halted():
                    raise InterruptedError('已取消画面合成') from None

    def finish(self, seconds):
        """Tell the encoder there are no more frames and wait for it (bounded after an error)."""
        from queue import Empty, Full
        if self.worker is None:
            return
        deadline = time.monotonic() + seconds
        while self.worker.is_alive() and time.monotonic() < deadline:
            try:
                self.ready.put(None, timeout=.2)
                break
            except Full:
                if self.failure or seconds < 60:
                    try:
                        self.ready.get_nowait()     # stopping: the frames still queued are dropped
                    except Empty:
                        pass
        while self.worker.is_alive() and time.monotonic() < deadline:
            self.worker.join(.2)

    def close(self):
        if self.decoder is not None:
            self.decoder.close()
            self.decoder = None
        self.prepared = None
        self.pump.driver.destroy_stream(self.stream)
        self.stream = None


class _Progress:
    def __init__(self, count, callback, *, static=False):
        self.static = static
        self.count, self.callback = count, callback
        self.done = 0
        self.next_update = 0.
        self.lock = threading.Lock()

    def add(self):
        if not self.callback:
            return
        from .studio_render import STAGE_COMPOSE_VIDEO, export_progress
        with self.lock:
            self.done += 1
            now = time.monotonic()
            if now < self.next_update and self.done != self.count:
                return
            self.next_update = now + .15
            done = self.done
        if self.static:
            self.callback(export_progress('encode', frame=str(done), percent=100 * done / self.count,
                                          message=f'显卡合成静态字幕并编码 {done}/{self.count} 帧'))
            return
        self.callback(export_progress(STAGE_COMPOSE_VIDEO, percent=100 * done / self.count, frame=str(done),
                      concurrent_encode='1', message=f'显卡合成关键帧、蒙版与字幕 {done}/{self.count} 帧'))


def _video_stream(mux, job, spec):
    options = encoder_options(job)
    stream = mux.add_stream(job.settings.encoder, rate=spec['rate'], options=options)
    stream.width, stream.height = spec['width'], spec['height']
    context = stream.codec_context
    context.pix_fmt = 'cuda'
    context.time_base = 1 / spec['rate']
    colour_range, matrix, primaries, transfer = spec['color_signature']
    context.color_range, context.colorspace = colour_range, matrix
    context.color_primaries, context.color_trc = primaries, transfer
    if options.get('b') == '0':
        context.bit_rate = 0
    return stream


def lane_count(spec):
    """Two NVENC sessions encode about twice as fast; each needs a few seconds to pay for its start."""
    wanted = os.environ.get(SWITCH + '_LANES', '').strip()
    if wanted.isdigit() and 1 <= int(wanted) <= 4:
        return min(int(wanted), max(1, spec['count'] // 60))
    return 2 if spec['count'] >= 8 * spec['rate'] else 1


def pump_frames(spec, job, captions, sink, folder, lanes=1, cancelled=None, progress=None,
                dump=None, warming=None, *, lane_type=Lane, segment_files=None):
    """Decode, composite and encode every output frame; packets go to ``sink`` (a writable file).

    With several lanes each NVENC session encodes a consecutive run of frames; this thread
    composes for all of them in turn. The later runs are kept in NUT files in ``folder`` and
    appended in order once the first has gone out. With segment_files every
    run instead gets its own zero-based MP4 for the parallel export joiner.
    Returns seconds spent, summed over the lanes.
    """
    import av
    import gc
    guard_ranges = caption_ranges(job) if any(m.use == 'foreground' for m in spec['masks']) else None
    count = spec['count']
    if segment_files is not None and (len(segment_files) != lanes or
                                      any(path.suffix != '.mp4' for path in segment_files)):
        raise ValueError('one private MP4 per lane required')
    stop = threading.Event()

    def halted():
        return stop.is_set() or bool(cancelled and cancelled())
    began = time.perf_counter()
    pump = Pump(spec, captions, guard_ranges, warming)
    runs = []
    cpu0 = time.thread_time()
    try:
        for k in range(lanes):
            runs.append(lane_type(pump, k * count // lanes, (k + 1) * count // lanes))
        counter = _Progress(count, progress, static=lane_type is not Lane)
        from contextlib import nullcontext
        parts = segment_files or [None] + [Path(folder) / f'cuda-lane-{k}.nut' for k in range(1, lanes)]
        with (nullcontext() if segment_files else av.open(sink, 'w', format='nut')) as mux:
            stream = None if segment_files else _video_stream(mux, job, spec)
            openers = [threading.Thread(target=lane.open_decoder, args=(halted,), daemon=True) for lane in runs]
            for opener in openers:
                opener.start()
            try:
                if hasattr(lane_type, 'prepare_assets'):
                    lane_type.prepare_assets(pump, halted)
            finally:
                for opener in openers:
                    opener.join()
            for lane in runs:
                if lane.failure:
                    raise lane.failure[0]
                if lane.decoder is None:
                    raise RuntimeError('a decoder did not open')
            started = time.perf_counter()
            finished = False
            try:
                for lane, part in zip(runs, parts):
                    lane.start_encoder(job, (mux, stream) if part is None else None, part, halted, counter)
                _compose(runs, halted, dump)
                finished = True
            finally:
                if not finished:
                    stop.set()
                for lane in runs:
                    lane.finish(3600 if finished else 10)
            failed = next((lane.failure[0] for lane in runs if lane.failure), None)
            if failed is not None:
                raise failed
            if cancelled and cancelled():
                raise InterruptedError('已取消画面合成')
            composed = time.perf_counter()
            if not segment_files:
                for lane, part in zip(runs[1:], parts[1:]):
                    _append(mux, stream, part, lane)
        stats = dict(lanes=lanes, start_seconds=started - began, frames_seconds=composed - started,
                     append_seconds=time.perf_counter() - composed, compose_cpu=time.thread_time() - cpu0)
        for lane in runs:
            for key, value in lane.stats.items():
                stats[key] = stats.get(key, 0.) + value
        return stats
    finally:
        stop.set()
        from contextlib import ExitStack
        with ExitStack() as cleanup:
            cleanup.callback(pump.close)
            cleanup.callback(gc.collect)  # release references before freeing the pools
            for lane in reversed(runs):
                cleanup.callback(lane.close)


def _compose(lanes, halted, dump):
    """Every lane in turn: while one lane's kernels run on the card, the next lane's frame is prepared."""
    active = list(lanes)
    while active:
        for lane in active:
            if halted():
                raise InterruptedError('已取消画面合成')
            lane.submit_next()
        for lane in active:
            index, out = lane.wait()
            if dump is not None:
                dump(index, lane, out)
            lane.hand_over((index, out), halted)
        active = [lane for lane in active if lane.next < lane.last]


def _append(mux, stream, part, lane):
    """Copy a later lane's packets after the first lane's; same encoder settings give the same headers."""
    import av
    with av.open(str(part)) as source:
        video = source.streams.video[0]
        if bytes(video.codec_context.extradata or b'') != bytes(stream.codec_context.extradata or b''):
            raise RuntimeError('the NVENC sessions wrote different stream headers')
        written = 0
        for packet in source.demux(video):
            if packet.size:
                packet.stream = stream
                mux.mux(packet)
                written += 1
    if written != lane.last - lane.first:
        raise RuntimeError(f'lane {lane.first}-{lane.last} returned {written} packets')


# ------------------------------------------------------------------ export integration
@contextmanager
def prepared(ffmpeg, job, graph, spec, folder, cancelled=None, progress=None):
    """The job for run_render_job: its command copies the video FFmpeg receives from the feeder."""
    from .video_export import _STREAMS
    warming = warm_up(spec)
    captions = plan_captions(Path(ffmpeg).resolve(), job, spec, folder, cancelled)
    token = uuid4().hex
    errors = []

    def feed(stdin):
        try:
            info['stats'] = pump_frames(spec, job, captions, stdin, folder, lanes=spec.get('retry_lanes') or lane_count(spec),
                                        cancelled=cancelled, progress=progress, warming=warming)
        except BaseException as error:
            errors.append(error)
            raise
    _STREAMS[token] = feed
    info = dict(token=token, width=spec['width'], height=spec['height'], fps=str(spec['rate']), frames=spec['count'],
                errors=errors)
    try:
        yield replace(job, video_graph=graph, export_context=dict(job.export_context, cuda_effects_stream=info))
    finally:
        _STREAMS.pop(token, None)


def render_command(ffmpeg_path, job):
    """FFmpeg reads the encoded video on stdin (NUT), copies it and adds the project's audio mix."""
    from .audio_export import compile_audio_mix
    from .studio_render import audio_codec_arguments
    settings = job.settings
    output = Path(job.output_path).resolve()
    if output.suffix.lower() != f'.{settings.container}':
        raise ValueError('output extension does not match container')
    command = [str(Path(ffmpeg_path).resolve()), '-hide_banner', '-loglevel', 'level+info', '-xerror', '-y',
               '-thread_queue_size', '64', '-f', 'nut', '-i', 'pipe:0']
    audio_label = None
    if settings.audio_codec != 'none':
        inputs, filters, audio_label = compile_audio_mix(ffmpeg_path, job, job.video_graph['audio_mix'], input_offset=1)
        command += inputs
        if filters:
            command += ['-filter_complex', ';'.join(filters)]
    command += ['-map', '0:v:0'] + (['-map', audio_label] if audio_label else ['-an'])
    command += ['-t', f'{float(job.duration_seconds):.9f}', '-c:v', 'copy']
    command += audio_codec_arguments(settings, mixed=True)
    if settings.container in {'mp4', 'mov'}:
        command += ['-movflags', '+faststart']
    command += ['-progress', 'pipe:1', '-nostats', str(output)]
    return command


def route_text(route):
    """One line for the export page when the CUDA route made the picture."""
    from ..i18n import tr
    if not route or route.get('route') != 'cuda':
        return None
    return tr('画面效果：在显卡上合成（CUDA）')


def attempt(ffmpeg_path, job, graph, *, progress=None, cancelled=None, trace=None):
    """Export on the CUDA route; None when this project or machine stays on the CPU route."""
    import tempfile
    from .export_run_log import note_export
    from .studio_render import _run_render_attempt
    try:
        spec = eligible(job, graph, ffmpeg_path)
    except Unsupported as reason:
        note_export('cuda_effects_skipped', dict(reason=reason.code, detail=str(reason)[:500]))
        return None
    began = time.perf_counter()
    output_dir = Path(job.output_path).resolve().parent
    output_dir.mkdir(parents=True, exist_ok=True)
    feed_errors = []
    lanes = lane_count(spec)
    source_changed = False
    try:
        while True:
            feed_errors = []
            try:
                with tempfile.TemporaryDirectory(prefix='.cuda-effects-', dir=output_dir) as folder:
                    with prepared(ffmpeg_path, job, graph, spec, folder, cancelled, progress) as ready:
                        feed_errors = ready.export_context['cuda_effects_stream']['errors']
                        note_export('cuda_effects', dict(frames=spec['count'], masks=len(spec['masks']),
                                                         captions=bool(job.ass_path), prepare_seconds=round(time.perf_counter() - began, 3)))
                        result = _run_render_attempt(ffmpeg_path, ready, progress=progress, cancelled=cancelled, trace=trace)
                        stats = ready.export_context['cuda_effects_stream'].get('stats') or {}
                        note_export('cuda_effects_done', {key: round(value, 3) for key, value in stats.items()})
                        job.completion_metadata['effects_route'] = dict(route='cuda')
                        if job.ass_path:
                            job.completion_metadata['caption_route'] = dict(route='card')
                        return result
            except Exception as failure:
                from .parallel_video_export import session_exhausted
                if (lanes <= 1 or spec['width'] * spec['height'] < 3840 * 2160
                        or job.completion_metadata.get('published_monotonic') or (cancelled and cancelled())
                        or isinstance(failure, (Unsupported, InterruptedError))
                        or any(isinstance(e, (Unsupported, InterruptedError)) for e in feed_errors)
                        or not any(session_exhausted(e) for e in [failure, *feed_errors])):
                    raise
                stat = Path(spec['path']).stat()
                if (stat.st_size, stat.st_mtime_ns) != spec['identity']:
                    source_changed = True
                    raise RuntimeError('导出期间源媒体已改变，已停止发布') from failure
                lanes -= 1
                spec = dict(spec, retry_lanes=lanes)
                note_export('parallel_retry', dict(segments=lanes, reason='CUDA device memory pressure'))
    except InterruptedError:
        raise
    except Unsupported as reason:
        note_export('cuda_effects_skipped', dict(reason=reason.code, detail=str(reason)[:500]))
        return None
    except BaseException as error:          # noqa: BLE001 - every other failure: the CPU route, unchanged
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from error
        if source_changed or isinstance(error, (KeyboardInterrupt, SystemExit)):
            raise
        reason = next((e for e in feed_errors if isinstance(e, Unsupported)), None)
        if reason is not None:          # a frame this route does not draw (e.g. Qt's floating-point fetch)
            note_export('cuda_effects_skipped', dict(reason=reason.code, detail=str(reason)[:500]))
            return None
        remember_failure(ffmpeg_path)
        note_export('cuda_effects_fallback', dict(reason=f'{type(error).__name__}: {error}'[:2000]))
        return None
