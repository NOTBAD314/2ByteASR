"""Painting a layer cut out by another one: the one implementation behind every painter (2026-12-11, M4).

``timeline.clip_matte`` says who cuts whom and hands each layer its marks; this module does the
pixels for the paused preview, the playback thread, the colour snapshot, the foreground raster over
the captions and both export decoders, so that they cannot part ways.

A painter that meets a layer with a mark asks for a ``MatteFrame`` and walks ``passes(layers)``
instead of the layers themselves: first every layer that is a matte (a matte of a matte before the
one it cuts), then the stack from the bottom, without the layers that are only mattes. In the first
part ``paint`` collects the layer as it looks on the canvas, in the second it paints a layer that has
a matte:

1. the layer alone, onto a clear picture, with its own geometry and effects, without its opacity and
   blend mode;
2. times the matte, how opaque it is or how bright (Rec. 601 weights over black), or the rest to one
   when inverted;
3. onto the frame with the layer's opacity and blend mode.

A layer without marks is painted by the painter's own code as ever, and a frame without marks never
comes here (``Mattes.frame`` answers None).

An adjustment layer is limited rather than cut: the picture before and after it are mixed by the matte.

A 3D layer that has a matte, or is one, is drawn through the camera on its own and then used as the
flat picture that gives. It keeps its perspective, but no longer stands between the other 3D layers of
the frame: it lies at its own place in the stack, as After Effects draws it too. Without the engine it
is drawn flat, like any 3D layer then.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QImage, QPainter, QTransform

from ..timeline import clip_matte
from ..timeline.layer_placement import is_adjustment
from . import blend_modes

_OVER = QPainter.CompositionMode.CompositionMode_SourceOver
_IN = QPainter.CompositionMode.CompositionMode_DestinationIn
_OUT = QPainter.CompositionMode.CompositionMode_DestinationOut
_PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied


def marked(layers) -> bool:
    """Whether any of these layers has a matte or is one (two dictionary lookups a layer)."""
    return any(clip_matte.any_in(layer.get('effects')) for layer in layers)


def is_user(layer) -> bool:
    return clip_matte.USES in (layer.get('effects') or ())


def name_of(layer) -> str:
    return str(layer.get('clip_id') or layer.get('id') or '')


def together(layers, clip_id):
    """``clip_id``'s layer with the mattes it needs, for a view that shows one layer alone."""
    kept = {clip_id}
    for _round in layers:
        tokens = {use['source'] for layer in layers if name_of(layer) in kept
                  and (use := (layer.get('effects') or {}).get(clip_matte.USES))}
        more = {name_of(layer) for layer in layers
                if ((layer.get('effects') or {}).get(clip_matte.GIVES) or {}).get('id') in tokens} | kept
        if more == kept:
            break
        kept = more
    return [layer for layer in layers if name_of(layer) in kept]


def waiting(layers, present) -> bool:
    """Whether a matte that a present layer needs is in ``layers`` but has no picture yet (not in
    ``present``, a set of clip ids): the frame would show the layer uncut or not at all."""
    needed = _needed([layer for layer in layers if name_of(layer) in present], layers)
    return any(name_of(layer) not in present for layer in needed)


def needed_at(layers):
    """The ids of the matte layers the visible layers of one moment need."""
    return {name_of(layer) for layer in _needed([layer for layer in layers if not clip_matte.hidden(layer.get('effects'))], layers)}


def _needed(users, layers):
    """The matte layers behind ``users``, each after the mattes that cut it."""
    by_token = {}
    for layer in layers:
        given = (layer.get('effects') or {}).get(clip_matte.GIVES)
        if given:
            by_token.setdefault(given['id'], []).append(layer)
    ordered, seen = [], set()

    def visit(layer):
        use = (layer.get('effects') or {}).get(clip_matte.USES)
        for source in by_token.get(use['source'], ()) if use else ():
            if id(source) not in seen:
                seen.add(id(source))
                visit(source)
                ordered.append(source)
    for layer in users:
        visit(layer)
    return ordered


class Raster:
    """A premultiplied picture and where its top left corner lies on the frame."""
    __slots__ = ('image', 'x', 'y', '_bright')

    def __init__(self, image, x=0, y=0):
        self.image, self.x, self.y, self._bright = image, x, y, None

    def rect(self):
        return QRect(self.x, self.y, self.image.width(), self.image.height())

    def amounts(self, luma):
        """A picture whose alpha is how much the matte lets through."""
        if not luma:
            return self.image
        if self._bright is None:
            import cv2
            import numpy as np
            image = self.image
            pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            pixels = pixels[:, :image.width()*4].reshape(image.height(), image.width(), 4)
            # The picture is premultiplied: its colour is already the colour over black.
            grey = np.ascontiguousarray(cv2.cvtColor(pixels, cv2.COLOR_BGRA2GRAY))
            self._bright = QImage(grey.data, image.width(), image.height(), grey.strides[0],
                                  QImage.Format.Format_Alpha8).copy()
        return self._bright


class Mattes:
    """One per painter: keeps the matte of a still layer from frame to frame, and the composers that
    draw 3D layers which have a matte or are one."""

    def __init__(self, name, *, wait=True, ready=None):
        self.name, self._wait, self._ready = name, wait, ready
        self._composers: dict = {}
        self._kept: dict = {}           # clip id -> (what the picture depends on, its picture, Raster)

    def frame(self, layers, size, device, project_ms=None, part=None):
        """A ``MatteFrame`` for these layers, or None when none of them has to do with mattes. ``size``:
        the coordinates of the painter's geometry, ``device``: the frame in pixels, ``part``: the
        (x, y, width, height) of the canvas it holds when that is not all of it."""
        if not marked(layers):
            if self._kept:
                self._kept.clear()
            return None
        return MatteFrame(self, layers, size, device, project_ms, part)

    def composer(self, identity):
        from . import space_composer
        if identity not in self._composers:
            self._composers[identity] = space_composer.Composer(f'{self.name}-matte-{identity}', wait=self._wait,
                                                                ready=self._ready)
        return self._composers[identity]

    def release(self):
        for composer in self._composers.values():
            composer.release()
        self._composers.clear()
        self._kept.clear()


class MatteFrame:
    def __init__(self, owner, layers, size, device, project_ms, part=None):
        self._part = part or (0, 0, *size)
        self._owner, self._size, self._project_ms = owner, size, project_ms
        self._device = QRect(0, 0, int(device[0]), int(device[1]))
        present = {name_of(layer) for layer in layers}
        self._sources = _needed([layer for layer in layers if not clip_matte.hidden(layer.get('effects'))], layers)
        self.needed = {name_of(layer) for layer in self._sources}
        self._covers: dict = {}         # token -> Raster, the sources drawn so far
        self._absent: set = set()
        self.flat: list = []            # why 3D layers were drawn flat here, if they were
        for identity in set(owner._kept) - present:
            del owner._kept[identity]

    def passes(self, layers, *, idle=False):
        """(layer, whether it is drawn as a matte now) in the order to draw them. ``idle``: also the
        hidden mattes nothing uses at this moment (a monitor still wants to know where they are)."""
        rows = [(layer, True) for layer in self._sources]
        if idle:
            rows += [(layer, True) for layer in layers
                     if clip_matte.hidden(layer.get('effects')) and name_of(layer) not in self.needed]
        return rows + [(layer, False) for layer in layers if not clip_matte.hidden(layer.get('effects'))]

    def absent(self, layer) -> None:
        """This layer's picture is not there yet: what it cuts is left out of the frame."""
        given = (layer.get('effects') or {}).get(clip_matte.GIVES)
        if given and name_of(layer) in self.needed:
            self._absent.add(given['id'])

    # ---- painting

    def paint(self, painter, layer, as_matte, image, local, matrix, *, opacity, mode, fx=None, source_ms=None, stamp=None,
              space=None) -> bool:
        """Paint ``layer`` when it has to do with mattes; False when the painter's own code should.
        The arguments are what that code would draw it with, in the frame's pixels."""
        use = (layer.get('effects') or {}).get(clip_matte.USES)
        if not as_matte and use is None:
            return False
        if as_matte and name_of(layer) not in self.needed:
            return True
        record = dict(image=image, local=local, matrix=matrix, opacity=float(opacity), mode=mode, fx=fx or None,
                      size=(self._device.width(), self._device.height()))
        if is_adjustment(layer.get('effects')):
            if space is not None:
                space.add(layer, image, local, matrix, opacity=opacity, mode=mode, fx=fx, source_ms=source_ms, stamp=stamp,
                          limit=lambda brush, draw: self.limit(brush, layer, draw))
            else:
                from .space_composer import paint_flat
                self.limit(painter, layer, lambda: paint_flat(painter, record))
            return True
        cover = self._cover(use) if use is not None else None
        if as_matte:
            self._collect(layer, self._cut(self._alone(layer, record, cover, use, space, source_ms, stamp, faded=True), cover, use))
            return True
        if use['source'] in self._absent:
            return True
        raster = self._cut(self._alone(layer, record, cover, use, space, source_ms, stamp), cover, use)
        if raster is None:
            return True
        target = QRectF(raster.rect())
        if space is not None:
            blend = (layer.get('effects') or {}).get('blendMode', 'normal')
            space.add(dict(clip_id=name_of(layer), transform={}, effects=dict(blendMode=blend)), raster.image, target,
                      QTransform(), opacity=opacity, mode=mode)
            return True
        painter.save()
        painter.setOpacity(max(0., min(1., float(opacity))))
        painter.resetTransform()
        blend_modes.draw(painter, target, raster.image, mode)
        painter.restore()
        return True

    def limit(self, painter, layer, draw) -> None:
        """``draw()`` changes the picture under ``painter``; only as far as the layer's matte lets it. The
        picture is this frame, or the whole canvas at any size."""
        use = (layer.get('effects') or {}).get(clip_matte.USES)
        if use is None:
            draw()
            return
        if use['source'] in self._absent:
            return
        cover = self._cover(use)
        if cover is None:
            if use['invert']:
                draw()
            return
        import cv2
        import numpy as np
        device = painter.device()
        before = device.copy()
        draw()
        after = device.copy()

        def pixels(image):
            rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
            return rows[:, :image.width()*4].reshape(image.height(), image.width(), 4)
        spread = self._spread(cover, use, device.size())        # the array below reads its memory
        share = pixels(spread)[..., 3].astype(np.float32)
        if use['invert']:
            share = 255.-share
        mixed = np.ascontiguousarray(cv2.blendLinear(pixels(after), pixels(before), share, 255.-share))
        painter.save()
        painter.resetTransform()
        painter.setOpacity(1.)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.drawImage(0, 0, QImage(mixed.data, device.width(), device.height(), mixed.strides[0], before.format()))
        painter.restore()

    def _spread(self, cover, use, size):
        """``cover`` on a picture of ``size``: this frame, or else the canvas this frame is a part of."""
        mask = QImage(size, _PREMULTIPLIED)
        mask.fill(0)
        with QPainter(mask) as brush:
            if size != self._device.size():
                x, y, wide, high = self._part
                brush.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                brush.scale(size.width()/self._size[0], size.height()/self._size[1])
                brush.translate(x, y)
                brush.scale(wide/self._device.width(), high/self._device.height())
            brush.drawImage(cover.x, cover.y, cover.amounts(use['use'] == clip_matte.LUMA))
        return mask

    # ---- the pieces

    def _cover(self, use):
        return self._covers.get(use['source'])

    def _collect(self, layer, raster) -> None:
        token = layer['effects'][clip_matte.GIVES]['id']
        if raster is None:
            return
        held = self._covers.get(token)
        if held is None:
            self._covers[token] = raster
            return
        area = held.rect().united(raster.rect())
        image = QImage(area.size(), _PREMULTIPLIED)
        image.fill(0)
        with QPainter(image) as brush:
            for part in (held, raster):
                brush.drawImage(part.x-area.x(), part.y-area.y(), part.image)
        self._covers[token] = Raster(image, area.x(), area.y())

    def _alone(self, layer, record, cover, use, space, source_ms, stamp, faded=False):
        """The layer by itself on a clear picture, or None when there is nothing of it to see. Not cut
        yet, but no larger than what ``cover`` can leave of it. ``faded``: with its own opacity."""
        from . import space_composer
        opacity = max(0., min(1., record['opacity'])) if faded else 1.
        within = self._device
        if use is not None and not use['invert']:
            if cover is None:
                return None
            within = cover.rect().intersected(within)
        if opacity <= 0. or within.isEmpty() or record['image'].isNull():
            return None
        if space_composer.is_space(layer):
            return self._in_space(layer, record, opacity, within, space, source_ms, stamp)
        if record['fx']:
            picture = self._clear(self._device)
            with QPainter(picture) as brush:
                brush.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                space_composer.paint_flat(brush, dict(record, opacity=opacity, mode=_OVER))
            return Raster(picture) if within == self._device else Raster(picture.copy(within), within.x(), within.y())
        local, matrix, image = record['local'], record['matrix'], record['image']
        area = matrix.mapRect(local).toAlignedRect().adjusted(-1, -1, 1, 1).intersected(within)
        if area.isEmpty():
            return None
        key = None
        if faded and use is None:
            # A still matte (a shape, a title, a photo) is the same picture frame after frame.
            key = (image.cacheKey(), local.getRect(), _numbers(matrix), opacity, area.getRect())
            kept = self._owner._kept.get(name_of(layer))
            if kept is not None and kept[0] == key:
                return kept[2]
        picture = self._clear(area)
        with QPainter(picture) as brush:
            brush.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            brush.setOpacity(opacity)
            brush.setTransform(matrix * QTransform.fromTranslate(-area.x(), -area.y()))
            brush.drawImage(local, image)
        raster = Raster(picture, area.x(), area.y())
        if key is not None:
            self._owner._kept[name_of(layer)] = key, image, raster      # the image keeps its cacheKey from being used again
        return raster

    def _in_space(self, layer, record, opacity, within, space, source_ms, stamp):
        composer = self._owner.composer(name_of(layer))
        frame = composer.frame(*self._size, opaque=False, project_ms=self._project_ms)
        effects = {key: value for key, value in (layer.get('effects') or {}).items() if key != 'blendMode'}
        frame.add(dict(layer, effects=effects), record['image'], record['local'], record['matrix'], opacity=opacity, mode=_OVER,
                  fx=record['fx'], source_ms=source_ms, stamp=stamp)
        picture = self._clear(self._device)
        report = frame.finish(picture)
        if not report.get('engine') or report.get('missing'):
            self.flat.append(report.get('reason') or 'missing')
        if space is not None:           # where it is on the screen, for the mouse
            space.outlines.update(frame.outlines)
            space.anchors.update(frame.anchors)
            space.view = space.view or frame.view
        return Raster(picture) if within == self._device else Raster(picture.copy(within), within.x(), within.y())

    @staticmethod
    def _clear(area):
        picture = QImage(area.size(), _PREMULTIPLIED)
        picture.fill(0)
        return picture

    def _cut(self, raster, cover, use):
        if raster is None or use is None or cover is None:
            return raster               # no matte here: whole when inverted (``_alone`` gave nothing otherwise)
        with QPainter(raster.image) as brush:
            brush.setCompositionMode(_OUT if use['invert'] else _IN)
            brush.drawImage(cover.x-raster.x, cover.y-raster.y, cover.amounts(use['use'] == clip_matte.LUMA))
        return raster


def _numbers(matrix):
    return (matrix.m11(), matrix.m12(), matrix.m13(), matrix.m21(), matrix.m22(), matrix.m23(),
            matrix.m31(), matrix.m32(), matrix.m33())
