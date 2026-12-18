import copy
import pytest
from twobyteasr.caption_design.atelier_direction import resolve_layers, apply_patch, rate, palette, build_score


def layout():
    return resolve_layers([{'kind':'prism','width':82,'r':142},{'kind':'arc','r':195,'sweep':55},
                           {'kind':'ray','r':76}], 'ornamental')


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


def test_anchor_and_hybrid():
    m=resolve_layers([{'kind':'visor','width':22},{'kind':'chronograph','r':12}],'digital')
    assert m[0]['kind']=='chronograph' and m[0]['r']==70 and m[0]['sweep']<=150
    assert m[1]['kind']=='visor' and m[1]['width']>=150
    assert len({r['id'] for r in m})==2
    assert not any(l['kind']=='vault' for l in layout())
    with pytest.raises(ValueError):resolve_layers([{'kind':'chronograph'},{'kind':'crystal'}],'ornamental')
    assert resolve_layers([{'kind':'path','d':'M0 -121L100 90L-73 75Z'},{'kind':'filigree'}],'mixed')


def test_calibrated_floors():
    r=dict(verdict='pass',issues=[],scores=dict(subject=94,finish=92,balance=85,light=87,motion=88),
           flags=[],locks=[],changes=[],evidence=['主体从晶脊展开','小枝中部有亮暗变化'])
    probe=dict(metrics={},errors=[],motion_score=87)
    assert rate(r,probe)['accepted']
    assert not rate(dict(r,flags=['cartoon']),probe)['accepted']
    assert not rate(r,dict(probe,motion_score=57))['accepted']
    assert not rate(r,dict(probe,errors=['主体面积不足']))['accepted']
    assert not rate(dict(r,scores=dict(r['scores'],finish=40)),probe)['accepted']
    assert not rate(dict(r,scores=dict(r['scores'],motion=79)),probe)['accepted']


def test_thin_ornament_and_provider_dimensions_can_be_recovered():
    rows=resolve_layers([dict(kind='prism',radius=144,width=38),
        dict(kind='ray',width=8,height=218,inner=116,angle=82)],'ornamental')
    assert rows[0]['r']==144 and rows[1]['r']==218
    with pytest.raises(ValueError):
        resolve_layers([dict(kind='scroll'),dict(kind='vault'),dict(kind='crystal')],'ornamental')


def test_named_line_is_an_ink_not_a_css_width():
    rows=resolve_layers([dict(kind='chronograph',line='metal'),dict(kind='visor',ink='deep',line='energy')],'digital')
    assert rows[0]['ink']=='metal' and isinstance(rows[0]['line'],(float,int))
    with pytest.raises(ValueError):resolve_layers([dict(kind='chronograph',line='url()'),dict(kind='visor')],'digital')


def test_server_feedback_keeps_locked_targets_even_in_mixed_reply():
    from twobyteasr.caption_design.atelier_direction import merge_edits
    rows=layout()
    state=dict(layers=rows,score=build_score(rows,{}),style=palette({},'ornamental','示例'))
    original=copy.deepcopy(state)
    ops=[dict(target='L1',set={'opacity':.8}),dict(target='L2',set={'opacity':.85})]
    new,receipt=merge_edits(state,ops,['L1','timing'],'ornamental')
    assert state==original and new['layers'][0]==rows[0] and new['layers'][1]['opacity']==.85
    assert [r['target'] for r in receipt['ignored']]==['L1']
    assert 'L1' in receipt['preserved']
    with pytest.raises(ValueError):merge_edits(state,ops,['L1','L2'],'ornamental')
