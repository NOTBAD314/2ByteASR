"""Measured title environments. The painted forms follow type, not a fixed header.

Only draws captions saved while the five fixed media existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
from random import Random

# The first of each is what saved scenes without a layout are drawn with.
SPACES={'pixel':('altar','gate','terrace','skyline'), 'voxel':('ground','quarry','stack'),
        'tide':('corner','proscenium'), 'pop':('ripped','broadcast'), 'ink':('scroll','diagonal')}


def scheme(raw,mode):
    options=SPACES[mode]
    requested=raw.get('composition')
    return requested if requested in options else options[0]


def _squares(x,y,w,h):
    return f'M{x} {y}h{w}v{h}h-{w}Z'


def _stairs(row,c):
    rng=Random(row['seed'])
    gold=c['light']
    green=c.get('lumen','#47E487')
    pieces=[]
    def path(color,d):
        pieces.append(f'<path fill="{color}" d="{d}"/>')
    # Staggered masonry with alternating courses. The inscription uses
    # integer strokes and a seeded alphabet of broken, invented signs.
    for x in (-308,308):
        # A broken masonry arch frames the title, leaving the centre open.
        sign=1 if x<0 else -1
        n=row['density']+2
        if row['composition']=='gate':n+=3
        steps=''.join(_squares(x+sign*i*32-21,-70-i*21,44,32) for i in range(n))
        path('#183831',steps)
        seams=''.join(_squares(x+sign*i*32-21,-70-i*21,31,5) for i in range(n))
        path('#406156',seams)
    path('#0D1719','M-436 182v-42h56v-28H380v28h56v42Z')
    path('#384642',_squares(-374,119,748,55)+_squares(-414,155,828,22))
    path('#839384',_squares(-374,113,748,9)+_squares(-414,153,828,6))
    path('#182A27',_squares(-337,129,674,36))
    path('#114430',_squares(-328,131,656,30))
    grooves='';glyphs=''
    for i in range(26):
        x=-320+i*25
        glyphs+=_squares(x,135,4,20)+_squares(x+12,135+rng.randrange(2)*6,4,14)
        glyphs+=_squares(x+4,135+rng.randrange(3)*8,9,4)
        if i%2:grooves+=_squares(x-4,114,3,10)+_squares(x+5,167,3,9)
    path(green,glyphs)
    path('#101D1F',grooves)
    if row['composition']=='gate':
        path('#112322','M-423 -24v-111h57v-60h96v-35h153v21h-116v49h-100v80h-46v56ZM423 -24v-111h-57v-60h-96v-35H117v21h116v49h100v80h46v56Z')
        path('#367455','M-387 -109h22v-36h16v53h-38ZM387 -109h-22v-36h-16v53h38Z')
    for x in (-421,421):
        path('#10191A',f'M{x-46} 172v-120h8v-80h13v-16h50v16h13v80h8v120Z')
        path('#334841',_squares(x-30,-23,60,176))
        path('#526C5C',_squares(x-30,-23,8,176)+_squares(x-39,26,78,10))
        path('#193128',_squares(x-18,44,36,74))
        path(green,f'M{x-12} 64h8v-9h9v9h8v16h-9v12h-8V80h-8Z')
        path(gold,_squares(x-13,-35,27,8))
    return ''.join(pieces)


def _blocks(row,c):
    """A plain ledge of blocks under the title, or a low skyline of them: no signs, fire or masonry."""
    rng=Random(row['seed'])
    d,m,e,a=(c[k] for k in ('deep','metal','energy','accent'))
    lit,face,shade,edge,bits=[],[],[],[],[]
    tall=row['composition']=='skyline'
    for i in range(22):
        x=-440+i*40
        away=abs(i-10.5)/10.5
        rows=1+(round(away*away*(3+row['density']))+rng.randrange(2) if tall else (1 if away>.72 else 0))
        for j in range(rows):
            y=150-j*40
            edge.append(_squares(x-4,y-4,48,48))
            face.append(_squares(x,y,40,40))
            shade.append(_squares(x+30,y,10,40)+_squares(x,y+30,40,10))
            bits.append(_squares(x+6+rng.randrange(3)*6,y+16+rng.randrange(2)*6,8,6))
        lit.append(_squares(x,150-(rows-1)*40,40,10))
    return ''.join(f'<path fill="{color}" opacity="{alpha}" d="{"".join(paths)}"/>' for color,alpha,paths in
                   ((d,1,edge),(m,1,face),(d,.4,shade),(e,1,lit),(a,1,bits[::3])))


def _dust(row,c):
    rng=Random(row['seed']+7)
    chips=[_squares(-520+i*52+rng.randrange(3)*8,-150+rng.randrange(9)*24,8,8) for i in range(21) if not 7<i<13]
    return f'<path fill="{c["energy"]}" d="{"".join(chips[::2])}"/><path fill="{c["accent"]}" d="{"".join(chips[1::2])}"/>'


def _embers(row,c):
    green=c.get('lumen','#64F493')
    p=[]
    for x in (-421,421):
        # Discrete halos stack rectangular alpha steps. No blur kernels.
        for size,alpha in ((72,.09),(52,.16),(36,.28)):
            p.append(f'<path d="M{x-size} {-84-size}h{size*2}v{size*2}h{-size*2}Z" opacity="{alpha}" fill="{green}"/>')
        p.append(f'<path fill="#156850" d="M{x-32} -31v-50h12v-21h15v-48h13v31h12v27h14v47h-9v14Z"/>'
                 f'<path fill="{green}" d="M{x-23} -38v-29h9v-23h8v16h9v-45h9v37h10v35h-9v9Z"/>'
                 f'<path fill="#D7FFF1" d="M{x-9} -37v-17h7v-22h8v17h7v16h-8v6Z"/>')
    return ''.join(p)


def _ribbon(c):
    l,m,d,e,a=[c[k] for k in ('light','metal','deep','energy','accent')]
    return (f'<path d="M-534 50C-291 219 240 115 379 12Q502-78 514 29C496 -33 441 46 397 86C249 215-299 206-534 50Z" fill="{m}" stroke="{a}" stroke-width="3"/>'
            f'<path d="M-536 47C-149 248 281 124 393 0Q498-84 511 25C406-36 477 195-10 175C280 154 398 59 408 5C290 190-189 166-536 47Z" fill="{e}" stroke="{l}" stroke-width="2"/>'
            f'<path d="M-511 32C-291 220 328 200 410 -16 M-414 112Q-336 182-92 195 M62 190Q287 180 372 107" fill="none" stroke="{a}" stroke-width="3"/>'
            f'<path d="M-386 29Q-291 6-189 12Q-350 45-202 108L-280 100Z" fill="{d}" stroke="{a}" stroke-width="2"/>')


def _regalia(c):
    l,m,d,e,a=[c[k] for k in ('light','metal','deep','energy','accent')]
    pieces=[f'<path d="M-108 -81Q-72-78-92-141Q-51-82-47-142Q-19-96 0-162Q18-99 47-142Q51-82 92-141Q72-78 108-81L86 -51Q0 -36 -86 -51Z" fill="{m}" stroke="{a}" stroke-width="5"/>',
            f'<path d="M-86-60Q0-39 86-60M-67-62Q-49-91-47-134M-26-54L0-145L26-54M67-62Q49-91 47-134" fill="none" stroke="{a}" stroke-width="3"/>',
            f'<path d="M0-111L14-77 0-57 -14-77Z" fill="{e}" stroke="{l}" stroke-width="3"/>']
    for x,y in [(-94,-143),(-47,-143),(0,-164),(47,-143),(94,-143)]:
        pieces.append(f'<circle cx="{x}" cy="{y}" r="7" fill="{l}" stroke="{a}" stroke-width="3"/>')
    pieces.append(f'<path d="M-101 -73Q-35 -31 101 -73M-78 -68L-54 -96L-28 -60L0 -106L28 -60L54 -96L78 -68" fill="none" stroke="{a}" stroke-width="3"/>')
    return ''.join(pieces)


def _poster(c):
    d,e,a,l=(c[n] for n in ['deep','energy','accent','light'])
    bands=''.join(f'M{x} 93l-26 43h24l27 -43Z' for x in range(-502,513,50))
    return (f'<path fill="{d}" d="M-499-85L374-130 329-79 526-66 470 65 531 81 289 130 240 100 -528 146 -452 70 -558 64Z"/>'
            f'<path fill="{a}" d="M-526-64L-77-128 -107-96 391-130 390-119 -209-65ZM183 105L513 62 483 93Z"/>'
            f'<path fill="{e}" d="M-530-23L-405-85 -434-46 -334-61 -454-6 -424-34Z M361-46L544-122 496-66 588-92 453-13 481-54Z"/>'
            f'<g class="ax-tape"><path d="M-536 91H531v47H-536Z" fill="{e}"/><path fill="{d}" d="{bands}"/></g>'
            f'<path d="M-433-103h79m6 0h14m7 0h59M355 62h122m-17-13h39" stroke="{l}" stroke-width="6"/>')


def _pasteup(c,row):
    """A second print layout: folded slugs and crossed register tape, with open sky."""
    d,e,a,l=(c[n] for n in ['deep','energy','accent','light'])
    tape=''.join(f'M{x} 76l-17 32h22l17 -32Z' for x in range(-452,457,44))
    return (f'<g transform="rotate(8)"><path d="M-491 68H491V118H-491Z" fill="{d}"/>'
            f'<g class="ax-tape"><path d="M-484 76H484V108H-484Z" fill="{e}"/>'
            f'<path d="{tape}" fill="{d}"/></g></g>'
            f'<path d="M-467 24L-368-38 -330-18 -114-120 -176-60 270-138 387-93 342-53 461-32 277 53 321 100 -79 116 -121 85 -445 105 -401 65Z" fill="{d}" stroke="{l}" stroke-width="5"/>'
            f'<path d="M-378 81L-110 119 -36 104 -163 96 -421 69ZM50-105L302-182 279-132 201-100Z" fill="{a}"/>'
            f'<path d="M-280-70l63-87 -12 64 63 -38 -42 76ZM240 95l215-124 -47 69 108 -26 -161 92 49 -57Z" fill="{e}" stroke="{d}" stroke-width="7"/>'
            f'<path d="M-449 45L-351 -11M-465 23L-394 -15M134-90L237-120" stroke="{l}" stroke-width="6"/>')


def environment_svg(row,style,draw):
    """One of several spatial relationships. Never use subject names to build the stage."""
    if row['medium'] in ('ink','pop'):
        from .graphic_finish import svg
        return svg(row,style)
    if row['medium']=='voxel':
        from .voxel_finish import svg
        return svg(row,style)
    k=row['medium']
    c=style
    side=row['side']
    mirrored=row.get('arrangement')=='diagonal'
    if mirrored:side=-side
    kind=row['kind']
    prop=row['support']
    actor=draw(row,c)
    wing,detail='', ''
    companion=''
    dx,dy,zoom,angle=0,0,1,0
    if k=='pixel':
        plain=row['composition'] in ('terrace','skyline')
        wing=(_blocks if plain else _stairs)(row,c)
        detail=(_dust if plain else _embers)(row,c)
        dx,dy,zoom=side*337,94,.39
    elif k=='tide':
        wing=_ribbon(c)
        wing+='<path class="ax-caustic" d="M-511 32C-291 220 328 200 410 -16" stroke="#FFFFFF" stroke-width="5" stroke-dasharray="79 521" fill="none"/>'

        dx,dy,zoom=side*264,-110,.91
        if row['composition']=='proscenium':
            dx*=1.22
            dy=-65
            zoom=1.02
        if kind=='chapeau':
            # New trim follows the upper band. The old illustrated hat keeps its
            # original geometry for archived scenes that lack a title layout.
            actor['accent']+=_regalia(c)
            actor['accent']+='<path class="ax-gild" d="M-101 -73Q-35 -31 101 -73" fill="none" stroke="#FFFFF4" stroke-width="6" stroke-dasharray="45 255"/>'
        angle=side*9
        if prop!='none':
            companion=f'<g transform="translate({-side*374} 1) scale(.56)"><g class="ax-companion">{"".join(draw(dict(row,kind=prop),c).values())}</g></g>'
        for i,(x,y) in enumerate([(-425,-39),(-172,-99),(39,-132),(326,-73),(449,56),(-287,132),(162,141)]):
            fill=['#FFFFEA','#96F5FF','#DEACFF','#FFD8A3'][i%4]
            detail+=f'<path class="ax-scint{i%3}" d="M{x} {y-30}l5 25 26 5 -26 4 -5 25 -4 -25 -25 -4 25 -5Z" fill="{fill}" stroke="{c["light"]}" stroke-width="1"/>'
    if not companion and prop!='none' and k=='pixel':
        companion=f'<g transform="translate({-dx} 95) scale(.36)"><g class="ax-companion">{"".join(draw(dict(row,kind=prop),c).values())}</g></g>'
    art=''.join(f'<g class="ax-{p}">{actor[p]}</g>' for p in ('main','accent','detail'))
    # Keep scale on the static parents. GSAP owns the animated children.
    # Preserve the original markup at neutral scale for existing scenes.
    from .art_medium import scalar
    width=scalar(row.get('width'),1,.82,1.18)
    spread=scalar(row.get('spread'),1,.8,1.25)
    scale=str(zoom) if width==1 else f'{zoom*width:.5f} {zoom}'
    if spread!=1:
        wing=f'<g transform="scale({spread} 1)">{wing}</g>'
    vector=(f'<g class="ax-wing">{wing}</g><g transform="translate({dx} {dy}) rotate({angle}) scale({scale})"><g class="ax-actor">{art}</g></g>'
            +companion+f'<g class="ax-glow">{detail}</g>')
    return f'<svg class="ax-print" viewBox="-600 -240 1200 480">{vector}</svg>'


def layout_css(row,style):
    k=row['medium']
    l,m,d,e,a=[style[n] for n in ('light','metal','deep','energy','accent')]
    css=f"""
.mg-scene{{--ax-ink:{d};--ax-light:{l};--ax-metal:{m};--ax-energy:{e};--ax-accent:{a};--lift:-63}}
.ax-layout .mg-title{{margin-top:calc(-63 * var(--unit))}}
.ax-layout .ax-print{{overflow:visible;position:relative}}
.ax-layout .mg-sub{{top:87%}}
.ax-layout:has(.wt-w:nth-child(10)) .mg-rig{{margin-top:calc(-160 * var(--unit));font-size:calc(.65 * var(--unit))}}
.ax-layout:has(.wt-w:nth-child(10)) .mg-title{{margin-top:0}}
.ax-layout:has(.wt-w:nth-child(10)) .mg-type{{font-size:min(4vw,1em);letter-spacing:.015em;height:3.25em;transform:none}}
.ax-layout .ax-field,.ax-layout .ax-bloom,.ax-layout .ax-streak{{pointer-events:none}}
"""
    if k=='voxel':
        # Stone letters, grass, soil, ore and enchantment are separate roles.
        css+='.ax-block .ax-print{transform:translateZ(0)}.ax-block .ax-actor{filter:none}.ax-grid.ax-block{--ax-ink:#121719;--ax-light:#F3F4F2;--ax-metal:#93979F;--ax-energy:#555961;--ax-accent:#B4BBC2}'
    if k in ('pixel','voxel'):
        css+=f"""
.ax-grid .mg-type{{transform:none}}
.ax-grid .ax-field,.ax-grid .ax-streak{{visibility:hidden}}
.ax-grid .mg-title{{letter-spacing:.076em}}
.ax-grid .ax-print{{shape-rendering:crispEdges;image-rendering:pixelated}}
.ax-grid .ax-bloom{{background:{e};color:{a}}}
"""
    if k=='tide':
        css+=f"""
.ax-layout .mg-type{{transform:rotate(-4deg) skewX(-4deg)}}
.ax-layout .mg-main .wt-w{{color:{l};-webkit-text-fill-color:{l};background:none;text-shadow:0 .03em .01em {e}}}
.ax-layout .ax-sheen{{color:{a}}}
.ax-layout .ax-glow{{filter:drop-shadow(0 0 5px #9FF5FF) drop-shadow(0 0 8px #cc82ef)}}
.ax-layout .ax-field{{background:radial-gradient(ellipse closest-side,{m}91,{d}55 47%,transparent)}}
.ax-layout .mg-title{{letter-spacing:.095em}}
.ax-layout .ax-field{{width:1080em;height:490em;background:radial-gradient(ellipse closest-side,{d}dd,{m}98 48%,transparent 98%)}}
.ax-layout .ax-field::before,.ax-layout .ax-field::after{{background:linear-gradient(180deg,transparent,{l}70 24%,#c399ff55 41%,#6edcff52 55%,transparent 92%);height:524em}}
.ax-layout .ax-streak{{width:860em;height:221em;top:-48em}}
.ax-layout .mg-outline{{text-shadow:0 .04em 0 {d},0 .02em .06em {m},0 0 .13em {e}}}
.ax-layout .ax-glow{{filter:drop-shadow(0 0 6px {l})}}
"""
    if k=='pop':
        css+=f"""
.ax-layout .ax-print{{transform:rotate(-6deg)}}
.ax-layout .ax-field{{width:1160em;height:450em;background-size:15em 15em}}
.ax-layout .ax-streak{{width:1020em;height:120em}}
.ax-layout .mg-type{{transform:rotate(-6deg) skewX(-15deg)}}
.ax-layout .mg-main .wt-w{{font-weight:800}}
.ax-layout .ax-field::before{{transform:skewX(-20deg);opacity:.89}}
.ax-layout .ax-echo{{color:{a};text-shadow:8px -4px 0 {e}}}
 .ax-layout .mg-type{{font-size:min(1.12em,7.6vw);transform:rotate(-7deg) skewX(-16deg)}}
.ax-layout .mg-outline{{text-shadow:.07em .05em {d},.105em .09em {a},.15em .1em {d}}}
.ax-layout .mg-main .wt-w{{background-image:linear-gradient(166deg,{l} 0% 52%,{e} 53% 83%,{l} 84%)}}
"""
    if k=='ink':
        css+=f"""
.ax-layout .mg-type{{transform:rotate(-8deg) skewX(-6deg)}}
.ax-layout .ax-field{{height:410em}}
.ax-layout .ax-wing{{opacity:.82}}
.ax-layout .ax-streak{{width:1080em}}
"""
    return css


def accents(add,row,score):
    k=row['medium']
    discrete=k in ('pixel','voxel')
    ease='steps(7)' if discrete else 'expo.out'
    add('ax-glow','build',.13,.48,dict(opacity=0,scaleY=.09),dict(opacity=1,scaleY=1),ease)
    add('ax-glow','resolve',.09,.69,dict(opacity=1),dict(opacity=0),ease)
    if k=='pop':
        add('ax-tape','build',0,.49,dict(x=-545),dict(x=0),'steps(6)')
        add('ax-raster','breathe',0,1,dict(y=-50),dict(y=49),'steps(20)',durationMs=920,sustain=True,yoyo=True)
        add('ax-tape','resolve',.23,.88,dict(x=0),dict(x=480),'steps(5)')
    elif k=='ink':
        add('ax-glow','breathe',0,1,dict(x=-72),dict(x=50),'sine.inOut',durationMs=830,sustain=True,yoyo=True)
    elif discrete:
        add('ax-glow','breathe',0,1,dict(y=0,scaleY=1),dict(y=-12,scaleY=.86),
            'steps(4)',durationMs=360,sustain=True,yoyo=True)
    else:
        add('ax-glow','breathe',0,1,dict(rotation=-5,y=-11),dict(rotation=8,y=14),
            'sine.inOut',durationMs=1260,sustain=True,yoyo=True)
