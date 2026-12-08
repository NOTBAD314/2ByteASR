"""Real-window check: cut, undo, gap, ripple, text edits and save in the full app (2026-12-07).

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an
isolated data folder and runs the ``studio-zero-lag`` acceptance scenario
(``twobyteasr/acceptance/studio_zero_lag_audit.py``) on a generated bilingual project. Offline.

    python -X utf8 scripts/verify_studio_zero_lag_headed.py --output <project>/tmp/<new folder>
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from verify_caption_transform_keyframes_headed import main


def _fixture(out: Path, tools: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
    from twobyteasr.subtitle_rules.subtitle_translation import migrate
    from twobyteasr.timeline import studio_edit_sequence as seq, studio_media_pool as pool
    folder = out / 'projects' / 'zero-lag'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    for name, hz, picture in (('v1', 440, 'testsrc2'), ('v2', 660, 'smptehdbars')):
        subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'{picture}=s=1280x720:r=30:d=60',
                        '-f', 'lavfi', '-i', f'sine=f={hz}:r=48000:d=60', '-c:v', 'libx264', '-preset', 'veryfast',
                        '-g', '250', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / f'{name}.mp4')],
                       check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [StudioCue(f'c{i}', i * 1000 + 100, i * 1000 + 900, f'第 {i} 条字幕', 'S00') for i in range(30, 58)]
    project = SubtitleProject(StudioMedia(str(folder / 'v1.mp4'), duration_ms=60_000, width=1280, height=720),
                              speakers=[StudioSpeaker('S00', '主播')], cues=cues)
    project.generation_metadata['translations'] = {c.id: f'Caption number {c.id[1:]}' for c in cues}
    migrate(project)
    project.validate()
    project.video_tracks[0].locked = False
    sequence = seq.delete_timeline_range(seq.ensure_edit_sequence(project), 1_000, 30_000)
    sequence = seq.split_at_playhead(sequence, 20_000)
    seq.replace_runtime_sequence(project, sequence)
    pool.sync_primary_video_track_from_sequence(project, sequence)
    asset = pool.add_media_asset(project, folder / 'v2.mp4', fingerprint='v2', duration_ms=60_000)
    track = pool.create_video_track(project)
    pool.add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=9_000)
    pool.set_video_track_state(project, 'V1', enabled=False)
    project.validate()
    return save_project(project, folder / 'zero-lag.2byteproj')


if __name__ == '__main__':
    raise SystemExit(main('studio-zero-lag', _fixture, __doc__))
