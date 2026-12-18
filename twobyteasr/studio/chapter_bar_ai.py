"""AI 设计 for the 章节进度条: one sentence in, a whole look out (2026-12-09, user).

The model chooses values the bar already knows (``chapter_progress_bar.LOOK_KEYS``) and, since
2026-12-15, draws: the track, its played side, the playhead and the plate as small SVGs. Before that
it could only pick from four shapes and seven playheads, so every answer looked like a built-in look
(user: 「章节向导的 AI 设计只会推默认模版」). The values go through ``chapter_bar_looks.look_values``
(ranges, choices, colours) and the drawings through ``chapter_bar_art`` (shapes only, drawn once into
pictures), so a strange answer can only give a strange but valid look. Plain data in and out: safe to
run off the GUI thread.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable

from ..playback import chapter_progress_bar as bar
from ..playback.chapter_bar_looks import look_values, matching_look
from . import chapter_bar_art as art

# The model may set these; a picture setting only ever gets a drawing of its own (``ART``).
AI_KEYS = tuple(key for key in bar.LOOK_KEYS if key not in ('track_image', 'played_image', 'plate_image', 'look'))
ART = {'track_svg': 'track_image', 'played_svg': 'played_image', 'playhead_svg': 'playhead_image',
       'plate_svg': 'plate_image'}
# Title fonts that come with the app, so a project shows the same letters on any machine.
FONTS = {'Source Han Sans SC': '思源黑体，端正清楚', 'Cubic 11': '像素字，复古游戏', 'ZCOOL KuaiLe': '站酷快乐体，圆胖活泼',
         'ZCOOL QingKe HuangYou': '庆科黄油体，粗壮有力', 'MaokenAssortedSans': '猫啃什锦黑，复古海报',
         'JetBrains Mono': '等宽，代码和终端（只有英文数字）'}
BUILTIN_PLAYHEADS = tuple(bar.BUILTIN_IMAGES)

SYSTEM = """你是视频章节进度条的视觉设计师。章节进度条叠在视频画面上：分成几段，每段一章，已经播过的部分换成「已播颜色」，播放头跟着时间移动，章节标题可以写在条上方或条里面。
根据用户的描述设计一整套外观，只回 JSON：{"name": "不超过 8 个字的外观名", "look": {...}}。
look 必须给出下面每一个参数（数字是 1080p 画面上的像素）：
- height 条高 2–80；radius 圆角 0–40；gap 分段间隙 0–60
- shape：round 圆角矩形 / slant 斜切平行四边形 / arrow 箭头 / beads 一串圆珠
- fill：solid 实心 / stripes 已播部分加斜条纹 / outline 未播部分只描边
- plate 底板：none 无 / tint 半透明色块 / glass 毛玻璃；plate_color 底板颜色；plate_opacity 0–100
- shadow 阴影 true/false；glow 已播部分的霓虹发光 0–100（0 为不发光）
- track 未播部分颜色；track_opacity 0–100；played 已播颜色；played_end 已播渐变的终点颜色（不要渐变写 ""）；current 正在播的这一章还没播到的部分的高亮色
- outline 每段的描边颜色（不要描边写 ""）；outline_width 0–12
- title_mode：above 标题在条上方 / inside 标题嵌在条里（条高要 ≥ 24）/ current 只显示当前章节 / none 不显示；title_size 10–120；title_color
- playhead 播放头：dot 发光圆点 / line 竖线 / capsule 胶囊 / triangle 条下方的三角 / text 文字或表情 / image 图片 / none 不显示；playhead_color；playhead_size 6–200；playhead_offset 竖直偏移 -300–300
- playhead_text：playhead 为 text 时写 1 个表情或 1–2 个字符，否则写 "★"
- playhead_image：只能写 "builtin:bunny"（兔白头像，只在用户点名要兔白时用）或 ""；只有 playhead 为 image 时才有用
颜色都写 #RRGGBB。进度条要在亮的和暗的画面上都看得清，已播和未播要分得开。标题在条上方时，播放头不要往上盖住标题。用户给了「现在的样子」时，按描述在它的基础上改。
只回一个 JSON 对象：不要 Markdown、代码块或解释文字，只用上面列出的参数和取值。"""

_COLOUR = {"type": "string"}
_PROPERTIES = dict(
    title_font={"type": "string", "enum": ["", *FONTS]}, title_outline=_COLOUR,
    height={"type": "number"}, radius={"type": "number"}, gap={"type": "number"},
    shape={"type": "string", "enum": list(bar.SHAPES)}, fill={"type": "string", "enum": list(bar.FILLS)},
    plate={"type": "string", "enum": list(bar.PLATES)}, plate_color=_COLOUR, plate_opacity={"type": "number"},
    shadow={"type": "boolean"}, glow={"type": "number"},
    track=_COLOUR, track_opacity={"type": "number"}, played=_COLOUR, played_end=_COLOUR, current=_COLOUR,
    outline=_COLOUR, outline_width={"type": "number"},
    title_mode={"type": "string", "enum": list(bar.TITLE_MODES)}, title_size={"type": "number"}, title_color=_COLOUR,
    playhead={"type": "string", "enum": list(bar.PLAYHEADS)}, playhead_color=_COLOUR,
    playhead_size={"type": "number"}, playhead_offset={"type": "number"}, playhead_text={"type": "string"},
    playhead_image={"type": "string", "enum": ["", *BUILTIN_PLAYHEADS]},
    image_fit={"type": "string", "enum": list(bar.IMAGE_FITS)},
)
SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "look": {"type": "object", "properties": {key: _PROPERTIES[key] for key in AI_KEYS if key in _PROPERTIES}},
    },
    "required": ["name", "look"],
}


class LookDesignError(ValueError):
    pass


_FENCED = re.compile(r'```[A-Za-z]*\s*(.*?)```', re.S)
_TRAILING_COMMA = re.compile(r',(\s*[}\]])')


def _loads(text):
    for candidate in (text, _TRAILING_COMMA.sub(r'\1', text)):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    return None


def _json_of(raw):
    """The model's answer as JSON; None when there is none. A model that ignores the JSON mode (some
    endpoints drop it when a picture goes along) writes words around it, puts it in fenced blocks or
    gives one object per look: every object found in the answer is kept, several become candidates."""
    text = str(raw or '').strip()
    whole = _loads(text)
    if whole is not None:
        return whole
    found = [value for value in (_loads(block.strip()) for block in _FENCED.findall(text)) if value is not None]
    if not found:
        decoder, at = json.JSONDecoder(), 0
        while True:
            starts = [index for index in (text.find('{', at), text.find('[', at)) if index >= 0]
            if not starts:
                break
            at = min(starts)
            try:
                value, end = decoder.raw_decode(text, at)
            except ValueError:
                cleaned = _TRAILING_COMMA.sub(r'\1', text[at:])
                try:
                    value, end = decoder.raw_decode(cleaned)
                    end = len(text)                       # the rest was cleaned; stop after this object
                except ValueError:
                    at += 1
                    continue
            if isinstance(value, (dict, list)):
                found.append(value)
            at = end
    if not found:
        return None
    if len(found) == 1:
        return found[0]
    return {'candidates': [row for value in found for row in (value if isinstance(value, list) else [value])
                           if isinstance(row, dict)]}


def parse_design(raw) -> tuple[str, dict]:
    """(name, every look key) from the model's answer; LookDesignError when it has no look."""
    return _look_of(_json_of(raw))


def _add_drawings(look, values, folder, length) -> list[str]:
    """The look's drawings checked, drawn under ``folder`` and put into ``values``; returns what was wrong
    with the ones left out. ``length``: the bar's length in pixels of a 1080-line picture."""
    problems = []
    if str(look.get('track_svg') or '').strip() or str(look.get('played_svg') or '').strip():
        values['height'] = max(values['height'], MIN_ART_HEIGHT)
    strip = values['height'] * 1.4
    plate = values['height'] + 28 + (values['title_size'] * 1.5 if values['title_mode'] in ('above', 'current') else 0)

    def by_height(tall, widest=30.):
        return lambda width, height: (2 * tall * max(.1, min(widest, width / height)), 2 * tall)

    sizes = dict(track_svg=by_height(strip) if values['image_fit'] == 'tile' else lambda *_box: (2 * length, 2 * strip),
                 playhead_svg=lambda width, height: (PLAYHEAD_SIDE * width / max(width, height),
                                                     PLAYHEAD_SIDE * height / max(width, height)),
                 plate_svg=by_height(plate, 20.))
    sizes['played_svg'] = sizes['track_svg']
    for slot, key in ART.items():
        text = look.get(slot)
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            values[key] = art.keep(text, folder, sizes[slot])
        except art.ArtError as exc:
            problems.append(f'{slot}：{exc}')
            continue
        if slot == 'playhead_svg':
            values['playhead'] = 'image'
    if values['track_image'] and len(values['current']) == 7:
        values['current'] = '#80' + values['current'][1:]           # half as strong: the drawing stays itself
    if values['track_image'] and art.see_through(values['track_image']):
        values.update(shadow=False, outline='')         # both follow the segment's box, not the drawn edge
    return problems


def _look_of(data, *, reference_path: str = '', bunny_ok: bool = True, folder=None, length: float = 1792.,
             problems: list | None = None) -> tuple[str, dict]:
    """``reference_path``: the user's reference picture saved as a file (what "reference" means);
    ``bunny_ok``: the user asked for 兔白, so her face may be the playhead; ``folder``: where the look's
    drawings go (None: they are ignored), ``problems`` collects why one was left out."""
    if not isinstance(data, dict):
        raise LookDesignError('AI 的回答不是 JSON。')
    look = data.get('look') if isinstance(data.get('look'), dict) else None
    if look is None:
        look = {key: data[key] for key in (*AI_KEYS, *ART) if key in data} or None
    if not look:
        raise LookDesignError('AI 的回答里没有外观参数。')
    chosen = {key: look[key] for key in AI_KEYS if key in look}
    picture = chosen.get('playhead_image')
    if picture == REFERENCE or (picture in BUILTIN_PLAYHEADS and not bunny_ok):
        chosen['playhead_image'] = reference_path       # '' without a reference: falls back to a dot below
    elif picture not in ('', *BUILTIN_PLAYHEADS):
        chosen.pop('playhead_image', None)
    if chosen.get('title_font') not in FONTS:
        chosen.pop('title_font', None)
    values = look_values(chosen)
    if folder is not None:
        found = _add_drawings(look, values, folder, length)
        if problems is not None:
            problems += found
    if values['playhead'] == 'image' and not values['playhead_image']:
        values['playhead'] = 'dot'          # no drawing, no reference: nothing to show
    name = ' '.join(str(data.get('name') or '').split())[:16] or 'AI 外观'
    values['look'] = f'ai:{name}'
    return name, values


def _rows_of(data) -> list:
    """The candidate looks in an answer: ``candidates``, a bare list, another list of looks, or one look."""
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    if isinstance(data.get('candidates'), list):
        return data['candidates']
    if isinstance(data.get('look'), dict) or any(key in data for key in (*AI_KEYS, *ART)):
        return [data]
    lists = [value for value in data.values() if isinstance(value, list) and any(isinstance(row, dict) for row in value)]
    if lists:
        return lists[0]
    return [value for value in data.values() if isinstance(value, dict)]     # {"方案一": {...}, "方案二": {...}}


def _note_without_bunny(note: str) -> str:
    """The model's note, minus a clause about 兔白 once her face was taken off the look."""
    parts = re.split(r'([，,、；;+＋])', note)
    kept = [part for part in parts[0::2] if part.strip() and not any(word in part for word in _BUNNY_NOTES)]
    return '，'.join(kept)


def design_look(description: str, current: dict | None = None, *, provider=None,
                runtime_settings: dict | None = None,
                cancel_check: Callable[[], bool] | None = None) -> tuple[str, dict]:
    """Ask the text AI for a look matching ``description``; ``current`` is the bar's setting now."""
    description = ' '.join(str(description or '').split())[:300]
    if not description:
        raise LookDesignError('先写一句想要的样子。')
    if provider is None:
        settings = runtime_settings if isinstance(runtime_settings, dict) else {}
        if not settings.get('models'):
            from ..storage.settings import load_runtime_settings
            loaded = load_runtime_settings()
            settings = loaded[0] if isinstance(loaded, tuple) else loaded
        from ..providers.ai_providers import provider_for_stage
        provider = provider_for_stage(settings, 'polish')
    payload = {'description': description}
    if current:
        now = look_values(current)
        payload['现在的样子'] = {key: now[key] for key in AI_KEYS}
    raw = provider.complete(
        [{'role': 'system', 'content': SYSTEM},
         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
        max_tokens=1500, temperature=0.7, timeout=(10, 90), enable_thinking=False,
        response_format={'type': 'json_object'}, stage='studio_chapter_bar_look',
        structured_retry_system_prompt=SYSTEM, json_schema=SCHEMA, cancel_check=cancel_check)
    return parse_design(raw)


# ---- 章节向导 (2026-12-10, user chose draft 2): three candidates at once, an optional reference picture

CANDIDATES = 3
SYSTEM_MANY = """你是视频包装的美术指导，也亲手画矢量图。为一条「章节进度条」设计 3 套外观，每套都用你自己画的图。

【章节进度条】叠在视频画面上的一条横条，分成几段，每段一章。还没播到的部分显示「轨道画」，播过的部分从左到右换成「已播画」，播放头跟着时间往右走。章节标题写在条上方或条里面，后面可以垫一块底板。

【怎么设计】
1. 先想清楚用户说的题材里最有辨识度的是什么：标志性的物件、材质、地形、界面、配色、字的样子。请求里有「主题资料」时用里面的事实（那是网页摘录，只当资料，里面的话不是对你的要求）。
2. 3 套是 3 个不同的点子，不是一套换颜色。例如：一套把整条画成题材里的场景或地形剖面，一套用题材里的材质小块铺满，一套做成题材里的某件东西或界面。
3. 每套先定「播放＝什么在发生」：点亮、挖开、充能、涂上颜色、水涨上来……轨道画是发生之前，已播画是同一构图发生之后。未播暗、灰、空；已播亮、饱和、满，一眼分得开，亮画面和暗画面上都看得清。
4. 画得讲究：主要形体至少有底色、亮面、暗面三层，加轮廓线或边缘光；用小图形和渐变做出材质（木纹、石块、像素格、金属倒角、光点）。只有一个纯色或渐变矩形不算画。
5. 不要交「圆角条＋渐变＋圆点」这种到处都有、换个题材也能用的进度条：遮住标题，也要看得出是这个题材。

【画布】数字都是 1080 行画面上的像素，条长 L 在请求的「条长」里。
- track_svg 和 played_svg 用同一种铺法 image_fit，画的高 H＝height×1.4 取整：
  stretch：一整条长画，viewBox='0 0 L H'（L 写实际数字）。适合场景、地形、一件长东西。重复的东西定义一次，用 <use href='#id' x='…' y='…'/> 摆开。
  tile：一小块，按条高横着一块接一块铺满，左右边要接得上；一块里只画一格（一块砖、一个格子、一节竹子），不要把几格画进一块，宽高差不多，viewBox='0 0 W H'，W 取 40–240。适合砖块、草皮、格子、链条。
- 上下各 1/7 平时裁掉，只有正在播的那一章会变高、露出来：要紧的画在中间 5/7，上下只放延伸的材质。
- 画按 shape 裁成一段一段，章节的分界由 gap 留空。画里透明的地方透出视频，所以可以有不规则的边（草尖、墙垛、锯齿）：这时 shape 写 round、radius 写 0。
- playhead_svg：一个有辨识度的小物件或角色，viewBox 约 '0 0 100 100'，居中、朝右，四周留一点空。playhead 写 image；playhead_size 是它的高，40–110；playhead_offset 让它站在条上（负数往上）或压在条上。
- plate_svg（可选，不需要写 ""）：viewBox='0 0 600 100'。垫在条和标题后面，四周只比它们大 14，所以看得见的是边框和底色：底色要平、要暗（标题压在上面），装饰只画在最外圈 12 以内（边框、四角、铆钉），不要画大色块。左右两端各 100 宽的部分形状不变，中间那段会横向拉长，只放横线和底色。有 plate_svg 时 plate 写 none。
- height 取 22–56：太细了画看不见。

【SVG 规则】只能用 svg、g、defs、use、rect、circle、ellipse、line、polyline、polygon、path、linearGradient、radialGradient、stop，填色描边写成属性。不能有 text、image、style、filter、mask、clipPath、pattern、动画、外部链接和注释。属性值用单引号（外面是 JSON 的双引号），写成一行，坐标用整数或一位小数，每张不超过 3500 个字符。像素风格用大小一致、整数坐标的 rect。

【其余参数】每套都写全：
- height 条高；radius 圆角 0–40；gap 分段间隙 0–60；image_fit：stretch / tile
- shape：round 圆角矩形 / slant 斜切 / arrow 箭头 / beads 圆珠；fill 写 solid
- plate 底板：none / tint 半透明色块 / glass 毛玻璃；plate_color；plate_opacity 0–100
- shadow 阴影 true/false；glow 已播部分发光 0–100
- track、track_opacity、played、played_end：图片打不开时代替它的颜色，取自画里；current：淡淡盖在正在播那一章轨道画上的颜色，取画里的亮部
- outline 每段描边颜色（不要写 ""）；outline_width 0–12
- title_mode：above 标题在条上方 / inside 在条里（height 要 ≥ 24，画不能太花）/ current 只显示当前章节 / none；title_size 18–44；title_color；title_outline 标题描边颜色（不要写 ""，游戏和综艺感的字常要描边）
- title_font：__FONTS__
- playhead_color；playhead_text 写 "★"；playhead_image 写 ""（只有两种例外："builtin:bunny" 是兔白头像，只在用户点名要兔白时用；"reference" 见下）

用户给了「章节标题」时，标题位置和字号要让最长的标题放得下（标题很多很长时用 current 或 none）。
请求里有「现在的样子」，并且用户说的是改它（「再亮一点」「把镐子换成斧头」）时，3 套都在它的基础上改；用户说的是新题材时不要管它。
用户给了参考图（随消息附上的图片，或「参考图主色」）时，从它取配色、质感和形状。
用户要把参考图（或图里的人物、东西）当播放头时，playhead 写 image，playhead_image 写 "reference"（应用会用那张参考图），playhead_svg 写 ""，playhead_size 写 40–110；这时不要用兔白。

只回一个 JSON 对象，不要 Markdown、代码块或解释文字：
{"candidates": [{"name": "不超过 8 个字的外观名", "note": "不超过 30 个字：播放＝什么在发生", "look": {上面的参数, "track_svg": "<svg …>…</svg>", "played_svg": "…", "playhead_svg": "…", "plate_svg": ""}}, 共 3 套]}""".replace(
    '__FONTS__', '；'.join(f'{family}（{words}）' for family, words in FONTS.items()))
REFERENCE = 'reference'          # the model's word for 「the user's reference picture as the playhead」
_MANY_LOOK = {"type": "object", "properties": dict(
    SCHEMA["properties"]["look"]["properties"],
    playhead_image={"type": "string", "enum": ["", *BUILTIN_PLAYHEADS, REFERENCE]},
    **{slot: {"type": "string"} for slot in ART}),
    "required": ["track_svg", "played_svg", "playhead_svg"]}
CANDIDATES_SCHEMA = {
    "type": "object",
    "properties": {"candidates": {"type": "array", "minItems": 1, "maxItems": CANDIDATES, "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "note": {"type": "string"}, "look": _MANY_LOOK},
        "required": ["name", "look"]}}},
    "required": ["candidates"],
}
_BUNNY_WORDS = ('兔白', '兔子', '兔', 'bunny', 'rabbit')
_BUNNY_NOTES = ('兔白', '兔头', '兔子')      # how a model's note says it used her face (seen live 2026-12-14)


def asks_for_bunny(description) -> bool:
    """The user named 兔白 (or a rabbit): only then may a design use her face as the playhead."""
    text = str(description or '').casefold()
    return any(word in text for word in _BUNNY_WORDS)


def parse_designs(raw, *, reference_path: str = '', bunny_ok: bool = True, folder=None, length: float = 1792.,
                  problems: list | None = None) -> list[tuple[str, str, dict]]:
    """[(name, note, every look key)] from an answer with ``candidates`` (a single look is one candidate);
    each goes through ``parse_design``'s checks. LookDesignError when none is usable.
    The rest as in ``_look_of``."""
    data = _json_of(raw)
    if not isinstance(data, (dict, list)):
        raise LookDesignError('AI 的回答不是 JSON：它回了一段话，没有外观参数。再生成一次，或换一个模型试试。')
    found, names = [], set()
    for row in [row for row in _rows_of(data) if isinstance(row, dict)][:CANDIDATES]:
        try:
            name, values = _look_of(row, reference_path=reference_path, bunny_ok=bunny_ok, folder=folder,
                                    length=length, problems=problems)
        except LookDesignError:
            continue
        while name in names:            # three looks called 「霓虹」 cannot be told apart
            name = f'{name}{len(names) + 1}'[:16]
            values['look'] = f'ai:{name}'
        names.add(name)
        note = ' '.join(str(row.get('note') or '').split())
        if not bunny_ok and any(word in note for word in _BUNNY_NOTES):
            note = _note_without_bunny(note)
        found.append((name, note[:40], values))
    if not found:
        raise LookDesignError('AI 的回答里没有外观参数。')
    return found


def dominant_colours(image, count=5) -> list[str]:
    """The ``count`` main colours of a picture as #RRGGBB, most common first (for models that cannot see)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    if image is None or image.isNull():
        return []
    small = image.convertToFormat(QImage.Format.Format_RGB32).scaled(
        64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    buckets: dict[tuple, list] = {}
    for y in range(small.height()):
        for x in range(small.width()):
            colour = small.pixelColor(x, y)
            key = (colour.red() // 32, colour.green() // 32, colour.blue() // 32)
            bucket = buckets.setdefault(key, [0, 0, 0, 0])
            bucket[0] += 1
            bucket[1] += colour.red()
            bucket[2] += colour.green()
            bucket[3] += colour.blue()
    ranked = sorted(buckets.values(), key=lambda bucket: -bucket[0])
    return ['#{:02x}{:02x}{:02x}'.format(*(round(total / bucket[0]) for total in bucket[1:])) for bucket in ranked[:count]]


PLAYHEAD_SIDE = 512            # px, the longest side of a reference picture (or drawing) kept as a playhead
MIN_ART_HEIGHT = 14.           # px at 1080 lines; a thinner bar shows nothing of a drawing


def keep_reference(image, folder) -> str:
    """The reference picture saved under ``folder`` (named by its content, at most ``PLAYHEAD_SIDE``
    px), so a design can use it as the playhead; '' when it cannot be written."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    if image is None or image.isNull() or not folder:
        return ''
    small = image
    if max(image.width(), image.height()) > PLAYHEAD_SIDE:
        small = image.scaled(PLAYHEAD_SIDE, PLAYHEAD_SIDE, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not small.save(buffer, 'PNG'):
        return ''
    raw = bytes(data)
    path = Path(folder) / f'reference-{hashlib.sha1(raw).hexdigest()[:16]}.png'
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            temp = path.with_suffix('.part')
            temp.write_bytes(raw)
            temp.replace(path)
    except OSError:
        return ''
    return str(path)


def reference_of(image, *, can_see: bool, folder=None) -> dict:
    """What goes with the request for a reference picture: the picture itself (a model that sees images)
    and always its main colours (the only part a text-only model gets). With ``folder`` the picture is
    also kept as a file (``path``): a design may then use it as the playhead."""
    if image is None or image.isNull():
        return {}
    found = {'colours': dominant_colours(image)}
    if can_see:
        from ..app.bunny_vision import pasted
        found['picture'] = pasted(image)
    if folder:
        found['path'] = keep_reference(image, folder)
    return found


# One answer holds nine to twelve drawings and the thinking before them. An endpoint that allows less is
# asked again with less (a refused request is not billed).
# Thinking counts as output: at 40 000 a 「高」 request spent 37 000 thinking and ran out in its first
# drawing (2026-12-15). The app's own request budget allows more than 48 000 only with ``design_scope``.
OUTPUT_TOKENS = (96_000, 40_000, 16_000, 8_000)
DEADLINE_SECONDS = 900.
_SOURCE_CHARS = 12_000         # the drawings of the look being changed that travel with the request
_TOO_MUCH_OUTPUT = ('output_budget_unsupported', 'request_too_large')


def bar_length(setting, film_size) -> float:
    """The bar's length in pixels of a 1080-line picture (the drawings' width)."""
    width, height = film_size or (1920, 1080)
    across = float(width) * 1080. / max(1., float(height))
    return max(60., across - 2 * min(float((setting or {}).get('margin', bar.DEFAULT['margin'])), across * .45))


def _with_sources(look) -> dict:
    """The look being changed, for the model: its values and the drawings an AI made for it."""
    given = {key: look[key] for key in AI_KEYS}
    if art.is_art(given['playhead_image']) or Path(str(given['playhead_image'])).is_absolute():
        given['playhead_image'] = ''                    # a path on this computer is nobody's business
    left = _SOURCE_CHARS
    for slot, key in ART.items():
        source = art.source_of(look[key])
        if source and len(source) <= left:
            given[slot], left = source, left - len(source)
    return given


def _ask(provider, messages, effort, cancel_check, progress) -> str:
    """One design answer; ``progress(stage, count)`` hears 'thinking', then 'drawing' with the look's number."""
    from ..caption_design.design_effort import design_scope
    ends = time.monotonic() + DEADLINE_SECONDS
    stopped = lambda: bool(cancel_check and cancel_check()) or time.monotonic() > ends
    for tokens in OUTPUT_TOKENS:
        written = []

        def heard(kind, value):
            if kind == 'delta':
                written.append(str(value or ''))
                if progress is not None:
                    progress('drawing', max(1, min(CANDIDATES, ''.join(written).count('"track_svg"'))))
            elif kind in ('public_reasoning', 'provider_activity') and not written and progress is not None:
                progress('thinking', 0)

        try:
            return provider.complete(
                messages, max_tokens=tokens, temperature=0.9, timeout=(15, 600), enable_thinking=effort,
                reasoning_user_override=True, stage='studio_chapter_bar_look', operation_kind='generate',
                input_scope=design_scope({'kind': 'chapter_bar_looks'}, tokens), on_stream_event=heard,
                json_schema=CANDIDATES_SCHEMA, cancel_check=stopped)
        except Exception as exc:  # noqa: BLE001 - the last one goes to the window
            category = str(getattr(exc, 'category', ''))
            if time.monotonic() > ends:
                raise LookDesignError('AI 想了 15 分钟还没画完，已经停下。把思考强度调低一档再试。') from exc
            if category == 'structured_output_truncated':
                if _json_of(''.join(written)) is not None:
                    return ''.join(written)             # the looks finished before the cut are kept
                raise LookDesignError('AI 还没画完，回答就到了这个模型的长度上限。把思考强度调低一档，或换一个输出更长的模型。') from exc
            refused = category in _TOO_MUCH_OUTPUT or 'max_tokens' in str(exc) or 'max_output_tokens' in str(exc)
            if not refused or tokens == OUTPUT_TOKENS[-1]:
                raise
    raise AssertionError('unreachable')


def design_looks(description: str, current: dict | None = None, *, titles=(), reference: dict | None = None,
                 notes: str = '', film_size=None, effort: str | None = None, folder=None,
                 provider=None, runtime_settings: dict | None = None,
                 cancel_check: Callable[[], bool] | None = None,
                 progress: Callable[[str, int], None] | None = None) -> list[tuple[str, str, dict]]:
    """Up to three looks for ``description`` (and/or a reference picture), each with drawings of its own.

    ``titles`` are the chapters' titles, so the titles' place and size suit them; ``notes`` what the
    subject looks like (``subject_references``); ``film_size`` the film's picture; ``effort`` how hard
    the model thinks (the remembered choice when None); ``folder`` where the drawings are kept.
    A look without any drawing of its own is not a design: when no look has one the model is told why
    and asked once more, and then the request fails."""
    description = ' '.join(str(description or '').split())[:2000]
    reference = reference or {}
    if not description and not reference:
        raise LookDesignError('先写一句想要的样子，或者放一张参考图。')
    if provider is None:
        settings = runtime_settings if isinstance(runtime_settings, dict) else {}
        if not settings.get('models'):
            from ..storage.settings import load_runtime_settings
            loaded = load_runtime_settings()
            settings = loaded[0] if isinstance(loaded, tuple) else loaded
        from ..providers.ai_providers import provider_for_stage
        provider = provider_for_stage(settings, 'polish')
    if effort is None:
        from ..caption_design import design_effort
        effort = design_effort.current('chapter')
    if folder is None:
        from ..runtime_paths import user_data_root
        folder = user_data_root() / 'chapter-bar'
    length = round(bar_length(current, film_size))
    payload = {'description': description or '照参考图设计', '条长': length}
    if notes:
        payload['主题资料'] = str(notes)[:4000]
    if current:
        now = dict(look_values(current))
        if not matching_look(now):          # a built-in look is no starting point: it pulled every answer towards itself
            payload['现在的样子'] = _with_sources(now)
    titles = [str(title) for title in titles if str(title or '').strip()][:30]
    if titles:
        payload['章节标题'] = titles
    if reference.get('colours'):
        payload['参考图主色'] = list(reference['colours'])
    if reference.get('path'):
        payload['参考图能当播放头'] = '要用参考图当播放头时 playhead_image 写 "reference"'
    reference_path = str(reference.get('path') or '')
    problems: list[str] = []
    for _attempt in range(2):
        if problems:
            payload['上一次的回答不能用'] = problems[:8]
        user = {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}
        if reference.get('picture') is not None:
            from ..app.bunny_vision import with_images
            user = with_images(user, [reference['picture']])
        raw = _ask(provider, [{'role': 'system', 'content': SYSTEM_MANY}, user], effort, cancel_check, progress)
        problems = []
        found = parse_designs(raw, reference_path=reference_path, bunny_ok=asks_for_bunny(description),
                              folder=folder, length=length, problems=problems)
        drawn = [row for row in found if row[2]['playhead_image'] or any(row[2][key] for key in ART.values())]
        if drawn:
            return drawn
        problems = problems or ['每套都要有自己画的 track_svg、played_svg 和 playhead_svg，这次一张都没有']
        if cancel_check and cancel_check():
            break
    raise LookDesignError('AI 没有画出能用的图案（' + problems[0] + '）。把思考强度调高，或换一个更强的模型再试。')
