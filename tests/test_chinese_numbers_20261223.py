"""2026-12-23 (user): the numbers of a MOSS PRO recording came back in Chinese numerals (一百五十五的攻, 30三十以上的).

One rule for every recognition model, run on the source's own words: digits below ten thousand, digits
with 万 / 亿 above, idioms, names, dates and codes left alone, and the same result however often it runs.
"""
from copy import deepcopy

import pytest

import subtitle_core as legacy
from twobyteasr.glossary.source_review_policy import preserve_source_for_delivery
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules.number_fidelity import format_numbers, numeric_event_values
from twobyteasr.subtitle_rules.punctuation_style import MODE_ADD, MODE_NONE, style_text

ASKED = {
    '一': '1', '十': '10', '三十': '30', '一百五十五': '155', '一百四十五': '145', '一千': '1000', '三千五百': '3500',
    '九千九百九十九': '9999', '一万': '1万', '一万五千': '1.5万', '十万': '10万', '一百万': '100万', '一千万': '1000万',
    '一亿': '1亿', '十亿': '10亿', '一百二十三亿': '123亿', '百分之十五': '15%', '百分之三点五': '3.5%', '零点五': '0.5',
    '负三十': '-30', '三到四人': '3～4人', '一到三人': '1～3人', '三至五个': '3～5个', '三倍': '3倍', '十五级': '15级',
    '一百五十五的攻': '155的攻', '啊 一百五十五的攻 一百四十五的魔攻': '啊 155的攻 145的魔攻',
    # The model heard it twice. Both stay, and they never run together into 3030.
    '30三十以上的': '30 30以上的', '三十 三十以上的': '30 30以上的', '三十，三十以上的': '30，30以上的',
}
KEPT = ('一下 一起 一直 一样 一定 一点也不 万一 千万不要 乱七八糟 三心二意 一模一样 十分感谢 二百五 一五一十 十万火急 十万八千里 百分之百',
        '1～3人 3～4人 10亿 1.5万 155 -30 3.5%', '十几个 二三十个 一百来个 三四百 几十万 一万多 二十多岁',
        '二零二五年十二月三号 五点三十分 晚上十一点 十二月 三月八号', 'RTX4090 v1.0.5 S0PP 编号001 007 型号RTX12345 电话13812345678',
        '胜负三十分钟后揭晓'.replace('三十', '30'), '有一个问题 两个人 第一次 第三章', '双十一 大年三十 三十而立 五五开 一三五')
MORE = {
    '我三十 你四十': '我30 你40', '现在三十血': '现在30血', '等级五十五': '等级55', '他打了我三十下': '他打了我30下',
    '这波一千八的伤害': '这波1800的伤害', '一万五': '1.5万', '两千五': '2500', '一千零八': '1008', '一万零五': '1.0005万',
    '三百两银子': '300两银子', '一百一个': '一百一个', '一百五级': '150级', '从一到十级': '从1到10级', '五到十分钟': '5～10分钟', '3到4人': '3～4人',
    '百分之十到百分之二十': '10%～20%', '四到三个': '4到3个', '六十帧': '60帧', '三十年': '30年', '十一点伤害': '11点伤害',
    '胜负三十': '胜负30', '负一楼': '负一楼', '一万一千': '1.1万', '还剩一百二十三': '还剩123',
}


# 2026-12-24, an independent reading of the rule: a numeral is a number only where something is counted.
WORDS = ('周五十点开播 周六十点 周三十二点 星期五十一点 初三十点 周一到周五', '十二月二十五 正月十五 八月十五 腊月二十三 五月二十 十一去哪玩 国庆十一',
         '一百一天 酒店三百一晚上 一百一斤 五百一顿 两百一小时 两百一盒 一万一平 三千五一个月 血一百二话不说',
         '数十万人 幾十萬人 二十幾個 一百來個 四十餘人 三十好几', '八到十点 十一到十二点 三到五点 十点一刻 五点差三分',
         '十二指肠 十六夜咲夜 山本五十六 二十四史 十三姨 萧十一郎 十四行诗 四十二章经 五十岚 十亿之镜 最终幻想十六',
         '此地无银三百两 弱水三千 飞流直下三千尺 一键三连 北斗七星 一分钱一分货 一刀两断 四分五裂 五台山 五星红旗',
         '三分之一的血 三分之二 吃一点零食 快一点三二一冲 数量一致 一个零件 只有一行 兩個 兩條', '今天赢了5场，负3场')
COUNTED = {
    '战绩胜二十场负十五场': '战绩胜20场负15场', '减负三十分钟': '减负30分钟', '负三到负五': '-3到-5', '气温负三十度': '气温-30度',
    '总数一百五': '总数150', '在线人数十万': '在线人数10万', '一百五左右': '150左右', '两百一的伤害': '210的伤害', '三百两银子': '300两银子',
    '一周五次': '一周5次', '三百六十五天': '365天', '打了三百': '打了300', '百分之三百的伤害': '300%的伤害', '掉了五十滴血': '掉了50滴血',
}


@pytest.mark.parametrize('source,expected', [*ASKED.items(), *((text, text) for text in (*KEPT, *WORDS)), *MORE.items(), *COUNTED.items()])
def test_the_spelling_and_that_it_never_changes_again(source, expected):
    actual, events = format_numbers(source)
    assert actual == expected
    assert format_numbers(actual) == (actual, [])
    for event in events:
        assert source[event['start']:event['end']] == event['source']
        assert actual[event['output_start']:event['output_end']] == event['value']
    assert numeric_event_values(actual) == numeric_event_values(source)


def test_traditional_source_keeps_its_script():
    for source, expected in {'一萬': '1萬', '一萬五千': '1.5萬', '十億': '10億', '百分之三點五': '3.5%', '負三十': '-30',
                             '三至五個': '3～5個', '十五級': '15級', '一個 一樣 一點也不 萬一 千萬不要 亂七八糟': None}.items():
        assert format_numbers(source)[0] == (expected or source)


def test_japanese_names_are_not_read_as_chinese_amounts():
    with activate_runtime_context(RuntimeContext(task_language='ja', requested_language='ja'), legacy=legacy):
        assert format_numbers('三億円事件')[0] == '三億円事件'
        assert format_numbers('十二万三千円')[0] == '十二万三千円'


def test_names_keep_their_numerals():
    terms = ('最终幻想十四', '二十里香', '五十岚', '十亿之镜')
    text = '最终幻想十四 五十岚 用了二十里香和十亿之镜 打了五十'
    assert format_numbers(text, protected_terms=terms)[0] == '最终幻想十四 五十岚 用了二十里香和十亿之镜 打了50'


def recording(*texts, speaker='R001_S04'):
    rows, at = [], 0.
    for index, text in enumerate(texts, 1):
        words = [WordUnit(at + i * .15, at + (i + 1) * .15, char, .9) for i, char in enumerate(text) if char != ' ']
        rows.append(SpeechSegment(index, at, at + len(text) * .15, text, .9, words, speaker=speaker))
        at += len(text) * .15 + .6
    return rows


def deliver(rows, *, polish, digits=True, changed=(), terms=()):
    context = RuntimeContext(task_language='zh', requested_language='zh', glossary_snapshot=snapshot_from_pairs([(t, t) for t in terms]),
                             enable_domain_terms=bool(terms), asr_settings_snapshot={'switches': {
                                 'enable_ai_polish': polish, 'prefer_arabic_numbers': digits, 'use_ai_grouping': False}})
    with activate_runtime_context(context, legacy=legacy):
        analysis = deepcopy(rows)
        for index, text in dict(changed).items():
            analysis[index].text = text
        preserve_source_for_delivery(rows, analysis, record=lambda *a, **k: None)
        cues = legacy.group_subtitles(rows, use_ai=False)
        return rows, cues


@pytest.mark.parametrize('polish', [False, True])
def test_a_recording_is_delivered_in_digits_whether_or_not_proofreading_ran(polish):
    """MOSS PRO writes Chinese numerals; the AI batch that would have confirmed them was off, or failed."""
    from twobyteasr.subtitle_rules.output import render_srt, render_txt
    source = ['啊 一百五十五的攻 一百四十五的魔攻', '三十，三十以上的', '三到四人就够了 负三十', '这个要一万五千金币', '一点也不贵 千万不要卖']
    rows, cues = deliver(recording(*source), polish=polish)
    text = ' '.join(cue.text for cue in cues)
    for wanted in ('155的攻', '145的魔攻', '3～4人', '-30', '1.5万金币', '一点也不贵', '千万不要'):
        assert wanted in text, text
    assert '30，30以上' in text and '34人' not in text and '三十' not in text
    for output in (render_txt(cues), render_srt(cues), *(' '.join(style_text(cue.text, mode).text for cue in cues)
                                                         for mode in (MODE_ADD, MODE_NONE))):
        assert '3～4人' in output and '-30' in output and '155' in output and '3030' not in output
    # Each written number sits where its words were spoken.
    first = rows[0]
    assert [(round(w.start, 2), round(w.end, 2)) for w in first.words if w.text == '155'] == [(.3, 1.05)]
    assert all(a.end <= b.start + 1e-6 for a, b in zip(first.words, first.words[1:]))
    assert first.caption_arbitration['numeric_formatting'][-1]['source'] == source[0]        # the original words stay on record


def test_the_ai_cannot_change_an_amount_and_the_switch_still_decides():
    rows, _cues = deliver(recording('还剩四十抽'), polish=True, changed={0: '还剩400抽'})
    assert rows[0].text == '还剩40抽'
    rows, _cues = deliver(recording('还剩四十抽'), polish=True, digits=False)
    assert rows[0].text == '还剩四十抽'


def test_sung_lines_keep_their_words():
    rows = recording('九百九十九朵玫瑰')
    rows[0].caption_arbitration['background_music_evidence'] = True
    assert deliver(rows, polish=False)[0][0].text == '九百九十九朵玫瑰'
