"""Chapters for other places: video sites, documents, tables, and the chapter bar of this application."""
from __future__ import annotations

import csv
import io
import json

from .contract import CONTENT_TYPES, Chapter, Understanding

SUMMARY_LIMIT = 80                  # what the chapter bar keeps of a summary
YOUTUBE_SHORTEST_MS = 10_000        # YouTube: first stamp 0:00, at least three, each chapter 10 seconds or longer
FORMATS = ('youtube', 'bilibili', 'markdown', 'csv', 'json', 'chapter_bar')


def stamp(ms: int) -> str:
    """``m:ss``, or ``h:mm:ss`` from the first hour on."""
    seconds = ms // 1000
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f'{hours}:{minutes:02d}:{seconds % 60:02d}' if hours else f'{minutes}:{seconds % 60:02d}'


def _line(text: str) -> str:
    return ' '.join(text.split())


def stamps(chapters: list[Chapter]) -> list[tuple[int, str]]:
    """(whole second in ms, title), first at 0, every one at least ten seconds after the one before."""
    rows: list[tuple[int, str]] = []
    for row in chapters:
        at = row.start_ms // 1000 * 1000 if rows else 0
        if rows and at - rows[-1][0] < YOUTUBE_SHORTEST_MS:
            continue
        rows.append((at, _line(row.title)))
    if len(rows) > 1 and chapters[-1].end_ms - rows[-1][0] < YOUTUBE_SHORTEST_MS:
        rows.pop()
    return rows


def youtube(result: Understanding, detail='standard') -> tuple[str, list[str]]:
    """(text for the description, why YouTube would ignore it)."""
    rows = stamps(result.chapters[detail])
    problems = [] if len(rows) >= 3 else [f'YouTube 至少需要 3 个时间戳，这里只有 {len(rows)} 个，不会显示为章节']
    # YouTube reads the first line that looks like a stamp: nothing in a title may look like one or like markup.
    return '\n'.join(f'{stamp(ms)} {title.replace("<", "〈").replace(">", "〉")}' for ms, title in rows), problems


def bilibili(result: Understanding, detail='standard') -> str:
    """Time and title per line, for a comment or the description. Players link the times; there is no stated limit to check."""
    return '\n'.join(f'{stamp(ms)} {title}' for ms, title in stamps(result.chapters[detail]))


def markdown(result: Understanding, detail='standard') -> str:
    lines = [f'# {_line(result.video.title) or "章节"}', '']
    for row in result.chapters[detail]:
        lines += [f'## {stamp(row.start_ms)}–{stamp(row.end_ms)} {_line(row.title)}', '', f'{CONTENT_TYPES[row.content_type]}'
                  + (f' · {"、".join(row.roles[:5])}' if row.roles else ''), '', row.summary_text, '']
        lines += [f'- {stamp(moment.ms)} {_line(moment.label)}' for moment in row.key_moments]
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def table(result: Understanding, detail='standard') -> str:
    """CSV with a byte order mark, so a spreadsheet opens the Chinese right."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['序号', '开始', '结束', '标题', '类型', '简介', '角色', '术语', '字幕'])
    for row in result.chapters[detail]:
        cells = [_line(row.title), CONTENT_TYPES[row.content_type], row.summary_text, '、'.join(row.roles), '、'.join(row.terms)]
        # A cell that begins like a formula is text here, and a spreadsheet must take it as text.
        cells = ["'" + cell if cell[:1] in '=+-@\t' else cell for cell in cells]
        writer.writerow([row.index, stamp(row.start_ms), stamp(row.end_ms), *cells, ' '.join(row.cue_ids)])
    return '\ufeff' + out.getvalue()


def chapter_bar(result: Understanding, detail='standard') -> list[dict]:
    """Rows for ``chapter_actions.propose_chapters`` / the MCP tool ``apply_chapters``. Timeline clock only."""
    if result.clock != 'timeline':
        raise ValueError('这份结果用的是源素材时间，章节条需要时间轴时间')
    return [{'start_ms': row.start_ms, 'end_ms': row.end_ms, 'title': _line(row.title), 'summary': _line(row.summary_text)[:SUMMARY_LIMIT]}
            for row in result.chapters[detail]]


def export(result: Understanding, form: str, detail='standard') -> str:
    if form == 'youtube':
        return youtube(result, detail)[0] + '\n'
    if form == 'bilibili':
        return bilibili(result, detail) + '\n'
    if form == 'markdown':
        return markdown(result, detail)
    if form == 'csv':
        return table(result, detail)
    if form == 'json':
        return json.dumps(result.to_dict(), ensure_ascii=False, indent=1) + '\n'
    if form == 'chapter_bar':
        return json.dumps(chapter_bar(result, detail), ensure_ascii=False, indent=1) + '\n'
    raise ValueError(f'未知的导出格式：{form}（可用：{"、".join(FORMATS)}）')
