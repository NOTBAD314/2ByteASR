"""Open projects repeatedly in one reused Studio window (real window, isolated data).

    python -X utf8 scripts/verify_open_reuse_headed.py --output tmp/<task>/open-reuse-1

The output folder must be new and inside a ``tmp`` folder: the repository's, or
a local one when the source tree is on a network share that refuses the
glossary's atomic replace (``C:\...\2ByteASR-dev\tmp\<task>\open-reuse-1``). See
``twobyteasr/acceptance/open_reuse_audit.py`` for what is checked.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))


def _ffmpeg(*arguments):
    subprocess.run([str(ROOT / 'tools' / 'ffmpeg' / 'bin' / 'ffmpeg.exe'), '-y', '-v', 'error', *arguments],
                   check=True, timeout=120)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--timeout', type=int, default=480)
    args = parser.parse_args()
    output = args.output.resolve()
    tmp_root = next((parent for parent in output.parents if parent.name.lower() == 'tmp'), None)
    if tmp_root is None or output.exists():
        raise ValueError('Choose a fresh output directory inside a tmp folder')
    if args.exe and not args.exe.resolve().is_file():
        parser.error('--exe must identify an existing executable')
    output.mkdir(parents=True)
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(output)
    from twobyteasr.test_isolation import install
    install()
    import subtitle_core as legacy
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project

    library = legacy.create_learned_content('原神', create_new=True)
    for term in ('芙宁娜', '那维莱特'):
        legacy.add_learned_mapping(library, term, term, category='角色', origin='手动')
    legacy.add_learned_mapping(library, '芙宁那', '芙宁娜', category='角色', origin='手动')

    folder = output / 'projects'
    paths = {}
    for name, seconds in (('mono', 14), ('bilingual', 16)):
        (folder / name).mkdir(parents=True)
        media = folder / name / f'{name}.mp4'
        _ffmpeg('-f', 'lavfi', '-i', f'testsrc2=size=1280x720:rate=30:duration={seconds}',
                '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={seconds}',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac', '-shortest', str(media))
        paths[name] = (folder / name / f'{name}.2byteproj', media, seconds * 1000)
    path, media, duration = paths['mono']
    save_project(SubtitleProject(
        media=StudioMedia(path=str(media), display_name='单语工程', duration_ms=duration, width=1280, height=720),
        cues=[StudioCue(f'm{i}', 1000 + i * 2000, 2600 + i * 2000, f'第 {i + 1} 句单语字幕') for i in range(6)],
    ), path)
    path, media, duration = paths['bilingual']
    evidence = {
        'e:0': {'moss_text': '然后他来到了那维来特的家', 'firered_text': '然后她来到了那维莱特的家',
                'qwen_asr_text': '然后她来到了那维莱特的家', 'primary_source': 'moss'},
        'e:1': {'moss_text': '芙宁那说他马上到', 'firered_text': '芙宁那说他马上到',
                'qwen_asr_text': '芙宁那说他马上到', 'primary_source': 'moss'},
    }
    cues = [StudioCue('c0', 500, 3500, '然后他来到了那维来特的家', evidence_refs=['e:0']),
            StudioCue('c1', 4500, 6500, '芙宁那说他马上到', evidence_refs=['e:1']),
            StudioCue('c2', 8000, 9500, '最后一句'), StudioCue('c3', 10000, 12000, '再补一句')]
    save_project(SubtitleProject(
        media=StudioMedia(path=str(media), display_name='双语审阅工程', duration_ms=duration, width=1280, height=720),
        cues=cues, asr_evidence=evidence, glossary_ids=[library],
        generation_metadata={'translations': {'c0': 'Then he came to Neuvillette\'s home',
                                              'c1': 'Furina says he will be right there',
                                              'c2': 'The last line', 'c3': 'One more line'}},
        studio_state={'bilingual': {'mode': 'bilingual'}, 'bilingual_mode': True},
    ), path)
    # Three more projects that were never opened and have no cover: Home and the
    # library must fill them in (more than the two that run at a time).
    from twobyteasr.projects.studio_project import register_recent_project
    uncovered = {}
    _path, media, duration = paths['mono']
    for index in range(3):
        target = folder / f'uncovered-{index}' / f'uncovered-{index}.2byteproj'
        target.parent.mkdir(parents=True)
        save_project(SubtitleProject(
            media=StudioMedia(path=str(media), display_name=f'没有封面 {index + 1}',
                              # A stale length far beyond the clip: the first frame is the fallback.
                              duration_ms=duration if index else 3_600_000, width=1280, height=720),
            cues=[StudioCue('u0', 1000, 2600, '一句字幕')]), target)
        register_recent_project(target, source_media=str(media), cue_count=1, name=f'没有封面 {index + 1}')
        uncovered[f'U{index}'] = str(target)
    (output / 'fixture.json').write_text(json.dumps(
        dict(mono=str(paths['mono'][0]), bilingual=str(paths['bilingual'][0]), library=library, uncovered=uncovered),
        ensure_ascii=False), 'utf8')

    env = os.environ.copy()
    for key in ('TWOBYTEASR_STARTUP_OPEN_STUDIO', 'TWOBYTEASR_STARTUP_RAISE',
                'TWOBYTEASR_STARTUP_EXIT_AFTER_INTERACTIVE', 'TWOBYTEASR_STARTUP_LEAVE_STUDIO'):
        env.pop(key, None)
    env.update(TWOBYTEASR_ACCEPTANCE_DIR=str(output), TWOBYTEASR_ACCEPTANCE_SCENARIO='open-reuse',
               TWOBYTEASR_STARTUP_PROJECT=str(paths['mono'][0]), TWOBYTEASR_INVOKER_CWD=str(tmp_root.parent),
               QT_QPA_PLATFORM='windows', TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', PYTHONUTF8='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
               HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', NO_PROXY='127.0.0.1,localhost')
    command = [str(args.exe.resolve())] if args.exe else [sys.executable, '-B', str(ROOT / 'quick_start.py')]
    from isolated_windows_desktop import run_on_desktop
    code = run_on_desktop(command, cwd=ROOT, env=env, output=output / 'process', timeout=args.timeout)
    receipt = output / 'result.json'
    deadline = time.monotonic() + 30
    result = {}
    while time.monotonic() < deadline:  # launchers may return before the GUI finishes
        try:
            result = json.loads(receipt.read_text('utf8'))
            if result.get('gui_shutdown'):
                break
        except (OSError, ValueError):
            pass
        time.sleep(.2)
    result['launcher_exit'] = code
    try:
        stderr = (output / 'process' / 'stderr.log').read_text('utf8', errors='replace')
    except OSError:
        stderr = ''
    # A timer or signal callback that touches a deleted widget only prints its stack.
    result['deleted_widget_errors'] = stderr.count('already deleted')
    result['passed'] = bool(result.get('passed') and code == 0 and result.get('gui_shutdown')
                            and not result['deleted_widget_errors'])
    receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    failed = [row for row in result.get('opens', []) if row.get('outcome') != 'ready']
    print(json.dumps(dict(passed=result['passed'], opens=len(result.get('opens', [])),
                          failed=[(row['label'], row.get('outcome'), (row.get('error') or {}).get('message'))
                                  for row in failed],
                          deleted_widget_errors=result['deleted_widget_errors'], launcher_exit=code, error=(result.get('error') or '')[-1500:], output=str(output)),
                     ensure_ascii=False, indent=1), flush=True)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
