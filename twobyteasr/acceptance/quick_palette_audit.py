"""Real-window check of 万能秒搜 on Ctrl+Space (2026-12-16).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=quick-palette`` (isolated data, private desktop, from
``scripts/verify_quick_palette_headed.py``). Keys are posted to this process's own window as Windows messages, with
the Ctrl state of this thread only; the pointer is not moved, the search is told where it is.

* A: nothing selected: the key opens the whole search beside the pointer; 超级 leads to 绿幕抠像, Enter opens its card.
* B: the pointer in a screen corner: the search is whole on the screen, the line to type in next to the pointer.
* C: a clip: the small box beside it, 故障, Enter: the effect is on the clip, 动效 → 画面效果 stands on it; undo.
* D: a caption: the same with a caption motion, its tab in front; undo.
* E: the cut between two clips: the same with a transition; undo.
* F: closing: a click on the timeline (which must not move anything), the window behind coming to the front, Esc.
* G: the key taken by an input method (``VK_PROCESSKEY`` with the space bar's scan code) and the registered hot key.
* H: the 动效 page as text: opening rows with the mouse and the arrow keys (the workbench binds those too), putting one
  on a caption, a clip and a cut, the search, a narrow panel, and back to the cards.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
import traceback
from pathlib import Path
from types import SimpleNamespace


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QRect, Qt, QTimer
    from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ..studio import palette_effects
    from ..studio.palette_key import HOTKEY_ID, WM_HOTKEY
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
    page = None
    user32 = ctypes.windll.user32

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

    def shot(name):
        """The window with the player's picture in place, and the search over it where it stands on the screen."""
        path = output / f'{name}-player.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        wait(2500, until=path.is_file)
        wait(150)
        picture = window.grab()
        painter = QPainter(picture)
        place = page.video.mapTo(window, QPoint(0, 0))
        painter.drawPixmap(place.x(), place.y(), page.video.width(), page.video.height(), QPixmap.fromImage(QImage(str(path))))
        dialog = palette()
        if dialog is not None:
            painter.drawPixmap(dialog.geometry().topLeft() - window.mapToGlobal(QPoint(0, 0)), dialog.grab())
        painter.end()
        picture.save(str(output / f'{name}.png'))
        path.unlink(missing_ok=True)
        result['shots'].append(f'{name}.png')

    def palette():
        dialog = getattr(page, '_quick_palette', None)
        return dialog if dialog is not None and dialog.isVisible() else None

    def key(virtual_key, scan, *, control=True):
        """One key-down and key-up in this thread's own message queue."""
        state = (ctypes.c_ubyte * 256)()
        state[0x11] = 0x80 if control else 0
        user32.SetKeyboardState(state)
        hwnd = ctypes.c_void_p(int(window.winId()))
        user32.PostMessageW(hwnd, 0x0100, virtual_key, 1 | scan << 16)
        wait(1500, until=lambda: palette() is not None)
        user32.SetKeyboardState((ctypes.c_ubyte * 256)())
        wait(350)
        return palette()

    def pointer(point):
        palette_effects.QCursor = SimpleNamespace(pos=lambda: point)

    def ready():
        """The workbench in front, with the keyboard, nothing selected."""
        timeline = page.timeline
        if palette() is not None:
            palette().reject()
        window.activateWindow()
        timeline.setFocus()
        timeline.selected_segment_ids, timeline.selected_video_clip_id, timeline.selected_clip_edge = set(), '', None
        timeline.selected_transition_id = ''
        page._manual_selection_hold = False
        wait(400)

    def click(x, y, kinds=(QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)):
        timeline = page.timeline
        spot = QPointF(x, y)
        for kind in kinds:
            down = kind == QEvent.Type.MouseButtonPress
            app.sendEvent(timeline, QMouseEvent(kind, spot, QPointF(timeline.mapToGlobal(spot)),
                                                Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton,
                                                Qt.MouseButton.LeftButton if down else Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
            wait(60)
        wait(500)

    def type_in(text):
        begun = time.perf_counter()
        palette().query.setText(text)
        app.processEvents()
        result['metrics'].setdefault('typing_ms', {})[text] = round((time.perf_counter() - begun) * 1000, 1)
        wait(250)
        return [(hit.kind, hit.title) for hit in palette().hits]

    def enter(kind=''):
        dialog = palette()
        for _ in range(60):
            hit = dialog.hits[dialog.current_index()]
            if not kind or hit.kind == kind:
                break
            QTest.keyClick(dialog.query, Qt.Key.Key_Down)
        QTest.keyClick(dialog.query, Qt.Key.Key_Return)
        wait(1500)
        return hit

    def facts(dialog, point):
        panel = dialog.panel_rect().toRect().translated(dialog.geometry().topLeft())
        area = window.screen().availableGeometry()
        line = QRect(dialog.bar.mapToGlobal(QPoint(0, 0)), dialog.bar.size())
        apart = max(line.left() - point.x(), point.x() - line.right(), 0), max(line.top() - point.y(), point.y() - line.bottom(), 0)
        return dict(panel=panel.getRect(), line=line.getRect(), point=(point.x(), point.y()), screen=area.getRect(), apart=apart,
                    inside=area.contains(panel), ratio=window.devicePixelRatioF())

    def video_clips():
        return [(track, clip) for track in page.project.video_tracks for clip in sorted(track.clips, key=lambda clip: clip.timeline_in_ms)]

    def whole_search():
        ready()
        at = page.video.mapToGlobal(QPoint(page.video.width() // 2, page.video.height() // 3))
        pointer(at)
        begun = time.perf_counter()
        dialog = key(0x20, 0x39)
        result['metrics']['key_to_search_ms'] = round((time.perf_counter() - begun) * 1000 - 350, 1)
        if not check('A: Ctrl+空格（真实按键消息）打开万能秒搜', dialog is not None):
            return
        seen = facts(dialog, at)
        check('A: 没选东西时是完整面板，输入框就在光标旁边，整个在屏幕里', not dialog.small and seen['inside'] and max(seen['apart']) <= 12, seen)
        shot('A1-open')
        found = type_in('超级')
        check('A: 「超级」第一项是绿幕抠像', found[:1] == [('功能', '绿幕抠像')], found[:4])
        shot('A2-ultra')
        for text in ('Keylight', 'superkey', 'ultrakye', 'kouxiang'):
            found = type_in(text)
            check(f'A: 「{text}」第一项也是绿幕抠像', found[:1] == [('功能', '绿幕抠像')], found[:4])
        enter()
        check('A: 回车打开视频页的绿幕抠像卡，没选片段就用播放头处的那个并说明', page.video_chroma_card.isVisible() and page.video_chroma_card.is_expanded()
              and page.timeline.selected_video_clip_id == video_clips()[0][1].id and '播放头处' in page.save_state.text(), page.save_state.text())
        shot('A3-green-screen')

    def corners():
        area = window.screen().availableGeometry()
        for name, at in (('right-bottom', QPoint(area.right() - 3, area.bottom() - 3)), ('left-top', QPoint(area.left() + 3, area.top() + 3)),
                         ('left-bottom', QPoint(area.left() + 3, area.bottom() - 120))):
            ready()
            pointer(at)
            dialog = key(0x20, 0x39)
            type_in('故障')
            seen = facts(dialog, at)
            check(f'B: 光标在屏幕{name}时整个面板在屏幕里，输入框离光标最近', seen['inside'] and max(seen['apart']) <= 24, seen)
            shot(f'B-{name}')

    def on_clip():
        ready()
        timeline = page.timeline
        track, clip = video_clips()[0]
        box = timeline._media_clip_rect('video', track.id, clip.id)
        click(box.left() + box.width() * .4, box.center().y())
        pointer(timeline.mapToGlobal(QPoint(round(box.left() + box.width() * .4), round(box.center().y()))))
        before = page.undo_stack.index()
        dialog = key(0x20, 0x39)
        if not check('C: 点选片段后按 Ctrl+空格，片段旁边出现小输入框', dialog is not None and dialog.small,
                     dict(selected=timeline.selected_video_clip_id, small=dialog and dialog.small)):
            return
        item = palette_effects.picked(page).rect
        panel = dialog.panel_rect().toRect().translated(dialog.geometry().topLeft())
        check('C: 小框不盖住片段，也没出屏幕', not panel.intersects(item) and window.screen().availableGeometry().contains(panel),
              dict(item=item.getRect(), panel=panel.getRect()))
        shot('C1-small-box')
        found = type_in('故障')
        check('C: 「故障」先列出画面效果，也找得到字幕动效和过渡', found[0][0] == '画面效果' and {'画面效果', '字幕动效', '过渡'} <= {kind for kind, _ in found},
              found[:12])
        shot('C2-glitch')
        hit = enter()
        stack = page.project.video_tracks[0].clips and video_clips()[0][1].effects.get('fxStack', [])
        browser = page.effects_library
        check('C: 回车后效果加在这个片段上，一步可撤销', [row['id'] for row in stack] == [hit.ident.partition(':')[2]]
              and page.undo_stack.index() == before + 1, dict(hit=hit.ident, stack=stack))
        check('C: 工具面板跳到动效页的画面效果，选着刚加的效果', page.motion_page.isVisible() and browser.isVisible()
              and browser.target is not None and browser.target.clip == clip.id, dict(target=str(browser.target)))
        wait(1500)
        shot('C3-applied')
        # What a caption motion needs instead is said, and nothing is changed.
        ready()
        click(box.left() + box.width() * .4, box.center().y())
        page.select_cue('')
        dialog = key(0x20, 0x39)
        if dialog is not None and not page.selected_cue_ids():
            type_in('打字机')
            enter('字幕动效')
            check('C: 选的是片段却点字幕动效：说明要先选字幕，面板不关', palette() is not None and '先选中' in palette().details.text(),
                  palette() and palette().details.text())
            shot('C4-what-to-select')
        ready()
        page.undo_stack.undo()
        check('C: 撤销后效果没了', not video_clips()[0][1].effects.get('fxStack'))

    def on_caption():
        ready()
        timeline, cue = page.timeline, page.project.cues[1]
        page._seek((cue.start_ms + 200) / 1000)
        wait(1200)
        box = timeline._active_cue_rect(cue.id)
        click(box.center().x(), box.center().y())
        pointer(timeline.mapToGlobal(box.center().toPoint()))
        picked = palette_effects.picked(page)
        dialog = key(0x20, 0x39)
        if not check('D: 点选字幕后按 Ctrl+空格，字幕旁边出现小输入框', dialog is not None and dialog.small and picked.what == 'caption',
                     dict(picked=str(picked))):
            return
        shot('D1-small-box')
        before = page.undo_stack.index()
        found = type_in('故障')
        check('D: 「故障」先列出字幕动效', found[0][0] == '字幕动效', found[:8])
        shot('D2-glitch')
        hit = enter()
        tab = palette_effects.STAGES.index(hit.ident.split(':')[1])
        check('D: 回车后动效加到这条字幕，一步可撤销，动效页停在对应的分页', page.undo_stack.index() == before + 1
              and page.motion_inspector.isVisible() and page.motion_inspector.tabs.currentIndex() == tab,
              dict(hit=hit.ident, steps=page.undo_stack.index() - before, tab=page.motion_inspector.tabs.currentIndex()))
        wait(900)
        shot('D3-applied')
        page.undo_stack.undo()
        check('D: 撤销退回加之前', page.undo_stack.index() == before)

    def on_cut():
        from ..timeline.studio_transitions import KEY
        ready()
        timeline = page.timeline
        track, clip = video_clips()[0]
        box = timeline._media_clip_rect('video', track.id, clip.id)
        click(box.right() - 2, box.center().y())
        pointer(timeline.mapToGlobal(QPoint(round(box.right()), round(box.center().y()))))
        picked = palette_effects.picked(page)
        dialog = key(0x20, 0x39)
        if not check('E: 点剪接点后按 Ctrl+空格，出现给剪接点用的小输入框', dialog is not None and picked.what == 'cut', dict(picked=str(picked))):
            return
        shot('E1-small-box')
        before = page.undo_stack.index()
        type_in('故障')
        hit = enter()
        rows = page.project.studio_state.get(KEY, [])
        check('E: 回车后过渡加在这个剪接点上，动效页停在过渡', len(rows) == 1 and (rows[0].get('look') or {}).get('id') == hit.ident.partition(':')[2]
              and page.undo_stack.index() == before + 1 and page.effects_library.isVisible(), dict(hit=hit.ident, rows=rows))
        shot('E2-applied')
        page.undo_stack.undo()
        check('E: 撤销后过渡没了', not page.project.studio_state.get(KEY))

    def closing():
        ready()
        timeline = page.timeline
        track, clip = video_clips()[1]
        box = timeline._media_clip_rect('video', track.id, clip.id)
        pointer(page.video.mapToGlobal(QPoint(80, 60)))
        before = (timeline.playhead_ms, timeline.selected_video_clip_id, page.undo_stack.index())
        key(0x20, 0x39)
        was = palette() is not None
        click(box.center().x(), box.center().y())
        after = (timeline.playhead_ms, timeline.selected_video_clip_id, page.undo_stack.index())
        check('F: 点时间轴就关掉，这一下不选片段、不动播放头', was and palette() is None and before == after, dict(before=before, after=after))
        click(box.center().x(), box.center().y())
        check('F: 再点一下照常选中片段', timeline.selected_video_clip_id == clip.id, timeline.selected_video_clip_id)
        ready()
        was = key(0x20, 0x39) is not None
        window.activateWindow()
        check('F: 后面的窗口到前面来时也关掉', wait(1500, until=lambda: palette() is None) and was)
        ready()
        was = key(0x20, 0x39) is not None
        QTest.keyClick(palette().query, Qt.Key.Key_Escape)
        wait(300)
        check('F: Esc 照常关掉', was and palette() is None)

    def input_method():
        ready()
        dialog = key(0xE5, 0x39)
        check('G: 输入法吃掉空格（VK_PROCESSKEY，扫描码 0x39）时照样打开', dialog is not None)
        ready()
        dialog = key(0xE5, 0x1E)
        check('G: 输入法吃掉的是别的键时不打开', dialog is None)
        ready()
        user32.PostThreadMessageW(ctypes.windll.kernel32.GetCurrentThreadId(), WM_HOTKEY, HOTKEY_ID, 0)
        check('G: 登记的热键消息（WM_HOTKEY）能打开', wait(1500, until=lambda: palette() is not None))
        wait(300)
        check('G: 私有桌面上没有登记真的系统热键', not page.palette_key.possible and not page.palette_key.held)
        ready()

    def text_view():
        from ..studio.tool_panel_pages import show_tool_panel
        from ..timeline.studio_transitions import KEY

        def press(virtual_key, scan):
            hwnd = ctypes.c_void_p(int(window.winId()))
            user32.PostMessageW(hwnd, 0x0100, virtual_key, 1 | scan << 16)
            user32.PostMessageW(hwnd, 0x0101, virtual_key, 1 | scan << 16 | 0xC0000000)
            wait(350)

        def on_row(ident, twice=False):
            item = rows.item_of(ident)
            rows.scrollToItem(item)
            at = rows.visualItemRect(item).topLeft() + QPoint(40, 12)
            QTest.mouseClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=at)
            if twice:
                QTest.mouseDClick(rows.viewport(), Qt.MouseButton.LeftButton, pos=at)
            wait(900)

        def timed(name, call):
            begun = time.perf_counter()
            answer = call()
            app.processEvents()
            result['metrics'].setdefault('text_view_ms', {})[name] = round((time.perf_counter() - begun) * 1000, 1)
            return answer

        ready()
        host, timeline = page.motion_page, page.timeline
        page.select_cue(page.project.cues[0].id)
        page._manual_selection_hold = True
        page._seek(1.5)
        show_tool_panel(page, 'motion')
        host.show_segment(0)
        wait(1200)
        timed('switch', lambda: QTest.mouseClick(host.views['list'], Qt.MouseButton.LeftButton))
        wait(900)
        view, rows = host.text_view, host.text_view.list
        shown = sum(rows.viewport().rect().contains(rows.visualItemRect(rows.item(at))) for at in range(rows.count()))
        check('H: 点清单按钮后整页是文字，每 26 像素高就有一个名字', view.isVisible() and shown >= rows.height() // 26 >= 10,
              dict(shown=shown, height=rows.height()))
        shot('H1-list')
        cue, before = page.selected_cue_id, page.undo_stack.index()
        on_row('motion:entry:float_up')
        check('H: 点一下在原地展开预览，没有改动工程', rows.open_ident == 'motion:entry:float_up' and view.card.isVisible()
              and page.undo_stack.index() == before, rows.open_ident)
        order = [row.ident for row in rows.rows()]
        press(0x28, 0x50)
        check('H: 下方向键（真实按键消息）走到下一个效果，字幕选择没被换掉',
              rows.open_ident == order[order.index('motion:entry:float_up') + 1] and page.selected_cue_id == cue,
              dict(open=rows.open_ident, cue=page.selected_cue_id))
        before = page.undo_stack.index()
        on_row('motion:entry:char_pop')
        shot('H2-open')
        press(0x0D, 0x1C)
        check('H: 回车套用，一步可撤销，这行显示已套用', page.undo_stack.index() == before + 1 and view.card.on
              and 'motion:entry:char_pop' in rows.applied, dict(steps=page.undo_stack.index() - before))
        shot('H3-applied')
        page.undo_stack.undo()
        wait(400)
        check('H: 撤销后这行回到没套用', not view.card.on)
        playhead = timeline.playhead_ms
        rows.setFocus()
        press(0x27, 0x4D)
        check('H: 清单有焦点时右方向键仍是时间轴的（逐帧）', timeline.playhead_ms != playhead, (playhead, timeline.playhead_ms))
        timed('search', lambda: host.search.setText('故障'))
        wait(500)
        families = [row.family for row in rows.rows()]
        check('H: 搜索同时列出字幕动效、画面效果和过渡', len(set(families)) == 3, {name: families.count(name) for name in set(families)})
        shot('H4-search')
        host.search.clear()
        track, clip = video_clips()[0]
        box = timeline._media_clip_rect('video', track.id, clip.id)
        click(box.left() + box.width() * .4, box.center().y())
        show_tool_panel(page, 'motion')
        host.show_segment(1)
        wait(600)
        before = page.undo_stack.index()
        timed('open a look', lambda: view.open('effect:digital_glitch'))
        wait(1500)
        shot('H5-look')
        on_row('effect:digital_glitch', twice=True)
        check('H: 双击把画面效果加到选中的片段', [row['id'] for row in video_clips()[0][1].effects.get('fxStack', [])] == ['digital_glitch']
              and page.undo_stack.index() == before + 1, video_clips()[0][1].effects.get('fxStack'))
        wait(1200)
        shot('H6-look-applied')
        page.undo_stack.undo()
        host.show_segment(2)
        wait(500)
        view.open('transition:impact_zoom')
        wait(1200)
        QTest.mouseClick(view.card.button, Qt.MouseButton.LeftButton)
        wait(800)
        records = page.project.studio_state.get(KEY, [])
        check('H: 套用按钮把过渡加到剪接点', len(records) == 1 and (records[0].get('look') or {}).get('id') == 'impact_zoom', records)
        shot('H7-transition')
        page.undo_stack.undo()
        drawer = page.context_drawer
        was = drawer.minimumWidth(), drawer.maximumWidth()
        drawer.setMinimumWidth(0)
        drawer.setFixedWidth(300)
        wait(700)
        button = view.card.button
        inside = view.card.rect().contains(QRect(button.mapTo(view.card, QPoint(0, 0)), button.size()))
        check('H: 面板收窄到 300 时套用按钮仍完整', rows.narrow and inside, dict(width=view.width()))
        shot('H8-narrow')
        drawer.setMinimumWidth(was[0])
        drawer.setMaximumWidth(was[1])
        host.show_segment(0)
        QTest.mouseClick(host.views['cards'], Qt.MouseButton.LeftButton)
        wait(900)
        check('H: 切回卡片后一切照旧', page.motion_inspector.isVisible() and page.motion_targets.isVisible() and not view.isVisible())
        host.search.setText('淡入')
        wait(500)
        shot('H9-cards-search')
        host.search.clear()

    def run_all():
        nonlocal page
        try:
            software_video()
            window.showMaximized()
            wait(1500)
            window.open_studio_project(str(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])))
            studio = lambda: window.built_page('studio')  # noqa: E731
            opened = wait(120000, lambda: studio() is not None and studio().project is not None and studio().isVisible()
                          and not window._studio_loading_session.active and studio()._readiness.ready)
            if check('工程在工作台里打开', opened):
                page = studio()
                page.volume_slider.setValue(0)
                wait(3000)
                page.timeline.set_playhead(10000)
                page._command_callbacks['split_at_playhead']()
                page._seek(4.)
                wait(2500)
                parts = [p for p in (os.environ.get('TWOBYTEASR_ACCEPTANCE_PARTS') or 'A,B,C,D,E,F,G,H').split(',') if p]
                for name, part in (('A', whole_search), ('B', corners), ('C', on_clip), ('D', on_caption), ('E', on_cut), ('F', closing),
                                   ('G', input_method), ('H', text_view)):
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
