"""The six strategies: local ones run alone, model ones only inside an agreed budget, and nothing unchecked gets in."""
import re

import pytest

from tests.understanding_samples import analysed, stream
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
