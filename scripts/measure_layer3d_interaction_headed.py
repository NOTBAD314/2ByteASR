"""Real-window timing of 3D work in the monitor: dragging the 3D handle, scrubbing a 3D number, turning
the camera, and playing (2026-12-10, user: "operating the 3D preview is still very laggy").

Builds a project like the one in the user's report (a moving 1080p main video, three pictures of
1024, 570 and 48 pixels standing in space on V3-V5, a camera on V2), starts the real app from this
source tree on a private desktop with an isolated data folder, and runs the ``layer3d-panel``
scenario with a ``perf`` case (``twobyteasr/acceptance/layer3d_perf_probe.py``). No real mouse: Qt
pointer events are posted to the monitor, folded the way Windows folds them while a program is busy.

    python -X utf8 scripts/measure_layer3d_interaction_headed.py --output <project>/tmp/<task>/<new folder>
    ... --profile        the Qt thread under cProfile as well (slower; writes <action>-profile.json)
    ... --software       the 3D engine on the software renderer
    ... --plain-base     the main video at its default place (mpv shows it; only the pictures are composed)
    ... --monitor 1076x605   how large the monitor is made (the timeline and side panes give way)
    ... --ab             each action twice in a row: as the code was before the 2026-12-10 speed work
                         (``layer3d_perf_probe.emulate``), then as it is ("<action>@before", "<action>@after")
    ... --repeat N       the actions N times over (with --ab: before, after, before, after, ...)

Prints one JSON object per action: the Qt thread's longest busy stretches, how long each input took,
each paused composition, how many pictures per second mpv took into the video slot and the gaps
between them, input-to-picture latency, and for playback the composition time and size per frame.
The numbers are those of the adapter named in ``_engine``.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
SECONDS = 20
PICTURES = (('poster', 1024), ('portrait', 570), ('badge', 48))


def media(ffmpeg: Path, folder: Path):
    """A moving 1080p60 main video with sound and three see-through pictures (local disk)."""
    folder.mkdir(parents=True, exist_ok=True)
    main = folder / f'moving-{SECONDS}s.mp4'
    if not main.is_file():
        partial = main.with_suffix('.partial.mp4')
        subprocess.run([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=1920x1080:r=60:d={SECONDS}',
                        '-f', 'lavfi', '-i', f'sine=f=330:r=48000:d={SECONDS}', '-c:v', 'libx264', '-preset', 'veryfast',
                        '-g', '120', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(partial)],
                       check=True, timeout=300, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        partial.replace(main)
    from PIL import Image, ImageDraw
    pictures = {}
    for index, (name, side) in enumerate(PICTURES):
        path = folder / f'{name}-{side}.png'
        if not path.is_file():
            image = Image.new('RGBA', (side, side), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            colour = ((230, 120, 60), (80, 170, 230), (240, 220, 90))[index]
            draw.rounded_rectangle((0, 0, side-1, side-1), radius=max(2, side//10), fill=colour+(235,))
            for step in range(0, side, max(4, side//16)):
                draw.line((step, 0, side-1-step, side-1), fill=(255, 255, 255, 140), width=max(1, side//128))
            image.save(path)
        pictures[name] = (path, side)
    return main, pictures


def fixture(data: Path, ffmpeg: Path, plain_base: bool):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import camera3d, layer3d
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline import space_commands
    main, pictures = media(ffmpeg, Path(tempfile.gettempdir()) / '2byteasr-layer3d-measure')
    total = SECONDS * 1000
    project = SubtitleProject(StudioMedia(str(main), duration_ms=total, width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1000, '3D 操作计时')])
    project.validate()
    project.video_tracks[0].locked = False
    base = project.video_tracks[0].clips[0]
    if not plain_base:                  # as in the report: the main video joins the composed picture
        pool.update_video_clip_transform(project, project.video_tracks[0].id, base.id, dict(scale_x=.92, scale_y=.92))
    stack = QUndoStack()
    folder = data / 'project'
    folder.mkdir(parents=True)
    track_id, camera = space_commands.new_camera(stack, project, 0, total, focal_length=35., text='camera',
                                                 directory=folder / 'generated')
    space_commands.edit_layer(project, camera, dict(position_z=-1.6, rotation_y=-8.)).redo()
    made = dict(camera=camera)
    places = dict(poster=(.32, .5, .42, .25, 30.), portrait=(.7, .45, .5, .1, -25.), badge=(.55, .25, .2, -.1, 10.))
    for number, (name, (path, side)) in enumerate(pictures.items()):
        asset = pool.add_media_asset(project, path, fingerprint=f'picture-{name}', duration_ms=5000,
                                     video_metadata=dict(has_video=True, width=side, height=side, fps=30.),
                                     audio_metadata=dict(has_audio=False), materialize_audio=False)
        track = f'V{number + 3}'
        target = track if any(t.id == track for t in project.video_tracks) else 'new'
        before = {clip.id for t in project.video_tracks for clip in t.clips}
        command = SourceInsertCommand(project, SourceSelection(asset.asset_id, 0, asset.duration_ms, 'video'), 0, target)
        command.redo()
        clip_track, clip = next((t.id, c) for t in project.video_tracks for c in t.clips if c.id not in before)
        pool.trim_video_clip_edges(project, clip_track, clip.id, timeline_out_ms=total)
        across, down, scale, depth, turned = places[name]
        pool.update_video_clip_transform(project, clip_track, clip.id, dict(position_x=across, position_y=down,
                                                                           scale_x=scale, scale_y=scale))
        pool.set_clip_effect_keys(project, clip_track, clip.id, {layer3d.KEY: layer3d.cleaned(
            dict(enabled=True, position_z=depth, rotation_y=turned))})
        made[name] = clip.id
    assert camera3d.enabled(next(c for t in project.video_tracks for c in t.clips if c.id == camera).effects)
    project.validate()
    path = folder / 'layer3d-measure.2byteproj'
    return save_project(project, path), made


def actions(made, profile, repeat=1):
    rows = [
        dict(name='ring-y', kind='ring', axis='y', clip=made['poster'], ms=8000, seconds=4.),
        dict(name='arrow-z', kind='arrow', axis='z', seconds=3., reach=60.),
        dict(name='slide', kind='slide', seconds=3., reach=120.),
        dict(name='number-depth', kind='number', box='depth', seconds=3., reach=300.),
        dict(name='number-facing-y', kind='number', box='facing.1', seconds=3., reach=60.),
        dict(name='camera-ring', kind='camera-ring', axis='y', clip=made['camera'], seconds=3., reach=60.),
        dict(name='play', kind='play', clip=made['poster'], ms=2000, seconds=6.),
    ]
    if profile:
        for row in rows:
            row['profile'] = True
    if repeat > 1:              # the same actions again: each round's names end in #2, #3, ...
        rows = rows+[dict(row, name=f"{row['name']}#{round_}") for round_ in range(2, repeat+1) for row in rows]
    return rows


def main() -> int:
    import verify_overlay_playback_headed as base
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path)
    parser.add_argument('--window', default='1920x1080')
    parser.add_argument('--monitor', default='1076x605', help="the monitor's size in the window (the report's: 1076x605)")
    parser.add_argument('--timeout', type=int, default=420)
    parser.add_argument('--profile', action='store_true')
    parser.add_argument('--software', action='store_true')
    parser.add_argument('--plain-base', action='store_true')
    parser.add_argument('--ab', action='store_true')
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--exe', type=Path, help='a packaged 2ByteASR.exe instead of this source tree')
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
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    path, made = fixture(data, ffmpeg, args.plain_base)
    case = dict(name='perf', ms=8000, panel='video', clip=made['poster'], perf=actions(made, args.profile, args.repeat),
                monitor=[int(v) for v in args.monitor.split('x')], variants=['before', 'after'] if args.ab else None)
    (data / 'cases.json').write_text(json.dumps(dict(project=str(path), cases=[case],
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    if args.software:                       # the launcher drops this family of variables; put the one back
        import isolated_windows_desktop as desktop
        run = desktop.run_on_desktop
        desktop.run_on_desktop = lambda command, *, env, **rest: run(command, env=dict(env, TWOBYTEASR_COMPOSITOR='software'), **rest)
    code = base.launch('layer3d-panel', data, profile, path, out, tools, ffmpeg, scratch, args.timeout, exe=args.exe)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], shots=[])
    timed = next((shot.get('perf') for shot in result.get('shots', ()) if shot.get('perf')), None)
    summary = dict(exit=code, passed=result.get('passed'), perf=timed, errors=[e[-2000:] for e in result.get('errors', ())])
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), 'utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    del app
    return 0 if result.get('passed') and code == 0 and timed else 1


if __name__ == '__main__':
    raise SystemExit(main())
