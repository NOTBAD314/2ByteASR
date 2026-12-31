"""Pressure brush, broken fibres and forged edges in local drawing coordinates.

Only draws captions saved while the fixed ink medium existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
from math import pi, sin, cos
from random import Random


def draw(row, colors):
    ink, paper, accent, tint = (colors[k] for k in ('deep','light','accent','energy'))
    rng=Random(row['seed'])
    curl=row['curve']
    span=row['spread']
    kind=row['kind']
    def path(d,fill,alpha=1):
        return f'<path d="{d}" fill="{fill}" opacity="{alpha}"/>'

    def brush(center, pressure, color, fibers):
        def pos(t,offset):
            x,y=center(t)
            u,v=center(t+.001)
            length=max(.001,((x-u)**2+(y-v)**2)**.5)
            return f'{round(x+(y-v)*offset/length)} {round(y+(u-x)*offset/length)}'
        def trail(lo,hi,width,offset,n):
            steps=[lo+(hi-lo)*i/n for i in range(n+1)]
            upper=[];lower=[]
            for t in steps:
                w=pressure(t)
                spread=width*w*rng.uniform(.81,1.15)
                axis=offset*w+rng.uniform(-.6,.6)
                upper.append(pos(t,axis-spread))
                lower.append(pos(t,axis+spread))
            return 'M'+'L'.join(upper+lower[::-1])+'Z'
        mass=trail(0,1,1,0,24)
        stray=''.join(trail(rng.uniform(0,.28),rng.uniform(.59,1),.036,
                           rng.choice([-1,1])*rng.uniform(.86,1.23),7) for _ in range(7))
        dry=''.join(trail(rng.uniform(.02,.43),rng.uniform(.48,.99),
                         rng.uniform(.015,.056),rng.uniform(-.9,.9),6) for _ in range(fibers))
        return (f'<path d="{mass}" fill="{color}" stroke="{paper}" stroke-width="1.4"/>'
                +path(stray,color,.81)+path(dry,paper,.76))

    radius=78+row['variant']*5
    tilt=.36*curl
    def sweep(t):
        a=t*5.58+tilt-.75
        return (-46+radius*span*cos(a),-12+radius*sin(a))
    def arc(t):
        return ((t-.5)*530*span, 65-137*t+curl*57*sin(2*pi*t))
    field=brush(sweep,lambda t:3+26*(1-t)**.68,ink,6)
    if kind!='ensō':
        field+=brush(arc,lambda t:2+21*sin(t*pi)**.5*(1.1-t),ink,5)
    drops=''
    for i in range(15+row['density']*2):
        x=rng.choice([-1,1])*rng.randint(110,260)
        y=round(-x*.26+rng.uniform(-55,57))
        drops+=f'M{x} {y}l{rng.randint(2,9)} -3 -1 {rng.randint(4,9)} -5 1Z'
    field+=path(drops,ink,.93)
    field+=path('M-281 59Q-180 18 -93 15L-221 59L-163 50L-322 96ZM80 -40Q190 -96 345 -99Q198 -78 122 -32L219 -81Z',ink,.85)
    field+=path('M-255 41L-204 28L-315 78ZM125 -66L247 -108L131 -55Z',tint,.8)
    red=accent
    disk=f'<circle cx="-52" cy="-22" r="{radius-11}" fill="{red}"/>'
    field=disk+field
    # Small vermilion seal relief, cut through with negative-space strokes.
    field+=f'<g transform="translate(215 42) rotate(-7)"><path d="M-24 -31H24V32H-24Z" fill="{red}"/><path d="M-20 -26H20V27H-20ZM-11 -16V15H11V-16H-3V1H4M-15 -8H15" stroke="{paper}" stroke-width="2.7" fill="none"/></g>'
    steel=''
    if kind=='edge':
        # The ridge, cutting edge, guard, hilt wrap and tassel move as one.
        steel=(f'<g transform="rotate({-18+round(10*curl)})">'
               f'<path d="M-122 -10L202 -17 290 -5 221 8 -122 9Z" stroke="{ink}" stroke-width="6" fill="{paper}"/>'
               +path('M-119 0L267 -5 220 6 -122 8Z',tint)
               +path('M-109 -6L220 -9 244 -5 -88 -3Z',ink)
               +path('M-237 -10H-126V10H-237ZM-142 -41L-115 -19 -120 0 -110 24 -143 38 -133 9Z',ink)
               +path('M-133 -32L-128 -4 -135 32 -119 18 -125 0 -119 -18ZM-218 -8L-210 8 -200 -8 -190 8 -180 -8 -170 8 -161 -8 -151 8V-8Z',red)
               +f'<path d="M-235 0Q-282 -14 -254 43T-288 89M-235 0Q-279 -10 -246 41T-267 91" fill="none" stroke="{red}" stroke-width="4"/></g>')
    else:
        steel=path('M-274 81Q-116 31 12 -26T285 -79Q155 -74 -3 -7T-274 81Z',ink)
    slash=path('M-326 96L53 -25 342 -99 206 -48 30 -7Z',paper,.94)
    slash+=path('M-331 102L-20 8 171 -48 14 5Z',red,.97)
    return dict(main=field,accent=steel,detail=slash)
