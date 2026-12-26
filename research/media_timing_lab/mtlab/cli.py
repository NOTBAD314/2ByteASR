"""Command line of the laboratory: ``python -m mtlab <command>``. Run it in research/media_timing_lab."""
from __future__ import annotations

import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time

from . import __version__, ff
from .timebase import as_fraction
from .timeline import RULES, SNAP

LAB = Path(__file__).resolve().parent.parent
VIDEO_ENCODERS = ('libx264', 'libx265', 'libvpx-vp9', 'libsvtav1', 'mpeg4', 'mpeg2video', 'ffv1', 'prores_ks',
                  'h264_nvenc', 'hevc_nvenc', 'av1_nvenc', 'h264_qsv', 'h264_amf', 'h264_mf')


def _public(value):
    """Results get shared: file names stay, the folders of this computer and its user do not."""
    if isinstance(value, dict):
        return {k: _public(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_public(v) for v in value]
    if isinstance(value, Path):
        return value.name
    if isinstance(value, str) and any(mark in value for mark in '/\\'):
        if '\n' not in value and len(value) < 400 and Path(value).is_absolute():
            return Path(value).name
        for folder in sorted({str(LAB), str(LAB.parents[1]), str(Path.cwd()), str(Path.home()), tempfile.gettempdir()}, key=len, reverse=True):
            value = value.replace(folder, '…').replace(folder.replace('\\', '\\\\'), '…')
    return value


def _save(data, path):
    text = json.dumps(_public(data), ensure_ascii=False, indent=1, default=str) + '\n'
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, 'utf8')
        print(f'已寫入 {path}')
    return text


def _environment() -> dict:
    out = dict(lab=__version__, system=platform.platform(), python=platform.python_version())
    for name in ('ffmpeg', 'ffprobe', 'mpv'):
        try:
            out[name] = ff.version(name)
        except (FileNotFoundError, ff.ToolError) as error:
            out[name] = f'不可用：{error}'
    out['encoders'] = {name: ff.usable_encoder(name) or '可用' for name in VIDEO_ENCODERS}
    return out


def doctor(args):
    data = _environment()
    for key, value in data.items():
        if key != 'encoders':
            print(f'{key:8} {value}')
    for name, state in data['encoders'].items():
        print(f'  {name:12} {state.splitlines()[0][:110]}')
    _save(data, args.out)
    return 0


def _scene(name):
    from .scenes import all_scenes
    found = {s.id: s for s in all_scenes()}
    if name not in found:
        raise SystemExit(f'沒有場景 {name}。可用：{", ".join(found)}')
    return found[name]


def _sources_beside(media: dict):
    """Sources for real files. Files made by this lab carry their recipe and are aligned to the sample."""
    from .engines import align
    from . import probe
    from .synth import Recipe
    out, marked = {}, True
    for name, path in media.items():
        note = Path(str(path) + '.json')
        recipe = Recipe.from_dict(json.loads(note.read_text('utf8'))) if note.exists() else None
        source = probe.read(path, packets=False).source(recipe.key if recipe else 0)
        out[name] = align(source, recipe) if recipe else source
        marked = marked and recipe is not None
    return out, marked


def _load(args):
    """``(plan, sources, sources carry identities)`` from --scene, --plan or --project."""
    from .engines import prepare
    if args.scene:
        scene = _scene(args.scene)
        return scene.plan, prepare(scene.recipes, args.media), True
    if args.project:
        from .project_io import read_project
        plan, media = read_project(args.project, args.fps, start=args.start, duration=args.duration, sample_rate=args.sample_rate)
        used = {c.source for c in plan.clips + (plan.sound or ())}
        return (plan, *_sources_beside({k: v for k, v in media.items() if k in used}))
    from .timeline import load_plan
    data = json.loads(Path(args.plan).read_text('utf8'))
    plan = load_plan(data.get('plan', data))
    if 'sources' in data:
        from .synth import Recipe
        return plan, prepare({k: Recipe.from_dict(v['recipe']) for k, v in data['sources'].items()}, args.media), True
    return (plan, *_sources_beside(data['media']))


def analyse(args):
    from . import analyze, footage
    plan, sources, marked = _load(args)
    rect = tuple(map(int, args.rect.split(','))) if args.rect else None
    if marked:
        report = analyze.analyse(plan, sources, args.export, rule=args.rule, rect=rect, subtitle_files=args.subtitles or ())
    else:
        print('來源不是標準測試素材：改用畫面比對，只檢查影格。')
        report = footage.analyse(plan, sources, args.export, rule=args.rule, rect=rect)
    print(report.text())
    _save(report.to_dict(), args.out)
    return {'pass': 0, 'review': 2, 'fail': 1}[report.verdict]


def explain(args):
    plan, sources, _ = _load(args)
    for frame in args.frame:
        for rule in (RULES if args.rule == 'all' else (args.rule,)):
            print(plan.explain(sources, frame, rule), '\n')
    return 0


def scenes(args):
    from .scenes import all_scenes
    for s in all_scenes():
        print(f'{s.id:26} {len(s.plan.clips):5} 段  {s.title}')
    return 0


def sweep(args):
    from . import sweep as work
    data = work.run(args.seconds, args.seed)
    print(json.dumps(dict(counts=data['counts'], differences=data['differences'], seconds=data['seconds']), ensure_ascii=False))
    _save(dict(data, boundary=work.boundary_table(data['boundary'])), args.out)
    return bool(data['differences'])


def selfcheck(args):
    from . import selfcheck as work
    rows = work.run(args.media)
    bad = [r for r in rows if not r.get('ok')]
    print(f'故障注入 {len(rows)} 組，判定錯誤 {len(bad)} 組')
    for row in bad:
        print(json.dumps(row, ensure_ascii=False))
    _save(dict(cases=len(rows), wrong=len(bad), rows=rows), args.out)
    return bool(bad)


def matrix(args):
    from . import matrix as work
    summary, rows = work.run(args.media, encoder=args.encoder, limit=args.limit)
    print(json.dumps(summary, ensure_ascii=False))
    for row in rows:
        if row.get('verdict') != 'ok':
            print({k: v for k, v in row.items() if k in ('number', 'codec', 'container', 'rate', 'audio', 'verdict', 'error', 'sync_ms')})
    _save(dict(summary=summary, rows=work.compact(rows)), args.out)
    return bool(summary['errors'] or set(summary['verdicts']) - {'ok'})


def cuts(args):
    from . import cuts as work
    rows = work.run(args.media, quick=args.quick, only=args.only, encoder=args.encoder)
    print(json.dumps(work.table(rows), ensure_ascii=False))
    _save(dict(table=work.table(rows), rows=rows), args.out)
    return any(r.get('engine', 'error') in ('reference', 'error') and r.get('verdict') != 'pass' for r in rows)


def preview(args):
    from . import preview as work
    rows = work.run(args.media, only=args.only or '')
    for name, total in work.table(rows).items():
        print(name, json.dumps(total, ensure_ascii=False))
    _save(dict(mpv=ff.version('mpv'), table=work.table(rows), rows=rows), args.out)
    return any('error' in r for r in rows)


def product(args):
    from . import product as work
    if ff.major() < 7:
        print(f'注意：{ff.version()} 比產品隨附的版本舊很多，產品可能改走備援路徑；結果不能用來判定正式版。')
    data = work.run(args.python, args.repo, args.work, args.media, encoder=args.encoder or 'libx264', only=args.only or '')
    data = dict(ffmpeg=ff.version('ffmpeg'), mpv=ff.version('mpv'), **data)
    print(json.dumps(data['table'], ensure_ascii=False))
    for row in data['rows']:
        if 'error' in row:
            print(f"  {row['id']:22} 錯誤：{row['error'][:200]}")
        elif row.get('verdict') != 'pass':
            print(f"  {row['id']:22} {row['verdict']:7} {json.dumps(row['symptoms'], ensure_ascii=False)}")
    _save(data, args.out)
    return any(r.get('verdict') != 'pass' for r in data['rows'])


def dataset(args):
    from . import dataset as work
    if args.action == 'write':
        print(f'已寫入 {len(work.write(args.media))} 個場景的正確答案')
        return 0
    data = work.verify(args.media)
    print(json.dumps({k: v for k, v in data.items() if k != 'problems'}, ensure_ascii=False))
    for row in data['problems']:
        print(json.dumps(row, ensure_ascii=False))
    _save(data, args.out)
    return data['verdict'] != 'pass'


def repro(args):
    from . import repros as work
    rows = work.run(Path(args.media) / 'repro', args.only or '')
    for row in rows:
        state = {True: '重現', False: '沒有重現', None: '未執行'}[row['reproduced']]
        print(f"[{state}] {row['title']}\n    應為 {row.get('expected')}\n    實際 {row.get('observed', row.get('not_run'))}")
    _save(rows, args.out)
    return 0


def replay(args):
    """The whole laboratory on this computer, hardware encoders included where they really work."""
    out, began = Path(args.out or LAB / 'work' / 'replay'), time.time()
    out.mkdir(parents=True, exist_ok=True)
    env, steps = _environment(), {}
    _save(env, out / 'environment.json')
    ns = lambda **k: argparse.Namespace(media=args.media, only=None, encoder=None, limit=None, quick=args.quick, seconds=8, seed=1, **k)

    def step(name, function, **k):
        print(f'\n== {name}')
        start = time.time()
        try:
            steps[name] = dict(result='fail' if function(ns(out=out / f'{name}.json', **k)) else 'pass')
        except (FileNotFoundError, ff.ToolError, OSError, RuntimeError) as error:
            steps[name] = dict(result='not_run', reason=str(error)[:300])
            print(f'未執行：{steps[name]["reason"]}')
        steps[name]['seconds'] = round(time.time() - start, 1)

    step('dataset', dataset, action='verify')
    step('sweep', sweep)
    step('selfcheck', selfcheck)
    step('matrix', matrix)
    step('cuts', cuts)
    step('preview', preview) if not env['mpv'].startswith('不可用') else steps.update(preview=dict(result='not_run', reason=env['mpv']))
    step('repro', repro)
    if args.python:
        step('product', product, python=args.python, repo=args.repo, work=out / 'product')
    else:
        steps['product'] = dict(result='not_run', reason='沒有用 --python 指定產品的 Python')
    for name in [n for n in VIDEO_ENCODERS if n.endswith(('_nvenc', '_qsv', '_amf', '_mf'))]:
        if env['encoders'][name] != '可用':
            steps[name] = dict(result='not_run', reason=env['encoders'][name].splitlines()[0][:200])
            continue
        print(f'\n== {name}')
        a = ns(out=out / f'matrix-{name}.json')
        b = ns(out=out / f'cuts-{name}.json')
        a.encoder = b.encoder = name
        b.quick = True
        failed = matrix(a) | cuts(b)
        if args.python and name.endswith('_nvenc'):
            c = ns(out=out / f'product-{name}.json', python=args.python, repo=args.repo, work=out / f'product-{name}')
            c.encoder = name
            failed |= product(c)
        steps[name] = dict(result='fail' if failed else 'pass')
    _save(dict(environment=env, steps=steps, seconds=round(time.time() - began)), out / 'summary.json')
    print('\n總結')
    for name, row in steps.items():
        print(f"  {name:12} {dict(fail='不通過', not_run='未執行', **{'pass': '通過'})[row['result']]}  {row.get('reason', '')}")
    if not args.keep:
        if Path(args.media) == LAB / 'work' / 'media':        # only the folder this lab made itself
            shutil.rmtree(args.media, ignore_errors=True)
    return any(r['result'] == 'fail' for r in steps.values())


def main(argv=None):
    parser = argparse.ArgumentParser(prog='mtlab', description='音影片時間軸精確度實驗室')
    commands = parser.add_subparsers(dest='command', required=True)

    def add(name, function, text, *, out=True):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(function=function)
        sub.add_argument('--media', default=str(LAB / 'work' / 'media'), help='測試素材資料夾（自動產生）')
        if out:
            sub.add_argument('--out', help='結果 JSON 寫到哪裡')
        return sub

    def plan_from(sub):
        group = sub.add_mutually_exclusive_group(required=True)
        group.add_argument('--scene', help='標準場景編號')
        group.add_argument('--plan', help='剪輯計畫 JSON（mtlab.plan/1，或資料集裡的場景檔）')
        group.add_argument('--project', help='兔白字幕專案檔')
        sub.add_argument('--fps', type=as_fraction, help='匯出幀率（專案檔用），例如 60000/1001')
        sub.add_argument('--start', default='0', help='匯出起點秒數（專案檔用）')
        sub.add_argument('--duration', help='匯出長度秒數（專案檔用）')
        sub.add_argument('--sample-rate', type=int, default=48000)

    add('doctor', doctor, '列出工具版本與真正能用的編碼器')
    add('scenes', scenes, '列出標準場景', out=False)
    sub = add('analyse', analyse, '比對匯出檔與正確答案；0 通過、1 不通過、2 需要判斷')
    sub.add_argument('export')
    plan_from(sub)
    sub.add_argument('--rule', default=SNAP, choices=RULES)
    sub.add_argument('--rect', help='測試畫面在匯出畫面中的位置 x,y,w,h')
    sub.add_argument('--subtitles', action='append', help='一併檢查的 SRT／VTT／ASS（可重複）')
    sub = add('explain', explain, '說明某一輸出格為什麼是那一個來源格', out=False)
    plan_from(sub)
    sub.add_argument('--frame', type=int, action='append', required=True)
    sub.add_argument('--rule', default='all', choices=(*RULES, 'all'))
    sub = add('sweep', sweep, '大量精確時間計算（不編碼），兩套獨立實作互相對照')
    sub.add_argument('--seconds', type=float, default=8, help='每個項目大約的計算秒數')
    sub.add_argument('--seed', type=int, default=1)
    add('selfcheck', selfcheck, '故意弄壞檔案，確認分析器抓得到、也不誤報')
    sub = add('matrix', matrix, '真實編解碼矩陣')
    sub.add_argument('--encoder', help='以這個編碼器取代 libx264，例如 h264_nvenc')
    sub.add_argument('--limit', type=int)
    sub = add('cuts', cuts, '各引擎實際匯出標準場景並判定')
    sub.add_argument('--quick', action='store_true', help='略過一千兩百刀場景')
    sub.add_argument('--only', help='只跑名稱含此字的場景或引擎')
    sub.add_argument('--encoder', help='輸出改用這個影片編碼器')
    sub = add('preview', preview, '用真正的 mpv 播放與跳轉，和正確畫面比對')
    sub.add_argument('--only')
    sub = add('dataset', dataset, 'verify：在本機重建素材並核對答案；write：刻意更新答案')
    sub.add_argument('action', choices=('verify', 'write'))
    def product_from(sub, required):
        sub.add_argument('--python', required=required, help='能執行產品的 Python（Windows：安裝目錄或開發環境的 python.exe）')
        sub.add_argument('--repo', default=str(LAB.parents[1]), help='產品原始碼根目錄（有 twobyteasr 資料夾）')

    sub = add('product', product, '用真正的產品匯出標準場景、播放它的 EDL，再判定結果')
    product_from(sub, True)
    sub.add_argument('--work', default=str(LAB / 'work' / 'product'), help='專案、匯出檔與隔離設定放在哪裡')
    sub.add_argument('--encoder', help='libx264、h264_nvenc、hevc_nvenc …')
    sub.add_argument('--only', help='只跑名稱含此字的場景')
    sub = add('repro', repro, '最小重現案例')
    sub.add_argument('--only')
    sub = add('replay', replay, '在本機完整重播（含可用的硬體編碼器與 mpv）')
    sub.add_argument('--quick', action='store_true')
    product_from(sub, False)
    sub.add_argument('--keep', action='store_true', help='保留產生的素材')
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    Path(args.media).mkdir(parents=True, exist_ok=True)
    return int(args.function(args) or 0)
