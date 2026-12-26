"""AI 斷句：某一段的答案不能用時，那一段整段用回原本的斷法，其他段照用 AI 的；絕不會出現一句混用兩邊。每一段都說得出原因。"""
import random
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401 - 舊語言設定要先載入

from twobyteasr.subtitle_rules import ai_boundary_policy as policy
from twobyteasr.subtitle_rules.grouping_quality import BoundaryQuality

SENTENCES = ["不用防御的感觉真美妙", "今天先停", "明天继续", "我们先去打这个怪物", "然后回来补给", "你看一下那边有没有人", "这把枪特别好用", "他们已经走了"]


def film(seed, count=8):
    pick = random.Random(seed)
    parts = [pick.choice(SENTENCES) for _ in range(count)]
    quality = BoundaryQuality("".join(part + "。" for part in parts), max_chars=14)
    policy.select_model_boundary_domain(quality)
    source, at = [], 0
    for part in parts:
        at += len(part)
        source.append(at)
    assert source[-1] == quality.total
    return pick, quality, source


def cues(boundaries):
    return list(zip([0, *boundaries], boundaries))


@pytest.mark.parametrize("seed", range(12))
def test_every_line_comes_from_one_side_only(seed):
    pick, quality, source = film(seed)
    model = sorted({edge for edge in range(1, quality.total) if pick.random() < .12} | {edge for edge in source if pick.random() < .7} | {quality.total})
    told = []
    result, receipts = policy.preserve_rejected_windows(quality, model, source, record=lambda name, **row: told.append((name, row["content_start"], row["content_end"])))
    assert result == sorted(set(result)) and result[-1] == quality.total
    assert set(cues(result)) <= set(cues(model)) | set(cues(source))                                       # 沒有任何一句是兩邊拼出來的
    ranges = [(row["content_start"], row["content_end"]) for row in receipts]
    assert ranges == sorted(ranges) and all(left[1] <= right[0] for left, right in zip(ranges, ranges[1:]))
    inside = lambda edge: any(left < edge <= right for left, right in ranges)
    assert {edge for edge in result if inside(edge)} == {edge for edge in source if inside(edge)}
    assert {edge for edge in result if not inside(edge)} == {edge for edge in model if not inside(edge)}
    for row in receipts:
        assert row["before"] == [edge for edge in model if row["content_start"] < edge <= row["content_end"]]
        assert row["after"] == [edge for edge in source if row["content_start"] < edge <= row["content_end"]]
        assert all(row["content_start"] <= issue["start"] < row["content_end"] for issue in row["remaining_issues"])
    assert told == [("grouping_source_range_retained", *item) for item in ranges]
    blocked = {(issue["start"], issue["end"]) for issue in policy.inspect(quality, model)}
    assert all(any(left <= start and end <= right for left, right in ranges) for start, end in blocked)    # 有問題的地方都換掉了


def test_an_answer_without_problems_is_used_as_it_is():
    _pick, quality, source = film(1)
    assert policy.preserve_rejected_windows(quality, source, source) == (source, []) and policy.inspect(quality, source) == []


def test_only_the_chosen_kind_of_problem_goes_back():
    pick, quality, source = film(3)
    model = [edge for index, edge in enumerate(source) if index % 3 == 2 or edge == quality.total]             # 併得太長
    assert {issue["kind"] for issue in policy.inspect(quality, model)} == {"length"}
    kept, receipts = policy.preserve_rejected_windows(quality, model, source, retain=policy.must_retain_source)
    assert kept == model and receipts == []
    back, receipts = policy.preserve_rejected_windows(quality, model, source)
    assert receipts and policy.inspect(quality, back) == [] and set(cues(back)) <= set(cues(model)) | set(cues(source))


@pytest.mark.parametrize("statuses, status, reason", [
    (None, "retry_not_attempted", "retry_not_attempted"), ({}, "retry_not_attempted", "retry_not_attempted"),
    ({(0, 24): "no_answer"}, "no_answer", "retry_no_answer"), ({(0, 24): "rejected_by_gate"}, "rejected_by_gate", "retry_answer_rejected"),
    ({(0, 10): "improved", (10, 24): "request_failed"}, "request_failed", "retry_request_failed"),                   # 最嚴重的那個才是原因
    ({(0, 10): "unchanged", (10, 24): "unchanged_with_violations"}, "unchanged_with_violations", "retry_unchanged_with_violations"),
    ({(23, 30): "not_allocated"}, "retry_not_attempted", "retry_not_attempted"),                                      # 別段的結果不算
])
def test_the_reason_is_what_happened_to_that_part(statuses, status, reason):
    quality = BoundaryQuality("我们先去打这个怪物。然后回来补给。你看一下那边有没有人。", max_chars=14)
    policy.select_model_boundary_domain(quality)
    lines = [9, 15, 25]
    assert quality.total == 25
    _result, receipts = policy.preserve_rejected_windows(quality, [15, 25], lines, statuses=statuses if statuses is None else {(a, min(b, 15) if a < 15 else b): value for (a, b), value in statuses.items()})
    row, = receipts
    assert (row["content_start"], row["content_end"], row["retry_status"], row["reason"]) == (0, 15, status, reason)


def test_a_line_that_is_too_long_is_kept_but_marked():
    quality = BoundaryQuality("我们先去打这个怪物。然后回来补给。你看一下那边有没有人。", max_chars=14)
    policy.select_model_boundary_domain(quality)
    told = []
    receipts = policy.retain_residual_overlimit_spans(quality, [15, 25], record=lambda name, **row: told.append(name))
    row, = receipts
    assert (row["content_start"], row["content_end"], row["before"], row["after"], row["requires_review"]) == (0, 15, [15], [15], True) and told == ["grouping_overlimit_retained"]
    assert policy.retain_residual_overlimit_spans(quality, [9, 15, 25]) == []
    issue, = [item for item in policy.inspect(quality, [15, 25]) if item["kind"] == "length"]
    assert policy.is_retained_overlimit(issue, receipts) and not policy.is_retained_overlimit(dict(issue, end=25), receipts) and not policy.is_retained_overlimit(issue, [])
    shown = [SimpleNamespace(), SimpleNamespace()]
    policy.annotate(shown, [15, 25], [15, 25], receipts)
    assert [cue.grouping_boundary_receipt.get("requires_review", False) for cue in shown] == [True, False]
    assert [(cue.grouping_boundary_receipt["content_start"], cue.grouping_boundary_receipt["content_end"]) for cue in shown] == [(0, 15), (15, 25)] and shown[1].grouping_origin == "ai_accepted"


def test_a_long_number_is_nobodys_mistake():
    quality = BoundaryQuality("8724987249872498724987", max_chars=14)
    policy.select_model_boundary_domain(quality)
    issue = dict(kind="length", start=0, end=quality.total)
    assert policy.unsplittable_lengths(quality, [issue, dict(kind="length", start=0, end=5), dict(kind="semantic_boundary", start=0, end=quality.total)]) == [issue]
    assert policy.retain_residual_overlimit_spans(quality, [quality.total]) == []
