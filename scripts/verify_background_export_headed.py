"""Real-window check of the 2026-12-09 requests: 后台导出, 加入队列, smooth keyframes, hidden boxes.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs the ``background-export`` acceptance scenario
(``twobyteasr/acceptance/background_export_audit.py``) on two 40 s 720p projects made here (the
main clip of the first one gets position and scale keyframes in the scenario). The 主力转写 card
is set to MAI-Transcribe 2.5 through OpenRouter (no key, nothing is sent). Offline; nothing is
read from or written to the real user data. The output goes under the project's ``tmp/``.

    python -X utf8 scripts/verify_background_export_headed.py --output <project>/tmp/<new folder>

Add --queue-only for a 25 s 1080p60 project and the Studio → Home → second project
workflow and restart, without the independent home-card and motion-table comparisons.
--load-profile measures that switch and panel under load, omitting the restart.
--load-interact measures the panel, timeline and playback during the same encode
while remaining in Studio (no project switch or restart).
--load-compare also replays those inputs in the same window after encoding.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
PROFILE = '--load-profile' in sys.argv
COMPARE = '--load-compare' in sys.argv
INTERACT = '--load-interact' in sys.argv or COMPARE
QUEUE_ONLY = '--queue-only' in sys.argv or PROFILE or INTERACT
SECONDS = 25 if QUEUE_ONLY else 40


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import project_from_runtime_cues, save_project
    ffmpeg = next(p for p in (tools / 'ffmpeg' / 'bin' / 'ffmpeg.exe', tools / 'ffmpeg' / 'ffmpeg.exe') if p.is_file())
    media = out / 'media' / 'moving.mp4'
    media.parent.mkdir(parents=True)
    # Enough real work to exercise switching even on a fast desktop encoder.
    source = '1920x1080:r=60' if QUEUE_ONLY else '1280x720:r=30'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s={source}:d={SECONDS}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'veryfast',
                    '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(media)],
                   check=True, timeout=300, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [SimpleNamespace(cue_id=f'cue-{index}', start=index * 2.0 + .2, end=index * 2.0 + 1.8,
                            text=f'第 {index + 1} 句：后台导出时继续编辑下一个工程', speaker='S00')
            for index in range(SECONDS // 2)]
    paths = []
    for name in ('keyframes', 'next'):
        project = project_from_runtime_cues(media, cues, generation_metadata={'language': {'code': 'zh', 'requested': 'zh'}})
        project.video_tracks[0].locked = False
        path = out / 'projects' / name / f'{name}.2byteproj'
        path.parent.mkdir(parents=True)
        paths.append(save_project(project, path))
    exports = out / 'exports'
    exports.mkdir()
    # A source tree under TWOBYTEASR_TEST_ROOT reads its settings from profile/config/ (the shared
    # launcher's profile/local/2ByteASR/ copy is what a package reads).
    import verify_smooth_dialogs_bunny_headed as shared
    config = out / 'profile' / 'config'
    config.mkdir(parents=True, exist_ok=True)
    (config / '2byteasr_settings.json').write_text(json.dumps(shared.SETTINGS, ensure_ascii=False, indent=2), 'utf-8')
    (out / 'background-export.json').write_text(json.dumps(dict(queue_only=QUEUE_ONLY, profile=PROFILE or INTERACT, interact=INTERACT,
        compare=COMPARE, project=str(paths[0]), second_project=str(paths[1]), exports=str(exports)), ensure_ascii=False, indent=1), 'utf-8')
    return paths[0]


def _restart(out, result, command, cwd, env, timeout):
    from isolated_windows_desktop import run_on_desktop
    restart = out / 'restarted'
    restart.mkdir()
    spec = json.loads((out / 'background-export.json').read_text('utf-8'))
    row = result['metrics']['after_background_click']['rows'][0]
    spec['restart'] = dict(id=row['id'], mtime_ns=(out / 'exports/bg-one.mp4').stat().st_mtime_ns)
    (restart / 'background-export.json').write_text(json.dumps(spec), 'utf-8')
    code = run_on_desktop(command, cwd=cwd, env=env, output=restart / 'process', timeout=timeout)
    if code or not (restart / 'result.json').is_file():
        print(f'Restart failed ({code}), see {restart / "process"}')
        return 1
    receipt = json.loads((restart / 'result.json').read_text('utf-8'))
    print(json.dumps(receipt, ensure_ascii=False))
    return 0 if code == 0 and receipt['passed'] and receipt.get('gui_shutdown') else 1


def main() -> int:
    import verify_smooth_dialogs_bunny_headed as shared
    from verify_caption_transform_keyframes_headed import main as run
    for flag in ('--load-profile', '--load-interact', '--load-compare', '--queue-only'):
        if flag in sys.argv:
            sys.argv.remove(flag)
    models = dict(shared.SETTINGS['models'], qwen_asr_api_provider='openrouter_word',
                  qwen_asr_api_protocol='openrouter_verbose_json', qwen_asr_api_model='microsoft/mai-transcribe-2.5',
                  qwen_asr_api_url='https://openrouter.ai/api/v1/audio/transcriptions')
    shared.SETTINGS = dict(shared.SETTINGS, models=models)
    return run(scenario='background-export', build=_fixture, about=__doc__,
               after_success=_restart if QUEUE_ONLY and not (PROFILE or INTERACT) else None)


if __name__ == '__main__':
    raise SystemExit(main())
