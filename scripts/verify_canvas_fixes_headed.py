"""Real-window check of the editing fixes of 2026-12-15: one canvas, Looks, pictures pulled left, the waveform's volume.

Starts the real app (this source tree, or a packaged ``--exe``) on a private desktop with an isolated data folder and
runs ``twobyteasr/acceptance/canvas_fixes_audit.py`` on a made project: a 16:9 film with sound, an upright green-screen
film and a picture. Offline. ``--software-video`` is for a machine whose graphics device does not start.

    python -X utf8 scripts/verify_canvas_fixes_headed.py --output <project>/tmp/<new folder> [--parts A,B]
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT)]


def _fixture(out: Path, tools: Path) -> Path:
    from types import SimpleNamespace
    from PIL import Image, ImageDraw
    from twobyteasr.projects.studio_project import PROJECT_SUFFIX, project_from_runtime_cues, save_project
    from twobyteasr.timeline.studio_edit_sequence import ensure_edit_sequence
    from twobyteasr.timeline.studio_media_pool import add_media_asset
    folder = out / 'projects' / 'canvas'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())

    def make(name, *inputs):
        subprocess.run([str(ffmpeg), '-v', 'error', '-y', *inputs, '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                        '-g', '30', str(folder / name)], check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    make('film.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=20', '-f', 'lavfi', '-i',
         'aevalsrc=0.12*sin(440*2*PI*t)*(0.35+0.65*abs(sin(1.7*t))):s=48000:d=20', '-c:a', 'aac', '-shortest')
    make('green.mp4', '-f', 'lavfi', '-i', 'color=c=0x00ff00:s=720x1280:r=30:d=12', '-f', 'lavfi', '-i', 'color=c=0xe04040:s=300x500:r=30:d=12',
         '-filter_complex', "[0][1]overlay=x='210+60*sin(2*t)':y=400:shortest=1")
    picture = Image.new('RGB', (1000, 750), '#d8a04a')
    ImageDraw.Draw(picture).ellipse((250, 125, 750, 625), fill='#5a2f7a')
    picture.save(folder / 'photo.png')
    cues = [SimpleNamespace(cue_id='1', start=.5, end=3., speaker='S00', text='画幅固定之后，字幕的位置也不会跟着跳')]
    project = project_from_runtime_cues(folder / 'film.mp4', cues, generation_metadata={'language': {'code': 'zh'}})
    sequence = ensure_edit_sequence(project)
    sequence.video_track_locked = False
    project.edit_sequence = sequence.to_dict()
    for track in project.video_tracks:
        track.locked = False
    for name, ms, size in (('green.mp4', 12_000, (720, 1280)), ('photo.png', 5_000, (1000, 750))):
        add_media_asset(project, folder / name, duration_ms=ms, video_metadata=dict(has_video=True, width=size[0], height=size[1], fps=30.),
                        audio_metadata={'has_audio': False})
    return Path(save_project(project, folder / ('canvas' + PROJECT_SUFFIX)))


def _pass_on(**values):
    """The shared harness drops this process's TWOBYTEASR_ variables."""
    import isolated_windows_desktop
    run = isolated_windows_desktop.run_on_desktop
    isolated_windows_desktop.run_on_desktop = lambda command, *, env, **rest: run(command, env={**env, **values}, **rest)


if __name__ == '__main__':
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
    raise SystemExit(main('canvas-fixes', _fixture, __doc__))
