"""Real-window check of the 12-16 daily: everything changed since 12-15b loads, and a 4K film with captions comes out.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261216_audit.py``. Offline; the pointer and the user's desktop are not touched.
``--output`` has to be on a local disk: the card's caption route reads no network files.

    python -X utf8 scripts/verify_daily_20261216_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 500
    python -X utf8 scripts/verify_daily_20261216_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract, save_project
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline.studio_edit_commands import EditSequenceCommand
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261216'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'gradients=s=3840x2160:r=30:d=16:c0=0x16324f:c1=0x2f6f73:c2=0x5b4b8a:n=3:seed=7:speed=0.008',
                    '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=16', '-c:v', 'libx264', '-preset',
                    'ultrafast', '-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                    '-color_range', 'tv', '-g', '30', '-c:a', 'aac', '-ac', '2', '-shortest', str(film)],
                   check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=16000, width=3840, height=2160),
                              cues=[StudioCue(f'c{n}', n * 1000, n * 1000 + 850, f'第 {n:02d} 条  大家好，我是兔白') for n in range(12)])
    hydrate_media_contract(project, probe_media_identity(str(film)))
    project.validate()
    save_project(project, folder / 'whole.2byteproj')
    sequence = EditSequence(source_path=str(film), source_duration_ms=16000, segments=[
        VideoSegment('first', str(film), 0, 6000, 0, 6000), VideoSegment('second', str(film), 9000, 15000, 6000, 12000)])
    EditSequenceCommand(project, sequence).redo()
    project.render_settings.update(_cue_domain='timeline', play_res_x=3840, play_res_y=2160)
    project.validate()
    save_project(project, folder / 'cut.2byteproj')
    return folder / 'whole.2byteproj'


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261216', _fixture, __doc__))
