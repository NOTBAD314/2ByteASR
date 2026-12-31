"""Carry ASS anchors from their script coordinate system into Studio's cue transform."""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

PLACEMENT = 'imported_ass_placement'
_STYLE = 'name fontname fontsize primarycolour secondarycolour outlinecolour backcolour bold italic underline strikeout scalex scaley spacing angle borderstyle outline shadow alignment marginl marginr marginv encoding'.split()
_EVENT = 'layer start end style name marginl marginr marginv effect text'.split()
_NUMBER = r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)'
_POINT = re.compile(r'\\(pos|move)\s*\(([^()]*)\)', re.I)
_ALIGN = re.compile(r'\\an([1-9])(?!\d)', re.I)
_BLOCK = re.compile(r'\{([^{}]*)\}')


def _integer(value, fallback):
    try:
        return int(value)
    except (ValueError, TypeError):
        return fallback


def _resolution(info):
    width, height = (_integer(info.get(key), 0) for key in ('playresx', 'playresy'))
    if width <= 0 and height <= 0:
        return 384, 288
    if width <= 0:
        width = 1280 if height == 1024 else round(height * 4/3)
    if height <= 0:
        height = 1024 if width == 1280 else round(width * 3/4)
    return max(1, width), max(1, height)


def _top_tags(text):
    for block in _BLOCK.findall(text):
        start, depth = None, 0
        for index, char in enumerate(block):
            if char == '\\' and not depth:
                if start is not None:
                    yield block[start:index].rstrip()
                start = index
            elif char == '(':
                depth += 1
            elif char == ')':
                depth = max(0, depth-1)
        if start is not None:
            yield block[start:].rstrip()


def parse_ass_placements(text):
    section, info, styles, events = '', {}, {}, {}
    style_fields, event_fields = _STYLE, _EVENT
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith('[') and line.endswith(']'):
            section = line.casefold()
            continue
        field, separator, value = line.partition(':')
        if not separator:
            continue
        field, value = field.casefold(), value.strip()
        if section == '[script info]':
            info[field] = value
        elif section == '[v4+ styles]' and field == 'format':
            style_fields = [key.strip().lower() for key in value.split(',')]
        elif section == '[v4+ styles]' and field == 'style':
            style = dict(zip(style_fields, (part.strip() for part in value.split(','))))
            styles[style.get('name', '').casefold()] = style
        elif section == '[events]' and field == 'format':
            event_fields = [key.strip().lower() for key in value.split(',')]
        elif section == '[events]' and field == 'dialogue':
            events[number] = dict(zip(event_fields, value.split(',', max(0, len(event_fields)-1))))
    width, height = _resolution(info)
    placements = {}
    for number, event in events.items():
        style = styles.get(event.get('style', '').strip().casefold(), styles.get('default', {}))
        alignment = _integer(style.get('alignment'), 2)
        if not 1 <= alignment <= 9:
            alignment = 2
        alignment_tag = position_tag = ''
        values = []
        for tag in _top_tags(event.get('text', '')):
            match = _ALIGN.fullmatch(tag)
            if match and not alignment_tag:
                alignment, alignment_tag = int(match[1]), tag
            match = _POINT.fullmatch(tag)
            if match and not position_tag:
                parts = [part.strip() for part in match[2].split(',')]
                counts = (2,) if match[1].lower() == 'pos' else (4, 6)
                if len(parts) in counts and all(re.fullmatch(_NUMBER, part) for part in parts):
                    parsed = list(map(float, parts))
                    if all(math.isfinite(point) for point in parsed):
                        values, position_tag = parsed, tag
        margins = [(_integer(event.get(key), 0) or _integer(style.get(key), 10))
                   for key in ('marginl', 'marginr', 'marginv')]
        placements[number] = dict(res=[width,height], alignment=alignment, an=alignment_tag,
                                  tag=position_tag, values=values, margins=margins)
    return placements


def anchor_fields(placement, width, height):
    source_w, source_h = placement['res']
    alignment, margins = placement['alignment'], placement['margins']
    pos = placement['values']
    left, right, vertical = margins
    src_x, src_y = (pos[:2] if pos else ((left, source_w/2, source_w-right)[(alignment-1)%3],
                                         (source_h-vertical, source_h/2, vertical)[(alignment-1)//3]))
    return dict(position_x=src_x*width/source_w, position_y=src_y*height/source_h, alignment=alignment)


def bind_ass_placement(project, plan):
    indexed = {}
    for identity, instance in plan.instances.items():
        # Locally aligned lyrics have word timings but no subtitle file.
        if instance.get('kind') == 'local_lyrics_alignment':
            continue
        path = Path(instance['path'])
        if path.suffix.casefold() != '.ass':
            continue
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != instance['sha256']:
            raise ValueError(f'{path.name} 已在预览后改变；请重新导入。')
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'gb18030')
        indexed[identity] = parse_ass_placements(text)
    if not indexed:
        return
    width = int(project.render_settings.get('play_res_x', 1920))
    height = int(project.render_settings.get('play_res_y', 1080))
    for cue in plan.cues:
        source = plan.cue_sources[cue.id]
        if source['instance_id'] not in indexed:
            continue
        placement = indexed[source['instance_id']].get(source['file_number'])
        if placement is None:
            continue
        authored = anchor_fields(placement, width, height)
        cue.transform.update(authored, position_locked=True, _canvas_transform=True,
                             imported_ass_placement=dict(placement, authored=authored))


def unedited_ass_placement(transform, effect_id):
    record = (transform or {}).get(PLACEMENT)
    if (isinstance(record, dict) and record.get('authored') and effect_id in ('', 'none')
            and transform.get('position_locked') and transform.get('anchor_x') is None and transform.get('anchor_y') is None
            and all(transform.get(key) == value for key, value in record['authored'].items())):
        return record
    return None


def export_position_tags(record, width, height):
    alignment = int(record['alignment'])
    an = record.get('an', '')
    tag = record.get('tag', '')
    source_w, source_h = record['res']
    same_resolution = (source_w, source_h) == (width, height)
    if not _ALIGN.fullmatch(an):
        an = rf'\an{alignment}'
    values = record['values']
    if same_resolution and values and _POINT.fullmatch(tag) and all(
            re.fullmatch(_NUMBER, value.strip()) for value in _POINT.fullmatch(tag)[2].split(',')):
        return an + tag
    if len(values) in (4, 6):
        coords = [values[0]*width/source_w, values[1]*height/source_h,
                  values[2]*width/source_w, values[3]*height/source_h, *values[4:]]
        return an + r'\move(' + ','.join(format(value, '.12g') for value in coords) + ')'
    point = anchor_fields(record, width, height)
    return an + r'\pos(' + format(point['position_x'], '.12g') + ',' + format(point['position_y'], '.12g') + ')'
