"""Choose a single readable silhouette before spending on lighting and motion.

The art client supplies contours. The host validates each option, draws the
actual material at thumbnail size, and checks its geometry without colour.
"""
from __future__ import annotations
import hashlib
import io
import json
import re

from PIL import Image, ImageOps

from .visual_vocabulary import language

BLOCKS={'digital':{'scroll','vault','filigree','crystal','branch'},
        'ornamental':{'chronograph','ticks','visor','compound','gem','vault','scroll','crystal','lattice','blade','fin'}}
HEAVY={'scroll','vault','crystal','lattice','visor','chronograph','compound','frame','matrix'}


def display_evidence(context):
    """The brief supplies the motif. A genre alone does not prescribe anatomy."""
    subject=context.get('subject','')
    if re.search(r'(?:不要|去掉|无|禁止|不画|避免|no )[^，。；、]{0,8}(?:复眼|複眼|护目|visor|眼部)',subject,re.I):
        return False
    brief=context.get('visual_brief') or {}
    seen=' '.join([subject,*(brief.get('reference',{}).get('must_keep',[])),
                  *(s.get('excerpt','') for s in brief.get('sources',[]) if isinstance(s,dict))])
    return bool(re.search(r'复眼|複眼|护目|visor|compound eyes?',seen,re.I))


def mode_for(context):
    return language(context)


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


def guard_kind(kind,mode):
    if kind in BLOCKS.get(mode,set()):
        raise ValueError(f'clashing: {kind} 不适用于当前流派，换用本题材的主轮廓')


def classify(rows,mode):
    if not isinstance(rows,list) or not 1<=len(rows)<=4:
        raise ValueError('tangle: 只允许一个主形与最多三个辅助层')
    for row in rows:guard_kind(row['kind'],mode)
    explicit=[r for r in rows if r.get('role')=='focus']
    if len(explicit)>1:raise ValueError('tangle: 多个主形争夺焦点')
    main=explicit[0] if explicit else next((r for r in rows if r['kind']=='visor'),rows[0])
    for row in rows:
        row['role']='focus' if row is main else 'accent'
    dense=[r for r in rows if r['kind'] in HEAVY]
    if len(dense)>1 and not (len(dense)==2 and main['kind']=='visor'
                and {r['kind'] for r in dense}=={'visor','chronograph'}
                and all(r.get('sweep',150)<=150 for r in dense)):
        raise ValueError('tangle: 高密度主结构不可相互覆盖')
    if main['kind'] in ('arc','ticks') or main.get('opacity',1)<.5:
        raise ValueError('illegible: 主轮廓不可只剩装饰线')
    return rows


def finish_style(style,rows,mode):
    style=dict(style,focus=True)
    if mode=='ornamental':
        style.update(effects=[fx for fx in style['effects'] if fx in ('sheen','echo')],
                     tilt=max(-5,min(5,style['tilt'])) if 'tilt' in style else 0)
        if style.get('face')=='serif':
            # Keep pale specular accents in the title, and let the selected
            # energy colour act as translucent glass rather than a black stop.
            style['spacing']=max(9,style['spacing'])
    elif mode=='digital':
        style['effects']=[fx for fx in style['effects'] if fx not in ('core','ray','sparks','aura')]
        if style.get('face') in ('serif','narrow','sans'):
            style['face']='slant'
        if any(r['kind']=='visor' for r in rows):
            # The emissive edge and the contrasting LCD have separate roles.
            def rgb(s):return tuple(bytes.fromhex(s.lstrip('#')))
            front=rgb(style['energy'])
            lcd=rgb(style['accent'])
            if front[2]>front[0] and front[2]>=front[1] and lcd[1]>lcd[2]:
                style['energy'],style['accent']=style['accent'],style['energy']
            # Separate the dark housing and luminous display even on light footage.
            # Keep the LCD chromatic after a white specular pass. Increasing
            # brightness on pale colours alone turns every diode grey.
            from colorsys import rgb_to_hsv, hsv_to_rgb
            h,s,v=rgb_to_hsv(*(c/255 for c in rgb(style['accent'])))
            if s>.12:
                style['accent']='#'+bytes(round(c*255) for c in hsv_to_rgb(h,max(.88,s),max(.94,v))).hex().upper()
            style['finish']='metal'
            style['edge']=max(4,style['edge'])
            style['spacing']=min(10,max(6,style['spacing']))
    return style


def instructions(mode):
    if mode=='digital':
        return """服从题材的主体，不能用多套仪器叠在一起。若为特摄复眼，三案每案只能有一个主形，必须是 kind=visor，参数平铺且三案要变化明显。保持眼睛总体接近水平，用 rake 让两侧上挑，用 offset、splay 调姿势。额头小圈已有指针，不画完整大表盘。
visor 参数均为数值：width 半宽180–235，r 半高85–138，rake 上挑15–38度，cut 棱角切口.45–1，asym 不等长 -.3到.3，offset 左右落差 -45至45，taper 端部收窄 .25–1.35，reach 外展 .65–1.3，notch 断口0–1，splay 张角28–68度，brow 额轮.7–1，hand 指针 -180至180，antenna 天线强度.8–1，gap 中缝6–24，pitch 栅格8–18。
三案必须有不同的外展比例、俯仰和截角，不能只挪位置。点阵由引擎排布。禁止装饰植物、冰晶、盾牌、闭合圆形大底。"""
    if mode=='ornamental':
        return """以一块利落的切形为焦点，三种主形必须使用完全不同的负形切口和重心。从清楚的纤长尖角、棱面与通透缺口推导，整体辨识像高贵的仪式标志，拒绝随手大色块和歪斜石头。少量主笔等比高低错落，从远处仍能辨识出冠饰或悬空晶芒的外形。三案要有一案为 mirror=true 的完整轴向剪影，至少一案以负形切入。最多两个克制的细星或轨迹呼应。不要照搬衣料、发丝或人体。禁止画一排单元和叠加徽章。
优先自画不自交的尖角多边形。无需对称时直接给完整闭合轮廓；需要中轴时只画从中线向右、再回中线的半片，mirror=true。用细长悬挑尖端、形体内的楔形切口创造独特留白，留白至少比实心面更醒目。避免三案都是同一个锯齿皇冠。"""
    return '可自绘 path 或单独使用一个参数化主形，只加入与主题直接有关的细节。'


SKETCH="""为三个方向各输出一份完整矢量剪影，按优先级排列。仅输出一个对象 {"studies":[{"name":"短名","layers":[...]},{"name":"短名","layers":[...]},{"name":"短名","layers":[...]}]}。
每层必须明确 kind 字符串，所有参数平铺，严禁嵌套同名对象。路径严格用 {"role":"focus","kind":"path","d":"M...L...Z"}，别用 path 代替 d。每案一个 role=focus，其余 role=accent，最多三个图层。x向右、y向下，图心(0,0)，使用设计坐标。主形与正文相扣，给字顶留白。
主形 path 用 d 写 M L Z 的闭合折角轮廓，主形高度190–290，总宽340–670，y 在 -195至105。不要回传图片、SVG标签或长篇解释。可以加 mirror 布尔值、angle 旋转角度、line 数值线宽1–4、opacity 0–1。ink 和 fill 只选 light/metal/energy/deep/accent/none。小星芒用 ray 或 prism，r 为尖端半径，inner 为根部半径，width 为半宽；arc 半径r，sweep扫角小于110，短弧至多一个。避免自行写复杂圆曲线。"""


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
        x,y,u,v,w=[number(dict(value=q),'value',0,-520,520) for q in stroke[:5]]
        t=number(dict(value=stroke[5]),'value',.35,.12,.88) if len(stroke)==6 else .35
        length=hypot(u-x,v-y)
        if length<12 or max(abs(y),abs(v))>228 or not 1<=w<=56:raise ValueError('笔锋越界或过短')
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
        if any(type(v) not in (int,float) or not -540<=v<=540 for v in line):
            raise ValueError('参数超出画布')
        x,angle,length,width=line[:4]
        y=line[4] if len(line)>=5 else 74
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


def _normalize(layers,mode,text):
    from .atelier_direction import resolve_layers,inscription
    if not isinstance(layers,list) or not all(isinstance(r,dict) for r in layers):
        raise ValueError('缺少剪影图层')
    layers=[dict(r) for r in layers]
    for row in layers:
        # Accept transport shorthands before the same path and numeric validators.
        for name in ('visor','prism','arc','ray','path'):
            nested=row.get(name)
            if isinstance(nested,dict):
                row.update({k:v for k,v in nested.items() if k not in row})
                row.setdefault('kind',name)
        if 'rays' in row:
            row['strokes']=_polar_pen(row)
            row['gradient']=['light','metal','energy','light']
            row['gradientAlpha']=[1,.88,.62,.94]
            row['gradientAngle']=72
            row['bevel']=.97
            row['ink']='light'
            row['line']=1.15
        if 'strokes' in row:
            row.update(kind='path',d=_pen(row.pop('strokes')))
        if isinstance(row.get('path'),str):row.setdefault('d',row['path'])
        if 'd' in row and row.get('kind') not in ('visor','arc','ray','prism'):
            row['kind']='path'
        k=row.get('kind')
        if k=='visor':
            if not row.get('bits'):row['bits']=inscription(text)
            if row.get('ink') in ('none','deep','accent'):row['ink']='light'
        if k=='path':
            is_main=row.get('role')=='focus' or (row is layers[0] and not any(r.get('role')=='focus' for r in layers))
            row.setdefault('line',2.2 if is_main else 1.3)
            row.setdefault('ink','light' if is_main else 'accent')
            if is_main and str(row.get('d','')).strip().lower().endswith('z'):
                row.setdefault('gradient',['light','metal','energy','light'])
                row.setdefault('gradientAngle',-52)
                row.setdefault('gradientAlpha',[1,.84,.45,.9])
                row.setdefault('bevel',.82)
        if k=='visor':
            from .precision_vector import number
            row['angle']=max(-7,min(7,number(row,'angle',0,-360,360)))
            # Tension comes from the sloped panel itself. Keep both lenses
            # on the same hinge even when perspective offsets are requested.
            row['offset']=max(-23,min(23,number(row,'offset',0,-60,60)))
            row['asym']=max(-.23,min(.23,number(row,'asym',0,-.3,.3)))
            row['rake']=max(24,number(row,'rake',28,0,38))
            row['r']=max(96,number(row,'r',110,2,240))
            row.setdefault('mesh',.48)
            row.setdefault('antenna',.95)
            # Leave a small optical margin for italic overhang on both
            # sides of the measured split. Constrain projection, not area.
            w=number(row,'width',210,2,570)
            offset=abs(number(row,'asym',0,-.3,.3))
            outer=249/(1+.53*offset)
            row['reach']=min(1.3,max(.65,outer/max(170,min(235,w))),max(1.05,number(row,'reach',1,.5,1.5)))
            row['gap']=min(19,number(row,'gap',11,0,55))
            row.setdefault('brow',1)
            row.setdefault('ink','light')
            if not row.get('bits'):row['bits']=inscription(text)
    if mode=='digital' and any(row.get('kind')=='visor' for row in layers):
        # A detached little wire box competes with the display and looks like
        # an editing handle. Keep directional accents, not unrelated outlines.
        def extra_box(row):
            d=str(row.get('d','')).strip()
            return (row.get('role')!='focus' and row.get('kind')=='path'
                    and row.get('fill','none')=='none' and d.lower().endswith('z')
                    and not re.search('[AaQqCc]',d) and len(re.findall('[LlHhVv]',d))<=4)
        layers=[r for r in layers if not extra_box(r)]
    rows=resolve_layers(layers,mode)
    if mode=='ornamental':
        # Keep a single open guide curve optically registered with the base
        # of a mirrored cut after aspect fitting. Retain its authored curvature.
        main=next(r for r in rows if r['role']=='focus')
        if main.get('mirror') and main['kind']=='path':
            from .precision_language import _bounds
            from .precision_vector import fmt
            l,_,right,bottom=_bounds(main)
            half=max(abs(l),abs(right))
            for row in rows:
                if row['role']=='focus' or row['kind']!='path':continue
                d=row['d']
                if not re.fullmatch(r'M[0-9., \\-]+Q[0-9., \\-]+',d):continue
                vals=[float(n) for n in re.findall(r'-?[0-9]+(?:\.[0-9]+)?',d)]
                if len(vals)!=6:continue
                start,y,cx,cy,end,z=vals
                if start*end>=0 and not row.get('mirror') and abs(end-start)<half:
                    # A lone short line across the bevel is a scoring mark,
                    # not a guide arc. Preserve the direction as a paired rim.
                    row.update(d=f'M{fmt(half*.45)} {fmt(bottom-1)}Q{fmt(half*.98)} {fmt(bottom-6)} {fmt(half*1.33)} {fmt(bottom-32)}',mirror=True)
                    continue
                if not (start<0<end and abs(y-z)<12 and cy>y):continue
                span=max(abs(start),end)
                if not span or half<60:continue
                factor=min(1.84,max(.86,half*1.32/span))
                sag=min(half*.43,max(half*.14,cy-y))
                y=bottom-sag*.68
                row.update(d=f'M{fmt(start*factor)} {fmt(y)}Q{fmt(cx*factor)} {fmt(y+sag)} {fmt(end*factor)} {fmt(y)}',
                           line=max(1.65,row.get('line',1.65)))
    return rows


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


def _choice(rows,check,mode):
    main=next(r for r in rows if r['role']=='focus')
    info=check['metrics']
    # Prefer a strong focal silhouette with spare space; high ink density never earns points.
    penalty=max(0,info.get('solid',0)-.63)*25+info.get('nearest',0)*8
    penalty+=max(0,len(rows)-2)*.6
    if mode=='digital' and main['kind']=='visor':
        penalty+=max(0,abs(main.get('offset',0))-14)*.076
        penalty-=min(.55,abs(main.get('asym',0))*4)+main.get('cut',.7)
    if mode=='ornamental':
        # Prefer an articulated vertical gesture over broad unbroken wedges
        # or a loose string of small dashes. No fixed percentage of ink.
        aspect=info.get('aspect',1.)
        penalty+=max(0,info.get('imbalance',0)-.12)*13
        penalty+=max(0,aspect-2.8)*2+max(0,1.2-aspect)*2
        penalty+=max(0,info.get('solid',0)-.42)*15
        if main.get('mirror') and info.get('center',0)>.1:penalty-=2
        if info.get('center',0)<.16:penalty+=5
        if info.get('solid',0)<.12:penalty+=4
    return round(penalty,3)


def choose_geometry(job,idea,mode,saved=None):
    from ..rendering.renderer_service import LiveRendererSession,GLOBAL_RENDERER_SERVICE
    from .atelier_direction import palette,build_score
    from .precision_score import compile_scene
    from .silhouette_check import inspect_frame
    from .motion_artwork import compact
    from .art_medium import TOOLS, drawing, design_prompt, materials, timing
    printed=mode in TOOLS
    if saved is not None and 'layers' in saved:
        if printed:return [drawing(saved['layers'][0],mode)]
        return _normalize(saved['layers'],mode,job.context['text'])
    def assess(batch):
        studies=batch.get('studies',batch.get('options'))
        if not isinstance(studies,list) or len(studies)!=3:raise ValueError('请返回三种不同的剪影')
        root=job.folder/'silhouettes'
        root.mkdir(parents=True,exist_ok=True)
        attempts=[]
        answers=[]
        peers=list(getattr(job,'peers',[]))
        session=LiveRendererSession(GLOBAL_RENDERER_SERVICE)
        try:
            for index,study in enumerate(studies):
                job.budget.check(job.cancel)
                label=str(index+1)
                result=dict(index=index+1,valid=False)
                attempts.append(result)
                job.progress('geometry',dict(preview=dict(job.preview),public_summary=f'检查剪影 {label}/3'))
                try:
                    if not isinstance(study,dict):raise ValueError('剪影需要对象')
                    if printed:
                        rows=[drawing((study.get('layers') or [study])[0],mode)]
                    else:
                        rows=_normalize(study['layers'],mode,job.context['text'])
                    main=next(r for r in rows if r['role']=='focus')
                    if mode=='digital' and display_evidence(job.context) and main['kind']!='visor':
                        raise ValueError('题意要求复眼，主体必须保留可辨认的眼部形态')
                    if printed:
                        style=materials({},mode,job.context['text'],0,main)
                        style['study']=True
                        doc=compile_scene(idea,rows,style,timing({},main))
                    else:
                        style=finish_style(palette(dict(face='slant' if mode=='digital' else 'serif'),mode,job.context['text']),rows,mode)
                        doc=compile_scene(idea,rows,style,build_score(rows,{}))
                    png=_sketch(doc,session,job.context['text'])
                    (root/(label+'.png')).write_bytes(png)
                    thumbnail(png).save(root/(label+'-mask.png'))
                    check=inspect_frame(png,rows,style['layout'],mode,peers=() if printed else peers)
                    result.update(name=str(study.get('name',''))[:64],check=check,layers=rows)
                    if check['flags']:continue
                    # Compare all eligible peers together, independent of request order.
                    priority=_choice(rows,check,mode)
                    if printed:
                        # Respect the semantic preference order, keep prior
                        # silhouettes penalised and reject duplicate groups.
                        priority+=index*1.5
                        if main['support']!='none':
                            priority-=.58
                    result.update(valid=True,priority=priority)
                    answers.append((priority,index,rows))
                except (KeyError,TypeError,ValueError) as exc:
                    result['error']=str(exc)[:260]
        finally:session.close()
        from .silhouette_check import _similarity
        viable=[]
        for priority,index,rows in sorted(answers,key=lambda a:a[:2]):
            item=attempts[index]
            others=[attempts[j]['check']['fingerprint'] for _,j,_ in answers if j!=index]
            similarity=max((_similarity(item['check']['fingerprint'],p) for p in others),default=0.)
            item['peer_similarity']=round(similarity,4)
            # Do not throw out an entire duplicate group. Keep its best
            # original, compare finished frames to history before delivery.
            if similarity>=.88 and (not printed or any(
                    (q,j)<(priority,index) and _similarity(item['check']['fingerprint'],
                    attempts[j]['check']['fingerprint'])>=.88 for q,j,_ in viable)):
                item['valid']=False
                item['check']['flags'].append('duplicate')
                item['check']['issues'].append('同批构图重复，改变留白和主轴')
            else:viable.append((priority,index,rows))
        answers=viable
        if printed:
            job.print_choices=answers
        selected=min(answers)[1]+1 if answers else None
        (root/'checks.json').write_text(compact(dict(selected=selected,attempts=attempts)),'utf8')
        if not answers:
            raise ValueError('所有剪影未通过：'+' / '.join(item.get('error') or ','.join(item['check']['issues']) for item in attempts))
        job.context['selected_study']=dict(index=selected,name=attempts[selected-1]['name'])
        return min(answers)[2]
    if saved is not None:return assess(saved)
    contract=design_prompt(mode) if printed else sketch_prompt(mode,job.context)
    if printed and job.context.get('avoid_compositions'):
        contract+='\n前次所有完整画面已被拦截。avoid_compositions 列出旧稿。重构主物件与配件的相对比例和位置，不能只改时间或色板。'
        return job.ask('repair',contract,assess)
    return job.ask('geometry',contract,assess)


def sketch_prompt(mode,context):
    """Use a specialised pen only when the subject supplies evidence for it."""
    if mode=='digital' and display_evidence(context):
        contract=instructions(mode)+'''\n仅返回 JSON 对象 {"studies":[{"name":"方向名","layers":[{"kind":"visor","role":"focus","r":半高,"width":半宽,"splay":角度,"offset":落差,"cut":切口比例,"rake":上挑,"taper":尖端比例,"reach":长度比例,"asym":不等长,"notch":凹口,"brow":1,"antenna":1,"hand":指针角度}]}]}。studies 必须恰好有三个方向，每个都只能用一个 visor，所有参数均为数值，不得写任何 path 或附加图形。三案的长宽、尖端、天线方向与两侧高低必须拉开明显差异。第一个重心偏高，第二个横向切割，第三个偏轴方向。整体字面保持水平。字形点阵由宿主处理。'''
        return contract
    if mode=='digital':
        return SKETCH+'\n以题材证据确定技术结构，改变负形、切角和重心，不默认添加眼睛、天线、表盘。'
    subject=re.sub(r'(?:不要|禁止|避免|去掉|不用|不含|无|without |no )[^，。；、\n]{1,32}','',context.get('subject',''),flags=re.I)
    if mode!='ornamental' or not re.search(r'冰|晶棱|晶芒|雪|寒|霜|\b(?:crystal|frost|icy|ice)\b',subject,re.I):
        return SKETCH+'\n尊重题材自身的笔触和留白，用主轮廓及其负形区分方案。允许以 Q 或 C 写精简曲线。'
    contract=SKETCH.split('主形 path 用')[0]+'\n'+instructions(mode).split('优先自画')[0]
    contract+='''\n对于仪式性的题材，采用角度钢笔控制每一笔的起收，不用大块多边形。不画道具、建筑或具象人物。
三案都以单个 kind=path 为主形。主形不要 d，而在同一对象给 rays，格式为 {"kind":"path","role":"focus","mirror":true,"rays":[[起点x,倾角,长度,半宽,起点y,腰线位置],...]}。
每笔独立定义，y向下，0度正上，正角度向右上伸展。每组2–4笔，尖端应从内向外有真实高低差，侧面有整块反光而非针状黑线，竖直向上必须是0度（90度为水平向右），中轴至多一笔竖直，侧锋斜向25到65度。不得把同轴平行针束当成完整主形。长度80到320，半宽7到34，起点x在0至170，起点y在-30到85，腰线位置0.22到0.6。至少一案保留挺拔的竖直主轴和有留白的向外折面。起点位置必须错开。中央主锋和两侧斜锋之间留出明显的负形，例如单笔 [63,40,196,20,52,0.42] 表示从右侧斜向上。用 mirror=true 仅写右半边，自动镜像。中央竖笔只须写一次。
三案沿各自分镜构思发展，改变主轴、切口、留白和重心。允许竖直、斜向或横向，至少一案破除镜像。主笔与侧锋要有明显长短差。即使非对称也要围绕文字中线左右铺展，两侧均须有稳固支点。严禁多根笔画从同一点发射，严禁串珠式首尾连接。
空间光弧由渲染器编排。仅画主层，禁止悬空小短线，镜像构图务必保留平衡的双侧展开。'''
    return contract
