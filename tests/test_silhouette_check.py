"""Calibrated geometric counterexamples use no model or external files."""
from io import BytesIO
import json
from PIL import Image, ImageDraw

from twobyteasr.caption_design.silhouette_check import inspect_frame


def art(shape='point',color='white',x=0,haze=False,letters=True):
    im=Image.new('RGBA',(640,360))
    d=ImageDraw.Draw(im)
    if haze:
        d.ellipse((84,65,560,305),fill=(50,200,140,55))
    if shape=='point':
        d.polygon([(320+x,157),(336+x,226),(375+x,217),(346+x,258),(320+x,294),
                   (294+x,258),(265+x,217),(304+x,226)],fill=color)
        d.line((320+x,200,320+x,276),fill='black',width=4)
    if shape=='circle':
        d.ellipse((268,201,372,305),fill=color)
    if shape=='wing':
        for a,b in [(264,303),(337,376)]:
            d.ellipse((a,211,b,270),fill=color)
            d.ellipse((a,256,b,300),fill=color)
    if shape=='arch':
        d.polygon([(180,220),(269,186),(320,105),(371,186),(460,220),(320,185)],fill=color)
    if letters:
        for i in (118,145,172,433,460,487):
            d.rectangle((i,250,i+20,276),fill='#fcf5ea',outline='black',width=3)
    buf=BytesIO()
    im.save(buf,format='PNG')
    return buf.getvalue()


def check(shape='point',layers=(),**options):
    return inspect_frame(art(shape,**options),list(layers),'bridge','digital')


def test_cleaned_colours_noise_and_shifts_never_buy_novelty():
    good=check()
    assert not good['flags']
    value=json.loads(json.dumps(good,allow_nan=False))
    other=inspect_frame(art(color='#FF2048',x=4,haze=True),[],'bridge','digital',peers=[value['fingerprint']])
    assert 'duplicate' in other['flags']
    different=inspect_frame(art('arch'),[],'crown','ornamental',peers=[value['fingerprint']])
    assert not different['flags']


def test_round_clock_and_butterfly_are_not_sharp_hardware():
    assert 'blunt' in check('circle')['flags']
    assert 'blunt' in check('wing')['flags']
    assert 'illegible' in check('none',haze=True)['flags']
    assert 'illegible' in check(letters=False)['flags']
    assert 'illegible' in inspect_frame(b'broken',[],'bridge','digital')['flags']


def test_motifs_are_read_as_roles_and_not_by_filename_or_palette():
    for kind in ('scroll','filigree','crystal','branch','vault'):
        assert 'clashing' in check(layers=[dict(kind=kind)])['flags']
    for kind in ('visor','chronograph','ticks'):
        assert 'clashing' in inspect_frame(art('arch'),[dict(kind=kind)],'crown','ornamental')['flags']
    for rows in ([dict(kind='vault',n=7)], [dict(kind='crystal'),dict(kind='crystal')]):
        assert 'tangle' in inspect_frame(art('arch'),rows,'crown','ornamental')['flags']
    assert not inspect_frame(art('arch'),[dict(kind='vault',n=3)],'crown','ornamental')['flags']
    assert not inspect_frame(art('circle'),[],'bridge','other')['flags']


def test_overlaid_structures_not_spaced_accents():
    rows = [dict(kind='path',d='M0 0 L30 40Z',x=0,y=0) for i in range(3)]
    assert 'tangle' in check(layers=rows)['flags']
    assert not check(layers=[dict(r,x=i*130) for i,r in enumerate(rows)])['flags']


def test_spiked_instrument_is_not_a_smooth_disc_even_with_round_backing():
    picture=Image.open(BytesIO(art('circle')))
    d=ImageDraw.Draw(picture)
    d.polygon([(287,218),(270,182),(301,214)],fill='white')
    d.polygon([(353,218),(370,182),(339,214)],fill='white')
    buf=BytesIO()
    picture.save(buf,format='PNG')
    result=inspect_frame(buf.getvalue(),[dict(kind='chronograph'),dict(kind='fin')],'bridge','digital')
    assert not result['flags']


def test_invalid_or_empty_peer_does_not_poison_a_distinct_frame():
    refs=[{},'obsolete',dict(version=1,cells='z'*768,aspect=1)]
    result=inspect_frame(art(),[],'bridge','digital',peers=refs)
    assert not result['flags'] and result['metrics']['nearest']==0
