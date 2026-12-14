"""路径效果 on the 形状 card (2026-12-11, motion workbench M4; since the user's draft 2 the effects are pictures).

``EffectsPart`` is the lower part of the 形状 page: eight small pictures of what each effect does
(``timeline/shape_operators``), lit while the chosen shape has it; a click puts it on or takes it off, a right
click adds one more of the same. Under them each effect that is on has one row: picture, name, main value as a
slider and a number, ``›`` for the rest of its values, ``✕``; it is dragged by its name to another place (the effects
work in order), a right click switches it off or moves it. Every number has the card's keyframe diamond.

Values are written as the card's other fields do it: a preview while a number is dragged, one undo step when
it is let go, all through ``ShapeCard._edited``. The pictures share the 64 x 34 box of the one-click
animations (``shape_preset_widgets``).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QMenu, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..timeline import content_shapes as cs
from ..timeline import shape_groups as sg
from ..timeline import shape_operators as so
from .mask_draft_kit import font_px, px
from .shape_card_parts import Caption, KeyField, PlainValue, Surface
from .shape_card_widgets import Choice, IconButton, KeyDiamond, Text, ThinSlider, as_label, draw_join, look
from .shape_preset_widgets import BOX_H, BOX_W, DIM, GROUND, YELLOW, PresetTile, _pen
from .shape_style_popover import JOINS

WHAT = dict(repeater='复制成一排或一圈，每份可以转一点、缩一点、淡一点', offset='把轮廓往外扩或往里收', round='把所有尖角磨圆',
            zigzag='把边变成锯齿或波浪', pucker='把边往里吸成尖刺，或往外鼓成花瓣', twist='绕着中心拧一拧',
            wiggle='让边缘随意抖动', merge='几条路径相加、相减、相交', wave='沿水平、垂直或路径方向起伏', roughen='让边缘变得粗糙',
            bend='把整组轮廓弯成弧形', mirror='沿轴翻转复制或绕中心排成一圈', scatter='打散中继器的每一份', trim_op='在这一步修剪路径')
# One number of an effect: (field, label, lowest, highest, decimals, unit, shown / stored, what it is).
MAIN = {
    'repeater': ('copies', '份数', 0, so.MAX_COPIES, 0, '', 1., '一共几份，最多 1000'),
    'offset': ('amount', '距离', -10000, 10000, 1, 'px', 1., '往外扩多少，负数是往里收'),
    'round': ('radius', '半径', 0, 10000, 1, 'px', 1., '尖角磨到多圆'),
    'zigzag': ('size', '大小', -10000, 10000, 1, 'px', 1., '锯齿有多高'),
    'pucker': ('amount', '程度', -100, 100, 0, '%', 100., '负数往里吸，正数往外鼓'),
    'twist': ('angle', '角度', -36000, 36000, 0, '°', 1., '中心拧过多少度，越往外越少'),
    'wave': ('size', '振幅', 0, 10000, 1, 'px', 1., '波峰有多高'),
    'roughen': ('size', '大小', 0, 10000, 1, 'px', 1., '边缘起伏的幅度'),
    'bend': ('amount', '弯曲', -100, 100, 1, '%', 100., '正值向上拱，负值向下弯'),
    'mirror': ('angle', '角度', -36000, 36000, 1, '°', 1., '对称轴的旋转角度'),
    'scatter': ('x', '横向', 0, 100000, 1, 'px', 1., '左右散布的最远距离'),
    'trim_op': ('end', '终点', 0, 100, 1, '%', 100., '路径结束的位置'),
    'wiggle': ('size', '大小', 0, 10000, 1, 'px', 1., '最多抖出去多远'),
}
# what the slider of the main value covers (shown units); the number takes any value
SLIDES = dict(repeater=(0, 20), offset=(-100, 100), round=(0, 200), zigzag=(0, 100), pucker=(-100, 100), twist=(-360, 360), wiggle=(0, 100),
              wave=(0, 100), roughen=(0, 100), bend=(-100, 100), mirror=(-180, 180), scatter=(0, 300), trim_op=(0, 100))
# an effect's name before a value's, where room is short (the keyframe tracks)
SHORT = dict(repeater='中继', offset='偏移', round='圆角', zigzag='锯齿', pucker='胀缩', twist='扭转', wiggle='摆动', merge='合并',
             wave='波浪', roughen='毛边', bend='弯曲', mirror='镜像', scatter='散射', trim_op='修剪')
REST = {
    'repeater': (('x', '右移', -100000, 100000, 1, 'px', 1., '每一份比前一份往右多少'),
                 ('y', '下移', -100000, 100000, 1, 'px', 1., '每一份比前一份往下多少'),
                 ('scale_x', '宽', -10000, 10000, 1, '%', 100., '每一份的宽是前一份的多少'),
                 ('scale_y', '高', -10000, 10000, 1, '%', 100., '每一份的高是前一份的多少'),
                 ('rotation', '旋转', -36000, 36000, 1, '°', 1., '每一份比前一份多转多少'),
                 ('offset', '错开', -1000, 1000, 1, '份', 1., '整排往后挪几份；打上关键帧就会一直往前走'),
                 ('anchor_x', '圆心右', -100000, 100000, 1, 'px', 1., '旋转和缩放绕着哪一点：从形状中间往右多少'),
                 ('anchor_y', '圆心下', -100000, 100000, 1, 'px', 1., '旋转和缩放绕着哪一点：从形状中间往下多少'),
                 ('start_opacity', '首份', 0, 100, 0, '%', 100., '第一份有多实（0 是全透明）'),
                 ('end_opacity', '末份', 0, 100, 0, '%', 100., '最后一份有多实（0 是全透明）')),
    'offset': (('copies', '圈数', 1, 100, 0, '', 1., '画几圈，每圈再扩一次'),
               ('miter', '尖角限制', 1, 100, 1, '×', 1., '尖角太长时切平')),
    'zigzag': (('ridges', '每段', 0, 1000, 0, '折', 1., '每一段边上折几下'),),
    'twist': (('center_x', '中心右', -100000, 100000, 1, 'px', 1., '绕哪一点拧：从形状中间往右多少'),
              ('center_y', '中心下', -100000, 100000, 1, 'px', 1., '绕哪一点拧：从形状中间往下多少')),
    'wiggle': (('detail', '细密', 0, 1000, 1, '', 1., '每段边上抖动的点有多密'),
               ('speed', '快慢', 0, 100, 1, '次/秒', 1., '一秒变几次，0 是不动'),
               ('correlation', '整齐', 0, 100, 0, '%', 100., '旁边的点一起动的程度，100 % 是整个形状一起晃'),
               ('phase', '相位', -36000, 36000, 0, '°', 1., '从抖动的哪一处开始；快慢是 0 时可以自己打关键帧'),
               ('seed', '花样', 0, 99999, 0, '', 1., '换一个数就换一种抖法')),
}
_CENTRE = (('center_x', '中心右', -100000, 100000, 1, 'px', 1., '从形状中间往右多少'),
           ('center_y', '中心下', -100000, 100000, 1, 'px', 1., '从形状中间往下多少'))
_SEED = ('seed', '种子', 0, 99999, 0, '', 1., '用同一个种子可以重现相同效果')
_PHASE = ('phase', '相位', -36000, 36000, 1, '°', 1., '改变起始相位')
REST.update(
    wave=(('wavelength', '波长', .1, 100000, 1, 'px', 1., '两个波峰之间的距离'), _PHASE,
          ('speed', '速度', -100, 100, 1, '次/秒', 1., '每秒移动几个波长')),
    roughen=(('detail', '密度', 1, 1000, 0, '', 1., '每段边上的采样点数'), _SEED, _PHASE),
    bend=(('horizontal', '水平', -100, 100, 1, '%', 100., '水平畸变'), ('vertical', '垂直', -100, 100, 1, '%', 100., '垂直畸变'), *_CENTRE),
    mirror=(*_CENTRE, ('count', '径向份数', 2, 100, 0, '', 1., '径向模式下一圈有几份')),
    scatter=(('y', '纵向', 0, 100000, 1, 'px', 1., '上下散布的最远距离'),
             ('rotation', '旋转', 0, 36000, 1, '°', 1., '随机旋转角度范围'),
             ('scale', '缩放', 0, 100, 1, '%', 100., '随机缩放变化范围'), _SEED),
    trim_op=(('start', '起点', 0, 100, 1, '%', 100., '路径开始的位置'),
             ('offset', '偏移', -360000, 360000, 1, '°', 360., '沿路径移动，360 度是一圈')))
# One choice of an effect: (field, label, ((value, words, what it is), ...)).
CHOICES = {
    'repeater': ('above', '次序', ((False, '新的在下', '后面的份画在原来的下面'), (True, '新的在上', '后面的份画在原来的上面'))),
    'offset': ('join', '拐角', tuple((value, '', tip) for value, tip in JOINS)),
    'zigzag': ('smooth', '折角', ((False, '尖', '锯齿'), (True, '圆', '波浪'))),
    'wave': ('direction', '方向', (('horizontal', '水平', '沿水平方向'), ('vertical', '垂直', '沿垂直方向'), ('path', '路径', '沿路径方向'))),
    'waveform': ('waveform', '波形', (('sine', '正弦', '正弦波'), ('triangle', '三角', '三角波'), ('square', '方波', '方波'))),
    'roughen': ('smooth', '线条', ((False, '尖', '折线'), (True, '圆', '平滑的曲线'))),
    'mirror': ('mode', '模式', (('horizontal', '左右', '左右镜像'), ('vertical', '上下', '上下镜像'), ('radial', '径向', '径向旋转复制'))),
    'trim_op': ('mode', '模式', (('simultaneous', '同时', '同时修剪'), ('individual', '逐条', '按顺序逐条修剪'))),
    'wiggle': ('smooth', '线条', ((False, '尖', '折线'), (True, '圆', '平滑的曲线'))),
}
MODES = (('add', '相加：连成一片'), ('subtract', '相减：第一条减去后面的'), ('intersect', '相交：只留都盖住的地方'),
         ('exclude', '排除：重叠的地方挖空'), ('merge', '不处理重叠，只当成一条路径'))


# ---------------------------------------------------------------- pictures
def _through(points, closed=True):
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    if closed:
        path.closeSubpath()
    return path


def paint_effect(painter, kind):
    """What an effect does, in the 64 x 34 box: yellow the result, dim the shape it was."""
    painter.setBrush(Qt.NoBrush)
    if kind == 'repeater':
        painter.setPen(Qt.NoPen)
        for index, alpha in enumerate((1., .62, .36, .18)):
            tint = QColor(YELLOW)
            tint.setAlphaF(alpha)
            painter.setBrush(tint)
            painter.drawRoundedRect(QRectF(6+13.5*index, 11, 11, 12), 2.5, 2.5)
    elif kind == 'offset':
        painter.setPen(Qt.NoPen)
        painter.setBrush(DIM)
        painter.drawRect(QRectF(22, 12, 20, 10))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(_pen(YELLOW, 2.6))
        painter.drawRoundedRect(QRectF(15, 5, 34, 24), 6, 6)
    elif kind == 'round':
        painter.setPen(_pen(DIM, 2.4))
        painter.drawRect(QRectF(13, 6, 38, 22))
        painter.setPen(_pen(YELLOW, 3))
        painter.drawRoundedRect(QRectF(13, 6, 38, 22), 10, 10)
    elif kind == 'zigzag':
        painter.setPen(_pen(DIM, 2.4))
        painter.drawLine(QPointF(7, 17), QPointF(57, 17))
        painter.setPen(_pen(YELLOW, 3))
        painter.drawPath(_through([(7+50/8*index, 17 if index in (0, 8) else 9 if index % 2 else 25) for index in range(9)],
                                  closed=False))
    elif kind == 'pucker':
        painter.setPen(_pen(DIM, 2.2))
        painter.drawRect(QRectF(21, 6, 22, 22))
        path = QPainterPath(QPointF(16, 3))
        for end in ((48, 3), (48, 31), (16, 31), (16, 3)):
            path.quadTo(QPointF(32, 17), QPointF(*end))
        painter.setPen(Qt.NoPen)
        painter.setBrush(YELLOW)
        painter.drawPath(path)
    elif kind == 'twist':
        painter.setPen(Qt.NoPen)
        painter.setBrush(YELLOW)
        path = QPainterPath()
        for blade in range(4):
            turn = blade*math.pi/2

            def at(radius, angle, turn=turn):
                return QPointF(32+radius*math.cos(angle+turn), 17+radius*math.sin(angle+turn))
            path.moveTo(at(1.5, 0))
            path.quadTo(at(9, .2), at(14, 1.1))
            path.quadTo(at(13, .2), at(9, -.5))
            path.quadTo(at(5, -.5), at(1.5, -.6))
            path.closeSubpath()
        painter.drawPath(path)
        painter.drawEllipse(QPointF(32, 17), 3, 3)
    elif kind == 'wiggle':
        painter.setPen(_pen(DIM, 2.2))
        painter.drawEllipse(QPointF(32, 17), 20, 10.5)
        spread = (1.08, .78, 1.22, .86, 1.12, .74, 1.2, .9, 1.05, .8)
        points = [QPointF(32+20*value*math.cos(index*math.pi/5), 17+10.5*value*math.sin(index*math.pi/5))
                  for index, value in enumerate(spread)]
        path = QPainterPath((points[-1]+points[0])/2)
        for index, point in enumerate(points):
            path.quadTo(point, (point+points[(index+1) % len(points)])/2)
        painter.setPen(_pen(YELLOW, 2.8))
        painter.drawPath(path)
    elif kind in ('wave', 'roughen', 'bend'):
        painter.setPen(_pen(DIM, 2.))
        painter.drawLine(QPointF(7, 20), QPointF(57, 20))
        painter.setPen(_pen(YELLOW, 2.8))
        if kind == 'bend':
            painter.drawArc(QRectF(8, 7, 48, 40), 0, 180*16)
        elif kind == 'wave':
            painter.drawPath(_through([(6+i, 17+9*math.sin(i*.24)) for i in range(53)], closed=False))
        else:
            painter.drawPath(_through([(6+4*i, y) for i, y in enumerate((19, 10, 16, 12, 24, 15, 23, 9, 17, 12, 20, 26, 16, 19))],
                                      closed=False))
    elif kind == 'mirror':
        painter.setPen(_pen(DIM, 1.6))
        painter.drawLine(QPointF(32, 3), QPointF(32, 31))
        painter.setPen(_pen(YELLOW, 2.6))
        for sign in (-1, 1):
            painter.drawPath(_through([(32+sign*x, y) for x, y in ((5, 26), (5, 8), (19, 26))]))
    elif kind == 'scatter':
        painter.setPen(Qt.NoPen)
        painter.setBrush(YELLOW)
        for x, y, size in ((11, 20, 3), (23, 10, 4), (33, 24, 5), (44, 13, 3), (54, 21, 2)):
            painter.drawEllipse(QPointF(x, y), size, size)
    elif kind == 'trim_op':
        painter.setPen(_pen(DIM, 2.))
        painter.drawEllipse(QRectF(20, 5, 24, 24))
        painter.setPen(_pen(YELLOW, 3.6))
        painter.drawArc(QRectF(20, 5, 24, 24), 90*16, 250*16)
    elif kind == 'merge':
        one, other = QPainterPath(), QPainterPath()
        one.addEllipse(QPointF(25, 17), 11.5, 11.5)
        other.addEllipse(QPointF(39, 17), 11.5, 11.5)
        painter.setPen(_pen(YELLOW, 2.6))
        painter.setBrush(QColor(255, 210, 90, 70))
        painter.drawPath(one.united(other))


def draw_mode(painter, box, value, ink):
    """A merge mode as two circles: what is left of them is filled."""
    middle, radius, apart = box.center(), px(5), px(3)
    first, second = QPainterPath(), QPainterPath()
    first.addEllipse(QPointF(middle.x()-apart, middle.y()), radius, radius)
    second.addEllipse(QPointF(middle.x()+apart, middle.y()), radius, radius)
    left = {'add': first.united(second), 'subtract': first.subtracted(second), 'intersect': first.intersected(second),
            'exclude': first.united(second).subtracted(first.intersected(second)), 'merge': QPainterPath()}[value]
    faint = QColor(ink)
    faint.setAlphaF(.45 if value != 'merge' else 1.)
    painter.setPen(QPen(faint, 1.1))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(first)
    painter.drawPath(second)
    painter.setPen(Qt.NoPen)
    painter.setBrush(ink)
    painter.drawPath(left)


def _draw_choice(kind):
    if kind == 'offset':
        return draw_join
    table = {value: words for value, words, _tip in CHOICES[kind][2]}

    def draw(painter, box, value, ink):
        painter.setPen(ink)
        painter.setFont(font_px(painter.font(), 12*.9, True))
        painter.drawText(box, Qt.AlignCenter, as_label(table[value]))
    return draw


# ---------------------------------------------------------------- one effect
class _Grip(QWidget):
    """The picture and the name of an effect: dragged up or down it takes the row along."""

    PICTURE = 38

    def __init__(self, row):
        super().__init__(row)
        self.row, self.lit, self.pressed, self.dragging = row, True, None, False
        self.name = ''
        bind_text(self, so.TITLES[row.kind], property='nameText')
        bind_text(self, '按住上下拖可以换先后；右键：关掉、上移、下移', property='toolTip')
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setFixedHeight(30)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def setNameText(self, text):
        self.name = text
        self.updateGeometry()
        self.update()

    def _font(self):
        return font_px(self.font(), 13, True)

    def sizeHint(self):
        return QSize(round(self.PICTURE+7+QFontMetricsF(self._font()).horizontalAdvance(self.name)+3), 30)

    minimumSizeHint = sizeHint

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.pressed = event.globalPosition().toPoint()
        event.accept()

    def mouseMoveEvent(self, event):
        if self.pressed is None:
            return
        point = event.globalPosition().toPoint()
        if not self.dragging and abs(point.y()-self.pressed.y()) >= QApplication.startDragDistance():
            self.dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self.dragging:
            self.row.part.drag(self.row, point)
        event.accept()

    def mouseReleaseEvent(self, event):
        dragged, self.pressed, self.dragging = self.dragging, None, False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if dragged:
            self.row.part.drop(self.row)
        event.accept()

    def contextMenuEvent(self, event):
        if self.isEnabled():
            self.row.part.menu(self.row, event.globalPos())
        event.accept()

    def paintEvent(self, event):
        c = look()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity((1. if self.lit else .4)*(1. if self.isEnabled() else .45))
        scale = self.PICTURE/BOX_W
        top = (self.height()-BOX_H*scale)/2
        if c.light:                         # the pictures are yellow: a dark ground there
            painter.setPen(Qt.NoPen)
            painter.setBrush(GROUND)
            painter.drawRoundedRect(QRectF(0, top-1, self.PICTURE, BOX_H*scale+2), 4, 4)
        painter.save()
        painter.translate(0, top)
        painter.scale(scale, scale)
        paint_effect(painter, self.row.kind)
        painter.restore()
        painter.setFont(self._font())
        painter.setPen(QColor(c.tx if self.lit else c.mu))
        painter.drawText(QRectF(self.PICTURE+7, 0, self.width(), self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.name)
        painter.end()


class EffectRow(QWidget):
    """One effect that is on: picture, name, its main value on a slider and as a number, ``›``, ``✕``; opened, its
    other values stand under it, two in a row."""

    def __init__(self, part, op):
        super().__init__(part)
        self.part, self.kind, self.op_id = part, op['type'], op['id']
        self.fields, self.keys, self.choice, self.modes, self.slider = {}, {}, None, None, None
        self.setObjectName(f'video_shape_effect_row_{self.kind}')
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(6)
        self.surface = Surface(self, height=36, margins=(6, 0, 4, 0), spacing=4)
        line = self.surface.line
        self.grip = _Grip(self)
        line.addWidget(self.grip)
        if self.kind == 'merge':
            self.modes = Choice(self, MODES, draw_mode, style='seg', height=26, expanding=True)
            self.modes.setObjectName('video_shape_effect_merge_mode')
            self.modes.chosen.connect(lambda value: part.set_choice(self.op_id, 'mode', value))
            line.addWidget(self.modes, 1)
        else:
            name, label, _low, _high, _decimals, unit, scale, tip = MAIN[self.kind]
            key, spin = self._parts(MAIN[self.kind])
            value = PlainValue(self, spin, tr(unit), width=62)
            self.fields[name] = value, scale
            self.slider = ThinSlider(self)
            self.slider.setRange(*SLIDES[self.kind])
            self.slider.setMinimumWidth(36)
            self.slider.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.slider.setObjectName(f'video_shape_effect_slider_{self.kind}')
            bind_text(self.slider, tip, property='toolTip')
            self.slider.valueChanged.connect(lambda shown, name=name, scale=scale: self._slid(name, shown, scale))
            self.slider.sliderReleased.connect(lambda name=name: part.value_done(self.op_id, name))
            line.addWidget(key)
            line.addWidget(Caption(label, size=12, muted=True, parent=self))
            line.addWidget(self.slider, 1)
            line.addWidget(value)
        self.more = IconButton(self, 'right', '其它数值', size=24)
        self.more.setObjectName(f'video_shape_effect_more_{self.kind}')
        self.more.clicked.connect(lambda: self.open(self.details.isHidden()))
        self.close_button = IconButton(self, 'x', '去掉这个效果', size=24)
        self.close_button.setObjectName(f'video_shape_effect_remove_{self.kind}')
        self.close_button.clicked.connect(lambda: part.remove(self.op_id))
        line.addWidget(self.more)
        line.addWidget(self.close_button)
        stack.addWidget(self.surface)
        self.details = QWidget(self)
        self.details.setObjectName(f'video_shape_effect_details_{self.kind}')
        grid = QGridLayout(self.details)
        grid.setContentsMargins(0, 0, 0, 2)
        grid.setSpacing(6)
        rest = REST.get(self.kind, ())
        for index, entry in enumerate(rest):
            name, label, _low, _high, _decimals, unit, scale, tip = entry
            key, spin = self._parts(entry)
            field = KeyField(self.details, label, spin, tr(unit), key=key)
            bind_text(field, tip, property='toolTip')
            self.fields[name] = field, scale
            grid.addWidget(field, index//2, index % 2)
        self.options = {}
        choices = [self.kind, 'waveform'] if self.kind == 'wave' else [self.kind] if self.kind in CHOICES else []
        for pos, key in enumerate(choices):
            name, label, values = CHOICES[key]
            choice = self.options[name] = Choice(self.details, [(value, tip) for value, _words, tip in values],
                                                  _draw_choice(key), style='seg', height=29, expanding=True)
            if not pos:
                self.choice = choice
            choice.setObjectName(f'video_shape_effect_{self.kind}_{name}')
            choice.chosen.connect(lambda value, name=name: part.set_choice(self.op_id, name, value))
            holder = QWidget(self.details)
            held = QHBoxLayout(holder)
            held.setContentsMargins(0, 0, 0, 0)
            held.setSpacing(8)
            held.addWidget(Caption(label, size=12.5, muted=True, parent=holder))
            held.addWidget(choice, 1)
            if len(rest) % 2 and len(values) == 2:
                grid.addWidget(holder, len(rest)//2, 1)
            else:
                grid.addWidget(holder, (len(rest)+1)//2 + pos, 0, 1, 2)
        for column in (0, 1):
            grid.setColumnStretch(column, 1)
        stack.addWidget(self.details)
        self.more.setVisible(bool(rest))
        self.details.hide()

    def _parts(self, entry):
        """The diamond and the number box of one value."""
        name, _label, low, high, decimals, _unit, scale, tip = entry
        part = self.part
        spin = part.card._spin(f'video_shape_effect_{self.kind}_{name}', low, high, decimals, '',
                               lambda value: part.value_changed(self.op_id, name, value/scale),
                               lambda: part.value_done(self.op_id, name))
        key = self.keys[name] = KeyDiamond(self)
        key.setObjectName(f'video_shape_effect_key_{self.kind}_{name}')
        key.clicked.connect(lambda _on=False: part.key_toggled(self.op_id, name))
        return key, spin

    def _slid(self, name, shown, scale):
        field, _scale = self.fields[name]
        self.part.card.set_quietly(field.spin, shown)
        self.part.value_changed(self.op_id, name, shown/scale)

    def open(self, shown):
        self.details.setVisible(shown)
        self.more.set_icon('down' if shown else 'right')
        (self.part.opened.add if shown else self.part.opened.discard)(self.op_id)
        self.part.grown()

    def show_op(self, op, ms, usable):
        keys = op.get('keys') or {}
        for name, (field, scale) in self.fields.items():
            rows = keys.get(name) or ()
            value = cs.sample_number(rows, ms, op[name])*scale
            if abs(field.spin.value()-value) > 1e-6:
                self.part.card.set_quietly(field.spin, value)
            state = 'on' if any(row[0] == ms for row in rows) else 'anim' if rows else 'none'
            field.set_state(state)
            self.keys[name].set_state(state)
            if self.slider is not None and name == MAIN[self.kind][0] and not self.slider.isSliderDown():
                blocked = self.slider.blockSignals(True)
                self.slider.setValue(round(min(max(value, self.slider.minimum()), self.slider.maximum())))
                self.slider.blockSignals(blocked)
        if self.modes is not None:
            self.modes.set_value(op['mode'])
        for name, choice in self.options.items():
            choice.set_value(op[name])
        if self.grip.lit != op['on']:
            self.grip.lit = op['on']
            self.grip.update()
        self.setEnabled(usable)


class _Mark(QWidget):
    """Where a dragged effect will go."""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(look().g))
        painter.end()


# ---------------------------------------------------------------- the part of the card
class EffectsPart(QWidget):
    """路径效果 of the chosen shape of ``card``: every effect as a picture (lit while the shape has it), a row for
    each one that is on."""

    GAP = 6

    def __init__(self, card):
        super().__init__()
        self.card = card
        self.setObjectName('video_shape_effects')
        self.rows, self.order, self.opened = {}, [], set()
        self._pending, self._place_now, self._ops = {}, 0, ()
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 5, 0, 0)
        stack.setSpacing(self.GAP)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Caption('路径效果'))
        head.addStretch(1)
        self.note = Text('', 'note')
        head.addWidget(self.note)
        stack.addLayout(head)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 2)
        grid.setSpacing(6)
        self.tiles = {}
        for index, kind in enumerate(so.TYPES):
            tile = self.tiles[kind] = PresetTile(self, kind, so.TITLES[kind], paint_effect)
            tile.setObjectName(f'video_shape_effect_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: self.tile_clicked(kind))
            tile.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            tile.customContextMenuRequested.connect(lambda point, kind=kind: self.tile_menu(kind, self.tiles[kind].mapToGlobal(point)))
            grid.addWidget(tile, index//4, index % 4)
        for column in range(4):
            grid.setColumnStretch(column, 1)
        stack.addLayout(grid)
        self._tips()
        self.mark = _Mark(self)
        self.mark.hide()

    HEAD = 2                                # what stands in the layout before the rows: the title, the pictures

    # ---- showing
    def _tips(self):
        for kind, tile in self.tiles.items():
            if kind == 'merge':
                tip = '几条路径相加、相减、相交；先按住 Ctrl 点几个形状的标签，再点「合成一个」'
            else:
                tip = tr('{what}；再点一下去掉，右键可以再加一个', what=tr(WHAT[kind]))
            bind_text(tile, tip, property='toolTip')

    def can_merge(self):
        item = self.card.item()
        return bool(item) and len(sg.groups(item)) > 1 and sg.merge_op(item) is None

    def of_kind(self, kind):
        return [op for op in self._ops if op['type'] == kind]

    def tile_clicked(self, kind):
        """A picture: the effect on, or (lit) taken off again; of several of one kind the last one."""
        if self.card._updating:
            return
        there = self.of_kind(kind)
        if there:
            self.remove(there[-1]['id'])
        else:
            self.add(kind)

    def tile_menu(self, kind, point):
        tile = self.tiles[kind]
        if not tile.isEnabled():
            return
        there, menu = self.of_kind(kind), QMenu(self)
        more = menu.addAction(tr('再加一个') if there else tr('加上'), lambda: self.add(kind))
        more.setEnabled(len(self._ops) < so.MAX_OPS and (kind != 'merge' or self.can_merge()))
        if there:
            menu.addAction(tr('先关掉') if there[-1]['on'] else tr('重新打开'), lambda: self.switch(there[-1]['id']))
            menu.addSeparator()
            menu.addAction(tr('去掉这个效果'), lambda: self.remove(there[-1]['id']))
        menu.exec(point)

    def show_item(self, item, ms, usable):
        ops = self._ops = (item.get('ops') or ()) if item else ()
        available = getattr(kernel(), 'SHAPE_OPERATORS', ())
        able = bool(available)
        for kind, tile in self.tiles.items():
            there = bool(self.of_kind(kind))
            tile.set_lit(there)
            tile.setEnabled(usable and item is not None and (there or (kind in available and len(ops) < so.MAX_OPS and
                                                                               (kind != 'merge' or self.can_merge()))))
        wanted = [op['id'] for op in ops]
        for op_id in [op_id for op_id in self.rows if op_id not in wanted]:
            row = self.rows.pop(op_id)
            self.layout().removeWidget(row)
            row.hide()
            row.deleteLater()
        for op in ops:
            if op['id'] not in self.rows:
                row = self.rows[op['id']] = EffectRow(self, op)
                if op['id'] in self.opened:
                    row.open(True)
        if wanted != self.order:
            self.order = wanted
            for index, op_id in enumerate(wanted):
                self.layout().insertWidget(self.HEAD+index, self.rows[op_id])
                self.rows[op_id].show()
            self.grown()
        for op in ops:
            self.rows[op['id']].show_op(op, ms, usable)
        asked, drawn = so.copies_at(ops, ms, cs.sample_number)
        note = ''
        if not able and item is not None:
            note = tr('这个版本的动效内核画不了路径效果')
        elif asked > drawn:
            note = tr('一共 {asked} 份，只画前 {drawn} 份').format(asked=asked, drawn=drawn)
        self.note.setText(note)

    def grown(self):
        """The page is as tall as what it shows."""
        self.updateGeometry()
        self.card.pages.updateGeometry()

    # ---- writing
    def _edit(self, op_id, change, label, preview=False):
        def apply(_layer, item):
            ops = item.get('ops') or []
            index = next((index for index, op in enumerate(ops) if op['id'] == op_id), None)
            if index is not None:
                change(ops, index)
            if not ops:
                item.pop('ops', None)
        return self.card._edited(apply, label, preview)

    def add(self, kind):
        item, ms = self.card.item(), self.card.source_ms()
        if item is None:
            return False
        paths = [dict(type='path', **cs.sample_path(source, ms)) if source['type'] == 'path' else source
                 for source in item['paths']]
        made = so.new_op(kind, so.bounds_of(paths))

        def change(_layer, entry):
            entry['ops'] = [*(entry.get('ops') or ()), made]
        return self.card._edited(change, tr('添加路径效果：{name}', name=tr(so.TITLES[kind])))

    def remove(self, op_id):
        self._edit(op_id, lambda ops, index: ops.pop(index), '去掉路径效果')

    def move(self, op_id, place):
        """The effect becomes number ``place`` (counted without it)."""
        self._edit(op_id, lambda ops, index: ops.insert(place, ops.pop(index)), '调整路径效果的先后')

    def set_choice(self, op_id, name, value):
        if not self._edit(op_id, lambda ops, index: ops[index].update({name: value}), '修改路径效果'):
            self.card.refresh()

    def switch(self, op_id):
        self._edit(op_id, lambda ops, index: ops[index].update(on=not ops[index]['on']), '开关路径效果')

    def _write(self, op_id, name, value, preview):
        ms = self.card.source_ms()

        def change(ops, index):
            op = ops[index]
            rows = (op.get('keys') or {}).get(name)
            if rows:
                curve = next((row[2] for row in rows if row[0] == ms), 'linear')
                op['keys'][name] = sorted([row for row in rows if row[0] != ms]+[[ms, value, curve]], key=lambda row: row[0])
            else:
                op[name] = value
        self._edit(op_id, change, '修改路径效果', preview)

    def value_changed(self, op_id, name, value):
        if not self.card._updating:
            self._pending[op_id, name] = value
            self._write(op_id, name, value, True)

    def value_done(self, op_id, name):
        """A number was let go. Nothing is written when it was only looked at: its box may show fewer digits."""
        value = self._pending.pop((op_id, name), None)
        if value is not None and not self.card._updating:
            self._write(op_id, name, value, False)

    def key_toggled(self, op_id, name):
        if self.card._updating:
            return
        ms = self.card.source_ms()

        def change(ops, index):
            op = ops[index]
            keys = dict(op.get('keys') or {})
            rows = list(keys.pop(name, None) or ())
            now = cs.sample_number(rows, ms, op[name])
            if any(row[0] == ms for row in rows):
                rows = [row for row in rows if row[0] != ms]
                if not rows:
                    op[name] = now
            else:
                rows = sorted(rows+[[ms, now, 'linear']], key=lambda row: row[0])
            if rows:
                keys[name] = rows
            op['keys'] = keys
        if not self._edit(op_id, change, '路径效果关键帧'):
            self.card.refresh()             # the diamond shows the stored state again

    # ---- another place in the order
    def drag(self, row, point):
        y = self.mapFromGlobal(point).y()
        place = sum(1 for op_id in self.order if self.rows[op_id].geometry().center().y() < y)
        row.dragged = True
        row.update()
        edge = self.rows[self.order[place-1]].geometry().bottom()+1 if place else self.rows[self.order[0]].y()-px(self.GAP)
        self.mark.setGeometry(px(6), edge+(px(self.GAP)-2)//2, self.width()-px(12), 2)
        self.mark.show()
        self.mark.raise_()
        self._place_now = place

    def drop(self, row):
        self.mark.hide()
        row.dragged = False
        row.update()
        if row.op_id not in self.order:     # taken away meanwhile (undo by keyboard)
            return
        old = self.order.index(row.op_id)
        place = self._place_now-(self._place_now > old)
        if place != old:
            self.move(row.op_id, place)

    def menu(self, row, point):
        place, last = self.order.index(row.op_id), len(self.order)-1
        menu = QMenu(self)
        menu.addAction(tr('先关掉') if row.grip.lit else tr('重新打开'), lambda: self.switch(row.op_id))
        menu.addSeparator()
        up = menu.addAction(tr('上移（先做）'), lambda: self.move(row.op_id, place-1))
        down = menu.addAction(tr('下移（后做）'), lambda: self.move(row.op_id, place+1))
        up.setEnabled(place > 0)
        down.setEnabled(place < last)
        menu.addSeparator()
        menu.addAction(tr('去掉这个效果'), lambda: self.remove(row.op_id))
        menu.exec(point)


def kernel():
    """The motion kernel when it knows path effects and gradients, else None."""
    from ..playback import gpu_engine
    found = gpu_engine.module()
    return found if getattr(found, 'SHAPE_OPERATORS', None) else None
