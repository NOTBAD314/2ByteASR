"""Compile an opening, transformation, living hold and release into bounded GSAP cues.

The opening and ignition share the adaptive build window. No secondary
wall-clock timeline is involved, including for previews shorter than 2 s.
"""
from .precision_lighting import signal


def choreography(content, layers, style, score, cue, *, tech=None):
    tech = signal(layers) if tech is None else tech
    trigger = score.get('ignition', .43)
    launch = score.get('launch')
    impact = min(.5,max(.36,trigger))
    light, energy, accent = (style[k] for k in ('light','energy','accent'))
    # The small projection is visible before the hero. Collapse it behind
    # the fitted lettering as the independent foreground shock passes.
    projected = tech
    opening = ('<div class="mg-call"><i class="mg-hand"></i><i></i></div>'
               '<div class="mg-chase"></div><div class="mg-wave"></div>')
    if projected:
        # Move the ink in a fixed SVG coordinate system. Rotating a CSS
        # conic mask rerasterises its cropped texture differently on rewind.
        rail = ('<div class="mg-orbit"><svg viewBox="0 0 480 480" class="mg-dial" fill="none">'
                f'<circle class="mg-runner" cx="240" cy="240" r="222" stroke="{energy}" stroke-width="6" pathLength="360" stroke-dasharray="39 7 3 71 12 48 53 34 2 6 18 67"/>'
                f'<circle class="mg-runner" cx="240" cy="240" r="209" stroke="{accent}" stroke-width="3" pathLength="360" stroke-dasharray="5 39 26 109 2 90 7 82"/>'
                f'<circle cx="240" cy="240" r="229" stroke="{light}" opacity=".46" stroke-width="5" pathLength="360" stroke-dasharray=".55 4.45"/>'
                '</svg></div>')
        content['cueHtml'] = content['cueHtml'].replace('<div class="mg-orbit"></div>',rail,1)
        cue('runner','breathe',dict(strokeDashoffset=0),dict(strokeDashoffset=-360),
            durationMs=2*score.get('pulseMs',1450),sustain=True,ease='none')
    content['cueHtml'] = content['cueHtml'].replace('<div class="mg-hub">',opening+'<div class="mg-hub">',1)
    css=f"""
.mg-call,.mg-chase,.mg-wave{{position:absolute;inset:0;margin:auto;pointer-events:none}}
.mg-call i,.mg-call::before,.mg-call::after,.mg-chase::before{{content:"";position:absolute;inset:0;margin:auto}}
.mg-chase{{width:830em;height:5em;background:linear-gradient(90deg,transparent 4%,{energy}cf 40%,{light} 50%,{energy}cf 60%,transparent 96%);box-shadow:0 0 20em {energy}}}
.mg-chase::before{{width:40%;height:94em;background:radial-gradient(closest-side,{light}de,{energy}66 28%,transparent)}}
.mg-wave{{width:635em;height:385em;border-radius:50%;background:radial-gradient(closest-side,transparent 63%,{energy}42 82%,{light}e0 87%,{energy}81 88%,transparent 92%)}}
"""
    if projected:
        css+=f"""
.mg-focus .mg-orbit{{background:none;-webkit-mask-image:none}}
.mg-dial{{display:block;width:100%;height:100%}}
.mg-call{{width:590em;height:320em;color:{energy};background:repeating-linear-gradient(0deg,transparent 0 8em,{accent}32 8em 10em);clip-path:polygon(8% 0%,92% 0%,100% 14%,100% 86%,92% 100%,8% 100%,0 86%,0 14%)}}
.mg-call::before{{width:300em;height:300em;border-radius:50%;background:repeating-conic-gradient({light} 0deg 1.6deg,transparent 1.6deg 10deg);-webkit-mask-image:radial-gradient(closest-side,transparent 75%,white 76%,white 89%,transparent 90%,transparent 95%,black 96%,black 98%,transparent 99%)}}
.mg-call::after{{width:250em;height:250em;border-radius:50%;border:5em solid {energy};border-left-color:transparent;border-right-color:transparent}}
.mg-call i:first-child{{width:28em;height:246em;background:{accent};clip-path:polygon(50% 0%,80% 42%,100% 50%,68% 56%,50% 71%,37% 56%,0 50%,24% 42%)}}
.mg-call i:last-child{{border:4em solid {energy};clip-path:polygon(0 0,26% 0,26% 30%,74% 30%,74% 0,100% 0,100% 100%,74% 100%,74% 70%,26% 70%,26% 100%,0 100%)}}
"""
        cue('hand','build',dict(rotation=-405),dict(rotation=28),.025,impact+.04,'power3.out')
        cue('call','build',dict(opacity=0,scaleX=.06,scaleY=.015),dict(opacity=1,scaleX=1,scaleY=1),.008,.18,'expo.out')
        cue('call','build',dict(opacity=1,scaleX=1,scaleY=1),dict(opacity=0,scaleX=1.46,scaleY=.12),.23,impact+.15,'power3.in')
        cue('chase','build',dict(opacity=0,y=-178,scaleX=.12),dict(opacity=1,y=116,scaleX=1),.03,.32,'power2.inOut')
        cue('chase','build',dict(opacity=1,y=116),dict(opacity=0,y=-110),.32,.63,'expo.out')
    else:
        css+=f"""
.mg-call{{width:225em;height:485em;background:radial-gradient(ellipse closest-side,{light}a7,{energy}51 37%,transparent)}}
.mg-call::before,.mg-call::after{{width:24em;background:linear-gradient({energy}33,white 46%,{energy});clip-path:polygon(50% 0%,95% 58%,50% 100%,5% 58%)}}
.mg-call::after{{width:5em;height:70%;transform:rotate(90deg)}}
.mg-call i{{width:500em;left:-137em;height:105em;border-bottom:3em solid {accent};border-radius:50%;transform:rotate(-17deg)}}
.mg-call i:last-child{{transform:rotate(17deg)}}
"""
        angle=-48 if launch=='slash' else 16
        cue('call','build',dict(opacity=0,y=-260,rotation=angle,scaleY=.32),
            dict(opacity=1,y=0,rotation=0,scaleY=1),.01,.22,'expo.out')
        cue('call','build',dict(opacity=1,scaleX=1),dict(opacity=0,scaleX=1.82),.23,.59,'power2.in')
        cue('chase','build',dict(opacity=0,x=-285,rotation=-39,scaleX=.12),
            dict(opacity=1,x=0,rotation=-8,scaleX=1),.07,.26,'expo.out')
        cue('chase','build',dict(opacity=1,x=0),dict(opacity=0,x=220),.26,.55,'power2.in')
    cue('wave','build',dict(scaleX=.03,scaleY=.03,opacity=0),dict(scaleX=.68,scaleY=.62,opacity=.91),
        impact-.09,impact,'power3.in')
    cue('wave','build',dict(scaleX=.68,scaleY=.62,opacity=.91),dict(scaleX=2.35,scaleY=1.48,opacity=0),
        impact,.94,'expo.out')
    cue('wave','resolve',dict(scaleX=1.93,scaleY=.91,opacity=0),dict(scaleX=.54,scaleY=.54,opacity=.85),.07,.54,'power2.in')
    cue('wave','resolve',dict(scaleX=.54,scaleY=.54,opacity=.85),dict(scaleX=1.6,scaleY=.01,opacity=0),.54,.89,'expo.out')
    cue('chase','resolve',dict(x=-270,opacity=0),dict(x=30,opacity=.92),.14,.5,'power2.in')
    cue('chase','resolve',dict(x=30,opacity=.92),dict(x=360,opacity=0),.5,.9,'expo.out')
    if 'geo-inscription' in content['cueHtml']:
        cue('hub .geo-inscription','build',dict(clipPath='inset(0% 100% 0% 0%)'),
            dict(clipPath='inset(0% 0% 0% 0%)'),.27,impact+.22,'steps(18)')
        cue('hub .geo-inscription','resolve',dict(clipPath='inset(0% 0% 0% 0%)'),
            dict(clipPath='inset(0% 0% 0% 100%)'),.22,.64,'steps(12)')
        cue('hub .geo-inscription','resolve',dict(x=0),dict(x=-19),.08,.23,'steps(3)')
        cue('hub .geo-inscription','resolve',dict(x=-19),dict(x=36),.23,.48,'steps(4)')
    if 'geo-needle' in content['cueHtml']:
        cue('hub .geo-needle','build',dict(rotation=-475,transformOrigin='50% 85%'),
            dict(rotation=0,transformOrigin='50% 85%'),.14,impact+.27,'expo.out')
    if 'geo-cut' in content['cueHtml']:
        cue('hub .geo-cut','build',dict(opacity=0,y=88,scaleX=.08,transformOrigin='50% 95%'),
            dict(opacity=1,y=0,scaleX=1,transformOrigin='50% 95%'),.19,.77,'back.out',
            stagger=dict(amountMs=198,order='forward'))
        cue('hub .geo-cut','resolve',dict(opacity=1,x=0,y=0,rotation=0),
            dict(opacity=0,x=92,y=-130,rotation=49),.14,.85,'power3.in',
            stagger=dict(amountMs=175,order='reverse'))
        cue('hub .geo-inlay','build',dict(clipPath='inset(100% 0% 0% 0%)'),
            dict(clipPath='inset(0% 0% 0% 0%)'),.27,.92,'power2.out')
    content['cueCss']+=css
    return impact
