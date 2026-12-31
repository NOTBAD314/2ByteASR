"""NV12 to NV12. Libass rasterizes each static rectangle twice, never the video."""
from contextlib import closing
from fractions import Fraction
from pathlib import Path
import time
import threading
from hashlib import sha256

from .static_caption_cuda import StaticLane, preview_sample


# Cache one bounded, immutable libass result for an immediate repeat of the
# same Studio revision. Never keep a project, a CUDA pointer, or a file handle.
_lock = threading.Lock()
_recent = None
_font_generation = 0
_listening = None


def _invalidate():
    global _recent, _font_generation
    with _lock:
        _font_generation += 1
        _recent = None


def cache_key(job, spec):
    global _listening
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    ctx = job.export_context
    revision = ctx.get('project_revision')
    if not (ctx.get('studio_engine_v2') and revision and ctx.get('ass_sha256')) or job.settings.font_directory:
        return None
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication):
        return None
    with _lock:
        if _listening != id(app):
            app.fontDatabaseChanged.connect(_invalidate, Qt.ConnectionType.DirectConnection)
            app.destroyed.connect(_invalidate, Qt.ConnectionType.DirectConnection)
            _listening = id(app)
        generation = _font_generation
    try:
        script = Path(job.ass_path)
        if script.stat().st_size > 8 * 1024**2:
            return None
        digest = sha256(script.read_bytes()).hexdigest()
        if digest != ctx['ass_sha256']:
            return None
        fontdir = Path(__file__).resolve().parents[2] / 'assets/fonts'
        fonts = []
        for file in sorted(fontdir.iterdir()):
            if not file.is_file():
                return None
            from ..system.cache_identity import file_revision
            fonts.append((file.name, file_revision(file)))
        if not fonts:
            return None
        return (revision, digest, generation, tuple(fonts), tuple(spec['device_key']),
                str(job.start_seconds or 0), str(job.duration_seconds), spec['fps'],
                spec['width'], spec['height'], tuple(spec['color']))
    except OSError:
        return None


def cached(key):
    global _recent
    with _lock:
        if _recent and time.monotonic() - _recent[0] > 90:
            _recent = None
        if key and _recent and key == _recent[1]:
            return _recent[2]


def retain(key, data):
    global _recent
    if key and sum(x.nbytes for x in data['pictures'].values()) <= 16 * 1024**2 and len(data['mapping']) <= 216000:
        for image in data['pictures'].values():
            image.flags.writeable = False
        with _lock:
            _recent = (time.monotonic(), key, data)


class LiveSessions:
    """Measure open NVENC contexts, not a cached or requested concurrency."""
    def __init__(self):
        self.lock = threading.Lock()
        self.active = self.peak = 0

    def change(self, delta):
        with self.lock:
            self.active += delta
            self.peak = max(self.peak, self.active)


def _pack(picture):
    import numpy as np
    y, u, v = picture
    uv = np.stack([u, v], axis=-1).reshape(u.shape[0], -1)
    return np.concatenate([y, uv]).astype(np.uint8)


def raster(ffmpeg, job, spec, folder, cancelled):
    """Only the fixed, independent subtitle samples require CPU pixels."""
    import numpy as np
    from .gpu_caption_layers import _render, BACKGROUNDS, MAX_STATES
    from .gpu_caption_strip import rectangle
    from .gpu_caption_tiles import samples
    from .studio_render import native_ass_filter
    from .export_validation import _check_cancelled
    rate = Fraction(str(spec['fps']))
    start = Fraction(str(job.start_seconds or 0))
    count = int(Fraction(str(job.duration_seconds)) * rate)
    mapping = samples(job.ass_path, start, rate, count)
    unique = sorted({i for i in mapping if i is not None})
    if not unique or len(unique) > min(MAX_STATES, count // 4):
        return None
    ass = native_ass_filter(job)
    width, height = spec['width'], spec['height']
    box = rectangle(ffmpeg, job.ass_path, ass, start, rate, count, width, height)
    if not box:
        return None
    x, y, w, h = box
    if (any(v % 2 for v in box) or min(x,y) < 0 or min(w,h) < 2
            or x+w > width or y+h > height or len(unique)*w*h*3 > 128*1024**2):
        return None
    def draw(background):
        return _render(ffmpeg, ass, start, rate, unique, width, height, box, folder,
                       background, spec['color'], cancelled)
    pictures = {}
    with closing(draw(BACKGROUNDS[0])) as darks, closing(draw(BACKGROUNDS[1])) as brights:
        for i, dark, bright in zip(unique, darks, brights):
            _check_cancelled(cancelled)
            image = np.concatenate([_pack(dark), _pack(bright)])
            if image.nbytes != w*h*3:
                raise ValueError('incorrect overlay extent')
            pictures[i] = image
    if len(pictures) != len(unique):
        raise ValueError('incomplete subtitle cache')
    return dict(box=box, pictures=pictures, mapping=mapping)


class CaptionLane(StaticLane):
    @staticmethod
    def prepare_assets(pump, halted):
        for state, image in pump.captions['pictures'].items():
            if halted():
                raise InterruptedError('cancelled during subtitle upload')
            pump.caption_memory[state] = pump.buffers.upload(image)
        pump.driver.synchronize()

    def submit_next(self):
        from .cuda_driver import Launch, Pointer
        t = time.perf_counter()
        index, pump = self.next, self.pump
        window = self._window(index)
        y, uv, stride = self._decoded_surface(window, index)
        self.stats['decode_wait'] = self.stats.get('decode_wait', 0.) + time.perf_counter() - t
        pump.driver.fence(self.stream)
        spec = pump.spec
        if self.calls is None:
            width, height = spec['width'], spec['height']
            self.calls = Launch(pump.driver, pump.kernels['cut_caption'], width, height*3//2,
                                (Pointer(0), Pointer(0), stride, width, height, *pump.captions['box'],
                                 Pointer(0), Pointer(0), pump.pitch), stream=self.stream)
        out = self.slot()
        self.calls.set(0, y)
        self.calls.set(1, uv)
        self.calls.set(2, stride)
        self.calls.set(9, pump.caption_memory.get(pump.captions['mapping'][index], 0))
        self.calls.set(10, out)
        self.calls.run()
        self.pending = index, out
        self.next += 1
        self.stats['compose_seconds'] += time.perf_counter() - t


def encode(job, parts, files, halted, progress):
    from .cuda_effect_route import encoder_options, pump_frames
    from .static_caption_clock import Window
    native = job.export_context['native_windows']
    layers = native['cut_blends']
    rate = Fraction(str(job.settings.fps))
    origin = Fraction(str(job.start_seconds or 0))
    windows = []
    for (a,b), (_,_,local) in native['windows'].items():
        source = a + (origin + local['offset']) * rate
        if source.denominator != 1 or source < 0:
            raise ValueError('unaligned source window')
        windows.append(Window(a, b, local['path'], (None,None,None,None,rate), int(source), origin))
    spec = dict(source_windows=windows, width=native['width'], height=native['height'], rate=rate, start=origin,
                count=parts[-1][1], color_signature=native['color'], masks=[], kernels=('cut_caption',),
                cut_parts=parts, cut_keys={w.first for w in windows}, cut_counter=LiveSessions())
    stats = pump_frames(spec, job, layers, None, Path(files[0]).parent, lanes=len(parts), cancelled=halted,
                        progress=progress, dump=preview_sample(job, spec), lane_type=CaptionLane, segment_files=files)
    observed = spec['cut_counter'].peak
    job.completion_metadata['parallel_selection']['verified_sessions'] = observed
    stats.update(peak_sessions=observed, frames=spec['count'], uploads=len(layers['pictures']), overlay_bytes=sum(
        im.nbytes for im in layers['pictures'].values()), options=encoder_options(job))
    return stats
