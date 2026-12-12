"""Timed 3D interactions in the real window: the ``perf`` key of a ``layer3d-panel`` case.

Started by ``scripts/measure_layer3d_interaction_headed.py``. Each action drives the workbench the
way a hand would, without the real mouse: Qt mouse events are posted to the monitor at most once per
event-loop turn (Windows folds pointer moves together the same way while the program is busy), a
number box is stepped as its own scrub steps it, playback runs through ``_toggle_playback``. While it
runs this records, all on the Qt thread's clock:

- ``gui``: gaps between the beats of a 2 ms timer (how long the Qt thread was busy in one go);
- ``input_ms``: how long each pointer move or number step took to handle;
- ``render_ms``: each paused composition of the monitor (``VideoCompositionScene._render_composition``);
- ``shown``: pictures mpv acknowledged in the video slot (what the user sees change), their rate and
  the gaps between them; ``latency_ms``: from an input to the first picture mpv took after it;
- ``play``: while playing, the playback thread's composition time per frame and the sizes it drew at.

``profile``: the Qt thread under cProfile for the whole action (slower; for where the time goes).
"""
from __future__ import annotations

import json
import math
import time


def _stats(values):
    values = sorted(float(value) for value in values)
    if not values:
        return dict(count=0)
    pick = lambda share: values[min(len(values)-1, max(0, int(math.ceil(len(values)*share))-1))]  # noqa: E731
    return dict(count=len(values), mean=round(sum(values)/len(values), 2), p50=round(pick(.5), 2),
                p95=round(pick(.95), 2), max=round(values[-1], 2))


def run_loop(ms, until=None):
    """The Qt thread's own event loop for ``ms`` (or until ``until()``): no polling sleeps in what is timed."""
    from PySide6.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    check = QTimer()
    if until is not None:
        check.timeout.connect(lambda: until() and loop.quit())
        check.start(10)
    QTimer.singleShot(int(ms), loop.quit)
    loop.exec()
    check.stop()


class _Sampler:
    """Where the Qt thread is, every few milliseconds, from another thread: what it was doing during a
    long gap between the heartbeat's beats. The stack is cut to this application's own frames."""

    def __init__(self, every=.004):
        import threading
        self.every, self.samples, self.thread_id = every, [], threading.get_ident()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='layer3d-perf-sampler', daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._stop.set()
        self._thread.join(2)

    def _run(self):
        import sys
        while not self._stop.wait(self.every):
            frame = sys._current_frames().get(self.thread_id)
            stack = []
            while frame is not None and len(stack) < 40:
                code = frame.f_code
                if 'twobyteasr' in code.co_filename and 'acceptance' not in code.co_filename:
                    name = code.co_filename.replace('\\', '/').rsplit('twobyteasr/', 1)[-1]
                    stack.append(f'{name}:{frame.f_lineno}:{code.co_name}')
                frame = frame.f_back
            self.samples.append((time.perf_counter(), tuple(stack[:8])))

    def during(self, start, end):
        """The commonest stacks sampled between ``start`` and ``end``, innermost frame first."""
        from collections import Counter
        found = Counter(stack for stamp, stack in self.samples if start <= stamp <= end)
        return [dict(samples=count, stack=list(stack) or ['(Qt / native code, no application frame)'])
                for stack, count in found.most_common(3)]


def _player(canvas):
    """The player's health: which mpv process, and whether its pipe has been failing."""
    controller = getattr(canvas, 'controller', None)
    if controller is None:
        return dict(controller=None)
    try:
        status = controller.actor_status()
    except Exception as error:          # noqa: BLE001 - a diagnostic only
        return dict(error=repr(error))
    keep = ('degraded', 'reconnect_attempts', 'last_error', 'command_error_count', 'last_command_error',
            'transport_failures', 'recovery_exhausted', 'instance_id', 'connection_generation')
    return dict({key: status.get(key) for key in keep}, running=bool(getattr(controller, 'running', False)))


def _save_logs(output):
    """The end of the player's log and the event log, kept with the numbers (the run's profile is deleted)."""
    try:
        from ..projects.studio_project import studio_data_root
        folder = studio_data_root() / 'logs'
        tails = {}
        for path in sorted(folder.glob('*')) if folder.is_dir() else ():
            if path.is_file() and path.stat().st_size:
                lines = path.read_text('utf-8', errors='replace').splitlines()
                tails[path.name] = lines[-400:]
        (output / 'perf-logs.json').write_text(json.dumps(tails, ensure_ascii=False, indent=0), 'utf-8')
    except Exception:                   # noqa: BLE001 - a diagnostic only
        pass


def emulate(variant, page):
    """``'before'``: the monitor's paths as they were before the 2026-12-10 speed work, swapped in for
    one action, so both are timed in the same process under the same load (this machine is shared
    and its load swings). Anything else: as the code is. Answers the function that puts things back."""
    if variant != 'before':
        return lambda: None
    from PySide6.QtGui import QImage, QPixmap
    from ..playback import gpu_scene, space_composer, space_gizmo
    from ..playback.video_compositor import VideoCompositionScene
    saved = []

    def swap(owner, name, value):
        saved.append((owner, name, getattr(owner, name)))
        setattr(owner, name, value)
    swap(VideoCompositionScene, '_redraw_now', lambda self: self.update())                # a Qt paint per frame
    swap(VideoCompositionScene, '_handle_bounds', lambda self, frame: frame.rect())       # the whole handles raster
    swap(space_gizmo, '_paint_rings', space_gizmo._draw_rings)                            # six ellipses per frame
    swap(gpu_scene.Scene, 'to_json', lambda self: json.dumps(self.to_dict(), ensure_ascii=False, allow_nan=False,
                                                            separators=(',', ':')))
    swap(space_composer, '_flat_signature', lambda *args: None)                           # the base painted and hashed
    owner = page.video_compositor.parentWidget()
    publish = owner.publish_compositor_overlay

    def with_pixmap(overlay_id, source, *args, **kwargs):                                 # the pixmap made per slot
        QPixmap.fromImage(QImage(source) if isinstance(source, QImage) else source.toImage())
        return publish(overlay_id, source, *args, **kwargs)
    owner.publish_compositor_overlay = with_pixmap

    def restore():
        for target, name, value in reversed(saved):
            setattr(target, name, value)
        del owner.publish_compositor_overlay
    return restore


def measure(page, case, settle, output):
    from PySide6.QtCore import QEvent, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from ..playback import gpu_engine, space_composer, space_gizmo
    from ..playback.studio_mpv import VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID

    scene = page.video_compositor
    canvas = page.video
    results = {}
    want = case.get('monitor')
    if want:                    # give the monitor about the user's size: the timeline and side panes yield
        from PySide6.QtWidgets import QLayout
        lower = page.workspace_splitter.widget(1)
        results['_timeline_minimum'] = lower.minimumSizeHint().height()
        if lower.layout() is not None:
            lower.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        lower.setMinimumHeight(80)
        for _round in range(8):
            have = scene.width(), scene.height()
            if abs(have[0]-want[0]) <= 12 and abs(have[1]-want[1]) <= 12:
                break
            sizes = page.workspace_splitter.sizes()
            grow = int((want[1]-have[1])*1.1)
            page.workspace_splitter.setSizes([max(200, sizes[0]+grow), max(60, sizes[1]-grow)])
            sides = page.upper_splitter.sizes()
            if len(sides) == 3:
                need = int((want[0]-have[0])*1.1)
                left = max(0, min(sides[0], need//2)) if need > 0 else need//2
                right = max(0, min(sides[2], need-left)) if need > 0 else need-left
                page.upper_splitter.setSizes([sides[0]-left, sides[1]+left+right, sides[2]-right])
            settle(700)
        results['_monitor'] = [scene.width(), scene.height(), round(scene.devicePixelRatioF(), 2)]
    variants = case.get('variants') or [None]
    for action, variant in [(action, variant) for action in case['perf'] for variant in variants]:
        name = action['name'] if variant is None else f"{action['name']}@{variant}"
        restore = emulate(variant, page)
        kind, seconds = action['kind'], float(action.get('seconds', 3.))
        if action.get('clip'):
            tracks = {clip.id: track.id for track in page.project.video_tracks for clip in track.clips}
            page.timeline.video_clip_selected.emit(tracks[action['clip']], action['clip'])
            settle(900)
        if action.get('ms') is not None:
            page._seek(int(action['ms'])/1000)
            settle(6000, until=lambda: not canvas._playback_clock.exact_seek_pending)
            settle(700)
        record = dict(kind=kind, seconds=seconds, inputs=[], renders=[], beats=[], finishes=[])

        # ---- instruments (instance attributes, taken away afterwards)
        original_render = scene._render_composition
        original_move = scene._space_move
        original_finish = space_composer.Frame.finish

        def timed_render():
            began = time.perf_counter()
            try:
                return original_render()
            finally:
                record['renders'].append((began, time.perf_counter()))

        def timed_move(point, shift):
            began = time.perf_counter()
            try:
                return original_move(point, shift)
            finally:
                record['inputs'].append((began, time.perf_counter()))

        def timed_finish(frame, target):
            began = time.perf_counter()
            try:
                return original_finish(frame, target)
            finally:
                record['finishes'].append((frame._composer.name, began, time.perf_counter(), target.width(), target.height()))

        scene._render_composition = timed_render
        scene._space_move = timed_move
        space_composer.Frame.finish = timed_finish
        beat = QTimer()
        beat.setTimerType(Qt.TimerType.PreciseTimer)
        beat.timeout.connect(lambda: record['beats'].append(time.perf_counter()))
        canvas._video_upload_samples.clear()
        record['player'] = _player(canvas)
        profiler = None
        if action.get('profile'):
            import cProfile
            profiler = cProfile.Profile()
        driver = QTimer()
        driver.setTimerType(Qt.TimerType.PreciseTimer)
        state = dict(began=None, done=False, press=None, posted=None)

        def post(what, point, button, held):
            event = QMouseEvent(what, point, scene.mapToGlobal(point), button, held, Qt.KeyboardModifier.NoModifier)
            QApplication.postEvent(scene, event)

        if kind in ('ring', 'arrow', 'slide', 'camera-ring'):
            handle = scene._space_handle
            if handle is None:
                record['error'] = 'no 3D handle on the monitor'
            else:
                axis = action.get('axis', 'y')
                if kind == 'arrow':
                    (dx, dy), _scale = handle.arrow(axis)
                    start = handle.tip(axis, 60.)
                elif kind == 'slide':               # the picture itself, next to the handle's middle dot
                    start, (dx, dy) = QPointF(handle.centre[0]+5, handle.centre[1]+5), (1., 0.)
                elif axis == 'x':
                    start, (dx, dy) = QPointF(handle.centre[0]+space_gizmo.RING*space_gizmo.FLAT, handle.centre[1]), (0., 1.)
                else:
                    start, (dx, dy) = QPointF(handle.centre[0], handle.centre[1]-space_gizmo.RING*space_gizmo.FLAT), (1., 0.)
                reach = float(action.get('reach', 80.))
                period = float(action.get('period', 1.5))
                state['press'] = start
                post(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)

                def step():
                    if state['done']:
                        return
                    now = time.perf_counter()
                    if now-state['began'] >= seconds:
                        state['done'] = True
                        return
                    posted = state.get('posted')
                    if (posted is not None and (not record['inputs'] or record['inputs'][-1][0] < posted)
                            and now-posted < .25):
                        return              # the last move is still waiting: a busy program gets them folded
                    along = reach*math.sin(2*math.pi*(now-state['began'])/period)
                    state['posted'] = now
                    post(QEvent.Type.MouseMove, QPointF(start.x()+dx*along, start.y()+dy*along),
                         Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
        elif kind == 'number':
            row, _dot, index = action.get('box', 'depth').partition('.')
            box = getattr(page.space_rows, row)
            box = box[int(index)] if index else box
            origin = box.value()
            reach = float(action.get('reach', 200.))
            period = float(action.get('period', 1.5))
            box._scrubbing = True
            box.scrubStarted.emit()

            def step():
                if state['done']:
                    return
                now = time.perf_counter()
                if now-state['began'] >= seconds:
                    state['done'] = True
                    return
                began = time.perf_counter()
                box.setValue(round(origin+reach*math.sin(2*math.pi*(now-state['began'])/period), box.decimals()))
                record['inputs'].append((began, time.perf_counter()))
        elif kind == 'play':
            def step():
                if state['done']:
                    return
                if time.perf_counter()-state['began'] >= seconds:
                    state['done'] = True
        else:
            record['error'] = f'unknown action {kind}'

        if 'error' not in record:
            driver.timeout.connect(step)
            if kind == 'play':
                page._toggle_playback()
                settle(8000, until=lambda: not canvas._paused)
                settle(1200)                # the first second belongs to starting up
                canvas._video_upload_samples.clear()
            if profiler is not None:
                profiler.enable()
            state['began'] = time.perf_counter()
            beat.start(2)
            driver.start(int(action.get('every_ms', 4)))
            with _Sampler() as sampler:
                run_loop(int(seconds*1000)+400, until=lambda: state['done'])
            driver.stop()
            ended = time.perf_counter()
            if kind in ('ring', 'arrow', 'slide', 'camera-ring'):
                post(QEvent.Type.MouseButtonRelease, state['press'], Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
            run_loop(150)
            beat.stop()
            if profiler is not None:
                profiler.disable()
            if kind == 'number':
                box._scrubbing = False
                box.scrubFinished.emit()
            if kind == 'play' and not canvas._paused:
                page._toggle_playback()
            settle(900)
        scene._render_composition = original_render
        scene._space_move = original_move
        space_composer.Frame.finish = original_finish
        restore()
        if 'error' in record:
            results[name] = record
            continue

        began = state['began']
        beats = [stamp for stamp in record['beats'] if began <= stamp <= ended]
        gaps = [(later-earlier)*1000 for earlier, later in zip(beats, beats[1:])]
        samples = [dict(row) for row in list(canvas._video_upload_samples.copy())
                   if row.get('accepted') and row.get('applied_at') and began <= row['applied_at'] <= ended+.2]
        video = sorted(row['applied_at'] for row in samples if row.get('overlay_id') == VIDEO_OVERLAY_ID)
        handles = [row for row in samples if row.get('overlay_id') == VIDEO_TRANSFORM_OVERLAY_ID]
        span = max(.001, ended-began)
        inputs = [(start, end) for start, end in record['inputs'] if began <= start <= ended]
        latency = []
        for start, _end in inputs:
            after = next((row['applied_at'] for row in sorted(samples, key=lambda row: row['started'])
                          if row.get('overlay_id') == VIDEO_OVERLAY_ID and row['started'] >= start), None)
            if after is not None:
                latency.append((after-start)*1000)
        summary = dict(
            kind=kind, seconds=round(span, 2),
            gui=dict(beats=len(beats), gaps=_stats(gaps), over_33ms=sum(gap > 33.4 for gap in gaps),
                     over_50ms=sum(gap > 50 for gap in gaps), over_100ms=sum(gap > 100 for gap in gaps),
                     busy_share=round(sum(gap-2 for gap in gaps if gap > 4)/(span*1000), 3)),
            inputs=len(inputs), input_rate=round(len(inputs)/span, 1),
            input_ms=_stats(end-start for start, end in ((s*1000, e*1000) for s, e in inputs)),
            renders=len([1 for start, _end in record['renders'] if began <= start <= ended]),
            render_ms=_stats((end-start)*1000 for start, end in record['renders'] if began <= start <= ended),
            finish_ms={name: _stats((end-start)*1000 for owner, start, end, _w, _h in record['finishes']
                                    if owner == name and began <= start <= ended)
                       for name in sorted({row[0] for row in record['finishes']})},
            finish_sizes=sorted({(row[3], row[4]) for row in record['finishes'] if began <= row[1] <= ended}),
            shown=len(video), shown_fps=round(len(video)/span, 1),
            shown_gaps=_stats((later-earlier)*1000 for earlier, later in zip(video, video[1:])),
            handles_shown=len(handles),
            publish_ms=_stats(row['total_ms'] for row in samples if row.get('overlay_id') == VIDEO_OVERLAY_ID),
            publish_write_ms=_stats(row['write_ms'] for row in samples if row.get('overlay_id') == VIDEO_OVERLAY_ID),
            latency_ms=_stats(latency))
        long_gaps = sorted(((later-earlier)*1000, earlier, later) for earlier, later in zip(beats, beats[1:])
                           if later-earlier > .0334)
        summary['stalls'] = [dict(ms=round(gap, 1), at=round(earlier-began, 3), where=sampler.during(earlier, later))
                             for gap, earlier, later in long_gaps[::-1][:6]]
        every = [row for row in list(canvas._video_upload_samples.copy()) if began <= row.get('started', 0) <= ended+.2]
        summary['player'] = dict(before=record.get('player'), after=_player(canvas), posted=len(every),
                                 refused=sum(1 for row in every if not row.get('accepted')),
                                 refused_ids=sorted({row.get('overlay_id') for row in every if not row.get('accepted')}))
        if kind == 'play':
            composed = [row for row in samples if row.get('composition_ms') is not None]
            summary['play'] = dict(frames=len(composed), compose_ms=_stats(row['composition_ms'] for row in composed),
                                   scales=sorted({round(float(row.get('space_scale') or 1.), 2) for row in composed}),
                                   rasters=sorted({(row['raster']['width'], row['raster']['height'])
                                                   for row in composed if row.get('raster')}),
                                   in_space=sum(1 for row in composed if row.get('space_scale')))
        if profiler is not None:            # .json: the launcher keeps only .json and .png files
            import io
            import pstats
            tables = {}
            for order in ('cumulative', 'tottime'):
                text = io.StringIO()
                pstats.Stats(profiler, stream=text).sort_stats(order).print_stats(60)
                tables[order] = text.getvalue().splitlines()
            (output / f"{name}-profile.json").write_text(json.dumps(tables, ensure_ascii=False, indent=0), 'utf-8')
        results[name] = summary
        # Written as it goes: a later step failing keeps the numbers.
        (output / 'perf.json').write_text(json.dumps(results, ensure_ascii=False, indent=1), 'utf-8')
    _save_logs(output)
    status = gpu_engine.status()
    results['_engine'] = dict(adapter=status.get('adapter'), choice=status.get('choice'), error=status.get('error'),
                              textures=status.get('textures'))
    return results
