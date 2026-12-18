import pytest

from twobyteasr.caption_design.theme_motion import validate_motion_spec
from twobyteasr.caption_design.motion_ownership import phase_windows
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.atelier_direction import build_score, palette


def air():
    return dict(mode='dust', seed=14, count=96, wind=.5, color='#a1b2ff', accent='#cdefab')


def spec():
    return dict(version=4,runtime='gsap',atmosphere=air(),buildMs=1350,resolveMs=780,
                tracks=[dict(selector='.hero',phase='build',**{'from':dict(opacity=0),'to':dict(opacity=1)})])


def test_explicit_ambient_veto_wins():
    from twobyteasr.caption_design.atmosphere import environment
    selected=environment(dict(subject="冰系但不要雪"),[],dict(light='#111111',accent='#232232',energy='#ffffff'),
                         dict(atmosphere='snow'),96)
    assert selected['mode']=='dust'


def test_motion_v4_bounds_and_clock():
    assert validate_motion_spec(spec())['atmosphere']==air()
    assert phase_windows(spec(),1500)[2]['breathe']==(300000,1325000)
    assert phase_windows(spec(),3000)[2]['breathe']==(810000,2460000)
    assert phase_windows(spec(),6000)[2]['breathe']==(1350000,5220000)
    assert phase_windows(spec(),600)[0]
    with pytest.raises(ValueError):
        validate_motion_spec(dict(spec(),version=3))
    for change in (dict(wind=float('nan')),dict(count=241),dict(count=True),
                   dict(mode='svg'),dict(seed=-4),dict(url='x'),dict(color='red')):
        with pytest.raises(ValueError):
            validate_motion_spec(dict(spec(),atmosphere=dict(air(),**change)))


def test_locked_material_and_stage():
    layers=[dict(kind='path',role='focus',bevel=.97,mirror=True,
             d='M0 31L-21 -26L0 -132L21 -26ZM80 54L90 1L176 -90L125 8Z')]
    style=palette(dict(face='serif',finish='silk'),'ornamental','月影')
    look=dict(style,lighting='pulse',atmosphere=air(),stress=1,shortTitle=True)
    scene=compile_scene(dict(name='月影',design='夜空中的轮廓'),layers,look,build_score(layers,{}))
    assert scene.motion_spec['version']==4
    assert 'geo-inlay' in scene.cue_html
    assert scene.cue_html.count('geo-cut')==2
    assert len(scene.motion_spec['tracks'])<=128
    assert 'mg-sparks' not in scene.cue_html


@pytest.mark.parametrize("electronic",[False,True])
def test_four_beats_with_one_clock(electronic):
    from twobyteasr.caption_design.motion_ownership import motion_ownership_issues
    layers = [dict(kind="visor",role="focus",r=99,width=214,brow=.85,antenna=.9,bits=["1101","0011"])] if electronic else [
        dict(kind="path",role="focus",bevel=.94,d="M0 -160L45 30L0 90L-45 30Z")]
    look = dict(palette({}, "digital" if electronic else "ornamental", "A B"),
                lighting="pulse",atmosphere=dict(air(),mode='signal'),stress=1,shortTitle=True)
    spec = build_score(layers, dict(launch="project", ignition=.46))
    doc = compile_scene(dict(name="测试",design="扩散的流光"),layers,look,spec)
    tracks = doc.motion_spec["tracks"]
    opening = next(t for t in tracks if t["selector"]==".mg-call" and t["phase"]=="build")
    face = next(t for t in tracks if t["selector"]==".mg-main .wt-w" and t["phase"]=="build")
    assert opening["start"] < face["start"] and .35 <= face["start"] <= .52
    crossing = ".geo-inscription" if electronic else ".geo-cut"
    assert any(t["phase"]=="build" and crossing in t["selector"] for t in tracks)
    assert any(t["phase"]=="resolve" and crossing in t["selector"] for t in tracks)
    for n in (530,1500,3000,6000):
        assert not motion_ownership_issues(doc.motion_spec,doc.cue_html,n)


def test_full_mirrored_prism_is_split_within_the_existing_use_budget():
    from twobyteasr.caption_design.focus_design import _normalize
    layers = _normalize([dict(kind='path', role='focus', mirror=True,
                        rays=[[0,0,255,16],[42,23,141,18],[88,52,163,17],[136,66,98,10]])],
                        'ornamental','回声')
    look = dict(palette({},'ornamental','回声'),lighting='pulse',atmosphere=air())
    doc = compile_scene(dict(name='折面',design='四段'),layers,look,build_score(layers,{}))
    assert doc.cue_html.count('class="geo-cut"')==4
    assert doc.cue_html.count('<use ')==8


def test_equivalent_cut_verbs_are_normalized_but_unknown_motion_stays_invalid():
    layers=[dict(kind='ray', r=85)]
    score=build_score(layers, dict(launch='slash', entry='slash', exit='cut'))
    assert score['entry']=='slice' and score['launch']=='slash'
    with pytest.raises(ValueError):
        compile_scene(dict(name='test',design='test'),layers,palette({},'open','ABC'),
                      build_score(layers, dict(entry='arbitrary')))
