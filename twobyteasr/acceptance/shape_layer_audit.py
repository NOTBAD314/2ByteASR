"""Real-window check: shape layers, the 形状 card and its pen, path keys, trim and speed (2026-12-10, M1).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=shape-layers`` (isolated data, started by
``scripts/verify_shape_layers_headed.py``). The project holds one 1080p test video on V1.

1. A shape layer comes from the media pool's 「新建 → 形状图层 → 矩形」 action; selected, the 视频 tool
   panel shows the 形状 card with one shape (pictures in a dark and a light theme), and mpv shows the
   red rectangle over the video.
2. M1-2: the layer takes, one at a time (each undone before the next), a transform, the multiply
   blend, a cutout object mask, a parent (V1, which then moves), 3D (turned about Y) and nesting.
3. M1-3: 钢笔路径 drawn on the picture (four corners, one pulled smooth vertex, closed on the first),
   one handle Alt-dragged, a vertex added on a line, the chosen vertex removed with Backspace, and
   设为第一个点; the stored path is checked after each. Esc goes to 选择 (the tool column and the hint
   bar on the picture), a second Esc to 图层.
4. Path keys at two playheads (the moment between shows the in-between shape), then 修剪结束 keyed
   0 % → 100 % (the stroke draws itself on).
5. M1-10: 30 steps of a handle drag timed from the mouse event to the end of the composition, and 6 s
   of 1080p playback with an animated shape layer (the GUI thread's gaps, the stall watchdog, the
   compositor's and mpv's frame counters), next to the same 6 s without it.

Every picture the headed script compares with the film export is taken with nothing selected and
kept with a copy of the project as it was (``*-project.json``, media copied out of the isolated data
folder, which is deleted when the app ends). The pointer is not moved: mouse events go to the canvas
widget, keys through QTest (with the shortcut-override step a real key press takes).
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
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    keep = Path(spec['keep'])
    (keep / 'media').mkdir(parents=True, exist_ok=True)
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots={}, exports=[], timing={})
    page = None
    state = dict(track=None, clip=None)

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
        return page.shape_card

    def editor():
        return page.shape_card.editor

    def find_clip(clip_id):
        return next(((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id),
                    (None, None))

    def shape_clip():
        return find_clip(state['clip'])[1]

    def end_tools():
        """Esc until the picture is back to 图层 (Esc goes to 选择 first, then to 图层)."""
        for _ in range(3):
            if editor().tool == 'layer':
                break
            QTest.keyClick(scene(), Qt.Key.Key_Escape)
            settle(250)

    def tag_names():
        """The shapes of the layer as the card's tags show them."""
        return [chip.text() for chip in card().tags if chip.isVisible()]

    def select_shape():
        track, clip = find_clip(state['clip'])
        page._video_clip_selected(track.id, clip.id)
        settle(400)

    def layer():
        return card().stored_layer()

    def sync():
        page._refresh_video_transform_panel()
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        settle(300)

    def seek(ms):
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)
        card().refresh()
        settle(200)

    def at(x, y):
        """Layer pixels of the shape layer to the compositor's widget pixels."""
        return QPointF(*editor()._space().screen(x, y))

    def canvas_click(point, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, point, **options)
        mouse(scene(), QEvent.Type.MouseButtonRelease, point, **options)
        settle(250)

    def canvas_drag(start, end, steps=6, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, start, **options)
        for step in range(1, steps + 1):
            mouse(scene(), QEvent.Type.MouseMove, start + (end - start) * (step / steps), **options)
            settle(40)
        mouse(scene(), QEvent.Type.MouseButtonRelease, end, **options)
        settle(350)

    def reveal(widget):
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, widget.mapTo(area.widget(), QPoint(0, 0)).y() - 6))
        settle(300)

    def card_shot(name):
        reveal(card().card)
        settle(300)
        card().card.grab().save(str(output / f'{name}.png'))
        result['shots'][name] = dict(card=[card().card.width(), card().card.height()], panel=page.context_panel.width())

    def preview(name):
        settle(900)
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(1500, until=path.is_file)
        result['shots'][name] = dict(canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()],
                                     at_ms=int(page.timeline.playhead_ms))
        return path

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

    def for_export(name, kind='shape'):
        """mpv's picture with nothing selected, and the project as it is, for the export to draw."""
        track, item = page._selected_video_clip()
        scene().set_selected_clip('')
        settle(400)
        preview(f'{name}-preview')
        snapshot = relocate(page.project.to_dict())
        (output / f'{name}-project.json').write_text(json.dumps(snapshot, ensure_ascii=False, default=str), 'utf-8')
        result['exports'].append(dict(name=name, kind=kind, at_ms=int(page.timeline.playhead_ms),
                                      project=f'{name}-project.json', shown=f'{name}-preview.png',
                                      canvas=[*scene().geometry().getRect(), page.video.devicePixelRatioF()]))
        if track is not None and item is not None:
            page._video_clip_selected(track.id, item.id)
            settle(400)

    def back_to(index):
        while page.undo_stack.index() > index:
            page.undo_stack.undo()
            settle(150)
        sync()

    def outline(path, per_segment):
        from ..timeline import content_shapes as cs
        rows = []
        for index in range(cs.segment_count(path)):
            curve = cs._segment(path['pts'], index, path['closed'])
            rows.extend(cs.cubic_point(curve, step / per_segment) for step in range(per_segment + 1))
        return rows

    def outline_gap(new, old):
        """Largest distance (layer px) from a point of one outline to the other's polyline, both ways."""
        import numpy as np

        def one_way(a, b):
            points, line = np.array(outline(a, 96)), np.array(outline(b, 1500))
            begin, step = line[:-1], line[1:] - line[:-1]
            reach = np.maximum((step ** 2).sum(axis=1), 1e-12)
            worst = 0.
            for chunk in np.array_split(points, max(1, len(points) // 32)):
                offset = chunk[:, None, :] - begin[None, :, :]
                t = np.clip((offset * step[None]).sum(axis=2) / reach[None], 0, 1)
                nearest = np.sqrt(((offset - t[..., None] * step[None]) ** 2).sum(axis=2)).min(axis=1)
                worst = max(worst, float(nearest.max()))
            return worst
        return max(one_way(new, old), one_way(old, new))

    def is_corner(row):
        return all(abs(row[i] - row[i % 2]) < 1e-6 for i in range(2, 6))

    def pen_item():
        items = layer()['doc']['items']
        return items[card().item_index] if 0 <= card().item_index < len(items) else None

    def pen_path():
        item = pen_item()
        return item['paths'][0] if item and item['paths'] else None

    def stats(values):
        shown = sorted(value for value in values if value is not None)
        if not shown:
            return dict(n=0)
        pick = lambda q: shown[min(len(shown) - 1, max(0, math.ceil(q * len(shown)) - 1))]  # noqa: E731
        return dict(n=len(shown), median=round(statistics.median(shown), 2), p90=round(pick(.9), 2),
                    p99=round(pick(.99), 2), worst=round(shown[-1], 2))

    def timed_drag(start, step, count=30, name=None):
        """Each step of a drag: from the mouse event to the end of the composition the player is given."""
        from ..playback import content_layer
        target = scene()
        renders, kernel, handled = [], [], []
        render, draw = target._render_composition, content_layer._render

        def counted():
            render()
            renders.append(time.perf_counter())

        def drawn(shapes, source_ms, width, height):
            began = time.perf_counter()
            try:
                return draw(shapes, source_ms, width, height)
            finally:
                kernel.append(((time.perf_counter() - began) * 1000, width, height))

        def until_rendered(done, begin, seconds):
            end = time.monotonic() + seconds
            while len(renders) == done and time.monotonic() < end:
                app.processEvents()
            return (renders[-1] - begin) * 1000 if len(renders) > done else None
        target._render_composition, content_layer._render = counted, drawn
        try:
            mouse(target, QEvent.Type.MouseButtonPress, start)
            settle(100)
            frames = []
            sampler = GuiSampler() if name and spec.get('sample_gui') else None
            for index in range(1, count + 1):
                done, begin = len(renders), time.perf_counter()
                mouse(target, QEvent.Type.MouseMove, start + step * index)
                handled.append((time.perf_counter() - begin) * 1000)
                frames.append(until_rendered(done, begin, .5))
            if sampler is not None:
                sampler.stop(output / f'{name}-gui-samples.json')
            done, begin = len(renders), time.perf_counter()
            mouse(target, QEvent.Type.MouseButtonRelease, start + step * count)
            released = until_rendered(done, begin, 1.5)
        finally:
            del target._render_composition
            content_layer._render = draw
        settle(300)
        shown = frames[2:]
        return dict(steps=len(frames), missed=sum(frame is None for frame in frames), to_composed_ms=stats(shown),
                    event_handler_ms=stats(handled[2:]), kernel_ms=stats([row[0] for row in kernel]),
                    kernel_draws=len(kernel), kernel_size=list(kernel[-1][1:]) if kernel else None,
                    after_release_ms=None if released is None else round(released, 1))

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
        page._toggle_playback()
        going = settle(8000, until=lambda: not page.video._paused and now_ms() > start_ms + 150)
        loop = QEventLoop()
        for index, at_s in enumerate(shots):
            QTimer.singleShot(int(at_s * 1000), lambda index=index: controller.screenshot_to_file(
                str(output / f'{name}-{index}.png'), mode='window', fast=True))
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        began, media_began = time.perf_counter(), now_ms()
        sampler = GuiSampler() if spec.get('sample_gui') else None
        timer.start()
        loop.exec()
        timer.stop()
        if sampler is not None:
            sampler.stop(output / f'{name}-gui-samples.json')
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
        return dict(started=going, wall_s=round(wall, 2), media_s=round((media_ended - media_began) / 1000, 2),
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

    class GuiSampler:
        """Where the GUI thread is in Python, every 2 ms, while it plays: the most frequent stacks
        (``sample_gui`` in the cases: ``TWOBYTEASR_SHAPE_AUDIT_SAMPLE=1`` for the headed script; a diagnostic, not part of the verdict)."""

        def __init__(self):
            import threading
            self.thread_id = threading.main_thread().ident
            self.counts, self.total, self.running = {}, 0, True
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()

        def _run(self):
            while self.running:
                frame = sys._current_frames().get(self.thread_id)
                stack = []
                while frame is not None and len(stack) < 8:
                    code = frame.f_code
                    stack.append(f'{Path(code.co_filename).name}:{frame.f_lineno} {code.co_name}')
                    frame = frame.f_back
                key = ' < '.join(stack)
                self.counts[key] = self.counts.get(key, 0) + 1
                self.total += 1
                time.sleep(.002)

        def stop(self, path):
            self.running = False
            self.worker.join(1.)
            rows = sorted(self.counts.items(), key=lambda row: -row[1])[:40]
            # .json: the headed script copies only .json and .png out of the run's folder
            path.write_text(json.dumps(dict(samples=self.total, stacks=[
                [count, round(count / max(1, self.total), 4), key] for key, count in rows]), ensure_ascii=False, indent=1),
                encoding='utf-8')

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..i18n import tr
            from ..timeline import content_shapes as cs
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active
                            and studio()._readiness.ready)
            if not opened:
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            apply_theme('plum', app)
            settle(2500)
            page.project.video_tracks[0].locked = False
            for ms in spec['plain_ms']:
                seek(ms)
                preview(f'00-plain-{ms}')

            # ---- 1. 新建 → 形状图层 → 矩形, through the media pool's own menu
            seek(0)
            before = {clip.id for track in page.project.video_tracks for clip in track.clips}
            panel = page.media_pool_panel
            menu = panel.build_context_menu()
            new = next(action.menu() for action in menu.actions() if action.menu() is not None and action.menu().title() == tr('新建'))
            shapes = next(action.menu() for action in new.actions() if action.menu() is not None and action.menu().title() == tr('形状图层'))
            rect_action = next(action for action in shapes.actions() if action.text() == tr('矩形'))
            labels = [action.text() for action in shapes.actions()]
            steps = page.undo_stack.index()
            rect_action.trigger()
            menu.deleteLater()
            settle(1500)
            added = [(track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id not in before]
            if len(added) != 1:
                raise RuntimeError(f'the menu added {len(added)} clips')
            track, clip = added[0]
            state.update(track=track.id, clip=clip.id)
            value = (clip.effects or {}).get(cs.KEY) or {}
            asset = next(a for a in page.project.media_pool if a.asset_id == clip.asset_id)
            note('新建 → 形状图层 → 矩形 adds one clip with a shape document (one undo step)',
                 len(value.get('doc', {}).get('items', ())) == 1 and value['doc']['items'][0]['paths'][0]['type'] == 'rect'
                 and page.undo_stack.index() == steps + 1 and (asset.video_metadata.get('generator') or {}).get('kind') == 'shape',
                 menu=labels, track=getattr(track, 'name', '') or track.id, span=[clip.timeline_in_ms, clip.timeline_out_ms],
                 size=value.get('doc', {}).get('size'), item=value.get('doc', {}).get('items', [None])[0])
            select_shape()
            from ..studio.tool_panel_pages import show_tool_panel
            show_tool_panel(page, 'video')
            settle(800)
            seek(spec['at_ms'])
            reveal(card().card)
            settle(600)
            window.grab().save(str(output / '01-window.png'))
            card_shot('01-card-plum')
            note('the 视频 panel shows the 形状 card with one shape (矩形 1, its geometry rows shown, the 图层 tool on)',
                 card().card.isVisible() and tag_names() == ['矩形 1'] and card().tags[0].isChecked()
                 and card().spins['w'].parentWidget().isVisible() and editor().tool == 'layer',
                 summary=card().card.summary.text(), items=tag_names(),
                 crop_card=page.layer_cards.crop_card.isVisible(), geometry={k: card().spins[k].value() for k in ('cx', 'cy', 'w', 'h')})
            from ..studio.shape_card_widgets import look

            def row_colours():
                sheet = card().spins['w'].styleSheet()            # the number on the drawing
                return dict(value_box_is_theme=f'color: {look().tx};' in sheet and 'background: transparent' in sheet,
                            theme_text=look().tx, label_fill=look().label)
            plum_rows = row_colours()
            # R1-1..R1-3: the three pages and the stroke popover, in each theme
            def pages_and_popover(theme):
                for index, name in ((1, 'style'), (2, 'motion')):
                    card().tabs[index].click()
                    settle(300)
                    card_shot(f'01-card-{name}-{theme}')
                card().tabs[1].click()
                settle(200)
                popover = card().open_popover('stroke')
                settle(500)
                popover.grab().save(str(output / f'01-popover-stroke-{theme}.png'))
                shown = popover.isVisible()
                popover.hide()
                card().tabs[0].click()
                settle(300)
                return shown
            plum_popover = pages_and_popover('plum')
            apply_theme('warm', app)
            settle(1500)
            card_shot('01-card-warm')
            warm_popover = pages_and_popover('warm')
            note('the card\'s 样式 / 动画 pages and the stroke popover show in both themes (pictures 01-card-*, 01-popover-*)',
                 plum_popover and warm_popover)
            window.grab().save(str(output / '01-window-warm.png'))
            warm_rows = row_colours()
            note('after a theme change (plum → warm) the 形状 card\'s number fields take the new theme\'s colours',
                 plum_rows['value_box_is_theme'] and warm_rows['value_box_is_theme']
                 and plum_rows['theme_text'] != warm_rows['theme_text'] and plum_rows['label_fill'] != warm_rows['label_fill'],
                 plum=plum_rows, warm=warm_rows)
            apply_theme('plum', app)
            settle(1200)
            for_export('01-rect')

            # ---- 2. M1-2: the shape layer behaves like any layer
            base_index = page.undo_stack.index()
            ms = spec['at_ms']
            # (a) transform
            try:
                select_shape()
                values = page._video_transform_values_from_controls()
                values.update(position_x=.36, position_y=.42, scale_x=.55, scale_y=.55, rotation=25.)
                page._video_transform_committed(state['track'], state['clip'], values)
                settle(800)
                t = shape_clip().transform
                note('M1-2 (a) transform: position, scale and rotation stored on the shape clip',
                     abs(t.position_x - .36) < 1e-6 and abs(t.scale_x - .55) < 1e-6 and abs(t.rotation - 25.) < 1e-6,
                     transform=dict(position_x=t.position_x, position_y=t.position_y, scale_x=t.scale_x, scale_y=t.scale_y,
                                    rotation=t.rotation))
                for_export('02a-transform')
            except Exception:  # noqa: BLE001
                result['errors'].append('2a ' + traceback.format_exc())
            back_to(base_index)
            # (b) blend
            try:
                select_shape()
                index = page.video_blend_mode.findData('multiply')
                page.video_blend_mode.setCurrentIndex(index)
                page.video_blend_mode.activated.emit(index)
                settle(800)
                note('M1-2 (b) blend mode 正片叠底 (multiply) stored, the shape document kept',
                     (shape_clip().effects or {}).get('blendMode') == 'multiply' and cs.has_shapes(shape_clip().effects),
                     blend=(shape_clip().effects or {}).get('blendMode'), label=page.video_blend_mode.currentText())
                for_export('02b-blend')
            except Exception:  # noqa: BLE001
                result['errors'].append('2b ' + traceback.format_exc())
            back_to(base_index)
            # (c) object mask: a still cutout keeping the left half of the layer's picture
            try:
                from dataclasses import replace
                from ..timeline.object_masks import ObjectMask, Shape, mask_command
                select_shape()
                mask = replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .5, 1.)), 5000), use='cutout')
                page.undo_stack.push(mask_command(page.project, state['track'], state['clip'], mask.id, mask, '对象蒙版'))
                sync()
                settle(1500)
                stored = (shape_clip().effects or {}).get('object_masks') or []
                note('M1-2 (c) object mask (cutout, left half) stored with the undo command the mask tool uses',
                     len(stored) == 1 and stored[0].get('use') == 'cutout' and cs.has_shapes(shape_clip().effects),
                     mask={k: stored[0].get(k) for k in ('use', 'start_ms', 'end_ms')} if stored else None)
                for_export('02c-mask')
            except Exception:  # noqa: BLE001
                result['errors'].append('2c ' + traceback.format_exc())
            back_to(base_index)
            # (d) parent: the shape hangs on V1, then V1 is scaled, turned and moved
            try:
                select_shape()
                v1_track = page.project.video_tracks[0]
                bound = page.parent_card.bind(v1_track.clips[0].id)
                settle(500)
                ref = (shape_clip().effects or {}).get('parentRef') or {}
                page._video_clip_selected(v1_track.id, v1_track.clips[0].id)
                settle(400)
                values = page._video_transform_values_from_controls()
                values.update(position_x=.42, position_y=.55, scale_x=.7, scale_y=.7, rotation=12.)
                page._video_transform_committed(v1_track.id, v1_track.clips[0].id, values)
                settle(900)
                select_shape()
                v1 = page.project.video_tracks[0].clips[0]
                own = shape_clip().transform
                note('M1-2 (d) parent: the shape is bound to V1 (父级), V1 moves, the shape keeps its own values',
                     bound and ref.get('clip_id') == v1.id and abs(own.scale_x - 1.) < 1e-6 and abs(own.rotation) < 1e-6
                     and abs(v1.transform.scale_x - .7) < 1e-6,
                     parent_ref=ref, v1=dict(position_x=v1.transform.position_x, scale_x=v1.transform.scale_x,
                                             rotation=v1.transform.rotation))
                for_export('02d-parent')
            except Exception:  # noqa: BLE001
                result['errors'].append('2d ' + traceback.format_exc())
            back_to(base_index)
            # (e) 3D: the switch on, then turned 40° about Y and 15° about X
            try:
                from ..studio import space_ui
                from ..timeline import layer3d
                select_shape()
                switched = space_ui.set_layer_3d(page, True)
                settle(500)
                space_ui.commit_space(page, state['track'], state['clip'], {'rotation_y': 40., 'rotation_x': 15.})
                settle(900)
                raw = (shape_clip().effects or {}).get(layer3d.KEY) or {}
                note('M1-2 (e) 3D on, turned 40° about Y and 15° about X (the 变换 card\'s 3D switch and rows)',
                     switched and layer3d.enabled(shape_clip().effects) and abs(float(raw.get('rotation_y', 0)) - 40.) < 1e-6,
                     layer3d=raw, switch=page.space_rows.switch.isChecked())
                for_export('02e-3d')
            except Exception:  # noqa: BLE001
                result['errors'].append('2e ' + traceback.format_exc())
            back_to(base_index)
            # (f) nest: the shape clip becomes a 嵌套序列 clip whose picture shows the shape
            try:
                from ..studio.nested_sequence_ui import nest_selection
                from ..timeline import nested_sequences as nests
                select_shape()
                began = time.perf_counter()
                info = nest_selection(page, {state['clip']})
                took = time.perf_counter() - began
                settle(1500)
                host = find_clip(info['clip_id'])[1] if info else None
                record = nests.record_of(page.project, info['sequence_id']) if info else None
                inner = [c for row in (record or {}).get('video_tracks', ()) for c in row.get('clips', ())]
                note('M1-2 (f) nest: one 嵌套序列 clip replaces the shape clip, the nest holds it with its document',
                     host is not None and nests.nest_id(host.effects) == info['sequence_id'] and find_clip(state['clip'])[1] is None
                     and len(inner) == 1 and cs.has_shapes(inner[0].get('effects') or {}),
                     render_s=round(took, 1), host=dict(id=host.id, effects=host.effects) if host else None,
                     render=(record or {}).get('render'))
                for_export('02f-nest')
            except Exception:  # noqa: BLE001
                result['errors'].append('2f ' + traceback.format_exc())
            back_to(base_index)
            restored = shape_clip()
            effects = (restored.effects or {}) if restored is not None else {}
            note('after the six cases the shape clip is back as it was (undo)',
                 restored is not None and restored.transform.scale_x == 1. and effects.get('blendMode', 'normal') == 'normal'
                 and not effects.get('object_masks') and not effects.get('parentRef') and not effects.get('layer3d')
                 and page.project.video_tracks[0].clips[0].transform.scale_x == 1.,
                 effects=sorted(effects))

            # ---- 3. M1-3: the pen in the real window
            try:
                select_shape()
                seek(spec['at_ms'])
                reveal(card().card)
                steps = page.undo_stack.index()
                card().add_item('path')
                settle(500)
                note('添加 → 钢笔路径 turns the pen on and hands the keyboard to the picture (nothing stored yet)',
                     editor().active and editor().tool == 'pen' and scene()._crop_editing() is editor()
                     and QApplication.focusWidget() is scene() and page.undo_stack.index() == steps
                     and len(layer()['doc']['items']) == 1, hint=editor().hint(), focus=type(QApplication.focusWidget()).__name__)
                points = [(300., 200.), (800., 170.), (980., 520.), (700., 900.), (250., 800.)]
                pulled = (1080., 640.)
                coach = editor().tools.coach
                coach_seen = [coach.isVisible() and coach.now() == 0 and coach.uses == 0]
                canvas_click(at(*points[0]))
                coach_seen.append(coach.isVisible() and coach.done == (True, False))
                canvas_click(at(*points[1]))
                canvas_drag(at(*points[2]), at(*pulled))                 # press and drag: a smooth vertex
                coach_seen.append(coach.isVisible() and coach.done == (True, True))
                canvas_click(at(*points[3]))
                mouse(scene(), QEvent.Type.MouseMove, at(330, 870), button=Qt.MouseButton.NoButton)
                settle(300)
                preview('03a-pen-drawing-mpv')
                window.grab().save(str(output / '03a-pen-drawing-window.png'))
                column = editor().tools.column.geometry()
                note('R2-3: the pen\'s first-time bubble at the lower left beside the tool column: 3 steps, step 1 ticked '
                     'after the first click, step 2 after the drag (picture 03a)',
                     all(coach_seen) and coach.geometry().left() >= column.right()
                     and coach.geometry().bottom() > scene().height() * .6, seen=coach_seen,
                     coach=list(coach.geometry().getRect()), column=list(column.getRect()))
                path = pen_path()
                note('four vertices down while drawing: a pen path in a new shape, each vertex after the first one undo step',
                     path is not None and len(path['pts']) == 4 and not path['closed'] and editor().drawing
                     and len(layer()['doc']['items']) == 2 and page.undo_stack.index() == steps + 3,
                     pts=[row[:2] for row in path['pts']] if path else None, undo_steps=page.undo_stack.index() - steps)
                canvas_click(at(*points[4]))
                canvas_click(at(*points[0]))                             # the first vertex closes it
                path, item = pen_path(), pen_item()
                row = path['pts'][2]
                mirrored = abs(row[2] - (2 * row[0] - row[4])) < 1e-3 and abs(row[3] - (2 * row[1] - row[5])) < 1e-3
                note('closed on the first vertex: 5 vertices, 4 corners, the pulled one smooth with mirrored handles, filled',
                     path['closed'] and len(path['pts']) == 5 and not is_corner(row) and mirrored
                     and sum(is_corner(r) for r in path['pts']) == 4 and item['fill']['on'] and not item['stroke']['on']
                     and not editor().drawing and page.undo_stack.index() == steps + 5,
                     pts=path['pts'], fill=item['fill'], stroke_on=item['stroke']['on'], undo_steps=page.undo_stack.index() - steps)
                from ..studio.shape_canvas_tools import coach_state
                note('R2-3: the closed path counts as the first of three times; the bubble goes until the next new path',
                     coach_state()[0] == 1 and not coach.isVisible(), state=list(coach_state()))
                window.grab().save(str(output / '03b-pen-closed-window.png'))
                preview('03b-pen-closed-mpv')
                # Alt-drag the smooth vertex's incoming handle: only that handle moves.
                canvas_click(at(*points[2]))
                chosen = editor().selected_vertex()
                before = list(pen_path()['pts'][2])
                grip = at(before[2], before[3])
                steps = page.undo_stack.index()
                canvas_drag(grip, grip + QPointF(-40, 50), modifiers=Qt.KeyboardModifier.AltModifier)
                after = list(pen_path()['pts'][2])
                expected = editor()._space().layer(grip.x() - 40, grip.y() + 50)
                ax, ay = after[2] - after[0], after[3] - after[1]
                bx, by = after[4] - after[0], after[5] - after[1]
                note('Alt-drag of one handle moves only that handle (the pair is broken); one undo step',
                     chosen == (0, 2) and after[4:6] == before[4:6] and abs(after[2] - expected[0]) < .05
                     and abs(after[3] - expected[1]) < .05 and abs(ax * by - ay * bx) > 1. and page.undo_stack.index() == steps + 1,
                     before=before, after=after, chosen=chosen)
                # A click on a line adds a vertex there without changing the outline.
                shown = pen_path()
                curve = cs._segment(shown['pts'], 0, True)
                spot = at(*cs.cubic_point(curve, .5)) + QPointF(1.5, 1.5)
                steps = page.undo_stack.index()
                canvas_click(spot)
                inserted = pen_path()
                gap = outline_gap(inserted, shown)
                note('a click on a line adds a vertex there; the outline stays (one undo step, the new vertex chosen)',
                     len(inserted['pts']) == 6 and gap < .05 and editor().selected_vertex() == (0, 1)
                     and page.undo_stack.index() == steps + 1, outline_gap_px=round(gap, 4), new_vertex=inserted['pts'][1])
                window.grab().save(str(output / '03c-pen-inserted-window.png'))
                # Backspace on the chosen vertex removes it.
                steps = page.undo_stack.index()
                QTest.keyClick(scene(), Qt.Key.Key_Backspace)
                settle(400)
                removed = pen_path()
                same = len(removed['pts']) == 5 and all(abs(a - b) < 1e-3 for r1, r2 in zip(removed['pts'], shown['pts'])
                                                        for a, b in zip(r1, r2))
                note('Backspace removes the chosen vertex: the path is the one before the click on the line (one undo step)',
                     same and page.undo_stack.index() == steps + 1 and editor().selected_vertex() is None, pts=len(removed['pts']))
                # 设为第一个点 on the chosen vertex.
                canvas_click(at(*removed['pts'][3][:2]))
                chosen = editor().selected_vertex()
                enabled = card().first_button.isEnabled()
                steps = page.undo_stack.index()
                card()._set_first()
                settle(400)
                first = pen_path()
                note('设为第一个点: vertex 3 becomes vertex 0, the order goes round, nothing else changes (one undo step)',
                     chosen == (0, 3) and enabled and first['closed'] and len(first['pts']) == 5
                     and first['pts'][0] == removed['pts'][3] and first['pts'] == removed['pts'][3:] + removed['pts'][:3]
                     and editor().selected_vertex() == (0, 0) and page.undo_stack.index() == steps + 1,
                     first=first['pts'][0], button_enabled=enabled)
                card()._style('fill', 'color', '#2f7de1')                # the pen shape in blue, over the red rectangle
                settle(500)
                window.grab().save(str(output / '03d-pen-final-window.png'))
                preview('03d-pen-final-mpv')
                card_shot('03d-card-pen')
                QTest.keyClick(scene(), Qt.Key.Key_Escape)
                settle(500)
                tools = editor().tools
                note('Esc goes from 钢笔 to 选择: the tool column on the left with 选择 lit, the hint bar on top, the points of the path',
                     editor().active and editor().tool == 'select' and tools.column.isVisible() and tools.hint.isVisible()
                     and tools.hint.title == '选择' and len(tag_names()) == 2,
                     column=tools.column.geometry().getRect(), hint=[tools.hint.title, tools.hint.text],
                     published=[tools.column.published, tools.hint.published])
                window.grab().save(str(output / '03e-select-window.png'))
                preview('03e-select-mpv')
                QTest.keyClick(scene(), Qt.Key.Key_Escape)
                settle(500)
                note('a second Esc goes to 图层 (the transform box); the column stays, the hint bar goes; the card shows two shapes',
                     not editor().active and editor().tool == 'layer' and tools.column.isVisible() and not tools.hint.isVisible()
                     and len(tag_names()) == 2, items=tag_names(),
                     item=pen_item())
                for_export('03-pen')
            except Exception:  # noqa: BLE001
                result['errors'].append('3 ' + traceback.format_exc())

            # ---- 3b. R1-4..R1-7: the 选择 tool's handles, a drawing tool and the pen's cursor marks
            try:
                from ..studio.shape_canvas_geometry import box_of, box_spot, radius_spot
                select_shape()
                seek(spec['at_ms'])
                reveal(card().card)
                end_tools()
                QTest.mouseClick(card().tags[0], Qt.MouseButton.LeftButton)      # the rectangle's tag
                settle(600)
                tools = editor().tools
                rect = layer()['doc']['items'][0]['paths'][0]
                note('a click on a shape\'s tag picks it and turns on 选择: the column with 选择 lit and the hint bar',
                     card().item_index == 0 and editor().tool == 'select' and tools.column.isVisible() and tools.hint.isVisible(),
                     hint=[tools.hint.title, tools.hint.text], column=tools.column.geometry().getRect(), rect=rect)
                window.grab().save(str(output / '03f-select-rect-window.png'))
                preview('03f-select-rect-mpv')
                card_shot('03f-card-select')
                steps = page.undo_stack.index()
                right = at(*box_spot(box_of(rect), (1, 0)))
                timing = timed_drag(right, QPointF(4, 0))
                grown = layer()['doc']['items'][0]['paths'][0]
                timing.update(undo_steps=page.undo_stack.index() - steps, before=box_of(rect), after=box_of(grown))
                result['timing']['select_rect_handle_drag'] = timing
                note('R1-5/R1-9: dragging the rectangle\'s right handle widens it from the left side, each step composed '
                     'within about 10 ms (median), one undo step',
                     timing['missed'] == 0 and timing['to_composed_ms'].get('median', 1e9) <= 10.5 and timing['undo_steps'] == 1
                     and grown['w'] > rect['w'] + 20 and abs((grown['cx'] - grown['w'] / 2) - (rect['cx'] - rect['w'] / 2)) < 1.,
                     **timing)
                dot = radius_spot(grown, (-1, -1), editor()._space())
                steps = page.undo_stack.index()
                if dot is not None:
                    canvas_drag(at(*dot), at(dot[0] + 40, dot[1] + 40))
                rounded = layer()['doc']['items'][0]['paths'][0]
                note('R1-5: dragging a yellow corner dot inward rounds the corners (one undo step)',
                     dot is not None and rounded['r'] > grown['r'] + 10 and page.undo_stack.index() == steps + 1,
                     r=[grown['r'], rounded['r']], dot=dot)
                window.grab().save(str(output / '03g-radius-window.png'))
                preview('03g-radius-mpv')
                focused = QApplication.focusWidget() is scene()
                before_key = page.undo_stack.index()
                QTest.keyClick(scene(), Qt.Key.Key_M)                    # not 添加标记 (M) while a shape tool is on
                settle(300)
                picked = editor().tool
                key_steps = page.undo_stack.index() - before_key
                steps = page.undo_stack.index()
                canvas_drag(at(1500., 800.), at(1850., 1030.))          # below the widened rectangle
                items = layer()['doc']['items']
                drawn = items[-1]['paths'][0]
                note('R1-4/R1-7: M picks 矩形; a drag draws a new rectangle on top (one undo step), then 选择 is back with it chosen',
                     picked == 'rect' and focused and key_steps == 0 and len(items) == 3 and drawn['type'] == 'rect'
                     and editor().tool == 'select'
                     and card().item_index == 2 and page.undo_stack.index() == steps + 1
                     and abs(drawn['w'] - 350.) < 2. and abs(drawn['h'] - 230.) < 2., drawn=drawn, tags=tag_names(),
                     focused=focused, key_steps=key_steps)
                window.grab().save(str(output / '03h-drawn-window.png'))
                preview('03h-drawn-mpv')
                QTest.mouseClick(card().tags[1], Qt.MouseButton.LeftButton)      # the pen shape
                settle(400)
                QTest.keyClick(scene(), Qt.Key.Key_P)
                settle(300)
                mask_on = page.object_mask_button.isChecked()
                # A real key press goes through the window's native shortcut filter first: P is the object
                # mask tool's key there, and the shape tools must keep it (``picture_editor_owns``).
                native = page._dispatch_shortcut_key('P', timestamp=0, native=True)
                path = pen_path()
                a, b = path['pts'][0], path['pts'][1]
                middle = at((a[0] + 3 * a[4] + 3 * b[2] + b[0]) / 8, (a[1] + 3 * a[5] + 3 * b[3] + b[1]) / 8)    # segment 0 at t = ½
                mouse(scene(), QEvent.Type.MouseMove, middle, button=Qt.MouseButton.NoButton)
                settle(300)
                on_line = editor().cursor_badge
                mouse(scene(), QEvent.Type.MouseMove, at(*a[:2]), button=Qt.MouseButton.NoButton)
                settle(300)
                on_vertex = editor().cursor_badge
                note('R1-6: with 钢笔, the cursor says what a click does (+ on a line); the hint bar names the tool',
                     editor().tool == 'pen' and on_line == 'add' and on_vertex in ('', None) and tools.hint.title == '钢笔'
                     and not mask_on and not native and not page.object_mask_button.isChecked(),
                     on_line=on_line, on_vertex=on_vertex, hint=[tools.hint.title, tools.hint.text], mask_on=mask_on,
                     native_dispatch=native, focus=type(QApplication.focusWidget()).__name__)
                preview('03i-pen-hover-mpv')
                for _ in range(3):                                      # the drawn rectangle, the corners, the width
                    page.undo_stack.undo()
                settle(400)
                end_tools()
                note('undo takes the three edits back; Esc twice is 图层 again', len(layer()['doc']['items']) == 2
                     and editor().tool == 'layer', tags=tag_names())
            except Exception:  # noqa: BLE001
                result['errors'].append('3b ' + traceback.format_exc())

            # ---- 4. path keys at two playheads, then 修剪结束 keyed 0 % → 100 %
            try:
                first_ms, second_ms, middle_ms = spec['path_key_ms']
                select_shape()
                card().item_index = 1
                seek(first_ms)
                editor().start()
                settle(300)
                card().path_key.click()
                settle(400)
                keys = pen_path().get('keys') or []
                note('◆ 路径 at the first playhead: one path key', [row[0] for row in keys] == [first_ms] and card().path_key.state == 'on',
                     keys=[row[0] for row in keys])
                at_first = [list(row) for row in pen_path()['pts']]
                seek(second_ms)
                vertex = at_first[1]
                steps = page.undo_stack.index()
                canvas_drag(at(*vertex[:2]), at(vertex[0] + 260, vertex[1] + 160))
                keys = pen_path().get('keys') or []
                moved = keys[-1][1]['pts'][1] if len(keys) == 2 else None
                note('dragging a vertex at the second playhead makes the second path key (one undo step)',
                     [row[0] for row in keys] == [first_ms, second_ms] and moved is not None
                     and abs(moved[0] - vertex[0] - 260) < 1.5 and abs(moved[1] - vertex[1] - 160) < 1.5
                     and keys[0][1]['pts'][1][:2] == vertex[:2] and page.undo_stack.index() == steps + 1,
                     keys=[[row[0], row[1]['pts'][1][:2]] for row in keys])
                window.grab().save(str(output / '04a-pathkey-second-window.png'))
                seek(middle_ms)
                sampled = editor().pens.get(0, {}).get('pts', [[0] * 6] * 2)[1]
                fraction = (middle_ms - first_ms) / (second_ms - first_ms)
                want = [vertex[0] + 260 * fraction, vertex[1] + 160 * fraction]
                note('between the keys the pen shows the in-between path (linear: the vertex part-way)',
                     abs(sampled[0] - want[0]) < 1.5 and abs(sampled[1] - want[1]) < 1.5, shown=sampled[:2], expected=want)
                end_tools()
                settle(400)
                for ms in (first_ms, second_ms):
                    seek(ms)
                    scene().set_selected_clip('')
                    preview(f'04-pathkey-{ms}-preview')
                    select_shape()
                seek(middle_ms)
                for_export(f'04-pathkey-{middle_ms}')
                # 修剪结束: stroke on, fill off, keyed 0 % at the start and 100 % at the end
                select_shape()
                card().item_index = 1
                card().refresh()
                card().fill_on.setChecked(False)
                settle(300)
                card().stroke_on.setChecked(True)
                settle(300)
                width = card().spins['stroke.width']
                width.setValue(18)
                width.editingFinished.emit()
                settle(300)
                trim_start, trim_end = spec['trim_ms']
                seek(trim_start)
                card().keys['trim.end'].click()
                settle(300)
                spin = card().spins['trim.end']
                spin.setValue(0)
                spin.editingFinished.emit()
                settle(300)
                seek(trim_end)
                spin.setValue(100)
                spin.editingFinished.emit()
                settle(400)
                item = pen_item()
                keys = item['keys'].get('trim.end') or []
                note('◆ on 修剪结束 at two playheads: 0 % then 100 % (the stroke draws on between them)',
                     [[row[0], round(row[1], 4)] for row in keys] == [[trim_start, 0.], [trim_end, 1.]]
                     and item['stroke']['on'] and not item['fill']['on'] and abs(item['stroke']['width'] - 18) < 1e-6,
                     keys=keys, stroke=item['stroke'], key_lit=card().keys['trim.end'].isChecked())
                # what the card shows at the playhead (on the 修剪结束 key, past both path keys): the three states
                diamonds = dict(trim_end=card().keys['trim.end'], trim_start=card().keys['trim.start'], path_key=card().path_key)
                glyphs = {name: [box.text(), box.state] for name, box in diamonds.items()}
                note('R1-3: the diamonds say what is keyed at the playhead (◆ 修剪结束 key here; ◇ 修剪开始 not animated; '
                     '◇ 路径 animated, no key here)',
                     glyphs['trim_end'] == ['◆', 'on'] and glyphs['trim_start'] == ['◇', 'none'] and glyphs['path_key'] == ['◇', 'anim'],
                     **glyphs)
                card_shot('04-card-trim-keys')
                for ms in spec['trim_shots_ms']:
                    seek(ms)
                    for_export(f'04-trim-{ms}')
            except Exception:  # noqa: BLE001
                result['errors'].append('4 ' + traceback.format_exc())

            # ---- 4b. R2 (step 2): a look and a one-click animation on 矩形 1, preview against export
            try:
                select_shape()
                card().item_index = 0                                    # 矩形 1, the red rectangle of 01-rect
                card().refresh()
                seek(spec['at_ms'])
                steps = page.undo_stack.index()
                card().tabs[1].click()
                settle(300)
                card().look_tiles['neon'].click()
                settle(400)
                item = layer()['doc']['items'][0]
                lit = [kind for kind, tile in card().look_tiles.items() if tile.lit]
                note('R2-1: 外观预设 霓虹 on 矩形 1: one undo step, a pale blue line with a glow and no fill, only its tile lit',
                     page.undo_stack.index() == steps + 1 and not item['fill']['on'] and item['stroke']['on']
                     and item['stroke']['glow'] > 0 and lit == ['neon'], stroke=item['stroke'], lit=lit)
                card_shot('06a-card-looks')
                for_export(f'06-neon-{spec["at_ms"]}')
                select_shape()
                card().item_index = 0
                card().tabs[2].click()
                settle(300)
                start = card().source_ms()
                card().anim_tiles['draw_on'].click()
                settle(400)
                item = layer()['doc']['items'][0]
                row = card().anim_rows.get('draw_on')
                note('R2-2: 一键动画 描边画出 from the playhead: 1.2 s of 修剪结束 0 → 1 (ease-out), one undo step, its row '
                     'with the start and end times',
                     item['anims'] == [dict(kind='draw_on', start=start, end=start + 1200, curve='ease-out')]
                     and [r[:2] for r in item['keys']['trim.end']] == [[start, 0.], [start + 1200, 1.]]
                     and page.undo_stack.index() == steps + 2 and row is not None and row.isVisible()
                     and card().anim_tiles['draw_on'].lit, anims=item['anims'], keys=item['keys'],
                     row=[row.start.text(), row.end.text()] if row else None)
                card_shot('06b-card-motion')
                seek(spec['at_ms'] + 500)                                # part-way: the line half drawn, glow and all
                for_export(f'06-drawon-{spec["at_ms"] + 500}')
                select_shape()                                           # M5: 运动模糊, a drag of its slider in one step
                card().tabs[2].click()
                settle(300)
                before_blur, bar = page.undo_stack.index(), card().shutter.slider
                reveal(bar)
                end = bar.rect().center() + QPoint(bar.width(), 0)
                QTest.mousePress(bar, Qt.MouseButton.LeftButton, pos=bar.rect().center())
                for point in (end - QPoint(30, 0), end):
                    QTest.mouseMove(bar, point)
                    settle(60)
                QTest.mouseRelease(bar, Qt.MouseButton.LeftButton, pos=end)
                settle(400)
                note('M5: 运动模糊 dragged to its end is 360°, one undo step, and shows in the box beside it',
                     layer()['doc'].get('shutter') == 360 and page.undo_stack.index() == before_blur + 1
                     and card().shutter.spin.value() == 360, shutter=layer()['doc'].get('shutter'))
                card_shot('06c-card-shutter')
                for_export(f'06-shutter-{spec["at_ms"] + 500}')
                back_to(steps)
                note('R2: undo takes the look and the animation back (矩形 1 red and still again)',
                     not layer()['doc']['items'][0].get('anims') and layer()['doc']['items'][0]['fill']['on'],
                     item=layer()['doc']['items'][0])
                end_tools()
            except Exception:  # noqa: BLE001
                result['errors'].append('4b ' + traceback.format_exc())

            # ---- 5. M1-10: a handle drag, paused, and 6 s of playback
            try:
                select_shape()
                card().item_index = 1
                seek(spec['path_key_ms'][1])                             # on a path key: the drag rewrites that key
                editor().start()
                settle(400)
                path = pen_path()
                shown_pts = editor().pens[0]['pts']
                smooth = next(index for index, row in enumerate(shown_pts) if not is_corner(row))
                canvas_click(at(*shown_pts[smooth][:2]))
                row = editor().pens[0]['pts'][smooth]
                grip = at(row[4], row[5])
                hit = editor()._hit(editor()._space(), grip.x(), grip.y())
                steps = page.undo_stack.index()
                timing = timed_drag(grip, QPointF(4, 3), name='05a-drag')
                timing.update(vertex=smooth, hit=list(hit) if hit else None, undo_steps=page.undo_stack.index() - steps,
                              canvas=[scene().width(), scene().height(), page.video.devicePixelRatioF()],
                              vertices=len(path['pts']), keyed=bool(path.get('keys')))
                result['timing']['paused_handle_drag'] = timing
                composed = timing['to_composed_ms']
                note('M1-10 paused: a handle drag step is composed within about 10 ms (median) and every step shows',
                     hit is not None and hit[0] == 'handle' and timing['missed'] == 0 and composed.get('median', 1e9) <= 10.5
                     and timing['undo_steps'] == 1, **timing)
                window.grab().save(str(output / '05a-drag-window.png'))
                page.undo_stack.undo()
                end_tools()
                settle(400)
            except Exception:  # noqa: BLE001
                result['errors'].append('5a ' + traceback.format_exc())
            try:
                from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
                start_ms, seconds = spec['play_from_ms'], spec['play_s']
                scene().set_selected_clip('')
                result['timing']['playback_video_only'] = plain = playback('05b-play-video-only', start_ms, seconds)
                before = {clip.id for track in page.project.video_tracks for clip in track.clips}
                seek(0)
                page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec(
                    'shape', shape='star', width=1920, height=1080, duration_ms=spec['star_ms']), 0, ''))
                settle(800)
                star_track, star = next((t, c) for t in page.project.video_tracks for c in t.clips if c.id not in before)
                page._video_clip_selected(star_track.id, star.id)
                settle(500)
                value = cs.deep(cs.layer_of(star.effects))
                shape = value['doc']['items'][0]
                shape['fill'] = dict(shape['fill'], on=True, opacity=.55)
                shape['stroke'] = dict(shape['stroke'], on=True, width=14., color='#ffffff')
                shape['keys'] = {'trim.end': [[0, 0., 'linear'], [spec['star_ms'], 1., 'linear']]}
                written = card().write_layer(value, '形状关键帧')
                settle(600)
                animated = cs.layer_of(star.effects)
                note('a 12 s star layer (new generator) with 修剪结束 keyed 0 → 1 over the clip, above the video',
                     written and animated is not None and cs.is_animated(animated) and star.timeline_out_ms - star.timeline_in_ms == spec['star_ms'],
                     keys=animated['doc']['items'][0]['keys'] if animated else None, track=star_track.id)
                scene().set_selected_clip('')
                result['timing']['playback_shape'] = shaped = playback('05c-play-shape', start_ms, seconds)
                # Pictures while it plays, in a run of their own (a screenshot is work the measured run should not carry).
                result['timing']['playback_shape_with_screenshots'] = playback('05d-play-shape', start_ms, 4.5, shots=(1., 2.5, 4.))
                blurred = cs.deep(cs.layer_of(star.effects))
                blurred['doc']['shutter'] = 180.
                page._video_clip_selected(star_track.id, star.id)
                settle(300)
                card().write_layer(blurred, '运动模糊')
                scene().set_selected_clip('')
                settle(400)
                result['timing']['playback_shape_blurred'] = moving = playback('05e-play-blur', start_ms, seconds)
                note('M5 playback: the same with 运动模糊 at 180° keeps its speed and drops no frames',
                     moving['started'] and abs(moving['speed'] - 1.) < .05
                     and all(v == 0 for v in moving['mpv_counter_deltas'].values() if isinstance(v, (int, float))), blurred=moving)
                gaps = shaped['gui_timer_gaps_ms']
                note('M1-10 playback: 6 s of 1080p with the animated shape layer plays at speed, the GUI thread stays near '
                     'the 8 ms budget (p99 timer gap ≤ 16.7 ms) and mpv drops no frames',
                     shaped['started'] and abs(shaped['speed'] - 1.) < .05 and gaps.get('p99', 1e9) <= 16.7
                     and all(v == 0 for v in shaped['mpv_counter_deltas'].values() if isinstance(v, (int, float))),
                     shape=shaped, video_only=plain)
            except Exception:  # noqa: BLE001
                result['errors'].append('5b ' + traceback.format_exc())
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        result['passed'] = bool(result['steps']) and not result['errors'] and all(s['ok'] for s in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
