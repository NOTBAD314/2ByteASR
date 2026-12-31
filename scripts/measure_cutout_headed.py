"""What a click on 「抠为静态图片」 costs, and one real dynamic track from the box to the export (real window).

    python -X utf8 scripts/measure_cutout_headed.py clicks --film <1080p film> --output <new folder> [--tools <tools>]
    python -X utf8 scripts/measure_cutout_headed.py track  --film <2-3 s film> --output <new folder> --model <sam2.1 .pt>
                                                    --runtime <python.exe of the installed runtime>
                                                    --box x0,y0,x1,y1 (0..1, around the object in the first picture)

The Studio page of this tree runs on a private desktop with an isolated data folder. ``clicks`` presses the panel's
own way in several times and keeps the first (imports, first drawing) apart from the later ones; a thread looks at
the GUI thread every millisecond, so ``result.json`` also says where the time went. ``track`` uses the installed
SAM 2.1 model: select, track, cancel, track to the end, cut out, play, split, move, delete, undo, save, open again,
export, and the exported picture against the one on the canvas.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]


class Watch:
    """Stacks of the GUI thread, once a millisecond while ``on``."""

    def __init__(self):
        self.main, self.on, self.rows = threading.get_ident(), False, []
        threading.Thread(target=self.look, daemon=True).start()

    def look(self):
        while True:
            time.sleep(.001)
            if not self.on:
                continue
            frame, stack = sys._current_frames().get(self.main), []
            while frame is not None:
                code = frame.f_code
                stack.append(f"{Path(code.co_filename).name}:{code.co_name}")
                frame = frame.f_back
            self.rows.append((time.perf_counter(), stack))

    def take(self, began, ended, top=45):
        """Milliseconds with each function anywhere on the stack; a sample stands for the time since the one before."""
        cost, last = Counter(), began
        for at, stack in self.rows:
            if began <= at <= ended:
                for name in set(stack):
                    cost[name] += (at-last)*1000
                last = at
        skip = ('measure_cutout_headed', '<frozen', 'runpy')
        return [[name, round(ms, 1)] for name, ms in cost.most_common(400) if not name.startswith(skip) and ms >= 2][:top]


def child():
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install
    install()
    from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    task = json.loads(os.environ['CUTOUT_TASK'])
    out = Path(task['output'])
    result = dict(task=task, steps=[], clicks=[], errors=[])
    app = QApplication([])
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline import freeze_frame, object_masks as om
    if task['mode'] == 'track':
        from twobyteasr.media import sam2_engine as engine
        engine.model_path = lambda: Path(task['model'])
        engine.worker_script = lambda: ROOT/'scripts'/'sam2_mask_worker.py'
        engine.runtime_python = lambda: task['runtime']
    began = time.perf_counter()

    def write():
        (out/'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def note(step, **values):
        result['steps'].append(dict(at=round(time.perf_counter()-began, 2), step=step, **values))
        write()

    def check(name, passed, detail=''):
        result.setdefault('checks', {})[name] = bool(passed)
        if not passed:
            result['errors'].append(f'{name}: {detail}')
        write()

    def settle(ms, until=None, what=''):
        end = time.monotonic()+ms/1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return
            time.sleep(.001)
        if until is not None:
            raise TimeoutError(what)

    page = SubtitleStudioPage()
    page._generate_waveform = lambda *a, **k: None

    def open_film(path, duration, size, fps, cues):
        project = SubtitleProject(StudioMedia(str(path), Path(path).name, duration, 'cutout', width=size[0], height=size[1]), cues=cues)
        project.validate()
        project.media_pool[0].video_metadata.update(has_video=True, width=size[0], height=size[1], fps=fps)
        saved = save_project(project, Path(os.environ['LOCALAPPDATA'])/'cutout.2byteproj')
        open_saved(saved)
        return saved

    def open_saved(saved):
        ready = []
        page.open_project(saved, on_ready=lambda: ready.append(1))
        settle(20_000, lambda: ready and page.video.controller is not None and page.video.controller.running
               and page.object_mask_button.isVisible(), 'the project did not open')
        settle(300)

    tool = page.video.object_masks

    def choose(track_id, clip_id, ms, mask_id=None):
        page.video.set_paused(True)
        page._seek(ms/1000)
        page.timeline.set_playhead(ms)
        page._video_clip_selected(track_id, clip_id)
        if not page.object_mask_button.isChecked():
            page.object_mask_button.setChecked(True)
        settle(8000, lambda: tool.frame is not None and tool.target and tool.target[1].id == clip_id
               and abs(tool.frame.ms-ms) < 60 and tool.canvas.isVisible(), f'no frame to select on at {ms}')
        if mask_id:
            tool.select(mask_id)

    parts, zero_at = {}, [time.perf_counter()]
    watch = Watch()

    def timed(owner, name, label=None):
        original = getattr(owner, name)

        def run(*args, **kwargs):
            at = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                parts.setdefault(label or name, []).append(((at-zero_at[0])*1000, (time.perf_counter()-at)*1000))
        setattr(owner, name, run)

    def follow_parts():
        for name in ('selection_picture', 'frame_pixels', 'freeze_asset'):
            timed(freeze_frame, name)
        for name in ('_extract_layer', 'refresh', 'reflect', 'select', 'paint_layers'):
            timed(tool, name)
        for name in ('_video_clip_selected', '_refresh_edit_playback_state', '_sync_video_compositor'):
            timed(page, name)
        for name in ('publish_new_still', '_render_composition'):
            timed(tool.scene, name)
        timed(page.undo_stack, 'push')

    def plans():
        return getattr(vars(page.project).get('_studio_state_runtime'), 'playback_plan_builds', 0)

    def one_click(turn):
        """「抠为静态图片」 as pressed: until the clip is there, until the next turn of the window, and all it does after."""
        project = page.project
        known = {c.id for t in project.video_tracks for c in t.clips}
        composed, built = len(tool.scene._composition_render_ms), plans()
        parts.clear()
        watch.rows.clear()
        pauses, zero = [], time.perf_counter()
        zero_at[0] = zero
        watch.on = task['mode'] == 'clicks'
        tool.freeze_selection()
        pressed = (time.perf_counter()-zero)*1000
        shown = None
        while time.perf_counter()-zero < (3. if shown is None else 0) or time.perf_counter()-zero < .9:
            at = time.perf_counter()
            app.processEvents()
            spent = (time.perf_counter()-at)*1000
            if spent > 4:
                pauses.append([round((at-zero)*1000), round(spent, 1)])
            if shown is None and '_extract_layer' in parts:
                shown = (time.perf_counter()-zero)*1000
            time.sleep(.0005)
        watch.on = False
        assert '_extract_layer' in parts, tool.panel.status.text()
        layer = parts['_extract_layer'][0]
        made = [(t, c) for t in project.video_tracks for c in t.clips if c.id not in known]
        result['clicks'].append(dict(
            turn=turn, press_ms=round(pressed, 1), file_and_picture_ms=round(parts['selection_picture'][0][1], 1),
            gui_edit_ms=round(layer[1], 1), clip_there_after_ms=round(sum(layer), 1), next_turn_done_ms=round(shown, 1),
            gui_total_ms=round(sum(p[1] for p in pauses), 1), pauses=pauses, plan_builds=plans()-built,
            still_ms=made[0][1].timeline_out_ms-made[0][1].timeline_in_ms, tracks=len(project.video_tracks),
            renders=len(tool.scene._composition_render_ms)-composed,
            parts={k: dict(n=len(v), ms=round(sum(x[1] for x in v), 1), at=[round(x[0]) for x in v[:6]]) for k, v in parts.items()},
            inside_edit=watch.take(zero+layer[0]/1000, zero+sum(layer)/1000),
            after_edit=watch.take(zero+sum(layer)/1000, time.perf_counter())))
        write()

    def clicks():
        follow_parts()
        open_film(task['film'], 900_000, (1920, 1080), 60, [StudioCue(f'c{i}', i*2000, i*2000+1500, f'第 {i} 句 叠加层播放') for i in range(440)])
        note('opened')
        track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
        choose(track.id, clip.id, 2000)
        rows, columns = np.ogrid[:1080, :1920]
        figure = (((columns/1920-.48)/.2)**2+((rows/1080-.5)/.4)**2 < 1).astype(np.uint8)*255
        tool.commit_shape(om.Shape.bitmap(figure))
        mask_id = tool.current().id
        note('mask drawn', status=tool.panel.status.text())
        settle(1000)
        for turn in range(task['times']):
            if turn:
                page.undo_stack.undo()
                settle(200)
                choose(track.id, clip.id, 2000, mask_id)
                settle(400)
            one_click(turn+1)
        page.grab().save(str(out/'after.png'))

    def mouse(kind, point, buttons):
        at = QPointF(point)
        app.sendEvent(tool.canvas, QMouseEvent(kind, at, QPointF(tool.canvas.mapToGlobal(point)), Qt.LeftButton, buttons, Qt.NoModifier))
        settle(30)

    def picture(name):
        path = out/f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(5000, path.exists, 'no picture of the canvas')
        settle(200)
        from PIL import Image
        return np.asarray(Image.open(path).convert('RGB')).astype(np.int16)

    def track():
        follow_parts()
        saved = open_film(task['film'], task['duration'], tuple(task['size']), task['fps'],
                          [StudioCue('c', 1500, 1900, '真实追踪')])
        project = page.project
        lane, clip = project.video_tracks[0], project.video_tracks[0].clips[0]
        lane_id, clip_id = lane.id, clip.id
        choose(lane_id, clip_id, 0)
        note('opened', engine=engine.status(), model_selects=tool.model_selects())
        assert tool.model_selects(), engine.status()
        tool.set_tool('box')
        x0, y0, x1, y1 = task['box']
        size = tool.frame.rgb.shape[1], tool.frame.rgb.shape[0]
        local, matrix = tool.mapping()
        settle(200)                                 # the toolbar on the picture is laid out
        pairs = (((x0, y0), (x1, y1)), ((x0, y1), (x1, y0)), ((x1, y1), (x0, y0)), ((x1, y0), (x0, y1)))
        places = [[matrix.map(QPointF(local.left()+x*local.width(), local.top()+y*local.height())).toPoint() for x, y in pair] for pair in pairs]
        free = [pair for pair in places if tool.canvas.dock.island_at(pair[0]) is None]
        assert free, 'every corner of the box is under the toolbar'
        first, last = free[0]
        mouse(QEvent.MouseButtonPress, first, Qt.LeftButton)
        mouse(QEvent.MouseMove, (first+last)/2, Qt.LeftButton)
        mouse(QEvent.MouseMove, last, Qt.LeftButton)
        assert tool.canvas.start is not None, 'the press did not start a box'
        mouse(QEvent.MouseButtonRelease, last, Qt.NoButton)
        note('box drawn', first=[first.x(), first.y()], last=[last.x(), last.y()], canvas=[tool.canvas.width(), tool.canvas.height()],
             under_toolbar=len(places)-len(free), status=tool.panel.status.text())
        assert tool.selection_waiting() or tool.current(), 'the box asked for no selection'
        try:
            settle(32_000, lambda: not tool.selection_waiting(), 'the model did not answer')
            settle(300)
            assert tool.current() is not None, 'no selection: '+tool.panel.status.text()
        finally:
            worker = engine.shared()
            note('model', startup_ms={k: round(v) for k, v in (getattr(worker, 'startup_ms', None) or {}).items()}, ready=getattr(worker, 'ready', None),
                 free_gb=round(psutil.virtual_memory().available/2**30, 1), log=worker._tail() if worker else '')
        mask = tool.current()
        note('AI selection', status=tool.panel.status.text(), loaded=engine.loaded(), covered=round(float((mask.alpha(0, size) > 127).mean()), 3))
        assert engine.loaded()
        settle(700)                                 # the user looks at the outline
        for turn in range(2):
            one_click(turn+1)
            note('cut out as a still', file=[Path(a.canonical_source).stat().st_size for a in project.media_pool if freeze_frame.is_freeze(a)])
            if not turn:
                page.grab().save(str(out/'still.png'))
            page.undo_stack.undo()
            settle(200)
            choose(lane_id, clip_id, 0, mask.id)
            settle(300)
        assert len(project.video_tracks) == 1 and tool.current().id == mask.id

        def run_track(cancel_at=None):
            at = time.perf_counter()
            tool.track('both')
            assert tool.tracking, tool.panel.status.text()
            if cancel_at:
                settle(30_000, lambda: not tool.tracking or tool._track_latest and tool._track_latest[3][1] >= cancel_at, 'tracking did not move')
                seen, running = tool._track_latest and tool._track_latest[3], bool(tool.tracking)
                tool.pause()
                settle(8000, lambda: not tool.tracking, 'tracking did not stop')
                note('cancelled', seen=seen, was_running=running)
            else:
                settle(30_000, lambda: not tool.tracking, 'tracking did not end')
            keys = tool.current().keys
            note('track cancelled' if cancel_at else 'tracked to the end', seconds=round(time.perf_counter()-at, 2), keys=len(keys),
                 first=keys[0].ms, last=keys[-1].ms, model=sum(not k.manual for k in keys), empty=sum(k.shape.kind == 'bitmap' and not k.shape.data for k in keys),
                 playhead=int(page.timeline.playhead_ms), undo=page.undo_stack.index(), status=tool.panel.status.text())
            return keys
        part = run_track(task['duration']*.4)
        settle(500)
        check('cancel keeps the part that was tracked', 1 < len(part) and part[-1].ms < task['duration']*.9, (len(part), part[-1].ms))
        choose(lane_id, clip_id, 0, mask.id)
        whole = run_track()
        check('tracked to the end', whole[-1].ms > task['duration']-120, (whole[-1].ms, task['duration']))
        settle(300)
        at = time.perf_counter()
        tool.extract()
        note('applied: cut out to a new track', gui_ms=round((time.perf_counter()-at)*1000, 1), status=tool.panel.status.text(),
             tracks=[(t.id, [(c.timeline_in_ms, c.timeline_out_ms) for c in t.clips]) for t in project.video_tracks])
        cut = page._selected_video_clip()[1]
        cut_lane = page._selected_video_clip()[0]
        assert cut.effects[om.EFFECT_KEY][0]['use'] == 'cutout'
        page.object_mask_button.setChecked(False)
        settle(400)
        # the film below fades away, so the picture is the cut-out itself
        page._seek(0)
        page.timeline.set_playhead(0)
        settle(600)
        worker = tool.scene._async_compositor
        composed = getattr(worker, 'rendered_count', 0) if worker else 0
        at, stamp = time.perf_counter(), 0
        page._toggle_playback()
        clock = page.video._playback_clock
        settle(6000, lambda: clock.presentation_position_ms() > 1300, 'playback did not move')
        stamp = clock.presentation_position_ms()
        drops = page.video.controller.get_property('frame-drop-count')
        page.video.set_paused(True)
        settle(300)
        worker = tool.scene._async_compositor
        note('played', to_ms=round(stamp), seconds=round(time.perf_counter()-at, 2), drops=drops,
             pictures=(getattr(worker, 'rendered_count', 0) if worker else 0)-composed)

        def lanes():
            return [(t.id, [(c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms) for c in t.clips]) for t in project.video_tracks]
        page._video_clip_selected(cut_lane.id, cut.id)
        page._seek(1.2)
        page.timeline.set_playhead(1200)
        settle(400)
        page._split_video_at_playhead()
        settle(300)
        note('split', lanes=lanes())
        upper = next(t for t in project.video_tracks if t.id == cut_lane.id)
        check('split', len(upper.clips) == 2, lanes())
        right = upper.clips[-1]
        page._video_clip_selected(upper.id, right.id)
        page._video_clip_move_committed(upper.id, right.id, right.timeline_in_ms+300)
        settle(300)
        note('moved', lanes=lanes())
        moved = next(c for t in project.video_tracks for c in t.clips if c.id == right.id)
        check('moved', moved.timeline_in_ms == 1500, lanes())
        from twobyteasr.timeline.studio_track_delete import delete_clips
        delete_clips(page, upper.id, [right.id])
        settle(300)
        gone = lanes()
        page.undo_stack.undo()
        settle(300)
        note('deleted and undone', gone=gone, back=lanes())
        check('undo brings the deleted part back', any(c.id == right.id for t in project.video_tracks for c in t.clips) and lanes() != gone, lanes())
        # beside the film it was cut from, so what is compared below is the matte and not the same picture twice
        from twobyteasr.timeline import studio_media_pool as pool
        pool.update_video_clip_transform(project, upper.id, upper.clips[0].id, dict(position_x=.74, position_y=.6, scale_x=.5, scale_y=.5))
        page._refresh_edit_playback_state()
        page._seek(.8)
        page.timeline.set_playhead(800)
        settle(900)
        preview = picture('preview-before-saving')
        done = []
        page.save(on_finished=lambda *a: done.append(a))
        settle(8000, lambda: done, 'the save did not finish')
        kept = lanes()
        open_saved(saved)
        project = page.project
        again = [k for t in project.video_tracks for c in t.clips for m in c.effects.get(om.EFFECT_KEY, ()) for k in m['keys']]
        note('saved and opened again', same=lanes() == kept, keys=len(again), size_kb=round(Path(saved).stat().st_size/1024), saved=str(done)[:120])
        check('the same after opening again', lanes() == kept and len(again) > 20, (len(again), lanes()))
        page._seek(.8)
        page.timeline.set_playhead(800)
        settle(1500)
        reopened = picture('preview-reopened')
        note('canvas before saving and after opening', mean=round(float(np.abs(preview-reopened).mean()), 3), shape=preview.shape)
        from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
        from twobyteasr.exports.video_export import capture_video_graph
        width, height = task['size']
        target = out/'export.mp4'
        settings = RenderSettings(encoder='libx264', preset='fast', quality=14, width=width, height=height, fps=task['fps'], audio_codec='none')
        job = RenderJob(task['film'], '', str(target), settings, start_seconds=0, duration_seconds=1.6, overwrite_existing=True,
                        video_graph=capture_video_graph(project))
        at, failed, ended = time.perf_counter(), [], threading.Event()

        def export():
            try:
                run_render_job(Path(task['tools'])/'ffmpeg/bin/ffmpeg.exe', job, cancelled=lambda: time.perf_counter()-at > 25)
            except Exception as error:       # noqa: BLE001 - written down
                failed.append(repr(error))
            ended.set()
        threading.Thread(target=export, daemon=True).start()
        settle(27_000, ended.is_set, 'the export did not end')
        check('export', not failed, failed)
        import av
        from PIL import Image
        with av.open(str(target)) as film:
            frames = [f.to_ndarray(format='rgb24') for f in film.decode(video=0)]
        frame = frames[round(.8*task['fps'])]
        Image.fromarray(frame).save(out/'export-800ms.png')
        shown = np.asarray(Image.fromarray(frame).resize(reopened.shape[1::-1], Image.LANCZOS)).astype(np.int16)
        apart = np.abs(shown-reopened).max(axis=2)
        note('exported', seconds=round(time.perf_counter()-at, 2), frames=len(frames), mean=round(float(np.abs(shown-reopened).mean()), 2),
             p99=float(np.percentile(apart, 99)), over_40=round(float((apart > 40).mean())*100, 3))

    def main():
        try:
            page.resize(1600, 960)
            page.show()
            clicks() if task['mode'] == 'clicks' else track()
        except Exception:       # noqa: BLE001 - written down
            import traceback
            result['errors'].append(traceback.format_exc())
        write()
        app.quit()
    import numpy as np
    import psutil
    QTimer.singleShot(0, main)
    app.exec()
    if task['mode'] == 'track':
        engine.shutdown()
    import ctypes
    for process in psutil.Process().children(recursive=True):
        try:
            process.kill()
        except psutil.Error:
            pass
    kernel = ctypes.WinDLL('kernel32')          # as the app itself ends: no interpreter teardown under live Qt objects
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=('clicks', 'track'))
    parser.add_argument('--film', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--tools', type=Path, default=ROOT/'tools')
    parser.add_argument('--model', type=Path)
    parser.add_argument('--runtime', type=Path, help='python.exe of the installed model runtime (its torch has CUDA)')
    parser.add_argument('--kernels', type=Path, help='a folder for the compiled CUDA kernels, kept between runs')
    parser.add_argument('--box', default='.15,.05,.85,.98')
    parser.add_argument('--times', type=int, default=4)
    parser.add_argument('--timeout', type=float, default=60)
    args = parser.parse_args()
    out, tools = args.output.resolve(), args.tools.resolve()
    if out.exists():
        raise ValueError('a fresh output folder is required')
    data = out/'tmp'/'data'
    for folder in ('local', 'roaming', 'profile/tmp'):
        (data/folder).mkdir(parents=True)
    task = dict(mode=args.mode, film=str(args.film.resolve()), output=str(out), tools=str(tools), times=args.times,
                model=str(args.model.resolve()) if args.model else '', box=[float(x) for x in args.box.split(',')])
    if args.mode == 'track':
        if not args.runtime or not (args.runtime.resolve().parents[1]/'Lib/site-packages/torch/lib/torch_cuda.dll').is_file():
            parser.error('track needs --runtime with a CUDA build of torch; without one the app falls back to colour selection')
        task.update(runtime=str(args.runtime.resolve()))
        import av
        with av.open(task['film']) as film:
            video = film.streams.video[0]
            task.update(size=[video.width, video.height], fps=round(float(video.average_rate)), duration=round(film.duration/1000))
    env = {key: value for key, value in os.environ.items() if not key.startswith('TWOBYTEASR_')}
    env.update(LOCALAPPDATA=str(data/'local'), APPDATA=str(data/'roaming'), **{'2BYTEASR_USER_DATA_ROOT': str(data/'local')},
               TWOBYTEASR_TEST_ROOT=str(data/'profile'), PYTHONUTF8='1', PYTHONFAULTHANDLER='1', PYTHONDONTWRITEBYTECODE='1',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TWOBYTEASR_HANG_DUMP='0', QT_QPA_PLATFORM='windows',
               PATH=os.pathsep.join([str(tools/'mpv'), str(tools/'ffmpeg/bin'), os.environ['PATH']]),
               CUTOUT_TASK=json.dumps(task, ensure_ascii=False))
    if args.kernels:
        env['CUDA_CACHE_PATH'] = str(args.kernels.resolve())
    sys.path.insert(0, str(HERE.parent))
    from isolated_windows_desktop import run_on_desktop
    code = None
    try:
        code = run_on_desktop([sys.executable, '-B', str(HERE), '--child'], cwd=ROOT, env=env, output=out/'process', timeout=args.timeout)
    except TimeoutError as error:
        print(error)
    shutil.rmtree(data.parent, ignore_errors=True)
    found = out/'result.json'
    result = json.loads(found.read_text('utf-8')) if found.is_file() else dict(errors=['no result'], steps=[], clicks=[])
    for row in result['clicks']:
        print(json.dumps({key: value for key, value in row.items() if key not in ('inside_edit', 'after_edit')}, ensure_ascii=False))
    for row in result['steps']:
        print(json.dumps(row, ensure_ascii=False))
    print('exit', code)
    for error in result['errors']:
        print(error[-2500:])
    return 1 if result['errors'] or code else 0


if __name__ == '__main__':
    if '--child' in sys.argv:
        child()
    else:
        raise SystemExit(main())
