"""Paint and time one caption design as its author gave it.

Colours, face, size, particles and pace are the author's. The one thing corrected here is readability: when the
letters and the edge (or the plate) right behind them are too alike, that edge is moved, never the palette.
Designs saved before 2027 have no ``open`` mark and keep their own code (precision_paint, precision_score, print_score).
"""
from __future__ import annotations

import re

from .drawing_tools import KINDS as TOOLS, pieces, tone
from .precision_vector import fmt, number, vector_layers

ROLES = ('light', 'metal', 'energy', 'accent', 'deep')
FINISH = ('plain', 'gradient', 'metal', 'glass', 'dots', 'dry', 'step', 'offset')
PLATE = ('none', 'bar', 'soft', 'slant', 'step')
GLOW = ('none', 'soft', 'beam', 'scan')
EFFECTS = ('sheen', 'echo', 'sparks')
ENTRY = ('slice', 'surge', 'rise', 'focus', 'drop', 'type', 'fade', 'wipe')
EXIT = ('collapse', 'cut', 'scatter', 'lift', 'drop', 'fade', 'wipe')
FEEL = dict(snap='expo.out', soft='power2.out', bounce='back.out(1.7)', step='steps(6)')
ACTIONS = ('scale', 'spin', 'draw', 'fall', 'lift', 'blade', 'pulse', 'trace', 'ignite', 'float')
PACE = 'natural'            # motionSpec.timingProfile: the pace follows the length of the caption
QUICK = 520                 # an entrance shorter than this has no room for an opening act
LETTERS, PLATED = 3., 4.5   # least contrast of the letters against their edge, and on a plate
THIN = 1.5                  # least rim of letters without a plate
SHOT = ('call', 'chase', 'wave', 'impact', 'splinters')


def luminance(color):
    parts = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
    r, g, b = (v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in parts)
    return .2126*r+.7152*g+.0722*b


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high+.05)/(low+.05)


def mix(a, b, share):
    return '#'+''.join(f'{round(x+(y-x)*share):02X}' for x, y in zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:])))


def readable(style):
    """The same style with an edge its letters can be read against."""
    need = PLATED if style.get('plate', 'none') != 'none' else LETTERS
    letters, edge = style['light'], style['deep']
    # On dark footage, dark lettering has only its light rim. Three design
    # pixels leave one visible pixel outside the glyph in a 640-wide player.
    minimum = 3. if luminance(letters) < .18 else THIN
    if need == LETTERS and style.get('edge', 3) < minimum:
        style = dict(style, edge=minimum)
    if contrast(letters, edge) >= need:
        return style
    darker = luminance(edge) <= luminance(letters)
    end = '#000000' if darker else '#FFFFFF'
    if contrast(letters, end) < need:
        end = '#FFFFFF' if darker else '#000000'
    for step in range(1, 21):
        moved = mix(edge, end, step/20)
        if contrast(letters, moved) >= need:
            break
    return dict(style, deep=moved)


def _seen(color, style):
    """A second colour inside the letters may not melt into their edge."""
    return color if contrast(color, style['deep']) >= 2.2 else mix(color, style['light'], .6)


def _fill(style):
    finish, light = style['finish'], style['light']
    if finish in ('plain', 'step', 'offset'):
        return f'color:{light};-webkit-text-fill-color:{light}'
    second = _seen(style['metal'], style)
    bright = tone(light, .55) if luminance(light) > .35 else light
    angle = 100+round(number(style, 'angle', 75, -80, 160))
    paint = {
        'gradient': f'linear-gradient({angle}deg,{light} 18%,{second} 62%,{light} 96%)',
        'metal': (f'linear-gradient({180+max(-32, min(32, angle-180))}deg,{second} 2%,{light} 24%,{bright} 43%,{light} 49%,'
                  f'{second} 50%,{second} 55%,{light} 81%,{bright} 86%,{_seen(style["energy"], style)})'),
        'glass': (f'linear-gradient(172deg,{_seen(style["energy"], style)} 8%,{light} 34%,{bright} 48%,'
                  f'{_seen(style["energy"], style)} 51%,{light} 74%)'),
        'dots': f'radial-gradient(circle,{second} 30%,transparent 34%) 0 0/.1em .1em,linear-gradient({light},{light})',
        'dry': f'repeating-linear-gradient(162deg,{light} 0 .085em,{second} .09em .1em,{light} .105em .15em)',
    }[finish]
    return f'background:{paint};-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent'


def _edge_shadow(style):
    deep, metal, accent = style['deep'], style['metal'], style['accent']
    return {'step': f'0 .05em 0 {deep},.03em .09em 0 {metal},.05em .13em 0 {metal},.05em .16em 0 {deep}',
            'offset': f'.06em .05em 0 {accent},.09em .08em 0 {deep}'}.get(style['finish'], f'0 .025em .042em {deep}')


def _depth(rows, zoom):
    """Lower edge of the drawing, so that it rests on the letters instead of covering them."""
    from math import cos, radians, sin
    from .precision_language import _bounds
    low = []
    for row in [r for r in rows if r.get('role') == 'focus'] or rows:
        a = radians(row.get('angle', 0))
        x0, y0, x1, y1 = _bounds(row)
        low.append(row.get('y', 0)+max(x*sin(a)+y*cos(a) for x in (x0, x1) for y in (y0, y1)))
    return min(238., max(0., max(low, default=100.)))*zoom


def check_style(style):
    if not isinstance(style, dict):
        raise ValueError('需要字效对象')
    for key in ROLES:
        if not isinstance(style.get(key), str) or not re.fullmatch('#[a-fA-F0-9]{6}', style[key]):
            raise ValueError('色板需要五种六位十六进制颜色')
    from .precision_paint import FACES
    for key, allowed in (('face', FACES), ('layout', ('bridge', 'crown', 'halo')), ('finish', FINISH), ('plate', PLATE), ('glow', GLOW)):
        if style.get(key) not in allowed:
            raise ValueError(f'{key} 只能选择 '+'、'.join(allowed))
    if not isinstance(style.get('effects'), list) or not set(style['effects']) <= set(EFFECTS):
        raise ValueError('effects 只能选择 '+'、'.join(EFFECTS))


def stage(rows, style):
    check_style(style)
    from .precision_paint import FACES
    light, metal, energy, accent, deep = (style[k] for k in ROLES)
    size, gap = number(style, 'size', 96, 56, 150), number(style, 'spacing', 4, -3, 25)
    edge, zoom = number(style, 'edge', 3, 0, 7), number(style, 'zoom', 1, .65, 1.24)
    tilt = fmt(number(style, 'tilt', 0, -18, 18))
    effects, plate, glow, layout = style['effects'], style['plate'], style['glow'], style['layout']
    vector, features = vector_layers(rows, {k: style[k] for k in ROLES})

    def words(name, hidden=True):
        return f'<div class="mg-{name}" '+('aria-hidden="true"' if hidden else 'data-semantic-text="true"')+'>{{words}}</div>'
    shown = [*(['plate'] if plate != 'none' else []), *(['trail', 'echo'] if 'echo' in effects else []), 'outline', 'main',
             *(['glint'] if 'sheen' in effects else [])]
    html = (f'<div class="mg-scene mg-{layout} mg-open mg-focus"><div class="mg-rig">'
            +('<div class="mg-aura"></div>' if glow == 'soft' else '')+'<div class="mg-hub">'+vector+'</div>'
            +('<div class="mg-sparks"><i></i></div>' if 'sparks' in effects else '')
            +'</div><div class="mg-title"><div class="mg-type">'+''.join(words(name, name != 'main') for name in shown)
            +'</div><div class="mg-sub">{{translation}}</div></div></div>')
    layers = ','.join('.mg-'+name for name in shown)
    lift = '-95' if layout == 'halo' else '-184' if layout == 'bridge' else '-'+fmt(_depth(rows, zoom))
    css = f"""
.mg-scene{{position:absolute;inset:0;isolation:isolate;--unit:min(.092593vh,.052084vw);--top:74%;--lift:{lift};--extent:{fmt(zoom)};--power:{energy};--body:{deep}}}
.mg-rig{{font-size:calc(var(--unit)*var(--extent));position:absolute;width:1200em;height:480em;left:50%;top:calc(var(--top) + var(--lift)*var(--unit));transform:translate(-50%,-50%);pointer-events:none}}
.mg-crown .mg-rig{{margin-top:calc(var(--unit)*-{fmt(size*(.62 if plate != 'none' else .5)+10)})}}
.mg-hub,.mg-aura,.mg-sparks{{position:absolute;inset:0;margin:auto}}
.mg-hub{{filter:drop-shadow(0 1.4em .9em {deep}80)}}
.mg-vector{{display:block;width:100%;height:100%;overflow:visible}}
.mg-title{{position:absolute;left:5%;width:90%;top:var(--top);text-align:center;transform:translateY(-50%);color:var(--wt-color);font:var(--wt-weight) min(var(--wt-size),7.35vw)/1.22 var(--wt-font);letter-spacing:var(--wt-spacing)}}
.mg-type{{position:relative;display:grid;align-items:center;height:2.55em;transform:skewX({tilt}deg)}}
.mg-type:has(.wt-w:nth-child(13)){{font-size:min(4.6vw,1em);height:3.05em}}
{layers}{{position:absolute;left:0;width:100%;height:100%;align-content:center;text-align:center;line-height:1.22}}
.mg-type .wt-w{{display:inline-block}}
.mg-outline{{color:{deep};-webkit-text-stroke:calc(var(--unit)*{fmt(edge*2)}) {deep};paint-order:stroke fill;text-shadow:{_edge_shadow(style) if edge or plate == 'none' else 'none'}}}
.mg-main .wt-w{{-webkit-text-stroke:0;{_fill(style)}}}
.mg-sub{{position:absolute;top:calc(50% + var(--sub-gap,.79em)*2.35);left:5%;width:90%;font-size:.41em;letter-spacing:.15em;line-height:1.22;color:{light};overflow-wrap:anywhere;white-space:pre-wrap;-webkit-text-stroke:.12em {deep};paint-order:stroke fill}}
.mg-sub:empty{{display:none}}
"""
    if plate != 'none':
        shape = {'bar': '', 'soft': 'border-radius:.34em;', 'slant': 'transform:skewX(-12deg);',
                 'step': 'box-shadow:0 0 0 .1em DEEP,0 .1em 0 .1em DEEP,0 -.1em 0 .1em DEEP;'.replace('DEEP', deep)}[plate]
        css += f"""
.mg-plate{{color:transparent}}
.mg-plate [data-caption-text]{{position:relative}}
.mg-plate [data-caption-text]::before{{content:"";position:absolute;inset:-.06em -.38em;background:{deep};{shape}}}
.mg-crown .mg-type,.mg-halo .mg-type{{filter:drop-shadow(0 .04em .05em #0004)}}
"""
    if any(r['kind'] in ('pixels', 'blocks') for r in rows):
        css += '\n.mg-vector{shape-rendering:crispEdges}'
    if style['face'] == 'pixel':
        css += '\n.mg-type .wt-w{-webkit-font-smoothing:none}'
    if glow == 'soft':
        css += (f'\n.mg-aura{{width:1130em;height:450em;background:radial-gradient(ellipse,{light}30,{energy}26 21%,{energy}0d 46%,transparent 70%)}}'
                f'\n.mg-main [data-caption-text]{{filter:drop-shadow(0 0 .06em {energy}61)}}')
    if 'sparks' in effects:
        dots = ','.join(f'{fmt((i*137 % 859)-429)}em {fmt(i*i*47 % 280-140)}em {i % 3}em {(i % 4)*.4}em {light if i % 3 else energy}' for i in range(1, 33))
        css += f'\n.mg-sparks{{width:1em;height:1em}}.mg-sparks i{{display:block;width:2em;height:2em;background:{light};box-shadow:{dots}}}'
    if 'echo' in effects:
        css += (f'\n.mg-trail{{color:transparent;-webkit-text-stroke:.018em {accent}}}'
                f'\n.mg-echo{{color:transparent;-webkit-text-stroke:.022em {energy}}}')
    if 'geo-trace' in vector:
        css += '\n.mg-open .geo-trace{stroke-dasharray:100 100;stroke-linecap:round}'
    if glow in ('beam', 'scan'):
        from .precision_lighting import paint
        back, front, extra = paint(rows, dict(style, finish='ink'), layout == 'bridge', fast=glow == 'scan')
        html = html.replace('<div class="mg-hub">', back+'<div class="mg-hub">', 1)
        html = html.replace('</div><div class="mg-title">', front+'</div><div class="mg-title">', 1)
        css += extra+'\n.mg-focus .mg-dust,.mg-focus .mg-splinters{display:none}'
    if 'sheen' in effects:
        # The travelling highlight is the letters' own colour made lighter, or darker letters would flash white.
        shine = tone(light, .75) if luminance(light) > .2 else tone(light, .38)
        css += (f'\n.mg-open .mg-glint,.mg-open .mg-glint .wt-w{{color:{shine};-webkit-text-fill-color:{shine};text-shadow:none}}'
                '\n.mg-open .mg-glint{-webkit-mask-image:linear-gradient(111deg,transparent 41%,#fff5 45%,white 48%,transparent 49%,#fff9 51%,transparent 57%);'
                '-webkit-mask-size:300% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}')
    face = style['face']
    appearance = dict(fontFamily=FACES[face], fontSize=size, fontWeight=900 if face == 'black' else 800 if face == 'sans' else 500 if face == 'serif' else 400,
                      color=light, strokeColor=deep, strokeWidth=edge, letterSpacing=gap)
    if face in ('orbitron', 'oxanium'):      # variable faces: these are the weights they were cut for
        appearance['fontWeight'] = 850 if face == 'orbitron' else 800
    if style.get('stress'):
        css += f"\n.mg-type .wt-w:nth-child({style['stress']}){{font-size:1.15em;line-height:1}}"
    return dict(cueHtml=html, cueCss=css, stageHtml='', stageCss='', appearance=appearance,
                palette=dict(primary=energy, text=light, background=deep, secondary=metal, accent=accent)), features


POSE = dict(scale=dict(scaleX=.12, scaleY=.12), spin=dict(rotation=-135), fall=dict(y=-150), lift=dict(y=120), ignite=dict(scaleX=.87, scaleY=.87),
            float=dict(y=32), blade=dict(scaleX=.035), pulse=dict(scaleX=1.65, scaleY=1.65))
PIECE = dict(scale=dict(scaleX=.1, scaleY=.1), spin=dict(rotation=-80, scaleX=.4, scaleY=.4), fall=dict(y=-120), lift=dict(y=90), float=dict(y=24),
             ignite=dict(scaleX=.7, scaleY=.7), pulse=dict(scaleX=1.5, scaleY=1.5))
SHUT, OPEN, GONE = ('inset(-12% 112% -12% -12%)', 'inset(-12% -12% -12% -12%)', 'inset(-12% -12% -12% 112%)')
CENTRE = {'transformOrigin': '50% 50%'}


def _rest(pose):
    return {k: 1 if k.startswith('scale') else 0 for k in pose}


def _drawing(cue, i, row, p, markup, content, ease, live):
    """Entrance, life and exit of one layer. What moves while it is read is never what the exit starts from."""
    kind, action, name = row['kind'], p['action'], f'part{i}'
    t, end = p['at'], min(1., p['at']+p['span'])
    shown = row.get('opacity', 1)
    split = kind in TOOLS and pieces(markup) > 1
    grid = kind in ('pixels', 'blocks')
    if grid:
        ease = 'steps(5)' if ease == FEEL['snap'] else ease
    target = name+' .geo-piece' if split else name
    order = 'reverse' if kind == 'pixels' and action == 'fall' else 'forward'
    extra = dict(stagger=dict(amountMs=220, order=order)) if split else {}
    leave = dict(stagger=dict(amountMs=140, order='forward' if order == 'reverse' else 'reverse')) if split else {}
    cue(name, 'build', dict(opacity=0), dict(opacity=shown), t, min(1., t+.1))
    if action in ('trace', 'draw', 'blade'):
        line = kind == 'path' and row.get('fill', 'none') == 'none' and 'gradient' not in row or kind in ('arc', 'branch', 'filigree', 'frame')
        if line and not split:
            content['cueCss'] += f'\n.mg-part{i}{{stroke-dasharray:100 100}}'
            cue(target, 'build', dict(strokeDashoffset=100), dict(strokeDashoffset=0), t, end, 'power2.inOut')
            cue(target, 'resolve', dict(strokeDashoffset=0), dict(strokeDashoffset=-100), .04, .84, 'power1.in')
        else:
            cue(target, 'build', dict(clipPath=SHUT), dict(clipPath=OPEN), t, end, 'steps(8)' if grid else ease, **extra)
            cue(target, 'resolve', dict(clipPath=OPEN), dict(clipPath=GONE), .04, .84, 'power1.in', **leave)
    else:
        pose = (PIECE if split else POSE)[action]
        cue(target, 'build', dict(CENTRE, **pose), dict(CENTRE, **_rest(pose)), t, end, ease, **extra)
        out = pose if split else dict(scaleX=.3, scaleY=.08)
        cue(target, 'resolve', dict(CENTRE, **_rest(out)), dict(CENTRE, **out), .04, .84, 'power2.in', **leave)
    if 'geo-trace' in markup:
        cue(name+' .geo-trace', 'build', dict(strokeDashoffset=100), dict(strokeDashoffset=0), t, .94, 'power2.inOut', stagger=dict(amountMs=200, order='center'))
    cue(name, 'resolve', dict(opacity=shown), dict(opacity=0), .5, .88, 'power1.in')
    if kind == 'flow':
        live.append((name+' .geo-stream', dict(strokeDashoffset=0), dict(strokeDashoffset=-100), dict(durationMs=2300, sustain=True, ease='none')))
    if p['turn'] and action != 'spin' and split:
        live.append((name, dict(CENTRE, rotation=0), dict(CENTRE, rotation=p['turn']), dict(ease='none')))
    elif p['turn']:
        live.append((name, dict(CENTRE, rotation=0), dict(CENTRE, rotation=p['turn']), dict(ease='none')))
    elif action == 'float':
        live.append((name, dict(y=0), dict(y=-10), dict(durationMs=1500, sustain=True, yoyo=True, ease='steps(4)' if grid else 'sine.inOut')))
    elif p['pulse'] or action in ('ignite', 'pulse'):
        live.append((name, {'--caption-brightness': 1}, {'--caption-brightness': 1.3}, dict(durationMs=p['pulseMs'], sustain=True, yoyo=True, ease='sine.inOut')))
        content['cueCss'] += f'\n.mg-part{i}{{filter:brightness(var(--caption-brightness,1))}}'


def _lettering(cue, style, score, a, ease, live, content):
    entry, exit_ = score['entry'], score['exit']
    start = {'slice': dict(x=-62, skewX=-34), 'surge': dict(scaleX=1.8, scaleY=1.8), 'rise': dict(y=84, rotation=13), 'focus': dict(scaleX=.25, y=-24),
             'drop': dict(y=-120), 'type': {}, 'fade': {}, 'wipe': {}}[entry]
    whole = entry in ('fade', 'wipe')
    if style['plate'] != 'none':
        shut = 'inset(-40% 50% -40% 50%)'
        cue('plate', 'build', dict(clipPath=shut), dict(clipPath='inset(-40% -8% -40% -8%)'), max(0., a-.16), min(1., a+.34), 'power3.out')
        cue('plate', 'resolve', dict(clipPath='inset(-40% -8% -40% -8%)'), dict(clipPath=shut), .4, .96, 'power2.in')
    end = min(1., a+(.62 if entry != 'type' else .7))
    for layer in ('main', 'outline'):
        if entry == 'wipe':
            cue(layer, 'build', dict(clipPath=SHUT), dict(clipPath=OPEN), a, end, ease)
        elif whole:
            cue(layer, 'build', dict(opacity=0), dict(opacity=1), a, end, 'sine.out')
        elif entry == 'type':
            cue(layer+' .wt-w', 'build', dict(opacity=0), dict(opacity=1), a, end, 'steps(2)', stagger=dict(amountMs=240, order='forward'))
        else:
            cue(layer+' .wt-w', 'build', dict(opacity=0, **start), dict(opacity=1, **_rest(start)), a, end, ease,
                stagger=dict(amountMs=190, order='center' if entry == 'focus' else 'forward'))
        out = {'collapse': dict(scaleX=.02), 'cut': dict(scaleY=.02, skewX=-30), 'scatter': dict(scaleX=1.6, scaleY=1.38), 'lift': dict(y=-90), 'drop': dict(y=90),
               'fade': {}, 'wipe': {}}[exit_]
        if exit_ == 'wipe':
            cue(layer, 'resolve', dict(clipPath=OPEN), dict(clipPath=GONE), .06, .9, 'power1.in')
        else:
            cue(layer, 'resolve', dict(opacity=1, **_rest(out)), dict(opacity=0, **out), .12, .92, 'power2.in')
    if 'sheen' in style['effects']:
        live.append(('glint', {'--caption-sheen': 0}, {'--caption-sheen': 100}, dict(durationMs=score['pulseMs'], sustain=True, ease='power1.inOut')))
        cue('glint', 'build', dict(opacity=0), dict(opacity=1), min(.98, end-.02), 1)
        cue('glint', 'resolve', dict(opacity=1), dict(opacity=0), 0, .19)
    if 'echo' in style['effects']:
        # Two passing after-images; both are gone before the sentence is read.
        for name, x, lag in (('trail', -96, 0), ('echo', 74, .06)):
            cue(name, 'build', dict(opacity=0, x=x), dict(opacity=.8, x=x*.3), a+lag*.5, a+.2+lag)
            cue(name, 'build', dict(opacity=.8, x=x*.3), dict(opacity=0, x=0), a+.2+lag, min(1., a+.46+lag))
            cue(name, 'resolve', dict(opacity=0, x=0), dict(opacity=.7, x=x*.5), .08, .5)
            cue(name, 'resolve', dict(opacity=.7, x=x*.5), dict(opacity=0, x=x), .5, .92)
    cue('sub', 'build', dict(opacity=0), dict(opacity=1), min(.8, a+.2), 1)
    cue('sub', 'resolve', dict(opacity=1), dict(opacity=0), .1, .7)


def compile_open(idea, layers, style, score):
    from .precision_language import validate_layers
    from .web_theme import WebThemeDocument
    validate_layers(layers)
    content, features = stage(layers, style)
    build, resolve = number(score, 'build', 700, 120, 1600), number(score, 'resolve', 420, 80, 1000)
    pulse = number(score, 'pulseMs', 1450, 500, 4000)
    if score.get('entry') not in ENTRY or score.get('exit') not in EXIT or score.get('feel', 'soft') not in FEEL:
        raise ValueError('需要明确入场、退场与手感')
    ease = FEEL[score.get('feel', 'soft')]
    tracks, live = [], []

    def cue(target, phase, before, after, start=0, end=1, ease='power2.out', **extra):
        if target in SHOT:
            extra.setdefault('minCueMs', 1000)
        tracks.append(dict(selector='.mg-'+target, phase=phase, start=start, end=end, ease=ease, **{'from': before, 'to': after}, **extra))
    glow = style['glow']
    lit = glow in ('beam', 'scan')
    acted = lit and build >= QUICK and score.get('launch') in ('project', 'veil', 'slash')
    a = number(score, 'textAt', .3, 0, .6)
    if acted:
        from .cinematic_sequence import choreography
        a = choreography(content, layers, style, score, cue, tech=glow == 'scan')
    if lit:
        from .precision_lighting import score_light
        score_light(cue, glow == 'scan', pulse, max(.17, min(.5, a)), score['exit'])
        for target in SHOT:
            if any(t['selector'] == '.mg-'+target for t in tracks):
                # On a short caption these passing lights are left out, and this is the pose they rest in.
                cue(target, 'resolve', dict(opacity=0), dict(opacity=0), .985, 1)
        tracks[:] = [t for t in tracks if t['selector'] not in ('.mg-dust', '.mg-splinters')]
    elif glow == 'soft':
        cue('aura', 'build', dict(opacity=0, scaleX=.2, scaleY=.2), dict(opacity=.85, scaleX=1, scaleY=1), 0, .65)
        cue('aura', 'resolve', dict(scaleY=1), dict(scaleY=0), .18, .9, 'power3.in')
        live.append(('aura', dict(opacity=.85), dict(opacity=.45), dict(durationMs=pulse, sustain=True, yoyo=True, ease='sine.inOut')))
    by_index = {p['i']: p for p in score['parts']}
    markup = content['cueHtml']
    for i, row in enumerate(layers):
        p = dict(dict(action='scale', at=.1, span=.5, turn=0, pulse=False), **by_index.get(i, {}), pulseMs=pulse)
        if p['action'] not in ACTIONS:
            raise ValueError('图层入场动作无效')
        if acted:
            p['at'] = .17+min(.35, p['at']*.52)
        begin = markup.index(f'class="mg-part{i}"')
        finish = markup.find(f'class="mg-part{i+1}"', begin)
        _drawing(cue, i, row, p, markup[begin:finish if finish > 0 else markup.index('</svg>', begin)], content, ease, live)
    _lettering(cue, style, score, a, ease, live, content)
    if 'sparks' in style['effects']:
        cue('sparks', 'build', dict(opacity=0, scaleX=.02, scaleY=.02), dict(opacity=.88, scaleX=1, scaleY=1), a, 1)
        cue('sparks', 'resolve', dict(opacity=.88, scaleX=1, scaleY=1), dict(opacity=0, scaleX=1.6, scaleY=1.6), 0, .9)
        live.append(('sparks', dict(y=0), dict(y=-40), dict(ease='none')))
    room = 24-sum(t['phase'] == 'breathe' for t in tracks)
    for target, before, after, extra in live[:max(0, room)]:
        cue(target, 'breathe', before, after, **extra)
    motion = dict(version=4, runtime='gsap', timingProfile=PACE, buildMs=build, resolveMs=resolve, tracks=tracks,
                  atmosphere=style['atmosphere'])
    return WebThemeDocument.from_dict(dict(name=idea['name'], concept=idea['design'], motionSpec=motion,
            notes=f'自由设计 · {len(layers)} 组图形 · {features} 处结构 · {len(tracks)} 轨', **content)).validate()
