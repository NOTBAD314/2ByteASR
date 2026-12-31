"""兔白's puppet tools (``app/bunny_puppet_tools.py``) on a page with a puppet that has two faces: what she reads, the
edits as undo steps, and the slow ones told by ``report`` once they are done. The text AI is a stand-in."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.puppet_fakes import quiet_hooks  # noqa: E402,F401
from tests.test_puppet_face_lines import Saying, page  # noqa: E402,F401
from tests.test_puppet_project import data_root  # noqa: E402,F401
from tests.test_w2e_object_mask_and_tracking import await_gui  # noqa: E402
from twobyteasr.app import bunny_puppet_tools as tools, bunny_tools  # noqa: E402
from twobyteasr.puppet import acts  # noqa: E402
from twobyteasr.puppet.clip_binding import binding  # noqa: E402
from twobyteasr.studio import puppet_commands  # noqa: E402


@pytest.fixture
def window(page, monkeypatch):
    monkeypatch.setattr(bunny_tools, '_studio', lambda _window: page)
    monkeypatch.setattr(tools, '_core_state', lambda: 'ready')
    return SimpleNamespace(built_page=lambda name: page if name == 'studio' else None, page=page)


def run(window, name, **args):
    return bunny_tools.TOOLS[name].run(window, args)


def clip_of(page):
    return page.project.video_tracks[1].clips[0]


def test_she_has_them_with_the_right_permissions():
    found = {name: bunny_tools.TOOLS[name] for name in ('puppet_status', 'puppet_import', 'puppet_fit',
                                                         'puppet_follow_speech', 'puppet_auto_faces', 'puppet_face',
                                                         'puppet_clear_faces')}
    assert not found['puppet_status'].edit and all(tool.edit for name, tool in found.items() if name != 'puppet_status')
    assert found['puppet_auto_faces'].paid and not found['puppet_face'].paid
    listed = bunny_tools.describe_for_prompt()
    assert '- puppet_status {}' in listed and '- puppet_face：' in listed


def test_she_reads_the_puppets_their_faces_and_the_speakers(window):
    said = run(window, 'puppet_status')
    clip = clip_of(window.page)
    assert '木偶核心包：已装好' in said and f'clip {clip.id}「兔白」在 V2，0:00.0–0:05.0' in said
    assert '表情：开心(happy)、惊讶(surprised)；跟着说话：没有；表演 0 段' in said
    assert '说话人：兔白（2 句）、旁白（1 句）' in said


def test_the_clip_is_put_over_a_speakers_lines_in_one_undo_step(window):
    page = window.page
    receipt, undo = run(window, 'puppet_fit', speaker='旁白')
    clip = clip_of(page)
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (3600, 4400) and '盖住旁白的 1 句字幕' in receipt
    assert undo.steps == 1 and page.undo_stack.undoText() == '木偶片段对准'
    page.undo_stack.undo()
    assert (clip_of(page).timeline_in_ms, clip_of(page).timeline_out_ms) == (0, 5000)
    with pytest.raises(bunny_tools.ToolError, match='找不到说话人「谁」'):
        run(window, 'puppet_fit', speaker='谁')
    assert run(window, 'puppet_fit', start='0:00', end='0:05').startswith('木偶片段已经是')


def test_faces_are_placed_one_at_a_time_never_over_another_and_cleared(window):
    page = window.page
    receipt, undo = run(window, 'puppet_face', expression='开心', start='0:01', end='0:01.5', strength=.7)
    assert receipt.startswith('放了一段「开心」：0:01.0–0:01.5') and undo.steps == 1
    [act] = acts.listed(binding(clip_of(page).effects))
    assert (act['start_ms'], act['end_ms'], act['expression'], act['strength']) == (1000, 1500, 'happy', .7)
    with pytest.raises(bunny_tools.ToolError, match='已经有一段表演'):
        run(window, 'puppet_face', expression='surprised', start='0:01.2')
    with pytest.raises(bunny_tools.ToolError, match='没有「生气」这个表情'):
        run(window, 'puppet_face', expression='生气', start='0:03')
    run(window, 'puppet_face', expression='surprised', start='0:03')
    receipt, undo = run(window, 'puppet_clear_faces', start='0:02.5', end='0:04')
    assert receipt.startswith('清掉了 1 段') and len(acts.listed(binding(clip_of(page).effects))) == 1
    assert run(window, 'puppet_clear_faces', start='0:04.9') == '这段时间里没有表演，不用清'


def test_what_is_written_later_is_not_started_where_the_user_locked_the_film(window, monkeypatch):
    from twobyteasr.providers import ai_providers, llm_config
    from twobyteasr.timeline import ai_review
    page, lock = window.page, dict(edit='e1', start_ms=4500, end_ms=6000, what='放大')
    monkeypatch.setattr(ai_review, 'stretches', lambda _project: [lock])
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda settings, stage: False)
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage: pytest.fail('asked the AI all the same'))
    before = page.undo_stack.count()
    for name, args in (('puppet_follow_speech', dict(speaker='兔白')), ('puppet_auto_faces', {})):
        with pytest.raises(bunny_tools.ToolError, match='4.5–6.0 秒的「放大」.*解锁'):
            run(window, name, **args)
        assert not getattr(page, tools.WATCH, None) and page.undo_stack.count() == before
    lock.update(start_ms=5000)                          # the puppet is gone by then
    assert run(window, 'puppet_follow_speech', speaker='兔白').startswith('开始让木偶跟着兔白的字幕说话')
    await_gui(lambda: tools.report(page), seconds=30)


def test_a_lock_set_while_the_ai_is_at_work_holds_for_what_it_writes_then(window, monkeypatch):
    """2026-12-23: only the start was asked about; the answer was written whatever had been locked since."""
    from contextlib import contextmanager
    from twobyteasr.providers import ai_providers, llm_config
    from twobyteasr.studio import puppet_import
    from twobyteasr.studio.puppet_commands import LOCKED
    from twobyteasr.timeline import ai_review, ai_review_commands
    page, asked = window.page, []

    @contextmanager
    def broken(project, stack):
        assert project is page.project and stack is page.undo_stack
        before = stack.index()
        yield
        asked.append(stack.index() - before)
        stack.undo()
        raise ai_review.Locked('用户锁住了')
    monkeypatch.setattr(ai_review_commands, 'held', broken)
    ai = Saying({'faces': [{'cue_id': 'c1', 'expression': 'surprised', 'strength': .9}]})
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda settings, stage: False)
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage: ai)
    before = binding(clip_of(page).effects)
    run(window, 'puppet_auto_faces')
    told = []
    await_gui(lambda: told.extend(tools.report(page) or ()) or told, seconds=20)
    assert told == [LOCKED] and asked == [1] and binding(clip_of(page).effects) == before

    monkeypatch.setattr(puppet_import, '_put', lambda page, made, name: page.undo_stack.push(
        puppet_commands.set_puppet_command(page.project, page.project.video_tracks[1].id, clip_of(page).id, None, '放角色')))
    monkeypatch.setattr(puppet_import, '_check_engine', lambda: None)
    monkeypatch.setattr(puppet_import, 'read', lambda path: (SimpleNamespace(name='角色'), False))
    monkeypatch.setattr(puppet_import, 'filed', lambda *_args: SimpleNamespace(notes=[]))
    placed = []
    assert puppet_import.import_file(page, 'x.psd', done=placed.append, write=tools._kept(page))
    await_gui(lambda: placed, seconds=20)
    assert placed == [''] and asked == [1, 1] and binding(clip_of(page).effects) == before
    assert LOCKED in tools._told(page, dict(kind='made', clip=''), None)[0]


def test_the_speech_and_the_ai_faces_are_told_when_they_are_done(window, monkeypatch):
    from twobyteasr.providers import ai_providers, llm_config
    page = window.page
    assert run(window, 'puppet_follow_speech', speaker='兔白').startswith('开始让木偶跟着兔白的字幕说话')
    await_gui(lambda: tools.report(page), seconds=30)
    assert binding(clip_of(page).effects)['speech']['speaker'] == 'S00' and not getattr(page, tools.WATCH)

    ai = Saying({'faces': [{'cue_id': 'c1', 'expression': 'surprised', 'strength': .9}]})
    monkeypatch.setattr(llm_config, 'text_ai_key_missing', lambda settings, stage: False)
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage: ai)
    assert '用小兔纸的 Key' in run(window, 'puppet_auto_faces')
    told = []
    await_gui(lambda: told.extend(tools.report(page) or ()) or told, seconds=20)
    assert told[0].startswith('排了 1 段表情') and [row['mine'] for row in __import__('json').loads(
        ai.asked[0][0][1]['content'])['lines']] == [True, True, False]       # the clip speaks with 兔白 now
    [act] = acts.listed(binding(clip_of(page).effects))
    assert (act['start_ms'], act['end_ms'], act['expression']) == (1800, 2800, 'surprised')
    assert run(window, 'puppet_follow_speech', off=True)[0].startswith('清掉了木偶的说话动作')


def test_without_the_pack_or_a_file_she_says_so(window, monkeypatch, tmp_path):
    from twobyteasr.app import bunny_permissions
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, folders=[str(tmp_path)]))
    with pytest.raises(bunny_tools.ToolError, match='nope.psd」这个文件'):
        run(window, 'puppet_import', path=str(tmp_path / 'nope.psd'))
    picture = tmp_path / 'a.png'
    picture.write_bytes(b'x')
    with pytest.raises(bunny_tools.ToolError, match='单张图片先放上时间轴'):
        run(window, 'puppet_import', path=str(picture))
    monkeypatch.setattr(tools, '_core_state', lambda: 'unavailable')
    with pytest.raises(bunny_tools.ToolError, match='这个版本没有木偶核心包'):
        run(window, 'puppet_import', path=str(picture))
    assert '还没装' not in run(window, 'puppet_status') and '木偶用不了' in run(window, 'puppet_status')
