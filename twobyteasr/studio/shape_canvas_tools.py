"""The 形状 tools' pieces on the picture (2026-12-10, R1-4 / R1-6): the tool column at the left of the
frame, the hint bar along the top, the pen cursors with a badge for what a click will do, and the
painters of the marks the tools leave on the picture (pen vertices and handles, size handles, the
yellow radius dots).

The column and the bar are real child widgets of the compositor scene, so they get the mouse before
the scene does and show their own tooltips. The player's surface covers anything Qt paints there on
Windows, so where the scene mirrors itself into mpv (``publish_compositor_overlay`` on its parent) each
of them publishes its own small picture into an overlay slot of its own (8 and 9, above the masks'
6 and 7), as the 打码 editor does, and only when its look changed; elsewhere it paints itself.

They sit over video, so they look the same in every theme: the approved draft's look at its pixel
sizes (tmp/motion-m1-drafts/merged.png, shape.css): warm near-black panels with a thin edge, Font
Awesome glyphs, the chosen tool in sage, the pen in teal. Each piece keeps a few pixels around its box
for a soft shadow; a mask hands that margin to the picture under it, so only the box takes the mouse.

``CanvasTools`` decides when they show: a shape layer is the selected layer, its track is unlocked,
the player is paused, the canvas takes edits, and neither the 裁剪 card's editor nor the object mask
tool has the picture (either one turning on while a shape tool is on sends the tools back to 图层, and
no shape tool can be picked while they have it: ``ShapePenEditor.blocked``, R1-8).
It looks every ``FOLLOW_MS`` while paused and not at all while playing.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRegion)
from PySide6.QtWidgets import QToolTip, QWidget

from ..design.typography import MONO_FONT_FAMILIES, UI_FONT_FAMILIES, weighted_font
from ..i18n import tr
from .shape_canvas_geometry import corner, qpath

COLUMN_SLOT, HINT_SLOT, COACH_SLOT = 8, 9, 10   # mpv overlay slots (object masks: 6, 7)
FOLLOW_MS = 120
# the look on the picture, the same in every theme (the draft's shape.css / common.css values)
PANEL = QColor(30, 28, 24, 242)         # the tool column (.strip)
PILL = QColor(24, 22, 19, 235)          # the hint pill (.cv-pill)
MODE = QColor(24, 22, 19, 242)          # the pen's drawing bar (.mode)
EDGE = QColor('#5b5548')
TEXT = QColor('#f1ebdc')
TEXT2 = QColor('#d7cfba')
MUTED = QColor('#a59d89')
SEL = QColor('#8fb98c')                 # the chosen tool, the selection box, a hot size handle
SEL_TEXT = QColor('#a0c99d')
ON_SEL = QColor('#1d2a1d')
PEN = QColor('#7fd3c4')                 # the pen's lines, vertices and handles
PEN_DIM = QColor(127, 211, 196, 120)    # the chosen shape's other paths
ON_PEN = QColor('#10221f')
DARK = QColor('#141210')                # inside a vertex; the size tip; the cursor's outline
TIP_EDGE = QColor('#57514a')
BUTTON = QColor('#3a352d')
YELLOW = QColor('#ffd25a')              # the corner-radius and rotation dots
WHITE = QColor('#ffffff')
HOT = QColor(255, 255, 255, 20)
DOWN = QColor(255, 255, 255, 38)
SHADOW = (8., 3., 8., 12.)              # room around a piece's box for its shadow: left, top, right, bottom

# name, label, shortcut shown, tooltip; None: a separator
TOOLS = (
    ('layer', '图层', '', '图层：拖动、缩放、旋转整个图层（原来的变换框）'),
    None,
    ('select', '选择', 'V', '选择（V）：拖手柄改大小、圆角、半径和旋转，拖形状移动它，点另一个形状选中它'),
    ('pen', '钢笔', 'P', '钢笔（P）：点击加角点，按住拖出曲线，点第一个点闭合'),
    ('add', '加点', '+', '加点（+）：点线条加一个点，形状不变'),
    ('delete', '删点', '−', '删点（-）：点一个点删掉它'),
    ('convert', '转换点', '⇧C', '转换点（Shift+C）：点一个点切换尖角 / 平滑，从尖角拖出手柄'),
    ('feather', '羽化', 'F', '羽化（F）：拖黄点让边缘变柔和，整圈一起变；按住 Shift 只改这一个点'),
    None,
    ('rect', '矩形', 'M', '矩形（M）：在画面上拖出矩形，Shift 正方形，Alt 从中心'),
    ('ellipse', '椭圆', 'L', '椭圆（L）：拖出椭圆，Shift 正圆，Alt 从中心'),
    ('star', '星形', '⇧L', '星形（Shift+L）：拖出星形，Alt 从中心'),
)
ICONS = {'layer': 'fa5s.vector-square', 'select': 'fa5s.mouse-pointer', 'pen': 'fa5s.pen-nib', 'add': 'fa5s.plus',
         'delete': 'fa5s.minus', 'convert': 'fa5s.bezier-curve', 'feather': 'fa5s.feather-alt', 'rect': 'fa5s.square', 'ellipse': 'fa5s.circle',
         'star': 'fa5s.star', 'text': 'fa5s.font',
         'paint_select': 'fa5s.mouse-pointer', 'brush': 'fa5s.paint-brush', 'eraser': 'fa5s.eraser', 'picker': 'fa5s.eye-dropper',
         'clone': 'fa5s.stamp'}
NAMES = tuple(entry[0] for entry in TOOLS if entry)
POINT_TOOLS = ('pen', 'add', 'delete', 'convert')
DRAW_TOOLS = ('rect', 'ellipse', 'star')
TITLES = {**{entry[0]: entry[1] for entry in TOOLS if entry}, 'text': '文字',
          'paint_select': '选择', 'brush': '画笔', 'eraser': '橡皮', 'picker': '吸管',
          'clone': '仿制图章'}      # the last five: studio.paint_tools
# 2026-12-11 (M2): 文字 is not a tool on the shape layer, so it is not in NAMES: it puts a text layer at the playhead.
NEW_TEXT = ('text', '文字', '', '文字：在播放头处新建一个文字图层，直接在画面上打字')

# key -> (tool, Shift wanted: True / False / None for either)
_KEYMAP = {
    Qt.Key.Key_V: ('select', False), Qt.Key.Key_P: ('pen', False),
    Qt.Key.Key_Equal: ('add', None), Qt.Key.Key_Plus: ('add', None),
    Qt.Key.Key_Minus: ('delete', False), Qt.Key.Key_C: ('convert', True),
    Qt.Key.Key_F: ('feather', False), Qt.Key.Key_M: ('rect', False), Qt.Key.Key_L: ('ellipse', False),
}


def tool_for_key(event):
    """The tool a key press picks while a shape tool is on, or None (Ctrl / Alt / Meta never pick one)."""
    modifiers = event.modifiers()
    if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
        return None
    shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
    key = event.key()
    if key == Qt.Key.Key_L and shift:
        return 'star'
    found = _KEYMAP.get(key)
    if found is None or (found[1] is not None and found[1] != shift):
        return None
    return found[0]


HINTS = {
    'layer': '',
    'draw': '点击加角点 · 按住拖出曲线 · 点第一个点闭合 · 回车完成',
    'edit': '拖点或手柄 · Alt 拖手柄只动一边 · Alt 点或双击切换平滑 / 尖角 · 点线条加点 · 点空白处画新路径',
    'empty': '在画面上点击开始画路径，按住拖动拉出曲线',
    'close': '点这里闭合路径',
    'add_here': '点这里在线条上加一个点',
    'select_rect': '拖白色方块改大小 · 拖黄色圆点改圆角 · 拖里面移动',
    'select_ellipse': '拖白色方块改大小 · Shift 等比 · Alt 从中心 · 拖里面移动',
    'select_star': '拖外圈、内圈手柄改半径 · 拖外面的圆点旋转 · 拖里面移动',
    'select_path': '拖点或手柄改形状 · 拖线条移动 · 双击线条进钢笔',
    'select_none': '点一个形状选中它，或用钢笔、矩形、椭圆、星形画一个',
    'resize': '拖动改大小 · Shift 等比 · Alt 从中心',
    'radius': '拖向中心圆角变大',
    'outer': '拖动改外圈半径 · Shift 内圈跟着缩放',
    'inner': '拖动改内圈半径',
    'rotate': '拖动旋转 · Shift 每次 15°',
    'move': '拖动移动这个形状',
    'pick': '点一下选中这个形状',
    'add': '点线条加一个点',
    'delete': '点一个点删掉它',
    'convert': '点一个点切换尖角 / 平滑 · 从尖角拖出手柄',
    'feather': '拖黄点改羽化的宽度，整圈一起变 · 按住 Shift 只改这一个点',
    'feather_drag': '往外拖更柔和，拖回线上就没有羽化 · 按住 Shift 只改这一个点',
    'no_points': '这个形状不是钢笔路径：先在卡片上「转为钢笔路径」',
    'rect': '拖出矩形 · Shift 正方形 · Alt 从中心 · 点一下放默认大小',
    'ellipse': '拖出椭圆 · Shift 正圆 · Alt 从中心 · 点一下放默认大小',
    'star': '拖出星形 · Alt 从中心 · 点一下放默认大小',
}
BUTTONS = (('back', '撤一个点', 'Backspace：去掉最后一个点'), ('cancel', '取消', '不要这条正在画的路径'),
           ('done', '完成', '回车：就这样结束，路径不闭合'))


# ---------------------------------------------------------------- glyphs (the draft's Font Awesome 5 solid icons)
_GLYPH_FONTS = {}


def _glyph_font(size):
    found = _GLYPH_FONTS.get(size)
    if found is None:
        import qtawesome as qta
        found = _GLYPH_FONTS[size] = qta.font('fa5s', size)
    return found


def draw_glyph(painter, name, rect, colour, size=16):
    """Tool ``name``'s glyph, ``size`` px, in the middle of ``rect``."""
    import qtawesome as qta
    painter.save()
    painter.setFont(_glyph_font(size))
    painter.setPen(colour)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, qta.charmap(ICONS[name]))
    painter.restore()


def ui_font(size, bold=False):
    """The interface face (the bundled 思源黑体 Medium, Heavy when ``bold``) at ``size`` px, whatever font the
    widget or the painter has."""
    font = QFont()
    font.setFamilies(list(UI_FONT_FAMILIES))
    font.setPixelSize(size)
    return weighted_font(font, QFont.Weight.ExtraBold if bold else QFont.Weight.Medium)


def soft_shadow(painter, rect, radius, offset=4., spread=8., strength=.45):
    """A soft drop shadow under ``rect`` (rounded by ``radius``), ``offset`` down: rings of falling darkness."""
    steps = max(1, round(spread))
    alpha = 1.-(1.-strength)**(1./steps)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, max(1, round(255*alpha))))
    for step in range(1, steps+1):
        grow = spread*step/steps
        painter.drawRoundedRect(rect.adjusted(-grow, offset-grow, grow, offset+grow), radius+grow, radius+grow)
    painter.restore()


# ---------------------------------------------------------------- the pen cursors
_CURSORS = {}
_HOT_SPOT = (2, 23)                     # the nib's tip in the 40 × 40 cursor picture


def _nib():
    """The draft's pen nib (``penCursor``), tip at (0, 0), body up and to the right."""
    shape = QPainterPath()
    shape.moveTo(0, 0)
    for x, y in ((5, -16), (11, -21), (21, -11), (16, -5)):
        shape.lineTo(x, y)
    shape.closeSubpath()
    return shape


def pen_cursor(badge='', ratio=1.):
    """The white pen nib, tip on the hot spot, with a teal badge below it for what a click does:
    'close' ○, 'add' +, 'delete' −, 'convert' ^, '' none."""
    ratio = max(1., float(ratio))
    key = badge, round(ratio, 2)
    found = _CURSORS.get(key)
    if found is not None:
        return found
    side = 40
    pixmap = QPixmap(round(side*ratio), round(side*ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(*_HOT_SPOT)
    painter.setPen(QPen(DARK, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(WHITE)
    painter.drawPath(_nib())
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(DARK)
    painter.drawEllipse(QPointF(9, -9), 2., 2.)
    if badge:
        centre = QPointF(14, 6)
        painter.setPen(QPen(DARK, 1.5))
        painter.setBrush(PEN)
        painter.drawEllipse(centre, 8.5, 8.5)
        mark = QPen(DARK, 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(mark)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if badge == 'close':
            mark.setWidthF(1.7)
            painter.setPen(mark)
            painter.drawEllipse(centre, 4.5, 4.5)
        elif badge in ('add', 'delete'):
            painter.drawLine(centre-QPointF(4.2, 0), centre+QPointF(4.2, 0))
            if badge == 'add':
                painter.drawLine(centre-QPointF(0, 4.2), centre+QPointF(0, 4.2))
        elif badge == 'convert':
            painter.drawPolyline(QPolygonF([centre+QPointF(-4, 2.2), centre+QPointF(0, -2.4), centre+QPointF(4, 2.2)]))
    painter.end()
    found = _CURSORS[key] = QCursor(pixmap, *_HOT_SPOT)
    return found


# ---------------------------------------------------------------- the marks on the picture (screen pixels)
def box_handle(painter, spot, live=False):
    """A size handle: a white 12 × 12 square, rounded 2.5, dark green edge; sage under the pointer or dragged."""
    painter.setPen(QPen(ON_SEL, 1.5))
    painter.setBrush(SEL if live else WHITE)
    painter.drawRoundedRect(QRectF(spot.x()-6, spot.y()-6, 12, 12), 2.5, 2.5)


def ring_dot(painter, spot, live=False):
    """A corner-radius or rotation dot: dark inside a yellow ring; all yellow under the pointer or dragged."""
    painter.setPen(QPen(YELLOW, 2.))
    painter.setBrush(YELLOW if live else QColor('#1d1b18'))
    painter.drawEllipse(spot, 5.5, 5.5)


def centre_cross(painter, spot):
    cross = QPainterPath()
    cross.moveTo(spot.x()-7, spot.y())
    cross.lineTo(spot.x()+7, spot.y())
    cross.moveTo(spot.x(), spot.y()-7)
    cross.lineTo(spot.x(), spot.y()+7)
    painter.setPen(QPen(QColor(255, 255, 255, 191), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(cross)


def pen_vertex(painter, spot, smooth=False, filled=False, big=False):
    """A pen vertex: a square corner (11 px, rounded 2) or a round smooth point (r 5.5), dark inside a 2 px
    teal edge; ``filled`` (chosen, or the last one drawn) all teal; ``big`` (under the pointer) 14 px."""
    half = 7. if big else 5.5
    painter.setPen(QPen(PEN, 2.))
    painter.setBrush(PEN if filled else DARK)
    if smooth:
        painter.drawEllipse(spot, half, half)
    else:
        painter.drawRoundedRect(QRectF(spot.x()-half, spot.y()-half, 2*half, 2*half), 2., 2.)


def _dim_vertex(painter, spot, smooth):
    painter.setPen(QPen(PEN_DIM, 1.5))
    painter.setBrush(QColor(20, 18, 16, 190))
    if smooth:
        painter.drawEllipse(spot, 3.5, 3.5)
    else:
        painter.drawRoundedRect(QRectF(spot.x()-3.5, spot.y()-3.5, 7, 7), 1.5, 1.5)


def pen_knob(painter, spot, live=False):
    """The end of a pen handle: a white dot (r 4.5) with a teal edge; teal and bigger under the pointer."""
    radius = 5.5 if live else 4.5
    painter.setPen(QPen(PEN, 1.5))
    painter.setBrush(PEN if live else WHITE)
    painter.drawEllipse(spot, radius, radius)


def _line(painter, path, colour=PEN, width=1.5, dashed=False):
    pen = QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
    if dashed:                          # the draft's 6 5 dashes (Qt counts them in line widths)
        pen.setDashPattern([6./width, 5./width])
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)


# ---------------------------------------------------------------- the pen's marks on the picture
def paint_pens(editor, painter, space):
    """The pen paths of the chosen shape: the active one in teal with its vertices and shown handles, the others dim."""
    active = None if editor.local else editor.current     # a new draft is the active path while it is drawn
    for index, path in editor.pens.items():
        if index == active:
            continue
        _line(painter, space.transform.map(qpath(path)), PEN_DIM, 1.)
        for row in path['pts']:
            _dim_vertex(painter, space.point(row[0], row[1]), not corner(row))
    path = editor.pens.get(active)
    if path is not None:
        _line(painter, space.transform.map(qpath(path)))
    if editor.local:
        _line(painter, space.transform.map(qpath(dict(closed=False, pts=editor.local))))
    _paint_ahead(editor, painter, space)
    _paint_handles(editor, painter, space)
    points = editor._drawn() if editor.drawing else (path['pts'] if path is not None else [])
    for vertex, row in enumerate(points):
        spot = space.point(row[0], row[1])
        if editor.drawing and vertex == 0 and len(points) >= 2:     # the first vertex closes the path
            _close_ring(painter, spot, editor.hover == ('close',))
        live = editor.hover == ('vertex', editor.current, vertex)
        filled = vertex == editor.selected if not editor.drawing else vertex == len(points)-1
        pen_vertex(painter, spot, not corner(row), filled, live)


def _close_ring(painter, spot, closing):
    """The dashed ring round the first vertex while drawing; solid, tinted and a little bigger when a click closes."""
    if closing:
        painter.setPen(QPen(PEN, 2.5))
        painter.setBrush(QColor(127, 211, 196, 64))
        painter.drawEllipse(spot, 14., 14.)
        return
    ring = QPen(PEN, 2., Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap)
    ring.setDashPattern([2., 1.5])      # 4 px on, 3 off
    painter.setPen(ring)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(spot, 13., 13.)


def _paint_ahead(editor, painter, space):
    """While drawing: the dashed line from the last vertex to the pointer."""
    points = editor._drawn() if editor.drawing else []
    if not points or editor.pointer is None or editor.drag is not None:
        return
    last = points[-1]
    ahead = QPainterPath()
    ahead.moveTo(space.point(last[0], last[1]))
    target = space.point(*editor.pointer)
    ahead.cubicTo(space.point(last[4], last[5]), target, target)
    _line(painter, ahead, PEN, 2., dashed=True)


def _paint_handles(editor, painter, space):
    points = editor._drawn() if editor.drawing else (editor.pens.get(editor.current) or {}).get('pts', [])
    live = None
    if editor.hover and editor.hover[0] == 'handle':
        live = editor.hover[2:4]
    if editor.drag is not None and editor.drag['kind'] == 'handle':
        live = (editor.drag['index'], editor.drag['side'])
    stick = QColor(PEN)
    stick.setAlphaF(.9)
    for vertex, side in editor._shown_handles():
        row = points[vertex]
        centre, spot = space.point(row[0], row[1]), space.point(row[side], row[side+1])
        painter.setPen(QPen(stick, 1.5))
        painter.drawLine(centre, spot)
        pen_knob(painter, spot, live == (vertex, side))


# ---------------------------------------------------------------- a piece on the picture
class OnPicture(QWidget):
    """A child of the scene that the player shows through an overlay slot of its own (see the module notes)."""
    SLOT = COLUMN_SLOT

    def __init__(self, scene, tools):
        super().__init__(scene)
        self.tools = tools
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.hot = self.down = None
        self.published = False
        self._shown = None              # the look last shown
        self._tries = 0
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(60)
        self._retry.timeout.connect(self._publish)
        self.hide()

    def video(self):
        scene = self.parentWidget()
        return scene.parentWidget() if scene is not None else None

    def box(self):
        """The piece itself; the margin around it is its shadow's."""
        left, top, right, bottom = SHADOW
        return QRectF(self.rect()).adjusted(left, top, -right, -bottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMask(QRegion(self.box().toAlignedRect()))      # the shadow's margin is the picture's: clicks go through

    def mirrored(self):
        return callable(getattr(self.video(), 'publish_compositor_overlay', None))

    def look(self):
        return self.hot, self.down

    def draw(self, painter):
        raise NotImplementedError

    def picture(self):
        ratio = max(1., float(self.devicePixelRatioF()))
        image = QImage(max(1, round(self.width()*ratio)), max(1, round(self.height()*ratio)), QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self.draw(painter)
        painter.end()
        return image

    def show_look(self, force=False):
        """Put the current look on the picture when it changed (published to the player, or repainted)."""
        if not self.isVisible():
            return
        look = self.look(), self.geometry().getRect(), self.devicePixelRatioF()
        if look == self._shown and not force:
            return
        self._shown = look
        if self.mirrored():
            self._tries = 0
            self._publish()
        else:
            self.update()

    def _publish(self):
        video = self.video()
        if video is None or not self.isVisible():
            return
        image = self.picture()
        rect = QRect(self.mapTo(video, QPoint(0, 0)), self.size())
        try:
            done = bool(video.publish_compositor_overlay(self.SLOT, image, rect, source_bounds=image.rect(),
                                                         context={'caller': 'ShapeCanvasTools'}))
        except (RuntimeError, OSError):
            done = False
        if done:
            self.published = True
        elif self._tries < 3:           # both buffers of the slot still being read: once more, soon
            self._tries += 1
            self._retry.start()

    def lost(self):
        """The player dropped every overlay (another file): publish again."""
        video = self.video()
        return self.published and self.SLOT not in getattr(video, '_active_compositor_overlays', {self.SLOT})

    def _unpublish(self):
        self._retry.stop()
        self._shown = None
        if not self.published:
            return
        self.published = False
        remove = getattr(self.video(), 'remove_compositor_overlay', None)
        if callable(remove):
            remove(self.SLOT, force=True)

    def hideEvent(self, event):
        self._unpublish()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._shown = None
        QTimer.singleShot(0, self.show_look)

    def paintEvent(self, event):
        if self.mirrored():             # the player shows the published picture; Qt's would be covered
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            self.draw(painter)
        finally:
            painter.end()

    def leaveEvent(self, event):
        if self.hot is not None:
            self.hot = None
            self.show_look()
        super().leaveEvent(event)

    # the cells: (key, QRectF) in widget pixels
    def cells(self):
        return []

    def cell_at(self, point):
        return next((key for key, rect in self.cells() if rect.contains(point)), None)

    def mouseMoveEvent(self, event):
        hot = self.cell_at(event.position())
        if hot != self.hot:
            self.hot = hot
            self.setCursor(Qt.CursorShape.PointingHandCursor if hot is not None else Qt.CursorShape.ArrowCursor)
            self.show_look()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.down = self.cell_at(event.position())
            self.show_look()
        event.accept()

    def mouseReleaseEvent(self, event):
        down, self.down = self.down, None
        if event.button() == Qt.MouseButton.LeftButton and down is not None and self.cell_at(event.position()) == down:
            self.clicked(down)
        self.show_look()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()

    def clicked(self, key):
        pass

    def tip(self, key):
        return ''

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            key = self.cell_at(QPointF(event.pos()))
            text = self.tip(key) if key is not None else ''
            if text:
                rect = next(rect for name, rect in self.cells() if name == key).toAlignedRect()
                QToolTip.showText(event.globalPos(), tr(text), self, rect)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)


class ToolColumn(OnPicture):
    """图层 | 选择 · 钢笔 · 加点 · 删点 · 转换点 | 矩形 · 椭圆 · 星形, at the left of the frame (the draft's ``.strip``)."""
    SLOT = COLUMN_SLOT
    WIDTH, BORDER, PAD, GAP, SEPARATOR = 52., 1., 5., 3., 7.    # a separator: its line and 3 px above and below
    TALLEST, LABELLED, SHORTEST = 46., 38., 22.                 # tile heights: the draft's, the least with a key letter
    ENTRIES = (*TOOLS, NEW_TEXT)            # a text layer's column has its own (text_canvas_editor)

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('shapeToolColumn')
        self.cell = self.TALLEST

    def _fixed(self):
        """(the box's height without its tiles, the number of tiles)."""
        separators = sum(1 for entry in self.ENTRIES if entry is None)
        count = len(self.ENTRIES)-separators
        return 2*(self.BORDER+self.PAD)+(count-1)*self.GAP+separators*(self.SEPARATOR+self.GAP), count

    def cell_for(self, room):
        """The tile height for a box at most ``room`` px high."""
        fixed, count = self._fixed()
        return float(max(self.SHORTEST, min(self.TALLEST, math.floor((room-fixed)/count))))

    def fit(self, room):
        """(width, height) of the column whose box fits ``room`` px high, its shadow's margin included."""
        self.cell = self.cell_for(room)
        fixed, count = self._fixed()
        left, top, right, bottom = SHADOW
        return round(self.WIDTH+left+right), round(fixed+count*self.cell+top+bottom)

    def cells(self):
        box = self.box()
        inset = self.BORDER+self.PAD
        found, top = [], box.top()+inset
        for entry in self.ENTRIES:
            if entry is None:
                top += self.SEPARATOR+self.GAP
                continue
            found.append((entry[0], QRectF(box.left()+inset, top, box.width()-2*inset, self.cell)))
            top += self.cell+self.GAP
        return found

    def look(self):
        return self.hot, self.down, self.tools.editor.tool, self.cell

    def tip(self, key):
        return next(entry[3] for entry in self.ENTRIES if entry and entry[0] == key)

    def clicked(self, key):
        self.tools.choose(key)

    def draw(self, painter):
        box = self.box()
        soft_shadow(painter, box, 12.)
        painter.setPen(QPen(EDGE, 1.))
        painter.setBrush(PANEL)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 11.5, 11.5)
        tool = self.tools.editor.tool
        labelled = self.cell >= self.LABELLED
        letters = QFont()
        letters.setFamilies(list(MONO_FONT_FAMILIES))
        letters.setPixelSize(10)
        letters.setWeight(QFont.Weight.DemiBold)
        cells = dict(self.cells())
        inset = self.BORDER+self.PAD
        last = None
        for entry in self.ENTRIES:
            if entry is None:               # 3 px under the tile above, as the draft's ``.sep``
                y = cells[last].bottom()+self.GAP+3.5
                painter.setPen(QPen(EDGE, 1.))
                painter.drawLine(QPointF(box.left()+inset+4, y), QPointF(box.right()-inset-4, y))
                continue
            key, shortcut = entry[0], entry[2]
            rect = cells[key]
            last = key
            chosen = key == tool
            if chosen or key in (self.hot, self.down):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(SEL if chosen else (DOWN if key == self.down else HOT))
                painter.drawRoundedRect(rect, 9., 9.)
            colour = ON_SEL if chosen else TEXT
            if labelled and shortcut:       # the glyph, 2 px, the key letter: in the middle of the tile
                top = rect.top()+(rect.height()-31.)/2
                draw_glyph(painter, key, QRectF(rect.left(), top, rect.width(), 16.), colour, 16)
                painter.setFont(letters)
                painter.setPen(ON_SEL if chosen else MUTED)
                painter.drawText(QRectF(rect.left(), top+18., rect.width(), 13.), Qt.AlignmentFlag.AlignCenter, shortcut)
            else:
                draw_glyph(painter, key, rect, colour, 16 if rect.height() >= 28 else 14)


class HintBar(OnPicture):
    """One line of help along the top of the frame (the draft's ``.cv-pill``): the tool's glyph and name, then
    the hint; while a pen path is drawn, the pen's bar (``.mode``) with 撤一个点 / 取消 / 完成."""
    SLOT = HINT_SLOT
    LINE, GAP, BUTTON = 19., 10., 28.

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('shapeHintBar')
        self.text = ''
        self.title = ''
        self.tool = None
        self.buttons = False
        self._layout = ()

    def _font(self, bold=False):
        return ui_font(13, bold)

    def _edge(self):
        return 1.5 if self.buttons else 1.

    def set_content(self, title, text, buttons, room, tool=None):
        """What the bar says; returns its (width, height) for a box at most ``room`` pixels across."""
        self.title, self.text, self.buttons, self.tool = tr(title), tr(text), bool(buttons), tool
        plain, bold = QFontMetricsF(self._font()), QFontMetricsF(self._font(True))
        left, top, right, bottom = SHADOW
        edge, gap = self._edge(), self.GAP
        pad_left, pad_right, pad_v = (14., 6., 5.) if self.buttons else (14., 14., 6.)
        height = 2*(edge+pad_v)+(self.BUTTON if self.buttons else self.LINE)
        middle = top+height/2
        x = left+edge+pad_left
        parts = []
        if tool in ICONS:
            parts.append(('icon', QRectF(x, middle-8, 15., 16.)))
            x += 15.+gap
        if self.title:
            width = bold.horizontalAdvance(self.title)
            parts.append(('title', QRectF(x, top, width, height)))
            x += width+gap
        labels = [tr(label) for _key, label, _tip in BUTTONS] if self.buttons else []
        button_widths = [bold.horizontalAdvance(label)+20. for label in labels]
        space = max(40., room-(x-left)-sum(width+gap for width in button_widths)-pad_right-edge)
        if self.text:                   # the pill: the hint's parts with a muted dot between; the pen's bar: one line
            pieces = [self.text] if self.buttons else [piece.strip() for piece in self.text.split('·') if piece.strip()]
            dot = 4.                    # the muted dot between two parts (drawn, not the font's '·')
            used = 0.
            for index, piece in enumerate(pieces):
                lead = dot+2*gap if index else 0.
                width = plain.horizontalAdvance(piece)
                whole = used+lead+width <= space
                if not whole:           # this part cut short, the rest left out
                    piece = plain.elidedText(piece, Qt.TextElideMode.ElideRight, space-used-lead)
                    if piece in ('', '…'):
                        break
                    width = plain.horizontalAdvance(piece)
                if index:
                    parts.append(('dot', QRectF(x, top, dot, height)))
                    x += dot+gap
                parts.append(('text', QRectF(x, top, width, height), piece))
                x += width+gap
                used += lead+width
                if not whole:
                    break
        for (key, _label, _tip), width in zip(BUTTONS, button_widths):
            parts.append((key, QRectF(x, middle-self.BUTTON/2, width, self.BUTTON)))
            x += width+gap
        self._layout = tuple(parts)
        box_right = (x-gap if parts else x)+pad_right+edge
        return round(max(box_right-left, 60.)+left+right), round(top+height+bottom)

    def cells(self):
        return [(part[0], part[1]) for part in self._layout if part[0] in ('back', 'cancel', 'done')]

    def look(self):
        return (self.hot, self.down, self.tool, self.title, self.text, self.buttons,
                self._layout and self._layout[-1][1].getRect())

    def tip(self, key):
        return next(tip for name, _label, tip in BUTTONS if name == key)

    def clicked(self, key):
        self.tools.button(key)

    def draw(self, painter):
        box = self.box()
        mode = self.buttons
        radius = box.height()/2
        soft_shadow(painter, box, radius, 5. if mode else 4.)
        edge = self._edge()
        painter.setPen(QPen(PEN if mode else EDGE, edge))
        painter.setBrush(MODE if mode else PILL)
        inner = box.adjusted(edge/2, edge/2, -edge/2, -edge/2)
        painter.drawRoundedRect(inner, inner.height()/2, inner.height()/2)
        labels = {key: tr(label) for key, label, _tip in BUTTONS}
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextDontClip
        for part in self._layout:
            key, rect = part[0], part[1]
            if key == 'icon':
                draw_glyph(painter, self.tool, rect, PEN if mode else SEL_TEXT, 13)
            elif key == 'title':
                painter.setFont(self._font(True))
                painter.setPen(TEXT if mode else SEL_TEXT)
                painter.drawText(rect, left, self.title)
            elif key == 'text':
                painter.setFont(self._font())
                painter.setPen(TEXT2 if mode else TEXT)
                painter.drawText(rect, left, part[2])
            elif key == 'dot':
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(MUTED)
                painter.drawEllipse(QPointF(rect.center().x(), rect.center().y()+.5), 1.6, 1.6)
            else:
                done = key == 'done'
                ground = QColor(PEN if done else BUTTON)
                if key == self.down:
                    ground = ground.darker(120)
                elif key == self.hot:
                    ground = ground.lighter(115 if done else 130)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ground)
                painter.drawRoundedRect(rect, rect.height()/2, rect.height()/2)
                painter.setFont(self._font(True))
                painter.setPen(ON_PEN if done else TEXT)
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, labels[key])


# ---------------------------------------------------------------- the pen's first-time bubble
COACH_TIMES = 3                         # it comes the first three times a path is drawn (the draft: 第 2 次 / 共 3 次)
COACH_STEPS = ('点一下：放一个角点', '按住拖：拉出曲线', '点起点圆圈闭合，或按 Enter 结束')
COACH_PAPER, COACH_INK, COACH_DONE = QColor('#fbf5e6'), QColor('#2a2622'), QColor('#8a8370')
COACH_TICK, COACH_ON_TICK, COACH_NOW = QColor('#8fb98c'), QColor('#1d2a1d'), QColor('#e07a5f')
_COACH = {}                             # uses and off, read once from QSettings


def _coach_store():
    from PySide6 import QtCore          # looked up at call time: the tests' isolated QSettings
    return QtCore.QSettings('2ByteASR', '2ByteASR')


def coach_state():
    """(times shown and finished, turned off with 不再提示)."""
    if 'uses' not in _COACH:
        store = _coach_store()
        try:
            _COACH['uses'] = int(store.value('studio/shape_pen_coach_uses', 0) or 0)
        except (TypeError, ValueError):
            _COACH['uses'] = 0
        _COACH['off'] = str(store.value('studio/shape_pen_coach_off', 'false')).lower() in ('true', '1')
    return _COACH['uses'], _COACH['off']


def coach_due():
    uses, off = coach_state()
    return not off and uses < COACH_TIMES


def coach_used():
    uses, _off = coach_state()
    _COACH['uses'] = uses + 1
    _coach_store().setValue('studio/shape_pen_coach_uses', uses + 1)


def coach_turned_off():
    coach_state()
    _COACH['off'] = True
    _coach_store().setValue('studio/shape_pen_coach_off', True)


def coach_progress(editor):
    """(steps done: a vertex placed, a curve pulled) for the path being drawn."""
    points = editor._drawn() if editor.drawing else []
    curved = any(abs(row[2] - row[0]) + abs(row[3] - row[1]) + abs(row[4] - row[0]) + abs(row[5] - row[1]) > .5
                 for row in points)
    return len(points) >= 1, curved


class CoachBubble(OnPicture):
    """The draft's ``.coach``: three steps of drawing a path, ticked as they are done, at the frame's lower
    left. Only 不再提示 takes the mouse; the rest of it lets clicks through to the pen."""
    SLOT = COACH_SLOT
    WIDTH = 250.
    STEPS = COACH_STEPS

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('shapePenCoach')
        self.done = (False, False)
        self.uses = 0
        self._layout = None

    def set_state(self, done, uses):
        self.done, self.uses = tuple(done), uses
        return self.size_for()

    def _fonts(self):
        return ui_font(14, True), ui_font(13), ui_font(13, True), ui_font(11)

    def size_for(self):
        """Lays the bubble out; its (width, height) with the shadow's margin."""
        title_font, plain, bold, small = self._fonts()
        left, top, right, bottom = SHADOW
        pad_x, pad_top, pad_bottom, circle, gap = 12., 10., 11., 18., 8.
        x, y = left + pad_x, top + pad_top
        inner = self.WIDTH - 2 * pad_x
        title_h = QFontMetricsF(title_font).height()
        rows = [('title', QRectF(x, y, inner, title_h))]
        y += title_h + 4.
        now = self.now()
        for index, words in enumerate(self.STEPS):
            font = bold if index == now else plain
            text_w = inner - circle - gap
            box = QFontMetricsF(font).boundingRect(QRectF(0, 0, text_w, 200.), int(Qt.TextFlag.TextWordWrap), tr(words))
            height = max(circle + 2., box.height())
            rows.append(('step', index, QRectF(x, y + (height - circle) / 2 - 1., circle, circle),
                         QRectF(x + circle + gap, y, text_w, height)))
            y += height + 4.
        foot_h = QFontMetricsF(small).height()
        y += 3.
        off_w = QFontMetricsF(small).horizontalAdvance(tr('不再提示')) + 8.
        rows.append(('off', QRectF(x - 4., y - 2., off_w, foot_h + 4.)))
        rows.append(('count', QRectF(x, y, inner, foot_h)))
        y += foot_h + pad_bottom
        self._layout = rows
        return round(self.WIDTH + left + right), round(y + bottom)

    def title(self):
        return tr('第一次用钢笔' if self.uses == 0 else '画一条路径')

    def count(self):
        return tr('第 {number} 次 / 共 {total} 次', number=self.uses + 1, total=COACH_TIMES)

    def now(self):
        return next((index for index, done in enumerate(self.done) if not done), len(self.done))

    def cells(self):
        return [(row[0], row[1]) for row in self._layout or () if row[0] == 'off']

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        cell = next((rect for key, rect in self.cells()), None)       # only 不再提示 takes the mouse
        self.setMask(QRegion(cell.toAlignedRect()) if cell is not None else QRegion(0, 0, 1, 1))

    def look(self):
        return self.hot, self.down, self.done, self.uses

    def tip(self, key):
        return '以后画路径不再出这个提示'

    def clicked(self, key):
        if key == 'off':
            self.tools.coach_off()

    def draw(self, painter):
        if not self._layout:
            return
        box = self.box()
        soft_shadow(painter, box, 12., 6., 10., .55)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(COACH_PAPER)
        painter.drawRoundedRect(box, 12., 12.)
        title_font, plain, bold, small = self._fonts()
        now = self.now()
        wrap = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
        for row in self._layout:
            key = row[0]
            if key == 'title':
                painter.setFont(title_font)
                painter.setPen(COACH_INK)
                painter.drawText(row[1], Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.title())
            elif key == 'step':
                index, circle, text = row[1], row[2], row[3]
                done = index < len(self.done) and self.done[index]
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(COACH_TICK if done else COACH_NOW if index == now else COACH_INK)
                painter.drawEllipse(circle)
                if done:
                    tick = QPainterPath(QPointF(circle.left() + 5., circle.center().y()))
                    tick.lineTo(circle.left() + 8., circle.center().y() + 3.)
                    tick.lineTo(circle.right() - 4.5, circle.center().y() - 3.5)
                    painter.setPen(QPen(COACH_ON_TICK, 2., Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                        Qt.PenJoinStyle.RoundJoin))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(tick)
                else:
                    painter.setFont(ui_font(11, True))
                    painter.setPen(COACH_PAPER)
                    painter.drawText(circle, Qt.AlignmentFlag.AlignCenter, str(index + 1))
                painter.setFont(bold if index == now else plain)
                painter.setPen(COACH_DONE if done else COACH_INK)
                painter.drawText(text, wrap, tr(self.STEPS[index]))
            elif key == 'off':
                painter.setFont(small)
                painter.setPen(COACH_INK if self.hot == 'off' else COACH_DONE)
                painter.drawText(row[1].adjusted(4., 0., 0., 0.), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                                 tr('不再提示'))
            elif key == 'count':
                painter.setFont(small)
                painter.setPen(COACH_DONE)
                painter.drawText(row[1], Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.count())


# ---------------------------------------------------------------- when they show
class CanvasTools(QObject):
    """The column and the hint bar of one ``ShapePenEditor``; ``follow`` places and shows them."""
    COLUMN, HINT, COACH = ToolColumn, HintBar, CoachBubble      # a text layer brings its own column and bar
    HINT_TOP, UNDER_HINT = 10., 58.     # the hint's box top; the column's box top when it goes under the hint

    def __init__(self, editor, scene):
        super().__init__(scene)
        self.editor = editor
        self.scene = scene
        self.column = self.COLUMN(scene, self)
        self.hint = self.HINT(scene, self)
        self.coach = self.COACH(scene, self)
        self._coach_drawn = 0           # vertices of the path being drawn, as last seen (≥ 2 when it ends: one use)
        self.wanted = False
        self.beside = False             # the column takes the frame's height, beside the hint
        self._state = None
        self._hint_state = None
        self.timer = QTimer(self)
        self.timer.setInterval(FOLLOW_MS)
        self.timer.timeout.connect(self.follow)
        scene.installEventFilter(self)
        signal = getattr(getattr(editor.page, 'video', None), 'playback_state_changed', None)
        if signal is not None:
            signal.connect(self._playback)
        if getattr(scene, '_paused', True):
            self.timer.start()
        QTimer.singleShot(0, self.follow)

    def _playback(self, paused):
        if paused:
            self.timer.start()
            self.follow()
        else:                           # playing: nothing on the picture, nothing looked at
            self.timer.stop()
            self._state = None
            self._apply(False)

    def eventFilter(self, watched, event):
        if watched is self.scene and event.type() in (QEvent.Type.Resize, QEvent.Type.Move) and self.wanted:
            QTimer.singleShot(0, self.follow)
        return False

    def _wanted(self):
        scene, card = self.scene, self.editor.card
        if not getattr(scene, '_paused', True) or not getattr(scene, '_interaction_enabled', True):
            return None
        if getattr(scene, '_space_handle', None) is not None or not scene.isVisible():
            return None
        track, clip = card.target()
        if clip is None or not card.editable(track, clip) or str(getattr(scene, '_selected_clip_id', '')) != clip.id:
            return None
        if scene._selected_layer() is None:
            return None
        return clip.id

    def follow(self):
        """Show, place or hide the pieces; cheap when nothing changed."""
        editor = self.editor
        blocked = editor.blocked()
        if blocked and editor.active:
            editor.stop()
        clip_id = None if blocked else self._wanted()
        state = clip_id, self.scene.width(), self.scene.height(), editor.tool
        if state != self._state:
            self._state = state
            self._apply(clip_id is not None)
        elif self.wanted and (self.column.lost() or self.hint.lost()):
            self.column.show_look(force=True)
            self.hint.show_look(force=True)

    def _apply(self, wanted):
        self.wanted = wanted
        if not wanted:
            self.column.hide()
            self.hint.hide()
            self.coach.hide()
            self._hint_state = None
            return
        height, column = self.scene.height(), self.column
        left, top, _right, bottom = SHADOW
        under = height-self.UNDER_HINT-bottom
        # Under the hint when the tiles keep their key letters there; else the frame's height, beside the hint.
        self.beside = column.cell_for(under) < column.LABELLED
        width, total = column.fit(height-4.-bottom if self.beside else under)
        box_height = total-top-bottom
        box_top = max(4. if self.beside else self.UNDER_HINT, (height-box_height)/2-6.)
        column.setGeometry(round(12.-left), round(box_top-top), width, total)
        if self.column.isHidden():
            self.column.show()
            self.column.raise_()
        self.column.show_look()
        self._hint_state = None
        self.refresh()

    def refresh(self):
        """The tool, the drawing state or the hint changed: the pieces show it."""
        if not self.wanted:
            return
        editor = self.editor
        self.column.show_look()
        self._follow_coach()
        if not editor.active:
            self.hint.hide()
            self._hint_state = None
            return
        title, text, buttons = TITLES.get(editor.tool, ''), editor.hint(), editor.drawing and editor.tool == 'pen'
        state = title, text, buttons, editor.tool, self.scene.width(), self.beside
        if state != self._hint_state:
            self._hint_state = state
            across = self.scene.width()
            room = max(160., across-2*(12.+ToolColumn.WIDTH+10.) if self.beside else across-24.)   # clear of the column
            width, height = self.hint.set_content(title, text, buttons, room, editor.tool)
            self.hint.setGeometry(round((across-width)/2), round(self.HINT_TOP-SHADOW[1]), width, height)
        if self.hint.isHidden():
            self.hint.show()
            self.hint.raise_()
        self.hint.show_look()

    def _follow_coach(self):
        """The first-time bubble: while the pen draws a path, or is about to start one; a path drawn to
        two vertices or more counts as one of its three times."""
        editor = self.editor
        drawing = bool(editor.active and editor.drawing)
        if self._coach_drawn >= 2 and not drawing:
            coach_used()
        self._coach_drawn = len(editor._drawn()) if drawing else 0
        about_to = editor.active and editor.tool == 'pen' and (drawing or editor.want_new or not editor.pens)
        if not (self.wanted and about_to and coach_due()):
            self.coach.hide()
            return
        done = coach_progress(editor)
        uses = coach_state()[0]
        if self.coach.isHidden() or (done, uses) != (self.coach.done, self.coach.uses):
            width, height = self.coach.set_state(done, uses)
            column = self.column.geometry()
            left = column.right() + 6 if self.column.isVisible() else 4
            self.coach.setGeometry(left, max(0, self.scene.height() - height - 6), width, height)
        if self.coach.isHidden():
            self.coach.show()
            self.coach.raise_()
        self.coach.show_look()

    def coach_off(self):
        coach_turned_off()
        self.coach.hide()
        self.scene.setFocus(Qt.FocusReason.OtherFocusReason)

    # ---- what the pieces do
    def choose(self, tool):
        editor = self.editor
        if not editor.set_tool(tool) and tool == NEW_TEXT[0]:
            from .text_canvas_editor import new_text
            new_text(editor.page)
            return
        self.scene.setFocus(Qt.FocusReason.OtherFocusReason)

    def button(self, key):
        editor = self.editor
        if key == 'back':
            editor.take_back()
        elif key == 'cancel':
            editor.cancel_drawing()
        elif key == 'done':
            editor.finish_drawing()
        self.scene.setFocus(Qt.FocusReason.OtherFocusReason)
