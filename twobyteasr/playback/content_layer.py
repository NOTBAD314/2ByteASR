"""Generated layer pictures (``effects['contentLayer']``) in the four picture outputs (2026-12-10, M1).

A clip with a ``contentLayer`` (a shape or a text layer; ``content_kinds`` lists what each kind brings)
shows a picture the Rust kernel draws instead of its decoded one. The pause preview, the playback thread, the
colour snapshot and the export all call these hooks right where they call the puppet's, between
decoding a layer and its masks, so the transform, parenting, masks, blend, 3D and nesting after them
treat the drawn picture as any other. The kernel draws at the size it is handed (the decoded picture's
size: the preview's smaller size while editing, the generator's full size when exporting), from one
still description per moment (the kind's ``describe``), so preview and export agree.

Callers go through the module attribute (``content_layer.layer_picture(...)``) so tests can replace
it, as with ``puppet_layer``; ``renderer`` replaces only the kernel. Pictures are kept by (document,
moment, size) for the next frame; a picture that failed is never kept and ``frame_key`` then answers
a key nobody stored under, so the next look draws it again.

The preview hooks never raise: a failure is logged once per hook and exception type and the layer
keeps its decoded picture (transparent for a shape generator). ``frame_bytes`` (export) raises
``Unavailable`` instead when the kernel is missing or cannot draw, so an export stops with a reason
rather than leaving a layer out.
"""
from __future__ import annotations

import itertools
import json
import math
import threading
from collections import OrderedDict
from collections.abc import Mapping
from contextlib import nullcontext

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from . import layer_shutter
from .content_kinds import KINDS, kind_of

KEY = 'contentLayer'
LAYOUT = 'bgra_straight'            # what QImage Format_ARGB32 and the export's frame bytes hold
PICTURES = 6                        # pictures kept (a 1080p one is 8 MB)
DOCUMENTS = 32                      # checked documents kept
_ARGB32 = QImage.Format.Format_ARGB32

renderer = None                     # tests: callable(frame_json, width, height, layout) -> buffer
# 2026-12-11 (M3): a layer being changed under the pen: callable(layer, digest, source_ms, width, height) -> QImage
# (ARGB32) or None for "not mine". Set by the 画笔 editor (studio.paint_live) while a stroke is painted in place;
# the previews ask it, ``frame_bytes`` (every export) never does, and nothing it gave is kept.
live = None
_lock = threading.Lock()
_documents: OrderedDict = OrderedDict()     # id(value) -> (value, layer, digest, animated, kind)
_pictures: OrderedDict = OrderedDict()      # (digest, moment, width, height) -> (QImage, buffer)
_failed: dict = {}                          # (digest, moment) -> failure number
_numbers = itertools.count(1)
_warned: set = set()


class Unavailable(RuntimeError):
    """The kernel that draws content layers is missing or failed (export only)."""


def has_content(effects) -> bool:
    return isinstance(effects, Mapping) and isinstance(effects.get(KEY), Mapping)


def _warn(hook: str, exc: Exception) -> None:
    if getattr(exc, 'quiet', False) or (hook, type(exc)) in _warned:     # quiet: a text layer's fonts are on their way
        return
    _warned.add((hook, type(exc)))
    import logging
    logging.getLogger(__name__).warning('动效内容图层 %s 出错：%r', hook, exc, exc_info=exc)


def _document(effects):
    """(layer, digest, animated, kind) of the clip's checked document, or None when it does not check out.
    Kept by the value's identity: documents are replaced, never changed in place (edits build new dicts)."""
    value = effects.get(KEY)
    with _lock:
        hit = _documents.get(id(value))
        if hit is not None and hit[0] is value:
            _documents.move_to_end(id(value))
            return None if hit[1] is None else hit[1:]
    kind = kind_of(value)
    layer = kind.layer_of(effects) if kind is not None else None
    found = None if layer is None else (layer, kind.digest(layer), kind.is_animated(layer), kind)
    with _lock:
        _documents[id(value)] = (value, *found) if found else (value, None, None, None, None)
        while len(_documents) > DOCUMENTS:
            _documents.popitem(last=False)
    return found


def moves(effects) -> bool:
    """Whether the layer's picture changes with time (it has keyframes)."""
    if not has_content(effects):
        return False
    found = _document(effects)
    return bool(found and found[2])


def _moment(found, source_ms, frame_ms=0.):
    """What of the time a picture depends on: the moment, and for how long round it the shutter is open."""
    if not found[2]:
        return 0.
    moment = getattr(found[3], 'moment', None)
    at = round(float(source_ms if moment is None else moment(found[0], float(source_ms))), 3)
    open_ms = round(float(frame_ms)*float(found[0]['doc'].get(layer_shutter.KEY) or 0.)/360, 4)
    return (at, open_ms) if open_ms > 0 else at


def module(call='render_shapes'):
    """The kernel when it can draw (``call`` is the drawing function a kind needs), else None."""
    from . import gpu_engine
    loaded = gpu_engine.module()
    if loaded is None or not hasattr(loaded, call):
        return None
    return loaded


def available() -> bool:
    return renderer is not None or module() is not None


def identity() -> str:
    """What draws the pictures: changes when one of the kernel's renderers does."""
    from . import gpu_engine
    loaded = gpu_engine.module()
    return ' '.join(f'{kind.engine}/{"test" if renderer is not None else getattr(loaded, kind.version, None)}'
                    for kind in KINDS.values())


def _drawer(kind):
    """``draw(text, width, height, layout)`` of the kernel (or of the tests) for this kind."""
    loaded = module(kind.call) if renderer is None else None
    if renderer is None and loaded is None:
        from ..i18n import tr
        raise Unavailable(tr('缺少动效内核（{call}），{title}画不出来；请重新构建或安装完整版本', call=f'twobyte_gpu.{kind.call}', title=tr(kind.title)))
    return renderer or getattr(loaded, kind.call)


def vector(effects):
    return has_content(effects) and effects[KEY].get('kind') in ('shape', 'text')


def viewport(effects, local, matrix, width, height):
    """The canvas in source fractions and its raster size. Never grow a buffer by the distance moved."""
    if not vector(effects) or renderer is not None or local.isEmpty():
        return None
    # These operations own source-space pixels, including the deliberate edge of a crop.
    from ..timeline import layer3d
    from . import layer_crop
    if (layer3d.enabled(effects) or layer_crop.of(effects) is not None
            or any(effects.get(k) for k in ('object_masks', 'redactions', 'puppet'))):
        return None
    inverse, ok = matrix.inverted()
    if not ok:
        return None
    visible = inverse.mapRect(QRectF(0, 0, width, height))
    if local.adjusted(-.001, -.001, .001, .001).contains(visible):
        return None
    sx = math.hypot(matrix.m11(), matrix.m12())
    sy = math.hypot(matrix.m21(), matrix.m22())
    # Include the two pixels used by the final bilinear sampling. Round outwards on the pixel grid.
    if min(sx, sy) <= 1e-8:
        return None
    x, y = math.floor(visible.left()*sx)-2, math.floor(visible.top()*sy)-2
    w, h = math.ceil(visible.right()*sx)+2-x, math.ceil(visible.bottom()*sy)+2-y
    limit = min(1., 8192/max(w, h), math.sqrt(16777216/(w*h)))
    return ((x/sx-local.left())/local.width(), (y/sy-local.top())/local.height(),
            w/sx/local.width(), h/sy/local.height(), max(1, round(w*limit)), max(1, round(h*limit)))


def drawing_box(local, view):
    if view is None:
        return local
    x, y, w, h, _, _ = view
    return QRectF(local.left()+x*local.width(), local.top()+y*local.height(), w*local.width(), h*local.height())


def _described(kind, layer, source_ms, view):
    text = kind.describe(layer, source_ms)
    if view is None:
        return text
    frame = json.loads(text)
    wide, high = frame['size']
    dx, dy = -view[0]*wide, -view[1]*high
    frame['size'] = [view[2]*wide, view[3]*high]
    if kind.name == 'shape':
        frame.update(dx=dx, dy=dy)  # applied AFTER all geometric operators
    else:
        frame['frame']['x'] += dx
        frame['frame']['y'] += dy
        if frame.get('path'):
            path = frame['path']['source']
            if path['type'] == 'path':
                path['pts'] = [[v + (dy if i % 2 else dx) for i, v in enumerate(pt)] for pt in path['pts']]
            else:
                path['cx'] += dx
                path['cy'] += dy
    return json.dumps(frame, ensure_ascii=False, separators=(',', ':'))


def _render(kind, layer, source_ms, width, height, view=None):
    return _drawer(kind)(_described(kind, layer, source_ms, view), width, height, LAYOUT)


def _blurred(kind, layer, source_ms, open_ms, width, height, view=None):
    """The drawing as it moves while the shutter is open, None when it stands still."""
    draw = _drawer(kind)
    return layer_shutter.drawing(lambda text, layout: draw(text, width, height, layout),
                                 lambda at: _described(kind, layer, at, view), float(source_ms), open_ms, width, height)


def _picture(found, source_ms, width, height, frame_ms=0., view=None):
    """(QImage over the kernel's buffer, buffer), kept for the next look; raises when drawing fails."""
    layer, digest, _animated, kind = found
    moment = _moment(found, source_ms, frame_ms)
    if view is not None:
        width, height = view[-2:]
    key = (digest, moment, width, height, view)
    with _lock:
        hit = _pictures.get(key)
        if hit is not None:
            _pictures.move_to_end(key)
            return hit
    try:
        buffer = _blurred(kind, layer, source_ms, moment[1], width, height, view) if isinstance(moment, tuple) else None
        if buffer is None:
            buffer = _render(kind, layer, source_ms, width, height, view)
        image = QImage(buffer, width, height, width * 4, _ARGB32)
        if image.isNull():
            raise ValueError(f'内核给的画面不能用（{width}×{height}）')
        # 2026-12-11 (M4): a clone stamp's film is still being read, the last frame stands in; the watcher asks again
        stood_in = getattr(kind, 'stood_in', None)
        if stood_in is not None and stood_in():
            with _lock:
                _failed[(digest, moment)] = next(_numbers)
            return image, buffer
    except Exception:
        with _lock:
            _failed[(digest, moment)] = next(_numbers)
            while len(_failed) > 64:
                _failed.pop(next(iter(_failed)))
        raise
    with _lock:
        _failed.pop((digest, moment), None)
        _pictures[key] = hit = (image, buffer)
        while len(_pictures) > PICTURES:
            _pictures.popitem(last=False)
    return hit


def _live_picture(found, source_ms, width, height):
    source = live
    return None if source is None else source(found[0], found[1], float(source_ms), width, height)


def layer_picture(image: QImage, effects, source_ms, *, purpose: str = 'preview', frame_ms: float = 0., view=None) -> QImage:
    """The layer's picture at ``source_ms``, drawn at ``image``'s size in ``image``'s format; the very
    ``image`` without a content layer, for a document that does not check out, or when drawing fails.
    ``frame_ms``: a project frame in the layer's source time, for a layer whose shutter is open."""
    if not has_content(effects):
        return image
    try:
        if image.isNull():
            return image
        found = _document(effects)
        if found is None:
            return image
        drawn = _live_picture(found, source_ms, image.width(), image.height()) if purpose == 'preview' and view is None else None
        if drawn is None:
            drawn, _buffer = _picture(found, source_ms, image.width(), image.height(), frame_ms, view)
        return drawn if image.format() == _ARGB32 else drawn.convertToFormat(image.format())
    except Exception as exc:
        _warn('layer_picture', exc)
        return image


def reads_films(effects) -> bool:
    """Whether drawing this layer reads pictures of other films (a paint layer's clone stamp): frames in order then."""
    return has_content(effects) and hasattr(kind_of(effects[KEY]), 'exact')


def frame_bytes(result, effects, source_ms, *, purpose: str = 'export', frame_ms: float = 0., view=None):
    """``result`` is ``((width, height, BGRA bytes), receipt)``: the drawn picture replaces the bytes
    (a read-only buffer the size of the decoded frame). Raises ``Unavailable`` when it cannot be drawn."""
    if not has_content(effects):
        return result
    (width, height, _data), receipt = result
    found = _document(effects)
    if found is None:
        return result
    try:
        with getattr(found[3], 'exact', nullcontext)():
            _image, buffer = _picture(found, source_ms, int(width), int(height), frame_ms, view)
    except Unavailable:
        raise
    except Exception as exc:
        from ..i18n import tr
        raise Unavailable(tr('{title}这一帧画不出来：{reason}', title=tr(found[3].title), reason=tr(str(exc)))) from exc
    if view is not None:
        receipt = dict(receipt, vector_view=view, picture_size=(width, height))
        width, height = view[-2:]
    return (width, height, buffer), dict(receipt, source_opaque=False, exclusive_bgra=False)


def frame_key(effects, source_ms, purpose: str = 'preview', frame_ms: float = 0.) -> tuple | None:
    """What a cached picture of this layer depends on: None without a content layer, ('invalid',) for a
    document that does not check out, ('failed', n) after drawing it failed (never stored under, so the
    next look draws again); else the document's digest and the moment (0 for a still layer)."""
    if not has_content(effects):
        return None
    try:
        found = _document(effects)
        if found is None:
            return ('invalid',)
        moment = _moment(found, source_ms, frame_ms)
        if live is not None and purpose == 'preview' and getattr(live, 'digest', None) == found[1]:
            return ('failed', next(_numbers))       # under the pen: another picture every time
        with _lock:
            number = _failed.get((found[1], moment))
        return ('failed', number) if number is not None else (found[1], moment)
    except Exception as exc:
        _warn('frame_key', exc)
        return ('failed', next(_numbers))


def cache_key(extra, effects, source_ms, frame_ms=0.):
    """``extra`` (a cache key part another hook worked out, e.g. ``puppet_layer.picture_key``) joined with
    this layer's ``frame_key``: ``extra`` itself without a content layer; ``puppet_layer.UNCACHED`` (keep
    nothing) when ``extra`` already is that or this layer's picture failed."""
    key = frame_key(effects, source_ms, frame_ms=frame_ms)
    if key is None:
        return extra
    from . import puppet_layer
    uncached = getattr(puppet_layer, 'UNCACHED', None)
    if key[0] == 'failed' or (uncached is not None and extra is uncached):
        return uncached if uncached is not None else ('failed', next(_numbers))
    return (extra, key)


def graph_has_content(graph) -> bool:
    """Whether any clip of ``graph['video_tracks']`` has a content layer."""
    tracks = graph.get('video_tracks') if isinstance(graph, Mapping) else None
    for track in tracks if isinstance(tracks, (list, tuple)) else ():
        clips = track.get('clips') if isinstance(track, Mapping) else None
        for clip in clips if isinstance(clips, (list, tuple)) else ():
            if isinstance(clip, Mapping) and has_content(clip.get('effects')):
                return True
    return False


def forget() -> None:
    """Drop every kept document and picture (tests, a rebuilt kernel)."""
    with _lock:
        _documents.clear()
        _pictures.clear()
        _failed.clear()
