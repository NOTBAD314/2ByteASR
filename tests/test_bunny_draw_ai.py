"""How 兔白's drawings are asked for and what is kept of the answer (2026-12-21)."""
from __future__ import annotations

import json

import pytest

from twobyteasr.app import bunny_draw_ai as ai
from twobyteasr.app import bunny_draw_data as draw
from twobyteasr.app import bunny_persona


def reply(**more):
    return bunny_persona.parse_reply(json.dumps(dict(lines=['看这里。'], **more), ensure_ascii=False), set())


def test_a_reply_may_carry_one_picture():
    assert reply(card={'kind': 'map'}).card == {'kind': 'map'} and reply(card='numbers').card == {'kind': 'numbers'}
    assert reply(draw=' 画一个 能拖的框 ').draw == '画一个 能拖的框'
    both = reply(card={'kind': 'map'}, draw='再画一个')
    assert both.card and not both.draw
    assert reply(card={'kind': 'rocket'}).card is None and reply(card=['map']).card is None and reply(draw=7).draw == ''
    busy = reply(card={'kind': 'map'}, tools=[{'name': 'look', 'args': {}}])
    assert busy.tools and busy.card is None


def test_the_prompt_teaches_every_kind():
    for kind in draw.KINDS:
        assert f'"kind": "{kind}"' in bunny_persona.REPLY_FORMAT, kind
    assert '- draw（可选）' in bunny_persona.REPLY_FORMAT


@pytest.mark.parametrize('text', [
    '<style>.a{}</style><div class="a">x</div><script>1</script>',
    '```html\n<style>.a{}</style><div class="a">x</div><script>1</script>\n```',
    '好的，画好了：\n```html\n<style>.a{}</style><div class="a">x</div><script>1</script>\n```\n希望有帮助！',
    '<think>先想想 <div>不是这个</div></think><style>.a{}</style><div class="a">x</div><script>1</script>',
    '<!DOCTYPE html><html><head><meta charset="utf-8"><title>t</title><link rel="stylesheet" href="https://a.b/c.css">'
    '<style>.a{}</style></head><body><div class="a">x</div><script>1</script></body></html>',
    '给你：<style>.a{}</style><div class="a">x</div><script src="https://cdn.x/y.js"></script><script>1</script> 就是这样',
])
def test_only_the_fragment_is_kept(text):
    assert ai.fragment_from(text) == '<style>.a{}</style><div class="a">x</div><script>1</script>'


@pytest.mark.parametrize('text', ['', '对不起，我画不出来。', '1 < 2 而且 3 > 2', '<div>' + 'x' * 70_000 + '</div>'], ids=['empty', 'sorry', 'sum', 'huge'])
def test_no_drawing_is_no_drawing(text):
    assert ai.fragment_from(text) == ''


def test_a_cut_off_answer_is_noticed():
    assert ai.cut_off('<style>.a{}</style><div>x</div><script>let a=') and ai.cut_off('<style>.a{')
    assert not ai.cut_off('<style>.a{}</style><div>x</div>')


def test_the_repair_says_what_is_wrong():
    wrong = ai.problems(dict(errors=['ReferenceError: a is not defined'], seen=3, height=1200, over=40, cut='开头'))
    assert len(wrong) == 3 and 'ReferenceError' in wrong[0] and '40' in wrong[1] and '1200' in wrong[2]
    assert ai.problems(dict(errors=[], seen=0, height=6, over=0)) == ['画面上什么都没有']
    assert not ai.problems(dict(errors=[], seen=5, height=300, over=4))
    again = ai.repair_messages(ai.messages('画一个框'), '<div>x</div>', wrong)
    assert [turn['role'] for turn in again] == ['system', 'user', 'assistant', 'user'] and '40 px' in again[-1]['content']


def test_a_drawing_request_only_tells_what_is_allowed():
    data = dict(draw.EMPTY, seconds=60.0, cue_count=1, speakers=[dict(name='主播', talk_seconds=2.0)],
                cues=[dict(start=1.0, end=3.0, speaker='主播', text='秘密的一句')], per_minute=[2.0])
    asked = ai.messages('画一个框', question='怎么裁？', said='这样裁。', data=data, may_read=False, dark=True)
    assert '秘密' not in asked[1]['content'] and '主播' not in asked[1]['content'] and '深色' in asked[1]['content']
    assert '秘密的一句' in ai.messages('画一个框', data=data, may_read=True)[1]['content']
    assert '540 px' in asked[0]['content'] and '{width}' not in asked[0]['content']


def test_the_request_goes_out_and_comes_back_clean(monkeypatch):
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    from twobyteasr.providers import ai_providers
    seen = {}

    class Provider:
        def complete(self, messages, **options):
            seen.update(options, messages=messages)
            return Provider.answer
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda settings, stage: Provider())
    for answer, expected in (('```html\n<div>x</div>\n```', ('drawn', '<div>x</div>')), ('不会画', ('failed', 'AI 没有画出东西')),
                             ('<div>x</div><script>let a=1', ('failed', 'AI 没有画完'))):
        Provider.answer, got = answer, []
        worker = ai.DrawWorker({}, ai.messages('画'), effort='off')
        worker.drawn.connect(lambda text: got.append(('drawn', text)))
        worker.failed.connect(lambda text: got.append(('failed', text)))
        worker.run()
        assert got == [expected]
    assert seen['enable_thinking'] is False and seen['stage'] == 'bunny_chat'
