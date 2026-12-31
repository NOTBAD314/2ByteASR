"""Small, versioned authoring vocabulary; output is an ordinary portable theme.

The host expands components once. Preview, Studio and export consume that exact
source, never a second renderer or an autonomous component animation clock.
"""
import html
import math
import re

VERSION='caption-components-10'
OPTIONS={'layout':('compact','centered','editorial'),
         'frame':('double','corners','rules'),
         'lettering':('press','register','gradient'),
         'rhythm':('settle','slide','align')}
COLORS={'ink':'#F7F1DD','paper':'#202822','accent':'#D9CB85','edge':'#858D76'}


def normalize(value):
    if not isinstance(value,dict) or value.get('version')!=1:
        raise ValueError('components需要version=1')
    unknown=set(value)-{'version',*OPTIONS,*COLORS,'fontSize','fontFamily','emphasis','buildMs','resolveMs'}
    if unknown:raise ValueError('不支持的文字组件参数：'+','.join(sorted(unknown)))
    result={'version':1}
    for key,choices in OPTIONS.items():
        selected=value.get(key,choices[0])
        if selected not in choices:raise ValueError('不支持组件'+key+': '+str(selected))
        result[key]=selected
    for key,default in COLORS.items():
        color=value.get(key,default)
        if not isinstance(color,str) or not re.fullmatch('#[0-9A-Fa-f]{6}',color):raise ValueError(key+'需要#RRGGBB')
        result[key]=color
    for key,default,lo,hi in [('fontSize',72,40,100),('buildMs',480,180,650),('resolveMs',280,120,400)]:
        number=value.get(key,default)
        if type(number) not in (int,float) or not math.isfinite(number) or not lo<=number<=hi:raise ValueError(key+'超出组件范围')
        result[key]=number
    from .web_theme_fonts import FONT_FILES
    family=value.get('fontFamily','Source Han Sans SC Heavy')
    if family not in FONT_FILES:raise ValueError('组件字体未打包：'+str(family))
    result['fontFamily']=family
    emphasis=value.get('emphasis',[])
    if not isinstance(emphasis,list) or len(emphasis)>4 or any(not isinstance(t,str) or not 1<=len(t)<=24 or '|' in t for t in emphasis):
        raise ValueError('emphasis需要最多4个真实重点字组')
    result['emphasis']=emphasis
    return result


def compose(value):
    if isinstance(value,dict) and value.get('version')==12:
        from .caption_templates import compose as templates
        return templates(value)
    if isinstance(value,dict) and value.get('version')==11:
        from .caption_kits import compose as kits
        return kits(value)
    if isinstance(value,dict) and value.get('version')==10:
        from .pixel_motion import readable_noita_motion
        return readable_noita_motion(value)
    if isinstance(value,dict) and value.get('version')==9:
        from .pixel_motion import noita_motion
        return noita_motion(value)
    if isinstance(value,dict) and value.get('version')==8:
        from .caption_noita import compose as noita
        return noita(value)
    if isinstance(value,dict) and value.get('version')==7:
        from .caption_ice import compose as ice
        return ice(value)
    if isinstance(value,dict) and value.get('version')==6:
        from .caption_ice_legacy import compose as ice
        return ice(value)
    if isinstance(value,dict) and value.get('version')==5:
        from .caption_living_motion import compose as living
        return living(value)
    if isinstance(value,dict) and value.get('version')==4:
        from .caption_type_effects import compose as type_effects
        return type_effects(value)
    if isinstance(value,dict) and value.get('version')==3:
        from .caption_card_ui import compose as card_ui
        return card_ui(value)
    if isinstance(value,dict) and value.get('version')==2:
        from .caption_surfaces import compose as surfaces
        return surfaces(value)
    c=normalize(value)
    markup=('<div class="cap-layout"><div class="cap-body">'
        '<div class="cap-surface" aria-hidden="true"></div>'
        '<div class="cap-edge" aria-hidden="true"></div>'
        '<div class="cap-type" data-semantic-text="true" data-emphasis="'
        +html.escape('|'.join(c['emphasis']),quote=True)+'">{{words}}</div></div></div>')
    css='''
.cap-layout{position:absolute;left:5%;right:5%;bottom:10%;display:flex;justify-content:center;font-family:var(--wt-font);font-size:var(--wt-size)}
.cap-body{position:relative;width:max-content;max-width:92%;padding:.17em .42em .21em;box-sizing:border-box}
.cap-surface{position:absolute;inset:0;background:var(--cap-paper);border-radius:.04em;box-shadow:0 .04em .08em #00000055}
.cap-edge{position:absolute;inset:0;border:.018em solid var(--cap-edge);border-radius:.04em}
.cap-type{position:relative;color:var(--cap-ink);font-family:var(--wt-font);font-size:var(--wt-size);font-weight:var(--wt-weight);line-height:1.3;text-align:center;letter-spacing:.012em}
.cap-type .wt-w{display:inline-block;white-space:pre}
.cap-type .wt-focus{display:inline-block;max-width:100%;vertical-align:baseline;background:var(--cap-accent);color:var(--cap-paper);box-decoration-break:clone;-webkit-box-decoration-break:clone}
'''
    # Local author variables stay static. Only two explicit motion variables
    # are allowed by MotionSpec; no host placement/font variables are exposed.
    css=('.cap-body{--cap-ink:'+c['ink']+';--cap-paper:'+c['paper']+';--cap-accent:'+c['accent']+';--cap-edge:'+c['edge']+'}\n')+css
    css+={'compact':'','centered':'.cap-body{padding:.24em .62em;max-width:78%}',
          'editorial':'.cap-layout{justify-content:flex-start;left:12%;right:8%}.cap-body{padding:.15em .5em .25em}.cap-type{text-align:left}'}[c['layout']]
    css+={'double':'.cap-edge:after{content:"";position:absolute;inset:.055em;border:.01em solid var(--cap-edge);opacity:.55}',
          'corners':'.cap-edge{border-left-width:.075em;border-right-width:.075em;border-top-color:transparent;border-bottom-color:transparent}.cap-surface{border-top:.012em solid var(--cap-edge);border-bottom:.012em solid var(--cap-edge)}',
          'rules':'.cap-edge{border:0;border-top:.022em solid var(--cap-accent);border-bottom:.012em solid var(--cap-edge);inset:-.045em .08em}'}[c['frame']]
    css+={'press':'.cap-type .wt-w{-webkit-text-stroke:.009em var(--cap-ink);text-shadow:0 .023em 0 #000000,0 -.011em 0 #FFFFFF60}.cap-type .wt-focus .wt-w{-webkit-text-stroke:0;text-shadow:0 .014em 0 #FFFFFF55}',
          'register':'.cap-type .wt-w{text-shadow:.018em .025em 0 var(--cap-accent),-.01em -.009em 0 #000000}.cap-type .wt-focus .wt-w{text-shadow:.018em .015em 0 #FFFFFF55}',
          'gradient':'.cap-type .wt-w{background:linear-gradient(165deg,var(--cap-ink) 25%,var(--cap-accent) 100%);background-clip:text;-webkit-background-clip:text;color:transparent;-webkit-text-fill-color:transparent;filter:drop-shadow(0 .023em .008em #000000)}.cap-type .wt-focus .wt-w{background:none;color:var(--cap-paper);-webkit-text-fill-color:var(--cap-paper);filter:none}'}[c['lettering']]
    tracks=[]
    def move(selector,phase,start,end,before,after,ease='power2.out',**extra):
        tracks.append(dict(selector=selector,phase=phase,start=start,end=end,ease=ease,**{'from':before,'to':after},**extra))
    move('.cap-surface','build',0,.68,dict(y=8,scaleY=.78,opacity=0),dict(y=0,scaleY=1,opacity=1))
    move('.cap-edge','build',.08,.8,dict(scaleX=.9,opacity=0),dict(scaleX=1,opacity=1))
    shift={'settle':dict(y=16),'slide':dict(x=-18),'align':dict(y=9,scaleY=.9)}[c['rhythm']]
    resting={key:1 if key.startswith('scale') else 0 for key in shift}
    move('.cap-type .wt-w','build',.18,1,dict(shift,opacity=0),dict(resting,opacity=1),
         stagger=dict(amountMs=140,groupSize=2,order='center' if c['rhythm']=='align' else 'forward'))
    # Optional semantic emphasis disappears harmlessly when a later cue has no match.
    move('.cap-type .wt-focus','build',.35,.95,dict(opacity=0),dict(opacity=1),optional=True)
    move('.cap-type .wt-w','resolve',0,.76,dict(y=0,opacity=1),dict(y=-9,opacity=0),'power2.in',
         stagger=dict(amountMs=60,groupSize=3,order='reverse'))
    move('.cap-type .wt-focus','resolve',0,.76,dict(opacity=1),dict(opacity=0),'power2.in',optional=True)
    move('.cap-edge','resolve',.35,.88,dict(scaleX=1,opacity=1),dict(scaleX=.94,opacity=0),'power2.in')
    move('.cap-surface','resolve',.4,.94,dict(y=0,scaleY=1,opacity=1),dict(y=5,scaleY=.85,opacity=0),'power2.in')
    return dict(cueHtml=markup,cueCss=css,stageHtml='',stageCss='',
        appearance=dict(fontFamily=c['fontFamily'],fontSize=c['fontSize'],fontWeight=900 if 'Heavy' in c['fontFamily'] else 500 if 'Source Han' in c['fontFamily'] else 400),
        palette=dict(primary=c['accent'],text=c['ink']),
        motionSpec=dict(version=2,runtime='gsap',buildMs=c['buildMs'],resolveMs=c['resolveMs'],tracks=tracks))


def capability_text():
    """Every built-in component, named by how it looks and moves. The author picks by need; no subject has its own."""
    from .caption_kits import ENERGIES, KAI, KITS, MOTIONS, _SPEC
    from .caption_templates import INTENSITIES, _DESC
    templates = '\n'.join(f'- {name}：{_DESC[name]}' for name in _DESC)
    kits = '\n'.join(f'- {name}：{_SPEC[name][0]}（默认字体 {_SPEC[name][2]}）' for name in KITS)
    return f'''可选组件：六种现成的做法，和题材无关，地位相同。先想这句话在这个题目里应该长成什么样，再挑最接近的一种，配色、字体、重点和动作由你定。用户点名哪一种就用哪一种。几个候选要在结构、字面和动作上拉开，各用不同的做法，不只换颜色。
写法：交付只写 components 一个对象，HTML/CSS/STAGE_CSS 留空，宿主展开成同一份源码供预览、采用和导出。version 与标了“必填”的项之外都可省略，省略就用设计好的默认值。选项只写英文 ID。颜色一律 #RRGGBB，文字色与底色高反差，最抢眼的颜色用量最少，题目有公认配色时用它的配色。fontFamily 写已打包的字体名。emphasis 摘录字幕原文里连续出现的 1 至 2 组重点字（每组 2 至 4 字），不要改字；没有重点字时画面仍然完整。
1. 动态模板 {{version:12,template:必填,intensity:{'|'.join(INTENSITIES)},seed:0..999999,palette:{{ink:文字,base:框底,accent:框线与反白}},fontFamily,fontSize:44..96,emphasis}}，进场、停留和退场已编排好：
{templates}
2. 设计套件 {{version:11,kit:必填,palette:{{ink:文字,base:底或描边深色,accent:主强调,accent2:第二强调}},fontFamily:也可写"{KAI}",fontSize:40..110,emphasis,motion:{'|'.join(MOTIONS)},energy:{'|'.join(ENERGIES)},tilt:-6..6,buildMs:200..800,resolveMs:120..500}}。motion 写 native 用套件自带的进退场，或换成 pop 逐字弹出、rise 上浮、type 打字、drop 掉落回弹、fade 淡入；energy 从克制、有呼吸到带冲击；tilt 给俏皮的款式：
{kits}
3. 阶梯像素字牌 {{version:10,direction:tablet厚石板带刻线|scroll焦边卷纸|reaction薄牌旁立一只小玻璃瓶|warning缺口警示牌,entryEffect/exitEffect:alchemy小方点成簇聚拢与散开|mineral方块归位与坠落|sigil从两侧锚点召回与收走,fontSize:44..88,fontFamily,ink/paper/accent/edge,emphasis,intensity:0..2,seed,blockSize:6..64,buildMs:420..620,resolveMs:320..500}}。实心点阵字压在切角的阶梯暗底上，边上有细刻纹和几粒碎光，框、字、小物件先后成形。默认字体 Cubic 11。
4. 冰晶与磨砂玻璃分片 {{version:7,geometry:shelf厚台|facet切面,frost:rime细霜|snow积雪,lettering:carved刻入|clear通透,motion:crystallize凝结|lock扣合,wiggle:off|weak|medium|strong,wiggleSeed,fontSize:40..100,fontFamily,ink/paper/accent/edge,emphasis,buildMs:180..650,resolveMs:120..400}}。一块有厚边、内部切面和前壳的半透明体，由十二片短距归位拼成，停住时整体轻颤并有一处反光，退出沿裂线带着字分开。
5. 卡牌与印刷叠层 {{version:5,structure:seal层叠效果框|table宽肩牌匾|legend叠层封套,surface:paper纸墨|felt织物压纹|foil边缘刻纹,lettering:pressed压印|enamel厚字|silver银墨,keyword:mult暖红底|chip蓝底|sticker紫底,labels:必填，两枚角签的短词["",""],motion:deal扣牌|press压合|sleeve入套,typeEffect:crt屏幕细横纹|score双色厚字|foil虹彩反光,transition:crt亮线展开再压线熄灭|score冲击回弹锁定|foil双向遮罩开合,fontSize:40..100,fontFamily,ink/paper/accent/edge,emphasis,buildMs:180..650,resolveMs:120..400}}。外壳、阅读窗和扣在框边的两枚角签，各轴可任意组合。keyword 是重点字的底色；labels 每个 12 字以内，写和这个题目有关的短词，写空字符串就不显示那一枚。
6. 克制印刷底板 {{version:2,geometry:inset内嵌|chamfer斜角|capsule弧角,surface:print印刷纹理|duotone分区|glass局部半透,border:registration套色边|rails上下色轨|prism折射色边,lettering:intaglio压印|offset定向厚度|spectral渐变反射,motion:stamp扣合压印|relay色轨带动文字|refract轮廓反光收齐,fontSize:40..100,fontFamily,ink/paper/accent/edge,emphasis,buildMs:180..650,resolveMs:120..400}}。一块随文字伸缩的薄底板，适合安静的条幅。'''
