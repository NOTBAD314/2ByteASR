"""The drawer beside the Looks studio's picture: the tools of the look, and the library they are added from.

The list has one card per stage of the chain (``looks_engine.STAGES``), top to bottom in the order the picture
passes them: a bar in the stage's colour on the left edge, its name and number of tools, and a + that opens the
library on that stage; a stage without tools is one line. Each tool row has the tool's strength, a pin (the tool
stays when another look is chosen) and an eye (the tool is bypassed). The 色彩 row is always there, so temperature
and vibrance are one drag away even before the look has a colour tool.

The library lists every tool, one card per stage, each with a drawing of what it does (``looks_pictograms``) and
one plain line; the mouse over a row shows the tool on the large picture, a click adds it.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from ..playback import looks_engine as looks
from .looks_icons import STAGE_COLOURS, look_icon, look_pixmap, stage_ink
from .looks_pictograms import pictogram
from .looks_tools_ui import ToolFields, TrackSlider, _theme

ALWAYS = 'grade'            # listed even when the look has no colour tool: moving one of its sliders adds it
CARD_RADIUS = 12
# One plain line under each tool's name in the library, short enough for one line of the drawer.
LINES = {
    'primary': '先调正曝光和白平衡', 'skin': '肤色更匀、更柔', 'object': '只调主体或只调背景', 'radial': '椭圆内外分开调',
    'gradient': '从一侧压暗或染色', 'qualifier': '只调某个颜色或明暗', 'aberration': '越靠边红蓝越分开',
    'diffusion': '高光晕开，反差变柔', 'bloom': '亮处向四周发光', 'anamorphic': '亮点拉出横向光条', 'vignette': '四角压暗，负值变亮',
    'grade': '校正、色轮、曲线、HSL', 'print': '印片的 S 曲线和色偏', 'lut': '套用 .cube 调色文件', 'halation': '高光边缘泛红橙光',
    'clarity': '局部反差，负值更柔', 'leak': '漏进来的暖光，会移动', 'fade': '抬黑位、压白位', 'grain': '每帧都不同的颗粒',
}


def _alpha(colour, alpha):
    colour = QColor(colour)
    colour.setAlpha(alpha)
    return colour


def _toggle_icon(off_name, on_name, off_colour, on_colour):
    icon = QIcon()
    for side in (16, 20, 24, 32):
        icon.addPixmap(look_pixmap(off_name, off_colour, side), QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(look_pixmap(on_name, on_colour, side), QIcon.Mode.Normal, QIcon.State.On)
    return icon


def _icon_button(name, tip, *, checkable=False, side=26, icon=16, name_='looksIcon'):
    button = QToolButton()
    button.setObjectName(name_)
    button.setAutoRaise(True)
    button.setCheckable(checkable)
    button.setCursor(Qt.PointingHandCursor)
    button.setFixedSize(side, side)
    button.setIconSize(QSize(icon, icon))
    button.setToolTip(tr(tip))
    button.setAccessibleName(tr(tip))
    if name:
        button.setIcon(look_icon(name, _theme().text_secondary))
    return button


def _paint_card(widget, stage, *, filled=True, head=0):
    """A stage's card: a rounded block on the drawer, a thin border in a light theme, ``head`` pixels at the top
    washed with the stage's colour."""
    theme = _theme()
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.Antialiasing)
    box = QRectF(widget.rect()).adjusted(.5, .5, -.5, -.5)
    shape = QPainterPath()
    shape.addRoundedRect(box, CARD_RADIUS, CARD_RADIUS)
    surface = QColor(theme.surface)
    if not filled:                          # an empty stage sits back
        panel = QColor(theme.panel)
        surface = QColor.fromRgbF(*(panel.getRgbF()[i]*.45+surface.getRgbF()[i]*.55 for i in range(3)))
    painter.fillPath(shape, surface)
    if head:
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(QRectF(0, 0, widget.width(), head), _alpha(STAGE_COLOURS[stage], 30 if theme.is_light else 28))
        painter.restore()
    if theme.is_light:
        painter.setPen(QPen(QColor(theme.border), 1))
        painter.drawPath(shape)
    return painter


class ToolChip(QWidget):
    """The tool's icon on a small rounded square in the colour of its stage."""

    def __init__(self, tool, parent=None):
        super().__init__(parent)
        self.tool, self.faded = tool, False
        self.setFixedSize(24, 24)

    def set_faded(self, faded):
        if faded != self.faded:
            self.faded = faded
            self.update()

    def paintEvent(self, event):
        colour = QColor(STAGE_COLOURS[looks.TOOLS[self.tool].stage])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(.4 if self.faded else 1.)
        painter.setPen(Qt.NoPen)
        painter.setBrush(_alpha(colour, 44))
        painter.drawRoundedRect(QRectF(0, 0, 24, 24), 7, 7)
        ratio = self.devicePixelRatioF()
        ink = stage_ink(looks.TOOLS[self.tool].stage, _theme(), 3.)
        painter.drawPixmap(QRectF(4.5, 4.5, 15, 15), look_pixmap(self.tool, ink, 15, ratio), QRectF(0, 0, 15*ratio, 15*ratio))
        painter.end()


class ToolRow(QFrame):
    """One tool: chip, name (opens its fields), strength and its value, pin and eye."""
    open_changed = Signal(str, bool)
    pin_changed = Signal(str, bool)

    def __init__(self, draft, tool, masks=(), parent=None):
        super().__init__(parent)
        self.draft, self.tool, self.masks, self.fields = draft, tool, list(masks or ()), None
        self.setObjectName('looksToolRow')
        described = looks.TOOLS[tool]
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.head = QFrame()
        self.head.setObjectName('looksToolHead')     # washed while the tool is open
        self.head.setFixedHeight(34)
        head = QHBoxLayout(self.head)
        head.setContentsMargins(4, 0, 2, 0)
        head.setSpacing(4)
        self.chip = ToolChip(tool)
        self.chip.setToolTip(tr(described.hint))
        self.name = QPushButton(tr(described.name))
        self.name.setObjectName('looksToolName')
        self.name.setCheckable(True)
        self.name.setAutoDefault(False)
        self.name.setCursor(Qt.PointingHandCursor)
        self.name.setToolTip(tr(described.hint))
        self.name.setFixedWidth(74)
        self.name.toggled.connect(self.set_open)
        self.strength = TrackSlider()
        self.strength.setRange(0, 100)
        self.strength.setAccessibleName(tr('{name} 强度', name=tr(described.name)))
        self.strength.setToolTip(tr('这一项的强度'))
        self.strength.valueChanged.connect(lambda value: self.draft.set_value(self.tool, 'strength', value/100))
        self.value = QLabel()
        self.value.setObjectName('looksToolValue')
        self.value.setFixedWidth(26)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.strength.valueChanged.connect(lambda value: self.value.setText(str(value)))
        self.missing = QLabel(tr('拖动下面的滑杆就会加上'))
        self.missing.setObjectName('looksMuted')
        theme = _theme()
        self.pin = _icon_button('', '钉住：换外观时保留这一项', checkable=True, side=24)
        self.pin.setIcon(_toggle_icon('pin', 'pin', theme.text_muted, theme.accent))
        self.pin.toggled.connect(lambda on: self.pin_changed.emit(self.tool, on))
        self.eye = _icon_button('', '显示或关闭这一项', checkable=True, side=24)
        self.eye.setIcon(_toggle_icon('eye_off', 'eye', theme.text_muted, theme.text_secondary))
        self.eye.clicked.connect(lambda on: self.draft.set_on(self.tool, on))
        for widget in (self.chip, self.name, self.strength, self.value, self.missing, self.pin, self.eye):
            head.addWidget(widget, int(widget in (self.strength, self.missing)))
        column.addWidget(self.head)
        self.body = QWidget()
        self.body.setObjectName('looksFields')
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(4, 2, 2, 8)
        self.body.hide()
        column.addWidget(self.body)

    def is_open(self):
        return self.body.isVisible() or not self.body.isHidden()

    def set_open(self, on):
        on = bool(on)
        if on and self.fields is None:
            self.fields = ToolFields(self.draft, self.tool, self.masks)
            self.body_layout.addWidget(self.fields)
        self.body.setVisible(on)
        if self.name.isChecked() != on:
            self.name.blockSignals(True)
            self.name.setChecked(on)
            self.name.blockSignals(False)
        if self.head.property('open') != on:
            self.head.setProperty('open', on)
            self.head.style().unpolish(self.head)
            self.head.style().polish(self.head)
        self.open_changed.emit(self.tool, on)

    def set_masks(self, masks):
        self.masks = list(masks or ())
        if self.fields is not None:
            opened = self.is_open()
            self.fields.deleteLater()
            self.fields = None
            if opened:
                self.set_open(True)

    def refresh(self, pinned):
        state = self.draft.state(self.tool)
        for widget in (self.strength, self.value, self.pin, self.eye):
            widget.setVisible(bool(state))
        self.missing.setVisible(not state)
        strength = round(self.draft.value(self.tool, 'strength')*100)
        self.strength.blockSignals(True)
        self.strength.setValue(strength)
        self.strength.blockSignals(False)
        self.strength.update()
        self.value.setText(str(strength))
        for button, on in ((self.eye, state == 'on'), (self.pin, self.tool in pinned)):
            button.blockSignals(True)
            button.setChecked(on)
            button.blockSignals(False)
        faded = state != 'on'
        self.chip.set_faded(faded)
        if self.name.property('faded') != faded:
            self.name.setProperty('faded', faded)
            self.name.style().unpolish(self.name)
            self.name.style().polish(self.name)
        self.strength.setEnabled(state == 'on')


class StageCard(QWidget):
    """One stage of the chain in the list: its colour bar, name, number of tools and +; its tool rows below.
    Without tools it is the header line alone."""
    add_wanted = Signal(str)
    HEAD = 32

    def __init__(self, stage, name, parent=None):
        super().__init__(parent)
        self.stage, self.filled = stage, False
        self.setObjectName('looksStageCard')
        theme = _theme()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        head = QWidget()
        head.setFixedHeight(self.HEAD)
        row = QHBoxLayout(head)
        row.setContentsMargins(13, 0, 6, 0)
        row.setSpacing(7)
        icon = QLabel()
        icon.setFixedSize(16, 16)
        icon.setPixmap(look_pixmap(stage, stage_ink(stage, theme, 3.), 16, 2.))
        self.title = QLabel(tr(name))
        self.title.setObjectName('looksCardTitle')
        self.title.setProperty('stage', stage)      # coloured by the dialog's style sheet
        self.count = QLabel()
        self.count.setObjectName('looksCount')
        self.add_button = _icon_button('', '', side=22, icon=14, name_='looksStageAdd')
        tip = tr('加一个「{stage}」的工具', stage=tr(name))
        self.add_button.setToolTip(tip)
        self.add_button.setAccessibleName(tip)
        self.add_button.setIcon(look_icon('plus', stage_ink(stage, theme, 3.)))
        self.add_button.clicked.connect(lambda: self.add_wanted.emit(self.stage))
        for widget in (icon, self.title, self.count):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.add_button)
        column.addWidget(head)
        self.body = QWidget()
        self.body.setObjectName('looksFields')
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(8, 3, 5, 6)
        self.rows.setSpacing(2)
        self.body.hide()
        column.addWidget(self.body)

    def set_count(self, count, filled):
        self.count.setText(tr('{count} 个', count=count) if count else tr('未添加'))
        self.body.setVisible(filled)
        if filled != self.filled:
            self.filled = filled
            self.update()

    def paintEvent(self, event):
        painter = _paint_card(self, self.stage, filled=self.filled, head=self.HEAD if self.filled else 0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(STAGE_COLOURS[self.stage]))
        painter.drawRoundedRect(QRectF(0, 7, 3, max(4., self.height()-14.)), 1.5, 1.5)
        painter.end()


def _scroll_area():
    scroll = QScrollArea()
    scroll.setObjectName('looksDrawerScroll')
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setFrameShape(QFrame.NoFrame)
    return scroll


class ToolList(QWidget):
    """The tools of the look, one card per stage."""
    add_wanted = Signal(str)            # '' from 加工具, or the stage whose + was clicked
    opened = Signal(str, bool)
    pins_changed = Signal()

    def __init__(self, draft, masks=(), parent=None):
        super().__init__(parent)
        self.draft, self.pinned, self.rows, self.cards = draft, set(), {}, {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(14, 10, 12, 0)
        head.setSpacing(8)
        title = QLabel(tr('工具'))
        title.setObjectName('looksDrawerTitle')
        head.addWidget(title)
        self.count = QLabel()
        self.count.setObjectName('looksMuted')
        head.addWidget(self.count)
        head.addStretch(1)
        self.add_button = QPushButton(tr('加工具'))
        self.add_button.setObjectName('looksAdd')
        self.add_button.setIcon(look_icon('plus', _theme().text))
        self.add_button.setAutoDefault(False)
        self.add_button.setToolTip(tr('每个工具配一张示意图和一句说明；鼠标停在上面，大画面先预览'))
        self.add_button.clicked.connect(lambda: self.add_wanted.emit(''))
        head.addWidget(self.add_button)
        column.addLayout(head)

        self.scroll = _scroll_area()
        body = QWidget()
        body.setObjectName('looksFields')
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(10, 4, 6, 14)
        self.body.setSpacing(8)
        for stage, name in looks.STAGES:
            card = self.cards[stage] = StageCard(stage, name)
            card.add_wanted.connect(self.add_wanted)
            self.body.addWidget(card)
        self.body.addStretch(1)
        self.masks = list(masks or ())
        self.scroll.setWidget(body)
        column.addWidget(self.scroll, 1)
        draft.changed.connect(self.refresh)
        self.refresh()

    def _pinned(self, tool, on):
        (self.pinned.add if on else self.pinned.discard)(tool)
        self.pins_changed.emit()

    def _row(self, tool):
        """The row of ``tool``, made the first time the look has the tool: in its stage's card, in chain order."""
        if tool in self.rows:
            return self.rows[tool]
        stage = looks.TOOLS[tool].stage
        order = list(looks.TOOLS)
        before = [other for other in self.rows if looks.TOOLS[other].stage == stage and order.index(other) < order.index(tool)]
        row = self.rows[tool] = ToolRow(self.draft, tool, self.masks)
        row.open_changed.connect(self.opened)
        row.pin_changed.connect(self._pinned)
        self.cards[stage].rows.insertWidget(len(before), row)
        return row

    def set_masks(self, masks):
        self.masks = list(masks or ())
        for row in self.rows.values():
            row.set_masks(masks)

    def open(self, tool, on=True):
        row = self._row(tool)
        row.set_open(on)
        if on:
            self.scroll.ensureWidgetVisible(row, 0, 40)

    def open_tools(self):
        return {tool for tool, row in self.rows.items() if not row.body.isHidden()}

    def shown(self):
        return [tool for tool in looks.TOOLS if tool in self.rows and not self.rows[tool].isHidden()]

    def refresh(self):
        tools = self.draft.spec['tools']
        self.pinned &= set(tools)
        for tool in (*tools, ALWAYS):
            self._row(tool)
        for tool, row in self.rows.items():
            row.setVisible(tool in tools or tool == ALWAYS)
            row.refresh(self.pinned)
        for stage, card in self.cards.items():
            card.set_count(sum(looks.TOOLS[tool].stage == stage for tool in tools),
                           any(not row.isHidden() for tool, row in self.rows.items() if looks.TOOLS[tool].stage == stage))
        self.count.setText(tr('{count} 个 · 从上到下依次处理', count=len(tools)))


# ---- the library

class LibraryRow(QAbstractButton):
    """A tool in the library: a drawing of what it does, its name and one line, a + in its stage's colour, or a tick
    when the look has it."""
    entered = Signal(str)
    left = Signal(str)
    HEIGHT = 52
    TILE = QSize(62, 42)

    def __init__(self, tool, parent=None):
        super().__init__(parent)
        self.tool, self.added, self.last = tool, False, False
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        name = tr(looks.TOOLS[tool].name)
        self.setText(name)
        self.line = tr(LINES[tool])
        self.setToolTip(tr(looks.TOOLS[tool].hint))
        self.setAccessibleName(tr('加上{name}', name=name))
        self.setAccessibleDescription(self.line)

    def set_added(self, added):
        if added != self.added:
            self.added = added
            self.update()

    def _fonts(self):
        name, line = QFont(self.font()), QFont(self.font())
        name.setPixelSize(14)
        name.setBold(True)
        line.setPixelSize(12)
        return name, line

    def _text_box(self):
        """(left, width) of the name and the line: between the drawing and the + or tick."""
        left = 11+self.TILE.width()+10
        return left, self.width()-10-28-8-left

    def fits(self):
        """The name and the line show whole, without '…'."""
        width = self._text_box()[1]
        name, line = self._fonts()
        return QFontMetrics(name).horizontalAdvance(self.text()) <= width and QFontMetrics(line).horizontalAdvance(self.line) <= width

    def enterEvent(self, event):
        self.entered.emit(self.tool)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.left.emit(self.tool)
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        theme = _theme()
        stage = looks.TOOLS[self.tool].stage
        colour = QColor(STAGE_COLOURS[stage])
        ratio = self.devicePixelRatioF()
        width, height = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if self.last:                       # the card's rounded corners below
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(0, -CARD_RADIUS, width, height+CARD_RADIUS), CARD_RADIUS, CARD_RADIUS)
            painter.setClipPath(shape)
        hover = self.underMouse() or self.hasFocus()
        if self.added:
            painter.fillRect(self.rect(), _alpha(theme.success, 34 if theme.is_light else 24))
        if hover:
            painter.fillRect(self.rect(), _alpha(theme.text, 12 if theme.is_light else 14))
        painter.setPen(QPen(QColor(theme.hairline), 1))
        painter.drawLine(QPointF(0, .5), QPointF(width, .5))

        tile = QRectF(11, (height-self.TILE.height())/2, self.TILE.width(), self.TILE.height())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.media))
        painter.drawRoundedRect(tile, 8, 8)
        drawing = pictogram(self.tool, colour.name(), theme.media, 56, 40, ratio)
        painter.drawPixmap(QRectF(tile.x()+3, tile.y()+1, 56, 40), drawing, QRectF(0, 0, 56*ratio, 40*ratio))

        mark = QRectF(width-10-28, (height-28)/2, 28, 28)
        left, text_width = self._text_box()
        name_font, line_font = self._fonts()
        painter.setFont(name_font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(left, 6, text_width, 21), Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(self.text(), Qt.ElideRight, text_width))
        painter.setFont(line_font)
        painter.setPen(QColor(theme.text_secondary if self.added else theme.text_muted))
        painter.drawText(QRectF(left, 27, text_width, 18), Qt.AlignLeft | Qt.AlignVCenter,
                         painter.fontMetrics().elidedText(self.line, Qt.ElideRight, text_width))

        painter.setPen(Qt.NoPen)
        if self.added:
            painter.setBrush(QColor(theme.success))
            painter.drawEllipse(mark)
            glyph, side = 'check', 16
            ink = theme.on_vivid
        else:
            painter.setBrush(_alpha(colour, (60 if hover else 40) if not theme.is_light else (70 if hover else 46)))
            painter.drawEllipse(mark)
            glyph, side = 'plus', 14
            ink = stage_ink(stage, theme, 3.)
        painter.drawPixmap(QRectF(mark.center().x()-side/2, mark.center().y()-side/2, side, side),
                           look_pixmap(glyph, ink, side, ratio), QRectF(0, 0, side*ratio, side*ratio))
        painter.end()


class Rule(QWidget):
    """A thin line in a stage's colour after its name."""

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.colour = _alpha(colour, 90)
        self.setFixedHeight(10)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QPen(self.colour, 1))
        painter.drawLine(QPointF(0, 5.5), QPointF(self.width(), 5.5))
        painter.end()


class LibraryStage(QWidget):
    """The tools of one stage in the library: its icon, name, a rule and the count, then one row per tool."""
    HEAD = 38

    def __init__(self, stage, name, tools, parent=None):
        super().__init__(parent)
        self.stage = stage
        self.setObjectName('looksLibraryStage')
        theme = _theme()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        head = QWidget()
        head.setFixedHeight(self.HEAD)
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 0, 12, 0)
        row.setSpacing(7)
        icon = QLabel()
        icon.setFixedSize(16, 16)
        icon.setPixmap(look_pixmap(stage, stage_ink(stage, theme, 3.), 16, 2.))
        title = QLabel(tr(name))
        title.setObjectName('looksShelfTitle')
        title.setProperty('stage', stage)         # coloured by the dialog's style sheet
        count = QLabel(tr('{count} 个', count=len(tools)))
        count.setObjectName('looksCount')
        for widget in (icon, title):
            row.addWidget(widget)
        row.addWidget(Rule(stage_ink(stage, theme, 1.5)), 1)
        row.addWidget(count)
        column.addWidget(head)
        self.rows = {}
        for tool in tools:
            entry = self.rows[tool] = LibraryRow(tool)
            column.addWidget(entry)
        entry.last = True

    def paintEvent(self, event):
        _paint_card(self, self.stage).end()


class ToolLibrary(QWidget):
    """Every tool, by stage; the mouse over a row shows it on the large picture, a click adds it."""
    picked = Signal(str)
    hovered = Signal(str)
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows, self.stages = {}, {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        head = QHBoxLayout()
        head.setContentsMargins(12, 10, 14, 0)
        head.setSpacing(9)
        self.back_button = _icon_button('back', '回到工具', side=30, icon=16, name_='looksBack')
        self.back_button.setIcon(look_icon('back', _theme().text))
        self.back_button.clicked.connect(self.back)
        head.addWidget(self.back_button)
        title = QLabel(tr('加工具'))
        title.setObjectName('looksPageTitle')
        head.addWidget(title)
        head.addStretch(1)
        total = QLabel(tr('{count} 个', count=len(looks.TOOLS)))
        total.setObjectName('looksMuted')
        head.addWidget(total)
        column.addLayout(head)
        hint = QLabel(tr('点右边的 + 加上；鼠标停在一行上，左边的大画面会预览。'))
        hint.setObjectName('looksHint')
        hint.setWordWrap(True)
        hint.setContentsMargins(12, 4, 8, 6)
        column.addWidget(hint)
        self.scroll = _scroll_area()
        body = QWidget()
        body.setObjectName('looksFields')
        cards = QVBoxLayout(body)
        cards.setContentsMargins(10, 2, 6, 14)
        cards.setSpacing(10)
        for stage, name in looks.STAGES:
            card = self.stages[stage] = LibraryStage(stage, name, [tool for tool, described in looks.TOOLS.items()
                                                                    if described.stage == stage])
            for tool, entry in card.rows.items():
                self.rows[tool] = entry
                entry.clicked.connect(lambda _checked=False, tool=tool: self.picked.emit(tool))
                entry.entered.connect(self.hovered)
                entry.left.connect(lambda _tool: self.hovered.emit(''))
            cards.addWidget(card)
        cards.addStretch(1)
        self.scroll.setWidget(body)
        column.addWidget(self.scroll, 1)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

    def show_stage(self, stage=''):
        """Scroll to ``stage``'s card (the top for none); again once the page is laid out, if it was just shown."""
        def scroll():
            body = self.scroll.widget()
            body.layout().activate()
            card = self.stages.get(stage)
            self.scroll.verticalScrollBar().setValue(card.y()-2 if card is not None else 0)
        scroll()
        QTimer.singleShot(0, self, scroll)

    def refresh(self, tools):
        for tool, entry in self.rows.items():
            entry.set_added(tool in tools)
