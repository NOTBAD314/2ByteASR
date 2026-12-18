"""Easing must precede displacement quantization, including reversed seeks."""
from pathlib import Path

import pytest


def test_mass_grid_easing():
    root = Path(__file__).resolve().parents[1]
    with pytest.importorskip("playwright.sync_api").sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True, timeout=10000)
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content('<div class="wt-scope"><div id="cue"></div></div>')
            page.add_script_tag(path=root / "website/public/assets/themes/gsap.min.js")
            page.add_script_tag(path=root / "renderer/src/webThemeMotion.js")
            page.evaluate("""()=>{
                const root=document.querySelector('#cue');
                function scene(classes,ease,ms,height){
                    __2byteUnmountMotion(root);
                    root.parentElement.style.height=height+'px';
                    root.innerHTML='<div class="mg-scene ax-grid '+classes+'"><div class="ax-actor"></div></div>';
                    const spec={version:4,buildMs:1000,resolveMs:500,atmosphere:{mode:'off',count:0,seed:1,wind:0,color:'#111111',accent:'#eeeeee'},tracks:[
                        {selector:'.ax-actor',phase:'build',start:0,end:1,ease,
                         from:{x:1,y:-99},to:{x:17,y:5}}]};
                    const tl=__2byteMountMotion(root,spec,ms);
                    const actor=root.querySelector('.ax-actor');
                    return t=>{tl.seek(t,true);return ['x','y'].map(axis=>gsap.getProperty(actor,axis))};
                }
                for(const height of [1080,540,720]){
                    const at=scene('ax-block ax-mass','power2.out',6000,height);
                    const a=at(.3);
                    at(4);
                    if(String(a)!==String(at(.3)))throw Error('reverse seek drift');
                    const expected=[1+16*(1-.7**3),-99+104*(1-.7**3)];
                    if(a.some((n,i)=>Math.abs(n-Math.round(expected[i]/2)*height/540)>.001))
                        throw Error('snap after easing '+a);
                    const short=scene('ax-block ax-mass','power2.out',500,height);
                    if(Math.abs(short(.2)[1]-6*height/1080)>.001)throw Error('short cue');
                }
                for(const [classes,ease] of [['ax-block ax-mass','steps(6)'],['ax-grain','power2.out']]){
                    const at=scene(classes,ease,6000,1080);
                    if(at(3)[1]!==5)throw Error('legacy grid changed');
                }
            }""")
        finally:
            browser.close()
