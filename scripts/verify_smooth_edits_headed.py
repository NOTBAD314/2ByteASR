"""Real window: the editing changes of 2026-12-24 on a generated film, from source or from a packaged program.

    python -X utf8 scripts/verify_smooth_edits_headed.py --output tmp/<new folder> [--exe <candidate>/2ByteASR.exe]
        [--parts q-w,linked,follow,speakers,locks,save-and-read] [--project <file> --task <json>] [--movie <file>]

Without ``--project`` it makes a 20-minute film with 900 captions, 135 speaker labels and a small second picture.
``--task`` adds what a given project must look like (``steps``, ``first``, ``last``). The project is copied; the run has its
own data folder and a desktop of its own, and no service is asked.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PARTS = 'q-w,linked,follow,speakers,locks,save-and-read'


def film(path, minutes):
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                    f'testsrc2=s=1280x720:r=10:d={minutes * 60}', '-f', 'lavfi', '-i', f'sine=f=220:r=48000:d={minutes * 60}',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '20', '-crf', '36', '-c:a', 'aac', '-b:a', '64k',
                    '-shortest', str(path)], check=True, timeout=400, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


def make(target, movie, minutes=20, cues=900):
    """The project and what the walk needs to know about it."""
    from benchmark_studio_editing_headed import build, many_speakers
    from twobyteasr.projects import studio_project as sp
    project = build(cues, minutes, 1, 1, movie=movie)
    many_speakers(project)
    project.generation_metadata['language'] = {'code': 'zh'}
    small = (60_000, 75_000)
    project.video_tracks.append(sp.VideoTrack('V2', 'V2', z_index=2, clips=[sp.VideoClip(
        'small', project.video_tracks[0].clips[0].asset_id, 300_000, 315_000, *small, audio_enabled=False,
        transform=sp.VideoTransform(scale_x=.3, scale_y=.3))]))
    project.validate()
    sp.save_project(project, target)
    return dict(small_picture=small, word='精')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--parts', default=PARTS)
    parser.add_argument('--project', type=Path)
    parser.add_argument('--task', type=Path)
    parser.add_argument('--movie', type=Path)
    parser.add_argument('--keep', type=Path, help='copy the project as the walk left it to this file')
    parser.add_argument('--timeout', type=int, default=300)
    args = parser.parse_args()
    out = args.output.resolve()
    if out.exists() or out.parent.name != 'tmp':
        parser.error('Choose a new output folder in a folder named tmp')
    out.mkdir(parents=True)
    (out / '.rc1-verification').write_text('isolated')
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out)
    sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
    path, original = out / 'case.2byteproj', None
    if args.project:
        original = hashlib.sha256(args.project.read_bytes()).hexdigest()
        shutil.copyfile(args.project, path)
        for beside in args.project.parent.glob('recognition_evidence.*.json.gz'):
            shutil.copyfile(beside, out / beside.name)
        task = {}
    else:
        task = make(path, args.movie.resolve() if args.movie else film(out / 'film.mp4', 20))
    if args.task:
        task.update(json.loads(args.task.read_text('utf-8')))
    (out / 'smooth-edits.json').write_text(json.dumps({**task, 'parts': args.parts.split(',')}, ensure_ascii=False), 'utf-8')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTEASR_', '2BYTEASR_', 'PYTHON', 'QT_', 'PYSIDE', '_PYI_'))}
    env.update({'2BYTEASR_USER_DATA_ROOT': str(out / 'local')}, LOCALAPPDATA=str(out / 'local'), APPDATA=str(out / 'roaming'),
               PYTHONUTF8='1', TWOBYTEASR_TEST_ROOT=str(out), TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1',
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_RAISE='1', TWOBYTEASR_STARTUP_PROJECT=str(path),
               TWOBYTEASR_DISABLE_UPDATE_CHECK='1', TWOBYTEASR_ACCEPTANCE_DIR=str(out),
               TWOBYTEASR_ACCEPTANCE_SCENARIO='studio-candidate', TWOBYTEASR_RC_CASE='smooth-edits',
               TWOBYTEASR_RC_START=str(time.time()), TWOBYTEASR_INVOKER_CWD=str(out.parents[1]), QT_QPA_PLATFORM='windows',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9',
               NO_PROXY='127.0.0.1,localhost')
    if args.exe:
        exe = args.exe.resolve()
        command, cwd = [exe], exe.parent
    else:
        command, cwd = [sys.executable, '-B', ROOT / 'quick_start.py'], ROOT
        env['TWOBYTEASR_MPV'] = str(ROOT / 'tools/mpv/mpv.exe')
    from isolated_windows_desktop import run_on_desktop
    code = run_on_desktop(command, cwd=cwd, env=env, output=out / 'process', timeout=args.timeout)
    rows = json.loads((out / 'results.json').read_text('utf-8')) if (out / 'results.json').is_file() else []
    for row in rows:
        print({k: (v if len(str(v)) < 420 else str(v)[-420:]) for k, v in row.items() if k not in ('journal', 'profile', 'cwd')})
    if args.keep and path.is_file():
        shutil.copyfile(path, args.keep)
        for beside in out.glob('recognition_evidence.*.json.gz'):
            shutil.copyfile(beside, args.keep.parent / beside.name)
    unchanged = original is None or hashlib.sha256(args.project.read_bytes()).hexdigest() == original
    passed = (code == 0 and unchanged and bool(rows) and rows[-1].get('action') == 'closing' and rows[-1]['ok']
              and rows[0]['frozen'] == bool(args.exe) and all(row.get('ok') is not False for row in rows))
    print(json.dumps(dict(passed=passed, exit=code, original_unchanged=unchanged, exe=str(args.exe or 'source')), ensure_ascii=False))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
