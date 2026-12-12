"""Real-window check: the 「裁剪」 card rebuilt to draft B1 (2026-12-09).

This builds a project with one letterboxed 1080p video (black bars of 135 lines above and below),
starts the real app from this source tree on a private desktop with an isolated data folder and
runs the ``crop-card`` scenario (``twobyteasr/acceptance/crop_card_audit.py``): pictures of the card
untouched, with 去黑边 on and after dragging the top and left edges, in a dark and a light theme, at
the tool panel's normal and narrowest width; the stored values, the live preview, one undo step per
drag. The pointer is not moved.

    python -X utf8 scripts/verify_crop_card_headed.py --output <project>/tmp/<task>/<new folder>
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
SECONDS = 12
BARS = 135          # lines of black above and below a 1080-line picture (12.5 %)


def media(ffmpeg: Path, folder: Path) -> Path:
    """A moving test picture 1920×810 inside a 1920×1080 frame (letterboxed), with sound."""
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'letterboxed-{SECONDS}s.mp4'
    if not path.is_file():
        partial = path.with_suffix('.partial.mp4')
        run(ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s=1920x{1080 - 2 * BARS}:r=30:d={SECONDS}',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}',
            '-vf', f'pad=1920:1080:0:{BARS}:black', '-c:v', 'libx264', '-preset', 'veryfast', '-g', '60',
            '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial))
        partial.replace(path)
    return path


def fixture(data: Path, ffmpeg: Path) -> Path:
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    movie = media(ffmpeg, Path(tempfile.gettempdir()) / '2byteasr-crop-card')
    project = SubtitleProject(StudioMedia(str(movie), duration_ms=SECONDS * 1000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '裁剪卡')])
    project.validate()
    project.video_tracks[0].locked = False
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=30.)
    project.validate()
    path = data / 'project' / 'crop-card.2byteproj'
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
    scratch = Path(tempfile.gettempdir()) / '2byteasr-crop-card' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project = fixture(data, ffmpeg)
    (data / 'cases.json').write_text(json.dumps(dict(
        project=str(project), at_ms=4000, bars_percent=BARS / 1080 * 100, normal_width=440, narrow_width=360,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('crop-card', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + (f'\n       {json.dumps(facts, ensure_ascii=False)}' if facts else ''))
    print(json.dumps(dict(exit=code, passed=result['passed'], shots=result.get('shots'),
                          errors=[e[-2500:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
