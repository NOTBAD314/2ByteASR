"""Studio translation must honour the current locks, including while requests are running."""
from copy import deepcopy
import json

import pytest

from twobyteasr.studio import translation_actions as actions
from twobyteasr.subtitle_rules import subtitle_translation as st
from .test_translation_failure_window import _project, _run, _settle, _window, service, workbench  # noqa: F401


@pytest.mark.parametrize('scope', ['all', 'pending'])
def test_only_unlocked_cues_are_requested_and_written(scope, service, workbench):
    page = workbench(_project(3))
    page.timeline.locked_speakers.add('S01')
    dialog = _window(page, scope)
    _run(dialog)
    assert service.asked == {'c0', 'c2'}
    assert all(row['id'] != 'c1' for body in service.bodies for row in body['lines'])
    assert set(st.records_of(page.project)) == service.asked
    assert set(page.project.generation_metadata[st.RENDER_KEY]) == service.asked
    assert dialog.status.text() == '跳过锁定的字幕 1 条，未发送。'
    page.undo_stack.undo()
    assert not st.records_of(page.project)
    page.undo_stack.redo()
    assert set(st.records_of(page.project)) == service.asked


def test_translation_lock_prevents_any_request_or_step(service, workbench):
    page = workbench(_project(3))
    dialog = _window(page, 'all')
    page.project.studio_state['locked_speakers'] = ['translation']
    before, steps = st.snapshot(page.project), page.undo_stack.count()
    _run(dialog)
    assert '已锁定' in dialog.status.text()
    assert not actions.retranslate_cue(page, 'c0', provider=service, sync=True)
    assert not service.sent
    assert st.snapshot(page.project) == before and page.undo_stack.count() == steps


def test_lock_while_waiting_protects_failed_and_successful_results(service, workbench):
    page = workbench(_project(3))
    dialog = _window(page, 'all')
    service.drop = {'c0'}
    dialog.start_button.click()
    page.timeline.locked_speakers.add('S00')
    _settle(dialog)
    assert service.asked == {'c0', 'c1', 'c2'}
    assert set(st.records_of(page.project)) == {'c1'}
    assert set(page.project.generation_metadata[st.RENDER_KEY]) == {'c1'}
    assert dialog._result.discarded == {'c0': 'locked', 'c2': 'locked'}
    assert dialog.status.text() == '跳过锁定的字幕 2 条，翻译期间已锁定，未写入。'


def test_lock_after_response_protects_manual_suggestions(service, workbench):
    project = _project(3)
    st.set_manual(project, 'c1', '人工确认的译文')
    page = workbench(project)
    dialog = _window(page, 'all')
    _run(dialog)
    assert 'c1' in dialog._result.suggestions
    page.timeline.locked_speakers.add('S01')
    before, steps = st.snapshot(page.project), page.undo_stack.count()
    dialog.accept_suggestions_button.click()
    assert '锁住的 1 条没有改动' in dialog.status.text()
    assert st.snapshot(page.project) == before and page.undo_stack.count() == steps


def test_writeback_checks_saved_locks_even_without_a_window(service):
    project = _project(3)
    response = st.translate(project, None, service, target='zh-Hans')
    project.studio_state['locked_speakers'] = ['translation']
    before = deepcopy(project.generation_metadata)
    assert st.apply_translation_result(project, response)[0] == st.snapshot(project)
    assert response.discarded == dict.fromkeys(service.asked, 'locked')
    assert project.generation_metadata == before


def test_single_request_omits_live_track_and_saved_individual_locks(service, workbench):
    project = _project(4, c1='内緒の話です', c2='秘密の場所です')
    st.set_manual(project, 'c2', '只保留在本机的内容')
    page = workbench(project)
    page.timeline.locked_speakers.add('S01')
    page.project.studio_state['locked_cue_ids'] = ['c2']
    assert actions.retranslate_cue(page, 'c0', provider=service, sync=True)
    assert service.asked == {'c0'}
    for body in service.bodies:
        assert [(row['id'], row['translate']) for row in body['lines']] == [('c0', True), ('c3', False)]
        assert body['lines'][1]['gap_before']
        request = json.dumps(body, ensure_ascii=False)
        assert not any(text in request for text in ('内緒の話です', '秘密の場所です', '只保留在本机的内容'))


def test_locked_ids_are_excluded_from_retries_and_the_context_cache(service):
    project = _project(3)
    cache = {}
    st.translate(project, ['c0'], service, target='zh-Hans', cache=cache)
    assert any(row['id'] == 'c1' for row in service.bodies[-1]['lines'])
    project.studio_state['locked_cue_ids'] = ['c1']
    service.bodies.clear()
    service.drop = {'c0'}
    response = st.translate(project, None, service, target='zh-Hans', cache=cache,
                            retry_wait=lambda _seconds: True)
    assert response.requested == ('c0', 'c2') and len(service.bodies) >= 2
    assert all(row['id'] != 'c1' for body in service.bodies for row in body['lines'])
