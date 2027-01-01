"""Frames that hold 3D layers: one composer for the paused preview, the playback thread and the export.

A frame without a 3D layer never comes here; the three painters draw it exactly as they always
have. A frame with one is handed over layer by layer (``Frame.add``) instead of being painted,
and ``Frame.finish`` draws it the way After Effects does:

- 3D layers that follow each other are drawn together through the camera, the far ones first;
- a flat layer between them ends such a group: what lies under it is finished first;
- flat layers are painted by the same Qt code as ever, onto a picture the size of the canvas
  that then takes its place in the stack. Flat layers under the first 3D layer are painted
  straight onto the frame, so they do not differ by a single pixel from a frame without 3D;
- a layer that works on the picture under it (an adjustment layer) has everything under it
  drawn first and is then painted onto that.

When the engine cannot be used (switched off, not built, no graphics adapter, a failed frame),
the 3D layers are painted flat, where they would be with 3D switched off, and the reason is
logged once. Nothing is raised to the caller.

A 3D layer's own grade and effects are worked into its picture first (``pictured``), as the flat
painters do while they draw it; the finished picture is what stands in space.

Known limits (2026-12-09): 3D layers that cut through each other are not split, the one whose
middle is further away is drawn first; a transition look on a 3D layer keeps only its fade.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QImage, QPainter, QPolygonF

from ..timeline import camera3d, layer3d, parenting, space_math
from ..timeline.layer_placement import is_adjustment
from ..timeline.video_keyframes import sample
from . import blend_modes, gpu_engine, gpu_scene

log = logging.getLogger(__name__)

_OVER = QPainter.CompositionMode.CompositionMode_SourceOver
_PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied
_opening = threading.Lock()
_opened = threading.Event()
_WATCHED = ('preview', 'playback')      # the painters whose frames the workbench's extra views show
_THUMBNAIL = 480                        # the longer side of a remembered picture, pixels
_watching = False
_latest = None                          # (serial, what ``Frame._remember`` kept)


def watch(on: bool) -> None:
    """Keep the 3D scene of each previewed frame for the Top / Front / Custom views (``studio.space_views``).

    Off, the painters remember nothing and pay nothing."""
    global _watching, _latest
    _watching = bool(on)
    if not on:
        _latest = None


def latest():
    """(serial, scene) of the newest watched frame that held 3D layers, or None. ``scene``:
    ``size`` (frame pixels), ``cards`` [id, four corners (x, y, z) in frame pixels, picture, opacity]
    from the bottom of the stack, ``base`` (the flat picture under them, or None), ``view_projection``
    (the camera's, 16 numbers, column-major), ``camera`` (whether a camera layer is in use) and
    ``point_of_interest``. Pictures are small copies owned by the scene; any thread may read them."""
    return _latest


def wants(layers) -> bool:
    """Whether any of these layers lies in space."""
    return any(layer3d.is_space(layer.get('transform')) or layer3d.enabled(layer.get('effects')) for layer in layers)


def is_space(layer) -> bool:
    return layer3d.is_space(layer.get('transform')) or layer3d.enabled(layer.get('effects'))


def _engine(wait: bool, ready=None):
    """The shared engine. ``wait=False`` (the Qt thread) never opens the graphics adapter itself:
    the first call starts that on another thread, answers None, and calls ``ready`` when it is done."""
    if wait or _opened.is_set():
        engine = gpu_engine.shared()
        _opened.set()
        return engine
    if gpu_engine.backend_choice() == 'off':
        return None
    if _opening.acquire(blocking=False):
        def open_it():
            try:
                gpu_engine.shared()
            finally:
                _opened.set()
                if ready is not None:
                    try:
                        ready()
                    except RuntimeError:        # the widget that asked is gone
                        pass
        threading.Thread(target=open_it, name='gpu-engine-open', daemon=True).start()
    return None


def paint_flat(painter, record, *, alone=False):
    """One layer the way the painters have always drawn it. ``alone``: its pixels only, for the
    engine to blend and fade. ``record['limit']``: a matte that limits what an adjustment layer does."""
    if record.get('limit'):
        record['limit'](painter, lambda: paint_flat(painter, dict(record, limit=None), alone=alone))
        return
    opacity = 1. if alone else record['opacity']
    mode = _OVER if alone else record['mode']
    if record['fx']:
        from .transition_looks import paint_with_effects
        paint_with_effects(painter, record['size'], record['image'], record['local'], record['matrix'], record['fx'],
                           opacity=opacity, mode=mode)
        return
    painter.save()
    painter.setOpacity(max(0., min(1., opacity)))
    painter.setTransform(record['matrix'], False)
    blend_modes.draw(painter, record['local'], record['image'], mode)
    painter.restore()


def pictured(record):
    """(picture, rectangle around the anchor) of a 3D layer after its own grade and effect stack.

    The flat painters do this inside ``paint_with_effects`` on the way to the canvas. What a
    transition look adds on top of that (push, blur, flash) is left out: it is drawn in the
    canvas plane, which a layer in space has left."""
    image, local, fx = record['image'], record['local'], record['fx']
    if fx and fx.get('color_pass'):         # the preview grades while it paints (color_grading_engine)
        from .color_grading_engine import color_image
        image = color_image(image, fx['effects'], fx['local_ms'], fx.get('mask_source_ms'))
        fx = fx.get('prior')
    if fx and 'catalog' in fx:
        from .video_effects_engine import paint_source
        image, local, _matrix = paint_source(None, record['size'], image, local, record['matrix'], fx['catalog'],
                                             motion=fx.get('motion'))
    return image, local


class Pace:
    """The size the playback thread draws frames with 3D layers at: whole, a half or a quarter.

    A smaller frame is stretched back by the player, so the picture gets softer but keeps moving.
    ``took`` is told how long each frame took and how long after the one before it started. A
    frame is late when it took longer than ``budget_ms`` (a frame of a 60 Hz display) and left
    the thread next to no time to wait for the next picture.

    - ``LATE`` late frames among the last ``WINDOW``: one step smaller, on trial. If the next
      ``WINDOW`` frames are not at least a quarter faster, size is not what is slow (a software
      renderer on a small monitor, say): back to the size before, and no further attempt for
      ``REST`` frames.
    - ``STEADY`` frames in a row that would still fit at four times their cost (twice the width
      and the height): one step larger. Stepping up only then keeps it from going back and forth.

    The paused preview has its own composer and is never reduced.
    """
    STEPS = (1., .5, .25)
    WINDOW, LATE, STEADY, REST = 24, 8, 45, 600
    BUSY, GAIN = .85, .75

    def __init__(self, budget_ms: float = 1000/60):
        self.budget_ms = float(budget_ms)
        self.reset()

    def reset(self) -> None:
        self.step, self._fast, self._rest, self._trial = 0, 0, 0, None
        self._recent: list = []         # (late, milliseconds) of the last frames at this step

    @property
    def scale(self) -> float:
        return self.STEPS[self.step]

    def _move(self, by: int, frame_ms: float, why: str) -> None:
        self.step, self._fast, self._recent = self.step+by, 0, []
        log.info('3D playback: %s (%.1f ms a frame), drawing at %g of the size', why, frame_ms, self.scale)

    def took(self, frame_ms: float, interval_ms: float) -> float:
        """Count a frame drawn at ``scale``; the answer is the scale for the next one."""
        room = max(self.budget_ms, float(interval_ms))
        late = frame_ms > self.budget_ms and frame_ms > self.BUSY*interval_ms
        self._recent = [*self._recent[-(self.WINDOW-1):], (late, float(frame_ms))]
        self._rest = max(0, self._rest-1)
        mean = sum(ms for _late, ms in self._recent)/len(self._recent)
        if self._trial is not None:
            if len(self._recent) == self.WINDOW:
                before, self._trial = self._trial, None
                if mean > self.GAIN*before:
                    self._rest = self.REST
                    self._move(-1, mean, 'smaller frames were no faster')
        elif not self._rest and self.step < len(self.STEPS)-1 and sum(late for late, _ms in self._recent) >= self.LATE:
            slow = [ms for late, ms in self._recent if late]
            self._trial = sum(slow)/len(slow)       # what the late frames cost: the smaller ones have to beat that
            self._move(1, self._trial, 'frames are late')
        elif frame_ms*4 <= self.BUSY*room:
            self._fast += 1
            if self._fast >= self.STEADY and self.step:
                self._move(-1, frame_ms, 'there is room again')
        else:
            self._fast = 0
        return self.scale


class Composer:
    """One per painter. Remembers which pictures it has given the engine and what it has logged."""

    def __init__(self, name: str, *, wait: bool = True, ready=None):
        self.name = name
        self._wait, self._ready = wait, ready
        self._held: set = set()
        self._seen: dict = {}           # engine key -> (the picture object and stamp last sent, the number it was sent under)
        # The flat layers under the 3D ones, as last sent: (what they depend on, the number they were
        # sent under, a thumbnail of them for the extra views or None). See ``_flat_signature``.
        self._base = None
        self._said: set = set()
        self.last: dict = {}            # what the last frame did (tests, diagnostics)

    def frame(self, width: int, height: int, *, opaque: bool, project_ms=None) -> 'Frame':
        """``width`` x ``height``: the coordinates the caller's layer geometry is in. ``opaque``:
        the picture handed to ``finish`` starts black rather than clear. ``project_ms``: the
        frame's place on the project clock, where the caller's transforms do not carry it
        (the camera in use is the one at that moment)."""
        return Frame(self, float(width), float(height), opaque, project_ms)

    def say_once(self, message: str) -> None:
        if message not in self._said:
            self._said.add(message)
            log.warning('3D layers (%s): %s', self.name, message)

    def release(self) -> None:
        """Forget this painter's pictures in the engine (the painter is going away)."""
        engine = _engine(False) if _opened.is_set() else None
        for key in self._held:
            try:
                if engine is not None:
                    engine.forget(key)
            except Exception:           # noqa: BLE001 - the engine may be gone with the process
                break
        self._held, self._seen, self._base = set(), {}, None

    def content_number(self, key: str, image, stamp):
        """The number that tells the engine whether ``image`` is the picture it already holds under ``key``.

        The same picture object with the same stamp: the number it was sent under, so nothing is
        looked at or sent. Another object with the stamp of the one before (the playback thread
        wraps a decoder's frame anew each time it draws, so a still image arrives as a new object
        every frame): None, and the engine compares the bytes themselves; an unchanged picture is
        not sent again, a changed one (its key colour was edited, say) is. Anything else is a new
        picture and gets a new number without a look at its bytes."""
        identity = (image.cacheKey(), stamp)
        seen = self._seen.get(key)
        if seen is not None and seen[0] == identity:
            return seen[1]
        number = None if seen is not None and stamp is not None and seen[0][1] == stamp else hash(identity) & 0xFFFFFFFFFFFFFFFF
        self._seen[key] = (identity, number)
        return number


class Frame:
    def __init__(self, composer, width, height, opaque, project_ms=None):
        self._composer = composer
        self._size = (max(1., width), max(1., height))
        self._opaque = opaque
        self._project_ms = project_ms
        self._records: list = []
        self._last_report = {}
        self._base_painted = False
        self.outlines: dict = {}        # clip id -> QPolygonF in the caller's coordinates, 3D layers drawn by the engine
        self.anchors: dict = {}         # clip id -> where the layer stands (its anchor) in the frame's space
        self.view = None                # the frame's space -> clip space, as the camera in use sees it

    def backdrop_painted(self) -> None:
        """The caller painted something (the canvas background) onto the frame before the layers."""
        self._base_painted = True

    def unified_outlines(self, frame, rows):
        """Project the exact sampled cards for selection, without drawing a second frame."""
        import json
        description = gpu_engine.module().describe_scene(json.dumps(frame.to_dict()['scene'], allow_nan=False))
        self.view = description['view_projection']
        for row, card, world in zip(rows, frame.layers, description['world_matrices']):
            if not card.is_3d:
                continue
            key = str(row['clip_id'])
            self.anchors[key] = tuple(space_math.point(world, 0., 0.))
            x, y, width, height = card.rect
            points = []
            for u, v in ((x, y), (x+width, y), (x+width, y+height), (x, y+height)):
                corner = space_math.point(world, u, v)
                cx, cy, _, w = space_math.projected(self.view, *corner)
                if w <= 1e-9:
                    break
                points.append(QPointF((cx/w+1)*self._size[0]/2, (1-cy/w)*self._size[1]/2))
            if len(points) == 4:
                self.outlines[key] = QPolygonF(points)

    def add(self, layer, image, local, matrix, *, opacity, mode=_OVER, fx=None, source_ms=None, stamp=None,
            limit=None) -> None:
        """A layer in stacking order, bottom first. ``local`` and ``matrix`` are what the caller
        would have painted it with; ``source_ms`` is needed only where the caller's transform was
        not sampled (the export of clips without keys). ``stamp`` tells two frames of one clip
        apart where a decoder reuses its picture's memory (anything hashable). ``limit``: see ``paint_flat``."""
        transform = layer.get('transform') or {}
        effects = layer.get('effects') or {}
        if not layer3d.is_space(transform) and layer3d.enabled(effects):
            space = layer3d.sampled(effects, float(source_ms or 0.), sample)
            transform = dict(transform, **{layer3d.SPACE: space})
        blend = str(effects.get('blendMode') or 'normal')
        self._records.append(dict(
            id=str(layer.get('clip_id') or layer.get('id') or len(self._records)), image=image, local=QRectF(local),
            matrix=matrix, opacity=float(opacity), mode=mode, blend=blend if blend in gpu_scene.BLEND_MODES else 'normal',
            fx=fx or None, limit=limit, size=None, transform=transform, effects=effects,
            space=layer3d.is_space(transform), stamp=stamp,
            # It reads the picture under it, so that picture has to exist when it is painted.
            reads=is_adjustment(effects) or bool(((fx or {}).get('catalog') or {}).get('adjustment'))))

    # ---- drawing

    def finish(self, target: QImage) -> dict:
        """Draw everything that was added onto ``target`` (premultiplied, any size with the canvas's shape).

        May be called more than once for a frame: a painter that has to read the picture so far
        (an adjustment layer) settles what lies under it first, paints, and goes on adding. No
        QPainter may be open on ``target`` during the call.
        """
        composer = self._composer
        records, self._records = self._records, []
        if not records:
            return self._last_report
        for record in records:              # transition looks are painted in the frame's own pixels
            record['size'] = (target.width(), target.height())
            if record['reads']:
                record['space'] = False     # it has no picture of its own to stand in space
        # One pass per layer that reads what is under it: that layer starts a pass and is painted first in it.
        starts = [0, *(index for index, record in enumerate(records) if record['reads'] and index)]
        report = {}
        for start, end in zip(starts, [*starts[1:], len(records)]):
            part = self._pass(target, records[start:end])
            report = part if not report else dict(
                part, engine=report['engine'] or part['engine'], layers=report['layers']+part['layers'],
                space=report['space']+part['space'], reason=report['reason'] or part['reason'],
                missing=[*(report.get('missing') or ()), *(part.get('missing') or ())])
            self._base_painted = True       # whatever comes next lies on top of this
        self._last_report = composer.last = report
        return report

    def _pass(self, target, records):
        composer = self._composer
        engine = _engine(composer._wait, composer._ready) if any(record['space'] for record in records) else None
        report = dict(engine=False, layers=len(records), space=sum(record['space'] for record in records), reason='')
        unknown = sorted({record['blend'] for record in records} - set(gpu_engine.blend_modes())) if engine else ()
        if unknown:
            # An engine built before these modes existed (2026-12-10): drawn flat, not counted as a failure.
            engine = None
            report['reason'] = f"the engine was built without the blend mode {', '.join(unknown)}; rebuild it"
            composer.say_once(f"drawn flat: {report['reason']}")
        elif engine is None and report['space']:
            report['reason'] = (gpu_engine.status().get('error') or 'the engine is switched off or still starting')
            if _opened.is_set() or composer._wait:
                composer.say_once(f"drawn flat: {report['reason']}")
        if engine is not None:
            try:
                self._draw(engine, target, records, report)
                gpu_engine.report_success()
            except Exception as error:          # noqa: BLE001 - any engine failure falls back, none reaches the caller
                gpu_engine.report_failure(error)
                report.update(engine=False, reason=str(error))
                composer.say_once(f'drawn flat after a failed frame: {error}')
        if not report['engine']:
            painter = QPainter(target)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            try:
                for record in records[report.get('painted', 0):]:
                    paint_flat(painter, record)
            finally:
                painter.end()
        return report

    def _draw(self, engine, target, records, report):
        composer = self._composer
        width, height = target.width(), target.height()
        if target.format() != _PREMULTIPLIED or target.bytesPerLine() != width*4:
            raise ValueError('the frame is not a premultiplied 32-bit picture')
        used, layers = set(), []

        def upload(key, image, content=None):
            if image.format() != _PREMULTIPLIED:
                image = image.convertToFormat(_PREMULTIPLIED)
            if image.bytesPerLine() != image.width()*4:
                image = image.copy()
            key = f'{composer.name}:{key}'
            engine.upload(key, image.width(), image.height(), image.constBits(), content_hash=content)
            used.add(key)
            return key

        # Flat layers under the first layer the engine has to draw go straight onto the frame.
        leading = 0
        for record in records:
            if record['space'] or (record['blend'] != 'normal' and not record['reads']):
                break
            leading += 1
        # A 3D layer dragged over a paused picture: the flat layers under it are the same frame after
        # frame, and the engine still holds them. Painting and sending them again cost 2 ms a frame.
        sign = _flat_signature(records[:leading], width, height, self._opaque) if leading and not self._base_painted else None
        watched = _watching and composer.name in _WATCHED
        kept = composer._base if sign is not None and composer._base is not None and composer._base[0] == sign else None
        if kept is not None and (watched and kept[2] is None or not _holds(engine, f'{composer.name}:base', kept[1])):
            kept = None
        if leading and kept is None:
            painter = QPainter(target)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            try:
                for record in records[:leading]:
                    paint_flat(painter, record)
            finally:
                painter.end()
        # Were the engine to fail now, the rest is painted on top (all of it when the base was not painted).
        report['painted'] = leading if kept is None else 0
        background = [0., 0., 0., 0.]
        base_under = None
        if kept is not None:
            used.add(f'{composer.name}:base')
            layers.append(gpu_scene.flat_card('base', f'{composer.name}:base', 0, 0, width, height))
            base_under = kept[2]
        elif leading or self._base_painted:
            # Seen once (the playback thread wraps each frame anew): no number, so the engine compares
            # the bytes and skips an unchanged picture, as before. Seen twice: kept under a number.
            again = sign is not None and composer._base is not None and composer._base[0] == sign
            number = hash(sign) & 0xFFFFFFFFFFFFFFFF if again else None
            layers.append(gpu_scene.flat_card('base', upload('base', target, number), 0, 0, width, height))
            base_under = _small(target) if watched else None
            composer._base = (sign, number, base_under) if sign is not None else None
        elif self._opaque:
            background = [0., 0., 0., 1.]

        scale_x, scale_y = width/self._size[0], height/self._size[1]
        canvas, painter, flats = None, None, 0

        def close():
            nonlocal canvas, painter, flats
            if canvas is None:
                return
            painter.end()
            layers.append(gpu_scene.flat_card(f'flat{flats}', upload(f'flat{flats}', canvas), 0, 0, width, height))
            canvas, painter, flats = None, None, flats+1

        def open_canvas():
            picture = QImage(width, height, _PREMULTIPLIED)
            picture.fill(0)
            brush = QPainter(picture)
            brush.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            return picture, brush

        placed = []
        for record in records[leading:]:
            if record['space']:
                close()
                transform = record['transform']
                space = layer3d.space_of(transform)
                try:
                    image, local = pictured(record)
                except (ValueError, OSError, KeyError, RuntimeError, TypeError) as error:
                    composer.say_once(f'a layer is shown without its effects: {error}')
                    image, local = record['image'], record['local']
                record['shown'] = image
                name = f"clip:{record['id']}"
                key = upload(name, image, composer.content_number(name, image, record['stamp']))
                position = [float(transform.get('position_x', .5))*width, float(transform.get('position_y', .5))*height,
                            space['z']*height]
                carry = parenting.space_matrix_of(transform, width, height)
                layer = gpu_scene.Layer(
                    id=f"clip:{record['id']}:{len(layers)}",
                    content=gpu_scene.Card(key, [local.left()*scale_x, local.top()*scale_y, local.width()*scale_x, local.height()*scale_y]),
                    is_3d=True, opacity=max(0., min(1., record['opacity'])), blend=record['blend'],
                    transform=gpu_scene.Transform(position=position, orientation=list(space['q']),
                                                  rotation=[space['rx'], space['ry'], float(transform.get('rotation', 0.))]),
                    carry=list(carry) if carry is not None else None)
                layers.append(layer)
                placed.append((record, layer, position, carry))
            elif record['blend'] != 'normal':
                close()
                picture, brush = open_canvas()
                try:
                    paint_flat(brush, record, alone=True)
                finally:
                    brush.end()
                layers.append(gpu_scene.flat_card(f'flat{flats}', upload(f'flat{flats}', picture), 0, 0, width, height,
                                                  opacity=max(0., min(1., record['opacity'])), blend=record['blend']))
                flats += 1
            else:
                if canvas is None:
                    canvas, painter = open_canvas()
                paint_flat(painter, record)
        close()

        camera = self._camera(placed, width, height)
        if camera is not None:
            layers.append(camera)
        scene = gpu_scene.Scene(width, height, layers, background=background,
                                active_camera=camera.id if camera is not None else None).to_json()
        report['camera'] = camera is not None
        keep = _watching and composer.name in _WATCHED and bool(placed)
        under = (base_under if base_under is not None else _small(target)) if keep and (leading or self._base_painted) else None
        told = engine.render_into(scene, target.bits())
        for key in composer._held-used:
            engine.forget(key)
        composer._held = used
        composer._seen = {name: seen for name, seen in composer._seen.items() if f'{composer.name}:{name}' in used}
        report.update(engine=True, runs=told.get('runs'), missing=told.get('missing_textures') or [])
        if placed:
            view = self._outline(scene, placed)
            if keep:
                self._remember(placed, camera, view, under, (width, height))

    def _camera(self, placed, width, height):
        """The camera layer these 3D layers are seen through, or None for the default camera."""
        for record, _layer, _position, _carry in placed:
            seen = camera3d.in_use(record['transform'], self._project_ms)
            if seen is None:
                continue
            pose, lens = seen
            if not layer3d.is_space(pose):      # a camera has to stand somewhere off the canvas plane
                return None
            space = layer3d.space_of(pose)
            carry = parenting.space_matrix_of(pose, width, height)
            x, y, z = lens['point_of_interest']
            return gpu_scene.Layer(
                id='camera', is_3d=True,
                content=gpu_scene.Camera(mode=lens['mode'], point_of_interest=[x*width, y*height, z*height],
                                         focal_length_mm=lens['focal_length'], film_width_mm=lens['film_width'],
                                         near=lens['near']*height if lens['near'] else None,
                                         far=lens['far']*height if lens['far'] else None),
                transform=gpu_scene.Transform(
                    position=[float(pose.get('position_x', .5))*width, float(pose.get('position_y', .5))*height, space['z']*height],
                    orientation=list(space['q']), rotation=[space['rx'], space['ry'], float(pose.get('rotation', 0.))]),
                carry=list(carry) if carry is not None else None)
        return None

    def _outline(self, scene, placed):
        """Where each 3D layer's picture ended up on screen, for selecting it with the mouse."""
        try:
            native = gpu_engine.module()
            view = native.describe_scene(scene)['view_projection']
        except Exception:               # noqa: BLE001 - outlines are a convenience; the frame is already drawn
            return None
        self.view = view
        for record, layer, position, carry in placed:
            record['corners'] = corners = _corners(record, layer, position, carry)
            self.anchors[record['id']] = tuple(position) if carry is None else tuple(space_math.point(carry, *position))
            points = []
            for corner in corners:
                clip_x, clip_y, _depth, w = space_math.projected(view, *corner)
                if w <= 1e-9:           # a corner behind the camera: no honest outline
                    points = []
                    break
                points.append(QPointF((clip_x/w+1)/2*self._size[0], (1-clip_y/w)/2*self._size[1]))
            if points:
                self.outlines[record['id']] = QPolygonF(points)
        return view

    def _remember(self, placed, camera, view, under, size):
        """Leave this frame's scene for the extra views (see ``latest``)."""
        global _latest
        cards = [(record['id'], record.get('corners') or _corners(record, layer, position, carry),
                  _small(record['shown']), max(0., min(1., record['opacity'])))
                 for record, layer, position, carry in placed]
        point = None
        if camera is not None and camera.content.mode == 'two_node':
            point = tuple(camera.content.point_of_interest)
            if camera.carry is not None:
                point = tuple(space_math.point(camera.carry, *point))
        _latest = ((_latest[0] if _latest else 0)+1,
                   dict(size=size, cards=cards, base=under, view_projection=list(view) if view else None,
                        camera=camera is not None, point_of_interest=point))


def _corners(record, layer, position, carry):
    """The four corners of a 3D layer's picture in the frame's space, clockwise from the top left."""
    left, top, wide, high = layer.content.rect
    matrix = space_math.multiply(space_math.translation(*position), layer3d.turn(record['transform']))
    if carry is not None:
        matrix = space_math.multiply(carry, matrix)
    return [tuple(space_math.point(matrix, x, y)) for x, y in
            ((left, top), (left+wide, top), (left+wide, top+high), (left, top+high))]


def _small(image):
    """A copy no larger than a thumbnail: safe to keep after the painter reuses its picture's memory."""
    from PySide6.QtCore import Qt
    if max(image.width(), image.height()) <= _THUMBNAIL:
        return image.copy()
    return image.scaled(_THUMBNAIL, _THUMBNAIL, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)


def _flat_signature(records, width, height, opaque):
    """Everything flat layers painted onto a fresh frame depend on, or None when that cannot be told
    without their pixels (a transition look moves with the clock). The same picture object, place,
    opacity and mode give the same pixels: a picture's ``cacheKey`` changes whenever its pixels do."""
    parts = [width, height, bool(opaque)]
    for record in records:
        if record['fx'] or record.get('limit'):
            return None
        matrix = record['matrix']
        parts.append((record['image'].cacheKey(), record['stamp'], record['local'].getRect(),
                      (matrix.m11(), matrix.m12(), matrix.m13(), matrix.m21(), matrix.m22(), matrix.m23(),
                       matrix.m31(), matrix.m32(), matrix.m33()),
                      record['opacity'], record['mode'], record['blend']))
    try:
        hash(tuple(parts))
    except TypeError:
        return None
    return tuple(parts)


def _holds(engine, key, number) -> bool:
    """Whether the engine still has the picture sent under ``key`` and ``number`` (it may have dropped it)."""
    try:
        return number is not None and bool(engine.has(key, number))
    except Exception:                   # noqa: BLE001 - an engine without ``has``: send the picture again
        return False
