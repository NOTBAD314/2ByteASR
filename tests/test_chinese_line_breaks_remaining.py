"""Chinese line breaks, third round (2026-12-24): the wrong cuts the second blind review still found.

Every case is a window of real recognizer rows (two game streams of the
grouping fixtures and the reported hour; times, speakers and word times as
recognized) with the lines the model wrote over them the last time. The
pause spaces inside the rows are the ones the pause marker had put there.
``fixed`` cases must come out repaired, ``control`` cases are cuts the
reviewers accepted and must come out as the model wrote them. No request
leaves the machine.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import subtitle_core as core
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import grouping, grouping_quality
from twobyteasr.subtitle_rules.output import validate_final_cues
from twobyteasr.subtitle_rules.ai_boundary_policy import inspect, select_model_boundary_domain, snap_offset_errors, trust_agreed_seams
from twobyteasr.subtitle_rules.boundary_refine import breaths, refine_boundaries
from twobyteasr.subtitle_rules.grouping_contract import parse_grouping_response
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.sentence_heads import head_role, settle_heads
from twobyteasr.subtitle_rules.text_rules import content_exact

CASES = json.loads((Path(__file__).parent/'fixtures'/'grouping_contract'/'zh_remaining_cuts_20261224.json').read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def chinese():
    with language_scope('zh'):
        yield


def rows_of(spec):
    rows = []
    for number, (text, start, end, *rest) in enumerate(spec, 1):
        speaker = rest[0] if rest else 'S00'
        words = [WordUnit(a, b, word, .9) for word, a, b in (rest[1] if len(rest) > 1 else ())]
        row = SpeechSegment(number, start, end, text, .9, words, speaker=speaker)
        row.caption_arbitration = dict(word_timing=dict(basis='provider_words' if words else 'source_segment'))
        rows.append(row)
    return rows


def finished(spec, lines):
    """(quality, the lines the free steps make of the model's ``lines`` over the rows ``spec``, what they recorded)."""
    rows, events = rows_of(spec), []
    with grouping_quality.film_names(rows):
        quality = grouping_quality.quality_for_segments(rows)
        select_model_boundary_domain(quality)
        cuts, _ = parse_grouping_response(json.dumps(dict(lines=lines), ensure_ascii=False), quality.index.text,
                                          lines_only=True, places=quality.likely_line_ends())
        trust_agreed_seams(quality, cuts)
        quality.written_lines = True
        cuts, _ = snap_offset_errors(quality, cuts)
        cuts, _ = settle_heads(quality, cuts)
        cuts = refine_boundaries(quality, sorted(set(cuts) | quality.required), record=lambda name, **data: events.append(name))
    return quality, [content_exact(quality.index.slice(a, b)) for a, b in zip([0, *cuts], cuts)], events


def plain(lines):
    return [content_exact(line) for line in lines]


@pytest.mark.parametrize('case', [c for c in CASES if c['kind'] == 'fixed'], ids=lambda c: c['id'])
def test_a_cut_the_reviewers_called_wrong_is_repaired(case):
    quality, lines, _ = finished(case['rows'], case['model'])
    assert content_exact(case['flagged']) in plain(case['was'])     # the line the review named
    assert lines == plain(case['lines'])
    assert content_exact(case['flagged']) not in lines
    assert ''.join(lines) == ''.join(plain(case['model']))          # not one character more or less
    assert not [x for x in inspect(quality, [sum(len(l) for l in lines[:n+1]) for n in range(len(lines))])
                if x['kind'] == 'protected_boundary_missing']


@pytest.mark.parametrize('case', [c for c in CASES if c['kind'] == 'control'], ids=lambda c: c['id'])
def test_a_cut_the_reviewers_accepted_stays(case):
    assert finished(case['rows'], case['model'])[1] == plain(case['model'])


# The reported hour, as its recognizer rows stood after the pause marker (the spaces) and
# the lines its first run made of them.
@pytest.mark.parametrize('rows, model, wanted', [
    ([('哎别客气 就这么定了 我去接待别的客人了 回头见 侦探', 3004.91, 3010.91)],
     ['哎别客气', '就这么定了 我去接待别的', '客人了 回头见 侦探'],
     ['哎别客气', '就这么定了', '我去接待别的客人了', '回头见侦探']),
    ([('这是为了项目海外的项目是白银城的对外贸易', 1428.46, 1432.78), ('银行保险箱里是我自己的资产 我把它运走 你们凭什么阻拦？', 1432.78, 1437.41)],
     ['这是为了项目', '海外的项目是白银城的', '对外贸易银行', '保险箱里是我', '自己的资产', '我把它运走', '你们凭什么阻拦？'],
     ['这是为了项目', '海外的项目是白银城的', '对外贸易银行', '保险箱里是我自己的资产', '我把它运走', '你们凭什么阻拦']),
    ([('我就知道 既然这么合适 这书就送给你们了 算是回归赠礼吧', 2997.19, 3003.43)],
     ['我就知道 既然这么合适 这书就', '送给你们了 算是回归赠礼吧'],
     ['我就知道既然这么合适', '这书就送给你们了', '算是回归赠礼吧']),
])
def test_the_three_lines_the_user_named(rows, model, wanted):
    assert finished(rows, model)[1] == wanted


# A recognizer row of one character that begins where the row before ends. The model had
# glued each to the finished line in front of it.
@pytest.mark.parametrize('rows, model, wanted', [
    ([('格林还挺有名气的', 489.31, 491.31), ('他', 491.67, 492.27), ('遇害了', 492.87, 494.19), ('格林遇害了', 494.23, 495.83)],
     ['格林还挺有名气的他', '遇害了格林遇害了'], ['格林还挺有名气的', '他遇害了格林遇害了']),
    ([('神探阁下', 2219.1, 2220.62), ('我', 2221.06, 2222.34), ('我还是在外面等您吧', 2222.9, 2224.62)],
     ['神探阁下我', '我还是在外面等您吧'], ['神探阁下', '我我还是在外面等您吧']),
    ([('束手就擒吧丹尼尔伯登', 1219.64, 1222.56), ('你', 1222.56, 1223.16), ('你还有你们给我拦住所有人一步都不许退', 1223.28, 1227.89)],
     ['束手就擒吧', '丹尼尔伯登你', '你还有你们', '给我拦住所有人', '一步都不许退'],
     ['束手就擒吧', '丹尼尔伯登', '你你还有你们', '给我拦住所有人', '一步都不许退']),
    ([('一定很漂亮', 2574.0, 2575.24), ('这', 2575.24, 2577.44), ('侦探阁下', 2578.16, 2579.76)],
     ['一定很漂亮这', '侦探阁下'], ['一定很漂亮', '这侦探阁下']),
    ([('不好意思那是我的私人信件', 437.04, 439.72), ('我', 439.72, 440.06), ('我看它掉在地上顺手捡起来而已无意窥探', 440.87, 445.63)],
     ['不好意思', '那是我的私人信件我', '我看它掉在地上顺手捡起来', '而已无意窥探'],
     ['不好意思', '那是我的私人信件', '我我看它掉在地上顺手捡起来', '而已无意窥探']),
    ([('我是许普诺斯花房的百藤就在事务所对面你还记得我吗？', 2868.72, 2873.8), ('我', 2873.8, 2873.91), ('百这啊我们认识吗？', 2874.67, 2876.83)],
     ['我是许普诺斯花房的百藤', '就在事务所对面你还记得我吗？我', '百这啊我们认识吗？'],
     ['我是许普诺斯花房的百藤', '就在事务所对面你还记得我吗', '我百这啊我们认识吗']),
    ([('嗯', 672.5, 672.9), ('我先告诉你我这边的信息吧', 675.0, 678.11), ('边', 678.11, 678.37), ('在外面调查的时候', 679.15, 680.9)],
     ['嗯', '我先告诉你我这边的信息吧边', '在外面调查的时候'], ['嗯', '我先告诉你我这边的信息吧', '边在外面调查的时候']),
])
def test_a_row_of_one_character_is_never_the_last_word_of_the_finished_line_before_it(rows, model, wanted):
    assert finished(rows, model)[1] == wanted


def test_a_row_of_one_character_with_no_room_ahead_stands_alone():
    """The next line is full (17 characters kept whole): the row leaves the finished line all the same."""
    rows = [('现在人赃俱获', 1217.5, 1219.4), ('束手就擒吧丹尼尔伯登', 1219.64, 1222.56), ('你', 1222.56, 1223.16),
            ('你还有你们给我拦住所有人一步都不许退', 1223.28, 1227.89)]
    assert finished(rows, ['现在人赃俱获', '束手就擒吧丹尼尔伯登你', '你还有你们给我拦住所有人一步都不许退'])[1] == [
        '现在人赃俱获', '束手就擒吧丹尼尔伯登', '你', '你还有你们给我拦住所有人一步都不许退']


# Lines the model wrote in a second real run (2026-12-24) over the same rows.
@pytest.mark.parametrize('rows, model, wanted', [
    # 哎呀 said by itself between a silence of three seconds and a pause is a line; the sentence behind it stays whole.
    ([('该换衣服了', 2146.5, 2147.95), ('哎呀 有点那个灰姑娘跟王子的感觉了 朋友们', 2151.09, 2157.13)],
     ['该换衣服了', '哎呀 有点那个', '灰姑娘跟王子的感觉了', '朋友们'],
     ['该换衣服了', '哎呀', '有点那个灰姑娘跟王子的感觉了', '朋友们']),
    # 哎呀 behind a finished sentence opens the next one.
    ([('这个扣子怎么在背面？', 2554.12, 2556.52), ('面料太轻柔了 哎呀 真不敢用力', 2558.38, 2562.18), ('哎呀 我的天呐！', 2562.38, 2563.94)],
     ['这个扣子怎么在背面？', '面料太轻柔了 哎呀', '真不敢用力', '哎呀 我的天呐！'],
     ['这个扣子怎么在背面', '面料太轻柔了', '哎呀真不敢用力', '哎呀我的天呐']),
    # 因为 joins what follows only where the line still fits (18 characters do not).
    ([('这就怪了', 696.42, 698.02), ('因为', 698.78, 699.58), ('第二封', 700.26, 701.30), ('警方作为证物收起来的预告信 火漆上写着', 701.46, 705.50),
      ('VI', 705.66, 706.74), ('就是不一样嘛', 706.74, 708.58)],
     ['这就怪了', '因为', '第二封警方作为证物收起来的预告信', '火漆上写着VI', '就是不一样嘛'],
     ['这就怪了', '因为', '第二封警方作为证物收起来的预告信', '火漆上写着VI', '就是不一样嘛']),
    ([('就感觉有点廉价啊 根本不贵啊', 2337.55, 2340.03), ('你喜欢哪一件呢？', 2349.97, 2351.61)],
     ['就感觉有点廉价啊 根本不贵啊', '你喜欢哪一件呢？'], ['就感觉有点廉价啊', '根本不贵啊', '你喜欢哪一件呢']),
])
def test_fresh_answers_of_the_model_over_the_same_film(rows, model, wanted):
    assert finished(rows, model)[1] == wanted


@pytest.mark.parametrize('word, following, role', [
    ('边', '在外面调查的时候', 'next'), ('向', '你表示感谢', 'next'), ('谁', '在那里', 'next'), ('先', '看看这个', 'next'),
    ('不', '知道啊', 'next'),
    ('不', '只是巧合', 'alone'),        # an answer
    ('她', '你想买花吗', 'alone'),      # two different subjects
    # What can be said alone is left to the reader of the sentence: a verb, a noun, a number, a reply.
    ('打', '什么好呢', ''), ('去', '罗隐一个天皇', ''), ('水', '杀', ''), ('三', '抽', ''), ('对', '有筑梦还好', ''), ('好', '切走', ''),
    ('嗯', '好的', ''), ('的', '东西', ''),
])
def test_what_a_row_of_one_character_is_is_read_from_its_kind_of_word(word, following, role):
    assert head_role(word, following, gap=.5, before='我先告诉你我这边的信息吧', gap_before=0.) == role


@pytest.mark.parametrize('word, following, role', [
    ('因为', '我们离真相又近了一步', 'pair'), ('所以', '是这个原因啊', 'pair'), ('我们', '打就打叶绿光束吧', 'pair'),
    ('我们', '你先说', ''), ('可以', '我们走吧', ''), ('还有', '最漂亮的衣服', ''), ('那个', '那个衣服来着', ''), ('什么', '你再说一遍', ''),
])
def test_a_row_of_one_connective_opens_what_follows(word, following, role):
    assert head_role(word, following, gap=.6, before='是个值得信赖的人', gap_before=1.) == role
    assert head_role(word, following, gap=1.5, before='是个值得信赖的人', gap_before=1.) == ''      # a longer silence stays a cut


def test_only_a_breath_can_be_read_across():
    """Another voice, a reply, a silence over two seconds and a cut the caller promised stay fixed."""
    spec = [('他是没什么攻击手段的', 0., 2., 'A'), ('他是不是想跟我们', 2.9, 4.3, 'B'), ('叠呀', 4.96, 5.4, 'B'), ('应该是', 6.4, 7., 'A'),
            ('鸡妈妈有什么能叠的手段吗', 7., 9., 'B'), ('嗯', 9.2, 9.5, 'B'), ('我们得看一下这个', 12., 13.5, 'B'), ('回合', 16., 16.5, 'B')]
    rows = rows_of(spec)
    with grouping_quality.film_names(rows):
        quality = grouping_quality.quality_for_segments(rows, promised={18})
    cuts = sorted(quality.required)
    assert [quality.index.content[:x][-2:] for x in sorted(breaths(quality, cuts))] == []       # 18 is promised
    with grouping_quality.film_names(rows):
        quality = grouping_quality.quality_for_segments(rows)
    assert [quality.index.content[:x][-2:] for x in sorted(breaths(quality, sorted(quality.required)))] == ['我们']
    lines = finished(spec, [text for text, *_ in spec])[1]
    assert '他是不是想跟我们叠呀' in lines and '我们得看一下这个' in lines and '回合' in lines
    assert quality.boundary_reasons[18] != 'breath_inside_phrase'


def test_a_breath_that_was_read_across_is_no_missing_cut():
    spec = [('他是没什么攻击手段的', 0., 2., 'A'), ('他是不是想跟我们', 2.9, 4.3, 'B'), ('叠呀', 4.96, 5.4, 'B'), ('应该是', 6.4, 7., 'A')]
    quality, lines, events = finished(spec, [text for text, *_ in spec])
    assert lines == ['他是没什么攻击手段的', '他是不是想跟我们叠呀', '应该是']
    assert 'grouping_breaths_crossed' in events and quality.boundary_reasons[18] == 'breath_inside_phrase'
    assert not [x for x in inspect(quality, [10, 20, 23]) if x['kind'] == 'protected_boundary_missing']


def test_a_restart_keeps_its_pause_and_two_sentences_keep_theirs():
    for spec in ([('高手', 0., .6), ('上出这个', 1.5, 2.3), ('上出我们的这个电环吧', 3.17, 5.)],
                 [('无论你想要多少', 0., 1.5), ('我们都可以谈', 1.6, 2.9), ('我只要一样东西', 3.66, 5.)]):
        assert finished(spec, [text for text, *_ in spec])[1] == [text for text, *_ in spec]


@pytest.fixture
def whole_route(monkeypatch):
    """group_subtitles with a model that writes ``lines``: the request, every local step, the final checks."""
    snapshot = resolve_provider_snapshot({'models': {'ai_service': 'custom', 'provider_profiles': {
        'custom': {'base_url': 'http://127.0.0.1:1/v1', 'model': 'fixture'}}}})
    monkeypatch.setattr(grouping, 'GROUPING_API_RETRIES', 1)

    def run(spec, lines):
        rows, requests = rows_of(spec), []

        def complete(messages, **_options):
            requests.append(messages)
            whole = 'text' in json.loads(messages[-1]['content'])
            return json.dumps(dict(lines=lines), ensure_ascii=False) if whole else '{"windows":[]}'
        monkeypatch.setattr(grouping, 'provider_for_stage', lambda *a, **k: SimpleNamespace(complete=complete))
        with activate_runtime_context(RuntimeContext(task_language='zh', requested_language='zh'), legacy=core):
            cues = grouping.group_subtitles(rows, use_ai=True, provider_snapshot=snapshot)
            validate_final_cues(cues, rows, rows[-1].end+5., validate_text=False)
        return cues, requests
    return run


@pytest.mark.parametrize('name', [c['id'] for c in CASES if c['kind'] == 'fixed'])
def test_the_repair_reaches_the_finished_captions(whole_route, name):
    """Nothing after the repair (the last check, the timing, the delivery check) undoes it or loses a character."""
    case = next(c for c in CASES if c['id'] == name)
    cues, requests = whole_route(case['rows'], case['model'])
    lines = [content_exact(cue.text) for cue in cues]
    assert lines == plain(case['lines'])
    # The check of the whole result calls it finished: a breath that was read across is no lost cut.
    assert (cues.result_status, cues.origin, cues.validated, cues.pending_ranges) == ('ai_accepted', 'ai', True, [])
    # 我们 | 打就打…: the lone subject is a hard fault before the repair runs, so the model is asked about that
    # one window first (it answers nothing here); every other case needs no second request.
    assert len(requests) == (2 if name == 'v3-B89' else 1)
    assert all(a.end <= b.start+.001 for a, b in zip(cues, cues[1:]))
    assert all(cue.start < cue.end for cue in cues)


def test_a_line_read_across_a_breath_is_shown_from_its_first_word_to_its_last(whole_route):
    case = next(c for c in CASES if c['id'] == 'v1-B156')
    cues, _ = whole_route(case['rows'], case['model'])
    cue = next(c for c in cues if content_exact(c.text) == '他是不是想跟我们叠呀')
    first, last = (next(r for r in case['rows'] if content_exact(r[0]) == text) for text in ('他是不是想跟我们', '叠呀'))
    assert abs(cue.start-first[1]) < .3 and abs(cue.end-last[2]) < .3
    assert cue.grouping_boundary_receipt['breaths_inside'] == [8]
    assert core.deserialize_cues(core.serialize_cues([cue]))[0].grouping_boundary_receipt['breaths_inside'] == [8]


def test_a_cut_that_is_more_than_a_breath_is_still_missed_by_the_whole_check():
    """The note on a line excuses a breath and nothing else: not another voice, not a long silence."""
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.boundary_refine import breaths_read_across
    for spec, excused in (([('他是不是想跟我们', 2.9, 4.3, 'B'), ('叠呀', 4.96, 5.4, 'B')], {8}),
                          ([('他是不是想跟我们', 2.9, 4.3, 'B'), ('叠呀', 4.96, 5.4, 'A')], set()),
                          ([('他是不是想跟我们', 2.9, 4.3, 'B'), ('叠呀', 6.5, 7., 'B')], set()),
                          ([('他是不是想跟我们', 2.9, 4.3, 'B'), ('对', 4.96, 5.4, 'B')], set())):
        rows = rows_of(spec)
        with grouping_quality.film_names(rows):
            quality = grouping_quality.quality_for_segments(rows)
        cue = SubtitleCue(1, 2.9, 7., ''.join(text for text, *_ in spec), speaker='B')
        cue.grouping_boundary_receipt = dict(breaths_inside=[8])
        assert breaths_read_across(quality, [cue], [quality.total]) == excused
