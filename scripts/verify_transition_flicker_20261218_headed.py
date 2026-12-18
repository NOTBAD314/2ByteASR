"""Real-window check: playing through a transition shows no flashes (2026-12-18).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/transition_flicker_20261218_audit.py`` on a generated film, red before the cut and blue after it.
Offline; the pointer and the user's desktop are not touched. ``FLICKER_PRESETS`` (comma-separated preset ids, ``none``
for a plain cut) picks the transitions; ``FLICKER_KEEP_SHOTS=1`` keeps every screenshot inside them.

    python -X utf8 scripts/verify_transition_flicker_20261218_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 300
    python -X utf8 scripts/verify_transition_flicker_20261218_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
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
    folder = out / 'projects' / 'transition-flicker'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    # red for 10 s, then blue for 10 s; a pale bar sweeps across so every frame differs
    subprocess.run([str(ffmpeg), '-v', 'error', '-y',
                    '-f', 'lavfi', '-i', 'color=c=0xC04020:s=1920x1080:r=60:d=10',
                    '-f', 'lavfi', '-i', 'color=c=0x2050C0:s=1920x1080:r=60:d=10',
                    '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=20',
                    '-filter_complex', "[0:v][1:v]concat=n=2:v=1:a=0,drawbox=x='mod(t*400,1920)':y=0:w=40:h=1080:color=0xE0E0E0:t=fill[v]",
                    '-map', '[v]', '-map', '2:a', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '60',
                    '-c:a', 'aac', '-ac', '2', '-shortest', str(film)],
                   check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=20000, width=1920, height=1080),
                              cues=[StudioCue('c0', 0, 800, '开头')])
    hydrate_media_contract(project, probe_media_identity(str(film)))
    project.validate()
    sequence = EditSequence(source_path=str(film), source_duration_ms=20000, segments=[
        VideoSegment('first', str(film), 0, 9000, 0, 9000), VideoSegment('second', str(film), 11000, 20000, 9000, 18000)])
    EditSequenceCommand(project, sequence).redo()
    project.render_settings.update(play_res_x=1920, play_res_y=1080)
    project.validate()
    return save_project(project, folder / 'cut.2byteproj')


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('transition-flicker-20261218', _fixture, __doc__))
