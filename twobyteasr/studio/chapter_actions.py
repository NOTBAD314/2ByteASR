"""Chapter actions shared by MCP callers. No widgets, dialogs, or writes to the project."""
from __future__ import annotations

from math import isfinite

from ..playback import chapter_bar_looks as looks
from ..playback import chapter_progress_bar as bar
from ..timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
from . import chapter_plan_ai as plan


def _lines(project):
    return plan.spoken(projected_cues(project, domain='timeline'))


def get_chapter_bar(project):
    setting = bar.of_project(project)
    for key in bar.IMAGE_KEYS:
        if setting[key] and setting[key] not in bar.BUILTIN_IMAGES:
            setting[key] = '(project image)'
    return dict(setting=setting, duration_ms=int(timeline_duration_ms(project)),
                caption_color=next((style.primary_color for style in project.styles if style.id == 'default'), ''))


def propose_chapters(project, chapters=None, count=0):
    duration = int(timeline_duration_ms(project))
    if duration <= 0:
        raise ValueError('工程没有可用时长')
    if chapters is not None:
        return validate_rows(project, chapters, duration)
    if type(count) is not int or not 0 <= count <= 100:
        raise ValueError('count 应为 0–100 的整数')
    cues = _lines(project)
    if not cues:
        raise ValueError('工程没有字幕，请指定章节时间')
    # Use actual sentence starts, choosing the one nearest each ideal division.
    starts = {int(c.start_ms): c for c in cues if 0 < int(c.start_ms) < duration}
    count = min(count or plan.auto_range(duration)[0], len(starts) + 1)
    cuts = sorted({min(starts, key=lambda ms: abs(ms - duration * i / count)) for i in range(1, count)})
    return validate_rows(project, [
        dict(start_ms=ms, title=plan.clean_title((starts[ms] if ms else cues[0]).text) or f'第{i+1}章')
        for i, ms in enumerate([0, *cuts])], duration)


def validate_rows(project, chapters, duration):
    if not isinstance(chapters, list) or not chapters:
        raise ValueError('chapters 必须是非空数组')
    refs, ids, rows = None, set(), []
    for index, item in enumerate(chapters):
        label = f'chapters[{index}]'
        if not isinstance(item, dict) or set(item) - {'id', 'title', 'summary', 'start_ref', 'start_ms', 'end_ms', 'color'}:
            raise ValueError(f'{label} 字段错误')
        row = dict(item)
        if 'start_ref' in row:
            if refs is None:
                refs = {str(c.id): int(c.start_ms) for c in _lines(project)}
            ref = row.pop('start_ref')
            if not isinstance(ref, str) or ref not in refs or 'start_ms' in row:
                raise ValueError(f'{label}.start_ref 必须引用当前工程字幕，不能同时传 start_ms')
            row['start_ms'] = refs[ref]
        start = row.get('start_ms')
        if type(start) is not int or not 0 <= start < duration or (rows and start <= rows[-1]['start_ms']):
            raise ValueError(f'{label}.start_ms 超出时长或未递增')
        for key in ('title', 'summary', 'color', 'id'):
            if key in row and not isinstance(row[key], str):
                raise ValueError(f'{label}.{key} 应为文字')
        if 'id' in row:
            if not row['id'] or row['id'] in ids:
                raise ValueError(f'{label}.id 为空或重复')
            ids.add(row['id'])
        if len(row.get('summary', '')) > bar.SUMMARY_LIMIT:
            raise ValueError(f'{label}.summary 过长')
        rows.append(row)
    for i, row in enumerate(rows):
        stop = rows[i+1]['start_ms'] if i+1 < len(rows) else duration
        end = row.setdefault('end_ms', stop)
        if type(end) is not int or not row['start_ms'] < end <= stop:
            raise ValueError(f'chapters[{i}].end_ms 与下一章重叠或超出范围')
    clean = bar.clean_chapters(rows)
    for index, row in enumerate(rows):
        if row.get('color') and not clean[index].get('color'):
            raise ValueError(f'chapters[{index}].color 颜色无效')
    return clean


def design_chapter_bar_look(project, look=None):
    """Return only the proposed fields so user images are never round-tripped."""
    if look is None:
        color = get_chapter_bar(project)['caption_color']
        look = dict(played=color if bar.normalized(dict(played=color))['played'] == color else bar.DEFAULT['played'],
                    position='top', enabled=True)
    if not isinstance(look, dict) or not look:
        raise ValueError('look 必须是非空对象')
    changes = dict(look)
    if changes.get('playhead') == 'bunny':
        changes.update(playhead='image', playhead_image='builtin:bunny')
        changes.setdefault('playhead_size', 56)
    for key, value in changes.items():
        if key not in bar.DEFAULT or key == 'chapters':
            raise ValueError(f'look.{key} 未知字段')
        default = bar.DEFAULT[key]
        if type(default) is int:
            if type(value) not in (int, float) or not -10000 <= value <= 10000 or not isfinite(value):
                raise ValueError(f'look.{key} 需要有限数值')
        elif type(value) is not type(default):
            raise ValueError(f'look.{key} 类型错误')
        if key.endswith('_image') and value and value not in bar.BUILTIN_IMAGES:
            raise ValueError(f'look.{key} 只可使用内置图像')
    checked = bar.normalized(changes)
    checked.update(looks.look_values(changes))
    for key, value in changes.items():
        if checked[key] != value:
            raise ValueError(f'look.{key} 值无效或超出范围')
    return {key: checked[key] for key in changes}


def apply_chapter_bar_look(project, look, colors=None):
    result = bar.of_project(project)
    if look is not None or colors is None:
        if look is None:
            raise ValueError('需要指定 look 或 colors')
        result.update(design_chapter_bar_look(project, look))
    if colors is not None:
        rows = {row['id']: row for row in result['chapters']}
        if not isinstance(colors, dict) or not colors or set(colors) - rows.keys():
            raise ValueError('colors 应为章节 ID 到颜色的映射')
        for key, color in colors.items():
            rows[key]['color'] = color
        result['chapters'] = validate_rows(project, result['chapters'], int(timeline_duration_ms(project)))
    return result


def apply_chapters(project, chapters, look=None):
    result = bar.of_project(project)
    if chapters is None:
        raise ValueError('需要指定 chapters')
    result.update(chapters=propose_chapters(project, chapters), enabled=True)
    if look is not None:
        result.update(design_chapter_bar_look(project, look))
    return result
