"""Transparent synthetic probes exercise measurements, not any named style."""
import io
import json

from PIL import Image, ImageDraw

from twobyteasr.caption_design.atelier_metrics import measure


TIMES=(0,.16,.43,.72,1.14,1.83,2.7,3.55,4.35,5.04,5.45,5.73,5.91,6.)


def frames(size=48, *, motion='local', words=True, scale=1, clear=True):
    out=[]
    for i,t in enumerate(TIMES):
        im=Image.new('RGBA',(640,360))
        d=ImageDraw.Draw(im)
        alpha=[0,40,140,230,255,255,255,255,255,255,215,150,50,0][i]
        f=alpha/255 if motion=='local' else 1
        x=320+(i%4*3 if motion=='slide' else 0)
        if alpha or not clear:
            if size:
                r=round(size*f)
                d.ellipse((x-r,258-r,x+r,258+r),fill='#193B59',outline='orange',width=3)
                offset=round(r*.51)*(1 if i%2 else -1) if motion=='local' else 0
                d.rectangle((x+offset-r*.24,258-r*.55,x+offset+r*.24,258+r*.55),fill='white')
            if words:
                for n in (120,146,172,419,445,471):
                    d.rectangle((n,249,n+18,272),fill='white',outline='black',width=3)
            if motion=='noise':
                d.ellipse((319,160,322,163),fill=(255,255,255,i*12))
                d.point((300+i,199),fill='white')
            if clear:
                im.putalpha(im.getchannel('A').point(lambda a:a*alpha//255))
        if scale!=1:
            im=im.resize((640*scale,360*scale),Image.Resampling.NEAREST)
        buf=io.BytesIO()
        im.save(buf,format='PNG')
        out.append((t,buf.getvalue()))
    return out


def test_bridge_area_normalized_and_excludes_text():
    a=measure(frames(),'bridge')
    b=measure(frames(scale=2),'bridge',baseline=a)
    assert not a['errors'] and not b['errors']
    assert .95 < b['metrics']['baseline_ratio'] < 1.05
    assert a['metrics']['anchor_density']>.2
    assert a['metrics']['structure_area'] == measure(frames(words=False),'bridge')['metrics']['structure_area']
    json.dumps(a,allow_nan=False)


def test_bridge_area_is_informational_not_a_quality_gate():
    base=measure(frames(),'bridge')
    small=frames(size=28)
    assert not measure(small,'bridge')['errors']
    measured=measure(small,'bridge',baseline=base)
    assert measured['metrics']['baseline_ratio'] < .85 and not measured['errors']
    assert measured['motion_score']==measure(small,'bridge')['motion_score']
    assert not any('85%' in m for m in measure(small,'crown',baseline=base)['errors'])
    without=measure(frames(size=0),'bridge')
    assert not without['errors'] and any('图形' in m for m in without['warnings'])


def test_uniform_fade_translation_and_noise_cannot_win():
    true=measure(frames(),'bridge')
    for mode in ('fade','slide','noise'):
        result=measure(frames(motion=mode),'bridge')
        assert result['motion_score']<60 and result['motion_score']<true['motion_score']
        assert result['errors'] or result['warnings']
    assert measure(frames(clear=False),'bridge')['errors']


def test_invalid_and_missing_samples_are_not_successes():
    for rows in ([],frames()[1:-1],[(0,b'invalid')],frames()[:2]+frames()[1:]):
        assert measure(rows,'bridge')['errors']


def test_same_1080_master_and_box_720_reference_use_identical_sampling():
    full_samples=frames(scale=3)
    small=[]
    for t,data in full_samples:
        image=Image.open(io.BytesIO(data)).resize((1280,720),Image.Resampling.BOX)
        buffer=io.BytesIO()
        image.save(buffer,format='PNG')
        small.append((t,buffer.getvalue()))
    reference=measure(small,'bridge')
    full=measure(full_samples,'bridge')
    assert reference['metrics']['changes']==full['metrics']['changes']
    assert reference['motion_score']==full['motion_score']
