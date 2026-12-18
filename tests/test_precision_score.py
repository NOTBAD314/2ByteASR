from tests.test_precision_vector import motifs
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.motion_ownership import motion_schedule


def score():
    return dict(build=1370,resolve=740,entry='slice',exit='scatter',drift=14,
                parts=[dict(i=i,at=i*.07,action='spin' if i==1 else 'scale',
                            turn=-720 if i==1 else 0) for i in range(7)])


def scene(layout='bridge'):
    style=dict(light='#ffffff',metal='#adcadb',energy='#33eaff',deep='#101012',
               accent='#eeaa22',face='slant',layout=layout)
    return compile_scene(dict(name='晨曦',design='晨曦光线在字心迸发，外环转动。'),motifs(),style,score())


def test_precision_can_reach_clear_and_annotate_real_text():
    doc=scene()
    assert doc.validate().to_dict()==doc.clone().to_dict()
    assert '{{translation}}' in doc.cue_html and 'mg-bridge' in doc.cue_html
    spec=doc.motion_spec
    assert spec['version']==3
    assert any(t['to'].get('rotation')==-720 for t in spec['tracks'])
    assert len(spec['tracks'])<=128 and sum(t['phase']=='breathe' for t in spec['tracks'])<=24
    for duration in (701,1500,3000,6000):
        phases=motion_schedule(spec,duration)
        assert max(t['end_ms'] for t in phases)<duration
        assert any(t['selector']=='.mg-type' and t['phase']=='resolve' for t in phases)
