"""Local, read-only comparison of two SRT clocks. Never print cue text or paths."""
from __future__ import annotations

import json
from itertools import zip_longest
from pathlib import Path

from .subtitle_import import read_subtitles


def compare_srt(before, after, project=None):
    """Compare row positions without guessing matches or applying offsets."""
    original, returned = (read_subtitles(Path(path)).rows for path in (before, after))
    version = Path(__file__).resolve().parents[2] / '2byteasr_version.json'
    info = json.loads(version.read_text('utf-8-sig')) if version.is_file() else {}

    def clock(rows):
        return dict(count=len(rows), first_start_ms=rows[0].start_ms, last_end_ms=rows[-1].end_ms)

    changes = []
    time_first = None
    first = None
    for index, (left, right) in enumerate(zip_longest(original, returned), 1):
        if not left or not right:
            first = first or index
            break
        delta = [right.start_ms-left.start_ms, right.end_ms-left.end_ms]
        if delta != [0, 0] and time_first is None:
            time_first = index
        same_text = left.text == right.text
        if delta != [0, 0] or not same_text:
            first = first or index
        if not changes or changes[-1]['offset_ms'] != delta or changes[-1]['same_text'] != same_text:
            changes.append(dict(row=index, offset_ms=delta, same_text=same_text))

    # Never infer a clock drift from inserted or reordered text.
    offsets = [row['offset_ms'] for row in changes]
    if len(original) != len(returned) or any(not row['same_text'] for row in changes):
        pattern = 'unaligned'
    elif not time_first:
        pattern = 'same'
    elif len(offsets) == 1 and offsets[0][0] == offsets[0][1]:
        pattern = 'fixed'
    elif len(offsets) >= 3 and any(all(
            (b[0]-a[0])*direction > 0 and (b[1]-a[1])*direction > 0
            for a, b in zip(offsets, offsets[1:])) for direction in (-1, 1)):
        pattern = 'possible_drift'
    else:
        pattern = 'local'
    for row, following in zip(changes, changes[1:]):
        row['through_row'] = following['row'] - 1
    if changes:
        changes[-1]['through_row'] = min(len(original), len(returned))
    result = dict(pattern=pattern, first_time_difference=time_first, reader_version=info.get('version'), basis='absolute_ms', applied_offset_ms=0,
                  before=clock(original), after=clock(returned), first_difference=first,
                  by_row_changes=changes)
    if project is not None:
        from ..timeline.studio_edit_sequence import caption_projection_sequence, timeline_duration_ms
        assets = {}
        segments = []
        for part in caption_projection_sequence(project).segments:
            asset = assets.setdefault(part.source_path, len(assets)+1)
            segments.append(dict(asset=asset, source_ms=[part.source_in_ms, part.source_out_ms],
                                 project_ms=[part.timeline_in_ms, part.timeline_out_ms]))
        result.update(duration_ms=timeline_duration_ms(project), source_count=len(assets),
                      segments=segments, cue_domain=project.render_settings.get('_cue_domain', 'legacy'))
    return result


def comparison_summary(result):
    """A bounded display for the local report window. No paths, names or dialogue."""
    labels = dict(unaligned='条数或正文不同，逐行差值可能来自错行', same='时间一致',
                  fixed='整体固定偏移', possible_drift='偏差连续增大或减小，可能存在漂移', local='局部偏移或时长变化')
    first = result['first_time_difference']
    lines = [f"{labels[result['pattern']]} · 原文件 {result['before']['count']} 条，待比较 {result['after']['count']} 条",
             f"首处时间差异在第 {first} 条" if first else "对应行起止时间一致",
             "按文件顺序比较，正值表示待比较文件更晚。仅本地显示，不加入诊断包。"]
    segments = result['by_row_changes']
    for row in segments[:100]:
        start, end = row['offset_ms']
        lines.append(f"第 {row['row']}–{row['through_row']} 条　开始 {start:+d} ms　结束 {end:+d} ms")
    if len(segments) > 100:
        lines.append(f"共 {len(segments)} 段，仅显示前 100 段")
    return '\n'.join(lines)


def main():
    import argparse
    parser = argparse.ArgumentParser(description='按行比较两份 SRT 的毫秒差，不输出字幕内容和素材路径')
    parser.add_argument('before')
    parser.add_argument('after')
    parser.add_argument('--project')
    args = parser.parse_args()
    from .studio_project import load_project
    try:
        report = compare_srt(args.before, args.after, load_project(Path(args.project)) if args.project else None)
    except (OSError, ValueError, KeyError, TypeError):
        parser.error('无法读取字幕或工程，请检查文件及格式')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
