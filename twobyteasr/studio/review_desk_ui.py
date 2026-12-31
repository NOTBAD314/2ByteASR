"""「改了什么」 in the 「AI 剪辑」 window (2026-12-23, the user's pick 丙 看片时顺手圈): watch the film with what the AI did to it,
stop where something is wrong, draw round it and write a sentence; at the end all sentences go to the AI at once.

The picture is the workbench's own player (``review_player.Loan``), so what is seen is the film as it is. At the right stand
the edits of this moment, each with 「撤掉」 and 「锁住」, and the notes. 「全部 N 处」 puts the full list (``ai_edit_list``) in
their place. Everything the person does here is one step on the page's undo stack.

What the project says is read once per turn of the event loop after a step on the undo stack, and only while the desk is
seen: after a step that only wrote a note or a lock, only those. A clock looks where the playhead is; it reads nothing.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

from ..design.interface_zoom import px
from ..i18n import tr
from ..timeline import ai_review as ar
from ..timeline import ai_review_commands as arc
from ..timeline import edit_ledger as el
from .ai_cut_ui import refresh_page
from .ai_edit_list import instead, listed, mark, moment, withdrawal
from .cut_parts import Words, width_of
from .review_parts import (SAID, STRIP, STRIP_MOST, DeskButton, EditCard, Frame, NoteBox, NoteCard, Paragraph, Pictures, Pile, Pins, Reel,
                           RingCanvas, Stage, Strip, icon_button, round_button, sign_of, whole)
from .review_player import Before, Loan

ASK_HER = '照我在「AI 剪辑」里留的意见改，改完逐条回我。'
ASK_OTHERS = '在兔白字幕里照我留的意见改：先用 list_notes 读，改完用 answer_notes 逐条回。'
TICK_MS = 50
SETTLED_MS = 420                    # the window's opening motion is over, and the picture may come
LEAST_MS = 1000                     # how long an edit without a length of its own (a cut, a short sound) counts as here
AROUND_MS = 500                     # what 「循环这一处」 plays before and after it
END_MS = 150                        # it turns round this long before the end of the film, where the player stops by itself
NEAR_MS = 400                       # a line drawn this near to where a sentence was begun belongs to that sentence
SAYS_MS = 7000                      # how long a line stays that tells how something went
TOLD_MS = 20_000                    # the same for the lines above the button that hands over
CALM_MS = 2500                      # how long there have to be fewer cards before their panel gets lower while it plays
MOST_CARDS = 12
RIGHT, WIDE, GAP = 304, 430, 14     # logical px: the least right column, the same with the full list in it, between the columns
AIR = 8                             # what a tall window puts between the rows under the picture at most


def _past(row) -> bool:
    return bool(row['gone'] or row['off'] or row['state'] == 'withdrawn')


def _end(row) -> int:
    return max(row['end_ms'], row['start_ms'] + LEAST_MS)


def _look_at(row) -> int:
    """The moment that shows what an edit did: a little into it, as many begin with nothing to see yet."""
    return row['start_ms'] + min(700, round((row['end_ms'] - row['start_ms']) * .4))


def clock(ms) -> str:
    """``0:33.0``, never ahead of the film."""
    return moment(int(ms) // 100 * 100)


class ReviewDesk(QWidget):
    """``edits`` is the full list; ``hint`` the one line beside the window's title, which the window places."""

    def __init__(self, page, edits, parent=None):
        super().__init__(parent)
        self.page, self.edits, self.path = page, edits, page.project_path
        self.project, self.rows, self.notes, self.locks, self.reel = None, [], [], set(), Reel(None)
        self.order = []                         # the edits that still stand, by the moment that shows them
        self.lasting = {}                       # {id: (start, end)} for as long as an edit is seen: a push-in may stay
        self.here, self.next = [], None         # the edits of this moment, and the one after it
        self.asks = None                        # (id, why it was not taken back, whether pressing again takes all of it)
        self.looped, self._looped_at = None, 0
        self.note_id, self.note_at, self.ring, self.goes_on = '', 0, [], False       # of the sentence being written
        self.note_pin = {}                      # where in the film ``note_at`` is, whatever is cut or put before it
        self.note_was = None                    # (words, ring, state) of the note that is being changed, as it was opened
        self.put_by = ''                        # what stood in the box before a note was opened to be changed
        self.time_of_all = True                 # the time says how long the film is, too
        self._stopped = False                   # the press on the picture that is going on has stopped the film
        self.held = self._resume_after = False
        self._handing = False                   # 「交给 AI」 was pressed, and she is asked in a moment
        self.canvas, self.pictures, self._stale, self._shown_ms, self._said_until, self._playing_was = None, None, True, -1, 0, None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr('看片，看 AI 改了什么'))
        self.hint = Words('', 15, 'soft')
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._build()
        self.loan, self.before = Loan(page, self.stage), Before(page, self)
        self.loan.came_back.connect(self._picture_left)
        self.before.changed.connect(self._show_before)
        self._keys()
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.timeout.connect(self._read_if_seen)
        self._borrow = QTimer(self)
        self._borrow.setSingleShot(True)
        self._borrow.timeout.connect(self.borrow)
        self._clock = QTimer(self)
        self._clock.setInterval(TICK_MS)
        self._clock.timeout.connect(self._tick)
        self._asking = QTimer(self)
        self._asking.setSingleShot(True)
        self._asking.timeout.connect(self._hush)
        self._telling = QTimer(self)
        self._telling.setSingleShot(True)
        self._telling.setInterval(TOLD_MS)
        self._telling.timeout.connect(lambda: self.tell(''))
        self._told_of = {}                      # what the notes were like when the line was written
        self._moved, self._read_to = True, page.undo_stack.index()          # whether the film changed, up to which step
        self._calm = QTimer(self)
        self._calm.setSingleShot(True)
        self._calm.setInterval(CALM_MS)
        self._calm.timeout.connect(lambda: self._lay_out_right(exact=True))
        page.undo_stack.indexChanged.connect(self.changed)

    # ---------------------------------------------------------------- layout
    def _build(self):
        self.stage, self.strip, self.pins = Stage(self), Strip(self), Pins(self)
        self.stage.pressed.connect(self.borrow)
        self.back, self.go, self.on = icon_button('fa5s.step-backward'), round_button('fa5s.play'), icon_button('fa5s.step-forward')
        self.time = Words('', 16, 'mute', heavy=True)
        self.loop = DeskButton('循环这一处', 'fa5s.sync', height=36, size=14, pad=12)
        self.hold = DeskButton('按住看改前', height=36, size=14, pad=12)
        self.circle = DeskButton('圈一块', 'fa5s.pen', height=36, size=14, pad=12)
        for button, name, slot in ((self.back, '上一处', lambda: self.step(-1)), (self.go, '播放', self.play_or_pause),
                                   (self.on, '下一处', lambda: self.step(1)), (self.loop, '循环这一处', self.play_round),
                                   (self.circle, '圈一块', self.write)):
            button.setAccessibleName(tr(name))
            button.clicked.connect(slot)
        for button, about in ((self.back, '上一处 AI 改的地方（↑）'), (self.on, '下一处 AI 改的地方（↓）'), (self.go, '播放、暂停（空格）'),
                              (self.loop, '从这一处前半秒放到后半秒，一直重复'), (self.hold, '按住的时候，看没有这些修改的画面'),
                              (self.circle, '停下来写一句；也可以直接在画面上圈')):
            button.setToolTip(tr(about))
        self.hold.setAccessibleName(tr('按住看改前'))
        self.hold.installEventFilter(self)
        self.hold.pressed.connect(self.hold_before)
        self.hold.released.connect(self.let_go)
        for part in (self.back, self.go, self.on, self.time, self.loop, self.hold, self.circle):
            part.setParent(self)
        self.strip.sought.connect(self._seek)
        self.strip.settled.connect(self._seek)
        self.pins.picked.connect(self._pin)

        self.now_frame, self.note_frame, self.all_frame = Frame(self), Frame(self), Frame(self)
        self.now_title, self.note_title = (Words(text, 16, 'soft', heavy=True, parent=frame) for text, frame in
                                           (('这一刻 AI 做了', self.now_frame), ('要 AI 改的', self.note_frame)))
        self.all_title = Words('', 16, 'soft', heavy=True, parent=self.all_frame)
        self.show_all = DeskButton('', kind='quiet', behind='frame', height=30, size=14, pad=8, parent=self.now_frame)
        self.show_less = DeskButton('回到这一刻', 'fa5s.chevron-left', kind='up', height=36, size=14, pad=12, behind='frame',
                                    parent=self.all_frame)
        self.show_all.clicked.connect(lambda: self.open_all(True))
        self.show_less.clicked.connect(lambda: self.open_all(False))
        self.edits.setParent(self.all_frame)
        self.edits.installEventFilter(self)
        self.edits.show()
        self.all_frame.hide()
        self.now_pile, self.note_pile = Pile(self.now_frame), Pile(self.note_frame)
        self.nothing = Paragraph(size=15, ink='soft', parent=self.now_frame)
        self.go_next = DeskButton('', height=36, size=14, pad=12, behind='frame', parent=self.now_frame)
        self.go_next.clicked.connect(lambda: self.step(1))
        self.empty = Paragraph(tr('看到不对的，在画面上圈一块、写一句，会记在这里。看完再一次交给 AI。'), 15, 'soft',
                               parent=self.note_frame)
        self.told = Paragraph(size=14, ink='alarm', parent=self.note_frame)
        self.hand = DeskButton('', kind='main', height=45, size=16, wide=True, behind='frame', parent=self.note_frame)
        self.hand.clicked.connect(self.hand_over)
        self.copy = DeskButton('用别的 AI：复制一句话给它', kind='quiet', height=28, size=13.5, pad=8, behind='frame',
                               parent=self.note_frame)
        self.copy.clicked.connect(self.copy_for_others)
        self.box = NoteBox(self)
        self.box.kept.connect(self._keep)
        self.box.dropped.connect(self.drop_box)
        self.setMinimumSize(880, 440)

    def _keys(self):
        for keys, slot in ((Qt.Key.Key_Space, self._space), (Qt.Key.Key_Left, lambda: self._frame(True)),
                           (Qt.Key.Key_Right, lambda: self._frame(False)), (Qt.Key.Key_Up, lambda: self.step(-1)),
                           (Qt.Key.Key_Down, lambda: self.step(1)), (QKeySequence.StandardKey.Undo, self.page._undo_interactive),
                           (QKeySequence.StandardKey.Redo, self.page._redo_interactive)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(keys in (Qt.Key.Key_Left, Qt.Key.Key_Right))
            shortcut.activated.connect(slot)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self.lay_out()

    def apply_ui_zoom(self, _factor):
        self.lay_out()

    def lay_out(self):
        """The picture is as large as the window lets it be, 16 to 9; the right column takes the rest."""
        gap, whole_, high = px(GAP), self.width(), self.height()
        thin = px(STRIP) + 2 * px(self.strip.OVER)
        below = px(12) + px(43) + px(8) + thin + px(6) + self.pins.height()
        least = px(WIDE if self.all_frame.isVisibleTo(self) else RIGHT)
        wide = max(px(320), min(whole_ - gap - least, round((high - below) * 16 / 9)))
        self.stage.setGeometry(0, 0, wide, round(wide * 9 / 16))
        spare = max(0, high - self.stage.height() - below)              # a tall window gets a larger film, not a gap
        taller = min(spare, px(STRIP_MOST - STRIP))
        air = min((spare - taller) // 3, px(AIR))
        self._fit_row(wide)
        y, x, right = self.stage.height() + px(12) + air, 0, wide
        for part in (self.circle, self.hold):
            size = part.sizeHint()
            right -= size.width()
            part.setGeometry(right, y + (px(43) - size.height()) // 2, size.width(), size.height())
            right -= px(12)
        for part, space in ((self.back, 12), (self.go, 12), (self.on, 14), (self.time, 14), (self.loop, 12)):
            if part.isVisibleTo(self):
                size = part.sizeHint()
                across = size.width() if part is not self.time else self._time_room()
                part.setGeometry(x, y + (px(43) - size.height()) // 2, across, size.height())
                x += across + px(space)
        y += px(43) + px(8) + air
        self.strip.setGeometry(0, y, wide, thin + taller)
        y += self.strip.height() + px(6) + air
        self.pins.setGeometry(0, y, wide, self.pins.height())
        side = QRect(wide + gap, 0, whole_ - wide - gap, high)
        self.all_frame.setGeometry(side)
        self._lay_out_all()
        self._lay_out_right(side)
        self._want_pictures()
        self._place_box()

    def _fit_row(self, wide):
        """Where the row under the picture is narrow it goes without the words of 「循环这一处」, then without the length of the
        film, without the words of 「圈一块」, and last without the time. Every button stays."""
        for left_out in range(5):
            for button, words_, there in ((self.loop, '循环这一处', left_out < 1), (self.circle, '圈一块', left_out < 3)):
                button.setText(tr(words_) if there else '')
                button.least_width = 0 if there else 36
            self.time_of_all = left_out < 2
            self.time.setVisible(left_out < 4)
            need = sum(part.sizeHint().width() for part in (self.back, self.go, self.on, self.loop, self.hold, self.circle)) + px(74)
            if need + (self._time_room() + px(14) if left_out < 4 else 0) <= wide:
                break
        self._show_time()

    def _time_room(self) -> int:
        """The time as wide as it can become in this film."""
        return round(width_of(re.sub(r'\d', '0', self._time_at(self.reel.length)), 16, heavy=True)) + px(2)

    def _time_at(self, ms) -> str:
        return f'{clock(ms)} / {whole(self.reel.length)}' if self.time_of_all else clock(ms)

    def _show_time(self):
        self.time.setText(self._time_at(max(0, self._shown_ms)))

    def _lay_out_all(self):
        edge, wide, high = px(12), self.all_frame.width(), self.all_frame.height()
        size = self.show_less.sizeHint()
        self.show_less.setGeometry(wide - edge - size.width(), edge, size.width(), size.height())
        self.all_title.setGeometry(edge + px(4), edge, wide - 2 * edge - size.width() - px(12), size.height())
        self.edits.setGeometry(px(6), edge + size.height() + px(8), wide - px(10), high - edge - size.height() - px(16))

    def _lay_out_right(self, side=None, exact=False):
        """The upper panel is as high as what stands in it. While the film plays it grows at once and gets lower only after a
        while: cards that come and go must not move the notes under it up and down."""
        side = side or QRect(self.now_frame.x(), 0, self.now_frame.width(), self.height())
        edge, wide = px(12), side.width()
        inner, head = wide - 2 * edge, px(28)
        size = self.show_all.sizeHint()
        self.show_all.setGeometry(wide - edge - size.width() + px(4), edge - px(3), size.width(), size.height())
        self.now_title.setGeometry(edge + px(4), edge - px(2), inner - size.width() - px(4), head)
        top = edge + head + px(6)
        most = round(side.height() * (.48 if self.notes else .56))
        if self.here:
            need, room = self.now_pile.fit(inner), most - top - edge
            if need > room:
                need = self.now_pile.whole_to(room)
        else:
            need = self.nothing.fit(inner - px(8))
            self.nothing.setGeometry(edge + px(4), top, inner - px(8), need)
            if self.go_next.isVisibleTo(self.now_frame):
                size = self.go_next.sizeHint()
                self.go_next.setGeometry(edge + px(4), top + need + px(9), size.width(), size.height())
                need += px(9) + size.height()
        high = min(most, top + need + edge)
        if self._playing() and not exact and side.width() == self.now_frame.width() and high < self.now_frame.height() <= most:
            high = self.now_frame.height()
            if not self._calm.isActive():
                self._calm.start()
        else:
            self._calm.stop()
        self.now_frame.setGeometry(side.x(), 0, wide, high)
        self.now_pile.setGeometry(edge, top, wide - edge - px(2), high - top - edge)
        self._lay_out_notes(QRect(side.x(), high + px(12), wide, side.height() - high - px(12)))

    def _lay_out_notes(self, side):
        edge, inner = px(12), side.width() - 2 * px(12)
        self.note_frame.setGeometry(side)
        self.note_title.setGeometry(edge + px(4), edge - px(2), inner, px(28))
        top, bottom = edge + px(28) + px(6), side.height() - edge
        if self.copy.isVisibleTo(self.note_frame):
            size = self.copy.sizeHint()
            self.copy.setGeometry(edge + (inner - min(inner, size.width())) // 2, bottom - size.height() + px(4), min(inner, size.width()),
                                  size.height())
            bottom -= size.height() + px(2)
        self.hand.setGeometry(edge, bottom - self.hand.sizeHint().height(), inner, self.hand.sizeHint().height())
        bottom -= self.hand.height() + px(10)
        said = self.told.fit(inner - px(8))
        self.told.setVisible(said > 0)
        if said:
            self.told.setGeometry(edge + px(4), bottom - said, inner - px(8), said)
            bottom -= said + px(10)
        self.empty.setGeometry(edge + px(4), top, inner - px(8), min(self.empty.fit(inner - px(8)), max(0, bottom - top)))
        self.note_pile.fit(inner)
        self.note_pile.setGeometry(edge, top, side.width() - edge - px(2), max(0, bottom - top))

    # ---------------------------------------------------------------- the project
    def changed(self, *_index):
        """The project moved on: read it again when this turn of the event loop is over, or when the desk is next seen."""
        from .native_intent import made_of
        stack, was = self.page.undo_stack, self._read_to
        self._read_to = stack.index()
        steps = [stack.command(step) for step in range(*sorted((was, self._read_to)))]
        self._moved = self._moved or not steps or not all(made_of(step, arc.ReviewCommand) for step in steps)
        self._stale = True
        self.before.stop()
        if self.isVisible():
            self._soon.start(0)

    def _read_if_seen(self):
        if self._stale and self.isVisible() and not self._left_behind():
            self.read()

    def _left_behind(self) -> bool:
        """Its project was closed, or another one opened: the window closes."""
        gone = self.page.project is None or (self.page.project is not self.project and self.page.project_path != self.path)
        if gone:
            self.window().close()
        return gone

    def read(self):
        same, self.project = self.page.project is self.project, self.page.project
        moved, self._stale, self._moved = self._moved or not same, False, False
        if not same:
            self.asks = None
            self._stop_round()
            self._forget_note()
        if moved:
            self._read_film()
        self.notes = ar.notes(self.project) if self.project is not None else []
        self.locks = ar.locked(self.project, self.rows) if self.project is not None else set()
        if self.box.writing and self.project is not None:
            self._follow_the_film()
        if self.told.text() and self._told_of != self._states():
            self.tell('')
        asked = {}
        for note in self.notes:
            if note['at_ms'] is not None and note['state'] in ('open', 'handed'):
                asked[note['id']] = next((row['id'] for row in reversed(self.rows)
                                          if not _past(row) and row['start_ms'] <= note['at_ms'] < self._seen_to(row)), '')
        places = [{'id': row['id'], 'at': row['start_ms'], 'sign': sign_of(row['about']), 'asked': row['id'] in asked.values(),
                   'past': _past(row), 'name': row['what']} for row in self.rows]
        places += [{'id': note['id'], 'at': note['at_ms'], 'sign': SAID, 'asked': True, 'past': False, 'name': ''}
                   for note in self.notes if asked.get(note['id'], None) == '']
        self.pins.show_places(sorted(places, key=lambda place: place['at']), self.reel.length)
        self.show_all.setText(tr('全部 {n} 处', n=len(self.rows)))
        self.show_all.setVisible(bool(self.rows))
        self.all_title.setText(tr('AI 一共改了 {n} 处', n=len(self.rows)))
        self._show_notes()
        self._shown_ms = -1
        self._tick()
        self._show_here()
        self.lay_out()

    def _read_film(self):
        """What the AI did and what the strip shows. The film is copied once for all of it."""
        film = el.capture(self.project, borrowed=True) if self.project is not None else None
        self.rows = listed(self.project, film) if film is not None else []
        self.order = sorted((row for row in self.rows if not _past(row)), key=_look_at)
        self.lasting = ar.lasting(self.project, film, self.rows) if self.rows else {}
        self.reel = Reel(self.project)
        self.strip.reel = self.reel
        self.strip.renew()
        if self.canvas is not None:
            self.loan.fit()
            self.canvas.set_shape(*self._shape())
        if self.asks and not any(row['id'] == self.asks[0] and not instead(row) for row in self.rows):
            self.asks = None
        if self.looped is not None:                     # it may begin somewhere else now
            self.looped = next((row for row in self.rows if row['id'] == self.looped['id'] and not _past(row)), None)
            if self.looped is None:
                self._stop_round()

    def _states(self) -> dict:
        return {note['id']: note['state'] for note in ar.read(self.page.project)['notes']} if self.page.project is not None else {}

    def _show_notes(self):
        waiting = [note for note in self.notes if note['state'] in ('open', 'handed')]
        answered = [note for note in self.notes if note['state'] in ('done', 'left')]
        self.note_title.setText(tr('要 AI 改的 {n}', n=len(waiting)) if waiting else tr('要 AI 改的'))
        self.empty.setVisible(not self.notes)
        self.note_pile.setVisible(bool(self.notes))
        aspect = self._shape()[0]
        self.note_pile.show_cards({note['id']: {'note': note, 'picture': self._picture_at(note['at_ms']), 'aspect': aspect}
                                   for note in waiting + answered}, self._note_card)
        fresh = sum(note['state'] == 'open' for note in waiting)
        self.hand.setText(tr('把 {n} 处一次交给 AI', n=fresh) if fresh else tr('还有 {n} 处没回，让兔白改', n=len(waiting)) if waiting
                          else tr('AI 都回了') if answered else tr('还没有要改的'))
        self.hand.kind = 'main' if fresh else 'up'                           # the rest is with an AI already, or there is none
        self.hand.setEnabled(bool(waiting) and not self._handing)
        self.hand.update()
        self.copy.setVisible(bool(waiting))

    def _note_card(self, identity):
        card = NoteCard(identity)
        card.chosen.connect(self.follow)
        card.gone.connect(self.drop_note)
        return card

    def _edit_card(self, identity):
        card = EditCard(identity)
        card.withdraw.connect(self.take_back)
        card.lock.connect(self.lock)
        return card

    def _picture_at(self, at_ms):
        return self.pictures.get(self.reel.at(at_ms)) if at_ms is not None and self.pictures is not None else None

    def _want_pictures(self):
        if self.pictures is not None:
            self.pictures.want(self.strip.moments() + [self.reel.at(note['at_ms']) for note in self.notes if note['at_ms'] is not None])

    def _pictures_changed(self):
        self.strip.renew()
        for note in self.notes:
            card = self.note_pile.cards.get(note['id'])
            if card is not None:
                card.picture = self._picture_at(note['at_ms'])
                card.update()

    def _shape(self) -> tuple:
        """The film's width through its height, and whether it fills the stage, so that round corners are drawn on it."""
        wide, high = self.loan.shape()
        return wide / high, abs(wide / high - 16 / 9) < .02

    # ---------------------------------------------------------------- the moment
    def _ms(self) -> int:
        return int(self.page.timeline.playhead_ms)

    def _playing(self) -> bool:
        """Also while the player waits for the sound of a new place."""
        return self.project is not None and bool(self.page.video.playback_intended)

    def _seen_to(self, row) -> int:
        return max(_end(row), self.lasting.get(row['id'], (0, 0))[1])

    def _tick(self):
        """Look where the playhead is, and show it when it moved or the film began or stopped."""
        if self._left_behind():
            return
        if self.page.project is not self.project:
            self.changed()
            return
        if self.loan.lent and not self.page.isVisible():            # the person went to another page of the program
            self._pause()
            self.loan.give_back()
            self.stage.say(tr('先回到工作台，再点这里看画面'))
        ms, playing = self._ms(), self._playing()
        if self.looped is not None:
            self._keep_round(ms, playing)
        self._say_hint(ms, playing)
        if ms == self._shown_ms and playing == self._playing_was:
            return
        if playing != self._playing_was:
            if self.pictures is not None:
                self.pictures.cache.set_playing(playing)
            if playing:
                self.before.stop()
        self._shown_ms, self._playing_was = ms, playing
        self.go.show_icon('fa5s.pause' if playing else 'fa5s.play')
        self.go.setAccessibleName(tr('暂停') if playing else tr('播放'))
        self._show_time()
        if not self.strip.dragging:
            self.strip.move_to(ms)
        here = sorted((row for row in self.rows if row['start_ms'] - 40 <= ms < self._seen_to(row)), key=lambda row: -row['start_ms'])
        if self.asks and not any(row['id'] == self.asks[0] for row in here):
            self.asks = None
        self.pins.show_now(next((row['id'] for row in here if not _past(row)), ''))
        following = None if here else self._beside(1)
        if here != self.here or following != self.next:
            self.here, self.next = here, following
            self._show_here()
        self._show_ring()
        if self.held:
            self._ready_before()
            self._show_before()
        if not playing:
            self._lay_out_right()

    def _show_here(self):
        """The cards of this moment, or where the next edit is."""
        shown = self.here[:MOST_CARDS]
        self.now_pile.setVisible(bool(shown))
        self.now_pile.show_cards({row['id']: self._card_of(row) for row in shown}, self._edit_card)
        following = self.next
        self.nothing.setVisible(not shown)
        self.go_next.setVisible(not shown and following is not None)
        if not shown:
            newer = self.project is not None and el.newer(self.project)
            self.nothing.setText(tr('这个工程里 AI 的修改来自更新版本的兔白字幕，请先更新兔白字幕') if newer else
                                 tr('AI 还没有在时间轴上改过什么。') if not self.rows else
                                 tr('这里 AI 没有改。') if following is not None else tr('这里 AI 没有改，后面也没有了。'))
            if following is not None:
                self.go_next.setText(tr('下一处在 {time}', time=whole(following['start_ms'])))
        self._lay_out_right()

    def _card_of(self, row) -> dict:
        asks = self.asks if self.asks and self.asks[0] == row['id'] else None
        fixed = instead(row)
        return {'row': row, 'past': bool(fixed), 'locked': row['id'] in self.locks and not fixed, 'asks': bool(asks and asks[2]),
                'words': fixed or (asks[1] if asks else '') or mark(row)}

    def _say_hint(self, ms, playing):
        if self._said_until:
            self._said_until = max(0, self._said_until - TICK_MS)
            if self._said_until:
                return
        self.hint.setText('' if not self.loan.lent else tr('照常看片。看到不对的，直接在画面上圈起来') if playing else
                          tr('停在 {time}，在画面上圈一块就能说', time=whole(ms)))

    def say(self, text):
        """How something went, in the window's one line for a while."""
        self._said_until = SAYS_MS
        self.hint.setText(text)

    # ---------------------------------------------------------------- playing
    def _space(self):
        """Space plays. On a button that was reached with Tab it presses that one, as everywhere."""
        focus = QApplication.focusWidget()
        if focus is self.hold:                          # it cannot be held with the keyboard: once on, once off
            self.let_go() if self.held else self.hold_before()
        elif isinstance(focus, QAbstractButton) and self.isAncestorOf(focus) and focus.isEnabled():
            focus.click()
        else:
            self.play_or_pause()

    def play_or_pause(self):
        if self.project is not None:
            self.let_go()
            self.page._toggle_playback()
            self._tick()

    def _pause(self) -> bool:
        """Stand still; whether it was playing."""
        playing = self._playing()
        if playing:
            self.page._toggle_playback()
        return playing

    def _play(self):
        if self.project is not None and not self._playing():
            self.page._toggle_playback()

    def _seek(self, ms, *, moves=True):
        """The playhead there. ``moves``: the person went somewhere else, so what was played round and round is over."""
        if self.project is None:
            return
        if moves:
            self._stop_round()
            self.let_go()
        self.page._seek(max(0, min(ms, self.reel.length - 1)) / 1000)
        self._tick()

    def _frame(self, backwards):
        if self.project is not None:
            self._stop_round()
            self.let_go()
            self.page._frame_step(backwards)

    def _beside(self, way):
        """The edit after or before the playhead that still stands, or None."""
        ms, rows = self._ms(), sorted(self.order, key=self._landing)
        if way > 0:
            return next((row for row in rows if self._landing(row) > ms + 40), None)
        back = 1000 if self._playing() else 40          # while it plays a second press goes one further back
        return next((row for row in reversed(rows) if self._landing(row) < ms - back), None)

    def step(self, way):
        row = self._beside(way)
        if row is None:
            self.say(tr('后面没有 AI 改的地方了') if way > 0 else tr('前面没有 AI 改的地方了'))
        else:
            self._go_to(row)

    def _go_to(self, row):
        self._seek(self._landing(row))

    def _landing(self, row) -> int:
        return row['start_ms'] if self._playing() else _look_at(row)

    def _pin(self, identities):
        """A pin that stands for several goes on to the next of them each time."""
        rows = [row for row in self.rows if row['id'] in identities]
        if not rows:
            self.follow(identities[0])
            return
        rows.sort(key=self._landing)
        self._go_to(next((row for row in rows if self._landing(row) > self._ms()), rows[0]))

    def play_round(self):
        """「循环这一处」, and pressed again the end of it."""
        if self.looped is not None:
            self._stop_round()
            return
        row = next((row for row in self.here if not _past(row)), None) or self._beside(1)
        if row is None:
            self.say(tr('这里没有 AI 改的地方可以循环'))
            return
        self.let_go()
        self.looped, self.loop.kind = row, 'main'
        self.loop.update()
        self._start_round()
        self._play()

    def _start_round(self):
        self._looped_at = 8                             # ticks in which the clock may still tell the old place
        self._seek(self.looped['start_ms'] - AROUND_MS, moves=False)

    def _keep_round(self, ms, playing):
        if self._looped_at:
            self._looped_at -= 1
            return
        start, end = max(0, self.looped['start_ms'] - AROUND_MS), min(_end(self.looped) + AROUND_MS, self.reel.length - END_MS)
        if not playing:
            if end == self.reel.length - END_MS and ms >= end and self.page.video.at_eof:       # the player came to the end first
                self._start_round()
                self._play()
        elif end <= ms <= end + 600:
            self._start_round()
        elif not start - 400 <= ms <= end + 600:        # moved in the workbench
            self._stop_round()

    def _stop_round(self):
        if self.looped is not None:
            self.looped, self.loop.kind = None, 'up'
            self.loop.update()

    # ---------------------------------------------------------------- before the edit
    def _apart(self) -> list:
        """The edits of this moment that can be left out of the picture, all of them."""
        return [row['id'] for row in self.here if not instead(row)]

    def _ready_before(self):
        """Draw it: the pointer has come to the button, or it is pressed. Never at a stop alone, see ``Before``."""
        if self.loan.lent and self.isVisible() and not self._playing():
            wide = (self.canvas.picture_rect() if self.canvas is not None else self.stage).width()         # not the bars
            self.before.want(self._apart(), self._ms(), round(wide * self.devicePixelRatioF()))

    def hold_before(self):
        if not self.loan.lent:
            self.say(tr('画面不在这里，看不了改前'))
            return
        self._resume_after = self._pause() or self.held and self._resume_after     # on with the keyboard, and pressed now
        self.held = True
        self._ready_before()
        self._show_before()

    def _show_before(self):
        if self.canvas is None:
            return
        if not self.held:
            self.canvas.show_before(None)
        elif self.before.image is not None:
            self.canvas.show_before(self.before.image, tr('改之前'))
        elif not self._apart():
            self.canvas.show_before(None, tr('这一处单独撤不掉，看不了改前') if any(not _past(row) for row in self.here) else
                                    tr('这一刻 AI 没有改，改前就是这样'))
        elif self.before.why:
            self.canvas.show_before(None, tr('看不了改前：{why}', why=tr(self.before.why)))
        else:
            self.canvas.show_before(None, tr('正在画改之前的样子…'))

    def let_go(self):
        """The film as it is again."""
        if self.held:
            self.held = False
            self._show_before()
            if self._resume_after:
                self._resume_after = False
                self._play()

    # ---------------------------------------------------------------- the edits
    def _row(self, identity):
        return next((row for row in self.rows if row['id'] == identity), None)

    def _another_project(self) -> bool:
        """Another one was opened behind the window, and its edits and notes have the same numbers: read it, do nothing yet."""
        if self.page.project is self.project:
            return False
        self.read()
        return True

    def _push(self, command):
        self.page.undo_stack.push(command)
        refresh_page(self.page)

    def take_back(self, identity):
        row = self._row(identity)
        if self._another_project() or row is None or instead(row):
            return
        command, reason, theirs = withdrawal(self.page.project, row, force=bool(self.asks and self.asks[0] == identity and self.asks[2]))
        self.asks = None if command is not None else (identity, reason, theirs)
        if command is not None:
            self.let_go()
            self._push(command)
        else:
            self._asking.start(self.edits.ASKS_MS)
            self._show_here()

    def _hush(self):
        if self.asks is not None:
            self.asks = None
            self._show_here()

    def lock(self, identity):
        if self._another_project():
            return
        try:
            command = arc.lock_command(self.page.project, identity, identity not in self.locks)
        except ValueError as error:
            self.asks = (identity, tr(str(error)), False)
            self._asking.start(self.edits.ASKS_MS)
            self._show_here()
            return
        if command is not None:
            self._push(command)

    def open_all(self, on):
        """The full list in the right column's place, with a little more room; it opens where the film is."""
        self.all_frame.setVisible(on)
        self.now_frame.setVisible(not on)
        self.note_frame.setVisible(not on)
        self.lay_out()
        near = (self.here[:1] or [self.next])[0]
        if on and near is not None:
            number = next((number for number, row in enumerate(self.edits.model().rows) if row['id'] == near['id']), 0)
            self.edits.setCurrentIndex(self.edits.model().index(number, 0))
            self.edits.scrollTo(self.edits.currentIndex(), self.edits.ScrollHint.PositionAtCenter)
            bar = self.edits.verticalScrollBar()
            bar.setValue(bar.value() - bar.value() % self.edits.rowHeight(number))      # a whole row at the top
        (self.edits if on else self).setFocus()

    # ---------------------------------------------------------------- a sentence about the picture
    def _pressed_picture(self):
        self.let_go()
        self._stopped = self._pause()

    def _clicked_picture(self):
        """A press without a line: only play or stop. The press itself has stopped it already."""
        if not self._stopped:
            self._play()

    def _drew(self, points):
        """A line round something. What was being written about another place is a note of its own, and this a new one."""
        goes_on = self._stopped or (self.box.writing and self.goes_on)
        self.box.settle()
        if self.box.writing and abs(self._ms() - self.note_at) >= NEAR_MS and (self.note_id or self.box.text()) and not self._finish():
            self._show_ring()
            return
        self.ring, self.goes_on = arc.ring_of(points), goes_on
        self._pin_note(self._ms())
        self._write()

    def _pin_note(self, ms):
        """The sentence is about this moment of the film, wherever cuts and insertions before it take it."""
        self.note_at, self.note_pin = ms, dict(el.pinned(el.moments(self.page.project), ms), at_ms=ms)

    def _follow_the_film(self):
        """The project moved on under the open box."""
        at = ar.stands(el.moments(self.project), self.note_pin)
        self.note_at = self.note_at if at is None else at
        if self.note_id and (self.box.text(), self.ring) == self.note_was[:2]:
            state = next((note['state'] for note in self.notes if note['id'] == self.note_id), '')
            if state != self.note_was[2]:               # answered or taken away meanwhile, and nothing new was typed
                self._end_note()

    def write(self):
        """「圈一块」: stop, and write first; what is drawn then belongs to it."""
        if self.project is None:
            return
        if not self.box.writing:
            self.goes_on, self.note_id, self.ring = self._pause(), '', []
            self._pin_note(self._ms())
        self._write()

    def _write(self):
        self.let_go()
        fresh, self.box.writing = not self.box.writing, True
        self._show_ring()
        self.box.fit()
        self._place_box()
        self.box.show()
        self.box.raise_()
        self.box.activateWindow()
        self.box.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        if fresh and self.box.text():
            self.box.edit.selectAll()

    def _place_box(self):
        """Beside the ring, or at the lower right of the picture while there is none."""
        if not self.box.writing:
            return
        film = QRect(self.stage.mapToGlobal(QPoint()), self.stage.size())
        about, ring = QRect(film.center(), film.center()), ar.box(self.ring)
        if ring is not None and self.canvas is not None:
            inside, at = self.canvas.picture_rect(), self.canvas.mapToGlobal(QPoint())
            line = px(8)
            about = QRect(round(at.x() + inside.left() + ring[0] * inside.width()), round(at.y() + inside.top() + ring[1] * inside.height()),
                          round(ring[2] * inside.width()), round(ring[3] * inside.height())).adjusted(-line, -line, line, line)
        elif ring is None:
            about = QRect(film.bottomRight(), film.bottomRight()).adjusted(-px(40), -px(40), 0, 0)
        self.box.place(about, film.adjusted(px(8), px(8), -px(8), -px(8)))

    def _show_ring(self):
        """The line of the sentence being written, or of a note at the moment the film stands on."""
        if self.canvas is None:
            return
        ring, ms = [], self._ms()
        if self.box.writing:
            ring = self.ring if abs(ms - self.note_at) < NEAR_MS else []
        elif not self._playing():
            ring = next((note['ring'] for note in self.notes if note['at_ms'] is not None and abs(note['at_ms'] - ms) < 120
                         and note['ring'] and note['state'] != 'done'), [])
        self.canvas.show_ring(ring)

    def _keep(self, text):
        """「记下来」, and on with the film."""
        if not self._another_project() and self._store(text, again=True):
            self._put_away(stored=True)

    def _store(self, text, *, again=False, whatever=False) -> bool:
        """Write the sentence down as one step, unless the note says just that already. False when it cannot be: the box stays
        and why is said. ``again``: the person pressed 「记下来」, so one the AI did not follow is asked for once more.
        ``whatever``: the window closes, so as much of it as can be."""
        project = self.page.project
        if len(text) > ar.MOST_TEXT and not whatever:
            self.say(tr('一条意见最多 {most} 个字，现在有 {n} 个，短一点再记', most=ar.MOST_TEXT, n=len(text)))
            return False
        there = next((note for note in ar.read(project)['notes'] if note['id'] == self.note_id), None)
        if there is not None and (text, self.ring) == (there['text'], there['ring']) and not (again and there['state'] == 'left'):
            return True
        at = ar.stands(el.moments(project), self.note_pin)
        if at is None and not whatever:
            self.ring = []
            self._pin_note(self._ms())
            self._show_ring()
            self.say(tr('刚才那一段已经剪掉了。再按一次「记下来」，就记在现在这里'))
            return False
        try:
            command = arc.note_command(project, self.note_at if at is None else at, text, self.ring, there['id'] if there else '')
        except ValueError as error:
            self.say(tr(str(error)))
            return False
        if command is not None:
            self._push(command)
        return True

    def _finish(self) -> bool:
        """Be done with what is being written, before the person goes on to something else. False: it cannot be stored."""
        self.box.settle()
        if self.box.writing:
            if self.box.text() and not self._store(self.box.text()):
                return False
            self._end_note(stored=True)
        return True

    def _put_away(self, stored=False):
        goes_on = self.goes_on
        self._end_note(stored)
        self._back_to_desk()
        if goes_on:
            self._play()

    def drop_box(self):
        """「取消」: what was typed is there again the next time, chosen."""
        self._put_away()

    def _end_note(self, stored=False):
        """The box away. In it stands again what was there before a note was opened, or nothing once it is stored."""
        if self.note_id or stored:
            self.box.edit.setPlainText(self.put_by if self.note_id else '')
        self._forget_note()

    def _forget_note(self):
        self.box.writing, self.note_id, self.ring, self.goes_on = False, '', [], False
        self.box.hide()
        self._show_ring()

    def _back_to_desk(self):
        if self.isVisible():
            self.window().activateWindow()
            self.setFocus()

    def keep_words(self):
        """What is being written is written down: the window closes, or the project is about to."""
        if self.box.writing and self.page.project is self.project and self.project is not None:
            self.box.settle()
            if self.box.text() and self._store(self.box.text(), whatever=True):
                self.goes_on = False
                self._put_away(stored=True)

    def follow(self, identity):
        """To the moment of a note, with its ring. One the AI does not have yet, or did not follow, can be said again there."""
        if self._another_project():
            return
        if self.box.writing and self.note_id == identity:       # it is open: what was typed stays
            self._pause()
            self._seek(self.note_at)
            return
        if not self._finish():
            return
        note = next((note for note in ar.notes(self.page.project) if note['id'] == identity), None)
        if note is None:
            return
        if note['at_ms'] is None:
            self.say(tr('这条意见说的那一段已经剪掉了'))
            return
        self._pause()
        self._seek(note['at_ms'])
        if note['state'] in ('open', 'left'):
            self.note_id, self.ring, self.goes_on = identity, list(note['ring']), False
            self.note_was = note['text'], list(note['ring']), note['state']
            self._pin_note(note['at_ms'])
            self.put_by = self.box.edit.toPlainText()
            self.box.edit.setPlainText(note['text'])
            self._write()

    def drop_note(self, identity):
        if self._another_project():
            return
        if self.note_id == identity:
            self._end_note()
        command = arc.drop_command(self.page.project, [identity])
        if command is not None:
            self._push(command)

    # ---------------------------------------------------------------- to the AI
    def tell(self, text, *, good=False):
        """What there is to know about handing over, above its button, until the notes change or for a while."""
        self.told.ink = 'soft' if good else 'alarm'
        self.told.setText(text)
        self._told_of = self._states() if text else {}
        self._telling.start() if text else self._telling.stop()
        self._lay_out_right()

    def hand_over(self):
        """Mark the notes as handed and ask 兔白 for the person; when she cannot do it now, say so and mark nothing."""
        from ..app.bunny_chat import ai_readiness, runtime_settings
        from .studio_bunny_entry import main_window, open_from_studio
        if self._handing or self._another_project() or not self._finish():
            return
        self.tell('')
        window = main_window(self.page)
        if window is None or not ai_readiness(runtime_settings(window))[0]:
            self.tell(tr('还没有设置文字 AI，兔白改不了。先在设置的 AI 服务里选好服务，意见都还在。'))
            return
        chat = open_from_studio(self.page)
        said = self._not_now(chat)
        if said:
            self.tell(said)
            return
        self._make_room(chat)
        self._handing = True                    # also when what was stored just now is read again before she is asked
        self.hand.setEnabled(False)
        QTimer.singleShot(250, self, lambda: self._ask(chat))

    @staticmethod
    def _not_now(chat) -> str:
        try:
            if chat is None:
                return tr('兔白现在打不开，等一下再试。')
            if chat.busy:
                return tr('兔白正在忙，等她做完再交。')
            if chat.input.text().strip():
                return tr('兔白那边有你写到一半的话。先发出去或清掉，再交给她。')
            if getattr(chat, '_attachments', None) or getattr(chat, '_quote', ''):      # they would go with the question
                return tr('兔白那边有你还没发的图片、文件或引用。先发出去或清掉，再交给她。')
        except RuntimeError:
            return tr('兔白的对话关掉了，再按一次。')
        return ''

    def _ask(self, chat):
        self._handing = False
        said = self._not_now(chat)
        if not said and not self._another_project():
            command = arc.hand_command(self.page.project)
            if command is not None:
                self._push(command)
            chat.ask_now(tr(ASK_HER))
        self._show_notes()
        self.tell(said)

    def _make_room(self, chat):
        """Her chat stands beside the desk, not over the notes: the desk goes to the side with more room."""
        desk, her = self.window(), chat.window()
        if desk is her or not desk.isVisible():
            return
        taken, own, free = her.frameGeometry(), desk.frameGeometry(), desk.screen().availableGeometry()
        if not taken.intersects(own):
            return
        left, right = max(free.left(), taken.left() - own.width()), min(free.right() + 1 - own.width(), taken.right() + 1)
        over = {left: left + own.width() - taken.left(), right: taken.right() + 1 - right}
        desk.move(min(over, key=over.get), own.y())

    def copy_for_others(self):
        """The same for an AI outside the program: the sentence it needs is on the clipboard, if one can come in at all."""
        from ..local_mcp.mcp_common import read_settings
        if self._another_project() or not self._finish():
            return
        access = read_settings()
        if not access['enabled'] or not access['allow_edits']:
            self.tell(tr('别的 AI 现在进不来。先在设置的「外部 AI（MCP）」里打开，并允许它编辑工程，再按一次。'))
            return
        QApplication.clipboard().setText(tr(ASK_OTHERS))
        command = arc.hand_command(self.page.project)
        if command is not None:
            self._push(command)
        self.tell(tr('复制好了，贴给你的 AI 就行。它回了什么，这里会自己出来。'), good=True)

    # ---------------------------------------------------------------- the picture comes and goes
    def borrow(self):
        """The workbench's player into this window."""
        if self.loan.lent or not self.isVisible():
            return
        said = self.loan.take()
        self.stage.say(said)
        if not said:
            self.canvas = RingCanvas(self.page.video, *self._shape())
            self.canvas.pressed.connect(self._pressed_picture)
            self.canvas.clicked.connect(self._clicked_picture)
            self.canvas.drawn.connect(self._drew)
            self._shown_ms = -1
            self._tick()

    def _picture_left(self):
        """Also when the workbench took it by itself: a press on the empty place brings it here again."""
        self.held = False
        self.before.stop()
        self._stop_round()
        canvas, self.canvas = self.canvas, None
        if canvas is not None:
            canvas.retire()
        self.stage.say(tr('画面回工作台了，点一下拿过来'))

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        if event.spontaneous() and self.loan.lent:
            return
        if self.pictures is None:
            self.pictures = Pictures(self, self._pictures_changed)
            self.pictures.cache.set_playing(self._playing())
            self.strip.pictures = self.pictures
        self.page._review_desk = self
        self.window().installEventFilter(self)
        self.stage.say('')
        self._read_if_seen()
        self._clock.start()
        self._borrow.start(SETTLED_MS)
        self.setFocus()
        if self.box.writing:
            self.box.show()
            self._place_box()

    def hideEvent(self, event):  # noqa: N802 - Qt override
        """「镜头」, closing (Escape has no close event) and a minimized window: the workbench has its picture again."""
        self._borrow.stop()
        self._clock.stop()
        self.let_go()
        if self._playing() and self.loan.lent:
            self._pause()
        self.loan.give_back()
        self.box.hide()
        super().hideEvent(event)

    def retire(self):
        """The window is closed. It can be shown again."""
        self.keep_words()
        self._forget_note()
        self.let_go()
        if self.loan.lent:
            self._pause()
        self.loan.give_back()
        self.before.stop()
        if self.pictures is not None:
            self.pictures.close()
            self.pictures = self.strip.pictures = None
        if self.page.__dict__.get('_review_desk') is self:
            self.page._review_desk = None

    def refresh_theme_palette(self):
        if self.canvas is not None:
            self.canvas.renew()
        self.update()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if watched is self.edits:
            if kind == QEvent.Type.ShortcutOverride and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right):
                event.accept()                          # in the list the arrows go through the list
        elif watched is self.hold:
            if kind == QEvent.Type.Enter:
                self._ready_before()
            elif kind == QEvent.Type.MouseButtonRelease:
                self.let_go()                           # the button itself says nothing when that is somewhere else
        elif kind == QEvent.Type.Move:
            self._place_box()
        elif kind == QEvent.Type.WindowDeactivate:
            self.let_go()
        return False
