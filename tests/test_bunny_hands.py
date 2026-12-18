"""No authority from unrelated receipts, changed selections or duplicate writes."""
from types import SimpleNamespace
import pytest
from twobyteasr.app import bunny_hands as hands, bunny_lines, bunny_progress, bunny_permissions


def test_only_one_script_creation_per_question():
    assert bunny_progress.key('propose_change',dict(kind='script',code='v1')) == bunny_progress.key(
        'propose_change',dict(kind='script',code='v2'))


def test_read_receipt_does_not_prove_an_edit():
    chat=SimpleNamespace(_progress=bunny_progress.Progress(),action_log=[],_pending_edits=[],_undo_batch=[])
    chat._progress.done_keys.add(('open_page','{}'))
    reply=SimpleNamespace(lines=['出点从 0:18 挪到 0:21 了。'],tools=[],detail=[])
    assert bunny_lines.unsupported(chat,reply)
    chat._progress.done_keys.add(('set_in_out','{}'))
    assert not bunny_lines.unsupported(chat,reply)


def test_only_changed_snapshot_content_is_new_information():
    progress=bunny_progress.Progress()
    assert progress.observe(['- ui_snapshot()：成功。\ne1 按钮「刷新」'],'home')
    assert progress.observe(['- ui_snapshot()：成功。\ne4 按钮「刷新」'],'home')
    assert not progress.observe(['- ui_snapshot()：成功。\ne7 按钮「刷新」'],'home')


def test_model_budget_and_waiting(monkeypatch):
    now=[100.]
    monkeypatch.setattr(bunny_progress.time,'monotonic',lambda:now[0])
    tracker=bunny_progress.Progress()
    tracker.begin()
    now[0]+=10
    tracker.end()
    now[0]+=300
    assert tracker.left()==470
    for _ in range(23):
        tracker.begin()
        tracker.end()
    with pytest.raises(TimeoutError):
        tracker.begin()


@pytest.mark.parametrize('method,args',[
    ('apply_cut_sheet',{'action':'apply'}),('export_video',{}),('puppet_import_asset',{}),
    ('puppet_bind_speech_animation',{'remove':True}),('start_recognition',{}),
    ('run_edit_plan',{'steps':[{'action':'delete'}]})])
def test_studio_write_and_delete_require_explicit_click(method,args):
    with pytest.raises(PermissionError):
        hands.check_mcp(method,args,dict(bunny_permissions.DEFAULTS,level='auto',allow_paid=True))



def test_word_replacement_must_keep_the_rest_of_the_line():
    from twobyteasr.app.bunny_subtitle_tools import _check_word_change
    from twobyteasr.app.bunny_tools import ToolError
    question='第四句的「小乔」是錯字，改成「小桥」。'
    with pytest.raises(ToolError,match='replace_text'):
        _check_word_change(question,'前面有一座小乔','小桥')
    _check_word_change(question,'前面有一座小乔','前面有一座小桥')
    _check_word_change('把第 4 条改成「小桥」','前面有一座小乔','小桥')


def test_unrelated_chapter_is_not_evidence_of_changed_text_or_timing():
    chat=SimpleNamespace(_progress=bunny_progress.Progress(),action_log=[],_pending_edits=[],_undo_batch=[object()])
    chat._progress.done_keys.add(('local_mcp','{"name":"apply_chapters"}'))
    for line in ('好，第 5 条原文换成「过桥扎营」了～','第 3 句推后了 300 毫秒。'):
        assert bunny_lines.unsupported(chat, SimpleNamespace(lines=[line],tools=[],detail=[]))


def test_guide_does_not_announce_a_change(monkeypatch):
    monkeypatch.setattr(bunny_permissions,'load',lambda:dict(level='guide'))
    assert bunny_lines.guide_promise('好嘞，第三句原文改成「到了」～')


def test_cut_preview_does_not_authorize_writing_the_sheet():
    assert hands.risk('apply_cut_sheet',{'action':'preview'})=='read'
    assert hands.risk('apply_cut_sheet',{'action':'apply'})=='always'


def test_next_line_uses_verified_number_and_unchanged_project(monkeypatch):
    from twobyteasr.app import bunny_tools
    context=('studio', 987, (), 1)
    previous=bunny_progress.Progress(cue_anchor=(context,4))
    relative=bunny_progress.relative_target('再把下一条改成「过桥扎营」。',previous)
    assert relative==(context,5)
    chat=SimpleNamespace(_progress=bunny_progress.Progress(relative=relative),window_=object())
    monkeypatch.setattr(bunny_tools,'edit_context',lambda window:context)
    with pytest.raises(bunny_tools.ToolError):
        bunny_progress.validate_relative(chat,'edit_cue',dict(number=6))
    bunny_progress.validate_relative(chat,'edit_cue',dict(number=5))
    monkeypatch.setattr(bunny_tools,'edit_context',lambda window:('studio',987,(),2))
    with pytest.raises(bunny_tools.ToolError):
        bunny_progress.validate_relative(chat,'edit_cue',dict(number=5))


def test_what_she_says_when_she_stops_names_no_tool_and_knows_done_from_stuck():
    said=[]
    chat=SimpleNamespace(_undo_batch=[],_history=[],_set_busy=lambda on:None,_clear_thinking=lambda:None,
                         _reply_turn=lambda reply:{},say=lambda reply:said.append(reply.lines[0]))
    chat._progress=bunny_progress.Progress(completed=['第 3 句推后 0.3 秒'])
    bunny_progress.stalled(chat)
    chat._progress=bunny_progress.Progress(failed=['没做成。没有找到这样的工具；names 填工具名'])
    bunny_progress.stalled(chat)
    chat._progress=bunny_progress.Progress(failed=['没做成。这条字幕锁住了'])
    bunny_progress.stalled(chat)
    assert said[0]=='先做到这。 前面做好的：第 3 句推后 0.3 秒。'
    assert '没进展' in said[1] and 'names' not in said[1] and '有一步没做成' in said[1]
    assert said[2].endswith('没做成。这条字幕锁住了。')
