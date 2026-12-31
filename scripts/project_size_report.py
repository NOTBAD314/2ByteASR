"""What a saved Studio project is made of, and how much of its history says the same thing twice.

    python -X utf8 scripts/project_size_report.py film.2byteproj [another.2byteproj ...] [--json out.json]

Reads the files, changes nothing. Sizes are of the text as saved (compact JSON), so the parts add up
to the file. ``repeated`` is the share of values that were already written before in the same part.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
JOURNAL = 'editor_branch_journal_v1'
GROUPS = {
    'cues': '目前有效字幕', 'media_pool': '素材清单', 'video_tracks': '影片片段', 'audio_tracks': '音讯片段',
    'av_track_groups': '影片片段', 'edit_sequence': '影片片段', 'style_recipes': '样式资料', 'speakers': '说话人资料',
    'generation_metadata': '识别记录与翻译', 'render_settings': '设置', 'studio_state': '编辑状态（不含历史）'}


def text(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def size(value):
    return len(text(value).encode('utf-8'))


def shape(path):
    """A record's path with the caption, clip or word it names left out."""
    return '.'.join('*' if isinstance(part, int) or len(str(part)) > 24 or any(c.isdigit() for c in str(part))
                    else str(part) for part in path[:5])


def history(graph):
    nodes, kinds, by_label, seen, repeated, records = graph.get('nodes', {}), Counter(), defaultdict(list), set(), 0, 0
    shifted = 0
    for node in nodes.values():
        delta = node.get('delta')
        if not isinstance(delta, list):
            by_label['(' + type(delta).__name__ + ') ' + str(node.get('label'))].append(size(node))
            continue
        by_label[str(node.get('label'))].append(size(node))
        for record in delta:
            records += 1
            line = text(record)
            kinds[shape(record[0])] += len(line.encode('utf-8'))
            key = hashlib.blake2b(line.encode('utf-8'), digest_size=12).digest()
            repeated += len(line) if key in seen else 0
            seen.add(key)
            old, new = record[1], record[2]
            if len(record) == 3 and len(old) == len(new) == 1 and all(
                    type(value) in (int, float) for value in (old[0], new[0])):
                shifted += len(line.encode('utf-8'))
    return dict(steps=len(nodes), records=records, bytes=size(graph), repeated_bytes=repeated, time_number_bytes=shifted,
                largest_kinds=kinds.most_common(14),
                steps_by_label=sorted(((label, len(sizes), sum(sizes), max(sizes)) for label, sizes in by_label.items()),
                                      key=lambda row: -row[2])[:14])


def report(path):
    document = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    state = dict(document.get('studio_state') or {})
    graph = state.pop(JOURNAL, None) or {}
    parts = Counter()
    for key, value in document.items():
        parts[GROUPS.get(key, '其他：' + key)] += size(state if key == 'studio_state' else value)
    inner = Counter({f'studio_state.{key}': size(value) for key, value in state.items()})
    inner.update({f'generation_metadata.{key}': size(value)
                  for key, value in (document.get('generation_metadata') or {}).items()})
    words = sum(size(cue.get(key)) for cue in document.get('cues', ()) for key in ('words', 'word_timings') if cue.get(key))
    result = dict(file=str(path), file_bytes=Path(path).stat().st_size, captions=len(document.get('cues', ())),
                  parts=parts.most_common(), word_times_in_captions=words, largest_fields=inner.most_common(16),
                  history=history(graph) if graph else None)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('files', nargs='+')
    parser.add_argument('--json')
    args = parser.parse_args()
    found = [report(path) for path in args.files]
    for item in found:
        total = item['file_bytes']
        print(f"\n{item['file']}\n  {total:,} bytes, {item['captions']} captions")
        for name, value in item['parts']:
            print(f'  {value:>14,}  {value/total:6.1%}  {name}')
        print(f"  {item['word_times_in_captions']:>14,}          (其中字级时间戳)")
        for name, value in item['largest_fields']:
            if value > 20_000:
                print(f'      {value:>12,}  {name}')
        past = item['history']
        if past:
            print(f"  {past['bytes']:>14,}  {past['bytes']/total:6.1%}  编辑历史：{past['steps']} 步，{past['records']:,} 笔记录，"
                  f"完全重复 {past['repeated_bytes']/past['bytes']:.1%}，只是时间数字改变 {past['time_number_bytes']/past['bytes']:.1%}")
            for kind, value in past['largest_kinds']:
                print(f'      {value:>12,}  {kind}')
            for label, count, value, largest in past['steps_by_label']:
                print(f'      {label}: {count} 步，{value:,}（最大 {largest:,}）')
    if args.json:
        Path(args.json).write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
