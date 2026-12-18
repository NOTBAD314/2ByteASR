"""A style, a passing model score or a hue change cannot defeat a local veto."""
import pytest
from twobyteasr.caption_design import atelier_direction as direction
from twobyteasr.caption_design import focus_design as fd


def test_one_shape_can_stand_alone():
    single=direction.resolve_layers([dict(kind='path',d='M0 -125L70 48L0 89L-70 48Z')],'ornamental')
    assert len(single)==1 and single[0]['role']=='focus'
    assert not any(x in direction.drawing_brief('ornamental') for x in ['vault','scroll','crystal'])


@pytest.mark.parametrize('mode,kind',[('digital','crystal'),('digital','scroll'),('digital','filigree'),
    ('digital','branch'),('ornamental','vault'),('ornamental','chronograph')])
def test_semantic_conflicts_fail_for_initial_and_patch(mode,kind):
    main=dict(kind='visor') if mode=='digital' else dict(kind='prism',r=155,width=54)
    with pytest.raises(ValueError):
        direction.resolve_layers([main,dict(kind=kind)],mode)
    rows=direction.resolve_layers([main],mode)
    with pytest.raises(ValueError):
        direction.apply_patch(dict(layers=rows,style={},score={'parts':[]}),
             [{'target':'add','set':{'kind':kind}}],[],mode)


@pytest.mark.parametrize('flag',['clashing','tangle','blunt','duplicate','illegible'])
def test_hard_veto_overrules_reviewer(flag):
    model=dict(verdict='pass',scores={k:99 for k in direction.WEIGHTS},flags=[])
    local=dict(errors=[],motion_score=98,silhouette=dict(flags=[flag]))
    outcome=direction.rate(model,local)
    assert not outcome['accepted'] and outcome['score']<=60 and flag in outcome['blocking_reasons']


def test_layout_constraints_are_global():
    with pytest.raises(ValueError):
        direction.resolve_layers([dict(kind='path',d='M0 -120L120 30L-125 30Z',role='focus'),
                                  dict(kind='visor',role='focus')],'open')
    assert direction.resolve_layers([dict(kind='visor',rake=32,asym=.15,antenna=1)],'digital')[0]['rake']==32
    assert fd.mode_for(dict(subject='特摄片头',visual_brief={}))=='digital'


def test_history_is_shared_by_studio_and_the_concurrent_children(tmp_path):
    from types import SimpleNamespace
    from twobyteasr.caption_design.vision_review import _remember,_fingerprints
    folder=tmp_path/'theme-drafts'
    folder.mkdir()
    for task in ('once','twice'):
        root=folder/task/'creative'
        assert fd.history_folder(root)==folder
        assert fd.history_folder(root/'jobs/B',True)==folder
    assert fd.theme_key('TEST - TITLE 风格')==fd.theme_key('test title风格')
    from PIL import Image,ImageDraw
    import io
    from twobyteasr.caption_design.silhouette_check import inspect_frame
    im=Image.new('RGBA',(640,360))
    draw=ImageDraw.Draw(im)
    draw.polygon([(230,191),(320,77),(410,185),(325,130)],fill='white')
    buf=io.BytesIO()
    im.save(buf,format='PNG')
    mask=inspect_frame(buf.getvalue(),[],'crown','open')['fingerprint']
    job=SimpleNamespace(context=dict(subject='科幻风格',layers=[]))
    assert _remember(folder,job,mask)
    assert not _remember(folder,job,mask)
    assert len(_fingerprints(folder))==1


def test_display_is_picked_by_evidence_and_negation_is_respected():
    evidence={'sources':[{'excerpt':'複眼のデザイン'}]}
    assert fd.display_evidence(dict(subject='星轨',visual_brief=evidence))
    assert not fd.display_evidence(dict(subject='不要复眼',visual_brief=evidence))
    assert not fd.display_evidence(dict(subject='科幻'))


def test_ink_is_bounded_and_shapes_remain_general():
    from twobyteasr.caption_design.precision_vector import free_path
    points=fd._polar_pen({'rays':[[0,0,260,22],[62,32,162,14,48,.44]]})
    d=fd._pen(points)
    assert d.count('M')==2 and free_path(d)==d
    for data in ([],[[0,25,100,5]]*8,[[0,float('nan'),100,4]],[[0,0,190,9999]]):
        with pytest.raises(ValueError):fd._polar_pen({'rays':data})


def test_independent_score_caps_even_with_high_model_marks():
    result=dict(verdict='pass',flags=['blunt'],scores={k:98 for k in direction.WEIGHTS})
    score=direction.rate(result,dict(errors=[],motion_score=99))
    assert score['raw_score']==98 and score['score']==60 and not score['accepted']


def test_payload_aliases_and_aperture_pose():
    layers=fd._normalize([{'role':'focus','path':'M0 -152L54 20L0 47L-54 20Z'},
                          {'ray':{'r':34,'width':6},'role':'accent'}],'ornamental','结晶')
    assert layers[0]['kind']=='path' and layers[1]['kind']=='ray'
    rows=fd._normalize([{'kind':'visor','angle':-43,'bits':['1010','0101']}],'digital','A B')
    assert abs(rows[0]['angle'])<=7


def test_genre_does_not_lock_subject_or_layout():
    brush = fd.sketch_prompt('ornamental', dict(subject='水墨风格的火神，不要冰晶'))
    assert 'rays' not in brush and '冠饰' not in brush
    assert 'rays' in fd.sketch_prompt('ornamental', dict(subject='神圣冰棱'))
    assert 'visor' not in fd.sketch_prompt('digital', dict(subject='赛博电路'))
    assert 'visor' in fd.sketch_prompt('digital', dict(subject='青蓝复眼'))
    style = direction.palette(dict(layout='bridge'), 'ornamental', '夜 归')
    assert fd.finish_style(style, [], 'ornamental')['layout']=='bridge'
