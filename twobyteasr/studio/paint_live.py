"""The stroke under the pen, shown before it is part of the picture (2026-12-11, motion workbench M3).

An ordinary stroke is painted by the kernel on an empty layer of its own. Over the picture that is the same as
the kernel painting it onto the layer (at most 1/255 apart, all 16 brushes), so ``StrokeShow`` only has to put
the changed box of it through the clip's transform: no composition, no project work, and the film may go on.
On Windows the player covers what Qt paints there, so the stroke goes into a player overlay of its own
(slot 16) through the off-thread publisher the object masks use; the GUI thread never waits for the player.

When the pen is lifted the stroke becomes part of the clip and is composed with it. The overlay stays until
the player reports that picture shown and goes right after it: never a moment without the stroke, at most one
picture with both. Strokes drawn meanwhile keep their place in the overlay.

What an overlay cannot show is painted in place (``InPlace``): an eraser, 「只画在已有颜色上」, and a clip that
is not simply laid over the picture (see-through, blended, cropped, masked, keyed, with effects or with a
layer above it). The kernel then paints onto the layer itself and the compositor takes that picture instead of
the stored one (``content_layer.live``), in the editor's previews only.
"""
from __future__ import annotations

import json
from time import perf_counter

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget

from ..playback import content_layer, layer_crop
from ..playback import paint_store as ps
from ..timeline import content_paint as cp

SLOT = 16                           # 13..15: the paint tools' column, hint and bubble
SNAP = 4                            # overlay boxes on multiples of this, so 125 %, 150 %, 175 % screens need no resampling
WATCH_MS = 4
PATIENCE_MS = 1200.                 # an overlay goes after this long even when the player never reported
QUIET_EFFECTS = (cp.KEY, 'video_keyframes', 'blendMode')
_PREMUL = QImage.Format.Format_ARGB32_Premultiplied


def ordinary(scene, row, paused=True):
    """Whether a stroke laid over the picture looks as it will in the clip ``row`` (a compositor layer)."""
    effects = row.get('effects') or {}
    try:
        opacity = float((row.get('transform') or {}).get('opacity', 1.))
    except (TypeError, ValueError):
        return False
    if opacity < .999 or str(effects.get('blendMode') or 'normal') != 'normal' or layer_crop.of(effects) is not None:
        return False
    if row.get('transition_fx') or row.get('picture_masks'):
        return False
    if any(_works(value) for key, value in effects.items() if key not in QUIET_EFFECTS):
        return False
    layers = [layer for layer in getattr(scene, '_layers', ()) or ()]
    return not layers or layers[-1].get('clip_id') == row.get('clip_id')


def _works(value):
    """Whether an effects value does anything: empty ones and switched-off ones do not."""
    if isinstance(value, dict):
        return bool(value) and value.get('enabled', True) is not False and any(_works(item) for item in value.values())
    return bool(value) and value != 'normal'


class Stroke:
    """One stroke being drawn: the kernel's live picture and where it belongs."""

    def __init__(self, layer, source_ms, drawing, clip_id, style, record, in_place, media=None):
        self.layer, self.source_ms, self.drawing, self.clip_id = layer, source_ms, drawing, clip_id
        self.style, self.record, self.in_place = style, record, in_place
        self.media = media                  # the files a clone stamp's source is in
        self.box = None                     # layer pixels touched so far
        self.count = 0
        self.begin()

    def begin(self):
        """(Again) from nothing: a straight line is drawn anew for every display frame."""
        base = self.layer if self.in_place else cp.new_layer(*self.layer['doc']['size'])
        self.live = ps.begin_stroke(base, self.source_ms, self.style, self.record, media=self.media)
        self.image = QImage(self.live.picture, self.live.width, self.live.height, self.live.width * 4, _PREMUL)

    def _took(self, box):
        if box is None:
            return None
        rect = QRectF(*box)
        self.box = rect if self.box is None else self.box.united(rect)
        return rect

    def add(self, samples):
        """The box to repaint (layer pixels), or None."""
        self.count += len(samples)
        return self._took(self.live.add(samples))

    def finish(self):
        """(box, the stroke to store or None)."""
        box, stroke = self.live.finish()
        return self._took(box), stroke


class InPlace:
    """``content_layer.live``: the picture of one clip's drawing while a stroke is painted onto it."""

    def __init__(self, stroke):
        self.stroke, self.digest = stroke, cp.digest(stroke.layer)

    def __call__(self, layer, digest, source_ms, width, height):
        """The picture at this size, or None when it is another layer's, or shows another drawing by now."""
        if digest != self.digest:
            return None
        shown = cp.drawing_at(layer, source_ms)
        if (None if shown is None else shown['id']) != self.stroke.drawing:
            return None
        image = self.stroke.image
        if (image.width(), image.height()) != (width, height):
            image = image.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return image.convertToFormat(QImage.Format.Format_ARGB32)


class Changed:
    """``content_layer.live`` while a number of chosen strokes is dragged: the drawing with them changed. Nothing
    is stored; the strokes are the kernel's only until it needs the room."""

    def __init__(self, layer, drawing, strokes):
        self.layer, self.drawing, self.strokes, self.digest = layer, drawing, tuple(strokes), cp.digest(layer)

    def __call__(self, layer, digest, source_ms, width, height):
        if digest != self.digest:
            return None
        shown = cp.drawing_at(layer, source_ms)
        if shown is None or shown['id'] != self.drawing:
            return None
        from ..playback import paint_sources                    # what clone strokes copy from at this moment
        frame = json.dumps(cp.frame_at(layer, self.strokes, source_ms, ps.stroke_key,
                                       lambda stroke: paint_sources.picture_of(layer, stroke, source_ms)), separators=(',', ':'))
        data = content_layer.module('render_paint').render_paint(frame, width, height, content_layer.LAYOUT)
        return QImage(data, width, height, width * 4, QImage.Format.Format_ARGB32).copy()


class StrokeShow(QWidget):
    """The strokes not yet in the composed picture, over it."""

    settled = Signal(float)             # the player shows the composed picture: ms since the pen was lifted

    def __init__(self, scene, editor):
        super().__init__(scene)
        self.setObjectName('paintLiveStroke')
        self.scene, self.editor = scene, editor
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.strokes = []               # Strokes, oldest first
        self.leaving = []               # (strokes, lifted at, project ms the composed picture must show or None)
        self.picture = QImage()
        self.key = None
        self.published = False
        self.paint_ms, self.published_count = 0., 0
        self.watch = QTimer(self, interval=WATCH_MS)
        self.watch.setTimerType(Qt.TimerType.PreciseTimer)
        self.watch.timeout.connect(self._watch)
        self.hide()

    def video(self):
        return self.scene.parentWidget()

    def mirrored(self):
        return callable(getattr(self.video(), 'publish_compositor_overlay', None))

    # ---- showing
    def put(self, stroke):
        self.strokes.append(stroke)

    def show_box(self, box):
        """``box`` (layer pixels) changed; None: draw everything again."""
        space = self.editor._space()
        if space is None:
            return
        started = perf_counter()
        key = space.key(), self.scene.width(), self.scene.height()
        if key != self.key:
            self.key, box = key, None
            self.picture = QImage(self.scene.size(), _PREMUL)
        if box is None:
            area = self.picture.rect()
        else:
            area = space.transform.mapRect(box).adjusted(-2, -2, 2, 2).toAlignedRect().intersected(self.picture.rect())
        if not area.isEmpty() and not self.picture.isNull():
            self._paint(area, space)
            self._hand_over(area)
        self.paint_ms = (perf_counter() - started) * 1000

    def _paint(self, area, space):
        painter = QPainter(self.picture)
        painter.setClipRect(area)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(area, Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setTransform(space.transform)
        shrink = min(1., space.scale() * 1.25)      # the compositor gets its picture at about this size too
        for stroke in self.strokes:
            if stroke.box is None:
                continue
            part = space.inverse.mapRect(QRectF(area)).adjusted(-3, -3, 3, 3).intersected(stroke.box.adjusted(-2, -2, 2, 2))
            part = part.toAlignedRect().intersected(stroke.image.rect())
            if part.isEmpty():
                continue
            if shrink < .95:
                small = stroke.image.copy(part).scaled(max(1, round(part.width() * shrink)), max(1, round(part.height() * shrink)),
                                                       Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
                painter.drawImage(QRectF(part), small)
            else:
                painter.drawImage(QRectF(part), stroke.image, QRectF(part))
        painter.end()

    def _bounds(self, space):
        whole = QRectF()
        for stroke in self.strokes:
            if stroke.box is not None:
                whole = whole.united(space.transform.mapRect(stroke.box))
        whole = whole.adjusted(-2, -2, 2, 2)
        left, top = int(whole.left() // SNAP) * SNAP, int(whole.top() // SNAP) * SNAP
        right, bottom = -int(-whole.right() // SNAP) * SNAP, -int(-whole.bottom() // SNAP) * SNAP
        return QRect(left, top, right - left, bottom - top).intersected(self.picture.rect())

    def _hand_over(self, area):
        if not self.mirrored():
            if self.geometry() != self.scene.rect():
                self.setGeometry(self.scene.rect())
            if self.isHidden():
                self.show()
            self.raise_()
            self.update(area)
            return
        space = self.editor._space()
        bounds = self._bounds(space) if self.strokes and space is not None else QRect()
        if bounds.isEmpty():
            return self._withdraw()
        video = self.video()
        place = QRect(self.scene.mapTo(video, QPoint(0, 0)) + bounds.topLeft(), bounds.size())
        try:
            posted = video.publish_compositor_overlay(SLOT, self.picture.copy(bounds), place, source_bounds=QRect(QPoint(0, 0), bounds.size()),
                                                      context={'caller': 'ObjectMasks', 'owner': 'PaintLiveStroke'})
        except (RuntimeError, OSError):
            posted = False
        if posted:
            self.published = True
            self.published_count += 1

    def _withdraw(self):
        if not self.mirrored():
            self.hide()
        elif self.published:
            self.published = False
            self.video().remove_compositor_overlay(SLOT, force=True)

    def paintEvent(self, event):
        if not self.mirrored() and not self.picture.isNull():
            painter = QPainter(self)
            painter.drawImage(event.rect(), self.picture, event.rect())

    # ---- leaving
    def drop(self, strokes):
        """``strokes`` are no longer needed here."""
        self.strokes = [stroke for stroke in self.strokes if stroke not in strokes]
        if not self.strokes:
            if not self.picture.isNull():
                self.picture.fill(Qt.GlobalColor.transparent)
            self._withdraw()
        else:
            self.show_box(None)

    def lifted(self, stroke, project_ms=None):
        """``stroke`` is in the clip now and the picture with it is on its way (composed for ``project_ms``)."""
        if stroke not in self.strokes:
            return
        if not self.mirrored():         # both are painted in the same turn
            self.drop([stroke])
            return
        self.leaving.append((stroke, perf_counter(), project_ms))
        self.watch.start()

    def _shown_since(self, lifted, project_ms):
        """Whether the player has shown a picture composed after ``lifted``."""
        scene, video = self.scene, self.video()
        if project_ms is not None and abs(getattr(scene, '_project_ms', project_ms) - project_ms) > 60 and scene._paused:
            return False
        paused_at = getattr(scene, '_last_native_publish', 0.)
        for sample in reversed(list(getattr(video, '_video_upload_samples', None) or ())):
            if sample.get('started', 0.) < lifted:
                return False
            if sample.get('overlay_id') != 0 or not sample.get('accepted'):
                continue
            composed = sample.get('compose_start')
            if composed is not None and composed > lifted:
                return True
            if composed is None and paused_at > lifted and (project_ms is None or abs(sample.get('project_ms', project_ms) - project_ms) <= 60):
                return True
        return False

    def _watch(self):
        gone = []
        for row in self.leaving:
            stroke, lifted, project_ms = row
            waited = (perf_counter() - lifted) * 1000
            if waited > PATIENCE_MS or self._shown_since(lifted, project_ms):
                gone.append(row)
        if gone:
            self.leaving = [row for row in self.leaving if row not in gone]
            self.drop([row[0] for row in gone])
            self.settled.emit((perf_counter() - gone[-1][1]) * 1000)
        if not self.leaving:
            self.watch.stop()

    def clear(self):
        self.watch.stop()
        self.leaving = []
        self.drop(list(self.strokes))


class PlaceShow(QObject):
    """Shows an ``in_place`` stroke: the compositor draws the clip with it."""

    def __init__(self, scene):
        super().__init__(scene)
        self.scene = scene
        self.source = None

    def start(self, stroke):
        self.source = content_layer.live = InPlace(stroke)

    def show(self):
        scene = self.scene
        worker = getattr(scene, '_async_compositor', None)
        if getattr(scene, '_async_video_active', False) and worker is not None:
            worker._redraw()
        else:
            getattr(scene, '_redraw_now', scene.update)()

    def stop(self):
        if self.source is not None and content_layer.live is self.source:
            content_layer.live = None
        self.source = None
