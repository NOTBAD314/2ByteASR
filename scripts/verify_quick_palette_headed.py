"""Real-window check of 万能秒搜 on Ctrl+Space (2026-12-16): its place, other editors' names, effects on what is selected.

Starts the real app on a private desktop with an isolated data folder and runs
``twobyteasr/acceptance/quick_palette_audit.py`` on a made project: a 20 s film with sound and three captions. Offline,
the mouse is not moved. ``--software-video`` is for a machine whose graphics device does not start, ``--scale 2`` runs
the window at 200 %.

    python -X utf8 scripts/verify_quick_palette_headed.py --output <project>/tmp/<new folder> [--parts A,C] [--scale 2]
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
    folder = out / 'projects' / 'palette'
    folder.mkdir(parents=True)
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=30:d=20', '-f', 'lavfi', '-i',
                    'sine=f=330:r=48000:d=20', '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac',
                    '-shortest', str(folder / 'film.mp4')], check=True, timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    cues = [SimpleNamespace(cue_id=str(n), start=start, end=start + 2.6, speaker='S00', text=text) for n, (start, text) in enumerate((
        (.5, '先选中，再按 Ctrl+空格'), (3.5, '这个画面有点故障的感觉'), (12., '第二段从这里开始')), 1)]
    project = project_from_runtime_cues(folder / 'film.mp4', cues, generation_metadata={'language': {'code': 'zh'}})
    sequence = ensure_edit_sequence(project)
    sequence.video_track_locked = False
    project.edit_sequence = sequence.to_dict()
    for track in project.video_tracks:
        track.locked = False
    return Path(save_project(project, folder / ('palette' + PROJECT_SUFFIX)))


def _taken(name):
    if name not in sys.argv:
        return ''
    at = sys.argv.index(name)
    value = sys.argv[at + 1]
    del sys.argv[at:at + 2]
    return value


if __name__ == '__main__':
    from verify_canvas_fixes_headed import _pass_on
    from verify_caption_transform_keyframes_headed import main
    from verify_daily_20261210_headed import _data_on_drive_letter
    more = {}
    if '--software-video' in sys.argv:
        sys.argv.remove('--software-video')
        more.update(TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO='1', TWOBYTEASR_DIAGNOSTIC_HWDEC='no', QT_FFMPEG_DECODING_HW_DEVICE_TYPES=',',
                    TWOBYTEASR_VIDEO_DECODE_BACKEND='cpu')
    if parts := _taken('--parts'):
        more['TWOBYTEASR_ACCEPTANCE_PARTS'] = parts
    if scale := _taken('--scale'):
        more['QT_SCALE_FACTOR'] = scale
    _data_on_drive_letter(sys.argv)
    _pass_on(**more)
    raise SystemExit(main('quick-palette', _fixture, __doc__))
