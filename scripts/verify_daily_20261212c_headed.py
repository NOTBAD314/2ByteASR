"""Real-window check of the third 12-12 daily: saving, conflicts, nested editing and quick edits.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261212c_audit.py``. Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_daily_20261212c_headed.py --output <project>/tmp/<new folder> --timeout 400
    python -X utf8 scripts/verify_daily_20261212c_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.acceptance.daily_20261212c_audit import COUNT
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack, save_project
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261212c'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    seconds = COUNT // 2
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=640x360:r=24:d={seconds}',
                    '-f', 'lavfi', '-i', f'anullsrc=r=48000:cl=stereo:d={seconds}', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-pix_fmt', 'yuv420p', '-g', '24', '-c:a', 'aac', str(film)], check=True)
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=seconds * 1000, width=640, height=360),
                              cues=[StudioCue(f'c{n}', n * 500, n * 500 + 450, f'第 {n} 条字幕') for n in range(COUNT)])
    project.validate()
    project.video_tracks.append(VideoTrack('V2', 'V2', [
        VideoClip('overlay', project.media_pool[0].asset_id, 0, 2000, 0, 2000, audio_enabled=False)], z_index=1))
    project.validate()
    return save_project(project, folder / 'daily-20261212c.2byteproj')


if __name__ == '__main__':
    import sys
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261212c', _fixture, __doc__))
