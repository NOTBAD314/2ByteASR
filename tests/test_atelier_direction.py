import copy
import pytest
from tests.old_drafts import build_score, palette, resolve_layers
from twobyteasr.caption_design.atelier_direction import apply_patch, merge_edits, rate


def layout():
    return resolve_layers([{'kind':'prism','width':82,'r':142},{'kind':'arc','r':195,'sweep':55},
                           {'kind':'ray','r':76}])


def test_identity_and_local_patch():
    rows=layout()
    style=palette(dict(face='serif',layout='crown',accent='#FFFFAA'),'ornamental','冬夜')
    state=dict(layers=rows,style=style,score=build_score(rows,{}))
    original=copy.deepcopy(state)
    changes=[dict(target=rows[0]['id'],set={'width':94}),dict(target='lettering',set={'spacing':9})]
    new=apply_patch(state,changes,[rows[1]['id']],'ornamental')
    assert original==state and new['layers'][0]['width']==94
    assert new['layers'][1:]==rows[1:] and new['score']==state['score']
    assert new['style']['spacing']==9
    for bad in [[dict(target=rows[1]['id'],set={'angle':7})],
                [dict(target='unknown',set={'x':1})],
                [dict(target=rows[0]['id'],set={'kind':'visor'})],
                [dict(target='lettering',set={'layout':'bridge'})]]:
        with pytest.raises(ValueError):apply_patch(state,bad,[rows[1]['id']],'ornamental')


def test_any_two_kinds_of_shape_may_meet():
    """Until 2026-12-31 a work was either "digital" or "ornamental" and each forbade the other's shapes."""
    rows=resolve_layers([{'kind':'chronograph'},{'kind':'crystal'},{'kind':'branch'},{'kind':'visor'},{'kind':'filigree'}])
    assert [r['kind'] for r in rows]==['chronograph','crystal','branch','visor','filigree']
    state=dict(layers=rows[:1],style=palette({},'digital','夜城'),score=build_score(rows[:1],{}))
    added=apply_patch(state,[dict(target='add',set=dict(kind='branch'))],[],'digital')
    assert [r['kind'] for r in added['layers']]==['chronograph','branch']


def report(**changes):
    return dict(dict(verdict='pass',issues=[],scores=dict(subject=94,finish=92,balance=85,light=87,motion=88),
                     flags=[],locks=[],changes=[],evidence=['主体从晶脊展开','小枝中部有亮暗变化']),**changes)


def test_only_a_broken_picture_is_sent_back():
    probe=dict(metrics={},errors=[],motion_score=87)
    assert rate(report(),probe)['accepted']
    for flag in ('blank','unreadable','overlap','missing_text','broken'):
        outcome=rate(report(flags=[flag]),probe)
        assert not outcome['accepted'] and outcome['blocking_reasons']==[flag]
    assert not rate(report(),dict(probe,errors=['停留时看不到图形。']))['accepted']


@pytest.mark.parametrize('opinion',[
    dict(verdict='revise'), dict(flags=['cartoon']), dict(flags=['clashing','flat_panel']), dict(scores=dict(subject=20,finish=30,balance=40,light=10,motion=5))])
def test_taste_and_low_marks_are_advice(opinion):
    outcome=rate(report(**opinion),dict(metrics={},errors=[],motion_score=12,silhouette=dict(flags=[],notes=['和之前的一稿轮廓很接近。'])))
    assert outcome['accepted'] and not outcome['flags']


def test_named_line_is_an_ink_not_a_css_width():
    rows=resolve_layers([dict(kind='chronograph',line='metal'),dict(kind='visor',ink='deep',line='energy')])
    assert rows[0]['ink']=='metal' and isinstance(rows[0]['line'],(float,int))
    with pytest.raises(ValueError):resolve_layers([dict(kind='chronograph',line='url()'),dict(kind='visor')])


def test_server_feedback_keeps_locked_targets_even_in_mixed_reply():
    rows=layout()
    state=dict(layers=rows,score=build_score(rows,{}),style=palette({},'ornamental','示例'))
    original=copy.deepcopy(state)
    ops=[dict(target='L1',set={'opacity':.8}),dict(target='L2',set={'opacity':.85})]
    new,receipt=merge_edits(state,ops,['L1','timing'],'ornamental')
    assert state==original and new['layers'][0]==rows[0] and new['layers'][1]['opacity']==.85
    assert [r['target'] for r in receipt['ignored']]==['L1']
    assert 'L1' in receipt['preserved']
    with pytest.raises(ValueError):merge_edits(state,ops,['L1','L2'],'ornamental')
