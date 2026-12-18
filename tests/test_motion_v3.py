"""Finite, versioned MotionSpec clocks. Never reinterpret a saved v1/v2 theme as v3."""
import json
from pathlib import Path
import shutil
import subprocess

import jsonschema
import pytest

from twobyteasr.caption_design import motion_ownership, theme_motion, motion_spec_repair
from twobyteasr.caption_design.web_theme import WebThemeDocument


def track(phase='build', **values):
    return dict(selector='.art',phase=phase,start=0,end=1,ease='none',
                **{'from':{k:0 for k in values},'to':values})


def animation():
    return dict(version=3,runtime='gsap',buildMs=1600,resolveMs=1000,tracks=[
        track(rotation=270,skewX=54,skewY=-18,letterSpacing=12,opacity=1),
        dict(track('breathe',rotation=1440),**{'from':{'rotation':270}}),
        dict(track('breathe',**{'--caption-glow':1}),durationMs=800,sustain=True,yoyo=True),
        dict(track('resolve',opacity=0),**{'from':{'opacity':1}})])


def run_node(script):
    if not (node:=shutil.which('node')):
        pytest.skip('Node unavailable')
    done=subprocess.run([node,'-e',"require('./renderer/src/webThemeMotion.js');"+script],
                        cwd=Path(__file__).resolve().parents[1],capture_output=True,encoding='utf8',timeout=10)
    assert done.returncode==0,done.stderr
    return done.stdout


def test_v3_validates_and_survives_saved_document():
    spec=animation()
    jsonschema.validate(spec,theme_motion.MOTION_OUTPUT_SCHEMA)
    result=theme_motion.validate_motion_spec(spec)
    doc=WebThemeDocument.from_dict(dict(name='环绕',palette=dict(primary='#FFFFFF',text='#FFFFFF'),
        cueHtml='<div class="art">{{text}}</div>',cueCss='.art{font-family:var(--wt-font);font-size:var(--wt-size)}',
        motionSpec=spec))
    assert WebThemeDocument.from_dict(doc.to_dict()).motion_spec==result
    assert result['tracks'][1]['to']['rotation']==1440
    assert result['tracks'][2]['sustain'] is True


def test_v3_windows_agree_at_short_threshold_and_keep_reading():
    spec=theme_motion.validate_motion_spec(animation())
    spans=[1,260,699,700,701,1500,1599,1600,1800,3000,6000,15000]
    result=json.loads(run_node('const s='+json.dumps(spec)+'; console.log(JSON.stringify('+
                               json.dumps(spans)+'.map(ms=>__2byteMotionSchedule(s,ms))))'))
    assert result==[motion_ownership.motion_schedule(spec,d) for d in spans]
    for d,rows in zip(spans,result):
        assert rows[0]['short_cue_settled']==(d<=700)
        if d>700:
            assert rows[1]['end_ms']-rows[1]['start_ms'] >= .55*d-.001
            assert rows[-1]['end_ms'] <= d-45
    rows=result[-2]
    assert rows[0]['end_ms']==1600 and rows[1]['end_ms']==5000
    assert rows[2]['repeat']==4 and rows[2]['cycle_ms']==800


@pytest.mark.parametrize('prop,high', [('rotation',3600),('skewX',75),('skewY',75),('letterSpacing',120),
    ('--caption-glow',1),('--caption-progress',1),('--caption-blur',1),('--caption-brightness',3),('--caption-hue',1080)])
def test_numeric_limits_and_legacy_gate(prop,high):
    spec=dict(version=3,runtime='gsap',tracks=[track(**{prop:high})])
    theme_motion.validate_motion_spec(spec)
    for version in (1,2):
        with pytest.raises(ValueError):
            theme_motion.validate_motion_spec(dict(spec,version=version))
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(dict(spec,version=version),theme_motion.MOTION_OUTPUT_SCHEMA)
    for bad in [high+.01,True,float('inf')]:
        with pytest.raises(ValueError):
            theme_motion.validate_motion_spec(dict(spec,tracks=[track(**{prop:bad})]))


def test_v3_channel_and_node_budgets():
    spec=animation()
    spec['tracks']=[dict(track('breathe' if i<24 else 'build',opacity=1),selector=f'.part{i}') for i in range(128)]
    theme_motion.validate_motion_spec(spec)
    with pytest.raises(ValueError):
        theme_motion.validate_motion_spec(dict(spec,tracks=spec['tracks']+[dict(track(x=1),selector='.extra')]))
    spec['tracks'][24]['phase']='breathe'
    with pytest.raises(ValueError):
        theme_motion.validate_motion_spec(spec)
    with pytest.raises(ValueError):
        theme_motion.validate_motion_spec(dict(spec,tracks=[dict(track(x=1),start=i/32,end=(i+1)/32) for i in range(32)]),
                                          cue_html='<i class="art"></i>'*100)


def test_repair_respects_new_ranges_and_only_named_variables():
    from twobyteasr.caption_design.authored_repair import get_leaf
    spec=animation()
    item={'candidates':[{'generated_source':{'motionSpec':spec}}]}
    assert not motion_spec_repair.collect_range_issues(item)[0]
    spec['tracks'][2]['to']['--caption-glow']=2
    issues,_=motion_spec_repair.collect_range_issues(item)
    issue,=issues
    assert issue['maximum']==1 and get_leaf(item,issue['path'])==2
    updated,paths=motion_spec_repair.apply_patches(item,{'patches':[dict(candidate_index=0,path=issue['path'],value=.8)]},issues)
    assert paths==[issue['path']] and get_leaf(updated,paths[0])==.8
    assert get_leaf(item,paths[0])==2
    with pytest.raises(ValueError):
        get_leaf(item,paths[0].replace('--caption-glow','--not-approved'))



def test_swapping_text_retains_actual_sub_50ms_duration():
    from types import SimpleNamespace
    from twobyteasr.rendering.renderer_service import RendererService
    seen=[]
    session=SimpleNamespace(_live_request=lambda message,**kwargs: seen.append(message) or {})
    for ms in (0,1,18.5,49,700,701):
        RendererService.live_text(session,text='测试',duration_ms=ms)
    assert [m['duration_ms'] for m in seen]==[1,1,18.5,49,700,701]


def test_full_authored_repair_does_not_shorten_valid_v3_or_lose_turns(tmp_path):
    from scripts.author_balatro_candidates import candidates
    from twobyteasr.caption_design.caption_creative_pipeline import ThemeLedger
    from twobyteasr.caption_design.authored_repair import collect_issues
    rows=candidates()
    spec=rows[0]['generated_source']['motionSpec']
    spec.update(version=3,buildMs=1600,resolveMs=1000)
    first=spec['tracks'][0]
    first['from']['rotation']=1440
    first['to']['rotation']=270
    issues=collect_issues({'candidates': rows},ThemeLedger(tmp_path,'Balatro'))
    assert not [i for i in issues if i['path'].endswith(('rotation','buildMs','resolveMs'))]
