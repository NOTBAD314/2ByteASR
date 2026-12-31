"""Jump back in the history panel, change words, Ctrl+Z three times, save: a real window on a private desktop, isolated data.

    python -X utf8 scripts/verify_history_jump.py --out tmp/<folder> [--exe <2ByteASR.exe>]

Before the repair of 2026-12-26 the third Ctrl+Z put one caption in twice and every later save was refused.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--exe', type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    assert out.is_relative_to(ROOT / 'tmp') and not out.exists(), out
    out.mkdir(parents=True)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out)
    sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
    from isolated_windows_desktop import run_on_desktop
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    media = out / '片子.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=640x360:d=10', '-f', 'lavfi',
                    '-i', 'sine=d=10', '-pix_fmt', 'yuv420p', str(media)], check=True)
    project = out / '歷史.2byteproj'
    save_project(SubtitleProject(media=StudioMedia(path=str(media), duration_ms=10000), cues=[
        StudioCue(id='one', start_ms=0, end_ms=900, text='第一句'), StudioCue(id='two', start_ms=3000, end_ms=4900, text='第二句'),
        StudioCue(id='three', start_ms=7000, end_ms=7900, text='第三句')]), project)
    env = dict(os.environ, TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='history-jump', TWOBYTEASR_STARTUP_PROJECT=str(project),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_SIZE='1400x900', TWOBYTEASR_INVOKER_CWD=str(ROOT),
               QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
    env.pop('TWOBYTEASR_STARTUP_OPEN_STUDIO', None)
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, '-X', 'utf8', '-B', str(ROOT / 'quick_start.py')]
    try:
        code = run_on_desktop(command, cwd=ROOT, env=env, output=out / 'process', timeout=180)
    except TimeoutError as error:
        code = str(error)
    answer = out / 'result.json'
    result = json.loads(answer.read_text('utf-8')) if answer.is_file() else {}
    rows = [*result.get('checks', ()), dict(action='ended well', ok=code == 0 and bool(result.get('passed')), exit_code=code,
                                            frozen=result.get('frozen'), executable=result.get('executable'), error=result.get('error'))]
    (out / 'results.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), 'utf-8')
    for row in rows:
        print(json.dumps(row, ensure_ascii=False), flush=True)
    return 0 if all(row['ok'] for row in rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())
