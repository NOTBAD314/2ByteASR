"""Compose a self-contained transparent stage. No backdrop, video or blend inputs."""
import re

from .title_art import TITLE_FACES
from .precision_vector import number, fmt, vector_layers

FACES = {**TITLE_FACES,'serif':'Source Han Serif SC', 'black':'Source Han Sans SC Heavy',
         'slant':'Smiley Sans', 'narrow':'ZCOOL QingKe HuangYou', 'pixel':'Cubic 11',
         'sans':'Source Han Sans SC'}
ROLES = ('light','metal','energy','accent','deep')


def impact_lettering(style, rows):
    # A single-word display has no measured gap and therefore sits above
    # the title. Retain its cut face and timing when the layout changes.
    return (style.get('craft') is True and style.get('focus') is True and
            (style.get('layout')=='bridge' or any(row.get('kind')=='visor'
             for row in rows if isinstance(row,dict))))


def stage_effects(style, rows):
    effects=style.get('effects',[])
    if not isinstance(effects,list) or not all(k in ('aura','sparks','ray','core','echo','sheen') for k in effects):
        raise ValueError('effects 只能选择 aura、sparks、ray、core、echo、sheen')
    if style.get('craft') is True and style.get('focus') is True:
        if style.get('lighting') == 'pulse':
            return ['sheen', 'echo']
        # Keep the hand-drawn silhouette unoccluded. A blade of light on the
        # face replaces the large elliptical halo and the central starburst.
        return ['sheen']+(['echo'] if impact_lettering(style,rows) else [])+(['sparks'] if 'sparks' in effects else [])
    return effects


def _dock_depth(rows):
    """Lower edge in local SVG units. The shared clock still owns line fitting."""
    from math import radians, sin, cos
    from .precision_geometry import DEFAULTS
    from .precision_language import _bounds
    # Auxiliary arcs often have control points far below the actual curve.
    # Anchor to the named subject where available, not to their control hull.
    subjects=[row for row in rows if row.get('role')=='focus']
    depths=[]
    for row in subjects or rows:
        kind=row['kind']
        if row.get('opacity',1)<.35:
            continue
        angle=radians(row.get('angle',0))
        if kind=='path':
            x0,y0,x1,y1=_bounds(row)
            bottom=max(x*sin(angle)+y*cos(angle) for x in (x0,x1) for y in (y0,y1))
        elif kind in ('prism','ray') and row.get('n',1)==1:
            r=row.get('r',120)
            inner=row.get('inner',r*(.68 if kind=='prism' else .12))
            bottom=max(-inner*cos(angle),-r*cos(angle))+abs(row.get('width',20)*sin(angle))
        else:
            bottom=row.get('r',DEFAULTS.get(kind,(0,120))[1])
        depths.append(row.get('y',0)+bottom)
    return min(238,max(0,max(depths,default=100)))


def stage(rows, style):
    if not isinstance(style,dict):
        raise ValueError('需要字效色板')
    colors={key:style.get(key) for key in ROLES}
    if not all(isinstance(c,str) and re.fullmatch('#[a-fA-F0-9]{6}',c) for c in colors.values()):
        raise ValueError('色板需要五种六位十六进制颜色')
    light, metal, energy, accent, deep = colors.values()
    if style.get('face') not in FACES or style.get('layout') not in ('bridge','crown','halo'):
        raise ValueError('缺少字体或构图')
    layout=style['layout']
    tilt=fmt(number(style,'tilt',0,-18,18))
    weight=number(style,'edge',3,1,7)
    size=number(style,'size',96,58,142)
    gap=number(style,'spacing',5,-3,25)
    zoom=number(style,'zoom',1,.65,1.24)
    craft=style.get('craft') is True
    if craft and style['face'] not in TITLE_FACES:
        # These are display sizes. The clock still fits the actual caption,
        # including blank space left for a centred ornament in bridge layout.
        display_floor=120 if style['face'] in ('slant','narrow') else 112
        if layout=='bridge' and style['face']=='slant':
            display_floor=132
        size=max(size,display_floor)
        weight=max(weight,3.5)
        gap=max(gap,3)
    focus=craft and style.get('focus') is True
    bridge=impact_lettering(style,rows)
    if bridge:
        weight=max(weight,5)
        tilt=fmt(min(-4,max(-10,number(style,'tilt',-6,-18,18))))
    elif focus and style['face']=='serif':
        weight=min(weight,3)
        size=max(120,size)
    effects=stage_effects(style,rows)
    vector,features=vector_layers(rows,colors,refined='atmosphere' in style)
    # Reserve contrast for unfilled fine work at thumbnail size.
    luminous='matrix' in {r['kind'] for r in rows} and any(r['kind']=='compound' for r in rows)
    finish=style.get('finish','ink')
    angle=100+int(number(style,'angle',75,-80,160))
    pigments={
        'ink':f'color:{light};-webkit-text-fill-color:{light}',
        'silk':f'background:linear-gradient({angle}deg,{light} 18%,{metal} 62%,{light} 96%)',
        'metal':f'background:linear-gradient({angle}deg,{metal} 0%,{light} 28%,white 48%,{metal} 51%,{light} 82%,{accent})',
        'dots':f'background:radial-gradient(circle,{light} 38%,{metal} 54%,transparent 58%) 0 0/.071em .071em',
    }
    if finish not in pigments:
        raise ValueError('未知字面处理')
    if craft and finish=='metal':
        # A narrow horizon and a second, reflected edge, both in glyph space.
        # Keep the horizon across the x-height even for near-horizontal input.
        bevel=180+max(-32,min(32,angle-180))
        pigments['metal']=(f'background:linear-gradient({bevel}deg,{metal} 2%,{light} 24%,'
                           f'white 43%,{light} 49%,{metal} 50%,{metal} 55%,{light} 81%,'
                           f'white 84%,{energy} 94%,{accent})')
    if focus and finish in ('metal','silk'):
        if bridge:
            # An oblique cut, narrow dark lip and a second reflected facet.
            pigments[finish]=(f'background:linear-gradient(154deg,{metal} 6%,{light} 29%,white 45%,'
                              f'{deep} 46%,{energy} 48%,{energy} 64%,{light} 84%,{energy})')
        else:
            pigments[finish]=(f'background:linear-gradient(171deg,{metal} 1%,{light} 20%,white 41%,'
                              f'{metal} 43%,{light} 65%,{metal} 76%,{accent} 77%,{light} 78%,white 92%)')
    pigment=pigments[finish]
    if finish!='ink':
        pigment+=';-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent'

    def effect(key, markup):
        return markup if key in effects else ''
    variant=" mg-craft" if craft else ""
    if focus:
        variant+=" mg-focus"
    html=(f'<div class="mg-scene mg-{layout}{variant}"><div class="mg-rig">'
          +effect('aura','<div class="mg-aura"></div>')+'<div class="mg-hub">'+vector+'</div>'
          +effect('core','<div class="mg-core"></div>')+effect('sparks','<div class="mg-sparks"><i></i></div>')
          +effect('ray','<div class="mg-ray"></div>')+'</div><div class="mg-title"><div class="mg-type">'
          +effect('echo','<div class="mg-trail" aria-hidden="true">{{words}}</div>'
                         '<div class="mg-echo" aria-hidden="true">{{words}}</div>')
          +'<div class="mg-outline" aria-hidden="true">{{words}}</div>'
           '<div class="mg-main" data-semantic-text="true">{{words}}</div>'
          +effect('sheen','<div class="mg-glint" aria-hidden="true">{{words}}</div>')
          +'</div><div class="mg-sub">{{translation}}</div></div></div>')
    # No CSS from the model. All dimensions below are in 1080p design units.
    shadows=','.join(f'{fmt((i*137%859)-429)}em {fmt(i*i*47%280-140)}em {i%3}em '
                     f'{(i%4)*.4}em {light if i%3 else energy}' for i in range(1,33))
    bloom=effect('aura',f' drop-shadow(0 0 5em {energy}ab)')
    centered=','.join(['.mg-hub']+['.mg-'+k for k in ('aura','core','sparks','ray') if k in effects])
    text_layers='.mg-main,.mg-outline'+effect('echo',',.mg-trail,.mg-echo')+effect('sheen',',.mg-glint')
    css=f"""
.mg-scene{{position:absolute;inset:0;isolation:isolate;--unit:min(.092593vh,.052084vw);--top:74%;--lift:-184;--extent:{fmt(zoom)};--power:{energy};--body:{deep}}}
.mg-crown .mg-rig{{margin-top:calc(var(--unit)*-{fmt(.59*size+12)})}}
.mg-halo{{ --lift:-95 }}
.mg-rig{{font-size:calc(var(--unit)*var(--extent));position:absolute;width:1200em;height:480em;left:50%;top:calc(var(--top) + var(--lift)*1em);transform:translate(-50%,-50%);pointer-events:none}}
{centered}{{position:absolute;inset:0;margin:auto}}
.mg-hub{{filter:drop-shadow(0 2em 1.5em {deep}){bloom}}}
.mg-vector{{display:block;width:100%;height:100%;overflow:visible}}
.mg-title{{position:absolute;left:5%;width:90%;top:var(--top);text-align:center;transform:translateY(-50%);color:var(--wt-color);font:var(--wt-weight) min(var(--wt-size),7.35vw)/1.22 var(--wt-font);letter-spacing:var(--wt-spacing)}}
.mg-type{{position:relative;display:grid;align-items:center;height:2.55em;transform:skewX({tilt}deg)}}
{text_layers}{{position:absolute;left:0;width:100%;height:100%;align-content:center;text-align:center;line-height:1.22}}
.mg-outline{{color:{deep};-webkit-text-stroke:calc(var(--unit)*{fmt(weight*2)}) {deep};paint-order:stroke fill;text-shadow:0 .025em .042em {deep}}}
.mg-main .wt-w{{-webkit-text-stroke:0;{pigment};paint-order:stroke fill;text-shadow:none}}
.mg-main [data-caption-text]{{filter:drop-shadow(0 .018em .018em {deep}) drop-shadow(0 0 .06em {energy}61)}}
.mg-type .wt-w{{display:inline-block}}
.mg-sub{{position:absolute;top:calc(50% + var(--sub-gap,.79em)*2.35);left:5%;width:90%;font-size:.41em;letter-spacing:.15em;line-height:1.22;color:{light};overflow-wrap:anywhere;white-space:pre-wrap;text-shadow:0 .06em .08em {deep};-webkit-text-stroke:.11em {deep};paint-order:stroke fill}}
.mg-sub:empty{{display:none}}
"""
    if luminous:
        css+=f"""
.mg-main [data-caption-text]{{filter:drop-shadow(0 .03em .018em {deep}) drop-shadow(0 0 .092em {energy}b0)}}
.mg-hub{{filter:drop-shadow(0 2em 1em {deep}) drop-shadow(0 0 3em {energy}bd)}}
"""
        for i,row in enumerate(rows):
            if row['kind']=='matrix':
                css+=f'\n.mg-part{i}{{filter:drop-shadow(0 0 2px {accent}) brightness(1.5)}}'
    if 'aura' in effects:
        css+=f"""
.mg-aura{{width:1130em;height:450em;background:radial-gradient(ellipse,{light}30,{energy}26 21%,{energy}0d 46%,transparent 70%)}}
.mg-type::before{{content:"";position:absolute;inset:0;background:radial-gradient(ellipse closest-side,{energy}14,transparent 87%)}}
"""
    if 'sparks' in effects:
        css+=f"""
.mg-sparks{{width:1em;height:1em}}
.mg-sparks i{{display:block;width:2em;height:2em;background:{light};box-shadow:{shadows}}}
"""
    if 'core' in effects:
        css+=f"""
.mg-core{{width:215em;height:182em;background:radial-gradient(ellipse closest-side,{light}ff,{energy}77 18%,transparent 70%)}}
.mg-core::before,.mg-core::after{{content:"";position:absolute;inset:0;margin:auto;width:114%;height:2.4em;background:linear-gradient(90deg,transparent,{light},transparent);transform:rotate(-12deg)}}
.mg-core::after{{width:63%;transform:rotate(78deg)}}
"""
    if 'ray' in effects:
        css+=f"""
.mg-ray{{width:880em;height:10em;background:radial-gradient(ellipse closest-side,{light} 0%,{energy} 28%,transparent 100%);box-shadow:none}}
.mg-ray::after{{content:"";position:absolute;inset:-26em 26%;background:radial-gradient(ellipse closest-side,{light}bb,{energy}55,transparent)}}
"""
    if 'sheen' in effects:
        css+=f"""
.mg-glint{{color:white;-webkit-mask-image:linear-gradient(108deg,transparent 42%,#fff 50%,transparent 56%);-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0;filter:drop-shadow(0 0 .035em {light})}}
"""
    if 'echo' in effects:
        css+=f"""
.mg-trail{{color:transparent;-webkit-text-stroke:.018em {light};filter:drop-shadow(0 0 .04em {energy})}}
.mg-echo{{color:transparent;-webkit-text-stroke:.022em {energy};text-shadow:0 0 .1em {energy}}}
"""
    if craft:
        # Preserve the shared measured word boxes. Shadows on the silhouette
        # remain visible outside the clipped face, even for single-weight fonts.
        css+=f"""
.mg-craft .mg-hub{{filter:drop-shadow(0 2em 1em {deep}) drop-shadow(0 0 3em {energy}91)}}
.mg-craft .mg-outline{{text-shadow:0 .035em .012em {deep},0 .05em .06em {deep},0 0 .085em {energy}cf,0 0 calc((.11 + var(--caption-glow,0)*.12)*1em) {energy}ac}}
.mg-craft .mg-main [data-caption-text]{{filter:drop-shadow(0 .016em .009em {deep}) drop-shadow(0 0 .038em {energy}85)}}
"""
        if 'geo-trace' in vector:
            css+='.mg-craft .geo-trace{stroke-dasharray:100 100;stroke-linecap:round}\n'
        for i,row in enumerate(rows):
            if row['kind']=='visor':
                # A highlight travels under the inscription by thinning the
                # mesh; the lettering and the lens stay firmly attached.
                css+=f'''
.mg-craft .mg-part{i} .geo-detail{{-webkit-mask-image:linear-gradient(109deg,black 38%,#0003 47%,#0008 49%,#0003 50%,black 55%);-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}}
.mg-craft .mg-part{i} .geo-shell{{filter:brightness(var(--caption-brightness,1))}}
'''
        if 'core' in effects:
            css+='.mg-craft .mg-core{width:138em;height:128em}\n'
        if 'sheen' in effects:
            css+=f"""
.mg-craft .mg-glint{{-webkit-mask-image:linear-gradient(111deg,transparent 41%,#fff5 45%,white 48%,transparent 49%,#fff9 51%,transparent 57%);filter:drop-shadow(0 0 .064em {light})}}
"""
    if focus:
        if layout=='crown':
            # The main ascenders occupy ~half an em above the centre.
            # Keep the text clearance in design units, independent of rig zoom.
            css+=f"""
.mg-focus.mg-crown{{--lift:-{fmt(_dock_depth(rows))}}}
.mg-focus.mg-crown .mg-rig{{margin-top:calc(var(--unit)*-{fmt(size*.46+10)})}}
"""
        lip='.048' if bridge else '.017'
        css+=f"""
.mg-focus .mg-hub{{filter:drop-shadow(0 1.6em 1em {deep}b0) drop-shadow(0 0 3.4em {energy}69)}}
.mg-focus .mg-main [data-caption-text]{{filter:drop-shadow(0 .013em .006em {deep}) drop-shadow(0 0 .048em {energy}74)}}
.mg-focus .mg-outline{{text-shadow:0 {lip}em 0 {deep},0 .03em .022em {deep}}}
.mg-focus .mg-glint{{-webkit-mask-image:linear-gradient(117deg,transparent 42%,#fff5 46%,white 48%,transparent 49%,#fff9 50%,transparent 53%);filter:drop-shadow(0 0 .018em {light})}}
"""
        if 'geo-inscription' in vector:
            css+='.mg-focus .geo-inscription{filter:brightness(1.32) drop-shadow(0 0 1.2px currentColor);-webkit-mask-image:linear-gradient(119deg,#fffd 35%,white 46%,white 50%,#fffd 61%);-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}\n'
        for i,row in enumerate(rows):
            if row['kind']=='visor':
                css+=f'.mg-focus .mg-part{i} .geo-inscription{{color:{accent}}}\n'
            if row['kind']=='chronograph':
                css+=f'''
.mg-focus .mg-part{i} .geo-detail{{-webkit-mask-image:linear-gradient(105deg,#fff7 37%,white 44%,white 51%,#fff7 56%);-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}}
'''
            if row['kind']=='path':
                css+=f"""
.mg-focus .mg-part{i}{{-webkit-mask-image:linear-gradient(111deg,#fffe 34%,#fff8 42%,white 47%,white 49%,#fff9 51%,#fffe 58%);-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}}
"""
    if focus and style.get('lighting') == 'pulse':
        from .precision_lighting import paint
        back, front, extra = paint(rows, style, bridge)
        html = html.replace('<div class="mg-hub">', back+'<div class="mg-hub">', 1)
        html = html.replace('</div><div class="mg-title">', front+'</div><div class="mg-title">', 1)
        css += extra
        if 'atmosphere' in style:
            css += """
.mg-focus .mg-dust,.mg-focus .mg-splinters{display:none}
.mg-focus .geo-inlay{stroke-dasharray:none;-webkit-mask-image:linear-gradient(123deg,#fffe 34%,#fff7 45%,white 49%,#fffa 53%,#fffe 62%);-webkit-mask-size:260% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}
"""
    appearance=dict(fontFamily=FACES[style['face']],fontSize=size,fontWeight=900 if style['face']=='black' else 500 if style['face'] in ('serif','sans') else 400,
                    color=light,strokeColor=deep,strokeWidth=weight,letterSpacing=gap)
    if style.get('stress'):
        from .title_art import typography
        extra, weight = typography(style)
        css += extra
        if style['face'] in TITLE_FACES:
            appearance['fontWeight'] = weight
    if craft and style['face']=='sans':
        appearance['fontWeight']=800
    palette=dict(primary=energy,text=light,background=deep,secondary=metal,accent=accent)
    return dict(cueHtml=html,cueCss=css,stageHtml='',stageCss='',appearance=appearance,
                palette=palette),features
