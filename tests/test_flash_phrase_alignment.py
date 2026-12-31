"""Recorded Flash answers, without the original project or a network client."""
import json
from types import SimpleNamespace

import pytest
import subtitle_core as core
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.acceptance.line_answers import answer as line_answer
from twobyteasr.subtitle_rules import grouping
from twobyteasr.subtitle_rules.grouping_quality import BoundaryQuality, correction_seam
from twobyteasr.subtitle_rules.language_rules import language_scope


@pytest.fixture(autouse=True)
def chinese():
    with language_scope("zh"), activate_runtime_context(
            RuntimeContext(task_language="zh", enable_domain_terms=False), legacy=core):
        yield


def run(monkeypatch, text, cut, *, first=False, better=None):
    model = resolve_provider_snapshot({"models": {"ai_service": "custom", "provider_profiles": {
        "custom": {"base_url": "http://127.0.0.1:1/v1", "model": "deepseek-flash"}}}})
    requests, events = [], []
    n = core.display_length(text)

    def complete(messages, **kwargs):
        body = json.loads(messages[-1]["content"])
        requests.append(body)
        if "windows" not in body:
            return line_answer(body, [cut, n] if first else [n])
        answer = better if better and body["round"] > 1 else [cut, n]
        return json.dumps({"windows": [{"id": w["id"], "boundaries": answer} for w in body["windows"]]})

    monkeypatch.setattr(grouping, "provider_for_stage", lambda *a, **kw: SimpleNamespace(complete=complete))
    monkeypatch.setattr(grouping, "record_run_event", lambda name, **kw: events.append((name, kw)))
    row = core.SpeechSegment(1, 0, 4.8, text, .9, [], speaker="A")
    result = grouping.call_grouping_api([row], provider_snapshot=model, batch_index=1)
    assert result.validated
    assert core.content_exact("".join(c.text for c in result)) == core.content_exact(text)
    return result, requests, events


CASES = [
    ("这神之心现在也镶在 这个蝴蝶身上面了", 9, [4, 17]),
    ("在你面前的是我的信息交互用人形终端", 12, [5, 17]),       # 2026-12-23: 是 stays with 我的…
    ("因为是一个终端嘛 所以整个这个这一套系统 全部都是它", 12, [8, 19, 24]),
    ("难以被漆黑命运所染指的应许之地", 7, [11, 15]),
    ("人类从一开始就只是 乐园中任你摆布的配饰", 9, [6, 19]),
    ("没人在乎造主会为此感到悲伤与否", 7, [4, 15]),
    ("你也无法保证 这个是完全没有变化呀", 8, [6, 16]),
    ("好在时间也不是 完全站在我的对立面", 7, [4, 16]),
]


@pytest.mark.parametrize("text,cut,expected", CASES)
@pytest.mark.parametrize("first", [False, True])
def test_bad_proposal_never_wins_for_length_alone(monkeypatch, text, cut, expected, first):
    result, requests, events = run(monkeypatch, text, cut, first=first)
    assert [c.grouping_boundary_receipt["content_end"] for c in result] == expected
    assert all(core.display_length(c.text) <= 14 for c in result)
    assert all(a.end <= b.start for a, b in zip(result, result[1:]))
    assert result.origin == "mixed"
    assert all(c.grouping_origin == "local_phrase_alignment" for c in result)
    assert not any(name == "grouping_gate_overruled" for name, _ in events)
    assert core.content_exact(requests[0]["text"]) == core.content_exact(text)
    assert {"segments", "source_segment_offsets", "source_timing"}.isdisjoint(requests[0])
    assert "reference_answer" not in requests[1]["windows"][0]
    if "应许之地" in text:
        assert all(c.grouping_boundary_receipt["requires_review"] for c in result)


def test_second_answer_beats_local_proposal(monkeypatch):
    text, cut, expected = CASES[2]
    result, requests, events = run(monkeypatch, text, cut, better=expected)
    assert requests[1]["windows"][0]["pause_spaces"] == [8, 19]
    assert requests[2]["windows"][0]["previous_rejections"]
    assert all(c.grouping_origin == "ai_targeted_correction" for c in result)
    assert not any(name == "grouping_phrase_alignment" for name, _ in events)


@pytest.mark.parametrize("left,right", [
    ("我们决定使用新的方案 ", "用两周时间验证"),
    ("我觉得完全可以 ", "你继续就行了"),
    ("后来还是提到了这个", "一直没想通啊"),
    ("这是不是", "吞吞灼烧了"),
])
def test_complete_clauses_are_not_dangling(left, right):
    q = BoundaryQuality(left + right)
    assert not correction_seam(q, 0, core.display_length(left), q.total)[0]


def test_wire_keeps_turns_without_giving_flash_all_source_cuts():
    model = SimpleNamespace(model="vendor/deepseek-flash")
    rows = [core.SpeechSegment(i, i, i+.8, line, .9, [], speaker=speaker)
            for i, (speaker, line) in enumerate([("A", "大家先等一下"), ("A", "我们准备出发"),
                                                  ("B", "我马上来")])]
    messages = grouping.call_grouping_api(rows, provider_snapshot=model, _messages_only=True)
    body = json.loads(messages[-1]["content"])
    # The turn is a line break the answer must keep; the other source edge is not.
    assert body["text"] == "大家先等一下我们准备出发\n我马上来"
    assert set(body) <= {"text", "max_chars", "content_scene", "protected_terms", "read_only_context"}
    assert "source_segment_offsets" not in messages[0]["content"]
