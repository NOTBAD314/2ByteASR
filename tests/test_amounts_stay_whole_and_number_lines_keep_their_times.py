"""An amount is not cut at its separator, a batch sent again is the same question, and a line with a number keeps its times.

Invented lines only: a fixed answer stands in for the AI, no model, audio, account or network.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import subtitle_core as core  # first: the application's modules import each other
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.number_fidelity import format_segment, numeric_unsafe_cut_offsets

ROOT = Path(__file__).resolve().parents[1]


def rows(*lines):
    return [SpeechSegment(number, start, end, text, .8, [], speaker=speaker)
            for number, (start, end, speaker, text) in enumerate(lines, 1)]


def grouped(said, tokens=(), language="zh"):
    from twobyteasr.subtitle_rules import grouping
    with language_scope(language), activate_runtime_context(RuntimeContext(task_language=language), legacy=core), core.capture_review_items():
        return grouping.group_subtitles(said, list(tokens), [], use_ai=False)


def asked(monkeypatch, answer, said):
    """The captions, and every request that was sent; ``answer`` gives the cuts for a request."""
    from twobyteasr.providers import llm_config
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.subtitle_rules import grouping
    requests = []

    def post(*args, **kwargs):
        requests.append(json.loads((args[0] if args else kwargs["messages"])[-1]["content"]))
        return json.dumps({"boundaries": answer(requests[-1])})

    monkeypatch.setattr(llm_config, "read_scoped_api_key", lambda *a: ("fixture", "test"))
    monkeypatch.setattr(grouping, "GROUPING_API_RETRIES", 1)
    monkeypatch.setattr(grouping, "post_chat_completion", post)
    snapshot = resolve_provider_snapshot(core.RUNTIME_SETTINGS)
    context = RuntimeContext(task_language="zh", requested_language="zh", provider_snapshot=snapshot)
    with language_scope("zh"), activate_runtime_context(context, legacy=core), core.capture_review_items():
        cues = grouping.group_subtitles(said, [], [], use_ai=True, provider_snapshot=snapshot)
    assert requests
    return [cue.text for cue in cues], requests


# --- an amount with separators

@pytest.mark.parametrize("amount", ["2,000", "2，000", "12，800", "300,000", "1,234,567", "1,234.5"])
def test_no_cut_is_safe_inside_an_amount_with_separators(amount):
    before, digits = "一共", core.content_exact(amount)
    assert set(range(len(before) + 1, len(before) + len(digits))) <= numeric_unsafe_cut_offsets(before + amount + "块钱")


@pytest.mark.parametrize("text,cut", [
    ("涨到3万5，200个人", 5), ("百分之5，100个人", 4), ("三点5，200个人", 3),  # the comma is a pause between two amounts
    ("加到100，200，300，400，500，600", 5), ("加到100，200，300，400，500，600", 8),  # a list, not one amount
    ("一共2，0001", 3), ("一共12，00", 4),
])
def test_other_commas_between_digits_may_still_end_a_caption(text, cut):
    assert cut not in numeric_unsafe_cut_offsets(text)


@pytest.mark.parametrize("before,amount,after", [
    ("我们这一次的活动一共", "300,000", "块钱真的很划算"),
    ("这个礼包现在只要", "300，000", "金币可以换一把新的"),
])
def test_the_captions_show_the_amount_in_one_piece(before, amount, after):
    text = before + amount + after
    shown = [cue.text for cue in grouped(rows((10., 10. + .18 * len(core.content_exact(text)), "S01", text)))]
    assert core.content_exact("".join(shown)) == core.content_exact(text)
    assert len(shown) > 1 and sum("300000" in core.content_exact(line) for line in shown) == 1


def test_the_ai_is_not_offered_a_cut_inside_the_amount(monkeypatch):
    text = "我们这一次的活动一共300,000块钱真的很划算"
    comma = core.content_exact(text).index("3") + 3
    shown, requests = asked(monkeypatch, lambda body: [comma, body["total_length"]], rows((10., 14., "S01", text)))
    assert all(comma not in body["allowed_boundaries"] for body in requests)
    assert sum("300000" in core.content_exact(line) for line in shown) == 1


@pytest.mark.parametrize("gap", [.1, .8])
def test_two_lines_that_meet_at_a_comma_are_not_one_amount(gap):
    shown = [cue.text for cue in grouped(rows((10., 11., "S01", "他投了2，"), (11. + gap, 12.6 + gap, "S01", "300个人看了")))]
    assert [core.content_exact(line) for line in shown] == ["他投了2", "300个人看了"]


def test_two_japanese_lines_that_meet_at_a_comma_are_not_one_amount():
    shown = " ".join(cue.text for cue in grouped(rows((10., 11., "S01", "合計は2,"), (11.02, 12., "S01", "300人になります")), language="ja"))
    assert "2,300" not in shown and core.content_exact(shown) == "合計は2300人になります"


def test_an_amount_that_was_recognized_in_two_lines_is_put_together():
    shown = [cue.text for cue in grouped(rows((10., 11., "S01", "奖金一共300，"), (11.1, 12.6, "S01", "000块钱呢")))]
    assert shown == ["奖金一共300，000块钱呢"]


# --- the terms of a request

def test_terms_of_one_length_have_one_order():
    from twobyteasr.subtitle_rules.segmentation import lexical_boundary_terms
    terms = lexical_boundary_terms()
    assert len({len(term) for term in terms}) < len(terms)  # some are equally long
    assert terms == sorted(terms, key=lambda term: (-len(term), term))


def test_the_order_is_the_same_at_the_next_start_of_the_program():
    code = ("import subtitle_core\nfrom twobyteasr.subtitle_rules.segmentation import lexical_boundary_terms\n"
            "print('|'.join(lexical_boundary_terms()).encode('utf-8').hex())")
    starts = [subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=str(ROOT)),
                             capture_output=True, text=True, timeout=120) for seed in ("1", "2")]
    assert [start.returncode for start in starts] == [0, 0], starts[0].stderr[-800:] + starts[1].stderr[-800:]
    assert starts[0].stdout.split()[-1] == starts[1].stdout.split()[-1]


def test_a_request_names_its_terms_in_that_order(monkeypatch):
    text = "我觉得一下和一个和一点和他女朋友和一键三连都还不错我们下次再说"
    _shown, requests = asked(monkeypatch, lambda body: [body["total_length"]], rows((1., 9., "S01", text)))
    terms = requests[0]["protected_terms"]
    assert len(terms) > 3 and terms == sorted(terms, key=lambda term: (-len(term), term))


# --- the times of a line whose number was written in digits

SPOKEN = [("第", 85.89), ("五", 86.09), ("百", 86.28), ("一", 86.47), ("十", 86.66), ("层", 86.85), ("有", 87.), ("个", 87.14),
          ("隐", 87.3), ("藏", 87.45), ("楼", 87.63), ("梯", 87.77), ("the", 88.52), ("roof", 88.81), ("is", 89.13), ("leaking", 89.38),
          ("so", 89.79), ("bring", 90.07), ("a", 90.5), ("bucket", 90.68)]
LINE = "第五百一十层有个隐藏楼梯the roof is leaking so bring a bucket"


def measured():
    ends = [start for _text, start in SPOKEN[1:]] + [91.03]
    ends[11] = 87.94  # then a pause
    return [dict(text=text, start=start, end=end, confidence=.99) for (text, start), end in zip(SPOKEN, ends)]


def spread_line(basis="uniform_display_estimate"):
    """The recognizer gave no word times: the characters are spread evenly over the line."""
    chars, start, end = core.content_exact(LINE), 85.89, 91.03
    step = (end - start) / len(chars)
    line = SpeechSegment(1, start, end, LINE, .9,
                         [WordUnit(start + step * n, start + step * (n + 1), char, .9) for n, char in enumerate(chars)], speaker="S01")
    line.caption_arbitration = {"word_timing": {"basis": basis}}
    format_segment(line, protected_terms=())
    assert line.text.startswith("第510层")
    return line


def begins(line, tokens, word):
    from twobyteasr.subtitle_rules.segmentation_alignment import segment_content_timeline
    units = segment_content_timeline(line, tokens)
    assert "".join(unit.text for unit in units) == core.content_exact(line.text)
    return units[core.content_exact(line.text).index(word)].start


def test_a_line_with_a_number_uses_the_times_that_were_measured():
    line, tokens = spread_line(), measured()
    for word, start in (("第", 85.89), ("层", 86.85), ("the", 88.52), ("roof", 88.81), ("so", 89.79)):
        assert begins(line, tokens, word) == pytest.approx(start, abs=.02)
    assert 86.05 <= begins(line, tokens, "510") <= 86.3


def test_its_captions_begin_when_the_words_are_said():
    cues = grouped([spread_line()], measured())
    starts = {text: start for text, start in SPOKEN}
    for cue in cues[1:]:
        first = cue.text.split()[0]
        assert cue.start == pytest.approx(starts[first], abs=.3), cue.text


@pytest.mark.parametrize("basis,tokens", [
    ("aligner_words", measured()),            # the words of the line were measured themselves
    ("uniform_display_estimate", []),         # nothing else was measured
    ("uniform_display_estimate", [dict(text="完全别的话", start=86., end=88., confidence=.99)]),  # these are other words
])
def test_otherwise_the_times_of_the_line_stay(basis, tokens):
    letters = core.content_exact(LINE)
    even = 85.89 + (91.03 - 85.89) * letters.index("roof") / len(letters)
    assert begins(spread_line(basis), tokens, "roof") == pytest.approx(even, abs=.01)
