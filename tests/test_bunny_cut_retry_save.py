"""兔白: cut an exact stretch, retry a tool call that cannot run, and know that a save went through (2026-12-15)."""
import json
import time
from types import SimpleNamespace

import pytest

from twobyteasr.app import bunny_native as native, bunny_progress, bunny_tools as bt
from .test_bunny_native_mcp import call, model
from .test_bunny_tools import _until, app, chat_env, studio


# ------------------------------------------------------------------ cut an exact stretch
def _edges(tracks):
    return [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for t in tracks for c in t.clips]


def test_she_cuts_the_stretch_the_user_named_and_one_undo_brings_it_back(app, studio):
    page, window, _ = studio
    before = _edges(page.project.video_tracks), [(c.id, c.start_ms, c.end_ms) for c in page.project.cues]
    result = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:08', end='0:11')]))])
    assert '：成功。' in result.receipts[0], result.receipts
    assert '0:08.0–0:11.0' in result.receipts[0] and '全长 0:57.0' in result.receipts[0]
    assert '1 条字幕' in result.receipts[0]                     # 0:09–0:11 was wholly inside
    if before[0]:
        assert _edges(page.project.video_tracks) == [(0, 8000, 0, 8000), (11000, 60000, 8000, 57000)]
    times = {c.id: (c.start_ms, c.end_ms) for c in page.project.cues}
    assert times['c2'] == (6000, 8000) and 'c3' not in times and times['c4'] == (9000, 11000)
    assert len(result.undo) == 1
    bt.undo_records(result.undo)
    assert (_edges(page.project.video_tracks), [(c.id, c.start_ms, c.end_ms) for c in page.project.cues]) == before


def test_several_stretches_go_in_one_cut_by_the_times_on_screen_now(app, studio):
    page, window, _ = studio
    result = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:20', end='0:21'), dict(start='0:08', end='0:09')]))])
    assert '：成功。' in result.receipts[0], result.receipts
    times = {c.id: (c.start_ms, c.end_ms) for c in page.project.cues}
    assert times['c4'] == (11000, 13000) and times['c8'] == (22000, 24000)


@pytest.mark.parametrize('args,why', [
    (dict(), '时间'), (dict(ranges=[dict(start='0:10', end='0:08')]), '早于'),
    (dict(ranges=[dict(start='0:50', end='1:20')]), '超出'), (dict(ranges=[dict(start='0:00', end='1:00')]), '整片')])
def test_a_cut_that_cannot_be_done_says_why_and_changes_nothing(app, studio, args, why):
    page, window, _ = studio
    index = page.undo_stack.index()
    receipt = bt.run_turn(window, [('cut_range', args)]).receipts[0]
    assert '没做成' in receipt and why in receipt and page.undo_stack.index() == index


def test_two_cuts_in_one_round_cut_nothing(app, studio):
    page, window, _ = studio
    index = page.undo_stack.index()
    result = bt.run_turn(window, [('cut_range', dict(ranges=[dict(start='0:08', end='0:09')])),
                                  ('cut_range', dict(ranges=[dict(start='0:20', end='0:21')]))])
    assert all('没做成' in line and 'ranges' in line for line in result.receipts) and page.undo_stack.index() == index


def test_the_confirm_card_says_what_is_cut_in_plain_words(app, studio):
    from twobyteasr.app import bunny_hands, bunny_permissions
    args = dict(ranges=[dict(start='0:08', end='0:10')])
    assert bunny_hands.describe(None, 'cut_range', args) == '剪掉 0:08–0:10，后面往前接'
    assert bunny_hands.classify(None, 'cut_range', args, dict(bunny_permissions.DEFAULTS, level='auto')) == 'edit'
    tool = next(t['function'] for t in native.fixed_tools() if t['function']['name'] == 'cut_range')
    assert tool['parameters']['properties']['ranges']['items']['required'] == ['start', 'end']


def test_saying_a_cut_is_done_needs_a_cut():
    from twobyteasr.app import bunny_lines
    chat = SimpleNamespace(_progress=bunny_progress.Progress(), action_log=[], _pending_edits=[], _undo_batch=[])
    chat._progress.done_keys.add(('open_page', '{}'))
    reply = SimpleNamespace(lines=['第 8 秒到第 10 秒剪掉了，后面的字幕都往前挪了。'], tools=[], detail=[])
    assert bunny_lines.unsupported(chat, reply)
    chat._progress.done_keys.add(('cut_range', '{}'))
    assert not bunny_lines.unsupported(chat, reply)


def test_asking_about_an_earlier_cut_is_not_a_new_claim():
    """2026-12-15: 「我刚才让你剪掉的是几秒到几秒？」 was answered right, then replaced by 「这一步我还没核对完」."""
    from twobyteasr.app import bunny_lines
    done = '- cut_range(ranges=0:08–0:10)：成功。剪掉 0:08–0:10'
    reply = SimpleNamespace(lines=['第 8 秒到第 10 秒，已经剪掉了。'], tools=[], detail=[])
    def chat(question, log):
        return SimpleNamespace(_progress=bunny_progress.Progress(), action_log=log, _log_mark=len(log), _question=question,
                               _pending_edits=[], _undo_batch=[])
    for question in ('我刚才让你剪掉的是几秒到几秒？', '你剛剛把哪一段剪掉了', '刚才那段剪好了吗'):
        assert not bunny_lines.unsupported(chat(question, [done]), reply), question
        assert bunny_lines.unsupported(chat(question, []), reply), question                   # nothing was cut
        assert bunny_lines.unsupported(chat(question, [done.replace('成功', '失败')]), reply), question
    for question in ('再剪掉 12 到 14 秒', '帮我把刚才说的那段剪掉好吗？', '跟刚才一样，再剪一段可以吗？'):
        assert bunny_lines.unsupported(chat(question, [done]), reply), question               # a new request needs its own cut


# ------------------------------------------------------------------ a tool call that cannot run
def test_a_slip_in_the_prefix_still_means_the_tool():
    tools = native.fixed_tools()
    session = native.Session('')
    data = json.loads(session.decode(dict(tool_calls=[call('get_status', {})]), tools))
    assert data['tools'] == [dict(name='local_mcp', args=dict(name='get_status', arguments={}))]
    data = json.loads(session.decode(dict(tool_calls=[call('mcp__look', {})]), tools))
    assert data['tools'] == [dict(name='look', args={})]


@pytest.mark.parametrize('wrong', [
    [call('start_everything', {})],
    [dict(type='function', id='x', function=dict(name='look', arguments='{"a": '))],
    [call('look', {}, i) for i in range(5)]])
def test_she_gets_one_more_try_after_a_call_that_cannot_run(app, chat_env, monkeypatch, wrong):
    bunny_chat, window, _ = chat_env
    _, requests = model(monkeypatch, [dict(content='', tool_calls=wrong),
                                      dict(content='{"lines":["还没选素材，先选一个视频。"],"suggest":["好","继续"]}')])
    chat = bunny_chat.open_bunny_chat(window)
    chat._ask('帮我开始生成字幕')
    assert _until(app, lambda: not chat.busy, 10)
    chat.reveal_all()
    said = ''.join(chat.last_reply_html())
    assert '先选一个视频' in said and 'Error' not in said and '没连上' not in said
    assert len(requests) == 2 and '没有执行' in requests[1]['messages'][-1]['content']
    assert '没有执行' not in str(chat._history)                       # the note is for this request only


def test_twice_wrong_is_said_in_plain_words(app, chat_env, monkeypatch):
    bunny_chat, window, _ = chat_env
    model(monkeypatch, [dict(content='', tool_calls=[call('nothing_like_it', {})])] * 2)
    chat = bunny_chat.open_bunny_chat(window)
    chat._ask('帮我开始生成字幕')
    assert _until(app, lambda: not chat.busy, 10)
    chat.reveal_all()
    said = ''.join(chat.last_reply_html())
    assert '没弄对' in said and 'Error' not in said and 'nothing_like_it' not in said and '没连上' not in said


# ------------------------------------------------------------------ a save that went through
@pytest.fixture
def settings(app):
    from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout, QWidget
    window = QWidget()
    window.resize(400, 300)
    window.show()
    dialog = QDialog(window)
    dialog.setWindowTitle('应用设置')
    layout = QVBoxLayout(dialog)
    save, other = QPushButton('保存更改'), QPushButton('查看日志')
    save.clicked.connect(dialog.accept)
    layout.addWidget(save)
    layout.addWidget(other)
    dialog.show()
    app.processEvents()
    yield window, dialog
    dialog.close()
    dialog.deleteLater()
    window.close()
    window.deleteLater()
    app.processEvents()


def test_the_press_knows_its_window_was_confirmed_and_closed(app, settings):
    from twobyteasr.app import bunny_ui_control as control
    window, dialog = settings
    result = bt.run_turn(window, [('ui_press', dict(text='保存更改'))])
    press = control.take_press(window)
    assert '：成功' in result.receipts[0] and press.place == ('应用设置', '保存更改') and press.waiting()
    assert _until(app, lambda: not press.waiting(), 2)
    assert press.accepted and press.saves and '「应用设置」' in press.outcome() and '不用再' in press.outcome()
    assert control.take_press(window) is None
    dialog.show()
    app.processEvents()
    bt.run_turn(window, [('ui_press', dict(text='查看日志'))])
    press = control.take_press(window)
    assert press is None or not press.waiting()                        # nothing to wait for: not a save


def test_the_same_save_is_not_asked_for_twice_unless_something_changed(app, settings):
    from twobyteasr.app import bunny_ui_control as control
    window, _ = settings
    progress = bunny_progress.Progress()
    save = [('ui_press', dict(text='保存更改'))]
    assert bunny_progress.saved_already(progress, window, save) == []
    progress.saved.add(('应用设置', '保存更改'))
    assert bunny_progress.saved_already(progress, window, [('ui_snapshot', {}), *save]) == save
    changed = [('ui_set', dict(text='x', value='y')), *save]
    assert bunny_progress.saved_already(progress, window, changed) == [] and not progress.saved
