"""Local revisions, scoring and saving of a drawing.

New drawings are asked for and read by open_design. The patches written out below belong to drafts saved before
2027, whose style has no ``open`` mark; everything else a user asks of such a draft is drawn again, openly.

All authored coordinates are local to the illustration. Edits address stable
IDs. No model-supplied selector, file, script or executable expression.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re

from .draft_numbers import tame_layer, tame_score, tame_style
from .precision_geometry import DEFAULTS
from .precision_language import validate_layers
from .precision_vector import number

WEIGHTS=dict(subject=.25,finish=.25,balance=.20,light=.15,motion=.15)
COUNT=dict(vault=(3,9),crystal=(4,10),lattice=(6,24),chronograph=(12,96))
SHAPES=set(DEFAULTS)|{'path','ray','fin','arc','blade','branch','flare','filigree','frame','ticks','prism'}
COLORS=('light','deep','metal','energy','accent')
GEOM=set('kind x y r width inner angle line n ink fill opacity d sweep mirror pitch gap mesh bits brow hand tines falloff curl role rake cut asym antenna taper reach offset notch splay gradient gradientAngle gradientAlpha bevel'.split())
LOOK=set(COLORS)|set('face finish edge tilt angle zoom spacing size effects'.split())
DYNAMIC=set('at span action turn pulse'.split())
# What stops a design. Genre, palette, amount of ink and likeness to another draft are never on this list.
FLAGS={'blank':'画面是空的','unreadable':'字读不出来','overlap':'图形压住了字，或糊成一团','missing_text':'缺字','broken':'图形画坏了'}


def _num(data,key,default,low,high):
    v=number(data,key,default,-4000,4000)
    return min(high,max(low,v))


def _layer(data):
    if not isinstance(data,dict) or data.get('kind') not in SHAPES:
        raise ValueError('请选择制图契约中的 kind')
    row={k:v for k,v in data.items() if k in GEOM}
    k=row['kind']
    if row.get('line') in COLORS:
        row.setdefault('ink',row.pop('line'))
    if 'r' not in row and ('radius' in data or 'height' in data):
        row['r']=data.get('radius',data.get('height'))
    row=tame_layer(row)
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
            def near(used):
                # A little past the limit means "as far as it goes"; far past it is a misread instruction.
                return type(value)!=str and abs(used-value)<=.25+.25*abs(used)
            if target=='lettering':
                bounds={'spacing':(-1,14),'stress':(1,8),'size':(108,138),'tilt':(-14,8)}
                if key in bounds:
                    low,high=bounds[key]
                    limited=min(high,max(low,value))
                    if key=='stress':limited=round(limited)
                    if not near(limited):
                        raise ValueError('字效参数越界')
                    value=limited
                style[key]=value
                if key in ('deep','light'):
                    from .open_scene import LETTERS, contrast
                    if contrast(style['light'],style['deep'])<LETTERS:
                        raise ValueError('字和贴字的边太接近，读不清')
                if key=='accent':style['atmosphere']['accent']=value
                if key==('deep' if medium=='ink' else 'energy'):style['atmosphere']['color']=value
            else:
                dst=dest['score'] if target=='timing' else row
                pending={**dst,key:value}
                checked=timing(pending,row) if target=='timing' else drawing(pending,medium)
                if checked[key]!=value and (type(value)==str or type(checked[key])==str or not near(checked[key])):
                    raise ValueError('版画参数越界')
                dst[key]=checked[key]
            after=visible(dest)
            if after==before:raise ValueError('补丁参数没有产生可见修改')
            before=after
    return dest


def apply_patch(state,changes,locks,mode,context=None,cap=96):
    """Atomic edit: the caller retains the previous version on any invalid op."""
    if state['style'].get('open'):
        from .open_design import apply_patch as edit_open
        return edit_open(state,changes,locks,context,cap)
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
            row=dict(_layer(values),id=f'L{len(rows)+1}')
            rows.append(row)
            dest['score']['parts'].append(dict(i=len(rows)-1,action='ignite',at=.38,span=.52))
        elif target=='lettering' and values.keys()<=LOOK:
            dest['style'].update(tame_style(values))
        elif target=='timing' and values.keys()<={'build','resolve','entry','exit','textAt'}:
            dest['score'].update(tame_score(values))
        elif target in index and values.keys()<=(GEOM-{'kind'})|DYNAMIC:
            i=index[target]
            source=rows[i]
            new=_layer({**source,**values})
            rows[i]=dict(new,id=target)
            moves=tame_score(dict(parts=[{k:v for k,v in values.items() if k in DYNAMIC}]))['parts'][0]
            dest['score']['parts'][i].update(moves)
        else:raise ValueError('补丁不能重建、删除或更换已有图层')
    if dest['style'].get('focus'):
        from .focus_design import classify
        classify(rows)
    validate_layers(rows)
    if dest==state:raise ValueError('补丁未改变作品')
    return dest


def rate(report,measurement):
    scores=report['scores']
    if not all(type(scores.get(k)) in (float,int) and math.isfinite(scores[k])
               and 0<=scores[k]<=100 for k in WEIGHTS):raise ValueError('审稿分项缺失')
    total=round(sum(scores[k]*w for k,w in WEIGHTS.items()),2)
    # The scores are the reviewer's opinion and are shown as such. Only a broken picture is sent back.
    flags=[f for f in report.get('flags',[]) if f in FLAGS]
    local=(measurement.get('silhouette') or {}).get('flags',[])
    barriers=list(dict.fromkeys([*measurement['errors'],*flags,*local]))
    return dict(report,flags=flags,accepted=not barriers,score=total,blocking_reasons=barriers,measurement=measurement)


def save_design(job,doc):
    from .motion_artwork import compact
    job.folder.mkdir(parents=True,exist_ok=True)
    (job.folder/'scene.json').write_text(compact(doc.to_dict()),'utf8')
    (job.folder/'editable.json').write_text(compact({k:job.context[k] for k in ('layers','style','score')}),'utf8')
    job.progress('review',dict(preview=deepcopy(job.preview),public_summary='渲染并检查分层画面'))


def merge_edits(state,changes,locks,mode,context=None,cap=96):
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
    new=apply_patch(state,kept,locks,mode,context,cap)
    def parts(work):
        return {r['id']:(r,{k:v for k,v in p.items() if k!='i'}) for r,p in zip(work['layers'],work['score']['parts'])}
    after=parts(new)
    preserved=[name for name,part in parts(state).items() if after.get(name)==part]
    return new,dict(changes=kept,ignored=ignored,locks=locks,preserved=preserved)


def revise(job,idea,feedback):
    from .precision_score import compile_scene
    from .motion_artwork import compact
    context=job.context
    state={key:deepcopy(context[key]) for key in ('layers','style','score')}
    locks=sorted(set(feedback.get('locks',[]))|set(context.get('locked',[])))
    context.update(feedback=feedback,locked=locks)
    def accept(obj):
        if not state['style'].get('open') and 'patch' not in obj:
            # An older draft whose own tools cannot do what was asked is drawn again with today's.
            from .open_design import read_whole
            doc=read_whole(job,idea,obj)
            context['language']='free'
            return doc
        patched,receipt=merge_edits(state,obj['patch'],locks,context['language'],context,getattr(job,'atmosphere_count',96))
        doc=compile_scene(idea,patched['layers'],patched['style'],patched['score'])
        if doc.to_dict()==compile_scene(idea,state['layers'],state['style'],state['score']).to_dict():
            raise ValueError('补丁没有产生可见的实现变化')
        context.update(patched)
        (job.folder/'patch.json').write_text(compact(receipt),'utf8')
        return doc
    from . import open_design
    contract=open_design.revision_task(state)
    doc=job.ask('patch',contract,accept)
    save_design(job,doc)
    return doc
