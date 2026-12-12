"""Drawing on the picture: the canvas side of the 「画笔」 card (2026-12-11, motion workbench M3).

Six tools: 图层 (the compositor's transform box), 选择, 画笔, 橡皮, 仿制图章, 吸管. With one of the last five on, the
compositor paints this editor in place of the transform box and hands it the mouse, the pen and the keys
(``scene.paint_editor``; the contract of the 形状 pen, ``shape_pen_editor``). Unlike the others it also works
while the film plays.

* **The pen.** Every tablet or mouse event goes into ``PenBuffer``; once per display frame what waits there
  goes through the clip's transform into layer pixels and into the kernel, and ``paint_live`` shows the result.
  The project is not touched before the pen is lifted. A pen whose driver has Windows Ink off comes as a mouse;
  ``wintab_input`` then says how hard it pressed.
* **Pen up.** The stroke is stored and the clip's value is replaced: one undo step, whatever the stroke's
  length. Drawing on a blank cell makes a drawing for it in the same step. The stroke belongs to the moment and
  the drawing the pen came down on, also when the film has moved on meanwhile.
* **Interruptions.** A save during a stroke saves the project as of the last finished one; the stroke goes on.
  Another clip or tool, leaving the window, and closing the project finish the stroke first. Ctrl+Z and Esc with
  the pen down finish it and take it back, so Ctrl+Y brings it back: a stroke is never lost without a trace.
* **Onion skin.** The drawings before and after are painted here, on the editor's marks, under the drawing
  shown. Nothing that draws the layer itself knows of them.
"""
from __future__ import annotations

import math
import os
import tempfile
from time import perf_counter

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit, QPlainTextEdit, QTextEdit

from ..playback import content_layer
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from .paint_clone import CloneTool
from .paint_input import PenBuffer, is_barrel, is_eraser, reading
from .paint_live import PlaceShow, Stroke, StrokeShow, ordinary
from .paint_tools import HINTS, KEYS, PaintTools, brush_cursor
from .shape_canvas_geometry import Space
from .shape_canvas_tools import DARK, SEL
from .wintab_input import WinTabPen

PAINTS = ('brush', 'eraser', 'clone')
REACH = 5.                          # screen px beside a stroke that still hit it
LINE_POINTS = 24                    # a straight line as the kernel gets it
HEAVY_MS = 6.                       # a line that takes longer to draw anew leaves the window as long to breathe
CONTROL, SHIFT, ALT, META = (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                             Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.MetaModifier)
_TEXT_BOXES = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


class PaintCanvasEditor(QObject):
    """``card`` is the page's ``PaintCard``: it owns the document, the pen's settings and the undo steps."""

    while_playing = True                # the compositor asks this editor during playback too
    drawing = False                     # the shape pen's: no path being drawn, no 撤一个点 bar

    def __init__(self, card):
        super().__init__(card)
        self.card, self.page = card, card.page
        self.active, self.tool, self.clip_id = False, 'layer', None
        self.stroke = None              # the Stroke under the pen
        self.pen = None                 # how it came down: {'mouse', 'wintab', 'eraser', 'line', 'start', 'last'}
        self.band = None                # the rubber band: [start, now] in widget pixels
        self.learned = (False, False, False)
        self.version = 0
        self.timings = []               # ms of work per display frame of the last stroke (the real-window check reads it)
        self.commit_ms = 0.
        self._skin, self._points = None, {}
        self._watching_masks = False
        self.tools = self.show = self.place = None
        self.clone = CloneTool(self)
        self.buffer = PenBuffer(parent=self)
        self.buffer.ready.connect(self._draw)
        self.wintab = WinTabPen(self)
        self.page.destroyed.connect(self.wintab.close)
        scene = self.scene()
        if scene is not None:
            self.buffer.widget = scene
            scene.paint_editor = self
            scene.installEventFilter(self)
            self.show, self.place = StrokeShow(scene, self), PlaceShow(scene)
            self.tools = PaintTools(self, scene)

    # ---- the compositor's side
    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    @property
    def busy(self):
        """The pen is down: its events are this editor's, whatever else happens."""
        return self.stroke is not None

    @property
    def hand(self):
        """Whose size the pen has: ``'clone'``, True (the eraser) or False (the brush)."""
        return 'clone' if self.tool == 'clone' else self.tool == 'eraser'

    def wants(self, clip_id):
        if self.active and self.blocked():
            QTimer.singleShot(0, self.stop)
            return False
        return self.active and clip_id == self.clip_id

    def blocked(self):
        """The 裁剪 card's editor or the object mask tool has the picture."""
        crop = getattr(self.scene(), 'crop_editor', None)
        button = getattr(self.page, 'object_mask_button', None)
        return bool((crop is not None and getattr(crop, 'active', False)) or (button is not None and button.isChecked()))

    def signature(self):
        layer = self.card.stored_layer()
        moment = None if layer is None else cp.moment(layer, self.card.source_ms()) if cp.is_animated(layer) else 0.
        return (self.version, self.tool, id(layer), moment, tuple(sorted(self.card.chosen)), tuple(sorted(self.card.onion.items())),
                None if self.band is None else tuple((point.x(), point.y()) for point in self.band))

    def hint(self):
        if self.tool == 'paint_select' and self.card.chosen:
            return HINTS['chosen']
        if self.tool == 'clone' and self.clone.point is None:
            return HINTS['clone_point']
        if self.tool == 'brush' and self.card.pen.entry().get('smudge') and not (self.pen is not None and self.pen['line']):
            return HINTS['smudge']
        return HINTS['line' if self.pen is not None and self.pen['line'] else self.tool]

    def changed(self):
        self.version += 1
        scene = self.scene()
        if scene is not None and getattr(scene, '_paused', True):
            getattr(scene, '_redraw_now', scene.update)()
        if self.tools is not None:
            self.tools.refresh()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.WindowDeactivate, QEvent.Type.Hide) and self.busy and watched is self.scene():
            QTimer.singleShot(0, self.finish_stroke)        # the pen's lift may never come
        if event.type() == QEvent.Type.Leave and self.tool == 'clone' and watched is self.scene():
            self.clone.hover(None)
        return False

    # ---- on and off
    def set_tool(self, name):
        if name == 'layer':
            self.stop()
            return True
        return self.start(name)

    def start(self, tool='brush'):
        card, scene = self.card, self.scene()
        _track, clip = card.target()
        if scene is None or clip is None or not card.usable() or self.blocked():
            return False
        self.finish_stroke()
        if tool == 'clone' and not ps.can('clone'):
            card.say('这份动效内核还画不了仿制图章；请重新构建或安装完整版本')
            return False
        button = getattr(self.page, 'object_mask_button', None)
        if button is not None and not self._watching_masks:
            button.toggled.connect(lambda on: on and self.stop())
            self._watching_masks = True
        self.active, self.tool, self.clip_id, self.band = True, tool, clip.id, None
        if tool != 'paint_select':
            card.choose_strokes(())
        scene.setFocus(Qt.FocusReason.OtherFocusReason)
        if tool != 'clone':
            self.clone.hide()
        if tool in PAINTS:
            self.wintab.start(scene)
        else:
            self.wintab.stop()
        self.show_cursor()
        self.changed()
        card.editing_changed()
        if self.tools is not None:
            self.tools.follow()
        return True

    def stop(self):
        if not self.active:
            return
        self.finish_stroke()
        self.active, self.tool, self.clip_id, self.band = False, 'layer', None, None
        self.wintab.stop()
        self.clone.hide()
        scene = self.scene()
        if scene is not None:
            scene.unsetCursor()
        self.card.choose_strokes(())
        self.changed()
        if self.page.project is not None:
            self.card.editing_changed()
        if self.tools is not None:
            self.tools.follow()

    def sync(self):
        """The card shows another clip or another value (called from its ``refresh``)."""
        if not self.active:
            return
        _track, clip = self.card.target()
        if clip is None or clip.id != self.clip_id or not self.card.usable():
            self.stop()
        elif not self.busy:
            self.clone.refresh()

    def show_cursor(self, eraser=None):
        """The round cursor, as big as the brush on this picture."""
        scene = self.scene()
        if scene is None or not self.active:
            return
        if self.tool in PAINTS:
            space = self._space()
            size = self.card.pen.size(self.hand if eraser is None else eraser)
            scene.setCursor(brush_cursor(size * (space.scale() if space is not None else 1.), scene.devicePixelRatioF()))
        else:
            scene.setCursor(Qt.CursorShape.CrossCursor if self.tool == 'picker' else Qt.CursorShape.ArrowCursor)

    def _space(self):
        scene, layer = self.scene(), self.stroke.layer if self.stroke is not None else self.card.stored_layer()
        found = scene.crop_space() if scene is not None and layer is not None else None
        return Space(*found, layer['doc']['size']) if found is not None else None

    # ---- the pointer
    def press(self, event):
        """A mouse button (a pen that is not drawing comes as one too)."""
        self.scene().setFocus(Qt.FocusReason.MouseFocusReason)
        if event.button() != Qt.MouseButton.LeftButton or self.busy:
            return True
        if self._takes_point(event):
            return True
        if self.tool in PAINTS:
            scene, erases = self.scene(), self.tool == 'eraser'
            first = self.wintab.down(scene, event)
            self._down(event, mouse=first is None, eraser=erases or (first is not None and self.wintab.eraser), first=first)
        elif self.tool == 'picker':
            self.card.take_colour(self.colour_at(event.position()))
        else:
            self.band = [event.position(), event.position()]
            self.scene().grabMouse()
            self.changed()
        return True

    def _takes_point(self, event):
        """Alt with the clone stamp: the click says where to copy from."""
        if self.tool != 'clone' or not event.modifiers() & ALT:
            return False
        self.clone.set_point(event.position())
        self.changed()
        return True

    def _by_mouse(self):
        """The stroke under the pen comes as mouse events: a mouse's, or a pen's that Qt does not see as one."""
        return self.pen['mouse'] or self.pen['wintab']

    def _put(self, event):
        """What a mouse event adds to the stroke."""
        if not self.pen['wintab']:
            self.buffer.put(reading(event))
        elif self.wintab.context is not None:
            for item in self.wintab.take(self.scene(), event):
                self.buffer.put(item)
        else:                                           # the driver failed under the pen: on as a mouse, as hard as before
            before = self.buffer.waiting[-1] if self.buffer.waiting else self.pen['last']
            self.buffer.put(reading(event)._replace(pressure=before.pressure, time=0.))

    def move(self, event):
        if self.busy:
            if self._by_mouse():
                self._put(event)
        elif self.band is not None:
            self.band[1] = event.position()
            self.changed()
        else:
            self.wintab.take(self.scene(), event)       # an interrupted stroke's pen is still down: nothing of it counts
            self._take_keys()
            self.show_cursor()
            if self.tool == 'clone':
                self.clone.hover(event.position())
                if event.modifiers() & ALT:
                    self.scene().setCursor(Qt.CursorShape.CrossCursor)
        return True

    def release(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        if self.busy and self._by_mouse():
            self._put(event)
            self.finish_stroke()
        elif self.band is not None:
            self._end_band(bool(event.modifiers() & SHIFT))
        return True

    def double_click(self, event):
        return self.press(event)            # two quick dabs are two strokes

    def tablet(self, event):
        """A pen event; True when it is taken (Qt then makes no mouse event of it)."""
        kind, paints = event.type(), self.tool in PAINTS
        if kind == QEvent.Type.TabletPress:
            if self.busy:
                return True
            if not paints:
                return False
            self.scene().setFocus(Qt.FocusReason.MouseFocusReason)
            if is_barrel(event):
                self.card.take_colour(self.colour_at(event.position()))
                return True
            if self._takes_point(event):
                return True
            return self._down(event, mouse=False, eraser=self.tool == 'eraser' or is_eraser(event))
        if not self.busy or self._by_mouse():
            if kind == QEvent.Type.TabletMove and self.tool == 'brush' and is_eraser(event):
                self.show_cursor(eraser=True)
                return True
            return kind == QEvent.Type.TabletRelease and paints
        here = reading(event)
        if kind == QEvent.Type.TabletRelease:       # a lifted pen reports no pressure: its place and time count, the weight stays
            before = self.buffer.waiting[-1] if self.buffer.waiting else self.pen['last']
            self.buffer.put(here._replace(pressure=before.pressure))
            self.finish_stroke()
        else:
            self.buffer.put(here)
        return True

    def _take_keys(self):
        """Over the picture with a tool on, the tool's keys work again after a click in the card."""
        scene, focus = self.scene(), QApplication.focusWidget()
        if focus is None or focus is scene or isinstance(focus, _TEXT_BOXES) or not self.card.card.isAncestorOf(focus):
            return
        if QApplication.activePopupWidget() is None and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            scene.setFocus(Qt.FocusReason.OtherFocusReason)

    # ---- a stroke
    def _down(self, event, *, mouse, eraser, first=None):
        """``first``: the reading a WinTab driver gave for this mouse press."""
        card, scene = self.card, self.scene()
        _track, clip = card.target()
        layer, space = card.stored_layer(), self._space()
        if clip is None or layer is None or space is None or not card.usable():
            return True
        if not ps.available():
            card.say('缺少动效内核，画不了；请安装完整版本')
            return True
        source_ms = card.source_ms()
        shown = cp.drawing_at(layer, source_ms)
        framed, media = layer['doc']['sheet'] is not None, None
        if self.tool == 'clone' and not eraser:
            copies = self.clone.style(space.layer(event.position().x(), event.position().y()))
            if copies is None:
                return True
            style, media = card.pen.stamp(source_ms, copies[0], constant=framed), copies[1]
        else:
            style = card.pen.style(source_ms, eraser=eraser, constant=framed)
        in_place = (style.get('blend', 'normal') != 'normal' or not ordinary(scene, scene._selected_layer() or {})
                    or bool(style.get('preset')) and ps.smudges(style['preset']))       # it needs the colours under it
        line = bool(event.modifiers() & SHIFT)
        record = dict(filter='none', pressure='device') if line else card.pen.record(mouse)     # a line: one weight all along
        try:
            ps.strokes_at(layer, source_ms)             # a stroke on a drawing that cannot be read could not be kept
            self.stroke = Stroke(layer, source_ms, None if shown is None else shown['id'], clip.id, style, record, in_place, media)
        except Exception as error:                      # damaged strokes under an eraser, a brush the kernel refuses
            card.stroke_failed(error)
            return True
        wintab, first = first is not None, first or reading(event)
        self.pen = dict(mouse=mouse, wintab=wintab, eraser=eraser, line=line, start=first, last=first)
        self.timings = []
        if in_place:
            self.place.start(self.stroke)
        else:
            self.show.put(self.stroke)
        self.show_cursor(eraser)
        self.buffer.begin()
        self.buffer.put(first)
        self.buffer.flush()                             # a dot shows where the pen came down, now
        if self.tools is not None and (line or not self.tools.coach.isHidden()):
            self.tools.refresh()
        return True

    def _draw(self, readings):
        """One display frame: everything that came in since the last one."""
        stroke, pen = self.stroke, self.pen
        space = self._space() if stroke is not None else None
        if space is None:
            return
        started = perf_counter()
        pen['last'] = readings[-1]
        if pen['line']:
            box = self._line(stroke, pen, space)
        else:
            felt, eraser = self.card.pen.felt, pen['eraser']
            box = stroke.add([(*space.layer(item.x, item.y), felt(item.pressure, eraser), item.tilt_x, item.tilt_y, item.rotation, item.time)
                              for item in readings])
        if box is not None:
            if stroke.in_place:
                self.place.show()
            else:
                self.show.show_box(box)
        if self.tool == 'clone':
            self.clone.hover(QPointF(pen['last'].x, pen['last'].y))
        took = (perf_counter() - started) * 1000
        self.timings.append(took)
        if pen['line'] and took > HEAVY_MS:
            self.buffer.rest(took)

    def _line(self, stroke, pen, space):
        """The straight line from where the pen came down to where it is, drawn anew."""
        start, end, before = pen['start'], pen['last'], stroke.box
        stroke.begin()
        stroke.box = None
        (x0, y0), (x1, y1) = space.layer(start.x, start.y), space.layer(end.x, end.y)
        long = max(60., end.time - start.time)
        weight = self.card.pen.felt(.5 if pen['mouse'] else max(.3, start.pressure, end.pressure), pen['eraser'])
        count = LINE_POINTS if math.hypot(x1 - x0, y1 - y0) > 1 else 1
        box = stroke.add([(x0 + (x1 - x0) * at, y0 + (y1 - y0) * at, weight, 0., 0., 0., long * at)
                          for at in (number / max(1, count - 1) for number in range(count))])
        return box if before is None else before if box is None else box.united(before)

    def finish_stroke(self):
        """The pen is lifted, or has to be: the stroke becomes one undo step. True when there was one."""
        if self.stroke is None:
            return False
        self.buffer.flush()
        started = perf_counter()
        stroke, pen, done, kept = self.stroke, self.pen, None, False
        try:
            box, done = stroke.finish()
            if box is not None and not stroke.in_place:
                self.show.show_box(box)
        except Exception as error:
            self.card.stroke_failed(error)
        self.stroke = self.pen = None
        if self.tool == 'clone':
            self.clone.changed.emit()
        if done is not None:
            kept = self.card.keep_stroke(stroke, done)
        if stroke.in_place:
            self.place.stop()
            if not kept:
                self.changed()
        elif kept:
            self.show.lifted(stroke, self.card.shown_after)
        else:
            self.show.drop([stroke])
        self.commit_ms = (perf_counter() - started) * 1000
        if kept and not pen['eraser']:
            self.learned = True, self.learned[1], self.learned[2] or pen['line']
        self.show_cursor()
        if self.tools is not None:
            self.tools.refresh()
        return True

    # ---- choosing strokes
    def _visible(self):
        """[(stroke, its points in layer pixels)] of the drawing shown, top one first."""
        import numpy as np
        layer, ms = self.card.stored_layer(), self.card.source_ms()
        if layer is None:
            return []
        doc, fresh = layer['doc'], {}
        for stroke in self.card.strokes_here():
            if cp.stroke_part(stroke, ms, doc['fps'], doc['trims'].get(stroke['id'])) is None:
                continue
            known = self._points.get(stroke['id'])
            if known is None or known[0] is not stroke:
                known = stroke, np.asarray(stroke['samples'], dtype=np.float64)[:, :2] / 64.
            fresh[stroke['id']] = known
        self._points = fresh
        return list(reversed(fresh.values()))

    def stroke_at(self, spot):
        """Id of the topmost stroke within reach of a widget point, or None."""
        import numpy as np
        space = self._space()
        if space is None:
            return None
        here, slack = np.asarray(space.layer(spot.x(), spot.y())), REACH / space.scale()
        for stroke, points in self._visible():
            start, along = points[:-1], np.diff(points, axis=0)
            if len(start):
                at = np.clip(((here - start) * along).sum(axis=1) / np.maximum(1e-9, (along ** 2).sum(axis=1)), 0., 1.)
                near = float(np.hypot(*(start + along * at[:, None] - here).T).min())
            else:
                near = float(np.hypot(*(points[0] - here)))
            if near <= stroke['size'] / 2 + slack:
                return stroke['id']
        return None

    def strokes_in(self, start, end):
        """Ids of the strokes with a point inside the widget rectangle."""
        space = self._space()
        if space is None:
            return set()
        area, found = space.inverse.map(QPolygonF(QRectF(start, end).normalized())), set()
        for stroke, points in self._visible():
            step = max(1, len(points) // 400)
            if any(area.containsPoint(QPointF(x, y), Qt.FillRule.OddEvenFill) for x, y in (*points[::step], points[-1])):
                found.add(stroke['id'])
        return found

    def _end_band(self, add):
        (start, end), self.band = self.band, None
        self.scene().releaseMouse()
        if (end - start).manhattanLength() < 5:
            hit = self.stroke_at(end)
            found = {hit} if hit is not None else set()
            chosen = self.card.chosen ^ found if add else found
        else:
            found = self.strokes_in(start, end)
            chosen = self.card.chosen | found if add else found
        self.card.choose_strokes(chosen)
        self.changed()

    def choose_all(self):
        self.card.choose_strokes({stroke['id'] for stroke, _points in self._visible()})
        self.changed()

    # ---- the colour under the pointer
    def colour_at(self, spot):
        """``#rrggbb`` as seen on the picture there, or None."""
        scene = self.scene()
        frames = getattr(scene, '_rendered_frames', None)
        picture, seen = frames[0] if frames else QImage(), QColor(0, 0, 0, 0)
        if not picture.isNull():
            column = int(spot.x() * picture.width() / max(1, scene.width()))
            line = int(spot.y() * picture.height() / max(1, scene.height()))
            seen = picture.pixelColor(min(picture.width() - 1, max(0, column)), min(picture.height() - 1, max(0, line)))
        if seen.alphaF() > .98 and getattr(scene, '_paused', True):
            return seen.name()
        under = self._film_colour(spot)
        return under if under is not None else None if seen.alpha() == 0 else seen.name()

    def _film_colour(self, spot):
        """From the player's own picture, for places the composed picture leaves to it."""
        scene, video = self.scene(), getattr(self.page, 'video', None)
        controller = getattr(video, 'controller', None)
        take = getattr(controller, 'screenshot_to_file', None)
        if not getattr(controller, 'running', False) or not callable(take):
            return None
        handle, path = tempfile.mkstemp(suffix='.png', prefix='2b-pick-')
        os.close(handle)
        try:
            take(path, mode='window')
            image = QImage(path)
            if image.isNull():
                return None
            place = scene.mapTo(video, spot.toPoint())
            column, line = round(place.x() * image.width() / max(1, video.width())), round(place.y() * image.height() / max(1, video.height()))
            return image.pixelColor(min(image.width() - 1, max(0, column)), min(image.height() - 1, max(0, line))).name()
        except (RuntimeError, OSError):
            return None
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    # ---- keys
    def _does(self, event):
        """What a key does here, or None when it is not this editor's."""
        key, modifiers = event.key(), event.modifiers()
        control, shift = bool(modifiers & CONTROL), bool(modifiers & SHIFT)
        if modifiers & (ALT | META):
            return None
        if self.busy:
            if key == Qt.Key.Key_Escape or control and key == Qt.Key.Key_Z and not shift:
                return self.take_back
            return (lambda: None) if control and key in (Qt.Key.Key_Y, Qt.Key.Key_Z) else None
        if control:
            return self.choose_all if key == Qt.Key.Key_A and self.tool == 'paint_select' else None
        if key in KEYS and not shift:
            return lambda: self.set_tool(KEYS[key])
        if key in (Qt.Key.Key_BracketLeft, Qt.Key.Key_BracketRight) and self.tool in PAINTS:
            return lambda: self.step_size(-1 if key == Qt.Key.Key_BracketLeft else 1)
        if key in (Qt.Key.Key_Comma, Qt.Key.Key_Period) and not shift and self.card.frame_by_frame():
            return lambda: self.card.flip(-1 if key == Qt.Key.Key_Comma else 1)
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.card.chosen:
            return self.card.delete_strokes
        if key == Qt.Key.Key_Escape:
            return self._let_go if self.tool == 'paint_select' and self.card.chosen else self.stop
        return None

    def _let_go(self):
        self.card.choose_strokes(())
        self.changed()

    def claims_key(self, event):
        return self._does(event) is not None

    def key(self, event):
        does = self._does(event)
        if does is None:
            return False
        does()
        return True

    def step_size(self, direction):
        self.card.set_size(self.card.pen.stepped(direction, self.hand), self.hand)
        self.learned = self.learned[0], True, self.learned[2]
        self.show_cursor()
        if self.tools is not None:
            self.tools.refresh()

    def take_back(self):
        """Ctrl+Z or Esc with the pen down: the stroke is kept as a step and that step undone (Ctrl+Y brings it back)."""
        stack = self.page.undo_stack
        before = stack.index()
        self.finish_stroke()
        if stack.index() > before:
            stack.undo()

    # ---- the marks on the picture
    def paint(self, painter, local, matrix):
        layer = self.card.stored_layer()
        if layer is None:
            return
        space = Space(local, matrix, layer['doc']['size'])
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        skin = self.onion_image(layer, space.scale())
        if skin is not None:
            painter.save()
            painter.setTransform(space.transform)
            painter.drawImage(QRectF(0, 0, *layer['doc']['size']), skin)
            painter.restore()
        if self.tool == 'paint_select':
            self._paint_chosen(painter, space)
        if self.band is not None:
            fill = QColor(SEL)
            fill.setAlpha(36)
            painter.setPen(QPen(SEL, 1.2, Qt.PenStyle.DashLine))
            painter.setBrush(fill)
            painter.drawRect(QRectF(*self.band).normalized())

    def onion_image(self, layer, scale=1.):
        """The neighbouring drawings with the shown one cut out of them, as if they lay under it; or None."""
        onion = self.card.onion
        if not onion['on'] or layer['doc']['sheet'] is None or not ps.available():
            return None
        shrink, ms = min(1., scale * 1.25), self.card.source_ms()
        size = tuple(max(1, round(side * shrink)) for side in layer['doc']['size'])
        key = cp.moment(layer, ms), size, tuple(sorted(onion.items()))
        if self._skin is not None and self._skin[0] is layer and self._skin[1] == key:
            return self._skin[2]
        image = None
        try:
            buffer = ps.onion_picture(layer, ms, *size, before=onion['before'], after=onion['after'], opacity=onion['opacity'])
            if buffer is not None:
                image = QImage(buffer, *size, size[0] * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
                blank = QImage(*size, QImage.Format.Format_ARGB32)
                blank.fill(Qt.GlobalColor.transparent)
                cut = QPainter(image)
                cut.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
                cut.drawImage(0, 0, content_layer.layer_picture(blank, {cp.KEY: layer}, ms))
                cut.end()
        except Exception as error:          # strokes gone: the card says so; the picture goes on without skins
            content_layer._warn('onion', error)
            image = None
        self._skin = layer, key, image
        return image

    def _paint_chosen(self, painter, space):
        chosen = self.card.chosen
        for stroke, points in self._visible() if chosen else ():
            if stroke['id'] not in chosen:
                continue
            step = max(1, len(points) // 800)
            line = QPolygonF([space.point(x, y) for x, y in (*points[::step], points[-1])])
            edge = stroke['size'] / 2 * space.scale() + 4
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for colour, width in ((DARK, 3.4), (SEL, 1.6)):
                painter.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPolyline(line)
            pen = QPen(SEL, 1.2)
            pen.setDashPattern([4., 3.])
            painter.setPen(pen)
            painter.drawRoundedRect(line.boundingRect().adjusted(-edge, -edge, edge, edge), 5, 5)
