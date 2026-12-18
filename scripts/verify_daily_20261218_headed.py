"""Real-window check of the 12-18 daily: changed modules load, Vocal Studio ships, and 1080p60 films come out.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/daily_20261218_audit.py``. Offline; the pointer and the user's desktop are not touched.
``--output`` has to be on a local disk: the card's caption route reads no network files.

    python -X utf8 scripts/verify_daily_20261218_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 600
    python -X utf8 scripts/verify_daily_20261218_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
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
    from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, sequence_of
    from twobyteasr.timeline.studio_transitions import set_transition
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'daily-20261218'
    folder.mkdir(parents=True)
    film = folder / 'film.mp4'
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                    'gradients=s=1920x1080:r=60:d=16:c0=0x16324f:c1=0x2f6f73:c2=0x5b4b8a:n=3:seed=7:speed=0.008',
                    '-f', 'lavfi', '-i', 'sine=frequency=220:sample_rate=48000:duration=16', '-c:v', 'libx264', '-preset',
                    'ultrafast', '-pix_fmt', 'yuv420p', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                    '-color_range', 'tv', '-g', '60', '-c:a', 'aac', '-ac', '2', '-shortest', str(film)],
                   check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    project = SubtitleProject(media=StudioMedia(path=str(film), duration_ms=16000, width=1920, height=1080),
                              cues=[StudioCue(f'c{n}', n * 1000, n * 1000 + 850, f'第 {n:02d} 条  大家好，我是兔白') for n in range(12)])
    hydrate_media_contract(project, probe_media_identity(str(film)))
    project.validate()
    save_project(project, folder / 'whole.2byteproj')
    sequence = EditSequence(source_path=str(film), source_duration_ms=16000, segments=[
        VideoSegment('first', str(film), 0, 6000, 0, 6000), VideoSegment('second', str(film), 9000, 15000, 6000, 12000)])
    EditSequenceCommand(project, sequence).redo()
    project.validate()
    track, edit = project.video_tracks[0], sequence_of(project)
    locked = track.locked, edit.video_track_locked
    track.locked = edit.video_track_locked = False         # the main track is locked; the workbench edits it unlocked
    first, second = track.clips[:2]
    set_transition(project, 'video', track.id, first.id, second.id, duration_ms=500)
    track.locked, edit.video_track_locked = locked
    project.render_settings.update(_cue_domain='timeline', play_res_x=1920, play_res_y=1080)
    project.validate()
    save_project(project, folder / 'cut.2byteproj')
    return folder / 'whole.2byteproj'


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('daily-20261218', _fixture, __doc__))
