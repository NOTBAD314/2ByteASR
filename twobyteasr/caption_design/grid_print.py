"""Small, palette-driven print blocks. Each ink is a path of disjoint runs.

Only draws captions saved while the five fixed media existed (until 2026-12-31), so that they keep looking as they did.
New captions never come here: see open_design and open_scene.
"""
from collections import defaultdict
from random import Random
import re


def _inks(colors):
    dark, mid, glow, trim, white = (colors[k] for k in ('deep','metal','energy','accent','light'))
    if not all(isinstance(c,str) and re.fullmatch('#[a-fA-F0-9]{6}', c)
               for c in (dark, mid, glow, trim, white)):
        raise ValueError('需要十六进制色板')

    def mix(a,b):
        return '#' + ''.join(f'{(i+j)//2:02x}' for i,j in zip(bytes.fromhex(a[1:]),bytes.fromhex(b[1:])))

    return dict(D=dark, S=mix(dark,mid), M=mid, P=mix(mid,white), E=glow,
                B=mix(glow,dark), A=trim, W=white, H=mix(glow,white))


def _sprite(kind, v, n, rng):
    grid = {}

    def bar(x,y,w,h,c):
        for j in range(y,y+h):
            for i in range(x,x+w):
                grid[i,j]=c

    def plus(x,y,c):
        bar(x-1,y,3,1,c)
        bar(x,y-1,1,3,c)
        grid[x,y]='W'

    if kind=='flask':
        # Bulb, angled glass neck and stopper share a half-step lip.
        for y,r in enumerate([3,5,6,7,7,8,8,8,8,7,7,6,5,3],7):
            left=9-r
            bar(left,y,r*2,1,'S')
            bar(left,y,r*2-1,1,'M')
            bar(left+1,y,r*2-3,1,'D')
            if y<16:
                grid[left,y]='P'
            if y>=11+v and y<20:
                bar(left+1,y,r*2-3,1,'B')
                if y<18:
                    bar(left+1,y,r*2-5,1,'E')
                if y==11+v:
                    bar(left+1,y,r*2-4,1,'H')
            if y in (10,11,12,13,14):
                grid[left+1,y]='W'
        for y in range(9,2,-1):
            x=18-y
            bar(x,y,6,1,'M')
            bar(x+1,y,3,1,'D')
            grid[x,y]='P'
        for i in range(4):
            bar(14+i,1+i,4,1,'A')
            grid[14+i,1+i]='W'
        for i in range(7):
            bar(11+i,2+i,3,1,'S')
            grid[11+i,2+i]='P'
        for i in range(n+1):
            grid[5+rng.randrange(7),rng.randrange(13,18)]='H'
        bar(6,18,4,1,'A')
        plus(18,13,'A')
    elif kind in ('pick','wand'):
        for i in range(14):
            x,y=2+i,18-i
            bar(x,y,3,3,'S')
            grid[x,y]='A' if i%4==0 else 'M'
            grid[x+1,y]='P'
        bar(1,18,4,3,'A')
        bar(1,18,2,2,'W')
        if kind=='pick':
            for i in range(14):
                x=7+i
                y=2+((i+1)**2)//(16+v)
                length=min(4,14-i)
                bar(x,y,1,length,'B')
                bar(x,y,1,min(2,length),'E')
                grid[x,y]='H'
                bar(20-y,20-x,length,1,'B')
                grid[20-y+length-1,20-x]='W'
            bar(x,y,1,1,'H')
            if i==13:bar(18,10,2,2,'E')
            bar(7,2,2,2,'H')
            bar(12,5,5,4,'A')
            bar(13,5,3,3,'S')
            bar(13,5,2,2,'W')
        else:
            for i in range(8):
                grid[9+i,5+i]='A'
                grid[10+i,5+i]='P'
            for j in range(-4,5):
                r=4-abs(j)
                bar(16-r,5+j,2*r+1,1,'B')
                bar(16-r,5+j,r+1,1,'E')
                grid[16-r,5+j]='H'
            plus(15,4,'W')
            plus(5,5+v,'A')
            plus(17,17-v,'E')
        for i in range(n):
            grid[7+i*2,19-i]='E' if i%2 else 'A'
    elif kind=='rune':
        for k in range(4):
            for i in range(9):
                x,y=i,9-i
                for j in range(2):
                    grid[11+x,11-y+j]='E' if k%2 else 'A'
            bar(10,1,3,4,'P')
            grid[11,2]='W'
            bar(14,5+v,2+n//2,1,'M')
            grid={(22-y,x):c for (x,y),c in grid.items()}
        for y in range(-4,5):
            r=4-abs(y)
            bar(11-r,11+y,2*r+1,1,'B')
            bar(11-r,11+y,r+1,1,'E')
        plus(11,10,'H')
    elif kind=='ore':
        for x,y,height,r in [(5,18,10,3),(16,18,12-v,3),(10,20,19-v,4)]:
            for j in range(height):
                w=min(r,j,height-j+1)
                offset=(x-10)*(height-j)//(height*3)
                u=x+offset
                bar(u-w,y-height+j,2*w+1,1,'B')
                bar(u-w,y-height+j,w+1,1,'E')
                grid[u-w,y-height+j]='H'
                if j>r+3 and j<height-2 and (j+u)%6==0:
                    grid[u-1,y-height+j]='H'
                    grid[u+1,y-height+j]='M'
                if j<r+2:
                    grid[u,y-height+j]='W'
        plus(11,6,'W')
        plus(4,3,'A')
        for i in range(n+3):
            bar(3+i*2,18+i%2,2,2,rng.choice('APS'))
    elif kind=='steps':
        # A flight of plain blocks, each with a lit top and a dark side.
        for i in range(4):
            x,top=1+i*5,16-i*(3+v%2)
            for y in range(top,20,4):
                bar(x,y,5,4,'M')
                bar(x+4,y,1,4,'S')
                bar(x,y+3,5,1,'S')
            bar(x,top,5,2,'E')
            bar(x,top,4,1,'H')
            grid[x+1+rng.randrange(3),top+3]='P'
        for i in range(n):
            bar(2+i*4,3+(i+v)%3,2,2,'A' if i%2 else 'W')
    elif kind=='spark':
        # A four-way glint: long arms, short diagonals.
        arm=8+v//2
        for i in range(-arm,arm+1):
            wide=1 if abs(i)>arm//2 else 2
            bar(11+i,11-wide+1,1,2*wide-1,'E' if abs(i)>3 else 'H')
            bar(11-wide+1,11+i,2*wide-1,1,'E' if abs(i)>3 else 'H')
        for i in range(2,4+v%2):
            for a,b in ((1,1),(1,-1),(-1,1),(-1,-1)):
                grid[11+a*i,11+b*i]='B'
        bar(10,10,3,3,'W')
        for i in range(n+1):
            plus(3+(i%2)*16,4+(i//2)*13,'A')
    # One-pixel keyline around the union, including the negative spaces.
    result={(x+dx,y+dy):'D' for x,y in grid for dx,dy in ((1,0),(-1,0),(0,1),(0,-1))}
    result.update(grid)
    if v%2:
        result={(22-x,y):c for (x,y),c in result.items()}
    return result


def _runs(grid):
    rows=defaultdict(list)
    for (x,y),c in grid.items():
        rows[y].append(x)
    for y,xs in sorted(rows.items()):
        x=min(xs)
        while x<=max(xs):
            if (x,y) not in grid:
                x+=1
                continue
            c=grid[x,y]
            start=x
            while grid.get((x,y))==c:
                x+=1
            yield c,f'M{start*10-115} {y*10-110}h{(x-start)*10}v10H{start*10-115}Z'


def _cube(v,n,rng):
    # Oblique faces share grid coordinates. Keep a dark seam on the visible edges.
    yield 'D','M0 -128L138 -63V64L0 129L-138 64V-63Z'
    yield 'S','M-128 -55L-4 4V116L-128 57Z'
    yield 'S','M128 -55L5 4V116L128 57Z'
    yield 'E','M0 -117L121 -60L0 -3L-121 -60Z'
    yield 'P','M-121 -60L0 -117L12 -111L-109 -54Z'
    for side in (-1,1):
        for i in range(8):
            x=side*(6+15*i)
            y=6-7*i
            h=(2+rng.randrange(3))*10
            yield 'E' if side<0 else 'B',f'M{x} {y}l{15*side} -7v{h}l{-15*side} 7Z'
            yield 'H' if side<0 else 'E',f'M{x} {y}l{15*side} -7v5l{-15*side} 7Z'
            for j in range(n):
                u=y+h+j*14+rng.randrange(5)
                if u-y<93:
                    yield rng.choice('PAMA') if v>=2 else rng.choice('PMPM'),f'M{x} {u}l{13*side} -6v10l{-13*side} 6Z'
    for i in range(5+n*2):
        a,b=rng.randrange(6),rng.randrange(6)
        yield rng.choice('HWPA'),f'M{(a-b)*17} {-108+(a+b)*8}l15 7 -15 7 -15 -7Z'


def draw(row, colors):
    kind=row['kind']
    if kind not in ('flask','wand','rune','cube','pick','ore','steps','spark'):
        raise ValueError('未知印版')
    def field(key,value,lo,hi):
        x=row.get(key,value)
        if type(x) is not int or not lo<=x<=hi:
            raise ValueError(key)
        return x
    v=field('variant',0,0,3)
    n=field('density',2,1,4)
    rng=Random(field('seed',1,1,999)+v*1009)
    inks=_inks(colors)
    paths=defaultdict(list)
    for c,d in (_cube(v,n,rng) if kind=='cube' else _runs(_sprite(kind,v,n,rng))):
        paths[c].append(d)
    base='DSBEM' if kind=='cube' and v%2==0 else 'DSBME'
    return {layer:''.join(f'<path fill="{inks[k]}" d="{"".join(paths[k])}"/>' for k in keys if paths[k])
            for layer,keys in [('main',base),('accent','PA'),('detail','HW')]}
