"""Deterministic safeguards in addition to the paid evaluation."""
import pytest
from twobyteasr.caption_design import huazi
from twobyteasr.caption_design.huazi_preview import safe, intersects


def test_limits_and_filter():
    rows = [dict(start=i*4,end=i*4+3) for i in range(120)]
    assert [huazi.cap(rows, text) for text in ('挑重点','吵一點','克制一點')] == [8,14,4]
    source = [[1,0,1,'A','文',True],[2,2,4,'A','文',False],[3,4,6,'A','文',True],
              [4,6,8,'A','文',True],[5,9,11,'A','文',True],[6,16,18,'A','文',True]]
    items = [dict(id=i,word='文',reason='反转',look='comic') for i in range(1,8)]
    items[4]['reason'] = '递进笑点，延续上句反转'
    items[5]['word'] = '改'
    result = huazi.validated(dict(looks=['comic'],palette=[],items=items),source,9)
    assert [i['id'] for i in result['items']] == [3,5]


def test_preview_edges():
    assert safe((3,3,97,97),100,100)
    assert not safe((2,3,97,97),100,100)
    assert intersects((1,2,3,4),(2,3,5,8))
    assert not intersects((1,2,3,4),(3,4,5,8))


def test_repeated_replies_have_separate_history():
    from twobyteasr.app.bunny_native import Session
    session = Session('')
    a,b = [''.join(['the',' same']) for _ in range(2)]
    for i,text in enumerate((a,b)):
        session.last_trace = str(i)
        session.remember(text)
    assert [session.trace_for(dict(content=text)) for text in (a,b)] == ['0','1']


class _Picker:
    """Answers with the captions it is told to pick; remembers what it was asked."""
    model = 'deepseek-flash'

    def __init__(self, *ids):
        self.ids, self.asked = ids, []

    def complete(self, messages, **_kw):
        import json
        self.asked.append((messages[0]['content'], json.loads(messages[1]['content'])))
        rows = {r[0]: r for r in self.asked[-1][1]['rows']}
        return json.dumps(dict(looks=['comic'], palette=['#FFD94B', '#FF526E'], items=[
            dict(id=n, word=rows[n][4][:2], look='comic', size='large', position='top', strength='strong', reason='点名')
            for n in self.ids]), ensure_ascii=False)


def _short(count=8, gap=3.):
    return [dict(id=n, start=n*gap, end=n*gap+2, speaker='S00', text=f'第{n}句台词内容', protected=False)
            for n in range(1, count+1)]


def test_a_short_clip_still_gets_asked():
    """2026-12-15: 12 % of 8 captions rounds down to 0, so she said 「没有适合的」 without ever asking the model."""
    picker = _Picker(4)
    result = huazi.plan(picker, _short(), '帮我挑重点做花字')
    assert [i['id'] for i in result['items']] == [4] and picker.asked[0][1]['max_items'] == 1


def test_named_captions_are_all_allowed_and_said_to_be_named():
    picker = _Picker(2, 3, 6)                                  # 2 and 3 start 3 s apart: the spacing rule is not for them
    result = huazi.plan(picker, _short(), '把第 2、3、6 句做成花字', named=[2, 3, 6])
    assert [i['id'] for i in result['items']] == [2, 3, 6]
    assert picker.asked[0][1]['asked_ids'] == [2, 3, 6] and 'asked_ids' in picker.asked[0][0]


def test_a_few_selected_captions_count_as_asked_for():
    picker = _Picker(5)
    result = huazi.plan(picker, _short(), '选中的这句做花字', scope=[5])
    assert [i['id'] for i in result['items']] == [5] and picker.asked[0][1]['asked_ids'] == [5]


def test_the_usual_request_and_a_big_selection_keep_their_rules():
    for scope in (None, range(1, 121)):
        picker = _Picker(2, 3)
        result = huazi.plan(picker, _short(120), '挑重点做花字', scope=scope)
        assert [i['id'] for i in result['items']] == [2]           # 3 starts too soon after 2
        assert 'asked_ids' not in picker.asked[0][1] and picker.asked[0][0].startswith(huazi.SYSTEM+'\nJSON Schema')
        assert picker.asked[0][1]['max_items'] == 6


def test_a_named_caption_that_cannot_be_used_does_not_raise_the_limit():
    rows = _short()
    rows[1].update(end=rows[1]['start']+.5)                        # too short to read
    picker = _Picker(6)
    result = huazi.plan(picker, rows, '第 2 句和第 6 句', named=[2, 6])
    assert [i['id'] for i in result['items']] == [6] and picker.asked[0][1]['asked_ids'] == [6]
