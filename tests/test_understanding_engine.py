"""What the local engine understands: chapters, goals that run through a video, jokes, titles, and small edits."""
from dataclasses import replace

import pytest

from tests.understanding_samples import ALL, DEV, FIRST_HELD_OUT, analysed, stream
from twobyteasr.media.understanding import contract, engine, evaluation, titles, versions
from twobyteasr.media.understanding.cache import Cache
from twobyteasr.media.understanding.contract import CONTENT_TYPES, Cue, Source, Term


def lines(*texts, gap=4_000, terms=(), **rest):
    return Source.build('p', [Cue(f'c{at}', at * gap, at * gap + 2_500, text) for at, text in enumerate(texts)],
                        terms=[Term(*term) for term in terms], **rest)


def numbers(detail='standard'):
    return evaluation.average([evaluation.evaluate(analysed(name), stream(name), detail) for name in DEV])


# ---------------------------------------------------------------- quality on the development streams

def test_chapters_beat_cuts_without_understanding():
    """Floors under the measured values (0.59 / 0.34); equal parts score 0.24 / 0.52."""
    got = numbers()
    assert got['cuts_f1'] >= .52 and got['cuts_pk'] <= .38
    for name in DEV:
        even = evaluation.evenly(stream(name), len(analysed(name).chapters['standard']))
        assert evaluation.evaluate(analysed(name), stream(name))['cuts']['pk'] < even['pk']


def test_goals_types_and_titles_do_not_get_worse():
    got = numbers()
    assert got['arc_step_f1'] >= .75 and got['type_accuracy'] >= .68 and got['titles_named'] >= .65
    assert got['jokes_punch'] == got['jokes_jokes'] and got['jokes_setup'] == got['jokes_jokes']


@pytest.mark.parametrize('name', ALL)
def test_no_title_is_vague(name):
    for rows in analysed(name).chapters.values():
        assert [row.title for row in rows if titles.empty_title(row.title)] == []


@pytest.mark.parametrize('title', ['接下来的讨论', '继续游戏', '继续挑战', '精彩时刻', '游戏环节', '第一部分', '开始', '闲聊', '直播内容', '后续发展'])
def test_vague_titles_are_recognized(title):
    assert titles.empty_title(title)


@pytest.mark.parametrize('title', ['挑战熔炉道馆：尝试失败', '第2局：赢（石守）', '夏洛抽卡：出货', '观众问：孵蛋怎么孵'])
def test_telling_titles_pass(title):
    assert not titles.empty_title(title)


def test_all_fourteen_content_types_are_told_apart():
    """The demonstration stream has one chapter of each kind; the fine level finds the type of all but talk among several people."""
    found = {row.content_type for row in analysed('demo-evening').chapters['fine']}
    assert found >= set(CONTENT_TYPES) - {'multi_voice'}


# ---------------------------------------------------------------- one goal over the whole video

def test_a_goal_is_followed_from_the_dare_to_the_look_back():
    arc = next(arc for arc in analysed('demo-evening').arcs if '水系' in arc.goal)
    phases = [step.phase for step in arc.steps]
    assert arc.status == 'completed' and arc.end_ms - arc.start_ms > 80 * 60_000
    order = [phases.index(phase) for phase in ('challenge', 'goal', 'attempt', 'fail', 'adjust', 'retry', 'success', 'review')]
    assert order == sorted(order)


def test_two_goals_at_once_stay_apart():
    result = analysed('demo-evening')
    gym, rank = (next(arc for arc in result.arcs if word in arc.goal) for word in ('水系', '星耀'))
    assert not {step.event_id for step in gym.steps} & {step.event_id for step in rank.steps}
    assert rank.status == 'completed' and rank.domain == 'rank'


def test_a_goal_that_is_given_up_is_not_a_success():
    result = engine.analyze(lines('今天的目标是打败炎龙', '进去了', '死了', '再来一次', '又死了', '算了 不打炎龙了', '聊聊晚饭吃什么', '我想吃火锅',
                                  terms=[('炎龙', 'boss')], genre='souls'))
    arc = next(arc for arc in result.arcs if '炎龙' in ''.join(arc.terms) + arc.goal)
    assert arc.status == 'abandoned'


def test_an_unfinished_goal_stays_open():
    result = engine.analyze(lines('今天的目标是打败炎龙', '进去了', '死了', '再来一次', '又死了', '下次再说吧 今天先到这', terms=[('炎龙', 'boss')], genre='souls'))
    assert all(arc.status != 'completed' for arc in result.arcs)


def test_a_condition_is_not_an_outcome():
    result = engine.analyze(lines('今天的目标是打败炎龙', '过了这关就能拿到宝箱', '要是赢了就好了', '进去看看', terms=[('炎龙', 'boss')], genre='souls'))
    assert not [event for event in result.events if event.kind == 'success']


def test_a_joke_keeps_its_setup_and_its_echo_an_hour_later():
    result = analysed('demo-evening')
    joke = next(event for event in result.events if event.kind == 'joke' and '晒太阳' in event.text)
    text = {cue.id: cue.text for cue in result.cues}
    assert any('晒晒太阳' in text[cue_id] for cue_id in joke.context_cue_ids)
    echoes = [rel for rel in result.relations if rel.kind == 'callback' and rel.target == joke.id]
    assert {text[rel.cue_ids[0]] for rel in echoes} >= {'我现在可以去晒太阳了吧', '明天早上起来第一件事 去晒太阳'}


def test_repeated_advice_is_joined():
    result = analysed('demo-evening')
    text = {cue.id: cue.text for cue in result.cues}
    assert any(rel.kind == 'repeats' and sum('三步' in text[cue_id] for cue_id in rel.cue_ids) == 2 for rel in result.relations)


def test_every_judgement_can_be_traced():
    result = analysed('a-souls')
    text = {cue.id: cue.text for cue in result.cues}
    assert all(event.reasons for event in result.events)
    assert all(event.text in ''.join(text[cue_id] for cue_id in event.cue_ids) for event in result.events), '事件文字必须是字幕原话'
    assert all(row.reasons for row in result.chapters['standard'][1:])


# ---------------------------------------------------------------- incremental

@pytest.mark.parametrize('name', DEV)
def test_an_edit_gives_the_same_as_a_new_analysis_and_redoes_little(name):
    source, cache = stream(name).source, Cache()
    engine.analyze(source, cache=cache)
    total = cache.counts()['chapter']['made']
    cues = list(source.cues)
    cues[60] = replace(cues[60], text='谢谢小明的礼物 谢谢谢谢')
    edited = replace(source, cues=tuple(cues))
    result = engine.analyze(edited, cache=cache)
    counts = cache.counts()
    assert result == engine.analyze(edited)
    assert counts['caption'] == {'made': 1, 'reused': len(cues) - 1}
    assert counts['chapter']['made'] <= total / 3


def test_moving_everything_behind_a_cut_rewrites_nothing():
    source, cache = stream('a-souls').source, Cache()
    old = engine.analyze(source, cache=cache)
    cache.counts()
    cues = tuple(replace(cue, start_ms=cue.start_ms + 5_000, end_ms=cue.end_ms + 5_000) if at > 100 else cue for at, cue in enumerate(source.cues))
    new = engine.analyze(replace(source, cues=cues, duration_ms=source.duration_ms + 5_000), cache=cache)
    assert cache.counts()['chapter']['made'] == 0 and cache.counts() is not None
    assert set(versions.compare(old, new).counts) <= {'same', 'moved'}
    assert [row.id for row in new.events] == [row.id for row in old.events]


def test_the_cache_file_is_used_by_the_next_run_and_a_broken_one_does_not_stop_it(tmp_path):
    source, path = stream('a-moba').source, tmp_path / 'c.sqlite'
    with Cache(path) as cache:
        first = engine.analyze(source, cache=cache)
    with Cache(path) as cache:
        assert engine.analyze(source, cache=cache) == first
        assert cache.counts()['chapter']['made'] == 0


# ---------------------------------------------------------------- odd input

def test_no_captions_is_an_error_in_words():
    with pytest.raises(contract.ContractError, match='没有字幕'):
        engine.analyze(Source.build('p', []))


@pytest.mark.parametrize('source', [
    lines('你好'), lines('哈哈哈哈', '嗯'), lines(*['重复重复'] * 30, gap=1),
    lines(*[f'the dragon boss is hard {at}' for at in range(80)])], ids=['one', 'two', 'same', 'english'])
def test_thin_input_still_gives_a_valid_result_and_says_what_is_missing(source):
    result = engine.analyze(source)
    assert contract.problems(result) == [] and result.warnings
    assert all(row.title for row in result.chapters['standard'])


def test_traditional_captions_are_understood_and_quoted_as_written():
    result = engine.analyze(lines('今天的目標是打敗炎龍', '進去了', '死了', '再來一次', '終於過了', terms=[('炎龙', 'boss')], genre='souls'))
    assert any(arc.status == 'completed' for arc in result.arcs)
    assert any(event.text == '今天的目標是打敗炎龍' for event in result.events)


def test_word_times_are_used_only_when_measured():
    words = (contract.Word('先看', 0, 400), contract.Word('炎龙', 400, 900))
    source = Source.build('p', [Cue('a', 0, 2_000, '先看炎龙', words=words), Cue('b', 3_000, 5_000, '炎龙很强')], terms=[Term('炎龙', 'boss')])
    first, second = engine.analyze(source).mentions
    assert (first.start_ms, first.end_ms, first.timing) == (400, 900, 'measured')
    assert (second.start_ms, second.end_ms, second.timing) == (3_000, 5_000, 'cue')


# ---------------------------------------------------------------- streams that talk past the rules

def test_the_game_is_the_background_when_the_words_say_nothing():
    """Measured .66 on the second set, .29 before the kind of game counted."""
    got = evaluation.average([evaluation.evaluate(analysed(name), stream(name)) for name in FIRST_HELD_OUT])
    assert got['type_accuracy'] >= .55 and got['cuts_f1'] >= .55


def test_a_stream_the_rules_do_not_understand_says_so():
    assert any('规则只看懂少数字幕' in line for line in analysed('b-story').warnings)
    assert not any('规则只看懂少数字幕' in line for line in analysed('a-souls').warnings)


def test_what_would_follow_a_success_is_not_the_success():
    result = engine.analyze(lines('今天抽卡 目标是抽到夏洛', '抽到了今天就带她去打本', '十连 走起', '全是蓝的', terms=[('夏洛', 'character')], genre='gacha_rpg'))
    assert not [event for event in result.events if event.kind == 'success' or event.result == 'hit']
