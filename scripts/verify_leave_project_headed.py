"""Real-window check: an edited project left through Home and 「进入工程库」 is saved, or says why not (2026-12-31).

Starts the real app from this source tree in daily mode on a private desktop with a data folder of its own and
runs the ``leave-project`` scenario (``twobyteasr/acceptance/leave_project_audit.py``). The tree needs
``native/`` and ``tools/`` beside its sources, as in a package.

    python -X utf8 scripts/verify_leave_project_headed.py --output <tree>/tmp/<new folder>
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--only', nargs='*', help='own, recognised, older, refused, discard')
    parser.add_argument('--timeout', type=int, default=420)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'tmp'):
        raise ValueError('A fresh output directory under the tree\'s tmp/ is required')
    out.mkdir(parents=True)
    from verify_studio_recognition_headed import GUARD
    film = out / 'film.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=s=640x360:r=30:d=20', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=20', '-shortest',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(film)], check=True, timeout=120)
    (out / 'guard').mkdir()
    (out / 'guard/sitecustomize.py').write_text(GUARD, 'utf-8')
    for name in ('local', 'roaming', 'temp', 'config'):
        (out / name).mkdir()
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'profile')
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project

    def made(name, cues):
        path = out / 'projects' / name / f'{name}.2byteproj'
        path.parent.mkdir(parents=True)
        project = SubtitleProject(media=StudioMedia(path=str(film) if cues else '', display_name=name,
                                                    duration_ms=20000 if cues else 0))
        for n in range(cues):
            project.cues.append(StudioCue(id=f'c{n}', start_ms=n * 2000, end_ms=n * 2000 + 1500, text=f'第 {n + 1} 句字幕',
                                          speaker_id='', style_id=''))
        save_project(project, path)
        return path

    first, recognised, older = made('first', 0), made('recognised', 8), made('older', 8)
    refused = made('refused', 8)
    # What a recognition in its own process notes about the JSON it wrote; the older project is not noted.
    # 「refused」 is forgotten again while it is open: the state of every new recognition in the daily of 2026-12-31.
    marks = ''.join(f'{p.stat().st_size:x}-{p.stat().st_mtime_ns:x}\n' for p in (recognised, refused))
    own = out / 'profile/local/2ByteASR/StudioWriter/own-projects.txt'
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text(marks, 'ascii')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTE', 'TUBAI', '2BYTEASR'))}
    env.update(LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'), TEMP=str(out / 'temp'),
               TMP=str(out / 'temp'), **{'2BYTEASR_USER_DATA_ROOT': str(out / 'local')},
               TWOBYTEASR_TEST_ROOT=str(out / 'profile'), TWOBYTEASR_DAILY_SOURCE=str(ROOT),
               PYTHONPATH=os.pathsep.join((str(out / 'guard'), str(ROOT))), PYTHONUTF8='1', PYTHONFAULTHANDLER='1',
               PYTHONDONTWRITEBYTECODE='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', CUDA_VISIBLE_DEVICES='-1',
               TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='leave-project',
               TWOBYTEASR_STARTUP_PROJECT=str(first), TWOBYTEASR_INVOKER_CWD=str(ROOT),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1', QT_QPA_PLATFORM='windows',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               TWOBYTEASR_LEAVE_PROJECT=json.dumps(dict(media=str(film), recognised=str(recognised), older=str(older),
                                                        refused=str(refused), own=str(own),
                                                        only=args.only)))
    from isolated_windows_desktop import run_on_desktop
    started = time.monotonic()
    try:
        code = run_on_desktop([sys.executable, '-B', str(ROOT / 'quick_start.py')], cwd=ROOT, env=env,
                              output=out / 'process', timeout=args.timeout)
    except TimeoutError as error:
        code = str(error)
    path = out / 'result.json'
    result = json.loads(path.read_text('utf-8')) if path.exists() else {}
    summary = dict(passed=bool(result.get('passed') and result.get('daily') and result.get('gui_shutdown')), exit=code,
                   seconds=round(time.monotonic() - started), daily=result.get('daily'),
                   failed=[c for c in result.get('checks', []) if not c['passed']],
                   checked=len(result.get('checks', [])), info=result.get('info'), dialogs=result.get('dialogs'),
                   errors=[e[-1800:] for e in result.get('errors', [])])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
