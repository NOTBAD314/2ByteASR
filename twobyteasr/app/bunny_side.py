"""问问兔白's column beside the work (2026-12-21, user picked 甲「酒红相框」).

User: the box was hard to answer in, showed too little, and a long answer was tiring to read. So her answers are
written on a page like an article: the first sentence large, the rest at a reading size, pictures and little
drawings between them, the user's own words in a bubble on the right. The page sits in a thick frame at the right
edge of the window and she looks over it from behind.

``SideView`` keeps what the rest of the program already uses of the old thread (``rows``, ``add_bubble``,
``add_card``, ``add_picture``, ``remove_row``, ``clear``, ``scroll_to_end``, ``bubble_width``, ``go_row``, ``sheet``).
It follows the interface zoom itself, so the zoom pass leaves it alone (``uiZoomExclude``).
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..design.chat_colours import chat_colours
from ..i18n import tr
from . import ui_zoom
from .bunny_nest import Pillow
from .bunny_side_parts import ChatButton, Detail, Edge, FlatButton, Mine, Page, PastList, SideLabel, scroll_area, side_sheet, words_of
from .home_paint import InkLabel, body_font
from .ui_zoom import px

# 甲, in 100 % pixels
FRAME_WIDTH, LEAST_WIDTH, HEADER, RIM = 656, 500, 88, 14
FRAME_RADIUS, FRAME_SIDE, COMPOSER_GAP = 38, 8, 12
OVER, SHADE = 36, 13                 # room above the frame for her ears, and beside it for the shadow
READING = 760                        # a line is never longer than this, however large the window
BIG_CHARS = 40                       # her first sentence is written large when it is this short


class SideView(QFrame):
    """The frame, its header, the page and the place for the composer."""
    width_dragged = Signal(int)
    width_done = Signal()
    quoted = Signal(str)
    past_chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnyThread')
        self.setProperty('uiZoomExclude', True)
        self.sheet = ''
        self.frame, self.reading, self.flipped, self._spare = QRect(), 400, False, 22
        self._cover, self._cover_key = QPixmap(), None
        self._big_free, self._anchor, self._held = True, None, False
        self._following = QTimer(self, singleShot=True, interval=600)       # how long the page is followed as it grows
        ink = lambda home: chat_colours(home).frame_ink            # noqa: E731
        self.title = InkLabel(str(tr('问问兔白')), 31, ink, parent=self)
        self.title.text_font = lambda: body_font(31, playful=True)
        self.hint = InkLabel('', 14.5, ink, parent=self)
        self.hint.setObjectName('bunnyThreadHint')
        self.new_button = ChatButton(str(tr('新对话')), self, role='pill', icon='fa5s.plus')
        self.past_button = ChatButton(str(tr('以前的')), self, role='pill', icon='fa5s.history')
        self.large_button = ChatButton('', self, role='pill', icon='fa5s.expand-arrows-alt', width=42, pad=0)
        self.fold_button = ChatButton('', self, role='pill', icon='fa5s.chevron-down', width=42, pad=0)
        self.new_button.setToolTip(str(tr('重新开始聊；现在这一段收到「以前的」里（记住的习惯、知识库和配方都留着）')))
        self.past_button.setToolTip(str(tr('看以前聊过的，或兔白做过什么')))
        for button, name in ((self.large_button, '放大或缩回聊天'), (self.fold_button, '收起（Esc），兔白留在这里；点她一下再打开')):
            button.setToolTip(str(tr(name)))
            button.setAccessibleName(str(tr(name)))
        self.head = (self.new_button, self.past_button, self.large_button, self.fold_button)
        self.pillow = Pillow(self)                      # 兔白's nest, behind the page (bunny_nest)
        for button in self.head:
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._build_page()
        self.edge = Edge(self)
        self.edge.dragged.connect(self.width_dragged)
        self.edge.done.connect(self.width_done)

    def _build_page(self):
        self.page = Page(self)
        self.page.setObjectName('bunnyPage')
        page = QVBoxLayout(self.page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        self.steps_slot = QVBoxLayout()
        page.addLayout(self.steps_slot)
        self.scroll = scroll_area()
        page.addWidget(self.scroll, 1)
        self.body = QWidget()
        self.body.setObjectName('bunnyScrollBody')
        self._outer = QVBoxLayout(self.body)
        self._outer.setSpacing(0)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(0)
        self.rows.addStretch(0)
        self._outer.addLayout(self.rows)
        self.tail = QWidget()                           # after her last words: what can be done with them
        self.tail.setObjectName('bunnyTail')
        self._tail = QVBoxLayout(self.tail)
        self.go_row = QHBoxLayout()
        self.acts = QWidget()
        acts = QHBoxLayout(self.acts)
        acts.setContentsMargins(0, 0, 0, 0)
        acts.setSpacing(12)
        self.copy_button = FlatButton(str(tr('复制')), 'fa5s.copy', height=32, size=14, soft=True)
        self.again_button = FlatButton(str(tr('换个说法')), 'fa5s.redo-alt', height=32, size=14, soft=True)
        self.quote_button = FlatButton(str(tr('问这一段')), 'fa5s.comment', height=32, size=14, soft=True)
        self.act_buttons = (self.copy_button, self.again_button, self.quote_button)
        for button in self.act_buttons:
            button.setAccessibleName(button.text())
            acts.addWidget(button)
        acts.addStretch(1)
        self.acts.hide()
        self._tail.addLayout(self.go_row)
        self._tail.addWidget(self.acts)
        self._outer.addWidget(self.tail)
        self.start = None                               # the questions with pictures (bunny_start)
        self._outer.addStretch(1)
        self.scroll.setWidget(self.body)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().sliderPressed.connect(self._hold)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._grown)
        self.past = PastList(self.page)
        self.past.chosen.connect(self.past_chosen)
        self.past.back_button.clicked.connect(self.past.hide)
        self.pick = ChatButton(str(tr('问这一段')), self.page, role='accent', icon='fa5s.comment', height=34, size=14)
        self.pick.clicked.connect(self._ask_picked)
        self.pick.hide()
        self.bar = None

    # -- the places other parts fill
    def hold_bar(self, bar):
        """The composer, in the frame under the page."""
        self.bar = bar
        bar.setParent(self)
        bar.show()

    def hold_steps(self, label):
        self.steps_slot.addWidget(label)

    def hold_choices(self, row):
        self._tail.addWidget(row)

    def hold_start(self, start):
        self.start = start
        start.setObjectName('bunnyStart')
        self._outer.insertWidget(self._outer.count() - 1, start, 100)

    def starting(self) -> bool:
        return self.start is not None and not self.start.isHidden()

    def _leave_start(self):
        """Something of the conversation is on the page: her next words must not clear it as an old hello."""
        if self.starting():
            self.start.hide()

    # -- sizes
    def arrange(self, frame: QRect):
        """Everything inside ``frame`` (this widget's coordinates); the words are laid anew when the width changed."""
        self.frame = QRect(frame)
        x, y, right = frame.x(), frame.y(), frame.right() + 1
        rim, header, inner = px(RIM), px(HEADER), frame.width() - 2 * px(RIM)
        at = self._arrange_header(x, y, right, header)
        self.pillow.arrange(x, y + header)
        text_left = x + px(150)
        self.title.setGeometry(text_left, y + px(14), max(40, at - text_left), px(38))
        self.hint.setGeometry(text_left, y + px(54), max(40, at - text_left), px(22))
        side = px(22)
        reading = max(160, min(px(READING), inner - 2 * side - px(4)))
        spare = max(side, (inner - reading) // 2)
        bar_h = 0
        if self.bar is not None:
            left, right_room = (spare, spare) if spare > px(40) else (px(18), px(10))      # a wide page: under the words
            self.bar.layout().setContentsMargins(left, px(10), right_room, px(10))
            self.bar.setFixedWidth(inner)
            self.bar.layout().activate()
            bar_h = max(self.bar.sizeHint().height(), self.bar.minimumSizeHint().height())
            self.bar.setGeometry(x + rim, frame.bottom() + 1 - rim - bar_h, inner, bar_h)
        page_h = max(px(80), frame.height() - header - rim - (bar_h + px(COMPOSER_GAP) if bar_h else 0))
        self.page.setGeometry(x + rim, y + header, inner, page_h)
        self.past.setGeometry(self.page.rect())
        edge = px(12)
        self.edge.setGeometry(right - edge + px(4) if self.flipped else x - px(4), y + px(FRAME_RADIUS), edge,
                              max(1, frame.height() - 2 * px(FRAME_RADIUS)))
        self.edge.raise_()
        self._spare = spare
        self._margins()
        self._tail.setContentsMargins(0, px(16), 0, 0)
        self._tail.setSpacing(px(14))
        self.steps_slot.setContentsMargins(side, 0, side, 0)
        if reading != self.reading:
            self.reading = reading
            self.refit()
        self.arrange_tail()
        self.update()

    def _margins(self):
        """The words keep their place whether the scroll bar is there or not."""
        margins = (self._spare, px(20), max(0, self.scroll.viewport().width() - self.reading - self._spare), px(22))
        if self._outer.getContentsMargins() != margins:
            self._outer.setContentsMargins(*margins)

    def _arrange_header(self, x: int, y: int, right: int, header: int) -> int:
        """The pills from the right; returns where the first of them begins."""
        room = right - px(16) - x - px(150)
        title = self.title.sizeHint().width() + px(12)
        for named in (True, False):                  # words on the pills only where the title keeps its own
            for button, name in ((self.new_button, '新对话'), (self.past_button, '以前的')):
                button.setText(str(tr(name)) if named else '')
                button.setAccessibleName(str(tr(name)))
                button.pad, button.least_width = (14, 0) if named else (0, 42)
            if sum(button.sizeHint().width() + px(8) for button in self.head) + title <= room:
                break
        at = right - px(16)
        for button in reversed(self.head):
            size = button.sizeHint()
            at -= size.width()
            button.setGeometry(at, y + (header - size.height()) // 2 + px(2), size.width(), size.height())
            at -= px(8)
        return at

    def refit(self):
        for widget in self.rows_widgets():
            if hasattr(widget, 'fit'):
                widget.fit(self.reading)

    def dress(self):
        """A new theme or zoom: the style sheets again, and every size with them."""
        self.sheet = side_sheet()
        # Restoring the first conversation also calls dress(). Reapplying
        # an identical sheet repolishes the entire visible column.
        if self.styleSheet() != self.sheet:
            self.setStyleSheet(self.sheet)
        for label in (*self.rows_widgets(), self.past.title):
            if hasattr(label, 'dress'):
                label.dress()
        for mine in self.findChildren(Mine):
            mine.label.dress()
        self._cover_key = None
        self.refit()
        self.update()

    def recolour(self, before: dict, now: dict):
        """The marked words already on the page in the new theme's colours (their rich text names the old ones)."""
        swap = {before[key]: now[key] for key in now if before.get(key) and before[key] != now[key]}
        if not swap:
            return
        old = re.compile('|'.join(re.escape(colour) for colour in swap))
        for label in self.body.findChildren(SideLabel):
            label.setText(old.sub(lambda found: swap[found.group()], label.source_html))

    def arrange_tail(self):
        """Buttons side by side where they fit, else under each other."""
        for button in self.act_buttons:
            button.set_bare(self.reading < px(400))
        rows = [self.go_row]
        for index in range(self._tail.count()):
            widget = self._tail.itemAt(index).widget()
            if widget is not None and widget is not self.acts and widget.layout() is not None:
                rows.append(widget.layout())
        for row in rows:
            buttons = [row.itemAt(index).widget() for index in range(row.count()) if row.itemAt(index).widget() is not None]
            shown = [button for button in buttons if not button.isHidden()]
            for button in buttons:
                button.setMaximumWidth(self.reading)
                row.setAlignment(button, Qt.AlignmentFlag.AlignLeft)
                row.setStretchFactor(button, int(bool(shown) and button is shown[-1]))   # what is left over goes behind the last
            row.setSpacing(px(10))
            wide = sum(button.sizeHint().width() for button in shown) + px(10) * max(0, len(shown) - 1) > self.reading
            row.setDirection(QBoxLayout.Direction.TopToBottom if wide else QBoxLayout.Direction.LeftToRight)

    # -- the frame
    def paintEvent(self, event):  # noqa: N802 - Qt override
        if self.frame.isEmpty():
            return
        colours, ratio = chat_colours(), self.devicePixelRatioF()
        key = (self.size().toTuple(), self.frame.getRect(), ratio, colours, ui_zoom.zoom_percent())
        if key != self._cover_key:
            self._cover_key, self._cover = key, self._draw_frame(colours, ratio)
        painter = QPainter(self)
        painter.setClipRect(event.rect())
        painter.drawPixmap(0, 0, self._cover)
        painter.end()

    def _draw_frame(self, colours, ratio) -> QPixmap:
        cover = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        cover.setDevicePixelRatio(ratio)
        cover.fill(Qt.GlobalColor.transparent)
        painter = QPainter(cover)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        rect, radius = QRectF(self.frame), px(FRAME_RADIUS)
        painter.setBrush(QColor(0, 0, 0, 7))
        for step in range(px(SHADE), 0, -2):                 # a soft shadow that falls downward
            painter.drawRoundedRect(rect.adjusted(-step, px(10) - step * 0.4, step, step * 0.7 + px(FRAME_SIDE)), radius + step, radius + step)
        painter.setBrush(QColor(colours.frame_side))
        painter.drawRoundedRect(rect.translated(0, px(FRAME_SIDE)), radius, radius)
        painter.setBrush(QColor(colours.frame))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(colours.hair), max(1.5, px(2))))
        inset = px(7)
        painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), radius - inset + 1, radius - inset + 1)
        painter.end()
        return cover

    # -- her words, the user's, cards and pictures
    def _each_row(self):
        for index in range(1, self.rows.count()):
            if self.rows.itemAt(index).layout() is not None:
                yield self.rows.itemAt(index).layout()

    def rows_widgets(self):
        for row in self._each_row():
            for index in range(row.count()):
                if row.itemAt(index).widget() is not None:
                    yield row.itemAt(index).widget()

    def bubble_width(self) -> int:
        return self.reading

    def new_answer(self, kind: str):
        """What she says next: an 'answer' or a 'hello' begins with a large sentence, 'more' of an answer and
        anything she says by herself ('') does not. In an answer, what she said while working on it steps back."""
        self._big_free = kind in ('answer', 'hello')
        if kind != 'answer':
            return
        for widget in reversed(list(self.rows_widgets())):
            if isinstance(widget, Mine):
                break
            if isinstance(widget, SideLabel) and widget.kind == 'big':
                widget.set_kind('text')

    def _add(self, widget, top: int, *, right: bool = False):
        self.past.hide()                                # something new is said: the list of earlier talks steps aside
        row = QHBoxLayout()
        row.setSpacing(0)
        row.setContentsMargins(0, px(top) if self.rows.count() > 1 else 0, 0, 0)
        if right:
            row.addStretch(1)
        row.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        if not right:
            row.addStretch(1)
        self.rows.addLayout(row)
        widget.show()
        self.scroll_to_end()
        return row

    def add_bubble(self, who: str, rich_text: str):
        """A new line of the conversation; returns its label (the typing goes into it) and its row."""
        if who == 'user':
            mine = Mine()
            mine.label.setText(rich_text)
            mine.fit(self.reading)
            self._big_free, self._anchor, self._held = True, mine, False
            self._listen(mine.label)
            return mine.label, self._add(mine, 28, right=True)
        big = self._big_free and len(words_of(rich_text)) <= BIG_CHARS
        self._big_free = False
        label = SideLabel(('start' if self.starting() else 'big') if big else 'text')
        label.setText(rich_text)
        label.fit(self.reading)
        self._listen(label)
        return label, self._add(label, 18 if big else 8)

    def add_note(self, rich_text: str):
        """Small words about what she is doing."""
        label = SideLabel('note')
        label.setText(rich_text)
        label.fit(self.reading)
        return label, self._add(label, 16)

    def add_card(self, card):
        """Her steps and causes, a drawing, a design to confirm."""
        if not isinstance(card, Detail):
            self._leave_start()
        if hasattr(card, 'fit'):
            card.fit(self.reading)
        for label in card.findChildren(SideLabel):
            self._listen(label)
        return self._add(card, 12 if isinstance(card, Detail) else 16)

    def add_picture(self, pixmap, caption: str, *, footer=None):
        """The picture 兔白 took and sent (2026-11-16), small, on her side of the page."""
        self._leave_start()
        frame = QFrame()
        frame.setObjectName('bunnyBubble')
        frame.setStyleSheet(self.sheet)
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(px(14), px(12), px(14), px(14))
        inner.setSpacing(px(8))
        note = QLabel(caption)
        note.setWordWrap(True)
        width = min(self.reading - px(28), max(pixmap.deviceIndependentSize().toSize().width(), px(300)))
        if footer is not None:
            note.setTextFormat(Qt.TextFormat.PlainText)
            width = footer.width()
        note.setObjectName('bunnyThreadHint')
        note.setStyleSheet(self.sheet)
        note.ensurePolished()
        note.setFixedSize(width, note.heightForWidth(width))
        picture = QLabel()
        picture.setObjectName('bunnyShot')
        picture.setPixmap(pixmap)
        picture.setFixedSize(pixmap.deviceIndependentSize().toSize())   # the page squeezes rows otherwise
        picture.setToolTip(caption if footer is not None else str(tr('这张图只发给你设置的 AI，没有存到电脑上')))
        inner.addWidget(note)
        inner.addWidget(picture)
        if footer is not None:
            inner.addWidget(footer)
        frame.setFixedHeight(inner.sizeHint().height())
        return self._add(frame, 14)

    def remove_row(self, row):
        while row.count():
            widget = row.takeAt(0).widget()
            if widget is not None:
                if widget is self._anchor:
                    self._anchor = None
                if hasattr(widget, 'finish'):
                    widget.finish()
                widget.hide()
                widget.deleteLater()
        self.rows.removeItem(row)

    def clear(self):
        while self.rows.count() > 1:
            item = self.rows.itemAt(1)
            if item.layout() is None:
                self.rows.takeAt(1)
                continue
            self.remove_row(item.layout())
        self._big_free, self._anchor, self._held = True, None, False
        self.pick.hide()

    # -- reading along
    def scroll_to_end(self):
        """The newest words come into view, but the question they answer never leaves at the top: a long answer
        is read from its beginning. Nothing moves once the user has scrolled themselves."""
        QTimer.singleShot(0, self, self._follow)
        self._following.start()                      # each new thing on the page is given its own time to settle

    def _grown(self, *_range):
        if self._following.isActive():
            self._follow()

    def _follow(self):
        if self._held:
            return
        bar = self.scroll.verticalScrollBar()
        goal = 0 if self.starting() else bar.maximum()
        if self._anchor is not None:
            goal = max(bar.value(), min(goal, self._anchor.mapTo(self.body, QPoint(0, 0)).y() - px(14)))
        bar.setValue(goal)

    def _hold(self):
        self._held = True
        self.pick.hide()

    # -- asking about a passage
    def _listen(self, label):
        label.removeEventFilter(self)
        label.installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if watched is self.scroll.viewport():
            if kind == QEvent.Type.Wheel:
                self._hold()
            elif kind == QEvent.Type.Resize:
                self._margins()
        elif kind == QEvent.Type.MouseButtonPress:
            self.pick.hide()
        elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and isinstance(watched, SideLabel):
            at = watched.mapTo(self.page, event.position().toPoint())
            QTimer.singleShot(0, watched, lambda: self._offer(watched, at))
        return super().eventFilter(watched, event)

    def _offer(self, label, at):
        if not label.selectedText().strip():
            return
        size = self.pick.sizeHint()
        self.pick.resize(size)
        x = max(px(10), min(at.x() - size.width() // 2, self.page.width() - size.width() - px(10)))
        below = at.y() + px(16)
        y = below if below + size.height() < self.page.height() else at.y() - size.height() - px(16)
        self.pick.move(x, max(px(8), y))
        self.pick.show()
        self.pick.raise_()

    def selected_words(self) -> str:
        for widget in self.rows_widgets():
            for label in ([widget] if isinstance(widget, SideLabel) else widget.findChildren(SideLabel)):
                words = ' '.join(label.selectedText().replace('\u2060', '').split())
                if words:
                    return words
        return ''

    def _ask_picked(self):
        words = self.selected_words()
        self.pick.hide()
        if words:
            self.quoted.emit(words)


__all__ = ['BIG_CHARS', 'SideView']
