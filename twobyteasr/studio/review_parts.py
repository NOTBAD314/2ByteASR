"""The pieces of 「改了什么」 in the 「AI 剪辑」 window (2026-12-23, the user's pick 丙 看片时顺手圈): the strip of pictures with
its pins, the cards of what the AI did, the notes, the line drawn on the picture and the small box to write in.

Everything paints itself in the colours of the theme of that moment and follows the interface zoom (``px``). Nothing in
here reads or writes the project: ``review_desk_ui`` gives the pieces their rows and listens to them.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import namedtuple
from functools import lru_cache

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QImage, QInputMethodEvent, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QTextLayout, QTextOption)
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QScrollArea, QSizePolicy, QWidget

from ..app.ui_zoom import set_sheet
from ..design.home_colours import Face
from ..design.interface_zoom import px
from ..design.page_paint import body_font, draw_glyph
from ..design.theme_manager import theme_key
from ..design.themed_icons import install_themed_icon
from ..design.ui_theme import blend_hex, theme_definition
from ..i18n import tr
from .ai_cut_ui import _cover
from .cut_parts import PanelButton, ThreeWay, begin, cut_look, legible, words
from .video_filmstrip import FilmstripCache, FilmstripView
from .video_viewport import VideoViewportHost, fitted_video_rect

RING_SLOT = 8                               # mpv draws higher ones on top; ``studio_mpv`` and the masks have 0 to 7
RING, ROUND_RING = '#e8364f', '#ffffff'     # on the film, so the same in every theme
ASK, ASK_INK, ASK_SIDE = '#ffb84a', '#2a1a08', '#b97a1c'        # a place the person said something about
STRIP, STRIP_MOST, PIN, CELL = 86, 160, 32, 72         # logical px: the pictures' height, a pin, the width of one picture
FADE = 26                                    # logical px: how far a cut card runs out into its panel
# what an edit is about (``edit_ledger``'s ``about`` up to its colon): its sign
SIGNS = {'camera': 'fa5s.search-plus', 'effect': 'fa5s.star', 'transition': 'fa5s.exchange-alt', 'sound': 'fa5s.music',
         'code': 'fa5s.paint-brush', 'title': 'fa5s.font', 'image': 'fa5s.image', 'picture': 'fa5s.image',
         'cut': 'fa5s.cut', 'split': 'fa5s.cut',
         'trim': 'fa5s.cut', 'delete': 'fa5s.cut', 'fade': 'fa5s.adjust', 'blend': 'fa5s.adjust', 'move': 'fa5s.arrows-alt',
         'speed': 'fa5s.tachometer-alt'}
SAID, OTHER = 'fa5s.comment-dots', 'fa5s.magic'

DeskLook = namedtuple('DeskLook', 'frame card box box_ink alarm')    # ``alarm``: a warning on the darker panels


@lru_cache(maxsize=4)
def _desk_look(key) -> DeskLook:
    theme = theme_definition(key)
    frame = blend_hex(theme.panel, theme.text, .13) if theme.is_light else blend_hex(theme.panel, '#000000', .42)
    return DeskLook(frame, theme.panel, theme.surface_elevated, theme.text, legible(theme.warning, frame, theme.text, 4.5))


def desk_look() -> DeskLook:
    return _desk_look(theme_key())


def sign_of(about) -> str:
    return SIGNS.get(str(about or '').split(':')[0], OTHER)


def merged(places, gap) -> list:
    """``[(x, [what is there])]`` with at least ``gap`` between any two: what would touch stands together at the first
    one's place. ``places``: ``(x, what)`` in order."""
    found = []
    for x, what in places:
        if found and x - found[-1][0] < gap:
            found[-1][1].append(what)
        else:
            found.append((x, [what]))
    return found


# ---------------------------------------------------------------- words and buttons

class Paragraph(QLabel):
    """Words over as many lines as they need, ending in … after ``most``; a screen reader reads all of them."""

    def __init__(self, text='', size=15., ink='ink', *, heavy=False, most=0, parent=None):
        super().__init__(text, parent)
        self.text_size, self.ink, self.heavy, self.most = size, ink, heavy, most
        self.setProperty('uiZoomOwnSize', True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def lines(self, width) -> list:
        """``(text, y, height)`` of each line at this width."""
        font, found, y, text = body_font(self.text_size, heavy=self.heavy), [], 0., self.text()
        layout = QTextLayout(text, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1, width))
            start, step = line.textStart(), line.height() * 1.12
            found.append((text[start:start + line.textLength()], y, step))
            y += step
            if self.most and len(found) == self.most:
                found[-1] = (text[start:], y - step, step)        # ``words`` shortens it
                break
        layout.endLayout()
        return found

    def fit(self, width) -> int:
        lines = self.lines(width) if self.text() else []
        return round(lines[-1][1] + lines[-1][2] + .5) if lines else 0

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            colour = desk_look().alarm if self.ink == 'alarm' else getattr(cut_look(), self.ink)
            for text, y, height in self.lines(self.width()):
                words(painter, QRectF(0, y, self.width(), height), text.rstrip(), self.text_size, colour, heavy=self.heavy)
        finally:
            painter.end()

    def refresh_theme_palette(self):
        self.update()


class DeskButton(PanelButton):
    """``PanelButton`` in a dialog: Enter never presses it by itself, and ``behind`` names the ground it stands on."""

    def __init__(self, text='', icon='', *, behind='card', **looks):
        super().__init__(text, icon, **looks)
        self.behind = behind
        self.setAutoDefault(False)

    def _ground(self, _home):
        return getattr(desk_look(), self.behind)

    def show_icon(self, name):
        if self.icon_name() != name:
            install_themed_icon(self, name, 'accent')
            self.updateGeometry()


def round_button(icon):
    button = DeskButton('', icon, kind='main', height=40, size=15, pad=0)
    button.least_width, button.radius = 40, 20
    return button


def icon_button(icon):
    button = DeskButton('', icon, height=36, size=13, pad=0)
    button.least_width = 36
    return button


class Sides(ThreeWay):
    """「镜头 | 改了什么」 as wide as its words."""

    def __init__(self, choices, parent=None):
        super().__init__(choices, parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def apply_ui_zoom(self, factor):
        super().apply_ui_zoom(factor)
        self.setFixedHeight(px(40))
        for button in getattr(self, 'buttons', {}).values():
            button.setMinimumWidth(button.sizeHint().width() + px(20))


class Cross(DeskButton):
    """The small × of a note."""

    def __init__(self, parent=None):
        super().__init__('', 'fa5s.times', kind='quiet', height=28, size=12, pad=0, parent=parent)
        self.least_width = 28

    def base_face(self, _home):
        return Face(desk_look().card, cut_look().mute, '', cut_look().mute)


# ---------------------------------------------------------------- frames, one under the other

class Frame(QWidget):
    """One of the two darker panels at the right."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            painter.setBrush(QColor(desk_look().frame))
            painter.drawRoundedRect(QRectF(self.rect()), px(16), px(16))
        finally:
            painter.end()

    def refresh_theme_palette(self):
        self.update()


class Card(QWidget):
    """A rounded card in a panel; ``fit(width)`` places what is on it and says how high it is."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            painter.setBrush(QColor(desk_look().card))
            painter.drawRoundedRect(QRectF(self.rect()), px(13), px(13))
        finally:
            painter.end()

    def refresh_theme_palette(self):
        self.update()


class Fade(QWidget):
    """The upper or the lower (``under``) edge of a pile where a card is cut."""

    def __init__(self, pile, under):
        super().__init__(pile)
        self.under = under
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter, ground = QPainter(self), QColor(desk_look().frame)
        run = QLinearGradient(0, 0, 0, self.height())
        run.setColorAt(1 if self.under else 0, ground)
        ground.setAlpha(0)
        run.setColorAt(0 if self.under else 1, ground)
        painter.fillRect(self.rect(), run)
        painter.end()

    def refresh_theme_palette(self):
        self.update()


class Pile(QScrollArea):
    """Cards one under the other, each kept for as long as its key is there; they scroll when there is no room."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('reviewPile')
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.inside = QWidget()
        self.inside.setObjectName('reviewPileInside')
        self.setWidget(self.inside)
        self.cards, self.need = {}, 0
        self.over, self.under = Fade(self, False), Fade(self, True)
        self.verticalScrollBar().valueChanged.connect(self._edges)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._edges()

    def _edges(self, *_value):
        """Where an edge goes through a card, the card runs out into the panel."""
        wide, high, top = self.viewport().width(), self.viewport().height(), self.verticalScrollBar().value()
        for fade, edge, y in ((self.over, top, 0), (self.under, top + high, high - px(FADE))):
            fade.setGeometry(0, y, wide, px(FADE))
            fade.setVisible(any(card.y() + px(2) < edge < card.y() + card.height() - px(2) for card in self.cards.values()))
            fade.raise_()

    def whole_to(self, most) -> int:
        """The height of the whole cards in ``most``, or ``most`` when that would leave much of it unused."""
        whole = max((card.y() + card.height() for card in self.cards.values() if card.y() + card.height() <= most), default=0)
        return whole if most - whole < px(64) else most

    def show_cards(self, wanted, make):
        """``wanted``: ``{key: value}``; a new key gets ``make(key)``, every card then ``tell(value)``."""
        for key in [key for key in self.cards if key not in wanted]:
            card = self.cards.pop(key)
            card.hide()
            card.deleteLater()
        for key, value in wanted.items():
            if key not in self.cards:
                self.cards[key] = make(key)
                self.cards[key].setParent(self.inside)
                self.cards[key].show()
            self.cards[key].tell(value)
        self.cards = {key: self.cards[key] for key in wanted}

    def fit(self, width) -> int:
        """Place the cards for this width; the height they all need."""
        y = 0
        for card in self.cards.values():
            high = card.fit(width)
            card.setGeometry(0, y, width, high)
            y += high + px(8)
        self.need = max(0, y - px(8))
        self.inside.resize(width, self.need)
        self._edges()
        return self.need


class EditCard(Card):
    """One thing the AI did at this moment: what, why, 「撤掉」 and 「锁住」."""

    withdraw, lock = Signal(str), Signal(str)

    def __init__(self, identity, parent=None):
        super().__init__(parent)
        self.identity = identity
        self.what = Paragraph(size=16.5, heavy=True, most=2, parent=self)
        self.why = Paragraph(size=14, ink='soft', most=3, parent=self)
        self.note = Paragraph(size=13.5, ink='warn', most=3, parent=self)
        self.shut = Paragraph(tr('锁住了，AI 不会改这里'), 13.5, 'link', most=2, parent=self)
        self.back = DeskButton('', 'fa5s.undo', height=36, size=14, pad=12, parent=self)
        self.keep = DeskButton('', 'fa5s.lock', height=36, size=14, pad=12, parent=self)
        self.back.clicked.connect(lambda: self.withdraw.emit(self.identity))
        self.keep.clicked.connect(lambda: self.lock.emit(self.identity))

    def tell(self, value):
        """``value``: ``row``, ``words`` (what stands in the buttons' place, or beside the question), ``asks``, ``locked``."""
        row, self.past, self.locked = value['row'], value['past'], value['locked']
        self.what.setText(row['what'])
        self.what.ink = 'mute' if self.past else 'ink'
        self.why.setText(row['why'])
        self.note.setText(value['words'])
        self.note.ink = 'mute' if self.past else 'warn' if value['asks'] else 'soft'
        self.back.setText(tr('连我改的一起撤') if value['asks'] else tr('撤掉'))
        self.back.kind = 'main' if value['asks'] else 'up'
        self.keep.setText(tr('解锁') if value['locked'] else tr('锁住'))
        self.keep.show_icon('fa5s.unlock' if value['locked'] else 'fa5s.lock')
        self.back.setAccessibleName(f'{self.back.text()}：{row["what"]}')
        self.keep.setAccessibleName(f'{self.keep.text()}：{row["what"]}')
        self.back.setVisible(not self.past)
        self.keep.setVisible(not self.past and not value['asks'])
        self.update()

    def fit(self, width) -> int:
        left, wide, y = px(14), width - px(26), px(12)
        for part, gap in ((self.what, 0), (self.why, 1), (self.note, 5), (self.shut, 5)):
            aside = px(20) if part is self.shut else 0          # its padlock stands there
            high = part.fit(wide - aside) if part is not self.shut or self.locked else 0
            part.setVisible(high > 0)
            if high:
                part.setGeometry(left + aside, y + px(gap), wide - aside, high)
                y += px(gap) + high
        if not self.past:
            y, x = y + px(9), left
            for button in (self.back, self.keep):
                size = button.sizeHint()
                button.setGeometry(x, y, size.width(), size.height())
                x += size.width() + px(8)
            y += self.back.sizeHint().height()
        return y + px(12)

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        if self.locked:
            painter = begin(self)
            try:
                line = self.shut.geometry()
                draw_glyph(painter, 'fa5s.lock', cut_look().link, QPointF(line.left() - px(13), line.top() + px(9.5)), px(12))
            finally:
                painter.end()


class NoteCard(Card):
    """One note: its picture with the ring on it, when, the sentence, and what the AI answered. All of both can be read: a
    long sentence, and every answer, stand under the picture over the whole width."""
    BESIDE = 62                             # logical px: what may stand beside the picture, a line more than it is high

    chosen, gone = Signal(str), Signal(str)

    def __init__(self, identity, parent=None):
        super().__init__(parent)
        self.identity, self.note, self.picture, self.aspect = identity, {}, None, 16 / 9
        self.said = Paragraph(size=15, parent=self)
        self.answer = Paragraph(size=13.5, ink='soft', parent=self)
        self.cross = Cross(self)
        self.cross.clicked.connect(lambda: self.gone.emit(self.identity))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def tell(self, value):
        self.note, self.picture, self.aspect = value['note'], value['picture'], value.get('aspect') or 16 / 9
        self.said.setText(self.note['text'])
        say, said = self.note['answer'], {'handed': tr('交给 AI 了，等它改')}
        said['done'] = tr('AI 说改好了：{say}（没标是哪一处，请看一眼）', say=say) if self.note.get('unnamed') else tr('改好了：{say}', say=say)
        said['left'] = tr('AI 说改好了，但没查到改动：{say}（点这里再说一次）', say=say) if self.note.get('claimed') else tr(
            '没改：{say}（点这里再说一次）', say=say)
        self.answer.setText(said.get(self.note['state'], ''))
        self.said.ink = 'soft' if self.note['state'] in ('done', 'left') else 'ink'
        self.answer.ink = 'warn' if self.note['state'] == 'left' else 'link' if self.note['state'] == 'done' else 'mute'
        self.cross.setAccessibleName(tr('删掉这条：{text}', text=self.note['text']))
        self.setAccessibleName(f'{self.when()} {self.note["text"]} {self.answer.text()}'.strip())
        self.update()

    def when(self) -> str:
        at = self.note.get('at_ms')
        return tr('这一段已经剪掉了') if at is None else whole(at)

    def fit(self, width) -> int:
        left, under = px(8) + px(96) + px(11), px(8) + px(54)
        wide, y = width - left - px(36), px(8) + px(19)
        high = self.said.fit(wide)
        if high > px(self.BESIDE):
            left, wide, y = px(14), width - px(14) - px(12), under + px(6)
            high = self.said.fit(wide)
        self.said.setGeometry(left, y, wide, high)
        y += high
        self.answer.setVisible(bool(self.answer.text()))
        if self.answer.text():
            left, wide, y = px(14), width - px(14) - px(12), max(y + px(3), under + px(6))
            high = self.answer.fit(wide)
            self.answer.setGeometry(left, y, wide, high)
            y += high
        size = self.cross.sizeHint()
        self.cross.setGeometry(width - px(4) - size.width(), px(4), size.width(), size.height())
        return max(px(70), y + px(9))

    def film(self) -> QRectF:
        """Where the film is in the card's picture: a ring is shares of the film, and an upright one has bars beside it."""
        return QRectF(fitted_video_rect(QSize(px(96), px(54)), self.aspect)).translated(px(8), px(8))

    def paintEvent(self, event):  # noqa: N802 - Qt override
        super().paintEvent(event)
        painter = begin(self)
        try:
            place, film = QRectF(px(8), px(8), px(96), px(54)), self.film()
            if film.width() < place.width() - 1 or film.height() < place.height() - 1:
                draw_rounded(painter, place, None, px(8))
            draw_rounded(painter, film, self.picture, px(8))
            draw_ring(painter, film, self.note.get('ring') or (), px(54) / 483 * 1.5)
            words(painter, QRectF(place.right() + px(11), px(8), self.width() - place.right() - px(47), px(19)), self.when(), 14,
                  cut_look().mute, heavy=True)
        finally:
            painter.end()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.chosen.emit(self.identity)


# ---------------------------------------------------------------- on the picture

def whole(ms) -> str:
    """``0:33``, from an hour on ``1:02:33``."""
    minutes, seconds = divmod(max(0, int(ms)) // 1000, 60)
    return f'{minutes // 60}:{minutes % 60:02}:{seconds:02}' if minutes >= 60 else f'{minutes}:{seconds:02}'


def draw_rounded(painter, place, picture, radius):
    """``picture`` over all of ``place`` with smooth round corners; a dark place without one."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor('#15101a'))
    if picture is not None and not picture.isNull():
        ratio = painter.device().devicePixelRatioF()
        cut = QPixmap((place.size() * ratio).toSize())
        with_ = QPainter(cut)
        with_.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        with_.drawPixmap(QRectF(cut.rect()), picture, _cover(picture, place))
        with_.end()
        cut.setDevicePixelRatio(ratio)
        brush = QBrush(cut)
        painter.setBrushOrigin(place.topLeft())
        painter.setBrush(brush)
    painter.drawRoundedRect(place, radius, radius)
    painter.setBrushOrigin(QPointF())


def draw_ring(painter, place, points, scale=1.):
    """The line a person drew, ``points`` as shares of ``place``: red with a white edge, closed when it nearly is."""
    if len(points) < 2:
        return
    at = [QPointF(place.left() + x * place.width(), place.top() + y * place.height()) for x, y in points]
    path = QPainterPath(at[0])
    for here, there in zip(at[1:], at[2:]):
        path.quadTo(here, (here + there) / 2)
    path.lineTo(at[-1])
    across = max(point.x() for point in at) - min(point.x() for point in at)
    down = max(point.y() for point in at) - min(point.y() for point in at)
    gap = at[-1] - at[0]
    if len(at) > 6 and abs(gap.x()) + abs(gap.y()) < .35 * (across + down):
        path.lineTo(at[0])
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for colour, wide in ((ROUND_RING, 13), (RING, 7)):
        painter.setPen(QPen(QColor(colour), max(1.2, wide * scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)
    painter.restore()


class Stage(VideoViewportHost):
    """Where the picture is: the page's player while it is lent to this window, words while it is not."""

    pressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('reviewStage')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet('')
        self.said = ''

    def say(self, text):
        if text != self.said:
            self.said = text
            self.setAccessibleName(text)
            self.setCursor(Qt.CursorShape.PointingHandCursor if text else Qt.CursorShape.ArrowCursor)
            self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            painter.fillRect(self.rect(), QColor(desk_look().card))
            painter.setBrush(QColor('#000000'))
            painter.drawRoundedRect(QRectF(self.rect()), px(14), px(14))
            if self.said:
                painter.setFont(body_font(16, heavy=True))
                painter.setPen(QColor('#d8ccd3'))
                painter.drawText(QRectF(self.rect()).adjusted(px(60), px(30), -px(60), -px(30)),
                                 Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.said)
        finally:
            painter.end()

    def refresh_theme_palette(self):
        self.update()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self.said and event.button() == Qt.MouseButton.LeftButton:
            self.pressed.emit()


class RingCanvas(QWidget):
    """Lies over the lent player and takes every press: a click, or a line drawn round something.

    mpv's own window covers what Qt paints there, so what this shows (the ring, the picture from before the edit, a word,
    the round corners) goes into mpv as one of its overlays. ``studio_redaction.RedactionCanvas`` does it the same way."""

    pressed, clicked, drawn = Signal(), Signal(), Signal(list)

    def __init__(self, video, aspect, corners):
        super().__init__(video)
        self.setObjectName('reviewRing')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.aspect, self.corners = aspect, corners
        self.ring, self.before, self.tag = [], None, ''
        self._line = None                           # what is being drawn: points in this widget
        self._published, self._tries = False, 0
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(12)
        self._soon.timeout.connect(self._publish)
        video.installEventFilter(self)
        self.setGeometry(video.rect())
        self.show()
        self.raise_()
        self.renew()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if watched is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.setGeometry(watched.rect())
            self.renew()
        elif event.type() == QEvent.Type.ChildAdded:
            QTimer.singleShot(0, self, self.raise_)
        return False

    def set_shape(self, aspect, corners):
        if (aspect, corners) != (self.aspect, self.corners):
            self.aspect, self.corners = aspect, corners
            self.renew()

    def picture_rect(self) -> QRectF:
        """The film in this widget: all of it but the black bars of another shape."""
        return QRectF(fitted_video_rect(self.size(), self.aspect))

    def share(self, point) -> list:
        """Where ``point`` is in the film, 0 to 1 each way; beside it the nearest place in it."""
        film = self.picture_rect()
        return [min(1., max(0., (point.x() - film.left()) / film.width())), min(1., max(0., (point.y() - film.top()) / film.height()))]

    def show_ring(self, points):
        if list(points) != self.ring:
            self.ring = list(points)
            self.renew()

    def show_before(self, picture, tag=''):
        """The picture from before the edit over the film (None: the film itself) and the word on it."""
        if picture is not self.before or tag != self.tag:
            self.before, self.tag = picture, tag
            self.renew()

    def renew(self):
        self._tries = 0
        self.update()
        self._soon.start()

    # ---- drawing
    def picture(self) -> QImage:
        ratio = self.devicePixelRatioF()
        image = QImage((self.size() * ratio), QImage.Format.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(Qt.GlobalColor.transparent)
        painter, film, whole_ = QPainter(image), self.picture_rect(), QRectF(self.rect())
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self.before is not None:
            painter.drawImage(film, self.before)
        points = [self.share(point) for point in self._line] if self._line else self.ring
        draw_ring(painter, film, points, max(.55, film.height() / 483))
        if self.tag:
            font = body_font(14, heavy=True)
            painter.setFont(font)
            wide = min(painter.fontMetrics().horizontalAdvance(self.tag) + px(22), film.width() - px(24))
            place = QRectF(film.left() + px(12), film.top() + px(12), wide, px(28))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(14, 10, 16, 205))
            painter.drawRoundedRect(place, px(9), px(9))
            words(painter, place.adjusted(px(11), 0, -px(9), 0), self.tag, 14, '#ffffff', heavy=True)
        if self.corners:
            outside, inside = QPainterPath(), QPainterPath()
            outside.addRect(whole_)
            inside.addRoundedRect(whole_, px(14), px(14))
            painter.fillPath(outside.subtracted(inside), QColor(desk_look().card))
        painter.end()
        return image

    def _publish(self):
        publish = getattr(self.parentWidget(), 'publish_compositor_overlay', None)
        if not callable(publish) or not self.isVisible() or self.width() < 2:
            return
        image = self.picture()
        image.setDevicePixelRatio(1.)
        done = bool(publish(RING_SLOT, image, self.geometry(), source_bounds=image.rect(), context={'caller': 'RingCanvas'}))
        self._published = self._published or done
        if not done and self._tries < 40:           # mpv still reads the last two, or its film is only just there
            self._tries += 1
            self._soon.start(12 if self._tries < 10 else 120)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if not callable(getattr(self.parentWidget(), 'publish_compositor_overlay', None)):
            painter = QPainter(self)
            painter.drawImage(0, 0, self.picture())
            painter.end()

    def refresh_theme_palette(self):
        self.renew()

    def retire(self):
        """Off the player, with what it put on it."""
        self._soon.stop()
        video = self.parentWidget()
        if video is not None:
            video.removeEventFilter(self)
            remove = getattr(video, 'remove_compositor_overlay', None)
            if callable(remove):
                remove(RING_SLOT, force=True)
        self.hide()
        self.setParent(None)
        self.deleteLater()

    # ---- the mouse
    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        event.accept()
        if event.button() == Qt.MouseButton.LeftButton:
            self._line = [QPointF(event.position())]
            self.pressed.emit()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        event.accept()
        if self._line is None:
            return
        step = event.position() - self._line[-1]
        if abs(step.x()) + abs(step.y()) >= 3:
            self._line.append(QPointF(event.position()))
            if self.dragged():
                self.renew()

    def dragged(self) -> bool:
        """It is a line and not a click with an unsteady hand."""
        far = [point - self._line[0] for point in self._line]
        return max(abs(point.x()) + abs(point.y()) for point in far) > px(9)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        event.accept()
        if event.button() != Qt.MouseButton.LeftButton or self._line is None:
            return
        points, drag = [self.share(point) for point in self._line], self.dragged()
        self._line = None
        if drag:
            self.ring = points
            self.drawn.emit(points)
        else:
            self.clicked.emit()
        self.renew()

    def mouseDoubleClickEvent(self, event):  # noqa: N802 - Qt override
        self.mousePressEvent(event)

    def wheelEvent(self, event):  # noqa: N802 - Qt override
        event.accept()

    def contextMenuEvent(self, event):  # noqa: N802 - Qt override
        event.accept()


class NoteBox(QWidget):
    """「写一句要怎么改」 beside the ring. A window of its own: mpv's window covers everything Qt has in the other one.

    What was typed stays in it until it is written down: closed without that, it is there again the next time, chosen, so
    that typing replaces it."""

    kept, dropped = Signal(str), Signal()
    SHADOW = 14

    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setObjectName('reviewNoteBox')
        self.setWindowTitle(tr('写一句要怎么改'))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.writing = False                    # also while its window is hidden
        self._chosen = False                    # the input method gave its words in this turn of the event loop
        self.edit = QPlainTextEdit(self)
        self.edit.setObjectName('reviewNoteText')
        self.edit.setAccessibleName(tr('要 AI 怎么改'))
        self.edit.setPlaceholderText(tr('写一句要怎么改'))
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit.setTabChangesFocus(True)
        self.edit.installEventFilter(self)
        self.cancel = DeskButton('取消', behind='box', height=36, size=14, pad=12, parent=self)
        self.keep = DeskButton('记下来', kind='main', behind='box', height=36, size=14, pad=14, parent=self)
        self.cancel.clicked.connect(self.dropped)
        self.keep.clicked.connect(self._keep)
        self.edit.textChanged.connect(self.fit)
        self.refresh_theme_palette()

    def text(self) -> str:
        return ' '.join(self.edit.toPlainText().split())

    def composing(self) -> str:
        """What still stands underlined in the input method."""
        return self.edit.textCursor().block().layout().preeditAreaText()

    def settle(self):
        """What still stands underlined in the input method is taken as it is."""
        method = QApplication.inputMethod()
        if self.composing() and method is not None:
            method.commit()
        left = self.composing()
        if left:                                # not every one hands it over
            taken = QInputMethodEvent()
            taken.setCommitString(left)
            QApplication.sendEvent(self.edit, taken)

    def _keep(self):
        self.settle()
        if self.text():
            self.kept.emit(self.text())
        else:
            self.edit.setFocus()

    def refresh_theme_palette(self):
        look = desk_look()
        accent = cut_look()
        set_sheet(self, f'QPlainTextEdit#reviewNoteText {{ background: transparent; border: 0; padding: 0; color: {look.box_ink};'
                        f' font-size: 17px; selection-background-color: {accent.accent}; selection-color: {accent.on_accent}; }}')
        self.fit()
        self.update()

    def apply_ui_zoom(self, _factor):
        self.fit()

    def fit(self):
        """As high as what is written, four lines at most."""
        edge, wide = px(self.SHADOW), px(300)
        metrics, across = self.edit.fontMetrics(), wide - px(24) - round(2 * self.edit.document().documentMargin())
        need = metrics.boundingRect(QRect(0, 0, across, 9999), Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere,
                                    self.edit.toPlainText() or ' ').height()
        high = min(4 * metrics.lineSpacing(), max(metrics.lineSpacing(), need)) + px(12)
        self.edit.setGeometry(edge + px(12), edge + px(10), wide - px(24), high)
        y = edge + px(10) + high + px(8)
        size = self.cancel.sizeHint()
        self.cancel.setGeometry(edge + px(12), y, size.width(), size.height())
        size = self.keep.sizeHint()
        self.keep.setGeometry(edge + wide - px(12) - size.width(), y, size.width(), size.height())
        self.setFixedSize(wide + 2 * edge, y + size.height() + px(12) + edge)

    def card(self) -> QRect:
        edge = px(self.SHADOW)
        return self.rect().adjusted(edge, edge, -edge, -edge)

    def place(self, about: QRect, within: QRect):
        """Beside ``about`` (on the desktop: the ring) inside ``within`` (the picture), never over the ring where that can be
        helped."""
        size, gap, edge = self.card().size(), px(12), px(self.SHADOW)
        across = min(max(about.center().x() - size.width() // 2, within.left()), within.right() - size.width())
        beside = min(max(about.center().y() - size.height() // 2, within.top()), within.bottom() - size.height())
        spots = (QPoint(about.right() + gap, beside), QPoint(about.left() - gap - size.width(), beside),
                 QPoint(across, about.bottom() + gap), QPoint(across, about.top() - gap - size.height()))
        spot = next((spot for spot in spots if within.contains(QRect(spot, size))),
                    QPoint(within.right() - size.width() - gap, within.bottom() - size.height() - gap))
        self.move(spot - QPoint(edge, edge))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            card, edge = QRectF(self.card()), px(self.SHADOW)
            for step in range(edge):
                painter.setBrush(QColor(0, 0, 0, round(15 * (1 - step / edge) ** 1.5) + 1))
                painter.drawRoundedRect(card.adjusted(-step, -step + edge / 4, step, step + edge / 8), px(15) + step, px(15) + step)
            painter.setBrush(QColor(desk_look().box))
            painter.drawRoundedRect(card, px(15), px(15))
        finally:
            painter.end()

    def _drop_underlined(self):
        method = QApplication.inputMethod()
        if method is not None:
            method.reset()
        if self.composing():
            QApplication.sendEvent(self.edit, QInputMethodEvent())

    def _next_turn(self):
        self._chosen = False

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        """Enter writes the sentence down, Shift+Enter begins a new line, as in 兔白's own box. While the input method puts a
        word together both keys, and Escape, are about that word: also the Enter that chose it, which some send after it."""
        if watched is not self.edit:
            return False
        if event.type() == QEvent.Type.InputMethod and event.commitString() and not event.preeditString() and self.composing():
            self._chosen = True
            QTimer.singleShot(0, self, self._next_turn)
        elif event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            leaves = event.key() == Qt.Key.Key_Escape
            if self.composing():
                self._drop_underlined() if leaves else self.settle()
            elif self._chosen:
                self._chosen = False
            elif leaves:
                self.dropped.emit()
            elif event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                return False
            elif not event.isAutoRepeat():
                self._keep()
            return True
        return False

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.dropped.emit()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):  # noqa: N802 - Qt override
        event.ignore()                          # Alt+F4 in it is 「取消」
        self.dropped.emit()


# ---------------------------------------------------------------- the whole film

class Reel:
    """The film's own pictures along the timeline: which file, and which moment of it, is there at a time."""

    def __init__(self, project):
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        from ..timeline.studio_media_pool import primary_video_track_id
        self.length = max(1, timeline_duration_ms(project)) if project is not None else 1
        self.clips = []
        if project is None:
            return
        sources, main = {asset.asset_id: str(asset.canonical_source or '') for asset in project.media_pool}, primary_video_track_id(project)
        self.clips = sorted((clip.timeline_in_ms, clip.timeline_out_ms, sources.get(clip.asset_id, ''), clip.source_in_ms,
                             clip.playback_rate or 1., clip.source_out_ms)
                            for track in project.video_tracks if track.id == main for clip in track.clips)
        self.starts = [clip[0] for clip in self.clips]

    def at(self, ms):
        """``(file, moment of it in whole seconds)``; None where the main track is empty."""
        number = bisect_right(self.starts, ms) - 1 if self.clips else -1
        if number < 0 or ms >= self.clips[number][1] or not self.clips[number][2]:
            return None
        start, _end, source, first, rate, last = self.clips[number]
        return source, max(0, min(int(first + (ms - start) * rate), last - 1)) // 1000 * 1000


class Pictures:
    """Small pictures of the film for the strip and the notes, from the workbench's own cache of them."""
    LOD = 1000

    def __init__(self, parent, changed):
        self.cache, self.wanted = FilmstripCache(parent, tile_width=256), None
        self.cache.updated.connect(lambda _what: changed())

    def want(self, moments):
        """``moments``: what ``Reel.at`` gave, in the order in which they are wanted."""
        by_file = {}
        for moment in moments:
            if moment is not None:
                by_file.setdefault(moment[0], {})[moment[1]] = True
        wanted = tuple((source, tuple(times)) for source, times in by_file.items())
        if wanted != self.wanted:
            self.wanted = wanted
            self.cache.set_view([FilmstripView(source, times, focus_ms=times[0], owner=source, lod_ms=self.LOD)
                                 for source, times in wanted])

    def get(self, moment):
        return self.cache.get(moment[0], moment[1], lod_ms=self.LOD) if moment is not None else None

    def close(self):
        self.cache.close()


class Strip(QWidget):
    """The film from its first to its last picture. Drag in it to look anywhere."""

    sought, settled = Signal(int), Signal(int)
    OVER = 6                                # the playhead stands out above and below

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAccessibleName(tr('整部片子，拖动去到任何一处'))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reel, self.pictures, self.at_ms, self._ground, self._sent = Reel(None), None, 0, None, None
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(50)
        self._later.timeout.connect(self._send)

    def refresh_theme_palette(self):
        self.renew()

    def renew(self):
        self._ground = None
        self.update()

    def _tall(self) -> int:
        return max(1, self.height() - 2 * px(self.OVER))

    def moments(self) -> list:
        """What each picture of the strip shows."""
        count = max(1, round(self.width() / (self._tall() * CELL / STRIP)))
        return [self.reel.at((number + .5) / count * self.reel.length) for number in range(count)]

    def x_of(self, ms) -> float:
        return min(1., max(0., ms / self.reel.length)) * self.width()

    def move_to(self, ms):
        if ms != self.at_ms:
            old, self.at_ms = self.x_of(self.at_ms), ms
            for x in (old, self.x_of(ms)):
                self.update(QRect(round(x) - px(8), 0, px(16), self.height()))

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._ground = None

    def _drawn(self) -> QPixmap:
        """All pictures in one, drawn anew only when one of them or the size changed."""
        if self._ground is None:
            ratio, high = self.devicePixelRatioF(), self._tall()
            self._ground = QPixmap(round(self.width() * ratio), round(high * ratio))
            self._ground.setDevicePixelRatio(ratio)
            self._ground.fill(QColor('#15101a'))
            painter, moments = QPainter(self._ground), self.moments()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            wide = self.width() / len(moments)
            for number, moment in enumerate(moments):
                picture = self.pictures.get(moment) if self.pictures is not None else None
                if picture is not None:
                    place = QRectF(number * wide, 0, wide + .5, high)
                    painter.drawPixmap(place, picture, _cover(picture, place))
            painter.end()
        return self._ground

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = begin(self)
        try:
            place = QRectF(0, px(self.OVER), self.width(), self._tall())
            painter.setBrushOrigin(place.topLeft())
            painter.setBrush(QBrush(self._drawn()))
            painter.drawRoundedRect(place, px(12), px(12))
            x = min(max(self.x_of(self.at_ms), px(4)), self.width() - px(4))
            bar = QRectF(x - px(5) / 2, px(2), px(5), self.height() - px(4))
            painter.setBrush(QColor(0, 0, 0, 166))
            painter.drawRoundedRect(bar.adjusted(-px(2), -px(2), px(2), px(2)), px(4), px(4))
            painter.setBrush(QColor('#ffffff'))
            painter.drawRoundedRect(bar, px(3), px(3))
        finally:
            painter.end()

    def _ms(self, event) -> int:
        return round(min(1., max(0., event.position().x() / max(1, self.width()))) * self.reel.length)

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._sent = self._ms(event)
            self._send()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        if self._sent is not None:
            self._sent = self._ms(event)
            self.move_to(self._sent)
            if not self._later.isActive():
                self._later.start()

    def _send(self):
        if self._sent is not None:
            self.sought.emit(self._sent)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt override
        if self._sent is not None and event.button() == Qt.MouseButton.LeftButton:
            self._later.stop()
            self._sent = None
            self.settled.emit(self._ms(event))

    @property
    def dragging(self) -> bool:
        return self._sent is not None


class Pins(QWidget):
    """A pin under the strip for every place the AI changed; yellow where the person said something."""

    picked = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.places, self.now, self.under, self.length = [], '', -1, 1
        self.shown = []                         # [(x, [place])]
        self.setMouseTracking(True)
        self.apply_ui_zoom(1)

    def apply_ui_zoom(self, _factor):
        self.setFixedHeight(px(PIN) + px(4))
        self._gather()

    def refresh_theme_palette(self):
        self.update()

    def show_places(self, places, length):
        """``places``: ``{'id', 'at', 'sign', 'asked', 'past', 'name'}`` in film order."""
        self.places, self.length = places, max(1, length)
        self._gather()

    def show_now(self, identity):
        if identity != self.now:
            self.now = identity
            self.update()

    def _gather(self):
        half, wide = px(PIN) / 2, max(1, self.width())
        self.shown = merged([(min(max(place['at'] / self.length * wide, half), wide - half), place) for place in self.places],
                            px(PIN) + px(3))
        self.setAccessibleName(tr('AI 改过 {n} 处', n=len(self.places)))
        self.update()

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._gather()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        look, painter, size = cut_look(), begin(self), px(PIN)
        try:
            for number, (x, places) in enumerate(self.shown):
                now, asked = any(place['id'] == self.now for place in places), any(place['asked'] for place in places)
                face, side, ink = ((look.accent, look.accent_side, look.on_accent) if now else (ASK, ASK_SIDE, ASK_INK) if asked
                                   else (look.up, look.up_side, look.link))
                painter.setOpacity(.5 if all(place['past'] for place in places) and not now else 1)
                circle = QRectF(x - size / 2, 0, size, size)
                painter.setBrush(QColor(side))
                painter.drawEllipse(circle.translated(0, px(2)))
                painter.setBrush(QColor(blend_hex(face, ink, .1) if number == self.under else face))
                painter.drawEllipse(circle)
                if len(places) > 1:
                    words(painter, circle, str(len(places)), 14 if len(places) < 100 else 11, ink, heavy=True,
                          align=Qt.AlignmentFlag.AlignHCenter)
                    if now and asked:
                        painter.setBrush(QColor(ASK))
                        painter.drawEllipse(QRectF(x + size * .22, -px(1), px(10), px(10)))
                else:
                    draw_glyph(painter, places[0]['sign'], ink, circle.center(), px(13))
        finally:
            painter.end()

    def _at(self, position) -> int:
        half = px(PIN) / 2 + 1
        return next((number for number, (x, _places) in enumerate(self.shown) if abs(position.x() - x) <= half), -1)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        self._point_at(self._at(event.position()))

    def leaveEvent(self, _event):  # noqa: N802 - Qt override
        self._point_at(-1)

    def _point_at(self, number):
        if number != self.under:
            self.under = number
            self.setToolTip(self.about(number))
            self.setCursor(Qt.CursorShape.PointingHandCursor if number >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def about(self, number) -> str:
        """What a pin stands for: when, the names of its edits, and whether the person said something there."""
        if not 0 <= number < len(self.shown):
            return ''
        places = self.shown[number][1]
        names = [place['name'] for place in places if place['name']]
        lines = names[:6] + ([tr('还有 {n} 处', n=len(names) - 6)] if len(names) > 6 else [])
        return '\n'.join([whole(places[0]['at']), *lines] + ([tr('你在这里留了意见')] if any(place['asked'] for place in places) else []))

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        number = self._at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and number >= 0:
            self.picked.emit([place['id'] for place in self.shown[number][1]])

    def sizeHint(self):  # noqa: N802 - Qt override
        return QSize(px(400), px(PIN) + px(4))
