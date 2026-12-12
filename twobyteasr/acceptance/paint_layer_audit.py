"""Real-window check: paint layers, the 「画笔」 card and drawing on the picture (2026-12-11, motion workbench M3).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=paint-layers`` (isolated data, started by
``scripts/verify_paint_layers_headed.py``). The project holds one 1080p test video on V1.

1. 新建 → 画笔图层 from the media pool's menu: the clip is selected, its card open, the brush in the hand.
2. Two-second strokes of a made-up tablet pen (``QTabletEvent`` posted to the picture, 200 a second, pressure and
   tilt changing) with 12 px ink, a pencil and a spray, then with the mouse: work per display frame, GUI stalls,
   what the player was given. The same while the film plays, beside playback without drawing.
3. Pen up: pictures of the player before, right after and long after it: the stroke is never gone, never moves.
4. The eraser, choosing strokes, drawing frame by frame with the onion skin, the card's pages in two themes.
5. Keys as Windows messages: ``[`` ``]``, B, E, comma and full stop reach the tools, not the app's shortcuts.
6. Every step undone: the project is as it was opened.

Pictures for the comparison with the film export are kept with a copy of the project, as in the M1 and M2 audits.
The pointer is not moved. A physical tablet is not part of this check.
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
    from PySide6.QtGui import QImage, QInputDevice, QMouseEvent, QPointingDevice, QTabletEvent
    from PySide6.QtWidgets import QApplication, QScrollArea
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    keep = Path(spec['keep'])
    (keep / 'media').mkdir(parents=True, exist_ok=True)
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots={}, exports=[], timing={}, adapter=spec.get('adapter') or 'default')
    if spec.get('adapter'):             # this check's player only; the app chooses its own
        from ..playback import studio_mpv
        plain_arguments = studio_mpv.native_video_arguments
        studio_mpv.native_video_arguments = lambda *args, **kwargs: [*plain_arguments(*args, **kwargs), f"--d3d11-adapter={spec['adapter']}"]
    page = None
    pens = {eraser: QPointingDevice('check pen', 70 + eraser, QInputDevice.DeviceType.Stylus, kind, QInputDevice.Capability.All, 1, 3)
            for eraser, kind in ((False, QPointingDevice.PointerType.Pen), (True, QPointingDevice.PointerType.Eraser))}
    NONE, LEFT = Qt.KeyboardModifier.NoModifier, Qt.MouseButton.LeftButton

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def run_for(seconds):
        """A real event loop (no polling sleeps)."""
        loop = QEventLoop()
        QTimer.singleShot(int(seconds * 1000), loop.quit)
        loop.exec()

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))
        (output / 'partial.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def mouse(kind, point, modifiers=NONE):
        scene = page.video_compositor
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else LEFT
        pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else LEFT
        point = QPointF(point)
        event = QMouseEvent(kind, point, QPointF(scene.mapToGlobal(point)), pressed, held, modifiers)
        event.setTimestamp(int(time.perf_counter() * 1000))
        app.sendEvent(scene, event)

    def tablet(kind, point, pressure, tilt, eraser=False):
        scene = page.video_compositor
        point = QPointF(point)
        held = Qt.MouseButton.NoButton if kind == QEvent.Type.TabletRelease else LEFT
        pressed = Qt.MouseButton.NoButton if kind == QEvent.Type.TabletMove else LEFT
        event = QTabletEvent(kind, pens[eraser], point, QPointF(scene.mapToGlobal(point)), pressure, tilt[0], tilt[1], 0., 0., 0.,
                             NONE, pressed, held)
        event.setTimestamp(int(time.perf_counter() * 1000))
        app.postEvent(scene, event)

    def card():
        return page.paint_card

    def editor():
        return page.paint_card.editor

    def strokes():
        return card().strokes_here()

    def spot(x, y):
        return editor()._space().point(x, y)

    def seek(ms):
        page._seek(ms / 1000)
        settle(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        settle(900)
        card().refresh()
        settle(200)

    def press(code):
        """A key as Windows brings it: messages in the window's queue (a private desktop has no other input)."""
        import ctypes
        handle = int(window.winId())
        scan = ctypes.windll.user32.MapVirtualKeyW(code, 0)
        ctypes.windll.user32.PostMessageW(handle, 0x0100, code, 1 | scan << 16)
        ctypes.windll.user32.PostMessageW(handle, 0x0101, code, 1 | scan << 16 | 3 << 30)
        settle(160)

    def reveal(widget):
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None and area.widget() is not None:
            area.verticalScrollBar().setValue(max(0, widget.mapTo(area.widget(), QPoint(0, 0)).y() - 6))
        settle(300)

    def card_shot(name):
        reveal(card().card)
        settle(900)
        card().card.grab().save(str(output / f'{name}.png'))
        result['shots'][name] = dict(card=[card().card.width(), card().card.height()], ratio=card().card.devicePixelRatioF())

    def grab(name, wait=1500):
        """The player's window as it is now."""
        path = output / f'{name}.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        settle(wait, until=path.is_file)
        return path

    def preview(name):
        settle(900)
        path = grab(name)
        scene = page.video_compositor
        result['shots'][name] = dict(canvas=[*scene.geometry().getRect(), page.video.devicePixelRatioF()], at_ms=int(page.timeline.playhead_ms))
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
        """The player's picture without the editor's marks, and the project as it is, for the export to draw."""
        from ..playback import paint_store as ps
        tool = editor().tool
        editor().stop()
        track, item = page._selected_video_clip()
        page.video_compositor.set_selected_clip('')
        settle(400)
        preview(f'{name}-preview')
        (output / f'{name}-project.json').write_text(json.dumps(relocate(page.project.to_dict()), ensure_ascii=False, default=str), 'utf-8')
        shutil.copytree(ps.library_root(), keep / 'paints', dirs_exist_ok=True)     # the strokes themselves
        result['exports'].append(dict(name=name, at_ms=int(page.timeline.playhead_ms), project=f'{name}-project.json', shown=f'{name}-preview.png',
                                      canvas=[*page.video_compositor.geometry().getRect(), page.video.devicePixelRatioF()]))
        page._video_clip_selected(track.id, item.id)
        settle(400)
        if tool != 'layer':
            editor().start(tool)
            settle(200)

    def stats(values):
        shown = sorted(value for value in values if value is not None)
        if not shown:
            return dict(n=0)
        pick = lambda q: shown[min(len(shown) - 1, max(0, math.ceil(q * len(shown)) - 1))]  # noqa: E731
        return dict(n=len(shown), median=round(statistics.median(shown), 2), p90=round(pick(.9), 2), p99=round(pick(.99), 2), worst=round(shown[-1], 2))

    def way(seconds, box, rate):
        """[(x, y, pressure, tilt)] of a hand: loops across ``box`` (layer pixels), ``rate`` readings a second."""
        x0, y0, x1, y1 = box
        count, found = int(seconds * rate), []
        for number in range(count + 1):
            at = number / count
            turn = 2 * math.pi * 4 * at
            found.append((x0 + (x1 - x0) * at + 60 * math.sin(turn), (y0 + y1) / 2 - (y1 - y0) / 2 * math.sin(turn + .8),
                          .25 + .7 * abs(math.sin(turn / 2)), (20 * math.cos(turn), -30.)))
        return found

    def gaps_of(watch):
        """GUI-thread gaps while ``watch()`` runs, from a 1 ms timer."""
        gaps, last = [], [None]

        def tick():
            moment = time.perf_counter()
            if last[0] is not None:
                gaps.append((moment - last[0]) * 1000)
            last[0] = moment
        timer = QTimer()
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(1)
        timer.timeout.connect(tick)
        timer.start()
        watch()
        timer.stop()
        return dict(stats(gaps), over_8=sum(gap > 8 for gap in gaps), over_16_7=sum(gap > 16.7 for gap in gaps), over_33=sum(gap > 33.4 for gap in gaps))

    def stroke(box, *, seconds=2., rate=200, with_mouse=False, eraser=False, lift=True, look=()):
        """A hand draws for ``seconds`` at ``rate`` readings a second; what it cost."""
        from ..diagnostics.gui_stall_watchdog import instance
        points = way(seconds, box, rate)
        places = [spot(x, y) for x, y, _p, _t in points]
        state = dict(at=0, began=time.perf_counter())
        show, buffer = editor().show, editor().buffer
        before = show.published_count
        video = page.video
        done = QEventLoop()

        def send():
            """Everything due by now (a busy thread gets the rest at once, as Windows would bring it)."""
            due = min(len(points) - 1, int((time.perf_counter() - state['began']) * rate))
            while state['at'] <= due:
                index = state['at']
                state['at'] += 1
                if with_mouse:
                    mouse(QEvent.Type.MouseMove if index else QEvent.Type.MouseButtonPress, places[index])
                else:
                    tablet(QEvent.Type.TabletMove if index else QEvent.Type.TabletPress, places[index], points[index][2], points[index][3], eraser)
            if state['at'] >= len(points):
                timer.stop()
                QTimer.singleShot(0, done.quit)
        timer = QTimer()
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(max(1, round(1000 / rate)))
        timer.timeout.connect(send)
        for at_s, name in look:
            QTimer.singleShot(int(at_s * 1000), lambda name=name: video.controller.screenshot_to_file(str(output / f'{name}.png'), mode='window', fast=True))

        def watch():
            timer.start()
            done.exec()
        gaps = gaps_of(watch)
        settle(40)
        busy = editor().busy
        facts = dict(readings=len(points), taken=buffer.taken + len(buffer.waiting), display_frames=buffer.frames,
                     work_per_display_frame_ms=stats(editor().timings), in_place=busy and editor().stroke.in_place, gaps=gaps)
        if lift:
            facts.update(up(places[-1], with_mouse, eraser))
        ended = time.perf_counter()
        uploads = [row for row in list(video._video_upload_samples.copy()) if row.get('overlay_id') == 16
                   and state['began'] <= (row.get('applied_at') or 0) <= ended]
        facts.update(overlay_pictures_posted=show.published_count - before,
                     overlay_pictures_shown=dict(n=len(uploads), total_ms=stats([row.get('total_ms') for row in uploads])))
        watchdog = instance()
        if watchdog is not None:
            lag = watchdog.lag_stats(window_s=ended - state['began'])
            facts['watchdog'] = {key: lag[key] for key in ('beats', 'max_lag_ms', 'percentiles', 'over_50ms', 'over_100ms')}
        return facts

    def up(place, with_mouse=False, eraser=False, look=()):
        """The pen is lifted; how long until the player shows the composed picture alone."""
        heard, count = [], len(strokes())
        listen = heard.append
        show = editor().show
        show.settled.connect(listen)
        if with_mouse:
            mouse(QEvent.Type.MouseButtonRelease, place)
        else:
            tablet(QEvent.Type.TabletRelease, place, 0., (0., 0.), eraser)
        settle(3000, until=lambda: not editor().busy and not show.leaving)
        show.settled.disconnect(listen)
        return dict(pen_up_ms=round(editor().commit_ms, 1), handed_over_after_ms=[round(value, 1) for value in heard], stored=len(strokes()) - count)

    def region(path):
        """The picture area of a player screenshot, 480 px wide, as an array."""
        import numpy as np
        image = QImage(str(path))
        if image.isNull():
            return None
        image = image.scaledToWidth(960, Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB888)
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3].reshape(
            image.height(), image.width(), 3).astype(int)

    def now_ms():
        return float(page.video._playback_clock.presentation_position_ms())

    def playing(work, start_ms):
        """``work()`` while the film plays from ``start_ms``; what the player and the GUI thread did."""
        seek(start_ms)
        settle(800)
        controller = page.video.controller
        before = {key: controller.observed_property(key, None) for key in MPV_COUNTERS}
        page._toggle_playback()
        going = settle(8000, until=lambda: not page.video._paused and now_ms() > start_ms + 150)
        began, media_began = time.perf_counter(), now_ms()
        facts = work()
        wall, media = time.perf_counter() - began, (now_ms() - media_began) / 1000
        if not page.video._paused:
            page._toggle_playback()
        settle(800)
        after = {key: controller.observed_property(key, None) for key in MPV_COUNTERS}
        counted = {key: after[key] - before[key] if isinstance(after[key], (int, float)) and isinstance(before[key], (int, float))
                   else f'{before[key]}→{after[key]}' for key in MPV_COUNTERS}
        return dict(started=going, speed=round(media / max(.001, wall), 3), mpv_counter_deltas=counted, **facts)

    def run_all():
        nonlocal page
        try:
            import numpy as np

            from ..design.theme_manager import apply_theme
            from ..i18n import tr
            from ..playback import content_layer
            from ..playback import paint_store as ps
            from ..timeline import content_paint as cp
            window.showNormal()
            window.resize(*spec.get('window', (1600, 900)))
            window.raise_()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(spec['project']))
            if not settle(60000, until=lambda: studio() is not None and studio().project is not None and studio().isVisible()
                          and not window._studio_loading_session.active and studio()._readiness.ready):
                window.grab().save(str(output / 'not-open.png'))
                raise RuntimeError('the project did not open')
            page = studio()
            page.volume_slider.setValue(0)
            apply_theme(spec['themes'][0], app)
            settle(2500)
            page.project.video_tracks[0].locked = False
            result['kernel'] = str(getattr(content_layer.module('render_paint'), 'PAINT_VERSION', None))
            if not ps.available():
                raise RuntimeError('the kernel has no render_paint')
            for ms in spec['plain_ms']:
                seek(ms)
                preview(f'00-plain-{ms}')

            # ---- 1. 新建 → 画笔图层
            seek(spec['at_ms'])
            first = page.undo_stack.index()
            opened_as = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            before = {clip.id for track in page.project.video_tracks for clip in track.clips}
            menu = page.media_pool_panel.build_context_menu()
            new = next(action.menu() for action in menu.actions() if action.menu() is not None and action.menu().title() == tr('新建'))
            next(action for action in new.actions() if action.text() == tr('画笔图层')).trigger()
            menu.deleteLater()
            settle(1800)
            clip = next(clip for track in page.project.video_tracks for clip in track.clips if clip.id not in before)
            column = editor().tools.column
            note('新建 → 画笔图层: one clip, its card open, the brush in the hand, the tools on the picture',
                 card().target()[1].id == clip.id and card().card.isVisible() and page.context_drawer.currentIndex() == page.video_transform_tab_index
                 and editor().active and editor().tool == 'brush' and page.video_compositor.hasFocus() and column.isVisible(),
                 clip_name=page.project.media_pool[-1].display_name, size=card().stored_layer()['doc']['size'], column=column.geometry().getRect())
            preview('01-new-mpv')
            window.grab().save(str(output / '01-window.png'))

            # ---- 2. two seconds of drawing, paused
            brushes = {'ink': ('pen', 12., (200, 120, 1700, 380)), 'pencil': ('pencil', 14., (200, 420, 1700, 640)), 'spray': ('spray', 60., (200, 700, 1700, 980))}
            timing, colours = result['timing'], {'ink': '#ffd25a', 'pencil': '#ffffff', 'spray': '#ff5a7a'}
            for name, (brush, size, box) in brushes.items():
                card().choose_brush(brush)
                card().set_size(size)
                card().set_colour(colours[name])
                settle(300)
                timing[f'paused_{name}'] = stroke(box)
                settle(500)
            card().choose_brush('pen')
            card().set_colour('#5ac8ff')
            timing['paused_mouse'] = stroke((300, 300, 1600, 800), with_mouse=True)
            names = ('paused_ink', 'paused_pencil', 'paused_spray', 'paused_mouse')
            note('a 2 s stroke each with ink 12 px, pencil, spray and the mouse, paused: every reading kept, one undo step each',
                 all(timing[name]['readings'] + 1 == timing[name]['taken'] + 1 and timing[name]['stored'] == 1 for name in names)
                 and page.undo_stack.index() == first + 1 + len(names), steps=page.undo_stack.index() - first,
                 work={name: timing[name]['work_per_display_frame_ms'] for name in names},
                 up={name: [timing[name]['pen_up_ms'], timing[name]['handed_over_after_ms']] for name in names})
            note('the work of a display frame fits one of 120 Hz (median, paused)',
                 all(timing[name]['work_per_display_frame_ms']['median'] <= 8.3 for name in names))
            preview('02-strokes-mpv')
            for_export('02-strokes')
            page.undo_stack.undo()                  # the mouse's scribble
            settle(400)

            # ---- 3. pen up: no flash, no jump
            card().choose_brush('marker')
            card().set_colour('#7dff7a')
            settle(300)
            empty = region(grab('03-before'))
            box = (300, 500, 1600, 900)
            facts = stroke(box, seconds=.8, lift=False)
            end = spot(*way(.8, box, 200)[-1][:2])
            settle(300)
            live = region(grab('03-under-the-pen'))
            shots = []
            for index in range(8):                  # the player's window, again and again while the pen goes up
                path = output / f'03-lift-{index}.png'
                page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
                shots.append(path)
                if index == 1:
                    facts.update(up(end))
                else:
                    settle(25)
            settle(1500, until=lambda: all(path.is_file() for path in shots))
            settle(800)
            after = region(grab('03-composed'))
            mask = np.abs(live - empty).max(axis=2) > 60
            seen = [region(path) for path in shots if path.is_file()]
            parts = [float((np.abs(picture - empty).max(axis=2)[mask] > 60).mean()) for picture in seen if picture is not None]
            jump = np.abs(after - live)
            note('pen up: the stroke is on every picture of the player, and the composed one is the one it replaces',
                 len(parts) >= 6 and min(parts) > .97 and float(jump[mask].mean()) < 6 and float((jump.max(axis=2) > 60).mean()) < .002,
                 pictures=len(parts), least_of_the_stroke=round(min(parts), 4) if parts else None, stroke_pixels=int(mask.sum()),
                 mean_difference_in_the_stroke=round(float(jump[mask].mean()), 2), share_over_60=round(float((jump.max(axis=2) > 60).mean()), 5),
                 handed_over=facts.get('handed_over_after_ms'), pen_up_ms=facts.get('pen_up_ms'))
            for path in shots:
                path.unlink(missing_ok=True)
            page.undo_stack.undo()

            # ---- 2b. the same while the film plays
            def idle():
                return dict(gaps=gaps_of(lambda: run_for(2.2)))
            timing['playing_without_drawing'] = playing(idle, spec['at_ms'])
            # the strokes already there look while playing as they do paused (soft edges were solid and bright, 2026-12-11)
            # (the film moves too, so the paused picture is the one of the same frame: the closest of those it can have been)
            tool = editor().tool
            editor().stop()

            def look():
                run_for(1.)
                first = now_ms()
                picture = region(grab('02-playing-plain'))
                return dict(gaps={}, picture=picture, between=(first, now_ms()))
            seen = playing(look, spec['at_ms'])
            frame, found = 1000 / 30, []
            for index in range(int(seen['between'][0] / frame) - 2, int(seen['between'][1] / frame) + 3):
                seek(round((index + .5) * frame))
                still = region(grab('02-paused-plain'))
                away = np.abs(seen['picture'] - still).max(axis=2)[8:-8, 96:-8]      # beside the tool column, which hides while playing
                found.append((float(away.mean()), float((away > 60).mean()), index))
            mean, share, index = min(found)
            note('the strokes already there look while playing as they do paused', mean < 3 and share < .002,
                 mean=round(mean, 2), share_over_60=round(share, 5), frame=index, frames_tried=len(found))
            seek(spec['at_ms'])
            editor().start(tool)
            settle(400)
            for name, (brush, size, box) in brushes.items():
                steps = page.undo_stack.index()
                card().choose_brush(brush)
                card().set_size(size)
                card().set_colour('#ffffff')
                timing[f'playing_{name}'] = playing(
                    lambda box=box, name=name: stroke(box, look=((1.2, f'02-playing-{name}'),) if name == 'ink' else ()), spec['at_ms'])
                while page.undo_stack.index() > steps:
                    page.undo_stack.undo()
                settle(300)
            names = ('playing_ink', 'playing_pencil', 'playing_spray')
            calm = timing['playing_without_drawing']
            note('the same three while the film plays: kept, at speed, the player drops no more frames than without drawing',
                 all(timing[name]['started'] and timing[name]['stored'] == 1 and abs(timing[name]['speed'] - 1) < .06
                     and timing[name]['readings'] == timing[name]['taken'] for name in names)
                 and all(timing[name]['mpv_counter_deltas'][key] <= calm['mpv_counter_deltas'][key] + 1 for name in names for key in MPV_COUNTERS[:2]
                         if isinstance(timing[name]['mpv_counter_deltas'][key], (int, float))),
                 speed={name: timing[name]['speed'] for name in names}, drops={name: timing[name]['mpv_counter_deltas'] for name in (*names, 'playing_without_drawing')},
                 work={name: timing[name]['work_per_display_frame_ms'] for name in names})
            seek(spec['at_ms'])

            # ---- 4. the eraser, choosing
            card().set_size(70., eraser=True)
            timing['paused_eraser'] = stroke((300, 200, 1500, 900), seconds=1., eraser=True)
            note('the other end of the pen erases: painted in place, one undo step', timing['paused_eraser']['in_place']
                 and strokes()[-1]['blend'] == 'erase' and content_layer.live is None, **timing['paused_eraser'])
            preview('04-erased-mpv')
            for_export('04-erased')
            page.undo_stack.undo()
            editor().start('paint_select')
            settle(300)
            ink = strokes()[0]
            x, y = (value / 64 for value in ink['samples'][len(ink['samples']) // 2][:2])
            mouse(QEvent.Type.MouseButtonPress, spot(x, y))
            mouse(QEvent.Type.MouseButtonRelease, spot(x, y))
            settle(400)
            note('a click chooses the stroke under it; its colour is one undo step', card().chosen == {ink['id']} and card().set_colour('#ff9a3c') is None
                 and strokes()[0]['color'] == '#ff9a3c', chosen=sorted(card().chosen), scope=card().scope.what)
            settle(300)
            preview('04-chosen-mpv')
            window.grab().save(str(output / '04-window.png'))
            card().tabs[1].click()
            card().set_appear('write_on')
            settle(500)
            card_shot('card-appear-chosen')
            note('边写边出现: the stroke starts at the playhead, the playhead goes to the end of its writing',
                 strokes()[0]['duration'] == 'write_on' and cp.stroke_part(strokes()[0], card().source_ms(), 12.) is not None, at=card().source_ms(),
                 t0=strokes()[0]['t0'], recorded=cp.recorded_ms(strokes()[0]))
            seek(spec['at_ms'] + 900)
            for_export('04-writing')
            card().editor.start('brush')
            card().tabs[0].click()

            # ---- 5. keys
            was, paused = card().pen.size(), page.video._paused
            press(0xDD)
            bigger = card().pen.size()
            press(0xDB)
            same = card().pen.size()
            press(0x45)
            erasing = editor().tool
            press(0x42)
            note('keys through the window\'s message queue: ] and [ change the size, E and B the tool', bigger > was and same == was
                 and erasing == 'eraser' and editor().tool == 'brush' and page.video._paused == paused, size=[was, bigger, same])

            # ---- 4b. frame by frame with the onion skin, on a layer of its own
            while page.undo_stack.index() > first + 1:
                page.undo_stack.undo()
            settle(400)
            seek(spec['at_ms'])
            card().choose_brush('brush-pen')
            card().set_colour('#ffe9c0')
            card().set_size(26.)
            card()._pen(duration='constant')
            card().set_frame_by_frame(True)
            settle(300)

            def figure(number):
                """A ball that falls, squashes and springs up again."""
                middle, height = 420 + 260 * number, (260, 470, 700, 470, 260)[number % 5]
                wide, tall = (150, 110) if number % 5 == 2 else (120, 130)
                return [(middle + wide * math.cos(a), height + tall * math.sin(a)) for a in (2 * math.pi * step / 70 for step in range(73))]
            for number in range(5):
                if number:
                    card().sheet_box.new.click()
                    settle(250)
                for step, (x, y) in enumerate(figure(number)):
                    tablet(QEvent.Type.TabletMove if step else QEvent.Type.TabletPress, spot(x, y), .4 + .3 * math.sin(step / 12), (0., 0.))
                    if step % 4 == 3:
                        settle(8)
                up(spot(*figure(number)[-1]))
                settle(200)
            card()._onion(on=True, before=2, after=2, opacity=.6)
            card().go_cell(2)
            card().tabs[2].click()
            settle(900)
            preview('05-onion-mpv')
            window.grab().save(str(output / '05-window.png'))
            layer = card().stored_layer()
            note('frame by frame: five drawings in five cells, the onion skin on', len(layer['doc']['sheet']['cells']) == 5
                 and len(layer['doc']['drawings']) == 5 and card().sheet_box.index() == 2 and editor().onion_image(layer) is not None)
            seek(spec['at_ms'] + 400)               # a whole frame of the film, inside the same cell
            for_export('05-frames')                 # the editor is off there: what the export has to look like
            press(0xBE)
            press(0xBC)
            press(0xBC)
            note('comma and full stop turn the drawings over', card().sheet_box.index() == 1 and page.video._paused, at=card().sheet_box.index())
            card().go_cell(2)
            editor().start('brush')
            for theme in spec['themes']:
                apply_theme(theme, app)
                settle(900)
                card().more_bar.setChecked(False)
                for index, name in enumerate(('pen', 'appear', 'frames')):
                    card().tabs[index].click()
                    card_shot(f'card-{name}-{theme}')
                card().tabs[0].click()
                card().more_bar.setChecked(True)
                card_shot(f'card-more-{theme}')
                popover = card().open_colour()
                settle(450)
                popover.grab().save(str(output / f'popover-colour-{theme}.png'))
                popover.hide()
                card().more_bar.setChecked(False)
            card().set_frame_by_frame(False)
            settle(400)
            for theme in spec['themes']:
                apply_theme(theme, app)
                settle(900)
                for index, name in enumerate(('pen', 'appear')):
                    card().tabs[index].click()
                    card_shot(f'card-plain-{name}-{theme}')
            apply_theme(spec['themes'][0], app)
            card().tabs[0].click()
            settle(600)

            # ---- 6. all of it undone
            for _ in range(300):
                if page.undo_stack.index() <= first:
                    break
                page.undo_stack.undo()
                settle(20)
            settle(600)
            now = json.dumps(page.project.to_dict()['video_tracks'], sort_keys=True, default=str)
            note('every step undone: the project is as it was opened', page.undo_stack.index() == first and now == opened_as
                 and not card().card.isVisible() and not editor().active and content_layer.live is None)
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()          # a generated project: nothing to keep
        from ..diagnostics.gui_stall_watchdog import instance
        if instance() is not None:
            result['stalls'] = list(instance().recent)      # with TWOBYTEASR_STALL_SAMPLE_MS: where the GUI thread was
        result['passed'] = bool(result['steps']) and not result['errors'] and all(step['ok'] for step in result['steps'])
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
