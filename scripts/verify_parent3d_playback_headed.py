"""Real-window check: 3D pictures with keys and parents move while the film plays, V1 shown or hidden (2026-12-10).

Reported 12-10: with several 3D layers that have parents, playback stopped showing their movement and
turning; pausing put them where they belong. Hiding V1 (its eye switched off) looked related.

Builds a project on the local disk: a flat grey main film (FLV with sound) and solid-coloured
pictures above it, all 3D, with position / scale / orientation keys and parents (a picture, a
grandchild, a control layer). Two cases on one timeline: ``few`` (a parent and one child) and
``many`` (six pictures and a control layer). A standalone Studio page from this source tree runs
on a private desktop (the user's desktop and mouse are not touched) with isolated data, once with
V1 shown and once with V1 hidden. Per case: the paused picture, about three seconds of playback
with mpv saving its window every 0.4 s, then paused again. Written down:

* where each coloured layer is in every saved picture (``boxes``), and whether it moved between them;
* what the playback compositor drew: per published frame the screen outline of every 3D layer
  (``space_composer.Frame.outlines``), how many frames it published, composed and threw away;
* the GUI thread's cost of one playback tick (``_apply_project_playhead``).

    python -X utf8 scripts/verify_parent3d_playback_headed.py --output <new folder under Z:/2ByteASR/tmp>
    ... --variants visible      only V1 shown (default: visible,hidden,hidden-open; ``hidden`` switches
                                V1's eye off after opening, ``hidden-open`` opens a project saved that way)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE_MS = 10_000
CLIP_MS = 8_000
SIZE = (1280, 720)
GREY = '#30343a'
COLOURS = dict(P='#ff00ff', C='#00ffff', G='#ffff00', D='#00ff00', E='#ff8000', S='#0040ff')


def turn_y(degrees):
    half = math.radians(degrees) / 2
    return [0., math.sin(half), 0., math.cos(half)]


def keys(**curves):
    return {name: [[0, start, 'linear'], [CLIP_MS, end, 'linear']] for name, (start, end) in curves.items()}


# name, colour key, parent (name or None), transform, video keys, 3D values
FEW = [
    ('P', 'P', None, dict(position_x=.3, position_y=.5, scale_x=.22, scale_y=.22),
     keys(position_x=(.3, .55)), dict(enabled=True, keys=dict(orientation=[[0, turn_y(0.)], [4000, turn_y(60.)], [CLIP_MS, turn_y(120.)]]))),
    ('C', 'C', 'P', dict(position_x=.3, position_y=.22, scale_x=.12, scale_y=.12),
     {}, dict(enabled=True, keys=dict(rotation_x=[[0, 0.], [CLIP_MS, 70.]]))),
]
MANY = FEW + [
    ('G', 'G', 'C', dict(position_x=.3, position_y=.8, scale_x=.1, scale_y=.1),
     keys(scale_x=(.1, .16), scale_y=(.1, .16)), dict(enabled=True, rotation_y=20.)),
    ('N', None, None, dict(position_x=.75, position_y=.5),
     keys(position_y=(.42, .58)), dict(enabled=True, keys=dict(rotation_y=[[0, -40.], [CLIP_MS, 40.]]))),
    ('D', 'D', 'N', dict(position_x=.66, position_y=.28, scale_x=.12, scale_y=.12), {}, dict(enabled=True)),
    ('E', 'E', 'N', dict(position_x=.86, position_y=.72, scale_x=.12, scale_y=.12),
     keys(scale_x=(.12, .2), scale_y=(.12, .2)), dict(enabled=True, position_z=.2)),
    ('S', 'S', None, dict(position_x=.55, position_y=.86, scale_x=.1, scale_y=.1),
     keys(position_x=(.5, .6)), dict(enabled=True, keys=dict(rotation_y=[[0, 0.], [CLIP_MS, 150.]]))),
]
CASES = (('few', FEW), ('many', MANY))


def ffmpeg_run(ffmpeg, *arguments):
    subprocess.run([str(ffmpeg), '-v', 'error', '-y', *arguments], check=True, timeout=300,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def media(ffmpeg, folder):
    """The main film (FLV, like a live recording) and one picture per colour, on the local disk."""
    folder.mkdir(parents=True, exist_ok=True)
    seconds = (CASE_MS * len(CASES) + 2000) // 1000
    film = folder / f'grey-{seconds}s.flv'
    if not film.is_file():
        partial = folder / 'partial.flv'
        ffmpeg_run(ffmpeg, '-f', 'lavfi', '-i', f'color=c={GREY.replace("#", "0x")}:s={SIZE[0]}x{SIZE[1]}:r=30:d={seconds}',
                   '-f', 'lavfi', '-i', f'sine=f=440:r=44100:d={seconds}', '-c:v', 'libx264', '-preset', 'veryfast',
                   '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', '-f', 'flv', str(partial))
        partial.replace(film)
    from PIL import Image
    pictures = {}
    for key, colour in COLOURS.items():
        pictures[key] = folder / f'mark-{key}.png'
        if not pictures[key].is_file():
            Image.new('RGBA', (400, 400), colour).save(pictures[key])
    return film, pictures, seconds * 1000


def build(folder, film, pictures, total_ms, hidden):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline import layer3d, parenting, studio_media_pool as pool
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    project = SubtitleProject(StudioMedia(str(film), duration_ms=total_ms, width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 600, '3D 父级播放')])
    project.validate()
    project.video_tracks[0].locked = False
    assets = {key: pool.add_media_asset(project, path, fingerprint=f'mark-{key}', duration_ms=5000,
                                        video_metadata=dict(has_video=True, width=400, height=400, fps=30.),
                                        audio_metadata=dict(has_audio=False), materialize_audio=False)
              for key, path in pictures.items()}
    stack, made = QUndoStack(), {}
    for index, (case, layers) in enumerate(CASES):
        at = index * CASE_MS
        ids = made[case] = {}
        for number, (name, colour, _parent, transform, video_keys, space) in enumerate(layers):
            before = {clip.id for track in project.video_tracks for clip in track.clips}
            if colour is None:          # a control layer (null) the children hang on
                spec = GeneratorSpec('adjustment', width=SIZE[0], height=SIZE[1], duration_ms=CLIP_MS)
                track_id = f'V{number + 2}'
                stack.push(CreateGeneratorCommand(project, spec, at, track_id if any(
                    t.id == track_id for t in project.video_tracks) else '', directory=folder / 'generated'))
            else:
                track_id = f'V{number + 2}'
                target = track_id if any(t.id == track_id for t in project.video_tracks) else 'new'
                SourceInsertCommand(project, SourceSelection(assets[colour].asset_id, 0, 5000, 'video'), at, target).redo()
            track, clip = next((t, c) for t in project.video_tracks for c in t.clips if c.id not in before)
            if clip.timeline_out_ms - clip.timeline_in_ms < CLIP_MS:
                pool.trim_video_clip_edges(project, track.id, clip.id, timeline_out_ms=at + CLIP_MS)
            pool.update_video_clip_transform(project, track.id, clip.id, transform)
            effects = {layer3d.KEY: layer3d.cleaned(space)}
            if video_keys:
                effects['video_keyframes'] = video_keys
            if colour is None:
                effects.update(fxLayer='adjustment', affectBelow=False)
            pool.set_clip_effect_keys(project, track.id, clip.id, effects)
            ids[name] = clip.id
        for name, _colour, parent, *_rest in layers:
            if parent:
                parenting.bind(project, ids[name], ids[parent], at)
    project.video_tracks[0].enabled = not hidden
    project.validate()
    path = folder / 'parent3d.2byteproj'
    return save_project(project, path), made


def boxes(path):
    """colour key -> dict(x, y, w, h, area) of that colour's pixels in a saved picture (None: not there)."""
    import numpy as np
    from PIL import Image
    with Image.open(path) as image:
        pixels = np.asarray(image.convert('RGB')).astype(int)
    found = {}
    for key, colour in COLOURS.items():
        wanted = np.array([int(colour[i:i + 2], 16) for i in (1, 3, 5)])
        near = np.abs(pixels - wanted).max(axis=2) < 50
        count = int(near.sum())
        if count < 60:
            found[key] = None
            continue
        ys, xs = near.nonzero()
        found[key] = dict(x=round(float(xs.mean()), 1), y=round(float(ys.mean()), 1),
                          w=int(xs.max() - xs.min() + 1), h=int(ys.max() - ys.min() + 1), area=count)
    return found


def child(args):
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(args.work)
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.playback import space_composer
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    app = QApplication.instance() or QApplication([])
    work = args.work
    film, pictures, total = media(Path(args.ffmpeg), work / 'media')
    result = dict(variant=args.variant, cases=[], errors=[], pid=os.getpid(), passed=False)
    hidden = args.variant == 'hidden'
    # ``hidden-open``: saved with V1 hidden, so mpv never holds a file (it cannot save its window then;
    # what it accepted is read from the canvas's upload receipts instead).
    path, made = build(work / 'project', film, pictures, total, args.variant == 'hidden-open')
    result['clips'] = made

    # ---- what the playback compositor drew (the harness only listens; nothing is changed)
    drawn, published, configured, died = [], [], [], []
    original_finish = space_composer.Frame.finish

    def finish(self, target):
        report = original_finish(self, target)
        if self._composer.name in ('playback', 'preview'):
            outlines = {key: [round(v, 1) for v in (poly.boundingRect().center().x(), poly.boundingRect().center().y(),
                                                     poly.boundingRect().width(), poly.boundingRect().height())]
                        for key, poly in self.outlines.items()}
            drawn.append((self._composer.name, time.perf_counter(), outlines, bool(report.get('engine'))))
        return report
    space_composer.Frame.finish = finish
    original_submit = VideoCompositionWorker._submit

    def submit(self, image, rect, context):
        accepted = original_submit(self, image, rect, context)
        published.append((time.perf_counter(), context.get('project_ms'), round(context.get('composition_ms') or 0, 2), accepted))
        return accepted
    VideoCompositionWorker._submit = submit
    original_configure = VideoCompositionWorker.configure

    def configure(self, state):
        original_configure(self, state)
        if state is not None:
            configured.append((time.perf_counter(), state.get('project_ms'), self.dirty, self.version,
                               [bool(layer.get('one_frame')) for layer in state['layers']], bool(state['base'])))
    VideoCompositionWorker.configure = configure
    original_run = VideoCompositionWorker._run

    def run(self):
        try:
            original_run(self)
        except BaseException:   # noqa: BLE001 - recorded: a dead compositor thread is a finding
            died.append(traceback.format_exc())
            raise
    VideoCompositionWorker._run = run
    if args.old_guard:      # the counterfactual: the canvas's mailbox as it was before 2026-12-10
        from twobyteasr.studio.canvas_overlays import CanvasOverlaysMixin
        current = CanvasOverlaysMixin.queue_video_raster

        def attached_only(self, image, display_rect, context):
            return False if not self._media_attached else current(self, image, display_rect, context)
        CanvasOverlaysMixin.queue_video_raster = attached_only

    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    page.resize(1600, 1000)
    page.show()
    ticks = []
    original_tick = page._apply_project_playhead

    def tick(milliseconds, **options):
        began = time.perf_counter()
        try:
            return original_tick(milliseconds, **options)
        finally:
            ticks.append((began, (time.perf_counter() - began) * 1000, int(milliseconds)))
    page._apply_project_playhead = tick

    def wait(predicate, seconds=20.):
        end = time.monotonic() + seconds
        while not predicate():
            if time.monotonic() > end:
                return False
            QTest.qWait(25)
        return True

    def clock():
        return float(page.video._playback_clock.presentation_position_ms())

    def shot(name):
        target = work / 'shots' / f'{args.variant}-{name}.png'
        target.parent.mkdir(exist_ok=True)
        try:
            page.video.controller.screenshot_to_file(str(target), mode='window', fast=True)
        except Exception as error:  # noqa: BLE001 - mpv saves nothing while it holds no file
            result.setdefault('shot_errors', []).append(f'{name}: {error}')
            return None
        return target.name

    try:
        page.open_project(str(path))
        if not wait(lambda: page.project is not None and page._readiness.ready and page.video.controller is not None, 120):
            raise RuntimeError('the project did not open')
        page.volume_slider.setValue(0)
        page.workspace_splitter.setSizes([620, 380])     # a monitor of a usable size above the eight tracks
        QTest.qWait(3000)
        if hidden:              # the eye of V1, as the user switches it off
            page._video_track_action(page.project.video_tracks[0].id, 'enabled')
            QTest.qWait(1500)
            result['v1_enabled'] = page.project.video_tracks[0].enabled
        (work / 'shots').mkdir(exist_ok=True)
        page.grab().save(str(work / 'shots' / f'{args.variant}-window.png'))
        for index, (case, _layers) in enumerate(CASES):
            row = dict(name=case, pictures=[])
            start = index * CASE_MS + 600
            page.video.set_paused(True)
            page._seek(start / 1000)
            wait(lambda: not page.video._playback_clock.exact_seek_pending, 10)
            QTest.qWait(1500)
            row['paused_file'] = shot(f'{case}-paused')
            row['paused_ms'] = clock()
            del drawn[:], published[:], configured[:], ticks[:]
            page.video._video_upload_samples.clear()
            scene = page.video_compositor
            page._toggle_playback()
            row['started'] = wait(lambda: not page.video._paused and clock() > start + 150, 8)
            began = time.perf_counter()
            for number in range(8):
                QTest.qWait(400)
                before = clock()
                name = shot(f'{case}-{number}')
                row['pictures'].append(dict(file=name, before_ms=round(before), after_ms=round(clock())))
            row['async_video_active'] = bool(getattr(scene, '_async_video_active', False))
            row['composes_base'] = bool(getattr(scene, '_composes_base', False))
            row['scene_layers'] = [(str(layer.get('track_id')), bool(layer.get('one_frame'))) for layer in scene._layers]
            ended = time.perf_counter()
            if not page.video._paused:
                page._toggle_playback()
            QTest.qWait(1200)
            row['after_file'] = shot(f'{case}-after')
            row['after_ms'] = clock()
            worker = getattr(scene, '_async_compositor', None)
            row['worker'] = None if worker is None else dict(
                alive=worker.thread.is_alive(), submitted=worker.submitted_count, rendered=worker.rendered_count,
                invalidated=worker.invalidated_count, pace=worker.pace.scale)
            playing = [(t, outlines, engine) for name, t, outlines, engine in drawn if name == 'playback' and began <= t <= ended]
            row['playback_frames'] = len(playing)
            row['playback_engine'] = sum(1 for *_x, engine in playing if engine)
            row['outline_tracks'] = {}
            for _t, outlines, _engine in playing:
                for key, value in outlines.items():
                    row['outline_tracks'].setdefault(key, []).append(value)
            row['outline_distinct'] = {key: len({tuple(v) for v in values}) for key, values in row['outline_tracks'].items()}
            row['outline_tracks'] = {key: values[::max(1, len(values) // 12)] for key, values in row['outline_tracks'].items()}
            window = [p for p in published if began <= p[0] <= ended]
            row['published'] = len(window)
            row['published_accepted'] = sum(1 for p in window if p[3])
            row['published_per_s'] = round(len(window) / max(.001, ended - began), 1)
            uploads = [r for r in list(page.video._video_upload_samples.copy())
                       if began <= (r.get('applied_at') or 0) <= ended and r.get('accepted')]
            row['uploads_applied'] = len(uploads)
            row['uploads_project_ms'] = [r.get('project_ms') for r in uploads][::max(1, len(uploads) // 12)]
            row['published_project_ms'] = [p[1] for p in window][::max(1, len(window) // 12)]
            row['compose_ms'] = sorted(p[2] for p in window)[len(window) // 2] if window else None
            row['configured'] = len([c for c in configured if began <= c[0] <= ended])
            row['configured_dirty'] = len([c for c in configured if began <= c[0] <= ended and c[2]])
            row['configured_sample'] = [c[1:] for c in configured if began <= c[0] <= ended][:3]
            spent = sorted(ms for t, ms, _ms in ticks if began <= t <= ended)
            row['gui_tick_ms'] = dict(n=len(spent), p50=round(spent[len(spent) // 2], 2) if spent else None,
                                      p95=round(spent[int(len(spent) * .95)], 2) if spent else None,
                                      max=round(spent[-1], 2) if spent else None)
            result['cases'].append(row)
        result['worker_died'] = died
        result['passed'] = True
    except Exception:  # noqa: BLE001
        result['errors'].append(traceback.format_exc())
    finally:
        page.undo_stack.setClean()
        try:
            page.close_page()
            page.close()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        QTest.qWait(300)
        (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
    del app
    return 0


def analyse(result, shots):
    """Add where each colour is in each saved picture, and the verdicts, to ``result``.

    A layer turned edge-on or carried off the canvas is missing from some pictures; one that is
    seen has to be somewhere else in nearly every next picture. Without pictures (mpv holds no
    file), the pictures mpv acknowledged and the outlines the compositor drew decide."""
    problems = []
    for row in result.get('cases', ()):
        where = f"{result['variant']}/{row['name']}"
        row['boxes'] = {}
        for item in [dict(file=row.get('paused_file')), *row['pictures'], dict(file=row.get('after_file'))]:
            if item.get('file') and (shots / item['file']).is_file():
                row['boxes'][item['file']] = boxes(shots / item['file'])
        if not row.get('started'):
            problems.append(f'{where}: playback did not start')
        if (row.get('uploads_applied') or 0) < 20:
            problems.append(f"{where}: mpv took {row.get('uploads_applied')} playback pictures")
        layers = dict(CASES)[row['name']]
        if sum(1 for colour in (c for _n, c, *_r in layers) if colour) > sum(
                1 for count in (row.get('outline_distinct') or {}).values() if count >= 10):
            problems.append(f"{where}: the compositor drew a layer standing still: {row.get('outline_distinct')}")
        saved = [row['boxes'].get(item['file']) for item in row['pictures'] if item.get('file')]
        if not saved:
            row['moved'] = None
            continue
        moved = {}
        for name, colour, *_rest in layers:
            if not colour:
                continue
            places = [(b.get(colour) or {}) for b in saved if b]
            places = [(p['x'], p['y'], p['w'], p['h']) for p in places if p]
            changes = sum(1 for a, b in zip(places, places[1:]) if max(abs(x - y) for x, y in zip(a, b)) > 1.5)
            moved[name] = dict(seen=len(places), of=len(saved), changes=changes)
            if len(places) * 2 < len(saved):
                problems.append(f'{where}/{name}: seen in {len(places)} of {len(saved)} pictures')
            elif changes < len(places) - 2:
                problems.append(f'{where}/{name}: moved in {changes} of {len(places) - 1} steps')
        row['moved'] = moved
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--variants', default='visible,hidden,hidden-open')
    parser.add_argument('--timeout', type=int, default=240)
    parser.add_argument('--old-guard', action='store_true',
                        help='refuse playback pictures without an attached file, as before the 12-10 fix (a counterfactual)')
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--variant', help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--ffmpeg', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        return child(args)
    out = args.output.resolve()
    if out.exists():
        raise ValueError('Use a fresh output folder')
    out.mkdir(parents=True)
    tools = next(p for p in (ROOT / 'tools', ROOT.parents[1] / 'tools') if (p / 'mpv').is_dir())
    ffmpeg = next(p for p in (tools / 'ffmpeg/bin/ffmpeg.exe', tools / 'ffmpeg/ffmpeg.exe') if p.is_file())
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    local = Path(os.environ.get('TWOBYTEASR_D1_WORK') or Path(tempfile.gettempdir()) / '2byteasr-parent3d')
    summary = dict(output=str(out), runs=[], problems=[])
    for variant in [v for v in args.variants.split(',') if v]:
        work = local / f'run-{variant}-{os.getpid()}'
        if work.exists():
            shutil.rmtree(work)
        (work / 'local').mkdir(parents=True)
        (work / 'roaming').mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith('TWOBYTEASR_')}
        env.update(LOCALAPPDATA=str(work / 'local'), APPDATA=str(work / 'roaming'),
                   **{'2BYTEASR_USER_DATA_ROOT': str(work / 'local')}, TWOBYTEASR_TEST_ROOT=str(work),
                   PATH=os.pathsep.join([str(tools / 'mpv'), str(ffmpeg.parent), os.environ.get('PATH', '')]),
                   PYTHONUTF8='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONFAULTHANDLER='1',
                   TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', QT_QPA_PLATFORM='windows',
                   NO_PROXY='127.0.0.1,localhost', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
        command = [sys.executable, '-B', str(Path(__file__).resolve()), '--child', '--output', str(out),
                   '--variant', variant, '--work', str(work), '--ffmpeg', str(ffmpeg)] + (['--old-guard'] if args.old_guard else [])
        code = run_on_desktop(command, cwd=ROOT, env=env, output=out / f'process-{variant}', timeout=args.timeout)
        found = work / 'result.json'
        result = json.loads(found.read_text('utf-8')) if found.is_file() else dict(variant=variant, errors=['no result'], cases=[])
        shots = work / 'shots'
        problems = analyse(result, shots) if shots.is_dir() else ['no pictures']
        for picture in sorted(shots.glob('*.png')) if shots.is_dir() else ():
            shutil.copy2(picture, out / picture.name)
        (out / f'result-{variant}.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
        summary['runs'].append(dict(variant=variant, exit=code, errors=[e[-1200:] for e in result.get('errors', ())],
                                    worker_died=[e[-1200:] for e in result.get('worker_died', ())],
                                    cases=[{k: row.get(k) for k in ('name', 'started', 'moved', 'playback_frames', 'playback_engine',
                                                                     'outline_distinct', 'published', 'published_accepted',
                                                                     'uploads_applied', 'uploads_project_ms',
                                                                     'published_per_s', 'compose_ms',
                                                                     'configured', 'configured_dirty', 'configured_sample',
                                                                     'async_video_active', 'composes_base', 'scene_layers',
                                                                     'worker', 'gui_tick_ms')} for row in result.get('cases', ())]))
        summary['problems'] += problems + [f'{variant}: {e.splitlines()[-1]}' for e in result.get('errors', ()) if e]
        shutil.rmtree(work, ignore_errors=True)
    stray = ROOT / 'Microsoft'
    if stray.is_dir():
        shutil.rmtree(stray, ignore_errors=True)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0 if not summary['problems'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
