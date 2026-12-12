"""Real-window check: drawing a nested sequence — how long, how large, and its progress window (2026-12-09).

Builds a project with a noisy 1080p60 video (camera-like: it does not compress to nothing) and a
picture above it, starts the real app from this source tree on a private desktop with an isolated
data folder and runs the ``nested-render`` scenario (``twobyteasr/acceptance/nested_render_audit.py``).

    python -X utf8 scripts/verify_nested_render_headed.py --output <project>/tmp/<task>/<new folder>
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
SECONDS = 6


def fixture(data: Path, ffmpeg: Path):
    from verify_overlay_playback_headed import media, run
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    folder = Path(tempfile.gettempdir()) / '2byteasr-overlay-playback'
    _main, _small, picture = media(ffmpeg, folder, 40)
    film = folder / f'noisy-{SECONDS}s.mp4'
    if not film.is_file():
        run(ffmpeg, '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=60:d={SECONDS},noise=alls=7:allf=t',
            '-f', 'lavfi', '-i', f'sine=f=440:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '16', '-g', '120', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest',
            str(film.with_suffix('.partial.mp4')))
        film.with_suffix('.partial.mp4').replace(film)
    project = SubtitleProject(StudioMedia(str(film), duration_ms=SECONDS * 1000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '嵌套生成')])
    project.validate()
    project.media_pool[0].video_metadata.update(fps=60., width=1920, height=1080, has_video=True)
    project.video_tracks[0].locked = False
    still = pool.add_media_asset(project, picture, fingerprint='mark-picture', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=480, height=480, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    made = {}
    for name, asset_id, length in (('film', project.media_pool[0].asset_id, SECONDS * 1000),
                                   ('mark', still.asset_id, 5000), ('lone', still.asset_id, 5000)):
        before = {c.id for t in project.video_tracks for c in t.clips}
        SourceInsertCommand(project, SourceSelection(asset_id, 0, length, 'video'), 0, 'new').redo()
        made[name] = next(c.id for t in project.video_tracks for c in t.clips if c.id not in before)
    track, clip = next((t.id, c) for t in project.video_tracks for c in t.clips if c.id == made['mark'])
    pool.update_video_clip_transform(project, track, clip.id, dict(scale_x=.25, scale_y=.25, position_y=.25))
    project.validate()
    path = data / 'project' / 'nested-render.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path), dict(full_frame=[made['film'], made['mark']], picture_alone=[made['lone']])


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
    scratch = Path(tempfile.gettempdir()) / '2byteasr-overlay-playback' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project, clips = fixture(data, ffmpeg)
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), **clips,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('nested-render', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], nests=[])
    for row in result['nests']:
        print(f"{row['name']:15} {row['seconds']:g} s of film, {row['frames']} frames: drawn in {row['took_s']} s "
              f"({row['frames_per_s']} frames/s)  {row['codec']} {row['pixels']}  {row['megabytes']} MB "
              f"({row['megabytes_per_s']} MB per second of film)  window: {row['dialog']}")
    print(json.dumps(dict(exit=code, passed=result['passed'], errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
