"""Small editorial illustrations, separated into three animatable plates.

Only draws captions saved while the five fixed media existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
import re
from math import sin, cos, radians


def draw(row, colors):
    kind = row['kind']
    d, m, e, a, l = [colors[k] for k in ('deep', 'metal', 'energy', 'accent', 'light')]
    if any(not re.fullmatch('#[a-fA-F0-9]{6}', c) for c in (d, m, e, a, l)):
        raise ValueError('Invalid print palette')
    n = max(1, min(4, int(row.get('density', 2))))
    v = int(row.get('variant', 0)) % 4
    s = int(row.get('seed', 1)) % 13
    main, trim, spec = [], [], []

    def mark(layer, shape, fill, edge=None, width=2):
        stroke = f' stroke="{edge}" stroke-width="{width}"' if edge else ''
        layer.append(f'<{shape} fill="{fill}"{stroke}/>')

    def p(layer, path, fill, edge=None, width=2):
        mark(layer, f'path d="{path}"', fill, edge, width)

    def wire(layer, path, edge, width=2):
        p(layer, path, 'none', edge, width)

    def dot(layer, x, y, r, fill, edge=None, width=2):
        mark(layer, f'circle cx="{x}" cy="{y}" r="{r}"', fill, edge, width)

    def flare(x, y, r):
        p(spec, f'M{x} {y-r}l3 {r-3} {r-3} 3 {-r+3} 3 -3 {r-3} -3 {-r+3} {-r+3} -3 {r-3} -3Z', l)

    angle = [-7, 5, -3, 9][v] + (s-6)*.35
    if kind == 'chapeau':
        # Underside, rolled edge, felt, bias-cut band.
        angle = [-13, -9, 10, 14][v] + s*.25
        p(main,'M-158 32Q-159 6 1 10T162 39C160 85-155 87-158 32Z',d,a,3)
        p(main,'M-155 31C-125 4 131 8 160 36Q71 70-155 31Z',m)
        p(main,'M-86 31Q-80-20-101-78C-80-102 80-100 101-77Q81-4 85 34Q0 54-86 31Z',m,d,4)
        p(main,'M-98-77Q-51-67-3-69L-6 38L-85 29Q-80-25-98-77M61-69L97-75Q80-19 84 32L39 38Z',d)
        p(main,'M-34-71L11-69L-19 23L-47 17Z',e)
        p(main,'M-101-78C-89-104 90-96 101-77Q34-56-101-78Z',d,a)
        wire(trim,'M-101-78Q-85-23-86 4M101-77Q86-31 86 4',a)
        wire(spec,'M-83-64Q-78-36-78-19M-66-62L-64-47M-58-61L-57-36',l,1)
        p(trim,'M-86-2Q-6 16 86 0L85 30Q-7 48-86 29Z',e,a)
        p(trim,'M-79 1Q4 24 77 5L30 21L72 31Q-55 12-79 1Z',m)
        p(trim,'M58 20Q113 63 158 4Q134 65 74 44Q95 86 142 82L119 90L131 104Q78 94 58 20Z',e,a)
        # Swept plume and cut barbs.
        p(trim,'M59 19Q64-54 155-83Q132-64 130-46L112-34L129-39Q121-16 97-13L113-11Q90 13 59 19Z',l,m)
        wire(trim,'M49 32Q89-41 141-73',a,4)
        for i in range(n+2):
            dot(trim,-66+i*18,16+i%3,3,a)
        wire(trim,'M-59 16Q-12 86 62 14M-29 18Q14 67 62 14',a)
        p(trim,'M58-8L79 15L59 43L39 15Z',d,a,4)
        p(trim,'M59-3L70 15L58 34L46 13Z',e)
        p(spec,'M58 0L57 18L46 13ZM-92-80Q-40-96 1-90Z',l)
        wire(spec,'M-148 37Q-101 57-27 50M59 41V66',a)
        dot(spec,59,72,7,l,a)
        flare(70,6,19+s)
        flare(-82,-87,12)
    elif kind == 'drop':
        angle = 0
        for side in (-1,1):
            x = side*(137+s)
            wire(main,f'M0 58Q{x} 63 {x} -48Q{x} 13 0 4',a,3)
            p(main,f'M0 19 Q{x} 64 {x} -48Q{side*109} 19 0 19Z',m,l)
            for i in range(n+1):
                dot(trim,side*(64+16*i),39-i*i*2,4,l,a)
            tip = side*(70+v*9)
            p(main,f'M0 22Q{tip} 9 {tip} -63Q{side*42} -19 0 -17Z',d,a)
        p(main,'M0-103C-9-63-68-29-62 14Q-59 62 0 76Q64 61 62 10C64-32 9-68 0-103Z',m,a,4)
        p(trim,'M0-79C-21-37-50-24-50 12Q-46 50 0 61Q45 54 50 17C57-14 10-55 0-79Z',e,l,3)
        p(trim,'M0-78L26 17L0 61L47 22ZM0 61L-40 33L-49 9L-26 17Z',d)
        p(spec,'M0-75Q-32-30-43 0L-22-12ZM0 59L21 22L41 26Z',l)
        wire(trim,'M0 76L-10 96L0 115L10 96ZM0-121V-103',a,3)
        flare(-27,-20,21)
        flare(33,42,14)
    elif kind == 'shell':
        angle = (v-1)*3
        for i in range(-n-2,n+3):
            t = radians(i*69/(n+2))
            r = 181+s-abs(i)*5
            def pt(dr, da):
                return f'{round(dr*sin(t+da))} {round(86-dr*cos(t+da))}'
            h = .67/(n+2)
            p(main,f'M0 89L{pt(r-12,-h)}Q{pt(r+25,0)} {pt(r-12,h)}Z',e if i%2 else m,a)
            p(trim,f'M0 84L{pt(r-15,0)}L{pt(r-18,h*.76)}Z',l if i%3==0 else d)
        wire(spec,f'M{pt(73,0)}L{pt(r-27,0)}',a,1)
        p(trim,'M-108 44Q-61 69 0 41Q51 67 108 44Q48 110 0 95Q-59 110-108 44Z',d,a,3)
        dot(trim,0,38,49,m,a,4)
        dot(trim,-4,32,43,e)
        dot(trim,-10,24,34,l)
        p(trim,'M-46 34Q-3 76 44 36Q0 101-46 34Z',a)
        flare(-39,9,24)
        flare(78,-44,15)
    elif kind == 'tube':
        wire(main,f'M{-81-s} -107L-3 -50L{74+s} -122',d,12)
        wire(main,f'M{-81-s} -107L-3 -50L{74+s} -122',a,5)
        p(main,'M-154-63L126-71L157-45L146 92L112 110L-126 106L-155 79Z',m,d,10)
        p(main,'M-149-63L130-69L116 86L-153 81Z',a,d,7)
        p(main,'M-133-40Q-117-53 47-47Q68-38 50 59Q46 72-119 63Q-140 61-133-40Z',d)
        p(main,'M-122-37Q-29-52 43-34L39 47Q-50 61-119 47Z',e)
        p(trim,'M-112-20L-47 0L-61 18L-101 2ZM-26 0L28-27L18 6L-17 16Z',d)
        p(spec,'M-88 0L-64 4L-68 10ZM10-7L-12 4L-8 9Z',l)
        wire(trim,['M-69 27L-57 37L-38 23L-21 33L-1 21','M-74 39L-21 22','M-63 24L-8 34','M-73 27Q-41 57-10 21'][v],d,7)
        for i in range(n+1):
            wire(spec,f'M-117 {-31+i*16}h{18+i*2}',l,1)
        wire(trim,'M-138 95h26M53 98h26',l,3)
        for y in [-34,17]:
            dot(trim,88,y,21,d,l,2)
            wire(trim,f'M77 {y+11}l22 -22',a,7)
        for i in range(n+2):
            wire(trim,f'M70 {46+i*6}h32',d,4)
        p(spec,'M-118-35L-32-40L-85-30L-118-6ZM133-45L145-32L133 27Z',l)
    elif kind == 'cassette':
        p(main,'M-150-92H146L159-78V78L144 96H-143L-159 81V-81Z',m,d,10)
        p(main,'M-138-73H138V43H-138Z',l,d,6)
        p(main,'M-134-68H135V-33H-134Z',a)
        p(main,'M-132 4L132-32V38H-132Z',e)
        p(main,'M-114 90L-91 48H91L114 90Z',d)
        wire(trim,'M-121-54H-32M-22-54H18M42-54H119',d,7)
        p(trim,'M-92-30H92V34H-92Z',d)
        p(trim,'M-32-14H32V16H-32Z',m,l)
        for x in (-61,61):
            dot(trim,x,1,32,d,l,3)
            dot(trim,x,1,21,m,a,5)
            dot(trim,x,1,12,d)
            dot(trim,x,71,10,e)
            for i in range(6):
                t = radians(i*60+s+v*16)
                dot(spec,x+round(17*cos(t)),1+round(17*sin(t)),3,l)
        for i in range(n+1):
            wire(trim,f'M{-22+i*10} -10v19',l,3)
        p(spec,'M-145-85H69L-93-79ZM114-31L78 37H95L130-31Z',l)
    elif kind == 'bolt':
        p(main,'M-146-75L-47-39L-22-109L25-46L156-85L95-3L168 39L59 36L83 102L-8 48L-150 91L-91 19L-165-8L-82-21Z',e,d,8)
        p(main,'M-122-58L-45-22L-27-68L-7-19L119-62L43 3L120 22L27 26L56 72L-22 34L-118 67L-62 10Z',d)
        p(trim,f'M{-6+s} -112H{100-v*8}L11-18L87-26L-88 117L-20 29L-101 42Z',a,d,7)
        p(spec,'M6-103H71L-51 11ZM-10 13L58-14L-11 46L12 10Z',l)
        for i in range(n+1):
            wire(trim,f'M{88+14*i} {49+3*i}l{8+i} {14+i*2}',a,5)
    else:
        raise ValueError('Unsupported print kind')
    return {name: f'<g transform="rotate({angle:.1f})">{"".join(group)}</g>'
            for name, group in [('main', main), ('accent', trim), ('detail', spec)]}
