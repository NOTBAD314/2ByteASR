"""Real-window check: captions show as soon as a project opens, and stay through effects and transitions (2026-12-18).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/caption_presence_20261218_audit.py`` on a generated dark film cut in two, one caption over all of it.
Offline; the pointer and the user's desktop are not touched.

    python -X utf8 scripts/verify_caption_presence_20261218_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 300
    python -X utf8 scripts/verify_caption_presence_20261218_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter

LENGTH = 120            # seconds: about 400 captions, like a five-minute game recording


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract, save_project
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline.studio_edit_commands import EditSequenceCommand
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'caption-presence'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    f'gradients=s=1920x1080:r=60:d={LENGTH}:c0=0x101820:c1=0x1c2c3a:c2=0x241c34:n=3:seed=3:speed=0.01',
                    '-f', 'lavfi', '-i', f'sine=frequency=220:sample_rate=48000:duration={LENGTH}', '-c:v', 'libx264', '-preset',
                    'ultrafast', '-tune', 'zerolatency', '-pix_fmt', 'yuv420p', '-g', '60', '-c:a', 'aac', '-ac', '2', '-shortest', str(film)],
                   check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=LENGTH * 1000, width=1920, height=1080),
                              cues=[StudioCue('c0', 0, 9000, '字幕在不在 大家好我是兔白'),
                                    StudioCue('c1', 9000, 17500, '第二条字幕 过渡前后都要在')]
                              + [StudioCue(f'n{n}', 20000 + n * 700, 20000 + n * 700 + 600, f'第 {n} 条 实况字幕内容各不相同 {n * 7919 % 1000}')
                                 for n in range((LENGTH * 1000 - 21000) // 700)])
    hydrate_media_contract(project, probe_media_identity(str(film)))
    project.validate()
    sequence = EditSequence(source_path=str(film), source_duration_ms=LENGTH * 1000, segments=[
        VideoSegment('first', str(film), 0, 9000, 0, 9000), VideoSegment('second', str(film), 11000, LENGTH * 1000, 9000, LENGTH * 1000 - 2000)])
    EditSequenceCommand(project, sequence).redo()
    project.render_settings.update(play_res_x=1920, play_res_y=1080)
    project.validate()
    return save_project(project, folder / 'cut.2byteproj')


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('caption-presence-20261218', _fixture, __doc__))
