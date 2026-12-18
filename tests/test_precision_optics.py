from twobyteasr.caption_design.motion_ownership import motion_schedule, motion_ownership_issues
from twobyteasr.caption_design.precision_score import compile_scene
from tests.test_precision_score import motifs, score


def sample(craft=True, **options):
    style = dict(craft=craft, layout='bridge', finish='metal', face='black', size=77, edge=1,
                 light='#F3FAFF', metal='#85BCD9', energy='#44EEFF', accent='#FEEC72',
                 deep='#101826', effects=['ray','aura','echo','sheen','sparks','core'])
    return compile_scene(dict(name='星河', design='环形轨道依次点亮。'), motifs(),
                         {**style, **options}, score())


def test_craft_protects_title_mass_and_preserves_legacy():
    doc = sample()
    assert doc.clone().validate().to_dict() == doc.to_dict()
    assert doc.appearance['fontSize'] >= 112 and doc.appearance['strokeWidth'] >= 3
    assert 'mg-craft' in doc.cue_html and '--caption-glow' in doc.cue_css
    old = sample(False)
    assert old.appearance['fontSize'] == 77 and old.appearance['strokeWidth'] == 1
    assert 'mg-craft' not in old.cue_html and '--caption-glow' not in old.cue_css


def test_craft_reading_keeps_cycling_and_resolves_in_separate_layers():
    doc = sample()
    spec = doc.motion_spec
    for ms in (540, 701, 1600, 6000, 12000):
        events = motion_schedule(spec, ms)
        assert not motion_ownership_issues(spec, doc.cue_html, ms)
        if ms <= 700:
            assert all(e['short_cue_settled'] for e in events)
            continue
        assert max(e['end_ms'] for e in events) < ms
        assert any(e['selector'] == '.mg-main .wt-w' and e['phase']=='resolve' for e in events)
        if ms >= 6000:
            for sample_ms in (1800, 3000, ms-1300):
                changes = {p for e in events if e.get('sustain') and
                           e['start_ms'] <= sample_ms < e['end_ms'] for p in e['properties']}
                assert {'--caption-sheen','--caption-glow'} <= changes


def test_optical_assemblies_trace_and_turn_inside_a_fixed_housing():
    layers = [dict(kind='chronograph'), dict(kind='visor')]
    style = dict(craft=True, layout='bridge', finish='metal', face='slant', size=78,
                 light='#F3FAFF', metal='#85BCD9', energy='#44EEFF', accent='#FEEC72',
                 deep='#101826', effects=['aura','sheen'])
    parts = [dict(i=0, action='spin', turn=-180), dict(i=1, action='draw')]
    doc = compile_scene(dict(name='远星', design='刻盘反向回旋。'), layers, style,
                        dict(entry='rise',exit='cut',parts=parts))
    assert doc.appearance['fontSize'] >= 132
    assert 'stroke-dasharray:100 100' in doc.cue_css
    tracks = doc.motion_spec['tracks']
    turns = {t['selector']: t['to']['rotation'] for t in tracks
             if 'rotation' in t['to'] and t['phase']=='breathe'}
    assert turns['.mg-part0 .geo-detail'] == -180
    assert turns['.mg-part0 .geo-light'] > 0
    assert '.mg-part1' not in turns
    assert any(t['selector']=='.mg-part1 .geo-detail' and '--caption-sheen' in t['to']
               for t in tracks)
    assert not motion_ownership_issues(doc.motion_spec, doc.cue_html, 6000)


def test_crystal_edge_stays_attached_and_exit_does_not_reset_rotation():
    doc = compile_scene(dict(name='银辉', design='切面高光跟随晶体。'), [dict(kind='crystal')],
        dict(craft=True, layout='crown', face='serif', finish='silk', light='#F3FAFF',
             metal='#85BCD9', energy='#44EEFF', accent='#FEEC72', deep='#101826'),
        dict(entry='rise',exit='cut',parts=[dict(i=0, action='spin', turn=-225)]))
    rotations = {(t['selector'],t['phase']): t['to']['rotation'] for t in doc.motion_spec['tracks']
                 if 'rotation' in t['to'] and t['selector'].startswith('.mg-part')}
    assert rotations == {('.mg-part0','build'):0, ('.mg-part0','breathe'):-225,
                         ('.mg-part0 .geo-trace','breathe'):405}
