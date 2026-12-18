import pytest

from twobyteasr.caption_design.precision_vector import vector_layers
from twobyteasr.caption_design.precision_score import compile_scene
from twobyteasr.caption_design.web_theme import sanitize_html

INK=dict(light='#FBFCFF',metal='#98B7CB',energy='#5DDAFF',accent='#EEC676',deep='#162642')
LAYERS=[dict(kind='filigree',r=165,width=94,ink='accent',mirror=True,angle=42),
        dict(kind='branch',r=180,width=48,n=5,ink='metal'),
        dict(kind='ray',r=162,inner=50,width=5,fill='light',n=3),
        dict(kind='compound',r=72,pitch=14,clip='M-66 -60Q80 -60 65 35L0 60Z',ink='energy'),
        dict(kind='matrix',bits=['10101','01110','00100'],pitch=13,ink='light',y=105)]


def test_packaged_contract_and_semantic_admission():
    from twobyteasr.caption_design.precision_language import GEOMETRY,LETTERING,MOTION,art_skill,validate_layers
    assert all(k in GEOMETRY for k in ('filigree','branch','ray','compound','matrix','clip'))
    assert 'finish' in LETTERING and 'trace' in MOTION
    assert '轮廓' in art_skill() and '---' not in art_skill()
    validate_layers(LAYERS[:2])
    validate_layers([dict(kind='matrix',bits=['10001','11011','10101','10001','10001'],pitch=22,ink='metal')])
    for bad in ([dict(kind='ticks',n=64,ink='none')], [dict(kind='path',d='M0 0Z')],
                [dict(kind='path',d='M0 0 L1 1')], [dict(kind='arc',r=140,n=1)]):
        with pytest.raises(ValueError):
            validate_layers(bad)


def test_drawing_is_local_bounded_and_sanitizer_stable():
    vector,_=vector_layers(LAYERS,INK)
    assert 'clip-path="url(#' in vector and '<clipPath' in vector
    first=sanitize_html(vector+'<span>{{text}}</span>',section='cue')
    assert sanitize_html(first,section='cue')==first
    assert len(first)<13700
    for bad in [dict(kind='matrix',bits=['abc']),dict(kind='matrix',bits=['10','1']),
                dict(kind='matrix',bits=['0']),dict(kind='matrix',bits=['1'*90]),
                dict(kind='compound',clip='M0 0L9 9'),dict(kind='branch',clip='url(#bad)')]:
        with pytest.raises(ValueError):
            vector_layers([bad],INK)


@pytest.mark.parametrize('finish',['ink','silk','metal','dots'])
def test_fresh_artwork_does_not_force_laser_flare_or_ring(finish):
    style=dict(INK,layout='crown',face='serif',finish=finish,effects=[])
    score=dict(entry='rise',exit='lift',parts=[
        dict(i=0,action='trace'),dict(i=1,action='ignite'),dict(i=2,action='float')])
    doc=compile_scene(dict(name='试绘',design='曲线引出分枝'),LAYERS,style,score)
    assert doc.validate().to_dict()==doc.clone().to_dict()
    assert all(k not in doc.cue_html for k in ('mg-core','mg-ray','mg-sparks','mg-glint','mg-echo','mg-trail'))
    assert ('radial-gradient' in doc.cue_css)==(finish=='dots')
    for t in doc.motion_spec['tracks']:
        assert t['selector'].split()[0][1:] in doc.cue_html
    assert any('strokeDashoffset' in t['from'] for t in doc.motion_spec['tracks'])


def test_clipping_and_invisible_repeated_paths_are_not_a_subject():
    from twobyteasr.caption_design.precision_language import validate_layers
    for row in [dict(kind='path',d='M100 0 L100 0 L100 0Z'),
                dict(kind='path',d='M100 0 L100.01 0 L100 0.01Z',n=8),
                dict(kind='matrix',bits=['000000111'],pitch=5),
                dict(kind='compound',r=85,pitch=13,clip='M180 180L205 210L240 179Z'),
                dict(kind='flare',n=1),dict(kind='frame',ink='none',fill='none')]:
        with pytest.raises(ValueError):
            validate_layers([row])


def test_optional_effects_are_absent_from_style_and_motion_by_default():
    style=dict(INK,layout='crown',face='serif')
    doc=compile_scene(dict(name='花丝',design='勾勒丝线与点亮花枝'),LAYERS[:2],style,
                      dict(entry='rise',exit='lift',parts=[dict(i=0,action='trace'),dict(i=1,action='ignite')]))
    for class_name in ('mg-aura','mg-glint','mg-ray','mg-core','mg-sparks','mg-trail','mg-echo'):
        assert class_name not in doc.cue_css
        assert class_name not in doc.cue_html
        assert not any(class_name in track['selector'] for track in doc.motion_spec['tracks'])
    assert 'mg-crown' in doc.cue_css


def mirrored():
    layers=[dict(kind='compound',r=158,pitch=15,ink='energy',mirror=True,
                 clip='M15 5Q80 -90 150 -86Q139 55 45 54Z')]
    return compile_scene(dict(name='镜像检验',design='两片偏心裁切的蜂巢'),layers,
                         dict(INK,layout='crown',face='serif',finish='silk'),
                         dict(entry='rise',exit='lift',parts=[dict(i=0,action='ignite')]))


def test_asymmetric_clip_is_repeated_with_each_mirror_and_applies(tmp_path,monkeypatch):
    from twobyteasr.caption_design.authored_html import html_signature
    from tests.test_studio_style_controller import _page,_finish
    from twobyteasr.projects.studio_project import save_project,load_project
    doc=mirrored()
    assert doc.cue_html.count('clip-path=')==2
    assert '<clippath ' in doc.cue_html.lower()
    assert html_signature(doc.cue_html)==html_signature(sanitize_html(doc.cue_html,section='cue'))
    app,page=_page(tmp_path,monkeypatch)
    try:
        assert page._apply_web_theme('a',doc.to_dict())
        assert html_signature(page._pending_web_theme.theme['cueHtml'])==html_signature(doc.cue_html)
        saved=tmp_path/'mirror.2byteproj'
        save_project(page.project,saved)
        restored=load_project(saved)
        recipe=restored.style_recipes[restored.cues[0].style_id]
        from twobyteasr.caption_style.style_recipe import StyleRecipe
        assert html_signature(StyleRecipe.from_dict(recipe).web_theme['cueHtml'])==html_signature(doc.cue_html)
    finally:
        _finish(page)


def test_twenty_four_paths_keep_instance_html_and_hold_track_limits():
    from twobyteasr.caption_design.precision_language import validate_layers
    layers=[dict(kind='path',d=f'M0 0L{i+35} -142L{i+15} -163Z',angle=i*15) for i in range(24)]
    style=dict(INK,layout='crown',face='serif',finish='silk',effects=[])
    score=dict(entry='rise',exit='lift',parts=[dict(i=i,action='ignite') for i in range(24)])
    doc=compile_scene(dict(name='边界',design='沿边缘渐次亮起'),layers,style,score)
    assert len(doc.motion_spec['tracks'])<=128
    assert sum(t['phase']=='breathe' for t in doc.motion_spec['tracks'])==24
    with pytest.raises(ValueError):
        validate_layers(layers+[dict(kind='compound',r=80,pitch=11)])
    with pytest.raises(ValueError):
        validate_layers([dict(row,n=5) for row in layers])
    with pytest.raises(ValueError):
        validate_layers([dict(row,d='M0 0'+'L123.12345 -221.12345'*22,clip='M0 0'+'L123.12345 -221.12345'*16+'Z') for row in layers])
    with pytest.raises(ValueError):
        compile_scene(dict(name='超限',design='一个超额呼吸轨道'),layers,dict(style,effects=['core']),score)


def test_32_free_paths_with_ordered_unindexed_directions_keep_guardrails():
    from twobyteasr.caption_design.precision_language import validate_layers
    layers=[dict(kind='path',d=f'M0 0L{i+35} -142L{i+15} -163Z',angle=i*10) for i in range(32)]
    style=dict(INK,layout='bridge',face='serif',finish='silk',effects=['echo','aura','sheen'])
    score=dict(entry='rise',exit='lift',parts=[dict(kind='outline',action='trace'),dict(kind='body',action='ignite')])
    doc=compile_scene(dict(name='轮廓',design='先后亮起'),layers,style,score)
    assert len(doc.motion_spec['tracks'])<=128
    assert any(t['selector']=='.mg-part0' and t['phase']=='build' and 'strokeDashoffset' in t['from']
               for t in doc.motion_spec['tracks'])
    assert len(doc.cue_html)<=16384
    assert '按顺序' in doc.notes
    with pytest.raises(ValueError):
        validate_layers(layers+[layers[-1]])
    for bad in ([dict(kind='a',action='draw'),dict(i=0,action='draw')],[dict(action='draw')]):
        with pytest.raises(ValueError):
            compile_scene(dict(name='轮廓',design='先后亮起'),layers,style,dict(score,parts=bad))
