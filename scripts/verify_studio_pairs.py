"""Interleaved A/B/B/A runs of the matched Studio harness on a private desktop.

python scripts/verify_studio_pairs.py --name first --trees old=base new=main --sizes A E --rounds 2 --repeat 3 [--env K=V]
Every run records CPU, memory and card load, so numbers taken under different loads are never pooled blindly.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import psutil

SCRIPTS = Path(__file__).resolve().parent
CORE = SCRIPTS.parents[2]
sys.path.insert(0, str(SCRIPTS))
from isolated_windows_desktop import run_on_desktop


class Load(threading.Thread):
    """One nvidia-smi for the whole run plus a cheap one-second sampler."""

    def __init__(self):
        super().__init__(daemon=True)
        self.rows, self.stop = [], threading.Event()
        self.card = subprocess.Popen(
            ['nvidia-smi', '--query-gpu=memory.used,utilization.gpu,utilization.decoder,utilization.encoder',
             '--format=csv,noheader,nounits', '-l', '1'], stdout=subprocess.PIPE, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.latest = None
        threading.Thread(target=self.read, daemon=True).start()
        psutil.cpu_percent()

    def read(self):
        for line in self.card.stdout:
            try:
                self.latest = [int(x) for x in line.split(',')]
            except ValueError:
                pass

    def run(self):
        while not self.stop.wait(1):
            self.rows.append([psutil.cpu_percent(), psutil.virtual_memory().available >> 20, *(self.latest or [])])

    def close(self):
        self.stop.set()
        self.card.kill()
        rows = [r for r in self.rows if len(r) == 6]
        if not rows:
            return {}
        names = ('cpu', 'free_mb', 'card_mb', 'card_3d', 'card_dec', 'card_enc')
        return {n: dict(mean=round(sum(r[i] for r in rows)/len(rows)), peak=max(r[i] for r in rows),
                        low=min(r[i] for r in rows)) for i, n in enumerate(names)}


def rank(values, p):
    values = sorted(values)
    return values[max(0, math.ceil(p*len(values)/100)-1)] if values else None


def table(records, names):
    ops = ('select', 'split', 'Q', 'W', 'delete', 'ripple', 'undo', 'redo', 'seek', 'caption-select',
           'caption-write', 'caption-undo', 'timeline-scroll', 'timeline-zoom', 'razor-hover', 'idle')
    lines = ['| size | op | ' + ' | '.join(f'{n} n / P50 / P95 / max ms ; P50 Mcyc' for n in names) + ' |',
             '|---|---|' + '---|'*len(names)]
    for size in dict.fromkeys(r['size'] for r in records):
        for op in ops:
            cells = []
            for name in names:
                rows = [row for r in records if r['size'] == size and r['tree'] == name for row in r['rows']
                        if row['name'] == op]
                if not rows:
                    cells.append('-')
                    continue
                wall = [r['elapsed'] for r in rows]
                work = [r['ui_mcycles'] for r in rows if 'ui_mcycles' in r]
                cells.append(f"{len(rows)} / {rank(wall,50):.1f} / {rank(wall,95):.1f} / {max(wall):.1f} ; "
                             f"{rank(work,50) or 0:.0f}")
                quiet = [r['settled_mcycles'] for r in rows if 'settled_mcycles' in r]
                if quiet:
                    cells[-1] += f" ; settled {rank(quiet,50):.0f}"
            if any(c != '-' for c in cells):
                lines.append(f'| {size} | {op} | ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name', required=True)
    parser.add_argument('--trees', nargs='+', required=True, help='label=folder next to this source tree')
    parser.add_argument('--sizes', nargs='+', default=['A'])
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--worker', default=str(CORE/'target/release/twobyte-document.exe'))
    parser.add_argument('--legacy', nargs='*', default=[], help='Labels running the Python daily without a document worker')
    parser.add_argument('--workers', nargs='*', default=[], help='label=exe, for a tree that has its own Worker')
    parser.add_argument('--env', nargs='*', default=[])
    parser.add_argument('--keep', action='store_true')
    parser.add_argument('--subtitle-index', nargs='+', help='Enable cue lookup only for these labels')
    args = parser.parse_args()
    trees = dict(t.split('=') for t in args.trees)
    workers = dict(w.split('=', 1) for w in args.workers)
    if not set(args.subtitle_index or ()).issubset(trees):
        parser.error('Unknown index arm')
    home = CORE/'tmp/rust7/pairs'/args.name
    home.mkdir(parents=True, exist_ok=False)
    extra = dict(e.split('=', 1) for e in args.env)
    records, order = [], list(trees)
    for size in args.sizes:
        for turn in range(args.rounds):
            for name in (order if turn % 2 == 0 else order[::-1]):
                out = home/f'{size}-{turn}-{name}'
                env = {**os.environ, **extra, 'TWOBYTEASR_TEST_ROOT': str(home/'tmp'),
                       'TUBAI_JOURNAL_MODE': 'native',
                       'PATH': str(CORE/'tools/ffmpeg')+os.pathsep+os.environ['PATH']}
                if args.subtitle_index:
                    env.update(TWOBYTE_MEASURE_INDEX='1', TWOBYTE_SUBTITLE_INDEX=str(int(name in args.subtitle_index)))
                env.pop('PYTHONPATH', None)
                env.pop('TWOBYTE_UNIFIED_STUDIO', None)
                mode = ['--mode','python'] if name in args.legacy else [
                    '--mode','unified','--worker',workers.get(name,args.worker)]
                load = Load()
                load.start()
                began = time.time()
                try:
                    code = run_on_desktop(
                        [sys.executable, '-B', '-X', 'utf8', SCRIPTS/'verify_document_matched.py', '--tree',
                         CORE/'sources'/trees[name], *mode, '--output', out,
                         '--size', size, '--repeat', str(args.repeat), '--mpv', CORE/'tools/mpv/mpv.exe'],
                        cwd=CORE, env=env, output=home/f'log-{size}-{turn}-{name}', timeout=560)
                except TimeoutError as exc:
                    code = str(exc)
                carried = load.close()
                metrics = out/size/'metrics.json'
                report = json.loads(metrics.read_text('utf8')) if metrics.is_file() else {}
                records.append(dict(tree=name, folder=trees[name], size=size, turn=turn, code=code, load=carried,
                                    seconds=round(time.time()-began), completed=report.get('completed'),
                                    errors=report.get('errors'), exception=report.get('exception'),
                                    gaps=report.get('gaps'), open_ms=report.get('open_dispatch_ms'),
                                    rows=report.get('rows', [])))
                (home/'runs.json').write_text(json.dumps(records), encoding='utf8')
                print(size, turn, name, 'exit', code, 'rows', len(report.get('rows', [])), 'errors',
                      len(report.get('errors') or []), 'load', {k: v['mean'] for k, v in carried.items()},
                      (report.get('exception') or '')[-300:], flush=True)
                if not args.keep:
                    shutil.rmtree(out/size/'profile', ignore_errors=True)
                    shutil.rmtree(out/size/'fixture', ignore_errors=True)
    text = table(records, order)
    (home/'table.md').write_text(text+'\n', encoding='utf8', newline='\n')
    print(text)


    if not records or any(row['code'] or not row['completed'] or row['errors']
                          or not row['rows'] for row in records):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
