"""Expand a reviewed selection into host-native presentation values, without Qt."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import replace
import hashlib
import re

from ..caption_style.text_marks import layer_marks, with_marks
from ..caption_style.web_placement import normalize_placement
from . import caption_components, caption_kits, caption_templates
from .web_theme import WEB_THEME_SCHEMA, WEB_THEME_VERSION

POSITIONS = {'top': (.5, .18), 'left': (.32, .18), 'right': (.68, .18),
             'center': (.5, .5), 'bottom': (.5, .85)}
SCALES = {'small': .72, 'medium': .91, 'large': 1.10, 'xl': 1.28}
STRENGTHS = ('soft', 'normal', 'strong')
_OWN = re.compile(r'bunny-huazi-[0-9a-f]{20}').fullmatch


def ordered(project):
    return sorted(project.cues, key=lambda c: (c.start_ms, c.end_ms))


def rows(project):
    assigned = {s.id: s.style_id for s in project.speakers}
    result = []
    for n, cue in enumerate(ordered(project), 1):
        usual = assigned.get(cue.speaker_id, 'default')
        custom = (cue.style_id != usual or cue.base_preset_id not in ('', usual)
                  or cue.raw_ass_override or cue.effect_id not in ('', 'none')
                  or set(cue.transform) - {'initial_layout', 'display_handoff', 'display_timing_receipt'}
                  or set(cue.appearance_override) - {'translation_group', 'text_alignment'})
        result.append(dict(id=n, start=cue.start_ms / 1000, end=cue.end_ms / 1000,
                           speaker=cue.speaker_id, text=cue.text, protected=bool(custom)))
    return result


def theme(look, strength, palette):
    if len(palette) != 2 or not all(re.fullmatch('#[0-9A-Fa-f]{6}', color) for color in palette):
        raise ValueError('花字需要两种强调色')
    level = STRENGTHS.index(strength)
    colors = dict(accent=palette[0], accent2=palette[1])
    if look in caption_kits.KITS:
        spec = dict(version=11, kit=look, energy=caption_kits.ENERGIES[level])
    elif look in ('hud-lock', 'vhs-signal'):
        spec = dict(version=12, template=look, intensity=caption_templates.INTENSITIES[level])
    else:
        raise ValueError('未知的花字外观')
    name = '兔白花字 · ' + look + ' · ' + ('轻', '中', '强')[level]
    return dict(schema=WEB_THEME_SCHEMA, version=WEB_THEME_VERSION, name=name, concept=name,
                **caption_components.compose(dict(spec, palette=colors)))


def placement(item):
    x, y = POSITIONS[item['position']]
    fit = float(item.get('fit', 1.0))
    if not .35 <= fit <= 1.0:
        raise ValueError('花字安全缩放系数超出范围')
    scale = SCALES[item['size']] * fit
    return normalize_placement(dict(x=x, y=y, originX=.5, originY=.85, scaleX=scale, scaleY=scale))


def expand(project, plan, preflight, recipe):
    cues = ordered(project)
    source = rows(project)
    styles = {s.id: s for s in project.styles}
    recipes = dict(project.style_recipes)
    style_ids, appearances, transforms, generated = {}, {}, {}, {}
    if len(set(plan['looks'])) > 3:
        raise ValueError('整片最多三种花字')
    for item in plan['items']:
        n, word = item['id'], item['word']
        if type(n) is not int or not 1 <= n <= len(cues):
            raise ValueError('找不到花字指定的字幕')
        cue = cues[n-1]
        if source[n-1]['protected'] and n not in plan.get('explicit_ids', ()):
            raise ValueError(f'第 {n} 句已有自设外观')
        if cue.id in style_ids or cue.end_ms - cue.start_ms < 1200 or not word.strip() or word not in cue.text:
            raise ValueError(f'第 {n} 句不适合这项花字')
        key = item['look'], item['strength']
        if key[0] not in plan['looks']:
            raise ValueError('未列入方案的花字外观')
        if key not in generated:
            doc = preflight(theme(*key, plan['palette']))
            fingerprint = hashlib.sha256(repr(doc).encode()).hexdigest()[:20]
            sid = 'bunny-huazi-' + fingerprint
            style = replace(styles['default'], id=sid, name=doc['name'])
            data = recipe(style, doc)
            if sid in styles and (styles[sid] != style or recipes.get(sid) != data):
                raise ValueError('同名花字样式已改动，请先确认外观')
            styles[sid], recipes[sid], generated[key] = style, data, sid
        style_ids[cue.id] = generated[key]
        start = cue.text.index(word)
        mark = dict(start=start, end=start+len(word), bold=True, highlight=True)
        marks = list(layer_marks(cue))
        if _OWN(cue.style_id):
            marks = _without_emphasis(marks)
        appearances[cue.id] = with_marks(cue, [*marks, mark])
        transforms[cue.id] = dict(cue.transform, web_placement=placement(item))
    return dict(style_ids=style_ids, appearance_overrides=appearances, transform_overrides=transforms,
                styles=list(styles.values()), style_recipes=recipes)


def _without_emphasis(marks):
    for i in reversed(range(len(marks))):
        if marks[i].get('bold') and marks[i].get('highlight'):
            return marks[:i] + marks[i+1:]
    return marks


def removal(project):
    speakers = {s.id:s.style_id for s in project.speakers}
    normal = defaultdict(Counter)
    available = {s.id for s in project.styles if not _OWN(s.id)}
    for cue in project.cues:
        if cue.style_id in available:
            normal[cue.speaker_id][cue.style_id] += 1
    style_ids, appearances, transforms = {}, {}, {}
    for cue in project.cues:
        if not _OWN(cue.style_id):
            continue
        choices = normal[cue.speaker_id].most_common(1)
        fallback = speakers.get(cue.speaker_id, 'default')
        style_ids[cue.id] = choices[0][0] if choices else fallback if fallback in available else 'default'
        appearances[cue.id] = with_marks(cue, _without_emphasis(list(layer_marks(cue))))
        transform = deepcopy(cue.transform)
        transform.pop('web_placement', None)
        transforms[cue.id] = transform
    if not style_ids:
        raise ValueError('没有兔白套用的花字')
    keep = available | set(speakers.values()) | {c.base_preset_id for c in project.cues if c.id not in style_ids}
    return dict(style_ids=style_ids, appearance_overrides=appearances, transform_overrides=transforms,
                styles=[s for s in project.styles if s.id in keep],
                style_recipes={k:v for k,v in project.style_recipes.items() if k in keep or not _OWN(k)})
