"""The paint tools' pieces on the picture (2026-12-11, motion workbench M3): the tool column, the hint, the
first-time bubble, and the round cursor as big as the brush.

They are the shape tools' pieces (``shape_canvas_tools``) with their own entries and their own player overlays
(13, 14 and 15; the stroke under the pen has 16).
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QCursor, QPainter, QPen, QPixmap

from ..i18n import tr
from ..playback import paint_store as ps
from .shape_canvas_tools import DARK, WHITE, CanvasTools, CoachBubble, HintBar, ToolColumn

TOOLS = (('layer', '图层', '', '图层：拖动、缩放、旋转整个图层'), None,
         ('paint_select', '选择', 'V', '选择（V）：点一笔选中它，拖出方框选多笔，Delete 删掉；颜色、粗细、出现方式在卡片上改'),
         ('brush', '画笔', 'B', '画笔（B）：按住就画。[ 和 ] 改粗细，Shift 画直线；数位笔翻过来是橡皮，按住笔杆键点一下取色'),
         ('eraser', '橡皮', 'E', '橡皮（E）：擦掉碰到的地方；也是一笔，能撤销、能选中删掉'),
         ('clone', '仿制图章', 'S', '仿制图章（S）：把别处的画面盖过来。先按住 Alt 点一下选从哪里取，再按住画'),
         ('picker', '吸管', 'I', '吸管（I）：点一下画面，取那里的颜色给画笔'))
KEYS = {Qt.Key.Key_V: 'paint_select', Qt.Key.Key_B: 'brush', Qt.Key.Key_E: 'eraser', Qt.Key.Key_I: 'picker',
        Qt.Key.Key_S: 'clone'}
HINTS = {
    'layer': '',
    'paint_select': '点一笔选中它 · 拖出方框选多笔',
    'chosen': '颜色、粗细、出现方式在卡片上改 · Delete 删掉 · Esc 取消选择',
    'brush': '按住画 · [ 和 ] 改粗细 · 按住 Shift 画直线',
    'line': '松开就画好这条直线',
    'eraser': '擦掉碰到的地方 · [ 和 ] 改粗细',
    'picker': '点一下画面，取那里的颜色',
    'smudge': '按住抹 · 只沾这个图层上已经画的颜色，不沾下面的视频 · [ 和 ] 改粗细',
    'clone_point': '按住 Alt 点一下，选从哪里取',
    'clone': '按住画，把十字那里的画面盖过来 · Alt 点一下换地方取 · [ 和 ] 改粗细',
}
STEPS = ('按住画一笔', '按 [ 或 ] 改粗细', '按住 Shift 再画，是直线')
LARGEST = 240                       # widget px: a bigger brush gets a cross instead (Windows draws no bigger cursor well)
_COACH = {}


def _store():
    from PySide6 import QtCore      # looked up at call time: the tests' isolated QSettings
    return QtCore.QSettings('2ByteASR', '2ByteASR')


def coach_seen():
    if 'seen' not in _COACH:
        _COACH['seen'] = str(_store().value('studio/paint_coach_seen', 'false')).lower() in ('true', '1')
    return _COACH['seen']


def coach_done():
    _COACH['seen'] = True
    _store().setValue('studio/paint_coach_seen', True)


_CURSORS = {}


def brush_cursor(diameter, ratio=1.):
    """A circle ``diameter`` widget px across: white inside a dark line, so it shows on any picture."""
    ratio = max(1., float(ratio))
    diameter = max(3., float(diameter))
    if diameter > LARGEST:
        return QCursor(Qt.CursorShape.CrossCursor)
    key = round(diameter * 2), round(ratio, 2)
    found = _CURSORS.get(key)
    if found is None:
        side = int(diameter) + 9
        side += 1 - side % 2            # odd: the hot spot is the middle pixel
        pixmap = QPixmap(round(side * ratio), round(side * ratio))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QPointF(side / 2, side / 2)
        for colour, width in ((DARK, 3.), (WHITE, 1.4)):
            painter.setPen(QPen(colour, width))
            painter.drawEllipse(centre, diameter / 2, diameter / 2)
        if diameter > 14:
            painter.setPen(Qt.PenStyle.NoPen)
            for colour, radius in ((DARK, 2.), (WHITE, 1.1)):
                painter.setBrush(colour)
                painter.drawEllipse(centre, radius, radius)
        painter.end()
        while len(_CURSORS) > 60:
            _CURSORS.pop(next(iter(_CURSORS)))
        found = _CURSORS[key] = QCursor(pixmap, side // 2, side // 2)
    return found


class PaintToolColumn(ToolColumn):
    SLOT = 13
    ENTRIES = TOOLS

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('paintToolColumn')
        if not ps.can('clone'):         # a kernel from before clone stamps
            self.ENTRIES = tuple(entry for entry in TOOLS if entry is None or entry[0] != 'clone')


class PaintHintBar(HintBar):
    SLOT = 14

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('paintHintBar')


class PaintCoach(CoachBubble):
    SLOT = 15
    STEPS = STEPS

    def __init__(self, scene, tools):
        super().__init__(scene, tools)
        self.setObjectName('paintCoach')
        self.done = (False,) * len(STEPS)

    def title(self):
        return tr('第一次用画笔')

    def count(self):
        return ''

    def tip(self, key):
        return '以后不再出这个提示'


class PaintTools(CanvasTools):
    """The column, the hint and the bubble of a paint layer."""
    COLUMN, HINT, COACH = PaintToolColumn, PaintHintBar, PaintCoach

    def _follow_coach(self):
        """Once: while the brush is on, until its three steps were done or the brush was put away after a stroke."""
        editor = self.editor
        done = editor.learned
        if not coach_seen() and not editor.busy and (all(done) or done[0] and not editor.active):
            coach_done()
        if not (self.wanted and editor.active and editor.tool == 'brush') or editor.busy or coach_seen():     # out of the pen's way
            self.coach.hide()
            return
        if self.coach.isHidden() or done != self.coach.done:
            width, height = self.coach.set_state(done, 0)
            column = self.column.geometry()
            left = column.right() + 6 if self.column.isVisible() else 4
            self.coach.setGeometry(left, max(0, self.scene.height() - height - 6), width, height)
        if self.coach.isHidden():
            self.coach.show()
            self.coach.raise_()
        self.coach.show_look()

    def coach_off(self):
        coach_done()
        self.coach.hide()
        self.scene.setFocus(Qt.FocusReason.OtherFocusReason)
