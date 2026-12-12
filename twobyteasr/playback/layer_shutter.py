"""Motion blur of a shape or text layer: the shutter that stays open for part of a project frame (2026-12-11, M5).

``effects['contentLayer']['doc']['shutter']`` is the shutter angle, 0-360; a layer without it is as sharp as it
always was. Two movements are averaged, each by itself:

* the drawing's own (keyframes inside the document): ``drawing`` draws several moments and takes their mean;
* the layer's (its transform, parents included): ``samples`` gives the places it passes while the shutter is open
  and ``along`` the mean of the picture drawn at each, with the rule the adjustment layer's shutter has
  (``adjustment_transform.spread``). A layer in 3D space has none of this second part.

Both are centred on the frame, as in After Effects, and depend on the moment, the frame's length and the size alone,
so the pause, the playback and the export show the same blur. The means are taken with the colour multiplied by its
transparency; otherwise the clear part of a picture would darken the edges.
"""
from __future__ import annotations

import os
import threading

import numpy as np

KEY = 'shutter'
FEW, MANY = 3, 15       # moments of a drawing; the few are among the many
STEP = 32               # levels: where neighbouring ones of the few differ by more than this, many are drawn
_BYTES = 128*1024**2    # of pictures being drawn at a time
_lock = threading.Lock()
_crew = None


def angle_of(effects) -> float:
    """The shutter angle of a clip's shape or text layer, 0 for every other clip."""
    from .content_layer import KEY as CONTENT
    value = effects.get(CONTENT) if hasattr(effects, 'get') else None
    doc = value.get('doc') if hasattr(value, 'get') else None
    angle = doc.get(KEY) if hasattr(doc, 'get') else None
    return min(360., max(0., float(angle))) if isinstance(angle, (int, float)) and angle == angle else 0.


def frame_of(layer) -> float:
    """One project frame in the layer's source time; 0 where no shutter is open (``frame_ms`` is set only there)."""
    return float(layer.get('frame_ms') or 0.)*float(layer.get('playback_rate') or 1.)


def samples(pose, effects, frame_ms, aspect):
    """The places a layer passes while its shutter is open, or None when it stands still. ``pose(offset_ms)``
    gives it at an offset on the project clock, parents included."""
    angle = angle_of(effects)
    if angle <= 0 or frame_ms <= 0:
        return None
    from ..timeline import layer3d
    from . import layer_crop
    from .adjustment_transform import spread
    from .content_layer import KEY as CONTENT
    from .video_compositor import layer_geometry
    if layer3d.enabled(effects) or layer3d.is_space(pose(0.)['transform']):
        return None
    width, height = max(.01, float(aspect))*1000, 1000.
    source = effects[CONTENT]['doc'].get('size') or (width, height)
    crop = {name: effects[name] for name in (layer_crop.KEY,) if name in effects}

    def corners(layer):
        local, matrix = layer_geometry(width, height, layer, *source)
        return [matrix.map(x, y) for x, y in ((local.left(), local.top()), (local.right(), local.top()),
                                              (local.right(), local.bottom()), (local.left(), local.bottom()))]
    return spread(lambda offset: dict(pose(offset), effects=crop), frame_ms*angle/360, corners)


def with_motion(fx, motion, effects):
    """A layer's ``transition_fx`` with the places it passes. A picture that moves needs the rest of the fx too
    (``paint_with_effects`` draws it); one that stands still needs none that only said so."""
    from .adjustment_transform import is_adjustment
    if is_adjustment(effects):
        return dict(fx or {}, motion=motion)
    from ..timeline.studio_transitions import IDENTITY_FX
    rest = {name: value for name, value in (fx or {}).items() if name != 'motion'}
    if motion:
        return dict(IDENTITY_FX, **rest) | dict(motion=motion)
    return {} if rest == IDENTITY_FX else rest


def along(image, motion, size, visible):
    """(picture, its rectangle) of ``image`` averaged over the places in ``motion``, in canvas pixels, or None when
    none of them lies in ``visible``."""
    import cv2
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QTransform
    from .adjustment_transform import _view, _warp, canvas_matrix
    from .video_compositor import layer_geometry
    premultiplied = QImage.Format.Format_ARGB32_Premultiplied
    source = image if image.format() == premultiplied else image.convertToFormat(premultiplied)
    pixels = np.frombuffer(source.constBits(), np.uint8).reshape(source.height(), source.bytesPerLine())
    pixels = pixels[:, :source.width()*4].reshape(source.height(), source.width(), 4)
    x, y, wide, high = cv2.boundingRect(cv2.extractChannel(pixels, 3))
    if not wide or not high:
        return None
    painted = np.ascontiguousarray(pixels[y:y+high, x:x+wide])
    places = []
    for layer in motion:
        local, matrix = layer_geometry(*size, layer, image.width(), image.height())
        places.append(canvas_matrix(local, matrix, image.width(), image.height()))
    region = QRectF()
    for place in places:
        region = region.united(place.mapRect(QRectF(x, y, wide, high)))
    region = region.adjusted(-1, -1, 1, 1).intersected(visible).toAlignedRect()
    if region.isEmpty():
        return None
    total = np.zeros((region.height(), region.width(), 4), np.uint16)
    for place in places:
        moved = QTransform.fromTranslate(x, y)*place*QTransform.fromTranslate(-region.x(), -region.y())
        total = cv2.add(total, _warp(painted, moved, 'black', opaque=False, size=(region.width(), region.height())),
                        dtype=cv2.CV_16U)
    result = QImage(region.size(), premultiplied)
    _view(result)[:] = cv2.convertScaleAbs(total.reshape(region.height(), -1), alpha=1/len(places)).reshape(total.shape)
    return result, QRectF(region)


# ---------------------------------------------------------------- the drawing's own movement

def drawing(draw, describe, source_ms, open_ms, width, height):
    """The mean of the drawing over ``open_ms`` round ``source_ms`` as straight BGRA bytes, or None when it does not
    change. ``describe(ms)`` is what the kernel is told of one moment, ``draw(text, layout)`` its picture."""
    def moment(index, count):
        return describe(source_ms+open_ms*((index+.5)/count-.5))
    few = [moment(index, FEW) for index in range(FEW)]
    if few[0] == few[1] == few[2]:
        return None
    import cv2
    pictures = list(_drawn(draw, few, width, height))
    total, count = _Sum(width, height), FEW
    for picture, box in pictures:
        total.add(picture, box)
    x, y, wide, high = total.box
    here = [picture[y:y+high, x:x+wide] for picture, _box in pictures]
    if wide and max(cv2.norm(one, other, cv2.NORM_INF) for one, other in zip(here, here[1:])) > STEP:
        share, count = MANY//FEW, MANY
        for picture, box in _drawn(draw, [moment(index, MANY) for index in range(MANY) if index % share != share//2], width, height):
            total.add(picture, box)
    return total.straight(count)


def _pool():
    global _crew
    with _lock:
        if _crew is None:
            from concurrent.futures import ThreadPoolExecutor
            _crew = ThreadPoolExecutor(max_workers=max(1, min(8, (os.cpu_count() or 2)-1)), thread_name_prefix='content-shutter')
        return _crew


def _drawn(draw, texts, width, height):
    """(picture, the box of what is painted) of ``texts`` in turn, a few drawn side by side (the kernel lets go of
    the interpreter)."""
    import cv2

    def one(text):
        picture = np.frombuffer(draw(text, 'rgba_premul'), np.uint8).reshape(height, width, 4)
        left, top, wide, high = cv2.boundingRect(picture.reshape(height, width*4))      # in bytes across
        return picture, (left//4, top, (left+wide+3)//4-left//4, high)
    ahead = max(2, min(8, _BYTES//max(1, width*height*4)))
    waiting = []
    try:
        for text in texts:
            waiting.append(_pool().submit(one, text))
            if len(waiting) >= ahead:
                yield waiting.pop(0).result()
        while waiting:
            yield waiting.pop(0).result()
    finally:
        for left in waiting:
            left.cancel()


class _Sum:
    """Premultiplied RGBA pictures added up, and the box they cover together."""

    def __init__(self, width, height):
        self.pixels, self.box = np.zeros((height, width, 4), np.float32), (0, 0, 0, 0)

    def add(self, picture, box):
        import cv2
        x, y, wide, high = box
        if not wide or not high:
            return
        part = np.ascontiguousarray(picture[y:y+high, x:x+wide])
        cv2.accumulate(part, self.pixels[y:y+high, x:x+wide])
        left, top, across, down = self.box
        if across:
            right, bottom = max(x+wide, left+across), max(y+high, top+down)
            x, y = min(x, left), min(y, top)
            wide, high = right-x, bottom-y
        self.box = x, y, wide, high

    def straight(self, count):
        """Their mean as straight BGRA bytes."""
        height, width = self.pixels.shape[:2]
        x, y, wide, high = self.box
        result = np.zeros((height, width, 4), np.uint8)
        part = self.pixels[y:y+high, x:x+wide]
        alpha = part[..., 3:]
        shown = np.rint(alpha/count)
        colour = np.minimum(np.rint(part[..., 2::-1]*255/np.maximum(alpha, 1.)), 255)
        result[y:y+high, x:x+wide, :3] = colour*(shown > 0)
        result[y:y+high, x:x+wide, 3:] = shown
        result.flags.writeable = False
        return memoryview(result).cast('B')
