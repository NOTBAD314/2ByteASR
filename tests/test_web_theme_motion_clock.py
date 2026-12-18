"""Execute the shared browser clock with synthetic elements and a deterministic host."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def browser(source):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required for the browser clock')
    proc = subprocess.run([node, '-e', """
        require('./renderer/src/webThemeClock.js');
        require('./renderer/src/webThemeMotion.js');
        const assert = require('node:assert/strict');
        (async()=>{""" + source + """})().catch(e=>{console.error(e);process.exitCode=1;});
    """], capture_output=True, encoding='utf8', cwd=ROOT, timeout=12)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def test_global_stage_has_no_cue_cutoff_or_short_hold():
    browser("""
        const style = {}, anim = {pause(){},ready:Promise.resolve()};
        globalThis.getComputedStyle = ()=>({getPropertyValue:()=> '50ms'});
        const stage = {closest:()=>({}),style,getAnimations:()=>[anim],classList:{contains:()=>false}};
        await __2byteDriveAnimations(stage,2001.25);
        assert.notEqual(style.visibility,'hidden');
        assert.equal(anim.currentTime,2001.25);
    """)


def test_newer_seek_wins_even_if_the_earlier_pause_finishes_last():
    browser("""
        let resume;
        const anim = {pause(){},ready:new Promise(resolve=>resume=resolve)};
        const stage = {closest:()=>null,style:{},getAnimations:()=>[anim],classList:{contains:()=>false}};
        const pending = __2byteDriveAnimations(stage,1000);
        anim.ready=Promise.resolve();
        await __2byteDriveAnimations(stage,5);
        resume();await pending;
        assert.equal(anim.currentTime,5);
    """)


def test_fractional_cue_time_and_excerpt_have_no_frame_rounding():
    browser("""
        for(const fps of [24, 25, 29.97, 30, 60]){
          const now=5/fps*1000;
          for(const ms of [49,100,101,260,261,699,700,701,1599,1600]){
            const t=__2byteCueTime(now,{startMs:17,endMs:17+ms});
            assert.equal(t.localMs,now-17);
            assert.equal(t.durationMs,ms);
            const clip=__2byteCueTime(now,{startMs:17,endMs:41,cueDurationMs:ms,localOffsetMs:13});
            assert.equal(clip.localMs,now-17+13);
            assert.equal(clip.durationMs,ms);
          }
        }
    """)
    text=(ROOT/'renderer/src/SubtitleComposition.tsx').read_text('utf8')
    assert '__2byteCueTime(nowMs, cue)' in text


def test_width_remount_and_omitted_exit_do_not_clear_reading_or_keep_old_clock():
    browser("""
        let retired=0;
        globalThis.gsap={context:()=>({add(fn){fn()},revert(){retired++}}),
          timeline:()=>({t:0,time(){return this.t},seek(t){this.t=t;return this},
            pause(){return this},set(){return this},fromTo(){return this}})};
        const leaf={};
        const root={style:{},dataset:{},firstElementChild:leaf,clientHeight:500,clientWidth:800,
          closest:()=>null,querySelector:()=>null,querySelectorAll:s=>s=='[data-caption-text]'?[]:[leaf]};
        const spec={version:2,buildMs:300,resolveMs:240,tracks:[
          {selector:'.box',phase:'resolve',start:0,end:.55,minCueMs:3000,from:{opacity:1},to:{opacity:0}}]};
        const tl=__2byteMountMotion(root,spec,1500);
        assert.equal(tl,__2byteMountMotion(root,spec,1500));
        __2byteSeekMotion(root,1499);assert.equal(root.style.opacity,'1');
        __2byteSeekMotion(root,1500);assert.equal(root.style.opacity,'0');
        __2byteSeekMotion(root,0);assert.equal(root.style.opacity,'1');
        root.clientWidth=960;
        assert.notEqual(tl,__2byteMountMotion(root,spec,1500));
        assert.equal(retired,1);
        __2byteUnmountMotion(root);assert.equal(Object.keys(__timelines).length,0);
    """)


def test_review_uses_actual_readable_exit_not_a_second_duration_formula():
    from twobyteasr.caption_design.authored_motion_review import review_times
    spec = dict(version=2, timingProfile='readable-pixel', buildMs=560, resolveMs=460)
    times = review_times(spec,1500)
    assert times['motion_entry'][-1] == 110
    assert times['motion_exit'][0] == 1390
    assert times['motion_exit'][-2] < 1455
    assert times['motion_exit'][-1] == 1500



@pytest.mark.parametrize('version,profile', [(1,None),(2,None),(2,'readable-pixel')])
def test_published_time_windows_match_browser(version,profile):
    from twobyteasr.caption_design.motion_ownership import motion_schedule
    spec = dict(version=version,buildMs=560,resolveMs=460,tracks=[
        dict(phase=phase,start=.1,end=.75,selector='.plate',to={'opacity':1})
        for phase in ('build','breathe','resolve')])
    if profile:
        spec['timingProfile'] = profile
    durations=[1,49,99,100,101,260,261,700,701,1499.5,1600,1799,1800,3000,3001,6000]
    rows = browser("const spec="+json.dumps(spec)+"; const durations="+json.dumps(durations)+
                   "; console.log(JSON.stringify(durations.map(ms=>__2byteMotionSchedule(spec,ms))))")
    assert json.loads(rows) == [motion_schedule(spec,ms) for ms in durations]
