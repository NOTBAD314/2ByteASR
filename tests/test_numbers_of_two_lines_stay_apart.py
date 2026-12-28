"""Two lines of one speaker that end and begin with a number do not become one number.

一共是12 and 3个人 were joined to 一共是123个人; Japanese lines were joined the same way when the AI put both in one
caption. Invented lines only: a fixed answer stands in for the AI, no model, audio, account or network.
"""
import json

import pytest

import subtitle_core as core  # first: the application's modules import each other
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules.cue_cleanup import prepare_effective_sources
from twobyteasr.subtitle_rules.language_rules import language_scope


def rows(*lines):
    return [SpeechSegment(number, start, start + 1., text, .8, [], speaker=speaker)
            for number, (start, speaker, text) in enumerate(lines, 1)]


def prepared(language, *lines):
    with language_scope(language):
        return [row.text for row in prepare_effective_sources(rows(*lines))]


def test_the_second_number_starts_after_a_space_and_the_recognized_rows_stay():
    said = rows((10., "S01", "一共是12"), (11.1, "S01", "3个人"), (13., "S01", "走吧"))
    with language_scope("zh"):
        ready = prepare_effective_sources(said)
        again = prepare_effective_sources(ready)
    assert [row.text for row in ready] == [row.text for row in again] == ["一共是12", " 3个人", "走吧"]
    assert [row.text for row in said] == ["一共是12", "3个人", "走吧"]
    assert core.content_only("".join(row.text for row in ready)) == "一共是123个人走吧"  # nothing lost or added


def test_only_the_lines_of_the_same_speaker_count():
    assert prepared("zh", (10., "S01", "一共是12"), (11.1, "S02", "3个人")) == ["一共是12", "3个人"]
    assert prepared("zh", (10., "S01", "一共是12"), (11.1, "S02", "好的"), (12.2, "S01", "3个人")) == ["一共是12", "好的", " 3个人"]


@pytest.mark.parametrize("before,after", [("一共是12", "万个人"), ("一共是12%", "3个人"), ("好的", "3个人"), ("12个", "人")])
def test_other_lines_are_left_alone(before, after):
    assert prepared("zh", (10., "S01", before), (11.1, "S01", after)) == [before, after]


@pytest.mark.parametrize("language,before,after", [("en", "it is 12", "3 cats"), ("ko", "합계 12", "3명")])
def test_languages_that_never_joined_the_lines_get_no_space_in_front(language, before, after):
    assert prepared(language, (10., "S01", before), (11.1, "S01", after)) == [before, after]


def test_the_captions_do_not_show_one_number():
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules import grouping
    said = rows((10., "S01", "一共是12"), (11., "S01", "3个人"))
    with language_scope("zh"), activate_runtime_context(RuntimeContext(task_language="zh"), legacy=core), core.capture_review_items():
        cues = grouping.group_subtitles(said, [], [], use_ai=False)
    assert "123" not in " ".join(cue.text for cue in cues)
    assert core.content_only("".join(cue.text for cue in cues)) == "一共是123个人"


def finished(monkeypatch, language, answer, *lines):
    """The captions as they are delivered; ``answer`` gives the cuts for a request, or raises."""
    from twobyteasr.providers import llm_config
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.pipeline_runtime import finalize_cues
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.subtitle_rules import grouping
    requests = []

    def post(*args, **kwargs):
        requests.append(json.loads((args[0] if args else kwargs["messages"])[-1]["content"]))
        return json.dumps({"boundaries": answer(requests[-1])})

    monkeypatch.setattr(llm_config, "read_scoped_api_key", lambda *a: ("fixture", "test"))
    monkeypatch.setattr(grouping, "GROUPING_API_RETRIES", 1)
    monkeypatch.setattr(grouping, "post_chat_completion", post)
    said = rows(*lines)
    snapshot = resolve_provider_snapshot(core.RUNTIME_SETTINGS)
    context = RuntimeContext(task_language=language, requested_language=language, provider_snapshot=snapshot)
    with language_scope(language), activate_runtime_context(context, legacy=core), core.capture_review_items():
        cues = grouping.group_subtitles(said, [], [], use_ai=True, provider_snapshot=snapshot)
        shown = finalize_cues(list(cues), said, [], [], said[-1].end + 5, 30., core)
    assert requests
    return [cue.text for cue in shown]


@pytest.mark.parametrize("language,before,after", [("zh", "我们一共是12", "3个人在这里"), ("ja", "全部で合計は12", "3人になります")])
def test_the_ai_may_put_both_lines_in_one_caption(monkeypatch, language, before, after):
    shown = finished(monkeypatch, language, lambda body: [body["total_length"]], (1., "S01", before), (2.02, "S01", after))
    assert shown == [before + " " + after]


@pytest.mark.parametrize("language,before,after", [("zh", "我们一共是12", "3个人在这里"), ("ja", "全部で合計は12", "3人になります")])
def test_no_caption_begins_with_the_space(monkeypatch, language, before, after):
    def no_answer(body):
        raise RuntimeError("no answer")
    lines = (1., "S01", before), (5., "S01", after)
    assert finished(monkeypatch, language, no_answer, *lines) == [before, after]
    assert finished(monkeypatch, language, lambda body: [body["total_length"]], *lines) == [before, after]


def test_short_japanese_captions_that_are_joined_keep_their_numbers_apart():
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.cue_cleanup import merge_japanese_sentence_cues
    with language_scope("ja"):
        joined = merge_japanese_sentence_cues([SubtitleCue(1, 1., 2., "合計は12", speaker="S01"), SubtitleCue(2, 2.02, 2.6, "3人", speaker="S01")])
    assert [cue.text for cue in joined] == ["合計は12 3人"]
