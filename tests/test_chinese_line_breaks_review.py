"""Chinese line breaks, second round: what independent reviewers found in the reported hour's fix (2026-12-23).

``|`` is a line end the model wrote, ``^`` the edge of a recognizer row 0.05 s
apart, ``~`` one with 0.3 s of silence. No request leaves the machine.
"""
import json
import re
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import grouping, grouping_quality, grouping_request, segmentation_profiles
from twobyteasr.subtitle_rules.ai_boundary_policy import (inspect, select_model_boundary_domain, snap_offset_errors,
                                                          trust_agreed_seams)
from twobyteasr.subtitle_rules.boundary_refine import refine_boundaries
from twobyteasr.subtitle_rules.grouping_contract import GroupingContractError, parse_grouping_response
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.output import validate_final_cues
from twobyteasr.subtitle_rules.sentence_heads import head_role, settle_heads
from twobyteasr.subtitle_rules.text_rules import content_exact

P, Q = '今天我们继续来玩这个游戏', '然后看看能不能过这一关'


@pytest.fixture(autouse=True)
def chinese():
    with language_scope('zh'):
        yield


def row(number, text, start, *, end=None, speaker='S00'):
    return SpeechSegment(number, start, end or start+max(.3, .18*len(content_exact(text))), text, .9, [], speaker=speaker)


def rows_of(spec, *, each=.18):
    """The recognizer's rows of a ``spec``."""
    rows, start = [], 0.
    for part in re.split('([\\^~])', spec):
        if part in '^~':
            start += .05 if part == '^' else .3
            continue
        text = part.replace('|', '')
        end = start+max(.3, each*len(content_exact(text)))
        rows.append(row(len(rows)+1, text, start, end=end))
        start = end
    return rows


def lines_in(spec):
    return [piece for piece in re.split('[|^~]+', spec) if piece]


def finished(spec, *, names=()):
    """The lines the free steps make of the model's ``spec``."""
    rows = rows_of(spec)
    with grouping_quality.film_names([row(1, text, 0.) for text in (*names, *(r.text for r in rows))]):
        quality = grouping_quality.quality_for_segments(rows)
        select_model_boundary_domain(quality)
        cuts, _ = parse_grouping_response(json.dumps(dict(lines=lines_in(spec)), ensure_ascii=False), quality.index.text,
                                          lines_only=True, places=quality.likely_line_ends())
        trust_agreed_seams(quality, cuts)
        quality.written_lines = True
        cuts, _ = snap_offset_errors(quality, cuts)
        cuts, _ = settle_heads(quality, cuts)
        cuts = refine_boundaries(quality, sorted(set(cuts) | quality.required))
    return quality, [quality.index.slice(a, b).strip() for a, b in zip([0, *cuts], cuts)]


@pytest.fixture
def whole_route(monkeypatch):
    """group_subtitles with a model that writes ``lines``; returns (cues, number of requests, context)."""
    snapshot = resolve_provider_snapshot({'models': {'ai_service': 'custom', 'provider_profiles': {
        'custom': {'base_url': 'http://127.0.0.1:1/v1', 'model': 'fixture'}}}})
    monkeypatch.setattr(grouping, 'GROUPING_API_RETRIES', 1)

    def run(rows, lines, *, settings=None, **context):
        requests = []

        def complete(messages, **_options):
            requests.append(messages)
            whole = 'text' in json.loads(messages[-1]['content'])
            return json.dumps(dict(lines=lines), ensure_ascii=False) if whole else '{"windows":[]}'
        monkeypatch.setattr(grouping, 'provider_for_stage', lambda *a, **k: SimpleNamespace(complete=complete))
        active = RuntimeContext(task_language='zh', requested_language='zh', asr_settings_snapshot=settings, **context)
        with activate_runtime_context(active, legacy=core):
            cues = grouping.group_subtitles(rows, use_ai=True, provider_snapshot=snapshot)
            validate_final_cues(cues, rows, rows[-1].end+5., validate_text=False)      # the long-recording delivery check
        return cues, requests, active
    return run


# ---- the reported film ------------------------------------------------------

@pytest.mark.parametrize('spec,wanted', [
    ('现在只剩|2点魔力值了', '现在只剩2点魔力值了'),
    ('这是一场怪盗|针对皇家银行的盗窃案', '这是一场怪盗针对皇家银行的盗窃案'),
    ('贵族信任我|是因为他们真的能|从我的项目中赚钱', '贵族信任我|是因为他们真的能从我的项目中赚钱'),
    ('夹层的事没有被人发现所|^再度打开门|打开保险箱本身时', '夹层的事没有被人发现|所再度打开门|打开保险箱本身时'),
    ('满脸兴奋~像是|要进行一场期待已久的冒险', '满脸兴奋|像是要进行一场期待已久的冒险'),
    ('对那很明显就是银行|^这边要监守自盗嘛', '对那很明显就是银行这边|要监守自盗嘛'),
    ('他和我朋友自己|缝的一件衣服', '他和我朋友自己缝的一件衣服'),
    ('这事没了您|这也太资本家了吧这个', '这事没了|您这也太资本家了吧这个'),
    ('名片啊^我感觉可以跳过动画了', '名片啊|我感觉可以跳过动画了'),
    # held out: the same faults in other words
    ('现在就剩|3个人还活着', '现在就剩3个人还活着'),
    ('警察|关于这起案件的调查报告', '警察关于这起案件的调查报告'),
    ('那很明显就是你|自己在捣鬼', '那很明显就是你自己在捣鬼'),
    ('我刚才不是告诉过|你了吗你怎么又忘了', '我刚才不是告诉过你了吗|你怎么又忘了'),
    ('先把鸡蛋打散然后|倒进锅里', '先把鸡蛋打散|然后倒进锅里'),
    ('这个真不行了您|这也太贵了吧', '这个真不行了|您这也太贵了吧'),
    ('钥匙呀^我觉得可以先不用找了', '钥匙呀|我觉得可以先不用找了'),
    ('今天就先录到这里^大家晚安', '今天就先录到这里|大家晚安'),
])
def test_a_broken_phrase_is_joined_and_two_sentences_are_parted(spec, wanted):
    _, lines = finished(spec)
    assert lines == wanted.split('|')


@pytest.mark.parametrize('spec', [
    '我根本就没有想到|会在这里碰见你', '你别跟着我|我想一个人静一静', '这件衣服不适合我|颜色太亮了', '明天中午吃什么|面条还是饺子',
    '总共卖了200块|比上次多一点', '他在门口等你|快去吧别让他着急', '你先看着他|我去叫医生', '没有人帮他|他就自己一个人搬完了',
    '你说得对|我确实应该早点告诉他', '从这里到机场|大概要四十分钟', '刚才那个电话|是谁打来的', '你们两个|过来帮我抬一下桌子',
    '我叫他|^他不理我', '我看见他们了|^就在前面那个路口', '你别管我|我自己能走', '打完这一把|我们就去吃饭吧', '你跟着我|就不会迷路',
    '你看见他|就告诉我一声', '这一枪打中他|就赢了', '他老是欺负我|也没人管', '给我来10串|再加两瓶啤酒', '他一个人去的|没有告诉任何人',
])
def test_a_line_the_model_ended_right_stays(spec):
    _, lines = finished(spec)
    assert lines == lines_in(spec)


def test_a_name_is_known_from_the_rest_of_the_film():
    """The tokenizer reads 预告信 as a verb and a noun; the film writes it as one word again and again."""
    letters = ('那封预告信是假的', '预告信在哪里', '你看过预告信吗')
    names = grouping_quality.names_in_film(letters)
    assert '预告信' in {''.join(parts) for parts in names}
    _, lines = finished('第二封警方|作为证物收起来的|预告信', names=letters)
    assert lines == ['第二封警方作为证物收起来的预告信']


# ---- 14 is preferred, 17 is allowed -----------------------------------------

@pytest.mark.parametrize('text', ['他就是当年被所有人误会的那个孩子', '我从来没见过这么不讲道理的客人', '他昨天弄丢了我最喜欢的那把雨伞',
                                  '我们已经看完了昨天刚买的新电影'])
def test_a_line_no_cut_can_help_is_accepted_without_another_request(whole_route, text):
    rows = rows_of('~'.join((text, P, Q)))
    cues, requests, _ = whole_route(rows, [text, P, Q])
    assert [cue.text for cue in cues] == [text, P, Q]
    assert len(requests) == 1


@pytest.mark.parametrize('text', ['我先去洗个澡你们要是饿了就先吃', '他没有说话只是点了点头就走了出去', '门没有锁你自己推开门进来就可以了',
                                  '他就是当年被所有人误会的那个孩子的亲生父亲'])
def test_a_long_line_with_a_good_place_inside_is_still_refused(text):
    quality, _ = finished(text)
    assert any(issue['kind'] == 'length' for issue in inspect(quality, [quality.total]))


def test_a_pause_or_hurried_speech_is_no_reason_to_keep_a_long_line():
    text = '他就是当年被所有人误会的那个孩子'
    total = len(text)
    assert grouping_quality.quality_for_segments([row(1, text, 0., end=3.)]).intact_overhang(0, total)
    assert not grouping_quality.quality_for_segments([row(1, text, 0., end=1.1)]).intact_overhang(0, total)       # too fast to read
    assert not grouping_quality.quality_for_segments([row(1, text, 0., end=5.4)]).intact_overhang(0, total)       # longer than 5 s


# ---- the number of characters the user asked for ----------------------------

@pytest.mark.parametrize('wish,longest,whole', [
    ('每行最多10个字，绝对不能超过10个字。', 10, 0), ('每条字幕不要超过十二个字', 12, 0), ('每行8到12个字', 12, 0),
    ('中文最多12个字，英文最多30个字符', 12, 0), ('每行最多16个字', 14, 16),
    ('不要少于5个字', 14, 17), ('喜欢短一点', 14, 17), ('最多30个字', 14, 17),
])
def test_the_users_number_is_the_limit_everywhere(wish, longest, whole):
    settings = dict(grouping_prompts=dict(zh=wish))
    with activate_runtime_context(RuntimeContext(task_language='zh', asr_settings_snapshot=settings), legacy=core):
        profile = segmentation_profiles.current_profile()
        assert (profile.hard_max, profile.intact_max) == (longest, whole)
        prompt = grouping_request.grouping_system_prompt(14, 5.)
        assert f'每行最多{longest}个字' in prompt.splitlines()[-2]
        quality = grouping_quality.quality_for_segments([row(1, '他昨天弄丢了我最喜欢的雨伞', 0.)])
        assert quality.max_chars == longest


def test_lines_the_user_wanted_short_are_not_joined_again(whole_route):
    rows = rows_of('有没有人知道|这个怎么解锁~去把它打开看看吧')
    wanted = ['有没有人知道', '这个怎么解锁', '去把它打开看看吧']
    cues, _, _ = whole_route(rows, wanted, settings=dict(grouping_prompts=dict(zh='每行最多10个字')))
    assert [cue.text for cue in cues] == wanted


def test_saving_the_built_in_text_is_no_wish():
    settings = dict(grouping_prompts=dict(zh=grouping_request.default_grouping_guidance('zh')))
    with activate_runtime_context(RuntimeContext(task_language='zh', asr_settings_snapshot=settings), legacy=core):
        assert segmentation_profiles.current_profile().hard_max == 14
        assert not grouping_request.custom_grouping_guidance('zh')


# ---- whose word is it -------------------------------------------------------

@pytest.mark.parametrize('text,following', [
    ('我一直在门口等你', '快一点行不行'), ('你先等等我', '有没有人知道怎么走'), ('谢谢你们能来看我', '有没有人知道怎么走'),
    ('你倒是帮我', '就这么简单啊'), ('大家都支持他', '没有想到会这样'), ('老师刚表扬了我', '真的假的啊'),
])
def test_the_object_stays_with_its_verb(text, following):
    assert head_role(text, following, gap=.05) not in ('next', 'either')


def doubtful(**changes):
    """(rows, coverage, mark) of a last word of 2.2 s nobody else heard, as recognition/tail_evidence.py lists it."""
    first = row(1, '一定很漂亮这', 0., end=3.2)
    first.words = [WordUnit(i*.2, (i+1)*.2, x, .9) for i, x in enumerate('一定很漂亮')]+[WordUnit(1., 3.2, '这', .9)]
    item = dict(start=1., end=3.2, text=first.text, suffix='这', action='review') | changes
    mark = dict(timestamp=1., category='句尾待试听', detail='末字「这」只有主识别给出', cue_id=None)
    return [first, row(2, '是什么地方啊', 3.3), row(3, P, 4.7), row(4, Q, 7.2)], dict(final_words=[item]), mark


@pytest.mark.parametrize('lines', [['一定很漂亮这', '是什么地方啊'], ['一定很漂亮', '这是什么地方啊']])
def test_a_word_listed_for_listening_stays_and_keeps_its_mark(whole_route, lines):
    rows, coverage, mark = doubtful()
    cues, _, context = whole_route(rows, [*lines, P, Q], speech_coverage=coverage, review_items=[mark])
    assert [cue.text for cue in cues[:2]] == ['一定很漂亮这', '是什么地方啊']
    assert cues[1].start >= 3.2
    from twobyteasr.subtitle_rules.sentence_heads import name_heard_lines
    for number, cue in enumerate(cues, 1):
        cue.cue_id = number
    with activate_runtime_context(context, legacy=core):
        name_heard_lines(cues)
    assert (mark['cue_id'], mark['text']) == (1, '一定很漂亮这')


def test_a_long_last_word_is_not_moved_to_the_next_line_even_when_nothing_lists_it(whole_route):
    rows, _, _ = doubtful()
    cues, _, _ = whole_route(rows, ['一定很漂亮这', '是什么地方啊', P, Q])
    assert [cue.text for cue in cues[:2]] == ['一定很漂亮这', '是什么地方啊']


# ---- numbers ----------------------------------------------------------------

@pytest.mark.parametrize('text', ['我们下午三点二十集合吧', '现在是八点二十五了'])
def test_a_time_of_day_is_no_decimal(text):
    from twobyteasr.subtitle_rules.number_fidelity import format_segment
    segment = row(1, text, 0.)
    format_segment(segment, source_text=text)
    assert '.' not in segment.text and '十' in segment.text


@pytest.mark.parametrize('unit', ['号窗口', '名玩家', '公里远', '颗钻石', '折优惠', '期节目'])
def test_a_number_is_not_parted_from_its_unit(whole_route, unit):
    left, right = '我们一共有了10', unit+'真的假的'
    cues, _, _ = whole_route(rows_of(left+right+'~'+P, each=.2), [left, right, P])
    assert left not in [cue.text for cue in cues]


@pytest.mark.parametrize('version', ['numeric-events-conservative-v4', 'numeric-events-conservative-v3'])
def test_a_paid_draft_of_an_older_number_rule_can_still_be_resumed(version):
    from twobyteasr.subtitle_rules import number_fidelity
    assert version in number_fidelity.OLDER_RULE_VERSIONS and number_fidelity.RULE_VERSION != version


# ---- reading the answer -----------------------------------------------------

def parsed(text, lines, places=()):
    cuts, _ = parse_grouping_response(json.dumps(dict(lines=lines), ensure_ascii=False), text, lines_only=True, places=places)
    return [content_exact(text)[a:b] for a, b in zip([0, *cuts], cuts)]


def test_a_number_written_another_way_is_no_changed_text():
    text = '大概要等1~3天才行吧你别着急'+P
    assert parsed(text, ['大概要等一到三天才行吧', '你别着急', P]) == [content_exact('大概要等1~3天才行吧'), '你别着急', P]
    with pytest.raises(GroupingContractError):
        parsed(text, ['大概要等一到五天才行吧', '你别着急啊你', P+'吧'])


@pytest.mark.parametrize('missing', ['我马上就来', '他在哪里'])
def test_one_forgotten_line_does_not_cost_the_others(whole_route, missing):
    others = [P, Q, '我觉得应该没有什么问题', '那边有个箱子你去看看', '他说他也不知道', '这个地方真的好大啊', '哎呀怎么又死了', '我们先走到前面看看']*2
    texts = [*others[:9], missing, *others[9:]]
    cues, requests, _ = whole_route(rows_of('^'.join(texts), each=.2), others)
    assert [cue.text for cue in cues] == texts
    assert len(requests) == 1


def test_two_rewritten_lines_are_still_refused():
    with pytest.raises(GroupingContractError):
        parsed(P+Q, ['今天咱们接着来玩这个游戏', '然后瞧瞧能不能过这一关'])


# ---- what was counted stays with its number -----------------------------------

@pytest.mark.parametrize('answer,wanted', [
    ('我今天抓到了三只|兔子准备带回家养', '三只兔子'), ('上个月我看了五部|电影都不怎么好看', '五部电影'),
    ('这个BOSS有两个|阶段第二阶段会放全屏技能', '两个阶段'), ('房间里有三个|人一个在睡觉', '三个人'),
    ('他一口气吃了5个|包子还喝了两碗粥', '5个包子'), ('我们打个|赌吧输了请我喝奶茶', '打个赌'),
    ('你敢不敢跟我打个赌|输的人请吃饭', '打个赌')])
def test_a_cut_between_the_number_and_what_it_counts_is_repaired(whole_route, answer, wanted):
    cues, _, _ = whole_route(rows_of(P+'~'+answer.replace('|', '')+'~'+Q), [P, *answer.split('|'), Q])
    assert any(wanted in cue.text for cue in cues), [cue.text for cue in cues]


@pytest.mark.parametrize('answer', ['那家餐厅我去过两次|服务态度不太好', '我要三个|老板给我装起来'])
def test_a_count_that_ends_its_sentence_keeps_the_cut(whole_route, answer):
    cues, _, _ = whole_route(rows_of(P+'~'+answer.replace('|', '')+'~'+Q), [P, *answer.split('|'), Q])
    assert [cue.text for cue in cues[1:-1]] == answer.split('|')
