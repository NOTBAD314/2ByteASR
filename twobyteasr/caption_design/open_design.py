"""Ask for one caption design and read the answers.

The subject decides what is drawn and the author decides how: every drawing technique, face, colour, particle and
pace is open to every subject, and no word in the request switches a template on. The program keeps three things:
the picture can be drawn, the words can be read, and the design still works when the words change.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math
import re

from .draft_numbers import tame_layer, tame_layers, tame_score, tame_style, part_index
from .drawing_tools import FIELDS, KINDS as TOOLS
from .open_scene import ACTIONS, EFFECTS, ENTRY, EXIT, FEEL, FINISH, GLOW, PLATE, ROLES, readable
from .precision_geometry import DEFAULTS as ASSEMBLIES

LANGUAGE = 'free'
VECTORS = ('path', 'ray', 'blade', 'prism', 'branch', 'filigree', 'fin', 'arc', 'frame', 'flare', 'gem', 'ticks', 'dial', 'matrix', 'compound')
KINDS = {*VECTORS, *TOOLS, *ASSEMBLIES}
FIELD = {*('kind role x y r width inner angle line n ink fill opacity d sweep mirror pitch gap mesh bits brow hand tines falloff curl rake cut '
           'asym antenna taper reach offset notch splay gradient gradientAngle gradientAlpha bevel clip precision').split(),
         *(name for names in FIELDS.values() for name in names)}
LOOK = {*ROLES, 'face', 'titleFace', 'stress', 'layout', 'finish', 'plate', 'glow', 'edge', 'tilt', 'angle', 'zoom', 'spacing', 'size', 'effects',
        'atmosphere', 'amount', 'wind'}
MOVES = {'at', 'span', 'action', 'turn', 'pulse'}
TIMES = {'build', 'resolve', 'entry', 'exit', 'feel', 'textAt', 'pulseMs', 'launch'}
STYLE_RANGE = {'size': (56, 150), 'edge': (0, 7), 'stress': (0, 8)}
SCORE_RANGE = {'build': (120, 1600), 'resolve': (80, 1000), 'textAt': (0, .6), 'pulseMs': (500, 4000)}
PARTICLES = ('off', 'dust', 'snow', 'signal', 'embers', 'ink', 'pixel', 'voxel', 'tide', 'pop')
AMOUNT = {'few': .35, 'some': .7, 'many': 1.}
MOST = 10               # layers in one design: what the motion budget carries with every effect switched on
ALIKE = .94             # another draft of the same request with this much in common is not a second idea

TASTE = """先想清楚：看到这个题目，观众一眼就能认出的是什么？可以是一件东西、一个动作、一片环境、一种纹样，也可以只是字本身的写法。画那个。
画什么、用哪种画法、配什么颜色和字体，都从这个题目和用户的话里来。用户说要什么、不要什么，以用户为准；参考资料里有的特征优先用，资料里没有的就按常识画，不要写成查证过的事实。
好看的标准：一个主角，其余给它让位；缩到手机大小仍认得出；形状有疏有密，留得出空白；颜色有主有次。
字幕的标准：字面清楚，字和图不抢同一块地方；字会被换成别的句子，图形不依赖某一个字或字数；进场、停留、退场都有交代，停留时安静好读。"""

_DRAW = """用紧凑 JSON，省略默认值和说明。优先用少量轮廓和可重复的画法，像素画按物件大小裁掉空行空列。把细节留给主角。
每份 1–10 层，从后往前排，主角那层写 "role":"focus"。坐标以图心为 (0,0)，x 向右 y 向下，画面约 x±520、y −200 到 110，字在图形下方；想让图在字后面铺开也可以，y 用到 ±200。主角一般高 130–290、宽 200–700。
颜色只写色名：light、metal、deep、energy、accent，之后你再给这五个名字定颜色。fill 是面，ink 是线，line 是线粗，opacity 是透明度，gradient 可写 2–4 个色名做渐变（gradientAngle 角度）。通用位置：x、y 平移，angle 旋转度数。

每层的 kind 是一种画法。任何题材都能用任何画法，可以混用，画成什么由你定：
path 自由轮廓：d 写 SVG 路径（M L H V Q C S A Z，500 字符内）；mirror=true 沿竖轴复制另一半。大多数物件、人影、山形、叶子、边框用它。
pixels 像素画：rows 是一行行字符串，一个字符一格，l m d e a 是五个色名的首字母，大写是同色暗面，. 是空，最多 48×32 格；自动描一圈深色边，不要就写 rim=false。
blocks 立体方块：map 是俯视高度图（每格 1–9 层，. 是空，最多 9×9 格），paint 同样大小写每格顶面的颜色字母，side 写侧面的颜色字母。
brush 笔画：strokes 是几笔，每笔 2–9 个 [x,y,半宽] 点；dry 0–1 飞白多少，wash 0–1 晕开多少，ink 色名。
print 剪纸、套色印刷：d 同 path，fill 面色，under 错开的底色，shift [右移,下移]，dots 网点的色名。
flow 水、烟、风、丝带：lines 是几条 2–9 个 [x,y] 点的线，width 半宽，n 每条并排几股（1–5），gap 间距，ink 主色，glow 高光色名。
matrix 点阵字或图标：bits 是等宽的 01 字符串，pitch 点距。compound 圆形点阵：r、pitch。
ray 尖芒、blade 长刃、prism 菱片、branch 枝杈、filigree 卷丝、fin 叶片：从中心朝上长，r 外端、inner 内端、width 半宽，n 绕中心几份。
arc 圆弧（r、sweep 角度，inner 为内径时是环）、flare 多角星（n 个角）、gem 切面（n 面）、frame 转角框、ticks 刻度圈、dial 刻度盘。
scroll 卷草、vault 拱窗、crystal 雪晶、lattice 花格、visor 护目镜、chronograph 计时盘：成套图案，r 半高、width 半宽。"""

SKETCH = ('画图形。只返回 {"studies":[{"name":"短名","layers":[…]},{"name":"短名","layers":[…]}]}，'
          '两份构图不同的稿子，把更好的放前面。两稿合用一次回复，确保第二稿和最外层括号都写完。\n' + _DRAW)
SHORT_SKETCH = ('上次的图层超出回复长度。只交一份主稿，最多五层，保留主角，每层只写必要字段。'
                '只返回 {"studies":[{"name":"短名","layers":[…]}]}。\n' + _DRAW)

LETTERING = """给字和颜色定样子。只返回一个扁平的 JSON 对象。
五种颜色都写 #RRGGBB，会照你写的用。light 是主字颜色，深色浅色都行；deep 是贴着字的描边和底影，要和主字拉得开（浅底深字就让 deep 浅、light 深）；energy 是图形主色，metal 是第二色，accent 是点缀。柔和、低饱和、高对比、黑白都可以。
titleFace 从下面的选字说明里挑，或用 serif 宋体、black 粗黑、sans 黑体、slant 斜体、narrow 窄体、pixel 像素字；stress 是要放大的第几个字，不需要就写 0。
layout：crown 字在图下方，halo 图在字后面，bridge 正好两个词时图夹在中间。
finish 字面：plain 纯色、gradient 双色渐变、metal 金属反光、glass 透亮、dots 网点、dry 干笔飞白、step 硬边厚字、offset 错版套色。
plate 字底：none 没有、bar 方条、soft 圆角条、slant 斜切条、step 像素台阶边；字底用 deep 的颜色。
glow 光：none 没有、soft 柔光、beam 一束扫光、scan 仪表读数光。effects 可选 sheen 字面掠光、echo 残影、sparks 微粒，不需要就写 []。
atmosphere 空中的粒子：off、dust 微尘、snow 雪、signal 电弧、embers 火星、ink 墨点、pixel 像素粒、voxel 方块碎屑、tide 气泡水光、pop 碎纸色块；amount 写 few、some 或 many；wind −1 到 1。安静的题材写 off 就好。
size 字号 56–150，spacing 字距 −3–25，edge 描边 0–7，tilt 倾斜 −18–18，zoom 图形大小 .65–1.24。"""

MOTION = """编排动作。只返回 {"build":700,"resolve":400,"feel":"soft","entry":"rise","exit":"fade","textAt":0.25,"parts":[{"i":0,"action":"draw","at":0,"span":0.5}]}。
build 进场、resolve 退场都是毫秒，照题目的性子定：干脆的 160–400，普通的 400–800，舒展的 800–1500。字幕很短时程序会按比例收短，并留出一段不动的时间给人读，所以不用为短句另外打算。
feel 手感：snap 急停、soft 顺滑、bounce 弹一下、step 一格一格。
entry 字怎么来：slice 斜切滑入、surge 由大收拢、rise 升起、focus 由窄展开、drop 落下、type 逐字出现、wipe 抹开、fade 淡入。
exit 字怎么走：collapse 收窄、cut 切断、scatter 散开、lift 上升、drop 落下、wipe 抹去、fade 淡出。
textAt 是字在进场里开始的位置（0–.6）。parts 每层一项：i 是层号，at 开始（0–.7），span 用多长（.15–1）；action 选 draw 描画、scale 放大、spin 转入、fall 落下、lift 升起、float 浮起后轻轻起伏、blade 展开、ignite 点亮、pulse 收拢；turn 是停留时慢慢转的度数，pulse=true 是停留时明暗呼吸，都可以不写。
进场先图后字或图字一起，动作有先后；停留时最多一两处在动；退场和进场呼应。"""

PATCH = """只改需要改的地方，其余原样保留。只返回 {"patch":[{"target":"L1","set":{"属性":新值}}]}，一次 1–4 项，每个目标一项。
target 是图层 id 时可改它的形状、位置、颜色名和动作（action、at、span、turn、pulse）；"set":{"remove":true} 去掉这一层；换画法就去掉旧层再加新层。
target 是 "add" 时 set 写一个完整的新图层（要有 kind）。target 是 "lettering" 时改字和颜色；target 是 "timing" 时改 build、resolve、feel、entry、exit、textAt。"""


def is_open(style):
    return isinstance(style, dict) and bool(style.get('open'))


def _shorthand(row):
    """Spellings that mean the same thing, read before the validators see them."""
    row = dict(row)
    for name in KINDS:
        nested = row.get(name)
        if isinstance(nested, dict):
            row.update({k: v for k, v in nested.items() if k not in row})
            row.setdefault('kind', name)
    if isinstance(row.get('path'), str):
        row.setdefault('d', row['path'])
    if 'rays' in row or 'strokes' in row and row.get('kind') == 'path':
        from .focus_design import _pen, _polar_pen      # the pen notation of drafts saved before 2027
        row['d'] = _pen(_polar_pen(row) if 'rays' in row else row.pop('strokes'))
        row['kind'] = 'path'
    if 'kind' not in row:
        row['kind'] = next((kind for kind, key in (('path', 'd'), ('pixels', 'rows'), ('blocks', 'map'), ('brush', 'strokes'),
                                                   ('flow', 'lines'), ('matrix', 'bits')) if key in row), None)
    if row.get('line') in ROLES:
        row.setdefault('ink', row.pop('line'))
    if 'r' not in row and row.get('kind') not in ('path', *TOOLS):
        size = row.get('radius', row.get('height'))
        if size is not None:
            row['r'] = size
    return row


def _colours(row):
    kind = row['kind']
    for key in ('ink', 'fill'):
        if key in row and row[key] not in (*ROLES, 'none'):
            del row[key]
    if kind == 'path':
        closed = str(row.get('d', '')).strip().lower().endswith('z')
        if closed and 'fill' not in row and 'gradient' not in row and 'ink' not in row:
            row.update(fill='energy', ink='none')
        elif row.get('fill', 'none') == 'none' and row.get('ink') == 'none' and 'gradient' not in row:
            row['ink'] = 'light'
        row.setdefault('ink', 'none' if row.get('fill', 'none') != 'none' or 'gradient' in row else 'light')
    elif kind == 'print' and row.get('ink', 'none') == 'none':
        row['ink'] = row.get('fill', 'energy') if row.get('fill', 'energy') != 'none' else 'energy'
    if 'gradient' in row:
        stops = [s for s in row['gradient'] if s in ROLES] if isinstance(row['gradient'], list) else []
        if len(stops) < 2:
            del row['gradient']
            row.pop('gradientAlpha', None)
            row['fill'] = stops[0] if stops else 'energy'
        elif stops[:4] != row['gradient']:
            row['gradient'] = stops[:4]
            row.pop('gradientAlpha', None)
    return row


def read_layer(data, notes=None):
    if not isinstance(data, dict):
        raise ValueError('图层需要对象')
    row = _shorthand(data)
    if row['kind'] not in KINDS:
        raise ValueError(f'没有 {str(row["kind"])[:20]} 这种画法，请从清单里选')
    row = {k: v for k, v in row.items() if k in FIELD}
    if row['kind'] in ASSEMBLIES:
        from .atelier_direction import _layer
        row = _layer(row)
    else:
        row = tame_layer(row, notes)
    return _colours(row)


def read_layers(rows, notes=None, parts=None):
    """The layers of one study: any mix of techniques, one of them the subject.

    With ``parts`` (the movements of a whole answer) it returns ``(layers, parts)``: a layer that leaves takes its
    own movement along, and the others keep theirs."""
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError('缺少图层')
    if len(rows) > MOST:
        kept = sorted(sorted(range(len(rows)), key=lambda i: rows[i].get('role') != 'focus')[:MOST])
        if notes is not None:
            notes.append(dict(path='layers', given=len(rows), used=MOST))
        where, total = {old: new for new, old in enumerate(kept)}, len(rows)
        rows = [rows[i] for i in kept]
        if isinstance(parts, list):
            named = [(part_index(p, n, total), p) for n, p in enumerate(parts) if isinstance(p, dict)]
            parts = [dict({k: v for k, v in p.items() if k != 'layer'}, i=where[old]) for old, p in named if old in where]
    rows, acted = tame_layers([_shorthand(r) for r in rows], parts, notes, one_subject=True)
    rows = [read_layer(r, notes) for r in rows]
    subject = next((r for r in rows if r.get('role') == 'focus'), None) or next(
        (r for r in rows if r['kind'] not in ('arc', 'ticks')), rows[0])
    rows = [dict(r, role='focus' if r is subject else 'accent', id=f'L{i+1}') for i, r in enumerate(rows)]
    rows = _fit_brush_detail(rows, notes)
    return rows if parts is None else (rows, acted)


def _fit_brush_detail(rows, notes):
    """Retain strokes, washes, colours and layer indices. Each dry gap adds a separate outline."""
    from .precision_language import validate_layers
    from .precision_vector import VectorBudgetExceeded
    try:
        validate_layers(rows)
        return rows
    except VectorBudgetExceeded:
        brushes = {i: row.get('dry', .45) for i, row in enumerate(rows) if row['kind'] == 'brush'}
        for limit in (.5, .3, .15, .05):
            changes = {i: v for i, v in brushes.items() if type(v) in (int, float) and v > limit}
            if not changes:
                continue
            fitted = [dict(row, dry=limit) if i in changes else row for i, row in enumerate(rows)]
            try:
                validate_layers(fitted)
            except VectorBudgetExceeded:
                continue
            if notes is not None:
                notes.extend(dict(path=f'layers[{i}].dry', given=v, used=limit) for i, v in changes.items())
            return fitted
        raise


def _face(value, text):
    """The face the author chose. Another one only when it cannot write this sentence at all."""
    from .precision_paint import FACES
    from .title_fonts import KEYS, family_for
    key = value.get('titleFace') or value.get('face')
    if key not in FACES:
        key = value.get('face') if value.get('face') in FACES else 'sans'
    if key in KEYS:
        try:
            family = family_for(key, text)
        except ValueError:
            return value.get('face') if value.get('face') in FACES and value.get('face') not in KEYS else 'sans'
        key = next((k for k, v in FACES.items() if v == family), key)
    return key


def _cannot_write(text):
    """Title faces that lack a character of this sentence, or are not on this computer. The author is told before choosing."""
    from .title_fonts import KEYS, family_for
    out = []
    for key, family in KEYS.items():
        try:
            if family_for(key, text) != family:
                out.append(key)
        except ValueError:
            out.append(key)
    return out


def _particles(context, value, style, cap):
    subject = context.get('subject', '')
    given = value.get('atmosphere')
    given = given if isinstance(given, dict) else dict(mode=given)
    mode = given.get('mode', given.get('type'))
    if mode not in PARTICLES:
        mode = 'off'
    if re.search(r'(?:无|不要|不用|去掉|关闭|没有)粒子|no particles', subject, re.I):
        mode = 'off'
    cap = cap if cap in (0, 48, 96, 156) else 96
    share = AMOUNT.get(given.get('amount', value.get('amount')), AMOUNT['some'])
    count = round(cap*share) if mode != 'off' else 0
    wind = given.get('wind', value.get('wind', .2))
    wind = min(1, max(-1, wind)) if type(wind) in (int, float) and math.isfinite(wind) else .2
    from .open_scene import luminance
    snow = style['light'] if luminance(style['light']) > .5 else '#FFFFFF'
    return dict(mode=mode if count else 'off', count=count, seed=int(hashlib.sha256(subject.encode()).hexdigest()[:7], 16), wind=wind,
                color=snow if mode == 'snow' else style['energy'], accent=style['accent'])


def _long_hex(color):
    if isinstance(color, str) and re.fullmatch('#[a-fA-F0-9]{3}', color):
        return '#'+''.join(c*2 for c in color[1:])
    return color


def read_style(value, rows, context, cap=96, notes=None, base=None):
    """The author's look. Only an edge its letters cannot be read against is moved."""
    value = value.get('style', value) if isinstance(value.get('style', value), dict) else value
    value = tame_style(value, notes, STYLE_RANGE)
    palette = value.get('colors')
    if isinstance(palette, dict):
        for key in ROLES:
            if key in palette:
                if key in value and str(_long_hex(value[key])).casefold() != str(_long_hex(palette[key])).casefold():
                    raise ValueError(f'色板和字形的 {key} 颜色不一致')
                value.setdefault(key, palette[key])
    for key in ROLES:
        value[key] = _long_hex(value.get(key))
        if not isinstance(value.get(key), str) or not re.fullmatch('#[a-fA-F0-9]{6}', value[key]):
            raise ValueError('五种颜色 light、metal、deep、energy、accent 都要写成 #RRGGBB')
    from .precision_paint import FACES
    text = context.get('text', '')
    style = dict({k: value[k] for k in ROLES}, open=1, craft=True, face=_face(value, text))
    for key, allowed, usual in (('layout', ('bridge', 'crown', 'halo'), 'crown'), ('finish', FINISH, 'plain'),
                                ('plate', PLATE, 'none'), ('glow', GLOW, 'none')):
        given = {'silk': 'gradient', 'ink': 'plain'}.get(str(value.get(key)), value.get(key))
        style[key] = given if given in allowed else usual
    if style['layout'] == 'bridge' and len(text.split()) != 2:
        style['layout'] = 'crown'
    for key, usual in (('size', 100), ('spacing', 4), ('edge', 3), ('tilt', 0), ('zoom', 1), ('angle', 75)):
        style[key] = value.get(key, usual)
    effects = value.get('effects')
    style['effects'] = [e for e in EFFECTS if e in effects] if isinstance(effects, list) else []
    stress = value.get('stress')
    style['stress'] = stress if type(stress) is int and 1 <= stress <= min(8, len(''.join(text.split()))) else 0
    style['atmosphere'] = _particles(context, value, style, cap)
    if not value.get('glow') and isinstance(effects, list):       # the words older drafts used for light
        style['glow'] = 'beam' if {'ray', 'core'} & set(map(str, effects)) else 'soft' if 'aura' in effects else 'none'
    asked = value.get('titleFace') or value.get('face')
    if notes is not None and asked in FACES and style['face'] != asked:
        notes.append(dict(path='style.titleFace', given=asked, used=style['face']))
    kept = readable(style)
    if notes is not None:
        for key in ('deep', 'edge'):
            if kept[key] != style[key]:
                notes.append(dict(path='style.'+key, given=style[key], used=kept[key]))
    from .open_scene import stage
    stage(rows, kept)
    return kept


def read_score(value, rows, notes=None):
    value = value.get('score', value) if isinstance(value.get('score', value), dict) else value
    value = tame_score(value, notes, len(rows), SCORE_RANGE)
    parts = {}
    for n, part in enumerate(value.get('parts') if isinstance(value.get('parts'), list) else ()):
        if not isinstance(part, dict):
            continue
        i = part.get('i', part.get('layer', n))
        if isinstance(i, str) and re.fullmatch(r'L\d+', i):
            i = int(i[1:])-1
        if type(i) is int and 0 <= i < len(rows):
            parts.setdefault(i, part)
    timed = []
    for i, row in enumerate(rows):
        part = parts.get(i, {})
        action = part.get('action')
        if action == 'trace' or action not in ACTIONS:
            action = 'draw' if action == 'trace' or row['kind'] in ('path', 'brush', 'flow', 'arc', 'branch', 'filigree') else 'scale'
        timed.append(dict(i=i, action=action, at=min(.7, max(0, part.get('at', min(.4, .12*i)))),
                          span=min(1, max(.15, part.get('span', .5))), turn=min(720, max(-720, part.get('turn', 0))), pulse=part.get('pulse') is True))
    entry = {'slash': 'slice', 'pop': 'surge', 'grow': 'surge'}.get(value.get('entry'), value.get('entry'))
    return dict(build=value.get('build', 700), resolve=value.get('resolve', 420), pulseMs=value.get('pulseMs', 1500),
                feel=value.get('feel') if value.get('feel') in FEEL else 'soft', entry=entry if entry in ENTRY else 'fade',
                exit=value.get('exit') if value.get('exit') in EXIT else 'fade', textAt=min(.6, max(0, value.get('textAt', .3))),
                launch=value.get('launch') if value.get('launch') in ('project', 'veil', 'slash') else None, parts=timed)


def compile_work(idea, rows, style, score):
    from .precision_score import compile_scene
    return compile_scene(idea, rows, style, score)


NEUTRAL = dict(light='#FFFFFF', metal='#8FA0B5', deep='#10141C', energy='#5FB4D8', accent='#F2B84B')


def choose_layers(job, idea, answer):
    """The author's first study that can be drawn and seen. Likeness only decides between two good ones."""
    from ..rendering.renderer_service import GLOBAL_RENDERER_SERVICE, LiveRendererSession
    from .focus_design import _sketch, thumbnail
    from .motion_artwork import compact
    from .silhouette_check import inspect_frame
    studies = answer.get('studies', answer.get('options'))
    if studies is None and isinstance(answer.get('layers'), list):
        studies = [answer]
    if not isinstance(studies, list) or not studies:
        raise ValueError('请返回 studies，里面每份稿子有 layers')
    root = job.folder/'silhouettes'
    root.mkdir(parents=True, exist_ok=True)
    attempts, good, chosen = [], [], None
    session = LiveRendererSession(GLOBAL_RENDERER_SERVICE)
    try:
        for index, study in enumerate(studies[:3]):
            job.budget.check(job.cancel)
            label = str(index+1)
            result = dict(index=index+1, valid=False)
            attempts.append(result)
            job.progress('geometry', dict(preview=dict(job.preview), public_summary=f'检查图形 {label}/{min(3, len(studies))}'))
            try:
                notes = []
                rows = read_layers(study['layers'] if isinstance(study, dict) else None, notes)
                if notes:
                    result['adjusted'] = notes[:24]
                style = read_style(dict(NEUTRAL, face='sans'), rows, job.context, 0)
                png = _sketch(compile_work(idea, rows, style, read_score({}, rows)), session, job.context['text'])
                (root/(label+'.png')).write_bytes(png)
                thumbnail(png).save(root/(label+'-mask.png'))
                check = inspect_frame(png, rows, style['layout'], peers=getattr(job, 'peers', ()))
                result.update(name=str(study.get('name', ''))[:64], check=check, layers=rows)
                if check['flags']:
                    continue
                result['valid'] = True
                good.append(index)
                if check['fingerprint'] and check['metrics'].get('nearest', 0) < ALIKE:
                    chosen = index
                    break
            except (KeyError, TypeError, ValueError) as exc:
                result['error'] = str(exc)[:260]
    finally:
        session.close()
    chosen = chosen if chosen is not None else good[0] if good else None
    (root/'checks.json').write_text(compact(dict(selected=None if chosen is None else chosen+1, attempts=attempts)), 'utf8')
    if chosen is None:
        raise ValueError('图形画不出来：'+' / '.join(a.get('error') or '、'.join(a['check']['issues']) for a in attempts))
    job.context['selected_study'] = dict(index=chosen+1, name=attempts[chosen]['name'])
    return attempts[chosen]['layers']


def geometry_answer(raw):
    """Flash can leave field names such as fill unquoted between pixel arrays.

    Only quote known names at a JSON decoder's property-name error. Never
    touch quoted data, infer values, finish a broken stream or pick a duplicate.
    """
    import json
    from ..providers import response_json
    from ..providers.structured_output import StructuredResponseError, response_object

    try:
        return response_object(raw)
    except StructuredResponseError as error:
        if (error.category != 'structured_output_invalid_json' or not isinstance(raw, str)
                or len(raw) > 65536 or not raw.strip().startswith('{')):
            raise
        text = raw
        for _ in range(2 * MOST):
            try:
                response_json.loads(text)
            except json.JSONDecodeError as syntax:
                if syntax.msg != 'Expecting property name enclosed in double quotes':
                    break
                match = re.match(r'[a-zA-Z_]+(?=\s*:)', text[syntax.pos:])
                if not match or match[0] not in FIELD:
                    break
                text = text[:syntax.pos] + json.dumps(match[0]) + text[syntax.pos+match.end():]
            else:
                return response_object(text)
        raise


def sketch_task(job, idea):
    return SKETCH, lambda answer: choose_layers(job, idea, answer)


def lettering_task(job, rows):
    from .title_art import read_skill

    def read(answer):
        return read_style(answer, rows, job.context, getattr(job, 'atmosphere_count', 96), job.adjustments)
    contract = LETTERING+'\n选字说明：\n'+read_skill()
    missing = _cannot_write(job.context.get('text', ''))
    if missing:
        contract += f'\n这句话在这台电脑上用不了的字体：{"、".join(missing)}。其余都可以。'
    return contract, read


def motion_task(job, idea, rows, style):
    def read(answer):
        score = read_score(answer, rows, job.adjustments)
        work = compile_work(idea, rows, style, score)
        job.context['score'] = score
        return work
    listed = '、'.join(f'{i}={row["kind"]}' for i, row in enumerate(rows))
    return MOTION+f'\n这份稿子的图层是 {listed}，parts 按这些层号写，共 {len(rows)} 项。', read


def design(job, idea, *, saved=None):
    """Build and keep the complete, editable drawing before anything reviews it."""
    from .atelier_direction import save_design
    job.context.update(idea=idea, language=LANGUAGE)
    job.preview.update(name=idea['name'], text=idea['design'])
    contract, read = sketch_task(job, idea)
    rows = job.context['layers'] = read(saved) if saved is not None else job.ask('geometry', contract, read)
    contract, read = lettering_task(job, rows)
    style = job.context['style'] = job.ask('lettering', contract, read)
    job.preview['colors'] = [style[k] for k in ROLES]
    work = job.ask('motion', *motion_task(job, idea, rows, style))
    save_design(job, work)
    return work


def _body(contract):
    """A contract without its first line, which says how the answer is wrapped."""
    return contract.split('\n', 1)[1]


def read_whole(job, idea, answer):
    """One answer that carries the drawing, the look and the movement together."""
    if not all(isinstance(answer.get(key), kind) for key, kind in (('layers', list), ('style', dict), ('score', dict))):
        raise ValueError('回复里缺少图层、字效或动作')
    moves = answer['score'].get('parts')
    rows, moves = read_layers(answer['layers'], job.adjustments, moves if isinstance(moves, list) else [])
    style = read_style(answer['style'], rows, job.context, getattr(job, 'atmosphere_count', 96), job.adjustments)
    score = read_score(dict(answer['score'], parts=moves), rows, job.adjustments)
    work = compile_work(idea, rows, style, score)
    job.context.update(layers=rows, style=style, score=score)
    return work


WHOLE = ('返回 {"layers":[…],"style":{…},"score":{…}}，顶层三个键缺一不可：layers 是一份稿子的图层，style 是字和颜色，score 是动作。')
OLDER = {'medium': """只返回 JSON，两种写法选一种。
用户只要求调大小、位置、颜色或快慢时，返回 {"patch":[{"target":"L1","set":{"width":1.12}}]}，每个目标一项：L1 可调 width .82–1.18、spread .8–1.25；lettering 可调 spacing −1–14 和 light、metal、deep、energy、accent 五色；timing 可调 build 850–1480、resolve 480–880、ignition .32–.48、pulseMs 940–2050。
用户要换掉、去掉或加上画面里的东西时，按新的写法重画整份：""",
         'other': """只返回 JSON，两种写法选一种。
小改动返回 {"patch":[{"target":"L1","set":{"属性":新值}}]}，一次 1–4 项，每个目标一项：图层 id 可改它已有的数值、颜色名和 at、span、turn、pulse、action；lettering 可改已有的字效数值和五色；timing 可改 build、resolve、textAt。
要换掉、去掉或加上画面里的东西时，按新的写法重画整份："""}


def whole_task(opening):
    return opening+WHOLE+'\n画法、字和动作的写法：\n'+'\n'.join(_body(c) for c in (SKETCH, LETTERING, MOTION))


def revision_task(state):
    """How a finished draft may be changed: by small edits, or drawn again where its own form cannot do it."""
    if is_open(state['style']):
        return PATCH+'\n画法、字和动作的写法：\n'+'\n'.join(_body(c) for c in (SKETCH, LETTERING, MOTION))
    return OLDER['medium' if state['style'].get('medium') else 'other']+whole_task('')


def apply_patch(state, changes, locks, context=None, cap=96):
    """Atomic edit: the caller keeps the previous version when any part of it cannot be read."""
    from .precision_language import validate_layers
    if not isinstance(changes, list) or not 1 <= len(changes) <= 4:
        raise ValueError('一次改 1 到 4 处')
    context = context or {}
    dest = deepcopy(state)
    rows, score = dest['layers'], dest['score']
    index = {r['id']: i for i, r in enumerate(rows)}
    moves = {p['i']: p for p in score['parts']}
    parts = {r['id']: moves.get(i, dict(i=i)) for i, r in enumerate(rows)}
    seen, look = set(), None
    for change in changes:
        if not isinstance(change, dict):
            raise ValueError('修改需要对象')
        target, values = change.get('target'), dict(remove=True) if change.get('remove') is True else change.get('set')
        if target in locks or target in seen or not isinstance(values, dict) or not values:
            raise ValueError('这个目标已锁定、重复，或没有写要改什么')
        if target != 'add':
            seen.add(target)
        if target == 'add':
            if len(rows) >= MOST:
                raise ValueError(f'一份设计最多 {MOST} 层')
            name = f'L{max((int(r["id"][1:]) for r in rows), default=0)+1}'
            rows.append(dict(read_layer(values), id=name, role='accent'))
            parts[name] = {k: values[k] for k in MOVES if k in values}
        elif target == 'lettering':
            look = {k: v for k, v in values.items() if k in LOOK}
            if not look:
                raise ValueError('字和颜色没有这个属性')
        elif target == 'timing':
            known = {k: v for k, v in values.items() if k in TIMES}
            if not known:
                raise ValueError('节奏没有这个属性')
            score.update(known)
        elif target in index:
            row = next(r for r in rows if r['id'] == target)
            if values.get('remove') is True:
                if len(rows) == 1:
                    raise ValueError('只剩一层，不能去掉')
                rows.remove(row)
                continue
            known = {k: v for k, v in values.items() if k in FIELD-{'kind', 'role'} or k in MOVES}
            if not known:
                raise ValueError('图层没有这个属性')
            rows[rows.index(row)] = dict(read_layer({**row, **{k: v for k, v in known.items() if k in FIELD}}), id=target, role=row['role'])
            parts[target].update({k: v for k, v in known.items() if k in MOVES})
        else:
            raise ValueError('找不到要改的目标 '+str(target)[:20])
    if not any(r['role'] == 'focus' for r in rows):
        rows[0]['role'] = 'focus'
    validate_layers(rows)
    dest['score'] = read_score(dict(score, parts=[dict(parts[r['id']], i=i) for i, r in enumerate(rows)]), rows)
    if look:
        old = dest['style']
        kept = {k: old[k] for k in LOOK if k in old and k not in ('atmosphere', 'amount', 'wind')}
        air = old['atmosphere']
        dest['style'] = read_style({**kept, 'atmosphere': air['mode'], 'wind': air['wind'], **look}, rows, context, cap)
        if 'atmosphere' not in look and 'amount' not in look:
            fresh = dest['style']['atmosphere']
            dest['style']['atmosphere'] = dict(air, color=fresh['color'], accent=fresh['accent'], wind=fresh['wind'])
    if dest == state:
        raise ValueError('没有改到任何地方')
    return dest
