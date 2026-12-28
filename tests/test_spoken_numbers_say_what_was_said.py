"""Spoken numbers keep their value: 三千五 was written 3005, 一万二 10002, 3万5 300005 and 三点一刻 3.1刻."""
import copy

import pytest

import subtitle_core as legacy
from twobyteasr.recognition.pipeline_runtime import finalize_cues
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.number_fidelity import (
    format_numbers, numeric_event_values, numeric_spans, numeric_unsafe_cut_offsets)


def check(source, expected):
    actual, events = format_numbers(source)
    assert actual == expected
    assert format_numbers(actual)[0] == actual, 'a second pass changes nothing'
    assert all(actual[e['output_start']:e['output_end']] == e['value'] for e in events)


@pytest.mark.parametrize('source,expected', [
    ('三千五', '3500'), ('一共二百五', '一共250'), ('一万二', '12000'), ('十万五', '105000'), ('一亿二', '120000000'),
    ('伤害三千五', '伤害3500'), ('加一千八', '加1800'), ('一万二千三', '12300'), ('一千一百一', '1110'),
    ('三千五到四千', '3500到4000'), ('四千八比三千五', '4800比3500'), ('百分之一百五', '150%'),
    ('三千五块', '3500块'), ('一万二金币', '12000金币'), ('三千五伤害', '3500伤害'),
])
def test_a_last_digit_without_its_unit_counts_in_the_next_unit_down(source, expected):
    check(source, expected)
    assert numeric_event_values(source) == numeric_event_values(expected)


@pytest.mark.parametrize('source,expected', [
    ('三千零五', '3005'), ('一万零二', '10002'), ('一万〇二', '10002'), ('二百五十', '250'), ('一百二十五', '125'),
    ('一万二千', '12000'), ('三千五百', '3500'), ('一百零五个', '105个'), ('二十五', '25'), ('十五', '15'),
])
def test_a_number_said_in_full_is_unchanged(source, expected):
    check(source, expected)


@pytest.mark.parametrize('source,expected', [
    ('一共3万5', '一共35000'), ('3万5千', '35000'), ('一共三万5', '一共35000'), ('1亿2000万', '120000000'),
    ('1亿两千万', '120000000'), ('一共3万5000', '一共35000'), ('2万3千4百', '23400'), ('2万5金币', '25000金币'),
    ('三百50', '350'), ('三千05', '3005'),
])
def test_an_amount_written_half_in_digits_is_one_number(source, expected):
    check(source, expected)


@pytest.mark.parametrize('source', ['3万50000', '三万3万', '1.5万5', '1亿20000000'])
def test_two_amounts_side_by_side_are_not_pushed_together(source):
    check(source, source)


@pytest.mark.parametrize('source,expected', [
    ('一共三百一个', '一共三百一个'), ('充一百一次', '充一百一次'), ('三百两个', '三百两个'), ('只有一百一晚', '只有一百一晚'),
    ('充3万5次', '充3万5次'), ('3万两个', '30000两个'), ('编号二百五', '编号二百五'), ('第一百五', '第一百五'),
    ('一共三百五点三', '一共三百五点三'),
])
def test_what_may_be_two_amounts_or_a_code_stays_as_spoken(source, expected):
    """三百一个 is 300 for each one, neither 301 nor 310."""
    check(source, expected)


@pytest.mark.parametrize('source', ['一百五六', '三千五六', '二百五六十', '一万二三', '3万五六'])
def test_a_rough_amount_stays_as_spoken(source):
    check(source, source)


@pytest.mark.parametrize('source', ['十点一刻集合', '三点一刻', '我们八点三刻见', '两点一刻钟'])
def test_a_quarter_past_is_a_time(source):
    check(source, source)
    at = source.index('点')
    assert any(a < at and at + 2 < b for a, b in numeric_spans(source))


def test_a_decimal_is_still_a_decimal():
    check('三点一', '3.1')
    check('圆周率三点一四', '圆周率3.14')


def test_japanese_text_is_not_read_as_the_chinese_short_form():
    """In Japanese 三千五 is 3005; a Japanese line may stand in a recording whose language is found by itself."""
    check('三千五、です', '三千五、です')


@pytest.mark.parametrize('source', ['伤害三千五啊', '一共3万5啊', '播放量1亿2000万了'])
def test_no_line_break_falls_inside_such_a_number(source):
    (start, end), = [span for span in numeric_spans(source)]
    assert set(range(start + 1, end)) <= numeric_unsafe_cut_offsets(source)


def test_the_time_of_the_number_is_the_time_it_was_said(monkeypatch):
    from twobyteasr.subtitle_rules import number_fidelity
    monkeypatch.setattr(number_fidelity, 'preference', lambda: True)
    words = [WordUnit(i * .2, (i + 1) * .2, c, .9) for i, c in enumerate('伤害3万5啊')]
    segment = SpeechSegment(1, 0, 1.4, '伤害3万5啊', .9, words, speaker='S01')
    number_fidelity.format_segment(segment, protected_terms=())
    assert segment.text == ''.join(w.text for w in segment.words) == '伤害35000啊'
    assert [(round(w.start, 3), round(w.end, 3)) for w in segment.words if w.text == '35000'] == [(.4, 1.0)]
    again = copy.deepcopy(segment)
    number_fidelity.format_segment(again, protected_terms=())
    assert again == segment


def test_a_recording_reaches_the_subtitles_with_the_right_numbers():
    source = '这一下伤害三千五 我们十点一刻集合 一共3万5 三百一个'
    words = [WordUnit(i * .12, (i + 1) * .12, c, .9) for i, c in enumerate(source) if c != ' ']
    segment = SpeechSegment(1, 0, len(source) * .12, source, .9, words, speaker='S01')
    context = RuntimeContext(asr_settings_snapshot={'switches': {
        'prefer_arabic_numbers': True, 'enable_ai_polish': False, 'use_ai_grouping': False}})
    with activate_runtime_context(context, legacy=legacy):
        segments = legacy.apply_editorial_segment_rules([segment])
        cues = finalize_cues(legacy.group_subtitles(segments, use_ai=False), segments, [], [], segment.end, 30, legacy)
    assert ''.join(c.text for c in cues).replace(' ', '') == '这一下伤害3500我们十点一刻集合一共35000三百一个'
