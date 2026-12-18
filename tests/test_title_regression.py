from pathlib import Path
import hashlib
import json
import pytest
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.silhouette_check import inspect_frame

DATA = Path(__file__).parent/'fixtures/title_regression'


@pytest.mark.parametrize('key', ['aurorafix','relay','grain','opera'])
def test_approved_drawing_type_and_score_stay_locked(key):
    obj=json.loads((DATA/(key+'.json')).read_bytes())
    scene=compile_scene(dict(name='reference',design='reference'),**obj['editable']).to_dict()
    for field,expected in obj['sha'].items():
        assert hashlib.sha256(json.dumps(scene[field],ensure_ascii=False,sort_keys=True).encode()).hexdigest()==expected,field


def test_reject_flat_sawtooth_even_with_a_gradient_and_two_accents():
    obj=json.loads((DATA/'blindfix.json').read_bytes())
    png=(DATA/'rejected.png').read_bytes()
    report=inspect_frame(png,obj['editable']['layers'],'crown','ornamental')
    assert 'flat_panel' in report['flags']


@pytest.mark.parametrize("medium,kind", [("ink","edge"),("voxel","cube"),("pixel","flask"),
                                        ("pop","tube"),("tide","chapeau")])
def test_untrusted_design_data_compiles_to_bounded_editable_motion(medium,kind):
    from twobyteasr.caption_design.art_medium import drawing, materials, timing
    layer=drawing(dict(kind=kind, tilt='-4deg',density=999, seed=-190), medium)
    style=materials(dict(colors=['#a7f','#123456','#c26'],face='url(unsafe)',stress=0),
                    medium,'试映片',96,layer)
    spec=timing(dict(tempo='fast',build='900ms',exit='slash'),layer)
    doc=compile_scene(dict(name="样片", design="主体分层进入"), [layer],style,spec)
    # Dedicated impact chips and industrial counters replace ambient particles.
    if medium in ('pop','voxel'):
        assert doc.motion_spec['atmosphere']['mode']=='off'
        assert doc.motion_spec['atmosphere']['count']==0
        part='.ax-chip0' if medium=='voxel' else '.ax-counter'
        assert any(t['selector']==part for t in doc.motion_spec['tracks'])
    else:
        assert doc.motion_spec['atmosphere']['mode']==medium
    assert doc.motion_spec['version']==4 and len(doc.motion_spec['tracks'])<=128
    assert "unsafe" not in doc.cue_css and 'mg-main' in doc.cue_html
    if medium in ('pixel','voxel'):
        assert 'crispEdges' in doc.cue_css and 'gradient(' not in doc.cue_css
    if medium=='ink':
        assert 'geo-inlay' not in doc.cue_html and '<path' in doc.cue_html


def test_medium_is_a_general_decision_not_an_ip_table():
    from twobyteasr.caption_design.art_medium import select_medium
    assert select_medium(dict(subject='钢笔插画'),{}) is None
    assert select_medium(dict(subject='不要像素，水墨山水'),{})=='ink'
    assert select_medium(dict(subject='玻璃仪器',visual_brief={'notes':'像素画'}),dict(medium='pixel'))=='pixel'
    assert select_medium(dict(subject='银色时计',visual_brief={'notes':'机械腕表'}),{}) is None
