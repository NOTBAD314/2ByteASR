"""How captions were saved until 2026-12-31: one of five fixed media, or a "digital" or "ornamental" genre.

The program no longer makes these. It still has to open and draw the ones people kept, so the tests of that drawing
need drafts of the old kind; these are the rules they were written with, taken out of the program unchanged."""
import re

from twobyteasr.caption_design.art_medium import KEYS, scalar
from twobyteasr.caption_design.atelier_direction import COLORS, LOOK, _layer, _num
from twobyteasr.caption_design.draft_numbers import tame_score, tame_style
from twobyteasr.caption_design.title_art import TITLE_FACES

PIGMENTS = {
 'ink':'FFF6DA A2A193 121620 658687 D93929',
 'pixel':'FFF4AC A171BA 170F2D 8EFF45 FF7732',
 'voxel':'F4F4E0 918DA3 20142F 82D656 B775FF',
 'tide':'F5FEFF 5584BA 08173B 3CDDFB FFE1A4',
 'pop':'FFFAEB A8A8A8 10121B EAFF19 FF4B21',
}


def _pigment(s,default):
    val=str(s).strip().lstrip('#')
    if len(val)==3:val=''.join(c*2 for c in val)
    return '#'+(val.upper() if re.fullmatch('[0-9a-fA-F]{6}',val) else default)


def materials(obj,medium,text,count,row):
    from twobyteasr.caption_design.title_fonts import family_for
    from twobyteasr.caption_design.precision_paint import FACES
    options={'ink':('zhimang','mashan','wenkai'),'pixel':('pixel',),'voxel':('black',),
             'pop':('black',),'tide':('xiaowei','zhuque','wenkai')}[medium]
    choice=obj.get('titleFace',obj.get('face'))
    family=family_for(choice if choice in options else options[0],text)
    face=next(k for k,v in FACES.items() if v==family)
    colors={k:_pigment(obj.get(k),v) for k,v in zip(KEYS,PIGMENTS[medium].split())}
    def lum(c):return sum(int(c[i:i+2],16)*w for i,w in zip((1,3,5),(.21,.72,.07)))
    if lum(colors['deep'])>108:colors['deep']='#101325'
    if lum(colors['light'])<188:colors['light']='#F5FEFF'
    if medium in ('pixel','voxel'):
        # Reinforce a hard text edge even if the supplied palette is pastel.
        if lum(colors['light'])<219:colors['light']='#FFF8D6'
        if lum(colors['deep'])>42:
            colors['deep']='#'+bytes(round(v*.58) for v in bytes.fromhex(colors['deep'][1:])).hex()
    if medium=='ink':
        def redness(c):
            red,green,blue=bytes.fromhex(c[1:])
            return red-max(green,blue)
        if redness(colors['energy'])>redness(colors['accent']):
            colors['accent'],colors['energy']=colors['energy'],colors['accent']
        if redness(colors['accent'])<72: colors['accent']='#BD342B'
    if medium=='tide':
        # A costume feature should stand against the spotlight.
        if lum(colors['metal'])>127:
            colors['metal']='#'+bytes((3*x+2*y)//5 for x,y in zip(bytes.fromhex(colors['metal'][1:]),bytes.fromhex(colors['deep'][1:]))).hex()
    count=count if count in (0,48,96,156) else 96
    if medium in ('pop','voxel'):count=0
    if medium=='ink':count=min(count,48)
    # The pixel weather holds drops of liquid, which belong to potions; plain blocks shed little cubes.
    weather='voxel' if medium=='pixel' and row.get('composition') in ('terrace','skyline') else medium
    a=dict(mode=weather if count else 'off',seed=row['seed'],count=count,
           wind=scalar(obj.get('wind'),.64,-1,1),
           color=colors['deep'] if medium=='ink' else colors['energy'],accent=colors['deep'] if medium=='ink' else colors['accent'])
    return dict(**colors,craft=True,medium=medium,settled=True,face=face,layout='crown',atmosphere=a,
        size=round(scalar(obj.get('size'),126,108,138)),
        spacing=scalar(obj.get('spacing'),6,-1,14),stress=round(scalar(obj.get('stress'),1,1,min(8,max(1,len(text))))),
        tilt=0 if medium in ('pixel','voxel') else scalar(obj.get('tilt'),-10 if medium=='pop' else -3,-14,8))


def resolve_layers(rows):
    from twobyteasr.caption_design.focus_design import classify
    return [dict(row, id=f'L{i+1}') for i, row in enumerate(classify([_layer(row) for row in rows]))]


def palette(value,mode,text):
    if not isinstance(value,dict):raise ValueError('需要字效对象')
    value=tame_style(value)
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
    score=tame_score(score,total=len(layers))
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


def shape_type(style, obj, text, mode):
    from twobyteasr.caption_design.title_fonts import family_for
    from twobyteasr.caption_design.precision_paint import FACES
    latin = text.isascii() and any(c.isalpha() for c in text)
    key = obj.get('titleFace', obj.get('face'))
    if not isinstance(key, str) or key not in TITLE_FACES:
        key = ('oxanium' if latin and mode == 'digital' else
               'xiaowei' if mode == 'ornamental' else style['face'])
    if key in ('orbitron','oxanium') and not latin:
        key = 'slant' if mode == 'digital' else 'xiaowei'
    if key in TITLE_FACES:
        family = family_for(key, text)
        key = next(k for k,v in FACES.items() if v == family)
    count = len(''.join(text.split()))
    index = obj.get('stress', 1)
    if type(index) is not int or not 1 <= index <= min(8,count):
        index = 1
    out = dict(style, face=key, stress=index, shortTitle=count <= 10)
    if key in ('orbitron','oxanium'):
        out.update(spacing=2, size=110, tilt=-9, edge=4)
    elif key in ('zhimang','mashan'):
        out.update(spacing=4, size=128, tilt=-3, edge=2.3)
    elif key in ('zhuque','xiaowei','wenkai'):
        out.update(spacing=10, size=123, tilt=-3, edge=2.6)
    return out
