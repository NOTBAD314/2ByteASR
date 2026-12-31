"""「改了什么」 as a desk: watch the film, take back or lock what the AI did, draw round what is wrong and say it, and give all of
it to the AI at once. The picture is the workbench's own player, lent for as long as it is looked at."""
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.studio import review_desk_ui, review_parts, review_player
from twobyteasr.studio.ai_cut_ui import AiCutDialog
from twobyteasr.timeline import ai_review as ar
from twobyteasr.timeline import ai_review_commands as arc
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

from .studio_layers import studio
from .test_ai_cut_studio import CUES
from .test_ai_edit_list import close_windows, edit, layer, notes, sound
from .test_edit_ledger import change_clip
from .test_w2e_object_mask_and_tracking import await_gui as await_within


def await_gui(predicate, diagnostic):
    await_within(predicate, diagnostic, seconds=20)                 # one turn of the event loop can take seconds here under load


@pytest.fixture
def page(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch, cues=CUES) as page:
        def toggle():                                   # there is no mpv here: only the state of one
            page.video._paused = not page.video._paused
        monkeypatch.setattr(page, '_toggle_playback', toggle)
        page.video._paused = True
        yield page
        close_windows(page)


class Desk:
    """The window on 「改了什么」 with the picture in it, and what a person does there."""

    def __init__(self, page, *, picture=True):
        self.page = page
        self.dialog = AiCutDialog(page, page.project_path)
        self.dialog.resize(1240, 800)
        self.dialog.show()
        self.dialog.edits_tab.click()
        self.desk = self.dialog.desk
        if picture:
            self.desk.borrow()
        self.settle()

    def settle(self):
        for _ in range(3):
            QApplication.processEvents()

    def go(self, ms):
        self.desk._seek(ms)
        self.settle()

    def cards(self):
        return [card.what.text() for card in self.desk.now_pile.cards.values()]

    def card(self, what):
        return next(card for card in self.desk.now_pile.cards.values() if card.what.text() == what)

    def said(self):
        return [card.said.text() for card in self.desk.note_pile.cards.values()]

    def drag(self, *points):
        canvas = self.desk.canvas
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPointF(*points[0]).toPoint())
        for point in points[1:]:
            QTest.mouseMove(canvas, QPointF(*point).toPoint())
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPointF(*points[-1]).toPoint())
        self.settle()

    def ring(self, left=.25, top=.25, right=.5, bottom=.5):
        film = self.desk.canvas.picture_rect()
        x, y = (lambda share: film.left() + share * film.width()), (lambda share: film.top() + share * film.height())
        self.drag((x(left), y(top)), (x(right), y(top)), (x(right), y(bottom)), (x(left), y(bottom)), (x(left), y(top) + 6))

    def write(self, text):
        QTest.keyClicks(self.desk.box.edit, text) if text.isascii() else self.desk.box.edit.setPlainText(text)
        self.desk.box.keep.click()
        self.settle()


def table(page):
    return ar.read(page.project)


def cut(page):
    """The person takes 300 to 500 ms out of the film, which is one second long."""
    page.undo_stack.push(ripple_ranges_command(page.project, [(300, 500)]))


# ---------------------------------------------------------------- where the AI worked

def test_the_cards_follow_the_playhead_and_say_where_the_next_edit_is(page):
    edit(page, layer(200), '推近到 1.3 倍', '先给脸', 'camera')
    edit(page, sound(700), '重击一声', about='sound:hit')
    desk = Desk(page)
    desk.go(300)
    assert desk.cards() == ['推近到 1.3 倍'] and desk.card('推近到 1.3 倍').why.text() == '先给脸'
    desk.go(850)
    assert desk.cards() == ['重击一声', '推近到 1.3 倍']           # what began last is on top
    desk.go(20)
    assert desk.cards() == [] and '下一处在 0:00' in desk.desk.go_next.text() and desk.desk.nothing.isVisible()
    desk.desk.go_next.click()
    assert '推近到 1.3 倍' in desk.cards()


def test_a_push_in_that_stays_keeps_its_card_for_as_long(page, monkeypatch):
    edit(page, layer(200, 100), '推近到 1.9 倍', about='camera')
    edit(page, layer(1900, 100), '后面', about='effect')               # the film is that long
    identity, asked = next(row['id'] for row in ar.el.rows(page.project) if row['about'] == 'camera'), []
    monkeypatch.setattr(ar, 'lasting', lambda *_given: asked.append(1) or {identity: (200, 1500)})
    desk = Desk(page)
    for ms, cards in ((1400, ['推近到 1.9 倍']), (1600, [])):
        desk.go(ms)
        assert desk.cards() == cards
    assert len(asked) == 1                                          # it copies the film: once per change, not per tick


def test_a_card_that_is_cut_runs_out_into_its_panel(page):
    for number in range(6):
        edit(page, layer(200, 600), f'第 {number} 处', '为什么要这样')
    desk = Desk(page)
    desk.go(300)
    pile = desk.desk.now_pile
    bar, cards = pile.verticalScrollBar(), list(pile.cards.values())
    ends = [card.y() + card.height() for card in cards]
    assert len(cards) == 6 and bar.maximum() > 0 and not pile.over.isVisible()
    assert pile.under.isVisible() != (pile.viewport().height() in ends)          # a whole card at the edge, or the fade
    bar.setValue(cards[1].y() + 20)
    assert pile.over.isVisible()
    bar.setValue(bar.maximum())
    assert not pile.under.isVisible()                               # the last one is there to its end
    assert pile.whole_to(ends[1] + 10) == ends[1] and pile.whole_to(ends[1] + 100) == ends[1] + 100


def test_a_tall_window_gives_its_room_to_the_film(page):
    desk = Desk(page)
    desk.dialog.resize(1240, 660)
    desk.settle()
    least = desk.desk.strip.height()
    desk.dialog.resize(1240, 800)
    desk.settle()
    desk = desk.desk
    assert desk.strip.height() > least and desk.height() - desk.pins.geometry().bottom() <= review_parts.px(24)
    assert abs(desk.stage.width() * 9 - desk.stage.height() * 16) <= 16


def test_an_empty_project_says_what_will_stand_here(page):
    desk = Desk(page).desk
    assert '还没有' in desk.nothing.text() and not desk.go_next.isVisible() and not desk.show_all.isVisible()
    assert '圈一块' in desk.empty.text() and not desk.hand.isEnabled()


def test_the_keys_play_and_go_from_edit_to_edit(page, monkeypatch):
    for start, what in ((100, '一'), (900, '二'), (1700, '三')):
        edit(page, layer(start, 100), what)
    frames = []
    monkeypatch.setattr(page, '_frame_step', frames.append)
    window = Desk(page)
    window.go(0)
    for key, at in ((Qt.Key.Key_Down, 140), (Qt.Key.Key_Down, 940), (Qt.Key.Key_Up, 140)):
        QTest.keyClick(window.desk, key)
        assert page.timeline.playhead_ms == at
    QTest.keyClick(window.desk, Qt.Key.Key_Space)
    assert not page.video._paused and window.desk.go.accessibleName() == '暂停'
    QTest.keyClick(window.desk, Qt.Key.Key_Space)
    assert page.video._paused
    QTest.keyClick(window.desk, Qt.Key.Key_Left)
    QTest.keyClick(window.desk, Qt.Key.Key_Right)
    assert frames == [True, False]


def test_space_presses_the_button_the_tab_key_went_to(page):
    window = Desk(page)
    window.dialog.activateWindow()
    window.desk.circle.setFocus(Qt.FocusReason.TabFocusReason)
    if QApplication.focusWidget() is not window.desk.circle:
        pytest.skip('no keyboard focus on this platform')
    QTest.keyClick(window.desk.circle, Qt.Key.Key_Space)
    assert page.video._paused and window.desk.box.writing


def test_withdraw_and_lock_are_one_step_each(page):
    made = edit(page, layer(200), '放一张图')
    window = Desk(page)
    window.go(300)
    window.card('放一张图').keep.click()
    window.settle()
    assert ar.locked(page.project) == {made['id']} and window.card('放一张图').keep.text() == '解锁'
    page.undo_stack.undo()
    window.settle()
    assert not ar.locked(page.project) and window.card('放一张图').keep.text() == '锁住'
    window.card('放一张图').back.click()
    window.settle()
    card = window.card('放一张图')
    assert not card.back.isVisible() and card.note.text() == '已撤掉' and window.desk.pins.places[0]['past']
    page.undo_stack.undo()
    window.settle()
    assert window.card('放一张图').back.isVisible()


def test_what_the_person_changed_since_is_asked_about_first(page):
    before = {clip.id for track in page.project.video_tracks for clip in track.clips}
    edit(page, layer(200), '放一张图')
    clip_id, = {clip.id for track in page.project.video_tracks for clip in track.clips} - before
    change_clip(page.project, page.undo_stack, clip_id, lambda clip: setattr(clip.transform, 'scale_x', .5))
    window = Desk(page)
    window.go(300)
    card = window.card('放一张图')
    assert '你改过' in card.note.text()
    card.back.click()
    window.settle()
    assert card.back.text() == '连我改的一起撤' and not card.keep.isVisible() and '你后来' in card.note.text()
    window.desk._hush()                                             # nobody pressed again
    assert card.back.text() == '撤掉'
    card.back.click()
    card.back.click()
    window.settle()
    assert window.card('放一张图').note.text() == '已撤掉'


def test_the_full_list_stays_one_press_away(page):
    for start, what in ((100, '一'), (900, '二')):
        edit(page, layer(start), what)
    window = Desk(page)
    assert window.desk.show_all.text() == '全部 2 处' and not window.dialog.edits.isVisible()
    wide = window.desk.stage.width()
    window.go(950)
    window.desk.show_all.click()
    window.settle()
    assert window.dialog.edits.current()['what'] == '二'              # it opens where the film is
    assert window.dialog.edits.isVisible() and window.dialog.edits.model().rowCount() == 2
    assert not window.desk.now_frame.isVisible() and window.desk.stage.width() <= wide
    window.desk.show_less.click()
    window.settle()
    assert window.desk.now_frame.isVisible() and not window.dialog.edits.isVisible()


# ---------------------------------------------------------------- pins and the strip

def test_pins_that_would_touch_become_one_that_counts():
    assert review_parts.merged([(10, 'a'), (30, 'b'), (44, 'c'), (90, 'd')], 35) == [(10, ['a', 'b', 'c']), (90, ['d'])]
    places = review_parts.merged([(n * 1.5, n) for n in range(600)], 35)
    assert sum(len(there) for _x, there in places) == 600
    assert all(after[0] - before[0] >= 35 for before, after in zip(places, places[1:]))


def test_a_merged_pin_goes_through_its_edits_and_a_note_makes_it_yellow(page):
    first = edit(page, layer(500, 60), '一')['id']
    second = edit(page, layer(520, 60), '二')['id']
    window = Desk(page)
    pins = window.desk.pins
    assert [[place['id'] for place in there] for _x, there in pins.shown] == [[first, second]]
    window.go(0)
    seen = []
    for _ in range(3):
        pins.picked.emit([first, second])
        seen.append(page.timeline.playhead_ms)
    assert seen[0] == seen[2] != seen[1]
    page.undo_stack.push(arc.note_command(page.project, 530, '太快'))
    window.settle()
    assert [place['asked'] for place in pins.places] == [False, True]
    page.undo_stack.push(arc.note_command(page.project, 3000, '声音太小'))        # where the AI did nothing
    window.settle()
    assert [place['sign'] for place in pins.places][-1] == review_parts.SAID


def test_dragging_in_the_strip_looks_there(page):
    window = Desk(page)
    strip = window.desk.strip
    QTest.mousePress(strip, Qt.MouseButton.LeftButton, pos=strip.rect().center())
    middle = page.timeline.playhead_ms
    assert abs(middle - window.desk.reel.length / 2) < 30
    QTest.mouseMove(strip, strip.rect().center() * 1.5)
    assert strip.at_ms > middle                                     # the playhead follows the mouse at once, the film a little later
    QTest.mouseRelease(strip, Qt.MouseButton.LeftButton, pos=strip.rect().center() * 1.5)
    assert abs(page.timeline.playhead_ms - window.desk.reel.length * .75) < 30 and not strip.dragging


def test_the_strip_knows_the_film_after_cuts():
    clips = [SimpleNamespace(timeline_in_ms=0, timeline_out_ms=2000, asset_id='a', source_in_ms=5000, source_out_ms=9000, playback_rate=2.),
             SimpleNamespace(timeline_in_ms=3000, timeline_out_ms=4000, asset_id='b', source_in_ms=0, source_out_ms=1000, playback_rate=1.)]
    reel = review_parts.Reel(None)
    reel.clips = [(c.timeline_in_ms, c.timeline_out_ms, c.asset_id, c.source_in_ms, c.playback_rate, c.source_out_ms) for c in clips]
    reel.starts = [clip[0] for clip in reel.clips]
    assert reel.at(1500) == ('a', 8000) and reel.at(2500) is None and reel.at(3900) == ('b', 0) and reel.at(4000) is None


# ---------------------------------------------------------------- saying what is wrong

def test_a_ring_is_kept_as_shares_of_the_film_without_the_black_bars(page):
    window = Desk(page)
    canvas = window.desk.canvas
    canvas.aspect = 9 / 16                                          # an upright film in a wide place
    film = canvas.picture_rect()
    assert film.left() > 100 and abs(film.width() / film.height() - 9 / 16) < .01
    assert canvas.share(film.center()) == pytest.approx([.5, .5], abs=.01)
    assert canvas.share(QPointF(0, 0)) == [0, 0]                    # beside the film: its nearest place
    window.ring()
    left, top, wide, high = ar.box(window.desk.ring)
    assert (left, top, wide, high) == pytest.approx((.25, .25, .25, .25), abs=.02)


def test_a_click_only_stops_and_plays_and_a_line_asks_for_words(page):
    window = Desk(page)
    middle = window.desk.canvas.rect().center()
    QTest.mouseClick(window.desk.canvas, Qt.MouseButton.LeftButton, pos=middle)
    assert not page.video._paused
    QTest.mousePress(window.desk.canvas, Qt.MouseButton.LeftButton, pos=middle)
    assert page.video._paused                                       # at once, before it is known what it becomes
    QTest.mouseRelease(window.desk.canvas, Qt.MouseButton.LeftButton, pos=middle)
    assert page.video._paused and not window.desk.box.writing
    page._toggle_playback()
    window.ring()
    assert page.video._paused and window.desk.box.isVisible() and window.desk.canvas.ring


def test_a_note_is_written_down_and_the_film_goes_on(page):
    edit(page, layer(500, 400), '圈出来', about='mark')
    window = Desk(page)
    window.go(600)
    page._toggle_playback()
    window.ring()
    window.write('圈画快一点')
    note, = table(page)['notes']
    assert note['text'] == '圈画快一点' and note['at_ms'] == 600 and note['ring'] and note['state'] == 'open'
    assert not page.video._paused and not window.desk.box.isVisible() and window.desk.box.text() == ''
    assert window.said() == ['圈画快一点'] and window.desk.hand.text() == '把 1 处一次交给 AI' and window.desk.pins.places[0]['asked']
    page.undo_stack.undo()
    window.settle()
    assert window.said() == [] and not window.desk.hand.isEnabled()


def test_a_sound_needs_no_ring(page):
    window = Desk(page)
    window.go(900)
    window.desk.circle.click()
    assert window.desk.box.isVisible() and not window.desk.ring
    window.desk.box.edit.setPlainText('这里音乐太吵')
    QTest.keyClick(window.desk.box.edit, Qt.Key.Key_Return)
    note, = table(page)['notes']
    assert note['ring'] == [] and note['at_ms'] == 900 and page.video._paused       # it stood still before, so it still does


def test_words_first_and_the_ring_afterwards(page):
    window = Desk(page)
    window.desk.circle.click()
    window.desk.box.edit.setPlainText('这个字太小')
    window.ring()
    assert window.desk.box.text() == '这个字太小' and window.desk.ring
    window.desk.box.keep.click()
    assert table(page)['notes'][0]['ring']


def test_nothing_typed_is_lost(page):
    window = Desk(page)
    window.go(500)
    window.ring()
    window.desk.box.edit.setPlainText('这里要改')
    window.desk.play_or_pause()                                     # it plays on behind the box
    window.desk.play_or_pause()
    edit(page, layer(1500), 'AI 又改了一处')
    window.settle()
    assert window.desk.box.isVisible() and window.desk.box.text() == '这里要改'
    window.dialog.shots_tab.click()
    assert not window.desk.box.isVisible()
    window.dialog.edits_tab.click()
    assert window.desk.box.isVisible() and window.desk.box.text() == '这里要改'
    window.desk.box.cancel.click()
    assert not window.desk.box.isVisible() and not table(page)['notes']
    window.desk.circle.click()                                      # still there, chosen: typing replaces it
    assert window.desk.box.text() == '这里要改' and window.desk.box.edit.textCursor().hasSelection()
    window.dialog.close()
    assert [note['text'] for note in table(page)['notes']] == ['这里要改']


def test_a_ring_somewhere_else_is_a_new_note_and_leaves_the_open_one_alone(page):
    edit(page, layer(3000), '后面')                                 # the film is that long
    for at, text in ((300, '太暗'), (900, '太快')):
        page.undo_stack.push(arc.note_command(page.project, at, text, [[.1, .1], [.3, .1], [.3, .3], [.1, .3]]))
    window = Desk(page)
    window.desk.follow('n1')
    window.go(2500)
    window.ring()
    assert window.desk.box.text() == '' and not window.desk.note_id
    window.write('字太小')
    assert [(note['id'], note['at_ms'], note['text']) for note in ar.notes(page.project)] == [
        ('n1', 300, '太暗'), ('n2', 900, '太快'), ('n3', 2500, '字太小')]
    window.desk.follow('n1')                                        # changed words are stored before the new one begins
    window.desk.box.edit.setPlainText('太暗了，亮一点')
    window.go(1700)
    window.ring()
    window.write('这里也是')
    assert [note['text'] for note in ar.notes(page.project)] == ['太暗了，亮一点', '太快', '这里也是', '字太小']
    window.desk.follow('n2')
    window.ring()                                                   # at its own moment it gets the new line
    window.desk.box.keep.click()
    assert len(table(page)['notes']) == 4 and ar.box(table(page)['notes'][1]['ring'])[0] == pytest.approx(.25, abs=.02)


def test_a_sentence_about_another_place_is_kept_when_the_next_one_begins(page):
    edit(page, layer(3000), '后面')
    window = Desk(page)
    window.go(300)
    window.ring()
    window.desk.box.edit.setPlainText('太暗')
    window.go(2500)
    window.ring()
    assert [(note['at_ms'], note['text']) for note in table(page)['notes']] == [(300, '太暗')]
    assert window.desk.box.writing and window.desk.box.text() == '' and window.desk.note_at == 2500


def test_the_note_stays_with_what_it_is_about_when_the_film_is_cut_under_the_box(page):
    window = Desk(page)
    window.go(800)
    window.ring()
    window.desk.box.edit.setPlainText('太暗')
    cut(page)
    window.settle()
    assert window.desk.note_at == 600
    window.desk.box.keep.click()
    note, = ar.notes(page.project)
    assert note['at_ms'] == 600
    page.undo_stack.undo()
    page.undo_stack.undo()
    window.settle()
    window.go(400)
    window.ring()
    window.desk.box.edit.setPlainText('这段多余')
    cut(page)
    window.settle()
    window.desk.box.keep.click()                                    # it is gone: said, and nothing is lost
    assert '剪掉了' in window.desk.hint.text() and window.desk.box.text() == '这段多余' and not table(page)['notes']
    window.desk.box.keep.click()
    assert [note['text'] for note in table(page)['notes']] == ['这段多余']


def test_looking_through_the_notes_writes_nothing(page):
    for at, text in ((300, '太暗'), (900, '太快'), (600, '太吵')):
        page.undo_stack.push(arc.note_command(page.project, at, text))
    page.undo_stack.undo()
    window, steps = Desk(page), page.undo_stack.count()
    for identity in ('n1', 'n2', 'n1'):
        window.desk.follow(identity)
        window.settle()
    window.desk.box.keep.click()
    window.desk.follow('n2')
    window.dialog.close()
    assert page.undo_stack.count() == steps and page.undo_stack.canRedo()


def test_the_open_note_keeps_what_was_typed_when_its_card_is_pressed_again(page):
    page.undo_stack.push(arc.note_command(page.project, 300, '太暗'))
    window = Desk(page)
    window.desk.follow('n1')
    window.desk.box.edit.setPlainText('太暗了，亮一点')
    window.go(900)
    window.desk.follow('n1')
    assert window.desk.box.text() == '太暗了，亮一点' and page.timeline.playhead_ms == 300
    window.desk.box.keep.click()
    assert [note['text'] for note in table(page)['notes']] == ['太暗了，亮一点']


def test_an_answer_that_comes_while_its_note_is_open_is_not_lost(page):
    for text in ('太快', '太吵'):
        page.undo_stack.push(arc.note_command(page.project, 300, text))
    window = Desk(page)
    window.desk.follow('n1')
    page.undo_stack.push(arc.answer_command(page.project, [{'id': 'n1', 'done': True, 'say': '慢了一半'}]))
    window.settle()
    assert not window.desk.box.writing
    window.dialog.close()
    assert table(page)['notes'][0]['state'] == 'done' and table(page)['notes'][0]['answer'] == '慢了一半'
    window = Desk(page)
    window.desk.follow('n2')
    window.desk.box.edit.setPlainText('太吵了，小一点')
    page.undo_stack.push(arc.drop_command(page.project, ['n2']))    # undone in the workbench
    window.settle()
    assert window.desk.box.writing
    window.desk.box.keep.click()                                    # the words are a new note
    assert [note['text'] for note in table(page)['notes']] == ['太快', '太吵了，小一点']


def test_what_the_ai_did_not_follow_can_be_said_again(page):
    page.undo_stack.push(arc.note_command(page.project, 300, '再快一点', [[.1, .1], [.3, .1], [.3, .3], [.1, .3]]))
    page.undo_stack.push(arc.answer_command(page.project, [{'id': 'n1', 'done': False, 'say': '再快就看不清了'}]))
    window = Desk(page)
    assert window.desk.hand.text() == 'AI 都回了' and not window.desk.hand.isEnabled() and window.desk.hand.kind == 'up'
    window.desk.follow('n1')
    assert window.desk.box.text() == '再快一点' and window.desk.canvas.ring
    window.desk.box.cancel.click()
    assert table(page)['notes'][0]['state'] == 'left'
    window.desk.follow('n1')
    window.desk.box.keep.click()
    window.settle()
    assert table(page)['notes'][0]['state'] == 'open' and window.desk.hand.isEnabled() and window.desk.hand.kind == 'main'


def test_words_still_in_the_input_method_are_taken(page):
    from PySide6.QtGui import QInputMethodEvent
    window = Desk(page)
    for text, leave in (('这里太暗', window.desk.box.keep.click), ('这里太吵', window.dialog.close)):
        window.desk.circle.click()
        QApplication.sendEvent(window.desk.box.edit, QInputMethodEvent(text, []))
        assert window.desk.box.text() == ''
        leave()
    assert [note['text'] for note in table(page)['notes']] == ['这里太暗', '这里太吵']


def test_a_sentence_that_is_too_long_is_said_and_stays(page):
    window = Desk(page)
    window.desk.circle.click()
    window.desk.box.edit.setPlainText('长' * 512)
    window.desk.box.keep.click()
    assert '512' in window.desk.hint.text() and len(window.desk.box.text()) == 512 and not table(page)['notes']
    window.dialog.close()                                           # closing keeps what fits
    assert len(table(page)['notes'][0]['text']) == ar.MOST_TEXT


def test_a_click_stops_the_film_also_while_the_box_is_open(page):
    window = Desk(page)
    middle = window.desk.canvas.rect().center()
    window.desk.circle.click()
    for paused in (False, True, False, True):
        QTest.mouseClick(window.desk.canvas, Qt.MouseButton.LeftButton, pos=middle)
        assert page.video._paused is paused and window.desk.box.writing


def test_leaving_the_project_writes_the_sentence_down_first(page):
    window = Desk(page)
    window.desk.circle.click()
    window.desk.box.edit.setPlainText('写到一半')
    asked = []
    page.project_controller.dirty_guard.confirm('关闭', choice_provider=lambda _what: asked.append(len(table(page)['notes'])) or 'cancel')
    assert asked == [1]


def test_escape_puts_the_box_away_before_the_window(page):
    window = Desk(page)
    window.ring()
    QTest.keyClick(window.desk, Qt.Key.Key_Escape)
    assert not window.desk.box.isVisible() and window.dialog.isVisible()
    QTest.keyClick(window.desk, Qt.Key.Key_Escape)
    assert not window.dialog.isVisible()


def test_a_note_is_followed_said_again_and_dropped(page):
    page.undo_stack.push(arc.note_command(page.project, 700, '太暗', [[.1, .1], [.3, .1], [.3, .3], [.1, .3]]))
    window = Desk(page)
    window.desk.box.edit.setPlainText('没写完的')                    # put away with 「取消」 before
    window.desk.follow('n1')
    window.settle()
    assert page.timeline.playhead_ms == 700 and window.desk.canvas.ring and window.desk.box.text() == '太暗'
    window.desk.box.edit.setPlainText('太暗了，亮一点')
    window.desk.box.keep.click()
    window.settle()
    assert window.said() == ['太暗了，亮一点'] and len(table(page)['notes']) == 1 and window.desk.box.text() == '没写完的'
    window.desk.note_pile.cards['n1'].cross.click()
    window.settle()
    assert window.said() == [] and not table(page)['notes']


def test_answers_show_up_by_themselves(page):
    made = edit(page, layer(200), '放一张图')
    for text in ('太快', '换一首'):
        page.undo_stack.push(arc.note_command(page.project, 300, text))
    window = Desk(page)
    page.undo_stack.push(arc.hand_command(page.project))
    window.settle()
    assert window.desk.hand.text() == '还有 2 处没回，让兔白改' and window.desk.hand.kind == 'up' and '等它改' in window.desk.note_pile.cards['n1'].answer.text()
    page.undo_stack.push(arc.answer_command(page.project, [{'id': 'n1', 'done': True, 'say': '慢了一半', 'edits': [made['id']]},
                                                           {'id': 'n2', 'done': False, 'say': '没有别的授权音乐'}]))
    window.settle()
    answers = [card.answer.text() for card in window.desk.note_pile.cards.values()]
    assert answers == ['改好了：慢了一半', '没改：没有别的授权音乐（点这里再说一次）']
    assert not window.desk.hand.isEnabled() and window.desk.hand.text() == 'AI 都回了'


# ---------------------------------------------------------------- to the AI

class Chat:
    def __init__(self, page, busy=False, typed='', attached=(), quote=''):
        self.page, self.busy, self.asked = page, busy, []
        self.input, self._attachments, self._quote = SimpleNamespace(text=lambda: typed), attached, quote

    def window(self):
        return self.page.window()

    def ask_now(self, question):
        self.asked.append((question, [note['state'] for note in table(self.page)['notes']]))


@pytest.fixture
def bunny(page, monkeypatch):
    from twobyteasr.app import bunny_chat
    from twobyteasr.studio import studio_bunny_entry
    state = SimpleNamespace(ready=True, chat=Chat(page), opened=0)

    def open_chat(_page):
        state.opened += 1
        return state.chat
    monkeypatch.setattr(studio_bunny_entry, 'main_window', lambda _page: page.window())
    monkeypatch.setattr(studio_bunny_entry, 'open_from_studio', open_chat)
    monkeypatch.setattr(bunny_chat, 'runtime_settings', lambda _window: {})
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda _settings: (state.ready, 'x'))
    page.undo_stack.push(arc.note_command(page.project, 300, '太快'))
    return state


def test_handing_over_marks_the_notes_and_asks_her_once(page, bunny):
    window = Desk(page)
    window.desk.hand.click()
    assert not window.desk.hand.isEnabled() and not bunny.chat.asked
    await_gui(lambda: bunny.chat.asked, lambda: 'not asked')
    assert bunny.chat.asked == [('照我在「AI 剪辑」里留的意见改，改完逐条回我。', ['handed'])]
    window.settle()
    assert window.desk.hand.text() == '还有 1 处没回，让兔白改' and window.desk.hand.isEnabled()


@pytest.mark.parametrize('change, words', ((dict(ready=False), '还没有设置文字 AI'), (dict(busy=True), '正在忙'),
                                           (dict(typed='你好'), '写到一半'), (dict(attached=('图1',)), '图片'), (dict(quote='第三句'), '引用')))
def test_when_she_cannot_do_it_nothing_is_marked(page, bunny, change, words):
    bunny.ready = change.pop('ready', True)
    bunny.chat = Chat(page, **change)
    window = Desk(page)
    window.desk.hand.click()
    QTest.qWait(320)
    assert words in window.desk.told.text() and window.desk.told.isVisible() and not bunny.chat.asked
    assert table(page)['notes'][0]['state'] == 'open' and window.desk.hand.isEnabled()
    assert bunny.opened == (0 if words.startswith('还没有') else 1)


def test_the_sentence_for_another_ai_is_copied(page, bunny, monkeypatch):
    from twobyteasr.local_mcp import mcp_common
    access = dict(mcp_common.DEFAULTS, enabled=True, allow_edits=False)
    monkeypatch.setattr(mcp_common, 'read_settings', lambda: access)
    copied = []
    window = Desk(page)
    clipboard = SimpleNamespace(setText=copied.append)
    original = review_desk_ui.QApplication
    review_desk_ui.QApplication = SimpleNamespace(clipboard=lambda: clipboard, focusWidget=original.focusWidget)
    try:
        window.desk.copy.click()                                    # nobody could come in: nothing is marked
        assert not copied and '允许它编辑' in window.desk.told.text() and window.desk.told.ink == 'alarm'
        assert table(page)['notes'][0]['state'] == 'open'
        access['allow_edits'] = True
        window.desk.copy.click()
    finally:
        review_desk_ui.QApplication = original
    window.settle()
    assert 'list_notes' in copied[0] and 'answer_notes' in copied[0] and table(page)['notes'][0]['state'] == 'handed'
    assert '复制好了' in window.desk.told.text() and window.desk.told.ink == 'soft' and not bunny.opened
    page.undo_stack.push(arc.answer_command(page.project, [{'id': 'n1', 'done': True, 'say': '慢了'}]))
    window.settle()
    assert not window.desk.told.text()                              # no longer true


# ---------------------------------------------------------------- the picture

def at_home(page):
    return page.video.parentWidget() is page.video_overlay_host and page.__dict__.get('_picture_loan') is None


@pytest.mark.parametrize('leave', ('shots', 'close', 'escape', 'hide', 'export', 'home', 'page'))
def test_the_picture_goes_back_however_the_desk_is_left(page, monkeypatch, leave):
    window = Desk(page)
    handles = page.video_compositor._interaction_enabled
    assert page.video.parentWidget() is window.desk.stage and not handles and page.position_overlay.lent
    page.position_overlay.show()
    assert page.position_overlay.isHidden()
    signs = [label for label in page.video_overlay_host.findChildren(review_player.QLabel) if label.objectName() == 'pictureElsewhere']
    assert signs and signs[0].isVisible() and 'AI 剪辑' in signs[0].text()
    {'shots': lambda: window.dialog.shots_tab.click(), 'close': window.dialog.close,
     'escape': lambda: QTest.keyClick(window.desk, Qt.Key.Key_Escape), 'hide': window.dialog.hide,
     'export': lambda: page._open_render_dialog(skip_preflight=True), 'home': page._close_export_workspace,
     'page': page.begin_close_page}[leave]()
    if leave == 'export':
        assert page.export_workspace is not None and page.video.parentWidget() is not window.desk.stage
        assert page._export_interaction_before
        page._close_export_workspace()
    assert at_home(page) and not page.position_overlay.lent
    if leave != 'page':
        assert page.video_compositor._interaction_enabled
    window.desk.loan.give_back()                                    # twice does nothing
    review_player.bring_home(page)
    assert window.desk.canvas is None and not signs[0].isVisible()


@pytest.mark.parametrize('leave', ('close', 'escape', 'shots', 'done'))
def test_the_film_does_not_play_on_in_the_workbench(page, leave):
    window = Desk(page)
    page._toggle_playback()
    {'close': window.dialog.close, 'escape': lambda: QTest.keyClick(window.desk, Qt.Key.Key_Escape),
     'shots': lambda: window.dialog.shots_tab.click(), 'done': lambda: window.dialog.done(0)}[leave]()
    assert page.video._paused and at_home(page)


def test_a_film_that_waits_for_its_sound_plays(page):
    window = Desk(page)
    page.video._seek_hold_active = True                             # paused for a moment, and it goes on by itself
    try:
        assert window.desk._playing()
        window.desk._tick()
        assert window.desk.go.accessibleName() == '暂停'
    finally:
        page.video._seek_hold_active = False


def test_the_picture_goes_home_when_another_page_of_the_program_opens(page):
    window = Desk(page)
    page._toggle_playback()
    page.hide()
    window.desk._tick()
    assert at_home(page) and page.video._paused and '先回到工作台' in window.desk.stage.said
    page.show()
    window.settle()
    QTest.mouseClick(window.desk.stage, Qt.MouseButton.LeftButton)
    assert window.desk.loan.lent


def test_no_editor_of_the_workbench_lies_on_the_lent_picture(page):
    """A press on it is a ring: a mosaic, a mask or a guide line must not move under it."""
    boxes, rulers = page._redaction.canvas, page.canvas_guides
    masks = page.video.object_masks
    rulers.set_requested(True, remember=False)
    masks.open(True)
    masks.target = masks.target or (page.project.video_tracks[0], page.project.video_tracks[0].clips[0])
    masks.paint_layers()
    boxes.set_items([('b1', boxes.rect().toRectF().adjusted(20, 20, -20, -20), True)], False)
    assert not boxes.isHidden() and not masks.canvas.isHidden()
    window = Desk(page)
    try:
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        boxes.set_items([('b1', boxes.rect().toRectF().adjusted(30, 30, -20, -20), True)], True)
        rulers._sync_geometry()
        masks.paint_layers()
        assert boxes.isHidden() and rulers.isHidden()
        assert masks.canvas.isHidden()
        window.ring()
        assert window.desk.box.writing and window.desk.ring
        window.desk.box.cancel.click()
    finally:
        window.dialog.close()
    assert not boxes.lent and not rulers.lent
    masks.paint_layers()
    assert not masks.canvas.isHidden()


def test_the_picture_comes_after_the_window_has_settled_and_again_with_a_press(page):
    window = Desk(page, picture=False)
    assert at_home(page)
    await_gui(lambda: window.desk.loan.lent, lambda: 'the picture did not come')
    page._close_export_workspace()                                  # the workbench needed it
    assert at_home(page) and '点一下' in window.desk.stage.said
    QTest.mouseClick(window.desk.stage, Qt.MouseButton.LeftButton)
    assert window.desk.loan.lent and window.desk.canvas is not None and not window.desk.stage.said


def test_without_a_picture_the_desk_says_so_and_works(page, monkeypatch):
    edit(page, layer(200), '放一张图')
    window = Desk(page, picture=False)
    monkeypatch.setattr(window.desk.loan, 'refusal', lambda: '导出页正在用这个画面')
    window.desk.borrow()
    assert window.desk.stage.said == '导出页正在用这个画面' and at_home(page)
    window.go(300)
    window.card('放一张图').back.click()
    window.settle()
    assert window.card('放一张图').note.text() == '已撤掉'
    window.desk.hold_before()
    assert '看不了改前' in window.desk.hint.text()


def test_the_window_goes_with_its_project(page, tmp_path, monkeypatch):
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    asked = []
    monkeypatch.setattr(ProjectDirtyGuard, '_prompt',
                        lambda guard, _action: asked.append(len(table(guard.page)['notes'])) or DirtyGuardChoice.DISCARD)
    other = tmp_path/'other.2byteproj'
    other.write_bytes(page.project_path.read_bytes())
    window, ready = Desk(page), []
    window.desk.circle.click()
    window.desk.box.edit.setPlainText('写到一半')
    page.open_project(other, on_ready=lambda: ready.append(True))
    await_gui(lambda: ready and not window.dialog.isVisible(), lambda: (ready, page._project_view_state))
    assert asked == [1]                                             # the sentence belongs to what is asked about
    assert at_home(page) and window.desk.canvas is None and not window.desk.box.isVisible()


def test_another_project_behind_the_window_is_read_first(page):
    """Its edits and notes have the same numbers."""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import load_project
    from .test_edit_ledger import write
    edit(page, layer(200), '放一张图')
    window = Desk(page)
    window.go(300)
    other = load_project(page.project_path)
    page.session.project = other
    write(other, QUndoStack(), layer(200), '别的工程的图')
    window.card('放一张图').back.click()
    window.settle()
    assert window.cards() == ['别的工程的图'] and window.card('别的工程的图').back.isVisible()


# ---------------------------------------------------------------- before the edit, and again and again

@pytest.fixture
def drawn(monkeypatch):
    """``timeline_stills.stills`` without FFmpeg: which clips the film had is all that is asked."""
    from twobyteasr.exports import timeline_stills
    calls = []

    def stills(project, times, *, width, captions, cancelled):
        calls.append((times[0], sum(len(track.clips) for track in project.video_tracks), captions))
        image = QImage(width, round(width * 9 / 16), QImage.Format.Format_RGB32)
        image.fill(QColor('#123456'))
        return [timeline_stills.Still(times[0], image, False, {})]
    monkeypatch.setattr(timeline_stills, 'stills', stills)
    return calls


def test_the_picture_from_before_is_drawn_when_the_pointer_comes_to_the_button(page, drawn):
    edit(page, layer(200), '放一张图')
    clips = sum(len(track.clips) for track in page.project.video_tracks)
    window = Desk(page)
    window.go(300)
    QTest.qWait(300)
    assert not drawn and not window.desk.before.drawing             # a stop alone costs nothing: it held up the window
    QApplication.sendEvent(window.desk.hold, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    await_gui(lambda: window.desk.before.image is not None, lambda: window.desk.before.why)
    assert drawn == [(300, clips - 1, True)] and sum(len(track.clips) for track in page.project.video_tracks) == clips
    QTest.mousePress(window.desk.hold, Qt.MouseButton.LeftButton)
    assert window.desk.canvas.before is window.desk.before.image and window.desk.canvas.tag == '改之前'
    QTest.mouseRelease(window.desk.hold, Qt.MouseButton.LeftButton)
    assert window.desk.canvas.before is None and window.desk.canvas.tag == ''


def test_one_picture_from_before_is_drawn_at_a_time_and_only_the_last_one_asked_for(page, monkeypatch):
    import threading
    from twobyteasr.exports import timeline_stills
    going, at_once, seen = threading.Event(), [0, 0], []

    def stills(_project, times, *, width, captions, cancelled):
        at_once[0] += 1
        at_once[1] = max(at_once)
        going.wait(10)
        at_once[0] -= 1
        seen.append(times[0])
        image = QImage(width, 90, QImage.Format.Format_RGB32)
        image.fill(QColor('#123456'))
        return [timeline_stills.Still(times[0], image, False, {})]
    monkeypatch.setattr(timeline_stills, 'stills', stills)
    edit(page, layer(200), '放一张图')
    window = Desk(page)
    try:
        for ms in (300, 340, 380):
            window.go(ms)
            window.desk._ready_before()
            await_gui(lambda: at_once[0] == 1, lambda: at_once)
    finally:
        going.set()
    await_gui(lambda: window.desk.before.image is not None, lambda: window.desk.before.why)
    assert at_once[1] == 1 and seen == [300, 380]
    page._toggle_playback()
    window.desk._tick()
    assert window.desk.before.image is None                         # the film plays: it is over with the still


def test_the_picture_from_before_goes_when_the_film_moves_on(page, drawn):
    edit(page, layer(200, 300), '放一张图')
    edit(page, layer(4000), '后面')
    window = Desk(page)
    window.go(300)
    window.desk.hold.pressed.emit()
    await_gui(lambda: window.desk.canvas.before is not None, lambda: window.desk.canvas.tag)
    page.timeline.set_playhead(3000)                                # moved in the workbench
    window.desk._tick()
    assert window.desk.canvas.before is None and 'AI 没有改' in window.desk.canvas.tag
    QTest.keyClick(window.desk, Qt.Key.Key_Right)                   # one picture further is the film again
    assert not window.desk.held and not window.desk.canvas.tag


def test_before_pressed_while_it_plays_stops_waits_and_goes_on(page, drawn):
    edit(page, layer(200), '放一张图')
    window = Desk(page)
    window.go(300)
    page._toggle_playback()
    window.settle()
    window.desk.before.stop()
    window.desk.hold.pressed.emit()
    assert page.video._paused and '正在画' in window.desk.canvas.tag
    await_gui(lambda: window.desk.canvas.before is not None, lambda: window.desk.canvas.tag)
    QApplication.sendEvent(window.dialog, QEvent(QEvent.Type.WindowDeactivate))       # another window, the button still down
    assert window.desk.canvas.before is None and not page.video._paused


def test_it_says_when_there_is_nothing_to_show_from_before(page, drawn):
    notes(page, 1, first=30)                                        # a cut: only Ctrl+Z takes it back
    window = Desk(page)
    window.go(400)
    window.desk.hold.pressed.emit()
    assert '单独撤不掉' in window.desk.canvas.tag
    window.desk.hold.released.emit()
    window.go(0)
    window.desk.hold.pressed.emit()
    assert 'AI 没有改' in window.desk.canvas.tag and not drawn


def test_one_edit_again_and_again_until_the_person_goes_elsewhere(page):
    edit(page, layer(800, 400), '放一张图')
    edit(page, layer(5000), '后面还有一张')
    window = Desk(page)
    window.go(900)
    window.desk.loop.click()
    assert not page.video._paused and page.timeline.playhead_ms == 300 and window.desk.loop.kind == 'main'
    window.desk._looped_at = 0
    page.timeline.set_playhead(2350)
    window.desk._tick()
    assert page.timeline.playhead_ms == 300                          # from half a second before it once more
    window.desk._looped_at = 0
    page.timeline.set_playhead(3600)
    window.desk._tick()
    assert window.desk.looped is None and page.timeline.playhead_ms == 3600
    window.go(900)
    window.desk.loop.click()
    window.desk.loop.click()
    assert window.desk.looped is None and window.desk.loop.kind == 'up'


def test_the_round_goes_with_its_edit_and_turns_at_the_end_of_the_film(page):
    edit(page, layer(3000, 300), '放一张图')
    window = Desk(page)
    window.go(3100)
    window.desk.loop.click()
    cut(page)
    window.settle()
    assert window.desk.looped['start_ms'] == 2800
    window.desk._stop_round()
    page.undo_stack.undo()
    window.settle()
    last = window.desk.reel.length - 200
    edit(page, layer(last, 200), '片尾')
    window.settle()
    window.go(last + 100)
    window.desk.loop.click()
    window.desk._looped_at = 0
    page.timeline.set_playhead(window.desk.reel.length)             # the player came to the end first, and stopped by itself
    page.video._paused = page.video._eof_reached = True
    window.desk._tick()
    assert not page.video._paused and page.timeline.playhead_ms == last - 500 and window.desk.looped


def test_the_next_edit_while_the_film_plays_is_the_next_one(page):
    for start, what in ((100, '一'), (900, '二'), (1700, '三')):
        edit(page, layer(start, 400), what)
    window = Desk(page)
    window.go(0)
    page._toggle_playback()
    seen = []
    for _ in range(3):
        window.desk.step(1)
        seen.append(page.timeline.playhead_ms)
        page.timeline.set_playhead(seen[-1] + 50)                   # it plays on
    assert seen == [100, 900, 1700]


# ---------------------------------------------------------------- looks and long films

def test_a_locked_edit_says_so(page):
    made = edit(page, layer(200), '放一张图')
    edit(page, layer(900), '第二张')
    page.undo_stack.push(arc.lock_command(page.project, made['id']))
    window = Desk(page)
    window.go(300)
    card = window.card('放一张图')
    assert card.shut.isVisible() and 'AI 不会改这里' in card.shut.text()
    window.desk.open_all(True)
    window.settle()
    rows = window.dialog.edits.model()
    assert [row['locked'] for row in rows.rows] == [True, False]
    assert 'AI 不会改这里' in rows.data(rows.index(0, 0), Qt.ItemDataRole.ToolTipRole)
    page.undo_stack.undo()
    window.settle()
    assert [row['locked'] for row in rows.rows] == [False, False]
    window.desk.open_all(False)
    assert not window.card('放一张图').shut.isVisible()


def test_a_long_answer_can_be_read_to_its_end(page):
    page.undo_stack.push(arc.note_command(page.project, 300, '转场太花'))
    page.undo_stack.push(arc.answer_command(page.project, [{'id': 'n1', 'done': False, 'say': '转场换成了直接切过去，前后各留了三帧' * 6}]))
    window = Desk(page)
    card = window.desk.note_pile.cards['n1']
    assert card.answer.height() >= card.answer.fit(card.answer.width()) and card.answer.width() > card.width() * .8
    assert ''.join(line for line, _y, _high in card.answer.lines(card.answer.width())) == card.answer.text()
    assert card.height() >= card.answer.geometry().bottom()


def test_signs_and_pins_explain_themselves(page):
    first = edit(page, layer(500, 60), '一')['id']
    edit(page, layer(520, 60), '二')
    window = Desk(page)
    desk = window.desk
    assert all(button.toolTip() for button in (desk.back, desk.go, desk.on, desk.loop, desk.hold, desk.circle))
    page.undo_stack.push(arc.note_command(page.project, 530, '太快'))
    window.settle()
    assert desk.pins.about(0).split('\n') == ['0:00', '一', '二', '你在这里留了意见'] and first in desk.pins.shown[0][1][0]['id']
    x = desk.pins.shown[0][0]
    desk.pins._point_at(desk.pins._at(QPointF(x, 10)))
    assert desk.pins.toolTip() == desk.pins.about(0)


def test_a_narrow_window_keeps_every_button_under_the_picture(page):
    edit(page, layer(200), '放一张图')
    window = Desk(page)
    for size, full in (((1240, 800), False), ((912, 560), False), ((912, 560), True)):
        window.dialog.resize(*size)
        window.desk.open_all(full)
        window.settle()
        desk = window.desk
        parts = [part for part in (desk.back, desk.go, desk.on, desk.time, desk.loop, desk.hold, desk.circle) if part.isVisible()]
        assert len(parts) >= 6 and desk.loop in parts and desk.circle in parts
        for one, other in zip(parts, parts[1:-2] + [desk.hold, desk.circle]):
            assert one.geometry().right() < other.geometry().left()
        assert desk.circle.geometry().right() <= desk.stage.width()


def test_times_from_an_hour_on():
    from twobyteasr.studio.ai_edit_list import moment
    assert review_desk_ui.clock(3_599_990) == '59:59.9' and review_desk_ui.clock(3_723_456) == '1:02:03.4'
    assert review_parts.whole(59_999) == '0:59' and review_parts.whole(7_384_000) == '2:03:04' and moment(3_600_000) == '1:00:00.0'


def test_warnings_can_be_read_on_the_darker_panels():
    from twobyteasr.design.ui_theme import contrast_ratio
    for key in ('matcha', 'bunny_day', 'bunny_night'):
        look = review_parts._desk_look(key)
        assert contrast_ratio(look.alarm, look.frame) >= 4.5

def test_another_theme_keeps_the_window_its_own(page):
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    window, before = Desk(page), theme_key()
    try:
        for key in ('matcha', 'bunny_night'):
            apply_theme(key)
            window.settle()
            assert 'aiCutDialog' in window.dialog.styleSheet() and window.desk.isVisible()
            assert window.desk.now_frame.grab().toImage().pixelColor(30, 5).name() == review_parts.desk_look().frame
            assert 'reviewNoteText' in window.desk.box.styleSheet()
    finally:
        apply_theme(before)


def test_a_long_film_with_600_edits_is_read_once_and_stays_quick(page, monkeypatch):
    notes(page, 600)
    page.project.media_pool[0].duration_ms = 3_600_000
    read = []
    monkeypatch.setattr(review_desk_ui, 'listed', lambda *given, listed=review_desk_ui.listed: read.append(1) or listed(*given))
    window = Desk(page)
    assert len(read) == 1 and len(window.desk.rows) == 600 and len(window.desk.pins.shown) < 40
    started = time.perf_counter()
    for ms in range(0, 6000, 60):
        page.timeline.set_playhead(ms)
        window.desk._tick()
    assert len(read) == 1 and time.perf_counter() - started < 3
    for _ in range(4):
        page.undo_stack.push(arc.note_command(page.project, 100, '再说一句'))
    window.settle()
    assert len(read) == 1 and len(window.said()) == 4               # a note changes nothing on the film
    window.dialog.shots_tab.click()
    page.undo_stack.undo()
    change_clip(page.project, page.undo_stack, page.project.video_tracks[0].clips[0].id, lambda clip: setattr(clip.transform, 'scale_x', .9))
    window.settle()
    assert len(read) == 1                                           # nobody sees it
    window.dialog.edits_tab.click()
    assert len(read) == 2 and len(window.said()) == 3
