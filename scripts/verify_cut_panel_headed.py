"""Real-window check of 「剪掉多余的」: a one-hour film, about 740 captions, hundreds of places (2026-12-31).

Starts the real app from this source tree in daily mode on a private desktop with a data folder of its own and runs
the ``cut-panel`` scenario (``twobyteasr/acceptance/cut_panel_audit.py``). No model, no key, no network: what the
voice check hears and what the AI answers are made up there. The tree needs ``native/`` and ``tools/``.

    python -X utf8 scripts/verify_cut_panel_headed.py --output <tree>/tmp/<new folder> [--size 1600x940]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
FILM_S = 3600
WORDS = ('就辣条呗', '好 进入门', '看一下啊', '这个任务我们昨天做过了', '你们觉得呢', '哎呀走错了', '先把这边的宝箱开掉',
         '然后再回去交任务', '我靠这个好漂亮', '等等我找找看在哪里', '谢谢老板的礼物', '这一段剧情还挺有意思的')


def film(path):
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    half = path.with_name('half-' + path.name)
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    f'testsrc2=s=640x360:r=30:d={FILM_S}', '-f', 'lavfi', '-i',
                    f"aevalsrc='.12*sin(2*PI*220*t)*(.5+.5*sin(2*PI*.4*t))+.02*(random(0)-.5)':s=48000:d={FILM_S}",
                    '-shortest', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '32', '-g', '60', '-pix_fmt', 'yuv420p',
                    '-c:a', 'aac', '-b:a', '96k', str(half)], check=True, timeout=560)
    half.replace(path)
    return path


def lines(captions):
    """About twenty minutes of one person's talk spread over the hour, with the holes a game leaves."""
    dice = random.Random(12)
    holes = [dice.choice((dice.randint(150, 600), dice.randint(900, 2500), dice.randint(2000, 5000), dice.randint(5000, 9000)))
             for _ in range(captions)]
    said = [dice.randint(700, 2600) for _ in range(captions)]
    room = FILM_S * 1000 - 20_000 - sum(said)
    scale, at = room / sum(holes), 8000
    for hole, long in zip(holes, said):
        yield at, at + long, dice.choice(WORDS)
        at += long + round(hole * scale)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--film', type=Path, default=ROOT / 'tmp/cut-panel-film/hour.mp4')
    parser.add_argument('--captions', type=int, default=740)
    parser.add_argument('--size', default='1600x940')
    parser.add_argument('--profile', action='store_true', help='where the time of a press and of a cut goes, nothing else')
    parser.add_argument('--timeout', type=int, default=580)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    out.mkdir(parents=True)
    media = film(args.film.resolve())
    from verify_studio_recognition_headed import GUARD
    (out / 'guard').mkdir()
    (out / 'guard/sitecustomize.py').write_text(GUARD, 'utf-8')
    for name in ('local', 'roaming', 'user', 'temp', 'config'):
        (out / name).mkdir()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    project = SubtitleProject(StudioMedia(str(media), display_name='一小时实况', duration_ms=FILM_S * 1000),
                              cues=[StudioCue(f'c{i}', a, b, text) for i, (a, b, text) in enumerate(lines(args.captions))])
    project.validate()
    path = out / 'projects/hour/hour.2byteproj'
    path.parent.mkdir(parents=True)
    save_project(project, path)
    (out / 'config/2byteasr_settings.json').write_text(json.dumps(dict(schema_version=1, models=dict(
        primary_asr_backend='api', firered_asr_backend='off', qwen_asr_backend='off', speaker_source='single'))), 'utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'),
               TMP=str(out / 'temp'), **{'2BYTEASR_USER_DATA_ROOT': str(out / 'local')},
               TWOBYTEASR_TEST_ROOT=str(out / 'profile'), TWOBYTEASR_DAILY_SOURCE=str(ROOT),
               PYTHONPATH=os.pathsep.join((str(out / 'guard'), str(ROOT))), PYTHONUTF8='1', PYTHONFAULTHANDLER='1',
               PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='-1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='cut-panel',
               TWOBYTEASR_STARTUP_PROJECT=str(path), TWOBYTEASR_INVOKER_CWD=str(ROOT),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               TWOBYTEASR_CUT_PANEL=json.dumps(dict(project=str(path), profile=args.profile,
                                                    size=[int(n) for n in args.size.split('x')])))
    from isolated_windows_desktop import run_on_desktop
    started = time.monotonic()
    try:
        code = run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env,
                              output=out / 'process', timeout=args.timeout)
    except TimeoutError as error:
        code = str(error)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else {}
    summary = dict(passed=bool(result.get('passed') and result.get('daily') and result.get('gui_shutdown')), exit=code,
                   seconds=round(time.monotonic() - started), daily=result.get('daily'),
                   failed=[c for c in result.get('checks', []) if not c['passed']], checked=len(result.get('checks', [])),
                   metrics=result.get('metrics'), errors=[e[-1800:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
