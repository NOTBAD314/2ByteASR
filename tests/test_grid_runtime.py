"""Canvas title integration against the actual semantic descendants and GSAP clock."""
from pathlib import Path
import base64
from io import BytesIO
from PIL import Image, ImageChops

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_print_grid_seek_restore():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(channel="chrome", headless=True, timeout=10000,
                                          args=["--disable-accelerated-2d-canvas"])
        try:
            page = browser.new_page(viewport=dict(width=1280, height=720))
            page.route("**/*", lambda route: route.abort())
            page.set_content("""<style>
                body{margin:0;background:#172234}
                .wt-cue{width:1280px;height:720px}
                .mg-type{position:relative;font:82px/1.3 "Cubic 11";text-align:center}
                .mg-type>div{position:absolute;left:40px;width:1200px;top:242px}
                .wt-w{display:inline-block;letter-spacing:6px}
                .mg-scene{--ax-ink:#21122b;--ax-light:#fff9ce;--ax-metal:#905147;--ax-energy:#ff7138;--ax-accent:#ffcf44}
                .ax-block{--ax-ink:#101720;--ax-light:#fafafa;--ax-metal:#8491a3;--ax-energy:#75db45;--ax-accent:#a765ff}
            </style><div class="wt-cue"></div>""")
            page.add_script_tag(path=ROOT/"website/public/assets/themes/gsap.min.js")
            page.add_script_tag(path=ROOT/"renderer/src/webThemeMotion.js")
            page.evaluate("""async data=>{
                const face=new FontFace("Cubic 11","url(data:font/ttf;base64,"+data+")");
                document.fonts.add(await face.load());
            }""",base64.b64encode((ROOT/"assets/fonts/Cubic11.ttf").read_bytes()).decode())
            page.evaluate("""async data=>{
                const face=new FontFace("Mass","url(data:font/otf;base64,"+data+")",{weight:'900'});
                document.fonts.add(await face.load());
            }""",base64.b64encode((ROOT/"assets/fonts/SourceHanSansSC-Heavy.otf").read_bytes()).decode())
            for mode, count in [('block ax-mass',4),('grain',4),('block',6),('grain',36),('block',1),('grain',8)]:
                page.evaluate("""([mode,n])=>{
                    const root=document.querySelector('.wt-cue');
                    __2byteUnmountMotion(root);
                    const chars=Array.from('清风明月星海晨曦'.repeat(5).slice(0,n));
                    const line=chars.map((c,i)=>(n===8&&i===4?'<br>':'')+'<span class="wt-w">'+c+'</span>').join('');
                    root.innerHTML='<div class="mg-scene ax-grid ax-'+mode+'"><svg class="ax-print"></svg>'+
                        '<div class="mg-type">'+['ax-echo','mg-outline','mg-main','ax-sheen'].map(k=>
                        '<div class="'+k+'" '+(k==='mg-main'?'data-semantic-text="true"':'aria-hidden="true"')+
                        '><span data-caption-text>'+line+'</span></div>').join('')+'</div></div>';
                    if(mode.includes("ax-mass")){
                        root.querySelector(".mg-type").style.font='900 82px Mass';
                    }
                    if(n>12)root.querySelector('.mg-type').style.fontSize='48px';
                    const tracks=['build','resolve'].map(phase=>({selector:'.mg-main .wt-w',phase,start:0,end:1,
                        from:{opacity:phase==='build'?0:1},to:{opacity:phase==='build'?1:0},ease:'none'}));
                    const spec={version:4,buildMs:1200,resolveMs:760,tracks,
                        atmosphere:{mode:'off',count:0,seed:1,wind:0,color:'#111111',accent:'#eeeeee'}};
                    const scene=root.firstElementChild;
                    scene.classList.remove('ax-grid');
                    __2byteMountMotion(root,spec,6000);
                    if(root.querySelector('canvas'))throw Error('old print changed');
                    __2byteUnmountMotion(root);
                    scene.classList.add('ax-grid');
                    const tl=__2byteMountMotion(root,spec,n===1?500:6000);
                    window.jump=t=>{tl.seek(t,true);};
                    jump(n===1?.25:1.5);
                    if(root.querySelectorAll('.mg-main [data-caption-text] .wt-w canvas').length!==n)
                        throw Error('semantic grid missing');
                }""",[mode,count])
                if 'ax-mass' in mode:
                    page.evaluate("""()=>{
                        const pixels=t=>{jump(t);return Array.from(document.querySelectorAll('.wt-w canvas'),e=>e.toDataURL()).join('')};
                        const settled=pixels(3);
                        if(!settled||[0.2,1.5,3.5,5.1].some(t=>pixels(t)!==settled))
                            throw Error('mass must arrive intact, with no moving pigment');
                        if(pixels(5.82)===settled||pixels(1.5)!==settled)
                            throw Error('mass must break on impact and reset when seeking');
                    }""")
                normal = page.screenshot()
                page.evaluate("jump(5.61)")
                assert page.screenshot() != normal
                page.evaluate("jump(.25)" if count==1 else "jump(1.5)")
                assert page.screenshot() == normal
                page.evaluate("""()=>{
                    const n=document.querySelector('.mg-main [data-caption-text]');
                    window.restore=[n,...n.querySelectorAll('*')].map(e=>[e,e.getAttribute('style')]);
                    for (const [e] of restore)e.style.setProperty('visibility','hidden','important');
                }""")
                hidden = page.screenshot()
                diff = ImageChops.difference(Image.open(BytesIO(normal)), Image.open(BytesIO(hidden)))
                runs = page.eval_on_selector_all('.mg-main .wt-w',
                    'nodes=>nodes.map(n=>{const b=n.getBoundingClientRect();return [b.x,b.y,b.right,b.bottom]})')
                assert len(runs) == count
                for rect in runs:
                    patch = diff.crop(rect).convert("L")
                    assert sum(n for n in patch.histogram()[9:]) > patch.width*patch.height*.01
                page.evaluate("""()=>{for(const [e,s] of restore)
                    if(s===null)e.removeAttribute('style');else e.setAttribute('style',s);}""")
                assert page.screenshot() == normal
                page.evaluate("__2byteUnmountMotion(document.querySelector('.wt-cue'))")
                assert page.locator("canvas").count()==0
        finally:
            browser.close()
