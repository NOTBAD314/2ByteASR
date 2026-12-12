"""Real-window check: layers standing in space in the monitor, paused and while the film plays (2026-12-09).

Builds the project of ``verify_overlay_playback_headed.py`` (a grey main video with magenta layers
above it), turns the layers into 3D layers, starts the real app from this source tree on a private
desktop with an isolated data folder and runs the ``overlay-playback`` scenario. mpv saves what it
shows; here the layer is found in those pictures by its colour and measured:

- ``tilted``: a picture turned 60 degrees about its vertical axis. With perspective its near edge is
  taller than its far edge; a flat picture has two equal edges.
- ``turning``: the same picture sliding across while it turns from 0 to 80 degrees. It gets narrower
  from one picture to the next.
- ``video_tilted``: a video layer turned 60 degrees.

    python -X utf8 scripts/verify_layer3d_preview_headed.py --output <project>/tmp/<task>/<new folder>
    ... --flat     the same film with flat layers (what the monitor shows without 3D)
    ... --panel    no playback: select each 3D layer and save the whole window, the tool panel and the player
    ... --demo     the 3D demo scene (``scripts/make_layer3d_demo.py``): the paused monitor at three moments beside
                   the same moments of the exported film, eight seconds of playback with the time each frame took
                   to compose, and the four views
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
TILT = dict(enabled=True, rotation_y=60.)
# name, what lies above the main video, its flat keyframes, its 3D values
CASES = [
    ('tilted', 'picture', {}, TILT),
    ('turning', 'picture', 'slide', dict(enabled=True, keys=dict(rotation_y=[[0, 0., 'linear'], [8000, 80., 'linear']]))),
    ('video_tilted', 'video', 'slide', TILT),
]


def edges(path):
    """(height of the layer's left edge, of its right edge, its width) in a saved picture; None when it is not there."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        pixels = np.asarray(image.convert('RGB')).astype(int)
    near = ((pixels[..., 0] - pixels[..., 1] > 50) & (pixels[..., 2] - pixels[..., 1] > 50)
            & (abs(pixels[..., 0] - pixels[..., 2]) < 60))
    columns = near.any(axis=0).nonzero()[0]
    if len(columns) < 8:
        return None
    left, right = int(columns.min()), int(columns.max())
    inset = max(2, (right - left) // 12)
    tall = lambda x: int(near[:, x - 1:x + 2].any(axis=1).sum())  # noqa: E731
    return tall(left + inset), tall(right - inset), right - left + 1


DEMO_MOMENTS = (3500, 6000, 11000)       # after the caption: the editor frames a selected caption, the film does not


def exported_frame(project, ffmpeg, folder, ms):
    """One frame of the film the export writes, through the whole route (graph, painter, FFmpeg)."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.system.processes import run_hidden_subprocess
    ass = folder / 'captions.ass'
    ass.write_text(compile_ass(project), encoding='utf-8-sig')
    film, picture = folder / f'export-{ms}.mkv', folder / f'export-{ms}.png'
    job = RenderJob(project.media.path, str(ass), str(film),
                    RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=30, quality=0,
                                   pixel_format='yuv444p'),
                    start_seconds=ms/1000, duration_seconds=.2, video_graph=capture_video_graph(project))
    run_render_job(ffmpeg, job)
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-i', str(film), '-frames:v', '1', str(picture)],
                          purpose='3d demo frame', check=True, timeout=60)
    return picture


def apart(shown, canvas, exported):
    """(mean, share of pixels more than 40/255 apart) between the monitor's picture and the exported frame,
    over the part of the player's window the canvas takes."""
    import numpy as np
    from PIL import Image
    x, y, width, height, ratio = canvas
    with Image.open(shown) as image:
        box = tuple(round(value*ratio) for value in (x, y, x+width, y+height))
        monitor = np.asarray(image.convert('RGB').crop(box)).astype(int)
    with Image.open(exported) as image:
        film = np.asarray(image.convert('RGB').resize((monitor.shape[1], monitor.shape[0]), Image.LANCZOS)).astype(int)
    gap = np.abs(monitor-film)
    return round(float(gap.mean()), 2), round(float((gap.max(axis=2) > 40).mean()), 4)


def demo(args, base, data, profile, out, tools, ffmpeg, scratch):
    import shutil
    import make_layer3d_demo as maker
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from twobyteasr.acceptance import layer3d_demo
    from twobyteasr.projects.studio_project import load_project
    keep = scratch / f'demo-{os.getpid()}'           # the exported frames: the app's run deletes ``data`` when it ends
    keep.mkdir(parents=True)
    try:
        folder = data / 'project'                   # the app under test opens only a project inside its own folder
        folder.mkdir(parents=True)
        film = maker.main_film(ffmpeg, folder / 'backdrop.mp4', layer3d_demo.DURATION_MS // 1000)
        path, made = layer3d_demo.build(folder, film)
        pictures = {ms: exported_frame(load_project(path), ffmpeg, keep, ms) for ms in DEMO_MOMENTS}
        shots = [dict(name=f'demo-{ms // 1000}s', ms=ms, panel='video') for ms in DEMO_MOMENTS]
        shots += [dict(name='demo-play', ms=500, panel='video', play=8.),
                  dict(name='demo-play-half', ms=5000, panel='video', play=3., shrink=1),
                  dict(name='demo-views', ms=6000, panel='video', views=4, clip=made['camera'])]
        (data / 'cases.json').write_text(json.dumps(dict(project=str(path), cases=shots,
            window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
        if args.software:                           # the launcher drops this family of variables; put the one back
            import isolated_windows_desktop as desktop
            run = desktop.run_on_desktop
            desktop.run_on_desktop = lambda command, *, env, **rest: run(command, env=dict(env, TWOBYTEASR_COMPOSITOR='software'), **rest)
        code = base.launch('layer3d-panel', data, profile, path, out, tools, ffmpeg, scratch, args.timeout)
        found = out / 'result.json'
        result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], shots=[])
        rows = {shot['name']: shot for shot in result.get('shots', ())}
        compared, problems = {}, []
        for ms in DEMO_MOMENTS:
            name = f'demo-{ms // 1000}s'
            if name not in rows or not (out / f'{name}-player.png').is_file():
                problems.append(f'{name}: no picture of the monitor')
                continue
            shutil.copy2(pictures[ms], out / f'{name}-export.png')
            compared[name] = apart(out / f'{name}-player.png', rows[name]['canvas'], pictures[ms])
            if compared[name][0] > 4. or compared[name][1] > .02:
                problems.append(f'{name}: the monitor and the exported frame are {compared[name]} apart')
        played = (rows.get('demo-play') or {}).get('played') or {}
        if not played.get('started') or not played.get('in_space'):
            problems.append(f'playback: {played}')
        print(json.dumps(dict(exit=code, passed=result['passed'], preview_against_export=compared, playback=played,
                              problems=problems, errors=[e[-1500:] for e in result['errors']]), ensure_ascii=False, indent=1))
        del app
        return 0 if result['passed'] and code == 0 and not problems else 1
    finally:
        shutil.rmtree(keep, ignore_errors=True)


def main() -> int:
    import verify_overlay_playback_headed as base
    from verify_smooth_dialogs_bunny_headed import _project_root
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path)
    parser.add_argument('--seconds', type=float, default=5.)
    parser.add_argument('--window', default='1600x900')
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--flat', action='store_true', help='leave the layers flat: what the same film looks like without 3D')
    parser.add_argument('--panel', action='store_true', help='pictures of the window with each layer selected, no playback')
    parser.add_argument('--demo', action='store_true', help='the demo scene: preview beside export, playback timing, four views')
    parser.add_argument('--software', action='store_true',
                        help='with --demo: the app draws 3D with the software renderer (slow frames: playback steps its size down)')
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
    if args.demo:
        return demo(args, base, data, profile, out, tools, ffmpeg, scratch)
    base.CASES = [(name, kind, base.SLIDE if keys else {}, 1, 0) for name, kind, keys, _space in CASES]
    path = base.fixture(data, ffmpeg)
    from twobyteasr.projects.studio_project import load_project, save_project
    layers = json.loads((data / 'layers.json').read_text('utf-8'))
    project = load_project(path)
    clips = {clip.id: clip for track in project.video_tracks for clip in track.clips}
    for name, _kind, _keys, space in CASES:
        for identity in layers[name]:
            if not args.flat:
                clips[identity].effects = dict(clips[identity].effects, layer3d=space)
    project.validate()
    path = save_project(project, path)
    cases = [dict(name=name, start_ms=index * base.CASE_MS + 300, case_ms=index * base.CASE_MS, clip_ms=base.CLIP_MS,
                  seconds=min(args.seconds, base.CLIP_MS / 1000 - 1.5), keys=keys, clips=layers[name], count=count)
             for index, (name, _kind, keys, count, _lead) in enumerate(base.CASES)]
    (data / 'cases.json').write_text(json.dumps(dict(project=str(path), cases=cases, mark=base.MARK,
        window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
    if args.panel:
        shots = [dict(name=name, clip=layers[name][0], ms=index * base.CASE_MS + 2000, panel='video')
                 for index, (name, _kind, _keys, _space) in enumerate(CASES)]
        first = shots[0]
        # The same moment with two and four views, then through a new 24 mm camera that has moved in and turned.
        # The 3D handle: pull the Z arrow 90 px, turn the flat ring 60 px, then a camera's own handle.
        shots += [dict(first, name='handle'), dict(first, name='handle-z', pull=('move', 'z', 90.), hold=True),
                  dict(first, name='handle-ry', pull=('turn', 'y', 60.))]
        # The 变换 card: type a depth and a Y turn, then switch 3D off.
        last = shots[len(CASES)-1]
        shots += [dict(last, name='rows-typed', rows=dict(numbers=dict(depth=300., turn_y=-35.))),
                  dict(last, name='rows-flat', rows=dict(switch=True))]
        shots += [dict(first, name='views-2', views=2), dict(first, name='views-4', views=4),
                  dict(first, name='views-4-camera', views=4,
                       camera=dict(lens=dict(focal_length=24.), stance=dict(position_z=-.7, rotation_y=-18.)))]
        (data / 'cases.json').write_text(json.dumps(dict(project=str(path), cases=shots,
            window=[int(v) for v in args.window.split('x')]), ensure_ascii=False, indent=1), 'utf-8')
        code = base.launch('layer3d-panel', data, profile, path, out, tools, ffmpeg, scratch, args.timeout)
        found = out / 'result.json'
        result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], shots=[])
        print(json.dumps(dict(exit=code, passed=result['passed'], shots=result.get('shots'),
                              errors=[e[-1500:] for e in result['errors']]), ensure_ascii=False, indent=1))
        return 0 if result['passed'] and code == 0 else 1
    code = base.launch('overlay-playback', data, profile, path, out, tools, ffmpeg, scratch, args.timeout)
    found = out / 'result.json'
    result = json.loads(found.read_text('utf-8')) if found.exists() else dict(passed=False, errors=['no result'], cases=[])
    problems = []
    for row in result['cases']:
        name = row['name']
        problems += [f'{name}: {text}' for text in row.get('problems', ())]
        measured = {}
        for picture in sorted(out.glob(f'{name}-*.png')):
            measured[picture.stem] = edges(picture)
        print(name, json.dumps(measured))
        playing = [value for key, value in sorted(measured.items()) if key.rsplit('-', 1)[1].isdigit()]
        if not playing or any(value is None for value in measured.values()):
            problems.append(f'{name}: the layer is missing in a picture')
            continue
        if args.flat:
            continue
        if name == 'turning':
            widths = [value[2] for value in playing]
            if not all(later < earlier for earlier, later in zip(widths, widths[1:])) or widths[-1] > widths[0] * .8:
                problems.append(f'{name}: the layer does not get narrower while it turns: {widths}')
        else:
            for stem, (left, right, _width) in measured.items():
                if abs(left - right) < max(left, right) * .05:
                    problems.append(f'{name}: {stem} has equal edges ({left}, {right}): drawn flat')
    print(json.dumps(dict(exit=code, scenario_passed=result['passed'], problems=problems,
                          errors=[e[-1500:] for e in result['errors']]), ensure_ascii=False, indent=1))
    return 0 if not problems and code == 0 and result['cases'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
