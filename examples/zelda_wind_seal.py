"""Locally authored Zelda-inspired example, not model output or an automatic preset.

Exports ordinary editable WebTheme HTML/SVG/MotionSpec; no game assets are copied.
"""


def theme_source():
    # Broken stone seal, three-part golden crest and asymmetrical engraved wings.
    seal='''<svg viewBox="0 0 200 200" aria-hidden="true">
<g class="zs-ring" fill="none" stroke="#528c77" stroke-width="9">
<path d="M97 15A85 85 0 0 0 16 89l13 4M15 106a85 85 0 0 0 74 78l4-12M105 185a85 85 0 0 0 80-76l-12-3M184 94a85 85 0 0 0-70-77l-4 12"/>
<circle cx="100" cy="100" r="70" stroke="#b2c9a1" stroke-width="2" stroke-dasharray="22 5 3 7"/>
<path d="M34 67l16 4-5 11 11 9M66 34l3 16 11-4 10 10M136 33l-8 17-11-3-8 11M166 67l-16 4 5 11-11 9M167 137l-17-8 3-11-11-8M135 165l-7-15-11 3-9-11M67 167l3-17 11 4 9-12M34 135l16-7-3-11 11-9" stroke-width="3" stroke="#83b59a"/>
</g>
<g class="zs-crest" fill="#eedda6" stroke="#927752" stroke-width="1">
<path class="zs-tri-a" d="M100 55l22 38H78z"/>
<path class="zs-tri-b" d="M77 95l22 38H55z"/>
<path class="zs-tri-c" d="M123 95l22 38h-44z"/>
</g>
<path class="zs-energy" fill="none" stroke="#b5ffe2" stroke-width="2" stroke-dasharray="28 160" d="M100 28a72 72 0 1 1-1 0"/>
<path fill="#ded1a3" d="M99 6h2v22h-2zM99 172h2v22h-2zM6 99h22v2H6zM172 99h22v2h-22z"/>
</svg>'''
    wing='''<svg viewBox="0 0 130 90" aria-hidden="true"><path fill="#b49c67" d="M0 40L112 2 91 27 28 49 104 26 83 51 32 62 81 50 61 73 23 74 36 87 11 78z"/><path fill="none" stroke="#e9deb0" stroke-width="2" d="M15 43L106 11M23 56l63-21M25 68l40-9"/></svg>'''
    html=('<div class="zs-layout"><div class="zs-body">'
          '<div class="zs-tablet"><div class="zs-foundation"></div><div class="zs-top"></div><div class="zs-bottom"></div>'
          '<div class="zs-inscription" aria-hidden="true"></div>'
          '<div class="zs-copy" data-semantic-text="true">{{words}}</div></div>'
          '<div class="zs-wing zs-wing-left">'+wing+'</div><div class="zs-wing zs-wing-right">'+wing+'</div>'
          '<div class="zs-seal">'+seal+'</div>'
          '<div class="zs-pin" aria-hidden="true"><div class="zs-sword"></div></div>'
          '</div></div>')
    css='''
.zs-layout{position:absolute;left:10%;right:10%;bottom:12%;display:flex;justify-content:center;font-size:var(--wt-size);font-family:var(--wt-font)}
.zs-body{position:relative;max-width:100%;width:max-content;padding-left:1.9em;isolation:isolate}
.zs-tablet{position:relative;min-width:5em;padding:.54em .86em .54em 1.8em}
.zs-foundation{position:absolute;inset:0;background:linear-gradient(105deg,#203f36 0%,#18332d 35%,#162b27 85%,#244238 100%);clip-path:polygon(0 18%,3% 3%,35% 0,62% 4%,95% 1%,100% 24%,98% 50%,100% 78%,94% 100%,67% 95%,34% 100%,3% 94%,0 76%);box-shadow:inset 0 3px #688a6e,inset 0 -7px #0c1c19}
.zs-top,.zs-bottom{position:absolute;left:.35em;right:.1em;height:.25em;border-top:2px solid #bbab78;background:linear-gradient(90deg,#bba370,transparent 28%,transparent 65%,#a39064);clip-path:polygon(0 0,95% 0,100% 100%,88% 40%,12% 30%,0 100%)}
.zs-top{top:-.09em}.zs-bottom{bottom:-.08em;transform:rotate(180deg)}
.zs-inscription{position:absolute;left:1.03em;right:.6em;top:.17em;height:.14em;opacity:.55;background:repeating-linear-gradient(90deg,#95b394 0 2px,transparent 2px 9px,#6b957e 9px 15px,transparent 15px 20px);clip-path:polygon(0 0,35% 0,35% 100%,0 100%)}
.zs-copy{position:relative;font:500 var(--wt-size)/1.34 var(--wt-font);letter-spacing:.055em;color:#f3ead0;-webkit-text-fill-color:#f3ead0;text-align:center;text-shadow:0 2px #0a201b,0 -1px #b0b994;overflow-wrap:anywhere;max-width:19em}
.zs-copy .wt-w{display:inline-block;white-space:pre}
.zs-seal{position:absolute;left:-.1em;top:50%;width:3.5em;height:3.5em;margin-top:-1.75em;filter:drop-shadow(0 4px 2px #0a1a16)}
.zs-seal svg{width:100%;height:100%;overflow:visible}
.zs-ring,.zs-energy{transform-origin:100px 100px}
.zs-wing{position:absolute;width:1.35em;height:.94em;top:50%;margin-top:-.26em;z-index:-1}
.zs-wing svg{width:100%;height:100%}.zs-wing-left{left:-1.12em;transform:scaleX(-1)}.zs-wing-right{left:2.43em}
.zs-pin{position:absolute;left:1.565em;top:50%;width:.17em;height:4em;margin-top:-2em;z-index:-1}
.zs-sword{height:100%;background:linear-gradient(90deg,#86af9b,#ebe7c7 48%,#597c6a 51%);clip-path:polygon(30% 0,70% 0,70% 19%,100% 24%,64% 27%,65% 86%,50% 100%,35% 86%,36% 27%,0 24%,30% 19%)}
'''
    tracks=[]
    def move(sel,phase,a,b,start,end,ease='power3.out',**extra):
        tracks.append(dict(selector=sel,phase=phase,start=a,end=b,ease=ease,**{'from':start,'to':end},**extra))
    move('.zs-seal','build',0,.7,dict(scaleX=.48,scaleY=.48,rotation=-38,opacity=0),dict(scaleX=1,scaleY=1,rotation=0,opacity=1))
    move('.zs-pin','build',.05,.75,dict(y=-44,clipPath='inset(0% 0% 100% 0%)'),dict(y=0,clipPath='inset(0% 0% 0% 0%)'))
    move('.zs-tablet','build',.12,.8,dict(clipPath='inset(0% 100% 0% 0%)',x=-25),dict(clipPath='inset(0% 0% 0% 0%)',x=0))
    move('.zs-top','build',.12,.8,dict(y=-22),dict(y=0))
    move('.zs-bottom','build',.19,.87,dict(y=22),dict(y=0))
    for i,(sel,dx,dy) in enumerate([('.zs-tri-a',0,-20),('.zs-tri-b',-16,12),('.zs-tri-c',16,12)]):
        move(sel,'build',.06+i*.1,.66+i*.1,dict(x=dx,y=dy,opacity=0),dict(x=0,y=0,opacity=1))
        move(sel,'resolve',.18+i*.08,.82,dict(x=0,y=0,opacity=1),dict(x=dx*1.8,y=dy*1.8,opacity=0),'power2.in')
    for sel,x in [('.zs-wing-left',30),('.zs-wing-right',-30)]:
        move(sel,'build',.13,.78,dict(x=x,opacity=0),dict(x=0,opacity=1))
        move(sel,'resolve',.14,.7,dict(x=0,y=0,opacity=1),dict(x=x,y=12,opacity=0),'power2.in')
    move('.zs-copy .wt-w','build',.25,.94,dict(y=12,rotationX=45,opacity=0),dict(y=0,rotationX=0,opacity=1),stagger=dict(amountMs=190,groupSize=2,order='forward'))
    move('.zs-energy','breathe',0,1,dict(rotation=0),dict(rotation=180),'none',durationMs=6000)
    move('.zs-inscription','breathe',0,1,dict(opacity=.4),dict(opacity=.72),'sine.inOut',durationMs=2200,sustain=True,yoyo=True)
    move('.zs-copy .wt-w','resolve',0,.7,dict(y=0,rotationX=0,opacity=1),dict(y=-14,rotationX=-35,opacity=0),'power2.in',stagger=dict(amountMs=160,groupSize=2,order='reverse'))
    move('.zs-top','resolve',.1,.76,dict(y=0,x=0,opacity=1),dict(y=-26,x=25,opacity=0),'power2.in')
    move('.zs-bottom','resolve',.1,.76,dict(y=0,x=0,opacity=1),dict(y=26,x=-25,opacity=0),'power2.in')
    move('.zs-tablet','resolve',.1,.8,dict(clipPath='inset(0% 0% 0% 0%)',x=0),dict(clipPath='inset(0% 100% 0% 0%)',x=-30),'power2.in')
    move('.zs-seal','resolve',.25,.88,dict(scaleX=1,scaleY=1,rotation=0,opacity=1),dict(scaleX=.28,scaleY=.28,rotation=65,opacity=0),'power2.in')
    move('.zs-pin','resolve',.24,.86,dict(y=0,clipPath='inset(0% 0% 0% 0%)'),dict(y=35,clipPath='inset(100% 0% 0% 0%)'),'power2.in')
    # Leave one real 24fps frame clear even in the runtime's 100ms short exit.
    for track in tracks:
        if track['phase']=='resolve':
            track['start']*=.6;track['end']*=.6
    return dict(id='zelda-wind-seal-local-20260927',name='海拉鲁 · 风之封印',
        notes='Codex本地原创演示；系列三角/剑形与王国之泪青绿古代纹环的再设计；非外部模型新作，非官方游戏资源。',
        cueHtml=html,cueCss=css,stageHtml='',stageCss='',
        appearance=dict(fontFamily='Source Han Sans SC',fontSize=56,fontWeight=500),
        palette=dict(primary='#81c4a2',text='#f3ead0'),
        motionSpec=dict(version=2,runtime='gsap',buildMs=700,resolveMs=480,tracks=tracks))
