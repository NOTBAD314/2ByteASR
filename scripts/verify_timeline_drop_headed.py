"""Real-window check: drags to and on the timeline (2026-12-09).

Reported with the 12-09 daily: a card dragged from the 素材 pool should land under the pointer and
show that it is being dragged; moving a picture or an adjustment layer onto a taken spot should make
a track; a track of pictures should have no empty audio row; deleting an audio row should not delete
the pictures above it. This builds a project (a 40 s main video, a picture on V2, an adjustment
layer in the pool), starts the real app from this source tree on a private desktop with an isolated
data folder and runs the ``timeline-drop`` scenario (``twobyteasr/acceptance/timeline_drop_audit.py``).
The pointer is not moved; see that file for how each drag is made.

    python -X utf8 scripts/verify_timeline_drop_headed.py --output <project>/tmp/<task>/<new folder>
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


def fixture(data: Path, ffmpeg: Path):
    from verify_overlay_playback_headed import media
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.media_generators import GeneratorSpec
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    main, _small, picture = media(ffmpeg, Path(tempfile.gettempdir()) / '2byteasr-overlay-playback', 40)
    project = SubtitleProject(StudioMedia(str(main), duration_ms=40_000, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '时间线拖放')])
    project.validate()
    project.media_pool[0].audio_metadata['has_audio'] = True
    project.video_tracks[0].locked = False
    still = pool.add_media_asset(project, picture, fingerprint='mark-picture', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=480, height=480, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    layer = GeneratorSpec('adjustment', duration_ms=5000).asset(data / 'generated')
    project.media_pool.append(layer)
    SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 2_000, 'new').redo()
    project.validate()
    path = data / 'project' / 'timeline-drop.2byteproj'
    path.parent.mkdir(parents=True)
    return save_project(project, path), dict(picture=still.asset_id, adjustment=layer.asset_id, picture_path=str(picture))


def main() -> int:
    from verify_overlay_playback_headed import launch
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, help='a folder with ffmpeg/ and mpv/ (default: the tree\'s, then the project\'s tools/)')
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=240)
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
    project, assets = fixture(data, ffmpeg)
    (data / 'cases.json').write_text(json.dumps(dict(project=str(project), **assets,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    code = launch('timeline-drop', data, profile, project, out, tools, ffmpeg, scratch, args.timeout, args.exe)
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
