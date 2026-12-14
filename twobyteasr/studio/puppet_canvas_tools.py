"""The puppet tools' pieces on the picture: the tool column, the hint bar, and the colours of the parts.

They are the shape tools' pieces (``shape_canvas_tools``) with their own entries and their own player overlays (17
and 18; the paint tools and the stroke under the pen have 13 to 16). The column says each tool's name under its
glyph, as the picture the user chose does; the key letters are in the tooltips. A glyph is drawn by the tool's name
with ``shape_canvas_tools.draw_glyph``; those of 'chain', 'position', 'bend' and 'fixed' are the parts' too.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPen

from ..i18n import tr
from .shape_canvas_tools import (DOWN, EDGE, HOT, ICONS, ON_SEL, PANEL, SEL, TEXT, TEXT2, CanvasTools, CoachBubble, HintBar,
                                 ToolColumn, draw_glyph, soft_shadow, ui_font)

# A part's colour is PART_COLOURS[part.colour]: the same on the picture, in the card and on the timeline.
PART_COLOURS = ('#b9a3e8', '#f0a36b', '#6ec1e4', '#7fd1b9', '#e58fb0', '#8fb98c', '#f2c14e', '#c6d66b')

# name, label, shortcut, tooltip; None: a separator
TOOLS = (('layer', '图层', '', '图层：拖动、缩放、旋转整个图层'), None,
         ('select', '选择', 'V', '选择（V）：点一个部位选中它，拖它摆姿势；双击改名，Delete 删掉'),
         ('chain', '摆动链', 'S', '摆动链（S）：沿着头发、耳朵或衣角，从根往梢拖一笔，它就会摆'),
         ('position', '位置钉', 'P', '位置钉（P）：点一下放一颗，拖着它摆姿势'),
         ('bend', '弯曲钉', 'B', '弯曲钉（B）：点一下放一颗，能拖、能转、能放大缩小，放在头和关节上'),
         ('fixed', '固定钉', 'F', '固定钉（F）：点在不想动的地方，把它钉住'),
         ('bone', '骨骼', 'G', '骨骼（G）：拖一笔画一根，从骨骼的梢拖出去就是它的下一节'), None,
         ('whole', '整体', 'A', '整体（A）：移动、转动、放大缩小整个木偶'))
# Beside the bone tool, for a puppet that has bones.
WEIGHT = ('weight', '权重', 'W', '权重（W）：刷一层画，刷过的地方更跟着选中的骨骼')
BONED = tuple(entry for tool in TOOLS for entry in ((tool, WEIGHT) if tool and tool[0] == 'bone' else (tool,)))
NAMES = tuple(entry[0] for entry in TOOLS if entry)
PARTS = ('chain', 'position', 'bend', 'fixed')      # the tools that add a part, named as its kind (``rig.Part.kind``)
BOUND = ('bone', 'param')                           # the other kinds of ``rig.Part``: no pins of their own
WHOLE = '{puppet}整体'               # 整体 alone is the colour wheels' in the catalogues ("Offset"); nothing is put in
KEYS = {Qt.Key.Key_V: 'select', Qt.Key.Key_S: 'chain', Qt.Key.Key_P: 'position', Qt.Key.Key_B: 'bend',
        Qt.Key.Key_F: 'fixed', Qt.Key.Key_A: 'whole', Qt.Key.Key_G: 'bone', Qt.Key.Key_W: 'weight'}
HINTS = {
    'layer': '',
    'select': '点部位选中 · 拖动摆姿势 · 双击改名 · Delete 删掉',
    'chain': '从根往梢拖一笔',
    'position': '点一下放一颗 · 拖着它摆姿势',
    'bend': '点一下放一颗 · 拖圆点转动 · 拖方块缩放',
    'fixed': '点在不想动的地方',
    'bone': '拖一笔画一根 · 从梢上拖出下一节 · 按住 Alt 拖两端改位置',
    'weight': '刷过的地方更跟着选中的骨骼 · 滚轮改大小 · Alt 擦掉 · Ctrl+点换骨骼',
    'no_weights': '先在卡片的「图层」里选一层，再点「自动权重」',
    'whole': '拖十字移动 · 拖圆点转动 · 拖方块缩放',
    'turn': '绕着圈拖 · 按住 Shift 每次 15°',
    'size': '往外拖变大，往里拖变小',
    'reading': '正在读图片…',
}
ICONS.update({'chain': 'fa5s.wave-square', 'position': 'fa5s.arrows-alt', 'bend': 'fa5s.sync-alt', 'fixed': 'fa5s.lock',
              'whole': 'fa5s.child', 'bone': 'fa5s.bone', 'weight': 'fa5s.paint-brush', 'param': 'fa5s.sliders-h',
              'layer_row': 'fa5s.image'})


def tool_name(name) -> str:
    """What a tool, or a part of that kind, is called."""
    if name == 'whole':
        return tr(WHOLE, puppet='')
    if name == 'param':
        return tr('参数')
    return tr(next(entry[1] for entry in BONED if entry and entry[0] == name))


class PuppetToolColumn(ToolColumn):
    SLOT = 17
    ENTRIES = TOOLS
    TALLEST = 47.
    WORDS = 48.                         # px a name may be wide: a little more than its tile

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('puppetToolColumn')

    def draw(self, painter):
        box = self.box()
        soft_shadow(painter, box, 12.)
        painter.setPen(QPen(EDGE, 1.))
        painter.setBrush(PANEL)
        painter.drawRoundedRect(box.adjusted(.5, .5, -.5, -.5), 11.5, 11.5)
        cells, tool, inset, last = dict(self.cells()), self.tools.editor.tool, self.BORDER+self.PAD, None
        for entry in self.ENTRIES:
            if entry is None:
                y = cells[last].bottom()+self.GAP+3.5
                painter.setPen(QPen(EDGE, 1.))
                painter.drawLine(QPointF(box.left()+inset+4, y), QPointF(box.right()-inset-4, y))
                continue
            last = key = entry[0]
            rect, chosen = cells[key], key == tool
            if chosen or key in (self.hot, self.down):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(SEL if chosen else DOWN if key == self.down else HOT)
                painter.drawRoundedRect(rect, 9., 9.)
            glyph = ON_SEL if chosen else TEXT
            if self.cell < self.LABELLED:           # no room for names
                draw_glyph(painter, key, rect, glyph, 16 if rect.height() >= 28 else 14)
                continue
            top = rect.top()+(rect.height()-33.)/2
            draw_glyph(painter, key, QRectF(rect.left(), top, rect.width(), 16.), glyph, 16)
            painter.setPen(ON_SEL if chosen else TEXT2)
            self._write(painter, tool_name(key), QRectF(rect.center().x()-self.WORDS/2, top+19., self.WORDS, 14.))

    @staticmethod
    def _write(painter, words, rect):
        """``words`` in the middle of ``rect``: 10 px, smaller when they are too long for it, at last cut short."""
        for size in (10, 9, 8):
            font = ui_font(size)
            if QFontMetricsF(font).horizontalAdvance(words) <= rect.width():
                break
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                         QFontMetricsF(font).elidedText(words, Qt.TextElideMode.ElideRight, rect.width()))


class PuppetHintBar(HintBar):
    SLOT = 18

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('puppetHintBar')

    def set_content(self, title, text, buttons, room, tool=None):
        return super().set_content(tool_name(tool) if tool in NAMES or tool == 'weight' else title, text, buttons, room, tool)


class PuppetTools(CanvasTools):
    """The column and the hint of a puppet clip."""
    COLUMN, HINT, COACH = PuppetToolColumn, PuppetHintBar, CoachBubble
    instead = False                     # a character's faces stand in the column's place

    def follow(self):
        entries = BONED if self.editor.boned() else TOOLS
        if self.column.ENTRIES is not entries:
            self.column.ENTRIES, self._state = entries, None    # another height, another place
        instead = self.editor.face.follow(None if self.editor.blocked() else self._wanted())
        if instead != self.instead:
            self.instead, self._state = instead, None
        super().follow()

    def _apply(self, wanted):
        super()._apply(wanted and not self.instead)

    def _follow_coach(self):            # the hint says it all
        pass
