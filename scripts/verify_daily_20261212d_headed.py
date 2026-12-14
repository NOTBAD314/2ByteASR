"""Real-window check of the fourth 12-12 daily: the term-library window and a batch of known issues.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261212d_audit.py``. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261212d_headed.py --output <project>/tmp/<new folder> --timeout 300
    python -X utf8 scripts/verify_daily_20261212d_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.acceptance.daily_20261212d_audit import LINES
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261212d'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    seconds = 60
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=640x360:r=24:d={seconds}',
                    '-f', 'lavfi', '-i', f'anullsrc=r=48000:cl=stereo:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-pix_fmt', 'yuv420p', '-g', '24', '-c:a', 'aac', str(film)], check=True)
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=seconds * 1000, width=640, height=360),
                              cues=[StudioCue(f'c{n}', n * 1000, n * 1000 + 900, LINES[n % len(LINES)]) for n in range(seconds)])
    project.generation_metadata['language'] = {'code': 'ja'}
    project.validate()
    return save_project(project, folder / 'daily-20261212d.2byteproj')


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261212d', _fixture, __doc__))
