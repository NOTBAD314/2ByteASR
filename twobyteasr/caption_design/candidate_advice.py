"""What the user could change on one AI caption candidate, in plain words, read from the candidate itself.

Everything here is worked out on this computer from the design the AI already delivered (colours, outline,
size, material, movement, plate); no request is sent. Two revision routes exist and each may only touch half
of a design (``authored_visual_revision``): the look route keeps HTML and movement, the move route keeps
colours and lettering. A text that asks for both, or for something neither can do, is sent as a rewrite of this
one candidate that is told to leave the rest alone. ``change_scope`` picks the route and the window says which
one it is before the user sends anything.
"""
from __future__ import annotations

import colorsys
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import NamedTuple

from ..i18n import tr

LOOK, MOVE, BOTH = 'look', 'move', 'both'
MOVE_REVISIONS = 2              # ``revise_candidate`` refuses a third one for the same candidate
BATCH = 4                       # suggestions shown at once; 「换一批」 turns to the next ones
STILL, BY_TEMPLATE = '稳稳停住', '跟着模板动'

_HEX = re.compile(r'#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![0-9a-z])', re.I)
_RGB = re.compile(r'rgba?\(\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*[, ]\s*([\d.]+)\s*(?:[,/]\s*([\d.]+)(%?)\s*)?\)', re.I)
_COLOUR = re.compile(r'#[0-9A-Fa-f]+|rgba?\([^)]*\)')


class Suggestion(NamedTuple):
    key: str
    label: str                  # a few words on the chip
    sentence: str               # the editable sentence a click writes
    icon: str = ''
    colours: tuple = ()         # swatches instead of the icon: what it is now, what it becomes


# ---------------------------------------------------------------- colours

def colours_in(value) -> list[tuple[str, float]]:
    """The colours of one CSS value in order, as ('#RRGGBB', alpha)."""
    found = []
    text = str(value or '')
    for match in _HEX.finditer(text):
        digits = match.group()[1:]
        if len(digits) in (3, 4):
            digits = ''.join(char*2 for char in digits)
        alpha = int(digits[6:8], 16)/255 if len(digits) == 8 else 1.
        found.append((match.start(), '#'+digits[:6].upper(), alpha))
    for match in _RGB.finditer(text):
        red, green, blue = (min(255, round(float(match.group(index)))) for index in (1, 2, 3))
        alpha = float(match.group(4))/(100 if match.group(5) else 1) if match.group(4) else 1.
        found.append((match.start(), f'#{red:02X}{green:02X}{blue:02X}', min(1., alpha)))
    return [(colour, alpha) for _at, colour, alpha in sorted(found)]


def _rgb(colour):
    return tuple(int(colour[index:index+2], 16)/255 for index in (1, 3, 5))


def luminance(colour) -> float:
    red, green, blue = (part/12.92 if part <= .04045 else ((part+.055)/1.055)**2.4 for part in _rgb(colour))
    return .2126*red+.7152*green+.0722*blue


def contrast(first, second) -> float:
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light+.05)/(dark+.05)


def colour_name(colour) -> str:
    """An everyday Chinese name: 「米白」, 「深蓝」, 「土黄」."""
    hue, light, saturation = colorsys.rgb_to_hls(*_rgb(colour))
    hue *= 360
    if light >= .985 or light > .9 and saturation < .12:
        return '白色'
    if light < .07:
        return '黑色'
    if saturation < .13:
        return '浅灰' if light > .66 else '灰色' if light > .3 else '炭黑'
    if light > .86:
        return ('米白' if 20 <= hue < 70 else '浅粉' if hue < 20 or hue >= 300 else '淡绿' if hue < 160 else
                '淡蓝' if hue < 250 else '淡紫')
    if light < .16:
        return ('深棕' if 10 <= hue < 55 else '墨绿' if 55 <= hue < 170 else '深蓝' if 170 <= hue < 255 else
                '深紫' if 255 <= hue < 330 else '暗红')
    if hue < 14 or hue >= 346:
        return '暗红' if light < .32 else '粉红' if light > .72 else '红色'
    if hue < 42:
        return '棕色' if light < .42 or saturation < .42 else '橙色' if light < .7 else '杏色'
    if hue < 66:
        return '土黄' if light < .4 or saturation < .4 else '金黄' if light < .72 else '浅黄'
    if hue < 165:
        return '深绿' if light < .3 else '绿色' if light < .62 else '浅绿'
    if hue < 196:
        return '青色'
    if hue < 250:
        return '深蓝' if light < .34 else '蓝色' if light < .64 else '天蓝'
    if hue < 292:
        return '深紫' if light < .34 else '紫色' if light < .68 else '浅紫'
    return '紫红' if light < .45 else '粉色'


# Tried after the candidate's own colours.
_OTHER_COLOURS = ('#FFF4E0', '#FFD45E', '#FF9EC4', '#8FE3C0', '#7FC8FF', '#2A1A33', '#33231B')


def another_colour(now, against, own=(), taken=()) -> str:
    """A clearly different colour that still stands out from the one it touches."""
    for colour in (*own, *_OTHER_COLOURS):
        if colour in taken:
            continue
        hue_gap = abs(colorsys.rgb_to_hls(*_rgb(colour))[0]-colorsys.rgb_to_hls(*_rgb(now))[0])
        different = max(min(hue_gap, 1-hue_gap)*3, abs(luminance(colour)-luminance(now)))
        if colour_name(colour) != colour_name(now) and different > .3 and (not against or contrast(colour, against) >= 3):
            return colour
    return ''


# ---------------------------------------------------------------- the design, as facts

class Design(NamedTuple):
    text: str = ''              # the colour most of a letter has
    gradient: bool = False
    outline: str = ''
    outline_width: float = 0.   # px on the 1920 x 1080 picture
    depth: str = ''             # 'glow', 'solid' or ''
    plate: str = ''             # the colour of the box behind the words
    plate_alpha: float = 0.
    plate_round: bool = False
    size: float = 0.
    weight: int = 0
    material: str = ''
    palette: tuple = ()         # for the swatches beside the name
    build_ms: float = 0.
    resolve_ms: float = 0.
    entrance: str = ''
    hold: str = ''
    leaving: str = ''
    stagger: float = 0.
    bouncy: bool = False
    template: str = ''          # an application-owned motion template moves it: 'calm', 'normal' or 'heavy'


_VOID = {'br', 'hr', 'img', 'input', 'path', 'rect', 'circle', 'line', 'use', 'stop'}
_PLATE = re.compile(r'box|plate|panel|frame|card|board|label|\bbg|back|base|sign|bubble', re.I)


def _classes(attributes) -> set[str]:
    found = re.search(r'class\s*=\s*["\']([^"\']*)', attributes)
    return set(found.group(1).split()) if found else set()


def _text_classes(html) -> set[str]:
    """Classes of the element that holds the caption's words (``wt-w`` is one word or letter of it)."""
    stack, found = [], {'wt-w'}
    for match in re.finditer(r'<(/?)([a-zA-Z][\w-]*)([^>]*)>|\{\{(?:words|text)\}\}', html):
        closing, tag, attributes = match.group(1), match.group(2), match.group(3)
        if tag is None:
            found |= stack[-1] if stack else set()
        elif closing:
            del stack[-1:]
        else:
            if 'data-semantic-text' in attributes:
                found |= _classes(attributes)
            if tag.lower() not in _VOID and not attributes.rstrip().endswith('/'):
                stack.append(_classes(attributes))
    return found


def _px(value, size) -> float:
    match = re.search(r'(-?\d*\.?\d+)\s*(px|em|rem)?', str(value or ''))
    return float(match.group(1))*(size if match.group(2) in ('em', 'rem') else 1) if match else 0.


def _movement(tracks, leaving=False) -> str:
    """One short phrase for the strongest thing the tracks of a phase do."""
    if any(track.get('pixels') for track in tracks):
        return '碎成小块散开' if leaving else '小块拼成字'
    strongest, phrase = 0., ''
    for track in tracks:
        away, home = track.get('from') or {}, track.get('to') or {}
        if leaving:
            away, home = home, away         # away: where it comes from or goes to; home: its place at rest

        def far(name, rest=0.):
            return float(away.get(name, rest) or 0)-float(home.get(name, rest) or 0)
        down, wide = far('y'), far('scaleX', 1)
        for words, weight in (
                (('往下掉' if down > 0 else '往上飞走') if leaving else ('从下往上' if down > 0 else '从上落下'), abs(down)/60),
                ('滑出去' if leaving else '从旁边滑进来', abs(far('x'))/60),
                (('缩小消失' if wide < 0 else '放大散开') if leaving else ('由小放大' if wide < 0 else '由大收紧'),
                 max(abs(wide), abs(far('scaleY', 1)))*1.6),
                ('转着离开' if leaving else '转着进来', abs(far('rotation'))/45),
                ('收起来' if leaving else '逐步展开', .8 if 'clipPath' in away else 0.),
                ('淡出' if leaving else '淡入', .3 if 'opacity' in away else 0.)):
            if weight > strongest:
                strongest, phrase = weight, words
    return phrase


def _hold(tracks) -> str:
    if any(track.get('wiggle') for track in tracks):
        return '轻轻抖'
    moving = {name for track in tracks for state in (track.get('from'), track.get('to')) for name in state or ()}
    for names, phrase in (({'x', 'y', 'rotation'}, '轻轻晃'), ({'scaleX', 'scaleY'}, '一呼一吸'),
                          ({'--caption-sheen', 'backgroundPositionX', 'backgroundPositionY'}, '光影流动'), ({'opacity'}, '明暗变化')):
        if moving & names:
            return phrase
    return STILL


def read_design(concept) -> Design:
    theme = concept.get('authored_theme')
    if not isinstance(theme, dict) or not theme.get('cueHtml'):
        return Design()
    return _read(json.dumps(dict(theme=theme, roles=concept.get('palette'), materials=concept.get('materials')),
                            ensure_ascii=False, sort_keys=True, default=str))


@lru_cache(maxsize=32)
def _read(saved) -> Design:
    from .authored_repair import css_values
    saved = json.loads(saved)
    theme, roles, materials = saved['theme'], saved['roles'], saved['materials']
    appearance, palette = theme.get('appearance') or {}, theme.get('palette') or {}
    size = float(appearance.get('fontSize') or 64)
    rows = list(css_values(str(theme.get('cueCss', ''))))
    variables = {row['property']: row['value'] for row in rows if row['property'].startswith('--')}
    variables.update({name: str(appearance[key]) for name, key in (
        ('--wt-color', 'color'), ('--wt-stroke', 'strokeColor'), ('--wt-stroke-w', 'strokeWidth')) if appearance.get(key) is not None})

    def resolve(value, depth=0):
        if depth > 4 or 'var(' not in value:
            return value
        return resolve(re.sub(r'var\(\s*(--[\w-]+)\s*(?:,([^()]*))?\)',
                              lambda found: variables.get(found.group(1), found.group(2) or ''), value), depth+1)

    words = _text_classes(str(theme['cueHtml']))
    text, boxes = {}, {}            # what the words wear; the class and box properties of everything else
    for row in rows:
        names = sorted(set(re.findall(r'\.([A-Za-z][\w-]*)', row['selector'].split(' ')[-1])))
        name, value = row['property'].lower(), resolve(row['value'])
        if words & set(names):
            text[name] = value
        if names and '::' not in row['selector'] and (name.startswith('background') or name == 'border-radius'):
            boxes.setdefault(names[0], {})[name] = value

    filling = ' '.join(value for name, value in text.items() if name in ('background', 'background-image'))
    gradient = 'gradient' in filling and 'text' in ' '.join(value for name, value in text.items() if name.endswith('background-clip') or name == 'background')
    stops = [colour for colour, alpha in colours_in(filling) if alpha > .5] if gradient else []
    fill = (stops[len(stops)//2:] or [colour for value in (text.get('-webkit-text-fill-color'), text.get('color'), appearance.get('color'),
            palette.get('text')) for colour, alpha in colours_in(value) if alpha > .2] or [''])[0]
    stroke = text.get('-webkit-text-stroke', '')
    width = _px(text.get('-webkit-text-stroke-width') or _COLOUR.sub(' ', stroke), size)
    outline = colours_in(text.get('-webkit-text-stroke-color')) or colours_in(stroke)
    if not width and appearance.get('strokeWidth'):
        width, outline = float(appearance['strokeWidth']), colours_in(appearance.get('strokeColor'))
    outline = outline[0][0] if outline and width > 0 else ''
    shadow, depth = text.get('text-shadow', '')+' '+text.get('filter', ''), ''
    if colours_in(shadow):
        lengths = [_px(part, size) for part in re.findall(r'-?\d*\.?\d+(?:px|em)', _COLOUR.sub(' ', shadow))]
        depth = 'glow' if any(abs(length) > size*.12 for length in lengths) else 'solid'
    plate, plate_alpha, plate_round = '', 0., False
    for name, box in boxes.items():
        found = [row for row in colours_in(box.get('background', '')+' '+box.get('background-color', '')) if row[1] > .2]
        if found and not (name in words and gradient) and (name in words or _PLATE.search(name)):
            (plate, plate_alpha), plate_round = found[0], _px(box.get('border-radius'), size) > 3
            break
    material = next((item.strip() for item in (materials if isinstance(materials, list) else [materials])
                     if isinstance(item, str) and re.search(r'[一-鿿]', item) and len(item.strip()) <= 8), '')
    swatches = []
    listed = [row.get('hex') for row in roles if isinstance(row, dict)] if isinstance(roles, list) else []
    for colour in (fill, outline, plate, *(found[0] for value in (*listed, *palette.values()) for found in colours_in(value))):
        if colour and all(sum(abs(a-b) for a, b in zip(_rgb(colour), _rgb(seen))) > .12 for seen in swatches):
            swatches.append(colour)

    motion = theme.get('motionSpec') or {}
    tracks = [track for track in motion.get('tracks') or () if isinstance(track, dict)]
    build, breathe, leave = ([track for track in tracks if track.get('phase') == phase] for phase in ('build', 'breathe', 'resolve'))
    template = ((motion['template'].get('params') or {}).get('intensity') or 'normal') if motion.get('template') else ''
    return Design(
        text=fill, gradient=bool(stops), outline=outline, outline_width=width, depth=depth, plate=plate, plate_alpha=plate_alpha,
        plate_round=plate_round, size=size, weight=int(float(appearance.get('fontWeight') or 0)), material=material,
        palette=tuple(swatches[:4]), build_ms=float(motion.get('buildMs') or 0), resolve_ms=float(motion.get('resolveMs') or 0),
        entrance=BY_TEMPLATE if template else _movement(build), hold=BY_TEMPLATE if template else _hold(breathe) if tracks else '',
        leaving=BY_TEMPLATE if template else _movement(leave, leaving=True),
        stagger=max((float((track.get('stagger') or {}).get('amountMs') or 0) for track in build), default=0.),
        bouncy=any(re.match(r'back|bounce|elastic', str(track.get('ease', ''))) for track in build), template=template)


# ---------------------------------------------------------------- what could be changed

def _seconds(ms) -> str:
    return f'{round(ms, -1)/1000:.2f}'.rstrip('0').rstrip('.')


def picture_notes(concept) -> list[str]:
    """What the check of the finished picture found hard to read (picture_check.plain_notes), in Chinese."""
    picture = ((concept.get('preview_receipt') or {}).get('validation') or {}).get('picture')
    return list((picture.get('notes') if isinstance(picture, dict) else concept.get('picture_notes')) or ())


def suggestions(concept) -> list[Suggestion]:
    """Changes that fit this candidate and that the pipeline can really make, the most visible first."""
    found = read_design(concept)
    if not found.size or not concept.get('ledger_path'):
        return []
    look, shape, move = [], [], []          # colour and surface; size, outline and box; movement
    first, noted = [], ' '.join(picture_notes(concept))         # the way out of what the picture check found

    def name(colour):
        return tr(colour_name(colour))
    if '压住' in noted:
        first.append(Suggestion('uncover', tr('装饰让开字'), tr('把压住字的装饰移到字后面，每个字都要露完整。'), 'fa5s.layer-group'))
    near, outline = '太接近' in noted, found.outline
    if near:
        new = outline = '#33231B' if not found.text or luminance(found.text) > .3 else '#FFF4E0'
        first.append(Suggestion('readable', tr('字看清楚点'), tr('把描边换成{colour}，和字的颜色拉开，每个字都看得清。', colour=name(new)), colours=(new,)))
    shredded = '太碎' in noted
    if shredded:
        first.append(Suggestion('calm', tr('花纹简单点'), tr('字面的花纹少一点、大一点，让笔画连得起来。'), 'fa5s.layer-group'))
    if '底板偏大' in noted:
        first.append(Suggestion('plate-size', tr('底框小一点'), tr('把底框收小，贴着字的四边，少挡一点画面。'), 'fa5s.compress-arrows-alt'))
    if found.outline and not near:
        new = another_colour(found.outline, found.text, found.palette)
        if new:
            look.append(Suggestion('outline-colour', tr('描边换{colour}', colour=name(new)),
                tr('把描边从{old}换成{new}。', old=name(found.outline), new=name(new)), colours=(found.outline, new)))
    if found.outline:
        thick = found.outline_width > found.size*.11
        shape.append(Suggestion('outline-width', tr('描边细一点') if thick else tr('描边粗一点'),
            tr('描边再细一点，让字显得轻一些。') if thick else tr('描边再粗一点，压在亮画面上也看得清。'), 'fa5s.circle-notch'))
    elif found.text and not near:
        new = '#33231B' if luminance(found.text) > .3 else '#FFF4E0'
        look.append(Suggestion('outline-add', tr('加一圈描边'),
            tr('给字加一圈{colour}描边，什么画面上都看得清。', colour=name(new)), colours=(new,)))
    if found.gradient:
        look.append(Suggestion('gradient', tr('渐变更明显'), tr('字面上的渐变再明显一点，明暗拉开。'), 'fa5s.adjust'))
    elif found.text:
        taken = {row.colours[-1] for row in look if row.colours}        # clicked together they must not become one colour
        new = another_colour(found.text, outline or (found.plate if found.plate_alpha > .5 else ''),
                             found.palette, taken)
        if new:
            look.append(Suggestion('text-colour', tr('字换{colour}', colour=name(new)),
                tr('把字的颜色从{old}换成{new}。', old=name(found.text), new=name(new)), colours=(found.text, new)))
    big = found.size >= 92
    shape.insert(0, Suggestion('size', tr('字小一点') if big else tr('字大一点'),
        tr('把字号从 {old} 改到 {new}，其他不变。', old=f'{found.size:g}', new=round(found.size*(.86 if big else 1.16))), 'fa5s.font'))
    if shredded:
        pass                                # more texture would break the strokes further
    elif found.material:
        look.append(Suggestion('material', tr('{material}更明显', material=found.material),
            tr('「{material}」的质感再明显一点，表面多一层细节。', material=found.material), 'fa5s.layer-group'))
    else:
        look.append(Suggestion('material', tr('加点质感'), tr('字面不要平涂，加一层看得出材质的纹理。'), 'fa5s.layer-group'))
    if found.depth == 'glow':
        shape.append(Suggestion('glow', tr('光晕收一点'), tr('光晕收小一点，字的边缘再清楚些。'), 'fa5s.sun'))
    else:
        shape.append(Suggestion('depth', tr('厚度再厚点') if found.depth else tr('加一点厚度'),
            tr('字的侧面再厚一点，立体感强一些。') if found.depth else tr('给字加一点立体厚度，别像贴纸一样平。'), 'fa5s.cube'))
    if found.plate:
        solid = found.plate_alpha >= .8
        shape.append(Suggestion('plate-alpha', tr('底框透一点') if solid else tr('底框实一点'),
            tr('底框再透明一点，露出后面的画面。') if solid else tr('底框再实一点，字更好认。'), 'fa5s.square'))
        look.append(Suggestion('plate-round', tr('底框改直角') if found.plate_round else tr('底框改圆角'),
            tr('底框四个角改成直角。') if found.plate_round else tr('底框四个角改成圆角。'), 'fa5s.vector-square'))
    else:
        shape.append(Suggestion('plate-add', tr('垫一块底'), tr('在字后面垫一块半透明的深色底，亮画面上也好认。'), 'fa5s.square'))
    if 0 < found.weight < 700:
        look.append(Suggestion('weight', tr('字粗一点'), tr('字再粗一点，远远看也清楚。'), 'fa5s.bold'))

    if found.template:
        strong = found.template == 'heavy'
        move.append(Suggestion('template', tr('动作柔和一点') if strong else tr('动作强一点'),
            tr('动作整体再柔和一点。') if strong else tr('动作整体再强烈一点。'), 'fa5s.running'))
    elif found.hold:
        if found.entrance and found.build_ms:
            quick = found.build_ms >= 480
            old, new = _seconds(found.build_ms), _seconds(found.build_ms*.6 if quick else min(800., max(360., found.build_ms*1.6)))
            move.append(Suggestion('entrance', tr('入场快一点') if quick else tr('入场慢一点'),
                tr('入场从 {old} 秒改到 {new} 秒，利落一点。', old=old, new=new) if quick else
                tr('入场从 {old} 秒改到 {new} 秒，让人看清是怎么出现的。', old=old, new=new), 'fa5s.sign-in-alt'))
        still = found.hold == STILL
        move.append(Suggestion('hold', tr('停留时动一动') if still else tr('停留时安静点'),
            tr('停留的时候加一点很轻的晃动。') if still else tr('停留的时候动得再少一点，别抢画面。'), 'fa5s.wind'))
        if not found.leaving or not found.resolve_ms:
            move.append(Suggestion('exit', tr('加一个退场'), tr('加一个短短的退场，别突然消失。'), 'fa5s.sign-out-alt'))
        else:
            slow = found.resolve_ms < 260
            move.append(Suggestion('exit', tr('退场慢一点') if slow else tr('退场快一点'),
                tr('退场从 {old} 秒改到 {new} 秒。', old=_seconds(found.resolve_ms),
                   new=_seconds(min(500., found.resolve_ms*1.6) if slow else found.resolve_ms*.6)), 'fa5s.sign-out-alt'))
        if found.entrance and found.build_ms:
            move.append(Suggestion('bounce', tr('入场不要弹') if found.bouncy else tr('入场弹一下'),
                tr('入场去掉回弹，直接到位。') if found.bouncy else tr('入场到位时轻轻弹一下。'), 'fa5s.bullseye'))
        if found.stagger:
            move.append(Suggestion('stagger', tr('一个个字出来'), tr('字和字之间的间隔再拉开一点，看得出一个一个出来。'), 'fa5s.ellipsis-h'))
    # One of each kind in turn, so every batch offers colour, shape and movement.
    return first+[group[index] for index in range(max(len(look), len(shape), len(move))) for group in (look, shape, move) if index < len(group)]


def batch(found, index) -> list[Suggestion]:
    """The ``index``-th handful; the last one is filled up from the front instead of showing one lonely chip."""
    if len(found) <= BATCH:
        return list(found)
    start = (index*BATCH) % len(found)
    return (list(found)*2)[start:start+BATCH]


# ---------------------------------------------------------------- what a text would change

# The words below are Simplified Chinese, English and Japanese; everything is read through this,
# so 場 and 動 of the other two arrive as 场 and 动.
_HANT = str.maketrans('變別邊緣陰暈發質紋體號漸圓墊塊場進動畫彈飄間節現寬點個細隱貼換實較', '变别边缘阴晕发质纹体号渐圆垫块场进动画弹飘间节现宽点个细隐贴换实较')
_KEEP = re.compile(r'[^，。；,.;\n]*(?:不要动|别动|不动|不变|保留|保持|照旧|不要改|别改|不改|そのまま|変えない|don.t (?:touch|change)|keep)[^，。；,.;\n]*', re.I)
_LOOK = re.compile(r'色|描边|边缘|阴影|光晕|发光|亮|暗|透明|透一点|实一点|材质|质感|纹理|花纹|厚|立体|字号|字体|[大小粗细]一?[点些]|渐变|圆角|直角|底框|垫一块|'
                   r'縁取|文字サイズ|グラデ|発光|厚み|側面|太く|细く|下地|角丸|'
                   r'colou?r|outline|stroke|shadow|glow|texture|gradient|\bbold|bigger|smaller|larger|\bfont|corner', re.I)
_MOVE = re.compile(r'入场|进场|出场|退场|停留|动作|动画|动一动|动得|弹|抖|晃|飘|慢|快|秒|出现|消失|移|挪|位置|往[上下左右]|靠[上下左右中]|居中|[窄宽高矮]一?[点些]|'
                   r'间隔|间距|逐字|一个一个|节奏|登场|动き|揺れ|弾|entrance|\bexit|slow|fast|bounce|\bmove|animat|position|wider|narrow', re.I)


_BOX_SIZE = re.compile(r'(?:底框|底板|框)(?:再|稍微|整体|要|的)*(?:收|缩|放|变|改)?[大小宽窄高矮](?![红黑白蓝绿黄紫])')


def change_scope(text) -> str:
    """'look', 'move' or 'both' for what the user wrote; '' for nothing. Words that only say what to leave alone
    do not count. A text with no familiar word goes the 'both' way, the only one that can do anything."""
    if not str(text or '').strip():
        return ''
    wanted = _KEEP.sub(' ', str(text).translate(_HANT))
    wanted, boxes = _BOX_SIZE.subn(' ', wanted)         # how big the box is belongs to the layout, not to its looks
    look, move = bool(_LOOK.search(wanted)), bool(boxes or _MOVE.search(wanted))
    return BOTH if look == move else LOOK if look else MOVE


def moves_left(concept) -> int:
    """How many movement-only revisions the pipeline still accepts for this candidate."""
    try:
        counts = json.loads(Path(concept['ledger_path']).read_text('utf8')).get('visual_revision_counts') or {}
        return max(0, MOVE_REVISIONS-int(counts.get(concept['id'], 0)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return MOVE_REVISIONS


def effective_scope(concept, text) -> str:
    """``change_scope``, or a rewrite once the movement route has used up its revisions for this candidate."""
    scope = change_scope(text)
    return BOTH if scope == MOVE and not moves_left(concept) else scope


def revision_request(concept, text) -> tuple[str, dict]:
    """(what the AI is told, the route's flags for ``retry_technical_candidate``)."""
    text, scope = str(text).strip(), effective_scope(concept, text)
    if scope == LOOK:
        return text, dict(art_revision=True)
    if scope == MOVE:
        return text, {}
    return text+'\n只改上面点名的地方；没有点名的字面材质、颜色、底框、构图和动作都照当前稿保留。', dict(scoped_revision=True)
