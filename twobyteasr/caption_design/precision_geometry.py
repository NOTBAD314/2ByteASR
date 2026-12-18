"""Local vector drawing tools, in the caller's coordinate system and palette.

A part has three independent groups plus a normalized contour. Geometry is
generated only from finite numbers and bitmaps. No provider markup enters SVG.
"""
from __future__ import annotations

from hashlib import sha256
from math import cos, pi, sin
import re

from .precision_vector import fmt, number, polar

DEFAULTS = {
    'scroll': (445,112), 'vault': (335,155), 'crystal': (154,154),
    'lattice': (405,128), 'visor': (325,147), 'chronograph': (168,168),
}


def component(row):
    if not isinstance(row,dict):
        return None
    kind=row.get('kind')
    if kind=='filigree' and row.get('precision') is True:
        return 'scroll'
    return kind if isinstance(kind,str) and kind in DEFAULTS else None


def _count(row, default, low, high):
    n=number(row,'n',default,low,high)
    if type(n) is not int:
        raise ValueError('构件细分数必须是整数')
    return n


def _path(d, stroke='none', weight=1, fill='none', alpha=1):
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{fmt(weight)}"'
            + (f' opacity="{fmt(alpha)}"' if alpha!=1 else '') + '/>')


def _disc(r,ink,weight,pattern=''):
    return (f'<circle r="{fmt(r)}" fill="none" stroke="{ink}" stroke-width="{fmt(weight)}"'
            + (f' stroke-dasharray="{pattern}"' if pattern else '') + '/>')


def _star(x,y,r):
    # Four concave, tapered points.
    return (f'M{fmt(x)} {fmt(y-r)}l{fmt(.19*r)} {fmt(.81*r)} {fmt(.59*r)} {fmt(.19*r)}'
            f' {fmt(-.59*r)} {fmt(.19*r)} {fmt(-.19*r)} {fmt(.81*r)}'
            f' {fmt(-.19*r)} {fmt(-.81*r)} {fmt(-.59*r)} {fmt(-.19*r)}'
            f' {fmt(.59*r)} {fmt(-.19*r)}Z')


class _Drawing:
    def __init__(self,row,index,color):
        self.row=row
        self.shell=self.detail=self.light=self.trace=''
        self.defs=[]
        self.instances=0
        self.light_ink,self.metal,self.deep,self.energy,self.accent=(
            color(k) for k in ('light','metal','deep','energy','accent'))
        self.ink=color(row.get('ink','light'))
        if self.ink=='none':
            self.ink=self.light_ink
        self.weight=number(row,'line',1.8,.45,12)
        self.prefix=f'g{index}'

    def repeat(self,markup,transforms):
        # Each instance references a single bounded, local geometry block.
        key=f'{self.prefix}p{len(self.defs)}'
        self.defs.append(f'<g id="{key}">{markup}</g>')
        self.instances+=len(transforms)
        return ''.join(f'<use href="#{key}" transform="{t}"/>' for t in transforms)

    def pair(self,markup):
        return self.repeat(markup,['scale(1)','scale(-1 1)'])

    def paint(self,tag,body):
        # Fragment ids for non-use paints must also be unique when multiple
        # cues are rendered in a single document.
        key=self.prefix+sha256(body.encode()).hexdigest()[:12]
        self.defs.append(f'<{tag} id="{key}" {body}')
        return f'url(#{key})'

    def gradient(self,colors):
        stops=''.join(f'<stop offset="{fmt(offset)}" stop-color="{color}"/>' for offset,color in colors)
        return self.paint('linearGradient',f'x1="0%" x2="23%" y1="0%" y2="100%">{stops}</linearGradient>')

    def build(self):
        name=component(self.row)
        width,r=DEFAULTS[name]
        sx=number(self.row,'width',width,2,570)/width
        sy=number(self.row,'r',r,2,240)/r
        getattr(self,name)()
        groups=''.join(f'<g class="geo-{key}">{getattr(self,key)}</g>' for key in ('shell','detail','light'))
        trace=(f'<path class="geo-trace" pathLength="100" d="{self.trace}" stroke="{self.ink}" '
               f'stroke-width="{fmt(self.weight)}" fill="none" stroke-linecap="round"/>')
        return (f'<g transform="scale({fmt(sx)} {fmt(sy)})" stroke-linejoin="round">{groups}{trace}</g>',
                self.defs,self.instances)

    def scroll(self):
        """Two linked volutes and their tapering leaves, with a negative centre."""
        # Curves share tangents at the two crossings. A narrow ribbon keeps
        # its own silhouette where the hairline recedes on a light ground.
        self.shell=self.pair(_path(
            'M22 28C125 -66 151 104 262 0S402 -37 440 -84'
            'C381 -4 345 -70 267 12S128 -38 22 28Z'
            'M178 27C246 26 252 -95 323 -96C291 -85 265 -19 258 -8Q231 39 178 27Z',
            self.deep,2,self.metal))
        self.detail=self.pair(_path(
            'M32 16C154 -60 140 110 270 -10S395 -11 432 -72'
            'M124 10C186 -77 261 -61 235 -17C222 5 193 -7 203 -22Q210 -31 217 -25'
            'M290 -26C383 -80 414 57 330 53C286 51 300 -8 331 6C352 15 333 40 324 23'
            'M266 10C204 135 105 108 121 54C129 27 166 42 151 59'
            'M60 -2C65 -66 115 -86 137 -55Q150 -30 126 -23',
            self.accent,2.2))
        self.light=self.pair(_path(
            'M155 7Q191 -49 228 -38Q178 -58 155 7M280 6Q305 72 370 73Q313 96 280 6'
            'M43 20Q105 10 115 57Q92 30 43 20M365 -32Q397 -61 410 -48Q390 -46 365 -32'
            +_star(117,-60,12)+_star(281,56,9)+_star(391,22,6),
            fill=self.light_ink))
        curl=number(self.row,'curl',1,.4,1.2)
        self.detail=f'<g transform="scale(1 {fmt(curl)})">{self.detail}</g>'
        self.detail+=self.pair(_path(
            'M63 -6Q95 -25 140 24C196 85 244 66 266 18'
            'M172 19Q236 -24 270 -55M261 -5Q345 -103 384 -59'
            'M263 2C348 -58 361 31 327 19',self.ink,1.15))
        self.trace=('M-436 -78C-390 -21 -339 -105 -248 13S-95 -51 -14 27Q0 39 14 27'
                    'C95 -51 157 131 248 13S390 -21 436 -78')

    def vault(self):
        """Fan of nested lancets with pierced spandrels and a shared spring line."""
        n=_count(self.row,7,3,9)
        transforms=[]
        span=600/n
        falloff=number(self.row,'falloff',.76,.0,1.25)
        for j in range(n):
            pos=j-(n-1)/2
            rise=1-abs(pos)*falloff/(n-1)
            transforms.append(f'translate({fmt(pos*span)} 91) scale({fmt(span/86)} {fmt(rise)})')
        self.shell=self.repeat(_path(
            'M-40 0V-111Q-41 -178 0 -239Q41 -178 40 -111V0L29 -38V-108'
            'Q31 -166 0 -214Q-31 -166 -29 -108V-38Z',
            self.deep,2,self.metal),transforms)
        self.detail=self.repeat(_path(
            'M-25 -4V-93Q-25 -148 0 -188Q25 -148 25 -93V-4'
            'M0 -172Q-32 -121 0 -98Q32 -121 0 -172Z'
            'M-25 -47Q-5 -63 0 -102Q5 -63 25 -47M0 -98V-16'
            'M0 -106Q-34 -81 -9 -71Q15 -79 0 -106Q34 -81 9 -71Q-15 -79 0 -106'
            'M-16 -21Q-12 -52 0 -69Q12 -52 16 -21',
            self.accent,1.6),transforms)
        self.light=self.repeat(_path(
            'M-38 -12V-119Q-36 -180 0 -235Q-30 -174 -32 -115Z'
            'M7 -210Q48 -147 33 -55Q37 -145 7 -210'
            +_star(0,-131,10)+_star(0,-6,9),fill=self.light_ink),transforms)
        self.trace='M-329 34Q-214 132 -48 111L0 150L48 111Q214 132 329 34M-310 60Q0 208 310 60'

    def crystal(self):
        """Alternating grooved growth axes with secondary needles and cut star."""
        n=_count(self.row,6,4,10)
        arms=[f'rotate({fmt(360*i/n)})' for i in range(n)]
        self.shell=self.repeat(_path(
            'M0 -154L8 -123L5 -107L26 -128L23 -114L5 -91V-76L38 -107L34 -89'
            'L7 -57L8 -22L0 -7L-8 -22L-7 -57L-34 -89L-38 -107L-5 -76'
            'V-91L-23 -114L-26 -128L-5 -107L-8 -123Z',self.deep,1.5,self.metal),arms)
        self.detail=self.repeat(_path(
            'M0 -147L0 -17L6 -44L4 -109Z'
            'M-4 -74L-37 -105L-22 -80ZM6 -57L34 -89L38 -106Z'
            'M0 -64L-22 -51L0 -38L22 -51Z',self.energy,1,self.energy,.76),arms)
        self.light=self.repeat(_path(
            'M0 -153L-7 -123L0 -85ZM-33 -92L-20 -87L-20 -99M-17 -73V-89'
            'M13 -117L12 -103L27 -113M-44 -71L-20 -64L-8 -49M0 -55V-14',
            self.light_ink,1.7),arms)
        tines=number(self.row,'tines',3,1,4)
        if type(tines) is not int:
            raise ValueError('晶枝分叉数须为整数')
        # Each fork carries its own smaller twig and a terminal diamond.
        twigs=[]
        for j in range(tines):
            for sign in (-1,1):
                x,y=sign*(15+3*j),-43-18*j
                twigs.append(f'M0 {y+16}L{x} {y}l{sign*6} -13m{-sign*6} 13l{sign*13} -5'
                             f'M{sign*2*x} {y-8}l3 -5 -3 -5 -3 5Z')
        self.light+=self.repeat(_path(''.join(twigs),self.light_ink,1.35,self.accent),arms)
        self.trace='M'+'L'.join(polar(76 if i%2==0 else 27,180*i/n+180/n) for i in range(2*n))+'Z'
        self.trace+='M'+'L'.join(polar(40 if i%2==0 else 13,180*i/n) for i in range(2*n))+'Z'

    def lattice(self):
        """Counterwoven orbits with independently addressable diamond highlights."""
        n=_count(self.row,14,6,24)
        self.shell=_path('M-398 0Q-12 -238 398 0Q12 238 -398 0Z',self.metal,2.4)
        self.detail=_path('M-380 16Q-68 -234 388 -21Q68 234 -380 16Z'
                          'M-388 -21Q68 -234 380 16Q-68 234 -388 -21Z',self.energy,1.3)
        diamonds=[]
        orbit=[]
        for j in range(n):
            t=2*pi*j/n
            x,y=383*cos(t),116*sin(t)
            orbit.append(f'{round(x)} {round(y)}')
            diamonds.append(_star(round(x),round(y),12 if j%3==0 else 6))
        self.light=_path(''.join(diamonds),self.accent,.8,self.light_ink)
        self.trace='M'+'L'.join(orbit)+'Z'
        self.detail+=_path('M-362 0L-282 -46L-198 -56L-103 -95L0 -84L103 -95L198 -56L282 -46L362 0'
                           'L282 46L198 56L103 95L0 84L-103 95L-198 56L-282 46Z',
                           self.accent,1.4,alpha=.8)
        self.detail+=(f'<ellipse rx="323" ry="95" stroke="{self.light_ink}" '
                      'stroke-width="3" stroke-linecap="round" stroke-dasharray=".1 17" fill="none"/>')

    def chronograph(self):
        """An open sector with a broken index. The unused arc stays transparent."""
        n=_count(self.row,48,12,96)
        sweep=number(self.row,'sweep',150,40,300)
        def arc(radius,a=-.5,b=.5):
            return (f'M{polar(radius,a*sweep)} A{radius} {radius} 0 '
                    f'{int((b-a)*sweep>180)} 1 {polar(radius,b*sweep)}')
        self.shell=(_path(arc(159),self.deep,14)+_path(arc(166),self.metal,2)
                    +_path(arc(153,-.48,.37),self.energy,2))
        # Trim graduations to the sector, including its two end stops.
        fine,bold=[],[]
        for i in range(n+1):
            a=(i/n-.5)*sweep
            major=i%max(2,round(n/8))==0 or i==n
            (bold if major else fine).append(f'M{polar(149,a)}L{polar(128 if major else 141,a)}')
        self.detail=_path(''.join(fine),self.metal,1.7)+_path(''.join(bold),self.light_ink,3)
        self.light=(_path(arc(159,-.5,-.34)+arc(159,-.32,-.29)+arc(159,.25,.5),self.energy,6)
                    +_path(arc(122,-.27,.1),self.accent,3))
        self.trace=arc(115,-.44,-.18)+arc(115,-.16,.43)

    def visor(self):
        """Two sloping display rails cut from a single angular housing.

        Each panel has its own local basis. Raster cells follow the same
        shear as the aperture without mirroring the displayed glyphs.
        """
        from math import radians,tan
        row=self.row
        pitch=number(row,'pitch',10,6,26)
        gap=number(row,'gap',12,5,38)
        mesh=number(row,'mesh',.48,0,1)
        cut=number(row,'cut',.75,0,1)
        rake=tan(radians(number(row,'rake',25,0,38)))
        asym=number(row,'asym',0,-.3,.3)
        brow=number(row,'brow',0,0,1)
        if brow:brow*=1.18
        antenna=number(row,'antenna',0,0,1)
        taper=number(row,'taper',.8,.25,1.35)
        reach=number(row,'reach',1,.65,1.3)
        offset=number(row,'offset',0,-60,60)
        notch=number(row,'notch',.6,0,1)
        splay=number(row,'splay',48,28,68)
        black=self.deep
        def point(side,u,v):
            # The central rail stays pinned even when the two wings differ.
            fraction=(u-12)/313
            x=gap+(325-gap)*fraction*reach*(1+side*asym*.53)
            edge=max(0,(u-152)/173)
            # Let the lower cut travel shallower than the upper one. Two
            # equally steep diagonals read as wings at small display sizes.
            y=(147-u)*rake*(.69 if v>0 else 1)+5+v*(1+(taper-1)*edge)
            y+=side*(asym*(u-12)*.32+offset*min(1,fraction*2))
            return x*side,y
        def panel(*vertices,closed=True):
            return ''.join('M'+'L'.join(f'{round(x)} {round(y)}' for x,y in
                           (point(sign,*p) for p in vertices))+('Z' if closed else '')
                           for sign in (-1,1))

        # Index notches break up the outer edge. Inset matte bevels separate
        # the lit pixels from the narrow enamel rim, even over bright video.
        browline=((12,-54),(45,-84),(179,-84),(196,-84+notch*29),(215,-84+notch*29),
                  (226,-84),(247,-71),(325,-83))
        hull=panel(*browline,
                   (302,-11),(302-cut*24,-6),(293,9),(270,56),(214,79),
                   (104,70),(79,56),(34,56),(25,31))
        glass=panel((34,-45),(59,-63),(219,-63),(242,-52),(299,-63),
                    (275,-21),(277-cut*22,-9),(268,19),(234,54),(183,60),
                    (99,60),(76,46),(49,46))
        led=panel((51,-37),(72,-51),(222,-51),(235,-40),(275,-48),
                  (250,13),(226,39),(186,47),(101,47),(87,36),(62,36))
        border=panel(*browline,closed=False)
        chin=panel((38,55),(79,55),(105,69),(213,78),(269,55),closed=False)
        self.shell=(_path(hull,black,10,black)
                    +_path(glass,self.metal,2.5,black)
                    +_path(border,self.energy,8.5)+_path(chin,self.energy,5.6)
                    +_path(panel((265,35),(280,12),(287,11),(276,35),(245,68)),fill=self.energy))
        # Colour is carried by the inscription, with the dark panel and
        # recessed pixels still visible through the negative spaces.
        lens=self.gradient([(0,self.deep),(.39,self.accent),(1,self.deep)])
        self.shell+=_path(led,fill=lens,alpha=.36)
        cell=fmt(pitch)
        grid=self.paint('pattern',f'width="{cell}" height="{fmt(pitch)}" patternUnits="userSpaceOnUse" '
                        f'viewBox="0 0 10 10">'
                        +_path('M1 1H9V8H1Z',fill=self.accent,alpha=.43)+'</pattern>')
        self.detail=(_path(led,fill=grid,alpha=mesh)
                     +_path(panel((75,-72),(173,-72),(193,-64),(78,-67)),fill=self.metal)
                     +_path(panel((191,68),(220,65),(245,53),(224,69)),fill=self.ink))
        self.light=_path(panel((25,-54),(52,-79),(170,-79),closed=False),self.light_ink,2)
        self.trace=border+chin
        if 'bits' in row:
            clip=self.paint('clipPath',f'><path d="{glass}"/></clipPath>')
            glyphs,stroke=_inscription(row['bits'],point)
            key=self.prefix+'type'
            self.defs.append(f'<path id="{key}" d="{glyphs}" fill="none"/>')
            self.instances+=2
            self.shell+=(f'<g class="geo-inscription" clip-path="{clip}">'
                         f'<use href="#{key}" stroke="{black}" stroke-width="{fmt(stroke*1.25)}"/>'
                         f'<use href="#{key}" stroke="{self.accent}" stroke-width="{fmt(stroke)}"/></g>')

        # Two matte breaks in the pixel rail establish a sharp cut at
        # thumbnail scale. End the cuts inside the glass, clear of the rim.
        self.shell+=(_path(panel((100,-54),(117,-54),(146,56),(129,56)),fill=black)
                     +_path(panel((190,52),(199,19),(264,-8),(260,8),(215,30),(208,49)),fill=black)
                     +_path(panel((64,-42),(159,-42),(138,-34),(69,-34)),fill=self.light_ink,alpha=.44))
        if antenna or brow:
            # The radial pivot occupies only a small part of the upper edge.
            self.shell+=_path('M-88 -37L-42 -84H42L88 -37L31 6L0 81L-31 6Z',black,9,black)
            self.detail+=_path('M-47 -27L-20 -5L0 58L20 -5L47 -27M0 1V30',self.metal,3)
        if antenna:
            # Set the actual rise independently of the lens. A fractional
            # spine still reaches above a steep panel instead of lying on it.
            sx=number(row,'width',325,2,570)/325
            sy=number(row,'r',147,2,240)/147
            rise=min(229/sy-48,165+111*antenna)
            tip=rise*min(tan(radians(13+.48*splay)),1/(rake+1.03))*sy/sx
            tip=min(tip,245,244/sx)
            length=(rise**2+tip**2)**.5
            def facet(*coords):
                return 'M'+'L'.join(
                    f'{fmt(tip*t+v*rise/length)} {fmt(-48-rise*t+v*tip/length)}'
                    for t,v in coords)+'Z'
            # These facets share one axis and run into the bearing. The
            # outside keyline is behind the fluorescent face, never over it.
            spine=(_path(facet((.035,-8),(.18,-24),(1,0),(.32,23),(.16,26),(.04,12)),black,8,black)
                   +_path(facet((.065,-7),(.18,-22),(1,0),(.23,17),(.08,8)),fill=self.energy)
                   +_path(facet((.13,-5),(.96,0),(.28,5),(.21,1)),fill=black)
                   +_path(facet((.21,-19),(.98,0),(.24,-8)),fill=self.light_ink)
                   +_path(facet((.15,17),(.3,18),(.78,5),(.29,25)),fill=self.metal))
            self.shell+='<g class="geo-spine">'+self.pair(spine)+'</g>'
        if brow:
            hand=number(row,'hand',32,-180,180)
            dial=(f'<circle r="45" fill="{black}" stroke="{black}" stroke-width="8"/>'
                  +_disc(40,self.energy,8,'184 6 47 14')
                  +_disc(29,self.metal,5,'1.55 6.04')
                  +f'<g transform="rotate({fmt(hand)})">'
                  +'<g class="geo-needle">'+_path('M0 -35L5 6L-5 6Z',fill=self.light_ink)+'</g></g>'
                  +_path('M0 3L-18 -16',self.energy,5)+_disc(4,self.accent,4))
            # A circular bearing remains circular when the face is scaled
            # anisotropically. Preserve the pivot and optical radius.
            sx=number(row,'width',325,2,570)/325
            sy=number(row,'r',147,2,240)/147
            scale=(sx*sy)**.5*brow
            self.shell+=f'<g class="geo-brow" transform="translate(0 -48) scale({fmt(scale/sx)} {fmt(scale/sy)})">{dial}</g>'


def _inscription(bits,point):
    if (not isinstance(bits,list) or not 1<=len(bits)<=12 or
            any(not isinstance(s,str) or not re.fullmatch('[01]{2,32}',s) or len(s)!=len(bits[0]) for s in bits)
            or not any('1' in s for s in bits)):
        raise ValueError('复眼字形需要 2–32 列、1–12 行的非空 01 点阵')
    split=len(bits[0])//2
    # Both eye fields are read left to right, with an asymmetric centre cut.
    dx=min(172/(len(bits[0])-split),28)
    dy=min(84/len(bits),22)
    stroke=dx*.78
    marks=[]
    for side,left,right in ((-1,0,split),(1,split,len(bits[0]))):
        for y,line in enumerate(bits):
            for x in range(left,right):
                if line[x]!='1':
                    continue
                u=147+side*(x-(left+right-1)/2)*dx
                v=(y-(len(bits)-1)/2)*dy-3
                cx,cy=point(side,u,v)
                marks.append(f'M{round(cx)} {round(cy-dy*.39)}v{fmt(dy*.78)}')
    return ''.join(marks),stroke


def build_component(row,index,color):
    """Return the four rendered targets, reusable definitions, and use count."""
    return _Drawing(row,index,color).build()
