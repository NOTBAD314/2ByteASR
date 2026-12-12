"""仿制图章 on the picture (2026-12-11, motion workbench M4): where a clone stamp copies from.

``CloneTool`` belongs to the paint canvas editor. Alt+click on the picture sets the source point. From then on the
brush shows what it would put down (the source's picture inside the brush's circle) and a cross marks where that
comes from. With 对齐 the distance between the two is settled by the first stroke and stays until the next
Alt+click; without it every stroke starts from the source point again.

The source is another clip at the playhead: the one under the paint layer, or the one chosen on the card. Its
picture is the plain one (``playback/paint_sources``), so a click on a clip that was moved or scaled on the canvas
is taken back through that clip's own place. A clip of a file can be followed or locked to one frame; a shape,
text or paint layer can only be locked.

Frames are read on a worker, one at a time, the latest wish first. The GUI thread never decodes: while a frame
is not there yet, the brush has no picture in it and a stroke is not begun, the hint says why.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPainterPath, QPen

from ..playback import paint_sources
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from ..timeline import content_shapes, content_text
from ..timeline.clip_time_mapper import project_to_source
from .shape_canvas_geometry import Space
from .shape_canvas_tools import DARK, PEN

HOVER_MS = 8                        # at most one picture of the brush per display frame
CROSS = 9.                          # screen px: half of the cross
OWN = (content_shapes, content_text, cp)        # layers without a file: only locked


def _drawn(clip):
    """Whether the clip is a layer the app draws itself (形状、文字、画笔)."""
    return (clip.effects or {}).get(cp.KEY) is not None


class Ghost:
    """What lies over the picture between strokes, in layer pixels: the brush's picture and the cross. Shown
    with the strokes of ``paint_live.StrokeShow``, so on Windows over the player too."""

    def __init__(self, size):
        self.image = QImage(*size, QImage.Format.Format_ARGB32_Premultiplied)
        self.image.fill(Qt.GlobalColor.transparent)
        self.box = None

    def draw(self, scale, cross=None, disc=None, picture=None, offset=(0, 0), hardness=1., opacity=1.):
        """Draws anew; returns the box that changed, or None. ``disc``: (x, y, diameter)."""
        before, self.box = self.box, None
        painter = QPainter(self.image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if before is not None:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(before, Qt.GlobalColor.transparent)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if disc is not None and picture is not None:
            x, y, side = disc
            area = QRectF(x - side / 2, y - side / 2, side, side)
            circle = QPainterPath()
            circle.addEllipse(area)
            painter.save()
            painter.setClipPath(circle)
            painter.setOpacity(opacity)
            painter.drawImage(area, picture, area.translated(offset[0], offset[1]))
            painter.restore()
            self.box = area
        if cross is not None:
            x, y = cross
            reach, thick = CROSS / scale, 1.6 / scale
            for colour, width in ((DARK, thick * 2.6), (PEN, thick)):
                painter.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(x - reach, y), QPointF(x + reach, y))
                painter.drawLine(QPointF(x, y - reach), QPointF(x, y + reach))
            around = QRectF(x - reach, y - reach, 2 * reach, 2 * reach).adjusted(-thick * 2, -thick * 2, thick * 2, thick * 2)
            self.box = around if self.box is None else self.box.united(around)
        painter.end()
        if self.box is not None:
            whole = QRectF(self.image.rect())
            self.box = QRectF(self.box.adjusted(-2, -2, 2, 2).toAlignedRect()).intersected(whole)
            self.box = None if self.box.isEmpty() else self.box
        return self.box if before is None else before if self.box is None else self.box.united(before)


class CloneTool(QObject):
    """The source, its point and its picture; ``editor`` is the ``PaintCanvasEditor``."""

    arrived = Signal(object, object)        # (what was asked for, the answer), from the worker
    changed = Signal()                      # the card's lines about the source are out of date

    def __init__(self, editor):
        super().__init__(editor)
        self.editor, self.card, self.page = editor, editor.card, editor.page
        self.clip_id = None                 # of the paint layer all this belongs to
        self.chosen = None                  # id of the clip chosen on the card; None: the one below
        self.point = None                   # the source point, in pixels of the source's fitted picture
        self.offset = None                  # 对齐: the settled distance, 1/64 px
        self.held_ms = None                 # project ms whose frame is locked
        self.picture = None                 # (what it is of, QImage, the SOURCE when locked)
        self.trouble = ''
        self._wish = self._asked = None
        self._busy = False
        self._at = None                     # layer point of the pointer, or None when it is elsewhere
        self._ghost = None
        self._lock = threading.Lock()
        self.arrived.connect(self._arrived, Qt.ConnectionType.QueuedConnection)
        self._hover = QTimer(self, interval=HOVER_MS, singleShot=True)
        self._hover.timeout.connect(self._draw)

    @property
    def on(self):
        return self.editor.active and self.editor.tool == 'clone'

    @property
    def settings(self):
        return self.card.pen.clone

    def now(self):
        return int(self.page.timeline.playhead_ms)

    # ---------------------------------------------------------------- the source clip
    def choices(self):
        """[(clip, name)] a stamp can copy from at the playhead, the one right under the paint layer first."""
        from .studio_video_track import clip_label
        project, (own_track, own) = self.page.project, self.card.target()
        if project is None or own is None:
            return []
        now, below, above, seen = self.now(), [], [], False
        for track in project.video_tracks:
            if track is own_track or track.id == own_track.id:
                seen = True
                continue
            if not track.enabled:
                continue
            for clip in track.clips:
                if clip.enabled and clip.timeline_in_ms <= now < clip.timeline_out_ms and self._row(clip) is not None:
                    (above if seen else below).append((clip, clip_label(clip, project.media_pool)))
        return [*reversed(below), *above]

    def _row(self, clip):
        """The clip's file as a document keeps it, {} for a layer the app draws, None for what cannot be copied."""
        if _drawn(clip):
            return {} if any(kind.layer_of(clip.effects) is not None for kind in OWN) else None
        asset = next((item for item in self.page.project.media_pool if item.asset_id == clip.asset_id), None)
        if asset is None or not asset.canonical_source or asset.video_metadata.get('generator') \
                or asset.video_metadata.get('has_video') is False or not Path(asset.canonical_source).suffix:
            return None
        return dict(path=asset.canonical_source, asset=asset.asset_id, fingerprint=asset.fingerprint)

    def source(self):
        """(clip, name) the stamp copies from now, or None."""
        found = self.choices()
        return next((row for row in found if row[0].id == self.chosen), found[0] if found else None)

    def choose(self, clip_id):
        self.chosen, self.point, self.offset = clip_id, None, None
        self.held_ms = self.now() if self.settings['locked'] else None
        self.refresh()

    def can_follow(self):
        """Whether the source is a file: a layer the app draws can only be locked."""
        found = self.source()
        return found is not None and not _drawn(found[0])

    def locked(self):
        """Whether one frame is copied: asked for, or a layer without a file."""
        found = self.source()
        return self.settings['locked'] or (found is not None and _drawn(found[0]))

    def set_locked(self, on):
        self.card.pen.change(clone=dict(self.settings, locked=bool(on)))
        self.held_ms = self.now() if on else None
        self.refresh()

    def set_aligned(self, on):
        self.card.pen.change(clone=dict(self.settings, aligned=bool(on)))
        self.offset = None
        self.refresh()

    def set_shift(self, seconds):
        self.card.pen.change(clone=dict(self.settings, shift=float(seconds)))
        self.refresh()

    # ---------------------------------------------------------------- its picture
    def _wanted(self):
        """What the picture has to be of now, or None: (file or effects, its ms, size)."""
        found, layer = self.source(), self.card.stored_layer()
        if found is None or layer is None:
            return None
        clip, size = found[0], tuple(layer['doc']['size'])
        row, locked = self._row(clip), self.locked()
        if locked and self.held_ms is None:
            self.held_ms = self.now()
        at = min(max(self.held_ms if locked else self.now(), clip.timeline_in_ms), clip.timeline_out_ms - 1)
        ms = project_to_source(clip, at)
        ms = float(clip.source_in_ms if ms is None else ms)
        if not locked:
            ms += self.settings['shift'] * 1000.
        if not row:
            return dict(kind='layer', effects=json.dumps(clip.effects, sort_keys=True, default=str), ms=ms, size=size)
        return dict(kind='still' if locked else 'frame', row=row, ms=ms, size=size, rate=self._rate(clip))

    def _rate(self, clip):
        own = self.card.target()[1]
        return float(clip.playback_rate or 1.) / float(own.playback_rate or 1.)

    def refresh(self):
        """The playhead, the source or a setting changed: the right picture is read when there is another one."""
        if not self.on:
            return
        _track, own = self.card.target()
        if own is not None and own.id != self.clip_id:
            self.clip_id, self.chosen, self.point, self.offset, self.held_ms, self.picture = own.id, None, None, None, None, None
        wish = self._wanted() if ps.can('clone') else None
        if wish is not None and getattr(self.editor.scene(), '_paused', True):
            with self._lock:
                if wish != self._asked and (self.picture is None or self.picture[0] != wish):
                    self._wish = self._asked = wish
                    if not self._busy:
                        self._busy = True
                        threading.Thread(target=self._read, name='paint-clone-source', daemon=True).start()
        self.changed.emit()
        self._hover.start()

    def _read(self):
        """The worker: the latest wish, until there is none."""
        while True:
            with self._lock:
                wish, self._wish = self._wish, None
                if wish is None:
                    self._busy = False
                    return
            try:
                answer = self._picture(wish)
            except Exception as error:      # gone, damaged, no room: said on the card
                answer = error
            try:
                self.arrived.emit(wish, answer)
            except RuntimeError:            # the window is gone
                return

    @staticmethod
    def _picture(wish):
        """(QImage, the SOURCE when locked): the kernel has the picture too, so the stroke need not wait for it."""
        paint_sources.begin()
        size, source = wish['size'], None
        if wish['kind'] == 'frame':
            pixels = paint_sources.frame_pixels(wish['row'], wish['ms'], size)
            paint_sources.frame(wish['row'], wish['ms'], size, wish['rate'])
        else:
            if wish['kind'] == 'still':
                source = paint_sources.capture(wish['row'], wish['ms'], size)
            else:
                source = paint_sources.capture_layer(json.loads(wish['effects']), wish['ms'], size)
            pixels = ps.still_pixels(source['still'])[2]
            paint_sources.still(source['still'])
        image = QImage(pixels, *size, size[0] * 4, QImage.Format.Format_ARGB32).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        return image, source

    def _arrived(self, wish, answer):
        if wish != self._asked:
            return                          # the playhead has moved on
        self._asked = None
        if isinstance(answer, Exception):
            self.trouble, self.picture = str(answer), None
        else:
            self.trouble, self.picture = '', (wish, *answer)
        self.changed.emit()
        self._draw()

    def ready(self):
        """Whether the picture here is the one a stroke begun now would copy; never of a moving source while the
        film plays."""
        return (self.picture is not None and self.picture[0] == self._wanted()
                and (self.picture[2] is not None or getattr(self.editor.scene(), '_paused', True)))

    # ---------------------------------------------------------------- the point
    def _source_space(self):
        """(``Space`` of the source clip's own place on the canvas, its size), or None: not shown there, or in 3D."""
        found, scene = self.source(), self.editor.scene()
        if found is None or getattr(scene, '_space_handle', None) is not None:
            return None
        rows = [*getattr(scene, '_layers', ()), getattr(scene, '_base_layer', None)]
        row = next((row for row in rows if row is not None and row.get('clip_id') == found[0].id), None)
        width, height = (float((row or {}).get(name) or 0.) for name in ('source_w', 'source_h'))
        if width <= 0 or height <= 0:
            return None
        try:
            return Space(*scene._layer_geometry(row, width, height), (width, height)), (width, height)
        except (TypeError, ValueError, KeyError):
            return None

    def _fit(self, size):
        """(scale, left, top) of a picture of ``size`` in the layer's pixels (``paint_sources.fitted``)."""
        wide, high = self.card.stored_layer()['doc']['size']
        scale = min(wide / size[0], high / size[1])
        return scale, (wide - size[0] * scale) / 2, (high - size[1] * scale) / 2

    def _to_source(self, spot):
        """A widget point as a point of the source's fitted picture."""
        own = self._source_space()
        if own is None:
            return self.editor._space().layer(spot.x(), spot.y())
        (x, y), (scale, left, top) = own[0].layer(spot.x(), spot.y()), self._fit(own[1])
        return x * scale + left, y * scale + top

    def _shown(self, point):
        """Where a point of the source's fitted picture is seen, in the paint layer's pixels."""
        own = self._source_space()
        if own is None:
            return point
        scale, left, top = self._fit(own[1])
        spot = own[0].point((point[0] - left) / scale, (point[1] - top) / scale)
        return self.editor._space().layer(spot.x(), spot.y())

    def set_point(self, spot):
        """Alt+click."""
        if self.source() is None:
            self.card.say('播放头这里没有别的画面可以取：先把播放头移到有视频或图片的地方')
            return False
        self.point, self.offset = self._to_source(spot), None
        if self.locked():
            self.held_ms = self.now()
        self._at = self.editor._space().layer(spot.x(), spot.y())
        self.refresh()
        return True

    def offset_at(self, start):
        """The distance a stroke begun at a layer point copies over, in whole pixels: those stay sharp."""
        if self.settings['aligned'] and self.offset is not None:
            return self.offset
        return [round(side / 64) * 64 for side in cp.clone_offset(self.point, start)]

    # ---------------------------------------------------------------- a stroke
    def style(self, start):
        """What a stroke begun at layer point ``start`` copies: (fields for the stroke, the media table), or None
        after saying what is missing."""
        found, paused = self.source(), getattr(self.editor.scene(), '_paused', True)
        if found is None:
            return self.card.say('播放头这里没有别的画面可以取：先把播放头移到有视频或图片的地方')
        if self.point is None:
            return self.card.say('先按住 Alt 在画面上点一下，选从哪里取')
        if not paused and not self.locked():
            return self.card.say('跟着播放的仿制图章要先暂停再画')
        if self.trouble:
            return self.card.say(self.trouble)
        if not self.ready():
            self.refresh()
            return self.card.say('源画面正在读，稍等一下再画')
        wish, _image, source = self.picture
        layer, media = self.card.stored_layer(), dict(self.card.stored_layer()['doc'].get('media', {}))
        if source is None:
            layer, name = cp.with_media(layer, **wish['row'])
            media = layer['doc']['media']
            own = self.card.target()[1]
            source = cp.follow(name, own, found[0], self.settings['shift'] * 1000.)
        offset = self.offset_at(start)
        if self.settings['aligned']:
            self.offset = offset
        return dict(source=source, offset=offset, hardness=self.settings['hardness']), media

    # ---------------------------------------------------------------- shown on the picture
    def hover(self, spot):
        """The pointer is at a widget point; None: it has left the picture."""
        space = self.editor._space() if spot is not None else None
        self._at = space.layer(spot.x(), spot.y()) if space is not None else None
        if not self._hover.isActive():
            self._hover.start()

    def _draw(self):
        show, layer = self.editor.show, self.card.stored_layer()
        if show is None:
            return
        space = self.editor._space() if self.on and layer is not None else None
        if space is None or self.point is None:
            return self.hide()
        size = tuple(layer['doc']['size'])
        if self._ghost is None or self._ghost.image.size().toTuple() != size:
            self.hide()
            self._ghost = Ghost(size)
        if self._ghost not in show.strokes:
            show.put(self._ghost)
        drawing, disc, cross, offset = self.editor.busy, None, self.point, (0, 0)
        if self._at is not None:
            if self.settings['aligned'] and self.offset is not None or drawing:
                offset = [side / 64 for side in (self.editor.stroke.style['offset'] if drawing else self.offset)]
                cross = self._at[0] + offset[0], self._at[1] + offset[1]
            else:
                offset = [side / 64 for side in self.offset_at(self._at)]
            if not drawing and self.ready():
                disc = (*self._at, self.card.pen.size('clone'))
        box = self._ghost.draw(space.scale(), self._shown(cross), disc, self.picture and self.picture[1], offset,
                               opacity=max(.35, self.card.pen.opacity))
        if box is not None:
            show.show_box(box)

    def hide(self):
        """Nothing of the stamp is shown any more."""
        self._hover.stop()
        ghost, self._ghost = self._ghost, None
        if ghost is not None and self.editor.show is not None and ghost in self.editor.show.strokes:
            self.editor.show.drop([ghost])
