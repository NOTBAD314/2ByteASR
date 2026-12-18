from twobyteasr.caption_design.motion_ownership import motion_ownership_issues
from twobyteasr.caption_design.precision_score import compile_scene


def draft(layout='crown', *, bottom=102, craft=True, focus=True, visor=False):
    rows = [dict(kind='path',role='focus',ink='metal',line=4,
                 d=f'M-270 -56 Q-75 -17 0 {bottom} Q75 -17 270 -56'),
            dict(kind='ray',role='accent',n=8,r=96,width=2,inner=28,fill='light'),
            dict(kind='prism',role='echo',r=70,width=10,inner=1,y=42,fill='metal')]
    if layout=='bridge' or visor:
        rows=[dict(kind='chronograph',r=216,width=216),
              dict(kind='visor',role='focus',width=222,r=128,brow=.9,antenna=1,bits=['101101','010010'])]
    style = dict(craft=craft, focus=focus, layout=layout, finish='metal',
                 face='slant' if layout=='bridge' or visor else 'serif', size=116,
                 light='#F3FAFF', metal='#85BCD9', energy='#44EEFF', accent='#FEEC72',
                 deep='#101826', effects=['aura','core'])
    score = dict(entry='slice',exit='cut',
                 parts=[dict(i=i,action='trace') for i in range(len(rows))])
    return compile_scene(dict(name='风', design='风从字顶穿过。'),rows,style,score)


def test_focus_docking_depends_on_ink_and_is_explicit():
    doc = draft()
    assert doc.cue_css != draft(bottom=62).cue_css
    assert 'mg-aura' not in doc.cue_html and 'mg-core' not in doc.cue_html
    assert 'mg-glint' in doc.cue_html and 'mg-trail' not in doc.cue_html
    assert doc.appearance['fontFamily']=='Source Han Serif SC'
    assert draft(craft=False).to_dict()==draft(craft=False,focus=False).to_dict()
    assert 'mg-aura' in draft(focus=False).cue_html


def test_focus_hero_and_accent_are_independent_and_stay_readable():
    doc=draft()
    tracks=doc.motion_spec['tracks']
    moving={t['selector']:t['to'] for t in tracks if t['phase']=='breathe'}
    assert '--caption-sheen' in moving['.mg-part0']
    assert 'rotation' in moving['.mg-part1']
    assert 'y' in moving['.mg-part2']
    assert '.mg-type' not in moving and '.mg-hub' not in moving
    for duration in (580,701,1600,6000):
        assert not motion_ownership_issues(doc.motion_spec,doc.cue_html,duration)


def test_bridge_groups_the_impact_preserving_the_word_boxes():
    doc=draft('bridge')
    assert 'mg-echo' in doc.cue_html and doc.appearance['strokeWidth']>=5
    tracks=doc.motion_spec['tracks']
    enter=[t for t in tracks if t['phase']=='build' and '.wt-w' in t['selector']]
    assert len(enter)==2 and all(t['stagger']['groupSize']>=2 for t in enter)
    assert not any(t['selector'] in ('.mg-trail','.mg-echo') and t['phase']=='resolve' for t in tracks)
    moving={t['selector']:t['to'] for t in tracks if t['phase']=='breathe'}
    assert 'rotation' not in moving['.mg-part0 .geo-detail']
    assert 'rotation' in moving['.mg-part1 .geo-needle']
    assert 'scaleY' in moving['.mg-part1 .geo-spine']
    assert '.mg-part1 .geo-shell' not in moving
    assert not motion_ownership_issues(doc.motion_spec,doc.cue_html,6000)


def test_single_word_display_retains_its_material_and_impact():
    doc=draft('crown',visor=True)
    assert 'mg-crown' in doc.cue_html and 'mg-echo' in doc.cue_html
    assert doc.appearance['strokeWidth']>=5
    assert 'linear-gradient(154deg' in doc.cue_css
