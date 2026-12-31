"""Projects kept outside the library folder stay in the library: a real window on a private desktop, isolated data.

    python -X utf8 scripts/verify_outside_projects.py --out tmp/<folder> [--exe <2ByteASR.exe>] [--library <folder on a mapped drive>]

Four starts of the program: open 15 projects, look again after a restart, with five projects on a share that does not
answer (192.0.2.0/24 is reserved for examples), and clear the list. ``results.json`` has every check.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--library', type=Path, help='must not exist yet; removed afterwards')
    args = parser.parse_args()
    out = args.out.resolve()
    assert out.is_relative_to(ROOT / 'tmp') and not out.exists(), out
    library = args.library or out / 'library'
    assert not library.exists(), library
    out.mkdir(parents=True)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out)
    sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
    from isolated_windows_desktop import run_on_desktop
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    media = out / '片子.mp4'
    subprocess.run([str(ROOT / 'tools/ffmpeg/bin/ffmpeg.exe'), '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=640x360:d=3', '-f', 'lavfi',
                    '-i', 'sine=d=3', '-pix_fmt', 'yuv420p', str(media)], check=True)

    def make(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        save_project(SubtitleProject(media=StudioMedia(path=str(media), duration_ms=3000),
                                     cues=[StudioCue(id='1', start_ms=0, end_ms=900, text=path.stem)]), path)
        return str(path)
    failed = []
    try:
        outside = make(out / 'drive/外部工程甲.2byteproj')
        in_backup = make(out / 'Backup/影片/外部备份夹乙.2byteproj')
        copy = make(library / '甲片/backup/库内备份.2byteproj')
        inside = [make(library / f'n{i}/库内{i:02}.2byteproj') for i in range(12)]
        (out / 'plan.json').write_text(json.dumps(dict(
            open=[outside, in_backup, copy, *inside], never=[Path(copy).stem],
            must=[Path(path).stem for path in (outside, in_backup, *inside)]), ensure_ascii=False), 'utf-8')
        settings = out / 'local/2ByteASR/SubtitleStudioPreview/settings.json'
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps(dict(project_root=str(library), studio_preferences=dict(auto_cover=False, recovery_policy='official'))), 'utf-8')
        env = dict(os.environ, TWOBYTEASR_ACCEPTANCE_DIR=str(out), TWOBYTEASR_ACCEPTANCE_SCENARIO='outside-projects',
                   TWOBYTEASR_STARTUP_PROJECT=outside, TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_STARTUP_SIZE='1400x900',
                   TWOBYTEASR_INVOKER_CWD=str(ROOT), QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
        env.pop('TWOBYTEASR_STARTUP_OPEN_STUDIO', None)
        command = [str(args.exe.resolve())] if args.exe else [sys.executable, '-X', 'utf8', '-B', str(ROOT / 'quick_start.py')]
        rows = []
        for phase in ('open', 'restart', 'offline', 'clear'):
            if phase == 'offline':
                saved = json.loads(settings.read_text('utf-8'))
                saved['recent_projects'] += [dict(path=rf'\\192.0.2.{1 if i < 4 else 5}\offline\外部离线{i}.2byteproj', name=f'外部离线{i}', cue_count=1)
                                             for i in range(5)]
                settings.write_text(json.dumps(saved, ensure_ascii=False), 'utf-8')
            try:
                code = run_on_desktop(command, cwd=ROOT, env=dict(env, OUTSIDE_PROJECTS_PHASE=phase), output=out / f'process-{phase}', timeout=300)
            except TimeoutError as error:
                code = str(error)
            answer = out / f'result-{phase}.json'
            result = json.loads(answer.read_text('utf-8')) if answer.is_file() else {}
            rows += [dict(row, action=f"{phase}: {row['action']}") for row in result.get('checks', ())]
            rows.append(dict(action=f'{phase}: ended well', ok=code == 0 and bool(result.get('passed')), exit_code=code, frozen=result.get('frozen'),
                             executable=result.get('executable'), longest_stop_ms=result.get('longest_stop_ms'), stopped_in=result.get('stopped_in'),
                             error=result.get('error')))
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
        failed = [row['action'] for row in rows if not row['ok']]
        (out / 'results.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), 'utf-8')
        print(len(rows), 'checks, failed:', failed)
    finally:
        if args.library:
            shutil.rmtree(library, ignore_errors=True)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
