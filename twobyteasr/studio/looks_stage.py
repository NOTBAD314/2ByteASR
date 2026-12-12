"""The Looks studio's stage: the large picture with its strength pill, and the category bar above the film strip."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton, QWidget

from ..i18n import tr
from ..playback import looks_catalog
from .looks_icons import look_icon
from .looks_tools_ui import TrackSlider, _theme
from .looks_widgets import LookCanvas

SHORT_GROUPS = {'': '全部', 'favourites': '收藏', 'recent': '最近', 'custom': '自定义', 'cinema': '电影', 'film': '胶片', 'vintage': '复古',
                'fresh': '日系', 'cyber': '赛博', 'mono': '黑白', 'portrait': '人像', 'utility': '校准'}
GROUP_ICONS = {'': 'grid', 'favourites': 'star', 'recent': 'clock', 'custom': 'folder'}
PILL_INK = '#f4eee9'        # the pill is dark over the picture in every theme: its words and eye stay light


class StrengthPill(QFrame):
    """Floats over the picture: hold the eye to see the original, drag for the strength of the whole look."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('looksPill')
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 4, 14, 4)
        row.setSpacing(8)
        self.eye = QToolButton()
        self.eye.setObjectName('looksIcon')
        self.eye.setAutoRaise(True)
        self.eye.setFixedSize(30, 30)
        self.eye.setIconSize(QSize(18, 18))
        self.eye.setIcon(look_icon('eye', PILL_INK))
        self.eye.setCursor(Qt.PointingHandCursor)
        self.eye.setToolTip(tr('按住看原片'))
        self.eye.setAccessibleName(tr('按住看原片'))
        caption = QLabel(tr('强度'))
        caption.setObjectName('looksPillText')
        self.slider = TrackSlider()
        self.slider.setRange(0, 100)
        self.slider.setFixedWidth(170)
        self.slider.setAccessibleName(tr('整体强度'))
        self.slider.setToolTip(tr('整个外观的强度'))
        self.value = QLabel('100%')
        self.value.setObjectName('looksPillText')
        self.value.setFixedWidth(38)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        for widget in (self.eye, caption, self.slider, self.value):
            row.addWidget(widget)
        self.slider.valueChanged.connect(lambda value: self.value.setText(f'{value}%'))
        self.setFixedHeight(40)


class LookStage(QWidget):
    """The large picture with the strength pill floating over its lower edge."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.canvas = LookCanvas(self)
        self.pill = StrengthPill(self)
        self.pill.eye.pressed.connect(lambda: self.canvas.set_original(True))
        self.pill.eye.released.connect(lambda: self.canvas.set_original(False))
        self.setMinimumSize(420, 240)

    def resizeEvent(self, event):
        self.canvas.setGeometry(self.rect())
        self.place_pill()
        super().resizeEvent(event)

    def place_pill(self):
        box = self.canvas.picture_rect()
        size = self.pill.sizeHint()
        bottom = min(self.height(), box.bottom()) if self.canvas.before is not None else self.height()
        self.pill.setGeometry(round(box.center().x()-size.width()/2), round(bottom-size.height()-16), size.width(), size.height())
        self.pill.raise_()


class CategoryBar(QWidget):
    """全部, 收藏, 最近, 自定义 and the eight categories, each with a small round picture of one of its looks."""
    picked = Signal(str)

    def __init__(self, groups, parent=None):
        super().__init__(parent)
        self.buttons, self.keys = {}, [key for key, _name in groups]
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        theme = _theme()
        for number, (key, name) in enumerate(groups):
            button = self.buttons[key] = QPushButton(tr(SHORT_GROUPS.get(key, name)))
            button.setObjectName('looksCategory')
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(tr(name))
            button.setAccessibleName(tr(name))
            button.setIconSize(QSize(20, 20))
            if key in GROUP_ICONS:
                button.setIcon(look_icon(GROUP_ICONS[key], theme.text_secondary))
            self.group.addButton(button, number)
            row.addWidget(button)
        row.addStretch(1)
        self.buttons[''].setChecked(True)
        self.group.idClicked.connect(lambda number: self.picked.emit(self.keys[number]))
        self.examples = {category: next(look.id for look in looks_catalog.LOOKS if look.category == category)
                         for category, _name in looks_catalog.CATEGORIES}

    def current(self):
        button = self.group.checkedButton()
        return self.keys[self.group.id(button)] if button is not None else ''

    def set_current(self, key):
        self.buttons[key].setChecked(True)

    def thumbnail_arrived(self, look_id, image):
        """A look's small picture: the category it stands for shows it in a circle."""
        for category, example in self.examples.items():
            if example == look_id and not image.isNull():
                self.buttons[category].setIcon(QIcon(_round(image, 40)))


def _round(image, side):
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    shape = QPainterPath()
    shape.addEllipse(QRectF(0, 0, side, side))
    painter.setClipPath(shape)
    scale = max(side/image.width(), side/image.height())
    width, height = image.width()*scale, image.height()*scale
    painter.drawImage(QRectF((side-width)/2, (side-height)/2, width, height), image)
    painter.setClipping(False)
    painter.setPen(QPen(QColor(255, 255, 255, 60), 1.5))
    painter.drawEllipse(QPointF(side/2, side/2), side/2-1, side/2-1)
    painter.end()
    return pixmap
