"""Shape overlays above an unmodified base. Unsupported stacks keep the reference compositor."""
from math import ceil, floor

import numpy as np

from ..playback import content_layer
from ..timeline.clip_time_mapper import project_to_source_exact
from ..timeline.video_keyframes import sampled_transform
from .cuda_driver import Pointer
from .export_filtergraph import _DEFAULTS, _transform


def stack(graph, width, height):
    """Return (base, overlays) in the same order as video_export._composition_plan."""
    tracks = sorted(graph['video_tracks'], key=lambda t: (t.get('z_index', 0), t.get('id', '')))
    clips = [c for t in tracks if t.get('enabled', True) for c in t['clips'] if c.get('enabled', True)]
    if not 2 <= len(clips) <= 9:
        return None
    base, *layers = clips
    base_fx = base.get('effects') or {}
    if (_transform(base) != _DEFAULTS or base.get('envelopes')
            or base_fx.keys() - {'blendMode', 'chromaKey', 'redactions', 'object_masks'}
            or base_fx.get('blendMode', 'normal') != 'normal' or (base_fx.get('chromaKey') or {}).get('enabled')
            or base_fx.get('redactions') or base_fx.get('object_masks')):
        return None
    assets = {a['asset_id']: a.get('video_metadata') or {} for a in graph.get('media_pool', ())}
    if assets.get(base['asset_id'], {}).get('has_video') is False:
        return None
    for layer in layers:
        meta = assets.get(layer['asset_id'], {})
        fx = layer.get('effects') or {}
        if ((meta.get('generator') or {}).get('kind') != 'shape' or meta.get('has_video') is False
                or (meta.get('width'), meta.get('height')) != (width, height)
                or fx.keys() - {'contentLayer', 'video_keyframes', 'blendMode', 'chromaKey'}
                or fx.get('blendMode', 'normal') != 'normal' or (fx.get('chromaKey') or {}).get('enabled')
                or (fx.get('contentLayer') or {}).get('kind') != 'shape'
                or layer.get('envelopes') or (layer.get('transform') or {}).keys() - _DEFAULTS.keys()
                or (fx.get('video_keyframes') or {}).keys() - (_DEFAULTS.keys() - {'fit_mode'})):
            return None
    return base, layers


def sequential_stack(graph, width, height):
    """The static caption kernel accepts one active texture per output frame."""
    parts = stack(graph, width, height)
    if not parts:
        return None
    base, layers = parts
    ordered = sorted(layers, key=lambda layer: layer['timeline_in_ms'])
    if any(a['timeline_out_ms'] > b['timeline_in_ms'] for a, b in zip(ordered, ordered[1:])):
        return None
    return base, ordered


def travel(clip, width, height):
    """Constant viewport for a still drawing in linear translation, including off-canvas ink."""
    curves = clip['effects'].get('video_keyframes') or {}
    if (not curves or curves.keys() - {'position_x', 'position_y'} or content_layer.moves(clip['effects'])
            or any(v != _DEFAULTS[k] for k, v in _transform(clip).items()
                   if k not in ('position_x', 'position_y', 'opacity'))):
        return None
    padding = []
    for key, pixels in [('position_x', width), ('position_y', height)]:
        points = curves.get(key) or [[0, _transform(clip)[key], 'linear']]
        if any(len(p) > 2 and p[2] != 'linear' for p in points):
            return None
        padding.append(ceil(max(abs(p[1] - .5) for p in points) * pixels) + 3)
    px, py = padding
    w, h = width + 2*px, height + 2*py
    if w*h > min(width*height*2, 16777216) or max(w, h) > 8192:
        return None
    return (-px/width, -py/height, w/width, h/height, w, h)


def path_region(clip, width, height):
    """For simple animated fills, the Bezier control hull bounds every painted sample.

    Take the union over all linear morph keys. A static crop keeps exactly the
    original pixel grid. Anything that can spread ink or overshoot stays full size.
    """
    fx = clip['effects']
    if (fx.get('video_keyframes') or not content_layer.moves(fx)
            or any(v != _DEFAULTS[k] for k, v in _transform(clip).items() if k != 'opacity')):
        return None
    doc = fx['contentLayer']['doc']
    if tuple(doc['size']) != (width, height) or doc.get('shutter'):
        return None
    xs, ys = [], []
    for item in doc['items']:
        if (item.get('ops') or item.get('feather') or item['stroke']['on'] or item.get('keys')
                or item['fill'].get('gradient') or item.get('anims')):
            return None
        for source in item['paths']:
            if source.get('type') != 'path':
                return None
            keys = source.get('keys') or [(0, source, 'linear')]
            for _, path, curve in keys:
                if curve != 'linear':
                    return None
                for point in path['pts']:
                    xs.extend(point[::2])
                    ys.extend(point[1::2])
    if not xs:
        return None
    x, y = max(0, floor(min(xs))-4), max(0, floor(min(ys))-4)
    w, h = min(width, ceil(max(xs))+4)-x, min(height, ceil(max(ys))+4)-y
    if w <= 0 or h <= 0 or w*h > width*height*.65:
        return None
    return x, y, w, h


class Overlay:
    """One bounded device buffer per layer and lane. Never modify a buffer still in flight."""

    def __init__(self, lane, clip):
        self.lane, self.clip = lane, clip
        self.spec = lane.pump.spec
        self.w, self.h = self.spec['width'], self.spec['height']
        self.view = travel(clip, self.w, self.h)
        self.still = not content_layer.moves(clip['effects']) and not clip['effects'].get('video_keyframes')
        self.region = path_region(clip, self.w, self.h)
        self.pointer = None

    def picture(self, source_ms, pose):
        from PySide6.QtGui import QImage, QPainter
        from ..playback.video_compositor import layer_geometry
        from .video_export import paint_layer
        from .cuda_effect_route import Unsupported
        w, h = self.w, self.h
        effects = self.clip['effects']
        layer = dict(self.clip, transform=pose)
        view = self.view
        if self.region:
            x, y, rw, rh = self.region
            view = (x/w, y/h, rw/w, rh/h, rw, rh)
        if view is None:
            view = content_layer.viewport(effects, *layer_geometry(w, h, layer, w, h), w, h)
        blank = ((w, h, None), {})
        result = content_layer.frame_bytes(blank, effects, float(source_ms), view=view,
                                           frame_ms=float(1000/self.spec['rate']) * self.clip.get('playback_rate', 1.))
        if result is blank:
            raise Unsupported('shape')
        (fw, fh, data), receipt = result
        image = QImage(data, fw, fh, fw*4, QImage.Format_ARGB32)
        size = (w, rh) if self.region else self.view[-2:] if self.view else (w, h)
        canvas = QImage(*size, QImage.Format_ARGB32_Premultiplied)
        if canvas.isNull() or image.isNull():
            raise Unsupported('shape')
        canvas.fill(0)
        with QPainter(canvas) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            if self.view or self.region:
                painter.setOpacity(max(0., min(1., pose.get('opacity', 1.))))
                painter.drawImage(x if self.region else 0, 0, image)
            else:
                paint_layer(painter, w, h, image, dict(layer, **receipt), source_ms=source_ms)
        return canvas

    def texture(self, clock):
        if not self.clip['timeline_in_ms'] <= clock*1000 < self.clip['timeline_out_ms']:
            return 0, 0, 0, 0
        source_ms = project_to_source_exact(self.clip, clock)*1000
        pose = sampled_transform(self.clip.get('transform') or {}, self.clip['effects'], source_ms)
        pump = self.lane.pump
        w, h = self.w, self.h
        if self.pointer is None or not (self.still or self.view):
            image = self.picture(source_ms, pose)
            pixels = np.frombuffer(image.constBits(), np.uint8)
            if self.pointer is None:
                # One full-size texture. The untouched rows stay transparent for the entire clip.
                self.pointer = (pump.buffers.upload(np.zeros(w*h*4, np.uint8)) if self.region
                                else pump.buffers.alloc(pixels.nbytes))
            offset = self.region[1]*w*4 if self.region else 0
            pump.driver.upload(self.pointer + offset, pixels)
            pump.driver.synchronize()  # the consuming lane has a non-blocking stream
        dx = dy = 0
        fw = w
        if self.view:
            fw, fh = self.view[-2:]
            dx = round(((fw-w)/2 - (pose.get('position_x', .5)-.5)*w)*256)
            dy = round(((fh-h)/2 - (pose.get('position_y', .5)-.5)*h)*256)
            if not (0 <= dx < (fw-w)*256 and 0 <= dy < (fh-h)*256):
                from .cuda_effect_route import Unsupported
                raise Unsupported('shape_bounds')
        return self.pointer, fw, dx, dy

    def draw(self, clock):
        pointer, pitch, dx, dy = self.texture(clock)
        if pointer:
            pump = self.lane.pump
            pump.driver.launch(pump.kernels['shape_over'], self.w, self.h, Pointer(self.lane.bgra),
                               self.w, self.h, Pointer(pointer), pitch, dx, dy, stream=self.lane.stream)
