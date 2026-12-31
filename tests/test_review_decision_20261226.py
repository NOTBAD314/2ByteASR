"""One reviewing model never rewrites a line; two may change only the characters they agree on (2026-12-26)."""
import copy
import types

import pytest

import subtitle_core as core
import moss_firered_pipeline as pipeline
from twobyteasr.recognition import review_decision
from twobyteasr.recognition.review_decision import ReviewGate, replace_in_place, writer_family


@pytest.fixture(autouse=True)
def slots(monkeypatch):
    monkeypatch.setattr(core, 'FIRERED_ASR_BACKEND', 'local', raising=False)
    monkeypatch.setattr(core, 'QWEN_ASR_BACKEND', 'local', raising=False)
    monkeypatch.setattr(review_decision, 'confirmed_terms', lambda: ())
    core.reset_review_items()
    yield
    core.reset_review_items()


def line(text, *, firered='', qwen='', source='moss-dialogue', number=1, start=0.0, end=3.0, confidence=.78, **more):
    row = core.SpeechSegment(number, start, end, text, confidence, [], speaker='S01', moss_text=text,
                             firered_text=firered, alternate_text=firered, qwen_asr_text=qwen, primary_source=source)
    for name, value in more.items():
        setattr(row, name, value)
    return row


def run(*rows, tokens=None):
    return pipeline.reconcile_firered_moss_qwen(list(rows), core, timeline_tokens=tokens)


def pending(row):
    return [(item['reason'], item['from'], item['to']) for item in row.caption_arbitration.get('pending_review') or ()]


def items(category=None):
    return [item for item in core.RUN_REVIEW_ITEMS if category in (None, item['category'])]


# One model -------------------------------------------------------------------

@pytest.mark.parametrize('source', ['moss-host', 'moss-dialogue', 'moss-host-rescued', 'moss-dialogue-qwen-restored'])
@pytest.mark.parametrize('written, heard', [
    ('我们今天去打那个老头吧', '我们今天去打那个老王吧'),
    ('他昨天说过不会来这里', '他昨天说过一会来这里'),
    ('这个角色我抽了三次才出', '这个角色我抽了四次才出'),
    ('完全是另外一句话来着的', '今天晚上大家吃了什么呢'),
])
@pytest.mark.parametrize('confidence', [.78, .5, 0.0])
def test_one_reviewer_never_changes_a_line(source, written, heard, confidence):
    row = line(written, qwen=heard, source=source, confidence=confidence)
    run(row)
    assert row.text == written and row.primary_source == source


def test_the_line_itself_is_not_its_own_witness():
    """moss_text of a dialogue row is the line's own text; it used to be the second vote."""
    row = line('那我们先去打第一个首领', qwen='那我们先去打第二个首领', source='moss-dialogue', confidence=.5)
    run(row)
    assert row.text == '那我们先去打第一个首领'


def test_one_reviewer_that_hears_something_else_is_listed_with_its_words():
    row = line('完全是另外一句话来着的', qwen='今天晚上大家吃了什么呢')
    run(row)
    [item] = items('多模型争议')
    assert '今天晚上大家吃了什么呢' in item['detail'] and item['segment_id'] == 1


# Two models ------------------------------------------------------------------

@pytest.mark.parametrize('source', ['moss-host', 'moss-dialogue', 'whisper_turbo-primary', 'api-primary'])
def test_two_independent_models_fix_the_characters_and_nothing_else(source, monkeypatch):
    monkeypatch.setattr(core, 'QWEN_ASR_API_MODEL', 'some-cloud-model', raising=False)
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source=source)
    if source.endswith('-primary'):
        row.moss_text = ''
    run(row)
    assert row.text == '那我们看他怎么操作了' and row.primary_source == source + '+local-consensus'


def test_punctuation_and_spaces_of_the_line_stay():
    assert replace_in_place('那，我们 看他怎么操坐了。', [dict(start=8, end=9, **{'from': '坐', 'to': '作'})]) == '那，我们 看他怎么操作了。'


def test_a_line_that_would_change_a_lot_is_kept_and_listed():
    heard = '他们明早还会回来'
    row = line('我们今晚不会回来', firered=heard, qwen=heard)
    run(row)
    assert row.text == '我们今晚不会回来'
    assert {reason for reason, _old, _new in pending(row)} <= {'large_change'}
    assert items()


def test_both_models_disagree_with_the_whole_line():
    heard = '今天晚上大家吃了什么呢'
    row = line('完全是另外一句话来着的', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == '完全是另外一句话来着的'
    [item] = items('多模型文本冲突')
    assert heard in item['detail']


# Independence ----------------------------------------------------------------

def test_the_same_model_in_both_slots_is_one_witness(monkeypatch):
    monkeypatch.setattr(core, 'FIRERED_ASR_BACKEND', 'whisper_turbo', raising=False)
    monkeypatch.setattr(core, 'QWEN_ASR_BACKEND', 'whisper_turbo', raising=False)
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == '那我们看他怎么操坐了'
    assert row.caption_arbitration['candidates'][2]['not_counted'] == 'same_model_as_the_other_witness'


def test_a_model_does_not_confirm_its_own_line():
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='qwen_local-primary', moss_text='')
    run(row)
    assert row.text == '那我们看他怎么操坐了'
    assert row.caption_arbitration['candidates'][2]['not_counted'] == 'same_model_as_the_line'


@pytest.mark.parametrize('source, family', [('moss-host+refs', 'moss'), ('firered-gap-fill', 'firered'), ('firered-primary', 'firered'),
                                            ('qwen_local-primary', 'qwen3_asr'), ('sensevoice-primary+local-consensus', 'funasr_sensevoice')])
def test_who_wrote_a_line(source, family):
    assert writer_family(types.SimpleNamespace(primary_source=source, moss_text='')) == family


# Source times ----------------------------------------------------------------

def coverage(start, end):
    return {'source_coverage': {'qwen': [dict(start_ms=start, end_ms=end, text='')]}}


@pytest.mark.parametrize('window, changed', [((0, 3000), True), ((1400, 9000), True), ((2600, 9000), False)])
def test_a_reviewer_that_heard_only_the_edge_of_the_line_does_not_vote(window, changed):
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host', caption_arbitration=coverage(*window))
    run(row)
    assert (row.text == heard) == changed


@pytest.mark.parametrize('first, changed', [(0.1, True), (1.9, False)])
def test_words_spoken_outside_the_line_do_not_correct_it(first, changed):
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host')
    tokens = [dict(text=char, start=first + k * .25, end=first + k * .25 + .2) for k, char in enumerate(heard)]
    run(row, tokens=tokens)
    assert (row.text == heard) == changed


# High-risk content -----------------------------------------------------------

def test_a_confirmed_name_is_not_replaced_by_a_homophone(monkeypatch):
    monkeypatch.setattr(review_decision, 'confirmed_terms', lambda: ('阿晖',))
    heard = '这个就让阿辉帮我带了'
    row = line('这个就让阿晖帮我带了', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == '这个就让阿晖帮我带了' and pending(row) == [('name', '晖', '辉')]
    assert '词库' in items()[0]['detail']


def test_a_change_that_writes_a_confirmed_name_is_welcome(monkeypatch):
    monkeypatch.setattr(review_decision, 'confirmed_terms', lambda: ('阿晖',))
    heard = '这个就让阿晖帮我带了'
    row = line('这个就让阿辉帮我带了', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == heard


def test_a_spelling_the_whole_film_uses_is_kept_and_listed_once():
    rows = [line(f'{lead}阿晖帮我带了', firered=f'{lead}阿辉帮我带了', qwen=f'{lead}阿辉帮我带了', source='moss-host',
                 number=number, start=number * 4.0, end=number * 4.0 + 3)
            for number, lead in enumerate(('这个就让', '昨天又让', '以后还让', '每次都让'), 1)]
    run(*rows)
    assert all('阿晖' in row.text for row in rows)
    assert all(pending(row) == [('steady_spelling', '晖', '辉')] for row in rows)
    [item] = items('多模型争议')
    assert '还有 3 处' in item['detail']


def test_two_people_talking_at_once_is_listed_not_changed():
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host', overlapping_speaker_conflict=True)
    run(row)
    assert row.text == '那我们看他怎么操坐了' and pending(row) == [('overlap', '坐', '作')]


def test_different_amounts_are_listed_not_changed():
    heard = '这个角色我抽了四次才出'
    row = line('这个角色我抽了三次才出', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == '这个角色我抽了三次才出' and pending(row) == [('number', '3', '4')]


def test_the_same_amount_written_another_way_is_no_dispute():
    heard = '全方位三百六十度无死角'
    row = line('全方位360度无死角', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == '全方位360度无死角' and not pending(row)


def test_a_change_that_turns_the_meaning_round_is_shown():
    heard = '这个东西我没拿到手里'
    row = line('这个东西我每拿到手里', firered=heard, qwen=heard, source='moss-host')
    run(row)
    assert row.text == heard and pending(row) == [('negation', '每', '没')]
    assert '已改成' in items()[0]['detail']


def test_manual_text_always_wins():
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host')
    row.manual_text = '用户自己写的一行'
    run(row)
    assert row.text == '用户自己写的一行'


def test_running_twice_changes_nothing_more():
    heard = '那我们看他怎么操作了'
    row = line('那我们看他怎么操坐了', firered=heard, qwen=heard, source='moss-host')
    run(row)
    once = copy.deepcopy(row)
    run(row)
    assert row.text == once.text


def test_script_variants_are_the_same_word():
    gate = ReviewGate([line('他說的這個話說得對')], terms=(), families=('firered', 'qwen3_asr'))
    row = line('他說的這個話說得對')
    apply, held, _report = gate.judge(row, '他說的這個話說得對', [dict(start=1, end=2, **{'from': '說', 'to': '说'})], ('', ''))
    assert len(apply) == 1 and not held


def test_the_disputed_list_does_not_support_a_line_with_itself():
    row = line('完全是另外一句话来着的', firered='今天晚上大家吃了什么呢', qwen='今天晚上大家吃了什么呢', source='moss-dialogue')
    assert pipeline._disputed_segments([row], core) == [row]


@pytest.mark.parametrize('heard, listed', [('我们今天去打那个老头吧', False), ('我们今天去打那个老头啊', False),
                                           ('今天晚上大家吃了什么呢', True)])
def test_a_low_score_alone_lists_nothing_when_another_model_agrees(heard, listed):
    row = line('我们今天去打那个老头吧', qwen=heard, source='moss-host', confidence=.5)
    run(row)
    assert bool(items()) == listed
