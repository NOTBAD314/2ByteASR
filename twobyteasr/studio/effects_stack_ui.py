"""Widgets of the 动效 page's 画面效果 and 过渡 halves (2026-12-04, user's pick D).

Top to bottom the page is: a stage that test-plays whatever the pointer is over, what the
selection already carries (the effect stack, one row each, or the cut point and its
transition), and the shelf a click adds from. ``effects_library_ui.EffectsLibrary`` owns the
data and the edits; these are the pieces it is built from.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout,
                               QWidget)

from ..i18n import bind_text, tr

STAGE_HEIGHT = 168
STAGE_FRAME = (448, 252)        # what the stage renders at; shown cropped to the strip


def _theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


def rounded(pixmap: QPixmap, size: QSize, radius: float = 6.) -> QPixmap:
    """``pixmap`` covering ``size`` with round corners (row and cut-strip pictures)."""
    result = QPixmap(size)
    result.fill(Qt.GlobalColor.transparent)
    if pixmap is None or pixmap.isNull():
        return result
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size.width(), size.height()), radius, radius)
    painter.setClipPath(path)
    scale = max(size.width() / pixmap.width(), size.height() / pixmap.height())
    wide, tall = pixmap.width() * scale, pixmap.height() * scale
    painter.drawPixmap(QRectF((size.width() - wide) / 2, (size.height() - tall) / 2, wide, tall), pixmap,
                       QRectF(pixmap.rect()))
    painter.end()
    return result


class FxStage(QWidget):
    """The 试播 stage: the picture of whatever is being tried, its name, and a replay button."""

    replay = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('fxStage')
        self.setFixedHeight(STAGE_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.pixmap, self.name, self.hint, self.trying = QPixmap(), '', '', False
        bind_text(self, '试播舞台', property='accessibleName')

    def show_frame(self, pixmap, name='', hint='', trying=False):
        self.pixmap, self.name, self.hint, self.trying = pixmap, name, hint, trying
        self.update()

    def _button(self) -> QRectF:
        return QRectF(self.width() - 44, self.height() - 44, 34, 34)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._button().contains(event.position()):
            self.replay.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        over = self._button().contains(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)
        self.setToolTip(tr('从头再播一次') if over else '')
        super().mouseMoveEvent(event)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(frame, 12, 12)
        painter.setClipPath(path)
        painter.fillRect(frame, QColor(theme.input_surface))
        if not self.pixmap.isNull():
            scale = max(frame.width() / self.pixmap.width(), frame.height() / self.pixmap.height())
            wide, tall = self.pixmap.width() * scale, self.pixmap.height() * scale
            painter.drawPixmap(QRectF((frame.width() - wide) / 2, (frame.height() - tall) / 2, wide, tall),
                               self.pixmap, QRectF(self.pixmap.rect()))
        font = QFont(self.font())
        font.setPixelSize(12)
        painter.setFont(font)
        if self.name:
            words = (tr('试播：') if self.trying else '') + self.name
            wide = painter.fontMetrics().horizontalAdvance(words) + 31
            tag = QRectF(10, 10, min(wide, frame.width() - 20), 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(20, 17, 23, 200))
            painter.drawRoundedRect(tag, 7, 7)
            painter.setBrush(QColor(theme.accent))
            painter.drawEllipse(QPointF(tag.left() + 12, tag.center().y()), 3.5, 3.5)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(tag.adjusted(22, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             painter.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, int(tag.width() - 30)))
        if self.hint:
            font.setPixelSize(11)
            painter.setFont(font)
            band = QRectF(12, frame.height() - 30, frame.width() - 66, 20)
            painter.setPen(QColor(0, 0, 0, 150))
            painter.drawText(band.translated(0, 1), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.hint)
            painter.setPen(QColor(255, 255, 255, 215))
            painter.drawText(band, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.hint)
        button = self._button()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.accent))
        painter.drawEllipse(button)
        import qtawesome as qta
        icon = qta.icon('fa5s.redo-alt', color=theme.text_on_accent).pixmap(14, 14)
        painter.drawPixmap(QPointF(button.center().x() - 7, button.center().y() - 7), icon)
        painter.end()


def section_head(title, note=''):
    """「标题  小字说明 …… 右侧控件」; returns (row widget, title label, note label, layout)."""
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 4, 0, 0)
    layout.setSpacing(8)
    head = QLabel()
    head.setObjectName('fxSection')
    bind_text(head, title)
    small = QLabel()
    small.setObjectName('fxNote')
    bind_text(small, note)
    layout.addWidget(head)
    layout.addWidget(small, 1)
    return row, head, small, layout


def icon_button(icon, tip, *, name='fxIcon', checkable=False):
    from ..design.themed_icons import install_themed_icon
    button = QToolButton()
    button.setObjectName(name)
    button.setCheckable(checkable)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    button.setFixedSize(26, 26)
    button.setIconSize(QSize(12, 12))
    install_themed_icon(button, icon, 'secondary')
    bind_text(button, tip, property='toolTip')
    bind_text(button, tip, property='accessibleName')
    return button


class StackHost(QWidget):
    """The effect rows of one clip, top first; rows are dragged by their grip to reorder."""

    moved = Signal(str, int)            # instance id, new index

    def __init__(self, parent=None):
        super().__init__(parent)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(5)
        self.rows: list = []
        self.drop_index = None

    def clear(self):
        while self.column.count():
            widget = self.column.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.rows = []
        self.drop_index = None

    def add(self, widget):
        self.column.addWidget(widget)
        if isinstance(widget, FxRow):
            self.rows.append(widget)

    def index_at(self, y) -> int:
        for index, row in enumerate(self.rows):
            if y < row.geometry().center().y():
                return index
        return len(self.rows)

    def drag(self, row, global_point, done):
        index = self.index_at(self.mapFromGlobal(global_point).y())
        self.drop_index = None if done else index
        self.update()
        if done:
            current = self.rows.index(row)
            target = index - 1 if index > current else index
            if target != current:
                self.moved.emit(row.identity, target)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_index is None or not self.rows:
            return
        y = (self.rows[self.drop_index].geometry().top() - 3 if self.drop_index < len(self.rows)
             else self.rows[-1].geometry().bottom() + 3)
        painter = QPainter(self)
        painter.setPen(QPen(QColor(_theme().accent), 2))
        painter.drawLine(2, y, self.width() - 2, y)
        painter.end()


class _Grip(QLabel):
    def __init__(self, row):
        super().__init__(row)
        self.row = row
        self.setFixedSize(14, 26)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        bind_text(self, '按住上下拖，换这个效果的先后', property='toolTip')
        self.dragging = False

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(_theme().border_strong))
        for column in (4, 9):
            for line in (7, 12, 17):
                painter.drawEllipse(QPointF(column, line + 1), 1.4, 1.4)
        painter.end()

    def mousePressEvent(self, event):
        self.dragging = event.button() == Qt.MouseButton.LeftButton
        event.accept()

    def mouseMoveEvent(self, event):
        if self.dragging and isinstance(self.row.parentWidget(), StackHost):
            self.row.parentWidget().drag(self.row, event.globalPosition().toPoint(), False)

    def mouseReleaseEvent(self, event):
        if self.dragging and isinstance(self.row.parentWidget(), StackHost):
            self.row.parentWidget().drag(self.row, event.globalPosition().toPoint(), True)
        self.dragging = False


class FxRow(QFrame):
    """One applied effect: picture, name, its main value, keyframe, on/off and remove.

    The chosen row carries the rest of its values underneath (``more``).
    """

    chosen = Signal(str)
    toggled = Signal(str, bool)
    removed = Signal(str)

    def __init__(self, identity, title, picture, *, enabled=True, parent=None):
        super().__init__(parent)
        self.identity = identity
        self.setObjectName('fxRow')
        self.setProperty('on', False)
        self.setProperty('off', not enabled)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.grip = _Grip(self)
        head.addWidget(self.grip)
        self.thumb = QLabel()
        self.thumb.setFixedSize(60, 36)
        self.thumb.setPixmap(rounded(picture, QSize(60, 36)))
        head.addWidget(self.thumb)
        self.title = QLabel(title)
        self.title.setObjectName('fxRowTitle')
        self.title.setMinimumWidth(48)
        self.title.setMaximumWidth(92)
        self.title.setToolTip(title)
        head.addWidget(self.title)
        self.middle = QHBoxLayout()
        self.middle.setSpacing(6)
        head.addLayout(self.middle, 1)
        self.eye = icon_button('fa5s.eye' if enabled else 'fa5s.eye-slash', '先关掉这个效果（不删除）' if enabled else '重新打开这个效果',
                               checkable=True)
        self.eye.setChecked(enabled)
        self.eye.clicked.connect(lambda checked: self.toggled.emit(self.identity, bool(checked)))
        self.close = icon_button('fa5s.times', '拿掉这个效果')
        self.close.clicked.connect(lambda: self.removed.emit(self.identity))
        self.tail = QHBoxLayout()
        self.tail.setSpacing(2)
        head.addLayout(self.tail)
        head.addWidget(self.eye)
        head.addWidget(self.close)
        outer.addLayout(head)
        self.more = QWidget(self)
        self.more.hide()
        outer.addWidget(self.more)
        self.setAccessibleName(title)

    def set_on(self, on):
        if bool(self.property('on')) != bool(on):
            self.setProperty('on', bool(on))
            for widget in (self, self.title):
                widget.style().unpolish(widget)
                widget.style().polish(widget)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.chosen.emit(self.identity)
        super().mousePressEvent(event)


class CutStrip(QWidget):
    """「片段 3 ｜ ◆ 推镜 0.50 秒 ｜ 片段 4」: the cut point the 过渡 page is working on."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.left = self.right = ('', QPixmap())
        self.middle = ''
        self.active = False

    def show_cut(self, left, right, middle, active):
        self.left, self.right, self.middle, self.active = left, right, middle, active
        self.update()

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        font = QFont(self.font())
        font.setPixelSize(12)
        painter.setFont(font)
        half = self.width() / 2
        for index, (name, picture) in enumerate((self.left, self.right)):
            plate = QRectF(0 if index == 0 else half + 2, 1, half - 2, 44)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.surface))
            painter.drawRoundedRect(plate, 9, 9)
            thumb = QRectF(plate.left() + 4 if index == 0 else plate.right() - 64, plate.top() + 4, 60, 36)
            if not picture.isNull():
                painter.drawPixmap(thumb.topLeft(), rounded(picture, QSize(60, 36)))
            else:
                painter.setBrush(QColor(theme.surface_elevated))
                painter.drawRoundedRect(thumb, 6, 6)
            # The clip's name sits on its picture, so the middle keeps the room for the transition's name.
            band = QRectF(thumb.left(), thumb.bottom() - 14, thumb.width(), 15)
            clip = QPainterPath()
            clip.addRoundedRect(thumb, 6, 6)
            painter.save()
            painter.setClipPath(clip)
            painter.fillRect(band, QColor(12, 10, 14, 170))
            painter.restore()
            small = QFont(font)
            small.setPixelSize(10)
            painter.setFont(small)
            painter.setPen(QColor(255, 255, 255, 230))
            painter.drawText(band, Qt.AlignmentFlag.AlignCenter, name)
        font.setBold(self.active)
        font.setPixelSize(13)
        painter.setFont(font)
        wide = min(self.width() - 148, painter.fontMetrics().horizontalAdvance(self.middle) + 34)
        pill = QRectF(half - wide / 2, 5, wide, 36)
        painter.setBrush(QColor(theme.accent_soft if self.active else theme.surface_elevated))
        painter.setPen(QPen(QColor(theme.accent if self.active else theme.border_strong), 1.5))
        painter.drawRoundedRect(pill, 18, 18)
        painter.setPen(QColor(theme.accent_text if self.active else theme.text_muted))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter,
                         painter.fontMetrics().elidedText(self.middle, Qt.TextElideMode.ElideRight, int(wide - 20)))
        painter.end()


def quiet_button(text, tip=''):
    button = QPushButton()
    button.setObjectName('fxQuiet')
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setMinimumHeight(28)
    bind_text(button, text)
    if tip:
        bind_text(button, tip, property='toolTip')
    return button


def link_button(text, tip=''):
    button = QPushButton()
    button.setObjectName('fxLink')
    button.setFlat(True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    bind_text(button, text)
    if tip:
        bind_text(button, tip, property='toolTip')
    return button
