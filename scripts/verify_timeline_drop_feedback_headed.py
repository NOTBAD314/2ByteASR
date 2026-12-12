"""Real-window check: files dragged in from Explorer, onto the picture, and clips dragged up and down (2026-12-10).

User, 12-10: drag videos and pictures from Explorer straight into the tracks (a track is made where
needed) or onto the picture (a new top track, the picture centred where it was let go); while a clip
is dragged up or down, show the lane it will go to -- a new one above, one put in between, one
below -- before the button is let go, as the red "不能放置" bar already does.

This builds a project (a 40 s main video with sound on V1, a picture on V2 and one on V3), starts the
real app from this source tree on a private desktop with an isolated data folder and runs the
``timeline-drop-feedback`` scenario (``twobyteasr/acceptance/timeline_drop_feedback_audit.py``). The
pointer is never moved: file drags are drag events with file URLs sent to the window under the point
(the way Windows hands them to Qt), clip drags are mouse events sent to the timeline.

    python -X utf8 scripts/verify_timeline_drop_feedback_headed.py --output <project>/tmp/<task>/<new folder>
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


def files(ffmpeg: Path, folder: Path) -> dict:
    """What gets dragged in: a picture, a short video with sound, a GIF and a file that is not media."""
    from verify_overlay_playback_headed import run
    folder.mkdir(parents=True, exist_ok=True)
    made = dict(picture=folder / 'card.png', video=folder / 'clip.mp4', gif=folder / 'anim.gif',
                text=folder / 'notes.txt')
    if not made['picture'].is_file():
        from PIL import Image
        Image.new('RGBA', (480, 320), '#e0a030').save(made['picture'])
    if not made['video'].is_file():
        run(ffmpeg, '-f', 'lavfi', '-i', 'testsrc2=s=640x360:r=30:d=4', '-f', 'lavfi', '-i', 'sine=f=440:d=4',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(made['video']))
    if not made['gif'].is_file():
        run(ffmpeg, '-f', 'lavfi', '-i', 'testsrc=s=200x200:r=10:d=2', str(made['gif']))
    if not made['text'].is_file():
        made['text'].write_text('not a picture', 'utf-8')
    return {key: str(value) for key, value in made.items()}


def fixture(data: Path, ffmpeg: Path, folder: Path):
    from verify_overlay_playback_headed import media
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    main, _small, picture = media(ffmpeg, folder, 40)
    project = SubtitleProject(StudioMedia(str(main), duration_ms=40_000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '拖入建轨')])
    project.validate()
    project.media_pool[0].audio_metadata['has_audio'] = True
    project.video_tracks[0].locked = False
    still = pool.add_media_asset(project, picture, fingerprint='mark-picture', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=480, height=480, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 2_000, 'new').redo()
    SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 12_000, 'new').redo()
    project.validate()
    path = data / 'project' / 'timeline-drop-feedback.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path), dict(picture=still.asset_id)


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--media', type=Path, help='where the generated files go (default: the temp folder; keep it on a local disk)')
    parser.add_argument('--window', default='1600x1000')
    parser.add_argument('--timeout', type=int, default=300)
    args = parser.parse_args()
    invoker = _project_root()
    out = args.output.resolve()
    if out.exists() or not out.is_relative_to(invoker / 'tmp'):
        raise ValueError(f'A fresh output directory under {invoker / "tmp"} is required')
    out.mkdir(parents=True)
    tools = next(p for p in (args.tools, ROOT / 'tools', invoker / 'tools') if p is not None and (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    folder = (args.media or Path(tempfile.gettempdir()) / '2byteasr-drop-feedback').resolve()
    scratch = Path(tempfile.gettempdir()) / '2byteasr-overlay-playback' / 'tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    data = Path(tempfile.mkdtemp(prefix='run-', dir=scratch)).resolve()
    profile = data / 'profile'
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(profile)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    project, assets = fixture(data, ffmpeg, folder)
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), **assets, files=files(ffmpeg, folder),
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('timeline-drop-feedback', data, profile, project, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], steps=[])
    for step in result['steps']:
        facts = {k: v for k, v in step.items() if k not in ('name', 'ok')}
        print(f"{'ok  ' if step['ok'] else 'FAIL'} {step['name']}" + ('' if step['ok'] else f'\n       {json.dumps(facts, ensure_ascii=False)}'))
    print(json.dumps(dict(exit=code, passed=result['passed'], errors=[e[-2500:] for e in result['errors']]),
                     ensure_ascii=False, indent=1))
    return 0 if result['passed'] and code == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
