"""The puppet's picture in the four picture outputs: pause preview, playback, colour snapshots, export.

Each output calls these hooks between decoding a layer and its masks. Without ``effects['puppet']``
they return what they were given, the very object, and import nothing of ``twobyteasr.puppet``.
With one they hand ``puppet/picture.py`` a read-only BGRA view of the layer, or, for painters that read
only its size (the engine's, ``picture.reads_pixels``), an array of that size holding no pixels, and turn
the painter's answer back into the caller's QImage format (one copy or conversion) or into frame bytes
(a read-only buffer over the painter's array, not a copy). Callers go through the module attribute
(``puppet_layer.layer_picture(...)``) so tests can replace it. A hook never raises: an exception inside
one is logged once per hook and exception type, and the layer keeps its source picture.

``scale`` asks the painter for a smaller picture, ``round(side * scale)`` pixels a side (at least 1): the
document, its pins and its physics are in document units, so only the drawn size changes. What the hook hands
back then has that size, while a layer whose painter drew nothing keeps the picture it came with. The layer
is placed by its own size, never by the raster's (``picture_size`` in the layers of the playback thread and
the export), so both stand on the same spot. Who may ask for less, and how much less, is
``playback/puppet_size.py``'s business.

A hook that hands back what it was given drew nothing (``drawn``): the painter was warming up, resting,
too slow, cancelled or answered "use the source". Such a picture is never cached; ``picture_key`` is the
key a cache may keep a layer's picture under, and ``frame_key`` the one it may look a drawn picture up
by. ``watch`` repaints a paused picture showing a puppet once the preview painter is ready again.

A puppet's picture, its still and its drawn frames alike, has transparent margins around it. What is made
from the lowest picture of the canvas takes the part without them: ``backdrop_picture``. What the user takes
hold of on the canvas stands around that part too: ``handle_box``, ``handle_outline``.
"""
from __future__ import annotations

import threading
import weakref
from collections.abc import Mapping

import numpy as np
from PySide6.QtCore import QCoreApplication, QObject, QRectF, Qt, Signal, Slot
from PySide6.QtGui import QImage, QPolygonF, QTransform
from shiboken6 import isValid

KEY = 'puppet'
FAILED = ('failed',)        # frame_key when working the key out raised: not None, and never a real key
INVALID = ('invalid',)      # frame_key of a puppet key that binds nothing: the source picture, every time
UNCACHED = ('uncached',)    # picture_key of a picture the painter did not draw: keep it nowhere
UNIT = QRectF(0., 0., 1., 1.)   # a whole picture in its own fractions
_ARGB32 = QImage.Format.Format_ARGB32
_warned: set = set()        # (hook, exception type) already logged


def has_puppet(effects) -> bool:
    return isinstance(effects, Mapping) and KEY in effects


def drawn(before, after) -> bool:
    """Whether a hook drew: it hands back the very object it was given when it did not."""
    return after is not before


def picture_part(width: int, height: int) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the picture on a puppet's sheet of this size. The margins are a quarter of the
    picture a side (``puppet.document.new_document``), a sixth of the sheet: to the pixel on a whole sheet, to
    half a one on a smaller frame, unless both its sides divide by six (``puppet_size.whole_margins``)."""
    left, top = (width+2)//6, (height+2)//6
    return left, top, width-2*left, height-2*top


def backdrop_picture(image: QImage, effects) -> QImage:
    """What the canvas background is made from under this layer, or its colours are taken from: the very
    ``image``, and of a puppet's the picture without its margins, which would be dark sides in it."""
    return image.copy(*picture_part(image.width(), image.height())) if has_puppet(effects) else image


def handle_box(box: QRectF, local: QRectF, effects) -> QRectF:
    """What the canvas' handles stand around and the pointer grabs: the very ``box``, and of a puppet's the part of
    it on the picture. ``local`` is the rectangle of the whole sheet, ``box`` what a crop leaves of it."""
    if not has_puppet(effects):
        return box
    wide, high = local.width()/6, local.height()/6          # ``picture_part`` to less than a pixel of the source
    part = local.adjusted(wide, high, -wide, -high).intersected(box)
    return box if part.isEmpty() else part                  # cropped to a piece of the margin: that piece


def handle_outline(outline: QPolygonF, effects) -> QPolygonF:
    """``handle_box`` for a layer in space: ``outline`` is the whole sheet's as the camera sees it, so a place on
    it is found in perspective. The very ``outline`` without a puppet."""
    if not has_puppet(effects) or outline.size() < 4:
        return outline
    seen = QTransform.squareToQuad(QPolygonF([outline[corner] for corner in range(4)]))
    if seen is None:
        return outline
    part = handle_box(UNIT, UNIT, effects)
    return seen.map(QPolygonF([part.topLeft(), part.topRight(), part.bottomRight(), part.bottomLeft()]))


def _failed(hook: str, exc: Exception) -> None:
    if (hook, type(exc)) in _warned:
        return
    _warned.add((hook, type(exc)))
    import logging          # failures only: a project without puppets loads nothing more
    logging.getLogger(__name__).warning('木偶接入点 %s 出错，这一层用原图：%r', hook, exc, exc_info=exc)


class _Pinned:
    """Owner of a read-only view of ``image``'s pixels: the view keeps ``image`` alive. It protects a
    painter that answers after its caller stopped waiting only when ``image`` owns its pixels and nobody
    else holds it, so ``layer_picture`` pins its own converted or deep-copied picture, never the
    caller's (a layer picture is often a QImage over a decoder's bytes that the caller frees)."""

    def __init__(self, image: QImage):
        self.image = image
        address = np.frombuffer(image.constBits(), np.uint8).ctypes.data
        self.__array_interface__ = {'version': 3, 'typestr': '|u1', 'data': (address, True),
                                    'shape': (image.height(), image.width(), 4),
                                    'strides': (image.bytesPerLine(), 4, 1)}


def scaled_size(width: int, height: int, scale: float) -> tuple[int, int]:
    """The size the painter is asked for: ``scale`` of each side, at least one pixel."""
    return max(1, round(width * scale)), max(1, round(height * scale))


def video_texture(effects):
    record = effects.get(KEY) if isinstance(effects, Mapping) else None
    return isinstance(record, Mapping) and record.get('video') is True


def sheet_size(effects, w, h):
    """The actual sheet, including rounded margins, even when a smaller preview was requested."""
    return (w + 2 * round(w / 4), h + 2 * round(h / 4)) if video_texture(effects) else (w, h)


_cutouts = threading.local()


def _video_source(image, effects, source_ms, source_size):
    """Cut the decoded frame in its own coordinates. A SAM trajectory may hold thousands of keys."""
    records = effects.get('object_masks')
    if records:
        from ..timeline.object_masks import ObjectMask
        from .masked_picture import masked_picture
        cache = getattr(_cutouts, 'cache', None)
        if cache is None or cache[0] is not records:
            cache = _cutouts.cache = (records, tuple(ObjectMask.from_dict(m) for m in records if m.get('use') == 'cutout'))
        if cache[1]:
            image = masked_picture(image, cache[1], source_ms, source_size=source_size)
    chroma = effects.get('chromaKey') or {}
    if chroma.get('enabled'):
        from .video_compositor import apply_chroma_key
        image = apply_chroma_key(image, chroma)
    return image


def _video_frame(image, effects, source_ms, purpose, scale, cancelled=None, source_size=None):
    """Interpolate premultiplied colour with coverage so hidden background never leaks through an edge."""
    source = _video_source(image, effects, source_ms, source_size)
    premultiplied = source is not image
    fmt = QImage.Format_ARGB32_Premultiplied if premultiplied else _ARGB32
    pixels = np.asarray(_Pinned(source.convertToFormat(fmt)))
    out = _warp_video(pixels, effects, source_ms, purpose, scale, cancelled, premultiplied=premultiplied)
    if not premultiplied:
        return out
    h, w = out.shape[:2]
    result = QImage(out.data, w, h, w*4, fmt)
    return np.asarray(_Pinned(result.convertToFormat(_ARGB32)))


def _warp_video(pixels, effects, source_ms, purpose, scale, cancelled=None, *, premultiplied=False):
    """Only the UV map is cached. Every repaint samples the caller's current decoded picture."""
    import cv2
    from ..puppet import picture
    h, w = pixels.shape[:2]
    left, top = round(w / 4), round(h / 4)
    wide, high = scaled_size(w + 2 * left, h + 2 * top, scale)
    blank = picture.size_only(high, wide)
    uv = picture.puppet_picture(blank, effects, source_ms, purpose=purpose, cancelled=cancelled)
    if uv is blank:
        if purpose == 'export':
            raise RuntimeError('动态视频木偶未能生成变形网格')
        still = cv2.copyMakeBorder(pixels, top, top, left, left, cv2.BORDER_CONSTANT)
        return cv2.resize(still, (wide, high)) if scale != 1 else still
    coords = np.ascontiguousarray(uv).view('<u2').reshape(high, wide, 2).astype(np.float32)
    outside = coords[..., 0] == 0
    coords -= 1.
    coords[..., 0] *= w / 65534.
    coords[..., 1] *= h / 65534.
    coords -= .5
    out = cv2.remap(pixels, coords, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    if getattr(uv, 'opacity', 1.) < 1.:
        # A masked frame is premultiplied during filtering. Apply opacity to all its channels.
        if premultiplied:
            out = cv2.convertScaleAbs(out, alpha=uv.opacity)
        else:
            out[..., 3] = np.rint(out[..., 3] * uv.opacity).astype(np.uint8)
    out[outside] = 0
    return out


def layer_picture(image: QImage, effects, source_ms, *, purpose: str = 'preview', scale: float = 1., source_size=None) -> QImage:
    """The layer's picture: the very ``image`` unless the painter is asked and draws. The pixels are
    copied only when the painter will be asked and reads them, never for a bad binding or a lane that is
    resting; the painter's picture comes back in ``image``'s format through one copy or one conversion.
    ``scale`` below 1: a smaller picture (see the module's text)."""
    if not has_puppet(effects):
        return image
    try:
        from ..puppet import picture
        if video_texture(effects) and not image.isNull():
            out = _video_frame(image, effects, source_ms, purpose, scale, source_size=source_size)
            h, w = out.shape[:2]
            return QImage(out.data, w, h, w*4, _ARGB32).copy()
        if image.isNull() or not picture.would_ask(effects, purpose):
            return image
        size = image.width(), image.height()
        asked = size if scale == 1 else scaled_size(*size, scale)
        if picture.reads_pixels():
            if asked != size:
                source = image.scaled(*asked, Qt.AspectRatioMode.IgnoreAspectRatio,
                                      Qt.TransformationMode.SmoothTransformation).convertToFormat(_ARGB32)
            else:
                source = image.copy() if image.format() == _ARGB32 else image.convertToFormat(_ARGB32)
            pixels = np.asarray(_Pinned(source))
        else:
            pixels = picture.size_only(asked[1], asked[0])
        out = picture.puppet_picture(pixels, effects, source_ms, purpose=purpose)
        if not drawn(pixels, out):
            return image
        out = np.ascontiguousarray(out)
        height, width = out.shape[:2]
        painted = QImage(out.data, width, height, width * 4, _ARGB32)       # over the painter's array
        # A conversion makes an image of its own; the same format needs the copy.
        return painted.copy() if image.format() == _ARGB32 else painted.convertToFormat(image.format())
    except Exception as exc:
        _failed('layer_picture', exc)
        return image


def _smaller(pixels: np.ndarray, width: int, height: int) -> np.ndarray:
    """A BGRA picture at another size, for painters that read pixels."""
    image = QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.shape[1] * 4, _ARGB32)
    return np.asarray(_Pinned(image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation).convertToFormat(_ARGB32)))


def frame_bytes(result, effects, source_ms, *, purpose: str = 'export', cancelled=None, scale: float = 1.):
    """``result`` is ``((width, height, BGRA bytes), receipt)``; the painter may add transparency. A drawn
    frame's bytes are a read-only buffer over the painter's array (it does not write into it again).
    ``cancelled``: the export's cancel check; once it is true the wait ends and ``result`` comes back.
    ``scale`` below 1: a smaller frame, its width and height with it (see the module's text)."""
    if not has_puppet(effects):
        return result
    try:
        from ..puppet import picture
        (width, height, data), receipt = result
        if video_texture(effects):
            image = QImage(data, width, height, width*4, _ARGB32)
            pixels = _video_frame(image, effects, source_ms, purpose, scale, cancelled)
            h, w = pixels.shape[:2]
            return (w, h, memoryview(pixels.reshape(-1)).toreadonly()), dict(
                receipt, source_opaque=False, exclusive_bgra=False)
        asked = (width, height) if scale == 1 else scaled_size(width, height, scale)
        if picture.reads_pixels():
            pixels = np.frombuffer(data, np.uint8).reshape(height, width, 4)
            if asked != (width, height):
                pixels = _smaller(pixels, *asked)
        else:
            pixels = picture.size_only(asked[1], asked[0])
        out = picture.puppet_picture(pixels, effects, source_ms, purpose=purpose, cancelled=cancelled)
        if not drawn(pixels, out):
            return result
        flat = memoryview(np.ascontiguousarray(out).reshape(-1)).toreadonly()
        return (*asked, flat), dict(receipt, source_opaque=False)
    except Exception as exc:
        if video_texture(effects):
            raise
        _failed('frame_bytes', exc)
        return result


def frame_key(effects, source_ms) -> tuple | None:
    """What a picture of this layer depends on: None without a puppet, ``INVALID`` for a bad binding,
    ``FAILED`` when working it out raised; else id, doc, fps, frame, ``picture.renderer_identity()`` and a
    digest of the clip's performance data (None when it has none). It never says how the painter is doing
    and asks no lane: a cache keeps only what ``picture_key`` allows, so it may look a picture up by this.
    The digest is ``clip_binding.performance_digest``'s, worked out once per record and shared with the engine
    painter, so a picture is filed under the digest it was drawn with; it sees a record changed in place
    only once the record is replaced (writers replace it)."""
    if not has_puppet(effects):
        return None
    try:
        from ..puppet import clip_binding, picture
        found = clip_binding.binding(effects)
        if found is None:
            return INVALID
        fps = clip_binding.frame_rate(found)
        return (found['id'], found['doc'], fps, picture.frame_index(source_ms, fps), picture.renderer_identity(),
                clip_binding.performance_digest(found))
    except Exception as exc:
        _failed('frame_key', exc)
        return FAILED


def picture_key(effects, source_ms, before, after) -> tuple | None:
    """The key a cache may keep this layer's hooked picture under: ``before`` went into a hook and ``after``
    came out. None without a puppet (cache as ever); ``frame_key`` when the painter drew or the binding is
    invalid; ``UNCACHED`` when the painter did not draw or the key could not be worked out."""
    if not has_puppet(effects):
        return None
    if video_texture(effects):
        return UNCACHED
    key = frame_key(effects, source_ms)
    if key is INVALID or key is not FAILED and drawn(before, after):
        return key
    return UNCACHED


def graph_has_puppet(graph) -> bool:
    """Whether any clip of ``graph['video_tracks']`` has a puppet key."""
    tracks = graph.get('video_tracks') if isinstance(graph, Mapping) else None
    for track in tracks if isinstance(tracks, (list, tuple)) else ():
        clips = track.get('clips') if isinstance(track, Mapping) else None
        for clip in clips if isinstance(clips, (list, tuple)) else ():
            if isinstance(clip, Mapping) and has_puppet(clip.get('effects')):
                return True
    return False


class _Relay(QObject):
    """Takes ``picture.on_recovered`` for the preview lane over to the GUI thread and calls the watchers."""
    recovered = Signal()

    def __init__(self):
        super().__init__()
        # A notice is on its way: more before it arrives make no more repaints, and a second delivery of
        # one emit repaints nothing. Evidence (M1.2 task 0, 2026-12-10, PySide6 in the dev venv): a probe in
        # test_puppet_preview_hook counted one on_recovered call and one emit from the lane thread, yet
        # both deliver() and a second queued slot on the same signal ran twice, in about 1 run of 7.
        # tests/test_puppet_preview_hook.py::test_a_notice_handed_over_twice_repaints_once pins the flag.
        self.pending = False
        self.recovered.connect(self.deliver, Qt.ConnectionType.QueuedConnection)

    def notice(self, purpose: str) -> None:
        """``picture.on_recovered``, on a lane's thread."""
        if purpose == 'preview' and not self.pending and isValid(self):
            self.pending = True
            self.recovered.emit()

    @Slot()
    def deliver(self) -> None:
        if not self.pending:        # PySide sometimes hands a signal emitted on a plain Python thread over twice
            return
        self.pending = False
        for ref in list(_watchers):
            repaint = ref()
            owner = getattr(repaint, '__self__', None)
            if repaint is None or isinstance(owner, QObject) and not isValid(owner):
                _watchers.remove(ref)
                continue
            try:
                repaint()
            except Exception as exc:
                _failed('watch', exc)


_relay: _Relay | None = None    # made when a puppet is first shown
_watchers: list = []            # weak references to the repaint callables; GUI thread only


def watch(repaint) -> None:
    """Call ``repaint()`` on the GUI thread each time the preview painter becomes ready after warming up or
    resting. Call it from the GUI thread while a puppet is shown: the first call imports the painter module
    and connects to it, so a project without puppets connects nothing. Held weakly (a bound method as long
    as its object lives, and not after its Qt object is deleted); watching the same callable again is free."""
    global _relay
    try:
        ref = weakref.WeakMethod(repaint) if hasattr(repaint, '__self__') else weakref.ref(repaint)
        if ref not in _watchers:
            _watchers.append(ref)
        if _relay is not None and isValid(_relay):
            return
        from ..puppet import picture
        relay = _relay = _Relay()
        app = QCoreApplication.instance()
        if app is not None:
            relay.moveToThread(app.thread())         # delivered on the GUI thread, whoever made it
        picture.on_recovered(relay.notice)
    except Exception as exc:
        _failed('watch', exc)
