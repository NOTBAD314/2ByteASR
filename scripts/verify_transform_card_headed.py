"""Real-window check: the 「变换」 card rebuilt to draft A3 (2026-12-09).

This builds a project whose main video has position, scale and opacity keys, starts the real app
from this source tree on a private desktop with an isolated data folder and runs the
``transform-card`` scenario (``twobyteasr/acceptance/transform_card_audit.py``): pictures of the card
at the tool panel's opening and narrowest width in a dark and a light theme, the 锚点 row typed and
dragged (stored value, one undo step, picture still), a ‹ ◆ › button adding a key and a lane diamond
opening the easing editor. The pointer is not moved.

    python -X utf8 scripts/verify_transform_card_headed.py --output <project>/tmp/<task>/<new folder>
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
PLAYHEAD_MS = 1500
KEYS = dict(
    position_x=[[0, .35, 'linear'], [3000, .65, 'ease-in-out'], [6000, .5, 'linear']],
    position_y=[[0, .45, 'linear'], [3000, .55, 'ease-in-out'], [6000, .5, 'linear']],
    scale_x=[[0, 1., 'ease-out'], [6000, .7, 'linear']],
    scale_y=[[0, 1., 'ease-out'], [6000, .7, 'linear']],
    opacity=[[0, 0., 'linear'], [600, 1., 'linear'], [5400, 1., 'linear'], [6000, 0., 'linear']],
)
POSITION_KEY_MS = [0, 3000, 6000]


def media(ffmpeg: Path, folder: Path) -> Path:
    """A moving 1080p test picture with sound."""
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


def fixture(data: Path, ffmpeg: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    movie = media(ffmpeg, Path(tempfile.gettempdir()) / '2byteasr-transform-card')
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=SECONDS * 1000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '变换卡')])
    project.validate()
    track = project.video_tracks[0]
    track.locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=30.)
    pool.set_clip_effect_keys(project, track.id, track.clips[0].id, dict(video_keyframes=KEYS))
    project.validate()
    path = data / 'project' / 'transform-card.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path)


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe to check instead of this source tree')
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    scratch = Path(tempfile.gettempdir()) / '2byteasr-transform-card' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, ffmpeg)
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), playhead_ms=PLAYHEAD_MS, key_ms=POSITION_KEY_MS,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('transform-card', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], checks=[])
    for item in result['checks']:
        detail = item.get('detail')
        print(f"{'ok  ' if item['passed'] else 'FAIL'} {item['name']}"
              + (f'\n       {json.dumps(detail, ensure_ascii=False)}' if detail not in (None, [], {}) else ''))
    print(json.dumps(dict(exit=code, passed=result['passed'], errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
