"""The silhouette of a drawing: its thumbnail, whose history it belongs to, and the pen notation of older drafts."""
from __future__ import annotations
import hashlib
import io
import re

from PIL import Image, ImageOps


def theme_key(subject):
    from .subject_references import subject_of
    value=subject_of(subject) or subject
    clean=re.sub(r'[\s_·，。/—-]+','',value.casefold().strip())
    return hashlib.sha256(re.sub(r'(风格|風格|style)$','',clean).encode()).hexdigest()


def history_folder(root,worker=False):
    # Studio stores each job under theme-drafts/<request>/creative.
    session=root.parents[1] if worker else root
    if session.name=='creative' and session.parent.parent.name=='theme-drafts':
        return session.parent.parent
    return session.parent


def classify(rows):
    """One layer is the subject; the others accompany it. Any kinds may meet."""
    explicit=[r for r in rows if r.get('role')=='focus']
    main=explicit[0] if explicit else rows[0]
    for row in rows:
        row['role']='focus' if row is main else 'accent'
    return rows


def _pen(strokes):
    """Tapered pen input for path. The artist places each stroke, including its waist."""
    from .precision_vector import number,fmt
    from math import hypot
    if not isinstance(strokes,list) or not 1<=len(strokes)<=7:
        raise ValueError('主路径需要1–7笔')
    pieces=[]
    for stroke in strokes:
        if not isinstance(stroke,list) or len(stroke) not in (5,6):
            raise ValueError('笔锋为起点、终点、半宽与可选折点比例')
        # Points past the edge end at the edge. A stroke without any length is still no stroke.
        x,y,u,v,w=[number(dict(value=q),'value',0,-4000,4000) for q in stroke[:5]]
        x,u=(max(-520,min(520,q)) for q in (x,u))
        y,v=(max(-228,min(228,q)) for q in (y,v))
        w=max(1,min(56,w))
        t=max(.12,min(.88,number(dict(value=stroke[5]),'value',.35,-4000,4000))) if len(stroke)==6 else .35
        length=hypot(u-x,v-y)
        if length<12:raise ValueError('笔锋过短')
        w=min(w,length*.18)
        cx,cy=x+(u-x)*t,y+(v-y)*t
        a,b=w*(v-y)/length,w*(x-u)/length
        points=((x,y),(cx+a,cy+b),(u,v),(cx-a,cy-b))
        pieces.append('M'+'L'.join(fmt(px)+' '+fmt(py) for px,py in points)+'Z')
    return ''.join(pieces)


def _polar_pen(row):
    """Use local pen angles instead of chaining absolute path endpoints."""
    from math import radians,cos,sin
    lines=row['rays']
    accent=row.get('role')=='accent'
    if not isinstance(lines,list) or not (1 if accent else 2)<=len(lines)<=6:
        raise ValueError('一组极坐标笔锋应为2–6笔')
    # Some authors use conventional mathematical angles (north=90).
    # Require a dominant central upright plus corroborating side strokes.
    def numeric(line):
        return (isinstance(line,list) and 4<=len(line)<=6 and
                all(type(v) in (int,float) and -540<=v<=540 for v in line))
    cartesian=(len(lines)>=3 and all(map(numeric,lines)) and lines[0][:2]==[0,90]
               and all(0<angle<180 and x*(90-angle)>0 and length<lines[0][2]
                       for x,angle,length,*_ in lines[1:]))
    strokes=[]
    for line in lines:
        if not isinstance(line,list) or len(line) not in (4,5,6):
            raise ValueError('极坐标笔法需要 [起点x,倾角,长度,半宽,起点y,腰线位置]')
        if any(type(v) not in (int,float) or not -4000<=v<=4000 for v in line):
            raise ValueError('参数超出画布')
        x,angle,length,width=line[:4]
        x=max(-540,min(540,x))
        length=max(12,min(440,length)) if length>0 else length
        width=max(1,min(60,width)) if width>0 else width
        y=max(-540,min(540,line[4])) if len(line)>=5 else 74
        waist=line[5] if len(line)==6 else .34
        if waist>1:waist/=100
        if not 12<=length<=440 or not 1<=width<=60:
            raise ValueError('笔画长度或半宽无效')
        a=radians(90-angle if cartesian else angle)
        # Both reflective faces must survive the final downsample. Limit
        # the correction to thin prismatic pen strokes; line art stays free.
        if not accent:width=max(width,min(25,length*.094))
        strokes.append([x,y,x+length*sin(a),y-length*cos(a),width,min(.8,max(.15,waist))])
    if accent:
        # Companion marks share the drawing origin. Never fit them as a new hero.
        return strokes
    if len(strokes)>=3 and max(max(abs(s[0]),abs(s[2])) for s in strokes)<20:
        raise ValueError("多笔主轴重合，请分开起点，并给侧笔明确的倾角")
    if row.get('mirror') and len(strokes)>=3:
        # A mirrored drawing specifies one half. Co-located roots and negative
        # angles otherwise produce two superimposed fans at the centre.
        ordered=sorted(strokes,key=lambda p:abs(p[2]))
        edge=0
        for i,stroke in enumerate(ordered):
            x,y,u,v,w,_=stroke
            if x*u<0 and abs(u-x)>100:
                continue  # A deliberately crossing blade.
            gap=0 if i==0 else min(edge+w*1.3+14,195)
            move=max(0,gap-abs(x))
            stroke[0],stroke[2]=abs(x)+move,abs(u)+move
            edge=stroke[0]+w
    # Fit in the safe artboard preserving angles, not the number of pixels.
    bottom=max(max(s[1],s[3]) for s in strokes)
    top=min(min(s[1],s[3]) for s in strokes)
    extent=max(1,max(max(abs(s[0]),abs(s[2])) for s in strokes))
    scale=min(1.35,255/max(1,bottom-top),435/extent)
    # Align the dominant graphic with a line of type, even if the brief
    # describes a tall pen stroke. Preserve the widths of the fine strokes.
    spread=min(1.48,max(1.,203/(extent*scale)))
    return [[x*scale*spread,84-(bottom-y)*scale,u*scale*spread,84-(bottom-v)*scale,
             w*scale*spread**.62,t]
            for x,y,u,v,w,t in strokes]


def _sketch(doc,session,text):
    from .web_theme import theme_archive_html
    session.live_set(theme_archive_html(doc.to_dict(),sample_text=text,duration_seconds=6.,
                                       auto_replay=False),width=960,height=540,timeout=10.)
    return session.live_pause(cue_ms=2700,stage_ms=2700,timeout=5.)


def thumbnail(png):
    with Image.open(io.BytesIO(png)) as im:
        alpha=im.getchannel('A')
        # The mask excludes soft light and shadow. Never select by the quantity of ink.
        mono=alpha.point(lambda a:255 if a>=150 else 0)
        thumb=ImageOps.invert(mono).resize((288,162),Image.Resampling.LANCZOS)
        return thumb
