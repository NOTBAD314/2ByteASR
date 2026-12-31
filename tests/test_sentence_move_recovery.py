"""Sentence recommendations own a different retry scope than word edits."""
import json
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest

from tests.test_proofread_blocks import APP, opened, texts
from twobyteasr.glossary import proofread_moves as moves, studio_glossary_service as service
from twobyteasr.glossary.terminology import GlossarySnapshot
from twobyteasr.providers import ai_providers
from twobyteasr.recognition.service import CancellationToken, CancelledError


@pytest.fixture
def wire(monkeypatch):
    state = SimpleNamespace(replies=[], posts=[], words=[], requests=[])

    def complete(messages, **options):
        assert options['stage'] == 'studio_proofread_sentences'
        state.requests.append(tuple(message['content'] for message in messages))
        state.posts.append(messages[-1]['content'])
        reply = state.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply() if callable(reply) else reply

    def preview(project, ids, *args, **kwargs):
        state.words.append(list(ids))
        return service.GlossaryReviewPreview((), dict(successful_cues=len(ids)))

    import subtitle_core
    monkeypatch.setattr(subtitle_core, 'RUNTIME_SETTINGS', {})
    monkeypatch.setattr(moves, 'BATCH', 1)
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda *_: SimpleNamespace(complete=complete))
    monkeypatch.setattr(service, 'preview_glossary_correction', preview)
    return state


LINES = [('a', 'S', 0, 900, '真的嗎'), ('b', 'S', 1000, 1800, '真的嗎')]
EMPTY = '{"moves":[]}'


def drop(n):
    return dict(line=n, kind='drop', why='疑似片尾套话')


def test_owned_parts_and_wrapped_answer(wire):
    wire.replies = ['<think>{"moves":[{"line":9}]}</think>\n```json\n' + EMPTY + '\n```', '{"moves":[']
    found, errors = moves.ask(LINES, {}, CancellationToken())
    assert not found and len(wire.posts) == 2 and len(errors) == 1
    assert errors.completed == {'a'} and errors.retryable == {'b'}


@pytest.mark.parametrize('bad', [[drop(True)], [drop(1), drop(1)], [drop(30)],
                                  [dict(drop(1), why='<think>推理</think>')]])
def test_ambiguous_line_never_supplies_a_deletion_or_hides_another_success(wire, monkeypatch, bad):
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [json.dumps({'moves': [*bad, drop(2)]})]
    found, failed = moves.ask(LINES, {}, CancellationToken())
    assert set(found) == {'b'} and failed.retryable == {'a'}
    assert failed.completed == {'b'} and len(wire.posts) == 1


def test_in_flight_timeout_is_not_a_new_smaller_request(wire):
    wire.replies = [TimeoutError(), EMPTY]
    _, failed = moves.ask(LINES, {}, CancellationToken())
    assert failed.uncertain == {'a'} and not failed.retryable
    assert failed.completed == {'b'} and len(wire.posts) == 2


def test_last_late_answer_is_cancelled(wire):
    token = CancellationToken()

    def late():
        token.cancel()
        return EMPTY

    wire.replies = [late]
    with pytest.raises(CancelledError):
        moves.ask(LINES[:1], {}, token)
    assert len(wire.posts) == 1


def settle(page):
    for _ in range(600):
        APP.processEvents()
        if page._worker is None:
            return
        QTest.qWait(10)
    pytest.fail('Review did not settle')


def test_real_page_empty_success_partial_retry_is_sentence_only(opened, wire, monkeypatch):
    page, project = opened
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    original = texts(project)
    for key in ('a', 'b'):
        row = page._by_id[key]
        row['moves'] = [moves._move('drop', row['base'], '上一次', ai=True)]
    reviewed = moves._move('join', page._by_id['a']['base'], '已保留', ai=True, next='b')
    reviewed['reviewed'] = True
    page._by_id['a']['moves'].append(reviewed)
    wire.replies = [EMPTY, '{"moves":[', json.dumps(dict(moves=[drop(3)]))]
    page._run(True, {'a', 'b', 'c'})
    settle(page)
    assert page._by_id['a']['moves'] == [reviewed]
    assert page._by_id['b']['moves'][0]['why'] == '上一次'
    assert page._by_id['c']['moves'][0]['kind'] == 'drop'
    assert page.ai_review_outcome == 'partial'
    assert page.retry_ai_button.isVisibleTo(page)
    assert len(wire.posts) == 3 and len(wire.words) == 1
    assert texts(project) == original
    wire.replies = [EMPTY]
    monkeypatch.setattr(page, '_show_menu', lambda menu, pos: menu.actions()[0].trigger())
    page.retry_ai_button.click()
    settle(page)
    assert not page._by_id['b']['moves'] and page._by_id['a']['moves'] == [reviewed]
    assert page._by_id['c']['moves'][0]['kind'] == 'drop'
    assert len(wire.posts) == 4 and len(wire.words) == 1
    assert wire.posts[-1].split('|')[-1] == original[1] and '\n' not in wire.posts[-1]
    assert not page.retry_ai_button.isVisibleTo(page)
    assert texts(project) == original and page._live_stack().count() == 0


def test_retry_rechecks_version_lock_hidden_and_blank(opened, wire, monkeypatch):
    page, project = opened
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    wire.replies = [''] * 6
    page._run(True, {'a', 'b', 'c', 'd', 'e', 'f'})
    settle(page)
    assert len(wire.posts) == 6
    page._cue_versions['a'] = page._cue_versions.get('a', 0) + 1
    project.studio_state['locked_cue_ids'] = ['b']
    page._hidden_speakers = {'S2'}
    project.cues[3].text = ''
    project.cues[4].start_ms += 1
    wire.replies = [EMPTY]
    monkeypatch.setattr(page, '_show_menu', lambda menu, pos: menu.actions()[0].trigger())
    page.retry_ai_button.click()
    settle(page)
    assert len(wire.posts) == 7 and len(wire.words) == 1
    assert wire.posts[-1].split('|')[-1] == project.cues[-1].text and '\n' not in wire.posts[-1]
    assert project.cues[3].text == ''


def test_cancellation_keeps_finished_batch_and_retries_only_unsent_suffix(opened, wire, monkeypatch):
    from threading import Event
    page, project = opened
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    original = texts(project)
    entered, release = Event(), Event()

    def in_flight():
        entered.set()
        assert release.wait(5)
        return json.dumps(dict(moves=[drop(2)]))

    wire.replies = [json.dumps(dict(moves=[drop(1)])), in_flight]
    page._run(True, {'a', 'b', 'c'})
    try:
        for _ in range(250):
            APP.processEvents()
            if entered.is_set() and page._by_id['a'].get('moves'):
                break
            QTest.qWait(10)
        assert entered.is_set() and page._by_id['a']['moves'][0]['kind'] == 'drop'
        page._cancel_run()
    finally:
        release.set()
        settle(page)
    assert set(page._pending_sentences) == {'c'} and page._uncertain_sentences == {'b'}
    assert not page._by_id['b'].get('moves') and len(wire.posts) == 2
    wire.replies = [EMPTY]
    monkeypatch.setattr(page, '_show_menu', lambda menu, pos: menu.actions()[0].trigger())
    page.retry_ai_button.click()
    settle(page)
    assert len(wire.posts) == 3 and len(wire.words) == 1
    assert wire.posts[-1].split('|')[-1] == original[2] and '\n' not in wire.posts[-1]
    assert page._by_id['a']['moves'][0]['kind'] == 'drop'
    assert not page._pending_sentences and page._uncertain_sentences == {'b'}
    assert texts(project) == original


def test_word_only_action_cannot_repeat_sentence_requests(opened, wire, monkeypatch):
    page, _ = opened
    page._snapshot = GlossarySnapshot()
    page._library_ids = page._selected_ids()
    wire.replies = [EMPTY, '']
    page._run(True, {'a', 'b'})
    settle(page)
    assert set(page._pending_sentences) == {'b'}
    page._failed_review_targets = {'a'}
    monkeypatch.setattr(page, '_show_menu', lambda menu, pos: menu.actions()[1].trigger())
    page.retry_ai_button.click()
    settle(page)
    assert len(wire.posts) == 2 and wire.words == [['a', 'b'], ['a']]
    assert set(page._pending_sentences) == {'b'} and not page._failed_review_targets
    assert page.retry_ai_button.isVisibleTo(page)


def settings(base='http://127.0.0.1:1234/v1', **extra):
    from twobyteasr.providers.asr_provider_snapshot import ProviderSnapshot
    endpoint = dict(provider='lmstudio', protocol='openai_compatible_chat', model='qwen3.5',
                    base_url=base, url=base + '/chat/completions')
    endpoint.update(extra)
    return ProviderSnapshot('lmstudio', 'test', 'v1', 'qwen3.5', 'http', 'openai_compatible', 'test',
                            'openai_compatible_chat', ('text',), role='polish',
                            _endpoint=tuple(endpoint.items())).execution_settings()


def too_large():
    return ai_providers.AIProviderError('context length exceeded', category='request_too_large')


def test_only_confirmed_local_context_rejection_splits_and_keeps_ownership(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 4)
    lines = [(str(i), 'S', i * 900, i * 900 + 800, '重复台词') for i in range(6)]
    wire.replies = [too_large(), EMPTY, too_large(), json.dumps({'moves': [drop(3)]}), '', EMPTY]
    found, report = moves.ask(lines, settings(), CancellationToken())
    labels = [[int(s.split('|')[0]) for s in post.splitlines()] for post in wire.posts]
    assert labels == [[1, 2, 3, 4, 5, 6], [1, 2], [3, 4], [3], [4], [1, 2, 3, 4, 5, 6]]
    assert len(set(wire.requests)) == len(wire.posts)
    sizes = [sum(map(len, r)) for r in wire.requests]
    assert sizes[0] > max(sizes[1:3]) and sizes[2] > max(sizes[3:5])
    assert set(found) == {'2'} and report.retryable == {'3'}
    assert report.completed == {'0', '1', '2', '4', '5'}
    assert not report.uncertain and len(report) == 1


@pytest.mark.parametrize('config', [settings('https://example.invalid/v1'),
                                    settings(url='https://example.invalid/v1/chat/completions'),
                                    settings(api_key='fixture'), {}])
def test_nonlocal_or_unknown_never_fans_out(wire, monkeypatch, config):
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [too_large()]
    _, report = moves.ask(LINES, config, CancellationToken())
    assert report.retryable == {'a', 'b'} and len(wire.posts) == 1


def test_split_depth_is_bounded_even_if_no_request_will_fit(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 32)
    lines = [(str(i), 'S', i * 1000, i * 1000 + 900, '甲') for i in range(32)]
    wire.replies = [too_large() for _ in range(31)]
    _, report = moves.ask(lines, settings(), CancellationToken())
    assert len(wire.posts) == len(set(wire.posts)) == 15
    assert not report.completed and report.retryable == {s[0] for s in lines}


def test_cancel_between_halves_never_resends(wire, monkeypatch):
    token = CancellationToken()
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [too_large(), EMPTY, EMPTY]
    done = set()

    def first(found, result):
        done.update(result.completed)
        token.cancel()

    with pytest.raises(CancelledError):
        moves.ask(LINES, settings(), token, on_batch=first)
    assert done == {'a'} and len(wire.posts) == 2


def test_account_refusal_stops_new_requests(wire):
    refused = ai_providers.AIProviderError('rejected', category='quota_exhausted')
    refused.status_code = 402
    wire.replies = [refused, EMPTY]
    _, report = moves.ask(LINES, settings(), CancellationToken())
    assert report.retryable == {'a', 'b'} and len(wire.posts) == 1


def test_single_owner_only_drops_context_once(wire):
    wire.replies = [too_large(), too_large(), EMPTY]
    _, report = moves.ask(LINES, settings(), CancellationToken())
    assert [len(post.splitlines()) for post in wire.posts] == [2, 1, 2]
    assert report.retryable == {'a'} and report.completed == {'b'}
    assert len(set(wire.requests)) == 3


def test_local_transport_timeout_never_shrinks(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [ai_providers.AIProviderError('context length exceeded', category='read_idle_timeout')]
    _, report = moves.ask(LINES, settings(), CancellationToken())
    assert report.uncertain == {'a', 'b'} and len(wire.posts) == 1


def join(n):
    return dict(line=n, kind='join', why='一句分成两条')


def test_shrunk_join_requires_both_lines_in_this_request(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [too_large(), json.dumps({'moves': [join(1)]}), EMPTY]
    found, report = moves.ask(LINES, settings(), CancellationToken())
    assert not found and report.retryable == {'a'} and report.completed == {'b'}
    assert [len(post.splitlines()) for post in wire.posts] == [2, 1, 1]


def test_context_line_can_be_read_for_join_but_is_not_a_target(wire):
    wire.replies = [json.dumps({'moves': [join(1), drop(2)]}), EMPTY]
    found, report = moves.ask(LINES, settings(), CancellationToken())
    assert set(found) == {'a'} and found['a'][0]['next'] == 'b'
    assert not report and report.completed == {'a', 'b'}


def test_valid_global_id_not_in_child_cannot_clear_another_line(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 4)
    lines = [(str(i), 'S', i * 900, i * 900 + 800, '重复台词') for i in range(1, 5)]
    wire.replies = [too_large(), json.dumps({'moves': [drop(4), drop(1)]}), EMPTY]
    found, report = moves.ask(lines, settings(), CancellationToken())
    assert set(found) == {'1'} and report.retryable == {'2'}
    assert report.completed == {'1', '3', '4'}


@pytest.mark.parametrize('changed', ['a', 'b'])
def test_unsynced_live_caption_blocks_join_and_preserves_old_remarks(opened, changed):
    page, project = opened
    lines = moves.request_lines(page, ['a', 'b'])
    sent = {row[0]: row[-1] for row in lines}
    row = page._by_id['a']
    old = moves._move('drop', row['base'], '原有建议', ai=True)
    row['moves'] = [old]
    next(cue for cue in project.cues if cue.id == changed).text = '刚在工作台手动改过'
    result = moves.read_reply([join(1)], lines, range(2))
    count = moves.show(page, {key: [m] for key, m in result}, sent, ['a'], inputs=lines)
    assert count == 0 and row['moves'] == [old]


@pytest.mark.parametrize('words,anchors', [('往左走往左走等一下', ['往左走']),
                                          ('开开开开开停下来', ['开开开']),
                                          ('先打完往左走往左走再转弯', ['先打完', '往左走']),
                                          ('先打完下一局再来', ['先打完', '不存在'])])
def test_ambiguous_or_missing_anchor_never_yields_a_partial_cut(wire, words, anchors):
    wire.replies = [json.dumps(dict(moves=[dict(kind='cut', line=1, why='分句', at=anchors)]))]
    found, report = moves.ask([('a', 'S', 0, 1000, words)], settings(), CancellationToken())
    assert not found and report.retryable == {'a'}


def test_repeated_anchor_sequence_can_identify_one_ordered_split():
    assert moves._places('往左走往左走等一下', ['往左走', '往左走']) == [3, 6]


@pytest.mark.parametrize('begin,end,valid', [(900, 1600, True), (899, 1600, False),
                                            (500, 500, False), (0, 800, False), (1901, 2700, False)])
def test_join_needs_ordered_disjoint_adjacent_audio(wire, monkeypatch, begin, end, valid):
    monkeypatch.setattr(moves, 'BATCH', 2)
    lines = [LINES[0], ('b', 'S', begin, end, '下一句')]
    wire.replies = [json.dumps(dict(moves=[join(1)]))]
    found, report = moves.ask(lines, settings(), CancellationToken())
    assert bool(found) == valid and report.retryable == (set() if valid else {'a'})


def test_new_intervening_cue_blocks_stale_page_join(opened):
    from twobyteasr.projects.studio_project import StudioCue
    page, project = opened
    lines = moves.request_lines(page, ['a', 'b'])
    found = {key: [m] for key, m in moves.read_reply([join(1)], lines, range(2))}
    project.cues.append(StudioCue('insert', 1501, 1549, '哎', speaker_id='S1'))
    assert moves.show(page, found, {r[0]: r[-1] for r in lines}, {'a'}, inputs=lines) == 0
    assert not page._by_id['a'].get('moves')


@pytest.mark.parametrize('status,warm', [(200, False), (503, True), (500, True), (400, True)])
def test_real_broker_has_no_extra_readiness_or_repeat(monkeypatch, status, warm):
    from tests.test_p8_local_chain import response
    from twobyteasr.providers import llm_config, network_policy
    from twobyteasr.providers.asr_provider_snapshot import snapshot_in_settings
    config = settings(f'http://127.0.0.1:1234/fixture-{status}/v1', api_key='')
    snapshot = snapshot_in_settings(config)
    calls = []

    def post(url, **kwargs):
        body = kwargs['json']
        calls.append((url, body))
        assert 'Authorization' not in kwargs['headers']
        if warm and len(calls) == 2 and status >= 400:
            error = {'message': 'unavailable'}
            if status == 400:
                error = {'code': 'context_length_exceeded', 'message': 'context length exceeded'}
            return response(url, {'error': error}, status)
        return response(url, {'choices': [{'finish_reason': 'stop', 'message': {'content': EMPTY}}]})

    monkeypatch.setattr(llm_config, 'read_scoped_api_key', lambda *a, **k: ('', 'fixture'))
    monkeypatch.setattr(network_policy, 'post', post)
    if warm:
        client = ai_providers.provider_for_stage(config, 'polish')
        client.complete([dict(role='user', content='fixture warmup')], stage='studio_proofread_sentences',
                        _timeout_policy=snapshot.timeout_policy, json_schema=moves.SCHEMA)
        assert len(calls) == 1 and calls[0][1]['messages'][-1]['content'] == 'fixture warmup'
    found, report = moves.ask(LINES, config, CancellationToken(), project_id=f'fixture-{status}')
    business = calls[int(warm):]
    assert len(business) == (3 if status == 400 else 1), (len(calls), list(report))
    assert all(url == snapshot.endpoint()['url'] and 'tools' not in body and 'tool_choice' not in body
               and body['response_format']['type'] == 'json_schema' for url, body in business)
    assert all(len(body['messages']) == 2 and body['messages'][0]['role'] == 'system' for _, body in business)
    assert not found and not report.retryable
    if status >= 500:
        assert report.uncertain == {'a', 'b'} and not report.completed
    else:
        assert report.completed == {'a', 'b'} and not report.uncertain


def test_transient_is_not_proof_that_no_work_was_done(wire, monkeypatch):
    monkeypatch.setattr(moves, 'BATCH', 2)
    wire.replies = [ai_providers.AIProviderError('retry later', category='transient')]
    _, report = moves.ask(LINES, settings(), CancellationToken())
    assert len(wire.posts) == 1 and report.uncertain == {'a', 'b'} and not report.retryable
