"""Real-window check: text layers, the 「文字」 card and typing on the picture (2026-12-11, motion workbench M2).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=text-layers`` (isolated data, started by
``scripts/verify_text_layers_headed.py``). The project holds one 1080p test video on V1.

1. 新建 → 文字图层 from the media pool's menu: the clip is there and selected, its card open, the placeholder
   chosen on the picture.
2. An input method composes and commits Chinese over the placeholder; then keys arrive as Windows messages
   posted to the window, so they take the page's native shortcut filter like a person's: letters are typed, and
   P, Space and Backspace do not reach the app's shortcuts. A pause makes one undo step.
3. Two characters chosen with the mouse and coloured; a look; the card's pages and popovers in two themes.
4. 逐字上浮 from the playhead, its middle moment; text on an arc; turning the title into shapes.
5. Timing: typed characters and a size drag from the event to the composed picture, and 5 s of 1080p playback
   with the animated title beside the same 5 s without it.
6. Every step undone: the project is as it was opened.

Pictures for the comparison with the film export are kept with a copy of the project, as in the M1 audit. The
pointer is not moved: mouse events go to the canvas widget, key messages to the window.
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
WORDS = '周末爬山去不去'


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QInputMethodEvent, QMouseEvent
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
        return page.text_card

    def editor():
        return page.text_card.editor

    def find_clip(clip_id):
        return next(((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id),
                    (None, None))

    def doc():
        return card().stored_layer()['doc']

    def shown_text():
        return card().layer()['doc']['text']

    def seek(ms):
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)
        card().refresh()
        settle(200)

    def caret_at(position):
        """The widget point of the middle of the caret at ``position``."""
        top, foot = card().map().caret(position)
        return editor()._space().point((top[0] + foot[0]) / 2, (top[1] + foot[1]) / 2)

    def canvas_click(point, **options):
        mouse(scene(), QEvent.Type.MouseButtonPress, point, **options)
        mouse(scene(), QEvent.Type.MouseButtonRelease, point, **options)
        settle(250)

    def canvas_drag(start, end, steps=6):
        mouse(scene(), QEvent.Type.MouseButtonPress, start)
        for step in range(1, steps + 1):
            mouse(scene(), QEvent.Type.MouseMove, start + (end - start) * (step / steps))
            settle(40)
        mouse(scene(), QEvent.Type.MouseButtonRelease, end)
        settle(350)

    def compose(unfinished='', commit=''):
        event = QInputMethodEvent(unfinished, [])
        if commit:
            event.setCommitString(commit)
        app.sendEvent(scene(), event)
        settle(60)

    def press(code):
        """A key as Windows brings it: messages in the window's queue (a private desktop has no other input)."""
        import ctypes
        handle = int(window.winId())
        scan = ctypes.windll.user32.MapVirtualKeyW(code, 0)
        ctypes.windll.user32.PostMessageW(handle, 0x0100, code, 1 | scan << 16)
        ctypes.windll.user32.PostMessageW(handle, 0x0101, code, 1 | scan << 16 | 3 << 30)
        settle(120)

    def reveal(widget):
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, widget.mapTo(area.widget(), QPoint(0, 0)).y() - 6))
        settle(300)

    def card_shot(name):
        reveal(card().card)
        settle(600)
        card().card.grab().save(str(output / f'{name}.png'))
        result['shots'][name] = dict(card=[card().card.width(), card().card.height()], ratio=card().card.devicePixelRatioF())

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

    def for_export(name):
        """mpv's picture with nothing selected, and the project as it is, for the export to draw."""
        editor().stop()
        card().flush()
        track, item = page._selected_video_clip()
        scene().set_selected_clip('')
        settle(1500)            # on a busy machine the tools column leaves the picture late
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

    def timed(events):
        """Each of ``events`` (functions) from the event to the end of the composition the player is given."""
        from ..playback import content_layer
        target = scene()
        renders, kernel, handled, shown = [], [], [], []
        render, draw = target._render_composition, content_layer._render

        def counted():
            render()
            renders.append(time.perf_counter())

        def drawn(*args):
            began = time.perf_counter()
            try:
                return draw(*args)
            finally:
                kernel.append((time.perf_counter() - began) * 1000)
        target._render_composition, content_layer._render = counted, drawn
        try:
            for event in events:
                done, began = len(renders), time.perf_counter()
                event()
                handled.append((time.perf_counter() - began) * 1000)
                end = time.monotonic() + .5
                while len(renders) == done and time.monotonic() < end:
                    app.processEvents()
                shown.append((renders[-1] - began) * 1000 if len(renders) > done else None)
                settle(30)
        finally:
            del target._render_composition
            content_layer._render = draw
        settle(300)
        return dict(events=len(shown), missed=sum(value is None for value in shown), to_composed_ms=stats(shown[2:]),
                    event_handler_ms=stats(handled[2:]), kernel_ms=stats(kernel), canvas=[target.width(), target.height(), target.devicePixelRatioF()])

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

    def run_all():
        nonlocal page
        try:
            from ..design.theme_manager import apply_theme
            from ..i18n import tr
            from ..playback import content_layer
            from ..studio import text_paths
            from ..timeline import content_shapes as cs
            from ..timeline import content_text as ct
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
                settle(60000, until=lambda: ready() or again().isVisible())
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
            result['kernel'] = str(getattr(content_layer.module('render_text'), 'TEXT_VERSION', None))
            if content_layer.module('render_text') is None:
                raise RuntimeError('the kernel has no render_text')
            for ms in spec['plain_ms']:
                seek(ms)
                preview(f'00-plain-{ms}')

            # ---- 1. 新建 → 文字图层
            seek(spec['at_ms'])
            first = page.undo_stack.index()
            opened_as = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            before = {clip.id for track in page.project.video_tracks for clip in track.clips}
            menu = page.media_pool_panel.build_context_menu()
            new = next(action.menu() for action in menu.actions() if action.menu() is not None and action.menu().title() == tr('新建'))
            action = next(action for action in new.actions() if action.text() == tr('文字图层'))
            began = time.perf_counter()
            action.trigger()
            took = (time.perf_counter() - began) * 1000
            menu.deleteLater()
            settle(1800)
            added = [(track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id not in before]
            if len(added) != 1:
                raise RuntimeError(f'the menu added {len(added)} clips')
            clip = added[0][1]
            note('新建 → 文字图层: one clip at the playhead, its card open, the placeholder chosen on the picture',
                 card().target()[1] is not None and card().target()[1].id == clip.id and card().card.isVisible()
                 and page.context_drawer.currentIndex() == page.video_transform_tab_index and editor().active and scene().hasFocus()
                 and card().selection() == (0, len(doc()['text'])) and clip.timeline_in_ms == spec['at_ms']
                 and page.undo_stack.index() == first + 1, text=doc()['text'], gui_thread_ms=round(took, 1), size=doc()['size'],
                 focus=type(QApplication.focusWidget()).__name__)
            window.grab().save(str(output / '01-window.png'))
            preview('01-placeholder-mpv')

            # ---- 2. typing
            for letters in ('z', 'zhou', 'zhoumo'):
                compose(letters)
            preview('02-composing-mpv')
            composed = card().seen_layer()['doc']['text']
            place = scene().inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
            compose(commit=WORDS)
            settle(300)
            note('an input method: the unfinished letters are in the title, the commit takes the placeholder\'s place',
                 composed == 'zhoumo' and shown_text() == WORDS and card().caret == len(WORDS) and scene().rect().contains(place),
                 composed=composed, shown=shown_text(), candidate_window_at=place.getRect())
            paused, mask = page.video._paused, page.object_mask_button.isChecked()
            for code in (0x50, 0x20, 0x31):         # P, Space, 1
                press(code)
            typed = shown_text()
            for _ in range(3):
                press(0x08)
            settle(300)
            note('keys through the window\'s own message queue: P, Space and 1 are typed, not shortcuts; Backspace takes them back',
                 typed.casefold() == WORDS + 'p 1' and shown_text() == WORDS and page.video._paused == paused
                 and page.object_mask_button.isChecked() == mask, typed=typed, after=shown_text())
            settle(1200)
            note('a pause makes one undo step of the typing', page.undo_stack.index() == first + 2 and doc()['text'] == WORDS,
                 steps=page.undo_stack.index() - first)

            # ---- 3. some characters, a look, the card
            card()._edited(lambda layer: ct.styled(layer, 0, len(WORDS), dict(size=180.)), '文字样式')
            settle(400)
            canvas_drag(caret_at(2), caret_at(4))
            card().tabs[0].click()
            settle(300)
            card().set_part('fill', dict(color='#ffd25a'))
            settle(500)
            note('two characters chosen with the mouse take a colour of their own',
                 card().chosen_words() == '爬山' and ct.style_at(card().stored_layer(), 2)['color'] == '#ffd25a'
                 and ct.style_at(card().stored_layer(), 4)['color'] != '#ffd25a', chosen=card().chosen_words(), scope=card().scope.text())
            preview('03-chosen-mpv')
            window.grab().save(str(output / '03-window.png'))
            for_export('03-range')
            card().select(0, 0)
            card().tabs[1].click()
            settle(1200)
            steps = page.undo_stack.index()
            card().look_tiles['variety'].click()
            settle(500)
            note('a look: one undo step, its tile lit, the words as they were', page.undo_stack.index() == steps + 1
                 and card().look_tiles['variety'].lit and doc()['text'] == WORDS, strokes=doc()['paint']['strokes'])
            for_export('03-look')

            def pages(theme):
                editor().start()
                card().select(2, 4)
                settle(400)
                names = ('text', 'style', 'motion')
                for index, name in enumerate(names):
                    if name == 'style':
                        card().select(0, 0)
                    card().tabs[index].click()
                    settle(900)
                    card_shot(f'card-{name}-{theme}')
                card().tabs[0].click()
                card().more_bar.setChecked(True)
                settle(500)
                card_shot(f'card-more-{theme}')
                card().more_bar.setChecked(False)
                card().tabs[1].click()
                settle(400)
                reveal(card().card)
                for section in ('fill', 'stroke.0', 'shadow', 'plate'):
                    popover = card().open_popover(section, card().swatches[section])
                    settle(450)
                    popover.grab().save(str(output / f'popover-{section.split(".")[0]}-{theme}.png'))
                    popover.hide()
                card().tabs[0].click()
                editor().stop()
                settle(300)
            card().set_gradient('fill', True)
            for theme in spec['themes']:
                apply_theme(theme, app)
                settle(900)
                pages(theme)
            apply_theme(spec['themes'][0], app)
            settle(700)
            for language in spec['languages']:      # the card in other languages, then back to the one it had
                from .. import i18n
                for wanted, table in spec['strings'].items():
                    i18n.language_table(wanted).update(table)
                i18n._KNOWN_KEYS = i18n._KNOWN_KEYS | frozenset(spec['strings'].get(language, ()))
                was = i18n.current_language()
                i18n.save_language(language)          # the isolated settings; every open window follows
                card().refresh()
                settle(700)
                pages(language)
                i18n.save_language(was)
                card().refresh()
                settle(500)
            page.undo_stack.undo()
            editor().start()
            card().select(2, 4)
            settle(500)
            preview('03-editing-mpv')

            # ---- 4. motion, a path, shapes
            card().select(0, 0)
            seek(spec['at_ms'])
            card().tabs[2].click()
            settle(1500)
            card().anim_tiles['rise'].click()
            settle(400)
            card().keys_bar.setChecked(True)
            settle(700)
            card_shot('card-motion-rise')
            row = card().anim_rows.get('rise')
            note('逐字上浮 from the playhead: its row, its tile lit', row is not None and row.isVisible() and card().anim_tiles['rise'].lit,
                 preset=doc()['animators'][0]['preset'], row=[row.start.text(), row.end.text()] if row else None)
            span = doc()['animators'][0]['preset']
            from ..timeline.clip_time_mapper import source_to_project
            seek(int(source_to_project(card().target()[1], (span['start'] + span['end']) // 2)))
            for_export('04-rise')
            card().select(0, 0)                         # M5: 运动模糊 of the letters that rise
            steps = page.undo_stack.index()
            card().shutter.spin.setValue(180)
            card().shutter.spin.editingFinished.emit()
            settle(500)
            note('运动模糊 set to 180°: one undo step, the slider follows', doc().get('shutter') == 180 and page.undo_stack.index() == steps + 1
                 and card().shutter.slider.value() == 180, shutter=doc().get('shutter'))
            card_shot('card-motion-shutter')
            for_export('04-rise-blurred')
            seek(spec['late_ms'])
            steps = page.undo_stack.index()
            card().tabs[0].click()
            card().path_tiles['arc'].click()
            settle(400)
            editor().start()
            settle(300)
            dot = editor().start_dot()
            value, placed = card().value('path.offset'), card().map()
            x, y, _angle = placed.track.at(placed.lines[0]['x'] + 60)
            canvas_drag(dot, editor()._space().point(x, y))
            preview('04-path-mpv')
            card_shot('card-path')
            note('text on an arc; dragging the yellow dot moves its start', text_paths.kind_of(doc()['path']) == 'arc'
                 and abs(card().value('path.offset') - value - 60) < 4 and page.undo_stack.index() == steps + 2,
                 offset=card().value('path.offset'))
            for_export('04-arc')
            note('the title turns into shapes in one step', card().convert_to_shapes() and page.undo_stack.index() == steps + 3
                 and page.shape_card.card.isVisible(), said=page.save_state.text(),
                 items=len(cs.layer_of(find_clip(clip.id)[1].effects)['doc']['items']))
            settle(600)
            for_export('04-shapes')
            page.undo_stack.undo()
            page.undo_stack.undo()
            page.undo_stack.undo()
            settle(600)

            # ---- 5. speed
            seek(spec['late_ms'])
            editor().start()
            settle(200)
            QTest.keyClick(scene(), Qt.Key.Key_End)
            times = timed([lambda char=char: QTest.keyClicks(scene(), char) for char in 'the quick brown fox jumps over it twice '])
            result['timing']['typing'] = times
            card().flush()
            page.undo_stack.undo()
            spin = card().spins['style.size']
            size = spin.value()
            result['timing']['size_drag'] = sizes = timed([lambda step=step: spin.setValue(size - step) for step in range(1, 61)])
            spin.editingFinished.emit()
            page.undo_stack.undo()
            editor().stop()
            card().tabs[2].click()
            settle(1500)
            note('typing and a size drag are on the composed picture within a display frame (median)',
                 times['missed'] == 0 and sizes['missed'] == 0 and times['to_composed_ms']['median'] <= 16.7
                 and sizes['to_composed_ms']['median'] <= 16.7, typing=times, size_drag=sizes)
            scene().set_selected_clip('')
            settle(300)
            titled = playback('05-play-title', spec['at_ms'], spec['play_s'], ())
            hidden = find_clip(clip.id)[1]
            effects, hidden.effects = hidden.effects, {key: value for key, value in hidden.effects.items() if key != ct.KEY}
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            plain = playback('05-play-plain', spec['at_ms'], spec['play_s'], ())
            hidden.effects = effects
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            result['timing'].update(playback_title=titled, playback_without=plain)
            dropped = {key: (titled['mpv_counter_deltas'][key], plain['mpv_counter_deltas'][key]) for key in MPV_COUNTERS}
            note('5 s of 1080p with the animated title: at speed, no frames dropped', titled['started'] and abs(titled['speed'] - 1.) < .05
                 and not any(titled['mpv_counter_deltas'][key] for key in MPV_COUNTERS[:2]
                             if isinstance(titled['mpv_counter_deltas'][key], (int, float))), dropped_title_and_plain=dropped,
                 gaps=titled['gui_timer_gaps_ms'], gaps_plain=plain['gui_timer_gaps_ms'], compositor=titled['compositor'])

            # ---- 6. all of it undone
            for _ in range(200):
                if page.undo_stack.index() <= first:
                    break
                page.undo_stack.undo()
                settle(40)
            settle(600)
            now = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            note('every step undone: the project is as it was opened', page.undo_stack.index() == first and now == opened_as
                 and not card().card.isVisible() and not editor().active)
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
