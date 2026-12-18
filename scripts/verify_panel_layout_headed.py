"""Real-window check of the movable side panels and the workspaces of 2026-12-16.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/panel_layout_audit.py`` on a made project: a two-minute film with sound and a second film
for the source monitor. Offline. ``--software-video`` is for a machine whose graphics device does not start.

    python -X utf8 scripts/verify_panel_layout_headed.py --output <project>/tmp/<new folder> [--parts A,B]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence
    from twobyteasr.timeline.studio_media_pool import add_media_asset
    folder = out / 'projects' / 'panels'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())

    def make(name, colour, square, seconds):
        subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=c={colour}:s=1280x720:r=30:d={seconds}',
                        '-f', 'lavfi', '-i', f'color=c={square}:s=150x150:r=30:d={seconds}', '-f', 'lavfi', '-i',
                        f'sine=f=330:r=48000:d={seconds}', '-filter_complex', "[0][1]overlay=x='565+500*sin(0.9*t)':y=60:shortest=1",
                        '-map', '2:a', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac',
                        '-shortest', str(folder / name)], check=True, timeout=180,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    make('film.mp4', '0x1b3350', '0xe03030', 120)
    make('second.mp4', '0x2d4a2a', '0xe0b030', 60)
    cues = [SimpleNamespace(cue_id=str(n), start=n * 4 + .3, end=n * 4 + 3.6, speaker='S00', text=f'第 {n + 1} 句：面板搬家的时候，画面不会断')
            for n in range(28)]
    project = project_from_runtime_cues(folder / 'film.mp4', cues, generation_metadata={'language': {'code': 'zh'}})
    sequence = ensure_edit_sequence(project)
    sequence.video_track_locked = False
    project.edit_sequence = sequence.to_dict()
    for track in project.video_tracks:
        track.locked = False
    add_media_asset(project, folder / 'second.mp4', duration_ms=60_000,
                    video_metadata=dict(has_video=True, width=1280, height=720, fps=30.), audio_metadata={'has_audio': True})
    return Path(save_project(project, folder / ('panels' + PROJECT_SUFFIX)))


if __name__ == '__main__':
    from verify_canvas_fixes_headed import _pass_on
    from verify_caption_transform_keyframes_headed import main
    from verify_daily_20261210_headed import _data_on_drive_letter
    more = {}
    if '--software-video' in sys.argv:
        sys.argv.remove('--software-video')
        more.update(TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO='1', TWOBYTEASR_DIAGNOSTIC_HWDEC='no', QT_FFMPEG_DECODING_HW_DEVICE_TYPES=',',
                    TWOBYTEASR_VIDEO_DECODE_BACKEND='cpu')
    if '--parts' in sys.argv:
        at = sys.argv.index('--parts')
        more['TWOBYTEASR_ACCEPTANCE_PARTS'] = sys.argv[at + 1]
        del sys.argv[at:at + 2]
    _data_on_drive_letter(sys.argv)
    _pass_on(**more)
    raise SystemExit(main('panel-layout', _fixture, __doc__))
