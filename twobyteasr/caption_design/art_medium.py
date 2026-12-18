"""Small, typed art vocabulary. The author owns composition, colour and timing.
Only application geometry and allowlisted text faces reach the renderer.
"""
from __future__ import annotations
import hashlib
import json
import math
import re

TOOLS = {
    'pixel': ('flask','wand','rune','ore'),
    'voxel': ('cube','pick','ore','rune'),
    'ink': ('edge','swash','ensō'),
    'pop': ('tube','cassette','bolt'),
    'tide': ('chapeau','drop','shell'),
}
GUIDES = {
    'pixel':'以高耸的文字本身和环境石台为主，器具仅作小尺度陪衬。逐格像素。选辨识度最高的魔法物件作为焦点，结合一件有因果关系的小配件。表现炼制与施法的因果，优先能体现材料和过程的器具，晶亮液面、火星、暗紫与酸性亮色。台阶轮廓，禁矢量曲线与柔焦。',
    'voxel':'用草绿主色、土色中间面和青蓝工具表现自然方块，其他材料按题意设色。有体积的格子造物，用可辨的顶面和两个不同明度的侧面表现重量。保留挖掘、放置与附魔光的节奏，禁平面描摹。',
    'ink':'留白与单次斩切。避免折线、杂点和重叠的轮廓。以一笔有速度的锋面统领整句。飞白与淡墨之间保留负形，墨色、宣纸白与少量朱砂。禁止实心剪影山、金属渐变和机械饰件。',
    'pop':'以剪切标题为主角，禁用卡通电视和磁带实体。信号以断面、负形或倾斜警示标签呈现。强调斜切大字、黑白厚字、安全橙与信号黄小面积贴条，禁止荧光绿与假闪电。把模拟媒介、印刷错版和街头漫画结合起来。明确主物件，硬黑边和抢眼的信号色，控制网点范围。禁止冰晶与宫廷花纹。',
    'tide':'当主题有礼帽和王冠，第一案用 chapeau 为主、drop 为辅，将礼帽斜压字角，水波环绕正文。剧场角色优先依据辨识度高的着装、徽饰、表演道具，避免只做一颗大水钻。实体落位后锁定，严禁整组浮动与摇摆。只让折射、星光和雾气流动。根据主角的服饰或意象选标志物，取蓝白、水光、金线与负形。禁止冰晶、锯齿、机械盘。',
}
# Per-process defaults are used only for monochrome silhouette studies or an
# omitted pigment. Supplied colours always go through the same hex check.
PIGMENTS = {
 'ink':'FFF6DA A2A193 121620 658687 D93929',
 'pixel':'FFF4AC A171BA 170F2D 8EFF45 FF7732',
 'voxel':'F4F4E0 918DA3 20142F 82D656 B775FF',
 'tide':'F5FEFF 5584BA 08173B 3CDDFB FFE1A4',
 'pop':'FFFAEB A8A8A8 10121B EAFF19 FF4B21',
}
KEYS = ('light','metal','deep','energy','accent')
VOCABULARY = (
 ('ink',r'水墨|毛笔|写意|泼墨|飞白|书法|sumi.?e|ink wash'),
 ('voxel',r'体素|方块沙盒|方块世界|立方体|像素方块|voxel|block.world'),
 ('pixel',r'像素|点绘|像素炼金|pixel[ -]?(?:art|based|physics)|\b(?:8|16)[- ]?bit\b'),
 ('pop',r'新粗野主义|潮牌|硬核朋克|neo.brutalism|录像店|涂鸦|街头|录像带|波普|漫画网点|vhs|crt|graffiti|video store'),
 ('tide',r'水元素|水滴|水波|歌剧|海洋|海浪|水幕|潮汐|剧院|ocean|opera|hydro'),
)


def select_medium(context, idea):
    subject=str(context.get('subject',''))
    pattern=r'(?:不要|拒绝|去掉|不含|禁用|排除|无|without |no )[^，。；、\n]{1,25}'
    negatives=' '.join(re.findall(pattern,subject,re.I))
    blocked={k for k,rx in VOCABULARY if re.search(rx,negatives,re.I)}
    subject=re.sub(pattern,'',subject,flags=re.I)
    brief=context.get('visual_brief') or {}
    # Give the user's positive instructions first refusal. Ignore decorative
    # exclusions in the brief rather than steering on a negated material.
    notes=str(brief.get('notes','')).split('美术推导')[0]
    if re.search(r'复眼|护目|冰晶|霜雪|冰霜',subject):
        return None
    for text in (subject, notes):
        for mode,terms in VOCABULARY:
            if mode not in blocked and re.search(terms,text,re.I):
                return mode
    if str(idea.get('medium')) in TOOLS and idea['medium'] not in blocked:
        return idea['medium']
    # An illustrator's written plan can make a new technique relevant even
    # when the subject is a proper noun absent from the search index.
    if brief:
        plan=re.sub(r'(?:避免|不要|禁止|不画|没有|拒绝)[^，。；、\n]+','',str(idea.get('design','')))
        for mode,terms in VOCABULARY:
            if mode not in blocked and re.search(terms,plan,re.I):return mode
    return None


def scalar(value, default, low, high):
    if isinstance(value,str):
        value=re.sub(r'(?i)(ms|deg|px|°)$','',value.strip())
        if not re.fullmatch(r'[-+]?\d{1,7}(?:\.\d+)?',value):return default
        value=float(value)
    if type(value) not in (float,int) or (type(value) is float and not math.isfinite(value)):return default
    return max(low,min(high,value))


def design_prompt(medium):
    kinds=', '.join(TOOLS[medium])
    glossary=dict(flask='斜瓶',wand='法杖',rune='符文',cube='地块',pick='镐',ore='矿晶',
                  chapeau='舞台礼帽',drop='水滴冠饰',shell='珠贝扇',tube='扫描断面',cassette='斜切黑白字框',bolt='闪电折角',
                  edge='剑锋',swash='飞白大笔',ensō='环笔')
    terms='、'.join(f'{k}({glossary[k]})' for k in TOOLS[medium])
    from .title_space import SPACES
    return GUIDES[medium]+f"""必须另选 composition 字段，选项 {','.join(SPACES[medium])}。以正文为主要图形，图案须进入字的边界，避免置顶小标。\n用同一绘画媒介做三案，每案选不同的主体。kind 和 support 只能选以下集合 {kinds}，也可将 support 设为 none。只回 JSON。
{terms}。当有故事动机时，第一案的 support 选另一件物件，使两个物体的动作形成因果关系。
{{"studies":[{{"name":"形象名","kind":"主物","support":"小配件或none","side":"left或right","variant":1,"seed":85,"density":3,"tilt":-8,"width":1,"curve":0.6,"spread":1}}]}}
只生成三个完整对象。小配件必须与主体不同且有叙事作用，水墨让笔势承担配角。第一案最能代表主题。通用符号不如专属物件有辨识度，研究中出现的服装、媒介或器物应优先表现，不能以宝石代替人物气质。variant 0-3 是绘制变化，seed 1–999 是纹理，density 1–4，tilt -18至18度，width 0.82–1.18，curve -1至1 控制笔锋或舞台弧度，spread 0.8–1.25 决定两翼延伸。不要给坐标、CSS 或 SVG。"""


def drawing(raw,medium):
    if not isinstance(raw,dict) or medium not in TOOLS:raise ValueError('需要完整图形参数')
    kinds=TOOLS[medium]
    key=str(raw.get('kind','')).strip().lower()
    key={'enso':'ensō','hat':'chapeau','sword':'edge','bottle':'flask','tv':'tube','brush':'swash','block':'cube'}.get(key,key)
    if medium=='pop' and key=='tube':key='cassette'
    if key not in kinds:raise ValueError('主物件只可选择 '+','.join(kinds))
    second=str(raw.get('support','none')).lower()
    if medium=='pop' and second=='tube':second='bolt'
    seed=1+int(hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()[:6],16)%998
    from .title_space import scheme
    return dict(composition=scheme(raw,medium),kind=key,id='L1',role='focus',medium=medium,
                arrangement='diagonal' if raw.get('arrangement')=='diagonal' else 'balanced',
                support=second if second!=key and second in kinds and medium!='ink' else 'none',
                side=-1 if raw.get('side') in ('left',-1) else 1,
                seed=round(scalar(raw.get('seed'),seed,1,999)),
                variant=round(scalar(raw.get('variant'),1,0,3)),
                density=round(scalar(raw.get('density'),3,1,4)),
                angle=0 if medium in ('voxel','pixel') else scalar(raw.get('angle',raw.get('tilt')),0,-18,18),
                width=scalar(raw.get('width'),1,.82,1.18),
                curve=scalar(raw.get('curve'),.45,-1,1),
                spread=scalar(raw.get('spread'),1,.8,1.25))


def _pigment(s,default):
    val=str(s).strip().lstrip('#')
    if len(val)==3:val=''.join(c*2 for c in val)
    return '#'+(val.upper() if re.fullmatch('[0-9a-fA-F]{6}',val) else default)


def materials(obj,medium,text,count,row):
    from .title_fonts import family_for
    from .precision_paint import FACES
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
    a=dict(mode=medium if count else 'off',seed=row['seed'],count=count,
           wind=scalar(obj.get('wind'),.64,-1,1),
           color=colors['deep'] if medium=='ink' else colors['energy'],accent=colors['deep'] if medium=='ink' else colors['accent'])
    return dict(**colors,craft=True,medium=medium,settled=True,face=face,layout='crown',atmosphere=a,
        size=round(scalar(obj.get('size'),126,108,138)),
        spacing=scalar(obj.get('spacing'),6,-1,14),stress=round(scalar(obj.get('stress'),1,1,min(8,max(1,len(text))))),
        tilt=0 if medium in ('pixel','voxel') else scalar(obj.get('tilt'),-10 if medium=='pop' else -3,-14,8))


def timing(obj,row):
    # Accept flat scalars or director beat tables but never executable CSS.
    beats=obj.get('storyboard',obj.get('beats'))
    if isinstance(beats,dict):
        obj={**beats,**obj}
    elif isinstance(beats,list):
        for beat in beats[:8]:
            if isinstance(beat,dict):
                obj={**beat,**obj}
    for key in ('build','resolve','pulseMs'):
        if isinstance(obj.get(key),dict):
            obj[key]=obj[key].get('duration')
    return dict(build=round(scalar(obj.get('build'),1250,850,1480)),
                resolve=round(scalar(obj.get('resolve'),720,480,880)),
                ignition=scalar(obj.get('ignition'),.39,.32,.48),
                pulseMs=round(scalar(obj.get('pulseMs'),1560,940,2050)),
                direction=-1 if obj.get('direction') in (-1,'left') else 1,
                parts=[dict(i=0,action='trace')])


class RecomposeRequired(ValueError):
    """All compositions were rejected. A timing retry cannot fix this."""


def prove_or_rebuild(job,idea,rows,style,score,compiler):
    from .focus_design import choose_geometry
    root=job.folder
    avoided=[]
    try:
        while True:
            job.budget.check(job.cancel)
            try:
                return _final_proof(job,idea,rows,style,score,compiler)
            except RecomposeRequired as exc:
                if not job.budget.can_repair() or job.budget.remaining()<10:
                    raise
                job.budget.reserve(str(exc),cancel_check=job.cancel)
                avoided.extend(option[0] for _,_,option in job.print_choices)
                job.context['avoid_compositions']=avoided
                # Separate receipts: never overwrite the first construction.
                job.folder=root/('recompose-'+str(len(job.budget.repairs)))
                job.progress('repair',dict(preview=dict(job.preview),
                             public_summary='成片轮廓均未通过，保留字效与节奏，重构画面'))
                rows=job.context['layers']=choose_geometry(job,idea,style['medium'])
    finally:
        job.folder=root
        job.context.pop('avoid_compositions',None)


def _final_proof(job,idea,rows,style,score,compile_scene):
    """Check the actual composed pose (incl. accents) against composed history.

    The earlier study deliberately hides atmospheric and decorative furniture.
    Never rank its mask as if it were a finished title. Check the remaining
    proposals locally before asking the author for new artwork.
    """
    from .silhouette_check import inspect_frame
    from .atelier_review import STAMPS
    from .web_theme import theme_archive_html
    from ..rendering.renderer_service import LiveRendererSession,GLOBAL_RENDERER_SERVICE
    choices=getattr(job,'print_choices',None)
    if not choices:
        return compile_scene(idea,rows,style,score)
    root=job.folder/'silhouettes'
    record=json.loads((root/'checks.json').read_bytes())
    report=[]
    session=LiveRendererSession(GLOBAL_RENDERER_SERVICE)
    try:
        mode=style['medium']
        # If all proposed silhouettes collide with recent work, reinterpret the
        # SAME author-directed forms on a second axis, then apply the same veto.
        candidates=list(choices)
        for priority,index,option in choices:
            from .title_space import SPACES
            alternate=next(c for c in SPACES[mode] if c!=option[0].get('composition'))
            candidates.append((priority,index,[dict(option[0],arrangement='diagonal',composition=alternate)]))
        for _,index,option in candidates:
            job.budget.check(job.cancel)
            candidate=dict(style,atmosphere=dict(style['atmosphere'],seed=option[0]['seed']))
            try:
                doc=compile_scene(idea,option,candidate,score)
                session.live_set(theme_archive_html(doc.to_dict(),sample_text=job.context['text'],
                    duration_seconds=6.,auto_replay=False),width=1920,height=1080,timeout=12.)
                png=session.live_pause(cue_ms=1000*STAMPS[6],stage_ms=1000*STAMPS[6],timeout=5.)
                layout=option[0].get('arrangement','balanced')
                (root/f'proof-{index+1}-{layout}.png').write_bytes(png)
                check=inspect_frame(png,option,'crown',mode,peers=getattr(job,'peers',()))
            except (TypeError,ValueError,KeyError) as exc:
                report.append(dict(index=index+1,error=str(exc)[:200]))
                continue
            report.append(dict(index=index+1,arrangement=layout,flags=check['flags'],issues=check['issues'],
                               similarity=check['metrics'].get('nearest')))
            if check['flags']:
                job.progress('geometry',dict(preview=dict(job.preview),
                             public_summary='完整画面复查退回，改查本轮其余剪影'))
                continue
            job.context.update(layers=option,style=candidate,
                               selected_study=dict(index=index+1,name=record['attempts'][index]['name']))
            record.update(initial=record.get('initial',record['selected']),selected=index+1,proofs=report,arrangement=layout)
            (root/'checks.json').write_text(json.dumps(record,ensure_ascii=False),'utf8')
            return doc
    finally:
        session.close()
    record.update(proofs=report,selected=None)
    (root/'checks.json').write_text(json.dumps(record,ensure_ascii=False),'utf8')
    raise RecomposeRequired('完整画面均被退回，须改变主体、位置关系或轮廓。')


def design(job,idea,medium,saved=None):
    from .focus_design import choose_geometry
    from .precision_score import compile_scene
    from .title_art import read_skill
    from .atelier_direction import save_design
    job.context.update(idea=idea,language=medium)
    # Communicate the chosen form and its part-specific colour roles.
    brief=job.context.get('visual_brief',{})
    if brief.get('reference'):
        job.context['visual_priority']='以已核实的参考图为第一视觉依据，颜色只用于对应的部件，忽略无关 UI。'
    def unpack(obj,key):
        if not isinstance(obj,dict):
            raise ValueError('印版参数应为对象')
        nested=obj.get(key)
        return nested if isinstance(nested,dict) else obj
    job.preview.update(name=idea['name'],text=idea['design'])
    rows=job.context['layers']=choose_geometry(job,idea,medium,saved=saved)
    text=job.context['text']
    from .title_space import source_colors
    def lettering(obj):
        look=materials(unpack(obj,'style'),medium,text,getattr(job,'atmosphere_count',96),rows[0])
        return source_colors(look,job.context.get('visual_brief',{}),rows[0])
    look=job.context['style']=job.ask('lettering',GUIDES[medium]+'\n'+read_skill()+
        '\n按资料与选出的主物件设计色板和字。size 110至138 像素、spacing 2至12 像素、wind -1至1，必须为数字。返回扁平 JSON：titleFace、stress、spacing、tilt、size、wind 和五色 #RRGGBB。light 亮字、metal 中色、deep 暗边、energy 主光、accent 对比点色。点阵像素用 pixel，体素与工业街头只用 black。使用 visual_palette 的实测颜色且区分字、道具和环境的颜色，参照 reference 里的部件关系。仅填字段。',lettering)
    job.preview['colors']=[look[k] for k in KEYS]
    def arrange(obj):
        return timing(unpack(obj,'score'),rows[0])
    from .motion_choreography import guidance
    score=job.context['score']=job.ask('motion',guidance()+'\n'+'只回一个扁平对象，例如 {"build":1150,"resolve":670,"ignition":0.4,"pulseMs":1450,"direction":"right"}。绝不能给脚本、动画表或字符串代替数值。按蓄势 → 主物展开与文字冲击 → 材质运动 → 收束设计。build 850–1480ms、resolve 480–880ms、ignition .32–.48、pulseMs 940–2050、direction 为 left 或 right。数值不用单位。',arrange)
    doc=prove_or_rebuild(job,idea,rows,look,score,compile_scene)
    save_design(job,doc)
    return doc
