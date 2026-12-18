"""Real-window check: a V2 clip moves to V3 and back, and Alt+click deletes only its picture or its sound (2026-12-18).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/timeline_alone_20261218_audit.py`` on two generated films: one on V1, the other in three clips on V2 and V3, each with its sound.
Offline; the pointer and the user's desktop are not touched. Screenshots of the window and the timeline are kept.

    python -X utf8 scripts/verify_timeline_alone_20261218_headed.py --output <checkout on C:>/tmp/<new folder> --timeout 240
    python -X utf8 scripts/verify_timeline_alone_20261218_headed.py --output ... --exe <dist>/2ByteASR/2ByteASR.exe
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys

from verify_caption_transform_keyframes_headed import main
from verify_daily_20261210_headed import _data_on_drive_letter


def _film(ffmpeg: Path, path: Path, colour: str, seconds: int, tone: int):
    subprocess.run([str(ffmpeg), '-v', 'error', '-y',
                    '-f', 'lavfi', '-i', f'color=c={colour}:s=1280x720:r=30:d={seconds}',
                    '-f', 'lavfi', '-i', f'sine=frequency={tone}:sample_rate=48000:duration={seconds}',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '30',
                    '-c:a', 'aac', '-ac', '2', '-shortest', str(path)],
                   check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, hydrate_media_contract,
                                                    save_project, sync_linked_av_contract)
    from twobyteasr.studio.studio_helpers import probe_media_identity
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = out / 'projects' / 'timeline-alone'
    folder.mkdir(parents=True)
    main_film, side_film = folder / 'main.mp4', folder / 'side.mp4'
    _film(ffmpeg, main_film, '0x305080', 20, 220)
    _film(ffmpeg, side_film, '0x40A040', 6, 440)
    project = SubtitleProject(media=StudioMedia(path=str(main_film), duration_ms=20000, width=1280, height=720),
                              cues=[StudioCue('c0', 0, 1500, '开头')])
    hydrate_media_contract(project, probe_media_identity(str(main_film)))
    project.validate()
    asset = add_media_asset(project, str(side_film), duration_ms=6000)
    create_video_track(project, 'V2')
    create_video_track(project, 'V3')
    add_video_clip(project, 'V2', asset.asset_id, timeline_in_ms=6000, source_in_ms=0, source_out_ms=4000)
    # V2 keeps a clip after the first one leaves (an emptied track is removed), V3 has one elsewhere
    add_video_clip(project, 'V2', asset.asset_id, timeline_in_ms=14000, source_in_ms=4000, source_out_ms=6000)
    add_video_clip(project, 'V3', asset.asset_id, timeline_in_ms=0, source_in_ms=0, source_out_ms=2000)
    sync_linked_av_contract(project)
    project.render_settings.update(play_res_x=1280, play_res_y=720)
    project.validate()
    return save_project(project, folder / 'timeline.2byteproj')


if __name__ == '__main__':
    _data_on_drive_letter(sys.argv)
    raise SystemExit(main('timeline-alone-20261218', _fixture, __doc__))
