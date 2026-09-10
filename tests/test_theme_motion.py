import copy
import pytest
from twobyteasr.theme_motion import validate_motion_spec
from twobyteasr.web_theme import WebThemeDocument,parse_web_theme_sections


def spec():
    return dict(version=1,runtime='gsap',buildMs=320,resolveMs=180,tracks=[
        dict(selector='.lettering',phase='build',start=0,end=1,ease='power2.out',**{'from':dict(x=40,opacity=0),'to':dict(x=0,opacity=1)})])


@pytest.mark.parametrize('mutate',[
    lambda s:s['tracks'][0].update(selector='.subtitle-placement'),
    lambda s:s['tracks'][0]['to'].update(x=float('nan')),
    lambda s:s['tracks'][0]['to'].update(onComplete='alert(1)'),
    lambda s:s['tracks'].append(copy.deepcopy(s['tracks'][0])),
    lambda s:s['tracks'][0].update(ease='elastic.out'),
])
def test_unsafe_or_competing_motion_rejected(mutate):
    s=spec();mutate(s)
    with pytest.raises(ValueError):validate_motion_spec(s)


def test_motion_roundtrip_and_static_css_boundary():
    import json
    payload=dict(name='fixture',palette=dict(primary='#FFFFFF',text='#FFFFFF'),
        stageHtml='',stageCss='',cueHtml='<div class="lettering">{{words}}</div>',
        cueCss='.lettering{font-family:var(--wt-font)}',motionSpec=spec())
    doc=WebThemeDocument.from_dict(payload);assert doc.clone().motion_spec==doc.motion_spec
    assert parse_web_theme_sections('===MOTION_SPEC===\n'+json.dumps(spec()))['motionSpec']==spec()
    payload['cueCss']+=' .lettering{animation:wt-in 1s}'
    with pytest.raises(ValueError,match='静态CSS'):WebThemeDocument.from_dict(payload)
    payload['motionSpec']={}
    with pytest.raises(ValueError,match='version=1'):WebThemeDocument.from_dict(payload)


def test_visual_rejection_cannot_be_averaged_away():
    from twobyteasr.theme_art_direction_v2 import SCORE_LABELS,validate_visual_checks
    review=dict(passed=True,checks={k:dict(passed=True,evidence='保持帧对应结构清晰可见') for k in SCORE_LABELS},defects=[])
    review['checks']['theme_relevance']=dict(passed=False,evidence='熊只剩两个耳点，不能辨认主题身份')
    result=validate_visual_checks(review)
    assert not result['passed'] and '熊只剩' in result['defects'][0] and 'scores' not in result
