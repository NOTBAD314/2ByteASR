"""An AI's slightly wrong number never costs a paid draft (2026-12-31, 「opacity 必须在 0.06–1 之间」).

No service is called: a local stand-in answers the questions the program asks."""
import copy
import json
import random
from types import SimpleNamespace

import pytest

from tests.test_precision_score import score
from tests.test_precision_vector import motifs
from twobyteasr.caption_design import draft_numbers as dn
from twobyteasr.caption_design.authored_generation import generate_staged
from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger

STYLE = dict(light='#ffffff', metal='#adcadb', energy='#33eaff', deep='#101012', accent='#eeaa22', face='serif', layout='crown')
CHOICE = SimpleNamespace(provider='deepseek', model='deepseek-flash')
SETTINGS = dict(models=dict(ai_design_detail='precision'))


class Service:
    """Answers by phase; every prompt is kept."""

    def __init__(self, **answers):
        self.answers, self.prompts = answers, []

    def complete(self, messages, **kwargs):
        prompt = messages[0]['content']
        self.prompts.append(prompt)
        value = self.answers[prompt.split(']')[0].split(':')[1]]
        if isinstance(value, list):
            value = value.pop(0)
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for at in range(0, len(text), 300):
            kwargs['on_stream_event']('delta', text[at:at+300])
        return text


def one_call(service):
    """What an explicit retry gets from the pipeline: one request, no automatic repair."""
    def complete(*args, **kwargs):
        assert not service.prompts, 'a second paid request'
        return service.complete(*args, **kwargs)
    complete._acceptance_repair_limit = 0
    return SimpleNamespace(complete=complete)


def whole(rows, **changes):
    return dict(layers=rows, style=dict(STYLE), score=dict(score(), **changes))


def retry(folder, service, subject='星河', **kept):
    retained = dict(precision=True, explicit_recovery=True, directions=dict(candidates=[
        dict(name='星河', design='金色长翎贴合陀螺中心轴的旋转。')]), **kept)
    return generate_staged(ThemeLedger(folder, subject), one_call(service), CHOICE, '测试', SETTINGS, request_id='retry',
                           only_candidate='A', retained=retained)


@pytest.mark.parametrize('given', [0, .03, -.2, 1.4, '0.5', '80%', None, 'faint'])
def test_one_wrong_opacity_does_not_kill_a_retry(tmp_path, given):
    rows = motifs()
    rows[1]['opacity'] = given
    service = Service(repair=whole(rows))
    concept = retry(tmp_path, service).concepts[0]
    assert concept.get('technical_status') != 'failed', concept.get('technical_errors')
    assert len(service.prompts) == 1
    assert concept['authored_theme']['cueHtml'].count('class="mg-part') == len(rows)


def test_a_fault_is_noted_in_the_receipt(tmp_path):
    rows = motifs()
    rows[0].update(line=40)
    rows[1].update(opacity=.03)
    retry(tmp_path, Service(repair=whole(rows)))
    child = json.loads((tmp_path/'candidates/A/v1/ledger.json').read_text('utf8'))
    note = next(n for n in child['normalization'] if n['action'] == 'numbers_into_range')
    assert 'layers[1].opacity 0.03 → 0.06' in note['value'] and 'layers[0].line 40 → 12' in note['value']


def test_first_run_uses_no_repair_for_numbers(tmp_path):
    rows = motifs()
    rows[2].update(opacity=.02, width=900, angle=700)
    service = Service(direction=dict(ideas=[dict(name='星轨', design='围绕字幕绘制轨道与光刃并交错合拢'),
                                            dict(name='密锁', design='折线组合成三段机构配合机械开合')]),
                      geometry=dict(layers=rows), lettering=dict(STYLE, size=300, tilt='-40deg'),
                      motion=dict(score(), build=1.2, textAt='30%'))
    ledger = ThemeLedger(tmp_path, '绘制星环')
    ledger.value['creative_context'] = dict(subtitle_text='测试文案')
    result = generate_staged(ledger, service, CHOICE, '测试', SETTINGS, request_id='first')
    assert result.concepts[0].get('technical_status') != 'failed'
    assert [p.split(']')[0] for p in service.prompts] == ['[phase:direction', '[phase:geometry', '[phase:lettering', '[phase:motion']


def test_hidden_layer_leaves_and_its_neighbours_keep_their_movement():
    rows = [dict(kind='prism', r=100), dict(kind='ray', r=80, opacity=0), dict(kind='path', d='M0 -90L80 60L-80 60Z')]
    parts = [dict(i=0, action='spin', at=.1), dict(i=2, action='draw', at=.4)]
    kept, moved = dn.tame_layers(rows, parts)
    assert [r['kind'] for r in kept] == ['prism', 'path']
    assert [(p['i'], p['action']) for p in moved] == [(0, 'spin'), (1, 'draw')]
    assert rows[1]['opacity'] == 0 and parts[1]['i'] == 2, 'the answer itself is not changed'


def test_starting_hidden_and_animated_in_means_shown():
    rows = [dict(kind='prism', r=100), dict(kind='ray', r=80, opacity=0)]
    kept, parts = dn.tame_layers(rows, [dict(i=0, action='spin'), dict(i=1, action='ignite')])
    assert len(kept) == len(parts) == 2 and kept[1]['opacity'] == 1


def test_the_subject_is_never_dropped_or_left_faint():
    kept, _ = dn.tame_layers([dict(kind='path', role='focus', d='M0 0L9 9L0 9Z', opacity=0), dict(kind='ray', opacity=0)])
    assert len(kept) == 2 and all(r['opacity'] == 1 for r in kept)            # nothing would be left to see
    kept, _ = dn.tame_layers([dict(kind='path', d='M0 0L9 9L0 9Z', opacity=.2), dict(kind='ray')], one_subject=True)
    assert kept[0]['opacity'] == dn.SUBJECT
    kept, _ = dn.tame_layers([dict(kind='ray', opacity=.05), dict(kind='ray', opacity=.1)])
    assert [r['opacity'] for r in kept] == [.5, 1]


@pytest.mark.parametrize('key,given,used', [('x', -900, -560), ('y', 216, 215), ('r', 1, 3), ('angle', 400, 40), ('angle', -725, -5),
                                            ('line', '2px', 2), ('line', 0, .45), ('n', 6.0, 6), ('n', 200, 24), ('sweep', 360, 359.99)])
def test_each_number_goes_to_the_nearest_allowed(key, given, used):
    assert dn.tame_layer(dict(kind='prism', **{key: given}))[key] == used


def test_dots_too_dense_or_too_wide_get_another_spacing():
    from twobyteasr.caption_design.precision_vector import draw
    for row in (dict(kind='compound', r=570, pitch=6), dict(kind='matrix', bits=['1'*48]*4, pitch=60)):
        with pytest.raises(ValueError):
            draw(row)
        draw(dn.tame_layer(row))


def test_safety_limits_stay_with_the_validator():
    from twobyteasr.caption_design.precision_vector import vector_layers
    colours = {k: '#ffffff' for k in ('light', 'metal', 'deep', 'energy', 'accent')}
    for rows in ([dict(kind='path', d='M0 0" onload="alert(1)')], [dict(kind='path', d='M0 0L100000 90')], [dict(kind='foreignObject')],
                 [dict(kind='fin', n=24)]*24, [dict(kind='prism')]*40):
        with pytest.raises(ValueError):
            vector_layers(dn.tame_layers(rows)[0], colours)


def test_no_number_whatever_it_is_reaches_the_range_check():
    """The table here and the limits in the validators must not drift apart."""
    from twobyteasr.caption_design.open_design import read_whole
    from twobyteasr.caption_design.precision_geometry import DEFAULTS
    pick = random.Random(7)
    odd = (0, -1, .001, 1e6, -1e6, 3.7, 50, '12', 'x', None, True, float('nan'), [], '9%')
    kinds = [*DEFAULTS, 'prism', 'ticks', 'arc', 'frame', 'flare', 'blade', 'fin', 'dial', 'gem', 'ray', 'branch', 'filigree', 'compound']
    keys = [*dn.LAYER, *dn.ASSEMBLY, 'angle', 'gradientAngle', 'hand', 'n']
    session = SimpleNamespace(context=dict(subject='x', text='试一试'), adjustments=[], folder=None)
    refused = []
    for _ in range(400):
        rows = [dict(kind=pick.choice(kinds), **{k: pick.choice(odd) for k in pick.sample(keys, 4)}) for _ in range(3)]
        rows.append(dict(kind='path', d='M0 -90L80 60L-80 60Z'))
        style = dict(STYLE, craft=True, **{k: pick.choice(odd) for k in pick.sample(list(dn.STYLE), 3)})
        play = dict(score(), **{k: pick.choice(odd) for k in pick.sample(list(dn.SCORE), 3)})
        play['parts'] = [dict(i=i, action='trace', **{k: pick.choice(odd) for k in dn.PART}) for i in range(4)]
        try:
            read_whole(session, dict(name='试', design='检查每个数字都能用上'), copy.deepcopy(dict(layers=rows, style=style, score=play)))
        except ValueError as exc:
            refused.append(str(exc))
    assert not [r for r in refused if '必须在' in r], refused[:3]
    assert len(refused) < 60, refused[:5]


def test_layer_numbers_counted_from_one():
    fixed = dn.tame_score(dict(parts=[dict(i=1), dict(i=2), dict(i='3')]), total=3)
    assert [p['i'] for p in fixed['parts']] == [0, 1, 2]
    assert [p['i'] for p in dn.tame_score(dict(parts=[dict(i=1), dict(i=2)]), total=3)['parts']] == [1, 2]
