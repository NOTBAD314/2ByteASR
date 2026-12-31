"""Host-drawn relief typography and dry-brush landscapes for editable titles.

Only draws captions saved while the fixed ink and print media existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
from random import Random


def _group(name, body):
    return f'<g class="ax-{name}">{body}</g>'


def _ink(row, style):
    black, paper, vermilion = (style[n] for n in ('deep', 'light', 'accent'))
    rng = Random(row['seed'])
    # Curve the fibre bundles on a common path with asymmetric lifted tips.
    rise = round(33 * row['curve'])
    sweep = (f'M-488 23C-417 236 -55 {-193-rise} 477 -17'
             'C188 -60 -194 180 -380 143Q-479 136 -488 23Z')
    halo = ''.join(f'<path fill="{black}" opacity=".18" transform="translate({x} {y})" d="{sweep}"/>'
                   for x,y in [(-20,-20),(20,28),(-7,42)])
    seep = []
    for i in range(13+row['density']):
        x=rng.randrange(-439,302)
        y=round(-.19*x)+rng.choice((-40,52))
        radius=rng.randrange(10,64)
        seep.append(f'<circle cx="{x}" cy="{y}" r="{radius}" opacity=".22" fill="{black}"/>')
    wing = _group('wash',halo)+_group('wick',''.join(seep))
    fibres = []
    for i in range(10+row['density']):
        x=-465+rng.randrange(43)
        y=64+i*5+rng.randrange(9)
        delta=rng.randrange(1,9)
        end=rng.randrange(150,316)
        fibres.append(f'M{x} {y}q45 43 {end} -38q-{end-46} {81+delta} -{end} 38Z')
    dry=f'<path fill="{paper}" opacity=".54" d="{"".join(fibres)}"/>'
    main = f'<path fill="{black}" d="{sweep}"/>'+_group('bristle',dry)
    if row['kind']=='ensō':
        main+=f'<path fill="{black}" opacity=".69" d="M119 -158C-198 -269 -244 89 76 104C-142 36 -151 -196 119 -158Z"/>'
    # The lit edge is a separate wash, not a blade-shaped rigid object.
    cut='M-523 -29Q-280 -154 196 -115Q374 -100 552 -135Q375 -90 199 -97Q-289 -124 -523 -29Z'
    edge='M-523 -29Q-280 -154 196 -115Q374 -100 552 -135'
    blade=(f'<path class="ax-vapour" fill="#4CCEDF" opacity=".78" d="{cut}"/>'
           f'<path fill="#B8F6FF" opacity=".64" d="{cut}"/>'
           f'<path fill="none" stroke="#F7FEFF" stroke-width="4" d="{edge}"/>'
           f'<path class="ax-glint" fill="none" stroke="#FFFFFF" stroke-width="8" stroke-dasharray="84 1064" d="{edge}"/>')
    seal=(f'<g transform="translate(350 30) rotate(-6)"><rect width="44" height="61" fill="{vermilion}"/>'
          f'<path fill="none" stroke="{paper}" stroke-width="3" d="M6 7H38V54H6ZM10 21H34M15 10V49M22 27H33V47H22ZM24 13H32"/></g>')
    gleam='<path fill="#DCFDFF" d="M0 -126l11 9 -12 12 -4 -9 -46 -4Z"/>'
    return wing, _group('main',main)+_group('accent',seal)+_group('detail',_group('blade',blade)), gleam


def _counter():
    # Seven-segment glyphs. Only one digit frame is exposed at any instant.
    bars=('M0 0H12','M12 0V10','M12 10V20','M0 20H12','M0 10V20','M0 0V10','M0 10H12')
    chars=['012345','12','01643','01623','5612','05623','056234','012','0123456','015623']
    def digit(n,x,y=0):
        d=''.join(bars[int(i)] for i in chars[n])
        return f'<path transform="translate({x} {y})" d="{d}"/>'
    face=digit(0,0)+digit(0,18)+digit(0,48)+digit(2,66)+digit(0,96)
    rotor=''.join(digit(i,114,28*i) for i in range(10))
    return ('<g transform="translate(236 -151)"><rect x="-15" y="-9" width="157" height="38" fill="#08080B"/>'
            '<g stroke="white" stroke-width="3" fill="none"><path d="M39 4V8M39 12V16M87 4V8M87 12V16"/>'
            +face+_group('window','<rect x="110" y="-280" width="22" height="560" stroke="none" fill="none"/>'+_group('counter',rotor))+'</g></g>')


def _poster(row, style):
    dark, light = '#090A0D', '#FFFFFF'
    acid, orange = '#FFC600', '#FF5013'
    # Print dots form two edge gradients, clear of the letter counters.
    dots = []
    for j in range(6):
        r = 6-j
        for i in range(15 - j):
            x = 164 + i*19 + j*28
            y = -106-j*16
            dots.append(f'M{x} {y}a{r} {r} 0 1 0 {2*r} 0a{r} {r} 0 1 0 -{2*r} 0Z')
    screen = f'<path fill="{dark}" d="{"".join(dots)}"/>'
    wing = screen + f'<g transform="rotate(180)">{screen}</g>'
    wing = f'<g opacity=".68" stroke="{light}" stroke-width="1.7">{wing}</g>'
    shift = row['variant'] * 11
    rail=(f'<path fill="{orange}" d="M-481 104H-113L-134 132H-502ZM88 -116H456L435 -88H67Z"/>'
          f'<path fill="{acid}" d="M-438 -77H-326L-357 -25H-469ZM275 79H431L412 111H256Z"/>'
          f'<path fill="{dark}" d="M-422 -77h9l-31 52h-9ZM-402 -77h9l-31 52h-9ZM-382 -77h9l-31 52h-9Z"/>')
    main=(f'<path stroke="{light}" stroke-width="5" fill="{dark}" d="M-427 98L-321 -99H{376+shift}L300 98Z"/>')
    bar=(_counter()+'<path fill="#FF4B09" d="M-343 -136h25v25h-25Z"/>'
         '<path fill="#111114" stroke="#fff" stroke-width="4" d="M-304 -136H-158L-182 -110H-328Z"/>'
         '<path fill="#FFBD00" d="M-291 -130h93l-14 14h-93Z"/>')
    raster = f'<path fill="{acid}" d="M-478 -53h150v4h-150ZM294 67h182v5H294Z"/>'
    return wing, _group('main', main)+_group('accent', _group('tape', rail))+_group('detail', bar), _group('raster', _group('cut', raster))


def svg(row, style):
    wing, actor, shine = (_ink if row['medium']=='ink' else _poster)(row, style)
    return ('<svg class="ax-print" viewBox="-600 -240 1200 480">'
            f'<g transform="scale({row["spread"]} 1)">{_group("wing", wing)}</g>'
            f'<g transform="rotate({row["angle"]*.21:.2f}) scale({row["width"]} 1)">{_group("actor", actor)}</g>'
            + _group('glow', shine) + '</svg>')


def css(row, style):
    common = """
.ax-layout .ax-actor{filter:none}
.ax-layout .ax-field::before{visibility:hidden}
.ax-layout .ax-streak{visibility:hidden}
"""
    if row['medium']=='ink':
        return common + """
.ax-layout .ax-field,.ax-layout .ax-bloom{visibility:hidden}
.ax-layout .ax-wick{filter:blur(12em)}
.ax-layout .ax-vapour{filter:blur(9em)}
.ax-layout .ax-wing{opacity:1}
.ax-layout .ax-wash{filter:blur(7em)}
.ax-layout .ax-bloom{border:none;background:radial-gradient(ellipse closest-side,#12151c80,transparent)}
.ax-layout .ax-echo{color:#17191e;visibility:hidden}
.ax-layout .mg-main .wt-w{background:none;-webkit-text-fill-color:#FFF9EB}
.ax-layout .mg-outline{-webkit-text-stroke:.045em #121419;text-shadow:0 .02em .05em #050609}
"""
    return common + """
.ax-layout .ax-field{visibility:hidden}
.ax-layout .ax-window{clip-path:inset(49.6% 0% 46% 0%) fill-box}
.ax-layout .ax-bloom{background:#FF5710;height:138em;clip-path:polygon(0 90%,100% 0,97% 18%,4% 100%)}
.ax-layout .ax-print{transform:rotate(-7deg)}
.ax-layout .mg-type{transform:rotate(-7deg) skewX(-14deg);letter-spacing:.09em}
.ax-layout .mg-type .wt-w{font-weight:900}
.ax-layout .mg-main .wt-w{background:none;-webkit-text-fill-color:#fff;-webkit-text-stroke:.012em white}
.ax-layout .mg-outline{-webkit-text-stroke:.174em #090A0D;text-shadow:.03em .03em #090A0D,.065em .06em #090A0D,.1em .09em #090A0D,.125em .105em #fff,-.02em -.02em #fff}
.ax-layout .ax-echo{color:#FFC600;text-shadow:8px 0 #FF520B;clip-path:polygon(0 34%,100% 34%,100% 39%,0 39%,0 52%,100% 52%,100% 61%,0 61%)}
.ax-layout .ax-sheen{color:#FF550F;-webkit-mask-image:linear-gradient(110deg,transparent 25%,white 41%,transparent 50%);clip-path:inset(41% 0% 53% 0%)}
"""


def motion(row, add, hold):
    if row['medium']=='ink':
        hold('ax-wash',dict(opacity=.4),dict(opacity=1),1840)
        hold('ax-wick',dict(opacity=.08,scaleY=.76),dict(opacity=.92,scaleY=1.3),1380)
        hold('ax-glint',dict(strokeDashoffset=0),dict(strokeDashoffset=-1148),1440,False)
        add('ax-blade','build',.25,.52,dict(clipPath='inset(0% 100% 0% 0%)'),dict(clipPath='inset(0% 0% 0% 0%)'),'expo.out')
        add('ax-bristle','build',.2,.73,dict(clipPath='inset(0% 100% 0% 0%)'),dict(clipPath='inset(0% 0% 0% 0%)'))
    else:
        add('ax-counter','breathe',0,1,dict(y=0),dict(y=-252),'steps(9)',durationMs=990,sustain=True,yoyo=False)
        add('ax-sheen','breathe',0,1,dict(x=-31),dict(x=12),'steps(4)',durationMs=380,sustain=True,yoyo=True)
        add('ax-cut','breathe',0,1,dict(x=-48),dict(x=6),'steps(4)',durationMs=460,sustain=True,yoyo=True)
