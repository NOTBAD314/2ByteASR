"""2026-12-26 (user): 五条悟 was delivered as 5条悟. A numeral in a name or a word is no amount.

The evidence is the grammar around the classifier, the words a dictionary knows, the confirmed glossary
and the other lines of the same film. Where it is not enough the numeral stays as heard.
"""
from copy import deepcopy

import pytest

import subtitle_core as legacy
from twobyteasr.glossary.source_review_policy import preserve_source_for_delivery
from twobyteasr.glossary.terminology import GlossaryLibrary, GlossarySnapshot, TermEntry
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.number_fidelity import (OLDER_RULE_VERSIONS, RULE_VERSION, film_names, format_numbers,
                                                       numeric_event_values, numeric_unsafe_cut_offsets)

NAMES = ('五条在哪里', '叫上五条一起去', '五条说要加班', '五条的眼睛好看', '给五条看看', '这五条悟也太强了', '五條老師來了', '九條裟羅',
         '只有四宫会', '只有七海能打', '加七海微信', '攻击七海的弱点', '只有十六夜能打', '只有五十岚来了', '只有六道骸', '只有八重神子',
         '三轮霞来了', '六小龄童来了', '三小姐请坐', '石田三成', '三日月宗近', '五月老师')
SAYINGS = ('接二连三出事', '二元论', '一元化管理', '三段式的结构', '一连三天', '一小部分人', '零星几个', '退一万步说', '一百個不樂意', '一百个小心',
           '他得了十分严重的病', '只有十分努力才行', '十三点了')
AMOUNTS = {
    '三条命': '3条命', '五条鱼': '5条鱼', '五條魚': '5條魚', '我有五条消息': '我有5条消息', '五條訊息': '5條訊息', '五条很长的鱼': '5条很长的鱼',
    '一共五条没打': '一共5条没打', '还有五条': '还有5条', '这五条都要背': '这5条都要背', '十五条公告': '15条公告', '打了三轮': '打了3轮', '三轮过后': '3轮过后',
    '只有三家店开着': '只有3家店开着', '只有三道题': '只有3道题', '还剩三滴血': '还剩3滴血', '六小时后见': '6小时后见', '等级十五开放': '等级15开放',
    '一百个不同的人': '100个不同的人', '打了十分': '打了10分', '还剩五个五条家的人': '还剩5个五条家的人',
}
WHOLE = {   # both parts of an amount, or none
    '一米七五': '1米75', '八十八块八': '88块8', '五块八毛': '5块8毛', '两块五': '两块五', '两米二的床': '两米二的床', '三块五一斤': '三块五一斤',
    '两到三天': '2～3天', '一到两个人': '1～2个人', '从两到三级': '从2到3级', '四五十到六十人': '四五十到六十人', '三十到四五十个': '三十到四五十个',
    '十三点八秒': '13.8秒', '十三點五秒': '13.5秒',
}
ATTRIBUTES = {
    '力量六十五敏捷四十': '力量65敏捷40', '护甲现在是六百': '护甲现在是600', '法抗降低四十': '法抗降低40', '護甲現在是六百': '護甲現在是600',
    'AD一百二十': 'AD120', 'LV三十': 'LV30', 'P五十': 'P五十', 'LV12000': 'LV12000', '速度十分快': '速度十分快', '防御三十六计': '防御三十六计',
}


@pytest.mark.parametrize('source,expected', [*((text, text) for text in (*NAMES, *SAYINGS)), *AMOUNTS.items(), *WHOLE.items(), *ATTRIBUTES.items()])
def test_names_stay_and_amounts_are_written_in_digits(source, expected):
    actual, events = format_numbers(source)
    assert actual == expected
    assert format_numbers(actual) == (actual, [])                       # and it never changes again
    assert numeric_event_values(actual) == numeric_event_values(source)
    for event in events:
        assert source[event['start']:event['end']] == event['source']
        assert actual[event['output_start']:event['output_end']] == event['value']


def test_a_name_is_no_number_event_however_the_recogniser_wrote_it():
    assert numeric_event_values('五条悟来了') == numeric_event_values('5条悟来了') == ()
    assert numeric_event_values('5条鱼') == numeric_event_values('五条鱼') == ('5',)
    assert numeric_event_values('还有5条没打') == ('5',)
    # An edit that writes the name with a digit is taken back.
    assert format_numbers('5条悟来了', source_text='五条悟来了')[0] == '五条悟来了'


@pytest.mark.parametrize('text,cuts', [('我说五条悟来了', {3, 4}), ('叫五条老师过来', {2, 3}), ('他接二连三出错', {2, 3, 4}), ('他跳了三米二', {4, 5})])
def test_no_line_break_inside_a_name_or_a_word(text, cuts):
    assert cuts <= numeric_unsafe_cut_offsets(text)


@pytest.mark.parametrize('language', ['ja', 'en'])
def test_other_languages_keep_their_events(language):
    with activate_runtime_context(RuntimeContext(task_language=language, requested_language=language), legacy=legacy):
        for text in ('五条悟', '三日月', '十三点三', '接二連三', '三輪車', 'AD一百二十'):
            assert format_numbers(text)[0] == text
        assert film_names(['五条老师']) == frozenset()


def test_a_name_in_one_line_is_a_name_in_the_others():
    assert film_names(['五條老師早', '我有三条命']) == {'五条'}           # one name in both scripts
    names = film_names(['五条悟来了', '我有三条命', '六道题都会'])
    assert names == {'五条'}
    assert format_numbers('叫你来五条')[0] == '叫你来5条'               # alone it reads as an amount
    assert format_numbers('叫你来五条', names=names)[0] == '叫你来五条'
    assert format_numbers('叫你来六条', names=names)[0] == '叫你来6条'
    assert format_numbers('五条鱼', names=names)[0] == '5条鱼'          # fish are counted in that film too
    assert film_names(['我有五条消息', '一共五条']) == frozenset()
    assert film_names([], ['五条悟']) == {'五条'}


def _rows(*texts):
    rows, at = [], 0.
    for index, text in enumerate(texts, 1):
        words = [WordUnit(at + i * .15, at + (i + 1) * .15, char, .9) for i, char in enumerate(text)]
        rows.append(SpeechSegment(index, at, at + len(text) * .15, text, .9, words, speaker='S01'))
        at += len(text) * .15 + .6
    return rows


def _deliver(*texts, entries=()):
    library = GlossaryLibrary('test', 'test', 'r1', terms=tuple(entries))
    context = RuntimeContext(task_language='zh', requested_language='zh', glossary_snapshot=GlossarySnapshot((library,)),
                             enable_domain_terms=bool(entries), asr_settings_snapshot={'switches': {'prefer_arabic_numbers': True}})
    rows = _rows(*texts)
    with activate_runtime_context(context, legacy=legacy):
        analysis = legacy.apply_editorial_segment_rules(deepcopy(rows), preserve_source_ids=True)
        preserve_source_for_delivery(rows, analysis, record=lambda *a, **k: None)
    return rows


def test_the_delivery_learns_the_name_from_another_line_and_forgets_it_with_the_film():
    rows = _deliver('我去叫你来五条', '五条老师今天请假', '他钓了五条鱼')
    assert [row.text for row in rows] == ['我去叫你来五条', '五条老师今天请假', '他钓了5条鱼']
    # The local analysis reads the same names, so it proposes no digits either.
    assert not any((row.caption_arbitration.get('terminology_polish') or {}).get('proposed_edits') for row in rows)
    assert _deliver('我去叫你来五条')[0].text == '我去叫你来5条'


def test_the_glossary_protects_aliases_and_names_the_family():
    entry = TermEntry('五条悟', ('五条五级', '五条'))
    snapshot = GlossarySnapshot((GlossaryLibrary('test', 'test', 'r1', terms=(entry,)),))
    literals, stems = snapshot.numeral_names
    assert set(literals) == {'五条悟', '五条五级'} and '五条' in stems
    # An alias that reads as an amount by itself does not freeze real amounts.
    protect = dict(protected_terms=literals, names=film_names((), stems))
    assert format_numbers('五条五级', **protect)[0] == '五条五级'
    assert format_numbers('叫你来五条 五条鱼', **protect)[0] == '叫你来五条 5条鱼'
    assert GlossarySnapshot().numeral_names == ((), ())


def test_drafts_of_every_earlier_rule_can_still_be_resumed():
    assert RULE_VERSION not in OLDER_RULE_VERSIONS
    assert OLDER_RULE_VERSIONS == tuple(f'numeric-events-conservative-v{n}' for n in range(int(RULE_VERSION[-1]) - 1, 2, -1))


# Added after the held-back run found the first two (2026-12-26); written with the fix, so no measure of it.
@pytest.mark.parametrize('text', ['然后五条就把领域打开了', '最后五条还是赢了', '目前五条的强度最高', '之后五条又回来了', '以前五条老是迟到',
                                  '两面三刀', '零号任务', '零号机'])
def test_a_word_ending_in_front_or_back_counts_nothing(text):
    assert format_numbers(text)[0] == text


@pytest.mark.parametrize('text, expected', [
    ('前五条都是错的', '前5条都是错的'), ('后五条我还没看', '后5条我还没看'), ('最后五条命了', '最后5条命了'),
    ('最后五条鱼钓完了', '最后5条鱼钓完了'), ('之前五条信息都删了', '之前5条信息都删了'), ('然后五条命全没了', '然后5条命全没了'),
])
def test_the_countable_thing_still_decides(text, expected):
    assert format_numbers(text)[0] == expected
