"""The pieces of 问问兔白's column (``bunny_side.SideView``): its buttons, its words, the user's bubble, the page,
the list of earlier conversations, and the style rules of what the older parts of the chat put on the page.

Everything looks its colour up while it paints (``chat_colours``), so a new theme needs no restyling; only the style
sheets have to be given again (``side_sheet``, ``SideLabel.dress``).
"""
from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from ..design.chat_colours import chat_colours
from ..design.home_colours import Face, mix
from ..design.plate_paint import draw_glyph
from ..design.themed_icons import install_themed_icon
from ..design.typography import UI_FONT_STACK
from ..design.ui_widgets import AnimatedButton
from ..i18n import tr
from . import ui_zoom
from .home_paint import ThickButton, body_font
from .tour_mascot import MarkedLabel, balanced_width, marked_html
from .ui_zoom import px

PAGE_RADIUS = 24
_TAGS = re.compile(r'<[^>]+>')
_OWN_LOOK = re.compile(r'font-(?:family|size|weight):[^;"]*;?')
_NUMBERED = re.compile(r'^\s*(\d{1,2})\s*[.．、)]\s*(.+)$', re.S)
_POINT = re.compile(r'^\s*(?:[·•▪‣–]\s*|[*-]\s+)(.+)$', re.S)
_HEADING = re.compile(r'^\s*\*\*([^*]{1,30})\*\*\s*[:：]?\s*$')


def words_of(rich: str) -> str:
    """The words of a piece of rich text, without the marks that keep them together."""
    return _TAGS.sub('', rich).replace('\u2060', '')


# ---------------------------------------------------------------- buttons
class ChatButton(ThickButton):
    """A button with a side in the chat's own colours: ``pill``, ``accent``, ``rose`` or ``cell``."""

    def __init__(self, text: str = '', parent=None, *, role: str = 'cell', icon: str = '', height: int = 38, depth: int = 4,
                 radius: float = 13, size: float = 14.5, pad: int = 14, width: int = 0):
        super().__init__(text, parent, role=role, height=height, depth=depth, radius=radius, size=size, pad=pad, width=width)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if icon:
            install_themed_icon(self, icon, 'muted')

    def base_face(self, home) -> Face:
        colours = chat_colours(home)
        if self.role == 'cell':
            return Face(colours.cell, colours.ink, colours.cell_side, colours.link)
        return getattr(colours, self.role)

    def _ground(self, home) -> str:
        colours = chat_colours(home)
        return colours.frame if self.role == 'pill' else colours.sheet


class FlatButton(AnimatedButton):
    """A quiet button of an icon and a word: no ground until the pointer is on it or it is switched on."""

    def __init__(self, text: str = '', icon: str = '', parent=None, *, height: int = 36, size: float = 14.5, soft: bool = False):
        super().__init__(text, parent)
        self.icon_name, self.face_height, self.text_size, self.soft = icon, height, size, soft
        self.bare = False                              # the icon alone (a narrow column)
        self.pad = 5 if soft else 11                   # under her words the icons begin where the words do
        self.setProperty('uiZoomOwnSize', True)
        self.setProperty('flexibleWidth', True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def set_bare(self, bare: bool):
        if bare != self.bare:
            self.bare = bare
            self.updateGeometry()
            self.update()

    def _words(self) -> str:
        return '' if self.bare else self.text()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        words = QFontMetricsF(body_font(self.text_size, heavy=True)).horizontalAdvance(self._words()) if self._words() else 0
        icon = px(self.text_size + 1) if self.icon_name else 0
        return QSize(round(words + icon + (px(7) if words and icon else 0) + 2 * px(self.pad)), px(self.face_height))

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        colours = chat_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ground = colours.sheet if self.soft else colours.field
        rect, on = QRectF(self.rect()), self.isChecked()
        if on or self.isDown() or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(mix(ground, colours.link, 0.2 if self.isDown() else 0.15 if on else 0.1)))
            painter.drawRoundedRect(rect, px(12), px(12))
        if self.hasFocus():
            painter.setPen(QPen(QColor(colours.link), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), px(11), px(11))
        painter.setOpacity(1.0 if self.isEnabled() else 0.5)
        left, words = px(self.pad), self._words()
        if self.icon_name:
            side = px(self.text_size + 1)
            draw_glyph(painter, self.icon_name, colours.soft if self.soft else colours.link,
                       QPointF(left + side / 2, rect.center().y()), side)
            left += side + px(7)
        if words:
            painter.setFont(body_font(self.text_size, heavy=True))
            painter.setPen(QColor(colours.ink))
            painter.drawText(rect.adjusted(left, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
        painter.end()


# ---------------------------------------------------------------- words
#          size, line height in % of the font's own, 猫啃什锦黑, ink
_KINDS = {'start': (28, 116, True, 'ink'), 'big': (24, 116, True, 'ink'), 'text': (17, 126, False, 'ink'),
          'head': (18.5, 110, False, 'ink'), 'me': (16.5, 110, False, 'me_ink'), 'note': (15, 112, False, 'soft')}


class SideLabel(MarkedLabel):
    """Rich text at one of the page's sizes. It takes its height from its words at once, so typing them moves nothing."""

    def __init__(self, kind: str = 'text', parent=None, *, hug: bool = False):
        super().__init__(parent)
        self.kind, self.hug, self._room, self._said = kind, hug, 0, None
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dress()

    def dress(self):
        from .bunny_chat import chat_font_family
        size, _line, playful, ink = _KINDS[self.kind]
        family = f'"{chat_font_family()}", ' if playful and chat_font_family() else ''
        self.setStyleSheet(f'QLabel {{ font-family: {family}{UI_FONT_STACK}; font-size: {px(size)}px; '
                           f'color: {getattr(chat_colours(), ink)}; background: transparent; border: 0; padding: 0; }}')

    def set_kind(self, kind: str):
        if kind != self.kind:
            self.kind = kind
            self.dress()
            self._said = None
            self.setText(re.sub(r'^<p[^>]*>|</p>$', '', self.source_html))

    def setText(self, text):  # noqa: N802 - Qt override
        text = str(text)
        if _KINDS[self.kind][2]:                            # a headline keeps its own face and size, marked words too
            text = _OWN_LOOK.sub('', text)
        if not text.startswith('<p'):
            text = f'<p style="margin:0; line-height:{_KINDS[self.kind][1]}%;">{text}</p>'
        super().setText(text)
        said = words_of(text)
        if said != self._said:
            self._said = said
            self.fit()

    def fit(self, room: int = 0):
        self._room = room or self._room
        if self._room <= 0:
            return
        self.ensurePolished()
        width = min(self._room, balanced_width(self.source_html, self.font(), self._room) + 2) if self.hug else self._room
        self.setMinimumSize(0, 0)                  # Qt never answers less than the minimum: it would only grow
        self.setFixedSize(width, max(self.heightForWidth(width), 1))


class Mine(QFrame):
    """The user's own words: a bubble in the theme's colour with one sharper corner."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnyBubbleUser')
        self.label = SideLabel('me', self, hug=True)

    def fit(self, room: int):
        self.label.fit(max(60, round(room * 0.78) - 2 * px(18)))
        self.label.move(px(18), px(11))
        self.setFixedSize(self.label.width() + 2 * px(18), self.label.height() + 2 * px(11))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, large, small = QRectF(self.rect()), min(px(20), self.height() / 2), px(6)
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        path.addRoundedRect(rect, large, large)
        path.addRoundedRect(QRectF(rect.right() - 2 * large, rect.bottom() - 2 * large, 2 * large, 2 * large), small, small)
        painter.fillPath(path, QColor(chat_colours().me))
        painter.end()


class Detail(QFrame):
    """The longer half of an answer: numbered steps, points and paragraphs, written on the page itself."""

    def __init__(self, rows, colors: dict, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnyDetail')
        self.rows = tuple(rows)
        self.setStyleSheet('QFrame#bunnyDetail { background: transparent; border: 0; }')
        self.parts = []                                 # (what hangs in the margin, its words)
        for row in self.rows:
            numbered, point, heading = _NUMBERED.match(row), _POINT.match(row), _HEADING.match(row)
            mark, words = (numbered.group(1), numbered.group(2)) if numbered else ('·', point.group(1)) if point else ('', row)
            label = SideLabel('head' if heading else 'text', self)
            label.setText(marked_html(f'**{heading.group(1)}**' if heading else words, colors, keep_words=True))
            self.parts.append((mark, label))

    def dress(self):
        for _mark, label in self.parts:
            label.dress()

    def fit(self, room: int):
        y, indent = 0, px(32)
        for index, (mark, label) in enumerate(self.parts):
            left = indent if mark else 0
            y += 0 if not index else px(14) if label.kind == 'head' else px(6)
            label.fit(max(60, room - left))
            label.move(left, y)
            y += label.height()
        self.setFixedSize(room, max(1, y))

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        colours = chat_colours()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(body_font(17, heavy=True))
        for mark, label in self.parts:
            if not mark:
                continue
            line = QFontMetricsF(label.font()).height()      # the words stand at the top of their (taller) line
            if mark == '·':
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(colours.link))
                painter.drawEllipse(QPointF(px(14), label.y() + line * 0.55), px(3.2), px(3.2))
            else:
                painter.setPen(QColor(colours.link))
                painter.drawText(QRectF(0, label.y(), px(22), line), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, mark)
        painter.end()


# ---------------------------------------------------------------- the page
class Page(QFrame):
    """The sheet of paper inside the frame."""

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(chat_colours().sheet))
        painter.drawRoundedRect(QRectF(self.rect()), px(PAGE_RADIUS), px(PAGE_RADIUS))
        painter.end()


def scroll_area() -> QScrollArea:
    area = QScrollArea()
    area.setObjectName('bunnyScroll')
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.viewport().setAutoFillBackground(False)
    return area


class PastRow(AnimatedButton):
    """One earlier conversation: what it began with, and when."""

    def __init__(self, words: str, small: str, parent=None):
        super().__init__(words, parent)
        self.small = small
        self.setProperty('uiZoomOwnSize', True)
        self.setProperty('flexibleWidth', True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f'{words}，{small}')

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(px(300), px(70))

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        colours = chat_colours()
        chosen = self.underMouse() or self.hasFocus()
        face, side, ink, soft = ((colours.rose.face, colours.rose.side, colours.rose.ink, colours.rose.ink) if chosen
                                 else (colours.cell, colours.cell_side, colours.ink, colours.soft))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(self.rect()).adjusted(0, 0, 0, -px(4))
        painter.setBrush(QColor(side))
        painter.drawRoundedRect(rect.translated(0, px(4)), px(16), px(16))
        rect.translate(0, px(3) if self.isDown() else 0)
        painter.setBrush(QColor(face))
        painter.drawRoundedRect(rect, px(16), px(16))
        inner = rect.adjusted(px(18), px(9), -px(18), -px(9))
        for text, font, colour, place in ((self.text(), body_font(16.5, heavy=True), ink, Qt.AlignmentFlag.AlignTop),
                                          (self.small, body_font(14), soft, Qt.AlignmentFlag.AlignBottom)):
            painter.setFont(font)
            painter.setPen(QColor(colour))
            painter.drawText(inner, Qt.AlignmentFlag.AlignLeft | place,
                             QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, inner.width()))
        painter.end()


class PastList(Page):
    """「以前的」: this project's earlier conversations, on the page in place of the current one."""
    chosen = Signal(str)
    log_asked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.title = SideLabel('big')
        self.title.setText(str(tr('以前聊过的')))
        layout.addWidget(self.title)
        self.scroll = scroll_area()
        self.body = QWidget()
        self.body.setObjectName('bunnyScrollBody')
        self.list = QVBoxLayout(self.body)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.body)
        layout.addWidget(self.scroll, 1)
        self.log_button = ChatButton(str(tr('兔白做过什么')), icon='fa5s.history')
        self.log_button.setToolTip(str(tr('兔白做过什么（能逐项撤销）')))
        self.log_button.clicked.connect(self.log_asked)
        self.back_button = ChatButton(str(tr('回到现在这段')), role='rose', icon='fa5s.arrow-left')
        foot = QHBoxLayout()
        foot.addWidget(self.back_button)
        foot.addWidget(self.log_button)
        foot.addStretch(1)
        layout.addLayout(foot)
        self.hide()

    def show_chats(self, chats):
        layout = self.layout()
        layout.setContentsMargins(px(22), px(22), px(16), px(18))
        layout.setSpacing(px(16))
        self.list.setSpacing(px(10))
        room = max(200, self.width() - px(44))
        while self.list.count():
            item = self.list.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        for chat in chats:
            row = PastRow(chat['words'], chat['when'] + ' · ' + str(tr('问了 {count} 句')).format(count=chat['asked']))
            row.clicked.connect(lambda _checked=False, name=chat['name']: self.chosen.emit(name))
            self.list.addWidget(row)
        if not chats:
            note = SideLabel('text')
            note.setText(str(tr('还没有以前的对话。按「新对话」时，现在这一段会收到这里。')))
            note.fit(room)
            self.list.addWidget(note)
        self.list.addStretch(1)
        self.title.fit(room)
        self.show()
        self.raise_()


class Edge(QWidget):
    """The free side of the frame: drag it to make the column wider or narrower."""
    dragged = Signal(int)
    done = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip(str(tr('左右拖，改变宽度')))
        self._from = None

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._from = event.globalPosition().x()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        if self._from is not None:
            self.dragged.emit(round(event.globalPosition().x() - self._from))

    def mouseReleaseEvent(self, _event):  # noqa: N802 - Qt override
        if self._from is not None:
            self._from = None
            self.done.emit()


def side_sheet() -> str:
    """The rules, in the column's colours and in real pixels, for what the older parts of the chat put on the page:
    the composer, the design cards, pictures and small buttons."""
    c = chat_colours()
    body = f'font-family: {UI_FONT_STACK};'
    return ui_zoom.scale_qss(
        f'QFrame#bunnyThread, QFrame#bunnyPage {{ background: transparent; border: 0; }}'
        f'QScrollArea#bunnyScroll, QWidget#bunnyScrollBody, QWidget#bunnyTail, QWidget#bunnyStart {{ background: transparent; border: 0; }}'
        f'QScrollArea#bunnyScroll QScrollBar:vertical {{ background: transparent; width: 10px; margin: 14px 2px; border: 0; }}'
        f'QScrollArea#bunnyScroll QScrollBar::handle:vertical {{ background: {c.cell_side}; border-radius: 3px; min-height: 36px; }}'
        f'QScrollArea#bunnyScroll QScrollBar::add-line:vertical, QScrollArea#bunnyScroll QScrollBar::sub-line:vertical {{ height: 0; }}'
        f'QScrollArea#bunnyScroll QScrollBar::add-page:vertical, QScrollArea#bunnyScroll QScrollBar::sub-page:vertical {{ background: transparent; }}'
        f'QFrame#bunnyChatBar {{ background: {c.field}; border: 0; border-radius: 20px; }}'
        f'QPlainTextEdit#bunnyChatInput, QPlainTextEdit#bunnyChatInput:focus {{ {body} background: transparent; color: {c.ink}; border: 0;'
        f' border-radius: 0; padding: 0; font-size: 17px; selection-background-color: {c.accent.face}; selection-color: {c.accent.ink}; }}'
        f'QFrame#bunnyBubble {{ background: {c.cell}; border: 0; border-radius: 20px; }}'
        f'QLabel#bunnyThreadHint, QLabel#bunnyDetailText {{ {body} color: {c.ink}; font-size: 15px; background: transparent; border: 0; }}'
        f'QLabel#bunnyBubbleText {{ {body} color: {c.ink}; font-size: 16px; background: transparent; border: 0; }}'
        f'QPushButton#bunnyChatChip, QPushButton#bunnyChatGo {{ {body} background: {mix(c.cell, c.link, 0.16)}; color: {c.link}; border: 0;'
        f' border-radius: 12px; padding: 0 14px; min-height: 32px; font-size: 14px; }}'
        f'QPushButton#bunnyChatChip:hover, QPushButton#bunnyChatGo:hover {{ background: {mix(c.cell, c.link, 0.26)}; }}'
        f'QWidget#bunnyAttachRow, QWidget#bunnySuggestRow {{ background: transparent; border: 0; }}'
        f'QPushButton#bunnyAttach {{ {body} background: {mix(c.field, c.link, 0.12)}; color: {c.ink}; border: 0; border-radius: 11px;'
        f' padding: 2px 10px; min-height: 30px; font-size: 14px; text-align: left; }}'
        f'QPushButton#bunnyAttach:hover {{ background: {mix(c.field, c.link, 0.22)}; }}'
        f'QPushButton#bunnyQuote {{ {body} background: {c.me}; color: {c.me_ink}; border: 0; border-radius: 11px; padding: 2px 11px;'
        f' min-height: 28px; font-size: 14px; font-weight: 700; text-align: left; }}'
        f'QLabel#bunnySteps {{ {body} background: {c.cell}; color: {c.ink}; border: 0; border-radius: 14px; padding: 9px 14px; font-size: 15px; }}',
        ui_zoom.zoom_factor())


__all__ = ['ChatButton', 'Detail', 'Edge', 'FlatButton', 'Mine', 'PAGE_RADIUS', 'Page', 'PastList', 'SideLabel',
           'scroll_area', 'side_sheet', 'words_of']
