"""Real-window check: smooth dialogs, and a still 兔白 while a project loads (2026-12-03).

User (2026-12-03): opening AI 文字服务设置 showed the panel several times over on a black box and
was not smooth; the three model cards opened the same way; entering the project library and
opening a project were choppy because 兔白 moved while the project loaded.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=smooth-dialogs-bunny`` (isolated data, from
``scripts/verify_smooth_dialogs_bunny_headed.py``). It opens the AI settings and the primary
model picker and records every motion frame (gaps, how often a frame's picture had a black edge),
then enters the project library and opens the copied project with 兔白 folded on Home, and
records whether the heavy work started without waiting for her, and whether she and the card's
bunny stood still (she where she was) while it worked.

The machine running it may have Windows animations switched off (a VM, a private desktop); the app
then reduces motion everywhere. The scenario turns motion on, as on the user's desktop.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QRect, QTimer
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QDialog
    from ..design import dialog_surface_motion, frame_clock
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid())
    project = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        """Run the real event loop (no sleeps between turns: they would delay motion frames)."""
        from PySide6.QtCore import QEventLoop
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(10)
        poll.timeout.connect(lambda: loop.quit() if until is not None and until() else None)
        QTimer.singleShot(int(ms), loop.quit)
        poll.start()
        if until is None or not until():
            loop.exec()
        poll.stop()
        return until() if until is not None else True

    # ---- every motion frame of the dialog surfaces
    frames = []
    original_draw = dialog_surface_motion.DialogSurfaceMotion.draw

    def draw(self, painter):
        frames.append((time.perf_counter(), id(self), float(self.amount), self.opening))
        return original_draw(self, painter)
    dialog_surface_motion.DialogSurfaceMotion.draw = draw

    def gaps(since, owner=None):
        times = [t for t, who, amount, opening in frames if t >= since and (owner is None or who == owner)
                 and 0.0 < amount < 1.0]
        steps = [round((b - a) * 1000, 1) for a, b in zip(times, times[1:])]
        return dict(frames=len(times), max_gap_ms=max(steps) if steps else None,
                    mean_gap_ms=round(sum(steps) / len(steps), 1) if steps else None)

    beats = []
    frame_clock.master()._timer.timeout.connect(lambda: beats.append(time.perf_counter()))

    def beat_gaps(since, until):
        times = [t for t in beats if since <= t <= until]
        steps = [round((b - a) * 1000, 1) for a, b in zip(times, times[1:])]
        return dict(beats=len(times), max_gap_ms=max(steps) if steps else None,
                    over_50ms=sum(1 for s in steps if s > 50))

    def dark_edge(widget):
        image = widget.grab().toImage()
        if image.isNull():
            return None
        points = [(3, 3), (image.width() - 4, 3), (3, image.height() // 2), (image.width() - 4, image.height() - 4)]
        values = [QColor(image.pixel(x, y)) for x, y in points]
        return min(c.red() + c.green() + c.blue() for c in values)

    def screen_shot(rect: QRect, name):
        try:
            screen = window.screen()
            picture = screen.grabWindow(0, rect.x(), rect.y(), rect.width(), rect.height())
            picture.save(str(output / f'{name}.png'))
        except Exception as exc:  # noqa: BLE001
            result['errors'].append(f'screen {name}: {exc!r}')

    def home():
        for dialog in [w for w in app.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]:
            QDialog.done(dialog, 0)
        if window.pages.currentWidget() is not window.__dict__.get('settings_scroll'):
            window._return_to_settings()
        settle(1200)

    # ---- 1. AI 文字服务设置
    def ai_dialog():
        # First open: only the frames, with nothing else on the thread.
        since = time.perf_counter()
        window._open_ai_settings_dialog()
        settle(1200)
        timing = gaps(since)
        dialog = window.__dict__.get('_ai_form_window')
        if dialog is not None:
            dialog.reject()
        settle(900)
        # Second open: pictures of its frames (each picture slows the motion, so no timing here).
        window._open_ai_settings_dialog()
        dialog = window.__dict__.get('_ai_form_window') or window.__dict__.get('_ai_settings_dialog')
        edges, shot = [], False
        end = time.monotonic() + 1.2
        while time.monotonic() < end:
            app.processEvents()
            dialog = dialog or window.__dict__.get('_ai_form_window')
            effect = dialog.graphicsEffect() if dialog is not None else None
            amount = getattr(effect, 'amount', None)
            if effect is not None and amount is not None and 0.15 < amount < 0.9:
                if not shot:
                    shot = True
                    screen_shot(QRect(dialog.mapToGlobal(QPoint()), dialog.size()), 'ai_dialog_mid_motion_screen')
                    dialog.grab().save(str(output / 'ai_dialog_mid_motion_grab.png'))
                edge = dark_edge(dialog)
                if edge is not None:
                    edges.append(edge)
        motion = timing
        result['metrics']['ai_dialog'] = dict(motion, mid_motion_edges=edges)
        check('AI settings: the dialog opened', dialog is not None and dialog.isVisible())
        check('AI settings: its opening motion played in frames', motion['frames'] >= 5, motion)
        check('AI settings: no frame had a black edge (it paints the window it covers)',
              edges and min(edges) > 60, edges[:12])
        check('AI settings: the motion ended on the live dialog', dialog is not None and dialog.graphicsEffect() is None)
        if dialog is not None:
            dialog.grab().save(str(output / 'ai_dialog_open.png'))
            dialog.reject()
        settle(900)

    # ---- 2. the model picker
    def picker():
        host = window._modal_host
        since = time.perf_counter()
        from ..design.transitions import enabled
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        natives = [type(w).__name__ + ':' + w.objectName() for w in window.findChildren(QWidget)
                   if w.testAttribute(Qt.WidgetAttribute.WA_NativeWindow) and w.isVisible()]
        before = dict(host_visible=host.isVisible(), motion_enabled=enabled(), native_children=natives[:8])
        opened = time.perf_counter()
        window._open_model_picker('primary')
        held_seen = []

        def look():
            effect = host.card.graphicsEffect()
            if effect is not None and 0.0 < getattr(effect, 'amount', 0) < 1.0:
                held_seen.append(host.backdrop._under is not None)
        watcher = QTimer()
        watcher.setInterval(8)
        watcher.timeout.connect(look)
        watcher.start()
        settle(1000)
        settle(3000, until=lambda: host.backdrop._under is None)   # a slow first open: until its motion ends
        live_ms = round((time.perf_counter() - opened) * 1000) if host.backdrop._under is None else None
        watcher.stop()
        motion = gaps(since)
        result['metrics']['model_picker'] = dict(motion, held_frames=sum(held_seen), sampled=len(held_seen),
                                                 live_after_ms=live_ms, **before)
        check('model picker: it opened', host.isVisible() and host.card.isVisible())
        check('model picker: its opening motion played in frames', motion['frames'] >= 5, motion)
        check('model picker: Home under the dim was a held picture while the card grew',
              held_seen and all(held_seen), held_seen[:10])
        check('model picker: Home is live again after the motion', host.backdrop._under is None, live_ms)
        window.grab().save(str(output / 'model_picker_open.png'))
        host._request_close()
        settle(900)

    # ---- 3/4. the project library and a project, with 兔白 on Home
    samples = []
    sampler = QTimer()
    sampler.setInterval(15)

    def sample():
        chat = window.__dict__.get('_bunny_chat')
        errands = getattr(chat, 'errands', None)
        session = window.__dict__.get('_studio_loading_session')
        view = getattr(session, 'view', None)
        samples.append(dict(
            t=time.perf_counter(), state=getattr(session, 'state', ''), active=bool(getattr(session, 'active', False)),
            card=bool(view is not None and view.isVisible()),
            errand=getattr(errands, 'name', ''),
            still=bool(getattr(getattr(chat, 'mascot', None), 'held_still', False)),
            away=bool(getattr(getattr(chat, 'mascot', None), 'drawn_away', False)),
            perch_still=bool(view is not None and view.perch.held_still),
            library_still=bool(view is not None and view.library_bunny.held_still),
            pos=(round(chat.puck.pos.x()), round(chat.puck.pos.y())) if getattr(chat, 'puck', None) is not None else None,
            context=errands.context() if errands is not None else '',
            until=round(getattr(errands, '_still_until', 0.0) - time.monotonic(), 2) if errands is not None else None))
        # 2026-12-04: one picture of her part of the screen while the helper draws her (the
        # screen, not the window: the helper's window is not this process's).
        mascot = getattr(chat, 'mascot', None)
        if samples[-1]['away'] and samples[-1]['card'] and not shot_taken:
            shot_taken.append(True)
            screen_shot(QRect(mascot.mapToGlobal(QPoint(0, 0)), mascot.size()).adjusted(-30, -30, 30, 30),
                        f'bunny-away-{len(result["metrics"].get("loop_ready", []))}')
    shot_taken = []
    sampler.timeout.connect(sample)

    def bunny_state():
        chat = window.__dict__.get('_bunny_chat')
        errands, puck, mascot = getattr(chat, 'errands', None), getattr(chat, 'puck', None), getattr(chat, 'mascot', None)
        if errands is None:
            return dict(chat=chat is not None)
        from ..app.startup_warmup import warming
        from ..app.bunny_resident import tour_open
        return dict(free=errands._free(), docked=getattr(puck, 'docked', None), mode=getattr(puck, 'mode', None),
                    press=getattr(puck, 'press', None) is not None, reduced=mascot.reduced_motion,
                    collapsed=chat.collapsed, fold=getattr(chat, 'fold_reason', ''), busy=bool(chat.busy),
                    dozing=bool(getattr(chat, '_dozing', False)), held=mascot.held, entering=mascot.entering(),
                    move=mascot.current_move, warming=bool(warming(window)), tour=bool(tour_open(window)),
                    modal=str(app.activeModalWidget()), popup=str(app.activePopupWidget()),
                    active=app.applicationState().name, errand=errands.name, context=errands.context())

    def idle_bunny():
        """As she rests on Home most of the time: nothing playing, free for an errand."""
        chat = window.__dict__.get('_bunny_chat')
        if chat is None or chat.mascot is None:
            return
        errands = chat.errands
        settle(6000, until=lambda: not chat.mascot.entering() and chat.puck.mode == 'rest')
        if errands.busy():
            errands.interrupt()
        chat.mascot.stop_move()
        errands.postpone(30)                       # no errand of her own just as the click comes
        settle(1500, until=lambda: errands._free())
        # 2026-12-04: resting, her loop is drawn and the --bunny-loop helper loaded with it.
        from ..app import bunny_loop_player

        def loop_ready():
            away = chat.mascot.away
            return away is not None and away.loop is not None and away.helper is not None                 and away.helper.ready(away.loop.key)
        if bunny_loop_player.enabled():
            settle(10000, until=loop_ready)
        result['metrics'].setdefault('loop_ready', []).append(loop_ready())
        from ..design import bunny_loop
        away, mascot = chat.mascot.away, chat.mascot
        helper = getattr(away, 'helper', None)
        process = getattr(helper, 'process', None)
        result['metrics'].setdefault('loop_state', []).append(dict(
            enabled=bunny_loop_player.enabled(), away=away is not None, free=errands._free(),
            loopable=bunny_loop.loopable(mascot), why_not=bunny_loop.why_not(mascot), floating=getattr(chat.puck, 'floating', None),
            on_carrier=mascot.parentWidget() is chat.puck.carrier, held=mascot.held_still,
            render=None if getattr(away, 'render', None) is None else len(away.render.frames),
            loop=getattr(away, 'loop', None) is not None, helper=helper is not None,
            process=None if process is None else process.poll(), loaded=getattr(helper, '_loaded', None) is not None))

    events = []

    def watch(name):
        original = getattr(window, name)

        def wrapped(*args, **kwargs):
            events.append((name, time.perf_counter()))
            return original(*args, **kwargs)
        setattr(window, name, wrapped)
    for name in ('_start_studio_construction', '_open_subtitle_studio', '_studio_construction_finished'):
        if hasattr(window, name):
            watch(name)

    def loading_round(label, request, done):
        idle_bunny()
        events.clear()
        samples.clear()
        shot_taken.clear()
        chat = window.__dict__.get('_bunny_chat')
        if chat is not None and chat.mascot is not None:
            mascot = chat.mascot
            screen_shot(QRect(mascot.mapToGlobal(QPoint(0, 0)), mascot.size()).adjusted(-30, -30, 30, 30),
                        f'bunny-before-{len(result["metrics"].get("loop_ready", []))}')
        sampler.start()
        began = time.perf_counter()
        result['metrics'][label + '_bunny_before'] = bunny_state()
        request()
        settle(150)
        result['metrics'][label + '_bunny_loading'] = bunny_state()
        finished = settle(30000, until=done)
        ended = time.perf_counter()
        settle(3500)                                   # she stands still a moment, then is herself
        sampler.stop()
        loading = [s for s in samples if s['active'] and s['card']]
        working = [s for s in loading if s['state'] == 'preparing']
        still = [s for s in working if s['still']]
        after = [s for s in samples if s['t'] > ended]
        released = next((s['t'] for s in after if not s['still']), None)
        work = next((t for name, t in events if name == '_start_studio_construction'), None)
        spots = {s['pos'] for s in working if s['t'] >= (still[0]['t'] if still else ended)}
        metrics = dict(
            seconds=round(ended - began, 2), finished=bool(finished),
            work_from=round(work - began, 2) if work else None,
            still_from=round(still[0]['t'] - began, 2) if still else None,
            loading_samples=len(working), still_while_loading=len(still), spots_while_still=len(spots),
            card_bunny_still=sum(1 for s in working if s['perch_still'] or s['library_still']),
            drawn_away=sum(1 for s in working if s['away']),
            still_after_card_s=round(released - ended, 2) if released else None,
            events=[(name, round(t - began, 2)) for name, t in events],
            torn=[(round(a - began, 2), round((b - a) * 1000)) for a, b in zip(beats, beats[1:])
                  if began <= a <= ended and b - a > 0.05][:30])
        result['metrics'][label] = metrics
        check(f'{label}: finished', finished, metrics)
        check(f'{label}: the heavy work started without waiting for her (within 1 s of the click)',
              work is None or work - began <= 1.0, metrics['work_from'])
        check(f"{label}: the card's bunny was one still picture while it loaded",
              working and metrics['card_bunny_still'] >= len(working) * 0.9, metrics['card_bunny_still'])
        check(f'{label}: she stood still where she was while it loaded',
              working and len(still) >= len(working) * 0.9 and len(spots) == 1,
              (len(still), len(working), sorted(spots)[:3]))
        from ..app import bunny_loop_player
        if bunny_loop_player.enabled():
            # 2026-12-04 (user: 「做兔白獨立繪製吧」): standing where she was, she is drawn moving by
            # the helper process the whole time (scripts/verify_bunny_loading_away_headed.py
            # measures the pictures while the GUI thread is held).
            check(f'{label}: her resting loop played in its own window while it loaded',
                  working and metrics['drawn_away'] >= len(working) * 0.9, (metrics['drawn_away'], len(working)))
        check(f'{label}: she is herself again a moment after the card goes',
              released is not None and 1.0 <= released - ended <= 3.5, metrics['still_after_card_s'])
        return work

    def run_all():
        try:
            app.setProperty('reduceMotion', False)     # the user's desktop plays motion
            home()
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            ai_dialog()
            picker()
            from ..app import bunny_chat
            chat = bunny_chat.show_bunny(window)
            check('兔白 is on Home', chat is not None)
            if chat is not None and chat.mascot is not None:
                chat.mascot.reduced_motion = False    # as on the user's desktop
            settle(4000, until=lambda: chat is not None and not chat.mascot.entering() and chat.collapsed)
            result['metrics']['bunny_ready'] = dict(collapsed=chat.collapsed, fold=getattr(chat, 'fold_reason', ''),
                                                    active=app.applicationState().name)
            studio = lambda: window.built_page('studio')  # noqa: E731
            loading_round('library', lambda: window.open_studio_project(source='canonical'),
                          lambda: studio() is not None and studio().isVisible()
                          and getattr(studio(), 'project_library_scroll', None) is not None
                          and studio().project_library_scroll.isVisible()
                          and not window._studio_loading_session.active)
            window.grab().save(str(output / 'library.png'))
            loading_round('project', lambda: window.open_studio_project(str(project)),
                          lambda: studio().project is not None and studio().isVisible()
                          and not window._studio_loading_session.active)
            window.grab().save(str(output / 'project.png'))
            home()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
