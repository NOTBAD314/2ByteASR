"""AI 设计 for the 章节进度条: one sentence in, a whole look out (2026-12-09, user).

The model only chooses values the bar already knows (``chapter_progress_bar.LOOK_KEYS``); it never
makes pictures. Its answer goes through ``chapter_bar_looks.look_values`` (ranges, choices,
colours), so a strange answer can only give a strange but valid look. Plain data in and out:
safe to run off the GUI thread.
"""
from __future__ import annotations

import json
from typing import Callable

from ..playback import chapter_progress_bar as bar
from ..playback.chapter_bar_looks import look_values

# The model may set these; pictures and the font stay the user's choice.
AI_KEYS = tuple(key for key in bar.LOOK_KEYS if key not in ('track_image', 'played_image', 'look', 'title_font'))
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
- playhead_image：只能写 "builtin:bunny"（兔白头像）或 ""；只有 playhead 为 image 时才有用
颜色都写 #RRGGBB。进度条要在亮的和暗的画面上都看得清，已播和未播要分得开。用户给了「现在的样子」时，按描述在它的基础上改。"""

_COLOUR = {"type": "string"}
_PROPERTIES = dict(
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


def _json_of(raw):
    """The model's answer as JSON (inside a fenced block, or the outermost braces of a wordy answer);
    None when there is none."""
    text = str(raw or '').strip()
    if text.startswith('```'):
        text = '\n'.join(line for line in text.splitlines() if not line.strip().startswith('```'))
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        try:
            return json.loads(text[start:end + 1]) if 0 <= start < end else None
        except ValueError:
            return None


def parse_design(raw) -> tuple[str, dict]:
    """(name, every look key) from the model's answer; LookDesignError when it has no look."""
    return _look_of(_json_of(raw))


def _look_of(data) -> tuple[str, dict]:
    if not isinstance(data, dict):
        raise LookDesignError('AI 的回答不是 JSON。')
    look = data.get('look') if isinstance(data.get('look'), dict) else None
    if look is None:
        look = {key: data[key] for key in AI_KEYS if key in data} or None
    if not look:
        raise LookDesignError('AI 的回答里没有外观参数。')
    chosen = {key: look[key] for key in AI_KEYS if key in look}
    if chosen.get('playhead_image') not in ('', *BUILTIN_PLAYHEADS):
        chosen.pop('playhead_image', None)
    values = look_values(chosen)
    if values['playhead'] == 'image' and not values['playhead_image']:
        values['playhead'] = 'dot'          # the model cannot hand over a picture of its own
    name = ' '.join(str(data.get('name') or '').split())[:16] or 'AI 外观'
    values['look'] = f'ai:{name}'
    return name, values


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
SYSTEM_MANY = SYSTEM.replace(
    '只回 JSON：{"name": "不超过 8 个字的外观名", "look": {...}}。',
    '一次给 3 套差别明显的候选（形状、配色或播放头至少有一样不同），只回 JSON：'
    '{"candidates": [{"name": "不超过 8 个字的外观名", "note": "不超过 20 个字，说这套的特点", "look": {...}}, …]}。'
    '每套的 look 都按下面的说明写全。') + """
用户给了「章节标题」时，标题位置和字号要让最长的标题放得下（标题很多很长时用 current 只显示当前章节或 none）。
用户给了参考图（随消息附上的图片，或「参考图主色」）时，从它取配色、质感和形状。"""
CANDIDATES_SCHEMA = {
    "type": "object",
    "properties": {"candidates": {"type": "array", "minItems": 1, "maxItems": CANDIDATES, "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "note": {"type": "string"}, "look": SCHEMA["properties"]["look"]},
        "required": ["name", "look"]}}},
    "required": ["candidates"],
}


def parse_designs(raw) -> list[tuple[str, str, dict]]:
    """[(name, note, every look key)] from an answer with ``candidates`` (a single look is one candidate);
    each goes through ``parse_design``'s checks. LookDesignError when none is usable."""
    data = _json_of(raw)
    if not isinstance(data, dict):
        raise LookDesignError('AI 的回答不是 JSON。')
    rows = data.get('candidates') if isinstance(data.get('candidates'), list) else [data]
    found, names = [], set()
    for row in rows[:CANDIDATES]:
        if not isinstance(row, dict):
            continue
        try:
            name, values = _look_of(row)
        except LookDesignError:
            continue
        while name in names:            # three looks called 「霓虹」 cannot be told apart
            name = f'{name}{len(names) + 1}'[:16]
            values['look'] = f'ai:{name}'
        names.add(name)
        found.append((name, ' '.join(str(row.get('note') or '').split())[:30], values))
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


def reference_of(image, *, can_see: bool) -> dict:
    """What goes with the request for a reference picture: the picture itself (a model that sees images)
    and always its main colours (the only part a text-only model gets)."""
    if image is None or image.isNull():
        return {}
    found = {'colours': dominant_colours(image)}
    if can_see:
        from ..app.bunny_vision import pasted
        found['picture'] = pasted(image)
    return found


def design_looks(description: str, current: dict | None = None, *, titles=(), reference: dict | None = None,
                 provider=None, runtime_settings: dict | None = None,
                 cancel_check: Callable[[], bool] | None = None) -> list[tuple[str, str, dict]]:
    """Three looks for ``description`` (and/or a reference picture) in one request; ``titles`` are the
    chapters' titles, so the titles' place and size suit them."""
    description = ' '.join(str(description or '').split())[:300]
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
    payload = {'description': description or '照参考图设计'}
    if current:
        now = look_values(current)
        payload['现在的样子'] = {key: now[key] for key in AI_KEYS}
    titles = [str(title) for title in titles if str(title or '').strip()][:30]
    if titles:
        payload['章节标题'] = titles
    if reference.get('colours'):
        payload['参考图主色'] = list(reference['colours'])
    user = {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}
    if reference.get('picture') is not None:
        from ..app.bunny_vision import with_images
        user = with_images(user, [reference['picture']])
    raw = provider.complete(
        [{'role': 'system', 'content': SYSTEM_MANY}, user],
        max_tokens=3500, temperature=0.8, timeout=(10, 120), enable_thinking=False,
        response_format={'type': 'json_object'}, stage='studio_chapter_bar_look',
        structured_retry_system_prompt=SYSTEM_MANY, json_schema=CANDIDATES_SCHEMA, cancel_check=cancel_check)
    return parse_designs(raw)
