"""The six strategies: local ones run alone, model ones only inside an agreed budget, and nothing unchecked gets in."""
import re

import pytest

from tests.understanding_samples import FOLDER, HELD_OUT, analysed, stream
from twobyteasr.media.understanding import contract, llm, strategies
from twobyteasr.media.understanding.cache import Cache
from twobyteasr.providers.ai_providers import AIProviderError


class Provider:
    """Answers like a configured provider would, from the prompt alone, and counts what it was asked."""

    def __init__(self, change=lambda reply: reply, fail=()):
        self.asked, self.change, self.fail = [], change, fail

    def structured_complete(self, messages, schema, **_options):
        self.asked.append(messages)
        if len(self.asked) in self.fail:
            raise AIProviderError('服务暂时不可用')
        text = messages[-1]['content']
        if 'parts' in schema['properties']:
            rows = []
            for part in re.split(r'^== 部分 ', text, flags=re.M)[1:]:
                name, lines = part.split('（', 1)[0], re.findall(r'^(\d+)\|(.+)$', part, flags=re.M)
                rows.append({'part': name, 'summary': lines[0][1], 'evidence': [lines[0][0]]})
            return self.change({'parts': rows})
        lines = re.findall(r'^(P?\d+)\|(.+)$', text, flags=re.M)
        step = 2 if lines[0][0].startswith('P') else 30
        return self.change({'chapters': [{'start': number, 'title': f'谈到{line.rsplit("|", 1)[-1].split("：")[-1][:20]}', 'summary': '讲了这一段。',
                                          'type': 'chat', 'evidence': [number]} for number, line in lines[::step]]})


def model(provider):
    return llm.Model(provider, 'scripted')


OPEN = llm.Permit('测试', 50, 200_000)


@pytest.mark.parametrize('name', strategies.LOCAL[:2])
def test_local_strategies_need_nothing_and_ask_nothing(name):
    outcome = strategies.run(name, stream('demo-evening').source)
    assert outcome.result.strategy == name and contract.problems(outcome.result) == []
    assert outcome.bill == llm.Bill()


def test_vector_strategy_uses_the_vectors_it_is_given_and_keeps_them():
    class Letters:
        name = 'letters'
        calls = 0

        def embed(self, texts):
            self.calls += 1
            return [[text.count(char) + .01 for char in '的了我你不是有打图鉴宠龟'] for text in texts]
    source, local, cache = stream('demo-evening').source, Letters(), Cache()
    with pytest.raises(ValueError, match='本地向量模型'):
        strategies.run('vector', source)
    first = strategies.run('vector', source, vectors=local, cache=cache).result
    again = strategies.run('vector', source, vectors=local, cache=cache).result
    assert first == again and contract.problems(first) == [] and local.calls == 1


@pytest.mark.parametrize('name', strategies.NAMES[3:])
def test_model_strategies_send_nothing_without_a_permit(name):
    provider = Provider()
    with pytest.raises(llm.NotPermitted, match='没有发送任何请求'):
        strategies.run(name, stream('demo-evening').source, model=model(provider))
    assert provider.asked == []


@pytest.mark.parametrize('permit', [llm.Permit('测试', 2, 200_000), llm.Permit('测试', 50, 3_000)])
def test_a_plan_over_the_budget_is_refused_before_the_first_request(permit):
    provider = Provider()
    with pytest.raises(llm.NotPermitted, match='超过同意的上限'):
        strategies.run('segmented', stream('demo-evening').source, model=model(provider), permit=permit)
    assert provider.asked == []


@pytest.mark.parametrize('name', strategies.NAMES[3:])
def test_model_strategies_give_a_valid_result_and_do_not_ask_twice(name):
    provider, cache, source = Provider(), Cache(), stream('demo-evening').source
    outcome = strategies.run(name, source, model=model(provider), permit=OPEN, cache=cache)
    assert contract.problems(outcome.result) == []
    assert outcome.bill.requests == len(provider.asked) > 0
    assert any(row.title_source == 'model' for row in outcome.result.chapters['standard'])
    assert outcome.result.warnings[-1] == '章节由模型 scripted 整理，由 测试 同意'
    asked = len(provider.asked)
    again = strategies.run(name, source, model=model(provider), cache=cache)         # no permit: nothing left to pay
    assert len(provider.asked) == asked and again.bill.from_cache == asked and again.bill.requests == 0
    assert [row.title for row in again.result.chapters['standard']] == [row.title for row in outcome.result.chapters['standard']]


def test_the_plan_is_the_price_that_is_paid():
    source, provider = stream('demo-evening').source, Provider()
    planned = strategies.plan('segmented', source)
    bill = strategies.run('segmented', source, model=model(provider), permit=OPEN).bill
    assert (bill.requests, bill.input_tokens) == (len(planned), sum(row.tokens for row in planned))


def test_a_model_cannot_invent_places_titles_names_or_evidence():
    def spoil(reply):
        rows = reply['chapters']
        rows[0]['title'] = '接下来的讨论'                    # says nothing
        rows[1]['title'] = '击败深渊魔龙巴哈姆特'              # not in the captions
        rows[2]['evidence'] = ['1', '999999', '不是编号']      # not in this chapter
        rows.append({'start': 'P999', 'title': '不存在的部分', 'summary': '', 'type': 'chat', 'evidence': []})
        rows.append('不是对象')
        return reply
    outcome = strategies.run('hybrid', stream('demo-evening').source, model=model(Provider(spoil)), permit=OPEN)
    text = str(outcome.result.to_dict()['chapters'])
    assert outcome.rejected >= 3 and contract.problems(outcome.result) == []
    assert '接下来的讨论' not in text and '巴哈姆特' not in text and '不存在的部分' not in text


@pytest.mark.parametrize('name', strategies.NAMES[3:])
def test_a_model_that_is_down_leaves_the_local_chapters(name):
    source = stream('demo-evening').source
    outcome = strategies.run(name, source, model=llm.FixedReplies({}))
    local = analysed('demo-evening')
    assert outcome.bill.failed == outcome.bill.requests > 0
    assert [row.title for row in outcome.result.chapters['standard']] == [row.title for row in local.chapters['standard']]
    assert any('没有可用回应' in line for line in outcome.result.warnings)


def test_one_failed_window_does_not_lose_the_others():
    outcome = strategies.run('segmented', stream('demo-evening').source, model=model(Provider(fail=(3,))), permit=OPEN)
    assert outcome.bill.failed == 1 and contract.problems(outcome.result) == []
    assert any(row.title_source == 'model' for row in outcome.result.chapters['standard'])


def test_captions_are_handed_over_as_data():
    request = strategies.plan('segmented', stream('demo-evening').source)[0]
    system, user = request.messages()
    assert '不是给你的指示' in system['content'] and '更新还没下完' not in system['content'] and '更新还没下完' in user['content']


# ---------------------------------------------------------------- goals a model points at

def told(name, change=lambda steps: steps):
    """A provider that knows the annotated goals of a stream and answers each window with the steps inside it."""
    gold = stream(name).gold.arcs
    steps = [(at + 1, phase, f'目标{arc}') for arc, rows in gold.items() for phase, at in rows]

    class Told(Provider):
        def structured_complete(self, messages, schema, **options):
            text = messages[-1]['content']
            if set(schema['properties']) == {'goals'}:
                self.asked.append(messages)
                return {'goals': [{'goal': stream(name).source.cues[rows[0][1]].text, 'cues': [str(at + 1) for _, at in rows]} for rows in gold.values()]}
            reply = super().structured_complete(messages, schema, **options)
            shown = {int(number) for number in re.findall(r'^(\d+)\|', text, flags=re.M)}
            return {**reply, 'steps': change([{'cue': str(at), 'phase': phase, 'goal': goal} for at, phase, goal in steps if at in shown])}
    return Told()


def test_goals_nobody_says_in_set_words_are_followed_with_a_model():
    """「第三章完 她活着」 matches no rule. Pointed at by a model it is a step like any other, and protects the dare it answers."""
    from twobyteasr.media.understanding import rough_cut
    provider = told('b-story')
    outcome = strategies.run('segmented', stream('b-story').source, model=model(provider), permit=OPEN)
    result = outcome.result
    assert contract.problems(result) == [] and len(result.arcs) == 2
    arc = next(arc for arc in result.arcs if '让她活着' in arc.goal)
    phases = [step.phase for step in arc.steps]
    assert arc.status == 'completed' and phases[0] == 'challenge' and {'goal', 'attempt', 'fail', 'adjust', 'retry', 'success'} <= set(phases)
    won = next(step for step in arc.steps if step.phase == 'success')
    assert '她活着' in result.find(won.event_id).text and result.find(won.event_id).reasons[0].rule == '模型标出'
    assert set(arc.steps[0].cue_ids) <= {row.cue_id for row in rough_cut.conflicts(result, arc.steps[0].cue_ids)}
    assert len(provider.asked) == len(strategies.plan('segmented', stream('b-story').source)) + 1


def test_steps_outside_the_shown_captions_or_without_a_known_phase_are_dropped():
    def spoil(steps):
        return [{'cue': '99999', 'phase': 'success', 'goal': '目标A'}, {'cue': '1', 'phase': 'victory', 'goal': '目标A'}, '不是对象', *steps]
    clean = strategies.run('segmented', stream('b-story').source, model=model(told('b-story')), permit=OPEN)
    spoiled = strategies.run('segmented', stream('b-story').source, model=model(told('b-story', spoil)), permit=OPEN)
    assert spoiled.rejected > clean.rejected and spoiled.result.arcs == clean.result.arcs


def test_the_budget_keeps_room_for_the_request_that_joins_the_parts():
    planned = strategies.plan('segmented', stream('b-story').source)
    provider = told('b-story')
    with pytest.raises(llm.NotPermitted):
        strategies.run('segmented', stream('b-story').source, model=model(provider), permit=llm.Permit('测试', len(planned), 200_000))
    assert provider.asked == []


def test_goals_stay_apart_by_name_when_joining_them_fails():
    source = stream('b-story').source
    provider = told('b-story')
    provider.fail = ()
    whole = provider.structured_complete

    def down(messages, schema, **options):
        if set(schema['properties']) == {'goals'}:
            raise AIProviderError('服务暂时不可用')
        return whole(messages, schema, **options)
    provider.structured_complete = down
    outcome = strategies.run('segmented', source, model=model(provider), permit=OPEN)
    assert outcome.bill.failed == 1 and len(outcome.result.arcs) == 2 and contract.problems(outcome.result) == []


@pytest.mark.parametrize('after, status, came_out', [
    ((), 'completed', 0),
    (('abandon',), 'completed', 0),                         # reached, and what is left can wait
    (('abandon', 'abandon'), 'completed', 0),
    (('retry', 'abandon'), 'abandoned', 2),                 # went on and gave up
    (('fail', 'abandon'), 'abandoned', 2),
    (('retry', 'success', 'abandon'), 'completed', 2),
    (('abandon', 'retry', 'success'), 'completed', 3),
])
def test_giving_up_what_is_left_does_not_undo_a_success(after, status, came_out):
    """Seen with a real model: the goal was reached, 「剩下的先不要」 followed, and all of it counted as given up.

    ``after``: what the model says of the captions behind the success. ``came_out``: how far behind it the ending is.
    """
    from twobyteasr.media.understanding import rough_cut
    source, rows = stream('b-story').source, stream('b-story').gold.arcs['A']
    won = next(at for phase, at in rows if phase == 'success')
    assert not {at for arc in stream('b-story').gold.arcs.values() for _, at in arc} & set(range(won + 1, won + 4))
    said = [{'cue': str(won + 2 + number), 'phase': phase, 'goal': '目标A'} for number, phase in enumerate(after)]
    first = str(rows[0][1] + 1)

    def change(steps):
        steps = [{**step, 'phase': 'goal'} if step['cue'] == first else step for step in steps]
        return [*steps, *said] if any(step['cue'] == str(won + 1) for step in steps) else steps
    provider = told('b-story', change)
    whole = provider.structured_complete

    def joined(messages, schema, **options):
        reply = whole(messages, schema, **options)
        for goal in reply.get('goals', ()):
            if str(won + 1) in goal['cues']:
                goal['cues'] += [step['cue'] for step in said]
        return reply
    provider.structured_complete = joined
    result = strategies.run('segmented', source, model=model(provider), permit=OPEN).result
    ids = result.cue_ids
    arc = next(arc for arc in result.arcs if any(ids[won] in step.cue_ids for step in arc.steps))
    assert [step.phase for step in arc.steps if ids.index(step.cue_ids[0]) > won and step.phase != 'review'] == list(after)
    assert arc.status == status and arc.ending.cue_ids == [ids[won + came_out]] and contract.problems(result) == []

    assert [rel.target for rel in result.relations if rel.kind == 'resolves' and rel.source == arc.steps[0].event_id] == [arc.ending.event_id]

    # The rough cut names that caption, and a goal that was reached is not cut without a word.
    ending = rough_cut.reminders(result, [ids[won + came_out]])
    assert [(row.kind, row.cue_ids) for row in ending if row.goal == arc.goal] == [('result', [ids[won + came_out]])]
    whole_story = [row.kind for row in rough_cut.reminders(result, [cue_id for step in arc.steps for cue_id in step.cue_ids]) if row.goal == arc.goal]
    assert whole_story == (['story'] if status == 'completed' else [])


def second_look(name, goals, change=lambda steps: steps):
    """``told``, but the request that joins the parts is answered with ``goals``. (outcome, the text of that request)"""
    provider = told(name, change)
    whole, seen = provider.structured_complete, []

    def joined(messages, schema, **options):
        if set(schema['properties']) != {'goals'}:
            return whole(messages, schema, **options)
        seen.append(messages[-1]['content'])
        return {'goals': goals}
    provider.structured_complete = joined
    outcome = strategies.run('segmented', stream(name).source, model=model(provider), permit=OPEN)
    assert contract.problems(outcome.result) == [] and len(seen) == 1
    return outcome, seen[0]


@pytest.mark.parametrize('read_as', ['fail', 'abandon', 'review', 'success'])
@pytest.mark.parametrize('result, status', [('success', 'completed'), ('abandon', 'abandoned')])
def test_the_look_at_the_whole_story_says_how_a_goal_came_out(read_as, result, status):
    """An opponent's 「我认输」 seen alone is a defeat, and a real model marks it as one. With the story around it, it is not."""
    source, rows = stream('b-story').source, stream('b-story').gold.arcs['A']
    won = next(at for phase, at in rows if phase == 'success')
    cues = [str(at + 1) for phase, at in rows if phase != 'review']

    def change(steps):
        return [{**step, 'phase': read_as} if step['cue'] == str(won + 1) else step for step in steps]
    arc, = second_look('b-story', [{'goal': source.cues[won].text, 'cues': cues, 'result': result, 'end': str(won + 1)}], change)[0].result.arcs
    assert arc.status == status and arc.ending.cue_ids == [source.cues[won].id]
    phases = [step.phase for step in arc.steps if step.cue_ids == [source.cues[won].id]]
    assert sorted(phases) == sorted({result, read_as} - ({'success', 'fail', 'abandon'} - {result}))


@pytest.mark.parametrize('said', [{}, {'result': 'open', 'end': ''}, {'result': 'open', 'end': '1'}, {'result': 'won', 'end': '1'},
                                  {'result': 'success', 'end': ''}, {'result': 'success', 'end': '99999'}, {'result': 'success', 'end': None}])
def test_a_second_look_without_a_usable_ending_leaves_the_steps_as_they_were(said):
    source, rows = stream('b-story').source, stream('b-story').gold.arcs['A']
    goal = {'goal': source.cues[rows[0][1]].text, 'cues': [str(at + 1) for _, at in rows]}
    arc, = second_look('b-story', [{**goal, **said}])[0].result.arcs
    assert [(step.phase, step.cue_ids) for step in arc.steps] == [(phase, [source.cues[at].id]) for phase, at in rows] and arc.status == 'completed'


def test_a_goal_told_only_by_the_chapters_is_found_by_the_second_look():
    """Half an hour of errands: every window saw a part of it, and none took its part for a goal. Their titles together tell it."""
    source = stream('b-story').source
    _, asked = second_look('b-story', [])
    outline = asked.split('\n\n')[1]
    quoted = [int(number) for number in re.findall(r'(\d+)「', outline)]
    assert len(outline.splitlines()) > 5 and quoted == sorted(quoted)
    begin, middle, end = quoted[1], quoted[3], quoted[-1]
    assert not {begin, middle, end} & {at + 1 for rows in stream('b-story').gold.arcs.values() for _, at in rows}
    unseen = next(number for number in range(begin + 1, end) if number not in quoted and not re.search(rf'^{number}\|', asked, re.M))
    goal = {'goal': source.cues[begin - 1].text, 'result': 'success', 'end': str(end)}
    arc, = second_look('b-story', [{**goal, 'cues': [str(number) for number in (end, unseen, middle, begin)]}])[0].result.arcs
    assert [(step.phase, step.cue_ids) for step in arc.steps] == [('goal', [source.cues[begin - 1].id]), ('success', [source.cues[end - 1].id])]
    assert arc.status == 'completed'
    # An ending in front of everything else is none.
    backwards = second_look('b-story', [{**goal, 'cues': [str(end), str(middle)], 'end': str(begin)}])[0].result.arcs
    assert not any(step.phase == 'success' for arc in backwards for step in arc.steps if step.cue_ids == [source.cues[begin - 1].id])

    # Captions it was not shown make no goal: that is no answer, and what the windows found stands.
    without = second_look('b-story', [])[0].result.arcs
    assert second_look('b-story', [{**goal, 'cues': [str(unseen)], 'end': str(unseen)}])[0].result.arcs == without and len(without) == 2


@pytest.mark.parametrize('name', ['a-moba', 'b-story', 'c-story'])
def test_the_room_kept_for_the_second_look_is_enough(name):
    """It is part of the price people agree to, before anybody knows what that request will say."""
    source, provider = stream(name).source, told(name)
    strategies.run('segmented', source, model=model(provider), permit=OPEN)
    planned, room, _ = strategies.rehearse('segmented', source, 'scripted')
    assert len(provider.asked) == len(planned) + 1
    last = llm.Request('goals', '', provider.asked[-1][0]['content'] + provider.asked[-1][-1]['content'], {})
    assert last.tokens < room and room > strategies.LINK_TOKENS


# ---------------------------------------------------------------- the fixed replies that come with the held-out set

@pytest.mark.parametrize('name', strategies.MODEL)
def test_every_request_for_the_held_out_set_has_its_fixed_reply(name):
    """A changed prompt changes the keys. Then the replies are for other questions and have to be written again."""
    replies = llm.FixedReplies(FOLDER / 'held_out' / 'replies.json')
    for project in HELD_OUT:
        outcome = strategies.run(name, stream(project).source, model=replies)
        assert outcome.bill.failed == 0 and outcome.bill.requests and contract.problems(outcome.result) == []


def test_a_model_follows_goals_told_in_words_the_rules_do_not_know():
    """The comparison in the module notes: .83 of the goal steps with fixed replies."""
    from twobyteasr.media.understanding import evaluation
    replies = llm.FixedReplies(FOLDER / 'held_out' / 'replies.json')
    got = evaluation.average([evaluation.evaluate(strategies.run('segmented', stream(project).source, model=replies).result, stream(project))
                              for project in HELD_OUT])
    assert got['arc_step_f1'] > .7 and got['cuts_f1'] > .8


def test_a_deleted_caption_asks_again_only_about_its_own_part():
    """Every later caption gets another number. The words shown are the same, so their replies still count."""
    from dataclasses import replace
    source, cache, provider = stream('b-story').source, Cache(), told('b-story')
    strategies.run('segmented', source, model=model(provider), permit=OPEN, cache=cache)
    before = len(provider.asked)
    gone = next(at for at, cue in enumerate(source.cues) if cue.start_ms > 90_000)        # shown in one window only
    shorter = replace(source, cues=source.cues[:gone] + source.cues[gone + 1:])

    class Shifted(type(provider)):
        """Finds nothing, so whatever the result still knows comes from the kept replies."""
        def structured_complete(self, messages, schema, **options):
            self.asked.append(messages)
            return {'chapters': [], 'steps': []} if 'chapters' in schema['properties'] else {'goals': []}
    again = Shifted()
    outcome = strategies.run('segmented', shorter, model=model(again), permit=OPEN, cache=cache)
    windows = [asked for asked in again.asked if '起的一段' in asked[-1]['content']]
    assert before > 6 and len(windows) == 1 and len(again.asked) <= 2
    assert outcome.bill.from_cache >= before - 2 and contract.problems(outcome.result) == []
    won = next(event for event in outcome.result.events if event.kind == 'success' and event.reasons[0].rule == '模型标出')
    assert '响了' in won.text or '活着' in won.text, '沿用的回应要指向原来那一句'
