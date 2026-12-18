"""Offline v4 runtime checks with synthetic captions only."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOTION = ROOT / 'renderer/src/webThemeMotion.js'


def test_v4_schedule_and_guards():
    if not shutil.which('node'):
        pytest.skip('node unavailable')
    subprocess.run(['node', '-e', """
require('./renderer/src/webThemeMotion.js');
const assert=require('node:assert/strict');
const tracks=['build','breathe','resolve'].map(phase=>({
    selector:'.art', phase, start:0,end:1, from:{opacity:0}, to:{opacity:1}}));
const spec={version:4,buildMs:1600,resolveMs:1000,tracks,
 atmosphere:{mode:'off',color:'#ABCDEF',accent:'#AABBCD',seed:23,wind:0,count:0}};
assert.throws(()=>__2byteMotionSchedule({...spec,atmosphere:undefined},3000));
const spans=(ms,version=4)=>__2byteMotionSchedule({...spec,version},ms).map(r=>r.end_ms);
assert.deepEqual(spans(1500),[300,1325,1455]);
assert.deepEqual(spans(1500,3),[160,1400,1455]);
assert.deepEqual(spans(1800),[486,1476,1755]);
assert.deepEqual(spans(3000),[810,2460,2955]);
assert.throws(()=>__2byteMotionSchedule({...spec,tracks:Array(129).fill(tracks[0])},3000));
assert.throws(()=>__2byteMotionSchedule({...spec,tracks:Array(25).fill(tracks[1])},3000));
const atmosphere={mode:'snow',color:'#ABCDEF',accent:'#AABBCD',seed:23,wind:0,count:80};
for(const mode of ['ink','pixel','voxel','tide','pop'])
    assert.doesNotThrow(()=>__2byteMotionSchedule({...spec,atmosphere:{...atmosphere,mode}},3000));
for(const invalid of [{count:241},{seed:3.5},{accent:'red'},{wind:1.1},{mode:'bad'}])
    assert.throws(()=>__2byteMotionSchedule({...spec,atmosphere:{...atmosphere,...invalid}},3000));
"""], check=True, cwd=ROOT, timeout=10)


def test_atmosphere_exact_seek_and_unmount():
    pw = pytest.importorskip('playwright.sync_api')
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome", headless=True, timeout=12000,
                                          args=["--disable-accelerated-2d-canvas"])
        try:
            page = browser.new_page()
            page.route('**/*', lambda route: route.abort())
            page.set_content('<div id="host" style="width:960px;height:540px"><div class="mg-rig" '
                             'style="position:relative;width:600px;height:240px;font-size:.5px">'
                             '<span class="art">ABC</span></div></div>')
            page.add_script_tag(path=ROOT/'website/public/assets/themes/gsap.min.js')
            page.add_script_tag(path=MOTION)
            result = page.evaluate("""()=>{
                const root=document.querySelector('#host'), samples=[];
                const track={selector:'.art',phase:'build',start:0,end:1,from:{opacity:0},to:{opacity:1},ease:'none'};
                for(const mode of ['snow','signal','dust','embers','ink','pixel','voxel','tide','pop','off']){
                    const atmosphere={mode,count:240,seed:756,wind:-.72,color:'#a8ccde',accent:'#ff8569'};
                    const spec={version:4,tracks:[track],buildMs:1200,resolveMs:680,atmosphere};
                    const tl=__2byteMountMotion(root,spec,6000);
                    const canvas=root.querySelector('canvas');
                    if(mode==='off')return samples.length===9&&!canvas;
                    if(['pixel','voxel'].includes(mode)&&
                       (canvas.getContext('2d').imageSmoothingEnabled||canvas.style.imageRendering!=='pixelated'))return false;
                    const hash=ms=>{
                        tl.seek(ms/1000,true);
                        const rgba=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
                        let h=0;
                        for(let i=0;i<rgba.length;i++)h=(Math.imul(h,31)+rgba[i])>>>0;
                        return h;
                    };
                    const frame=hash(1800);
                    if(!frame||frame===hash(4230)||hash(1800)!==frame||hash(0)||hash(5960)||hash(6000))return false;
                    __2byteUnmountMotion(root);
                    if(root.querySelector('canvas')||samples.includes(frame))return false;
                    samples.push(frame);
                }
            }""")
            assert result
        finally:
            browser.close()
