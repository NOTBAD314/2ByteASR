"""What one second of playback costs with masks and pictures above the film (real window, counters).

Opens the Studio page of a source tree on a private desktop with an isolated data folder, applies one
change after another with the same undo commands the window uses, plays a short piece after each and
writes counters that do not depend on how busy the computer is (pictures composed, bytes sent to the
player, masks drawn, decoder starts, plan builds, commands to mpv) next to the times that do.

    python -X utf8 scripts/measure_layer_playback_headed.py --film <1080p60 film on C:> --output <new folder>
           [--tree <another source tree>] [--seconds 1.6] [--cases none,cutout]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve()
CASES = ('none', 'selected', 'blur', 'hidden', 'undone', 'cutout', 'picture', 'several', 'tracked')


def blob(width, height, dx=0., dy=0.):
    """A soft figure (head and body), as SAM gives one: grey edge, no straight sides."""
    import numpy as np
    rows, columns = np.ogrid[:height, :width]
    x, y = columns/width-dx, rows/height-dy
    head = 1-((x-.50)/.07)**2-((y-.28)/.13)**2
    body = 1-((x-.50)/.13)**2-((y-.68)/.30)**2
    wave = .06*np.sin(columns/23.)*np.cos(rows/31.)
    return (np.clip(np.maximum(head, body)*6+wave+.5, 0, 1)*255).astype('uint8')


def child():
    tree = Path(os.environ['LAYER_COST_TREE'])
    sys.path.insert(0, str(tree))
    from twobyteasr.test_isolation import install
    install()
    import gc
    import psutil
    import numpy as np
    from dataclasses import replace
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtWidgets import QApplication
    out = Path(os.environ['LAYER_COST_OUT'])
    seconds, wanted = float(os.environ['LAYER_COST_SECONDS']), os.environ['LAYER_COST_CASES'].split(',')
    result = dict(tree=str(tree), cases=[], errors=[])
    app = QApplication([])

    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.playback import frame_replay
    from twobyteasr.playback.playback_plan import playback_plan
    from twobyteasr.studio import object_mask_ui as ui
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.media import smart_object_mask as sam
    from twobyteasr.timeline import object_masks as om, studio_media_pool as pool, freeze_frame
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection

    counts = dict.fromkeys(('masked_pictures', 'alpha_built', 'sam_runs', 'hashed_mb', 'json_mb', 'freeze_decodes'), 0)

    def counting(owner, name, key, amount=lambda *a, **k: 1):
        original = getattr(owner, name)

        def counted(*args, **kwargs):
            counts[key] += amount(*args, **kwargs)
            return original(*args, **kwargs)
        setattr(owner, name, counted)
    counting(ui, '_picture', 'masked_pictures')
    counting(om, '_region', 'alpha_built')
    counting(sam.Segmenter, 'segment', 'sam_runs')
    if hasattr(frame_replay, 'sha256'):
        counting(frame_replay, 'sha256', 'hashed_mb', lambda data=b'', *_: len(data)/1e6)

    film = Path(os.environ['LAYER_COST_FILM'])
    folder = Path(os.environ['LOCALAPPDATA'])/'case'
    folder.mkdir(parents=True, exist_ok=True)
    project = SubtitleProject(StudioMedia(str(film), film.name, 20_000, 'layer-cost', width=1920, height=1080),
                              cues=[StudioCue('cue', 0, 1500, '叠加层播放')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=1920, height=1080, fps=60)
    path = save_project(project, folder/'layer-cost.2byteproj')

    page = SubtitleStudioPage()
    page._generate_waveform = lambda *a, **k: None
    gaps, last = [], [None]
    beat = QTimer()
    beat.setTimerType(Qt.TimerType.PreciseTimer)

    def tick():
        now = time.perf_counter()
        if last[0] is not None:
            gaps.append((now-last[0])*1000)
        last[0] = now
    beat.timeout.connect(tick)
    beat.start(4)
    syncs = []
    original_sync = page._sync_video_compositor

    def timed_sync(*args, **kwargs):
        began = time.perf_counter()
        try:
            return original_sync(*args, **kwargs)
        finally:
            syncs.append((time.perf_counter()-began)*1000)
    page._sync_video_compositor = timed_sync

    def settle(ms, until=None):
        end = time.monotonic()+ms/1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.001)
        return until is None

    commands = {}

    def watch_commands():
        controller = page.video.controller
        if controller is None or getattr(controller, '_layer_cost', False):
            return
        controller._layer_cost = True
        send = controller._send

        def counted(command, *args, **kwargs):
            try:
                name = command[0] if command[0] not in ('set_property', 'set') else f'{command[0]} {command[1]}'
                commands[name] = commands.get(name, 0)+1
            except Exception:       # noqa: BLE001 - only a count
                pass
            return send(command, *args, **kwargs)
        controller._send = counted

    me = psutil.Process()

    def processes():
        cpu, memory, found = 0., 0, 0
        for process in [me, *me.children(recursive=True)]:
            try:
                times = process.cpu_times()
                cpu += times.user+times.system
                memory += process.memory_info().rss
                found += 1
            except psutil.Error:
                pass
        return cpu, memory/1e6, found

    def decoders():
        total = dict(starts=0, opens=0, decoded=0, converted=0)
        for source in page.video_compositor._players.values():
            pipe = getattr(source, '_pipe', None)
            if pipe is not None:
                stats = pipe.snapshot()
                for key in total:
                    total[key] += stats.get(key) or 0
        return total

    def snapshot():
        scene = page.video_compositor
        worker = scene._async_compositor
        runtime = vars(page.project).get('_studio_state_runtime')
        return dict(counts, plan_builds=getattr(runtime, 'playback_plan_builds', 0), gui_syncs=len(syncs),
                    composed=getattr(worker, 'rendered_count', 0) if worker else 0,
                    still_reused=getattr(worker, 'still_count', 0) if worker else 0,
                    replay_mb=round(worker.replay.bytes/1e6, 1) if worker else 0,
                    **{'decoder_'+key: value for key, value in decoders().items()},
                    **{'mpv '+key: value for key, value in commands.items()})

    def spread(values):
        values = sorted(values)
        return None if not values else dict(p50=round(values[len(values)//2], 1), p95=round(values[int(len(values)*.95)], 1),
                                            max=round(values[-1], 1), n=len(values))

    def play(name, start=2.0):
        page._seek(start)
        settle(5000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(350)
        watch_commands()
        began = time.perf_counter()
        page._toggle_playback()
        clock = page.video._playback_clock
        going = settle(5000, until=lambda: not page.video._paused and clock.presentation_position_ms() > start*1000+250)
        first = (time.perf_counter()-began)*1000
        before, (cpu, _, _) = snapshot(), processes()
        drops = page.video.controller.get_property('frame-drop-count') or 0
        syncs.clear()
        gaps.clear()
        before['gui_syncs'] = 0
        at, media = time.perf_counter(), clock.presentation_position_ms()
        settle(seconds*1000)
        wall = time.perf_counter()-at
        moved = clock.presentation_position_ms()-media
        after, (cpu_after, memory, found) = snapshot(), processes()
        drops = (page.video.controller.get_property('frame-drop-count') or 0)-drops
        uploads = [row for row in list(page.video._video_upload_samples.copy())
                   if (row.get('applied_at') or 0) >= at and row.get('accepted')]
        shown = page.video_compositor
        row = dict(name=name, started=going, start_ms=round(first), wall_s=round(wall, 2), clock_speed=round(moved/1000/wall, 3),
                   mpv_drops=drops, played_fps=round(max(0., 60-drops/wall), 1),
                   gui_gap=spread(gaps), gui_sync=spread(syncs), cpu_cores=round((cpu_after-cpu)/wall, 2),
                   memory_mb=round(memory), processes=found, composes_base=shown._composes_base, layers=len(shown._layers),
                   uploads_per_s=round(len(uploads)/wall, 1),
                   upload_mb_per_s=round(sum((r.get('raster') or {}).get('bytes', 0) for r in uploads)/1e6/wall),
                   compose=spread([r.get('composition_ms') or 0 for r in uploads]),
                   per_s={key: round((after[key]-before.get(key, 0))/wall, 1) for key in after
                          if after[key] != before.get(key, 0) and key != 'replay_mb'}, replay_mb=after['replay_mb'])
        page.video.controller.screenshot_to_file(str(out/f'{name}.png'), mode='window', fast=True)
        page._toggle_playback()
        settle(250)
        result['cases'].append(row)
        (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def edit(name, action):
        """How long the window is busy with a change, and how long until its picture is there."""
        scene = page.video_compositor
        published = len(scene._composition_render_ms)
        built = getattr(vars(page.project).get('_studio_state_runtime'), 'playback_plan_builds', 0)
        began = time.perf_counter()
        value = action()
        busy = (time.perf_counter()-began)*1000
        app.processEvents()
        turn = (time.perf_counter()-began)*1000
        settle(400)
        built = getattr(vars(page.project).get('_studio_state_runtime'), 'playback_plan_builds', 0)-built
        result.setdefault('edits', []).append(dict(name=name, busy_ms=round(busy, 1), with_next_turn_ms=round(turn, 1), plan_builds=built,
                                                   renders=len(scene._composition_render_ms)-published))
        return value

    def run():
        page.resize(1600, 960)
        page.show()
        loaded = []
        page.open_project(path, on_ready=lambda: loaded.append(True))
        if not settle(25_000, until=lambda: loaded and page.video.controller is not None and page.video.controller.running
                      and getattr(getattr(page, '_readiness', None), 'ready', True)):
            raise RuntimeError('the project did not open')
        page.volume_slider.setValue(0)
        settle(1200)
        result['canvas'] = [page.video.width(), page.video.height(), page.video.devicePixelRatioF()]
        project = page.project
        track = project.video_tracks[0]
        clip = track.clips[0]
        push = page.undo_stack.push
        figure = om.Shape.bitmap(blob(1920, 1080))
        mask = replace(om.ObjectMask.new(0, figure, 20_000), use='none', feather=2.)
        command = lambda after, label: om.mask_command(project, track.id, clip.id, mask.id, after, label)  # noqa: E731
        if 'none' in wanted:
            play('none')
        edit('mask created', lambda: push(command(mask, '画蒙版')))
        if 'selected' in wanted:
            play('selected')
        # A run of a few cases leaves out the edits that only the others need (they are undone before the next case).
        masks = bool({'blur', 'hidden', 'undone'} & set(wanted))
        if masks:
            edit('blur applied', lambda: push(command(replace(mask, use='blur'), '局部模糊')))
        if 'blur' in wanted:
            play('blur')
        scene = page.video_compositor
        if 'hidden' in wanted:
            edit('mask hidden', lambda: (scene.hidden_masks.add(mask.id), page._sync_video_compositor(int(page.timeline.playhead_ms))))
            play('hidden')
            scene.hidden_masks.clear()
        if masks:
            edit('undo', page.undo_stack.undo)
            edit('redo', page.undo_stack.redo)
            edit('undo', page.undo_stack.undo)
        if 'undone' in wanted:
            play('undone')
        # 「静态抠图」: the picture of one frame and its mask, on a track of its own.
        asset = next(a for a in project.media_pool if a.asset_id == clip.asset_id)
        began = time.perf_counter()
        picture, held = freeze_frame.selection_picture(asset, clip.effects, 2000, mask, 2000)[:2]
        result['cutout_file_ms'] = round((time.perf_counter()-began)*1000)
        made, track_id, clip_id = om.extract_command(project, track.id, clip.id, mask.id, still=(picture, held), position_ms=1500)
        edit('cutout on a new track', lambda: push(made))
        edit('cutout lengthened', lambda: (pool.trim_video_clip_edges(project, track_id, clip_id, timeline_out_ms=12_000),
                                           page._refresh_edit_playback_state()))
        if 'cutout' in wanted:
            play('cutout')
        from PIL import Image
        logo = folder/'logo.png'
        Image.fromarray(np.dstack((np.full((600, 600, 3), (250, 90, 150), np.uint8), blob(600, 600)))).save(logo)
        still = pool.add_media_asset(project, logo, fingerprint='logo', duration_ms=5000,
                                     video_metadata=dict(has_video=True, width=600, height=600, fps=30.),
                                     audio_metadata=dict(has_audio=False), materialize_audio=False)
        insert = SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 1500, 'new')
        edit('second picture', lambda: push(insert))
        for t in project.video_tracks:
            for c in t.clips:
                if c.asset_id == still.asset_id:
                    pool.update_video_clip_transform(project, t.id, c.id, dict(scale_x=.3, scale_y=.3, position_x=.8, position_y=.25))
        page._refresh_edit_playback_state()
        settle(200)
        if 'picture' in wanted:
            play('picture')
        shape = om.Shape.bitmap(blob(1920, 1080, .25))
        fresh = replace(om.ObjectMask.new(0, shape, 20_000), use='mosaic', feather=2.)
        edit('mask on the film', lambda: push(om.mask_command(project, track.id, clip.id, fresh.id, fresh, '打码')))
        if 'several' in wanted:
            play('several')
        if 'tracked' in wanted:
            keys = tuple(om.Key(ms, om.Shape.bitmap(blob(1920, 1080, .25+.05*np.sin(ms/700), .02*np.cos(ms/500))), manual=ms == 0)
                         for ms in range(0, 10_000, 100))
            moving = replace(fresh, keys=keys)
            edit('tracked mask', lambda: push(om.mask_command(project, track.id, clip.id, fresh.id, moving, '追踪')))
            play('tracked')
        for _ in range(3 if masks else 0):
            edit('undo', page.undo_stack.undo)
        result['objects'] = len(gc.get_objects())

    def main():
        try:
            run()
        except Exception:       # noqa: BLE001 - written down
            import traceback
            result['errors'].append(traceback.format_exc())
        (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        app.quit()
    QTimer.singleShot(0, main)
    app.exec()
    for process in me.children(recursive=True):
        try:
            process.kill()
        except psutil.Error:
            pass
    import ctypes           # as the app itself ends: no interpreter teardown under live Qt objects
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--film', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tree', type=Path, default=HERE.parents[1])
    parser.add_argument('--seconds', type=float, default=1.2)
    parser.add_argument('--cases', default=','.join(CASES))
    parser.add_argument('--timeout', type=float, default=60)
    args = parser.parse_args()
    tree, out = args.tree.resolve(), args.output.resolve()
    if out.exists():
        raise ValueError('a fresh output folder is required')
    out.mkdir(parents=True)
    run = out/'tmp'/'data'
    local, roaming, profile = run/'local', run/'roaming', run/'profile'
    for folder in (local, roaming, profile/'tmp'):
        folder.mkdir(parents=True)
    tools = tree/'tools'
    env = {key: value for key, value in os.environ.items() if not key.startswith('TWOBYTEASR_')}
    env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
               TWOBYTEASR_TEST_ROOT=str(profile), PYTHONUTF8='1', PYTHONFAULTHANDLER='1', PYTHONDONTWRITEBYTECODE='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TWOBYTEASR_HANG_DUMP='0', QT_QPA_PLATFORM='windows',
               PATH=os.pathsep.join([str(tools/'mpv'), str(tools/'ffmpeg/bin'), os.environ['PATH']]),
               LAYER_COST_TREE=str(tree), LAYER_COST_OUT=str(out), LAYER_COST_FILM=str(args.film.resolve()),
               LAYER_COST_SECONDS=str(args.seconds), LAYER_COST_CASES=args.cases)
    sys.path.insert(0, str(HERE.parent))
    from isolated_windows_desktop import run_on_desktop
    code = None
    try:
        code = run_on_desktop([sys.executable, '-B', str(HERE), '--child'], cwd=tree, env=env, output=out/'process', timeout=args.timeout)
    except TimeoutError as error:
        print(error)
    shutil.rmtree(out/'tmp', ignore_errors=True)
    found = out/'result.json'
    result = json.loads(found.read_text('utf-8')) if found.is_file() else dict(errors=['no result'], cases=[])
    for row in result['cases']:
        print(json.dumps(row, ensure_ascii=False))
    for row in result.get('edits', ()):
        print(json.dumps(row, ensure_ascii=False))
    print('exit', code, 'canvas', result.get('canvas'), 'cutout file ms', result.get('cutout_file_ms'))
    for error in result['errors']:
        print(error[-2500:])
    return 1 if result['errors'] or code else 0


if __name__ == '__main__':
    if '--child' in sys.argv:
        child()
    else:
        raise SystemExit(main())
