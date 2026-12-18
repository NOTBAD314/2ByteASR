"""Real-window check of the movable panels and the workspaces (2026-12-16).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=panel-layout`` (isolated data, from
``scripts/verify_panel_layout_headed.py``). Mouse events go to the widgets; the pointer is not moved.

* A: every placement while a film with a text layer plays: the picture's window and parents stay, the film and the
  sound go on, the text stays on the picture, and how long each move takes.
* B: a header dragged over the four places and back, Esc, with the time each mouse move takes.
* C: the header's menu and the 工作区 menu; save, switch, close, a command that needs the closed panel.
* D: the source monitor (its own player) inside the list panel lives through a move.
* E: a small window and full screen with both panels beside the tracks.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    import numpy as np
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics=dict(moves={}), errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
    page = layout = None

    def unhandled(kind, value, trace):
        result['errors'].append('unhandled: ' + ''.join(traceback.format_exception(kind, value, trace))[-1500:])
        hook(kind, value, trace)

    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def wait(ms, until=lambda: False):
        if until():
            return True
        loop, timer, end = QEventLoop(), QTimer(), time.monotonic() + ms / 1000
        timer.setInterval(15)
        timer.timeout.connect(lambda: (until() or time.monotonic() > end) and loop.quit())
        timer.start()
        loop.exec()
        timer.stop()
        return bool(until())

    def software_video():
        from ..playback import mpv_graphics
        use = os.environ.get('TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO') == '1'
        if use:
            mpv_graphics.remembered = lambda identity, *, now=None: 3
        result['metrics']['video_route'] = 'software (WARP)' if use else 'normal'

    def player_picture(name):
        path = output / f'{name}-player.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        wait(2500, until=path.is_file)
        wait(150)
        picture = QImage(str(path))
        path.unlink(missing_ok=True)
        return picture

    def shot(name, *over):
        """The window with the player's picture in place, and ``over`` (menus, the landing guide) on top of it."""
        picture, image = player_picture(name), window.grab()
        painter = QPainter(image)
        place = page.video.mapTo(window, QPoint(0, 0))
        if not picture.isNull():
            painter.drawPixmap(place.x(), place.y(), page.video.width(), page.video.height(), QPixmap.fromImage(picture))
        for widget in over:
            painter.drawPixmap(window.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))), widget.grab())
        painter.end()
        image.save(str(output / f'{name}.png'))
        result['shots'].append(f'{name}.png')
        return picture

    def seen(picture):
        """What of the film and of the text layer is in the player's picture (white words in its middle, a red square)."""
        ratio = picture.width() / max(1, page.video.width())
        area = page.video_compositor.geometry()
        part = picture.copy(round(area.x() * ratio), round(area.y() * ratio), round(area.width() * ratio),
                            round(area.height() * ratio)).convertToFormat(QImage.Format.Format_RGB888)
        rows = np.frombuffer(bytes(part.constBits()), np.uint8).reshape(part.height(), part.bytesPerLine())
        rgb = rows[:, :part.width() * 3].reshape(part.height(), part.width(), 3).astype(int)
        tall, wide = rgb.shape[:2]
        words = rgb.min(axis=2)[tall * 2 // 5:tall * 3 // 5, wide // 4:wide * 3 // 4]
        red = (rgb[..., 0] > 150) & (rgb[..., 1] < 100) & (rgb[..., 2] < 100)
        columns = np.flatnonzero(red.any(axis=0))
        return dict(text=round(float((words > 170).mean()), 4), square=round(float(red.mean()), 4),
                    square_at=round(float(columns.mean()) / wide, 3) if len(columns) else None,
                    aspect=round(area.width() / max(1, area.height()), 3))

    def parents(widget):
        chain = []
        while widget is not None:
            chain.append(id(widget))
            widget = widget.parentWidget()
        return chain

    def sound():
        facts = page.audio_engine.telemetry_snapshot()
        return {key: facts.get(key) for key in ('state', 'session_generation', 'endpoint_generation', 'underruns', 'underrun_count',
                                                'sink_consumed_bytes')}

    def timed(act):
        """How long ``act`` takes until the window has been laid out and painted, and the longest pause in the next second."""
        began = time.perf_counter()
        act()
        called = time.perf_counter()
        app.sendPostedEvents()
        app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        done = time.perf_counter()
        worst, last, end = 0., time.perf_counter(), time.perf_counter() + 1.
        while time.perf_counter() < end:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 4)
            now = time.perf_counter()
            worst, last = max(worst, now - last), now
        return dict(call_ms=round((called - began) * 1000, 1), shown_ms=round((done - began) * 1000, 1),
                    longest_pause_after_ms=round(worst * 1000, 1))

    def where():
        host, places = page.workspace_host, {}
        for name, panel in layout.panels.items():
            places[name] = [*panel.mapTo(host, QPoint()).toTuple(), panel.width(), panel.height()] if panel.isVisible() else None
        return dict(places=dict(layout.arranged), open=sorted(layout.open), **places,
                    picture=[page.center_splitter.width(), page.center_splitter.height()],
                    tracks=[page.timeline_host.width(), page.timeline_host.height()])

    def text_layer():
        from ..studio.text_canvas_editor import new_text
        from ..timeline.studio_media_commands import media_graph_command
        page._seek(1.)
        wait(1500)
        film = page.project.video_tracks[0].clips[0].id
        new_text(page)
        wait(2500)
        clip = next(clip.id for track in page.project.video_tracks for clip in track.clips if clip.id != film)

        def longer(working):
            found = next(c for track in working.video_tracks for c in track.clips if c.id == clip)
            spare = 100_000 - (found.timeline_out_ms - found.timeline_in_ms)
            found.timeline_out_ms += spare
            found.source_out_ms += spare
        page.undo_stack.push(media_graph_command(page.project, 'acceptance', longer))
        wait(1500)
        page.timeline.setFocus()

    def while_playing():
        native = int(page.video.winId()), parents(page.video), parents(page.timeline)
        page._seek(2.)
        wait(1500)
        page.video.set_paused(False)
        started = wait(15000, until=lambda: page.timeline.playhead_ms > 2500)
        check('A: 影片在搬面板之前就在播', started, dict(playhead=page.timeline.playhead_ms, sound=sound()))
        wait(1500)
        first = sound()
        steps = (
            ('A1-list-beside-the-tracks', lambda: layout.move('list', 'bottom_left')),
            ('A2-both-beside-the-tracks', lambda: layout.move('tools', 'bottom_right')),
            ('A3-tools-left', lambda: layout.move('tools', 'left')),
            ('A4-list-right', lambda: layout.move('list', 'right')),
            ('A5-together-right', lambda: layout.move('tools', 'right')),
            ('A6-tools-bottom-left', lambda: layout.move('tools', 'bottom_left')),
            ('A7-together-bottom-left', lambda: layout.move('list', 'bottom_left')),
            ('A8-list-closed', lambda: layout.close('list')),
            ('A9-tools-closed-too', lambda: layout.close('tools')),
            ('A10-default', lambda: layout.use('default')),
            ('A11-edit', lambda: layout.use('edit')),
            ('A12-captions', lambda: layout.use('captions')),
            ('A13-picture', lambda: layout.use('picture')),
        )
        for name, act in steps:
            head, at, clock = page.timeline.playhead_ms, sound(), time.monotonic()
            spent = timed(act)
            wait(900)
            passed = (time.monotonic() - clock) * 1000
            ran = page.timeline.playhead_ms - head
            now = sound()
            facts = seen(shot(name))
            wait(400)
            later = seen(player_picture(name + '-b'))
            result['metrics']['moves'][name] = dict(spent, film_ran_ms=round(ran), clock_ms=round(passed), **facts, later=later['square_at'],
                                                    sound=now, **where())
            same = int(page.video.winId()) == native[0] and parents(page.video) == native[1] and parents(page.timeline) == native[2]
            check(f'{name}: 画面窗口没换，影片和声音继续，文字还在画面上',
                  same and ran > passed * .6 and facts['text'] > .01 and facts['square'] > .005
                  and later['square_at'] != facts['square_at'] and abs(facts['aspect'] - 16 / 9) < .03
                  and (now['sink_consumed_bytes'] or 0) > (at['sink_consumed_bytes'] or 0)
                  and now['session_generation'] == first['session_generation'],
                  dict(same=same, ran=ran, passed=round(passed), sound=(at, now), **facts))
        layout.use('default')
        wait(700)
        page.video.set_paused(True)
        wait(600)

    def send(widget, kind, point, buttons=Qt.MouseButton.LeftButton):
        button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
        app.sendEvent(widget, QMouseEvent(kind, QPointF(widget.mapFromGlobal(point)), QPointF(point), button, buttons,
                                          Qt.KeyboardModifier.NoModifier))

    def by_hand():
        layout.use('default')
        page.video.set_paused(False)
        wait(1200)
        for name in ('list', 'tools'):
            if name == 'list':
                widget = page.source_tabs.tabBar()
                point = widget.mapToGlobal(widget.tabRect(0).center())
            else:
                widget = page.context_panel
                point = widget.mapToGlobal(QPoint(widget.width() // 2, 8))
            before = page.upper_splitter.sizes(), page.workspace_splitter.sizes()
            send(widget, QEvent.Type.MouseButtonPress, point)
            began = time.perf_counter()
            send(widget, QEvent.Type.MouseMove, point + QPoint(24, 14))
            app.processEvents()
            spent, zones = dict(begin_ms=round((time.perf_counter() - began) * 1000, 1)), layout.drag.guide.zones
            steps, last = [], point
            for place in ('left', 'bottom_left', 'bottom_right', 'right', 'bottom_left'):
                goal = layout.drag.guide.mapToGlobal(zones[place][0].center())
                for step in range(1, 21):
                    began = time.perf_counter()
                    send(widget, QEvent.Type.MouseMove, last + (goal - last) * (step / 20))
                    app.processEvents()
                    steps.append((time.perf_counter() - began) * 1000)
                last = goal
                if place in ('bottom_left', 'right'):
                    shot(f'B-{name}-over-{place}', layout.drag.guide)
            steps.sort()
            spent.update(moves=len(steps), median_ms=round(steps[len(steps) // 2], 2), p95_ms=round(steps[int(len(steps) * .95)], 2),
                         worst_ms=round(steps[-1], 2))
            still = (page.upper_splitter.sizes(), page.workspace_splitter.sizes()) == before
            for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
                app.sendEvent(app.focusWidget() or page, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
            escaped = layout.drag.panel is None and not layout.drag.guide.isVisible()
            send(widget, QEvent.Type.MouseButtonRelease, last, Qt.MouseButton.NoButton)
            wait(300)
            check(f'B: 拖「{layout.title(name)}」的标题，四个落点都亮出来，途中不重新排版，Esc 取消',
                  len(zones) == 4 and still and escaped and layout.arranged == {'list': 'left', 'tools': 'right'}, spent)
            send(widget, QEvent.Type.MouseButtonPress, point)
            send(widget, QEvent.Type.MouseMove, point + QPoint(24, 14))
            goal = layout.drag.guide.mapToGlobal(zones['bottom_left'][0].center())
            send(widget, QEvent.Type.MouseMove, goal)
            spent['drop'] = timed(lambda: send(widget, QEvent.Type.MouseButtonRelease, goal, Qt.MouseButton.NoButton))
            result['metrics'][f'drag_{name}'] = spent
            check(f'B: 松手后「{layout.title(name)}」就在左下', layout.arranged[name] == 'bottom_left' and layout.panels[name].isVisible(), where())
            layout.use('default')
            wait(700)
        page.video.set_paused(True)
        wait(500)

    def menus():
        from ..studio.panel_layout_ui import open_panel_menu
        from ..studio.tool_panel_pages import show_tool_panel
        layout.use('default')
        layout.move('tools', 'left')
        layout.move('list', 'bottom_left')
        wait(600)
        layout.save_as('我的剪辑台')
        corner = page.context_panel.mapToGlobal(QPoint(page.context_panel.width() - 70, 40))
        menu = open_panel_menu(layout, 'tools', corner)
        wait(500)
        shot('C1-header-menu', menu)
        menu.close()
        wait(300)
        button = page.workspace_menu_button
        button.click()
        wait(600)
        menu = button.menu()
        shot('C2-workspace-menu', menu)
        texts = [action.text() for action in menu.actions() if action.text()]
        ticks = [action.text() for action in menu.actions() if action.isChecked()]
        menu.close()
        wait(300)
        check('C: 工作区菜单列出面板和工作区，现用的打勾', '我的剪辑台' in ticks and layout.title('list') in ticks, dict(texts=texts, ticks=ticks))
        kept = where()
        layout.use('picture')
        wait(700)
        layout.use('user:我的剪辑台')
        wait(700)
        back = where()
        near = all(abs(a - b) <= 3 for name in ('list', 'tools', 'tracks') for a, b in zip(kept[name], back[name]))
        check('C: 切走再切回来，位置和大小一样', near and kept['places'] == back['places'], dict(kept=kept, back=back))
        wide = page.context_panel.width()
        layout.close('tools')
        wait(500)
        closed = not page.context_panel.isVisible() and not page.context_expand_button.isChecked()
        show_tool_panel(page, 'motion')
        wait(900)
        shot('C3-opened-by-a-command')
        check('C: 关掉的工具面板，用到它的命令会把它叫回来', closed and page.context_panel.isVisible()
              and page.context_drawer.currentIndex() == page.motion_tab_index and layout.arranged['tools'] == 'left'
              and abs(page.context_panel.width() - wide) <= 3, dict(where(), wide=wide))
        layout.store.flush()
        kept = json.loads(layout.store.path.read_text('utf-8'))
        check('C: 存进自己的文件', kept['saved'][0]['name'] == '我的剪辑台' and kept['current'] is not None, str(layout.store.path.name))
        layout.use('default')
        wait(600)

    def source_monitor():
        import ctypes
        from ..studio.studio_source_monitor import open_source_monitor
        asset = next(a for a in page.project.media_pool if a.display_name == 'second.mp4')
        open_source_monitor(page, asset.asset_id)
        monitor = page.source_monitor
        wait(20000, until=lambda: monitor.controller is not None and not monitor.loading)
        wait(2500)
        monitor.toggle_play()
        wait(1500)
        hwnd, at = int(monitor.surface.winId()), monitor.position_ms
        user = ctypes.windll.user32
        child = user.GetWindow(hwnd, 5)
        rows = []
        for place in ('bottom_left', 'right', 'left'):
            layout.move('list', place)
            wait(1500)
            rows.append(dict(place=place, same=int(monitor.surface.winId()) == hwnd, child=user.GetWindow(int(monitor.surface.winId()), 5) == child,
                             position=monitor.position_ms, playing=monitor.position_ms > at, shown=monitor.surface.isVisible()))
            at = monitor.position_ms
            if place == 'bottom_left':
                path = output / 'D-source-player.png'
                take = getattr(monitor.controller, 'screenshot_to_file', None)
                if take is not None:
                    take(str(path), mode='window', fast=True)
                    wait(2500, until=path.is_file)
                shot('D-source-monitor-below')
        monitor.toggle_play()
        check('D: 正在播放的源素材跟着列表搬家，窗口没换、继续播', bool(child) and all(r['same'] and r['child'] and r['playing'] and r['shown'] for r in rows),
              dict(child=child, rows=rows))
        page.source_tabs.setCurrentIndex(0)
        layout.use('default')
        wait(600)

    def small_window():
        layout.use('picture')
        wait(600)
        window.showNormal()
        wait(600)
        for number, size in enumerate(((1100, 640), (1440, 860))):
            window.resize(*size)
            wait(1200)
            facts = where()
            shot(f'E{number + 1}-window-{size[0]}x{size[1]}')
            inside = facts['tracks'][0] <= page.workspace_host.width() and window.width() <= size[0] + 4
            check(f'E: {size[0]}×{size[1]} 的窗口里打开「大画面」，什么都没被挤出去', inside and facts['picture'][1] >= 120
                  and facts['tracks'][0] >= layout._middle_width('lower') - 2, dict(facts, window=window.size().toTuple()))
        window.showMaximized()
        wait(1500)
        before = where()
        page._toggle_fullscreen()
        wait(1800)
        full = where()
        shot('E3-full-screen')
        page._toggle_fullscreen()                                   # back to a normal window, as before this change
        wait(1200)
        window.showMaximized()
        wait(1800)
        after = where()
        check('E: 全屏再回来，两个面板还在时间轴两边', before['places'] == full['places'] == after['places'] == {'list': 'bottom_left', 'tools': 'bottom_right'}
              and all(abs(a - b) <= 6 for a, b in zip(before['tools'], after['tools'])), dict(before=before, full=full, after=after))
        layout.use('default')
        wait(500)

    def run_all():
        nonlocal page, layout
        try:
            software_video()
            window.showMaximized()
            wait(1500)
            window.open_studio_project(str(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])))
            studio = lambda: window.built_page('studio')  # noqa: E731
            ready = wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                         and not window._studio_loading_session.active and studio()._readiness.ready)
            if check('工程在工作台里打开', ready):
                page = studio()
                layout = page.panel_layout
                result['metrics']['window'] = [*window.size().toTuple(), window.devicePixelRatioF()]
                wait(3000)
                text_layer()
                shot('A0-default')
                parts = [p for p in (os.environ.get('TWOBYTEASR_ACCEPTANCE_PARTS') or 'A,B,C,D,E').split(',') if p]
                for name, part in (('A', while_playing), ('B', by_hand), ('C', menus), ('D', source_monitor), ('E', small_window)):
                    if name not in parts:
                        continue
                    try:
                        part()
                    except Exception:  # noqa: BLE001
                        result['errors'].append(traceback.format_exc())
                    save_result()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a made project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        save_result()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        save_result()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
