"""Local light transport for authored captions. All cues use the shared seek clock."""
from math import cos, radians, sin
import re

from .precision_vector import fmt


def signal(rows):
    """Two words may straddle any ornament. Only equipment implies a rotating readout."""
    return any(r['kind'] in ('chronograph','visor','ticks','dial','matrix','compound') for r in rows)


def _highlight(rows):
    """Take the highest vertex of the key path, after placement, as a glint anchor."""
    hero = next((r for r in rows if r.get('role') == 'focus'), rows[0])
    angle = radians(hero.get('angle', 0))
    points = re.findall(r'[ML]\s*(-?[\d.]+)[ ,]+(-?[\d.]+)', hero.get('d', ''))
    tips = [(float(x)*cos(angle)-float(y)*sin(angle), float(x)*sin(angle)+float(y)*cos(angle))
            for x, y in points]
    x, y = min(tips, key=lambda p: p[1], default=(0, -hero.get('r', 90)))
    return fmt(max(-450, min(450, x+hero.get('x', 0)))), fmt(max(-218, min(180, y+hero.get('y', 0))))


def _dust(count, span, light, energy):
    # One rasterised surface per depth, repeatable at arbitrary seek positions.
    return ','.join(
        f'{(n*7393+n*n*173)%span-span//2}em {(n*n*59+n*89)%367-193}em {n%3*.55:g}em '
        f'{(n%5)*.27:g}em {light if n%3 else energy}{("e0","85","af","69")[n%4]}'
        for n in range(1, count+1)
    )


def paint(rows, style, bridge, *, fast=None):
    """Return back and front light planes in the same local frame as the focal SVG."""
    light, metal, deep, energy, accent = (style[k] for k in ('light','metal','deep','energy','accent'))
    span = 1690 if bridge else 880
    fast = signal(rows) if fast is None else fast
    x, y = _highlight(rows)
    if fast:
        x, y = '0', '-54'
    slope = -10 if fast else -4
    back = ('<div class="mg-field"></div><div class="mg-orbit"></div>'
            '<div class="mg-dust"></div><div class="mg-jet"></div>')
    front = ('<div class="mg-twinkle"><div class="mg-flare"></div><div class="mg-flux"><i></i></div></div><div class="mg-impact"></div>'
             '<div class="mg-splinters"></div>')
    css = f"""
.mg-air,.mg-twinkle{{position:absolute;inset:0}}
.mg-field,.mg-jet,.mg-dust,.mg-flare,.mg-impact,.mg-orbit,.mg-splinters{{position:absolute;inset:0;margin:auto;pointer-events:none}}
.mg-field{{width:{span}em;height:528em;background:
radial-gradient(ellipse closest-side at 49% 54%,{light}36,{energy}35 27%,{energy}16 63%,transparent),
radial-gradient(ellipse 51% 21% at 54% 60%,{energy}45,transparent)}}
.mg-field::before,.mg-field::after,.mg-jet::before,.mg-jet::after,.mg-impact::after,.mg-flare::before,.mg-flare::after,.mg-orbit::after,.mg-orbit::before{{content:"";position:absolute;inset:0;margin:auto}}
.mg-field::before{{width:102%;height:63%;transform:rotate({slope}deg);background:linear-gradient(109deg,transparent 16%,{energy}23 27%,transparent 27.5%,{metal}13 31%,transparent 39%,{energy}21 65%,transparent 65.2%,{light}28 75%,transparent 76%);-webkit-mask-image:radial-gradient(ellipse closest-side,black,transparent)}}
.mg-dust,.mg-splinters{{width:{'6' if fast else '2'}em;height:2em;box-shadow:{_dust(39,span-130,light,energy)}}}
.mg-splinters{{width:{'21' if fast else '3'}em;height:{'2' if fast else '10'}em;box-shadow:{_dust(17,span-190,light,energy)}}}
.mg-jet{{width:{span}em;height:90em;top:{'0' if fast else '172'}em}}
.mg-jet::before,.mg-jet::after{{width:100%;height:4em;transform:rotate({slope}deg);background:linear-gradient(90deg,transparent,{energy}72 15%,{light}e2 30%,transparent 48%,transparent 56%,{energy}ef 70%,transparent);filter:drop-shadow(0 0 5em {energy})}}
.mg-jet::after{{height:1.5em;transform:translateY(13em) rotate({slope-2}deg) scaleX(.84)}}
.mg-flare{{left:{fmt(2*float(x))}em;top:{fmt(2*float(y))}em;width:136em;height:136em;background:radial-gradient(closest-side,white 4%,{light}df 7%,{energy}73 22%,transparent 91%)}}
.mg-flare::before,.mg-flare::after{{background:linear-gradient(90deg,transparent,{light} 39%,white 58%,transparent);height:12em;width:100%;clip-path:polygon(0% 50%,46% 40%,50% 0%,54% 40%,100% 50%,54% 60%,50% 100%,46% 60%)}}
.mg-flare::after{{transform:rotate(90deg) scaleX(.65)}}
.mg-impact{{width:{span}em;height:230em;top:{'0' if fast else '180'}em;background:radial-gradient(ellipse closest-side,{light}ed,{energy}86 26%,transparent 90%)}}
.mg-impact::after{{height:7em;background:linear-gradient(90deg,transparent,white 47%,white 57%,transparent);box-shadow:0 0 17em {energy};transform:rotate({slope}deg)}}
.mg-focus .mg-hub{{filter:drop-shadow(0 2em 1em {deep}) drop-shadow(0 0 5em {energy}ba)}}
.mg-focus .mg-outline{{text-shadow:0 .04em .008em {deep},0 .055em .06em {deep}cf,0 0 .072em {energy}eb,0 0 .21em {energy}bf,0 0 .38em {energy}8a}}
.mg-focus .mg-main [data-caption-text]{{filter:drop-shadow(0 .018em .009em {deep}) drop-shadow(0 0 .038em {light}a3)}}
.mg-focus .mg-glint{{color:white;text-shadow:0 0 .05em white,0 0 .13em {energy},0 0 .23em {energy};-webkit-mask-image:linear-gradient(114deg,transparent 41%,#fff5 45%,white 47%,white 48%,transparent 48.6%,#fffb 50%,transparent 54%);-webkit-mask-size:230% 100%}}
.mg-focus .mg-echo{{color:{energy}4a;-webkit-text-stroke:.028em {energy};text-shadow:0 0 .14em {energy}}}
.mg-focus .mg-trail{{-webkit-text-stroke:.024em {accent};filter:drop-shadow(0 0 .04em {accent})}}
"""
    css += f"""
.mg-field,.mg-jet,.mg-impact{{left:50%;right:auto;margin-left:-{span//2}em}}
.mg-field{{top:50%;bottom:auto;margin-top:-264em}}
.mg-field::after{{width:82%;height:69%;background:radial-gradient(ellipse closest-side,{energy}38,transparent);transform:rotate(-13deg)}}
.mg-focus .mg-glint .wt-w{{color:white;-webkit-text-fill-color:white;text-shadow:0 0 .055em {energy},0 0 .16em {energy},0 0 .29em {light}}}
.mg-jet{{-webkit-mask-image:linear-gradient(90deg,transparent,black 19%,black 81%,transparent)}}
"""
    if fast:
        css += f"""
.mg-orbit{{width:466em;height:466em;border-radius:50%;background:conic-gradient(from 35deg,transparent,{energy} 17%,transparent 17.2%,transparent 35%,{accent} 41%,transparent 41.3%,transparent 56%,{energy} 73%,transparent 73.3%,transparent 89%,{light} 91%,transparent 91.3%);-webkit-mask-image:radial-gradient(closest-side,transparent 84%,black 85%,black 86%,transparent 86.4%,transparent 93%,black 94%,black 97%,transparent 98%)}}
.mg-focus .geo-inscription{{filter:brightness(1.45) drop-shadow(0 0 2px {accent});-webkit-mask-image:linear-gradient(115deg,#fff8 37%,white 44%,white 50%,#fff8 57%)}}
"""
    else:
        css += f"""
.mg-orbit{{width:745em;height:136em;top:58em}}
.mg-orbit i{{position:absolute;left:22%;top:94%;width:46em;height:46em;margin:-23em;background:radial-gradient(circle,white 4%,{light}db 8%,{energy}49 28%,transparent 65%)}}
.mg-orbit i:last-child{{left:78%;top:66%;transform:scale(.76) rotate(18deg)}}
.mg-orbit i::after,.mg-orbit i::before{{position:absolute;inset:0;margin:auto;content:"";height:5em;background:{light};clip-path:polygon(0% 50%,45% 33%,50% 0%,55% 33%,100% 50%,55% 66%,50% 100%,45% 66%)}}
.mg-orbit i::before{{transform:rotate(90deg) scaleX(.8)}}
.mg-orbit::after,.mg-orbit::before{{border-bottom:2em solid {accent}df;transform:rotate(-7deg);border-radius:50%;-webkit-mask-image:linear-gradient(90deg,transparent,{light} 18%,#fff5 48%,white 73%,transparent)}}
.mg-orbit::after{{border-color:{light};transform:rotate(-9deg) scale(.88,1.1);opacity:.55}}
"""
    # A travelling bevel reflection crosses the title rather than lighting
    # its entire bounding box. Fade at each end before wrapping the clock.
    css += f"""
.mg-flux{{position:absolute;inset:0}}
.mg-flux i{{position:absolute;left:50%;top:50%;width:166em;height:76em;margin-left:-83em;margin-top:{'-12' if bridge else '63'}em;opacity:clamp(0,min(var(--caption-sheen,0)*.05,(100 - var(--caption-sheen,0))*.05),1);transform:translateX(calc((var(--caption-sheen,0) - 50)*{'16' if bridge else '7.8'}em)) rotate(-9deg);background:radial-gradient(ellipse closest-side,white 2%,{light}ae 8%,{energy}81 27%,transparent 90%)}}
.mg-flux i::before,.mg-flux i::after{{content:"";position:absolute;inset:0;margin:auto;height:5em;background:linear-gradient(90deg,transparent,white,transparent);clip-path:polygon(0% 50%,50% 0%,100% 50%,50% 100%)}}
.mg-flux i::after{{transform:rotate(83deg) scaleX(.43)}}
"""
    if not fast and style.get('finish') in ('silk', 'metal'):
        css += f"""
.mg-focus .geo-bevel{{-webkit-mask-image:linear-gradient(109deg,black 36%,#fff9 42%,#fff3 46%,white 48%,#fffb 55%,black 61%);-webkit-mask-size:260% 100%;-webkit-mask-position:calc((100 - var(--caption-sheen,0))*1%) 0}}
.mg-focus .mg-main .wt-w{{background-image:linear-gradient(169deg,{metal} 3%,{light} 23%,white 38%,{metal} 41%,{energy} 52%,{light} 66%,{accent} 70%,white 72%,{metal} 95%)}}
"""
    if fast:
        css += f"""
.mg-jet::after{{height:15em;transform:rotate(-6deg) translateY(47em);background:linear-gradient(90deg,transparent 3%,{energy}b8 15%,{accent}90 29%,transparent 43%,transparent 60%,{accent}9c 71%,{energy}bf 91%,transparent);clip-path:polygon(0% 0%,33% 50%,0% 65%,0% 75%,38% 63%,100% 100%,100% 72%,67% 50%,100% 25%,100% 0%,50% 46%)}}
"""
    if not fast:
        back = back.replace('<div class="mg-orbit"></div>', '<div class="mg-orbit"><i></i><i></i></div>')
        # Secondary scintillation rides on the shallow orbit, behind the letters.
        css += f"""
.mg-jet::after{{height:2em;background:linear-gradient(90deg,transparent,{light} 20%,transparent 49%,{accent} 77%,transparent);transform:rotate(-3deg) translateY(-18em)}}
.mg-orbit{{background:radial-gradient(ellipse 3% 8% at 21% 94%,#fff8,transparent),radial-gradient(ellipse 4% 9% at 80% 72%,{accent}a0,transparent)}}
"""
    return '<div class="mg-air">'+back+'</div>', front, css


def score_light(cue, fast, pulse, a, exit_mode):
    def live(key, before, after, length, bounce=True):
        cue(key, 'breathe', before, after, durationMs=length, sustain=True,
            yoyo=bounce, ease='sine.inOut' if bounce else 'none')

    live('flux',{'--caption-sheen':0},{'--caption-sheen':100},pulse+185,False)
    # Its parent fades it out. Writing a GSAP scale here freezes the CSS translation.
    cue('field','build',dict(opacity=0,scaleX=.1,scaleY=.06),dict(opacity=1,scaleX=1,scaleY=1),.02,.52,'expo.out')
    live('field',dict(opacity=1,scaleY=1),dict(opacity=.61,scaleY=.68),pulse)
    cue('air','resolve',dict(opacity=1,scaleY=1),dict(opacity=0,scaleY=.015),.12,.87,'power3.in')
    cue('orbit','build',dict(opacity=0,scaleX=.16,scaleY=.16),dict(opacity=.78,scaleX=1,scaleY=1),.13,.73,'expo.out')
    if fast:
        live('orbit',dict(rotation=0),dict(rotation=360),pulse*2,False)
    else:
        live('orbit',dict(rotation=-2,x=-24),dict(rotation=4,x=35),pulse+330)
    cue('orbit','resolve',dict(opacity=.78,scaleX=1,scaleY=1),dict(opacity=0,scaleX=1.35,scaleY=.1),.08,.7,'power2.in')
    cue('dust','build',dict(opacity=0,scaleX=.1),dict(opacity=.9,scaleX=1),.08,.87,'power3.out')
    live('dust',dict(y=28,x=-30,opacity=.9),dict(y=-69,x=72,opacity=.49),pulse+490)
    cue('jet','build',dict(scaleX=.01,opacity=0),dict(scaleX=1,opacity=.83),.09,.54,'expo.out')
    live('jet',dict(x=-58,opacity=.83),dict(x=63,opacity=.3),pulse-240)
    cue('jet','resolve',dict(scaleX=1),dict(scaleX=.03),.36,.91,'expo.in')
    cue('flare','build',dict(opacity=0,scaleX=.1,scaleY=.1),dict(opacity=.94,scaleX=1,scaleY=1),.22,.51,'back.out')
    live('flare',dict(opacity=.94,scaleX=1,scaleY=1,rotation=-9),
         dict(opacity=.22,scaleX=.36,scaleY=.36,rotation=28),round(.63*pulse))
    cue('twinkle','resolve',dict(opacity=1),dict(opacity=0),0,.39)
    for phase, peak, end in [('build',a,.76), ('resolve',.56,.94)]:
        cue('impact',phase,dict(opacity=0,scaleX=.025,scaleY=.07),
            dict(opacity=.96,scaleX=.83,scaleY=1),peak-.115,peak,'power3.in')
        cue('impact',phase,dict(opacity=.96,scaleX=.83,scaleY=1),
            dict(opacity=0,scaleX=1.35,scaleY=.04),peak,end,'expo.out')
        cue('splinters',phase,dict(opacity=0,scaleX=.15,scaleY=.12),
            dict(opacity=.95,scaleX=.78,scaleY=.7),peak-.06,peak+.09,'expo.out')
        cue('splinters',phase,dict(opacity=.95,scaleX=.78,scaleY=.7),
            dict(opacity=0,scaleX=1.3,scaleY=1.43 if exit_mode=='scatter' else 1.1),peak+.09,.98,'power2.out')
