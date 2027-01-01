"""Reduced, non-personal shapes of the W5 Flash answers. Never contacts a service."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import open_design as design
from twobyteasr.caption_design.design_task_budget import DesignTaskBudget
from twobyteasr.caption_design.motion_artwork import ArtSession
from twobyteasr.caption_design.open_scene import ROLES, contrast
from twobyteasr.caption_design.precision_vector import VectorBudgetExceeded, vector_layers
from twobyteasr.providers.ai_providers import AIProviderError
from twobyteasr.providers.llm_adapter import LLMRequestError


PALETTE = dict(light='#1F4E6B', deep='#F7F3E8', energy='#9FD8E8', metal='#E8DCC0', accent='#F08A6E')
FOCUS = dict(kind='path', d='M-150 0L0 -75L150 0Z', role='focus', fill='energy')


def test_sea_nested_palette_and_particle_type_are_not_lost():
    answer = dict(colors=dict(PALETTE), titleFace='wenkai', stress=4, layout='crown', finish='plain',
                  atmosphere=dict(type='tide', amount='few', wind=-.3), size=96, spacing=6, edge=2)
    style = design.read_style(answer, [FOCUS], dict(text='读一行短句'))
    assert {k: style[k] for k in ROLES} == PALETTE
    assert contrast(style['light'], style['deep']) >= 4.5
    assert style['atmosphere']['mode'] == 'tide' and style['atmosphere']['count'] == 34
    assert style['atmosphere']['wind'] == -.3
    assert design.read_style(answer, [FOCUS], dict(text='短句'), cap=0)['atmosphere']['count'] == 0
    assert 'light' not in answer
    same = dict(answer, light='#fff', colors=dict(PALETTE, light='#FFFFFF', deep='#000000'))
    assert design.read_style(same, [FOCUS], dict(text='例'))['light'] == '#ffffff'
    with pytest.raises(ValueError):
        design.read_style(dict(answer, light='#050505'), [FOCUS], dict(text='短句'))
    with pytest.raises(ValueError):
        design.read_style(dict(colors={'light': '#111111'}), [FOCUS], dict(text='短句'))


def test_dark_unplated_ink_leaves_a_visible_rim_at_one_third_size():
    palette = dict(light='#1E1C1A', deep='#F4EFE4', metal='#8C8780', energy='#3A3835', accent='#B23A2A')
    notes = []
    style = design.read_style(dict(palette, edge=0, plate='none', titleFace='serif', finish='dry'),
                              [FOCUS], dict(text='远山'), notes=notes)
    assert style['edge'] == 3 and {k: style[k] for k in ROLES} == palette
    assert notes == [dict(path='style.edge', given=0, used=3)]


def test_dense_ink_spends_fewer_outlines_without_losing_a_stroke_or_changing_the_player_limit():
    # Both original studies overflowed: three or four layers each had three strokes plus wash and dry gaps.
    strokes = [[[-160, -30+y, 4], [-40, -120+y, 15], [60, -54+y, 7], [180, -40+y, 2]]
               for y in (0, 26, 48)]
    layers = [FOCUS] + [dict(kind='brush', ink='deep', strokes=strokes, dry=dry, wash=wash, x=x)
                        for dry, wash, x in ((.8, .3, -120), (.9, .1, 60), (.6, .2, 140))]
    original = deepcopy(layers)
    with pytest.raises(VectorBudgetExceeded):
        vector_layers(layers, PALETTE)
    notes = []
    kept = design.read_layers(layers, notes)
    svg, _ = vector_layers(kept, PALETTE)
    assert len(svg) <= 13700 and len(kept) == len(layers)
    assert [row['id'] for row in kept] == ['L1', 'L2', 'L3', 'L4']
    for row, old in zip(kept[1:], layers[1:]):
        assert row['strokes'] == strokes and row['wash'] == old['wash'] and row['dry'] < old['dry']
    assert layers == original and sum(note['path'].endswith('.dry') for note in notes) == 3


def limit_error(reason):
    detail = LLMRequestError('incomplete', category='structured_output_truncated', diagnostics={'finish_reason': reason})
    raise AIProviderError('incomplete', category=detail.category) from detail


def session(folder, callback, *, repairs=2, stop=lambda: False):
    return ArtSession(SimpleNamespace(complete=callback), '主题', '短句', folder,
                      DesignTaskBudget(100, repairs), stop, lambda *_: None)


@pytest.mark.parametrize('reason,repairs,stopped', [('length', 0, False), ('length', 2, True), (None, 2, False)])
def test_disabled_repairs_cancellation_and_unknown_delivery_never_resend(tmp_path, reason, repairs, stopped):
    calls = []

    def answer(*args, **kwargs):
        calls.append(True)
        limit_error(reason)

    job = session(tmp_path, answer, repairs=repairs, stop=lambda: stopped and bool(calls))
    with pytest.raises(AIProviderError):
        job.ask('geometry', design.SKETCH, dict)
    assert len(calls) == 1 and not job.budget.repairs


def test_one_confirmed_length_failure_can_only_buy_one_smaller_sketch(tmp_path):
    calls = []

    def answer(messages, **kwargs):
        calls.append(messages[0]['content'])
        assert kwargs['max_tokens'] >= 5248  # observed first complete pixel response
        kwargs['on_stream_event']('delta', '{"studies":[')
        limit_error('length')

    job = session(tmp_path, answer)
    with pytest.raises(AIProviderError):
        job.ask('geometry', design.SKETCH, dict)
    assert len(calls) == 2 and len(job.budget.repairs) == 1
    assert design.SHORT_SKETCH in calls[1] and design.SKETCH not in calls[1]
    assert not list(tmp_path.rglob('provider-original.txt'))


def test_a_repeated_rejected_reply_does_not_trigger_a_third_charge(tmp_path):
    calls = []

    def answer(*args, **kwargs):
        calls.append(True)
        return '{"colors":{"light":"#FFF"}}'

    job = session(tmp_path, answer)
    with pytest.raises(ValueError, match='五种颜色'):
        job.ask('lettering', design.LETTERING, lambda data: design.read_style(data, [FOCUS], dict(text='测试')))
    assert len(calls) == 2 and len(job.budget.repairs) == 1


def test_half_quoted_pixel_layers_from_live_and_saved_draft_need_no_retry(tmp_path):
    from twobyteasr.caption_design.draft_recovery import saved_answers
    row = '{"kind":"pixels","rows":[".llll.","llllll",".llll."],fill:"accent","ink":"deep"}'
    # Four unquoted paint keys. Text that looks like a fifth key must stay intact.
    raw = '{"studies":[{"name":"a,fill:b","layers":[' + ','.join([row]*4) + ']}]}'
    sent = []

    def once(*_args, **_kwargs):
        sent.append(True)
        return raw

    job = session(tmp_path, once)
    answer = job.ask('geometry', design.SKETCH, dict)
    assert len(sent) == 1 and not job.budget.repairs
    assert (tmp_path/'geometry'/'provider-original.txt').read_text('utf-8') == raw
    assert answer['studies'][0]['name'] == 'a,fill:b'
    assert [part['fill'] for part in answer['studies'][0]['layers']] == ['accent'] * 4
    assert saved_answers([tmp_path])[1]['geometry'] == [answer]


@pytest.mark.parametrize('reply', [
    '{"layers":[{"kind":"pixels","fill":"light",fill:"deep"}]}',
    '{"layers":[{"kind":"path",onload:"x"}]}',
    '{"layers":[{"kind":"pixels",fill:"accent"}',
    '{"layers":[{"kind":"pixels",fill:"accent"}]}{"layers":[]}',
    'thought {"layers":[{fill:"light"}]}',
])
def test_geometry_recovery_rejects_ambiguous_unknown_or_truncated_data(reply):
    with pytest.raises(ValueError):
        design.geometry_answer(reply)
