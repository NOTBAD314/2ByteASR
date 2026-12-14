"""The drawing of the chosen shape on the 形状 card, its numbers written where they belong (2026-12-11).

The user chose draft 2, 「数字标在图上」 (``tmp/motion-m1-drafts/v2/draft-2.png``): width on a dimension line above,
height on one at the right, the corner radius beside its yellow dot, the centre under the cross, a star's values
around it. Every number is dragged or typed in place (``ValuePill``). The handles do what they look like: a
dragged one changes the size about the centre (the drawing keeps its scale until it is let go), the yellow dots
change the corner radius and the inner radius. A pen path shows its points; a click on one chooses it, as a click
on the picture does.

``ShapeDiagram`` only draws and asks: every change goes through the card (``write_source``, ``_geometry_changed``,
``pick_vertex``), a preview while something is dragged and one undo step when it is let go.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..i18n import bind_text
from ..timeline import content_shapes as cs
from . import shape_canvas_geometry as geo
from .mask_draft_kit import font_px
from .shape_card_parts import ON_SCRIM, VALUE, hold_box, mix, ramp_of, scrim, value_font
from .shape_card_widgets import IconButton, _FieldLabel, as_label, bare_spin_qss, look

HEIGHT = 196
YELLOW, DARK = QColor('#ffd25a'), QColor('#1d1b18')
REACH = 9.                          # a handle is taken within this many pixels
LEAST = 26.                         # a very thin shape is still drawn this thick


class ValuePill(QWidget):
    """``label value`` on the drawing; ``over``: on the shape itself, so dark in every theme. Two numbers
    (``960, 540``) share one pill."""

    def __init__(self, parent, label, spins, unit='', *, over=False):
        super().__init__(parent)
        self.spins, self.spin, self.unit, self.over, self.label = list(spins), spins[0], unit, over, ''
        self.places = {}
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(23 if over else 25)
        self.label_part = _FieldLabel(self)
        for spin in self.spins:
            spin.setParent(self)
            spin.setButtonSymbols(spin.ButtonSymbols.NoButtons)
            spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            spin.setFrame(False)
            spin.installEventFilter(self)
            spin.valueChanged.connect(lambda _value: self.fit())
            spin.lineEdit().textChanged.connect(lambda _text: self.fit())
        bind_text(self, as_label(label), property='labelText')
        self.refresh_theme_palette()
        self.fit()

    def setLabelText(self, text):
        self.label = text
        self.fit()
        self.update()

    def _words(self):
        return math.ceil(QFontMetricsF(font_px(self.font(), 12, True)).horizontalAdvance(self.label))

    def fit(self):
        """As wide as the words and the numbers shown now; the drawing puts it in its place again."""
        metrics = QFontMetricsF(value_font(self))
        x = 8+self._words()+6
        self.label_part.setGeometry(0, 0, x, self.height())
        for index, spin in enumerate(self.spins):
            width = math.ceil(metrics.horizontalAdvance(spin.lineEdit().text() or '0'))+4
            self.places[spin] = QRect(x, 0, width, self.height())
            hold_box(spin, self.places[spin])
            x += width
            if index < len(self.spins)-1:
                x += math.ceil(metrics.horizontalAdvance(','))+5
        if self.unit:
            x += math.ceil(metrics.horizontalAdvance(self.unit))
        if x+8 != self.width():
            self.setFixedWidth(x+8)
            parent = self.parentWidget()
            if isinstance(parent, ShapeDiagram):
                parent.place()
            self.update()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move) and watched in self.places and watched.geometry() != self.places[watched]:
            hold_box(watched, self.places[watched])
        return False

    def showEvent(self, event):
        self.fit()
        super().showEvent(event)

    def colours(self):
        return ON_SCRIM if self.over else look()

    def refresh_theme_palette(self):    # the theme manager calls this on a theme change
        for spin in self.spins:
            spin.setStyleSheet(bare_spin_qss(self.colours(), self.height(), size=VALUE))
        self.update()

    def paintEvent(self, event):
        c, ink = look(), self.colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.55)
        box = QRectF(self.rect())
        hot = self.underMouse() and self.isEnabled()
        painter.setPen(QPen(QColor(c.g), 1) if hot else Qt.NoPen)
        painter.setBrush(scrim() if self.over else QColor(mix(c.input, c.raised, .8)))
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5) if hot else box, 7, 7)
        painter.setPen(QColor(ink.mu))
        painter.setFont(font_px(self.font(), 12, True))
        painter.drawText(QRectF(8, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)
        painter.setFont(value_font(self))
        painter.setPen(QColor(ink.tx))
        for index, spin in enumerate(self.spins):
            after = QRectF(spin.geometry().right()-1, 0, 30, self.height())
            if index < len(self.spins)-1:
                painter.drawText(after, Qt.AlignVCenter | Qt.AlignLeft, ',')
            elif self.unit:
                painter.drawText(after, Qt.AlignVCenter | Qt.AlignLeft, self.unit)
        painter.end()


class ShapeDiagram(QWidget):
    """The chosen path of the chosen shape. ``card`` gives the number boxes (``spins``) and takes the changes."""

    def __init__(self, card):
        super().__init__()
        self.card = card
        self.setObjectName('video_shape_diagram')
        self.setFixedHeight(HEIGHT)
        self.setMinimumWidth(240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.kind, self.source, self.path, self.style = '', None, None, None
        self.others, self.vertex, self.keyed = (), None, False
        self.hot = self.drag = self.frozen = None
        spins = card.spins
        self.pills = dict(
            w=ValuePill(self, '宽', [spins['w']]), h=ValuePill(self, '高', [spins['h']]),
            r=ValuePill(self, '圆角', [spins['r']], over=True),
            centre=ValuePill(self, '中心', [spins['cx'], spins['cy']], over=True),
            points=ValuePill(self, '角数', [spins['points']]), rotation=ValuePill(self, '旋转', [spins['rotation']], '°'),
            outer=ValuePill(self, '外半径', [spins['outer']]), inner=ValuePill(self, '内半径', [spins['inner']]),
            outer_round=ValuePill(self, '外圆度', [spins['outer_round']], '%'),
            inner_round=ValuePill(self, '内圆度', [spins['inner_round']], '%'))
        self.link = IconButton(self, 'link', '宽和高一起改（保持比例）', size=30, checkable=True)

    SHOWN = {'rect': ('w', 'h', 'r', 'centre'), 'ellipse': ('w', 'h', 'centre'),
             'star': ('points', 'rotation', 'outer', 'inner', 'outer_round', 'inner_round', 'centre'),
             'polygon': ('points', 'rotation', 'outer', 'outer_round', 'centre')}

    # ---- what is shown
    def show_source(self, kind, source, style, *, path=None, others=(), vertex=None):
        """``source`` (a rectangle, ellipse, star or pen path), its ``style`` (the item: fill and stroke), ``path``:
        a pen path at the playhead, ``others``: the shape's other contours."""
        self.kind, self.source, self.style = kind, source, style
        self.path = path if path is not None else cs.source_to_path(source) if source is not None else None
        self.others, self.vertex = others, vertex
        self.figure = QPainterPath()
        if self.path is not None:
            for contour in (self.path, *others):
                drawn = geo.qpath(contour)
                self.figure.addPath(drawn.toReversed() if contour.get('reverse') else drawn)
            rule = (style or {}).get('fill', {}).get('rule')
            self.figure.setFillRule(Qt.OddEvenFill if rule == 'evenodd' else Qt.WindingFill)
        shown = self.SHOWN.get(kind, ())
        for name, pill in self.pills.items():
            pill.setVisible(name in shown)
            if name in shown:
                pill.fit()
        self.link.setVisible(kind in ('rect', 'ellipse'))
        self.place()
        self.update()

    def _area(self):
        """Where the shape is drawn: room for the dimension lines around a box, for the corner pills around a star."""
        width = self.width()
        if self.kind in ('rect', 'ellipse'):
            return QRectF(20, 40, width-107, 140)
        if self.kind in ('star', 'polygon'):
            return QRectF(width/2-87.5, 20, 164, 164)
        return QRectF(26, 22, width-52, HEIGHT-44)

    def _bounds(self):
        source = self.source
        if self.others:
            box = self.figure.boundingRect()
            return box.center().x(), box.center().y(), box.width(), box.height()
        if self.kind in ('rect', 'ellipse'):
            cx, cy, w, h = geo.box_of(source)
        elif self.kind in ('star', 'polygon'):
            reach = max(source['outer'], 0. if source['polygon'] else source['inner'], 1e-6)
            cx, cy, w, h = source['cx'], source['cy'], 2*reach, 2*reach
        else:
            box = geo.qpath(self.path).boundingRect()
            cx, cy, w, h = box.center().x(), box.center().y(), box.width(), box.height()
        return cx, cy, w, h

    def transform(self):
        """Layer pixels -> this drawing; held while a handle is dragged."""
        if self.frozen is not None:
            return self.frozen
        area = self._area()
        cx, cy, w, h = self._bounds()
        scale = min(area.width()/max(w, 1e-6), area.height()/max(h, 1e-6))
        if max(w, h) < 1e-6:
            scale = 1.
        across, down = max(scale, LEAST/max(w, 1e-6)), max(scale, LEAST/max(h, 1e-6))
        if self.kind == 'path' or self.others:              # a straight pen line stays straight
            across = down = scale
        elif w < 1e-6 or h < 1e-6:
            across, down = scale, scale
        middle = area.center()
        return QTransform(across, 0., 0., down, middle.x()-cx*across, middle.y()-cy*down)

    def _spots(self):
        """(name, handle, point) of everything that can be taken, the nearest to the eye last."""
        if self.source is None:
            return []
        to, source, found = self.transform(), self.source, []
        if self.kind in ('rect', 'ellipse'):
            box = geo.box_of(source)
            found = [('box', handle, to.map(QPointF(*geo.box_spot(box, handle)))) for handle in geo.BOX_HANDLES]
            if self.kind == 'rect':
                found.append(('radius', (-1, -1), self._radius_dot(to)))
        elif self.kind in ('star', 'polygon'):
            angle = geo.star_angle(source)
            step = 2*math.pi/max(3, int(source['points']))

            def nearest(first, wanted):
                turns = round((wanted-first)/step)
                return first+turns*step
            outer = nearest(angle, math.radians(-78.))
            found.append(('outer', None, to.map(QPointF(source['cx']+math.cos(outer)*source['outer'],
                                                        source['cy']+math.sin(outer)*source['outer']))))
            if not source['polygon']:
                inner = nearest(angle+step/2, outer+step/2)
                found.append(('inner', None, to.map(QPointF(source['cx']+math.cos(inner)*source['inner'],
                                                            source['cy']+math.sin(inner)*source['inner']))))
        else:
            found = [('vertex', index, to.map(QPointF(row[0], row[1]))) for index, row in enumerate(self.path['pts'])]
        return found

    def _radius_dot(self, to):
        """The yellow dot: in from the corner by the radius drawn, and never on the corner's own handle."""
        box = geo.box_of(self.source)
        corner = to.map(QPointF(*geo.box_spot(box, (-1, -1))))
        half = min(box[2]*to.m11(), box[3]*to.m22())/2
        reach = min(max(geo.radius_shown(self.source)*min(to.m11(), to.m22())+3, 22.), max(14., half))
        return QPointF(corner.x()+reach, corner.y()+reach)

    # ---- places of the numbers
    def place(self):
        if self.source is None:
            return
        width, pills = self.width(), self.pills

        def put(name, x, y):
            pill = pills[name]
            pill.move(round(min(max(4, x), width-pill.width()-4)), round(min(max(4, y), HEIGHT-pill.height()-4)))
        if self.kind in ('rect', 'ellipse'):
            to, area = self.transform(), self._area()
            cx, cy, w, h = geo.box_of(self.source)
            middle, half = to.map(QPointF(cx, cy)), abs(h*to.m22())/2
            put('w', middle.x()-pills['w'].width()/2, 10)
            put('h', area.right()+24+14-pills['h'].width()/2, middle.y()-12.5)
            put('centre', middle.x()-pills['centre'].width()/2, middle.y()+2)
            if self.kind == 'rect':
                dot = self._radius_dot(to)
                low = half < 46                             # no room over the centre's pill: under the shape
                put('r', area.left() if low else dot.x()+12, HEIGHT-29 if low else dot.y()-11.5)
            self.link.move(width-35, 9)
        elif self.kind in ('star', 'polygon'):
            put('points', 8, 8)
            put('rotation', 8, 50)
            put('outer', width-8-pills['outer'].width(), 8)
            put('inner', width-8-pills['inner'].width(), 50)
            put('outer_round', 8, HEIGHT-33)
            put('inner_round', width-8-pills['inner_round'].width(), HEIGHT-33)
            area = self._area()
            put('centre', area.center().x()-pills['centre'].width()/2, area.center().y()+10)

    def resizeEvent(self, event):
        self.place()
        super().resizeEvent(event)

    # ---- the mouse
    def _at(self, point):
        best = None
        for name, handle, spot in self._spots():
            away = max(abs(spot.x()-point.x()), abs(spot.y()-point.y()))
            if away <= REACH and (best is None or away <= best[0]):
                best = away, name, handle
        return best[1:] if best else None

    CURSORS = {(-1, -1): Qt.SizeFDiagCursor, (1, 1): Qt.SizeFDiagCursor, (1, -1): Qt.SizeBDiagCursor, (-1, 1): Qt.SizeBDiagCursor,
               (0, -1): Qt.SizeVerCursor, (0, 1): Qt.SizeVerCursor, (1, 0): Qt.SizeHorCursor, (-1, 0): Qt.SizeHorCursor}

    def mousePressEvent(self, event):
        hit = self._at(event.position()) if event.button() == Qt.LeftButton else None
        if hit is None or not self.isEnabled():
            return super().mousePressEvent(event)
        if hit[0] == 'vertex':
            self.card.pick_vertex(hit[1])
        else:
            self.frozen = self.transform()
            self.drag = dict(hit=hit, source=dict(self.source), from_=event.position(), moved=False)
        event.accept()

    def _dragged(self, event):
        """The shape with the dragged handle at the pointer, from what it was when the drag began."""
        back, _ok = self.frozen.inverted()
        here, first = back.map(event.position()), self.drag['source']
        name, handle = self.drag['hit']
        if name == 'box':
            even = self.link.isChecked() or bool(event.modifiers() & Qt.ShiftModifier)
            cx, cy, w, h = geo.resized_box(geo.box_of(first), handle, here.x(), here.y(), shift=even, alt=True)
            return geo.with_box(first, cx, cy, round(max(w, 1.), 1), round(max(h, 1.), 1))
        if name == 'radius':
            start = back.map(self.drag['from_'])
            radius = geo.dragged_radius(first, geo.radius_shown(first), geo.radius_reach(first, handle, start.x(), start.y()),
                                        geo.radius_reach(first, handle, here.x(), here.y()))
            return dict(first, r=round(radius, 1))
        reach = math.hypot(here.x()-first['cx'], here.y()-first['cy'])
        return dict(first, **{name: round(max(reach, 1.), 1)})

    def mouseMoveEvent(self, event):
        if self.drag is None:
            hit = self._at(event.position())
            if hit != self.hot:
                self.hot = hit
                shape = (self.CURSORS[hit[1]] if hit and hit[0] == 'box' else Qt.PointingHandCursor if hit else None)
                self.setCursor(shape) if shape is not None else self.unsetCursor()
                self.update()
            return
        if not self.drag['moved'] and (event.position()-self.drag['from_']).manhattanLength() < 3:
            return
        self.drag['moved'] = True
        self.card.write_source(self.card.path_index(self.card.item()), self._dragged(event), '修改形状', preview=True)
        event.accept()

    def mouseReleaseEvent(self, event):
        drag = self.drag
        if drag is None or event.button() != Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        source = self._dragged(event) if drag['moved'] else None
        self.drag = self.frozen = None
        if source is not None:
            self.card.write_source(self.card.path_index(self.card.item()), source, '修改形状')
        self.update()
        event.accept()

    def leaveEvent(self, event):
        if self.hot is not None and self.drag is None:
            self.hot = None
            self.update()
        super().leaveEvent(event)

    # ---- painting
    def _outline(self, to):
        return to.map(geo.qpath(self.path))

    def _paint_shape(self, painter, outline, to, c):
        style = self.style or {}
        fill, stroke = style.get('fill', {}), style.get('stroke', {})
        closed = self.path['closed'] or any(path['closed'] for path in self.others)

        def paint_fill():
            if fill.get('on') and closed:
                painter.save()
                painter.setOpacity(painter.opacity() * fill.get('opacity', 1.))
                painter.setPen(Qt.NoPen)
                painter.setBrush(ramp_of(fill['gradient'], outline.boundingRect()) if fill.get('gradient') else QColor(fill['color']))
                painter.drawPath(outline)
                painter.restore()
        behind = style.get('paint_order') == 'stroke_first'
        if not behind:
            paint_fill()
        if stroke.get('on'):
            width = min(9., max(1.6, stroke['width']*min(to.m11(), to.m22())))
            brush = ramp_of(stroke['gradient'], outline.boundingRect()) if stroke.get('gradient') else QColor(stroke['color'])
            pen = QPen(brush, width, Qt.SolidLine, Qt.RoundCap if stroke.get('cap') == 'round' else Qt.FlatCap, Qt.RoundJoin)
            dash = [value for value in stroke.get('dash') or ()]
            if dash and max(dash) > 0:
                dash = dash if len(dash) % 2 == 0 else dash*2
                pen.setDashPattern([max(.01, value/max(.1, stroke['width'])) for value in dash])
            painter.save()
            painter.setOpacity(painter.opacity() * stroke.get('opacity', 1.))
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(outline)
            painter.restore()
        if behind:
            paint_fill()
        if not (fill.get('on') and closed) and not stroke.get('on'):
            painter.setPen(QPen(QColor(c.bd2), 1.4, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(outline)

    def _dimensions(self, painter, box, c):
        """The two dimension lines, with faint lines out to a shape that does not reach them."""
        area, tone = self._area(), QColor(mix(c.input, c.tx2, .55))
        faint = QColor(tone)
        faint.setAlphaF(.3)
        x, y = area.right()+24, 23.
        painter.setPen(QPen(faint, 1))
        if box.top()-y > 22:
            for side in (box.left(), box.right()):
                painter.drawLine(QPointF(side, y+6), QPointF(side, box.top()-6))
        if x-box.right() > 30:
            for side in (box.top(), box.bottom()):
                painter.drawLine(QPointF(box.right()+6, side), QPointF(x-6, side))
        painter.setPen(QPen(tone, 1.3))
        painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        for side in (box.left(), box.right()):
            painter.drawLine(QPointF(side, y-5), QPointF(side, y+5))
        for side in (box.top(), box.bottom()):
            painter.drawLine(QPointF(x-5, side), QPointF(x+5, side))

    def _leaders(self, painter, spots, c):
        """From the star's two dots to the numbers they change, and the circles the points stand on."""
        centre, tone = self.transform().map(QPointF(self.source['cx'], self.source['cy'])), QColor(mix(c.input, c.tx2, .55))
        ring = QPen(QColor(mix(c.input, c.tx2, .34)), 1)
        ring.setDashPattern([3., 4.])
        painter.setBrush(Qt.NoBrush)
        for name, _handle, spot in spots:
            painter.setPen(ring)
            reach = math.hypot(spot.x()-centre.x(), spot.y()-centre.y())
            painter.drawEllipse(centre, reach, reach)
        painter.setPen(QPen(tone, 1.3))
        for name, _handle, spot in spots:
            pill = self.pills[name]
            if pill.isVisibleTo(self):
                painter.drawLine(spot, QPointF(pill.x()+1, pill.y()+pill.height()/2))

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        fill = (self.style or {}).get('fill', {})
        white = fill.get('on') and QColor(fill['color']).lightness() > 218
        painter.setBrush(QColor('#33363e') if white and self.kind == 'path' else QColor(c.input))
        painter.drawRoundedRect(QRectF(self.rect()), 10, 10)
        if self.source is None or not self.path['pts']:
            painter.end()
            return
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 10, 10)
        painter.setClipPath(clip)
        if not self.isEnabled():
            painter.setOpacity(.5)
        to, spots = self.transform(), self._spots()
        outline = self._outline(to)
        boxed = self.kind in ('rect', 'ellipse')
        if boxed:
            cx, cy, w, h = geo.box_of(self.source)
            box = to.mapRect(QRectF(cx-w/2, cy-h/2, w, h))
            self._dimensions(painter, box, c)
        elif self.kind != 'path':
            self._leaders(painter, spots, c)
        self._paint_shape(painter, to.map(self.figure), to, c)
        if boxed:
            painter.setPen(QPen(QColor(c.g), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(box)
        elif self.kind == 'path':
            painter.setPen(QPen(QColor(c.g), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(outline)
            self._arrow(painter, outline, c)
        if self.kind != 'path':
            self._cross(painter, to)
        self._handles(painter, spots, c)
        if not self.link.isHidden():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(mix(c.input, c.raised, .8)))
            painter.drawRoundedRect(QRectF(self.link.geometry()), 7, 7)
        painter.end()

    def _cross(self, painter, to):
        centre = to.map(QPointF(self.source['cx'], self.source['cy']))
        lift = 8 if self.kind in ('rect', 'ellipse') else 0
        fill = (self.style or {}).get('fill', {})
        tint = QColor(fill.get('color') or '#000000')
        light = fill.get('on') and .299*tint.red()+.587*tint.green()+.114*tint.blue() > 150
        ink = DARK if light or (look().light and not fill.get('on')) else QColor('#ffffff')
        painter.setPen(QPen(ink, 1.6))
        painter.drawLine(QPointF(centre.x()-7, centre.y()-lift), QPointF(centre.x()+7, centre.y()-lift))
        painter.drawLine(QPointF(centre.x(), centre.y()-lift-7), QPointF(centre.x(), centre.y()-lift+7))

    def _arrow(self, painter, outline, c):
        """Which way the path runs (反向 turns it), a little after its first point."""
        length = outline.length()
        if length < 60:
            return
        share = outline.percentAtLength(min(length*.5, 34.))
        tip, angle = outline.pointAtPercent(share), math.radians(-outline.angleAtPercent(share))
        head = QPainterPath()
        for side in (0., 2.5, -2.5):
            turn = angle+side
            spot = QPointF(tip.x()+math.cos(turn)*(8 if side == 0. else 7), tip.y()+math.sin(turn)*(8 if side == 0. else 7))
            head.moveTo(spot) if side == 0. else head.lineTo(spot)
        head.closeSubpath()
        painter.setPen(QPen(DARK, 1))
        painter.setBrush(QColor('#ffffff'))
        painter.drawPath(head)

    def _handles(self, painter, spots, c):
        for name, handle, spot in spots:
            hot = self.hot == (name, handle) or (self.drag is not None and self.drag['hit'] == (name, handle))
            if name in ('box', 'vertex'):
                half = 5. if hot else 4.
                chosen, first = name == 'vertex' and handle == self.vertex, name == 'vertex' and handle == 0
                painter.setPen(QPen(DARK, 1))
                painter.setBrush(YELLOW if chosen else QColor(c.g) if first else QColor('#ffffff'))
                painter.drawRoundedRect(QRectF(spot.x()-half, spot.y()-half, 2*half, 2*half), 1.5, 1.5)
            else:
                painter.setPen(QPen(DARK, 1.5))
                painter.setBrush(QColor('#ffffff') if name == 'outer' else YELLOW)
                painter.drawEllipse(spot, 6. if hot else 5., 6. if hot else 5.)
