"""Exercise the real Studio review and cut request paths against loopback only."""
import copy
import json
import queue
from types import SimpleNamespace

import pytest

from scripts.fault_ai_service import FaultAIService
from twobyteasr.providers import ai_journal
from twobyteasr.providers.provider_service import ProviderService


@pytest.fixture
def service(tmp_path, monkeypatch):
    local = FaultAIService()
    monkeypatch.setattr(ai_journal, 'path', lambda: tmp_path / 'review.sqlite3')
    for name, value in local.environment().items():
        monkeypatch.setenv(name, value)
    try:
        yield local
    finally:
        local.close()


@pytest.mark.parametrize('count,stop_after', [(2, 1), (6, 4)])
def test_stopped_proofread_only_asks_for_the_rest(service, monkeypatch, count, stop_after):
    import subtitle_core  # load the facade before its reexports
    from tests.test_current_glossary_reproofread import project, snapshot
    from twobyteasr.glossary.studio_glossary_service import preview_glossary_correction
    from twobyteasr.recognition.service import CancellationToken, CancelledError
    from twobyteasr.subtitle_rules import polishing

    def answer(messages, _name):
        cues = json.loads(next(m['content'] for m in messages if m['role'] == 'user'))['cues']
        return json.dumps(dict(checked_ids=[row['id'] for row in cues], cues=[]))

    service.answer = answer
    monkeypatch.setattr(polishing, 'correction_batches', lambda rows: [[row] for row in rows])
    monkeypatch.setattr(subtitle_core, 'PARALLEL_CLOUD_BATCHES', False)
    def fixture():
        from twobyteasr.projects.studio_project import StudioCue
        page = project()
        for i, text in enumerate(['先把这一层打完', '等一下再开门', '他站在桥的后面', '今天就先到这里'][:count-2], 2):
            page.cues.append(StudioCue(f'c{i}', i*1100, i*1100+900, text, original_text=text, speaker_id='S01'))
        return page

    film = fixture()
    original = [c.text for c in film.cues]
    token = CancellationToken()

    def review(owner, stop=False):
        def progress(done, total):
            if stop and done == stop_after:
                token.cancel()
        return preview_glossary_correction(owner, [c.id for c in owner.cues], snapshot(), service.settings(),
                                           cancel_token=token if stop else None, progress=progress, write_diagnostic=False)

    with pytest.raises(CancelledError):
        review(film, stop=True)
    assert service.came == stop_after
    # Reopen the journal; no in-memory answer may be required.
    ai_journal._books.pop(str(ai_journal.path()), None)
    for _ in range(3):
        result = review(copy.deepcopy(film))
        assert result.receipt['successful_cues'] == count, result.receipt['request_errors']
        assert service.came == count
    assert all(row['came'] == 1 for row in service.ledger.values())
    other = fixture()
    assert other.project_id != film.project_id
    assert review(other).receipt['successful_cues'] == count
    assert service.came == 2 * count
    assert [c.text for c in film.cues] == original
    assert film.project_id.encode() not in ai_journal.path().read_bytes()


def test_an_empty_highlight_list_is_a_valid_answer_for_this_project(service):
    from tests.test_ai_questions_once import project
    from twobyteasr.studio.studio_highlight_analyzer import LocalCandidate, rank_candidates_with_llm
    service.answer = lambda *_: '{"candidates":[]}'
    film = project()
    for owner in (film, film, copy.deepcopy(film)):
        candidate = LocalCandidate(0, 4000, .9, ['字幕'], quotes=[owner.cues[0].text])
        assert not rank_candidates_with_llm(owner, [candidate], runtime_settings=service.settings())
    assert service.came == 1
    film.project_id = 'different-film'
    candidate = LocalCandidate(0, 4000, .9, ['字幕'], quotes=[film.cues[0].text])
    assert not rank_candidates_with_llm(film, [candidate], runtime_settings=service.settings())
    assert service.came == 2


def test_one_remaining_slot_cannot_be_used_until_the_detached_request_finishes(monkeypatch):
    import time
    from twobyteasr.providers.fair_request_queue import FairRequestQueue
    requests = FairRequestQueue(4)
    monkeypatch.setattr(requests, '_identity', lambda item: ('a', 4))
    requests.accounts['a'] = dict(active=0, limit=1, ceiling=1, cooldown=0., server_limit=1,
                                  server_limit_at=time.monotonic())
    item = SimpleNamespace(sort_priority=0, lane='polish',
                           handle=SimpleNamespace(cancelled=False, deadline_monotonic=time.monotonic()+10))
    requests.goes_on('a', 1)
    requests.put(item)
    with pytest.raises(queue.Empty):
        requests.get(block=False)
    requests.goes_on('a', -1)
    assert requests.get(block=False) is item


def test_rough_cut_an_edit_invalidates_only_the_changed_question(service):
    from twobyteasr.studio.rough_cut_decisions import request_batches
    from twobyteasr.studio.rough_cut_timeline import SCHEMA, PROMPT

    def answer(messages, _name):
        batch = json.loads(messages[-1]['content'])['candidates']
        return json.dumps(dict(decisions=[dict(candidate_id=row['candidate_id'], decision='keep',
                                              importance=.8, reason='ok', context_required=True) for row in batch]))

    service.answer = answer
    broker = ProviderService()
    provider = broker.client_for_stage(service.settings(), 'polish')
    rows = [dict(candidate_id=str(i), cue_id=str(i), text='test ' + str(i), speaker='s', gap_ms=0) for i in range(3)]

    def run(project_id):
        decisions, errors, *_ = request_batches(provider, rows, rows, 'tight', 1, 0, None, None,
                                                PROMPT, SCHEMA, project_id=project_id)
        assert len(decisions) == 3 and not errors

    try:
        run('A')
        assert service.came == 3
        rows[1]['text'] += '!'
        run('A')
        run('A')
        assert service.came == 4
        run('B')
        assert service.came == 7
    finally:
        broker.shutdown(timeout=2)
