"""Report declared lettering treatments without treating their count as a quality score."""
from __future__ import annotations

import re

_THICKNESS = re.compile(r'厚重(?:的)?(?:立体|立體|字体|字體|字面|文字|字)|厚实立体|厚實立體|挤出厚度|擠出厚度|立体厚字|立體厚字|\bextruded (?:type|letters|text)\b', re.I)
_NEGATE = re.compile(r'不要|不使用|去掉|去除|不需要|避免|别|別|不用|无须|無須|不想|拒绝|拒絕|取消|\b(?:no|not|without|avoid|remove)\b', re.I)


def _wants_depth(prompt):
    return any(_THICKNESS.search(part) and not _NEGATE.search(part)
               for part in re.split(r'[，,。!！?？;；\n]', str(prompt or '')))


_COLOUR = re.compile(r'#[0-9a-f]{3,8}\b|(?:rgb|hsl)a?\([^)]*\)', re.I)
_COPY = re.compile(r'\{\{(?:text|words)\}\}')


def _split(value: str) -> list[str]:
    """Comma-separated layers of one CSS value, commas inside brackets kept."""
    rows, depth, start = [], 0, 0
    for index, char in enumerate(value):
        depth += (char == '(') - (char == ')')
        if char == ',' and depth == 0:
            rows.append(value[start:index])
            start = index + 1
    return rows + [value[start:]]


def _hard_shadows(css: str) -> int:
    """The most solid (unblurred) text shadows any one rule stacks: an edge, a side, a thickness."""
    most = 0
    for value in re.findall(r'text-shadow\s*:\s*([^;}]+)', css, re.I):
        solid = 0
        for layer in _split(value):
            numbers = re.findall(r'(?<![\w#.])-?(?:\d+\.?\d*|\.\d+)(?:[a-z%]*)', _COLOUR.sub(' ', re.sub(r'(?:calc|var)\([^)]*\)+', ' 1px ', layer)))
            solid += len(numbers) >= 2 and (len(numbers) < 3 or not re.search(r'[1-9]', numbers[2]))
        most = max(most, solid)
    return most


def _glows(css: str) -> int:
    """The most blurred layers any one rule stacks: a lit tube needs a core, a halo and a spill."""
    most = 0
    for value in re.findall(r'text-shadow\s*:\s*([^;}]+)', css, re.I):
        most = max(most, len(_split(value)))
    return most


def treatments(theme) -> dict:
    """What is done to the letters, and how many parts stand around them."""
    html, css = str(theme.get('cueHtml', '')), str(theme.get('cueCss', ''))+str(theme.get('stageCss', ''))
    lowered = css.lower()
    found = {}
    if 'background-clip:text' in re.sub(r'\s+', '', lowered) and 'gradient(' in lowered:
        found['material'] = '字面填了材质'
    strokes = re.findall(r'text-stroke(?:-width)?\s*:\s*([^;}]+)', lowered)
    if any(not re.match(r'\s*0(?:px|em)?\b(?!\.)', value) for value in strokes):
        found['outline'] = '有描边'
    if _hard_shadows(css) >= 2:
        found['depth'] = '有实色厚度或硬边'
    elif _glows(css) >= 3:
        found['glow'] = '有成层的发光'
    if re.search(r'filter\s*:\s*[^;}]*url\(', lowered) and re.search(r'<fe(?:composite|displacementmap|turbulence)\b', html, re.I):
        found['filter'] = '有受光边或毛糙边'
    if len(_COPY.findall(html)) >= 3:
        found['layers'] = '字分了三层以上'
    parts = set()
    for selector, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
        if re.search(r'(?:background(?:-image|-color)?|box-shadow|border(?:-\w+)?|clip-path)\s*:', body, re.I) and 'clip:text' not in re.sub(r'\s+', '', body.lower()):
            parts.update(re.findall(r'\.([\w-]+)', selector)[-1:])
    shapes = len(re.findall(r'<(?:path|polygon|polyline|rect|circle|ellipse)\b', html, re.I))
    if len(parts) + min(shapes, 6) >= 4:
        found['surroundings'] = '有成形的周边结构'
    return found


def problems(theme, *, raw_prompt: str = '', receipt=None) -> list[str]:
    """Why this one goes back; [] when it stands."""
    if (receipt or {}).get('component_definition') or (theme.get('motionSpec') or {}).get('template'):
        return ['交回的是内置组件或模板，不是为这个主题做的设计；请写出自己的 HTML、CSS 和动作。']
    if not _wants_depth(raw_prompt):
        return []
    # A stroke, a glow or a decorative frame alone doesn't establish depth.
    css = re.sub(r'/\*.*?\*/', '', str(theme.get('cueCss', '')), flags=re.S)
    if re.search(r'(?:translateZ|rotate[XY]|perspective)\s*\(', css, re.I):
        return []
    for value in re.findall(r'text-shadow\s*:\s*([^;}]+)', css, re.I):
        for layer in _split(value):
            offsets = _COLOUR.sub(' ', layer).split()
            if (len(offsets) >= 2 and any(re.search(r'[1-9]', v) for v in offsets[:2])
                    and (len(offsets) == 2 or re.fullmatch(r'0(?:\.0+)?(?:px|em)?', offsets[2]))):
                return []
    return ['用户明确要求厚重立体字。请在不遮挡笔画的前提下表现字的厚度，保留原有布局和配色。']


def better(before: dict, after: dict, raw_prompt: str = '') -> bool:
    """Only replace a draft when its concrete unmet requirement was resolved."""
    return bool(problems(before, raw_prompt=raw_prompt)) and not problems(after, raw_prompt=raw_prompt)
