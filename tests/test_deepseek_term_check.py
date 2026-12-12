"""联网补充核验 with a DeepSeek key: the app searches, the model only reads what was found (2026-12-11)."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.test_stage9_cache_and_budget import context  # noqa: F401
from tests.test_terminology_polish_budget import cue
from twobyteasr.glossary import deepseek_term_check, domain_terms
from twobyteasr.providers import deepseek_tools


@pytest.fixture
def deepseek(context, monkeypatch):
    _, owner, cache = context
    endpoint = dict(owner.provider_snapshot.endpoint(), provider='deepseek', api_key='fixture',
                    base_url='https://api.deepseek.com/v1', url='https://api.deepseek.com/v1/chat/completions')
    owner.provider_snapshot = replace(owner.provider_snapshot, provider='deepseek', kind='http',
                                      transport='openai_compatible', _endpoint=tuple(endpoint.items()))
    owner.game_name = '鳴潮'
    state = SimpleNamespace(owner=owner, cache=cache, queries=[], requests=[], picks=[], answer=None, pick=None,
                            found=lambda query: [dict(title='鳴潮 攻略', url='https://wiki.example/mumei',
                                                      summary='無冠者というボス', snippet='')])

    def search(api_key, query, **_kw):
        assert api_key == 'fixture'
        state.queries.append(query)
        return state.found(query)

    def complete(messages, **kwargs):
        body = json.loads(messages[1]['content'])
        assert not kwargs.get('enable_search') and not kwargs.get('extra_body')
        if 'candidates' in body:
            state.picks.append([row[0] for row in body['candidates']])
            picked = state.pick if state.pick is not None else dict.fromkeys(state.picks[-1], '')
            return json.dumps({'terms': [dict(term=t, guess=g) for t, g in picked.items()] if isinstance(picked, dict) else picked})
        state.requests.append(dict(body, system=messages[0]['content']))
        ids = [row['id'] for row in body['asr_disputes']]
        return json.dumps(dict(checked_ids=ids, unchecked_ids=[], mappings=state.answer(ids) if state.answer else []))

    monkeypatch.setattr(deepseek_tools, 'search', search)
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                        lambda *a, **k: SimpleNamespace(complete=complete))
    monkeypatch.setattr(domain_terms, 'verify_term_source_urls', lambda *a, **k: [])
    return state


def discover(state, rows, terms):
    candidates = [dict(term=term, moss_segment_count=5) for term in terms]
    return domain_terms.discover_global_domain_term_mappings(
        rows, '鳴潮', [], [], candidates, cache_context=state.cache, persist=False, unresolved_only=True)


def mapping(source, target, ids, url='https://wiki.example/mumei'):
    return [{'from': source, 'to': target, 'source_ids': ids, 'confidence': 'high', 'verification': 'web_official',
             'sources': [url], 'reason': 'x'}]


def test_official_deepseek_endpoint_can_search_and_a_relay_cannot(deepseek):
    assert domain_terms.term_search_capability()['available']
    endpoint = dict(deepseek.owner.provider_snapshot.endpoint(), base_url='https://relay.example/v1')
    relay = replace(deepseek.owner.provider_snapshot, _endpoint=tuple(endpoint.items()))
    assert domain_terms.term_search_capability(relay)['status'] == 'unsupported'
    endpoint.update(base_url='https://api.deepseek.com/v1', api_key='')
    no_key = replace(relay, _endpoint=tuple(endpoint.items()))
    assert domain_terms.term_search_capability(no_key)['status'] == 'not_configured'


def test_each_term_is_searched_once_and_stands_for_its_other_cues(deepseek):
    deepseek.answer = lambda ids: mapping('無感者', '無冠者', ids)
    rows = [cue(i, '無感者が来た') for i in range(1, 21)]
    result = discover(deepseek, rows, ['無感者'])
    assert deepseek.queries == ['鳴潮 無感者 日本語 wiki']
    request, = deepseek.requests
    assert len(request['asr_disputes']) == deepseek_term_check.ROWS_PER_TERM
    assert request['search_results']['無感者'][0]['url'] == 'https://wiki.example/mumei'
    assert [(m['from'], m['to'], m['sources'], m['apply_all']) for m in result] == [
        ('無感者', '無冠者', ['https://wiki.example/mumei'], True)]
    assert result.status == 'success' and result.checked_ids == set(range(1, 21))
    assert deepseek.owner.terminology_status['evidence_verified']
    # The saved result is reused: no second paid search.
    assert discover(deepseek, rows, ['無感者']).checked_ids == set(range(1, 21)) and len(deepseek.queries) == 1


@pytest.mark.parametrize('target,url', [('無冠者', 'https://invented.example/page'),   # never returned by the search
                                        ('無官者', 'https://wiki.example/mumei')])     # not written on that page
def test_a_source_the_search_did_not_return_or_that_lacks_the_word_changes_nothing(deepseek, target, url):
    deepseek.answer = lambda ids: mapping('無感者', target, ids, url)
    assert list(discover(deepseek, [cue(1, '無感者が来た'), cue(2, '無感者だ')], ['無感者'])) == []


def test_searches_are_capped_and_the_rest_stays_unverified(deepseek, monkeypatch):
    monkeypatch.setattr(deepseek_term_check, 'MAX_SEARCHES', 2)
    result = discover(deepseek, [cue(1, '甲乙丙'), cue(2, '丁戊己'), cue(3, '庚辛壬')], ['甲乙丙', '丁戊己', '庚辛壬'])
    assert sorted(deepseek.queries) == ['鳴潮 丁戊己', '鳴潮 甲乙丙'] or len(deepseek.queries) == 2
    assert result.status == 'partial' and len(result.checked_ids) == 2
    assert list(result.failures.values()) == ['search_limit']


def test_only_the_words_the_model_doubts_are_searched(deepseek):
    # 2026-12-11 first real Japanese trial: 25 of 30 searches went to fragments like っていう and ありがとうご.
    deepseek.pick = {'無感者': '無冠者', '作り話': ''}
    deepseek.owner.enable_term_search = True
    texts = ['無感者っていうボスなんだ', '無感者っていうのが強いんだ', '体力が減ってありがとうございます', '体力っていうのがありがとうございます']
    rows = [cue(i, text) for i, text in enumerate(texts, 1)]
    for _ in range(2):  # the second run reuses the saved choice and results
        domain_terms.run_optional_term_verification(rows, '鳴潮', deepseek.cache)
    offered, = deepseek.picks
    assert {'無感者', '体力'} <= set(offered) and not any(term[-1] in 'うんすごがい' for term in offered)
    assert deepseek.queries == ['鳴潮 無冠者 日本語 wiki']  # the guess finds the pages, the word itself does not
    assert deepseek.owner.terminology_status['scope_ids'] == [1, 2]


def test_japanese_text_takes_no_chinese_page_and_keeps_a_word_the_pages_use(deepseek):
    # The first real trial turned 残像 (correct) into the Chinese 残象, and 無感者 into 无冠者.
    deepseek.answer = lambda ids: mapping('残像', '残象', ids, 'https://zh.example/a')
    deepseek.found = lambda query: [dict(title='残象', url='https://zh.example/a', summary='鸣潮中的敌人', snippet='')]
    rows = [cue(1, '残像が出てきた'), cue(2, '残像を倒す')]
    assert list(discover(deepseek, rows, ['残像'])) == [] and deepseek.requests == []
    deepseek.cache['cache_dir'] += '/second'
    deepseek.found = lambda query: [dict(title='残像', url='https://zh.example/a', summary='残像（中国語：残象）とは', snippet='')]
    assert list(discover(deepseek, rows, ['残像'])) == [] and len(deepseek.requests) == 1


@pytest.mark.parametrize('reading,page,changed', [('こんし', '今汐（こんし）は州長', True), ('こんし', '今汐は州長です', False),
                                                  ('きんせき', '今汐（きんせき）は州長', False)])
def test_japanese_homophones_need_the_reading_on_the_page(deepseek, reading, page, changed):
    deepseek.found = lambda query: [dict(title='鳴潮', url='https://wiki.example/mumei', summary=page, snippet='')]
    deepseek.answer = lambda ids: [dict(row, from_reading='コンシ', to_reading=reading) for row in mapping('紺糸', '今汐', ids)]
    assert bool(list(discover(deepseek, [cue(1, '紺糸に会いたい'), cue(2, '紺糸ちゃん')], ['紺糸']))) is changed


def test_a_fragment_with_a_neighbouring_character_replaces_only_the_name(deepseek):
    # Real trial: 这里就是今洲城 became 这里就今州城.
    deepseek.found = lambda query: [dict(title='今州', url='https://wiki.example/mumei', summary='今州是一座城', snippet='')]
    deepseek.answer = lambda ids: mapping('是今洲', '今州', ids)
    rows = [cue(1, '这里就是今洲城'), cue(2, '他是今洲的人'), cue(3, '今洲真美')]
    result = discover(deepseek, rows, ['是今洲'])
    assert [row.text for row in domain_terms.apply_global_domain_term_mappings(rows, result)] == ['这里就是今州城', '他是今州的人', '今州真美']


def test_a_name_said_a_few_times_in_a_long_recording_is_still_offered(deepseek):
    words = [chr(0x4e00 + i) + chr(0x5e00 + i) for i in range(600)]
    rows = [cue(i, word) for i, word in enumerate(words * 4 + ['無感者が'] * 3, 1)]
    deepseek.pick, deepseek.owner.enable_term_search = {'無感者': '無冠者'}, True
    domain_terms.run_optional_term_verification(rows, '鳴潮', None)
    assert '無感者' in deepseek.picks[0] and deepseek.picks[1] == ['無感者']  # asked again with its sentences
    assert deepseek.queries == ['鳴潮 無冠者']


def test_cues_without_the_word_keep_their_punctuation(deepseek):
    rows = [cue(1, '無感者が来た'), cue(2, 'はい、こんばんは')]
    domain_terms.apply_global_domain_term_mappings(rows, [{'from': '無感者', 'to': '無冠者', 'source_ids': [1], 'apply_all': True}])
    assert [row.text for row in rows] == ['無冠者が来た', 'はい、こんばんは']


def test_a_failed_choice_searches_nothing(deepseek):
    deepseek.pick = '无效'
    result = discover(deepseek, [cue(1, '無感者が来た')], ['無感者'])
    assert deepseek.queries == [] and result.failures == {1: 'schema_mismatch'} and result.status == 'failed'


def test_no_results_means_no_model_request(deepseek):
    deepseek.found = lambda query: []
    result = discover(deepseek, [cue(1, '無感者が来た')], ['無感者'])
    assert deepseek.requests == [] and result.failures == {1: 'insufficient_evidence'} and not result.checked_ids


def test_key_or_balance_problem_stops_the_searches_but_not_the_task(deepseek, monkeypatch):
    monkeypatch.setattr(deepseek_term_check, 'WORKERS', 1)

    def broke(query):
        raise deepseek_tools.DeepSeekToolError('余额不足', status=402, category='balance')
    deepseek.found = broke
    result = discover(deepseek, [cue(1, '甲乙丙'), cue(2, '丁戊己')], ['甲乙丙', '丁戊己'])
    assert len(deepseek.queries) == 1 and deepseek.requests == []
    assert set(result.failures.values()) == {'balance'} and result.status == 'failed'
    assert '余额不足' in deepseek.owner.terminology_status['reason']


def test_cancel_stops_before_the_model(deepseek):
    from twobyteasr.recognition.service import CancellationToken, CancelledError
    deepseek.owner.cancellation_token = CancellationToken()

    def found(query):
        deepseek.owner.cancellation_token.cancel()
        return [dict(title='x', url='https://wiki.example/x', summary='', snippet='')]
    deepseek.found = found
    with pytest.raises(CancelledError):
        discover(deepseek, [cue(1, '無感者が来た')], ['無感者'])
    assert deepseek.requests == []
