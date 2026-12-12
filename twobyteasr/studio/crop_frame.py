"""The pieces of the 「裁剪」 card (draft B1, chosen 2026-12-09): the 去黑边 row and the frame diagram.

The user found five identical sliders careless and unclear. Now the card leads with
「去黑边并铺满画布」 as one row (tinted while on), then a picture of the frame: the source as a
rectangle, what stays lit with a bright border, what is cut hatched. Each edge of what stays can
be dragged, and its number sits beside it.

Nothing about the crop itself changed. The four numbers are still the card's own spin boxes
(``LayerCards.crop_spins``): the diagram reads them, and dragging an edge sets its spin box the way
the old slider did, so the canvas previews it while the mouse is down and ``on_commit`` writes one
undo step when it is let go. A dragged edge stops short of the opposite one; a typed number keeps
the old 0–100 range (``layer_crop`` already keeps crossed edges from showing anything).

2026-12-10: the frame also draws the crop's shape (``shape_of``: 椭圆 inside the four edges, a 钢笔
path, 反转). A pen path has no edges to drag here: it is changed on the picture.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QLabel, QSizePolicy, QWidget

from ..i18n import bind_text, tr
from ..playback.crop_shape import outline_path
from .mask_draft_kit import SpinSliderRow, font_px, pal, px, value_box_qss

EDGES = ('top', 'bottom', 'left', 'right')
OPPOSITE = dict(top='bottom', bottom='top', left='right', right='left')
LABELS = dict(top='上', bottom='下', left='左', right='右')
PAD = 4             # inside the diagram's own background
ROW = 40            # the 上 / 下 rows: the number box ends 8 px above the frame, clear of the edge's grab band
SIDE = 60           # the 左 / 右 columns
GAP = 8             # between a side column and the frame (the box itself sits 2 px further in)
GRAB = 8            # an edge can be taken this far on either side of its line (16 px in all)
LEAST = 1.          # percent a dragged edge keeps from the opposite one
FRAME_MAX_W, FRAME_MAX_H, FRAME_MIN_W = 300., 180., 96.
STRIPE, STRIPE_STEP = 3., 8.

ICON_FILL = ('<path d="M3 8V5.5A1.5 1.5 0 0 1 4.5 4H7M17 4h2.5A1.5 1.5 0 0 1 21 5.5V8M21 16v2.5a1.5 1.5 0 0 1-1.5 1.5H17'
             'M7 20H4.5A1.5 1.5 0 0 1 3 18.5V16"/><path d="M12 8v8M9.5 10.5L12 8l2.5 2.5M9.5 13.5L12 16l2.5-2.5"/>')
ICON_FEATHER = ('<rect x="7.5" y="8.5" width="9" height="7" rx="1.5"/>'
                '<rect x="3.5" y="5" width="17" height="14" rx="3" stroke-dasharray="1.5 3"/>')
_ICONS = {}


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def _mix(base, overlay, amount):
    from ..design.ui_theme import blend_hex
    return blend_hex(base, overlay, amount)


def _alpha(colour, alpha):
    result = QColor(colour)
    result.setAlphaF(alpha)
    return result


_STRIPES = {}


def _stripes(colour, ratio=1.):
    """A brush of diagonal stripes ``STRIPE`` wide every ``STRIPE_STEP``, one tile that repeats
    without a seam (the lines x + y = 0, side, 2 side)."""
    key = (colour.rgba(), round(ratio * 100))
    brush = _STRIPES.get(key)
    if brush is None:
        side = max(4, round(STRIPE_STEP * 1.4142 * ratio))
        tile = QPixmap(side, side)
        tile.fill(Qt.GlobalColor.transparent)
        painter = QPainter(tile)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(colour, STRIPE * ratio, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        for k in (-1, 0, 1):
            painter.drawLine(QPointF(k * side, side), QPointF((k + 1) * side, 0))
        painter.end()
        tile.setDevicePixelRatio(ratio)
        brush = _STRIPES[key] = QBrush(tile)
    return brush


def icon(body, size, colour, ratio=1., width=2.):
    """A stroke icon of the draft, ``size`` logical pixels."""
    key = (body, size, QColor(colour).name(), round(ratio * 100), width)
    found = _ICONS.get(key)
    if found is None:
        from PySide6.QtSvg import QSvgRenderer
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{QColor(colour).name()}" '
               f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        found = QPixmap(round(size * ratio), round(size * ratio))
        found.fill(Qt.GlobalColor.transparent)
        painter = QPainter(found)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        QSvgRenderer(QByteArray(svg.encode('utf8'))).render(painter, QRectF(0, 0, found.width(), found.height()))
        painter.end()
        found.setDevicePixelRatio(ratio)
        if len(_ICONS) > 64:
            _ICONS.clear()
        _ICONS[key] = found
    return found


def style_value_box(spin):
    """The draft's number box (the 羽化 row's too); a zero shows dimmer, as in the draft."""
    spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setFixedSize(px(62), px(26))
    c = pal()
    spin.setStyleSheet(value_box_qss(c) + f'QDoubleSpinBox[cropZero="true"] {{ color: {c.tx3}; }}')
    _mark_zero(spin)


def _mark_zero(spin, *_args):
    zero = abs(spin.value()) < 1e-9
    if spin.property('cropZero') != zero:
        spin.setProperty('cropZero', zero)
        for widget in (spin, spin.lineEdit()):
            widget.style().unpolish(widget)
            widget.style().polish(widget)


# ---------------------------------------------------------------- 去黑边并铺满画布
class FillRow(QAbstractButton):
    """The whole row is the switch: icon, title, one line of what it does, the switch at the right.
    Tinted with the accent colour while on. ``detail`` is the line under the title."""

    PAD_X, PAD_Y, ICON, SPACE, SWITCH_W, SWITCH_H = 10, 8, 30, 10, 38, 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self._detail = ''
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda *_: self.update())

    def detail(self):
        return self._detail

    def setDetail(self, text):
        self._detail = str(text)
        self.updateGeometry()
        self.update()

    def _fonts(self):
        return font_px(self.font(), 14, bold=True), font_px(self.font(), 11.5)

    def _text_width(self, width):
        return max(40., width - 2 * self.PAD_X - self.ICON - 2 * self.SPACE - self.SWITCH_W)

    def _text_heights(self, width):
        title, detail = self._fonts()
        room = self._text_width(width)
        top = QFontMetricsF(title).boundingRect(QRectF(0, 0, room, 200), Qt.TextFlag.TextSingleLine, self.text()).height()
        under = QFontMetricsF(detail).boundingRect(QRectF(0, 0, room, 400), Qt.TextFlag.TextWordWrap, self._detail).height()
        return top, under if self._detail else 0.

    def heightForWidth(self, width):
        top, under = self._text_heights(width)
        return max(self.ICON + 2 * self.PAD_Y, round(top + under + 2 + 2 * self.PAD_Y))

    def sizeHint(self):
        width = max(260, self.width())
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):
        return QSize(200, self.heightForWidth(max(200, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.height() != self.heightForWidth(self.width()):
            self.updateGeometry()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _event):
        t = _theme()
        card = t.surface_elevated
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if on:
            fill, edge = QColor(t.accent_soft), QColor(_mix(t.accent_soft, t.accent, .5))
        else:
            fill = QColor(_mix(card, t.input_surface, 1. if t.is_light else .6))
            edge = QColor(t.border_strong if self.underMouse() and self.isEnabled() else t.border)
        if on and self.underMouse() and self.isEnabled():
            edge = QColor(t.accent)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(box, 10, 10)
        middle = self.height() / 2
        badge = QRectF(self.PAD_X, middle - self.ICON / 2, self.ICON, self.ICON)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent) if on else QColor(_mix(card, t.text, .1 if t.is_light else .12)))
        painter.drawRoundedRect(badge, 9, 9)
        ratio = max(1., self.devicePixelRatioF())
        painter.drawPixmap(QPointF(badge.left() + 6, badge.top() + 6),
                           icon(ICON_FILL, 18, t.text_on_accent if on else t.text_secondary, ratio))
        left = badge.right() + self.SPACE
        room = self._text_width(self.width())
        top, under = self._text_heights(self.width())
        start = (self.height() - top - under - (2 if under else 0)) / 2
        title, detail = self._fonts()
        painter.setFont(title)
        painter.setPen(QColor(t.text))
        shown = QFontMetricsF(title).elidedText(self.text(), Qt.TextElideMode.ElideRight, room)
        painter.drawText(QRectF(left, start, room, top), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, shown)
        if under:
            painter.setFont(detail)
            painter.setPen(QColor(t.text_secondary))
            painter.drawText(QRectF(left, start + top + 2, room, under),
                             int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap), self._detail)
        track = QRectF(self.width() - self.PAD_X - self.SWITCH_W, middle - self.SWITCH_H / 2, self.SWITCH_W, self.SWITCH_H)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent) if on else QColor(t.border_strong))
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
        knob = self.SWITCH_H - 6
        x = track.right() - 3 - knob if on else track.left() + 3
        painter.setBrush(QColor(0, 0, 0, 50))
        painter.drawEllipse(QRectF(x, track.top() + 4, knob, knob))
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QRectF(x, track.top() + 3, knob, knob))
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus and self.isEnabled():
            painter.setPen(QPen(QColor(t.focus), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 9, 9)
        painter.end()


# ---------------------------------------------------------------- the frame diagram
class CropFrame(QWidget):
    """The source picture as a rectangle in its own shape, with the four numbers on their edges.

    ``spins`` maps top / bottom / left / right to the card's spin boxes, ``feather`` is the 羽化
    spin box (drawn as a dashed line and a soft edge inside what stays), ``on_commit`` runs once
    when a dragged edge is let go."""

    def __init__(self, spins, feather, on_commit, parent=None):
        super().__init__(parent)
        self.spins, self.feather, self.on_commit = dict(spins), feather, on_commit
        self.source_size = None            # (width, height) of the layer's picture when known
        self.picture = None                # a small picture of the layer, from what the app already has
        self.dragging = None               # (edge, pointer at the press, value at the press)
        self.hover = None
        self.labels = {}
        self.shape_of = lambda: ('rect', (), False)     # (shape, pen path, kept outside), set by the card
        self._edges_shown = True
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(tr('裁剪画框'))
        for name in EDGES:
            label = QLabel(self)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            bind_text(label, LABELS[name])
            self.labels[name] = label
            spin = self.spins[name]
            spin.setParent(self)
            spin.valueChanged.connect(self.update)
            spin.valueChanged.connect(lambda *_args, box=spin: _mark_zero(box))
        feather.valueChanged.connect(self.update)
        self.refresh_theme_palette()

    # ---- what it shows
    def set_source(self, size, picture):
        """``size`` (width, height) of the layer's picture or None; ``picture`` a QPixmap / QImage or None."""
        size = tuple(size) if size and all(value > 0 for value in size) else None
        changed = size != self.source_size
        self.source_size, self.picture = size, picture
        if changed:
            self.updateGeometry()
            self._place()
        self.update()

    def values(self):
        return {name: float(spin.value()) for name, spin in self.spins.items()}

    def refresh_theme_palette(self):
        t = _theme()
        for name in EDGES:
            style_value_box(self.spins[name])
            self.labels[name].setStyleSheet(f'color: {t.text_secondary}; font-size: 12px; background: transparent;')
            self.labels[name].adjustSize()
        self._place()
        self.update()

    # ---- geometry
    def _aspect(self):
        width, height = self.source_size or (16, 9)
        return width / height

    def frame_rect(self, width=None):
        """Where the whole source picture is drawn."""
        width = float(self.width() if width is None else width)
        aspect = self._aspect()
        frame_w = max(FRAME_MIN_W, min(FRAME_MAX_W, width - 2 * (PAD + SIDE + GAP)))
        frame_h = frame_w / aspect
        if frame_h > FRAME_MAX_H:
            frame_h = FRAME_MAX_H
            frame_w = frame_h * aspect
        return QRectF(round((width - frame_w) / 2), PAD + ROW, round(frame_w), round(frame_h))

    def kept_rect(self, frame=None):
        """What stays, read the way ``layer_crop`` reads crossed edges (the right cut never left of the left one)."""
        frame = self.frame_rect() if frame is None else frame
        value = self.values()
        left, top = value['left'] / 100, value['top'] / 100
        right, bottom = max(left, 1 - value['right'] / 100), max(top, 1 - value['bottom'] / 100)
        return QRectF(frame.left() + left * frame.width(), frame.top() + top * frame.height(),
                      (right - left) * frame.width(), (bottom - top) * frame.height())

    def edge_point(self, name):
        """The middle of an edge's handle (tests and the headed check press here)."""
        kept = self.kept_rect()
        return {'top': QPointF(kept.center().x(), kept.top()), 'bottom': QPointF(kept.center().x(), kept.bottom()),
                'left': QPointF(kept.left(), kept.center().y()), 'right': QPointF(kept.right(), kept.center().y())}[name]

    def heightForWidth(self, width):
        return round(self.frame_rect(width).height() + 2 * (PAD + ROW))

    def sizeHint(self):
        width = max(300, self.width())
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):
        return QSize(round(FRAME_MIN_W + 2 * (PAD + SIDE + GAP)), self.heightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.height() != self.heightForWidth(self.width()):
            self.updateGeometry()
        self._place()

    def _place(self):
        frame = self.frame_rect()
        box = self.spins['top'].size()
        for name, row_top in (('top', PAD), ('bottom', frame.bottom())):
            label = self.labels[name]
            group = label.width() + 6 + box.width()
            left = frame.center().x() - group / 2
            middle = row_top + ROW / 2
            label.move(round(left), round(middle - label.height() / 2))
            self.spins[name].move(round(left + label.width() + 6), round(middle - box.height() / 2))
        for name, centre in (('left', frame.left() - GAP - SIDE / 2), ('right', frame.right() + GAP + SIDE / 2)):
            label = self.labels[name]
            group = label.height() + 3 + box.height()
            top = frame.center().y() - group / 2
            label.move(round(centre - label.width() / 2), round(top))
            self.spins[name].move(round(centre - box.width() / 2), round(top + label.height() + 3))

    def sync_shape(self):
        """A pen path has no edges here: its four numbers (its bounding box) and their handles go."""
        shown = self.shape_of()[0] != 'pen'
        if shown != self._edges_shown:
            self._edges_shown = shown
            for name in EDGES:
                self.spins[name].setVisible(shown)
                self.labels[name].setVisible(shown)
        self.update()

    # ---- dragging an edge
    def edge_at(self, point):
        """The edge whose grab band holds ``point``; on a tie the one ``point`` lies outside of."""
        if not self._edges_shown:
            return None
        kept = self.kept_rect()
        x, y = point.x(), point.y()
        found = []
        if kept.left() - GRAB <= x <= kept.right() + GRAB:
            found += [(abs(y - kept.top()), y > kept.top(), 'top'), (abs(y - kept.bottom()), y < kept.bottom(), 'bottom')]
        if kept.top() - GRAB <= y <= kept.bottom() + GRAB:
            found += [(abs(x - kept.left()), x > kept.left(), 'left'), (abs(x - kept.right()), x < kept.right(), 'right')]
        found = [item for item in found if item[0] <= GRAB]
        return min(found)[2] if found else None

    def _usable(self):
        return self.isEnabled() and all(spin.isEnabled() for spin in self.spins.values())

    def mousePressEvent(self, event):
        edge = self.edge_at(event.position()) if event.button() == Qt.MouseButton.LeftButton and self._usable() else None
        if edge is None:
            event.ignore()
            return
        self.dragging = (edge, QPointF(event.position()), self.spins[edge].value())
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging is None:
            edge = self.edge_at(event.position()) if self._usable() else None
            if edge != self.hover:
                self.hover = edge
                if edge is None:
                    self.unsetCursor()
                else:
                    self.setCursor(Qt.CursorShape.SizeVerCursor if edge in ('top', 'bottom') else Qt.CursorShape.SizeHorCursor)
                self.update()
            return
        edge, origin, start = self.dragging
        frame = self.frame_rect()
        if edge in ('top', 'bottom'):
            moved = (event.position().y() - origin.y()) / max(1., frame.height()) * 100
        else:
            moved = (event.position().x() - origin.x()) / max(1., frame.width()) * 100
        value = start + (moved if edge in ('top', 'left') else -moved)
        limit = max(0., 100. - self.spins[OPPOSITE[edge]].value() - LEAST)
        value = round(min(max(0., value), limit), 1)
        if abs(self.spins[edge].value() - value) > 1e-9:
            self.spins[edge].setValue(value)         # the card previews it, as the slider did
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.dragging is None or event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self.dragging = None
        self.update()
        self.on_commit()                             # one undo step for the whole drag
        event.accept()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.hover is not None and self.dragging is None:
            self.hover = None
            self.unsetCursor()
            self.update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            if not self.isEnabled() and self.dragging is not None:
                self.dragging = None
            self.update()

    # ---- painting
    def paintEvent(self, _event):
        t = _theme()
        card = t.surface_elevated
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        well = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(t.border), 1) if t.is_light else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_mix(card, t.input_surface, 1. if t.is_light else .6)))
        painter.drawRoundedRect(well, 10, 10)
        if not self._usable():
            painter.setOpacity(.45)
        frame = self.frame_rect()
        kept = self.kept_rect(frame)
        shape, path, outside = self.shape_of()
        drawn = shape != 'pen' or len(path) >= 3        # a pen path still being drawn cuts nothing yet
        whole = QPainterPath()
        whole.addRect(frame)
        inner = QPainterPath()
        if shape == 'rect' or not drawn:
            inner.addRect(kept if drawn else frame)
        else:
            box = ((kept.left()-frame.left())/frame.width(), (kept.top()-frame.top())/frame.height(),
                   (kept.right()-frame.left())/frame.width(), (kept.bottom()-frame.top())/frame.height())
            inner = outline_path(shape, box, path, frame)
        stays = whole.subtracted(inner) if outside and drawn else inner
        outline = QPainterPath()
        outline.addRoundedRect(frame, 3, 3)
        painter.save()
        painter.setClipPath(outline)
        painter.fillRect(frame, QColor(t.media))
        picture = self.picture
        if picture is not None and not picture.isNull():
            self._draw_picture(painter, frame, picture)
            cover = QColor(t.media)
            cover.setAlphaF(.62)
        else:
            from ..design.soft_qss import preview_stage
            top, bottom = preview_stage(t)
            shade = QLinearGradient(kept.topLeft(), kept.bottomLeft())
            shade.setColorAt(0, QColor(top))
            shade.setColorAt(1, QColor(bottom))
            painter.fillPath(stays, QBrush(shade))
            cover = None
        cut = whole.subtracted(stays)
        if not cut.isEmpty():
            if cover is not None:
                painter.fillPath(cut, cover)
            self._hatch(painter, frame, cut, QColor(t.danger))
        if shape == 'rect' and not outside:
            self._feather(painter, t, kept)
        elif shape == 'ellipse' and not outside:
            self._feather_ellipse(painter, t, kept)
        painter.restore()
        painter.setPen(QPen(QColor(t.border_strong), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame.adjusted(-.5, -.5, .5, .5), 3.5, 3.5)
        live = self.dragging[0] if self.dragging else self.hover
        painter.setPen(QPen(QColor(t.accent_hover if live else t.accent), 1.5))
        if shape == 'rect':
            painter.drawRect(kept)
        elif drawn:
            painter.drawPath(inner)
            if shape == 'ellipse':                  # the box its four edges make, the one that is dragged
                box_pen = QPen(_alpha(t.accent, .7), 1, Qt.PenStyle.CustomDashLine)
                box_pen.setDashPattern([2, 3])
                painter.setPen(box_pen)
                painter.drawRect(kept)
        self._size_label(painter, t, frame, kept, live)
        if self._edges_shown:
            for name in EDGES:
                self._handle(painter, t, kept, name, name == live)
        painter.end()

    def _feather_ellipse(self, painter, t, kept):
        """As ``_feather`` for an ellipse: a dashed ellipse where the softening ends."""
        feather = float(self.feather.value())
        half = min(kept.width(), kept.height()) / 2 - 1
        if feather <= 0 or half < 3:
            return
        line = min(max(5., feather / 100 * .5 * min(kept.width(), kept.height())), half)
        pen = QPen(_alpha(_mix(t.warning, '#ffffff', .5) if t.is_light else t.warning, .95), 1, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([3, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(kept.adjusted(line, line, -line, -line))

    @staticmethod
    def _draw_picture(painter, frame, picture):
        """The picture over the whole frame, centre-cut if its shape differs a little."""
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        bounds = QRectF(0, 0, picture.width(), picture.height())
        want = frame.width() / max(1., frame.height())
        have = bounds.width() / max(1., bounds.height())
        if have > want:
            width = bounds.height() * want
            bounds = QRectF((bounds.width() - width) / 2, 0, width, bounds.height())
        elif have < want:
            height = bounds.width() / want
            bounds = QRectF(0, (bounds.height() - height) / 2, bounds.width(), height)
        if isinstance(picture, QPixmap):
            painter.drawPixmap(frame, picture, bounds)
        else:
            painter.drawImage(frame, picture, bounds)

    @staticmethod
    def _hatch(painter, frame, area, colour):
        """Diagonal stripes over the cut bands, fixed to the frame so they do not crawl while dragging.
        One fill with a tiled brush (2026-12-10): forty clipped lines took 5 ms of every drag frame."""
        stripe = QColor(colour)
        stripe.setAlphaF(.55)
        painter.save()
        painter.setBrushOrigin(frame.topLeft())
        painter.fillPath(area, _stripes(stripe, painter.device().devicePixelRatioF()))
        painter.restore()

    def _feather(self, painter, t, kept):
        """Feather softens only the edges that are cut, inwards (``layer_crop``): a darker soft band
        and a dashed line where the softening ends. Its true width (feather × half the shorter side of
        what stays) is drawn, never thinner than a few pixels so a small feather still shows."""
        feather = float(self.feather.value())
        value = self.values()
        cut = [name for name in EDGES if value[name] > 0]
        half = min(kept.width(), kept.height()) / 2 - 1
        if feather <= 0 or not cut or half < 3:
            return
        reach = feather / 100 * .5 * min(kept.width(), kept.height())
        line = min(max(5., reach), half)
        soft = min(max(3., reach), line)
        shadow = QColor(t.media)
        for name in cut:
            start = {'top': kept.topLeft(), 'bottom': kept.bottomLeft(), 'left': kept.topLeft(), 'right': kept.topRight()}[name]
            inward = {'top': QPointF(0, soft), 'bottom': QPointF(0, -soft), 'left': QPointF(soft, 0), 'right': QPointF(-soft, 0)}[name]
            shade = QLinearGradient(start, start + inward)
            shade.setColorAt(0, _alpha(shadow, .78))
            shade.setColorAt(1, _alpha(shadow, 0.))
            band = {'top': QRectF(kept.left(), kept.top(), kept.width(), soft),
                    'bottom': QRectF(kept.left(), kept.bottom() - soft, kept.width(), soft),
                    'left': QRectF(kept.left(), kept.top(), soft, kept.height()),
                    'right': QRectF(kept.right() - soft, kept.top(), soft, kept.height())}[name]
            painter.fillRect(band, QBrush(shade))
        inset = QRectF(kept).adjusted(line if 'left' in cut else 0, line if 'top' in cut else 0,
                                      -line if 'right' in cut else 0, -line if 'bottom' in cut else 0)
        # The line lies on the picture: a light theme's dark amber is lifted so it reads there too.
        pen = QPen(_alpha(_mix(t.warning, '#ffffff', .5) if t.is_light else t.warning, .95), 1, Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([3, 3])
        painter.setPen(pen)
        for name in cut:
            a, b = {'top': (inset.topLeft(), inset.topRight()), 'bottom': (inset.bottomLeft(), inset.bottomRight()),
                    'left': (inset.topLeft(), inset.bottomLeft()), 'right': (inset.topRight(), inset.bottomRight())}[name]
            painter.drawLine(a, b)

    def _size_label(self, painter, t, frame, kept, live):
        """「1920 × 810」: the pixels that stay, in a corner of what stays that no handle covers.
        A small kept area tries the shorter 「1920×810」; when nothing fits the numbers alone tell it."""
        if self.source_size is None:
            return
        width, height = self.source_size
        value = self.values()
        span_x = max(0., 1 - value['left'] / 100 - value['right'] / 100)
        span_y = max(0., 1 - value['top'] / 100 - value['bottom'] / 100)
        size = round(width * span_x), round(height * span_y)
        font = font_px(self.font(), 10.5, mono=True)
        metrics = QFontMetricsF(font)
        handles = [self.handle_rect(kept, name, name == live).adjusted(-2, -2, 2, 2) for name in EDGES]
        for text in (f'{size[0]} × {size[1]}', f'{size[0]}×{size[1]}'):
            box_w, box_h = metrics.horizontalAdvance(text) + 10, metrics.height() + 4
            for right, bottom in ((True, True), (False, True), (True, False), (False, False)):
                left = kept.right() - 7 - box_w if right else kept.left() + 7
                top = kept.bottom() - 7 - box_h if bottom else kept.top() + 7
                rect = QRectF(left, top, box_w, box_h)
                if kept.adjusted(4, 4, -4, -4).contains(rect) and not any(rect.intersects(item) for item in handles):
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(_alpha(t.media, .78))
                    painter.drawRoundedRect(rect, 4, 4)
                    painter.setFont(font)
                    painter.setPen(QColor('#f4f2ec'))           # on the picture, as the canvas's own labels
                    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
                    return

    @staticmethod
    def handle_rect(kept, name, live=False):
        """The pill on the middle of an edge (larger while it is hovered or dragged)."""
        long_side, short_side = (32., 7.) if live else (28., 6.)
        if name in ('top', 'bottom'):
            length = max(10., min(long_side, kept.width() - 6))
            centre = QPointF(kept.center().x(), kept.top() if name == 'top' else kept.bottom())
            return QRectF(centre.x() - length / 2, centre.y() - short_side / 2, length, short_side)
        length = max(10., min(long_side, kept.height() - 6))
        centre = QPointF(kept.left() if name == 'left' else kept.right(), kept.center().y())
        return QRectF(centre.x() - short_side / 2, centre.y() - length / 2, short_side, length)

    def _handle(self, painter, t, kept, name, live):
        """Ringed so it reads on the picture and on the background around the frame."""
        rect = self.handle_rect(kept, name, live)
        ring = QColor(t.media) if not t.is_light else QColor(t.surface_elevated)
        painter.setPen(QPen(ring, 1.5))
        painter.setBrush(QColor(t.accent_hover if live else t.accent))
        radius = min(rect.width(), rect.height()) / 2
        painter.drawRoundedRect(rect, radius, radius)


# ---------------------------------------------------------------- 边缘羽化
class FeatherRow(SpinSliderRow):
    """The draft's 羽化 row: its icon, the name, a slider and the number (the old row plus the icon)."""

    def __init__(self, spin, on_commit, parent=None):
        super().__init__(parent, tr('边缘羽化'), spin, on_commit)
        self.mark = QLabel(self)
        self.mark.setFixedSize(18, 18)
        self.layout().insertWidget(0, self.mark)
        self.refresh_theme_palette()

    def refresh_theme_palette(self):
        t, c = _theme(), pal()
        self.mark.setPixmap(icon(ICON_FEATHER, 18, t.warning, max(1., self.devicePixelRatioF()), 1.7))
        self.caption.setStyleSheet(f'color: {c.tx2}; font-size: {px(13.5)}px; background: transparent;')
        style_value_box(self.spin)
        self.slider.update()
