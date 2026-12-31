"""A clip that is only moved, scaled or turned, drawn on the card with Qt's own sampling instead of by QPainter.

The card may only draw what QPainter would have drawn, byte for byte. That is proved on this computer, while the film is
exported, not assumed from a test on another one:

- ``Proof.pose``: each different pose is drawn once by both on a picture of noise, about 10 ms;
- ``Proof.siting``: swscale converts a film by where its header says the colour samples lie. The kernel has both places,
  and one real picture of each source, converted by both, says which one it is.

A cut that fails either proof is drawn by Qt (``PaintedLayer``), that cut only. TWOBYTEASR_STATIC_ZOOM=0 leaves every one to Qt.
"""
import os
import threading

from .cuda_driver import Launch, Pointer
from .cuda_effect_route import Placement, Unsupported, conversion_integers, placement

SWITCH = 'TWOBYTEASR_STATIC_ZOOM'


def enabled():
    return os.environ.get(SWITCH, '').strip() != '0'


def supported(cut, size):
    """One opaque clip of the output's size with a plain transform. Everything else stays with PaintedLayer."""
    from ..playback.video_compositor import layer_geometry
    from .export_filtergraph import _DEFAULTS
    from .video_export import _painted_fit
    clip = cut.clip
    transform = clip.get('transform') or {}
    effects = {key: value for key, value in (clip.get('effects') or {}).items() if value not in (None, {}, [], False, 'normal')}
    if not (effects.get('chromaKey') or {}).get('enabled'):
        effects.pop('chromaKey', None)      # Studio keeps the settings of a green screen that is off
    if (not cut.shape or tuple(cut.shape[:2]) != size or len(cut.layers or (cut,)) != 1 or effects or clip.get('envelopes')
            or clip.get('vector_view') is not None or clip.get('picture_size') or transform.keys()-_DEFAULTS.keys()
            or float(transform.get('opacity', 1.)) != 1.):
        return False
    # A smaller conversion box asks swscale to resize before Qt draws the clip.
    # A full-resolution CUDA conversion followed by a single placement cannot match that.
    fit, _ = _painted_fit(clip, *size)
    if fit and any(limit < source for limit, source in zip(fit(*size), size)):
        return False
    try:
        placement(*layer_geometry(*size, clip, *size), *size, *size)
    except Unsupported:                 # Qt would sample this pose in floating point
        return False
    return True


def _pose(clip):
    return repr(sorted((clip.get('transform') or {}).items()))


class Proof:
    """What this export has shown to be the same as QPainter. The lanes share it; each proof is made once."""
    def __init__(self, pump):
        self.pump, self.lock = pump, threading.Lock()
        self.poses, self.sitings, self.noise = {}, {}, None

    def _noise(self):
        import numpy as np
        if self.noise is None:
            w, h = self.pump.spec['width'], self.pump.spec['height']
            pixels = np.random.default_rng(5).integers(0, 256, (h, w, 4), dtype=np.uint8)
            pixels[..., 3] = 255
            self.noise = pixels
        return self.noise

    def pose(self, layer):
        """Whether ``spans`` and ``place`` put a picture where QPainter puts it, with the same rounding."""
        key = _pose(layer.cut.clip)
        with self.lock:
            if key not in self.poses:
                import numpy as np
                from .static_caption_raster import painted
                noise = self._noise()
                driver, stream = self.pump.driver, layer.lane.stream
                driver.synchronize(stream)      # kernels still queued may read the picture this overwrites
                driver.upload(layer.picture, noise)
                driver.synchronize()
                layer.spans.run()
                layer.place.run()
                driver.synchronize(stream)
                drawn = driver.download(layer.canvas, np.empty_like(noise))
                self.poses[key] = drawn.tobytes() == painted(layer.size, layer.cut.clip, noise)
            return self.poses[key]

    def siting(self, layer, index):
        """1 when swscale reads this source's colour samples as lying on the even column, 0 between two columns,
        None while its pictures are too plain to tell and both give the same, -1 when neither is what swscale does."""
        path = layer.cut.path
        if self.sitings.get(path) is not None:
            return self.sitings[path]
        import numpy as np
        w, h = layer.size
        driver, drawn = self.pump.driver, {}
        driver.fence(layer.lane.stream)         # the decoder may still be writing this picture
        if path in self.sitings:
            # Without a change of colour along a row it makes no difference where the samples lie: black and white, a plain title.
            chroma, pitch = layer.frame.planes[1].buffer_ptr, layer.frame.planes[1].line_size
            driver.synchronize(layer.lane.stream)
            samples = driver.download(chroma, np.empty((h//2, pitch), np.uint8))[:, :w]
            if np.array_equal(samples[:, 2:], samples[:, :-2]):
                return None
        with self.lock:
            if self.sitings.get(path) is not None:
                return self.sitings[path]
            for left in (1, 0):
                layer.convert.set(12, left)
                layer.convert.run()
                driver.synchronize(layer.lane.stream)
                drawn[left] = driver.download(layer.picture, np.empty((h, w, 4), np.uint8)).tobytes()
            if path in self.sitings and drawn[1] == drawn[0]:
                return None                         # as plain as the one that was compared: nothing new to learn
            from .export_media import SequentialExportDecoder
            from .video_export import _painted_fit
            fit, key = _painted_fit(layer.cut.clip, w, h)
            decoder = SequentialExportDecoder(layer.cut.media, cancelled=layer.lane.halted)
            try:
                (width, height, pixels), _ = decoder.read(layer.cut.source(index), fit=fit, fit_key=key)
                wanted = bytes(pixels) if (width, height) == (w, h) else b''
            finally:
                decoder.close()
            left, centred = drawn[1] == wanted, drawn[0] == wanted
            self.sitings[path] = None if left and centred else 1 if left else 0 if centred else -1
            return self.sitings[path]


class CardLayer:
    """What ``StaticLane.painted`` offers (cut, texture, close) for one transformed cut."""
    KERNELS = ('nv12_to_bgra', 'spans', 'place')

    def __init__(self, lane, cut):
        from ..playback.video_compositor import layer_geometry
        pump, spec = lane.pump, lane.pump.spec
        self.lane, self.cut, self.frame = lane, cut, None
        w, h = self.size = spec['width'], spec['height']
        setup, fdx, fdy = placement(*layer_geometry(w, h, cut.clip, w, h), w, h, w, h)
        if getattr(lane, 'zoom_memory', None) is None:
            lane.zoom_memory = [pump.buffers.alloc(size) for size in (w*h*4, w*h*4, h*24)]
        self.picture, self.canvas, rows = lane.zoom_memory

        def call(name, width, height, *args, block=(32, 8)):
            return Launch(pump.driver, pump.kernels[name], width, height, args, block=block, stream=lane.stream)
        # PaintedLayer decodes through display_bgra's exact bilinear chroma conversion.
        color_range, matrix = spec['color_signature'][:2]
        self.convert = call('nv12_to_bgra', w, h, Pointer(0), Pointer(0), 0, Pointer(self.picture), w, h,
                            *conversion_integers(matrix, color_range), 1)
        self.spans = call('spans', h, 1, Pointer(rows), w, h, Placement(), block=(128, 1))
        self.spans.set(3, setup)
        self.place = call('place', w, h, Pointer(self.picture), w, h, Pointer(rows), fdx, fdy, Pointer(self.canvas))
        self.placed = False
        self.sited = False

    def show(self, frame):
        self.frame = frame
        y, uv = frame.planes
        self.convert.set(0, Pointer(y.buffer_ptr))
        self.convert.set(1, Pointer(uv.buffer_ptr))
        self.convert.set(2, y.line_size)

    def proved(self, proof, index):
        """Whether QPainter would give this picture and, once the source can tell, every later one of this cut."""
        if not self.sited:
            siting = proof.siting(self, index)
            if siting == -1 or not proof.pose(self):
                return False
            self.convert.set(12, 1 if siting is None else siting)
            self.sited = siting is not None
            self.placed = False
        return True

    def texture(self, _index):
        self.convert.run()
        if not self.placed:
            self.spans.run()
            self.placed = True
        self.place.run()
        return self.canvas, self.size[0], 0, 0

    def close(self):
        self.frame = None
