"""Component-level drawing brief, motion bindings and local revisions.

All authored coordinates are local to the illustration. Edits address stable
IDs. No model-supplied selector, file, script or executable expression.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re

from .precision_geometry import DEFAULTS
from .precision_language import validate_layers
from .precision_vector import number

# Calibration at the centre of the title track. Only the mechanical split
# composition uses this floor. It must not make fine ornament artificially heavy.
MECHANICAL_AREA=.02602214  # Informational comparison only.
WEIGHTS=dict(subject=.25,finish=.25,balance=.20,light=.15,motion=.15)
COUNT=dict(vault=(3,9),crystal=(4,10),lattice=(6,24),chronograph=(12,96))
SHAPES=set(DEFAULTS)|{'path','ray','fin','arc','blade','branch','flare','filigree','frame','ticks','prism'}
COLORS=('light','deep','metal','energy','accent')
GEOM=set('kind x y r width inner angle line n ink fill opacity d sweep mirror pitch gap mesh bits brow hand tines falloff curl role rake cut asym antenna taper reach offset notch splay gradient gradientAngle gradientAlpha bevel'.split())
LOOK=set(COLORS)|set('face finish edge tilt angle zoom spacing size effects'.split())
DYNAMIC=set('at span action turn pulse'.split())
FLAGS={'flat_panel','sketch','tiny','cartoon','wrong_subject','unreadable','static','clashing','tangle','blunt','duplicate','illegible'}

DRAW="""图形是一个独立主剪影，0–2 个局部辅助层。只写 JSON。每个图层 role=focus（仅一个）或 accent。颜色从 light/metal/deep/energy/accent 选。line 是数值，范围1–5。透明空隙不要填充。精简轮廓，不能把多个图案叠在一起。"""
TYPE="""只回扁平字效对象。护目面的 accent 是液晶点色，青蓝与荧光黄绿 energy 锐利边缘分离；深黑硬面与斜切大字，不用灰绿色。上托优先有锐利字骨的 serif 和冷银折光 silk，不要荧光糊字。light,metal,deep,energy,accent 五色 #RRGGBB，分别为亮面、折色、暗边、主光、局部对比色。
titleFace 从选字指南中选择，另给备用 face 为 serif/black/slant/sans/pixel/narrow，layout 为 bridge/crown/halo，finish 为 metal/silk/ink/dots。
size 100–132，spacing 0–14，tilt -14至14，edge 2–5，zoom .9–1.16。effects 是可选 aura、sheen、echo、sparks、core、ray 数组。
字和图共享反光方向。energy 应是点亮空气和填满笔画高光的高纯度发光色，metal 用较深中间调塑造反差，deep 必须在亮底托住字形。另选 atmosphere 为 dust（微尘）/signal（电弧）/snow（风雪）/embers（火星）之一，wind 为 -1 至 1 的横向风力。让字本身有力量。科技类的主光与局部对比色分离。银色可以有白、银蓝与暖金三档反射。"""
TIME="""仅输出 {"build":1200,"resolve":720,"entry":"slice","exit":"cut","textAt":0.32,"parts":[{"i":0,"action":"trace","at":0.06,"span":0.48,"turn":0}]}。
build 800–1600ms，resolve 400–1000ms，entry 选 slice/surge/rise/focus，exit 选 collapse/cut/scatter/lift，textAt=.18–.5。
每层 i 从0起，at 0–.7，span .15–.8，action 选 trace/ignite/float/scale/spin/draw/fall/lift/blade/pulse。
另给 launch 为 project（仪表投影）/veil（凝结）/slash（斜切），ignition 为冲击节拍 .36–.50，pulseMs=900–2350 的整数控制扫光节拍。先聚能，接着高速切入、撞击回弹、明暗交替呼吸，最后果断斩断或解体。让主形在第一拍清晰展开，文字紧随，辅助层稍迟。按笔势选 entry、exit 和各层 at、span，turn 控制内构转向。禁止转动需阅读的正面。背景光场、边缘星芒、漂浮微粒、标题光斩和退场残影由宿主合成，勿另堆几何。"""
PATCH="""保持通过的图层和原有层次，仅返回 {"patch":[{"target":"现有图层id","set":{"属性":新值}}]}。
一次最多四个目标，不改锁定对象，不返回整幅作品。改图层用现有 id，禁止替换 kind；调整同层动作可设 at,span,turn,pulse,action。
新增用 {"target":"add","set":{"kind":"图元名",...}}，一次至多一个。改文字 target=lettering，只调现有字效属性，不改变 layout。
全局节奏 target=timing，可设 build,resolve,entry,exit,textAt。只修改审稿中明确不足的地方，优先精修比例、亮暗层次与分段运动。
未发生改动的坐标、颜色和动作应原样保留。"""


def drawing_brief(mode):
    if mode=='digital':
        return ('硬朗技术风格要像一记干脆的斜切。黑色承力面、信号色亮缘和有锋芒的大字，共用一条力线。'
                '若题材有复眼，用两块深切上挑的平面、中缝和青蓝点阵形成一个可辨认焦点；表意只需局部指针与清楚的时标。'
                '不画圆形大头、小电视、圆润翅膀、冰花、植物或卷饰。')
    if mode=='ornamental':
        return ('由留白塑造主形。只留一个具有神圣气质的清晰剪影，折面、收口和负形要像经过推敲的标题标志。'
                '不画建筑群、缠绕藤蔓、雪花阵、厚翼、大宝石或表盘。细线只解释一处结构。')
    return '由意图选一种清晰的大形。先在无色缩略图中辨识，再决定是否需要辅助笔画。'


def _num(data,key,default,low,high):
    v=number(data,key,default,-4000,4000)
    return min(high,max(low,v))


def _layer(data,mode):
    if not isinstance(data,dict) or data.get('kind') not in SHAPES:
        raise ValueError('请选择制图契约中的 kind')
    row={k:v for k,v in data.items() if k in GEOM}
    k=row['kind']
    if row.get('line') in COLORS:
        row.setdefault('ink',row.pop('line'))
    if 'r' not in row and ('radius' in data or 'height' in data):
        row['r']=data.get('radius',data.get('height'))
    from .focus_design import guard_kind
    guard_kind(k,mode)
    if k in DEFAULTS:
        width,r=DEFAULTS[k]
        narrow=k in ('visor','chronograph')
        wmin,wmax=(110,240) if narrow else (94,207) if k=='crystal' else (214,538)
        rmin,rmax={'visor':(64,140),'chronograph':(70,238),'crystal':(94,207)}.get(k,(62,198))
        row['r']=_num(row,'r',r,rmin,rmax)
        row['width']=_num(row,'width',width,wmin,wmax)
        if k in ('chronograph','crystal'):
            row['width']=row['r']
        if k=='chronograph':row['sweep']=_num(row,'sweep',105,40,150)
        if k=='visor':
            row['width']=min(235,max(191,row['width']))
            row['r']=min(131,row['width']*.55,max(78,row['r']))
            for key,default,lo,hi in [('rake',28,15,38),('cut',.82,.42,1),('asym',0,-.3,.3),
                    ('antenna',.96,0,1),('taper',.68,.25,1.35),('reach',1,.65,1.3),
                    ('offset',0,-60,60),('notch',.6,0,1),('splay',44,28,68)]:
                row[key]=_num(row,key,default,lo,hi)
        row['x']=_num(row,'x',0,-555+row['width'],555-row['width'])
        row['y']=_num(row,'y',0,-235+row['r'],max(0,200-row['r']))
        row['line']=_num(row,'line',2,1.2,5)
        row['opacity']=_num(row,'opacity',1,.56,1)
        if k in COUNT and 'n' in row:
            row['n']=round(_num(row,'n',6,*COUNT[k]))
        if k=='visor':
            row['brow']=_num(row,'brow',.9,0,1)
            row['pitch']=_num(row,'pitch',12,6,26)
            row['gap']=_num(row,'gap',12,5,38)
            if 'bits' in row:
                bits=row['bits']
                if not isinstance(bits,list) or not 1<=len(bits)<=12 or not all(
                        isinstance(s,str) and re.fullmatch('[01 ]{2,32}',s) for s in bits):
                    raise ValueError('点阵需要 2–32 列和 1–12 行')
                length=max(len(s) for s in bits)
                row['bits']=[s.replace(' ','0').ljust(length,'0') for s in bits]
    return row


def resolve_layers(rows,mode):
    from .focus_design import classify
    layers=classify([_layer(row,mode) for row in rows],mode)
    if mode=='digital':
        layers.sort(key=lambda r:r['kind']=='visor')
    layers=[dict(row,id=f'L{i+1}') for i,row in enumerate(layers)]
    validate_layers(layers)
    return layers


def palette(value,mode,text):
    if not isinstance(value,dict):raise ValueError('需要字效对象')
    result={k:v for k,v in value.items() if k in LOOK}
    mechanical=mode=='digital'
    result.update(craft=True,focus=True,layout=value.get('layout','crown'),face=value.get('face','sans'),
                  finish=value.get('finish','metal' if mechanical else 'silk'))
    if mechanical and len(text.strip().split())==2:
        result['layout']='bridge'
    if result['layout']=='bridge' and len(text.strip().split())!=2:
        result['layout']='crown'
    if mechanical and result['face'] in ('narrow','sans'):result['face']='slant'
    if mechanical and result['finish']=='ink':result['finish']='metal'
    defaults=['#F6FCFF','#081425','#A8C7DE','#67DCEF','#FFD288']
    for k,d in zip(COLORS,defaults):
        result.setdefault(k,d)
    result['size']=_num(value,'size',120,114 if mechanical else 104,134)
    result['edge']=_num(value,'edge',3.5,3 if mechanical else 2,5)
    result['zoom']=_num(value,'zoom',1.04,.95,1.17)
    result['spacing']=_num(value,'spacing',7,1,16)
    effects=result.setdefault('effects',['sheen'])
    if not isinstance(effects,list):raise ValueError('effects 需要列表')
    result['effects']=list(dict.fromkeys([*effects,'sheen']+(['echo'] if mechanical else [])))
    return result


def build_score(layers,score):
    if not isinstance(score,dict):raise ValueError('需要分镜对象')
    parts={}
    for i,p in enumerate(score.get('parts',[])):
        if not isinstance(p,dict):raise ValueError('无效动作')
        idx=p.get('i',i)
        if isinstance(idx,str) and idx.startswith('L') and idx[1:].isdigit():idx=int(idx[1:])-1
        if type(idx)!=int or not 0<=idx<len(layers) or idx in parts:raise ValueError('动作编号无效')
        parts[idx]=p
    timed=[]
    for i,r in enumerate(layers):
        p=parts.get(i,{})
        action=p.get('action','trace' if i%2==0 else 'ignite')
        timed.append(dict(i=i,action=action,at=_num(p,'at',.55*i/len(layers),0,.7),
            span=_num(p,'span',.54,.15,.85),turn=_num(p,'turn',0,-720,720),pulse=p.get('pulse') is True))
    entry=score.get('entry','focus')
    if entry=='slash':
        entry='slice'
    launch=score.get('launch')
    if launch not in ('project','veil','slash'):launch='veil'
    return dict(launch=launch,ignition=_num(score,'ignition',.43,.36,.50),pulseMs=_num(score,'pulseMs',1450,900,2350),build=_num(score,'build',1200,800,1600),resolve=_num(score,'resolve',720,400,1000),
                entry=entry,exit=score.get('exit','collapse'),
                textAt=_num(score,'textAt',.34,.18,.5),parts=timed)


def _print_patch(state,changes,locks):
    """Edit one host-owned print. No new layer, raw CSS or recipe replacement."""
    from .art_medium import TOOLS, drawing, timing
    from .precision_score import compile_scene
    dest=deepcopy(state)
    style=dest['style']
    medium=style['medium']
    if medium not in TOOLS or len(dest['layers'])!=1 or dest['layers'][0].get('medium')!=medium:
        raise ValueError('媒介与主体不匹配')
    row=dest['layers'][0]
    title={'spacing'}
    if medium not in ('pixel','voxel'):
        title.add('stress')
    if medium=='tide':
        title.update(('size','tilt'))
    if row['id'] not in locks:
        title.update(COLORS)
    body={'width','spread','variant','seed','density','curve'}
    if medium not in ('pixel','voxel'):
        body.add('angle')
    if row['support']!='none':
        body.add('side')
    allowed={row['id']:body,'lettering':title,'timing':{'build','resolve','ignition','pulseMs','direction'}}
    seen=set()
    def visible(data):
        return compile_scene(dict(name='局部校验',design='比较修订前后'),data['layers'],data['style'],data['score']).to_dict()
    before=visible(state)
    for item in changes:
        if not isinstance(item,dict):raise ValueError('需要编辑对象')
        target=item.get('target')
        values=item.get('set')
        if (not isinstance(target,str) or target not in allowed or target in locks or target in seen
                or not isinstance(values,dict) or not values or not values.keys()<=allowed[target]):
            raise ValueError('只能修改未锁定的已有主体、字效或节奏参数')
        seen.add(target)
        for key,value in values.items():
            if key in COLORS:
                if not isinstance(value,str) or not re.fullmatch(r'#[a-fA-F0-9]{6}',value):
                    raise ValueError('需要六位十六进制颜色')
            elif type(value) not in (float,int) or not -10000<=value<=10000:
                raise ValueError('参数必须是有界数字')
            if target=='lettering':
                bounds={'spacing':(-1,14),'stress':(1,8),'size':(108,138),'tilt':(-14,8)}
                if key in bounds:
                    low,high=bounds[key]
                    if not low<=value<=high or (key=='stress' and type(value)!=int):
                        raise ValueError('字效参数越界')
                if key in ('deep','light'):
                    lum=sum(int(value[i:i+2],16)*w for i,w in zip((1,3,5),(.21,.72,.07)))
                    if (key=='deep' and lum>108) or (key=='light' and lum<188):
                        raise ValueError('字面或暗边对比不足')
                style[key]=value
                if key=='accent':style['atmosphere']['accent']=value
                if key==('deep' if medium=='ink' else 'energy'):style['atmosphere']['color']=value
            else:
                dst=dest['score'] if target=='timing' else row
                pending={**dst,key:value}
                checked=timing(pending,row) if target=='timing' else drawing(pending,medium)
                if checked[key]!=value:
                    raise ValueError('版画参数越界')
                dst[key]=checked[key]
            after=visible(dest)
            if after==before:raise ValueError('补丁参数没有产生可见修改')
            before=after
    return dest


def apply_patch(state,changes,locks,mode):
    """Atomic edit: the caller retains the previous version on any invalid op."""
    if not isinstance(changes,list) or not 1<=len(changes)<=4:
        raise ValueError('仅接受一至四个局部调整')
    if state['style'].get('medium'):
        return _print_patch(state,changes,locks)
    dest=deepcopy(state)
    rows=dest['layers']
    index={r['id']:i for i,r in enumerate(rows)}
    touched=set()
    for change in changes:
        if not isinstance(change,dict):raise ValueError('缺少编辑对象')
        target,values=change.get('target'),change.get('set')
        if target in locks or target in touched or not isinstance(values,dict) or not values:
            raise ValueError('不可修改锁定图层或重复编辑同一目标')
        touched.add(target)
        if target=='add' and len(rows)<9:
            row=dict(_layer(values,mode),id=f'L{len(rows)+1}')
            rows.append(row)
            dest['score']['parts'].append(dict(i=len(rows)-1,action='ignite',at=.38,span=.52))
        elif target=='lettering' and values.keys()<=LOOK:
            dest['style'].update(values)
        elif target=='timing' and values.keys()<={'build','resolve','entry','exit','textAt'}:
            dest['score'].update(values)
        elif target in index and values.keys()<=(GEOM-{'kind'})|DYNAMIC:
            i=index[target]
            source=rows[i]
            new=_layer({**source,**values},mode)
            rows[i]=dict(new,id=target)
            dest['score']['parts'][i].update({k:v for k,v in values.items() if k in DYNAMIC})
        else:raise ValueError('补丁不能重建、删除或更换已有图层')
    if dest['style'].get('focus'):
        from .focus_design import classify
        classify(rows,mode)
    validate_layers(rows)
    if dest==state:raise ValueError('补丁未改变作品')
    return dest


def rate(report,measurement):
    scores=report['scores']
    if not all(type(scores.get(k)) in (float,int) and math.isfinite(scores[k])
               and 0<=scores[k]<=100 for k in WEIGHTS):raise ValueError('审稿分项缺失')
    total=round(sum(scores[k]*w for k,w in WEIGHTS.items()),2)
    flags=report.get('flags',[])
    if not isinstance(flags,list) or not all(f in FLAGS for f in flags):raise ValueError('否决标记无效')
    evidence=measurement.get('silhouette') or {}
    veto=sorted(set(flags+evidence.get('flags',[])))
    barriers=list(measurement['errors'])+veto
    raw_score=total
    if veto:total=min(60.,total)
    if measurement['motion_score']<80 or scores['motion']<80:
        barriers.append('motion')
    passed=(report['verdict']=='pass' and not barriers and total>=80 and scores['motion']>=80
            and measurement['motion_score']>=80 and min(scores['subject'],scores['finish'])>=80)
    return dict(report,accepted=passed,raw_score=raw_score,score=total,blocking_reasons=barriers,measurement=measurement)


def inscription(text):
    """Low resolution glyphs from the title, sampled from our bundled face."""
    from PIL import Image,ImageFont,ImageDraw
    from ..runtime_paths import detect_install_root
    glyphs=''.join(re.findall(r'[a-zA-Z0-9]',text)).upper()[:4] or text.strip()[:2]
    if not glyphs:return None
    face=ImageFont.truetype(str(detect_install_root()/'assets/fonts/SourceHanSansSC-Heavy.otf'),36)
    x,y,w,h=face.getbbox(glyphs)
    im=Image.new('L',(max(1,w-x),max(1,h-y)))
    ImageDraw.Draw(im).text((-x,-y),glyphs,255,font=face)
    im=im.resize((24,8),Image.Resampling.LANCZOS)
    return [''.join('1' if im.getpixel((i,j))>115 else '0' for i in range(24)) for j in range(8)]


def design(job,idea,*,saved=None):
    """Build and persist the complete, patchable drawing before asking for review."""
    from .focus_design import mode_for, choose_geometry
    from .precision_score import compile_scene
    from .precision_paint import stage
    from .art_medium import select_medium, design as print_design
    medium=select_medium(job.context,idea)
    if medium:
        return print_design(job,idea,medium,saved)
    mode=mode_for(job.context)
    job.context.update(idea=idea,language=mode)
    job.preview.update(name=idea['name'],text=idea['design'])
    rows=job.context['layers']=choose_geometry(job,idea,mode,saved=saved)
    from .title_art import shape_type, read_skill
    def letter(obj):
        obj=obj.get('style',obj)
        if not all(k in obj for k in COLORS):raise ValueError('字效缺少五色色板')
        style=palette(obj,mode,job.context['text'])
        from .focus_design import finish_style
        style=finish_style(style,rows,mode)
        style=shape_type(style,obj,job.context['text'],mode)
        from .atmosphere import environment
        style['atmosphere']=environment(job.context,rows,style,obj,getattr(job,'atmosphere_count',96))
        style['lighting']='pulse'
        stage(rows,style)
        return style
    finish_brief={'ornamental':'依据主题取色。字面用透光高亮和窄暗边区分亮暗背景，点色只呼应一处结构。古典题材不混入高饱和荧光黄绿，银饰可搭极浅暖金。',
                  'digital':'按主题标志色取色。深暗承力面、energy 亮缘、accent 点阵分开，高反差主字。'}.get(mode,'')
    style=job.context['style']=job.ask('lettering',TYPE+finish_brief+'\n'+read_skill()+'\n请仅以 {"titleFace":"选字代号","stress":1,"light":"#RRGGBB","metal":"#RRGGBB","deep":"#RRGGBB","energy":"#RRGGBB","accent":"#RRGGBB",...} 顶层对象回复，禁止返回 layers。',letter)
    job.preview['colors']=[style[k] for k in COLORS]
    def arrange(obj):
        score=build_score(rows,obj.get('score',obj))
        work=compile_scene(idea,rows,style,score)
        job.context['score']=score
        return work
    indices = ', '.join(f"{i}={row['kind']}" for i,row in enumerate(rows))
    limit = (f'\n本稿可动图层清单只有 {indices}。parts 必须恰有 {len(rows)} 项，按清单顺序填写，'
             '不要给灯光、文字、指针、内部结构或粒子单独编号。')
    doc=job.ask('motion',TIME+limit,arrange)
    save_design(job,doc)
    return doc


def save_design(job,doc):
    from .motion_artwork import compact
    job.folder.mkdir(parents=True,exist_ok=True)
    (job.folder/'scene.json').write_text(compact(doc.to_dict()),'utf8')
    (job.folder/'editable.json').write_text(compact({k:job.context[k] for k in ('layers','style','score')}),'utf8')
    job.progress('review',dict(preview=deepcopy(job.preview),public_summary='渲染并检查分层画面'))


def merge_edits(state,changes,locks,mode):
    """Skip reviewer-protected targets. Invalid edits on other targets fail atomically."""
    if not isinstance(changes,list) or len(changes)>4 or not all(isinstance(c,dict) for c in changes):
        raise ValueError('局部修改须为至多四个对象')
    ignored=[]
    kept=[]
    graphic_lock=any(s.startswith('L') for s in locks)
    for item in changes:
        target=item.get('target')
        if target in locks:
            ignored.append(item)
            continue
        values=item.get('set')
        if graphic_lock and target=='lettering' and isinstance(values,dict):
            shared=set(COLORS)|{'zoom'}
            if shared.intersection(values):
                ignored.append(dict(target=target,set={k:v for k,v in values.items() if k in shared}))
                values={k:v for k,v in values.items() if k not in shared}
                if not values:continue
                item=dict(item,set=values)
        kept.append(item)
    new=apply_patch(state,kept,locks,mode)
    preserved=[r['id'] for i,r in enumerate(state['layers']) if new['layers'][i]==r
               and new['score']['parts'][i]==state['score']['parts'][i]]
    return new,dict(changes=kept,ignored=ignored,locks=locks,preserved=preserved)


def revise(job,idea,feedback):
    from .precision_score import compile_scene
    from .motion_artwork import compact
    context=job.context
    state={key:deepcopy(context[key]) for key in ('layers','style','score')}
    locks=sorted(set(feedback.get('locks',[]))|set(context.get('locked',[])))
    context.update(feedback=feedback,locked=locks)
    def accept(obj):
        patched,receipt=merge_edits(state,obj['patch'],locks,context['language'])
        doc=compile_scene(idea,patched['layers'],patched['style'],patched['score'])
        if doc.to_dict()==compile_scene(idea,state['layers'],state['style'],state['score']).to_dict():
            raise ValueError('补丁没有产生可见的实现变化')
        context.update(patched)
        (job.folder/'patch.json').write_text(compact(receipt),'utf8')
        return doc
    if state['style'].get('medium'):
        contract=('只返回 {"patch":[{"target":"L1","set":{"width":1.12}}]}，仅修改未锁定的目标，每个目标一次。'
                  '禁换主体或媒介，不能新增图层。L1 调 width .82–1.18 或 spread .8–1.25。'
                  'lettering 调 spacing -1到14，主体未锁定时可改 light/metal/deep/energy/accent 六位色。'
                  'timing 调 build 850–1480、resolve 480–880、ignition .32–.48、pulseMs 940–2050。'
                  '只填产生实际变化的数字或色值。')
        doc=job.ask('patch',contract,accept)
    else:
        doc=job.ask('patch',PATCH+'\n'+drawing_brief(context['language'])+'\n'+DRAW+'\n'+TYPE+'\n'+TIME+'\n只返回 patch 数组所在的单一对象。',accept)
    save_design(job,doc)
    return doc
