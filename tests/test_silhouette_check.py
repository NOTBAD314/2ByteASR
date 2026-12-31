"""What the free local look at a drawing stops: nothing there, or no words. Everything else is only said."""
from io import BytesIO
import json
from PIL import Image, ImageDraw
import pytest

from twobyteasr.caption_design.silhouette_check import inspect_frame


def art(shape='point',color='white',x=0,letters=True):
    im=Image.new('RGBA',(640,360))
    d=ImageDraw.Draw(im)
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
    if shape=='panel':
        d.rectangle((210,145,423,218),fill='#858585')
    if letters:
        for i in (118,145,172,433,460,487):
            d.rectangle((i,250,i+20,276),fill='#fcf5ea',outline='black',width=3)
    buf=BytesIO()
    im.save(buf,format='PNG')
    return buf.getvalue()


@pytest.mark.parametrize('shape',['point','circle','wing','panel'])
@pytest.mark.parametrize('kinds',[(),('crystal','visor'),('scroll','chronograph','vault'),('path','path','path')])
def test_no_shape_and_no_mixture_is_refused(shape,kinds):
    check=inspect_frame(art(shape),[dict(kind=k) for k in kinds],'bridge')
    assert not check['flags'] and not check['issues']


def test_an_empty_picture_and_missing_words_are_refused():
    assert inspect_frame(b'broken',[],'bridge')['flags']==['blank']
    assert inspect_frame(art('none',letters=False),[],'bridge')['flags']==['blank']
    assert inspect_frame(art(letters=False),[],'bridge')['flags']==['unreadable']


def test_lettering_alone_is_a_design_and_the_missing_drawing_is_mentioned():
    check=inspect_frame(art('none'),[],'bridge')
    assert not check['flags'] and any('图形' in n for n in check['notes'])


def test_likeness_to_an_earlier_draft_is_mentioned_and_never_refused():
    first=json.loads(json.dumps(inspect_frame(art(),[],'bridge'),allow_nan=False))
    again=inspect_frame(art(color='#FF2048',x=4),[],'bridge',peers=[first['fingerprint']])
    assert not again['flags'] and again['metrics']['nearest']>=.94 and len(again['notes'])==1
    assert not any('接近' in n for n in inspect_frame(art('circle'),[],'bridge',peers=[first['fingerprint']])['notes'])


def test_invalid_or_empty_peer_does_not_poison_a_distinct_frame():
    refs=[{},'obsolete',dict(version=1,cells='z'*768,aspect=1)]
    result=inspect_frame(art(),[],'bridge',peers=refs)
    assert not result['flags'] and result['metrics']['nearest']==0
