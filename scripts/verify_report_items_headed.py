"""Real-window check of the workbench items of the report of 2026-12-31 (``twobyteasr/acceptance/report_items_audit.py``).

Starts the real app from this source tree in daily mode on a private desktop with a data folder of its own. The film
is made here: ten white seconds, then a moving test picture with bursts of sound; three captions are made wrong. The
tree needs ``native/`` and ``tools/`` beside its sources, as in a package.

    python -X utf8 scripts/verify_report_items_headed.py --output <tree>/tmp/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 90
SAID = ('先把这边的宝箱开掉', '然后再回去交任务', '我靠这个好漂亮', '等等我找找看在哪里', '谢谢老板的礼物', '这一段剧情还挺有意思的')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=420)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    out.mkdir(parents=True)
    from verify_studio_recognition_headed import GUARD
    film = out / 'film.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    f"testsrc2=s=1280x720:r=30:d={SECONDS},drawbox=c=white:t=fill:enable='lt(t,10)'", '-f', 'lavfi', '-i',
                    f"aevalsrc='(.05+.5*gt(sin(2*PI*t/17),.6))*sin(2*PI*330*t)':s=48000:d={SECONDS}", '-shortest', '-c:v', 'libx264',
                    '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(film)], check=True, timeout=180)
    (out / 'guard').mkdir()
    (out / 'guard/sitecustomize.py').write_text(GUARD, 'utf-8')
    for name in ('local', 'roaming', 'temp', 'config'):
        (out / name).mkdir()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, save_project
    project = SubtitleProject(media=StudioMedia(path=str(film), display_name='字幕体检', duration_ms=SECONDS * 1000, width=1280, height=720),
                              styles=[SubtitleStyle('default', '默认', font_family='Source Han Sans SC', font_size=64, primary_color='#FFFFFF',
                                                    outline_width=4)], speakers=[StudioSpeaker('S00')])
    for n in range(SECONDS * 1000 // 2400):
        project.cues.append(StudioCue(f'c{n}', n * 2400 + 300, n * 2400 + 2200, SAID[n % len(SAID)], 'S00'))
    bare = {'outline_width': 0, 'shadow': 0}                      # white letters without an outline on ten white seconds
    project.cues[1].appearance_override = dict(bare)
    project.cues[2].appearance_override = dict(bare)
    project.cues[6].transform = {'language_layers': {'original': {'position_y': 1130.}}}            # half out of the picture
    project.validate()
    path = out / 'projects/items/items.2byteproj'
    path.parent.mkdir(parents=True)
    save_project(project, path)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'),
               TMP=str(out / 'temp'), **{'2BYTEASR_USER_DATA_ROOT': str(out / 'local')},
               TWOBYTEASR_TEST_ROOT=str(out / 'profile'), TWOBYTEASR_DAILY_SOURCE=str(ROOT),
               PYTHONPATH=os.pathsep.join((str(out / 'guard'), str(ROOT))), PYTHONUTF8='1', PYTHONFAULTHANDLER='1',
               PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='-1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='report-items',
               TWOBYTEASR_STARTUP_PROJECT=str(path), TWOBYTEASR_STARTUP_OPEN_STUDIO='1', TWOBYTEASR_INVOKER_CWD=str(ROOT),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               TWOBYTEASR_REPORT_ITEMS=json.dumps(dict(wrong=['c1', 'c2', 'c6'])))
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
                   info=result.get('info'), errors=[e[-1800:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
