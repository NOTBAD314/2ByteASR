"""Real-window check of 2026-12-18: portrait captions the size of the export, and the interface faces.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/portrait_captions_audit.py`` on a made 720 × 1280 project with two speakers. Offline.

    python -X utf8 scripts/verify_portrait_captions_headed.py --output <project>/tmp/<new folder>
    python -X utf8 scripts/verify_portrait_captions_headed.py --output <project>/tmp/<new folder> --faces

``--faces`` starts with 界面字体 = 猫啃什锦黑 and 点缀字体 = 思源黑体 saved, as after a restart.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]
FACES = '--faces' in sys.argv


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    folder = out / 'projects' / 'portrait'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=0x203040:s=720x1280:r=30:d=6',
                    '-f', 'lavfi', '-i', 'aevalsrc=0.1*sin(440*2*PI*t):s=48000:d=6', '-c:v', 'libx264', '-preset', 'veryfast',
                    '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac', '-shortest', str(folder / 'portrait.mp4')],
                   check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [SimpleNamespace(cue_id='1', start=.5, end=3.8, speaker='S00', text='竖屏字幕在工作台和导出一样大'),
            SimpleNamespace(cue_id='2', start=1.0, end=2.4, speaker='S01', text='第二位说话人插话')]
    project = project_from_runtime_cues(folder / 'portrait.mp4', cues, generation_metadata={'language': {'code': 'zh'}})
    project.media.width, project.media.height = 720, 1280
    return Path(save_project(project, folder / ('portrait' + PROJECT_SUFFIX)))


def _save_faces(env):
    """Both data folders the app may read (source run: the test root; package: LOCALAPPDATA)."""
    preferences = {'studio_preferences': {'ui_font_family': 'MaokenAssortedSans', 'accent_font_family': 'Source Han Sans SC'}}
    roots = [Path(env['LOCALAPPDATA'])] + ([Path(env['TWOBYTEASR_TEST_ROOT']) / 'local'] if env.get('TWOBYTEASR_TEST_ROOT') else [])
    for root in roots:
        folder = root / '2ByteASR' / 'SubtitleStudioPreview'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'settings.json').write_text(json.dumps(preferences), 'utf-8')


def _pass_on(**values):
    """The shared harness drops this process's TWOBYTEASR_ variables."""
    import isolated_windows_desktop
    run = isolated_windows_desktop.run_on_desktop

    def start(command, *, env, **rest):
        _save_faces(env)
        return run(command, env={**env, **values}, **rest)
    isolated_windows_desktop.run_on_desktop = start


if __name__ == '__main__':
    from verify_caption_transform_keyframes_headed import main
    if FACES:
        sys.argv.remove('--faces')
        _pass_on(TWOBYTEASR_ACCEPTANCE_PARTS='faces,captions')
    raise SystemExit(main('portrait-captions', _fixture, __doc__))
