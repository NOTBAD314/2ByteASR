import pytest
from twobyteasr.caption_design.precision_vector import draw, vector_layers
from twobyteasr.caption_design.web_theme import sanitize_html


def motifs():
    return [dict(kind=kind,r=100+i*5,n=6,angle=-12,ink='light',fill='metal',
                 d='M0 -90L12 -50L0 -60Z') for i,kind in
            enumerate('prism ticks arc frame flare blade path'.split())]


def test_geometry_is_finite_and_roundtrips():
    palette=dict(light='#ffffff',metal='#999999',deep='#101012',energy='#ffaa33',accent='#eeaa22')
    markup, count = vector_layers(motifs(),palette)
    assert 20 <= count <= 100 and len(markup)<12000
    assert 'href="#' in markup and 'rotate(60' in markup and ' A' in markup
    doc=markup+'<span>{{text}}</span>'
    clean=sanitize_html(doc, section='cue')
    assert sanitize_html(clean, section='cue')==clean and 'pathLength=' in clean


@pytest.mark.parametrize('row',[dict(kind='foreignObject'),dict(kind='ticks',n=9000),
    dict(kind='path',d='M0 0" onload="alert(1)'),dict(kind='path',d='M1e90 0'),
    dict(kind='path',d='M0 0L100000 90'),dict(kind='arc',r=float('nan'))])
def test_bounded_geometry(row):
    with pytest.raises(ValueError):
        draw(row)


def test_no_particle_explosion():
    with pytest.raises(ValueError):
        vector_layers(motifs()*50,{})


def test_transparent_stage_limits_and_no_external_compositing():
    from twobyteasr.caption_design.precision_paint import stage
    from twobyteasr.caption_design.web_theme import WebThemeDocument
    style=dict(light='#ffffff',metal='#adcadb',energy='#33eaff',deep='#101012',
               accent='#eeaa22',face='narrow',layout='bridge')
    data,count=stage(motifs(),style)
    data.update(name='折射')
    doc=WebThemeDocument.from_dict(data).validate()
    assert 'isolation:isolate' in doc.cue_css and 'mix-blend' not in doc.cue_css
    assert 'mg-sparks' not in doc.cue_html and 'feGaussianBlur' not in doc.cue_html
    assert stage(motifs(),dict(style,effects=['sparks']))[0]['cueHtml'].count('mg-sparks')==1
    assert 'url(' not in doc.cue_css and not doc.stage_css and not doc.stage_html
    with pytest.raises(ValueError):
        stage(motifs(),dict(style,energy='url(http://invalid)'))


def test_reflect_rotated_rib_after_rotation_and_bound_optics():
    palette=dict(light='#ffffff',energy='#44ff77')
    markup,n=vector_layers([dict(kind='fin',mirror=True,angle=47,r=225,width=16),
                            dict(kind='dial',r=105,n=24),dict(kind='gem',n=6,r=65)],palette)
    assert 'scale(-1 1) rotate(47)' in markup and n==36
    clean=sanitize_html(markup+'<span>{{text}}</span>',section='cue')
    assert sanitize_html(clean,section='cue')==clean
