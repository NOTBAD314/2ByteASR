"""Replay every scenario through the application's entries and write one row per run.

    python research/local_model_protocol_lab/replay.py --out tmp/lab/before
    git apply ... (or switch to another version)
    python research/local_model_protocol_lab/replay.py --out tmp/lab/after
    python research/local_model_protocol_lab/replay.py --compare tmp/lab/before.json tmp/lab/after.json

Writes ``<out>.json`` and ``<out>.md``. Loopback only; settings, caches and projects of the real
user are out of reach (twobyteasr.test_isolation), and API keys are dropped.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]

# entry name -> what it runs. The first three take every scenario, the last two only the mixed ones.
ENTRIES = ('refine', 'proofread', 'grouping', 'refine-batches', 'proofread-batches')
LABELS = {'refine': '工作台斷句', 'proofread': '校對', 'grouping': '識別斷句（4 批）',
          'refine-batches': '工作台斷句（4 批）', 'proofread-batches': '校對（4 批）'}
LINES = {'refine': 4, 'proofread': 4, 'grouping': 40, 'refine-batches': 8, 'proofread-batches': 4}
MIXED = ('healthy', 'third_line_busy_once', 'third_line_always_crashes', 'one_batch_model_missing', 'one_batch_too_long',
         'first_lines_only_reasoning', 'lmstudio_model_missing', 'reasoning_content_only', 'unavailable_always',
         'stream_without_done')
# These play with subtitle ids or single lines; recognition line breaking answers with cut positions only.
NOT_FOR_GROUPING = ('half_the_lines_first', 'reversed_rows', 'duplicate_id_first', 'duplicate_id_always', 'unknown_id',
                    'ids_as_strings', 'third_line_always_missing', 'length_unless_single')
TOO_LONG = ('very_slow', 'slow_once')                           # a minute each; the tests cover them
# Replies that do not hold a finished answer for any line: nothing may be adopted from them.
UNFINISHED = ('think_tag_draft_only', 'think_tag_never_closed', 'reasoning_content_only', 'reasoning_field_only',
              'reasoning_until_the_limit', 'stream_ignored_reasoning_only', 'stream_breaks_off', 'stop_with_half_json',
              'length_always', 'stream_ignored_length', 'stream_ignored_max_tokens', 'error_with_status_200',
              'stream_error_event', 'unrequested_stream_unfinished')


def plan():
    from scenarios import CATALOGUE
    names = [name for name in CATALOGUE if name not in TOO_LONG]
    return ([(name, entry) for name in names for entry in ENTRIES[:3]
             if entry != 'grouping' or name not in NOT_FOR_GROUPING]
            + [(name, entry) for name in MIXED for entry in ENTRIES[3:]])


def problems(name, entry, seen, service) -> list:
    """The rules of the task, applied to what the service and the application recorded."""
    found = []
    if seen.decoy_posts:
        found.append('誤換供應商')
    if service.asked_after_complete():
        found.append(f'重送已完整回答的 {len(service.asked_after_complete())} 句')
    if name in UNFINISHED and seen.adopted:
        found.append('採用不完整結果')
    if any(call.complete for call in service.calls) and not seen.adopted:
        found.append('丟掉完整回答')
    if seen.category == 'CancelledError':
        found.append('誤報使用者取消')
    if seen.status != 'raised' and len(seen.adopted) + len(seen.failed) != LINES[entry]:
        found.append('有句子沒有下落')
    if seen.leaks():
        found.append('錯誤訊息含字幕')
    return found


def run_one(name, entry, trace=False) -> dict:
    import harness
    from loopback_service import LoopbackService
    from scenarios import CATALOGUE
    runs = {'refine': lambda s, d: harness.run_refine(s, decoy=d),
            'proofread': lambda s, d: harness.run_proofread(s, decoy=d),
            'grouping': lambda s, d: harness.run_grouping(s, decoy=d),
            'refine-batches': lambda s, d: harness.run_refine(s, decoy=d, count=8, batch_size=2),
            'proofread-batches': lambda s, d: harness.run_proofread(s, decoy=d, rows=harness.segments(4, spacing=100.0))}
    with LoopbackService(CATALOGUE[name][0]) as service, LoopbackService() as decoy:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            seen = runs[entry](service, decoy)
        row = {'scenario': name, 'entry': entry, 'posts': seen.posts, 'decoy_posts': seen.decoy_posts,
                'resent': len(service.asked_after_complete()), 'adopted': len(seen.adopted), 'failed': len(seen.failed),
                'status': seen.status, 'category': seen.category, 'circuit': seen.circuit, 'leaks': len(seen.leaks()),
                'seconds': round(seen.seconds, 1), 'problems': problems(name, entry, seen, service)}
        if trace:
            row['error'] = seen.error
            row['calls'] = [{'post': call.index, 'at': round(call.started - service.calls[0].started, 2),
                             'ids': list(call.ids), 'stream': call.stream, 'response_format': call.response_format,
                             'status': call.status, 'caller_left': call.hung_up, 'reply': call.said} for call in service.calls]
        return row


def isolate():
    os.environ.setdefault('TWOBYTEASR_TEST_ROOT', tempfile.mkdtemp(prefix='protocol-lab-'))
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    sys.path[:0] = [str(ROOT), str(ROOT / 'scripts'), str(LAB)]
    os.chdir(ROOT)
    from twobyteasr.test_isolation import install
    install()
    import isolated_pytest  # noqa: F401  (Python connects to loopback only, account CLIs are blocked)


def failure_record(row) -> str:
    """The smallest record of one run: each POST, and the start of what came back."""
    lines = [f"## `{row['scenario']}` × {LABELS[row['entry']]}", '',
             f"結果：{outcome(row)}；狀態 `{row['status']}`，類別 `{row['category'] or '-'}`"
             + (f"，訊息「{row['error'][:160]}」" if row['error'] else ''), '',
             '| POST | 秒 | 要求的 ID | 串流 | response_format | HTTP | 呼叫端先離開 |', '|--:|--:|---|---|---|---|---|']
    for call in row['calls']:
        ids = call['ids'] if len(call['ids']) <= 4 else f"{call['ids'][0]}…{call['ids'][-1]}"
        lines.append(f"| {call['post']} | {call['at']} | {ids} | {'是' if call['stream'] else '否'} | "
                     f"{call['response_format'] or '-'} | {call['status'] or '斷線'} | {'是' if call['caller_left'] else ''} |")
    # The refusal explains the run; without one, the first reply does.
    shown = next((call for call in row['calls'] if call['status'] != 200), row['calls'][0] if row['calls'] else None)
    if shown is None:
        return '\n'.join([*lines, ''])
    return '\n'.join([*lines, '', f"第 {shown['post']} 個 POST 收到的內容（開頭）：", '', '```text', shown['reply'][:900].rstrip(), '```', ''])


def worker(part, parts, out):
    os.environ.pop('TWOBYTEASR_TEST_ROOT', None)                # each worker gets its own
    isolate()
    rows = []
    for name, entry in plan()[part::parts]:
        try:
            rows.append(run_one(name, entry))
        except Exception as exc:                                # the lab itself broke: say so, never drop the row
            rows.append({'scenario': name, 'entry': entry, 'posts': None, 'status': 'lab error',
                         'category': type(exc).__name__, 'problems': [f'測具錯誤 {type(exc).__name__}']})
    Path(out).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf-8')


def outcome(row) -> str:
    if row['posts'] is None:
        return row['problems'][0]
    text = f"{row['posts']} POST，採用 {row['adopted']}、失敗 {row['failed']}"
    return text + (f"；{'、'.join(row['problems'])}" if row['problems'] else '')


def table(rows) -> str:
    lines = ['| 情境 | 入口 | POST | 採用 | 失敗 | 失敗類別 | 熔斷 | 秒 | 問題 |', '|---|---|--:|--:|--:|---|---|--:|---|']
    for row in rows:
        lines.append('| `{scenario}` | {entry} | {posts} | {adopted} | {failed} | {category} | {circuit} | {seconds} | {problems} |'.format(
            **{**dict.fromkeys(('adopted', 'failed', 'circuit', 'seconds'), ''), **row, 'entry': LABELS[row['entry']],
               'problems': '、'.join(row['problems'])}))
    return '\n'.join(lines) + '\n'


def comparison(before, after) -> str:
    old = {(row['scenario'], row['entry']): row for row in before}
    lines = ['| 情境 | 入口 | 修前 | 修後 |', '|---|---|---|---|']
    same = 0
    for row in after:
        previous = old.get((row['scenario'], row['entry']))
        if previous is None:
            continue
        if outcome(previous) == outcome(row):
            same += 1
            continue
        lines.append(f"| `{row['scenario']}` | {LABELS[row['entry']]} | {outcome(previous)} | {outcome(row)} |")
    return '\n'.join(lines) + f'\n\n其餘 {same} 列修前修後相同。\n'


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--out', help='path without extension for the .json and .md result')
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--compare', nargs=2, metavar=('BEFORE', 'AFTER'))
    parser.add_argument('--trace', nargs='+', metavar='SCENARIO:ENTRY',
                        help='print a failure record per run; entries: ' + ', '.join(ENTRIES))
    parser.add_argument('--part', help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    if options.part:
        part, parts = map(int, options.part.split('/'))
        worker(part, parts, options.out)
        return 0
    if options.trace:
        isolate()
        print('\n'.join(failure_record(run_one(*item.split(':'), trace=True)) for item in options.trace))
        return 0
    if options.compare:
        print(comparison(*(json.loads(Path(path).read_text(encoding='utf-8')) for path in options.compare)))
        return 0
    if not options.out:
        parser.error('--out is needed')
    out = Path(options.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='protocol-lab-') as folder:
        parts = [Path(folder) / f'{n}.json' for n in range(options.jobs)]
        running = [subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--part', f'{n}/{options.jobs}',
                                     '--out', str(path)], stdout=subprocess.DEVNULL) for n, path in enumerate(parts)]
        codes = [process.wait() for process in running]
        if any(codes):
            print(f'a worker stopped with {codes}; nothing was written')
            return 2
        rows = [row for path in parts for row in json.loads(path.read_text(encoding='utf-8'))]
    sys.path.insert(0, str(LAB))
    order = {key: n for n, key in enumerate(plan())}
    rows.sort(key=lambda row: order[row['scenario'], row['entry']])
    out.with_suffix('.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    out.with_suffix('.md').write_text(table(rows), encoding='utf-8')
    bad = [row for row in rows if row['problems']]
    print(f'{len(rows)} runs, {sum(row["posts"] or 0 for row in rows)} POST, {len(bad)} with a problem: {out}.md')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
