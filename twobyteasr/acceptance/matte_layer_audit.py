"""Real-window check: 遮罩 and 羽化 (2026-12-11, motion workbench M4).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=matte-layers`` (isolated data, started by
``scripts/verify_matte_layers_headed.py``). The project holds one 1080p test video on V1; the scenario puts
a star above it.

1. The film's 遮罩 card: 「上面那一层」, its switches, the marks on the timeline, in every theme asked for.
2. 羽化 on the picture: a dot dragged for the whole star, then one point alone with Shift.
3. 5 s of 1080p playback with the star as a moving matte beside the same 5 s without a matte.
4. Alpha, inverted and (when the 3D engine opens) a tilted film under the matte: each kept with a copy of
   the project for the comparison with the film export.
5. Every step undone: the project is as it was opened.

The pointer is not moved: mouse events go to the canvas widget.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import statistics
import sys
import time
import traceback
from pathlib import Path

MPV_COUNTERS = ('decoder-frame-drop-count', 'frame-drop-count', 'vo-delayed-frame-count', 'mistimed-frame-count')


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QScrollArea, QWidget
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    keep = Path(spec['keep'])
    (keep / 'media').mkdir(parents=True, exist_ok=True)
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots={}, exports=[], timing={})
    page = None

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))
        (output / 'partial.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def mouse(widget, kind, point, button=Qt.MouseButton.LeftButton, modifiers=Qt.KeyboardModifier.NoModifier):
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else button
        pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
        point = QPointF(point)
        app.sendEvent(widget, QMouseEvent(kind, point, QPointF(widget.mapToGlobal(point)), pressed, held, modifiers))

    def scene():
        return page.video_compositor

    def card():
        return page.matte_card

    def shape():
        return page.shape_card

    def clip_of(clip_id):
        return next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)

    def choose(clip_id):
        track, clip = clip_of(clip_id)
        page._video_clip_selected(track.id, clip.id)
        settle(500)

    def seek(ms):
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)

    def canvas_drag(start, end, steps=6, release=True, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, start, **options)
        for step in range(1, steps + 1):
            mouse(scene(), QEvent.Type.MouseMove, start + (end - start) * (step / steps), **options)
            settle(40)
        if release:
            mouse(scene(), QEvent.Type.MouseButtonRelease, end, **options)
        settle(350)

    def reveal(widget):
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, widget.mapTo(area.widget(), QPoint(0, 0)).y() - 40))
        settle(700)

    def preview(name):
        settle(700)
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(1500, until=path.is_file)
        result['shots'][name] = dict(canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()],
                                     at_ms=int(page.timeline.playhead_ms))
        return path

    def whole(name):
        """The window with mpv's picture put where the player is (``grab`` leaves that part empty)."""
        picture = QPixmap(str(preview(f'{name}-canvas')))
        shot = window.grab()
        painter = QPainter(shot)
        place = page.video.mapTo(window, QPoint(0, 0))
        painter.drawPixmap(place.x(), place.y(), page.video.width(), page.video.height(), picture)
        painter.end()
        shot.save(str(output / f'{name}.png'))

    def relocate(value):
        """The project as a dict with every file of the isolated data folder copied out (``keep/media``)."""
        if isinstance(value, dict):
            return {key: relocate(item) for key, item in value.items()}
        if isinstance(value, list):
            return [relocate(item) for item in value]
        if isinstance(value, str) and 3 < len(value) < 600 and ('\\' in value or '/' in value):
            try:
                path = Path(value)
                if path.is_absolute() and path.is_file() and path.resolve().is_relative_to(output.resolve()):
                    target = keep / 'media' / path.name
                    if not target.exists():
                        shutil.copy2(path, target)
                    return str(target)
            except (OSError, ValueError):
                pass
        return value

    def for_export(name):
        """mpv's picture with nothing selected, and the project as it is, for the export to draw."""
        if shape().editor.active:
            shape().editor.set_tool('layer')
        track, item = page._selected_video_clip()
        scene().set_selected_clip('')
        settle(400)
        preview(f'{name}-preview')
        snapshot = relocate(page.project.to_dict())
        (output / f'{name}-project.json').write_text(json.dumps(snapshot, ensure_ascii=False, default=str), 'utf-8')
        result['exports'].append(dict(name=name, at_ms=int(page.timeline.playhead_ms), project=f'{name}-project.json',
                                      shown=f'{name}-preview.png', canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()]))
        if track is not None and item is not None:
            page._video_clip_selected(track.id, item.id)
            settle(400)

    def stats(values):
        shown = sorted(value for value in values if value is not None)
        if not shown:
            return dict(n=0)
        pick = lambda q: shown[min(len(shown) - 1, max(0, math.ceil(q * len(shown)) - 1))]  # noqa: E731
        return dict(n=len(shown), median=round(statistics.median(shown), 2), p90=round(pick(.9), 2),
                    p99=round(pick(.99), 2), worst=round(shown[-1], 2))

    def now_ms():
        return float(page.video._playback_clock.presentation_position_ms())

    def playback(name, start_ms, seconds=6., shots=()):
        """``seconds`` of playback from ``start_ms``, measured in a real event loop (no polling sleeps)."""
        from ..diagnostics.gui_stall_watchdog import instance
        seek(start_ms)
        settle(1200)
        controller = page.video.controller
        before = {key: controller.observed_property(key, None) for key in MPV_COUNTERS}
        target = scene()
        target.reset_performance_samples()
        gaps, last, long_gaps = [], [None], []

        def tick():
            moment = time.perf_counter()
            if last[0] is not None:
                gaps.append((moment - last[0]) * 1000)
                if gaps[-1] > 16.7:             # when the GUI thread was held longer than a 60 Hz frame
                    long_gaps.append([round(last[0] - began, 3), round(gaps[-1], 1)])
            last[0] = moment
        timer = QTimer()
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(1)
        timer.timeout.connect(tick)
        seen_states = []
        configure = None
        if target._async_compositor is not None:
            configure = target._async_compositor.configure

            def watched(state):
                if state:
                    seen_states.append([(layer['clip_id'], layer['generation'], layer.get('decode_epoch'), layer.get('one_frame'),
                                         round(layer['source_ms']), sorted(layer['effects'])) for layer in state['layers']] + [state['base'], state['project_ms']])
                return configure(state)
            target._async_compositor.configure = watched
        page._toggle_playback()
        going = settle(8000, until=lambda: not page.video._paused and now_ms() > start_ms + 150)
        loop = QEventLoop()
        for index, at_s in enumerate(shots):
            QTimer.singleShot(int(at_s * 1000), lambda index=index: controller.screenshot_to_file(
                str(output / f'{name}-{index}.png'), mode='window', fast=True))
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        began, media_began = time.perf_counter(), now_ms()
        timer.start()
        loop.exec()
        timer.stop()
        ended, media_ended = time.perf_counter(), now_ms()
        watchdog = instance()
        lag = watchdog.lag_stats(window_s=ended - began) if watchdog is not None else None
        snapshot = target.performance_snapshot()
        uploads = [row for row in list(page.video._video_upload_samples.copy())
                   if began <= (row.get('applied_at') or 0) <= ended and row.get('accepted')]
        if not page.video._paused:
            page._toggle_playback()
        settle(800)
        after = {key: controller.observed_property(key, None) for key in MPV_COUNTERS}
        counted = {key: (after[key] - before[key]) if isinstance(after[key], (int, float)) and isinstance(before[key], (int, float))
                   else f'{before[key]}→{after[key]}' for key in MPV_COUNTERS}
        wall = ended - began
        players = {key: dict(state=str(getattr(runtime, 'state', '')), generation=getattr(runtime, 'generation', None),
                             epoch=getattr(runtime, '_epoch', None), error=str(getattr(runtime, 'error', '') or ''),
                             pipe={name: (runtime._pipe.snapshot() if getattr(runtime, '_pipe', None) else {}).get(name) for name in (
                                 'backend', 'state', 'starts', 'failures', 'error', 'converted', 'heartbeat_age_ms')},
                             frame_ms=getattr(getattr(runtime, 'last_frame', None), 'pts_ms', None)) for key, runtime in target._players.items()}
        worker = target._async_compositor
        held = None if worker is None else dict(
            frames={key: [frame.pts_ms, frame.generation, frame.epoch] for key, frame in worker.frames.items()},
            wanted=seen_states[-1:] )
        return dict(players=players, worker=held, started=going, wall_s=round(wall, 2), media_s=round((media_ended - media_began) / 1000, 2),
                    speed=round((media_ended - media_began) / 1000 / max(.001, wall), 3),
                    gui_timer_gaps_ms=dict(stats(gaps), over_8=sum(g > 8 for g in gaps), over_16_7=sum(g > 16.7 for g in gaps),
                                           over_33=sum(g > 33.4 for g in gaps), busy_share_over_8ms=round(
                                               sum(g for g in gaps if g > 8) / max(1., sum(gaps)), 4),
                                           long_at_s=long_gaps[:20], screenshots_at_s=list(shots)),
                    stall_watchdog=lag, mpv_counter_deltas=counted,
                    overlay_uploads=dict(per_second=round(len(uploads) / max(.001, wall), 1),
                                         composition_ms=stats([row.get('composition_ms') for row in uploads]),
                                         total_ms=stats([row.get('total_ms') for row in uploads])),
                    compositor={key: snapshot.get(key) for key in (
                        'composition_thread', 'worker_composition_p95_ms', 'worker_submitted_frames', 'worker_invalidated_rate',
                        'fps', 'interval_p95_ms', 'frame_count', 'native_publish_fps', 'render_p95_ms', 'layers')})

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..playback import content_layer
            from ..studio import shape_feather_tool
            from ..timeline import clip_matte
            from ..timeline import content_shapes as cs
            from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            ready = lambda: (studio() is not None and studio().project is not None and studio().isVisible()  # noqa: E731
                             and not window._studio_loading_session.active and studio()._readiness.ready)
            again = lambda: window._studio_loading_session.view.retry  # noqa: E731
            for attempt in range(6):        # on a machine at its limit the player's start gives up: 重试, as a person would
                settle(150000, until=lambda: ready() or again().isVisible())
                if ready() or not again().isVisible():
                    break
                result['opened_again'] = attempt + 1
                again().click()
                settle(500)
            opened = ready()
            if not opened:
                window.grab().save(str(output / 'not-open.png'))
                made = studio()
                result['state'] = made is not None and dict(project=made.project is not None, visible=made.isVisible(),
                                                            loading=window._studio_loading_session.active, ready=made._readiness.ready)
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            apply_theme(spec['themes'][0], app)
            settle(2500)
            page.project.video_tracks[0].locked = False
            result['feather'] = shape_feather_tool.available()
            opened_as = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            first, film = page.undo_stack.index(), page.project.video_tracks[0].clips[0].id
            for ms in spec['plain_ms']:
                seek(ms)
                preview(f'00-plain-{ms}')
            seek(spec['at_ms'])

            # ---- 1. the card
            parts = spec.get('parts') or ['card', 'feather', 'play', 'space']
            page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec(
                'shape', shape='star', width=1920, height=1080, duration_ms=page.project.media.duration_ms), 0, ''))
            star = next(clip.id for track in page.project.video_tracks for clip in track.clips if clip.id != film)
            choose(star)

            def bigger(_layer, item):
                source = item['paths'][0]
                source.update(cx=960., cy=520., outer=430., inner=230.)
            shape()._edited(bigger, '放大星形', False)
            settle(500)
            choose(film)
            if 'card' in parts:
                card().card.set_expanded(True)
                settle(500)
                reveal(card().card)
                window.grab(page.context_drawer.rect().translated(page.context_drawer.mapTo(window, QPoint(0, 0)))).save(str(output / '01-card-none.png'))
                note('the card of the film offers the layer above', card().card.isVisible() and card().above.isVisible())
                count = page.undo_stack.index()
                card().above.click()
                settle(900)
                note('one click: the star cuts the film, one undo step', clip_matte.use_of(clip_of(film)[1].effects) is not None
                     and page.undo_stack.index() == count + 1, chip=card().chip.text())
                for theme in spec['themes']:
                    apply_theme(theme, app)
                    settle(1200)
                    reveal(card().card)
                    whole(f'02-window-{theme}')
                    page.context_drawer.grab().save(str(output / f'03-card-{theme}.png'))
                    page.timeline.grab().save(str(output / f'04-timeline-{theme}.png'))
                apply_theme(spec['themes'][0], app)
                settle(900)
                choose(film)
                for_export('matte-alpha')
                card().invert.click()
                settle(600)
                for_export('matte-inverted')
                card().invert.click()
                card().use.setCurrentIndex(1)
                card().use.activated.emit(1)
                settle(600)
                for_export('matte-luma')
                page.undo_stack.undo()
                settle(400)
            else:
                card().use_above()
                settle(600)

            # ---- 2. the feather on the picture
            if result['feather'] and 'feather' in parts:
                choose(star)
                editor = shape().editor
                if len(getattr(shape(), 'tabs', ())) > 1:
                    shape().tabs[1].click()             # 样式, where the number is
                on = editor.set_tool('feather')
                settle(600)

                def pull(key, by, **options):
                    layout = editor.feather.layout()
                    (x, y), (nx, ny) = layout.spot(key), layout.dots[key][1]
                    space = editor._space()
                    canvas_drag(space.point(x, y), space.point(x + nx * by, y + ny * by), **options)
                count = page.undo_stack.index()
                pull((0, 0), 60.)
                item = shape().item(shape().stored_layer())
                note('a dot dragged 60 px: the whole star fades over 60 px, one undo step', on and abs(item['feather']['width'] - 60.) < 3.
                     and page.undo_stack.index() == count + 1, width=item['feather']['width'])
                for theme in spec['themes']:
                    apply_theme(theme, app)
                    settle(900)
                    reveal(page.findChild(QWidget, 'video_shape_feather_tool') or shape().card)
                    whole(f'05-feather-{theme}')
                apply_theme(spec['themes'][0], app)
                settle(700)
                pull((0, 2), 130., modifiers=Qt.KeyboardModifier.ShiftModifier)
                item = shape().item(shape().stored_layer())
                shares = cs.shares_of(item['paths'][0])
                note('with Shift only that point', item['paths'][0]['type'] == 'path' and shares[2] > 2. and
                     all(share == 1. for index, share in enumerate(shares) if index != 2), shares=shares)
                whole('06-feather-one-point')
                editor.set_tool('layer')
                settle(300)
                choose(film)
                for_export('matte-feather')

            # ---- 3. playback
            def moving(_layer, item):
                source = item['paths'][0]
                if source['type'] == 'path':
                    near = cs.sample_path(source, 0)
                    far = dict(near, pts=[[v + (260. if i % 2 == 0 else 0.) for i, v in enumerate(row)] for row in near['pts']])
                    item['paths'][0] = cs.set_path_key(cs.set_path_key(source, 0, near), 5000, far)
            choose(star)
            shape()._edited(moving, '移动星形', False)
            choose(film)
            seek(500)
            result['timing']['playback_matte'] = playback('07-play-matte', 500, spec['play_s'], shots=(1.5,))
            card().release()
            settle(500)
            seek(500)
            from ..timeline.studio_media_pool import set_clip_effect_keys
            from ..timeline.studio_media_commands import media_graph_command
            home = clip_of(film)[0].id
            page.undo_stack.push(media_graph_command(page.project, '裁剪', lambda working: set_clip_effect_keys(
                working, home, film, {'crop': dict(left=.1, top=0., right=0., bottom=0., feather=0.)})))
            settle(500)
            seek(500)
            result['timing']['playback_crop_no_matte'] = playback('08-play-crop', 500, spec['play_s'], shots=(1.5,))
            page.undo_stack.undo()
            settle(500)
            seek(500)
            result['timing']['playback_same_layers_no_matte'] = playback('08-play-plain', 500, spec['play_s'])
            page.undo_stack.undo()
            settle(500)
            seek(spec['at_ms'])
            for_export('matte-moving')

            # ---- 4. a tilted film under the matte
            from ..playback import gpu_engine
            try:
                engine = gpu_engine.shared()
                result['engine'] = engine is not None
            except Exception as error:  # noqa: BLE001
                engine, result['engine'] = None, repr(error)
            if engine is not None and 'space' in parts:
                from ..timeline import layer3d
                choose(film)
                page.space_rows.switch.click()
                settle(600)
                result['space'] = layer3d.enabled(clip_of(film)[1].effects)
                if result['space']:
                    page.space_rows.turn_y.setValue(35.)
                    page.space_rows._commit()
                    settle(900)
                    reveal(card().card)
                    page.context_drawer.grab().save(str(output / '09-card-3d.png'))
                    for_export('matte-space')

            # ---- 5. back
            while page.undo_stack.index() > first:
                page.undo_stack.undo()
            settle(800)
            now = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            note('every step undone: the project is as it was opened', now == opened_as)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['steps']) and not result['errors'] and all(step['ok'] for step in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
