"""Real-window check: no black frame over the tool panel or the subtitle list (2026-12-10).

User: opening or closing windows and options, the whole tool panel (and the subtitle list) flashed
a black frame and came back at once. This builds a project (a moving 1080p picture with keys on its
transform, twenty captions), starts the real app from this source tree on a private desktop with an
isolated data folder and runs the ``panel-flicker`` scenario
(``twobyteasr/acceptance/panel_flicker_audit.py``): tool panel tabs, folding cards, hiding and
showing both side panels, the chapter bar, Looks and problem-report windows opened and closed, the
subtitle list's menus, play / pause — each followed by reading, on a thread of its own, what the
window manager holds for the app's windows every few milliseconds. Interface zoom is set (default
125 %) because the user's zoom passes showed up as 0.5–0.6 s stalls when windows opened. A private
desktop is never composed: a black frame made only by the desktop composer is not seen here.

    python -X utf8 scripts/verify_panel_flicker_headed.py --output <project>/tmp/<task>/<new folder>
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 10
KEYS = dict(
    position_x=[[0, .35, 'linear'], [3000, .65, 'ease-in-out'], [6000, .5, 'linear']],
    scale_x=[[0, 1., 'ease-out'], [6000, .7, 'linear']],
    scale_y=[[0, 1., 'ease-out'], [6000, .7, 'linear']],
)


def media(ffmpeg: Path, folder: Path) -> Path:
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'testsrc-{SECONDS}s.mp4'
    if not path.is_file():
        partial = path.with_suffix('.partial.mp4')
        run(ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=30:d={SECONDS}',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'veryfast',
            '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial))
        partial.replace(path)
    return path


def fixture(data: Path, ffmpeg: Path, media_folder: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    movie = media(ffmpeg, media_folder)
    cues = [StudioCue(f'cue-{i}', i * 480, i * 480 + 420, f'第 {i + 1} 句字幕') for i in range(20)]
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=SECONDS * 1000, width=1920, height=1080), cues=cues)
    project.validate()
    track = project.video_tracks[0]
    track.locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=30.)
    pool.set_clip_effect_keys(project, track.id, track.clips[0].id, dict(video_keyframes=KEYS))
    project.validate()
    path = data / 'project' / 'panel-flicker.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help="a folder with ffmpeg/ and mpv/ (default: the tree's, then the project's tools/)")
    parser.add_argument('--work', type=Path, help='local folder for the test video and the isolated data (default: temp)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--zoom', type=int, default=125)
    parser.add_argument('--theme', default='warm')
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--only', default='', help='comma-separated groups: tabs,cards,panels,dialogs,menus,support,play')
    parser.add_argument('--save-all', action='store_true')
    parser.add_argument('--save-dialogs', action='store_true', help='save a picture of each window an action opened')
    parser.add_argument('--round-region', action='store_true',
                        help='cut dialogs and popups round with a window region, as on Windows 10')
    parser.add_argument('--save-copies', action='store_true',
                        help="save the window manager's copy and a fresh render of the window after each action")
    parser.add_argument('--film', default='', help='comma-separated action name prefixes: save every frame read')
    parser.add_argument('--reduced-motion', action='store_true', help="keep this machine's animation setting (off here)")
    parser.add_argument('--private-desktop-copy', action='store_true',
                        help='leave desktop copies to the private desktop (black: the panel morph never runs)')
    parser.add_argument('--timeout', type=int, default=540)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    work = (args.work or Path(tempfile.gettempdir()) / '2byteasr-panel-flicker').resolve()
    scratch = work / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from twobyteasr.app import ui_zoom
    ui_zoom.set_zoom_percent(args.zoom)     # isolated QSettings shared with the app (same test root)
    project = fixture(data, ffmpeg, work / 'media')
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), window=[int(v) for v in args.window.split('x')], theme=args.theme,
        rounds=args.rounds, only=[g for g in args.only.split(',') if g], save_all=args.save_all,
        motion=not args.reduced_motion, emulate_desktop=not args.private_desktop_copy,
        film=[f for f in args.film.split(',') if f], save_copies=args.save_copies, round_region=args.round_region,
        save_dialogs=args.save_dialogs),
        ensure_ascii=False, indent=1), 'utf-8')
    code = launch('panel-flicker', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], checks=[])
    for action in result.get('actions', []):
        zoom = sum(z[1] for z in action['zoom'] if z[0] == 'apply_to')
        copied = action.get('copied') or {}
        windows = [f"{w['cls']}{tuple(w['rect'][2:])}:{w['black_reads']}" for w in copied.get('windows', []) if w['black_reads']]
        print(f"{action['name']:<34} call {action['call_ms']:>7.1f} ms  read {copied.get('frames', 0):>3}  "
              f"black {copied.get('black_frames', 0):>2} cover {copied.get('cover_frames', 0):>3} dim {copied.get('dim_frames', 0):>2} "
              f"deepest {copied.get('deepest_dim')}  windows-black {windows}  "
              f"zoom {zoom:.0f} ms  sheets {len(action['big_sheets'])}  natives {len(action['new_native_windows'])}")
    for item in result.get('checks', []):
        detail = item.get('detail')
        print(f"{'ok  ' if item['passed'] else 'FAIL'} {item['name']}"
              + (f'\n       {json.dumps(detail, ensure_ascii=False)[:1500]}' if detail not in (None, [], {}) else ''))
    print(json.dumps(dict(exit=code, passed=result.get('passed'), environment=result.get('metrics', {}).get('environment'),
                          errors=[e[-2500:] for e in result.get('errors', [])]), ensure_ascii=False, indent=1))
    return 0 if result.get('passed') and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
