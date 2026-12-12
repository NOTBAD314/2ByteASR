"""Real-window check of the 2026-12-09 daily (on top of the 1.2.3 daily of 12-08).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_20261209_audit.py`` on a generated
project of 60 captions on a two-minute 720p clip: 兔白 in the editor, 框选屏幕并翻译, and the
picture on the export page during a two-session burn-in (needs an NVIDIA card). Offline; no AI.

    python -X utf8 scripts/verify_daily_20261209_headed.py --output <project>/tmp/<new folder> --timeout 540
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from verify_caption_transform_keyframes_headed import main


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    folder = out / 'projects' / 'daily-20261209'
    folder.mkdir(parents=True)
    seconds = 120
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1280x720:r=30:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '30', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / 'clip.mp4')],
                   check=True, timeout=200, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [StudioCue(f'c{i}', i * 2000 + 200, i * 2000 + 1800, f'第 {i + 1} 句字幕 SUBTITLE {i + 1}')
            for i in range(seconds // 2)]
    project = SubtitleProject(StudioMedia(str(folder / 'clip.mp4'), duration_ms=seconds * 1000, width=1280, height=720),
                              cues=cues)
    project.validate()
    return save_project(project, folder / 'daily-20261209.2byteproj')


if __name__ == '__main__':
    raise SystemExit(main('daily-20261209', _fixture, __doc__))
