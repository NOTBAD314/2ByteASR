"""Geometry must stay local, animatable and within the existing SVG budgets."""
from xml.etree import ElementTree as ET

import pytest

from twobyteasr.caption_design.precision_vector import vector_layers
from twobyteasr.caption_design.web_theme import sanitize_html
from twobyteasr.caption_design.authored_html import html_problems, html_signature

COLORS = dict(light='#F1FBFF',metal='#9FB9DB',energy='#27B3FD',deep='#071735',accent='#FFD594')
NAMES = ['scroll','vault','crystal','lattice','visor','chronograph']
BITS = ['1010010001100101','1010101010010101','1110111010010111','1010101010010101','1010101001100101']


@pytest.mark.parametrize('kind',NAMES)
def test_each_component_is_editable_deterministic_and_safe(kind):
    layers=[dict(kind=kind)]
    svg,count=vector_layers(layers,COLORS)
    assert count>0 and svg==vector_layers(layers,COLORS)[0]
    root=ET.fromstring(svg)
    item=root.find('.//g[@class="mg-part0"]')
    assert item is not None
    for name in ('shell','light','detail'):
        assert item.find(f'.//g[@class="geo-{name}"]') is not None
    assert item.find('.//path[@class="geo-trace"]').get('pathLength')=='100'
    raw=svg+'<span>{{text}}</span>'
    assert not html_problems(raw)
    cleaned=sanitize_html(raw,section='cue')
    assert html_signature(cleaned)==html_signature(raw)
    assert sanitize_html(cleaned,section='cue')==cleaned


def test_old_and_new_scrolls_are_distinct():
    legacy=vector_layers([dict(kind='filigree')],COLORS)[0]
    new=vector_layers([dict(kind='filigree',precision=True)],COLORS)[0]
    assert 'geo-light' not in legacy and 'geo-light' in new


@pytest.mark.parametrize('layers',[
    [dict(kind='lattice'),dict(kind='vault'),dict(kind='crystal'),dict(kind='scroll')],
    [dict(kind='chronograph'),dict(kind='visor',bits=BITS,brow=1),dict(kind='lattice')],
    [dict(kind='crystal',x=x,n=8) for x in (-300,0,300)],
])
def test_multiple_components_share_one_viewbox(layers):
    svg,_=vector_layers(layers,COLORS)
    root=ET.fromstring(svg)
    assert len(svg)<=13700 and len(list(root.iter()))<380
    ids=[n.get('id') for n in root.iter() if n.get('id')]
    assert len(ids)==len(set(ids))
    assert all(n.get('href')[1:] in ids for n in root.iter('use'))
    assert not html_problems(svg+'<span>{{text}}</span>')


def test_inscription_is_data_and_not_a_label_in_the_markup():
    a=vector_layers([dict(kind='visor',bits=BITS)],COLORS)[0]
    b=vector_layers([dict(kind='visor')],COLORS)[0]
    assert a!=b and '<text' not in a and 'patternUnits=' in a
    assert 'clip-path=' in a and 'url(#' in a


@pytest.mark.parametrize('row',[dict(kind='crystal',n=1000),dict(kind='lattice',r=float('nan')),
    dict(kind='visor',bits=['11','0']),dict(kind='visor',bits=['1'*64]),
    dict(kind='visor',bits=['1" onload="bad']),dict(kind='vault',n=1.7),
    dict(kind='chronograph',ink='url(https://in.invalid)'),dict(kind='scroll',width=10000)])
def test_invalid_inputs_never_expand_or_escape_svg(row):
    with pytest.raises(ValueError):
        vector_layers([row],COLORS)


def test_visor_separate_lcd_and_hinged_readout():
    plain=vector_layers([dict(kind='visor')],COLORS)[0]
    instrument=vector_layers([dict(kind='visor',brow=1,bits=BITS)],COLORS)[0]
    assert 'geo-brow' not in plain and 'geo-brow' in instrument
    assert f'stop-color="{COLORS["accent"]}"' in instrument
    assert f'stroke="{COLORS["energy"]}"' in instrument
    assert 'geo-inscription' in instrument
    packed=vector_layers([dict(kind='visor',brow=1,bits=['1'*32]*12)],COLORS)[0]
    assert len(packed)<=13700 and not html_problems(packed+'<span>{{text}}</span>')
    with pytest.raises(ValueError):
        vector_layers([dict(kind='visor',brow=1.1)],COLORS)


def test_ornamental_variants_are_reusable_not_static_icons():
    for kind,key,small,large in [('crystal','tines',2,4),('vault','falloff',.2,.75),
                                  ('scroll','curl',.8,1.1),('lattice','n',8,20),('visor','gap',9,34)]:
        def output(v):
            return vector_layers([dict(kind=kind,**{key:v})],COLORS)[0]
        assert output(small)!=output(large)
        with pytest.raises(ValueError):
            output(float('inf'))


@pytest.mark.parametrize('field,low,high,bad',[
    ('rake',0,38,51),('cut',0,1,2),('asym',-.3,.3,.5),('antenna',0,1,-1),
])
def test_visor_joint_and_panel_geometry_is_adjustable(field,low,high,bad):
    def render(v):
        return vector_layers([dict(kind='visor',bits=BITS,brow=1,**{field:v})],COLORS)[0]
    a,b=render(low),render(high)
    assert a!=b and not html_problems(b+'<span>{{text}}</span>')
    if field=='antenna':
        assert 'geo-spine' not in a and 'geo-spine' in b
    with pytest.raises(ValueError):
        render(bad)


def test_lcd_dots_are_foreground_ink_on_a_dark_field():
    visor=ET.fromstring(vector_layers([dict(kind='visor',bits=BITS)],COLORS)[0])
    lcd=visor.find('.//g[@class="geo-inscription"]')
    assert lcd is not None
    assert any(n.get('stroke')==COLORS['accent'] for n in lcd.iter())
    assert any(n.get('stroke')==COLORS['energy'] for n in visor.iter())
    assert visor.find('.//g[@class="geo-brow"]') is None
    assert not list(visor.iter('circle'))


def test_open_chronograph_preserves_negative_space():
    def render(sweep):
        return vector_layers([dict(kind='chronograph',sweep=sweep,n=40)],COLORS)[0]
    a=render(120)
    assert '<circle' not in a and ' A' in a
    assert render(235)!=a
    assert not html_problems(a+'<span>{{text}}</span>')
    with pytest.raises(ValueError):
        render(400)


@pytest.mark.parametrize('name,low,high',[
    ('taper',.25,1.35),('reach',.65,1.3),('offset',-60,60),('notch',0,1),('splay',28,68)])
def test_outer_edges_and_bearing_angles(name,low,high):
    def render(value):
        return vector_layers([dict(kind='visor',brow=.8,antenna=.94,bits=BITS,**{name:value})],COLORS)[0]
    assert render(low)!=render(high)
    with pytest.raises(ValueError):
        render(high+1)


@pytest.mark.parametrize('kind',['path','ray'])
def test_tapered_colour_ramps_are_safe_and_local(kind):
    layer=dict(kind=kind,gradient=['light','metal','energy'],gradientAngle=-65,ink='none',
               d='M0 0L36 -112L207 14Z',mirror=True)
    svg=vector_layers([layer],COLORS)[0]
    assert '<linearGradient' in svg and 'fill="url(#' in svg
    assert not html_problems(svg+'<span>{{text}}</span>')
    assert svg!=vector_layers([dict(layer,gradientAngle=42)],COLORS)[0]
    for bad in (['energy'],['metal','url(http://n.test)'],['none','accent'],['light']*8,'blue'):
        with pytest.raises(ValueError):
            vector_layers([dict(layer,gradient=bad)],COLORS)


@pytest.mark.parametrize('kind',['path','ray'])
def test_beveled_facets_opt_in_and_mirror_with_base(kind):
    layer=dict(kind=kind,d='M0 -148L42 -66L12 86L-29 12Z',mirror=True,ink='metal',fill='energy')
    before=vector_layers([layer],COLORS)[0]
    assert vector_layers([dict(layer,bevel=0)],COLORS)[0]==before
    svg=vector_layers([dict(layer,bevel=.65,gradient=['light','metal','accent'],
                            gradientAlpha=[.9,.45,.85])],COLORS)[0]
    assert 'geo-bevel' in svg and 'stop-opacity="0.45"' in svg
    assert svg.count('href="#art0"')==2 and not html_problems(svg+'<span>{{text}}</span>')
    assert 'geo-bevel' not in before
    for bad in [dict(bevel=2),dict(bevel=float('nan')),dict(gradient=['light','metal'],gradientAlpha=[1,9])]:
        with pytest.raises(ValueError):
            vector_layers([dict(layer,**bad)],COLORS)


def test_no_fake_bevel_on_open_or_curved_paths():
    for d in ('M0 0L42 20L30 0','M0 0Q10 -45 30 20Z'):
        svg=vector_layers([dict(kind='path',d=d,bevel=1)],COLORS)[0]
        assert 'geo-bevel' not in svg


def test_sloping_visor_antenna_has_solid_luminous_facets_and_a_shared_pivot():
    from re import findall
    layer=dict(kind='visor',width=195,r=102,brow=.92,hand=-35,antenna=.95,
               rake=34,cut=.95,asym=.22,offset=-28,taper=.38,reach=.82,notch=.85,splay=44)
    svg,_=vector_layers([layer],COLORS)
    root=ET.fromstring(svg)
    spine=root.find('.//g[@class="geo-spine"]')
    refs=list(spine.iter('use'))
    assert len(refs)==2
    shape=root.find('.//g[@id="'+refs[0].get('href')[1:]+'"]')
    face=shape.find('path[@fill="'+COLORS['energy']+'"]')
    assert face is not None and face.get('stroke')=='none'
    points=[(float(x),float(y)) for x,y in findall(r'(-?[0-9.]+) (-?[0-9.]+)',face.get('d'))]
    x,y=min(points,key=lambda xy:xy[1])
    assert y < -260 and 70 < x < 185
    assert min((xx**2+(yy+48)**2)**.5 for xx,yy in points) < 44
    assert root.find('.//g[@class="geo-needle"]') is not None
