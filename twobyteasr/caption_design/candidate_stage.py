"""The left side of the caption candidate window: the large picture, its timeline and the row of candidate cards.

The large picture lays the candidate's own transparent frames on the user's picture, so every candidate and the
caption they have now are seen on the same frame, at the same place, at the same moment. A preview without
transparent frames (an older one, or one picture only) is shown as it was rendered.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton, QSizePolicy,
                               QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from .candidate_controls import SeekSlider

PICTURE = QSize(1920, 1080)
MINE, DARK, LIGHT, CHECKER = range(4)           # what lies under the caption
GROUNDS = {DARK: '#20262e', LIGHT: '#e9e7df', CHECKER: '#d2d4d1'}
RADIUS = 14
CARD_HEIGHT, CARD_LABEL = 126, 34
CARD = Qt.ItemDataRole.UserRole+1               # the dict ``paint_card`` draws


def _px(value):
    from ..app.ui_zoom import px
    return px(value)


def checker(painter, rect, side=14):
    painter.fillRect(rect, QColor(GROUNDS[CHECKER]))
    for row in range(int(rect.height()//side)+1):
        for column in range(row % 2, int(rect.width()//side)+1, 2):
            painter.fillRect(QRectF(rect.x()+column*side, rect.y()+row*side, side, side).intersected(rect), QColor('#b8bdb9'))


def caption_box(motion) -> QRectF | None:
    """Where the caption is on the picture, in parts of its width and height."""
    box = motion.get('subject_bbox')
    if not box or len(box) != 4:
        return None
    from pathlib import Path
    width, height = _frame_size(str(Path(motion.get('transparent_frames', ''))/'0000.png'))
    return QRectF(box[0]/width, box[1]/height, (box[2]-box[0])/width, (box[3]-box[1])/height)


_SIZES = {}


def _frame_size(path):
    if path not in _SIZES:
        from PySide6.QtGui import QImageReader
        size = QImageReader(path).size()
        _SIZES[path] = (size.width(), size.height()) if size.isValid() and not size.isEmpty() else (960, 540)
    return _SIZES[path]


class FittedPicture(QLabel):
    """A picture scaled into its space on a neutral ground; a click plays or pauses."""
    clicked = Signal()

    def __init__(self, path='', parent=None):
        super().__init__(parent)
        self.original = QPixmap(path)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(120, 90)
        self.background_mode = 0

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.background_mode == 2:
            checker(painter, QRectF(self.rect()), 16)
        else:
            painter.fillRect(self.rect(), QColor(GROUNDS[DARK if self.background_mode == 0 else LIGHT]))
        painter.end()
        super().paintEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.original.isNull():
            self.setPixmap(self.original.scaled(self.contentsRect().size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class CandidateStage(FittedPicture):
    """``original`` is the frame on show. ``whole`` frames belong to the full picture (and are laid on the
    ground); others are a finished picture of the caption alone and are shown as they are."""

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.scene = QPixmap()              # the user's picture without captions
        self.present = QPixmap()            # the same picture with the caption they have now
        self.box = None                     # ``caption_box``
        self.ground, self.close_up = DARK, False
        self.whole, self.show_present, self.veiled, self.roomy = False, False, False, True
        self.media = '#0e0c10'
        from .generation_stage import GenerationStage
        self.generation = GenerationStage(self)
        self._backdrop, self._backdrop_key = QPixmap(), None
        self.setMinimumSize(240, 150)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)

    # ---- geometry
    def picture_size(self) -> QSize:
        return self.scene.size() if not self.scene.isNull() else PICTURE

    def picture_rect(self) -> QRectF:
        """The whole picture's place on the widget; in close-up it reaches past the edges."""
        picture, width, height = self.picture_size(), self.width(), self.height()
        fit = min(width/picture.width(), height/picture.height())
        plain = self.ground != MINE            # nothing but the caption there: it may sit in the middle
        box = self.box if self.close_up else None
        if box is None or box.isEmpty():
            size = QPointF(picture.width()*fit, picture.height()*fit)
            return QRectF((width-size.x())/2, (height-size.y())/2, size.x(), size.y())
        scale = min(width/(box.width()*picture.width()*1.14), height/(box.height()*picture.height()*1.5), fit*4)
        scale = max(scale, fit)
        wide, high = picture.width()*scale, picture.height()*scale

        def place(space, length, centre):       # keep the picture's edge at the widget's edge where it can be
            middle = space/2-centre*length
            return middle if plain else (space-length)/2 if length <= space else min(0., max(space-length, middle))
        return QRectF(place(width, wide, box.center().x()), place(height, high, box.center().y()), wide, high)

    def area(self) -> QRectF:
        """The rounded part that is painted: the widget, or just the picture when it fills all but a sliver of it."""
        whole, picture = QRectF(self.rect()), self.picture_rect()
        near = self.ground == MINE and not self.close_up and min(picture.width()/whole.width(), picture.height()/whole.height()) > .86
        return whole.intersected(picture) if near else whole

    # ---- painting
    def _ground_picture(self) -> QPixmap:
        rect, ratio = self.picture_rect(), self.devicePixelRatioF()
        key = (self.scene.cacheKey(), self.ground, rect.getRect(), self.size().toTuple(), ratio, self.media)
        if key == self._backdrop_key:
            return self._backdrop
        self._backdrop_key = key
        self._backdrop = QPixmap(round(self.width()*ratio), round(self.height()*ratio))
        self._backdrop.setDevicePixelRatio(ratio)
        self._backdrop.fill(QColor(self.media))
        painter = QPainter(self._backdrop)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.ground == MINE and not self.scene.isNull():
            painter.drawPixmap(rect, self.scene, QRectF(self.scene.rect()))
        elif self.ground == CHECKER:
            checker(painter, QRectF(self.rect()))
        else:
            painter.fillRect(self.rect(), QColor(GROUNDS.get(self.ground, GROUNDS[DARK])))
        painter.end()
        return self._backdrop

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(self.area(), _px(RADIUS), _px(RADIUS))
        painter.setClipPath(clip)
        painter.drawPixmap(0, 0, self._ground_picture())
        if self.show_present and not self.present.isNull():
            painter.drawPixmap(self.picture_rect(), self.present, QRectF(self.present.rect()))
        elif not self.original.isNull():
            if self.whole:
                painter.drawPixmap(self.picture_rect(), self.original, QRectF(self.original.rect()))
            else:
                size = self.original.size().scaled(self.size()-QSize(_px(48), _px(48)), Qt.KeepAspectRatio)
                painter.drawPixmap(QRectF((self.width()-size.width())/2, (self.height()-size.height())/2, size.width(), size.height()),
                                   self.original, QRectF(self.original.rect()))
        if self.veiled and not self.show_present:
            if self.generation.isHidden():
                painter.fillRect(self.rect(), QColor(18, 14, 20, 225))
            else:
                from PySide6.QtGui import QLinearGradient
                shade = QLinearGradient(0, 0, self.width(), 0)
                shade.setColorAt(0, QColor(13, 12, 22, 211))
                shade.setColorAt(.58, QColor(13, 12, 22, 176))
                shade.setColorAt(1, QColor(13, 12, 22, 67))
                painter.fillRect(self.rect(), shade)
        painter.end()

    def resizeEvent(self, event):
        QLabel.resizeEvent(self, event)
        self._place()

    # ---- what floats on the picture
    def set_overlays(self, *, left, right, hint, notice, note):
        self.overlays = dict(left=left, right=right, hint=hint, notice=notice, note=note)
        for widget in self.overlays.values():
            widget.setParent(self)
            widget.installEventFilter(self)     # its words changed: its place too
        self._place()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show) and watched in getattr(self, 'overlays', {}).values():
            self._place()
        return super().eventFilter(watched, event)

    def _place(self):
        overlays = getattr(self, 'overlays', None)
        if not overlays:
            return
        area = self.area().toRect()
        edge, width = _px(12), area.width()
        self.generation.setGeometry(area)
        for name, widget in overlays.items():
            if name == 'note':
                widget.setGeometry(area)
                continue
            size = widget.sizeHint()
            widget.resize(min(size.width(), width-2*edge), size.height())
            x, y = dict(left=(edge, edge), right=(width-edge-widget.width(), edge), hint=((width-widget.width())//2, edge),
                        notice=((width-widget.width())//2, edge))[name]
            widget.move(area.x()+x, area.y()+y)
        left, right = overlays['left'], overlays['right']
        for widget in (overlays['hint'], overlays['notice']):
            widget.resize(widget.width(), left.height())
        beside = left.width()+right.width()+3*edge <= width
        right.move(right.x(), area.y()+(edge if beside else 2*edge+left.height()))
        for widget in (overlays['hint'], overlays['notice']):       # between the two, or below them: the caption is at the bottom
            if widget.width()+2*max(left.width(), right.width())+4*edge > width:
                widget.move(widget.x(), max(left.geometry().bottom(), right.geometry().bottom())+edge)
        self.roomy = width >= _px(560)          # a small picture has no room for the hint
        if not self.roomy:
            overlays['hint'].hide()
        for name in ('left', 'right', 'hint', 'notice'):
            overlays[name].raise_()


class StageBar(QFrame):
    """A small two-way switch on the picture; the ground one also offers three plain grounds."""
    picked = Signal(int)

    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self.setObjectName('stageBar')
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.group, self.buttons = QButtonGroup(self), []
        for index, (label, tip) in enumerate(labels):
            button = QPushButton()
            button.setObjectName('stageChoice')
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
            bind_text(button, label)
            bind_text(button, tip, property='toolTip')
            self.group.addButton(button, index)
            self.buttons.append(button)
            row.addWidget(button)
        self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.picked)


class GroundDots(QWidget):
    """Dark, light or checkered, as three small dots; only in view while 「只看字」 is on."""
    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 0, 6, 0)
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        for ground, tip in ((DARK, '深色底'), (LIGHT, '浅色底'), (CHECKER, '棋盘底')):
            dot = _Dot(ground)
            bind_text(dot, tip, property='toolTip')
            bind_text(dot, tip, property='accessibleName')
            self.group.addButton(dot, ground)
            row.addWidget(dot)
        self.group.button(DARK).setChecked(True)
        self.group.idClicked.connect(self.picked)


class _Dot(QAbstractButton):
    def __init__(self, ground):
        super().__init__()
        self.ground = ground
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(_px(20), _px(20))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        path = QPainterPath()
        path.addEllipse(rect)
        painter.save()
        painter.setClipPath(path)
        if self.ground == CHECKER:
            checker(painter, rect, rect.width()/4)
        else:
            painter.fillRect(rect, QColor(GROUNDS[self.ground]))
        painter.restore()
        painter.setPen(QPen(QColor('#ec8db0') if self.isChecked() else QColor(255, 255, 255, 190 if self.underMouse() else 110),
                            2.2 if self.isChecked() else 1.2))
        painter.drawEllipse(rect)


class StageNote(QWidget):
    """Centred on the dimmed picture: what is being made, or why there is nothing to see."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        column = QVBoxLayout(self)
        column.setContentsMargins(40, 56, 40, 40)
        column.setSpacing(10)
        column.addStretch(1)
        self.title, self.text, self.more = QLabel(), QLabel(), QLabel()
        for label, name in ((self.title, 'noteTitle'), (self.text, 'noteText'), (self.more, 'noteMore')):
            label.setObjectName(name)
            label.setAlignment(Qt.AlignCenter)
            label.setWordWrap(True)
            column.addWidget(label)
        column.addStretch(1)
        self.hide()

    def show_note(self, title, text='', more=''):
        for label, words in ((self.title, title), (self.text, text), (self.more, more)):
            if label.text() != words:
                label.setText(words)
            label.setVisible(bool(words))


class CandidateTimeline(SeekSlider):
    """The six seconds of the preview: entrance, rest and exit at their real lengths, with a playhead."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setRange(0, 143)
        self.setMinimumWidth(60)
        self.setCursor(Qt.PointingHandCursor)
        self.parts, self.looped, self.theme = (0., 1.), -1, None      # where rest begins and ends; the part on repeat

    def set_parts(self, start, end, looped):
        if (self.parts, self.looped) != ((start, end), looped):
            self.parts, self.looped = (max(0., min(1., start)), max(0., min(1., end))), looped
            self.update()

    def sizeHint(self):
        return QSize(_px(220), _px(42))

    def minimumSizeHint(self):
        return QSize(60, _px(42))

    def _edges(self):
        return _px(6), max(1, self.width()-2*_px(6))

    def _seek(self, event):
        left, width = self._edges()
        span = self.maximum()-self.minimum()
        self.setValue(self.minimum()+max(0, min(span, round((event.position().x()-left)/width*span))))
        event.accept()

    def paintEvent(self, _event):
        theme = self.theme
        if theme is None:
            return
        from ..design.ui_theme import blend_hex
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        left, width = self._edges()
        top, high = _px(7), self.height()-_px(9)
        at = left+width*(self.value()-self.minimum())/max(1, self.maximum()-self.minimum())
        font = QFont(self.font())
        font.setPixelSize(_px(12))
        painter.setFont(font)
        painter.setOpacity(1 if self.isEnabled() else .4)
        bounds = (0., *self.parts, 1.)
        for index, name in enumerate(('入场', '停留', '退场')):
            rect = QRectF(left+width*bounds[index]+(1 if index else 0), top, width*(bounds[index+1]-bounds[index])-(1 if index else 0), high)
            if rect.width() < 2:
                continue
            path = QPainterPath()
            path.addRoundedRect(rect, min(_px(8), rect.width()/2), _px(8))
            ground = theme.surface_elevated if index == 1 else theme.accent_soft
            painter.fillPath(path, QColor(ground))
            painter.save()
            painter.setClipPath(path)
            if self.isEnabled():
                painter.fillRect(QRectF(left, top, at-left, high), QColor(blend_hex(ground, theme.accent, .34)))
            painter.restore()
            painter.setPen(QPen(QColor(theme.accent_text if index == self.looped else theme.border_strong), 1.6 if index == self.looped else 1))
            painter.drawPath(path)
            words = tr(name) if self.isEnabled() else ''
            if words and painter.fontMetrics().horizontalAdvance(words)+_px(8) <= rect.width():
                painter.setPen(QColor(theme.text))
                painter.drawText(rect, Qt.AlignCenter, words)
        if not self.isEnabled():
            return
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.accent_text))
        painter.drawRoundedRect(QRectF(at-1, _px(4), 2, self.height()-_px(4)), 1, 1)
        painter.drawEllipse(QPointF(at, _px(6)), _px(5.5), _px(5.5))
        if self.hasFocus():
            painter.setPen(QPen(QColor(theme.focus), 1.6))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(QPointF(at, _px(6)), _px(7.5), _px(7.5))


# ---------------------------------------------------------------- the cards

def card_picture(stage, frame, box, size, ratio) -> QPixmap:
    """The band of the picture the caption is in, at the card's size."""
    out = QPixmap(round(size.width()*ratio), round(size.height()*ratio))
    out.fill(QColor(GROUNDS[DARK]))
    painter = QPainter(out)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    area = QRectF(out.rect())
    if box is None or box.isEmpty():            # a picture of the caption alone, or the whole frame
        target = frame.size().scaled(out.size(), Qt.KeepAspectRatio)
        painter.drawPixmap(QRectF((area.width()-target.width())/2, (area.height()-target.height())/2, target.width(), target.height()),
                           frame, QRectF(frame.rect()))
    else:
        picture = stage.picture_size()
        wide = max(box.width()*picture.width()*1.12, box.height()*picture.height()*1.3*area.width()/area.height(), picture.width()*.3)
        wide = min(wide, picture.width())
        scale = area.width()/wide
        x = min(max(0., box.center().x()*picture.width()-wide/2), picture.width()-wide)
        high = area.height()/scale
        spare = high > picture.height()         # a card taller than the picture is wide (narrow window): the picture in the
        y = (picture.height()-high)/2 if spare else min(max(0., box.center().y()*picture.height()-high/2), picture.height()-high)
        target = QRectF(-x*scale, -y*scale, picture.width()*scale, picture.height()*scale)
        if spare and not stage.scene.isNull():  # middle, over its own colours
            cover = stage.scene.rect().size().scaled(out.size(), Qt.KeepAspectRatioByExpanding)
            painter.drawPixmap(QRectF((area.width()-cover.width())/2, (area.height()-cover.height())/2, cover.width(), cover.height()),
                               stage.scene, QRectF(stage.scene.rect()))
            painter.fillRect(area, QColor(0, 0, 0, 120))
        if not stage.scene.isNull():
            painter.drawPixmap(target, stage.scene, QRectF(stage.scene.rect()))
        painter.drawPixmap(target, frame, QRectF(frame.rect()))
    painter.end()
    out.setDevicePixelRatio(ratio)
    return out


def paint_card(painter, rect, card, theme, *, selected, hovered):
    from ..design.typography import heavy_font
    painter.save()
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    rect = QRectF(rect).adjusted(2, 2, -2, -2)
    path = QPainterPath()
    path.addRoundedRect(rect, _px(12), _px(12))
    painter.fillPath(path, QColor(theme.accent_soft if selected else theme.surface_elevated if hovered else theme.surface))
    label = _px(CARD_LABEL)
    view = QRectF(rect.x(), rect.y(), rect.width(), rect.height()-label)
    painter.setClipPath(path)
    picture = card.get('picture')
    if callable(picture):                       # made for this very size, and kept by whoever made it
        picture = picture(view.size().toSize(), painter.device().devicePixelRatioF())
    if picture is not None and not picture.isNull():
        painter.drawPixmap(view, picture, QRectF(picture.rect()))
    else:
        painter.fillRect(view, QColor(theme.media))
    font = painter.font()
    if card.get('palette'):
        values = card['palette']
        sw = view.width()/len(values)
        for i, colour in enumerate(values):
            painter.fillRect(QRectF(view.x()+i*sw, view.y(), sw+1, view.height()), QColor(colour))
    if card.get('veil'):
        painter.fillRect(view, QColor(18, 14, 20, 124 if card.get('palette') else 205))
        font.setPixelSize(_px(12))
        painter.setFont(font)
        painter.setPen(QColor(card.get('veil_ink') or '#f4eee9'))
        painter.drawText(view.adjusted(_px(6), 0, -_px(6), 0), Qt.AlignCenter | Qt.TextWordWrap, card['veil'])
    painter.setClipping(False)
    row = QRectF(rect.x()+_px(9), rect.bottom()-label, rect.width()-_px(18), label)
    side = _px(20)
    key = QRectF(row.x(), row.center().y()-side/2, side, side)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(theme.accent if selected else theme.selected))
    painter.drawRoundedRect(key, _px(7), _px(7))
    heavy_font(font).setPixelSize(_px(12))
    painter.setFont(font)
    painter.setPen(QColor((theme.text_on_accent or '#ffffff') if selected else theme.text_secondary))
    painter.drawText(key, Qt.AlignCenter, card['key'])
    right, badge, narrow = row.right(), card.get('badge', ''), rect.width() < _px(150)
    if badge:
        plain = QFont(painter.font())
        plain.setFamilies(card['font'].families() or [card['font'].family()])
        plain.setPixelSize(_px(11.5))
        plain.setWeight(QFont.Medium)
        painter.setFont(plain)
        if narrow:                              # only the dot: the name needs the room
            badge = ''
        wide = painter.fontMetrics().horizontalAdvance(badge)
        painter.setPen(QColor(theme.text_secondary))
        painter.drawText(QRectF(right-wide, row.y(), wide+1, label), Qt.AlignVCenter, badge)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(card['dot']))
        painter.drawEllipse(QPointF(right-wide-_px(3 if narrow else 9), row.center().y()), _px(3.6), _px(3.6))
        right -= wide+_px(9 if narrow else 20)
    font.setPixelSize(_px(12.5 if narrow else 13))
    painter.setFont(font)
    painter.setPen(QColor(theme.text))
    gap = _px(6 if narrow else 8)
    name = QRectF(key.right()+gap, row.y(), max(0., right-key.right()-gap), label)
    painter.drawText(name, Qt.AlignVCenter, painter.fontMetrics().elidedText(card['name'], Qt.ElideRight, int(name.width())))
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(theme.accent_text if selected else theme.border_strong if hovered else theme.border), 2.4 if selected else 1.2))
    painter.drawRoundedRect(rect, _px(12), _px(12))
    painter.restore()


class _CardDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        strip = self.parent()
        card = index.data(CARD)
        if card and strip.theme is not None:
            paint_card(painter, option.rect.adjusted(0, 0, -_px(6), 0), dict(card, font=strip.font()), strip.theme,
                       selected=bool(option.state & QStyle.State_Selected) and not strip.muted,
                       hovered=bool(option.state & QStyle.State_MouseOver))


class CandidateStrip(QListWidget):
    """One row of candidate cards; more than fit scroll sideways."""

    def __init__(self):
        super().__init__()
        self.setObjectName('candidateList')
        self.theme, self.muted = None, False        # muted: 「现在的字幕」 is on show, no card is
        self.setFlow(QListWidget.LeftToRight)
        self.setWrapping(False)
        self.setHorizontalScrollMode(QListWidget.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # the wheel and the keys move it; half a card shows there is more
        self.setSpacing(0)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setItemDelegate(_CardDelegate(self))
        self.setFixedHeight(CARD_HEIGHT)
        self.shown = 3                              # cards side by side

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_cards()

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        turn = event.angleDelta()
        bar.setValue(bar.value()-round((turn.y() or turn.x())/120*self.card_width()/2))
        event.accept()

    def card_width(self) -> int:
        count = max(1, min(self.shown, self.count()))
        shown = count if self.count() <= self.shown else count-.4       # the last one is cut: there are more
        return max(_px(112), int(self.viewport().width()/shown))

    def fit_cards(self):
        for index in range(self.count()):
            self.item(index).setSizeHint(QSize(self.card_width(), self.viewport().height()))


class PresentCard(QAbstractButton):
    """「现在的字幕」 beside the candidates, drawn as one of them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.card, self.theme = dict(key='0', name=''), None
        self.setFixedHeight(CARD_HEIGHT)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_picture(self, picture, veil=''):
        self.card = dict(self.card, picture=picture, veil=veil)
        self.update()

    def event(self, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def paintEvent(self, _event):
        if self.theme is not None:
            paint_card(QPainter(self), self.rect(), dict(self.card, name=self.text(), font=self.font()), self.theme,
                       selected=self.isChecked(), hovered=self.underMouse() and self.isEnabled())


class PlayButton(QToolButton):
    """The round play button; its icon follows what is playing."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('stagePlay')
        self.setFixedSize(40, 40)
        self.setIconSize(QSize(20, 20))
        self.setCursor(Qt.PointingHandCursor)
