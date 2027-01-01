"""Bounded polar drawing vocabulary. One motion target per drawing, never per tick."""
from __future__ import annotations

from math import cos, isfinite, radians, sin
import re


def number(data, key, default, lo, hi):
    v = data.get(key, default)
    if type(v) not in (int, float) or not isfinite(v) or not lo <= v <= hi:
        raise ValueError(f'{key} 必须在 {lo}–{hi} 之间，收到 {str(v)[:24]}')
    return v


def fmt(x):
    return f'{x:.2f}'.rstrip('0').rstrip('.') if abs(x) >= .005 else '0'


def polar(r, deg):
    a = radians(deg)
    return f'{fmt(r*sin(a))} {fmt(-r*cos(a))}'


def free_path(d):
    # Closed, finite grammar. No URI, markup, exponent or implicit path explosion.
    if not isinstance(d, str) or not 5 <= len(d) <= 500 or not re.fullmatch(
            r'[Mm][MmLlHhVvQqTtCcSsZzAa0-9., +\-]+', d):
        raise ValueError('自由轮廓需要简短 SVG 路径')
    parts = re.findall(r'[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)', d)
    if ''.join(parts) != re.sub(r'[, ]', '', d) or len(parts) > 140:
        raise ValueError('轮廓过于复杂')
    arity = dict(M=2, L=2, H=1, V=1, Q=4, T=2, C=6, S=4, A=7, Z=0)
    remaining = 0
    for token in parts:
        if token.isalpha():
            if remaining:
                raise ValueError('路径坐标不完整')
            command = token.upper()
            remaining = arity[command]
        else:
            remaining = remaining or arity[command]
            if not remaining or abs(float(token)) > 700 or (
                    command == 'A' and remaining in (3,4) and token not in ('0','1')):
                raise ValueError('路径坐标或弧线标记超出范围')
            remaining -= 1
    if remaining:
        raise ValueError('路径坐标不完整')
    return d


def _dots(row, radius):
    # A bitmap or a staggered compound-eye lattice.
    compound = row['kind'] == 'compound'
    pitch = number(row,'pitch',12,6 if compound else 4,70 if compound else 60)
    if compound:
        half = int(radius/pitch)
        if half > 11:
            raise ValueError('复眼点距过小，请将 pitch 增大到半径的十分之一')
        points = [(i+.5*(j%2),j*.866) for j in range(-half-1,half+2)
                  for i in range(-half-1,half+1)
                  if (i+.5*(j%2))**2+(j*.866)**2 <= (radius/pitch)**2]
    else:
        bits = row.get('bits')
        # A space separates glyphs in bitmap lettering, like an unlit cell.
        if isinstance(bits,list):
            bits=[s.replace(' ','0') if isinstance(s,str) else s for s in bits]
        if not isinstance(bits,list) or not 1<=len(bits)<=20 or any(
                not isinstance(s,str) or not re.fullmatch('[01]{1,48}',s) or len(s)!=len(bits[0]) for s in bits):
            raise ValueError('点阵需要等宽 01 字符串数组，最多 48 列、20 行')
        if len(bits)*pitch>480 or len(bits[0])*pitch>1200:
            raise ValueError('点阵超出画布，请缩小 pitch')
        points = [(i-(len(line)-1)/2,j-(len(bits)-1)/2)
                  for j,line in enumerate(bits) for i,ch in enumerate(line) if ch=='1']
    if not 1<=len(points)<=400:
        raise ValueError('每层需要 1 至 400 个亮点')
    # Nonzero short subpaths keep round caps across SVG renderers.
    d = ''.join(f'M{fmt(x*pitch)} {fmt(y*pitch)}h.01' for x,y in points)
    return (f'<path d="{d}" fill="none" stroke-linecap="round" '
            f'stroke-width="{fmt(pitch*(.82 if compound else .69))}"/>',1,1)


def _organic(kind,r,inner,width,n):
    # Each motif owns its path length, so trace timing is independent of size.
    if kind=='filigree':
        # Width in a hairline drawing is often the nib size; protect the
        # counterform of each curl when the motif is shown at video scale.
        width=max(width,(r-inner)*.32)
    if kind=='branch':
        width=max(width,(r-inner)*.16)
    def at(u,v):
        return f'{fmt(width*u)} {fmt(-inner-v*(r-inner))}'
    if kind=='filigree':
        d=(f'M{at(0,0)} C{at(-1,.28)} {at(1.3,.44)} {at(.7,.86)} '
           f'C{at(.36,1.18)} {at(-.8,.97)} {at(-.47,.67)} '
           f'C{at(-.16,.42)} {at(.34,.67)} {at(.07,.77)}')
    elif kind=='branch':
        d=f'M{at(0,0)}L{at(0,1)}'
        for sign in (-1,1):
            for level,w in ((.15,1),(.39,.74),(.64,.48)):
                d+=f'M{at(0,level)}L{at(sign*w,level+.21)}'
                d+=f'M{at(sign*w*.57,level+.12)}L{at(sign*w*.58,level+.235)}'
                d+=f'M{at(sign*w*.57,level+.12)}L{at(sign*w*.88,level+.13)}'
        d+=f'M{at(0,.7)}L{at(.18,.84)} {at(0,1)} {at(-.18,.84)}Z'
    else:
        d=f'M{at(0,1)}L{at(1,.09)} {at(0,0)} {at(-1,.09)}Z'
    return f'<path pathLength="100" d="{d}" stroke-linecap="round"/>',n,n


def draw(row):
    """Return a motif, radial count and a separate inset for polished facets."""
    if not isinstance(row,dict):
        raise ValueError('图层必须是对象')
    kind = row.get('kind')
    r = number(row,'r',120,2,570)
    inner = number(row,'inner',r*.68,0,570)
    count = number(row,'n',1,1,96 if kind=='ticks' else 24)
    if not isinstance(count,int):
        raise ValueError('阵列数量必须是整数')
    width = number(row,'width',min(20,r*.22),.5,360)
    sweep = number(row,'sweep',min(355,320/count),.5,359.99)
    a,b,w = fmt(r),fmt(inner),fmt(width)
    inset = ''
    if kind in ('matrix','compound'):
        if count != 1:
            raise ValueError('点阵使用 bits 或 pitch 排列，不用 n')
        return _dots(row,r)
    if kind in ('filigree','branch','ray'):
        return _organic(kind,r,number(row,'inner',r*.12,0,r-.1),width,count)
    if kind in ('fin','dial','gem'):
        return engraving(kind,row,r,inner,width,count)
    if kind == 'path':
        d = free_path(row.get('d'))
    elif kind == 'ticks':
        # Dashed circles are constant cost even for 96 graduations.
        return (f'<circle r="{fmt((r+inner)/2)}" pathLength="{count}" '
                f'stroke-dasharray=".19 .81" stroke-width="{fmt(max(.6,abs(r-inner)))}" fill="none"/>',1,count)
    elif kind == 'arc':
        start,end = -sweep/2,sweep/2
        d = f'M{polar(r,start)} A{a} {a} 0 {int(sweep>180)} 1 {polar(r,end)}'
        if 'inner' in row and inner and inner!=r and row.get('fill','none')!='none':
            d += f'L{polar(inner,end)} A{b} {b} 0 {int(sweep>180)} 0 {polar(inner,start)}Z'
    elif kind == 'prism':
        center = fmt((r+inner)*.5)
        d = f'M0 -{a}L{w} -{center} 0 -{b} -{w} -{center}Z'
        inset = f'M0 -{a}L{w} -{center} 0 -{b}Z'
    elif kind == 'flare':
        d = 'M'+'L'.join(polar(r if i%2==0 else inner,180*i/count) for i in range(2*count))+'Z'
        count = 1
    elif kind == 'blade':
        d = f'M0 -{a}L{w} -{b} 0 -{fmt(inner+width*.72)} -{fmt(width*.25)} -{b}Z'
        inset = f'M0 -{a}L{w} -{b} 0 -{fmt(inner+width*.72)}Z'
    elif kind == 'frame':
        d = f'M-{w} -{b}V-{fmt(r-width*.25)}L-{fmt(width*.7)} -{a}H{fmt(width*.44)}L{w} -{b}'
    else:
        raise ValueError(f'不支持的几何图元 {kind}')
    markup=f'<path pathLength="100" d="{d}"/>'
    if inset:
        markup+=f'<path d="{inset}" fill="white" opacity=".48" stroke="none"/>'
    return markup,count,count


def engraving(kind,row,r,inner,width,n):
    """Faceted lancet, concentric index and brilliant-cut jewel in local coordinates."""
    if kind=='dial':
        a=fmt(r)
        return (f'<circle r="{a}" fill="none"/>'
                f'<circle r="{fmt(r*.962)}" fill="none" stroke-width=".85"/>'
                f'<circle r="{fmt(r*.90)}" fill="none" stroke-width="{fmt(min(width,r*.1))}" '
                f'pathLength="{n}" stroke-dasharray=".07 .93"/>'
                f'<circle r="{fmt(r*.82)}" fill="none" stroke-width="1.5" '
                f'pathLength="{n}" stroke-dasharray=".68 .32"/>', 1, n)
    if kind=='fin':
        # A local rib with a hollow centre. Fractional positions track both ends.
        def point(u,v):
            return f'{fmt(width*u)} {fmt(-inner-v*(r-inner))}'
        def facet(*pairs):
            return 'M'+'L'.join(point(*p) for p in pairs)+'Z'
        outline=facet((0,1),(.94,.29),(.53,.22),(.38,.063),(0,0),(-.65,.14),(-.66,.37))
        channel=facet((0,.87),(.49,.34),(.16,.26),(0,.09),(-.28,.27))
        facet1=facet((0,1),(-.66,.37),(-.65,.14),(0,.09),(-.28,.27))
        edge=facet((0,1),(.94,.29),(.55,.32))
        return (f'<path pathLength="100" d="{outline}"/>'
                f'<path d="{facet1}" stroke="none" fill="white" opacity=".47"/>'
                f'<path d="{channel}" stroke-width="1.35" fill="black" fill-opacity=".74"/>'
                f'<path d="{edge}" stroke="none" fill="white" opacity=".85"/>'
                f'<path d="M{point(0,.75)}L{point(0,.18)}" stroke-width="1.6"/>',n,n*3)
    sides=min(12,max(3,n))
    def poly(radius,shift):
        return 'M'+'L'.join(polar(radius,(i+shift)*360/sides) for i in range(sides))+'Z'
    facets=[]
    for i in range(sides):
        d='M'+polar(r,i*360/sides)+'L'+polar(inner,(i+.5)*360/sides)+' 0 0Z'
        facets.append(f'<path d="{d}" fill="{"white" if i%2 else "black"}" opacity=".45"/>')
    return (f'<path d="{poly(r,0)}"/><g stroke-width=".7">'+''.join(facets)+
            f'</g><path d="{poly(inner*.62,.5)}" stroke-width="1" fill="white" fill-opacity=".56"/>',1,sides)


def _paired_displays(rows):
    # Fit a pixel inscription to two equal, mirrored dot fields. Its bits
    # cross the gap in reading order; never add a glyph the author didn't draw.
    labels=[i for i,r in enumerate(rows) if isinstance(r,dict) and r.get('kind')=='matrix']
    if len(labels)!=1:return {}
    for i,r in enumerate(rows):
        if not isinstance(r,dict) or r.get('kind')!='compound' or not r.get('clip'):continue
        x=number(r,'x',0,-560,560)
        y=number(r,'y',0,-215,215)
        radius=number(r,'r',120,2,570)
        if x>=0 or not .8*radius<=-x<=1.8*radius:continue
        for j,t in enumerate(rows):
            if (isinstance(t,dict) and t.get('kind')=='compound' and t.get('x')==-x and t.get('clip')
                    and t.get('r')==radius and t.get('y',0)==y and t.get('ink')==r.get('ink')):
                return dict(label=labels[0],fields=(i,j),x=-x,y=y,r=radius,ink=r.get('ink','light'))
    return {}


def _matrix_inlay(bits,pair,ink):
    # Each lit cell becomes a small rounded vertical bar. The slanted baseline
    # follows the local displacement from the centre of the two surfaces.
    half=len(bits[0])//2
    pitch=min(pair['r']*1.85/max(1,half),pair['r']*1.2/len(bits))
    pieces=[]
    for sign,start,end in ((-1,0,half),(1,half,len(bits[0]))):
        x=pair['x']*sign
        cmds=[]
        for i,row in enumerate(bits):
            for j in range(start,end):
                if row[j]!='1':continue
                u=(j-(start+end-1)*.5)*pitch
                v=(i-(len(bits)-1)*.5)*pitch*1.75
                cmds.append(f'M{fmt(u)} {fmt(v)}v{fmt(pitch*.52)}')
        if cmds:
            pieces.append(f'<g transform="translate({fmt(x)} {fmt(pair["y"])}) skewY({-22*sign})">'
                f'<path stroke="{ink}" stroke-linecap="round" stroke-width="{fmt(pitch*.96)}" d="{"".join(cmds)}"/></g>')
    return ''.join(pieces)


def _bevel(shape, amount, color):
    """Add two compact facet paths inside the same definition as a closed cut."""
    match=re.search(r' d="([Mm][^"]+[Zz])"',shape)
    if not match or not amount:
        return ''
    d=match[1]
    if re.search(r'[AaCcQqSsTt]',d):
        return ''
    # Disjoint diamond strokes retain separate bevels within a single path.
    if d.count('M')>1 and re.fullmatch(r'(?:M[-.0-9 ]+(?:L[-.0-9 ]+){3}Z){2,7}',d):
        return ''.join(_bevel(f'<path d="{piece}"/>',amount,color)
                       for piece in re.findall('M[^M]+',d))
    # A thin cut needs internal planes; its brightest face must taper to a point.
    if re.fullmatch(r'M[-.0-9 ]+(?:L[-.0-9 ]+){3}Z',d):
        values=[float(z) for z in re.findall(r'-?\d+(?:\.\d+)?',d)]
        if len(values)==8:
            x,y,a,b,u,v,c,f=values
            if (u-x)**2+(v-y)**2>3*((a-c)**2+(b-f)**2):
                mid=(fmt((a+c)*.5),fmt((b+f)*.5))
                return (f'<g class="geo-bevel" stroke="none">'
                    f'<path d="M{x} {y}L{a} {b} {u} {v}Z" fill="{color("deep")}" opacity="{fmt(amount*.61)}"/>'
                    f'<path d="M{c} {f}L{mid[0]} {mid[1]} {u} {v}Z" fill="{color("light")}" opacity="{fmt(amount*.9)}"/>'
                    f'<path d="M{a} {b}L{c} {f} {u} {v}Z" fill="{color("energy")}" opacity="{fmt(amount*.2)}"/>'
                    f'<path d="M{x} {y}L{u} {v} M{a} {b}L{c} {f}" fill="none" stroke="{color("light")}" stroke-width="1.15"/></g>')
    # A compound outline with holes has no single inward direction.
    tokens=re.findall(r'[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)',d[:-1])
    points=[]
    i=0
    x=y=0.
    while i<len(tokens):
        if tokens[i].isalpha():
            command=tokens[i]
            if (command in 'Mm' and points) or command in 'Zz':
                return ''
            i+=1
        if command not in 'Vv':
            x=float(tokens[i])+(x if command.islower() else 0)
            i+=1
        if command not in 'Hh':
            y=float(tokens[i])+(y if command.islower() else 0)
            i+=1
        points.append((x,y))
    edges=list(zip(points,points[1:]+points[:1]))
    area=sum(x*v-y*u for (x,y),(u,v) in edges)
    if not area:
        return ''
    side=1 if area>0 else -1
    facets=[[],[]]
    for (x,y),(u,v) in edges[:8]:
        dx,dy=u-x,v-y
        length=(dx*dx+dy*dy)**.5
        if length<4:
            continue
        depth=min(length*.036,abs(area)/length*.22,8)*amount
        nx,ny=-dy*side/length,dx*side/length
        path=(f'M{fmt(x)} {fmt(y)}L{fmt(u)} {fmt(v)}'
              f'L{fmt(x+dx*.72+nx*depth)} {fmt(y+dy*.72+ny*depth)}'
              f'L{fmt(x+dx*.19+nx*depth*.67)} {fmt(y+dy*.19+ny*depth*.67)}Z')
        facets[int(nx+ny<=0)].append(path)
    if not any(facets):
        return ''
    return ('<g class="geo-bevel" stroke="none">'+''.join(
        f'<path d="{"".join(paths)}" fill="{color(key)}" opacity="{alpha}"/>'
        for paths,key,alpha in zip(facets,('light','deep'),('.9','.56')) if paths)+'</g>')


def _paint_gradient(row, index, color):
    from hashlib import sha256
    stops=row['gradient']
    if not isinstance(stops,list) or not 2<=len(stops)<=4 or 'none' in stops:
        raise ValueError('渐变必须指定 2–4 个有效色板角色')
    opacity=row.get('gradientAlpha',[1]*len(stops))
    if not isinstance(opacity,list) or len(opacity)!=len(stops) or any(
            type(a) not in (int,float) or not 0<=a<=1 for a in opacity):
        raise ValueError('渐变每个色标需对应一个 0–1 的透明度')
    theta=radians(number(row,'gradientAngle',90,-180,180))
    x,y=cos(theta)*.5,sin(theta)*.5
    body=(f'x1="{fmt(.5-x)}" y1="{fmt(.5-y)}" x2="{fmt(.5+x)}" y2="{fmt(.5+y)}">'
          +''.join(f'<stop offset="{fmt(i/(len(stops)-1))}" stop-color="{color(key)}" stop-opacity="{fmt(opacity[i])}"/>'
                   for i,key in enumerate(stops)))
    key=f'paint{index}'+sha256(body.encode()).hexdigest()[:12]
    return f'url(#{key})',f'<linearGradient id="{key}" {body}</linearGradient>'


def _crystal_sections(row, color):
    """Subdivide independent pen cuts in their own longitudinal/transverse bases.

    Every new point is a convex combination inside the original quadrilateral.
    Cuts remain independently animatable under the same mirrored <use>.
    """
    data = row['d']
    if not re.fullmatch(r'(?:M[-.0-9 ]+(?:L[-.0-9 ]+){3}Z){1,6}',data):
        return ''
    pieces=[]
    for piece in re.findall('M[^M]+', data):
        p = [float(z) for z in re.findall(r'-?\d+(?:\.\d+)?', piece)]
        if len(p)!=8:
            return ''
        x,y,l,b,u,v,r,d=p
        if (u-x)**2+(v-y)**2<2*((l-r)**2+(b-d)**2):
            return ''
        def point(axial, lateral=0):
            # The ridge from heel to tip carries two opposing caustics.
            side = (l,b) if lateral < 0 else (r,d)
            f=abs(lateral)
            return fmt(((1-axial)*x+axial*u)*(1-f)+side[0]*f)+' '+fmt(((1-axial)*y+axial*v)*(1-f)+side[1]*f)
        def wedge(key,alpha,*coords):
            path='M'+'L'.join(coords)+'Z'
            return f'<path d="{path}" fill="{color(key)}" opacity="{alpha}" stroke="none"/>'
        heel,tip,left,right=point(0),point(1),point(0,-1),point(0,1)
        cut=f'<path pathLength="100" d="{piece}"/>'
        core=(wedge('deep',.67,heel,left,tip)
              +wedge('light',.94,right,point(.37),tip)
              +wedge('energy',.48,left,right,point(.78))
              +wedge('metal',.68,left,heel,point(.58),point(.23,-.3))
              +wedge('light',.46,point(.12),point(.78,-.44),point(.47,.77))
              +wedge('light',.82,left,tip,point(.69,-.24))
              +wedge('deep',.37,right,point(.18,.35),heel)
              +wedge('accent',.48,point(.31,-.6),point(.24,.7),point(.39)))
        ridge=f'M{heel}L{tip}M{left}L{point(.39)}L{right}'
        # One compound stroke for fine fracture lines, confined to one flank.
        frost=''.join(f'M{point(t,-.69)}L{point(t+.06,-.21)}L{point(t+.02,.13)}'
                      for t in (.18,.26,.61,.66))
        pieces.append('<g class="geo-cut">'+cut+'<g class="geo-inlay">'+core+
                      f'<path d="{ridge}" fill="none" stroke="{color("light")}" stroke-width="1.4"/>'
                      f'<path d="{frost}" fill="none" stroke="{color("light")}" stroke-width=".92" opacity=".74"/>'
                      '</g></g>')
    return pieces


class VectorBudgetExceeded(ValueError):
    """The geometry is valid but its SVG exceeds the player's fixed limits."""


def vector_layers(rows, palette, *, refined=False):
    if (not isinstance(rows,list) or not 1 <= len(rows) <= 32 or
            len(rows)>24 and not all(isinstance(r,dict) and r.get('kind')=='path' for r in rows)):
        raise ValueError('每份设计需要 1–24 个图层组，全部为自由路径时最多 32 组')
    def color(key):
        if key=='none':
            return 'none'
        value=palette.get(key) if isinstance(key,str) else None
        if not isinstance(value,str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}',value):
            raise ValueError(f'颜料 {key} 不在作品色板内')
        return value
    output=[]
    backing=[]
    defs=[]
    # If the illustrator omitted all paint fills and weights, preserve the
    # paths and give closed contours a low-opacity wash. Explicit none wins.
    line_art=all(isinstance(r,dict) and 'fill' not in r and 'line' not in r for r in rows)
    pair=_paired_displays(rows)
    from .precision_geometry import build_component, component
    from . import drawing_tools
    instances=features=0
    for i,row in enumerate(rows):
        precision=component(row)
        tool=not precision and row.get('kind') in drawing_tools.KINDS
        if tool:
            shape,definition=drawing_tools.draw(row,i,color)
            defs.append(definition)
            n=units=1
        elif precision:
            shape,definitions,used=build_component(row,i,color)
            defs.extend(definitions)
            instances+=used
            n,units=1,1
        else:
            shape,n,units=draw(row)
        mirror=not precision and not tool and row.get('mirror') is True
        # A translated pair may already describe both halves. Do not create a
        # third copy reflected around a local origin on one of those halves.
        if mirror and row.get('x') and any(other is not row and isinstance(other,dict)
                and other.get('kind')==row['kind'] and other.get('x')==-number(row,'x',0,-560,560)
                and other.get('angle',0)==-number(row,'angle',0,-360,360)
                and all(other.get(k)==row.get(k) for k in ('y','r','width','d','inner')) for other in rows):
            mirror=False
        instances+=n*(2 if mirror else 1)
        features+=units*(2 if mirror else 1)
        if instances>112 or features>360:
            raise ValueError('阵列超过绘制预算')
        ink=color(row.get('ink','light'))
        fill=color(row.get('fill','none'))
        weight=fmt(number(row,'line',1.8,.45,12))
        angle=number(row,'angle',0,-360,360)
        x,y=(number(row,k,0,-bound,bound) for k,bound in [('x',560),('y',215)])
        opacity=fmt(number(row,'opacity',1,.06,1))
        mask = ''
        wash=''
        kind=row['kind']
        if line_art and ink!='none':
            weight=fmt({'branch':2.7,'filigree':1.7,'path':2.8,'ray':2.2,'frame':2}.get(kind,1.75))
            if kind=='path' and row['d'].strip().lower().endswith('z'):
                is_curve=bool(re.search('[cqsCQS]',row['d']))
                fill=ink
                wash=' fill-opacity=".18"' if is_curve else (' fill-opacity=".78"' if row.get('ink')=='deep' else ' fill-opacity=".38"')
            elif kind in ('ray','blade','flare','prism'):
                fill=ink
                wash=' fill-opacity=".82"'
        if kind in ('path','ray') and 'gradient' in row:
            fill,definition=_paint_gradient(row,i,color)
            defs.append(definition)
            wash=''
        if 'clip' in row:
            outline = free_path(row['clip'])
            if not outline.rstrip().endswith(('z','Z')):
                raise ValueError('裁切轮廓必须闭合')
            from hashlib import sha256
            correction=''
            if row['kind']=='compound' and not angle and not mirror:
                # Some drawings express a cropped dot field in artboard space.
                # Map only absolute masks centered on the translated field.
                from .precision_language import _bounds
                if re.fullmatch(r'[MLHVQCSZ0-9., +\\-]+',outline):
                    l,t,right,b=_bounds(dict(kind='path',d=outline))
                    if l<x<right and t<y<b and not (l<0<right and t<0<b):
                        correction=f' transform="translate({fmt(-x)} {fmt(-y)})"'
            clip_id = 'cut'+str(i)+'-'+sha256((outline+correction).encode()).hexdigest()[:16]
            defs.append(f'<clipPath id="{clip_id}"><path d="{outline}"{correction}/></clipPath>')
            mask = f' clip-path="url(#{clip_id})"'
        paint=(f'fill="none" stroke="none" opacity="{opacity}"' if tool else
               f'fill="{fill}"{wash} stroke="{ink}" stroke-width="{weight}" opacity="{opacity}"')
        tf=f'translate({fmt(x)} {fmt(y)}) rotate({fmt(angle)})'
        if pair and line_art and kind=='path' and re.fullmatch(r'[MLZ0-9., +\\-]+',row['d']):
            # Align enclosing polygonal wells to their paired display. A
            # compressed lower edge leaves clearance for auxiliary lettering.
            from .precision_language import _bounds
            l,t,h,b=_bounds(row)
            if l<=-pair['x'] and h>=pair['x'] and t<=pair['y']<b:
                center=(h+l)/2
                def reshape(match):
                    u,v=float(match[1])-center,float(match[2])
                    depth=max(0,min(1,(v-pair['y'])/(b-pair['y'])))
                    return fmt(u*(1-.33*depth))+' '+fmt(v*(1-.32*depth*abs(u)/max(1,(h-l)*.5)))
                d=re.sub(r'(-?[0-9.]+)[ ,]+(-?[0-9.]+)',reshape,row['d'])
                shape=f'<path pathLength="100" d="{d}"/>'
        if pair and kind=='ticks' and abs(x)<pair['x'] and number(row,'r',120,2,570)>=pair['r']:
            scale=min(2.45,pair['x']*2.9/row.get('r',120))
            tf=f'translate({fmt(x)} 0) scale({fmt(scale)})'
        if pair and i==pair['label']:
            shape=_matrix_inlay(row['bits'],pair,color(pair['ink']))
            tf='translate(0 0)'
        if pair and i in pair['fields']:
            # A diffuse lattice below the brighter, continuous pixel text.
            tf+=f' skewY({22 if x<0 else -22})'
            paint+= ' stroke-opacity=".44"'
        cuts = _crystal_sections(row,color) if refined and kind=='path' and row.get('bevel') and row.get('role')=='focus' else ''
        if cuts:
            shape=''.join(cuts)
        elif kind in ('path','ray') and 'bevel' in row:
            shape+=_bevel(shape,number(row,'bevel',0,0,1),color)
        if n>1 or mirror:
            # The clip is local to each instance. Clipping the combined group
            # after mirroring would erase the opposite half of a paired design.
            # Charge and emit one reusable group per facet. Reusing the whole
            # compound path as one definition exceeds the 32-node local cap.
            groups = [(f'art{i}c{k}', part) for k,part in enumerate(cuts)] if cuts else [(f'art{i}',shape)]
            defs.extend(f'<g id="{name}">{part}</g>' for name,part in groups)
            copies=''.join(f'<use href="#{name}" transform="rotate({fmt(360*j/n)})"{mask}/>'
                           for j in range(n) for name,_ in groups)
            mask = ''
            if mirror:
                # Reflect the oriented motif, not its unrotated radial axis.
                copies=(f'<g transform="rotate({fmt(angle)})">{copies}</g>'
                        f'<g transform="scale(-1 1) rotate({fmt(angle)})">{copies}</g>')
                tf=f'translate({fmt(x)} {fmt(y)})'
            shape=copies
        target=backing if pair and kind=='ticks' else output
        target.append(f'<g transform="{tf}"><g class="mg-part{i}" {paint}{mask}>{shape}</g></g>')
    html=('<svg class="mg-vector" viewBox="-600 -240 1200 480" stroke-linejoin="round">'
          +'<defs>'+''.join(defs)+'</defs>'+''.join(backing+output)+'</svg>')
    if (html.count('<path')+html.count('<use')>240 or len(html)>13700
            or len(re.findall(r'<[A-Za-z]',html))>380):
        raise VectorBudgetExceeded('请简化笔画飞白、用 ticks 代替重复刻度，或减少重复层数')
    return html,features
