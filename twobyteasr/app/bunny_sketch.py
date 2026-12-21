"""One picture in 问问兔白's answer: a ready-made card, or a drawing an AI wrote for this question (2026-12-21).

It paints the card's ground; ``DrawingView`` shows the page on it. What goes wrong stays small: a card that cannot be
drawn on this computer becomes its own words, a drawing gets one repair and then says it did not work out.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame

from ..design.chat_colours import chat_colours
from ..i18n import tr
from . import bunny_draw_ai, bunny_draw_data
from .bunny_drawing import DrawingView
from .bunny_side_parts import ChatButton, Detail, SideLabel
from .ui_zoom import px, zoom_factor

BARE = frozenset({'compare', 'style'})               # these bring cells of their own: no ground around them


class Sketch(QFrame):
    """``show_card`` or ``draw`` fills it; ``fit`` gives it the page's width."""
    jumped = Signal(float)
    asked = Signal(str)
    grew = Signal()
    drawn = Signal(str)              # a drawing is up: the fragment to keep with the chat

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('bunnySketch')
        self.view, self.words, self.note, self.again = None, None, None, None
        self.data, self.card, self.fragment, self.bare = {}, None, '', False
        self._room, self._worker, self._job, self._repaired = 0, None, None, False
        self._ticks = QTimer(self)
        self._ticks.setInterval(1000)
        self._ticks.timeout.connect(self._say_waiting)

    # -- a ready-made card
    def show_card(self, card: dict, data: dict):
        self.card, self.data, self.bare = card, data, card['kind'] in BARE
        self._show_page()

    def show_fragment(self, fragment: str, data: dict):
        self.fragment, self.data = fragment, data
        self._show_page()

    def _page(self) -> str:
        return bunny_draw_data.page(chat_colours().css(), self.data, card=self.card, fragment=self.fragment)

    def _show_page(self):
        if self._job is None:
            self._clear_words()
        else:                                           # 「兔白在画…」 stays until the drawing is there
            self._drop_view()
        if self.view is None:
            self.view = DrawingView(self._page(), self, zoom=zoom_factor(), words=self._spoken(), resources=bunny_draw_data.resources)
            self.view.ready.connect(self._shown)
            self.view.failed.connect(self._not_shown)
            self.view.jumped.connect(self.jumped)
            self.view.asked.connect(self.asked)
            self.view.grew.connect(self._place)
            self.view.show()
        else:
            self.view.set_page(self._page())
        self._place()

    def _spoken(self) -> str:
        return '，'.join(bunny_draw_data.card_words(self.card, self.data)).replace('**', '') if self.card else str(tr('兔白画的图'))

    def _shown(self, facts):
        if self._job is None:
            return
        wrong = bunny_draw_ai.problems(facts)
        if not wrong or (self._repaired and facts.get('seen') and not facts.get('errors')):
            self._job = None
            self.drawn.emit(self.fragment)
        elif not self._repaired:
            self._repaired = True
            settings, asked = self._job
            self._ask(settings, bunny_draw_ai.repair_messages(asked, self.fragment, wrong))
        else:
            self._give_up(wrong[0])

    def _not_shown(self, why):
        """No browser, or it broke: the card's own words, or a line that the drawing did not work out."""
        if self.card is not None:
            self._drop_view()
            from .tour_mascot import marker_colors
            from .bunny_chat import _theme
            self.bare = True
            self.words = Detail(bunny_draw_data.card_words(self.card, self.data), marker_colors(_theme()), self)
            self.words.show()
            self._place()
        else:
            self._give_up(why)

    # -- a drawing
    def draw(self, settings: dict, asked: list, data: dict):
        self.data, self._repaired = data, False
        self._job = (settings, asked)
        self._ask(settings, asked)

    def _ask(self, settings, asked):
        self._since = time.monotonic()
        self._stop_worker()
        self._say(str(tr('兔白在画…')))
        self._ticks.start()
        from .bunny_chat import _LIVE_WORKERS
        worker = self._worker = bunny_draw_ai.DrawWorker(settings, asked)
        _LIVE_WORKERS.add(worker)                       # it may outlive this widget
        worker.drawn.connect(self._came)
        worker.failed.connect(self._give_up)
        worker.finished.connect(lambda w=worker: (_LIVE_WORKERS.discard(w), w.deleteLater()))
        worker.start()

    def _came(self, fragment: str):
        if self._job is None or self.sender() is not self._worker:
            return
        self._worker = None
        self._ticks.stop()
        self.fragment = fragment
        self._show_page()

    def _say_waiting(self):
        waited = int(time.monotonic() - self._since)
        if self.note is not None and waited >= 5:
            self.note.setText(str(tr('兔白在画…（{seconds} 秒）')).format(seconds=waited))

    def _give_up(self, why: str = ''):
        if self._job is None:
            return
        self._ticks.stop()
        self._worker = None
        self._drop_view()
        self._say(str(tr('这次没画成。')))
        self.note.setToolTip(str(why))
        job = self._job
        self.again = ChatButton(str(tr('再画一次')), self, icon='fa5s.redo-alt', height=36)
        self.again.clicked.connect(lambda: self.draw(job[0], job[1], self.data))
        self.again.show()
        self._place()

    def _say(self, words: str):
        self._clear_words()
        self._drop_view()
        self.note = SideLabel('text', self)
        self.note.setText(words)
        self.note.show()
        self._place()

    # -- places
    def fit(self, room: int):
        self._room = room
        self._place()

    def _place(self):
        room = self._room
        if room <= 0:
            return
        side, above = (0, 0) if self.bare else (px(20), px(18))
        inner, height = max(80, room - 2 * side), 0
        if self.view is not None:
            self.view.setGeometry(side, above, inner, max(self.view.height(), 1))
            if not self.view.image.isNull():
                self._clear_words()
        if self.note is not None:
            button = self.again.sizeHint() if self.again is not None else None
            self.note.fit(inner - (button.width() + px(14) if button else 0))
            height = max(self.note.height(), button.height() if button else 0)
            self.note.move(side, above + (height - self.note.height()) // 2)
            if button:
                self.again.setGeometry(room - side - button.width(), above + (height - button.height()) // 2, button.width(), button.height())
        elif self.words is not None:
            self.words.fit(inner)
            self.words.move(side, above)
            height = self.words.height()
        elif self.view is not None:
            height = max(self.view.height(), px(60))
        self.setFixedSize(room, height + 2 * above)
        self.update()
        self.grew.emit()

    def dress(self):
        """New colours: the same page with them."""
        if self.view is not None and (self.card or self.fragment) and self._job is None:
            self.view.zoom = zoom_factor()
            self.view.set_page(self._page())
        for part in (self.note, self.words):
            if part is not None:
                part.dress()

    # -- the end
    def _clear_words(self):
        for name in ('note', 'words', 'again'):
            part = getattr(self, name)
            if part is not None:
                part.hide()
                part.deleteLater()
                setattr(self, name, None)

    def _drop_view(self):
        view, self.view = self.view, None
        if view is not None:
            view.finish()
            view.hide()
            view.deleteLater()

    def _stop_worker(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            from shiboken6 import isValid
            if isValid(worker):
                worker.requestInterruption()

    def finish(self):
        self._job = None
        self._ticks.stop()
        self._stop_worker()
        self._drop_view()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        if self.bare:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(chat_colours().cell))
        painter.drawRoundedRect(QRectF(self.rect()), px(20), px(20))
        painter.end()


__all__ = ['BARE', 'Sketch']
