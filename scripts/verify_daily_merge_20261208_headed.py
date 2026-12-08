"""Real-window check of the daily that merges the work finished on 2026-12-08.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs ``twobyteasr/acceptance/daily_merge_20261208_audit.py`` on a
generated project of 5,000 bilingual captions. Offline; no AI.

    python -X utf8 scripts/verify_daily_merge_20261208_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from verify_caption_transform_keyframes_headed import main

COUNT, STEP = 5_000, 1_200


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.subtitle_rules.subtitle_translation import migrate
    folder = out / 'projects' / 'daily-merge'
    folder.mkdir(parents=True)
    seconds = COUNT * STEP // 1000 + 5
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=640x360:r=10:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-g', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / 'long.mp4')],
                   check=True, timeout=400, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [StudioCue(f'c{i}', i * STEP + 100, i * STEP + 1100, f'第 {i} 条测试字幕，这是一句中等长度的台词',
                      'S00' if i % 3 != 2 else 'S01') for i in range(COUNT)]
    project = SubtitleProject(StudioMedia(str(folder / 'long.mp4'), duration_ms=seconds * 1000, width=640, height=360),
                              speakers=[StudioSpeaker('S00', '主播'), StudioSpeaker('S01', '嘉宾')], cues=cues)
    project.generation_metadata['translations'] = {
        c.id: f'Translated line number {i} for the bilingual timeline' for i, c in enumerate(cues)}
    migrate(project)
    project.studio_state['punctuation'] = {'mode': 'none'}
    project.validate()
    project.video_tracks[0].locked = False
    return save_project(project, folder / 'daily-merge.2byteproj')


if __name__ == '__main__':
    raise SystemExit(main('daily-merge-20261208', _fixture, __doc__))
