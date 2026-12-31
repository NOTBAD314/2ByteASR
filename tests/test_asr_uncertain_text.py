"""Uncertain POST outcomes are not delivery receipts or automatic retry authorizations."""
from types import SimpleNamespace

import pytest
import subtitle_core
from tests.test_stage9_cache_and_budget import context
from tests.test_terminology_polish_budget import call, cue
from twobyteasr.providers import ai_providers, provider_input_budget
from twobyteasr.subtitle_rules import grouping, polishing
from twobyteasr.subtitle_rules.language_rules import language_scope


@pytest.mark.parametrize("stage", ["correction","grouping"])
@pytest.mark.parametrize("category", ["read_idle_timeout","transport_error","server_error","submission_uncertain"])
def test_no_automatic_resend_after_a_possibly_accepted_post(context,monkeypatch,stage,category):
    core, runtime, _ = context
    runtime.requested_language=runtime.task_language="zh"
    requests=[]

    def complete(*args, **kwargs):
        requests.append(kwargs.get("stage"))
        raise ai_providers.AIProviderError("upstream reply lost",category=category)

    provider=SimpleNamespace(complete=complete)
    monkeypatch.setattr(grouping,"provider_for_stage",lambda *a,**kw: provider)
    monkeypatch.setattr(ai_providers,"provider_for_stage",lambda *a,**kw: provider)
    monkeypatch.setattr(provider_input_budget,"wait_retry",lambda *_args,**_kw:True)
    monkeypatch.setattr(polishing,"API_RETRIES",3)
    monkeypatch.setattr(grouping,"GROUPING_API_RETRIES",3)
    rows=[cue(1,"把门关上"),cue(2,"先等我回来")]
    original=[s.text for s in rows]
    with language_scope("zh"):
        if stage=="correction":
            value=call(rows)
            assert list(value.values())==original and not value.succeeded
        else:
            answer=grouping.call_grouping_api(rows,provider_snapshot=runtime.provider_snapshot,
                        protect_all_source_boundaries=True,_packed=True)
            assert [v.text for v in answer]==original and not answer.validated
    assert requests==["polished" if stage=="correction" else "grouped"]
    assert [s.text for s in rows]==original


@pytest.mark.parametrize('category', ['server_error', 'read_timeout', 'cancelled'])
def test_restart_is_not_permission_to_recharge_the_same_proofread_job(tmp_path, monkeypatch, category):
    from twobyteasr.providers import ai_journal
    monkeypatch.setattr(ai_journal, "path", lambda: tmp_path / "job.sqlite3")
    adapter = SimpleNamespace(endpoint={"model":"fixture", "url":"https://invalid.example/v1"})
    posts = []
    def send(job, run):
        with ai_journal.keeping('proofreading', job=job, run=run, judge=False) as keep:
            ticket = ai_journal.take(keep, [dict(role="user",content="合成问题")], None,
                                     {}, adapter, "http", seconds=1)
            ticket.leaves()
            posts.append(job)
            ticket.failed(category)
    send("own-task","first")
    with pytest.raises(ai_providers.AIProviderError) as problem:
        send("own-task","second")
    assert problem.value.category == "submission_uncertain" and posts == ["own-task"]
    send("new-task","third")
    assert posts == ["own-task","new-task"]


@pytest.mark.parametrize("category,count", [
    ("ambiguous_response", 1), ("provider_no_body", 1), ("reasoning_only", 1),
    ("structured_empty_response", 1), ("conflicting_final", 1),
    ("structured_schema_error", 2), ("structured_json_parse_error", 2)])
def test_no_unchanged_format_retry_or_model_text_in_the_retry(context, monkeypatch, category, count):
    import json
    _, runtime, _ = context
    runtime.task_language = runtime.requested_language = "zh"
    calls = []
    def complete(messages, **kwargs):
        calls.append(json.dumps(messages, sort_keys=True, ensure_ascii=False))
        raise ai_providers.AIProviderError("DO_NOT_ECHO", category=category)
    monkeypatch.setattr(grouping, "provider_for_stage", lambda *a,**kw: SimpleNamespace(complete=complete))
    monkeypatch.setattr(grouping, "GROUPING_API_RETRIES", 3)
    monkeypatch.setattr(provider_input_budget, "wait_retry", lambda *_args,**_kw: True)
    with language_scope("zh"):
        response = grouping.call_grouping_api([cue(1, "走了就别再回来")], _packed=True,
                                              provider_snapshot=runtime.provider_snapshot)
    assert len(calls) == len(set(calls)) == count
    assert not response.validated and not any("DO_NOT_ECHO" in post for post in calls)
    assert "".join(v.text for v in response) == "走了就别再回来"


def test_transport_disconnect_is_distinct_from_an_explicit_unsubmitted_or_rate_refusal():
    from requests.exceptions import ConnectTimeout, ChunkedEncodingError
    assert provider_input_budget.caption_delivery_uncertain(ChunkedEncodingError())
    assert not provider_input_budget.caption_delivery_uncertain(ConnectTimeout())
    assert not provider_input_budget.caption_delivery_uncertain(ai_providers.AIProviderError('slow', category='rate_limited'))
