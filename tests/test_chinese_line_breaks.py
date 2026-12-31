"""Chinese line breaks: a sentence's first word goes to its own line, broken phrases are rejoined.

Named cases come from a reported hour (2026-12-23); the second half of each
table is speech that must stay as it is.
"""
import pytest

import subtitle_core  # noqa: F401 - import order of the grouping package
from twobyteasr.recognition.transcript_data import SpeechSegment
from twobyteasr.subtitle_rules import boundary_refine as refine, grouping_quality
from twobyteasr.subtitle_rules.ai_boundary_policy import select_model_boundary_domain
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.sentence_heads import head_role, spaced_restarts
from twobyteasr.subtitle_rules.text_rules import content_exact


@pytest.fixture(autouse=True)
def chinese():
    with language_scope('zh'):
        yield


def row(number, text, start, *, end=None, speaker='S00', raw=None):
    segment = SpeechSegment(number, start, end or start+max(.3, .18*len(content_exact(text))), text, .9, [], speaker=speaker)
    if raw:
        segment.caption_arbitration = dict(provider_source=dict(raw_sentence_text=raw))
    return segment


def broken(text):
    """``a|b|c`` -> (quality, cuts) of one spoken row."""
    pieces = text.split('|')
    quality = grouping_quality.quality_for_segments([row(1, ''.join(pieces), 0.)])
    select_model_boundary_domain(quality)
    cuts, total = [], 0
    for piece in pieces:
        total += len(content_exact(piece))
        cuts.append(total)
    return quality, cuts


def refined(text, **options):
    quality, cuts = broken(text)
    result = refine.refine_boundaries(quality, cuts, **options)
    return [quality.index.slice(a, b).strip() for a, b in zip([0, *result], result)]


# ---- the first word of the next sentence -----------------------------------

@pytest.mark.parametrize('text,following,role', [
    ('保密协议我', '我还要汇票地址确认', 'next'),
    ('白银城的黄金果我', '呃钻石是吧', 'next'),
    ('那是我的私人信件我', '我看它掉在地上', 'next'),
    ('格林还挺有名气的他', '遇害了', 'next'),
    ('银行刚才收到的预告信就', '就和这个长得一模一样', 'next'),
    ('神探阁下我', '我还是在外面等您吧', 'next'),
    # held out: written before the rules were run on them
    ('今天就先到这里吧我', '明天再过来看看', 'next'),
    ('这件事已经结束了但', '他们还不知道', 'next'),
    ('大家都准备好了就', '就等你一个人了', 'next'),
    ('那个箱子里面是空的他', '早就把东西拿走了', 'next'),
])
def test_the_first_word_of_a_sentence_joins_its_own_line(text, following, role):
    assert head_role(text, following, gap=.6) == role


@pytest.mark.parametrize('text,following', [
    # objects, answers, particles and whole words
    ('我一定会保护你', '快走吧'), ('这件衣服很适合他', '他一定会喜欢'), ('原来是你', '好久不见'),
    ('不是我', '是他干的'), ('谢谢你', '你真是个好人'), ('我把东西送给他', '他就走了'), ('这里面没有我', '也没有你'),
    ('你觉得呢', '我觉得可以'), ('我知道了', '那就这样吧'), ('他昨天说不去了', '今天又来了'), ('我们一起去吧', '好的'),
    ('他喜欢你', '你不知道吗'), ('我找一下你', '等下去找你'), ('她比我更喜欢他', '真的'), ('这个真好', '我喜欢'),
    ('你到底要不要', '不要我就走了'), ('啊这', '好搞笑啊'),
])
def test_ordinary_endings_stay_where_they_are(text, following):
    assert head_role(text, following, gap=.6) == ''


def test_a_long_silence_keeps_the_cut_and_another_speaker_is_never_joined():
    assert head_role('格林还挺有名气的他', '遇害了', gap=3.) != 'next'
    rows = [row(1, '格林还挺有名气的他', 0.), row(2, '遇害了', 2.2, speaker='S01')]
    quality = grouping_quality.quality_for_segments(rows)
    assert not quality.sentence_heads


def test_the_fixed_cut_moves_and_no_character_is_lost():
    rows = [row(1, '格林还挺有名气的他', 0.), row(2, '遇害了', 2.4)]
    quality = grouping_quality.quality_for_segments(rows)
    assert quality.sentence_heads == {9: 'next'}            # keyed by the recognizer's own cut
    assert 8 in quality.required and 9 not in quality.required and 9 in quality.forbidden
    assert content_exact(quality.index.text) == '格林还挺有名气的他遇害了'


def test_a_restart_keeps_its_audible_pause():
    rows = spaced_restarts([row(1, '那是我的私人信件我', 0.), row(2, '我看它掉在地上', 2.4)])
    assert ''.join(content_exact(r.text) for r in rows) == '那是我的私人信件我我看它掉在地上'


# ---- phrases cut in two ----------------------------------------------------

@pytest.mark.parametrize('before,after', [
    # the reported hour
    ('但是已经有10起案件|之后你|这一起不可能再是10起了', ['但是已经有10起案件之后', '你这一起不可能再是10起了']),
    ('银行|刚才收到的预告信', ['银行刚才收到的预告信']),
    ('我确实想到了|一个新解法', ['我确实想到了一个新解法']),
    # held out: other recordings
    ('对了等做完这些事|之后我们再去吃冰淇淋', ['对了等做完这些事之后', '我们再去吃冰淇淋']),
    ('因为今天轮到我做|家务 我都给忘了', ['因为今天轮到我做家务', '我都给忘了']),
    ('如果袋子上面没有|写名字 我就把它吃光', ['如果袋子上面没有写名字', '我就把它吃光']),
    ('怎么还有僵尸|啊', ['怎么还有僵尸啊']),
])
def test_a_broken_phrase_is_rejoined(before, after):
    assert refined(before) == after


@pytest.mark.parametrize('text', [
    '那是最大型的反应釜|能饮下天上的银河', '稳定且稀缺的渠道|利用价差收购国际回信券', '再这样下去迟早要出事故的|协会必须认真对待',
    '什么雇佣兵之类的|父亲我也要留下来', '哦还还没有 |要不要一起去吃去那边吃哦', '你势不两立 |过来过来老贼',
    '现在我们这边的阿布是74级|对方的阿布已经来到了', '里面了我我还是用的|之前的那个加尔的那一套', '他说的都是真的|你为什么不信',
    '这个地方我来过|你跟着我走', '是吗|不是我'])
def test_a_sound_cut_stays(text):
    assert refined(text) == [x.strip() for x in text.split('|')]


@pytest.mark.parametrize('text,name', [('他应该还会切那个食尘短绒出来|地刺的', '食尘短绒'), ('我知道你其实|对阿布的了解已经很深了', '阿布'),
                                       ('如果那个铠甲虫下场了的话阿布|上来的话就没', '铠甲虫')])
def test_a_name_the_tokenizer_does_not_know_is_not_cut(text, name):
    assert any(name in line for line in refined(text))


def test_text_length_and_fixed_cuts_survive_every_repair():
    text = '你知道的我一直都|没有想过要离开这里因为|这里有我所有的|朋友和回忆啊'
    quality, cuts = broken(text)
    quality.required.add(cuts[1])
    events = []
    result = refine.refine_boundaries(quality, cuts, record=lambda name, **data: events.append((name, data)))
    assert cuts[1] in result and result[-1] == quality.total and result == sorted(set(result))
    assert ''.join(quality.index.slice(a, b) for a, b in zip([0, *result], result)) == quality.index.text
    assert all(quality.length_cost(a, b) <= quality.max_chars for a, b in zip([0, *result], result))
    assert not events or events[0][0] == 'grouping_evidence_path'


def test_a_wider_limit_does_not_glue_lines_together():
    with language_scope('en'):               # a limit of 84 characters
        quality, cuts = broken('所以这场输也是正常的那输了这场|之后本次回归就没有一位了|生涯第二次被零封')
        result = refine.refine_boundaries(quality, cuts)
    assert max(b-a for a, b in zip([0, *result], result)) <= 20


def test_personal_and_goodbye_are_words_not_measures():
    for text in ('您之前没有进行过个人财务的信誉证明', '我去接待别的客人了回头见'):
        quality, _ = broken(text)
        cut = text.index('个人' if '个人' in text else '回头')
        assert cut not in quality.forbidden


# ---- the lines the model writes -------------------------------------------

def slipped():
    text = '今天我们去森林公园郊游大家都很高兴因为天气特别好小朋友们在草地上跑来跑去老师给每个人准备了好吃的蛋糕和饮料然后我们一起唱歌'
    quality, _ = broken(text)
    good = [x for x in (11, 17, 24, 36, 53, len(text))]
    return quality, good, text


# ---- request batches -------------------------------------------------------

def test_a_batch_ends_where_the_speaker_does():
    from twobyteasr.subtitle_rules.sentence_heads import split_at_pauses
    rows, start = [], 0.
    for n in range(1, 101):
        text = '因为' if n == 40 else '我们离真相又近了一步' if n == 41 else f'这是第{n}句完整的话'
        gap = 1.6 if n == 37 else .1
        rows.append(row(n, text, start, end=start+1.))
        start += 1.+gap
    batches = split_at_pauses(rows, max_cues=40, max_chars=6400)
    assert [r.segment_id for part in batches for r in part] == list(range(1, 101))
    assert all(len(part) <= 40 for part in batches) and len(batches) == 3
    assert batches[0][-1].segment_id == 37                     # the pause, not row 40 (因为 | 我们…)


def test_the_character_budget_still_limits_a_batch():
    from twobyteasr.subtitle_rules.correction import split_items_for_api
    from twobyteasr.subtitle_rules.sentence_heads import split_at_pauses
    rows = [row(n, '这句话有十个字左右啊', n*2.) for n in range(1, 60)]
    batches = split_at_pauses(rows, max_cues=40, max_chars=900)
    assert max(map(len, batches)) <= len(split_items_for_api(rows, max_cues=40, max_chars=900)[0])
    assert sum(map(len, batches)) == 59 and split_at_pauses([], max_cues=40, max_chars=900) == []


def test_one_weak_cut_does_not_bring_back_a_line_over_twice_the_limit():
    from twobyteasr.subtitle_rules.grouping_quality_request import oversized
    quality, good, text = slipped()
    assert oversized(quality, [len(text)], 0, len(text)) and not oversized(quality, good, 0, len(text))


# ---- two sentences on one line --------------------------------------------

def rows_of(*texts, gap=.05):
    """Recognizer sentences spoken one right after the other."""
    rows, start = [], 0.
    for n, text in enumerate(texts, 1):
        rows.append(row(n, text, start, end=start+.18*len(content_exact(text))))
        start = rows[-1].end+gap
    return rows


def lines_of(rows, cuts=None):
    quality = grouping_quality.quality_for_segments(rows)
    select_model_boundary_domain(quality)
    result = refine.refine_boundaries(quality, cuts or [quality.total])
    return [quality.index.slice(a, b).strip() for a, b in zip([0, *result], result)]


@pytest.mark.parametrize('texts', [
    ('银币消失的现象', '还真是啊'), ('欢迎下次光临', '可以回去了'), ('减速的哦', '那好像也不是'),
    # held out
    ('今天的比赛结束', '我们明天再见吧'), ('这个办法真不错', '谁想出来的'), ('回家的路上小心一点啊', '好的'),
])
def test_two_finished_sentences_are_not_one_line(texts):
    assert lines_of(rows_of(*texts)) == list(texts)


@pytest.mark.parametrize('texts', [
    ('我们拿到了力增盾的', '奇丽花'), ('可以选择上出这个', '奇丽花啊朋友们'), ('是要决定开炮去', '点杀你的'), ('然后直接上出来', '我们的钢云车'),
    ('好像真的是', '守夜抓怪盗'), ('你觉得是帕尔还是', '就帕尔'), ('那么筑梦和关', '关车不是开了吗'), ('手上有茧', '是体力劳动'),
    # held out
    ('我昨天买了一个', '新的键盘'), ('他说的那件事是', '真的发生过'), ('你把那个红色的', '箱子拿过来'),
])
def test_an_unfinished_phrase_stays_on_its_line(texts):
    assert lines_of(rows_of(*texts)) == [''.join(texts)]


def test_a_breath_inside_a_phrase_is_offered_and_a_silence_is_kept():
    def required(first, second, gap):
        rows = rows_of(first, second, gap=gap)
        return len(content_exact(first)) in grouping_quality.quality_for_segments(rows).required
    assert not required('已经戒严了 根据', '预告信的信息', .56) and not required('只是一个', '谜题而已', .64)
    assert required('今天就到这里', '明天再来', .56) and required('根据', '预告信的信息', 3.4)
    assert required('那个', '那个衣服来着', .64)                                      # a restart is audible


# ---- the request and its answer -------------------------------------------

def request_of(rows, **options):
    import json
    from types import SimpleNamespace
    from twobyteasr.subtitle_rules import grouping
    messages = grouping.call_grouping_api(rows, provider_snapshot=SimpleNamespace(model='vendor/deepseek-flash'),
                                          _messages_only=True, **options)
    return messages[0]['content'], json.loads(messages[1]['content'])


def test_the_request_shows_turns_as_lines_and_pauses_as_strokes():
    rows = [row(1, '大家先等一下', 0., end=1.2), row(2, '我们 准备出发', 1.6, end=2.8), row(3, '我马上来', 3., speaker='S01')]
    prompt, body = request_of(rows)
    assert body['text'] == '大家先等一下／我们 准备出发\n我马上来'
    assert '"lines"' in prompt and '‹' not in prompt+body['text']


@pytest.mark.parametrize('lines,cuts', [
    (['我我看它掉在地上', '顺手捡起来而已'], [8, 15]),
    (['我看它掉在地上', '顺手捡起来而已'], [8, 15]),            # one stuttered 我 lost: the text stays, the cut holds
    (['我我看它掉在地上，', '顺手 捡起来而已。'], [8, 15]),      # marks and spaces are not text
    (['我我看它掉在地上\n顺手捡起来而已'], [8, 15]),
    (['我我看它掉在地上', '', '顺手捡起来而已'], [8, 15]),
])
def test_only_the_line_ends_of_the_answer_are_used(lines, cuts):
    import json
    from twobyteasr.subtitle_rules.grouping_contract import parse_grouping_response
    filler = '今天的直播就先到这里大家晚安我们明天晚上八点再见'
    source = '我我看它掉在地上顺手捡起来而已'+filler
    told = []
    found, _ = parse_grouping_response(json.dumps(dict(lines=[*lines, filler]), ensure_ascii=False), source,
                                       realigned=lambda *counts: told.append(counts))
    assert found == [*cuts, len(source)]
    assert told == ([(1, 0)] if lines[0].startswith('我看') else [])


@pytest.mark.parametrize('lines', [
    ['他看见它掉在地上', '于是顺手捡起来了'], ['我我看它掉在地上'], [], ['我我看它掉在地上顺手捡起来而已', '谢谢大家收看'], [1, 2], '我我看它掉在地上'])
def test_a_rewritten_answer_is_refused(lines):
    import json
    from twobyteasr.subtitle_rules.grouping_contract import GroupingContractError, parse_grouping_response
    with pytest.raises(GroupingContractError):
        parse_grouping_response(json.dumps(dict(lines=lines), ensure_ascii=False), '我我看它掉在地上顺手捡起来而已')


def test_numbers_already_in_use_still_parse():
    from twobyteasr.subtitle_rules.grouping_contract import parse_grouping_response
    assert parse_grouping_response('{"boundaries":[8,15]}', '我我看它掉在地上顺手捡起来而已')[0] == [8, 15]


def test_guidance_saved_from_the_old_default_is_not_a_custom_one():
    import hashlib
    from twobyteasr.subtitle_rules import grouping_request
    head, guidance, tail = grouping_request._chinese_parts(14, 5.)
    assert 'lines' in head and '14' in guidance
    assert hashlib.sha256(guidance.encode()).hexdigest() != '0c088c258795b57927a16024b886b34645a9972fe1f0e2a20f97a4fee2b267fb'


# ---- what the program may do to lines the model wrote ----------------------

@pytest.mark.parametrize('text,following', [
    # held out: an object, an adverb phrase or a predicate that merely ends in one of the words
    ('我昨天在街上碰见了他', '他还是老样子'), ('妈妈做的饭最好吃的就是这', '别的都一般'), ('这本书我已经还给他', '你去问他要吧'),
    ('昨天晚上他也没有来', '今天也没有'), ('你别老是盯着我', '看前面的路'), ('这双鞋不太适合我', '你试试看'),
    ('那只猫一直跟着他', '他也没办法'), ('除了你', '还有谁知道'), ('我不想再见到他', '他太过分了'),
])
def test_an_object_pronoun_is_not_taken_for_the_next_subject(text, following):
    assert head_role(text, following, gap=.5) != 'next'


def test_a_line_the_model_ended_right_is_not_refused():
    """Deciding whose word 就 is must not take the other legal cuts away (a whole sentence went back to one row)."""
    from twobyteasr.subtitle_rules.sentence_heads import settle_heads
    rows = [row(1, '银行刚才收到的预告信就', 0.), row(2, '就和这个长得一模一样你们看', 2.6)]
    quality = grouping_quality.quality_for_segments(rows)
    before = set(quality.allowed)
    cuts, _ = settle_heads(quality, [10, 21, quality.total])
    assert before - set(quality.forbidden) <= set(quality.allowed)
    assert cuts[-1] == quality.total and 21 in cuts


def test_a_pause_nobody_read_about_is_still_a_cut():
    """The local route has no reader: a pause offered to the model stays a boundary there."""
    rows = rows_of('已经戒严了 根据', '预告信的信息', gap=.56)
    quality = grouping_quality.quality_for_segments(rows)
    cut = len(content_exact(rows[0].text))
    assert cut in quality.offered_pauses and cut not in quality.required
    assert cut in quality.repair([quality.total])[0]


def test_the_models_own_split_of_a_long_line_is_used_only_at_a_readable_place():
    from twobyteasr.subtitle_rules.grouping_quality_request import readable_split
    quality, _ = broken('你可以选择粉色的也可以选择黄色的花')
    total = quality.total
    assert readable_split(quality, [8, total], 0, total)              # …粉色的 | 也可以…
    assert not readable_split(quality, [6, total], 0, total)          # 粉 | 色
    assert not readable_split(quality, [total], 0, total)             # no split at all
    quality, _ = broken('我本来想要早点回家可是外面一直在下雨')
    assert not readable_split(quality, [11, quality.total], 0, quality.total)   # 可是 stays with its clause
