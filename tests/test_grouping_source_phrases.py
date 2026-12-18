"""Replay damaged first answers without sending transcript text to a service."""
import json
from itertools import accumulate
from types import SimpleNamespace

import pytest
import subtitle_core as core
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules.ai_boundary_policy import inspect, select_model_boundary_domain
from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments
from twobyteasr.subtitle_rules.grouping_quality_request import QualityRetryBudget, retry_quality_windows
from twobyteasr.subtitle_rules.language_rules import language_scope


@pytest.fixture(autouse=True)
def chinese():
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh", enable_domain_terms=False),
                                                        legacy=core):
        yield


def quality(source, gap=0):
    rows = [core.SpeechSegment(i+1, i*(2+gap), i*(2+gap)+2, text, .9, [], speaker="A")
            for i, text in enumerate(source.split("|"))]
    q = quality_for_segments(rows)
    select_model_boundary_domain(q)
    return q


def offsets(parts):
    return list(accumulate(map(len, parts.split("|"))))


def retry(q, cuts, desired, requests=1):
    calls = []
    snapshot = resolve_provider_snapshot({"models": {"ai_service": "custom", "provider_profiles": {
        "custom": {"base_url": "http://127.0.0.1:1/v1", "model": "deepseek-flash"}}}})

    def complete(messages, **kwargs):
        windows = json.loads(messages[1]["content"])["windows"]
        calls.append(windows)
        return json.dumps({"windows": [dict(id=w["id"], boundaries=[
            x-w["body_range"][0] for x in desired if w["body_range"][0] < x <= w["body_range"][1]])
            for w in windows]})

    budget = QualityRetryBudget(requests=requests)
    result = retry_quality_windows(q, cuts, cuts, provider=SimpleNamespace(complete=complete),
        snapshot=snapshot, schema={}, budget=budget, record=lambda *a, **k: None, batch_index=7)
    assert budget.requests_used == len(calls) <= requests
    return result, calls


@pytest.mark.parametrize("source,broken,expected", [
    ("沃什的腿绝不可能这么快恢复", "沃什的腿|绝不可能|这么快|恢复", None),
    ("他也是死不了", "他也是|死不了", None),
    ("与恐惧中铭记吧", "与恐惧中|铭记吧", None),
    ("这些蚂蚁差点毁了我们的生意", "这些蚂蚁差点毁了|我们的生意", None),
    ("三年前飞艇上的幸存者", "三年前飞艇|上的幸存者", None),
    ("我会在真相的尽头等你", "我会在真相的|尽头等你", None),
    ("你靠夜莺来维系生命", "你靠夜莺来|维系生命", None),
    ("我的老板一定会非常满意", "我的老板一定|会非常满意", None),
    ("对我也在想第一章是不是告诉我们的太多了", "对我也在想第一章|是不是告诉我们的|太多了",
     "对我也在想第一章|是不是告诉我们的太多了"),
    ("除非这是一个足够吸引眼球的事故", "除非这是一个足够|吸引眼球的事故", None),
    ("应该可以成为这个反应釜的燃料吧", "应该可以成为这个反应釜的|燃料吧", None),
    ("我好像没提过我做噩梦的事吧|即使只有我一个人", "我好像没提过|我做噩梦的事|吧即使|只有我一个人", None),
    ("这跟杀害姐姐那个长得很像啊|是同一个吗", "这跟杀害姐姐|那个长得很像|啊是同一个吗", None),
    ("伟大而永生的纯粹者|应受", "伟大而永生的|纯粹者应受", None),
])
def test_local_repair(source, broken, expected):
    q = quality(source, gap=.5 if source.endswith("|应受") else 0)
    if source.endswith("|应受"):
        assert offsets(source)[0] in q.required
    assert q.index.content == broken.replace("|", "")
    target = offsets(expected or source)
    assert not inspect(q, target)
    initial = sorted(set(offsets(broken)) | q.required)
    assert inspect(q, initial)
    result, calls = retry(q, initial, target)
    assert len(calls) == 1 and calls[0][0]["failed_constraints"]
    assert q.index.pieces(result) == (expected or source).split("|")


@pytest.mark.parametrize("parts", ["真的可以|的确很好", "我先走了|啊是你呀", "等一下|等一下", "那就去吧|地铁来了"])
def test_independent_sources(parts):
    q = quality(parts)
    assert not inspect(q, offsets(parts))


@pytest.mark.parametrize("parts", ["快点跑|别回头", "地铁到了|下车吧", "快走啊|别停下", "来吧|别怕|上车"])
def test_short_directives_in_one_source(parts):
    q = quality(parts.replace("|", ""))
    assert not inspect(q, offsets(parts))


def test_long_batch_and_disabled_budget():
    source = "|".join(["他也是死不了"]*40)
    q = quality(source)
    cuts = offsets(source.replace("也是", "也是|"))
    assert retry(q, cuts, offsets(source), 0) == (cuts, [])
    result, calls = retry(q, cuts, offsets(source))
    assert result == offsets(source) and len(calls) == 1
    assert all(w["original_short_ranges"] for w in calls[0])


def test_keep_ordinary_limit():
    q = quality("我们先走了然后你们再去看电影吧")
    assert any(issue["kind"] == "length" for issue in inspect(q, [q.total]))
