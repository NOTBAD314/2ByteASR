"""Public, bounded artwork vocabulary. No subject lookup or theme templates."""
from .precision_vector import vector_layers

GEOMETRY = """按构思画原创轮廓，返回 {"layers":[...]}，从后到前 1–24 层，仅全部为 path 时可到 32 层。复杂路径以少量清楚的轮廓为主，含装饰在内最多24条停留动作。先画清楚主形与内部留白，再用少量纹理与高光。禁止用重复数量代替设计。不必有环、宝石、翼刃、光核、金属或横线。可沿一段自绘的 S 曲线穿插疏密花丝，或把自制点阵裁成偏心弧面，在字的转折处留出负形。只用与构思相符的方案。
坐标以图心为(0,0)，x向右 y向下，建议范围 x±540 y±210。crown 图在字上，下面 y=145 起留给文字；bridge 中间嵌图，左右两侧给两个词，中间可用 x±225；halo 留出下部正文。
每层必有 kind。ink 线和 fill 面取 light/metal/deep/energy/accent/none，默认 light 线无填充；line 线宽1–9，opacity .1–1。可选 x,y 平移，angle 顺时针度，mirror 布尔值沿竖轴镜像，n 默认1为绕中心均分次数，累计≤96。r 半径2–540，inner 为内半径且小于r，width 半宽 .5–350。默认朝12点。按需选取，勿全用：
path 自由轮廓，用 d 写绝对 SVG M L Q C Z 路径；任一层可选 clip 写同样的闭合轮廓作裁切，坐标为该层平移旋转前的局部坐标。
filigree 回旋丝线，branch 分叉晶枝，ray 细长锐芒，以上用 r/inner/width。compound 复眼点阵，r 半径，pitch 点距6–70，可用 clip 塑造轮廓。matrix 任意点阵字或图标，bits 为等宽字符串数组，1点亮0留空，如 ["101","010","101"]，至多48列×20行，pitch 点距4–60，点色用 ink。阵列点阵不要超过400亮点。
另可用 arc 圆弧（sweep 角度1–350）、frame 转角框、prism 菱面、blade 长刃、fin 镂空尖叶。ticks 刻度、dial 刻度圈的 n 是刻度数12–84；flare 的 n 是尖角数，gem 的 n 是切面数3–12。"""
LETTERING = """按题材和图形决定配色与字形，返回扁平 JSON。必填五个#RRGGBB 色值 light 亮字、metal 中间色、energy 主色、accent 点睛、deep 暗轮廓，属性名不要求使用金属或发光。face 从 serif 宋体、black 黑体、slant 斜体、narrow 窄体、pixel 像素、sans 无衬线选择。layout 选 crown 字在图下、bridge 双词中间嵌图或 halo 图在字后。finish 选 ink 实色、silk 柔和渐变、metal 硬折光或 dots 透空点阵字。effects 数组默认 []，按构思选 aura 柔光、sparks 微粒、ray 水平光、core 中心光、sheen 字面掠光、echo 字影；不需要就留空。size 80–136，spacing 0–18，edge 1–6，tilt 倾角-16至16，angle 渐变角-70至140，zoom 图形大小0.85–1.2。"""
MOTION = """为图形和字设计一个有起因、接续和收束的事件，返回 {"build":入场毫秒800–1600,"resolve":退场毫秒400–1000,"entry":"rise/focus/slice/surge 选一","exit":"lift/collapse/cut/scatter 选一","textAt":正文入场比例0.18–0.52,"parts":[...]}。
每层一个对象，i 从0开始，at 为入场开始比例0–0.7，span 为所占比例0.18–0.8。action 选 trace 勾勒丝线、ignite 分层点亮、float 浮起、scale、spin、draw、fall、lift、blade、pulse。各层错开时点。阅读段保持主体和文字稳定，至少让一处细部可见地活动：float 局部轻浮或 ignite 明暗接力，也可选 turn 旋转角度或 pulse=true 轻微呼吸。避免整图转动或闪烁。drift 为微粒旋转角-90至90，仅在选择 sparks 时生效。"""


def art_skill():
    from ..runtime_paths import detect_install_root
    from .design_guidance import _document
    path = detect_install_root() / 'assets/design-skills/motion-art-direction/SKILL.md'
    stat = path.stat()
    data = _document(str(path), stat.st_mtime_ns, stat.st_size)
    return data.decode('utf8').replace('\r\n','\n').split('---\n',2)[-1].strip()


def _bounds(row):
    """Bounds of visible samples before translation, rotation and clipping."""
    import re
    kind = row['kind']
    if kind == 'matrix':
        bits = row['bits']
        pitch = row.get('pitch',12)
        points = [((x-(len(line)-1)/2)*pitch, (y-(len(bits)-1)/2)*pitch)
                  for y,line in enumerate(bits) for x,c in enumerate(line) if c=='1']
        pad = pitch*.35
    elif kind=='path':
        parts = re.findall(r'[A-Za-z]|[+-]?(?:\d+\.?\d*|\.\d+)',row['d'])
        sizes = dict(M=2,L=2,H=1,V=1,Q=4,T=2,C=6,S=4,A=7,Z=0)
        # free_path already checked commands and arities. Control points
        # bound Bezier curves, while arc flags and radii are not coordinates.
        points=[]
        i=0
        x=y=0
        while i < len(parts):
            if parts[i].isalpha():
                op=parts[i]
                i+=1
            cmd=op.upper()
            size=sizes[cmd]
            if not size:
                continue
            args=[float(t) for t in parts[i:i+size]]
            i+=size
            if cmd=='H':
                x=args[0]+(x if op.islower() else 0)
                points.append((x,y))
            elif cmd=='V':
                y=args[0]+(y if op.islower() else 0)
                points.append((x,y))
            else:
                if cmd=='A':
                    args=args[-2:]
                points.extend((u+(x if op.islower() else 0),v+(y if op.islower() else 0))
                              for u,v in zip(args[::2],args[1::2]))
                x,y=points[-1]
        pad=0
    else:
        r = row.get('r',120)
        return -r,-r,r,r
    xx,yy=zip(*points)
    return min(xx)-pad,min(yy)-pad,max(xx)+pad,max(yy)+pad


def validate_layers(rows):
    """Require a legible structural extent; copies and tiny marks add no votes."""
    _, features=vector_layers(rows,{k:'#ffffff' for k in ('light','metal','deep','energy','accent')})
    for row in rows:
        kind=row['kind']
        if row.get('opacity',1)<.16 or kind in ('ticks','dial','arc'):
            continue
        if row.get('ink','light')=='none' and (row.get('fill','none')=='none'
                or kind in ('filigree','branch','matrix','compound')):
            continue
        if kind=='matrix' and sum(line.count('1') for line in row['bits'])<3:
            continue
        if kind=='flare' and row.get('n',1)<3:
            continue
        left,top,right,bottom=_bounds(row)
        if 'clip' in row:
            x,y,r,b=_bounds(dict(kind='path',d=row['clip']))
            left,top,right,bottom=max(x,left),max(y,top),min(r,right),min(b,bottom)
        width,height=right-left,bottom-top
        if max(width,height)>=40 and min(width,height)>=2:
            return features
    raise ValueError('未见可辨的主体轮廓，请保留可见的主形并为它留出空间。')
