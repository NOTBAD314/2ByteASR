"""The precision gate judges rendered output, not the number of tracks."""
import io
import json

import pytest
from PIL import Image, ImageDraw

from twobyteasr.caption_design.precision_review import review_precision

STAMPS = (.06, .36, .90, 1.8, 3., 4.6, 5.49, 5.91)
THEME = {'motionSpec': {'version': 3}, 'cueHtml': '<div class="mg-scene mg-crown"><svg/></div>'}


def shot(radius, *, letters='white', edge='#081225', opacity=255, noise=0):
    image = Image.new('RGBA', (640, 360))
    draw = ImageDraw.Draw(image)
    if radius:
        draw.ellipse((320-radius,185-radius,320+radius,185+radius),
                     fill='#1F5479', outline='#FFD677', width=3)
    for i in range(6):
        x = 223+34*i
        draw.rectangle((x,253,x+21,276), fill=letters, outline=edge, width=3)
    if noise:
        draw.point((noise,20), fill='white')
    if opacity < 255:
        image.putalpha(image.getchannel('A').point(lambda v:v*opacity//255))
    out = io.BytesIO()
    image.save(out, format='PNG')
    return out.getvalue()


def test_restrained_static_hold_with_real_entry_and_exit_is_valid():
    frames = list(zip(STAMPS, [shot(n) for n in (3,15,33,45,45,45,42,14)]))
    result = review_precision(THEME, frames)
    json.dumps(result,allow_nan=False)
    assert not result['errors']
    assert result['metrics']['samples']==8
    assert result['metrics']['contrast']['dark']>0 and result['metrics']['contrast']['light']>0
    assert review_precision(THEME,list(reversed(frames)))==result


def test_empty_missing_subject_and_stationary_are_distinct():
    white = [shot(0,edge='white') for _ in STAMPS]
    result = review_precision(THEME,list(zip(STAMPS,white)))
    assert any('图形' in message for message in result['warnings'])      # lettering alone is a design too
    result = review_precision(THEME,[(s,shot(40,noise=i)) for i,s in enumerate(STAMPS)])
    assert any('变化' in message for message in result['errors'])
    assert review_precision(THEME,[(s,shot(0,opacity=0)) for s in STAMPS])['errors']
    for version in (1,2):
        assert not review_precision({'motionSpec':dict(version=version)},[(0,b'not-png')])['errors']


def test_fade_only_and_one_flat_ground():
    frames = [(s,shot(40,opacity=alpha)) for s,alpha in zip(STAMPS,[20,150,245,255,255,255,220,40])]
    assert any('透明度' in m for m in review_precision(THEME,frames)['warnings'])
    low = [(s,shot(n,letters='#121621',edge='#121621')) for s,n in zip(STAMPS,[3,14,32,40,40,40,30,3])]
    result = review_precision(THEME,low)
    assert any('暗底' in message for message in result['warnings']+result['errors'])


def test_insufficient_evidence_and_malformed_frames_do_not_pass():
    assert review_precision(THEME,[])['errors']
    assert review_precision(THEME,[(s,b'broken') for s in STAMPS])['errors']
    assert review_precision(THEME,[(s,shot(30)) for s in (1.8,3.,4.6)])['errors']


def test_bridge_center_between_two_words_is_not_an_empty_upper_band():
    def bridge(radius):
        image=Image.new('RGBA',(640,360))
        draw=ImageDraw.Draw(image)
        for start in (130,405):
            for i in range(4):
                x=start+i*28
                draw.rectangle((x,253,x+22,276),fill='white',outline='#182231',width=3)
        if radius:
            draw.ellipse((320-radius,265-radius,320+radius,265+radius),fill='#ff9344',outline='white',width=2)
        output=io.BytesIO()
        image.save(output,format='PNG')
        return output.getvalue()
    theme=dict(THEME,cueHtml='<div class="mg-scene mg-bridge"><svg/></div>')
    result=review_precision(theme,list(zip(STAMPS,[bridge(n) for n in (1,4,16,28,28,28,18,5)])))
    assert not result['errors'] and len(result['warnings'])==1
    assert '停留段' in result['warnings'][0]
    absent=review_precision(theme,[(t,bridge(0)) for t in STAMPS])
    assert any('图形' in message for message in absent['warnings'])


@pytest.mark.parametrize('build,resolve', [(120, 80), (160, 100), (240, 160), (640, 420), (900, 600), (1600, 1000)])
def test_a_quick_entrance_and_exit_are_looked_at_while_they_move(build, resolve):
    """2026-12-31: a .24 s entrance was over before the first frame looked at, and the draft was refused as still."""
    from twobyteasr.caption_design.atelier_review import STAMPS as proof
    from twobyteasr.caption_design.precision_review import review_moments
    theme = dict(motionSpec=dict(version=4, timingProfile='natural', buildMs=build, resolveMs=resolve))
    for moments in (proof, (0, .16, .56, 1.5, 1.8, 3.5, 4.6, 5.49, 5.85, 5.999, 6, 6.1)):
        seen = review_moments(theme, moments)
        assert len(seen) == len(moments) and list(seen) == sorted(set(seen))
        assert sum(0 < t < build/1000 for t in seen) >= 2
        assert any(6 - resolve/1000 < t < 5.95 for t in seen)
        assert [t for t in seen if .7 < t < 5.5] == [t for t in moments if .7 < t < 5.5]
        if build >= 640 and resolve >= 420:
            assert all(abs(a - b) < .001 for a, b in zip(seen, moments))
    assert review_moments(dict(motionSpec=dict(version=2)), proof) == proof
