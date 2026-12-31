"""Do not bill a whole batch for a bad owner or a verified child a second time."""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest
import subtitle_core  # initialize the compatibility facade
from tests.test_ai_failure_escalation import install, checked, ids_of, cue
from tests.test_no_local_fallback_20261207 import ambiguous, hint_of, rows
from tests.test_stage9_cache_and_budget import context
from tests.test_terminology_polish_budget import call
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import polishing


@pytest.mark.parametrize('failure',['foreign','repeated','untyped','ordered_elsewhere'])
def test_unowned_result_is_not_a_reason_to_recharge_a_full_batch(context, monkeypatch, failure):
    _, ctx, cache = context
    def answer(messages, _):
        expected = ids_of(messages)
        wrong = [{'id':999,'edits':[]}]
        if failure == 'repeated':
            wrong = [{'id':expected[0],'edits':[]}] * 2
        elif failure == 'untyped':
            wrong = [{'id':True,'edits':[]}]
        elif failure == 'ordered_elsewhere':
            wrong = []
            expected = list(reversed(expected))
        return json.dumps(dict(checked_ids=expected,cues=wrong))
    calls = install(monkeypatch, answer)
    for attempt in range(2):
        ctx.review_items.clear()
        ctx.resume = bool(attempt)
        output = polishing.polish_subtitles(rows(), "ownership", cache_context=cache)
        assert [s.text for s in output] == [s.text for s in rows()]
        assert [ids for ids, _, _ in calls] == [[1,2,3]]
        assert sorted(ctx.polishing_summary['fallback_ids']) == [1,2,3]
        assert len([r for r in ctx.review_items if r.get('category') == '校对回退']) == 1


def test_a_repaired_quote_reuses_its_exact_window_after_restart(context, monkeypatch):
    _, ctx, cache = context
    def answer(messages, _):
        return checked(messages) if hint_of(messages) else ambiguous(messages)
    calls = install(monkeypatch, answer)
    for n in range(2):
        ctx.resume = bool(n)
        ctx.review_items.clear()
        output = polishing.polish_subtitles(rows(), 'reopen-quote', cache_context=cache)
        assert [r.text for r in output] == [r.text for r in rows()]
        assert ctx.polishing_summary['fallback_cues'] == 0
        assert [ids for ids, _, _ in calls] == [[1,2,3],[2]]
        assert not [r for r in ctx.review_items if r.get('category') == '校对回退']


def test_unknown_relay_cannot_invent_an_expanded_output_budget(context, monkeypatch):
    _, ctx, cache = context
    relay = replace(ctx.provider_snapshot, _endpoint=tuple({**dict(ctx.provider_snapshot._endpoint),
                        'base_url':'https://relay.example/v1', 'url':'https://relay.example/v1/chat/completions'}.items()))
    monkeypatch.setattr('twobyteasr.providers.asr_provider_snapshot.task_provider_snapshot', lambda *_: relay)
    monkeypatch.setattr(polishing, 'API_RETRIES', 1)
    calls = install(monkeypatch, lambda *args: 'not json')
    value = polishing.polish_subtitles([cue(1,'请保留字幕')], 'relay', cache_context=cache)
    assert value[0].text == '请保留字幕'
    assert len(calls) == 1 and calls[0][2] == relay.max_output_tokens


def test_oversized_checked_id_conflict_is_not_format_authority(context, monkeypatch):
    attempts = []
    def bad(messages, **kwargs):
        ids = ids_of(messages)
        attempts.append(ids)
        return json.dumps(dict(checked_ids=ids[::-1], cues=[]))
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                        lambda *a, **kw: SimpleNamespace(complete=bad))
    source = [cue(i, f'第{i}句') for i in range(1,33)]
    value = call(source)
    assert attempts == [list(range(1,33))]
    assert not value.succeeded and list(value.values()) == [s.text for s in source]


@pytest.mark.parametrize('reason', ['connect_timeout','read_idle_timeout','permission_denied'])
def test_only_definitely_unsent_child_is_eligible_for_resumed_window(context, monkeypatch, reason):
    _, ctx, cache = context
    calls = []
    def complete(messages, **kw):
        row, = json.loads(messages[1]['content'])['cues']
        calls.append(row['primary_text'])
        if len(calls) == 2:
            raise AIProviderError('rejected window',category=reason)
        return checked(messages)
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                        lambda *args, **kw: SimpleNamespace(complete=complete))
    monkeypatch.setattr(polishing, 'API_RETRIES', 1)
    def run():
        words = [WordUnit(i,i+.8,'甲乙丙丁戊己庚辛'[i%8],.91) for i in range(154)]
        original = ''.join(w.text for w in words)
        row = SpeechSegment(37,0,154,original,.92,words,speaker='S01',firered_text=original)
        result = call([row],cache)
        assert row.text == original == result[37]
        return result
    first = run()
    assert not first.succeeded and 37 in first.failures and len(calls) >= 3
    original = list(calls)
    ctx.resume = True
    second = run()
    if reason == 'connect_timeout':
        assert second.succeeded == {37} and calls == original + [original[1]]
    else:
        assert calls == original and second.failures == first.failures
    last = run()
    assert last.failures == second.failures and len(calls) == len(original) + int(reason=='connect_timeout')
