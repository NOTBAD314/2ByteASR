"""Motion plates for data-driven printing techniques, sharing one title layout and clock.

Only draws captions saved while the five fixed media existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
from .precision_vector import fmt
from .web_theme import WebThemeDocument
from .precision_paint import FACES
from .art_medium import KEYS, TOOLS
import re


def _draw(r,c):
    if r['kind'] not in TOOLS[r['medium']]:
        raise ValueError('绘画媒介与图形不符')
    if r['medium'] in ('pixel','voxel'):
        from .grid_print import draw
    elif r['medium']=='ink':
        from .brush_print import draw
    else:
        from .stage_print import draw
    return draw(r,c)


def _set(row,c):
    k=row['medium']
    l,m,d,e,a=(c[n] for n in ('light','metal','deep','energy','accent'))
    # An open field of energy, independent of the main illustration.
    if k in ('voxel','pixel'):
        if k=='pixel':
            # Integer particle chain along a spell trajectory. The stream
            # leaves the centre open for the object held by the actor.
            clouds=[]
            from math import sin
            for side in (-1,1):
                chain=[]
                for j in range(25):
                    x=side*(104+9*j)
                    y=round((60*sin(j/6+row['curve']*2)+j*2-15)/8)*8
                    r=4*(1+(j+row['seed'])%3)
                    chain.append(f'M{x} {y}h{r}v{r}h-{r}Z')
                for ix,color in enumerate([a,e,l]):
                    clouds.append(f'<path d="{"".join(chain[ix::3])}" fill="{color}" stroke="{d}" stroke-width="2"/>')
            return ''.join(clouds)
        # Step-pyramid fragments: visible top, then two separate side values.
        fragments=[]
        for j in range(4):
            x=169+j*44
            y=75-j*15
            fragments.append(f'M{x} {y}l18 -9 18 9 -18 9ZM{x} {y+3}l16 8v15l-16 -8Z')
        shards=''.join(fragments)
        pitch=10
        bits=[]
        for i in range(18):
            x=103+i*17
            y=44+int(24*row['curve']*((i%6)-3)/3)
            s=pitch if i%3 else pitch*2
            bits.append(f'M{x} {y}h{s}v{s}h-{s}Z')
        line=f'<path fill="{a}" d="{shards}" stroke="{d}" stroke-width="3"/><path fill="{e}" d="{"".join(bits[1::3])}"/>'
    elif k=='pop':
        line=(f'<path fill="{d}" d="M64 13L369 -94 294 -26 428 -37 146 82 188 36 60 79Z"/>'
              f'<path fill="{e}" d="M122 28L313 -63 251 -9 364 -18 196 51 227 19Z"/>'
              f'<path fill="{a}" d="M212 69l125 -40 -36 27ZM254 -70l14 -42 14 4 -13 34ZM309 -98l37 -27 5 10 -35 30Z"/>')
    elif k=='tide':
        wave=round(92*row['curve'])
        line=(f'<path d="M38 97 C154 122 212 {-48-wave} 314 23 Q341 61 291 75 Q322 14 264 42 C168 117 148 132 38 97Z" fill="{m}" stroke="{l}" stroke-width="2"/>'
              f'<path d="M67 102Q145 125 223 52T387 29M68 110Q176 148 244 56T348 65" fill="none" stroke="{a}" stroke-width="3"/>'
              f'<path d="M128 99Q284 -42 322 36Q271 6 204 78Z" fill="{e}"/>'
              f'<path d="M205 -44Q228 -3 205 -1Q186 -4 205 -44M339 30Q364 74 341 73Q320 70 339 30" fill="{e}" stroke="{l}" stroke-width="2"/>'
              f'<circle cx="252" cy="-19" r="12" stroke="{l}" stroke-width="3" fill="none"/>')
    else:
        line=f'<path d="M185 29Q307 -12 409 11Q349 3 282 32L355 16Q259 58 124 46Z" fill="{d}" opacity=".6"/>'
    return ''.join(f'<g transform="scale({j*row["spread"]:.2f} 1)">{line}</g>' for j in [1,-1])


def _plates(row,c):
    second=row['support']
    shape=_draw(row,c)
    primary=''.join(f'<g class="ax-{key}">{shape[key]}</g>' for key in ('main','accent','detail'))
    xshift=0
    diagonal=row.get('arrangement')=='diagonal'
    accessory=''
    if second!='none':
        side=row['side']*(-1 if diagonal else 1)
        support=_draw(dict(row,kind=second,variant=(row['variant']+1)%4),c)
        xshift=(-119 if diagonal else -85)*side
        accessory=(f'<g transform="translate({(169 if diagonal else 143)*side} {(-42 if diagonal else 41)}) scale({.84 if diagonal else .69})">'
                   f'<g class="ax-companion">{"".join(support.values())}</g></g>')
    angle=row['angle']
    if diagonal and row['medium']=='ink':
        angle=-24 if angle>=0 else 20
        xshift=-54
    art=(f'<g transform="translate({xshift} 0) rotate({fmt(angle)}) scale({fmt(row["width"])} 1)">'
         f'<g class="ax-actor">{primary}</g></g>')
    return ('<svg class="ax-print" viewBox="-600 -240 1200 480">'
            '<g class="ax-wing">'+_set(row,c)+'</g>'+art+accessory+'</svg>')


def _type(row,style):
    k=row['medium']
    grid=k in ('pixel','voxel')
    ink=k=='ink'
    pop=k=='pop'
    l,m,d,e,a=(style[n] for n in ('light','metal','deep','energy','accent'))
    size=style['size']
    if grid:size=154
    if ink:size=148
    if pop:size=134
    family=FACES[style['face']]
    wt=900 if style['face']=='black' else 400
    plate=('<div class="mg-title"><div class="mg-type">'
           '<div class="ax-echo" aria-hidden="true">{{words}}</div>'
           '<div class="mg-outline" aria-hidden="true">{{words}}</div>'
           '<div class="mg-main" data-semantic-text="true">{{words}}</div>'
           '<div class="ax-sheen" aria-hidden="true">{{words}}</div>'
           '</div><div class="mg-sub">{{translation}}</div></div>')
    edge=9 if grid or pop else 4
    face=e if pop else l
    css=f"""
.mg-scene{{position:absolute;inset:0;isolation:isolate;--unit:min(.092593vh,.052084vw);--top:74%;--lift:-192;--extent:1}}
.mg-rig{{position:absolute;left:50%;top:calc(var(--top) + var(--lift)*1em);font-size:calc(var(--unit)*var(--extent));height:480em;width:1200em;transform:translate(-50%,-50%)}}
.ax-print{{position:relative;display:block;width:100%;height:100%;overflow:visible}}
.mg-title{{position:absolute;top:var(--top);left:4%;width:92%;text-align:center;transform:translateY(-50%);font:var(--wt-weight) min(var(--wt-size),7.7vw)/1.16 var(--wt-font);letter-spacing:var(--wt-spacing)}}
.mg-type{{position:relative;height:2.5em;transform:skewX({fmt(style['tilt'])}deg)}}
.mg-type:has(.wt-w:nth-child(13)){{font-size:min(4.15vw,1em);letter-spacing:.025em;height:3.05em}}
.mg-type:has(.wt-w:nth-child(13)) [data-caption-text]{{width:100%!important;max-width:100%!important}}
.mg-type>div{{width:100%;height:100%;position:absolute;inset:0;align-content:center;text-align:center;line-height:1.16}}
.mg-type .wt-w{{display:inline-block;paint-order:stroke fill}}
.mg-outline{{color:{d};-webkit-text-stroke:calc(var(--unit)*{edge*2}) {d};paint-order:stroke fill;text-shadow:0 .045em {d}}}
.mg-main .wt-w{{color:{face};-webkit-text-stroke:0;text-shadow:none}}
.ax-echo{{color:{a};-webkit-text-stroke:.06em {d};paint-order:stroke fill}}
.ax-sheen{{color:white;-webkit-mask-image:linear-gradient(110deg,transparent 45%,white 49%,transparent 52%);-webkit-mask-size:240% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}}
.mg-sub{{position:absolute;top:80%;width:100%;text-align:center;font-size:.4em;color:{l};text-shadow:0 2px 3px {d};-webkit-text-stroke:.1em {d};paint-order:stroke fill}}
.mg-sub:empty{{display:none}}
"""
    if grid:
        css=css[:css.index('.ax-sheen{')]+css[css.index('.mg-sub{'):]
        css+=f"""
.ax-print{{shape-rendering:crispEdges;image-rendering:pixelated}}
.mg-type .wt-w{{-webkit-font-smoothing:none}}
.mg-outline{{text-shadow:0 .06em {d},.06em .06em {d},.06em .12em {m},.09em .14em {d}}}
.mg-main .wt-w{{text-shadow:0 .045em {m}}}
.ax-sheen{{color:{'white' if k=='voxel' else e};clip-path:inset(0 100% 0 0)}}
"""
    else:
        css+=f'.mg-type .wt-w:nth-child({style["stress"]}){{font-size:{1.23 if ink else 1.13}em;vertical-align:-.04em;line-height:1}}'
        if pop:
            css+=f"""
.mg-type{{transform:rotate(-5deg) skewX(-13deg)}}
.mg-outline{{text-shadow:.08em .05em {d},.1em .1em {a},.15em .1em {d}}}
.mg-main .wt-w{{background:linear-gradient(175deg,{l} 0% 30%,{e} 31% 75%,{l} 76%);-webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.ax-actor{{filter:drop-shadow(6px 7px 0 {d})}}
"""
        elif ink:
            css+=f"""
.mg-type{{transform:rotate(-6deg) skewX(-5deg)}}
.mg-outline{{-webkit-text-stroke:.05em {d};text-shadow:.016em .025em {d},0 .04em .07em {d}}}
.mg-main .wt-w:nth-child(even){{vertical-align:.09em}}
.mg-type .wt-w:nth-child(even){{vertical-align:.09em}}
.mg-main .wt-w{{background:repeating-linear-gradient(162deg,{l} 0 10px,{m} 10px,{l} 11px,{l} 15px);-webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.ax-actor{{filter:drop-shadow(0 0 1px {l})}}
"""
        else:
            css+=f"""
.mg-main .wt-w{{background:linear-gradient(172deg,{e} 8%,{l} 31%,white 48%,{e} 50%,{l} 72%,{a} 75%,{l} 84%);-webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.mg-outline{{text-shadow:0 .035em .019em {d},0 0 .125em {e},0 0 .28em {m}}}
.ax-actor{{filter:drop-shadow(0 4px 2px {d}) drop-shadow(0 0 6px {e})}}
"""
    appearance=dict(fontFamily=family,fontSize=size,fontWeight=wt,color=l,strokeColor=d,strokeWidth=edge,letterSpacing=style['spacing'])
    return plate,css,appearance

def _lights(k,style):
    e,a,l,d=[style[n] for n in ('energy','accent','light','deep')]
    m=style['metal']
    css="""
.ax-field,.ax-bloom,.ax-streak{position:absolute;inset:0;margin:auto;pointer-events:none}
.ax-field::before,.ax-field::after,.ax-streak::after,.ax-bloom::before,.ax-bloom::after{content:"";position:absolute;inset:0;margin:auto}
"""
    if k in ('pixel','voxel'):
        css+=f"""
.ax-field{{width:642em;height:170em;border:8em dashed {a}82;clip-path:polygon(0% 0%,17% 0%,17% 43%,83% 43%,83% 0%,100% 0%,100% 100%,85% 100%,85% 66%,15% 66%,15% 100%,0% 100%)}}
.ax-field::before{{width:610em;height:124em;border:6em solid {e}}}
{'' if k=='voxel' else f'.ax-bloom{{width:36em;height:36em;background:{l};box-shadow:-54em 0 {e},54em 0 {e},0 54em {e},0 -54em {e},100em 0 {a},-100em 0 {a},0 -102em {a},0 102em {a}}}'}
.ax-streak{{width:620em;height:14em;background:{l};box-shadow:0 -28em {e},0 28em {a};clip-path:polygon(0 0,56% 0,56% 30%,100% 30%,100% 100%,17% 100%,17% 65%,0 65%)}}
"""
    elif k=='pop':
        css+=f"""
.ax-field{{width:840em;height:360em;background:radial-gradient({l} 29%,transparent 31%) 0 0/13em 13em;mask-image:radial-gradient(ellipse closest-side,black 55%,transparent);opacity:.55}}
.ax-field::before{{background:linear-gradient(-35deg,transparent 32%,{a} 33% 44%,transparent 44% 58%,{e} 58% 66%,transparent 66%)}}
.ax-bloom{{width:850em;height:24em;background:#FF5A12}}
.ax-streak{{width:520em;height:220em;background:repeating-linear-gradient(0deg,{a}99 0 3em,transparent 4em 11em);-webkit-mask-image:linear-gradient(0deg,transparent,black 50%,transparent)}}
"""
    elif k=='ink':
        css+=f"""
.ax-field{{visibility:hidden}}
.ax-field::before{{width:72%;height:80%;border-radius:50%;border-bottom:9em solid {m}80;transform:rotate(-18deg)}}
.ax-bloom{{width:340em;height:270em;border-radius:50%;border:8em solid {d};border-bottom:30em solid {d};border-left-color:transparent;transform:rotate(-14deg)}}
.ax-streak{{width:930em;height:25em;background:linear-gradient(90deg,transparent,{l} 27%,white,{a},transparent);clip-path:polygon(0 52%,67% 0,100% 2%,36% 83%,4% 99%)}}
"""
    else:
        css+=f"""
.ax-field{{width:1020em;height:530em;background:radial-gradient(ellipse closest-side,{e}78,{m}5e 54%,transparent)}}
.ax-field::after,.ax-field::before{{width:470em;height:500em;background:linear-gradient(transparent,{l}68 28%,{e}39 61%,transparent);clip-path:polygon(44% 0,56% 0,93% 100%,8% 100%);transform:translateX(-175em) rotate(37deg)}}
.ax-field::after{{transform:translateX(175em) rotate(-37deg)}}
.ax-bloom{{width:676em;height:350em;border-radius:50%;border:5em solid {a};box-shadow:0 0 15em {e},inset 0 0 38em {e}}}
.ax-streak{{width:690em;height:142em;border-bottom:4em solid {l};border-radius:50%;filter:drop-shadow(0 0 6em {e})}}
.ax-streak::after{{width:125em;height:90em;top:136em;background:radial-gradient(ellipse closest-side,white,{e}91 32%,transparent)}}
"""
    return css


def _finish(row,style):
    """Different motion materials, not an interchangeable HUD under every subject."""
    k=row['medium']
    l,m,d,e,a=(style[n] for n in ('light','metal','deep','energy','accent'))
    if k=='pixel':
        return f"""
.ax-field{{border:0;clip-path:none;width:12em;height:12em;box-shadow:200em -40em {a},194em -40em {a},200em -48em {a},200em -32em {a},-185em 37em {l},-194em 37em {l},-177em 37em {l},-185em 28em {l},-185em 46em {l}}}
.ax-field::before{{border:0}}
.mg-main .wt-w{{text-shadow:0 .053em {e},.036em .08em {d}}}
.mg-outline{{text-shadow:0 .1em {d},.05em .1em {m},0 .15em {d},-.06em .05em {d}}}
.ax-streak{{height:8em;width:308em;box-shadow:none}}
"""
    if k=='voxel':
        return f"""
.ax-field{{width:584em;height:232em;border-style:solid;border-width:7em;border-color:{a}bf;clip-path:polygon(0% 0%,14% 0%,14% 35%,86% 35%,86% 0%,100% 0%,100% 100%,85% 100%,85% 65%,15% 65%,15% 100%,0% 100%)}}
.ax-field::before{{width:514em;height:184em;border-color:{l}82}}
.mg-outline{{text-shadow:0 .06em {d},0 .11em {m},.042em .13em {d},.042em .17em {d}}}
.mg-main .wt-w{{text-shadow:0 .054em {m},.01em .08em {d}}}
 .ax-streak{{width:312em;height:17em;background:{a};clip-path:polygon(0% 20%,20% 20%,20% 0%,34% 0%,34% 45%,65% 45%,65% 0%,79% 0%,79% 20%,100% 20%,100% 88%,0% 88%)}}
"""
    if k=='tide':
        return f"""
.ax-print{{filter:drop-shadow(0 3em 2em {d}c0) drop-shadow(0 0 9em {e}81)}}
.ax-main{{filter:brightness(1.08)}}
.ax-wing{{filter:drop-shadow(0 0 4em {e})}}
.mg-main .wt-w{{background-image:linear-gradient(171deg,{a} 9%,white 34%,{e} 50%,{m} 51%,{l} 66%,white 81%,{a})}}
.ax-streak::before{{content:"";position:absolute;top:130em;left:10%;width:80%;height:7em;background:radial-gradient(ellipse,{a},transparent 68%)}}
"""
    if k=='pop':
        return f"""
.ax-streak{{height:42em;background:repeating-linear-gradient(0deg,{l}dc 0 2em,transparent 2em 6em)}}
.ax-actor{{filter:drop-shadow(8px 6px 0 {d}) drop-shadow(-4px -4px 0 {l})}}
.mg-type .wt-w:nth-child(2n){{vertical-align:.04em}}
.mg-type .wt-w:nth-child(3n){{vertical-align:-.05em}}
.ax-echo{{color:{a};text-shadow:8px -4px 0 {e}}}
"""
    return f"""
.ax-field{{width:794em;height:476em;background:radial-gradient(ellipse 43% 46% at 48% 52%,{l}7a,{m}19 64%,transparent)}}
.ax-field::before{{border:none}}
.mg-main .wt-w{{background-image:repeating-linear-gradient(153deg,{l} 0 17px,{m} 18px,{l} 19px,{l} 25px)}}
.ax-actor{{filter:drop-shadow(0 0 1.5px {l}) drop-shadow(1px 1px 1px {d})}}
.ax-echo{{color:{a}}}
"""


def compile_print(idea,row,style,score):
    from .art_medium import drawing
    row=drawing(row,row['medium'])
    k=row['medium']
    colors={n:style[n] for n in KEYS}
    if not all(isinstance(c,str) and re.fullmatch('#[0-9A-Fa-f]{6}',c) for c in colors.values()):
        raise ValueError('无效的印刷色板')
    l,m,d,e,a=(style[n] for n in ('light','metal','deep','energy','accent'))
    title,css,look=_type(row,style)
    from .title_space import environment_svg, layout_css, accents
    variant=' ax-grid ax-grain' if k=='pixel' else ' ax-grid ax-block ax-mass' if k=='voxel' else ''
    html=(f'<div class="mg-scene mg-crown ax-layout ax-layout-{row["composition"]}{variant}"><div class="mg-rig">'
          '<div class="ax-field"></div><div class="ax-bloom"></div>'+environment_svg(row,style,_draw)
          +'<div class="ax-streak"></div></div>'+title+'</div>')
    css+=_lights(k,style)+_finish(row,style)+layout_css(row,style)
    if k in ('pop','ink'):
        from .graphic_finish import css as graphic_css
        css+=graphic_css(row,style)
    if style.get('study'):
        css+='.ax-streak,.ax-field,.ax-bloom{visibility:hidden}'
    tracks=[]
    def add(sel,phase,beg,end,pose,goal,ease='power2.out',**opts):
        tracks.append({'selector':'.'+sel,'phase':phase,'start':beg,'end':end,
                       'from':pose,'to':goal,'ease':ease,**opts})

    grid=k in ('pixel','voxel')
    hard=grid or k=='pop'
    sign=score['direction']
    beat=score['ignition']
    pulse=score['pulseMs']
    sharp='steps(8)' if grid else 'expo.out'
    cycle='steps(12)' if grid else 'sine.inOut'
    def hold(s,f,t,ms,loop=True):
        add(s,'breathe',0,1,f,t,cycle if loop else 'none',durationMs=ms,yoyo=loop,sustain=True)
    def home(state):
        return {key:1 if key.startswith('scale') or key=='opacity' else 0 for key in state}

    # Opening and assembly live in different subwindows. Each material has
    # its own attack, rest and release. No playback time outside the cue.
    add('ax-field','build',0,.27,dict(opacity=0,scaleX=.07),dict(opacity=.88,scaleX=1),sharp)
    add('ax-bloom','build',.015,beat-.08,dict(opacity=0,scaleX=.09,scaleY=.06),
        dict(opacity=.95,scaleX=1,scaleY=1),sharp)
    add('ax-bloom','build',beat-.08,beat+.31,dict(opacity=.95,scaleX=1,scaleY=1),
        dict(opacity=0,scaleX=1.52,scaleY=1.39),sharp)
    centered='50% 50%'
    poses={'ink':dict(x=-164*sign,y=59,rotation=-24),'pixel':dict(y=-94,scaleX=.21,scaleY=.21),
           'voxel':dict(y=-178),'tide':dict(y=60,rotation=-25,scaleX=.57,scaleY=.66),
           'pop':dict(x=-280*sign,skewX=-27,scaleX=1.55)}
    if k=='tide':
        poses['tide']=dict(y=-84,rotation=-9,scaleX=.92,scaleY=.92)
    pose=poses[k]
    add('ax-actor','build',.26 if k=='tide' else .11,beat+(.36 if k=='tide' else .17),dict(opacity=0,transformOrigin=centered,**pose),
        dict(opacity=1,transformOrigin=centered,**home(pose)),sharp if hard else 'back.out')
    if k=='voxel':
        add('ax-main','build',.12,beat+.25,dict(clipPath='inset(100% 0% 0% 0%)'),dict(clipPath='inset(0% 0% 0% 0%)'),'steps(7)')
    elif k=='ink':
        add('ax-main','build',.12,beat+.18,dict(clipPath='inset(0% 100% 0% 0%)'),dict(clipPath='inset(0% 0% 0% 0%)'),'power2.out')
    add('ax-accent','build',.22,beat+.34,dict(opacity=0,x=sign*116,y=-34),
        dict(opacity=1,x=0,y=0),sharp)
    add('ax-detail','build',beat-.07,.82,dict(opacity=0,scaleX=.1),dict(opacity=1,scaleX=1),sharp)
    add('ax-wing','build',.19,.7,dict(opacity=0,scaleX=.09),dict(opacity=1,scaleX=1),sharp)
    if 'class="ax-companion"' in html:
        add('ax-companion','build',beat-.13,.82,dict(y=-183,opacity=0),dict(y=0,opacity=1),sharp)
        hold('ax-companion',dict(y=0),dict(y=-22),pulse+211)
        add('ax-companion','resolve',.23,.83,dict(opacity=1,x=0),dict(opacity=0,x=140),sharp)
    add('ax-streak','build',.04,beat,dict(x=-250,rotation=0 if grid else -24,scaleX=.09,opacity=0),
        dict(x=0,rotation=0 if grid else -9,scaleX=1,opacity=.91),sharp)
    add('ax-streak','build',beat,.79,dict(opacity=.91),dict(opacity=.28),sharp)
    stagger=dict(amountMs=193,order='forward' if sign>0 else 'reverse')
    letter=dict(y=104) if grid else (dict(x=-150*sign,skewX=-25) if k=='pop' else dict(y=48,x=-40*sign,rotation=11*sign))
    add('mg-type','build',beat-.12,beat+.03,dict(opacity=0),dict(opacity=1))
    for group in ('mg-main','mg-outline'):
        add(group+' .wt-w','build',beat-.07,.94,dict(opacity=0,**letter),dict(opacity=1,**home(letter)),sharp,stagger=stagger)
        add(group+' .wt-w','resolve',.16,.87,dict(opacity=1,y=0,scaleY=1),
            dict(opacity=0,y=-55 if k!='voxel' else 124,scaleY=.16),'steps(7)' if grid else 'power3.in',
            stagger=dict(amountMs=157,order='reverse'))
    add('ax-echo','build',beat-.09,beat+.07,dict(x=135,opacity=0),dict(x=46,opacity=.86),sharp)
    add('ax-echo','build',beat+.07,.96,dict(x=46,opacity=.86),dict(x=0,opacity=0),sharp)
    add('mg-sub','build',.5,.91,dict(opacity=0),dict(opacity=1))
    add('mg-sub','resolve',0,.28,dict(opacity=1),dict(opacity=0))
    if grid:
        # A quantised horizontal glint lights a row of glyphs at a time.
        css+='.ax-sheen{clip-path:inset(46% 0% 46% 0%)}'
        hold('ax-sheen',dict(y=-50,opacity=.58),dict(y=50,opacity=.2),pulse)
    else:
        hold('ax-sheen',{'--caption-sheen':0},{'--caption-sheen':100},pulse,False)
    add('ax-sheen','resolve',0,.14,dict(scaleX=1),dict(scaleX=0),sharp)
    hold('ax-field',dict(scaleY=1),dict(scaleY=.71),pulse+50)
    hold('ax-wing',dict(y=0),dict(y=-28 if k!='ink' else 20),pulse-180)
    hold('ax-detail',dict(opacity=1,x=0),dict(opacity=.22,x=46 if k=='ink' else 5),pulse*.47)
    hold('ax-accent',dict(y=0),dict(y=-12 if k!='pop' else 8),pulse*.63)
    if k=='pop':
        hold('ax-actor',dict(rotation=0),dict(rotation=-4),pulse*.64)
        hold('ax-streak',dict(y=-116),dict(y=116),940,False)
    elif grid:
        hold('ax-actor',dict(y=0),dict(y=-20),pulse*.72)
        hold('ax-streak',dict(y=111),dict(y=-106),pulse)
    elif k=='ink':
        hold('ax-actor',dict(rotation=0),dict(rotation=-7),pulse+200)
        hold('ax-streak',dict(y=-21),dict(y=57),pulse-200)
        hold('ax-main',dict(scaleX=1),dict(scaleX=.91),pulse+550)
    else:
        hold('ax-actor',dict(rotation=0,y=0),dict(rotation=5,y=-22),pulse+181)
        hold('ax-streak',dict(y=-28),dict(y=23),pulse-300)
    add('ax-bloom','resolve',0,.42,dict(scaleX=1.5,scaleY=1.5,opacity=0),dict(scaleX=1,scaleY=1,opacity=.7),'power2.in')
    add('ax-bloom','resolve',.42,.87,dict(opacity=.7,scaleY=1),dict(opacity=0,scaleY=.01),sharp)
    if k=='pop':
        add('ax-main','breathe',0,1,dict(x=0),dict(x=6),'steps(2)',durationMs=360,sustain=True,yoyo=True)
        add('ax-detail','resolve',.04,.6,dict(y=0),dict(y=41),'steps(3)')
        add('ax-actor','resolve',.04,.43,dict(skewX=0),dict(skewX=-25),'steps(5)')
        add('ax-actor','resolve',.43,.66,dict(skewX=-25),dict(skewX=30),'steps(2)')
    if k=='pixel':
        hold('ax-wing',dict(x=0),dict(x=29),pulse*.57)
        add('ax-actor','resolve',.12,.69,dict(clipPath='inset(0% 0% 0% 0%)'),
            dict(clipPath='inset(0% 0% 100% 0%)'),'steps(9)')
    if k=='voxel':
        hold('ax-main',dict(y=0),dict(y=-11),pulse*.41)
        add('ax-main','resolve',.14,.81,dict(clipPath='inset(0% 0% 0% 0%)'),
            dict(clipPath='inset(99% 0% 0% 0%)'),'steps(7)')
    if k=='voxel' and 'class="ax-companion"' in html:
        add('ax-companion','breathe',0,1,dict(rotation=0,transformOrigin='15% 85%'),
            dict(rotation=29*row['side'],transformOrigin='15% 85%'),'steps(5)',sustain=True,durationMs=580,yoyo=True)
    if k=='tide':
        hold('ax-caustic',dict(strokeDashoffset=0),dict(strokeDashoffset=-600),2400,False)
        for i,span in enumerate((874,1330,1720)):
            hold('ax-scint'+str(i),dict(opacity=.16),dict(opacity=1),span)
        if row['kind']=='chapeau':
            hold('ax-gild',dict(strokeDashoffset=0),dict(strokeDashoffset=-300),1760,False)
        hold('ax-field',dict(skewX=-11),dict(skewX=11),2180)
        add('ax-wing','resolve',.06,.93,dict(clipPath='inset(0% 0% 0% 0%)'),
            dict(clipPath='inset(0% 0% 0% 100%)'),'power2.inOut')
    if k=='ink':
        hold('ax-accent',dict(rotation=0,transformOrigin='17% 75%'),dict(rotation=-8,transformOrigin='17% 75%'),pulse*.72)
        add('ax-accent','resolve',.04,.65,dict(x=0),dict(x=256*sign),'expo.in')
    add('ax-actor','resolve',.18,.94,dict(opacity=1,scaleX=1,scaleY=1,x=0),
        dict(opacity=0,scaleX=.03 if hard else 1.23,scaleY=.08,x=119*sign), 'steps(8)' if grid else 'power3.in')
    add('ax-field','resolve',.11,.92,dict(opacity=.88),dict(opacity=0))
    add('ax-wing','resolve',.21,.92,dict(opacity=1,scaleX=1),dict(opacity=0,scaleX=1.47),sharp)
    add('ax-streak','resolve',.06,.49,dict(opacity=.28,scaleX=1),dict(opacity=1,scaleX=1.34))
    add('ax-streak','resolve',.49,.91,dict(opacity=1,scaleX=1.34),dict(opacity=0,scaleX=.02),sharp)
    add('ax-echo','resolve',.04,.46,dict(x=0,opacity=0),dict(x=-66,opacity=.82),sharp)
    add('ax-echo','resolve',.46,.85,dict(x=-66,opacity=.82),dict(x=168,opacity=0),sharp)
    add('mg-type','resolve',.37,.93,dict(opacity=1),dict(opacity=0))
    accents(add,row,score)
    if k in ('ink','pop'):
        from .graphic_finish import motion
        motion(row,add,hold)
    # Freeze landed scenery. Authored optical tracks use distinct selectors.
    if k!='pixel' or style.get('settled'):
        solid={'.ax-actor','.ax-wing','.ax-detail','.ax-companion','.ax-accent','.ax-main','.ax-print'}
        if k=='tide':
            solid.update(('.ax-glow','.ax-streak'))
        tracks[:]=[t for t in tracks if not (t['phase']=='breathe' and t['selector'] in solid)]
    if k=='tide':
        for t in tracks:
            if t['phase']=='resolve' and t['selector'] in ('.ax-actor','.ax-companion','.ax-wing') and 'opacity' in t['to']:
                t.update({'from':dict(y=0,opacity=1),'to':dict(y=-34 if t['selector']=='.ax-actor' else 14,opacity=0),'ease':'sine.inOut'})
            if t['phase']=='build' and t['selector']=='.ax-companion':
                t.update({'from':dict(y=40,opacity=0),'ease':'sine.out'})
    if k in ('voxel','pop'):
        from .motion_choreography import sequence, audit
        tracks.clear()
        sequence(add,row,score)
        audit(tracks,k,score['build'])
        if k=='voxel':
            css+='.ax-mass .ax-bloom,.ax-mass .ax-streak,.ax-mass .ax-field{display:none}'
    if k=='pixel':
        for track in tracks:
            if not track['ease'].startswith('steps('):track['ease']='steps(6)'
            # Keep hard semantic text and its ink at full coverage. Reveal
            # and break-up are performed by grid tiles, never opacity ramps.
            if track['selector'] in ('.mg-type','.mg-main .wt-w'):
                for target in ('from','to'):
                    if 'opacity' in track[target]:track[target]['opacity']=1
                    if 'scaleY' in track[target]:track[target]['scaleY']=1
    motion=dict(version=4,runtime='gsap',buildMs=score['build'],resolveMs=score['resolve'],
                atmosphere=style['atmosphere'],tracks=tracks)
    return WebThemeDocument.from_dict(dict(name=idea['name'],concept=idea['design'],cueHtml=html,
        cueCss=css,stageHtml='',stageCss='',appearance=look,
        palette=dict(primary=e,text=l,background=d,secondary=m,accent=a),
        motionSpec=motion,notes=f'{k} · 分色版画 · {len(tracks)} 轨')).validate()
