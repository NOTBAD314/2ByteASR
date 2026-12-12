"""Typing on the picture: the canvas side of the 「文字」 card (2026-12-11, motion workbench M2).

Two tools, 图层 (the compositor's transform box) and 文字. With 文字 on, the selected title is edited where it
stands: the compositor paints this editor in place of the transform box and hands it the mouse, the keys and
the input method (``scene.text_editor``; the contract of the 形状 pen, ``shape_pen_editor``). Where the
characters are comes from the kernel's ``layout_text`` (``text_layout_map``) through the layer's transform, so
caret and selection sit right on a turned, scaled or curved title. What is typed goes through the card, which
owns the document, the preview and the undo steps.

* a click puts the caret, a drag or Shift chooses characters, a double click a word, a third click the line;
* arrows, Home / End (Ctrl: by word, to the ends), Ctrl+A / C / X / V, Enter a new line, Esc done; an input
  method's unfinished letters show in the title itself, underlined, with the candidate window beside the caret;
* the two white side handles set the width lines wrap at; a double click on one takes the width away again;
* in vertical text (M4) the handles are at the top and the bottom, Up and Down go along the column, Left and
  Right to the next and the previous one, and the candidate window stands beside the column;
* on a path the yellow dot moves the start of the text along it.
A click beside the title ends the edit. While it is on, every key that writes belongs to the title and not to
the app's shortcuts; other combinations (Ctrl+Z, Ctrl+S, F keys) first make an undo step of what was typed.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetricsF, QGuiApplication, QInputMethodEvent, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QApplication

from ..playback import text_fonts
from ..timeline import content_shapes as cs
from ..timeline import content_text as ct
from .shape_canvas_geometry import Space, qpath
from .shape_canvas_tools import DARK, EDGE, PILL, SEL, TEXT, WHITE, YELLOW, CanvasTools, CoachBubble, HintBar, ToolColumn, ui_font
from .text_editing import after, before, to_points, to_units, word_at
from .text_layout_map import framed, unframed

BLINK_MS = 530
REACH = 9.                          # screen pixels round a handle or the dot
SLACK = 14.                         # screen pixels beside the title that still belong to it
HINTS = {
    'type': '直接打字 · 选中几个字可以单独改样式 · 拖左右白块换行 · Esc 完成',
    'path': '直接打字 · 拖黄点改文字的起点 · Esc 完成',
    'width': '拖动改一行多宽 · 双击白块恢复不限宽',
    'type_columns': '直接打字 · 选中几个字可以单独改样式 · 拖上下白块换列 · Esc 完成',
    'width_columns': '拖动改一列多高 · 双击白块恢复不限高',
    'start': '沿着路径拖，改文字从哪里开始',
}
_COMMANDS = (Qt.Key.Key_A, Qt.Key.Key_C, Qt.Key.Key_X, Qt.Key.Key_V, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home,
             Qt.Key.Key_End, Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_Insert)
_LONE = (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock)
_OWN = (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_Tab,
        Qt.Key.Key_Backtab, Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End,
        Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Space)
CONTROL, SHIFT, ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.AltModifier


class TextToolColumn(ToolColumn):
    """图层 and 文字."""
    SLOT = 11
    ENTRIES = (('layer', '图层', '', '图层：拖动、缩放、旋转整个图层'), None,
               ('text', '文字', '', '文字：直接在画面上打字，选中几个字可以单独改样式（双击文字也行）'))

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('textToolColumn')


class TextHintBar(HintBar):
    SLOT = 12

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('textHintBar')


class TextTools(CanvasTools):
    """The column and the hint of a text layer (their own player overlays: a shape layer's may still be leaving)."""
    COLUMN, HINT, COACH = TextToolColumn, TextHintBar, CoachBubble

    def _follow_coach(self):            # typing needs no lesson
        pass


class TextCanvasEditor(QObject):
    """The pointer, the keys and the input method of the title being edited; ``card`` is the page's ``TextCard``."""

    drawing = False                     # the shape pen's: no path being drawn, no 撤一个点 bar

    def __init__(self, card):
        super().__init__(card)
        self.card, self.page = card, card.page
        self.active = False             # the 文字 tool is on: the title is being edited
        self.clip_id = None
        self.lean = False               # the caret stands at the end of a wrapped line, not at the start of the next
        self.goal = None                # the x up and down keep to
        self.drag = None
        self.over = None                # 'width' | 'start' | 'text' | None under the pointer
        self.lit = True                 # the caret's blink
        self.version = 0
        self.stamp = None
        self._doubled = (0., QPointF())
        self.blink = QTimer(self, interval=BLINK_MS)
        self.blink.timeout.connect(self._blink)
        self.tools = None
        scene = self.scene()
        if scene is not None:
            scene.text_editor = self
            scene.installEventFilter(self)
            self.tools = TextTools(self, scene)
        told = getattr(getattr(self.page, 'video', None), 'playback_state_changed', None)
        if told is not None:
            told.connect(lambda paused: None if paused else self.stop())

    # ---- the compositor's side
    def scene(self):
        return getattr(self.page, 'video_compositor', None)

    @property
    def editing(self):
        return self.active

    @property
    def tool(self):
        return 'text' if self.active else 'layer'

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
        return self.version, self.lit, self._stamp()

    def _stamp(self):
        card = self.card
        return id(card.seen_layer()), card.source_ms(), card.anchor, card.caret, card.preedit

    def hint(self):
        layer = self.card.layer()
        columns = '_columns' if layer is not None and ct.is_vertical(layer) else ''
        if self.drag is not None and self.drag['kind'] in HINTS:
            return HINTS.get(self.drag['kind'] + columns, HINTS[self.drag['kind']])
        return HINTS['type_columns' if columns else 'path' if layer is not None and layer['doc']['path'] is not None else 'type']

    def changed(self):
        self.version += 1
        scene = self.scene()
        if scene is not None:
            getattr(scene, '_redraw_now', scene.update)()
        if self.tools is not None:
            self.tools.refresh()

    def follow_selection(self):
        """The card typed, or chose other characters: the caret is there at once, and steady while it moves."""
        self.lean = False
        if self.active:
            self.lit = True
            self.blink.start()
            self.changed()
            QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImQueryInput)

    def _blink(self):
        scene = self.scene()
        low, high = self.card.selection()
        if low != high or scene is None or not scene.hasFocus() or not getattr(scene, '_paused', True):
            if not self.lit:
                self.lit = True
                self.changed()
            return
        self.lit = not self.lit
        getattr(scene, '_redraw_now', scene.update)()

    def eventFilter(self, watched, event):
        if self.active and watched is self.scene() and event.type() == QEvent.Type.FocusOut:
            self.card.set_preedit('', 0)
            if event.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
                self.card.flush()
        return False

    # ---- on and off
    def set_tool(self, name):
        if name == 'text':
            return self.start()
        self.stop()
        return True

    def start(self, select_all=False, at=None):
        """Edit the selected title; ``at`` (a widget point): the caret there."""
        card, scene = self.card, self.scene()
        _track, clip = card.target()
        if scene is None or clip is None or not card.usable() or self.blocked():
            return False
        button = getattr(self.page, 'object_mask_button', None)
        if button is not None and not getattr(self, '_watching_masks', False):
            button.toggled.connect(lambda on: on and self.stop())
            self._watching_masks = True
        self.drag, self.goal = None, None
        self.active, self.clip_id = True, clip.id
        scene.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, True)
        scene.setFocus(Qt.FocusReason.OtherFocusReason)
        scene.setCursor(Qt.CursorShape.IBeamCursor)
        length = len(card.layer()['doc']['text'])
        card.editing_changed()
        if at is not None:
            hit = self._hit(at)
            if hit is not None:
                self._go(*hit)
        elif select_all:
            card.select(0, length)
        self.follow_selection()
        if self.tools is not None:
            self.tools.follow()
        return True

    def stop(self):
        if not self.active:
            return
        scene = self.scene()
        if self.card.preedit[0]:
            QGuiApplication.inputMethod().commit()
        self.card.set_preedit('', 0)
        self._end_drag()
        self.card.flush()
        self.active, self.clip_id, self.over = False, None, None
        self.blink.stop()
        if scene is not None:
            scene.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, False)
            scene.unsetCursor()
            QGuiApplication.inputMethod().update(Qt.InputMethodQuery.ImQueryInput)
        self.changed()
        if self.page.project is not None:
            self.card.editing_changed()
        if self.tools is not None:
            self.tools.follow()

    def _end_drag(self):
        drag, self.drag = self.drag, None
        scene = self.scene()
        if drag is not None and scene is not None:
            scene.releaseMouse()

    def sync(self):
        """The card shows another clip or another value (called from its ``refresh``)."""
        if not self.active:
            return
        _track, clip = self.card.target()
        if clip is None or clip.id != self.clip_id or not self.card.usable():
            self.stop()
        elif self._stamp() != self.stamp:
            self.changed()

    def offer(self, event):
        """A double click with the ordinary box: on the words of a title, edit them there."""
        if event.button() != Qt.MouseButton.LeftButton or self.active or self.blocked():
            return False
        scene, card = self.scene(), self.card
        spot = event.position()
        _track, clip = card.target()
        rows = [row for row in reversed(getattr(scene, '_layers', ())) if not row.get('track_locked')]
        rows.sort(key=lambda row: clip is None or str(row.get('clip_id')) != clip.id)      # the selected one first
        for row in rows:
            track, other = card._find(str(row.get('clip_id')))
            if other is None or not ct.has_text(other.effects or {}):
                continue
            if clip is None or other.id != clip.id:
                if not self._on_words(row, other, spot):
                    continue
                self.page._video_clip_selected(track.id, other.id)
            elif not self._on_text(spot):
                continue
            return self.start(at=spot)
        return False

    def _on_words(self, row, clip, spot):
        """Whether ``spot`` is on the words of a title that is not the selected one."""
        from ..playback import content_layer
        from ..timeline.clip_time_mapper import project_to_source
        from .text_layout_map import LayoutMap
        layer, kernel = ct.layer_of(clip.effects), content_layer.module('layout_text')
        if layer is None or kernel is None or not text_fonts.ready(layer):
            return False
        ms = project_to_source(clip, int(self.page.timeline.playhead_ms))
        try:
            placed = LayoutMap(kernel.layout_text(self.card._described(layer, int(clip.source_in_ms if ms is None else ms))), layer)
        except Exception as error:
            content_layer._warn('layout_text', error)
            return False
        geometry = self.scene()._layer_geometry(row, float(row.get('source_w') or 0.), float(row.get('source_h') or 0.))
        return placed.contains(*Space(*geometry, layer['doc']['size']).layer(spot.x(), spot.y()))

    # ---- places
    def _space(self):
        scene, layer = self.scene(), self.card.layer()
        found = scene.crop_space() if scene is not None and layer is not None else None
        return Space(*found, layer['doc']['size']) if found is not None else None

    def _places(self):
        """(space, map) of this moment, or None."""
        space, placed = self._space(), self.card.map()
        return None if space is None or placed is None else (space, placed)

    def _hit(self, spot):
        found = self._places()
        return None if found is None else found[1].hit(*found[0].layer(spot.x(), spot.y()))

    def _on_text(self, spot):
        found = self._places()
        if found is None:
            return False
        space, placed = found
        return placed.contains(*space.layer(spot.x(), spot.y()), SLACK / max(1e-6, space.scale()))

    def handles(self):
        """Screen points of the side handles, left and right (of columns: upper and lower); none on a path."""
        found = self._places()
        if found is None or found[1].track is not None:
            return ()
        space, placed = found
        x, y, width, height = placed.box()
        if placed.columns:
            return space.point(x + width / 2, y), space.point(x + width / 2, y + height)
        return space.point(x, y + height / 2), space.point(x + width, y + height / 2)

    def start_dot(self):
        """Screen point of the yellow dot: where the line of type starts on its path."""
        found = self._places()
        if found is None or found[1].track is None or not found[1].lines:
            return None
        x, y, _angle = found[1].track.at(found[1].lines[0]['x'])
        return found[0].point(x, y)

    def _under(self, spot):
        """('start', None) | ('width', side) | ('text', None) | (None, None)."""
        near = lambda point, reach: math.hypot(point.x() - spot.x(), point.y() - spot.y()) <= reach
        dot = self.start_dot()
        if dot is not None and near(dot, REACH + 2):
            return 'start', None
        for side, point in zip((-1, 1), self.handles()):
            if near(point, REACH + 3):
                return 'width', side
        return ('text', None) if self._on_text(spot) else (None, None)

    # ---- the pointer
    def press(self, event):
        scene = self.scene()
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        if self.card.preedit[0]:
            QGuiApplication.inputMethod().commit()
        scene.setFocus(Qt.FocusReason.MouseFocusReason)
        spot = event.position()
        kind, side = self._under(spot)
        if kind is None:
            self.stop()
            return True
        card = self.card
        if kind == 'width':
            card.flush()
            placed, layer = card.map(), card.layer()
            self.drag = dict(kind='width', side=side, layer=layer, box=placed.box(), moved=False)
        elif kind == 'start':
            card.flush()
            placed = card.map()
            self.drag = dict(kind='start', distance=self._along(spot), value=card.value('path.offset'), moved=False, length=placed.track.length,
                             closed=placed.track.closed)
        else:
            position, lean = self._hit(spot)
            since, where = self._doubled
            if time.monotonic() - since < QApplication.doubleClickInterval() / 1000 and (where - spot).manhattanLength() < 6:
                first, last, _lean = card.map().line_ends(position, lean)       # the third click: the line
                card.select(first, last)
                return True
            self.drag = dict(kind='text', moved=False)
            self._go(position, lean, keep=bool(event.modifiers() & SHIFT))
        scene.grabMouse()
        self.changed()
        return True

    def _along(self, spot):
        space, placed = self._places()
        return placed.track.nearest(*space.layer(spot.x(), spot.y()))[0]

    def move(self, event):
        spot, scene = event.position(), self.scene()
        if self.drag is None:
            kind, _side = self._under(spot)
            if kind != self.over:
                self.over = kind
                upright = ct.is_vertical(self.card.layer())
                scene.setCursor({'width': Qt.CursorShape.SizeVerCursor if upright else Qt.CursorShape.SizeHorCursor, 'start': Qt.CursorShape.PointingHandCursor,
                                 'text': Qt.CursorShape.IBeamCursor}.get(kind, Qt.CursorShape.ArrowCursor))
                self.changed()
            return True
        drag = self.drag
        drag['moved'] = True
        if drag['kind'] == 'text':
            hit = self._hit(spot)
            if hit is not None:
                self._go(*hit, keep=True)
        elif drag['kind'] == 'width':
            space = self._space()
            if space is None:
                return True
            layer = drag['layer']
            columns = ct.is_vertical(layer)
            near, long = drag['box'][1::2] if columns else drag['box'][::2]
            at = space.layer(spot.x(), spot.y())[1 if columns else 0]
            wide = max(layer['doc']['style']['size'] * .5, near + long - at if drag['side'] < 0 else at - near)
            frame = framed(layer['doc']['frame'], drag['box'], round(wide, 1), layer['doc']['para']['align'], drag['side'], columns)
            drag['made'] = self.card._with(layer, 'frame', frame)
            self.card.write_layer(drag['made'], '文字框', preview=True)
            self.card._show_style()
        elif self._places() is not None:
            step = self._along(spot) - drag['distance']
            if drag['closed']:                              # the short way round
                step = (step + drag['length'] / 2) % drag['length'] - drag['length'] / 2
                drag['value'], drag['distance'] = drag['value'] + step, drag['distance'] + step
                step = 0.
            self.card.changed('path.offset', round(drag['value'] + step, 1), True)
        return True

    def release(self, event):
        drag, self.drag = self.drag, None
        if drag is None:
            return True
        self.scene().releaseMouse()
        if drag['moved'] and drag['kind'] == 'width':
            self.card.write_layer(drag['made'], '文字框')
        elif drag['moved'] and drag['kind'] == 'start':
            self.card.changed('path.offset', None, False)
        elif not drag['moved'] and drag['kind'] != 'text':      # only clicked: the end of the words is under the handle
            hit = self._hit(event.position())
            if hit is not None:
                self._go(*hit)
        self.changed()
        return True

    def double_click(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return True
        self._end_drag()
        spot = event.position()
        kind, _side = self._under(spot)
        if kind == 'width':
            placed = self.card.map()
            self.card._edited(lambda layer: self.card._with(layer, 'frame', unframed(layer['doc']['frame'], placed.box(), layer['doc']['para']['align'],
                                                                                     placed.columns))
                              if layer['doc']['frame']['h' if placed.columns else 'w'] is not None else layer, '文字框')
        elif kind == 'text':
            text = self.card.layer()['doc']['text']
            self._doubled = time.monotonic(), QPointF(spot)
            self.card.select(*word_at(text, min(self._hit(spot)[0], max(0, len(text) - 1))))
        return True

    # ---- the keys
    def claims_key(self, event):
        key, modifiers = event.key(), event.modifiers()
        if key in _LONE:
            return False
        typed = event.text()
        if modifiers & CONTROL and modifiers & ALT and typed and typed.isprintable():
            return True                                     # AltGr: a letter
        if modifiers & (ALT | Qt.KeyboardModifier.MetaModifier):
            mine = False
        elif modifiers & CONTROL:
            mine = key in _COMMANDS or key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self._columns()
        else:
            mine = key in _OWN or bool(typed and typed.isprintable()) or Qt.Key.Key_Space <= key < Qt.Key.Key_Escape
        if not mine:
            self.card.flush()                               # Ctrl+Z, Ctrl+S, F5 …: what was typed is part of it
        return mine

    def key(self, event):
        key, modifiers, card = event.key(), event.modifiers(), self.card
        if key in _LONE or not self.active:
            return False
        shift, control = bool(modifiers & SHIFT), bool(modifiers & CONTROL) and not modifiers & ALT
        layer = card.layer()
        if layer is None:
            return False
        text, (low, high), caret = layer['doc']['text'], card.selection(), card.caret
        if self._columns():             # the arrows as they point: down the column, and on to the next one at the left
            key = {Qt.Key.Key_Up: Qt.Key.Key_Left, Qt.Key.Key_Down: Qt.Key.Key_Right, Qt.Key.Key_Left: Qt.Key.Key_Down,
                   Qt.Key.Key_Right: Qt.Key.Key_Up}.get(key, key)
        vertical = key in (Qt.Key.Key_Up, Qt.Key.Key_Down)
        if not vertical:
            self.goal = None
        if key == Qt.Key.Key_Escape:
            self.stop()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            card.type_text('\n')
        elif key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            if control and key == Qt.Key.Key_Delete and shift:
                return True
            if low == high:
                kind = 'Word' if control else 'Grapheme'
                low, high = (before(text, caret, kind), caret) if key == Qt.Key.Key_Backspace else (caret, after(text, caret, kind))
            if low != high:
                card.type_text('', until=(low, high))
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            back = key == Qt.Key.Key_Left
            if low != high and not shift:
                self._go(low if back else high)
            else:
                self._go((before if back else after)(text, caret, 'Word' if control else 'Grapheme'), keep=shift)
        elif vertical:
            placed = card.map()
            if placed is not None:
                position, lean, goal = placed.vertical(caret, -1 if key == Qt.Key.Key_Up else 1, self.goal, self.lean)
                self._go(position, lean, keep=shift)
                self.goal = goal
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            placed = card.map()
            first, last, lean = placed.line_ends(caret, self.lean) if placed is not None and not control else (0, len(text), False)
            self._go(*((first, False) if key == Qt.Key.Key_Home else (last, lean)), keep=shift)
        elif control and key == Qt.Key.Key_A:
            card.select(0, len(text))
        elif control and key in (Qt.Key.Key_C, Qt.Key.Key_X, Qt.Key.Key_Insert):
            if low != high:
                QGuiApplication.clipboard().setText(text[low:high])
                if key == Qt.Key.Key_X:
                    card.type_text('')
        elif (control and key == Qt.Key.Key_V) or (shift and key == Qt.Key.Key_Insert):
            words = QGuiApplication.clipboard().text()
            if words:
                card.type_text(words.replace('\r\n', '\n').replace('\r', '\n'))
        elif not control and event.text() and event.text().isprintable():
            card.type_text(event.text())
        return True

    def _columns(self):
        layer = self.card.layer()
        return layer is not None and ct.is_vertical(layer)

    def _go(self, position, lean=False, keep=False):
        card = self.card
        card.select(card.anchor if keep else position, position)
        self.lean = lean
        self.lit = True
        self.changed()

    # ---- the input method
    def input_method(self, event: QInputMethodEvent):
        if not self.active:
            return False
        card, words = self.card, event.commitString()
        if words or event.replacementLength():
            card.set_preedit('', 0)
            low, high = card.selection()
            if event.replacementLength():
                text = card.layer()['doc']['text']
                at = to_units(text, low) + event.replacementStart()
                low, high = to_points(text, max(0, at)), to_points(text, max(0, at + event.replacementLength()))
            card.type_text(words.replace('\r\n', '\n').replace('\r', '\n'), until=(low, high))
        unfinished = event.preeditString()
        caret = len(unfinished)
        for mark in event.attributes():
            if mark.type == QInputMethodEvent.AttributeType.Cursor:
                caret = to_points(unfinished, mark.start)
        card.set_preedit(unfinished, caret)
        event.accept()
        return True

    def input_query(self, query):
        """What the input method asks; None: nothing of ours."""
        ask = Qt.InputMethodQuery
        if query == ask.ImEnabled:
            return self.active
        if not self.active:
            return None
        layer = self.card.layer()
        text, (low, high) = layer['doc']['text'] if layer else '', self.card.selection()
        if query in (ask.ImCursorRectangle, ask.ImAnchorRectangle):
            line = self._caret_line()
            if line is not None and self._columns():        # the list goes below this: beside the column, level with the caret
                beside = line[0] if line[0].x() > line[1].x() else line[1]
                return QRectF(beside.x() + 8, beside.y() - 2, 1, 2).toAlignedRect()
            return QRectF(*line).normalized().adjusted(0, 0, 1, 0).toAlignedRect() if line is not None else None
        if query == ask.ImCursorPosition:
            return to_units(text, self.card.caret)
        if query == ask.ImAnchorPosition:
            return to_units(text, self.card.anchor)
        if query == ask.ImSurroundingText:
            return text
        if query == ask.ImCurrentSelection:
            return text[low:high]
        if query == ask.ImHints:
            return int(Qt.InputMethodHint.ImhMultiLine.value)
        return None

    # ---- the look
    def _caret_line(self):
        found = self._places()
        if found is None:
            return None
        space, placed = found
        (words, inside), at, lean = self.card.preedit, self.card.caret, self.lean
        if words:
            at, lean = self.card.selection()[0] + inside, False
        top, foot = placed.caret(at, lean)
        return space.point(*top), space.point(*foot)

    def paint(self, painter, _local, _matrix):
        self.stamp = self._stamp()
        found = self._places()
        if found is None:
            return
        space, placed = found
        card = self.card
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if placed.track is None:
            x, y, width, height = placed.box()
            frame = QPolygonF([space.point(*point) for point in ((x, y), (x + width, y), (x + width, y + height), (x, y + height))])
            painter.setPen(QPen(SEL, 1.6))
            painter.drawPolygon(frame)
        else:
            painter.setPen(QPen(SEL, 1.4, Qt.PenStyle.DashLine))
            painter.drawPath(space.transform.map(qpath(cs.source_to_path(card.layer()['doc']['path']['source']))))
        low, high = card.selection()
        unfinished = card.preedit[0]
        if low != high and not unfinished:
            tint = QColor(SEL)
            tint.setAlpha(105)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            lowest, beside = None, None
            for corners in placed.boxes(low, high):
                shape = QPolygonF([space.point(*point) for point in corners])
                painter.drawPolygon(shape)
                foot = max(shape, key=lambda point: point.y())
                if lowest is None or foot.y() > lowest.y():
                    lowest = QPointF(shape.boundingRect().center().x(), foot.y())
                side = max(shape, key=lambda point: point.x())
                if beside is None or side.x() > beside.x():
                    beside = QPointF(side.x(), shape.boundingRect().center().y())
            if lowest is not None and card.chosen_words():
                self._tell_choice(painter, beside if placed.columns else lowest, placed.columns)
        if unfinished:
            painter.setPen(QPen(WHITE, 1.6))
            for corners in placed.boxes(low, low + len(unfinished)):
                painter.drawLine(space.point(*corners[3]), space.point(*corners[2]))
        line = self._caret_line() if (low == high or unfinished) and self.lit else None
        if line is not None:
            for colour, width in ((QColor(20, 18, 16, 150), 4.2), (WHITE, 2.2)):
                painter.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(*line)
        self._paint_handles(painter, space)
        painter.restore()

    def _tell_choice(self, painter, under, columns=False):
        """「改：「爬山」」 below the chosen characters; of columns at their right, the next characters are below."""
        words = self.card.scope.text()
        font = ui_font(12, True)
        width = QFontMetricsF(font).horizontalAdvance(words) + 20
        scene = self.scene()
        left, top = (under.x() + 9, under.y() - 12) if columns else (under.x() - width / 2, under.y() + 9)
        box = QRectF(min(max(4., left), scene.width() - width - 4), min(max(4., top) if columns else top, scene.height() - 28.), width, 24)
        painter.setPen(QPen(EDGE, 1))
        painter.setBrush(PILL)
        painter.drawRoundedRect(box, 12, 12)
        painter.setFont(font)
        painter.setPen(TEXT)
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, words)

    def _paint_handles(self, painter, space):
        turn = math.degrees(math.atan2(space.m[1], space.m[0])) if space.affine else 0.
        turn += 90. if self._columns() else 0.
        for point in self.handles():
            painter.save()
            painter.translate(point)
            painter.rotate(turn)
            painter.setPen(QPen(DARK, 1.2))
            painter.setBrush(WHITE)
            painter.drawRoundedRect(QRectF(-4, -11, 8, 22), 3.5, 3.5)
            painter.restore()
        dot = self.start_dot()
        if dot is not None:
            painter.setPen(QPen(DARK, 1.5))
            painter.setBrush(YELLOW)
            painter.drawEllipse(dot, 6.5, 6.5)


def new_text(page):
    """A new text layer at the playhead, ready to be typed into (the media pool's 新建 → 文字图层)."""
    panel = getattr(page, 'media_pool_panel', None)
    return panel._generate('text') if panel is not None else None
