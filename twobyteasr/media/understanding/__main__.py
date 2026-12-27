"""Command line of the prototype. Everything runs locally; there is no command that calls a model.

    python -m twobyteasr.media.understanding analyze 字幕.srt -o 结果.json
    python -m twobyteasr.media.understanding export 结果.json --format youtube
    python -m twobyteasr.media.understanding index 索引.sqlite 字幕.srt 工程.2byteproj
    python -m twobyteasr.media.understanding search 索引.sqlite 公爵 --event success
    python -m twobyteasr.media.understanding compare 旧结果.json 新结果.json
    python -m twobyteasr.media.understanding evaluate
    python -m twobyteasr.media.understanding demo -o 导航.html
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import corpus, engine, evaluation, exports, library, llm, navigator, rough_cut, sources, strategies, versions
from .cache import Cache
from .contract import CONTENT_TYPES, CONTRACT, DETAILS, EVENT_KINDS, ContractError, Understanding, problems, schema

SAMPLES = Path(__file__).resolve().parents[3] / 'tests' / 'fixtures' / 'long_video'
STATUS = {'same': '没有变化', 'moved': '只移动了时间', 'reworded': '只改了文字', 'changed': '内容改变', 'added': '新增', 'removed': '不见了'}


def _result(path, args) -> Understanding:
    """A stored result as it is, or the analysis of captions."""
    path = Path(path)
    if path.suffix.casefold() == '.json':
        payload = json.loads(path.read_text(encoding='utf-8-sig'))
        if isinstance(payload, dict) and payload.get('contract') == CONTRACT:
            return Understanding.from_dict(payload)
    source = corpus.read(path).source if path.name.endswith('.stream.txt') else sources.load(path, game=getattr(args, 'game', '') or '')
    with Cache(getattr(args, 'cache', None)) as cache:
        return engine.analyze(source, cache=cache)


def _write(text, target):
    if target:
        from ...storage.atomic_files import write_text_atomic
        write_text_atomic(Path(target), text)
        print(f'已写入 {target}')
    else:
        print(text, end='' if text.endswith('\n') else '\n')


def _analyze(args):
    result = _result(args.input, args)
    if args.output:
        _write(json.dumps(result.to_dict(), ensure_ascii=False, indent=1) + '\n', args.output)
    print(f'{result.video.title}　{exports.stamp(result.video.duration_ms)}　{result.video.genre_label}')
    for row in result.chapters[args.detail]:
        print(f'{exports.stamp(row.start_ms):>8}  {row.title}　[{CONTENT_TYPES[row.content_type]}]')
        if args.long:
            print(f'{"":10}{row.summary_text}')
    for line in [*result.warnings, *problems(result)]:
        print(f'注意：{line}', file=sys.stderr)


def _export(args):
    result = _result(args.input, args)
    if args.format == 'youtube':
        for line in exports.youtube(result, args.detail)[1]:
            print(f'注意：{line}', file=sys.stderr)
    _write(exports.export(result, args.format, args.detail), args.output)


def _index(args):
    with library.Library(args.library) as index:
        for path in args.inputs:
            result = _result(path, args)
            new = index.add(result)
            print(f'{result.project_id}：{"加入新版本" if new else "字幕没有变化，更新了结果"}')


def _search(args):
    with library.Library(args.library) as index:
        hits = index.search(' '.join(args.text), role=args.role, event=args.event, content_type=args.type, project=args.project, limit=args.limit)
    names = {**CONTENT_TYPES, **EVENT_KINDS}
    for hit in hits:
        print(f'{hit.project}  {exports.stamp(hit.start_ms):>8}  [{names.get(hit.tag) or "字幕"}] {hit.label}')
    print(f'{len(hits)} 处结果', file=sys.stderr)


def _compare(args):
    result = versions.compare(_result(args.old, args), _result(args.new, args), args.detail)
    for row in result.changes:
        if row.status != 'same':
            title = f'{row.old_title} → {row.new_title}' if row.old_title and row.new_title and row.old_title != row.new_title else row.new_title or row.old_title
            print(f'{STATUS[row.status]}：{title}' + (f'（{"、".join(row.details)}）' if row.details else ''))
    for line in result.goals:
        print(f'目标结果改变：{line}')
    print('、'.join(f'{STATUS[name]} {count} 章' for name, count in result.counts.items()))


def _protect(args):
    result = _result(args.input, args)
    ranges = rough_cut.guard_ranges(result)
    for start, end in ranges:
        print(f'{exports.stamp(start)}–{exports.stamp(end)}')
    kept = sum(end - start for start, end in ranges)
    print(f'{len(ranges)} 段，占影片 {kept / result.video.duration_ms:.1%}', file=sys.stderr)


def _evaluate(args):
    keys = ('cuts_f1', 'cuts_pk', 'type_accuracy', 'titles_named', 'titles_empty', 'arc_step_f1')
    for folder in args.folders or [SAMPLES / name for name in ('dev', 'first_held_out', 'held_out')]:
        streams = corpus.read_folder(folder)
        if not streams:
            raise ContractError(f'{folder} 里没有 .stream.txt')
        print(f'{Path(folder).name}（{len(streams)} 部）\n策略\t' + '\t'.join(keys))
        rows = []
        for name in args.strategies:
            fixed = None
            if name in strategies.MODEL:
                if not (path := Path(folder) / 'replies.json').is_file():
                    print(f'{name}\t没有固定回应，略过')
                    continue
                fixed = llm.FixedReplies(path)
            outcomes = [strategies.run(name, stream.source, model=fixed) for stream in streams]
            rows = [evaluation.evaluate(outcome.result, stream, args.detail) for outcome, stream in zip(outcomes, streams)]
            numbers = evaluation.average(rows)
            print(name + '\t' + '\t'.join('-' if numbers[key] is None else f'{numbers[key]:.3f}' for key in keys))
            halves = [evaluation.reminded(outcome.result, stream) for outcome, stream in zip(outcomes, streams)]
            print('  粗剪提醒\t' + '\t'.join(f'{key} {sum(row[key][0] for row in halves)}/{sum(row[key][1] for row in halves)}' for key in halves[0]))
            if args.json:
                print(json.dumps({stream.source.project_id: row for stream, row in zip(streams, rows)}, ensure_ascii=False))
            if missing := sum(outcome.bill.failed for outcome in outcomes):
                print(f'注意：{name} 有 {missing} 个请求没有固定回应，提示词可能改过', file=sys.stderr)
        if not rows:
            continue
        even = [evaluation.evenly(stream, row['chapters']) for stream, row in zip(streams, rows)]
        print('均分\t' + '\t'.join(f'{sum(row[key] for row in even) / len(even):.3f}' for key in ('f1', 'pk')) + '\t（章节数与最后一个策略相同、长度相等）')


def _demo(args):
    inputs = args.inputs or [path for name in ('demo', 'dev', 'first_held_out', 'held_out') for path in sorted((SAMPLES / name).glob('*.stream.txt'))]
    if not inputs:
        raise ContractError('没有找到示范字幕，请指定字幕文件')
    note = '' if args.inputs else '示范资料是为测试写的合成字幕，不是真实直播；角色和游戏都是虚构的。'
    _write(navigator.page([_result(path, args) for path in inputs], note=note), args.output)


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(prog='python -m twobyteasr.media.understanding', description='长影片内容理解：章节、事件、目标和索引')
    commands = parser.add_subparsers(required=True, metavar='命令')

    def command(name, run, text, *, detail=False, cache=True):
        row = commands.add_parser(name, help=text, description=text)
        row.set_defaults(run=run)
        if detail:
            row.add_argument('--detail', choices=DETAILS, default='standard', help='章节详细程度')
        if cache:
            row.add_argument('--game', default='', help='游戏名称，用来选择随附的词表')
            row.add_argument('--cache', help='缓存文件；再次分析时只重做改变的章节')
        return row
    row = command('analyze', _analyze, '分析字幕（.srt / .json / .2byteproj），列出章节', detail=True)
    row.add_argument('input')
    row.add_argument('-o', '--output', help='完整结果写入这个 JSON 文件')
    row.add_argument('--long', action='store_true', help='同时显示简介')
    row = command('export', _export, '导出章节', detail=True)
    row.add_argument('input')
    row.add_argument('--format', choices=exports.FORMATS, required=True)
    row.add_argument('-o', '--output')
    row = command('index', _index, '加入跨工程索引')
    row.add_argument('library')
    row.add_argument('inputs', nargs='+')
    row = command('search', _search, '在索引里搜索', cache=False)
    row.add_argument('library')
    row.add_argument('text', nargs='*', default=[])
    row.add_argument('--role', default='', help='角色或名称')
    row.add_argument('--event', default='', choices=['', *EVENT_KINDS], metavar='事件', help=f'可用：{"、".join(EVENT_KINDS)}')
    row.add_argument('--type', default='', choices=['', *CONTENT_TYPES], metavar='类型', help=f'可用：{"、".join(CONTENT_TYPES)}')
    row.add_argument('--project', default='')
    row.add_argument('--limit', type=int, default=50)
    row = command('compare', _compare, '比较两个版本', detail=True)
    row.add_argument('old')
    row.add_argument('new')
    row = command('protect', _protect, '列出粗剪时应该保护的时间段')
    row.add_argument('input')
    row = command('evaluate', _evaluate, '用标注过的资料评估策略', detail=True, cache=False)
    row.add_argument('folders', nargs='*', help='含 .stream.txt 的文件夹；省略时用随附的三组')
    row.add_argument('--strategies', nargs='+', choices=('rules', 'lexical', *strategies.MODEL), default=['rules', 'lexical'],
                     help='模型策略只用文件夹里 replies.json 的固定回应，不会连网')
    row.add_argument('--json', action='store_true', help='同时输出每部影片的全部数字')
    row = command('demo', _demo, '产生离线的章节导航网页')
    row.add_argument('inputs', nargs='*', help='字幕或结果文件；省略时用随附的示范资料')
    row.add_argument('-o', '--output', required=True)
    row = command('schema', lambda _: print(json.dumps(schema(), ensure_ascii=False, indent=1)), '输出数据契约的 JSON Schema', cache=False)
    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (ContractError, ValueError, OSError) as exc:
        print(f'错误：{exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
