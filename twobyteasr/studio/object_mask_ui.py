"""Sequence object masks: source-space gestures, picture effects and foreground over type."""
from __future__ import annotations

import threading
from pathlib import Path
from dataclasses import replace
from time import monotonic

import numpy as np
from PIL import Image, ImageFilter
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QSizePolicy, QToolTip, QWidget

from ..media.smart_object_mask import Segmenter, VideoFrames, local_segment, propagate
from ..playback import layer_crop
from ..playback import puppet_layer
from ..playback import content_layer, layer_shutter
from ..playback import matte_paint
from ..playback.masked_picture import masked_picture as _picture
from ..playback.video_composition_worker import VideoCompositionWorker
from ..playback.video_compositor import VideoCompositionScene, layer_geometry
from ..timeline import clip_matte
from ..timeline.clip_time_mapper import project_to_source, source_to_project
from ..timeline.freeze_frame import EDITOR_SIDE, PictureAhead
from ..timeline.object_masks import EFFECT_KEY, Key, ObjectMask, Shape, effect_patch, extract_command, load_tools, mask_command, raster as mask_raster
from ..timeline.studio_clip_edit import video_track_locked


FOREGROUND_SLOT, GUIDE_SLOT = 6, 7
TOOLS = dict(rect='矩形', ellipse='椭圆', pen='钢笔', positive='加选', negative='减选', box='AI 点选 / 框选')
USES = dict(blur='局部模糊', adjust='限制调整图层', mosaic='打码', grade='局部黑白', cover='遮住局部', replace='色块替换', foreground='前景压字')
DIRECTIONS = dict(forward='向前追', backward='向后追', both='双向追')
# 2026-12-04 (user): a new mask is a selection only ('none'); it does nothing to the picture until
# a use is picked. While editing, the selection is laid over the picture in one of these colours.
UNUSED = '仅选区'
TINTS = dict(red=(255, 68, 96), blue=(64, 156, 255))
TINT_NAMES = dict(red='红', blue='蓝')
TINT_ALPHA = 95
# Tracking writes one contour key every N frames; the frames between are interpolated.
TRACK_STEPS = (1, 'standard', 5)
TRACK_REFRESH_MS = 190
YIELD_AFTER = 10.          # seconds without a selection, while a job needs the card, before SAM 2.1 goes
_quit_hooked = False


def _close_engine_with_app():
    """SAM 2.1 stays loaded when a project closes (2026-12-04) and goes when the application quits."""
    global _quit_hooked
    app = QApplication.instance()
    if app is not None and not _quit_hooked:
        _quit_hooked = True
        from ..media import sam2_engine
        app.aboutToQuit.connect(sam2_engine.shutdown)


def mask_card_wanted(page):
    """2026-12-10 (user): the 视频 page's 对象蒙版 card is shown only when it has something to do:
    the selected clip has object masks, the object mask tool is in use, or a selection is drawn."""
    if getattr(page, 'project', None) is not None and hasattr(page, '_selected_video_clip'):
        clip = page._selected_video_clip()[1]
        if clip is not None and (clip.effects or {}).get(EFFECT_KEY):
            return True
    controller = getattr(page, 'object_masks', None) or getattr(getattr(page, 'video', None), 'object_masks', None)
    if controller is None:
        return False
    if getattr(controller, 'opened', False):
        return True
    canvas = getattr(controller, 'canvas', None)
    return bool(canvas is not None and (canvas.box or canvas.points or canvas.knots))


def sync_mask_card(page):
    card = getattr(page, 'video_mask_card', None)
    if card is None:
        return
    wanted = mask_card_wanted(page)
    if card.isHidden() == wanted:
        card.setVisible(wanted)


def tint_image(alpha, colour, strength=TINT_ALPHA):
    """The selection as one translucent colour, premultiplied (at most 720 px on the long side)."""
    plane = Image.fromarray(alpha)
    plane.thumbnail((720, 720), Image.Resampling.BILINEAR)
    cover = (np.asarray(plane, np.uint16)*strength+127)//255
    pixels = np.empty((*cover.shape, 4), np.uint8)
    for channel, value in zip((2, 1, 0), colour):          # ARGB32 is B, G, R, A in memory
        pixels[:, :, channel] = (cover*value+127)//255
    pixels[:, :, 3] = cover
    return QImage(pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0],
                  QImage.Format_ARGB32_Premultiplied).copy()


def pending_outline(alpha, colour):
    """Immediately show the current frame while the subpixel path is in flight."""
    plane = Image.fromarray(alpha)
    plane.thumbnail((480, 480), Image.Resampling.BILINEAR)
    core = plane.point(lambda x: 255 if x >= 128 else 0)
    from PIL import ImageChops
    rim = np.asarray(ImageChops.difference(core.filter(ImageFilter.MaxFilter(3)),
                                           core.filter(ImageFilter.MinFilter(3)))) > 0
    rgba = np.empty((plane.height, plane.width, 4), np.uint8)
    rgba[:, :, :3] = colour or (73, 233, 208)
    rgba[:, :, 3] = (np.asarray(plane, np.uint16)*TINT_ALPHA//255) if colour else 0
    rgba[:, :, 3][rim] = 255
    return QImage(rgba.data, plane.width, plane.height, rgba.strides[0], QImage.Format_RGBA8888).copy()


def tracked_seconds(mask):
    """Length covered by tracked (automatic) keys, rounded to 0.1 s."""
    if mask is None or len(mask.keys) < 2 or all(key.manual for key in mask.keys):
        return 0
    return round((mask.keys[-1].ms - mask.keys[0].ms) / 1000, 1)


def mask_detail(mask):
    text = USES.get(mask.use, {'cutout': '抠出到新轨道', 'none': UNUSED}.get(mask.use, mask.use))
    seconds = tracked_seconds(mask)
    return f'{text} · 已追踪 {seconds:g} 秒' if seconds else text


def absent_spans(mask):
    """Source-time stretches where tracking found the object out of view (its empty contour keys)."""
    spans, start = [], None
    for key in mask.keys if mask is not None else ():
        empty = key.shape.kind == 'bitmap' and not key.shape.data
        if empty and start is None:
            start = key.ms
        elif not empty and start is not None:
            spans.append((start, key.ms))
            start = None
    if start is not None and mask.keys[-1].ms > start:
        spans.append((start, mask.keys[-1].ms))
    return tuple(spans)


def clock(ms):
    """12 345 ms as 00:12.3."""
    ms = max(0, int(ms))
    return f'{ms//60000:02d}:{ms%60000/1000:04.1f}'


class TrackSpanBar(QWidget):
    """The clip from end to end (draft C): the part with contours filled, where the object was out
    of view hatched. ``dark`` is the one on the picture."""

    def __init__(self, parent, theme=None, dark=False):
        super().__init__(parent)
        from .mask_draft_kit import px
        self.setObjectName('maskTrackBar')
        self.setFixedHeight(8 if dark else px(10))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.theme, self.span, self.live, self.absent, self.dark = theme, None, None, (), dark

    def set_span(self, span, live=None, absent=()):
        absent = tuple(absent or ())
        if (span, live, absent) != (self.span, self.live, self.absent):
            self.span, self.live, self.absent = span, live, absent
            self.update()

    def fraction(self):
        if not self.span:
            return 0., 0.
        low, high, first, last = self.span
        total = max(1, high - low)
        return (first - low) / total, (last - low) / total

    def paintEvent(self, event):
        from PySide6.QtGui import QPainterPath
        from .mask_draft_kit import hatch, live_fill, pal
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        bar = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(bar, bar.height()/2, bar.height()/2)
        painter.setClipPath(clip)
        painter.fillRect(bar, QColor(255, 255, 255, 46) if self.dark else QColor(c.groove))
        start, end = self.fraction()
        if end > start:
            filled = QRectF(bar.left() + start*bar.width(), bar.top(), max(3., (end-start)*bar.width()), bar.height())
            path = QPainterPath()
            path.addRoundedRect(filled, bar.height()/2, bar.height()/2)
            painter.fillPath(path, QColor('#7DCB8F') if self.dark else live_fill(filled, c) if self.live is not None
                             else QColor(c.good))
        if self.span:
            low, high = self.span[:2]
            total = max(1, high - low)
            for first, last in self.absent:
                left = bar.left() + (max(low, first) - low) / total * bar.width()
                right = bar.left() + (min(high, last) - low) / total * bar.width()
                if right - left < 1:
                    continue
                gap = QRectF(left, bar.top(), max(2., right - left), bar.height())
                if self.dark:
                    hatch(painter, gap, QColor(66, 70, 68), QColor('#8fb0cc'))
                else:
                    hatch(painter, gap, c.groove, c.bd2)
        painter.end()


def _image(pixels):
    array = np.ascontiguousarray(pixels, dtype=np.uint8)
    return QImage(array.data, array.shape[1], array.shape[0], array.strides[0], QImage.Format_RGBA8888).copy()


def _frame_image(frame):
    """The editor's frame as the canvas shows it. The colours alone when all of it is opaque."""
    if frame.alpha is not None:
        return _image(np.dstack((frame.rgb, frame.alpha)))
    rgb = np.ascontiguousarray(frame.rgb)
    return QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy()


def _alpha_of(image):
    """How opaque each pixel of ``image`` is, or None when all of it is."""
    if not image.hasAlphaChannel():
        return None
    plane = image.convertToFormat(QImage.Format_Alpha8)
    alpha = np.frombuffer(plane.constBits(), np.uint8).reshape(plane.height(), plane.bytesPerLine())[:, :plane.width()]
    return alpha.copy() if alpha.min() < 255 else None


def foreground_raster(size, layers, images, mattes=None):
    """The subjects that stand in front of the captions, less what lies over them. ``mattes``: the frame's
    ``matte_paint.MatteFrame`` when layers of it are cut by others (轨道遮罩)."""
    raster = QImage(size, QImage.Format_ARGB32_Premultiplied)
    raster.fill(Qt.transparent)
    painter = QPainter(raster)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    started = False
    for layer in layers:
        started |= layer['clip_id'] in images
        if not started:
            continue
        if clip_matte.hidden(layer.get('effects')):
            continue
        image = images.get(layer['clip_id'])
        if mattes is not None:
            mattes.limit(painter, layer, lambda: _stand_over(painter, size, layer, image))
        else:
            _stand_over(painter, size, layer, image)
    painter.end()
    return raster


def _stand_over(painter, size, layer, image):
    """``layer`` hides the subjects below it on the foreground raster and adds its own."""
    local, matrix = layer_geometry(size.width(), size.height(), layer,
                                   layer.get('source_w') or 0, layer.get('source_h') or 0)
    cutout = any(record.get('use')=='cutout' for record in layer.get('effects',{}).get(EFFECT_KEY, ()))
    painter.save()
    painter.setTransform(matrix)
    painter.setOpacity(float(layer.get('transform', {}).get('opacity', 1.)))
    painter.setCompositionMode(QPainter.CompositionMode_DestinationOut)
    if not cutout:
        crop = layer_crop.of(layer.get('effects'))
        if crop is None or not crop.cuts:
            painter.fillRect(local, Qt.black)
        else:       # only what the crop leaves hides the subjects below
            cover = QImage(max(2, size.width()), max(2, size.height()), QImage.Format_ARGB32)
            cover.fill(Qt.black)
            painter.drawImage(local, layer_crop.picture(cover, layer))
    elif image is not None:
        painter.drawImage(local, image)
    painter.restore()
    if image is not None:
        from ..exports.video_export import paint_layer
        from ..timeline.studio_transitions import transition_fx_active
        fx = layer.get('transition_fx') or {}
        paint_layer(painter, size.width(), size.height(), image, layer,
                    fx if fx.get('catalog') or (fx.get('blur_x') is not None and transition_fx_active(fx)) else None)


class MaskRecords:
    """Undo replaces the records list. Never parse hundreds of keys on each clock tick."""

    def __init__(self):
        self.by_clip = {}

    def get(self, clip_id, records):
        entry = self.by_clip.get(clip_id)
        if entry is None or entry[0] is not records:
            values = []
            for record in records or ():
                try:
                    values.append(ObjectMask.from_dict(record))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
            entry = self.by_clip[clip_id] = (records, tuple(values))
        return entry[1]


class MaskFrameWorker(VideoCompositionWorker):
    """Apply picture masks to immutable decoder frames before the existing track/blend stack."""

    def __init__(self, publish):
        self.records = MaskRecords()
        self.edited = {}
        self.asked = {}         # clip id -> (layer, frame, decoded, picture) of this pass: one painter call each
        self.mask_moments = None
        self.foreground_sink = None
        self.foreground_clip = None
        super().__init__(publish)

    def configure(self, state):
        if state:
            layers = []
            for layer in state['layers']:
                raw = layer['effects'].get(EFFECT_KEY, ())
                masks = self.records.get(layer['clip_id'], raw)
                layers.append(dict(layer, picture_masks=tuple(mask for mask in masks if mask.edits_picture
                                                              and not (mask.use == 'cutout' and puppet_layer.video_texture(layer['effects']))),
                                   shields=tuple(mask for mask in masks if mask.shields_text)))
            state = dict(state, layers=layers)
        with self.condition:
            if state and state['layers'] and all(layer.get('one_frame') for layer in state['layers']):
                # No decoded frame will wake the painter: a mask that has moved does.
                moments = [tuple(mask.moment(layer['source_ms']) for mask in (*layer['picture_masks'], *layer['shields']))
                           for layer in state['layers']]
                self.dirty |= moments != self.mask_moments
                self.mask_moments = moments
            super().configure(state)
            self.edited = {key: entry for key, entry in self.edited.items()
                           if self._same_stream(key, entry[0])}

    def _same_stream(self, key, frame):
        current = self.frames.get(key)
        return current and (current.path, current.generation, current.epoch) == (frame.path, frame.generation, frame.epoch)

    def set_foreground_sink(self, sink, single_clip=None):
        with self.condition:
            self.foreground_sink = sink
            self.foreground_clip = single_clip

    def _only_foreground(self, state):
        return (self.foreground_clip is not None and state and not state['base']
                and len(state['layers']) == 1 and state['layers'][0]['clip_id'] == self.foreground_clip)

    def _submit(self, image, rect, context):
        self.asked.clear()      # the pass is over (the direct path never reaches foreground())
        if self._only_foreground(self.state):
            # The video raster is already the finished transparent top layer.
            # Publish it once above captions; a second copy darkens soft edges.
            context['mask_overlay_slot'] = FOREGROUND_SLOT
        return super()._submit(image, rect, context)

    def foreground(self, state, current):
        try:
            return self._foreground(state, current)
        finally:
            self.asked.clear()      # the pass is over

    def _foreground(self, state, current):
        from PySide6.QtCore import QSize
        sink = self.foreground_sink
        if sink is None or self._only_foreground(state):
            return None
        size = QSize(*state['size'])
        patches = {}
        for layer, frame in current:
            stamp = layer.get('mask_ms', frame.pts_ms)
            active = tuple(mask for mask in layer.get('shields', ()) if mask.active_at(stamp))
            if not active:
                continue
            key = layer['clip_id']
            if any(mask.use == 'cutout' for mask in active):
                patches[key] = self._pixels(layer, frame)
            else:
                pixels = self._layered(layer, frame)[1]
                wide, high = pixels.width(), pixels.height()
                if (wide, high) != (frame.width, frame.height):     # a puppet drawn smaller than its frame
                    from ..playback.puppet_size import mask_at
                    active = [mask_at(mask, wide/frame.width) for mask in active]
                # Several foreground masks form the union of their alpha.
                alpha = np.maximum.reduce([mask.alpha(stamp, (wide, high)) for mask in active])
                pixels = pixels.copy()
                pixels.setAlphaChannel(QImage(alpha.data, wide, high, alpha.strides[0], QImage.Format_Grayscale8).copy())
                patches[key] = pixels
        return sink, foreground_raster(size, [layer for layer, _ in current], patches, self.matte_frame)

    def _layered(self, layer, frame):
        """(the decoded picture, the layer's picture). The painter is asked once per layer and pass, though
        both the composition and the foreground raster want the picture."""
        if 'puppet_ms' not in layer:
            image = super()._pixels(layer, frame)
            return image, image
        held = self.asked.get(layer['clip_id'])
        if held is not None and held[0] is layer and held[1] is frame:
            return held[2], held[3]
        decoded = super()._pixels({key: value for key, value in layer.items() if key != 'puppet_ms'}, frame)     # no painter asked
        picture = puppet_layer.layer_picture(decoded, layer['effects'], layer['puppet_ms'], scale=layer.get('puppet_scale', 1.),
                                              source_size=(layer.get('source_w'), layer.get('source_h')))
        self.asked[layer['clip_id']] = layer, frame, decoded, picture
        return decoded, picture

    def _pixels(self, layer, frame):
        masks = layer.get('picture_masks', ())
        if not masks:
            return self._layered(layer, frame)[1]
        key = layer['clip_id']
        # ``frame_key`` says nothing of the size the puppet was asked for.
        fk = ((puppet_layer.frame_key(layer['effects'], layer['puppet_ms']), layer.get('puppet_scale', 1.))
              if 'puppet_ms' in layer else None)
        if 'content_ms' in layer:
            fk = (fk, content_layer.frame_key(layer['effects'], layer['content_ms'], frame_ms=layer_shutter.frame_of(layer)))
        fk = fk, layer.get('mask_moments')
        with self.condition:
            old = self.edited.get(key)
        if old and old[0] is frame and old[1] == masks and old[2] == fk:
            return old[3]       # only what the painter drew is kept (below), so this is the puppet's frame
        decoded, image = self._layered(layer, frame)
        result = _picture(image, masks, layer.get('mask_ms', frame.pts_ms), source_size=(layer.get('source_w'), layer.get('source_h')))
        if puppet_layer.picture_key(layer['effects'], layer.get('puppet_ms', 0), decoded, image) is not puppet_layer.UNCACHED:
            with self.condition:
                if self._same_stream(key, frame):
                    self.edited[key] = frame, masks, fk, result
        return result


class MaskCompositionScene(VideoCompositionScene):
    """Leave normal playback alone. Masked pictures need the same full raster as transitions."""

    _keeping_native_geometry = False

    def __init__(self, parent):
        super().__init__(parent)
        self.records = MaskRecords()
        self.mask_editor = None
        self._feeding_masks = False
        self._edit_still = None
        self.prepared_mask_still = None
        from ..playback.mpv_mask_pass import MpvMaskPass
        self.mpv_mask = MpvMaskPass()
        self._edited_images = {}
        self._substituted = set()
        # 2026-12-03 (design ③ eye button): masks hidden in the preview only;
        # never saved, export unchanged.
        self.hidden_masks, self._visible_cache = set(), {}
        # 2026-12-04 「独显抠出层」: while set, the preview shows this clip's layer alone so the
        # transparent foreground can be checked. Preview only, like the eye buttons.
        self.solo_clip = None

    def _without_hidden(self, layers):
        if self.solo_clip is not None:
            alone = matte_paint.together(layers, self.solo_clip)        # with what cuts it
            layers = alone or layers
        if not self.hidden_masks or not any((layer.get("effects") or {}).get(EFFECT_KEY) for layer in layers):
            return layers
        hidden, result = frozenset(self.hidden_masks), []
        for layer in layers:
            raw = (layer.get('effects') or {}).get(EFFECT_KEY)
            if raw:
                cached = self._visible_cache.get(layer['clip_id'])
                if not cached or cached[0] is not raw or cached[1] != hidden:
                    cached = self._visible_cache[layer['clip_id']] = (
                        raw, hidden, [item for item in raw if item.get('id') not in hidden])
                layer = dict(layer, effects=dict(layer['effects'], **{EFFECT_KEY: cached[2]}))
            result.append(layer)
        return result

    def _picture(self, layers):
        """A mask that cuts the picture: the lowest layer then joins the raster, like a transition."""
        return any(any(mask.edits_picture for mask in self.records.get(layer['clip_id'], raw))
                   for layer in layers if (raw := (layer.get('effects') or {}).get(EFFECT_KEY)))

    def _raster_plan(self, layers, base_layer):
        if len(layers) == 1 and base_layer is layers[0] and base_layer.get('mask_forced_base'):
            native_layer = dict(base_layer, transition_active=False)
            required, backdrop = super()._raster_plan([native_layer],native_layer)
            masks = self.records.get(base_layer['clip_id'],base_layer['effects'].get(EFFECT_KEY))
            if not required and self.mpv_mask.ready(getattr(self.parentWidget(),'controller',None),base_layer,masks):
                if not self._paused or not (self.mask_editor and self.mask_editor.opened):
                    return False, backdrop
            elif required:
                self.mpv_mask.clear()
        else:
            self.mpv_mask.clear()
        # Normal cutouts above an unchanged mpv base are already transparent.
        # Let mpv carry V1, including on high-DPI screens. An actual transition,
        # base effect, background or blend still uses the ordinary full stack.
        # 2026-12-23: however many layers there are. One more picture beside the
        # cutout had the whole film decoded a second time and painted for every frame.
        if (not self._paused and len(layers) >= 2 and base_layer is layers[0]
                and layers[0].get('mask_forced_base') and not self._picture(layers[:1])
                and self._picture(layers[1:]) and not any(
                    layer.get('transition_fx') or layer.get('transition_active') and not layer.get('keyframe_source')
                    for layer in layers[1:])):
            layers = [dict(layer, transition_active=False) for layer in layers]
        required, backdrop = super()._raster_plan(layers, base_layer)
        removing = self.mpv_mask.installed is not None and self.mpv_mask.request is None
        return required or removing, backdrop

    def retransform(self, layers):
        layers = self._without_hidden(layers)
        if layers and (self._picture(layers) or (self.mask_editor and self.mask_editor.opened)):
            layers = [dict(layers[0], transition_active=True), *layers[1:]]
        done = super().retransform(layers)
        if done and self.mask_editor is not None:
            self.mask_editor.sync(layers, self._project_ms, True)
        return done

    def set_composition(self, layers, **options):
        editor = self.mask_editor
        if (self.solo_clip is None and not any((layer.get('effects') or {}).get(EFFECT_KEY) for layer in layers)
                and not (editor and (editor.opened or editor.desired is not None or editor.rasters or editor.foreground_owner))):
            return super().set_composition(layers, **options)
        if not options['paused']:
            self.solo_clip = None
        layers = self._without_hidden(layers)
        picture = self._picture(layers)
        self._feeding_masks = True
        try:
            editing = layers and options['paused'] and self.mask_editor and self.mask_editor.opened
            if picture or editing:
                layers = [dict(layers[0], mask_forced_base=not layers[0].get('transition_active'),
                               transition_active=True), *layers[1:]]
                if not options['paused'] and not isinstance(self._async_compositor, MaskFrameWorker):
                    if self._async_compositor is not None:
                        self._async_compositor.close()
                    self._async_compositor = MaskFrameWorker(self.parentWidget().queue_video_raster)
            super().set_composition(layers, **options)
        finally:
            self._feeding_masks = False
        if self.mask_editor is not None:
            self.mask_editor.sync(layers, int(options.get('project_ms', 0)), options['paused'])

    def publish_new_still(self, source_id, stamp, frame):
        """The previous target may still be waiting for a decoder after changing selection.
        Its exact, unmasked pixels are the same pixels just stored in the new still.
        Substitute them only for this synchronous render, never in the playback cache.
        """
        from types import SimpleNamespace
        source = next((layer for layer in self._layers if layer['clip_id'] == source_id
                       and layer['source_ms'] == stamp), None)
        if not source or puppet_layer.has_puppet(source.get('effects')):
            self._render_timer_fired()
            return
        previous = self._players.get(source_id)
        self._players[source_id] = SimpleNamespace(image=_frame_image(frame), pts_ms=stamp, frame_end_ms=stamp+1)
        try:
            self._render_timer_fired()
        finally:
            if previous is None:
                self._players.pop(source_id, None)
            else:
                self._players[source_id] = previous

    def _render_composition(self):
        originals = []
        tracked = self.mask_editor
        override = None
        try:
            for layer in self._layers:
                clip_id = str(layer['clip_id'])
                raw = (layer.get('effects') or {}).get(EFFECT_KEY)
                player = self._players.get(clip_id)
                if (tracked and tracked.opened and tracked.paused and tracked.frame is not None
                        and tracked.target and tracked.target[1].id == clip_id
                        and (tracked.live_frame or tracked.frame.ms <= layer['source_ms'] < tracked.frame.ms + tracked.frame.duration_ms
                             or tracked.target_token[1] == layer['source_ms'])):
                    from types import SimpleNamespace
                    current = tracked.frame
                    if self._edit_still is None or self._edit_still[0] is not current:
                        self._edit_still = (current, _frame_image(current))
                    frozen = self._edit_still[1]
                    override = (clip_id, player)
                    self._players[clip_id] = player = SimpleNamespace(image=frozen, pts_ms=current.ms,
                                                                      frame_end_ms=current.ms+current.duration_ms)
                    self._substituted.add(clip_id)
                    selected = tracked.current()
                    if tracked.live_frame and selected:
                        key = tracked.live_frame[1]
                        raw = [replace(selected, keys=(key,), start_ms=key.ms, end_ms=key.ms+current.duration_ms).to_dict()
                               if item['id'] == selected.id else item for item in raw or ()]
                prepared = self.prepared_mask_still
                if (prepared and tracked and tracked.paused and not tracked.live_frame and tracked.target
                        and tracked.target[1].id == clip_id and prepared[0] is tracked.frame
                        and prepared[1] is raw and player and player.pts_ms == tracked.frame.ms):
                    originals.append((player, player.image))
                    player.image = prepared[2]
                    self._substituted.add(clip_id)
                    continue
                if not raw or player is None or player.image.isNull():
                    continue
                # Dynamic cutouts must travel with the decoded frame. The mask editor continues
                # to display the original frame and its unwarped masks while editing.
                if clip_id not in self._substituted and puppet_layer.video_texture(layer['effects']):
                    continue
                masks = tuple(mask for mask in self.records.get(clip_id, raw) if mask.edits_picture)
                if masks:
                    image = player.image
                    stamp, moments = player.pts_ms, int(player.pts_ms)
                    if layer.get('one_frame') and clip_id not in self._substituted:     # its frame says nothing of the time
                        stamp = layer['source_ms']                                      # (the editor's frame is edited at its own)
                        moments = tuple(mask.moment(stamp) for mask in masks)
                    signature = (image.cacheKey(), moments, id(raw), puppet_layer.frame_key(layer.get('effects'), layer['source_ms']))
                    signature += (content_layer.frame_key(layer.get('effects'), layer['source_ms'], frame_ms=layer_shutter.frame_of(layer)),)
                    cached = self._edited_images.get(clip_id)
                    if not cached or cached[0] != signature:       # only what the painter drew is kept, so a hit is that
                        shaped, hooked = self._layer_pictures(layer, image, layer['source_ms'])     # the editor's frame stays as it is
                        cached = (signature, _picture(hooked, masks, stamp, source_size=(layer.get('source_w'), layer.get('source_h'))))
                        if (clip_id in self._substituted or puppet_layer.picture_key(
                                layer.get('effects'), layer['source_ms'], shaped, hooked) is not puppet_layer.UNCACHED):
                            self._edited_images[clip_id] = cached
                    originals.append((player, image))
                    player.image = cached[1]
                    self._substituted.add(clip_id)
            super()._render_composition()
        finally:
            self._substituted.clear()
            for player, original in originals:
                player.image = original
            if override:
                clip_id, original = override
                if original is None: self._players.pop(clip_id, None)
                else: self._players[clip_id] = original

    def _layer_pictures(self, layer, image, source_ms, view=None):
        """A picture already replaced for this frame (the mask editor's, a prepared or a masked one) stays as it is."""
        if str(layer['clip_id']) in self._substituted:
            return image, image
        decoded, drawn = super()._layer_pictures(layer, image, source_ms, view)
        effects = layer.get('effects') or {}
        if puppet_layer.video_texture(effects) and effects.get(EFFECT_KEY):
            remaining = [mask for mask in self.records.get(layer['clip_id'], effects[EFFECT_KEY])
                         if mask.edits_picture and mask.use != 'cutout']
            if remaining:
                drawn = _picture(drawn, remaining, source_ms)
        return decoded, drawn

    def suspend(self):
        if not self._feeding_masks:
            self.mpv_mask.clear()
        super().suspend()
        if not self._feeding_masks and self.mask_editor is not None:
            self.mask_editor.sync([], 0, True)

    def clear(self):
        self.mpv_mask.clear()
        if self.mask_editor is not None:
            self.mask_editor.reset()
        self._edit_still = self.prepared_mask_still = None
        self.hidden_masks.clear()
        self._visible_cache.clear()
        self.records.by_clip.clear()
        self._edited_images.clear()
        super().clear()


def contour_path(plane, level=127):
    """March a single alpha isovalue, stitching closed subpixel curves in unit source space."""
    plane = Image.fromarray(plane)
    plane.thumbnail((720, 720), Image.Resampling.BILINEAR)
    width, height = plane.size
    values = np.pad(np.asarray(plane), 1)
    inside = (values > level).astype(np.uint8)
    cells = inside[:-1,:-1] + 2*inside[:-1,1:] + 4*inside[1:,1:] + 8*inside[1:,:-1]
    pairs = ((), ((3,0),), ((0,1),), ((3,1),), ((1,2),), ((3,0),(1,2)), ((0,2),),
             ((3,2),), ((2,3),), ((0,2),), ((0,1),(2,3)), ((1,2),), ((1,3),), ((0,1),), ((3,0),), ())
    links, positions = {}, {}
    for row, col in zip(*np.nonzero((cells != 0) & (cells != 15))):
        row, col = int(row), int(col)
        edges = ((col,row,0),(col+1,row,1),(col,row+1,0),(col,row,1))
        for first, second in pairs[cells[row,col]]:
            start, end = edges[first], edges[second]
            links.setdefault(start, []).append(end)
            links.setdefault(end, []).append(start)
    def point(edge):
        if edge not in positions:
            col,row,vertical = edge
            left, right = int(values[row,col]), int(values[row+vertical,col+1-vertical])
            ratio = (level+.5-left)/(right-left)
            positions[edge] = QPointF((col-.5+(1-vertical)*ratio)/width,(row-.5+vertical*ratio)/height)
        return positions[edge]
    path = QPainterPath()
    while links:
        start = current = next(iter(links))
        ring = []
        while True:
            ring.append(point(current))
            following = links[current].pop()
            if not links[current]: del links[current]
            links[following].remove(current)
            if not links[following]: del links[following]
            current = following
            if current == start: break
        path.moveTo((ring[-1]+ring[0])*.5)
        for index, vertex in enumerate(ring):
            path.quadTo(vertex, (vertex+ring[(index+1)%len(ring)])*.5)
        path.closeSubpath()
    return path


def paint_gesture(painter, canvas, local):
    def placed(point):
        return QPointF(local.left()+point[0]*local.width(), local.top()+point[1]*local.height())
    painter.setPen(QPen(QColor('#49e9d0'), 1.5, Qt.DashLine))
    if canvas.start and canvas.end:
        bounds = QRectF(placed(canvas.start), placed(canvas.end)).normalized()
        if canvas.drag_op:
            painter.save()
            at = placed(canvas.end) + QPointF(12, -12)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor('#075b49' if canvas.drag_op == 'add' else '#992d32'))
            painter.drawEllipse(at, 9., 9.)
            painter.setPen(QPen(Qt.white, 2))
            painter.drawLine(at-QPointF(5, 0), at+QPointF(5, 0))
            if canvas.drag_op == 'add':
                painter.drawLine(at-QPointF(0, 5), at+QPointF(0, 5))
            painter.restore()
        if canvas.owner.tool == 'ellipse':
            painter.drawEllipse(bounds)
        elif canvas.owner.tool == 'pen':
            painter.drawLine(placed(canvas.start), placed(canvas.end))
        else:
            painter.drawRect(bounds)
    knots = list(canvas.knots)
    closed = canvas.pen_handle is not None
    if canvas.owner.tool == 'pen':
        if canvas.start and not closed:
            x,y = canvas.start
            u,v = canvas.end
            knots.append((x,y,2*x-u,2*y-v,u,v))
        elif knots and canvas.hover and not closed:
            knots.append((*canvas.hover, *canvas.hover, *canvas.hover))
        elif not knots:
            knots = list(canvas.saved_knots())
            closed = bool(knots)
    if knots:
        painter.setPen(QPen(QColor('#49e9d0'), 2))
        path = QPainterPath(placed(knots[0]))
        for earlier, later in zip(knots, knots[1:] + (knots[:1] if closed else [])):
            path.cubicTo(placed(earlier[4:]), placed(later[2:]), placed(later))
        painter.drawPath(path)
        if canvas.knots and canvas.hover == canvas.knots[0][:2] and len(canvas.knots) >= 3:
            painter.drawEllipse(placed(canvas.knots[0]), 7., 7.)
        for knot in knots:
            painter.drawLine(placed(knot[2:]), placed(knot[4:]))
            painter.drawEllipse(placed(knot), 3., 3.)
            for offset in (2, 4):
                painter.drawEllipse(placed(knot[offset:]), 2., 2.)


class MaskGestureLayer(QWidget):
    """One owned, input-transparent Windows surface above the embedded video.

    Qt owns the native window and DPR. It lives only as long as the canvas.
    Only the vector in progress is drawn here. Selections, effects, toolbar
    and saved outlines stay on the normal compositor path.
    """
    def __init__(self, canvas):
        super().__init__(canvas, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setObjectName('maskGestureLayer')
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.NoFocus)
        self.canvas = canvas
        self.last_paint = 0.
        self.mapping = None
        self.pending = None
        ancestor = canvas
        while ancestor:
            ancestor.installEventFilter(self)
            ancestor = ancestor.parentWidget()

    def eventFilter(self, watched, event):
        if self.isVisible():
            if event.type() in (QEvent.Move, QEvent.Resize):
                self.present()
            elif event.type() in (QEvent.Hide, QEvent.WindowDeactivate):
                self.dismiss()
        return False

    def dismiss(self):
        self.pending = None
        self.hide()

    def present(self):
        canvas = self.canvas
        self.mapping = canvas.owner.mapping()
        if not self.mapping or not canvas.isVisible():
            self.dismiss()
            return
        origin = canvas.mapToGlobal(QPoint())
        if self.pos() != origin or self.size() != canvas.size():
            self.setGeometry(origin.x(), origin.y(), canvas.width(), canvas.height())
        if self.isHidden():
            self.show()
        # Flush a new sample ahead of unrelated workbench invalidations.
        # Coalesce bursts from high polling rate mice in the Qt event loop.
        if monotonic() - self.last_paint >= .004:
            self.repaint()
        else:
            self.update()

    def paintEvent(self, event):
        if not self.mapping:
            return
        local, matrix = self.mapping
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setTransform(matrix)
            if self.canvas.edge_preview is not None:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawImage(local, self.canvas.edge_preview)
            elif self.pending:
                x, y, u, v = self.pending
                painter.setPen(QPen(QColor('#49e9d0'), 1.5, Qt.DashLine))
                painter.drawRect(QRectF(local.x()+x*local.width(), local.y()+y*local.height(),
                                        (u-x)*local.width(), (v-y)*local.height()).normalized())
            else:
                paint_gesture(painter, self.canvas, local)
        finally:
            painter.end()
            self.last_paint = monotonic()


class MaskCanvas(QWidget):
    def __init__(self, controller):
        super().__init__(controller.page.video)
        self.owner = controller
        self.setObjectName('objectMaskCanvas')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.start = self.end = None
        self.knots, self.points = [], []
        self.hover = self.pen_handle = None
        self.box = None
        self.fresh_pick = False
        self.drag_op = self.pending_op = ''
        self.waiting_box = False
        self.draft_alpha = None
        self.gesture_unavailable = False
        self.gesture = self.edge_source = self.edge_preview = None
        self.drag_timer = QTimer(self, singleShot=True, interval=32)
        self.drag_timer.timeout.connect(self.drag_preview)
        self.parentWidget().installEventFilter(self)
        # The tools on the picture (2026-12-04). Never shown as a widget: paint_layers renders it into the
        # guide layer, and the mouse handlers below ask it which button a point is on.
        from .object_mask_panel import CanvasDock
        self.dock = CanvasDock(self, controller)
        self.modifier_down = False
        self.dock_shown, self._dock_down, self._dock_drag = False, None, None
        # 2026-12-06 (user): with the object mask tool on, the pointer says it draws.
        self.setCursor(Qt.CrossCursor)
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Resize, QEvent.Show) and watched is self.parentWidget():
            self.owner.defer_paint()
        return False

    def event(self, event):
        # Esc belongs to the mask tool while it is on (2026-12-06), not to a window shortcut. Qt asks
        # the canvas first (ShortcutOverride); it is handled there, and the key press that may
        # follow is not handled a second time.
        kind = event.type()
        if kind in (QEvent.UngrabMouse, QEvent.FocusOut, QEvent.Hide, QEvent.WindowDeactivate) and hasattr(self, '_dock_down'):
            self.cancel_pointer()
        if kind == QEvent.ToolTip and hasattr(self, 'dock_shown'):
            # The panel on the picture is drawn, not made of widgets: its tooltips are asked for here.
            tip, spot = self.dock.tip_at(event.pos()) if self.dock_shown else ('', None)
            if tip:
                QToolTip.showText(event.globalPos(), tip, self, spot)
            else:
                QToolTip.hideText()
            event.accept()
            return True
        if kind == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape:
            event.accept()
            if not event.isAutoRepeat():
                self.escape()
                self._escaped = True
            return True
        if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape and getattr(self, '_escaped', False):
            self._escaped = False
            event.accept()
            return True
        return super().event(event)

    def separate_gesture(self):
        return self.gesture is not None and not self.gesture.isHidden()

    def draw_gesture(self):
        if self.gesture_unavailable or (self.gesture is None and QApplication.platformName() != 'windows'):
            self.owner.defer_paint()
            return
        try:
            if self.gesture is None:
                self.gesture = MaskGestureLayer(self)
            self.gesture.pending = None
            self.gesture.present()
        except RuntimeError:
            # The platform surface can go away when reparenting a native video view.
            self.gesture_unavailable = True
            self.gesture = None
            self.owner.defer_paint()

    def preview_edge(self, field, value):
        """Use source pixel units, with one bounded alpha for the entire slider drag."""
        owner = self.owner
        if not self.edge_source:
            mask = owner.current()
            if (not mask or not owner.frame or not owner.paused or not owner.opened or owner.tracking
                    or mask.id in owner.scene.hidden_masks or not mask.active_at(owner.frame.ms)):
                return
            size = owner.frame.rgb.shape[1::-1]
            scale = min(1., 320 / max(size))
            small = tuple(max(1, round(v*scale)) for v in size)
            self.edge_source = field, mask, owner.frame, scale, mask.alpha(owner.frame.ms, small, styled=False)
            owner.defer_paint()
        name, mask, frame, scale, raw = self.edge_source
        if name != field or owner.current() is not mask or frame is not owner.frame:
            self.cancel_edge()
            return
        from ..timeline.object_masks import style_alpha
        values = dict(feather=mask.feather, expand=mask.expand, edge=mask.edge)
        values[field] = value
        values['feather'] *= scale
        values['expand'] *= scale
        if values['edge'] < 0:
            values['edge'] *= scale
        alpha = style_alpha(raw, invert=mask.invert, **values)
        self.edge_preview = pending_outline(alpha, TINTS.get(owner.tint))
        self.draw_gesture()

    def cancel_edge(self):
        if not self.edge_source:
            return
        field, mask = self.edge_source[:2]
        slider = self.owner.panel.sliders[field]
        slider.blockSignals(True)
        slider.setSliderDown(False)
        slider.setValue(getattr(mask, field))
        slider.blockSignals(False)
        self.end_gesture()
        self.owner.panel._slid(field, slider.value(), cancel=True)
        self.owner.panel.slider_rows[field].glyph.set_value(slider.value())
        self.owner.defer_paint()

    def end_gesture(self):
        self.edge_source = self.edge_preview = None
        if self.gesture is not None:
            self.gesture.dismiss()

    def escape(self):
        """Esc first lets go of the mask (the next drag makes a new one), then leaves the tool."""
        if self.start is not None or self._dock_drag is not None or self._dock_down is not None:
            self.cancel_pointer()
            return
        if self.owner.selected is not None or self.knots or self.points or self.box:
            self.owner.new_mask()
        else:
            self.owner.page.object_mask_button.setChecked(False)

    def clear_draft(self, prompts=True):
        self.cancel_edge()
        self.end_gesture()
        self.drag_timer.stop()
        self.start = self.end = self.draft_alpha = None
        self.knots.clear()
        self.hover = self.pen_handle = None
        self.drag_op = self.pending_op = ''
        self.waiting_box = False
        if prompts:
            self.points.clear()
            self.box = None
            self.fresh_pick = False

    def normalized(self, pos, clamp=False):
        mapping = self.owner.mapping()
        if mapping is None:
            return None
        local, matrix = mapping
        inverse, ok = matrix.inverted()
        if not ok:
            return None
        mapped = inverse.map(pos)
        if not clamp and not local.contains(mapped):
            return None
        return (float(np.clip((mapped.x()-local.x())/local.width(), 0, 1)),
                float(np.clip((mapped.y()-local.y())/local.height(), 0, 1)))

    def pixel_prompts(self, box=None):
        width, height = self.owner.frame.rgb.shape[1::-1]
        points = [(min(width-1, int(col*width)), min(height-1, int(row*height)), label)
                  for col, row, label in self.points]
        bounds = box if box is not None else self.box
        if bounds is not None:
            bounds = tuple(round(value*scale) for value, scale in zip(bounds, (width,height,width,height)))
        return points, bounds

    def bubble_hidden(self):
        return self.edge_source is not None or self.modifier_down or self.start is not None or bool(self.knots)

    def hide_for_modifiers(self, down):
        if self.modifier_down == down:
            return
        self.modifier_down = down
        if down:
            self.dock.set_hot(None)
            self.setCursor(Qt.CrossCursor)
            if self._dock_drag is not None or self._dock_down and self._dock_down.parentWidget() is self.dock.islands['bubble']:
                self.cancel_pointer()
        self.owner.defer_paint()

    def cancel_pointer(self):
        if self.start is None and self._dock_down is None and self._dock_drag is None:
            return
        self.end_gesture()
        if self._dock_down:
            self._dock_down.setDown(False)
        if self.pen_handle is not None:
            self.knots.clear()
        self.drag_timer.stop()
        self._dock_down = self._dock_drag = self.start = self.end = self.pen_handle = self.draft_alpha = None
        self.drag_op = ''
        self.setCursor(Qt.CrossCursor)
        self.owner.defer_paint()

    def _on_dock(self, event):
        # Input can arrive before the coalesced guide repaint.
        island = self.dock.island_at(event.position().toPoint()) if self.dock_shown else None
        return island is not None and not (island == 'bubble' and
            (self.bubble_hidden() or event.modifiers() & (Qt.ShiftModifier | Qt.AltModifier)))

    def _near(self, point, pos, radius=8):
        local, transform = self.owner.mapping()
        screen = transform.map(QPointF(local.x()+point[0]*local.width(), local.y()+point[1]*local.height()))
        return (screen-pos).manhattanLength() <= radius

    def saved_knots(self):
        mask = self.owner.current()
        frame = self.owner.frame
        if not mask or frame is None or not mask.active_at(frame.ms):
            return ()
        return next((key.shape.coords for key in mask.keys if key.ms == frame.ms and key.shape.kind == 'pen'), ())

    def move_handle(self, pos):
        index, offset = self.pen_handle
        knot = list(self.knots[index])
        if offset == 0:
            dx, dy = pos[0]-knot[0], pos[1]-knot[1]
            knot = [v+(dy if i%2 else dx) for i,v in enumerate(knot)]
        else:
            knot[offset:offset+2] = pos
        self.knots[index] = tuple(knot)

    def point_click(self, pos, screen, positive):
        # A click on a marker removes just that prompt. With no positive seed left
        # an existing object can still be refined from its saved bounding box.
        for i, point in enumerate(self.points):
            if self._near(point, screen):
                self.points.pop(i)
                break
        else:
            self.points.append((*pos, int(positive)))
        if self.owner.frame is None:
            self.waiting_box = True
            self.owner.message('正在读取暂停帧，点选将在就绪后开始。')
            self.owner._watch_wait()
        else:
            self.owner.segment()
        self.owner.defer_paint()

    def mousePressEvent(self, event):
        if self._on_dock(event):
            hit = self.dock.button_at(event.position().toPoint())
            if event.button() == Qt.LeftButton and hit is not None and hit.isEnabled():
                self._dock_down = hit
                hit.setDown(True)
                self.owner.defer_paint()
            elif event.button() == Qt.LeftButton and hit is None and self.dock.island_at(event.position().toPoint()) == 'bubble':
                # The bubble sits on a little of the picture: it can be pulled aside by its body.
                self._dock_drag = (event.position().toPoint(), QPoint(self.dock.offset))
                self.setCursor(Qt.ClosedHandCursor)
            return
        if event.button() == Qt.RightButton and self.owner.tool == 'pen':
            self.close_pen()
            return
        ai = self.owner.tool in ('box', 'positive', 'negative')
        if event.button() not in ((Qt.LeftButton, Qt.RightButton) if ai else (Qt.LeftButton,)) or not self.owner.editable(wait_for_frame=ai):
            return
        pos = self.normalized(event.position())
        if pos is None:
            return
        if ai and self.owner.selection_waiting() and self.owner._combining_box:
            self.owner.message('请等当前加减选完成再调整。')
            return
        self.setFocus()
        self.dock.offset = QPoint()
        self.dock.avoid = event.position().toPoint()
        tool = self.owner.tool
        if tool == 'pen':
            if len(self.knots) >= 3 and self._near(self.knots[0], event.position()):
                self.close_pen()
                return
            saved = self.saved_knots() if not self.knots else ()
            for i, knot in enumerate(saved):
                for offset in (0, 2, 4):
                    if self._near(knot[offset:], event.position()):
                        self.knots = list(saved)
                        self.pen_handle = (i, offset)
                        self.start = self.end = pos
                        self.draw_gesture()
                        self.owner.defer_paint()
                        return
        self.drag_op = ''
        if tool in ('box', 'rect', 'ellipse') and event.button() == Qt.LeftButton:
            mods = event.modifiers()
            self.drag_op = ('subtract' if mods & Qt.AltModifier else 'add' if mods & Qt.ShiftModifier else '')
            if self.drag_op and self.owner.selection_waiting():
                self.owner.message('请等上一次框选完成后再加减。')
                return
        subtract = event.button() == Qt.RightButton
        if ai and (subtract or tool in ('positive', 'negative')):
            if subtract and not (self.owner.current() or self.box or self.points):
                self.owner.message('先用左键点选或拖框，再减去杂物。')
                return
            self.point_click(pos, event.position(), not subtract and tool != 'negative')
        else:
            self.start = self.end = pos
            self.draw_gesture()
        self.owner.defer_paint()

    def mouseMoveEvent(self, event):
        if not (event.buttons() & Qt.LeftButton):
            self.cancel_pointer()
        if self._dock_drag is not None:
            start, offset = self._dock_drag
            self.dock.offset = offset + event.position().toPoint() - start
            self.owner.defer_paint()
        elif self.start is not None:
            self.end = self.normalized(event.position(), True) or self.start
            if self.pen_handle is not None:
                self.move_handle(self.end)
            # With SAM 2.1 only the box is drawn while dragging (2026-12-04): the 176 px colour
            # guess jumped about under the pointer and was not what the model returns on release.
            if self.owner.tool == 'box' and not self.owner.model_selects() and not self.drag_timer.isActive():
                self.drag_timer.start()
            self.draw_gesture()
        elif self._dock_down is None:
            hit = self.dock.button_at(event.position().toPoint()) if self._on_dock(event) else None
            if hit is not None and not hit.isEnabled():
                hit = None
            if self.owner.tool == 'pen' and self.knots:
                self.hover = self.normalized(event.position(), True)
                if len(self.knots) >= 3 and self._near(self.knots[0], event.position()):
                    self.hover = self.knots[0][:2]
                self.draw_gesture()
            if self.dock.set_hot(hit):
                if hit is not None:
                    self.setCursor(Qt.PointingHandCursor)
                    # Hover feedback belongs to the dock; preserve the segmentation status.
                else:
                    self.setCursor(Qt.CrossCursor)
                self.owner.defer_paint()

    def leaveEvent(self, event):
        if self.dock.set_hot(None):
            self.setCursor(Qt.CrossCursor)
            self.owner.defer_paint()
        super().leaveEvent(event)

    def drag_preview(self):
        if (self.owner.tool == 'box' and self.start and self.end and self.owner.frame is not None
                and not self.owner.model_selects()):
            points, box = self.pixel_prompts((*self.start, *self.end))
            self.draft_alpha = local_segment(self.owner.frame.rgb, points, box, limit=176)
            self.owner.paint_layers()

    def mouseReleaseEvent(self, event):
        if self._dock_drag is not None:
            self._dock_drag = None
            self.setCursor(Qt.CrossCursor)
            return
        if self._dock_down is not None:
            button, self._dock_down = self._dock_down, None
            button.setDown(False)
            if event.button() == Qt.LeftButton and self.dock.button_at(event.position().toPoint()) is button:
                if button.parentWidget() is self.dock.islands['bubble']:
                    self.dock.pressed(button.objectName().removeprefix('maskDock_'))
                button.click()
            self.owner.defer_paint()
            return
        if event.button() != Qt.LeftButton or self.start is None:
            return
        operation, self.drag_op = self.drag_op, ''
        self.dock.avoid = event.position().toPoint()
        start = self.start
        finish = self.normalized(event.position(), True) or start
        self.start = self.end = None
        self.drag_timer.stop()
        tool = self.owner.tool
        area = min(abs(finish[0]-start[0]), abs(finish[1]-start[1])) > .002
        point = tool == 'box' and self._near(start, event.position(), radius=5)
        if tool == 'box' and self.separate_gesture() and self.owner.engine_loaded() and area and not point:
            # Keep the accepted box visible while a warm decode is in flight.
            # Never race a cheap decode with an expensive interim guide upload.
            self.gesture.pending = (*start, *finish)
            self.gesture.present()
        elif tool != 'pen' or self.pen_handle is not None:
            self.end_gesture()
        if self.pen_handle is not None:
            self.move_handle(finish)
            self.pen_handle = None
            self.close_pen()
        elif tool == 'pen':
            self.hover = start
            self.knots.append((*start, 2*start[0]-finish[0], 2*start[1]-finish[1], *finish))
            self.draw_gesture()
        elif point:
            self.point_click(finish, event.position(), operation != 'subtract')
        elif area and tool in ('rect', 'ellipse'):
            self.owner.commit_shape(Shape.box(tool, (*start, *finish)), operation=operation)
        elif area and tool == 'box':
            # A new box is a new selection: ± points left from the previous one would bend it.
            self.points.clear()
            self.box = (*start, *finish)
            self.pending_op = operation
            self.owner._combining_box = bool(operation)
            if self.owner.frame is None:
                self.waiting_box = True
                self.owner.message('正在读取暂停帧，框选将在就绪后开始。')
                self.owner._watch_wait()
            else:
                self.owner.segment()
                if self.separate_gesture() and self.owner.selection_waiting():
                    self.owner.preview_timer.start(48)
        self.owner.defer_paint()

    def close_pen(self):
        if len(self.knots) >= 3:
            shape = Shape.pen(self.knots)
            self.clear_draft()
            self.owner.commit_shape(shape)

    def mouseDoubleClickEvent(self, event):
        if self._on_dock(event) or self.owner.tool != 'pen':
            return self.mousePressEvent(event)
        if self.owner.tool == 'pen' and event.button() == Qt.LeftButton:
            self.start = self.end = None
            self.end_gesture()
            self.close_pen()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Undo):
            self.owner.page.undo_stack.undo()
        elif event.matches(QKeySequence.Redo):
            self.owner.page.undo_stack.redo()
        elif event.key() in (Qt.Key_Backspace, Qt.Key_Delete) and self.knots:
            self.knots.pop()
            if self.knots:
                self.draw_gesture()
            else:
                self.end_gesture()
            self.owner.defer_paint()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.close_pen()
        elif event.key() == Qt.Key_Escape:
            self.escape()
        else:
            return super().keyPressEvent(event)
        event.accept()

    def paintEvent(self, event):
        painter = QPainter(self)
        for slot, image in self.owner.rasters.items():
            if slot not in self.owner.native:
                painter.drawImage(self.rect(), image)
        painter.end()


TOOL_ICONS = dict(rect='fa5s.square', ellipse='fa5s.circle', pen='fa5s.pen-nib', positive='fa5s.plus-circle',
                  negative='fa5s.minus-circle', box='fa5s.vector-square')

class MaskController(QObject):
    arrived = Signal(str, object, object, str)
    outlines_ready = Signal(object)
    # 2026-12-10: tracking started, went further or stopped (the 父级 card shows how far it got).
    tracking_changed = Signal()

    def __init__(self, page, layout):
        super().__init__(page.video)
        self.page, self.layout = page, layout
        self.scene = page.video_compositor
        self.scene.mask_editor = self
        self.panel = self.canvas = None
        self.opened = False
        self.paused_edit_ms = None
        # AI 框选 is what the panel recommends, so it is the tool a first drag uses (2026-12-04).
        self.tool, self.selected = 'box', None
        self.defaults = dict(use='none', strength=32, feather=0, edge=0, expand=0, invert=False, replacement_color=ObjectMask.replacement_color)
        self.tint, self.track_step, self.track_profile = 'red', 1, 'standard'
        self._pending_track = self._track_notice = None
        self._model_checked, self._warming = (0., False), False
        from ..media import sam2_engine, sam2_preheat
        self.preheat = sam2_preheat.Schedule()
        self.warm_policy = self._saved_policy = sam2_preheat.load_policy()
        sam2_engine.set_small(self.warm_policy == sam2_preheat.SMALL)
        self._reach = None                      # watches the pointer over the mask tool's buttons
        self._cleared = False                   # the load now under way found room: it is loading, not only asking
        self._asked = False                     # 「载入」 was pressed and is still to be done
        import weakref
        sam2_preheat.live = weakref.ref(self)
        self._released = False                  # 「释放显存」: nothing is loaded again until the tool is taken up
        self._prepared_frame = self._preparing = None
        self._frame_tries = sam2_preheat.FrameTries()
        self._prepare_timer = QTimer(self, singleShot=True, interval=165)
        self._prepare_timer.timeout.connect(self._prepare_frame)
        self._idle_timer = QTimer(self, interval=5000)
        self._idle_timer.timeout.connect(self._idle_warm)
        self._idle_timer.start()
        self._pace()
        self.target = self.frame = self.target_token = self.desired = None
        self.layers = ()
        self.paused = True
        self.frame_queue = self.frame_job = self.seg_job = self.seg_queue = None
        self._frame_windows, self._displayed_stamps = {}, {}
        self._read_cancel = threading.Event()
        self._frame_pool = self._preview_decoder = None
        self._seek_debounce = QTimer(self, singleShot=True, interval=12)
        self._seek_debounce.timeout.connect(self._next_frame)
        self.seg_epoch = 0
        self._combining_box = False
        self._still_job = None
        self._new_still = None
        self.still_ahead, self._ahead_wanted = PictureAhead(), None
        self._ahead_timer = QTimer(self, singleShot=True, interval=250)
        self._ahead_timer.timeout.connect(self._picture_ahead)
        self._png_job = None
        self.tracking = self.cancel = None
        self.live_frame = self.track_span = self._contours = self._guide_state = None
        # Tracking leaves its newest frame here; the window picks it up a few times a second
        # instead of being waited on for every frame (2026-12-04).
        self._track_latest = self._track_shown = None
        # What the ring says: the direction asked for, the stretches the object was out of view in
        # this run, and (afterwards) what the run came to.
        self._track_direction, self._track_gaps, self._absent_from = 'both', [], None
        self._track_anchor, self._track_started = 0, monotonic()
        self.track_summary = self._object_box = None
        self.track_timer = QTimer(self, interval=TRACK_REFRESH_MS)
        self.track_timer.timeout.connect(self._progress)
        self.writing = False
        self._written_command = None
        self.rasters, self.native, self.foregrounds = {}, set(), {}
        from .object_mask_panel import UsePreviews
        self.previews, self._pictured = UsePreviews(), None
        self.playing_foreground = None
        self.foreground_owner = None
        self.generation = 0
        self.preview_timer = QTimer(self, singleShot=True, interval=12)
        self.preview_timer.timeout.connect(self.paint_layers)
        # A selection that is waiting (for the model to load, for the frame) says so on the picture.
        self._wait_since = None
        self._wait_timer = QTimer(self, interval=250)
        self._wait_timer.timeout.connect(self._wait_tick)
        self._other_guides = {}
        self._outlines_busy = False
        self._outlines_wanted = None
        self.outlines_ready.connect(self._accept_outlines, Qt.QueuedConnection)
        self.arrived.connect(self._receive, Qt.QueuedConnection)
        _close_engine_with_app()
        if hasattr(page.undo_stack, 'documentIndexChanged'):
            page.undo_stack.indexChanged.connect(self._reflect_history_selection)
        getattr(page.undo_stack, 'documentIndexChanged', page.undo_stack.indexChanged).connect(self.history_changed)
        page.object_mask_button.toggled.connect(self.open)

    def message(self, text):
        self._track_notice = None
        if self.panel:
            self.panel.status.setText(text)

    def open(self, visible):
        self.opened = bool(visible)
        if not visible:
            self._cancel_prepare()
        sync_mask_card(self.page)                  # shown before the panel scrolls to it
        self.paused_edit_ms = int(self.page.timeline.playhead_ms) if visible and hasattr(self.page, 'timeline') else None
        # 2026-12-03 (user, design ③): the panel lives in the tool panel's
        # 蒙版 page instead of under the video; the top-bar button opens it.
        host = getattr(self.page, 'mask_page', None)
        if visible and self.panel is None:
            from .object_mask_panel import MaskPanel
            self.panel = MaskPanel(self)
            if host is not None:
                host.adopt(self.panel)
            else:
                self.layout.addWidget(self.panel)
        if self.panel:
            self.panel.setVisible(visible)
        if host is not None:
            host.set_editing(bool(visible))
        # 2026-12-06 (user): editing is the timeline's object mask tool; the masks are listed in the
        # 视频 page's 对象蒙版 card (show_tool_panel('mask') opens it there), like Premiere's effect controls.
        from . import object_mask_tool
        if visible and host is not None and callable(getattr(self.page, 'show_tool_panel', None)):
            object_mask_tool.select_target(self.page)
            self.page.show_tool_panel('mask')
        object_mask_tool.install(self, bool(visible))
        object_mask_tool.sync_buttons(self.page, bool(visible))
        object_mask_tool.reflect_shape(self.page, self.tool)
        if visible and self.canvas is not None:
            self.canvas.setFocus()
        if not visible:
            self._forget_ahead()
            self.preheat.relax()
            self.abandon_tracking()
            self.discard_input()
            self.set_solo(False)
        elif getattr(self.page, 'project', None):
            self.page.video.set_paused(True)
            self.warm_engine()
        self._recompose()
        sync_mask_card(self.page)

    # ---- SAM 2.1 process
    def _engine_status(self):
        # Panel labels and warm-up ask the same question during one open. "Ready" is asked again seldom: four looks at
        # the disk held the window for 0.4 s on a busy one (2026-12-26). A download that ends is seen within a second.
        now = monotonic()
        if now - self._model_checked[0] > (10 if self._model_checked[1] else 1) or not hasattr(self, '_engine_status_text'):
            from ..media import sam2_engine
            self._engine_status_text = sam2_engine.status()
            self._model_checked = (now, self._engine_status_text == 'ready')
        return self._engine_status_text

    def model_selects(self):
        return self._engine_status() == 'ready'

    def engine_loaded(self):
        from ..media import sam2_engine
        return sam2_engine.loaded()

    def _waits(self):
        """The present choice loads the model by itself, and it was not sent away by hand."""
        from ..media import sam2_preheat
        return not self._released and self.warm_policy in (sam2_preheat.SMART, sam2_preheat.ENTER)

    def engine_state(self):
        """One of ``sam2_preheat.STATES``: what the model is really doing, asked of the worker itself."""
        from ..media import sam2_preheat
        return sam2_preheat.state_of(loaded=self.engine_loaded(), loading=self._warming and self._cleared or self.seg_job is not None,
                                     released=self._released, reason=self.preheat.reason)

    def _pace(self):
        """优先速度 looks every second until the model is there, the others every five."""
        from ..media import sam2_preheat
        wanted = 1000 if self.warm_policy == sam2_preheat.ENTER and not self.engine_loaded() else 5000
        if self._idle_timer.interval() != wanted:
            self._idle_timer.setInterval(wanted)

    def engine_label(self, short=False):
        from ..i18n import tr
        status = self._engine_status()
        if self.engine_loaded():
            # Said for the first try only: a frame that is tried again must not make the badge flicker.
            if self._preparing and self._preparing[0] == self.target_token and not self._frame_tries.failures:
                return 'SAM 2.1 · ' + str(tr('正在准备当前帧'))
        if status == 'ready' or self.engine_loaded():
            from ..media import sam2_preheat
            state = self.engine_state()
            if state == 'none' and self._waits() and self.preheat.reason:
                return 'SAM 2.1 · ' + self.preheat.short()          # what it waits for says more than 未载入
            if state == 'held' and short:
                return 'SAM 2.1 · ' + self.preheat.short()
            return 'SAM 2.1 · ' + str(tr(sam2_preheat.STATES[state]))
        reason = {'no-model': '建议下载 SAM 2.1', 'no-runtime': '缺少模型运行环境',
                  'unsupported': 'SAM 2.1 当前不可用'}.get(status, status)
        basic = str(tr('基础颜色分割'))
        return basic if short else str(tr('{reason}（{detail}）', reason=basic, detail=str(tr(reason))))

    def engine_words(self):
        """The badge's tooltip: why the model is not there yet, and that a box loads it at once."""
        from ..i18n import tr
        label = self.engine_label()
        if self.engine_loaded() or not self.model_selects():
            return label
        why = '' if self._warming or self.seg_job is not None or self._released else self.preheat.words()
        return label + ('\n' + why if why else '') + '\n' + str(tr('直接在画面上框选也行，会马上载入。'))

    def set_warm_policy(self, policy, *, save=False):
        from ..media import sam2_engine, sam2_preheat
        policy = sam2_preheat.policy_of(policy)
        if save:
            sam2_preheat.save_policy(policy)
            self._saved_policy = policy
        self.warm_policy, self._released, self._asked = policy, False, False
        self._pace()
        sam2_engine.set_small(policy == sam2_preheat.SMALL)
        self._cancel_prepare()
        self.preheat.film = None                # the wait starts again under the new choice
        if self.panel:
            box = self.panel.warm_box
            blocked = box.blockSignals(True)
            box.setCurrentIndex(box.findData(policy))
            box.blockSignals(blocked)
            self.panel.reflect_engine()

    def _film(self):
        """What the model would be loaded for: the open film, or None on the home page and without a picture."""
        page = self.page
        project = getattr(page, 'project', None)
        if (not project or not page.isVisible() or getattr(page, '_project_view_state', '') != 'open'
                or not any(t.enabled and not t.locked and any(c.enabled for c in t.clips) for t in project.video_tracks)):
            return None
        return id(project)

    def _app_working(self):
        page = self.page
        return bool(self.tracking or getattr(page, '_recognition_running', False)
                    or getattr(page.window(), '_run_in_progress', False) or getattr(page, 'export_workspace', None))

    def _playing(self):
        return not self.page.video._paused or bool(getattr(self.page.video, 'playback_intended', False))

    def _quiet(self):
        """The frame on screen may be encoded now: nothing plays, nothing is held, nothing heavy runs."""
        return (self.warm_policy in ('auto', 'enter') and self._film() is not None and not self._app_working()
                and not self.seg_job and not self._playing() and not QApplication.activeModalWidget()
                and not QApplication.mouseButtons())

    def _idle_warm(self, *, requested=False):
        """Ask the schedule whether SAM 2.1 may be loaded now. ``requested``: the mask tool was opened or
        pointed at, which goes ahead of everything but a real shortage and a job that needs the card.
        「载入」 is obeyed under every choice, and asked again until the model is there."""
        from ..media import sam2_engine, sam2_preheat
        from ..system import gpu_room
        saved = sam2_preheat.load_policy()
        if saved != self._saved_policy:         # changed on the settings page meanwhile
            self._saved_policy = saved
            self.set_warm_policy(saved)
        if self._reach is None:
            from .object_mask_tool import watch_buttons
            self._reach = watch_buttons(self)
        film, plan, room = self._film(), self.preheat, gpu_room.busy()
        self._pace()
        if film is not None:
            plan.enter(film)
            if requested:
                self._released = False
                plan.hurry()
        if room and sam2_engine.loaded():
            # In use when the job began, or loaded by a box since. An open tool alone does not hold it: nothing is
            # kept or prepared now, and it goes once no selection has come for a while.
            if not self.seg_job and not self.tracking and sam2_engine.unused_for() >= YIELD_AFTER:
                self._work('yield', None, sam2_engine.make_way)
            return
        if film is None:
            return
        if sam2_engine.loaded():
            self._released = self._asked = False
            if self.warm_policy != sam2_preheat.SMALL:
                sam2_engine.keep()              # not loaded twice in one session of work
            plan.done()
            self._schedule_prepare()
            return
        if self._warming:
            if requested:
                sam2_engine.hurry()
            return
        if self._released or self.seg_job is not None or not self.model_selects():
            return
        page, before = self.page, plan.reason
        asked = self._asked or self.opened and plan.urgent     # the user just opened the tool; one left open asks for nothing
        stage = plan.by_hand(room) if self._asked else plan.stage(self.warm_policy, (page.undo_stack.index(), int(page.timeline.playhead_ms)),
                           playing=self._playing(), working=self._app_working() and not asked,
                           held=bool(QApplication.activeModalWidget() or QApplication.mouseButtons()), room=room)
        if stage is not None:
            urgent = stage == 'urgent'
            gentle = not urgent and self.warm_policy != sam2_preheat.ENTER

            def load():
                from ..exports.export_acceleration import device_observation
                from ..exports.studio_render_queue import existing_render_queue
                queue = existing_render_queue()
                if not asked and queue and queue.unfinished_count():
                    return 'working', ''
                blocked = sam2_engine.preheat_block(device_observation, stage)
                if blocked[0]:
                    return blocked
                self._cleared = True
                self._work_says('loading', film)
                # Given up for a job that began meanwhile: that is no failure to wait a minute for.
                return ('', '') if sam2_engine.prewarm(urgent, gentle) else ('room' if gpu_room.busy() else 'failed', '')

            self._warming, self._cleared = True, False
            self._work('warm', film, load)
        if self.opened and self.panel and (stage is not None or plan.reason != before):
            self.panel.reflect_engine()

    def warm_engine(self):
        if self.model_selects():
            self._idle_warm(requested=True)

    def reached_for_tool(self):
        """The pointer rests on the tool's button. After 「释放显存」 only using the tool loads the model again."""
        if not self._released:
            self.warm_engine()

    def left_tool(self):
        if not self.opened:
            self.preheat.relax()

    def _cancel_prepare(self):
        self._prepare_timer.stop()
        self._prepared_frame = None
        if self._preparing:
            self._preparing[-1].set()

    def _schedule_prepare(self):
        if (self.opened and self.paused and self.tool in ('box', 'positive', 'negative')
                and self.frame is not None and self.target_token and not self._preparing
                and self.warm_policy in ('auto', 'enter') and not self.tracking and not self.seg_job
                and self._prepared_frame != (self.target_token, id(self.frame))
                and self._frame_tries.allowed((self.target_token, id(self.frame))) and self.engine_loaded()):
            self._prepare_timer.start()

    def _prepare_frame(self):
        if not self._quiet():
            if self.opened and self.paused and QApplication.mouseButtons():
                self._prepare_timer.start()     # a button is held: look again when it is let go
            return
        if (not self.opened or not self.paused or self._preparing or not self.target_token
                or self.tool not in ('box', 'positive', 'negative')
                or self.frame is None or not self.engine_loaded()):
            return
        from ..exports.studio_render_queue import existing_render_queue
        from ..system import gpu_room
        if gpu_room.busy():
            return                              # preparing would keep the model from giving way
        queue = existing_render_queue()
        if queue and queue.unfinished_count():
            return                              # an export in the background: the five-second timer looks again
        rgb = self.frame.rgb
        cancel = threading.Event()
        token = self._preparing = self.target_token, id(self.frame), cancel

        def prepare():
            # The next box encodes this very frame anyway, so a busy graphics card is no reason to leave it
            # (a decoder at 5 % used to be); an export or another reservation is.
            from ..media import sam2_engine
            return (not cancel.is_set() and not (queue and queue.unfinished_count())
                    and sam2_engine.prepare_frame(rgb, cancel.is_set))

        self._work('prepare', token, prepare)
        if self.panel:
            self.panel.reflect_engine()

    def load_engine(self):
        """「载入」. The answer comes back as the state; what is in the way is said at once."""
        if self.engine_loaded() or not self.model_selects():
            return
        self._released, self._asked, self.preheat.next = False, True, 0.
        self._idle_warm(requested=True)
        self.message('正在载入 SAM 2.1…' if self._warming else self.engine_words())

    def release_engine(self):
        if self.tracking or self.seg_job is not None:
            return
        from ..media import sam2_engine
        self._cancel_prepare()
        self._released, self._asked = True, False
        self.preheat.done()
        self.message('正在释放 SAM 2.1 占用的显存…')
        self._work('unload', None, sam2_engine.shutdown)

    def refresh(self):
        page = self.page
        if getattr(page, 'project', None) is None or not hasattr(page, 'timeline'):
            self.sync([], 0, True)
            return
        stamp = int(page.timeline.playhead_ms)
        # The same layers the scene draws: without eye-hidden masks, and one layer alone while 「独显」 is on.
        layers = self.scene._without_hidden(page._multitrack_preview_layers(stamp))
        self.sync(layers, stamp, bool(page.video.playback_position_snapshot().paused))

    def _ensure_canvas(self):
        if self.canvas is None:
            self.canvas = MaskCanvas(self)
        self.canvas.setGeometry(self.scene.geometry())

    def _identity(self):
        if self.target is None:
            return None
        track, clip, asset = self.target
        return (id(self.page.project), track.id, clip.id, asset.asset_id, str(asset.canonical_source))

    def masks(self):
        if self.target is None:
            return ()
        clip = self.target[1]
        return self.scene.records.get(clip.id, (clip.effects or {}).get(EFFECT_KEY))

    def current(self):
        return next((mask for mask in self.masks() if mask.id == self.selected), None)

    def reflect(self):
        if self.panel:
            if not self._model_checked[1]:
                # A newly installed runtime can make an absent model downloadable.
                # Refresh failed probes once per panel update, not for each chip.
                self._model_checked = (0., False)
            self.panel.reflect(self.masks(), self.current(), self.defaults, self.tracking is not None)
        self._schedule_ahead()
        self.defer_paint()              # the dock on the picture shows the same state

    def sync(self, layers, project_ms, paused):
        relevant = self.opened or any((layer.get('effects') or {}).get(EFFECT_KEY) for layer in layers)
        if not relevant and self.desired is None and not self.rasters and self.foreground_owner is None:
            return
        self.paused = paused
        if not paused and self._ahead_wanted is not None:
            self._forget_ahead()
        project = getattr(self.page, 'project', None)
        self.layers = layers
        previous = self.target_token
        self.target = None
        wanted, anchors = [], []
        if project and layers and relevant:
            from ..rendering.caption_scene import active_cues
            show_foreground = True if paused else None
            from ..playback.playback_plan import playback_plan
            plan = playback_plan(project)
            active = {clip.id:(track,clip,plan.assets.get(clip.asset_id)) for track,clip in plan.video_at(project_ms)}
            selected_clip = getattr(self.page.timeline, 'selected_video_clip_id', None)
            for layer in layers:
                row = active.get(layer['clip_id'])
                if not row or row[2] is None:
                    continue
                track, clip, asset = row
                if self.opened and (self.target is None or clip.id == selected_clip):
                    self.target = row
                masks = tuple(mask for mask in self.scene.records.get(clip.id, (clip.effects or {}).get(EFFECT_KEY))
                              if mask.shields_text and mask.id not in self.scene.hidden_masks)
                if masks and show_foreground is None:
                    show_foreground = bool(active_cues(self.page, project_ms))
                if masks and show_foreground:
                    source = project_to_source(clip, project_ms)
                    if source is not None and (paused or any(mask.active_at(source) for mask in masks)):
                        wanted.append((clip.id, str(asset.canonical_source), source, masks))
                        anchors.append((clip.id, id(clip.effects.get(EFFECT_KEY)), str(asset.canonical_source)))
        identity = self._identity()
        source = project_to_source(self.target[1], project_ms) if self.target else None
        still_generator = self.target and (self.target[2].video_metadata or {}).get('generator')
        if (paused and not self.tracking and not still_generator and previous and previous[0] == identity and source is not None
                and self.frame is not None and self.frame.ms <= source < self.frame.ms + self.frame.duration_ms
                and self.frame.ms <= previous[1] < self.frame.ms + self.frame.duration_ms):
            source = previous[1]
        self.target_token = (identity, source) if identity is not None and source is not None else None
        if self.target_token != previous or not paused:
            self._cancel_prepare()
        if self.target_token != previous:
            self._pending_track = None
            self.frame = None
            self.discard_input(paint=False)
            if (previous or (None,))[0] != identity:
                self.abandon_tracking()
                self.selected = None
                self.track_span = None
        solo = self.scene.solo_clip
        if solo is not None and project is not None:
            chosen = getattr(self.page.timeline, 'selected_video_clip_id', None) if hasattr(self.page, 'timeline') else None
            if chosen != solo or not self.target or self.target[1].id != solo or not any(
                    m.use == 'cutout' for m in self.masks()):
                # Another clip was picked (or the layer is gone): the other tracks come back.
                self.scene.solo_clip = None
                QTimer.singleShot(0, self._recompose)
        if self.live_frame and self.tracking and identity == self.tracking[1]:
            self.frame = self.live_frame[0]
        elif paused and self.target_token and not any(row[0] == identity[2] for row in wanted):
            wanted.append((identity[2], identity[-1], source, ()))
        worker = self.scene._async_compositor
        sink_target = None
        if (not paused and wanted and self.scene._async_video_active and isinstance(worker, MaskFrameWorker)
                and all(key in {layer['clip_id'] for layer in self.scene._layers} for key, *_ in wanted)):
            video = self.page.video
            if callable(getattr(video.controller, 'post_raw_overlay', None)):
                rect = self.scene.geometry()
                dpr = video.devicePixelRatioF()
                from PySide6.QtCore import QRect
                device_rect = QRect(*(round(v*dpr) for v in rect.getRect()))
                single = (wanted[0][0] if len(wanted) == 1 and len(self.scene._layers) == 1
                          and not self.scene._composes_base and len(wanted[0][3]) == 1
                          and wanted[0][3][0].use == 'cutout' else None)
                if single and (not self.foreground_owner or self.foreground_owner[-1] != single):
                    video.remove_compositor_overlay(video.VIDEO_OVERLAY_ID, force=True)
                sink_target = (worker, video.controller, video._video_overlay_epoch, device_rect, tuple(anchors), single)
        if sink_target != self.foreground_owner:
            self._release_foreground()
            if sink_target:
                # Invalidate an outstanding paused read before giving the slot to playback.
                self.desired = self.frame_queue = None
                self.foregrounds.clear()
                self._drop(FOREGROUND_SLOT)
                from ..rendering.subtitle_raster_publisher import SubtitleRasterPublisher
                if video._subtitle_raster_publisher is None:
                    video._subtitle_raster_publisher = SubtitleRasterPublisher(video._compositor_overlay_dir)
                publisher = video._subtitle_raster_publisher
                controller = video.controller
                worker.set_foreground_sink(lambda image: publisher.submit(FOREGROUND_SLOT, image, device_rect, 1., controller), single)
                self.foreground_owner = sink_target
                self.native.add(FOREGROUND_SLOT)
        if sink_target:
            wanted = []
        if self.opened or wanted or self.rasters:
            self._ensure_canvas()
        signature = (self.generation, id(project), tuple(anchors), identity)
        request = (signature, tuple((row[0],row[2]) for row in wanted)) if wanted else None
        if self.desired != request:
            stamps = dict(request[1]) if request else {}
            jumped = any(not 0 <= stamps.get(key, -1)-ms <= 120 for key,ms in self._displayed_stamps.items())
            if not request or not self.desired or self.desired[0] != signature or paused or jumped:
                self.foregrounds.clear()
                self._displayed_stamps.clear()
                self._drop(FOREGROUND_SLOT)
            if paused or request is None:
                self._read_cancel.set()
            self.desired = request
            self.frame_queue = (request, wanted) if wanted else None
            if (paused and self._new_still and self.target and identity[2] == self._new_still[0]
                    and len(wanted) == 1 and not wanted[0][3]):
                _, self.frame, composed = self._new_still
                self.scene.prepared_mask_still = self.frame, self.target[1].effects[EFFECT_KEY], composed
                self.frame_queue = None
                self.selected = self.masks()[0].id
                self._restore_prompts()
                self._schedule_prepare()
                self.scene._secondary_frame_arrived()
            elif paused and previous and self.target_token != previous:
                self._seek_debounce.start()
            else:
                self._next_frame()
        if self.opened and self.target is None:
            self.message('播放头处没有可编辑的视频片段。')
        if self.target_token != previous:
            if not (self._new_still and self.frame is self._new_still[1] and
                    hasattr(self.page.undo_stack, 'documentIndexChanged')):
                self.reflect()  # The history callback already refreshes an inserted still's inspector.
            if (paused and self.target_token and self.frame is None and not self.tracking
                    and self._track_notice != (identity, self.selected, self.paused_edit_ms)):
                self.message('正在读取暂停帧，可先框住对象。')
        self.defer_paint()

    def _work(self, kind, token, function):
        def run():
            try:
                result, message = function(), ''
            except Exception as error:
                result, message = None, str(error)
            try:
                self.arrived.emit(kind, token, result, message)
            except RuntimeError:
                pass
        if kind == 'frame':
            self._frame_pool.submit(run)
        else:
            threading.Thread(target=run, name='object-mask-'+kind, daemon=True).start()

    def _work_says(self, kind, token):
        """A word from a worker thread before its work is done."""
        try:
            self.arrived.emit(kind, token, None, '')
        except RuntimeError:                    # the window is gone
            pass

    def _release_foreground(self):
        if self.foreground_owner:
            self.foreground_owner[0].set_foreground_sink(None)
            self.foreground_owner = None
            self._drop(FOREGROUND_SLOT)

    def _next_frame(self):
        if self.frame_job is not None or self.frame_queue is None:
            return
        request, wanted = self.frame_queue
        self.frame_queue, self.frame_job = None, request
        self._read_cancel = cancel = threading.Event()
        if self._frame_pool is None:
            from concurrent.futures import ThreadPoolExecutor
            from ..media.smart_object_mask import PreviewDecoder
            self._frame_pool = ThreadPoolExecutor(1, thread_name_prefix='mask-preview')
            self._preview_decoder = PreviewDecoder()
        decoder = self._preview_decoder
        windows, paused = self._frame_windows, self.paused
        stills = {}
        if paused:
            for key, path, stamp, _ in wanted:
                player = self.scene._players.get(key)
                if (player and getattr(player, '_pending_path', '') == str(Path(path))
                        and player.pts_ms <= stamp < getattr(player, 'frame_end_ms', 0) and not player.image.isNull()
                        and player._image_generation == player.generation):
                    stills[key] = (QImage(player.image), player.pts_ms, player.frame_end_ms)

        worker = self.scene._async_compositor if not paused else None
        shared = {key: worker.latest_frame(key) for key, *_ in wanted
                  if worker and key in self.scene._players and self.scene._async_video_active}

        size = self.canvas.size() if self.canvas else None
        layers = tuple(self.layers)
        selected_id = self.target[1].id if paused and self.target else None
        timed = {layer['clip_id'] for layer in layers if layer.get('one_frame')} - {selected_id}    # masks at the clip's time, as drawn
        metadata = (self.target[2].video_metadata or {}) if self.target else {}
        still_generator_kind = (metadata.get('generator') or {}).get('kind')
        target_fps = float(metadata.get('fps') or 30)
        raw = next(((layer.get('effects') or {}).get(EFFECT_KEY) for layer in layers if layer['clip_id'] == selected_id), None)
        masks_here = tuple(self.scene.records.get(selected_id, raw)) if raw else ()
        edits = tuple(m for m in masks_here if m.edits_picture)
        # A picture is one frame for its whole length, at 0: with a mask that moves, that frame is shown
        # and edited at the playhead's time, not always at the first key.
        one_picture = any(layer['clip_id'] == selected_id and layer.get('one_frame') for layer in layers)
        follows_time = (still_generator_kind == 'adjustment'
                        or one_picture and any(len(m.keys) > 1 for m in masks_here))

        def read():
            from ..media.smart_object_mask import Frame
            frames, patches = {}, {}
            for clip_id, path, stamp, masks in wanted:
                if cancel.is_set():
                    return None
                if clip_id in stills:
                    image, pts, end = stills[clip_id]
                    rgb = image.convertToFormat(QImage.Format_RGB888)
                    pixels = np.frombuffer(rgb.constBits(), np.uint8).reshape(rgb.height(), rgb.bytesPerLine())
                    frame = Frame(pts, pixels[:, :rgb.width()*3].reshape(rgb.height(), rgb.width(), 3).copy(), end-pts,
                                  _alpha_of(image))
                elif clip_id in shared:
                    decoded = shared[clip_id]
                    if decoded is None or decoded.path != path or abs(decoded.pts_ms - stamp) > 120:
                        continue
                    pixels = np.frombuffer(decoded.pixels, np.uint8).reshape(decoded.height, decoded.width, 4)
                    frame = Frame(decoded.pts_ms, pixels[:, :, 2::-1])
                else:
                    stat = Path(path).stat()
                    cache_key = (path, stat.st_mtime_ns, stat.st_size, paused)
                    batch = windows.get(cache_key, ())
                    frame = next((item for item in batch if item.ms <= stamp < item.ms+item.duration_ms), None)
                    if frame is None:
                        source = VideoFrames(path, max_side=EDITOR_SIDE if paused else 800)
                        fresh = decoder.window(source, cache_key[:3], stamp, 2 if paused else 6, cancel.is_set)
                        if cancel.is_set():
                            return None
                        frame = next((item for item in reversed(fresh) if item.ms <= stamp), fresh[0])
                        if cache_key not in windows and len(windows) >= 2:
                            windows.pop(next(iter(windows)))
                        windows[cache_key] = (batch + fresh)[-6:]
                if clip_id == selected_id and follows_time:
                    from ..media.smart_object_mask import Frame
                    frame = Frame(stamp,frame.rgb,max(1,round(1000 / target_fps)),frame.alpha)
                frames[clip_id] = frame
                if masks:
                    patch = Image.new('RGBA', frame.rgb.shape[1::-1])
                    for mask in masks:
                        part = effect_patch(frame.rgb, mask, stamp if clip_id in timed else frame.ms)
                        if frame.alpha is not None and mask.use == 'cutout':    # what is cut out keeps its clear parts, as in the export
                            left = (part[:, :, 3].astype(np.uint16)*frame.alpha+127)//255
                            part = np.dstack((part[:, :, :3], left.astype(np.uint8)))
                        patch.alpha_composite(Image.fromarray(part))
                    patches[clip_id] = _image(np.asarray(patch))
            raster = (foreground_raster(size, layers, patches, getattr(self.scene, 'matte_frame', None))
                      if not paused and size and patches else None)
            prepared = None
            if edits and selected_id in frames and not cancel.is_set():
                still = frames[selected_id]
                prepared = (still, raw, _picture(_frame_image(still), edits, still.ms, source_size=(metadata.get('width'),metadata.get('height'))).copy())
            return frames, patches, raster, prepared
        self._work('frame', request, read)

    def discard_input(self, paint=True):
        self._combining_box = False
        self.seg_epoch += 1
        self.seg_queue = None
        if self.canvas:
            self.canvas.clear_draft()
        if paint:
            self.defer_paint()

    def cycle_shape(self):
        """Alt (or Alt+click on the toolbar button): AI 框选 → 矩形 → 椭圆 → 钢笔 → AI 框选."""
        from .object_mask_tool import SHAPE_NAMES, next_shape
        shape = next_shape(self.tool)
        self.set_tool(shape)
        self.message(f'现在是「{SHAPE_NAMES[shape]}」：在画面上拖出来。Alt 换下一种。')

    def set_tool(self, tool):
        if tool != self.tool and not ({self.tool, tool} <= {'positive','negative','box'}):
            self.discard_input()
        self.tool = tool
        if tool in ('positive', 'negative', 'box'):
            self._schedule_prepare()
        else:
            self._cancel_prepare()
        from .object_mask_tool import reflect_shape
        reflect_shape(self.page, tool)
        if tool in ('positive', 'negative', 'box'):
            self._restore_prompts()
        if self.panel:
            self.panel.controls[tool].setChecked(True)
        self.defer_paint()
        box = '拖框重画，Shift 加选，Alt 减选。左键加点，右键减点。轻按 Alt 换形状。'
        self.message({'pen':'点击落锚，拖动拉切线；点击起点、右键、双击或 Enter 闭合。退格撤点，Esc 退出。', 'positive':'左键加选，右键减选；点击锚点可移除。',
                      'negative':'点击多选的地方减去，点击锚点可移除。', 'box':box}.get(tool, '拖框重画当前帧，Shift 加选，Alt 减选。轻按 Alt 换形状。'))

    def select(self, key):
        if key != self.selected:
            self.abandon_tracking()
            self.discard_input()
            self.selected = key
            self._restore_prompts()
            self.reflect()
            self.defer_paint()

    def new_mask(self):
        self.select(None)
        self.discard_input()
        self.message('新蒙版：在画面上框选或画出另一个对象。再按 Esc 退出蒙版工具。')

    def editable(self, *, wait_for_frame=False):
        if not self.paused:
            self.message('请暂停播放，在确定的素材帧上编辑。')
            return False
        if not self.opened or not self.target or (self.frame is None and not wait_for_frame) or self.tracking:
            self.message('正在读取暂停帧，请稍候。' if self.opened and self.target and self.frame is None
                         else '请先选中视频片段并暂停追踪。')
            return False
        if video_track_locked(self.page.project, self.target[0]):
            self.message('此视频轨已锁定，请先解锁。')
            return False
        return True

    def _write(self, value, label, *, key=None, guide_only=False):
        track, clip, _ = self.target
        key = value.id if value else key
        if clip.effects.get('dual_view',{}).get('mask') == key:
            guide_only = False
        self.writing = True
        self.writing_guide = guide_only
        try:
            self.selected = value.id if value else None
            stack = self.page.undo_stack
            stack.push(mask_command(self.page.project, track.id, clip.id, key, value, label))
            # What stands on the stack for it: the writer's stack holds a cursor in place of the command.
            self._written_command = stack.command(stack.index() - 1) if stack.index() else None
        finally:
            self.writing = False
            self.writing_guide = False
        if guide_only:
            # Publish the changed selection before the inspector generates its
            # thumbnails. HistoryStack will refresh the panel next turn.
            self.preview_timer.stop()
            self._postpone_previews = True
            try:
                self.paint_layers()
                if self.panel and key not in self.panel.mask_rows:
                    # Tracking and extraction must already be clickable on return.
                    self.reflect()
            finally:
                self._postpone_previews = False
            if hasattr(self.page.undo_stack, 'documentIndexChanged'):
                self._guide_state = None
                self.defer_paint()
                return
        self.reflect()
        self.defer_paint()

    def commit_shape(self, shape, *, prompts=None, operation=''):
        if not self.editable():
            return
        mask = self.current()
        clip = self.target[1]
        generated = (self.target[2].video_metadata or {}).get('generator') or {}
        stamp = self.target_token[1] if generated.get('kind') == 'adjustment' else self.frame.ms
        duration = max(1, min(self.frame.duration_ms, clip.source_out_ms-stamp))
        if self.on_still() and not (mask and len(mask.keys) > 1):
            # One picture for the whole file: the mask holds however far the clip is dragged out.
            stamp = 0
            duration = max(1, int(self.target[2].duration_ms), clip.source_out_ms)
        if mask and mask.range_locked and not mask.active_at(stamp):
            self.message('当前帧在蒙版范围外；请先调整 In / Out。')
            return
        if operation:
            if not mask or not mask.active_at(stamp):
                if operation == 'subtract':
                    self.message('当前帧没有可以减去的选区。')
                    return
            else:
                # Compose the raw alpha once. Feather, expand and invert remain editable.
                size = self.frame.rgb.shape[1::-1]
                old = mask.alpha(stamp, size, styled=False)
                new = mask_raster(shape, size)
                shape = Shape.bitmap(np.maximum(old, new) if operation == 'add'
                                     else np.minimum(old, 255 - new))
                prompts = None
        value = (mask.with_keys([Key(stamp, shape, prompts=prompts)], frame_duration=duration) if mask else
                 replace(ObjectMask.new(stamp,shape,stamp+duration), **self.defaults))
        if mask is None and prompts is not None:
            value = replace(value, keys=(replace(value.keys[0], prompts=prompts),))
        self._write(value, '手修蒙版关键帧' if mask else '新建对象蒙版',
                    guide_only=value.use == 'none' and (mask is None or mask.use == 'none'))
        self.message(f'已保存素材 {stamp} ms 的手动关键帧。' + self._unused_note(value))
        return True

    def _unused_note(self,mask):
        if mask and self.target and self.target[1].effects.get('dual_view',{}).get('mask')==mask.id:
            return ' 主播小窗将跟随蒙版范围。'
        return ' 现在只是选区，画面不变；在画面工具条上点一个用途才生效，「追踪」让它跟着动。' if mask is not None and mask.use == 'none' else ''

    def delete(self):
        if self.editable() and self.current():
            if self.target[1].effects.get('dual_view',{}).get('mask')==self.selected:
                self.message('此蒙版正在控制主播小窗，请先切换到保留全景。')
                return
            self.discard_input()
            self._write(None, '删除对象蒙版', key=self.selected)

    def _recompose(self):
        if getattr(self.page, 'project', None) and hasattr(self.page, 'timeline'):
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        self.refresh()
        self.reflect()
        self.defer_paint()

    def set_hidden(self, key, hidden):
        (self.scene.hidden_masks.add if hidden else self.scene.hidden_masks.discard)(key)
        self._recompose()

    def set_solo(self, enabled):
        """「独显抠出层」: the preview shows the selected transparent-foreground clip alone, so the
        cut-out can be checked at once. Preview only -- nothing is saved and the export is unchanged."""
        mask = self.current()
        clip = self.target[1].id if enabled and self.target and mask and mask.use == 'cutout' else None
        if clip == self.scene.solo_clip:
            self.reflect()
            return
        self.scene.solo_clip = clip
        self._recompose()
        self.message('正在单独显示抠出层：黑色的地方就是透明。再点一次恢复其他轨道（只影响预览）。' if clip
                     else '已恢复显示其他轨道。')

    def set_tint(self, name):
        """Selection highlight colour while editing; the active colour pressed again leaves the outline only."""
        self.tint = None if self.tint == name else name
        self._contours = None
        self.reflect()
        self.defer_paint()

    def set_step(self, step):
        self.track_step = 5 if step == 5 else 1
        self.track_profile = 'ultra' if step == 1 else 'fast' if step == 5 else 'standard'

    def on_still(self):
        """The target is a freeze frame: one picture, so there is nothing to track."""
        from ..timeline.freeze_frame import is_freeze
        from ..media.animated_gif import is_one_picture
        if not self.target:
            return False
        asset = self.target[2]
        return (is_freeze(asset) or is_one_picture(asset.canonical_source, asset.duration_ms,
                                                  (asset.video_metadata or {}).get('fps'))
                or str(asset.canonical_source).lower().endswith(('.jpg', '.jpeg', '.png', '.bmp')))

    def freeze(self):
        """「静止帧」 on the picture: hold this frame as its own clip and go on masking that."""
        if self.current() or self.selection_waiting():
            self.freeze_selection()
            return
        if self.tracking or self.on_still():
            return
        if self.page._freeze_frame_at_playhead():
            # Selecting the new clip opened its 变换 page, which ends mask editing: come back.
            if not self.page.object_mask_button.isChecked():
                self.page.object_mask_button.setChecked(True)
            self.refresh()
            self.reflect()
            self.message('已把这一帧定成静止帧，现在框选的就是它：轮廓在整个片段里都有效，不用追踪。拖片段右边缘可以拉长。')

    def on_adjustment(self):
        from ..timeline.object_masks import is_adjustment
        return bool(self.target and is_adjustment(self.target[1], self.target[2]))

    def choose_use(self, use):
        """A use button: that use takes effect; pressed again, the mask is a selection only."""
        mask = self.current()
        adjustment = self.on_adjustment()
        if (adjustment and use not in ('adjust', 'blur', 'mosaic')) or (use == 'adjust' and not adjustment):
            return
        wanted = 'none' if (mask.use if mask else self.defaults['use']) == use else use
        self.style('use', wanted)
        mask = self.current()
        if (mask.use if mask else self.defaults['use']) == wanted:
            self.message(f'已应用「{USES[wanted]}」。' if wanted != 'none' else '已取消用途：蒙版只保留选区，画面不变。')

    def set_range(self, field, stamp):
        mask = self.current()
        if mask and self.editable():
            clip = self.target[1]
            start, end = max(clip.source_in_ms, mask.start_ms), min(clip.source_out_ms, mask.end_ms)
            if field == 'start_ms': start = min(end-1, max(clip.source_in_ms, stamp))
            else: end = max(start+1, min(clip.source_out_ms, stamp))
            if (start,end) != (mask.start_ms,mask.end_ms):
                self._write(replace(mask, start_ms=start, end_ms=end, range_locked=True), '调整蒙版生效区间')
        self.reflect()

    def apply_fixed(self):
        mask = self.current()
        if not mask or not self.editable() or self.on_adjustment() or self.selection_waiting():
            return
        clip = self.target[1]
        if mask.use == 'cutout':
            self.set_solo(False)
            self._write(replace(mask, use='none'), '取消固定蒙版')
            return
        stamp = self.frame.ms
        if not mask.active_at(stamp):
            self.message('请先将播放头移到有效选区内。')
            return
        start, end = (mask.start_ms, mask.end_ms) if mask.range_locked else (clip.source_in_ms, clip.source_out_ms)
        key = mask.keys[0] if len(mask.keys) == 1 else Key(
            stamp, Shape.bitmap(mask.alpha(stamp, self.frame.rgb.shape[1::-1], styled=False)))
        self._write(replace(mask, use='cutout', keys=(key,), start_ms=start, end_ms=end, range_locked=True),
                    '应用固定蒙版')
        self.message('已在原片段固定轮廓，画面照常播放。可在「边缘」调整生效时间，范围外此层透明。')

    def export_object(self):
        from PySide6.QtWidgets import QFileDialog
        from .project_canvas import canvas_size
        from ..timeline.freeze_frame import save_object_png, transparent_object
        from copy import copy, deepcopy
        if self._png_job or self.selection_waiting() or not self.editable() or self.on_adjustment():
            return
        mask = self.current()
        if not mask or not mask.active_at(self.frame.ms):
            self.message('请先将播放头移到有效选区内。')
            return
        layer = next((row for row in self.layers if row['clip_id'] == self.target[1].id), None)
        if layer is None:
            return
        layer = deepcopy(layer)
        asset, size = copy(self.target[2]), canvas_size(self.page.project) or self.frame.rgb.shape[1::-1]
        source, stamp = self.target_token[1], self.frame.ms
        full, crop = '原画布尺寸 (*.png)', '裁剪到对象边界 (*.png)'
        path, chosen = QFileDialog.getSaveFileName(self.canvas, '导出透明 PNG', '抠图.png', f'{full};;{crop}')
        if not path:
            return
        if not path.lower().endswith('.png'):
            path += '.png'
            if Path(path).exists():
                self.message('同名 PNG 已存在，请重新选择文件名。')
                return
        self._png_job = token = object()
        self.message('正在导出透明 PNG…')

        def save():
            image = transparent_object(asset, layer.get('effects'), source, mask, stamp)
            return save_object_png(path, image, layer, size, crop=chosen == crop)

        self._work('png', token, save)

    def freeze_selection(self, *, bake=False):
        mask = self.current()
        if self.selection_waiting() or self._still_job:
            self.message('正在处理选区，请稍候。')
            return False
        if not mask or not self.editable() or self.on_adjustment():
            return False
        _, clip, asset = self.target
        position = int(self.page.timeline.playhead_ms)
        source = project_to_source(clip, position)
        if source is None or not mask.active_at(self.frame.ms):
            self.message('请先将播放头移到有效选区内。')
            return False
        from ..timeline.freeze_frame import bake_picture, selection_picture
        from copy import copy
        self._still_job = token = (self.seg_epoch, self.target_token, mask, position, source, bake)
        stamp, effects, media = self.frame.ms, dict(clip.effects), copy(asset)
        self.message('正在生成透明静态图片…')
        if bake:
            self._work('still', token, lambda: bake_picture(media, mask, stamp))
        else:
            ahead = self.still_ahead
            self._work('still', token, lambda: selection_picture(media, effects, source, mask, stamp, preview=True, ahead=ahead))
        return True

    def _still_wanted(self):
        """The picture 「抠为静态图片」 would keep now: (asset, source moment), or None. Only for a selection that was
        never tracked; reading ahead for every picture somebody scrubs over would not pay."""
        mask = self.current()
        if (not self.opened or not self.paused or not self.target or self.frame is None or mask is None
                or mask.use == 'cutout' or len(mask.keys) != 1 or self.tracking or self._still_job or self.on_still()):
            return None
        source = project_to_source(self.target[1], int(self.page.timeline.playhead_ms))
        return None if source is None else (self.target[2].asset_id, str(self.target[2].canonical_source), source)

    def _schedule_ahead(self):
        wanted = self._still_wanted()
        if wanted is None:
            self._ahead_timer.stop()
            if not self.opened or not self.paused:
                self._forget_ahead()
        elif wanted != self._ahead_wanted:
            self._ahead_timer.start()

    def _forget_ahead(self):
        self._ahead_timer.stop()
        self.still_ahead.drop()
        self._ahead_wanted = None

    def _picture_ahead(self):
        wanted = self._still_wanted()
        if wanted is None or wanted == self._ahead_wanted:
            return
        if QApplication.mouseButtons() or self.selection_waiting():
            self._ahead_timer.start()               # still drawing, or the model is at work: look again
            return
        from copy import copy
        self._ahead_wanted = wanted
        asset, effects, ahead = copy(self.target[2]), dict(self.target[1].effects), self.still_ahead
        self._work('ahead', wanted, lambda: ahead.prepare(asset, effects, wanted[2]))

    def extract(self):
        mask = self.current()
        if not mask or not self.editable() or mask.use == 'cutout' or self.on_adjustment():
            return
        if self.selection_waiting() or self._still_job:
            self.message('正在更新当前选区，请等轮廓保存后再抠出。')
            return
        if self.on_still() or len(mask.keys) == 1:
            self.freeze_selection()
        else:
            self._extract_layer(mask)

    def _extract_layer(self, mask, still=None, preview=None):
        try:
            command, track_id, clip_id = extract_command(
                self.page.project, self.target[0].id, self.target[1].id, mask.id, still=still,
                position_ms=int(self.page.timeline.playhead_ms))
        except ValueError as error:
            self.message(str(error))
            return
        self.scene.solo_clip = None
        self.scene.hidden_masks.discard(mask.id)
        source_id = self.target[1].id if self.frame is not None and self.frame.alpha is None else None
        source_ms = project_to_source(self.target[1], int(self.page.timeline.playhead_ms))
        self._new_still = (clip_id, *preview) if preview else None
        try:
            self.page.undo_stack.push(command)
            self.page._video_clip_selected(track_id, clip_id)
            if not self.page.object_mask_button.isChecked():
                self.page.object_mask_button.setChecked(True)
            self.refresh()
            self.select(self.masks()[0].id if self.target and self.target[1].id == clip_id and self.masks() else mask.id)
            if preview and self.frame is preview[0]:
                # Publish the new controls alongside the composition, before other history observers repaint.
                if not any(layer['clip_id'] == clip_id for layer in self.scene._layers):
                    self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
                self.scene.publish_new_still(source_id, source_ms, preview[0])
                self.preview_timer.stop()
                self.paint_layers()
                self._guide_state = None
                self.defer_paint()
        finally:
            self._new_still = None
        from .clip_length_menu import placed_text
        text = placed_text(self.page.project, track_id, clip_id) if still else '已按追踪范围抠出到新轨道。'
        self.message(text)
        hint = getattr(self.page, '_show_studio_hint', None)
        if callable(hint):
            hint(text)

    def style(self, field, value):
        mask = self.current()
        if mask and self.editable() and getattr(mask,field) != value:
            self._write(replace(mask, **{field:value}), '修改对象蒙版样式')
        elif not mask:
            self.defaults[field] = value
        self.reflect()

    def _reflect_history_selection(self, *_):
        # Keyboard shortcuts can run on the Studio page before the canvas sees
        # a key event. Reflect undo immediately, leaving the preview coalesced.
        if self.opened and not self.writing and self._new_still is None and self.selected and self.target:
            self.reflect()

    def history_changed(self, *_):
        sync_mask_card(self.page)                  # a mask added or removed shows or hides the card
        if not self.opened and self.desired is None:
            return
        # HistoryStack coalesces panel notifications until the next event loop turn.
        # Our own just-committed contour must not invalidate a new click on that contour.
        command, self._written_command = self._written_command, None
        stack = self.page.undo_stack
        own = command is not None and stack.index() and stack.command(stack.index()-1) is command
        if not self.writing and not own:
            self.discard_input()
            self.abandon_tracking()
            self._restore_prompts()
            self.track_summary = None          # an undo or redo: the last run's result may be gone
        if self.page.project and hasattr(self.page, 'timeline'):
            self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
            self.refresh()
        self.reflect()
        self.defer_paint()

    def _saved_prompts(self):
        mask = self.current()
        if mask and self.frame:
            key = next((k for k in mask.keys if k.ms == self.frame.ms), None)
            return key.prompts if key else None

    def _restore_prompts(self):
        if self.canvas and not (self.canvas.box or self.canvas.points or self.canvas.fresh_pick):
            saved = self._saved_prompts()
            if saved:
                self.canvas.box, points = saved
                self.canvas.points[:] = points

    def selection_waiting(self):
        """A box or click the user has made that has no answer yet."""
        canvas = self.canvas
        return bool(canvas and self.opened and (canvas.box or canvas.points)
                    and (canvas.waiting_box or self.seg_job is not None or self.seg_queue is not None))

    def wait_note(self):
        """What the picture says next to a waiting box: why it waits, and for how long so far.

        2026-12-08 (user): the first boxes after opening the tool "did nothing". The model was
        still loading (ten seconds, thirty after a restart), the box vanished on release and only
        a grey line in the panel said so. The box now stays, with these words beside it.
        """
        if not self.selection_waiting():
            return None
        waited = monotonic() - (self._wait_since or monotonic())
        if self.canvas.waiting_box:
            return '正在读取这一帧 · 已记下，读到后自动选取'
        if self.model_selects() and not self.engine_loaded():
            return f'正在载入 SAM 2.1 模型 · 已等 {waited:.0f} 秒 · 已记下，载入后自动选取，不用重画'
        return '正在选取…' if waited >= .4 else ''

    def _watch_wait(self):
        if self._wait_since is None:
            self._wait_since = monotonic()
        if not self._wait_timer.isActive():
            self._wait_timer.start()
        self.defer_paint()

    def _wait_tick(self):
        if not self.selection_waiting():
            self._wait_timer.stop()
            self._wait_since = None
        self._guide_state = None            # the spinner and the walking dashes move on every tick
        if self.panel:
            self.panel.reflect_head()
        self.defer_paint()

    def segment(self):
        if not self.editable():
            return
        self._prepare_timer.stop()
        points, box = self.canvas.pixel_prompts()
        mask = self.current()
        prior = None
        operation, self.canvas.pending_op = self.canvas.pending_op, ''
        if not operation and mask and not self.canvas.fresh_pick and mask.active_at(self.frame.ms):
            prior = mask.alpha(self.frame.ms, self.frame.rgb.shape[1::-1], styled=False)
        remembered = self._saved_prompts() is not None
        if box is None and prior is not None and (not remembered or not any(p[2] for p in points)):
            # Cards restored from disk have no prompts. Use the saved selection as the spatial prior.
            bounds = Image.fromarray(prior).getbbox()
            if bounds:
                width, height = self.frame.rgb.shape[1::-1]
                self.canvas.box = tuple(v/s for v, s in zip(bounds, (width, height, width, height)))
                box = bounds
        self.seg_epoch += 1
        self.seg_queue = None
        if not box and not any(point[2] for point in points):
            self.message('先给一个前景正点或框，再添加背景负点。')
            return
        self.seg_queue = ((self.seg_epoch, self.target_token, self.selected, operation), self.frame.rgb, points, box, prior)
        if self.panel is not None:
            self.panel.engine_offer.offer(self._engine_status())
        self._watch_wait()
        self._next_segment()

    def _next_segment(self):
        if self.seg_job is not None or self.seg_queue is None:
            return
        token, rgb, points, box, prior = self.seg_queue
        self.seg_job, self.seg_queue = token, None
        from ..media import sam2_engine
        engine = sam2_engine.shared()
        sam2_engine.hurry()                     # a quiet load goes on at normal priority: somebody waits now
        self.message('正在拟合轮廓…' if engine is None else
                     ('正在用 SAM 2.1 选取…' if engine.ready else
                      '正在载入 SAM 2.1 模型（十秒左右，开机后第一次约半分钟）。框已记下，载入后自动选取。'))

        def select():
            with sam2_engine.using():           # recognition that starts now does not take the model away
                return Segmenter().segment(rgb, points, box, prior=prior)
        self._work('segment', token, select)

    def track_whole(self):
        mask = self.current()
        if mask and self.editable() and not self.on_still() and not self.selection_waiting():
            if mask.range_locked:
                self._write(replace(mask, range_locked=False), '取消追踪范围限制')
            self.track('both')

    def track(self, direction):
        mask = self.current()
        if not self.editable(wait_for_frame=True) or mask is None:
            return
        if self.on_still():
            self.message('静止帧只有一张画面，不用追踪：这个轮廓在整个片段里都有效。')
            return
        if self.seg_job is not None or self.seg_queue is not None:
            self.message('正在更新当前选区，请等轮廓保存后再追踪。')
            return
        if self.frame is None:
            self._pending_track = (self.target_token, mask, direction)
            self.message('正在读取暂停帧，帧就绪后将自动开始' + DIRECTIONS[direction] + '。')
            if self.frame_job is None and self.frame_queue is None:
                self.desired = None
                self.refresh()
            return
        self._pending_track = None
        self.page.video.set_paused(True)
        self.discard_input()
        if self.panel is not None:
            self.panel.engine_offer.offer()
        track, clip, asset = self.target
        token = (object(), self._identity(), mask)
        self.cancel = stop = threading.Event()
        self.tracking = token
        self._last_tracked = self._track_anchor = self.frame.ms
        self._track_direction, self._track_gaps, self._absent_from = direction, [], None
        self.track_summary = None
        self._track_end = min(clip.source_out_ms,self.frame.ms+self.frame.duration_ms)
        self._track_count = 0
        from ..media.smart_object_mask import stride
        self._track_started = monotonic()
        self._track_step = stride(self.track_step, self.track_profile, self.frame.duration_ms, self.model_selects())
        self._track_latest = self._track_shown = None
        self.track_span = (self.frame.ms,self.frame.ms,self.frame.ms)
        self.reflect()
        from ..media import sam2_engine
        note = (' · 轻模型未就绪，使用 Base+' if self.track_profile != 'ultra'
                and sam2_engine.status() == 'ready' and not sam2_engine.light_file_present() else '')
        self.message(DIRECTIONS[direction]+'：正在跟踪…'+note)
        source, stamp, low, high = VideoFrames(asset.canonical_source, max_side=1080), self.frame.ms, clip.source_in_ms, clip.source_out_ms
        if mask.range_locked:
            low, high = max(low, mask.start_ms), min(high, mask.end_ms)
            if stamp >= high or stamp + self.frame.duration_ms <= low:
                self.abandon_tracking(); self.reflect(); self.message('播放头在蒙版范围外，请先跳到范围内。'); return
        step, profile = self.track_step, self.track_profile

        def work():
            final_stamp = stamp
            seen = (stamp, stamp, 0, 0)        # lowest, highest, end of the last frame, keys written
            def progress(count, when):
                nonlocal final_stamp
                final_stamp = when
            def display(frame, key):
                # 2026-12-04: tracking no longer waits for the window to seek and repaint on every
                # frame (that wait cost as much as the model). The newest frame is left for
                # _progress, which shows it a few times a second.
                nonlocal seen
                seen = (min(seen[0],frame.ms), max(seen[1],frame.ms), max(seen[2],frame.ms+frame.duration_ms), seen[3]+1)
                self._track_latest = (token, frame, key, seen)
                return not stop.is_set()
            def reused(first, last, final, end):
                nonlocal seen
                seen = (first, last, end, 0)
            load_tools()
            with sam2_engine.using():
                result = propagate(source, stamp, mask, direction, low, high, cancel=stop.is_set, progress=progress,
                                   on_frame=display, step=step, on_reuse=reused, profile=profile)
            return result, final_stamp, seen
        self.track_timer.start()
        self.tracking_changed.emit()
        self._work('track', token, work)

    def _progress(self):
        """Show the newest tracked frame, its contour and the progress bar (timer, about 8 times a second).

        The players are not moved while tracking runs: the frame itself is drawn in the guide
        layer (paint_layers) and the real seek happens once, when tracking ends.
        """
        latest, token = self._track_latest, self.tracking
        if (token is None or latest is None or latest is self._track_shown or latest[0] is not token
                or self.cancel.is_set() or self.target is None):
            return
        self._track_shown = latest
        _, frame, key, (low, high, end, count) = latest
        stamp = frame.ms
        clip = self.target[1]
        timeline = source_to_project(clip, max(clip.source_in_ms, stamp))
        if timeline is None:
            # A progress repaint does not own the lifetime of the tracking job.
            return
        timeline = min(timeline, clip.timeline_out_ms - 1)
        self.live_frame = (frame, key)
        self.frame = frame
        self._last_tracked = stamp
        self._track_end = max(self._track_end, min(self.target[1].source_out_ms, end))
        self.track_span = (min(self.track_span[0],low), max(self.track_span[1],high), stamp)
        self._track_count = count
        gone = key.shape.kind == 'bitmap' and not key.shape.data
        if gone and self._absent_from is None:
            self._absent_from = stamp
        elif not gone and self._absent_from is not None:
            self._track_gaps.append(tuple(sorted((self._absent_from, stamp))))
            self._absent_from = None
        self.paused_edit_ms = timeline
        self.page.timeline.set_playhead(timeline)
        self.paint_layers()
        self.canvas.update()
        if self.panel:
            self.panel._reflect_tracking(self.masks(), self.current())
        elapsed = max(.05, monotonic() - self._track_started)
        speed = abs(stamp - self._track_anchor) / 1000 / elapsed
        if key.shape.kind == 'bitmap' and not key.shape.data:
            # 2026-12-08: an object that leaves the picture or is cut away from no longer ends the run.
            self.message(f'目标暂时不在画面，继续往后找（最多 20 秒）· 已到素材 {stamp} ms（序列 {timeline} ms）· 已写 {count} 个轮廓')
        else:
            cadence = 'NVDEC · 运动补帧' if getattr(frame, 'proxy', False) else f'每 {self._track_step} 帧'
            self.message(f'正在追踪 · 已到素材 {stamp} ms（序列 {timeline} ms）· 已写 {count} 个轮廓（{cadence}）'
                         f' · {speed:.1f} 倍速 · 素材 {self.track_span[0]}–{self.track_span[1]} ms')
        self.tracking_changed.emit()

    def track_bounds(self, mask=None):
        """The source stretch tracking can cover for ``mask``: the clip, or the mask's own range."""
        if self.target is None:
            return None
        clip = self.target[1]
        low, high = clip.source_in_ms, clip.source_out_ms
        if mask is not None and mask.range_locked:
            low = max(low, mask.start_ms)
            high = max(low + 1, min(high, mask.end_ms))
        return low, high

    def track_info(self):
        """Tracking as the ring shows it: how far, how fast, how long still, or that it is looking."""
        if self.tracking is None or self.target is None:
            return None
        low, high = self.track_bounds(self.tracking[2])
        first, last, live = self.track_span or (self._track_anchor,)*3
        anchor, direction = self._track_anchor, self._track_direction
        total = max(1, {'forward': high-anchor, 'backward': anchor-low}.get(direction, high-low))
        done = max(0, min(total, last-first))
        elapsed = max(.05, monotonic() - self._track_started)
        speed = done/1000/elapsed
        left = (total-done)/1000/speed if speed > .05 else None
        gaps = tuple(self._track_gaps)
        looking = self._absent_from is not None
        if looking:
            gaps += (tuple(sorted((self._absent_from, live))),)
        words = dict(forward='往结尾', backward='往开头', both='整段')[direction]
        pace = f'{speed:.1f} 倍速' if done else '刚开始'
        rest = f'还要约 {left:.0f} 秒' if left is not None else '正在起步'
        info = dict(tone='run', percent=round(done*100/total), title='正在追踪 · ' + words,
                    detail=f'{done/1000:.1f} / {total/1000:.1f} 秒 · {pace} · {rest}',
                    short='追踪中 · ' + pace, short_detail=rest + ' · 停下也保留已追到的',
                    bar=(low, high, first, last, live, gaps), now=clock(live-low), end=clock(high-low), left=left)
        if looking:
            gone = abs(live-self._absent_from)/1000
            info.update(tone='absent', title='目标不在画面，继续往后找…',
                        detail=f'已找 {gone:.1f} 秒。离开的这段不写轮廓，回到画面会自动接着追。',
                        short_detail=f'已找 {gone:.1f} 秒 · 这段不写轮廓 · 回来自动接上')
        return info

    def stop_here(self):
        """Stop looking for an object that left: what was tracked stays."""
        if self.tracking:
            self.cancel.set()
            self.message('正在停下，保留已经追到的轮廓。')

    def replay(self):
        """Play the tracked stretch from its first contour."""
        mask = self.current()
        if mask is None or self.target is None or self.tracking:
            return
        clip = self.target[1]
        start = source_to_project(clip, max(clip.source_in_ms, mask.keys[0].ms))
        if start is None:
            return
        self.page._seek(start/1000)
        self.page.timeline.set_playhead(start)
        self.page.video.set_paused(False)

    def object_rect(self):
        """Where the chosen object is on the picture at the frame shown (the bubble sits beside it)."""
        mapping, mask = self.mapping(), self.current()
        if mapping is None or self.frame is None:
            return None
        live = self.live_frame[1] if self.live_frame else None
        if live is None and (mask is None or not mask.active_at(self.frame.ms) or mask.id in self.scene.hidden_masks):
            return None
        key = (id(live if live is not None else mask), self.frame.ms)
        if self._object_box is None or self._object_box[0] != key:
            box = None
            try:
                if live is not None and live.shape.kind == 'bitmap':
                    if live.shape.data:
                        (x, y, r, b), (w, h) = live.shape.crop, live.shape.size
                        box = (x/w, y/h, r/w, b/h)
                else:
                    alpha = (mask_raster(live.shape, (128, 72)) if live is not None
                             else mask.alpha(self.frame.ms, (128, 72), styled=False))
                    rows, cols = np.nonzero(np.asarray(alpha) >= 128)
                    if len(rows):
                        box = (cols.min()/128, rows.min()/72, (cols.max()+1)/128, (rows.max()+1)/72)
            except Exception:
                box = None
            self._object_box = (key, box, live if live is not None else mask)
        box = self._object_box[1]
        if box is None:
            return None
        local, matrix = mapping
        return matrix.mapRect(QRectF(QPointF(local.x()+box[0]*local.width(), local.y()+box[1]*local.height()),
                                     QPointF(local.x()+box[2]*local.width(), local.y()+box[3]*local.height())))

    def pause(self):
        self.page.video.set_paused(True)
        if self.tracking:
            self.cancel.set()
            self.message('正在暂停，将保留已经追到的帧。')
        else:
            self.message('选择几何、钢笔或 AI 重画本帧，然后可从该帧双向续追。')

    def abandon_tracking(self):
        self._pending_track = self._track_notice = None
        if self.cancel:
            self.cancel.set()
        self.track_timer.stop()
        self._still_job = None
        self.tracking = self.cancel = None
        self.live_frame = self._track_latest = self._track_shown = None
        self.tracking_changed.emit()

    def _receive(self, kind, token, result, error):
        if kind == 'frame':
            self.frame_job = None
            eligible = self.desired == token
            if not eligible and not self.paused and self.desired and self.desired[0] == token[0]:
                latest = dict(self.desired[1])
                eligible = all(0 <= latest.get(key, -10000)-stamp <= 120 for key,stamp in token[1])
            if eligible and result is not None:
                frames, self.foregrounds = result[:2]
                self.scene.prepared_mask_still = result[3] if len(result) > 3 else None
                self.playing_foreground = result[2] if len(result) > 2 else None
                self._displayed_stamps = {key:ms for key,ms in token[1] if key in self.foregrounds}
                if self.target_token and token == self.desired and self.live_frame is None:
                    loaded = frames.get(self.target_token[0][2])
                    if loaded is not None or self.frame is None or not (
                            self.frame.ms <= self.target_token[1] < self.frame.ms + self.frame.duration_ms):
                        self.frame = loaded
                    if self.frame is not None and self.opened and self.paused:
                        self._schedule_prepare()
                        self._restore_prompts()
                        self.scene._secondary_frame_arrived()
                        if self.canvas.waiting_box:
                            self.canvas.waiting_box = False
                            self.segment()
                        pending, self._pending_track = self._pending_track, None
                        if pending and pending[:2] == (self.target_token, self.current()):
                            self.track(pending[2])
                    elif self._pending_track and self.frame is None:
                        self._pending_track = None
                        self.message('当前暂停帧不可用，未开始追踪。')
                self.defer_paint()
            elif eligible and error:
                self._pending_track = None
                self.message('读取当前素材帧失败：'+error)
            elif eligible and self._pending_track and self.frame_queue is None:
                self._pending_track = None
                self.message('暂停帧读取已中断，未开始追踪。')
            self._next_frame()
        elif kind == 'png' and token is self._png_job:
            self._png_job = None
            self.message('已导出透明 PNG：' + str(result) if result else '导出失败：' + error)
        elif kind == 'still' and token is self._still_job:
            self._still_job = None
            if (not self.opened or not self.target or not self.paused or token[:3] != (
                    self.seg_epoch, self.target_token, self.current()) or token[3] != int(self.page.timeline.playhead_ms)
                    or project_to_source(self.target[1], token[3]) != token[4]):
                return
            if result is None:
                self.message('静态抠图失败：' + error)
            elif self.editable():
                if token[5]:
                    from ..timeline.freeze_frame import bake_command
                    try:
                        command = bake_command(self.page.project, self.target[0].id, self.target[1].id, token[2], result)
                    except ValueError as exc:
                        self.message(str(exc))
                        return
                    self.scene.hidden_masks.discard(token[2].id)
                    self.scene.solo_clip = None
                    self.page.undo_stack.push(command)
                    self.refresh()
                    self.message('已固化为透明图片，可在素材库复用。撤销可恢复蒙版。')
                else:
                    self._extract_layer(token[2], still=result[:2], preview=result[2] if len(result) > 2 else None)
        elif kind == 'segment':
            self.seg_job = None
            if token[:3] == (self.seg_epoch, self.target_token, self.selected) and self.opened:
                self._combining_box = False
                if self.canvas.separate_gesture() and self.canvas.gesture.pending:
                    self.canvas.end_gesture()
                    self.preview_timer.stop()
                self.canvas.draft_alpha = None
                if result is not None and np.any(result.alpha):
                    inputs = self.canvas.box, tuple(self.canvas.points)
                    operation = token[3]
                    if operation:
                        self.canvas.box = None
                        self.canvas.points.clear()
                    if not self.commit_shape(Shape.bitmap(result.alpha), prompts=inputs, operation=operation):
                        self.defer_paint()
                        self._next_segment()
                        return
                    self.canvas.fresh_pick = False
                    self.message('轮廓已保存 · '+('本地颜色分割' if result.backend == 'local' else result.backend)
                                 + self._unused_note(self.current()))
                    self.panel.status.setToolTip(result.diagnostic)
                else:
                    self.message(error or '没有分离出前景；试着收紧框或添加正点。')
                self.defer_paint()
            self._next_segment()
        elif kind == 'prepare' and token is self._preparing:
            self._preparing = None
            if token[-1].is_set() or token[:2] != (self.target_token, id(self.frame)):
                self._schedule_prepare()
            elif result:
                self._prepared_frame = token[:2]
            else:                               # something else was at work, or it failed: tried again a few times
                wait = self._frame_tries.failed(token[:2])
                if wait is not None:
                    QTimer.singleShot(round(wait*1000), self, self._schedule_prepare)
            if self.opened and self.panel:
                self.panel.reflect_engine()
        elif kind == 'loading':
            if self.opened and self.panel:
                self.panel.reflect_engine()
        elif kind == 'warm':
            self._warming = False
            reason, detail = result or ('failed', '')
            if self.engine_loaded() or not reason or self._released:
                self.preheat.done()
                self._schedule_prepare()
            else:
                self.preheat.refused(reason, detail, self.warm_policy)
                import logging
                logging.getLogger(__name__).info('SAM 2.1 preheat waits: %s %s (try %d)', reason, detail, self.preheat.tries)
            if self.opened:
                self.reflect()
        elif kind == 'unload':
            self.message('已释放 SAM 2.1 的显存；下次 AI 选取或追踪时会重新载入。')
            self.reflect()
        elif kind == 'track' and token is self.tracking:
            self.track_timer.stop()
            latest = self._track_latest
            self.tracking = self.cancel = None
            last_frame = self.live_frame[0] if self.live_frame else self.frame
            end_seen = 0
            if latest is not None and latest[0] is token:
                # What the timer had not shown yet still counts: the span, the end and the last frame.
                last_frame, (low_seen, high_seen, end_seen, _) = latest[1], latest[3]
                self.track_span = (min(self.track_span[0],low_seen), max(self.track_span[1],high_seen), last_frame.ms)
            self.live_frame = self._track_latest = self._track_shown = None
            self.reflect()
            self.tracking_changed.emit()
            if (not self.opened or self._identity() != token[1] or self.current() != token[2]
                    or video_track_locked(self.page.project, self.target[0])):
                self.message('目标已更改，旧追踪结果未写入。')
                return
            if result is None:
                self.message('追踪未写入：'+error)
                self._track_notice = (self._identity(), self.selected, self.paused_edit_ms)
                return
            result, final_stamp, seen = result
            low_seen, high_seen, end_seen, _ = seen
            if result.final_ms is not None and result.keys:
                # Frames searched after the object left for good are not part of what was tracked.
                final_stamp = result.final_ms
                stamps = [key.ms for key in result.keys]
                low_seen, high_seen = min(self._track_anchor, *stamps), max(self._track_anchor, *stamps)
                end_seen = min(end_seen, high_seen + (last_frame.duration_ms if last_frame else 17))
            self.track_span = (low_seen, high_seen, final_stamp)
            self._track_end = max(self._track_end, min(self.target[1].source_out_ms, end_seen))
            if result.keys:
                value = token[2].with_tracked(result.keys, self._track_anchor)
                if not value.range_locked:
                    value = replace(value, end_ms=max(value.end_ms, self._track_end))
                self._write(value, '写入对象追踪关键帧')
            clip = self.target[1]
            timeline = source_to_project(clip, max(clip.source_in_ms, final_stamp))
            if timeline is not None:
                timeline = min(timeline, clip.timeline_out_ms-1)
                self.paused_edit_ms = timeline
                if getattr(self.frame, 'proxy', False):
                    self.frame = self.desired = None
                self.page._seek(timeline/1000)
                self.page.timeline.set_playhead(timeline)
                self.refresh()
                if last_frame and last_frame.ms == final_stamp and not getattr(last_frame,'proxy',False):
                    self.frame = last_frame
            detail = ('已暂停，可手修本帧后续追' if result.cancelled else
                      '；'.join(result.stops) if result.stops else
                      '目标失踪于素材 ' + ', '.join(map(str, result.lost)) + ' ms' if result.lost else
                      '追踪完成' if result.keys else '当前方向已到范围边界，没有新的轮廓')
            low, high, _ = self.track_span or (final_stamp,final_stamp,final_stamp)
            elapsed = monotonic() - self._track_started
            if result.cancelled:
                detail += f'（停在 {final_stamp} ms）'
            if result.absences:
                detail += f'；目标有 {len(result.absences)} 段不在画面，已自动隐藏'
            speed = f'，{(high-low)/1000/elapsed:.1f} 倍速' if elapsed > .2 and high > low else ''
            self.message(f'{detail}：已追踪 {(high-low)/1000:.1f} 秒（{len(result.keys)} 个轮廓关键帧，用时 {elapsed:.1f} 秒{speed}）')
            if result.keys:
                # What the ring in the panel says once the run is over.
                written = self.current()
                gaps = [(max(low, first), min(high, last)) for first, last in absent_spans(written)]
                away = sum(max(0, last-first) for first, last in gaps)
                found = f'有轮廓 {max(0, high-low-away)/1000:.1f} 秒'
                if away:
                    found += f' · 目标不在画面 {away/1000:.1f} 秒（{len(gaps)} 段）'
                ended = bool(result.stops or result.lost)
                self.track_summary = dict(
                    mask=self.selected, tone='absent' if ended else 'done', percent=100,
                    title=('已暂停' if result.cancelled else '追踪停下了' if ended else '追踪完成') + f' · 用时 {elapsed:.1f} 秒',
                    detail=found + speed.replace('，', ' · ') + ('\n' + '；'.join(result.stops) if result.stops else ''))
                if self.panel:
                    self.panel._reflect_tracking(self.masks(), written)
            self._track_notice = (self._identity(), self.selected, self.paused_edit_ms)
            if result.stops:
                import logging
                logging.getLogger(__name__).info('对象蒙版追踪 %s · %s', token[2].id, '；'.join(result.stops))
            diagnostics = [*result.stops, f'步长 {max(result.step, self._track_step)} 帧', f'素材 {low}–{high} ms']
            diagnostics += [f'不在画面 {first}–{last} ms' for first, last in result.absences]
            if result.lost:
                diagnostics.append('失踪于 '+', '.join(map(str, result.lost))+' ms')
            diagnostics.append('基础追踪' if result.backend == 'local' else result.backend)
            backend_note = '基础追踪' if result.backend == 'local' else result.backend
            self.panel.status.setText(self.panel.status.text() + ' · '+backend_note)
            self.panel.status.setToolTip(' · '.join(diagnostics))

    def reset(self):
        self._png_job = None
        self._cancel_prepare()
        from .object_mask_tool import install
        install(self, False)
        self._written_command = None
        self.preheat.film = None
        self._release_foreground()
        self.scene.prepared_mask_still = None
        self._other_guides.clear()
        self.generation += 1
        self._outlines_wanted = self._contours = self._guide_state = None
        self._read_cancel.set()
        self._seek_debounce.stop()
        self._forget_ahead()
        if self._frame_pool is not None:
            self._frame_pool.submit(self._preview_decoder.close)
            self._frame_pool.shutdown(wait=False)
            self._frame_pool = self._preview_decoder = None
        self.abandon_tracking()
        self.target = self.target_token = self.desired = None
        self.frame_queue = self.frame = None
        self._frame_windows, self._displayed_stamps = {}, {}
        self.layers = ()
        self.foregrounds.clear()
        self.playing_foreground = None
        self.discard_input(paint=False)
        self.opened = False
        self.paused_edit_ms = None
        self.scene.solo_clip = None
        if self.panel:
            self.panel.hide()
        button = self.page.object_mask_button
        button.blockSignals(True)
        button.setChecked(False)
        button.blockSignals(False)
        for slot in tuple(self.rasters):
            self._drop(slot)
        if self.canvas:
            self.canvas.hide()

    def _accept_outlines(self, result):
        self._outlines_busy = False
        wanted = self._outlines_wanted
        if wanted and result[0] is wanted[0] and result[1] == wanted[1]:
            self._contours = result
            self._guide_state = None
        elif wanted:
            self._request_outlines(*wanted)
        self.defer_paint()

    def _request_outlines(self, identity, signature, alpha, feather, tint):
        self._outlines_wanted = identity, signature, alpha, feather, tint
        if self._contours and self._contours[0] is identity and self._contours[1] == signature:
            return self._contours
        # Bounded work for simple silhouettes. Count crossed edges before
        # constructing a path, so fragmented masks stay off the GUI thread.
        if not feather and max(alpha.shape) <= 720:
            inside = np.pad(alpha > 127, 1)
            edges = (np.count_nonzero(inside[1:] != inside[:-1])
                     + np.count_nonzero(inside[:, 1:] != inside[:, :-1]))
            if edges <= 320:
                self._contours = identity, signature, contour_path(alpha), None, tint_image(alpha, tint) if tint else None
                return self._contours
        if not self._outlines_busy:
            self._outlines_busy = True
            pixels = alpha.copy()
            def build():
                try:
                    outer = contour_path(pixels, 32) if feather else None
                    paths = (identity, signature, contour_path(pixels), outer, tint_image(pixels, tint) if tint else None)
                except Exception:
                    paths = (identity, signature, None, None, pending_outline(pixels, tint))
                try:
                    self.outlines_ready.emit(paths)
                except RuntimeError:
                    pass  # The editor closed before the immutable paths were ready.
            threading.Thread(target=build, name='mask-display-outline', daemon=True).start()
        return (identity, signature, None, None, pending_outline(alpha, tint))

    def defer_paint(self):
        if self.canvas and not self.preview_timer.isActive():
            self.preview_timer.start(12)

    def mapping(self, layer=None):
        if layer is None and self.target:
            layer = next((item for item in self.layers if item['clip_id'] == self.target[1].id), None)
        if layer is None or self.canvas is None:
            return None
        source_w, source_h = layer.get('source_w') or 0, layer.get('source_h') or 0
        dual = (layer.get('effects') or {}).get('dual_view')
        if dual and source_w > 0 and source_h > 0:
            # The mask is authored against the complete source in the upper view.
            # Its magnified copy and the caption band are not source coordinates.
            from ..caption_style.dual_view import game_target
            from ..caption_style.portrait_layout import View
            size = dual['size']
            local, matrix = layer_geometry(self.canvas.width(), self.canvas.height(), layer, *size)
            game = game_target(QRectF(0, 0, source_w, source_h), size)
            return View(QRectF(0, 0, *size), local).map(game), matrix
        return layer_geometry(self.canvas.width(), self.canvas.height(), layer, source_w, source_h)

    def _drop(self, slot):
        if slot in self.native:
            self.page.video.remove_compositor_overlay(slot, context={'caller':'ObjectMasks'}, force=True)
            self.native.discard(slot)
        self.rasters.pop(slot, None)

    def _put(self, slot, raster):
        previous = self.rasters.get(slot)
        if not self.paused and slot in self.native and previous is raster:
            return
        self.rasters[slot] = raster
        if self.page.video.publish_compositor_overlay(slot, raster, self.canvas.geometry(), context={'caller':'ObjectMasks'}):
            self.native.add(slot)
        else:
            self.native.discard(slot)

    def paint_layers(self):
        canvas = self.canvas
        if canvas is None:
            return
        if canvas.separate_gesture() and (canvas.gesture.pending or not self.opened or not self.paused):
            canvas.end_gesture()
        if (not self.opened and not self.paused and self.foregrounds and
                self.playing_foreground is not None and self.scene._async_video_active):
            self._put(FOREGROUND_SLOT, self.playing_foreground)
            if FOREGROUND_SLOT in self.native:
                self._drop(GUIDE_SLOT)
                canvas.hide()
                return
        # In another window to be watched (``review_player``): the cut-out person stays, the tools and the presses do not.
        opened = self.opened and getattr(self.page, '_picture_loan', None) is None
        canvas.setGeometry(self.scene.geometry())
        canvas.setAttribute(Qt.WA_TransparentForMouseEvents, not opened)
        canvas.setVisible(bool(opened and self.target or self.foregrounds))
        if canvas.isHidden() or canvas.size().isEmpty():
            for slot in tuple(self.rasters):
                self._drop(slot)
            return
        canvas.raise_()

        # Drawn at screen pixels: the words on the dock stay sharp at 125 % / 150 % display scaling.
        ratio = min(2., max(1., canvas.devicePixelRatioF()))

        def blank():
            raster = QImage(canvas.size()*ratio, QImage.Format_ARGB32_Premultiplied)
            raster.setDevicePixelRatio(ratio)
            raster.fill(Qt.transparent)
            return raster

        if self.foregrounds:
            raster = None if self.paused else self.playing_foreground
            if raster is None or raster.size() != canvas.size():
                raster = foreground_raster(canvas.size(), self.layers, self.foregrounds, self.scene.matte_frame)
            self._put(FOREGROUND_SLOT, raster)
        elif self.foreground_owner is None:
            self._drop(FOREGROUND_SLOT)
        mapping = self.mapping()
        # The selection highlight belongs to editing a still frame: it goes when the mask page is
        # closed and while the video plays, leaving the real effect (2026-12-04).
        if (opened and mapping and self.paused and self.frame is None
                and ((canvas.start and canvas.end) or self.selection_waiting())):
            local, matrix = mapping
            raster = blank()
            painter = QPainter(raster)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setTransform(matrix)
            if canvas.start and canvas.end and not canvas.separate_gesture():
                painter.setPen(QPen(QColor('#49e9d0'), 1.5, Qt.DashLine))
                box = QRectF(QPointF(local.x()+canvas.start[0]*local.width(), local.y()+canvas.start[1]*local.height()),
                             QPointF(local.x()+canvas.end[0]*local.width(), local.y()+canvas.end[1]*local.height()))
                painter.drawRect(box.normalized())
            else:
                self._paint_wait(painter, local, matrix)
            painter.end()
            canvas.dock_shown = False
            self._guide_state = None
            self._put(GUIDE_SLOT, raster)
        elif opened and mapping and self.frame is not None and (self.paused or self.live_frame):
            local, matrix = mapping
            mask = self.current()
            video = self.page.video
            guide_state = (id(self.frame), self.frame.ms, id(mask), tuple(id(m) for m in self.masks()),
                           frozenset(self.scene.hidden_masks), self.tool, self.tint,
                           canvas.separate_gesture(), id(canvas.edge_preview), canvas.start, canvas.end,
                           tuple(canvas.knots), tuple(canvas.points), canvas.hover,
                           canvas.pen_handle, canvas.fresh_pick, id(canvas.draft_alpha), id(self.live_frame), self.tracking is not None,
                           canvas.dock.hot, canvas._dock_down, canvas.dock.signature(), self.wait_note(), self._warming, canvas.box,
                           self.panel.controls['feather_guide'].isChecked(),
                           self.panel.engine_badge.text(), self.page.undo_stack.canUndo(), canvas.geometry(), ratio, local, matrix, getattr(video, '_video_overlay_epoch', 0),
                           getattr(video.controller, 'running', False),
                           GUIDE_SLOT in getattr(video, '_active_compositor_overlays', ()))
            if GUIDE_SLOT in self.rasters and guide_state == self._guide_state:
                canvas.update()
                return
            self._guide_state = guide_state
            raster = blank()
            painter = QPainter(raster)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setTransform(matrix)
            if self.live_frame:
                # Tracking: the frame it has reached, drawn here because the players stay put.
                rgb = np.ascontiguousarray(self.frame.rgb)
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawImage(local, QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888).copy())
            def placed(point):
                return QPointF(local.left()+point[0]*local.width(), local.top()+point[1]*local.height())
            if mask and not self.live_frame:
                # Other enabled objects remain recognisable without obscuring the active one.
                h, w = self.frame.rgb.shape[:2]
                scale = min(1., 480 / max(w, h))
                small = max(1, round(w*scale)), max(1, round(h*scale))
                others = {}
                for obj in self.masks():
                    if obj.id == mask.id or obj.id in self.scene.hidden_masks or not obj.active_at(self.frame.ms):
                        continue
                    key = id(obj), self.frame.ms, small
                    old = self._other_guides.get(key)
                    guide = old[1] if old and old[0] is obj else pending_outline(
                        obj.alpha(self.frame.ms, small, styled=False), (93, 209, 192))
                    others[key] = obj, guide
                    painter.save()
                    painter.setOpacity(.45)
                    painter.drawImage(local, guide)
                    painter.restore()
                self._other_guides = others
            alpha = canvas.draft_alpha
            live_shape = self.live_frame[1].shape if self.live_frame else None
            if (live_shape and live_shape.kind == 'bitmap' and live_shape.data
                    and not (mask and (mask.feather or mask.expand or mask.edge or mask.invert))):
                # The next progress tick replaces this overlay. Paint just the
                # occupied source rectangle, without queuing a second vector pass.
                from ..timeline.object_masks import _alpha_crop
                x,y,r,b = live_shape.crop
                w,h = live_shape.size
                tile = np.pad(np.asarray(_alpha_crop(live_shape)),1)
                rect = QRectF(local.x()+(x-1)*local.width()/w,local.y()+(y-1)*local.height()/h,
                              (r-x+2)*local.width()/w,(b-y+2)*local.height()/h)
                painter.drawImage(rect,pending_outline(tile,TINTS.get(self.tint)))
                alpha = None
            elif self.live_frame:
                alpha = mask_raster(self.live_frame[1].shape, self.frame.rgb.shape[1::-1])
                if mask and (mask.feather or mask.expand or mask.edge or mask.invert):
                    from ..timeline.object_masks import style_alpha
                    alpha = style_alpha(alpha, mask.feather, mask.expand, mask.invert, mask.edge)
            elif canvas.edge_preview is not None:
                if not canvas.separate_gesture():
                    painter.drawImage(local, canvas.edge_preview)
                alpha = None
            elif alpha is None and mask and mask.id not in self.scene.hidden_masks:
                alpha = mask.alpha(self.frame.ms, self.frame.rgb.shape[1::-1])
            if alpha is not None:
                feather = int(mask.feather) if mask and self.panel.controls['feather_guide'].isChecked() else 0
                identity = (canvas.draft_alpha if canvas.draft_alpha is not None else
                            self.live_frame[1] if self.live_frame else mask)
                colour = tint = TINTS.get(self.tint)
                signature = (self.frame.ms, alpha.shape, feather, self.tint)
                contours = self._request_outlines(identity, signature, alpha, feather, tint)
                if contours[4] is not None:
                    # The whole selection in translucent red / blue, so what was picked is plain to see.
                    painter.setRenderHint(QPainter.SmoothPixmapTransform)
                    painter.drawImage(local, contours[4])
                painter.save()
                painter.translate(local.topLeft())
                painter.scale(local.width(),local.height())
                line = QColor(*colour) if colour else QColor('#49e9d0')
                for path,width,color,style in ((contours[3],1,'#f2f6fa',Qt.DashLine),
                         (contours[2],4,'#0b1016',Qt.SolidLine),(contours[2],2,line,Qt.SolidLine)):
                    if path is not None:
                        pen = QPen(QColor(color),width,style); pen.setCosmetic(True)
                        painter.setPen(pen); painter.drawPath(path)
                painter.restore()
            if not canvas.separate_gesture() and canvas.edge_preview is None:
                paint_gesture(painter, canvas, local)
            for col,row,positive in canvas.points:
                painter.setPen(QPen(Qt.white, 1))
                painter.setBrush(QColor('#008c77' if positive else '#ae3454'))
                centre = placed((col,row))
                painter.drawEllipse(centre, 5., 5.)
                painter.drawLine(centre+QPointF(-3,0), centre+QPointF(3,0))
                if positive:
                    painter.drawLine(centre+QPointF(0,-3), centre+QPointF(0,3))
            if canvas.start is None:
                self._paint_wait(painter, local, matrix)
            self._paint_dock(painter)
            painter.end()
            self._put(GUIDE_SLOT, raster)
            if not self.live_frame and not self._new_still and not getattr(self, '_postpone_previews', False):
                self._update_previews()
        else:
            canvas.dock_shown = False
            self._drop(GUIDE_SLOT)
        canvas.update()

    def _paint_wait(self, painter, local, matrix):
        """The waiting box (or click) and why it waits, on the picture itself."""
        note = self.wait_note()
        if note is None:
            return
        canvas = self.canvas
        place = lambda u, v: matrix.map(QPointF(local.x()+u*local.width(), local.y()+v*local.height()))
        painter.save()
        painter.resetTransform()
        if canvas.box:
            box = QRectF(place(*canvas.box[:2]), place(*canvas.box[2:])).normalized()
            pen = QPen(QColor('#0b1016'), 4); painter.setPen(pen); painter.setBrush(Qt.NoBrush); painter.drawRect(box)
            pen = QPen(QColor('#49e9d0'), 2, Qt.DashLine)
            pen.setDashOffset(-monotonic()*12 % 8)          # the dashes walk: something is happening
            painter.setPen(pen); painter.drawRect(box)
            anchor = QPointF(box.center().x(), box.top())
        elif canvas.points:
            anchor = place(*canvas.points[-1][:2]) - QPointF(0, 12)
        else:                                               # nothing waits on the picture
            painter.restore()
            return
        if note:
            font = painter.font(); font.setPixelSize(13); font.setBold(True); painter.setFont(font)
            metrics = painter.fontMetrics()
            width, height = metrics.horizontalAdvance(note)+46, 30
            area = canvas.rect()
            left = min(max(6., anchor.x()-width/2), max(6., area.width()-width-6.))
            top = anchor.y()-height-8
            if top < 6:
                top = min(area.height()-height-6., (box.bottom() if canvas.box else anchor.y()+24)+8)
            pill = QRectF(left, top, width, height)
            painter.setPen(QPen(QColor('#49e9d0'), 1)); painter.setBrush(QColor(11, 16, 22, 232))
            painter.drawRoundedRect(pill, 15, 15)
            spin = QRectF(pill.left()+10, pill.top()+8, 14, 14)
            painter.setPen(QPen(QColor(255, 255, 255, 60), 2)); painter.setBrush(Qt.NoBrush); painter.drawEllipse(spin)
            painter.setPen(QPen(QColor('#49e9d0'), 2))
            painter.drawArc(spin, int(-monotonic()*360*16) % (360*16), 100*16)
            painter.setPen(QColor('#f2f6fa'))
            painter.drawText(QRectF(pill.left()+32, pill.top(), width-40, height), Qt.AlignVCenter | Qt.AlignLeft, note)
        painter.restore()

    def mode_label(self):
        """What the label on the picture says, and the colour of its dot."""
        from .object_mask_panel import USE_TITLES
        masks, mask = self.masks(), self.current()
        if mask is None:
            loading = ' · 模型载入中，可以先框选' if self.tool == 'box' and self._warming and not self.engine_loaded() else ''
            return {'box': '点选物体或拖框' + loading, 'rect': '矩形 · 在画面上拖出来', 'ellipse': '椭圆 · 在画面上拖出来',
                    'pen': '钢笔 · 点击落锚，双击或 Enter 闭合'}.get(self.tool, '先框选一个对象'), '#56d8c8'
        number = next((index for index, item in enumerate(masks, 1) if item.id == mask.id), 1)
        if self.tracking is not None:
            return f'蒙版 {number} · 追踪中 · 已写 {getattr(self, "_track_count", 0)} 个轮廓', '#f08fb2'
        extra = {'positive': ' · 补一块：点漏掉的地方', 'negative': ' · 去一块：点多选的地方'}.get(self.tool, '')
        if self.frame is not None and not mask.active_at(self.frame.ms):
            seq = source_to_project(self.target[1], mask.keys[0].ms)
            where = f'序列 {seq / 1000:.3f} 秒' if seq is not None else f'素材 {mask.keys[0].ms} ms'
            return f'蒙版 {number} · 当前帧在范围外，移到{where}查看', '#efb968'
        if mask.use == 'none':
            return f'蒙版 {number} · 仅选区　画面还没变' + extra, '#56d8c8'
        return f'蒙版 {number} · {USE_TITLES.get(mask.use, mask.use)}' + extra, '#f08fb2'

    def _update_previews(self):
        fresh = self.previews.set_frame(self.frame)
        pictured = (self.current(), self.tint, self.masks())
        previous = self._pictured
        if fresh or previous is None or previous[0] is not pictured[0] or previous[1] != self.tint or len(previous[2]) != len(pictured[2]) \
                or any(old is not new for old, new in zip(previous[2], pictured[2])):
            self._pictured = pictured
            if self.panel:
                self.panel.set_previews(self.previews)

    def _paint_dock(self, painter):
        """The tools and the state label on the picture, into the guide layer being painted."""
        canvas, mask, busy = self.canvas, self.current(), self.tracking is not None
        dock = canvas.dock
        painter.resetTransform()
        if getattr(self, '_postpone_previews', False):
            # Keep the drag toolbar and hint. The next full paint places the
            # bubble using the new mask bounds, after publishing the selection.
            dock.islands['bubble'].hide()
            if canvas.dock_shown:
                dock.draw(painter)
            return
        dock.reflect(mask, self.tool, busy)
        canvas.dock_shown = dock.place(canvas.size(), self.object_rect())
        if canvas.dock_shown:
            dock.draw(painter)
