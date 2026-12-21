"""问问兔白's column at the side of the window (2026-12-21): its place, its start page, pictures in an answer,
asking about a passage, earlier conversations."""
from __future__ import annotations

import json
import time

import pytest


@pytest.fixture(autouse=True)
def fresh():
    from twobyteasr.app import bunny_bond, bunny_memory
    from twobyteasr.app.onboarding import load_state, save_state
    bunny_memory.clear_chats()
    bunny_bond.clear()
    save_state({key: value for key, value in load_state().items() if not key.startswith('bunny_')} | {'bunny_chat_round4_notice': True})
    yield
    bunny_memory.clear_chats()


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def chat(app, monkeypatch):
    from PySide6.QtWidgets import QPushButton, QWidget
    from twobyteasr.app import bunny_chat
    from twobyteasr.rendering import page_browser

    def missing():
        raise page_browser.BrowserMissing('no browser in this test')
    monkeypatch.setattr(page_browser, 'find_browser', missing)      # pictures: tests/test_bunny_drawing.py
    monkeypatch.setattr(bunny_chat.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bunny_chat, 'ai_readiness', lambda settings: (True, 'DeepSeek'))
    monkeypatch.setattr(bunny_chat.ChoicesWorker, 'run', lambda worker: None)
    window = QWidget()
    window.resize(1600, 900)
    window.near = QPushButton('left', window)
    window.near.setGeometry(40, 400, 90, 30)
    window.under = QPushButton('covered', window)
    window.under.setGeometry(1300, 400, 90, 30)
    window.show()
    app.processEvents()
    chat = bunny_chat.open_bunny_chat(window)
    chat.reveal_all()
    app.processEvents()
    yield chat
    live = getattr(window, '_bunny_chat', None)
    if live is not None:
        live.close_chat()
    window.close()
    window.deleteLater()
    app.processEvents()


def _until(app, condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


def _clear(chat):
    """She stands beside the column, not on it."""
    return not chat.nest._body(chat.puck.pos).intersects(chat._side_frame().toRectF())


def _reply(**values):
    from twobyteasr.app.bunny_persona import BunnyReply
    return BunnyReply(**values)


def _said(chat):
    from twobyteasr.app.bunny_side_parts import SideLabel, words_of
    return [(label.kind, words_of(label.source_html)) for label in chat.thread.body.findChildren(SideLabel) if label.isVisibleTo(chat.thread)]


def _answers(chat, monkeypatch, **values):
    from twobyteasr.app import bunny_chat
    monkeypatch.setattr(bunny_chat.BunnyChatWorker, 'run', lambda worker: worker.answered.emit(json.dumps(values, ensure_ascii=False)))


def _ask(app, chat, words):
    chat.input.setText(words)
    chat.send()
    assert _until(app, lambda: not chat.busy)
    chat.reveal_all()
    app.processEvents()


def _sketches(chat):
    from twobyteasr.app.bunny_sketch import Sketch
    return [one for one in chat.thread.body.findChildren(Sketch) if one.isVisibleTo(chat.thread)]


def test_everyone_starts_with_the_column_at_the_right_edge(app, chat):
    window = chat.window_
    assert chat.mode == 'thread' and chat.thread.isVisible() and not chat.box.isVisible()
    frame = chat.thread.frame.translated(chat.pos())
    assert window.rect().contains(frame) and window.width() - frame.right() < 20 and window.height() - frame.bottom() < 20
    assert frame.height() > window.height() * 0.8
    assert chat.thread.page.width() - chat.thread.reading < 60           # nearly all of it is for reading
    window.resize(1200, 700)
    app.processEvents()
    chat._watch_side()
    frame = chat.thread.frame.translated(chat.pos())
    assert window.rect().contains(frame) and frame.width() <= 1200 * 0.6 + 1
    chat._chat_maximized = True
    chat.relayout()
    wide = chat.thread
    assert wide.frame.width() > 1100 and wide.reading == 760             # a line never gets longer than one can read
    left = wide.body.mapTo(wide.page, wide.body.rect().topLeft()).x() + wide._outer.getContentsMargins()[0]
    assert abs(left - (wide.page.width() - wide.reading) // 2) <= 2


def test_her_nest_is_behind_the_page_and_she_goes_to_her_corner_when_it_is_folded(app, chat):
    if chat.mascot is None:
        pytest.skip('no mascot pictures in this build')
    from twobyteasr.app.bunny_side_chat import HEAD_HEIGHT
    children = chat.thread.children()
    assert (children.index(chat.thread.pillow) < children.index(chat.mascot) < children.index(chat.thread.page)
            and chat.mascot.parent() is chat.thread)
    assert chat.mascot.mascot_height == HEAD_HEIGHT
    chat.collapse('user')
    assert _until(app, lambda: chat.puck.mode == 'rest' and chat._growing.state() == chat._growing.State.Stopped)
    assert chat.mascot.mascot_height == chat.MASCOT_HEIGHT
    corner = chat.rest_point()
    assert abs(chat.puck.pos.x() - corner.x()) < 4 and abs(chat.puck.pos.y() - corner.y()) < 4
    chat.expand()                                                        # opened again: she stays out, beside it
    assert _until(app, lambda: chat.puck.mode == 'rest' and _clear(chat)) and chat.isVisible()
    assert not chat.puck.docked and chat.mascot.mascot_height == chat.MASCOT_HEIGHT


def test_the_start_page_asks_four_things_and_answers_them_itself(app, chat, monkeypatch):
    from twobyteasr.app import bunny_chat
    asked = []
    monkeypatch.setattr(bunny_chat.BunnyChatWorker, 'run', lambda worker: asked.append(worker))
    cards = chat.start_cards.cards
    assert chat.thread.starting() and len(cards) == 4 and not chat.suggest_row.isVisible()
    hello = _said(chat)[0]
    assert hello[0] == 'start'
    cards[0].click()
    chat.reveal_all()
    app.processEvents()
    assert not chat.thread.starting() and not asked
    said = _said(chat)
    assert said[0] == ('me', '第一次用，先做什么？') and hello not in said
    assert said[1][0] == 'big' and chat.thread.acts.isVisible() and chat.suggest_row.isVisible()
    assert [who for who, _ in chat.transcript[-4:]] == ['user', 'bunny', 'bunny', 'card']
    assert _until(app, lambda: _sketches(chat)[0].words is not None)     # no browser: the card's own words
    assert any('把视频拖到首页' in words for _kind, words in _said(chat))
    assert json.loads(chat._history[-1]['content'])['card']['kind'] == 'steps'


def test_only_the_answer_itself_begins_large(app, chat, monkeypatch):
    _answers(chat, monkeypatch, lines=['先试 **MOSS**。', '它会分说话人。'], detail=['**怎么选**', '1. 看语言', '- 看显卡', '有显卡用本机。'])
    _ask(app, chat, '用哪个模型')
    kinds = [kind for kind, _words in _said(chat)]
    assert kinds == ['me', 'big', 'text', 'head', 'text', 'text', 'text']
    detail = next(widget for widget in chat.thread.rows_widgets() if widget.objectName() == 'bunnyDetail')
    assert [mark for mark, _label in detail.parts] == ['', '1', '·', '']
    chat._asked = False
    chat.say(_reply(lines=['顺便说一句。']))                              # a tip of her own: normal words
    chat.reveal_all()
    assert _said(chat)[-1] == ('text', '顺便说一句。')
    long = '这一句很长很长' * 8
    _answers(chat, monkeypatch, lines=[long])
    _ask(app, chat, '再说')
    assert _said(chat)[-1] == ('text', long)


def test_what_the_user_wrote_stays_at_the_right_edge_of_the_words(app, chat, monkeypatch):
    from twobyteasr.app.bunny_side_parts import Mine
    _answers(chat, monkeypatch, lines=['好。'])
    _ask(app, chat, '<b>短的</b>')
    mine = chat.thread.body.findChild(Mine)
    assert '&lt;b&gt;' in mine.label.source_html

    def right():
        app.processEvents()
        return mine.mapTo(chat.thread.page, mine.rect().topRight()).x()
    before = right()
    _answers(chat, monkeypatch, lines=['长。'], detail=[f'{n}. 一行' for n in range(1, 40)])
    _ask(app, chat, '长的')
    assert chat.thread.scroll.verticalScrollBar().maximum() > 0 and right() == before       # the scroll bar moves nothing


def test_a_card_is_kept_with_the_chat_and_a_wrong_one_is_left_out(app, chat, monkeypatch):
    from twobyteasr.app import bunny_chat, bunny_memory
    _answers(chat, monkeypatch, lines=['看这张。'], card={'kind': 'chart', 'title': '谁说得多', 'items': [
        {'label': '主播', 'value': 20}, {'label': '嘉宾', 'value': 11}]}, draw='这句不会用到')
    _ask(app, chat, '谁说得多')
    assert len(_sketches(chat)) == 1 and [who for who, _ in chat.transcript][-1] == 'card'
    kept = bunny_memory.load_chat(chat._project_key())
    assert kept[-1][0] == 'card'
    history = bunny_chat.history_from(kept)
    assert json.loads(history[-1]['content'])['card'] == {'kind': 'chart', 'title': '谁说得多'}
    chat._copy_full_reply()
    from PySide6.QtWidgets import QApplication
    assert '看这张' in QApplication.clipboard().text() and '主播' in QApplication.clipboard().text()
    chat._refill_side()
    assert len(_sketches(chat)) == 1                                     # drawn again from what was kept
    _answers(chat, monkeypatch, lines=['没有图。'], card={'kind': 'nonsense'})
    _ask(app, chat, '再来')
    assert len(_sketches(chat)) == 1 and chat.transcript[-1][0] == 'bunny'


def test_the_conversation_is_back_after_the_program_was_closed(app, chat, monkeypatch):
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.bunny_side_parts import Detail, Mine
    _answers(chat, monkeypatch, lines=['看这张。'], detail=['1. 先看主播'], card={'kind': 'chart', 'title': '谁说得多', 'items': [
        {'label': '主播', 'value': 20}, {'label': '嘉宾', 'value': 11}]})
    _ask(app, chat, '谁说得多')
    window = chat.window_
    chat.close_chat()
    app.processEvents()
    window._bunny_chat = None
    again = bunny_chat.open_bunny_chat(window)
    again.reveal_all()
    app.processEvents()
    assert not again.thread.starting()
    assert [mine.label.text() for mine in again.thread.body.findChildren(Mine) if '谁说得多' in mine.label.text()]
    assert len(_sketches(again)) == 1 and again.thread.body.findChildren(Detail)
    bar = again.thread.scroll.verticalScrollBar()
    assert _until(app, lambda: bar.value() == bar.maximum())             # where the talk ended


def test_a_drawing_waits_is_kept_or_says_it_did_not_work_out(app, chat, monkeypatch):
    from twobyteasr.app import bunny_draw_ai, bunny_drawing
    ready = {'height': 100, 'over': 0, 'cut': '', 'seen': 40, 'errors': []}
    monkeypatch.setattr(bunny_drawing.DrawingView, 'start', lambda view: setattr(view, 'state', 'opening'))
    tasks, gate = [], []

    def run(worker):
        tasks.append(worker)
        while not gate:
            time.sleep(0.005)
        worker.failed.emit('没有回答') if gate[0] == 'fail' else worker.drawn.emit('<p>图</p>')
    monkeypatch.setattr(bunny_draw_ai.DrawWorker, 'run', run)
    _answers(chat, monkeypatch, lines=['我画给你看。'], draw='一条鱼')
    _ask(app, chat, '画一条鱼')
    sketch = _sketches(chat)[0]
    assert '在画' in sketch.note.text() and json.loads(chat.transcript[-1][1]) == {'task': '一条鱼', 'html': ''}
    gate.append('ok')
    assert _until(app, lambda: sketch.view is not None)
    assert sketch.note is not None                                       # the words stay until the picture is there
    sketch.view.ready.emit(ready)
    assert json.loads(chat.transcript[-1][1]) == {'task': '一条鱼', 'html': '<p>图</p>'}
    assert json.loads(chat._history[-1]['content'])['draw'] == '一条鱼'
    gate[:] = ['fail']
    _ask(app, chat, '再画一条')
    failed = _sketches(chat)[-1]
    assert _until(app, lambda: failed.again is not None) and '没画成' in failed.note.text()
    failed.again.click()
    assert _until(app, lambda: len(tasks) == 3)


def test_a_drawing_with_a_fault_is_asked_for_once_more(app, chat, monkeypatch):
    from twobyteasr.app import bunny_draw_ai, bunny_drawing
    monkeypatch.setattr(bunny_drawing.DrawingView, 'start', lambda view: setattr(view, 'state', 'opening'))
    runs = []
    monkeypatch.setattr(bunny_draw_ai.DrawWorker, 'run', lambda worker: (runs.append(worker), worker.drawn.emit(f'<p>{len(runs)}</p>')))
    _answers(chat, monkeypatch, lines=['看。'], draw='一只猫')
    _ask(app, chat, '画猫')
    sketch = _sketches(chat)[0]
    broken = {'height': 100, 'over': 0, 'cut': '', 'seen': 40, 'errors': ['x is not defined']}
    assert _until(app, lambda: sketch.view is not None)
    sketch.view.ready.emit(broken)
    assert _until(app, lambda: len(runs) == 2 and sketch.fragment == '<p>2</p>')
    sketch.view.ready.emit(broken)
    assert '没画成' in sketch.note.text() and len(runs) == 2             # not a third time by itself


def test_a_passage_goes_along_with_the_next_question(app, chat, monkeypatch):
    sent = []
    from twobyteasr.app import bunny_chat
    monkeypatch.setattr(bunny_chat.BunnyChatWorker, 'run', lambda worker: (
        sent.append(worker._messages[-1]['content']), worker.answered.emit('{"lines": ["好。"]}')))
    chat.thread.quoted.emit('两个人叠在一起')
    assert chat.quote_chip.isVisible() and '两个人叠在一起' in chat.quote_chip.text()
    _ask(app, chat, '这是什么意思')
    assert '「两个人叠在一起」' in sent[0] and '这是什么意思' in sent[0]
    assert not chat.quote_chip.isVisible() and not chat._quote
    chat.thread.quote_button.click()                                      # nothing selected: her first sentence
    assert chat._quote == '好。'
    chat.quote_chip.click()
    assert not chat._quote


def test_a_new_conversation_keeps_the_old_one_to_come_back_to(app, chat, monkeypatch):
    from twobyteasr.app import bunny_memory
    from twobyteasr.app.bunny_side_parts import PastRow
    _answers(chat, monkeypatch, lines=['第一段。'])
    _ask(app, chat, '第一个问题')
    chat.thread.new_button.click()
    chat.reveal_all()
    assert chat.thread.starting() and chat._history == [] and '以前的' in ''.join(words for _kind, words in _said(chat))
    _answers(chat, monkeypatch, lines=['第二段。'])
    _ask(app, chat, '第二个问题')
    chat.thread.past_button.click()
    rows = [row for row in chat.thread.past.findChildren(PastRow) if not row.isHidden()]
    assert [row.text() for row in rows] == ['第一个问题']
    rows[0].click()
    app.processEvents()
    assert not chat.thread.past.isVisible()
    assert ('me', '第一个问题') in _said(chat) and ('me', '第二个问题') not in _said(chat)
    assert [m['content'] for m in chat._history if m['role'] == 'user'] == ['第一个问题']
    assert [one['words'] for one in bunny_memory.past_chats(chat._project_key())] == ['第二个问题']
    bunny_memory.clear_chats()
    assert bunny_memory.past_chats(chat._project_key()) == []


def test_only_so_many_earlier_conversations_are_kept(app):
    from twobyteasr.app import bunny_memory
    for number in range(bunny_memory.PAST_CHATS + 3):
        bunny_memory.save_chat('somewhere', [('user', f'问题 {number}'), ('bunny', '好')])
        assert bunny_memory.put_chat_away('somewhere')
        time.sleep(0.002)
    past = bunny_memory.past_chats('somewhere')
    assert len(past) == bunny_memory.PAST_CHATS and past[0]['words'] == f'问题 {bunny_memory.PAST_CHATS + 2}'
    assert not bunny_memory.put_chat_away('somewhere') and bunny_memory.past_chats('elsewhere') == []
    with pytest.raises(ValueError):
        bunny_memory.open_past_chat('elsewhere', past[0]['name'])


def test_its_width_is_dragged_and_remembered(app, chat):
    from twobyteasr.app import bunny_side
    from twobyteasr.app.bunny_side_chat import WIDTH_KEY
    from twobyteasr.app.onboarding import load_state
    before, right = chat.thread.frame.width(), chat.geometry().right()
    chat.thread.edge.dragged.emit(-60)
    chat.thread.edge.dragged.emit(-100)
    chat.thread.edge.done.emit()
    assert chat.thread.frame.width() == before + 100 and chat.geometry().right() == right
    assert load_state()[WIDTH_KEY] == before + 100
    chat.thread.edge.dragged.emit(5000)
    chat.thread.edge.done.emit()
    assert chat.thread.frame.width() == bunny_side.LEAST_WIDTH


def test_it_steps_aside_for_what_she_points_at(app, chat):
    chat._make_room(chat.window_.near)
    assert not chat.flipped
    chat._make_room(chat.window_.under)
    assert chat.flipped and chat.thread.frame.translated(chat.pos()).x() < 20
    chat.collapse('user')
    assert not chat.flipped


def test_picked_up_she_leaves_the_column_and_stays_where_she_is_put(app, chat, monkeypatch):
    if chat.puck is None:
        pytest.skip('no mascot pictures in this build')
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from twobyteasr.app import bunny_puck
    monkeypatch.setattr(bunny_puck, 'REST_BEFORE_HOME_MS', 50)
    mascot, puck, window = chat.mascot, chat.puck, chat.window_
    held, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton

    def mouse(kind, at, button, buttons):
        chat.eventFilter(mascot, QMouseEvent(kind, grab, at, button, buttons, Qt.KeyboardModifier.NoModifier))
    before = chat.geometry()
    grab = QPointF(mascot.rect().center())
    origin = QPointF(mascot.mapToGlobal(mascot.rect().center()))
    mouse(QEvent.Type.MouseButtonPress, origin, held, held)
    for step in range(1, 12):
        mouse(QEvent.Type.MouseMove, origin + QPointF(-50 * step, 20 * step), none, held)
        app.processEvents()
        time.sleep(0.016)
    assert not puck.docked and mascot.parent() is puck.carrier
    assert chat.isVisible() and not chat.collapsed and chat.geometry() == before      # one can go on reading
    order = window.children()
    assert order.index(puck.carrier) > order.index(chat)                              # and she is over it, not behind
    mouse(QEvent.Type.MouseButtonRelease, origin + QPointF(-550, 220), held, none)
    assert _until(app, lambda: puck.mode == 'rest', seconds=20)
    time.sleep(0.2)
    app.processEvents()
    assert not puck.docked and _clear(chat) and mascot.parent() is puck.carrier and chat.geometry() == before


def test_opened_again_while_she_still_floats_away_she_stays_beside_it(app, chat, monkeypatch):
    if chat.puck is None:
        pytest.skip('no mascot pictures in this build')
    monkeypatch.setattr('twobyteasr.design.ui_motion.reduced_motion', lambda: False)
    chat.collapse('user')
    app.processEvents()
    assert chat.puck.mode == 'glide'
    chat.expand()
    assert _until(app, lambda: chat.puck.mode == 'rest' and _clear(chat)) and not chat.puck.docked


def test_the_end_of_an_answer_comes_into_view_unless_the_user_scrolled(app, chat, monkeypatch):
    bar = chat.thread.scroll.verticalScrollBar()
    _answers(chat, monkeypatch, lines=['好。'], detail=['1. 一行', '2. 两行', '3. 三行'], suggest=['好的', '再说说'])
    for number in range(4):
        _ask(app, chat, f'问题 {number}')
    assert _until(app, lambda: bar.maximum() > 0 and bar.value() == bar.maximum())
    chat.thread._hold()
    bar.setValue(0)
    chat.thread.add_bubble('bunny', '还有一句。')
    chat.thread.scroll_to_end()
    app.processEvents()
    assert bar.value() == 0


def test_the_title_keeps_its_words_when_the_pills_are_long(app, chat):
    view = chat.thread
    assert view.new_button.text() and not view.title.is_elided()
    view.title.setText('问问兔白' * 4)                                    # as long as a translated one with its pills
    chat.relayout()
    assert not view.new_button.text() and view.new_button.accessibleName()


def test_words_take_less_room_again_when_the_zoom_goes_down(app, chat, monkeypatch):
    from twobyteasr.app import ui_zoom
    from twobyteasr.app.bunny_side_parts import SideLabel
    _answers(chat, monkeypatch, lines=['先试这一套。', '左边不用上网，右边不挑电脑。'], detail=['1. 一行'])
    _ask(app, chat, '用哪个')
    heights = lambda: [label.height() for label in chat.thread.body.findChildren(SideLabel) if label.isVisible()]
    before = heights()
    try:
        for percent in (150, 100):
            ui_zoom.set_zoom_percent(percent)
            chat._redress_side()
            app.processEvents()
            assert (heights() > before) == (percent == 150)
        assert heights() == before
    finally:
        ui_zoom.set_zoom_percent(100)


def test_the_smallest_window_keeps_the_title_and_whole_buttons(app, chat):
    chat.window_.resize(640, 360)
    chat.relayout()
    app.processEvents()
    view = chat.thread
    assert not view.title.is_elided()
    for button in (chat.file_button, chat.shot_button, chat.deep_button):
        assert button.width() >= button.sizeHint().width()
    assert chat.window_.rect().contains(chat._side_frame())


def test_words_on_the_page_take_the_colours_of_a_new_theme(app, chat, monkeypatch):
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    before = theme_key()
    _answers(chat, monkeypatch, lines=['先试 **MOSS**。'], detail=['**怎么选**', '看 ==显卡==。'])
    _ask(app, chat, '用哪个')
    try:
        apply_theme('neon' if before != 'neon' else 'sand')
        assert _until(app, lambda: chat._dressed[0] == __import__('twobyteasr.design.chat_colours', fromlist=['x']).chat_colours())
        from twobyteasr.app.bunny_side_parts import SideLabel
        page = ''.join(label.source_html for label in chat.thread.body.findChildren(SideLabel))
        assert page.count(chat._colors['accent']) >= 2 and chat._colors['mark'] in page
    finally:
        apply_theme(before)


def test_the_follow_ups_can_be_reached_with_the_keyboard(app, chat, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    _answers(chat, monkeypatch, lines=['好。'], suggest=['再说说', '换一个'])
    _ask(app, chat, '说说看')
    row = [button for button in chat.suggest_row.findChildren(QPushButton) if button.isVisible()]
    assert len(row) == 2 and all(button.focusPolicy() & Qt.FocusPolicy.TabFocus for button in row)


def test_a_picture_to_decide_on_ends_the_start_page(app, chat):
    from PySide6.QtWidgets import QFrame
    card = QFrame()
    card.setFixedHeight(40)
    assert chat.thread.starting()
    chat.thread.add_card(card)
    assert not chat.thread.starting()
    chat.say(_reply(lines=['套好了。']))
    chat.reveal_all()
    assert card.isVisibleTo(chat)


def test_the_small_dialog_box_is_still_there(app, chat, monkeypatch):
    from twobyteasr.app import bunny_chat
    from twobyteasr.app.onboarding import load_state
    _answers(chat, monkeypatch, lines=['好呀。'])
    _ask(app, chat, '你好')
    chat.set_mode('dialog')
    app.processEvents()
    assert load_state()[bunny_chat.MODE_KEY] == 'dialog'
    assert chat.box.isVisible() and chat.icon_row.isVisible() and not chat.side_tools.isVisible()
    if chat.mascot is not None:
        assert chat.mascot.parent() is chat and chat.mascot.mascot_height == chat.MASCOT_HEIGHT
    _answers(chat, monkeypatch, lines=['看图。'], card={'kind': 'steps', 'items': [{'text': '一'}, {'text': '二'}]})
    _ask(app, chat, '怎么做')                                            # a picture needs the page
    assert chat.mode == 'thread' and len(_sketches(chat)) == 1
    assert load_state()[bunny_chat.MODE_KEY] == 'dialog'                 # ... for this answer, not for good
