"""Real-window check of the editing fixes of 2026-12-15 (one canvas, Looks, pictures, waveform).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=canvas-fixes`` (isolated data, from
``scripts/verify_canvas_fixes_headed.py``). Mouse events go to the timeline widget; the pointer is not moved.

* A: a text layer over the film, the film's track hidden, then its clip deleted: the canvas stays black and the text stays.
* B: an upright green-screen film, keyed, alone on the canvas: same canvas, no green, nothing outside it, also playing.
* C: Looks 工作室 opens with no clip selected, and says why when the track is locked.
* D: a picture is pulled out to the left by its edge.
* E: the volume line dragged up and down: the waveform grows and shrinks while it is held, and after undo.

2026-12-16, not run unless asked for (``--parts F,G,H``):

* F: G with one of two clips chosen: only that one gets louder, its waveform and its number follow.
* G: both frame holds from the right-click menu: the player shows the same picture before and after two seconds.
* H: a keyed clip copied, the paste dialog, the other clip keyed as well; Looks with a caption chosen says what it opened.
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
    from PySide6.QtGui import QImage, QMouseEvent, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], shots=[], passed=False, pid=os.getpid(),
                  frozen=bool(getattr(sys, 'frozen', False)), executable=sys.executable)
    hook = sys.excepthook
    page = None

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
        """On a machine whose graphics device cannot start, play through the app's own software level."""
        from ..playback import mpv_graphics
        use = os.environ.get('TWOBYTEASR_ACCEPTANCE_SOFTWARE_VIDEO') == '1'
        if use:
            mpv_graphics.remembered = lambda identity, *, now=None: 3
        result['metrics']['video_route'] = 'software (WARP)' if use else 'normal'

    def seek(ms):
        page._seek(ms / 1000)
        wait(8000, until=lambda: not page.video._playback_clock.exact_seek_pending)
        wait(900)

    def canvas(name, whole=True):
        """What the player shows (its overlays included) inside the canvas, as RGB; the window with it in place is kept."""
        path = output / f'{name}-player.png'
        page.video.controller.screenshot_to_file(str(path), mode='window', fast=True)
        wait(2500, until=path.is_file)
        wait(150)
        picture = QImage(str(path))
        if whole:
            shot = window.grab()
            painter = QPainter(shot)
            place = page.video.mapTo(window, QPoint(0, 0))
            painter.drawPixmap(place.x(), place.y(), page.video.width(), page.video.height(), QPixmap.fromImage(picture))
            painter.end()
            shot.save(str(output / f'{name}.png'))
            result['shots'].append(f'{name}.png')
        ratio = picture.width() / max(1, page.video.width())
        area = page.video_compositor.geometry()
        part = picture.copy(round(area.x() * ratio), round(area.y() * ratio), round(area.width() * ratio),
                            round(area.height() * ratio)).convertToFormat(QImage.Format.Format_RGB888)
        rows = np.frombuffer(bytes(part.constBits()), np.uint8).reshape(part.height(), part.bytesPerLine())
        return rows[:, :part.width() * 3].reshape(part.height(), part.width(), 3).astype(int), area

    def aspect(area):
        return round(area.width() / max(1, area.height()), 3)

    def track_of(clip_id):
        return next((track, clip) for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)

    def put(name, at, effects=None):
        """A clip of a pool asset on a new track, through the same undoable command the pool uses."""
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import add_video_clip, create_video_track
        asset = next(a for a in page.project.media_pool if a.display_name == name)
        made = {}

        def change(working):
            track = create_video_track(working)
            clip = add_video_clip(working, track.id, asset.asset_id, timeline_in_ms=at)
            clip.effects.update(effects or {})
            made.update(track=track.id, clip=clip.id)
        page.undo_stack.push(media_graph_command(page.project, 'acceptance', change))
        wait(1500)
        return made['track'], made['clip']

    def edge_drag(row, start_ms, end_ms):
        timeline = page.timeline

        def send(kind, x, buttons):
            point = QPointF(x, row.center().y())
            button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
            app.sendEvent(timeline, QMouseEvent(kind, point, QPointF(timeline.mapToGlobal(point)), button, buttons,
                                                Qt.KeyboardModifier.NoModifier))
        left, right = timeline._time_to_x(start_ms) + 2, timeline._time_to_x(end_ms)
        send(QEvent.Type.MouseMove, left, Qt.MouseButton.NoButton)
        send(QEvent.Type.MouseButtonPress, left, Qt.MouseButton.LeftButton)
        for step in range(1, 9):
            send(QEvent.Type.MouseMove, left + (right - left) * step / 8, Qt.MouseButton.LeftButton)
            wait(30)
        timeline.grab().save(str(output / 'D-held.png'))
        send(QEvent.Type.MouseButtonRelease, right, Qt.MouseButton.NoButton)
        wait(700)

    def layers(name):
        scene = page.video_compositor
        result['metrics'].setdefault('layers', {})[name] = dict(
            visible=scene.isVisible(), pixmap=repr(getattr(scene, '_composition_pixmap', None)), clock_only=page.video._clock_only,
            placeholder=[w.objectName() or type(w).__name__ for w in page.video.findChildren(QWidget) if w.isVisible()],
            native=[getattr(scene, '_native_frames', None) is not None, len(getattr(scene, '_native_frames', ()) or ())],
            base=(scene._base_layer or {}).get('clip_id'), layers=[l.get('clip_id') for l in scene._layers],
            effects=[l.get('effects') for l in scene._layers], composes=scene._composes_base,
            players={key: dict(player.performance_snapshot(), image=player.image.isNull(), error=str(getattr(player, 'error', '')))
                     for key, player in scene._players.items()})

    def one_canvas():
        from ..studio.text_canvas_editor import new_text
        film_track, film = page.project.video_tracks[0], page.project.video_tracks[0].clips[0].id
        seek(2500)
        _, area = canvas('A0-film')
        whole = aspect(area)
        check('A: 主片的画幅就是工程画幅 16:9', abs(whole - 16 / 9) < .02, whole)
        new_text(page)
        wait(2500)
        text = next(clip.id for track in page.project.video_tracks for clip in track.clips if clip.id != film)
        at = int(track_of(text)[1].timeline_in_ms) + 1200
        seek(at)
        for name, act in (('A1-hidden', lambda: page._video_track_action(film_track.id, 'enabled')),
                          ('A2-deleted', lambda: delete(film))):
            act()
            wait(2500)
            seek(at)
            rgb, area = canvas(name)
            layers(name)
            light = rgb.min(axis=2)
            tall, wide = light.shape
            words = light[tall * 2 // 5:tall * 3 // 5, wide // 4:wide * 3 // 4]         # the title's own place, not the tools beside it
            facts = dict(aspect=aspect(area), corner=rgb[12, 12].tolist(), background=int(np.median(light)),
                         text_share=round(float((words > 150).mean()), 4))
            check(f'A: {name}: 背景是黑的不是白的，文字看得到，画幅不变',
                  facts['background'] < 25 and .02 < facts['text_share'] < .6 and abs(facts['aspect'] - whole) < .02, facts)
            page.undo_stack.undo() if name == 'A1-hidden' else None
            wait(1200)
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        wait(2000)
        return whole

    def delete(clip_id):
        from ..timeline.studio_track_delete import delete_clips
        delete_clips(page, track_of(clip_id)[0].id, [clip_id])

    def green_screen(whole):
        film_track = page.project.video_tracks[0].id
        _, clip = put('green.mp4', 0, dict(chromaKey=dict(enabled=True, color='#00FF00', similarity=.3, smoothness=.08)))
        seek(2000)
        canvas('B0-over-the-film')
        layers('B0')
        page._video_track_action(film_track, 'enabled')
        wait(2500)
        seek(2000)

        def facts(rgb, area):
            red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
            spill = (green > red + 60) & (green > blue + 60)
            subject = (red > 150) & (green < 110)
            return dict(aspect=aspect(area), green_share=round(float(spill.mean()), 4), subject_share=round(float(subject.mean()), 4),
                        corner=rgb[12, 12].tolist())

        def good(f):
            return abs(f['aspect'] - whole) < .02 and f['green_share'] < .002 and f['subject_share'] > .01 and max(f['corner']) < 25
        still = facts(*canvas('B1-alone'))
        layers('B1')
        check('B: 只剩抠好的竖屏绿幕：画幅不变、没有绿边、外面是黑的', good(still), still)
        page.video.set_paused(False)
        seen = []
        for number in range(4):
            wait(700)
            seen.append(facts(*canvas(f'B2-playing-{number}', whole=number == 2)))
        page.video.set_paused(True)
        wait(600)
        check('B: 播放中也一样', all(good(f) for f in seen), seen)
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        wait(2000)

    def looks():
        from PySide6.QtTest import QTest
        timeline = page.timeline
        seek(3000)
        page.context_drawer.setCurrentIndex(page.color_tab_index)
        wait(2500)
        button = page._color_panel.looks.open_button
        area = button.parentWidget()
        while area is not None and not hasattr(area, 'ensureWidgetVisible'):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(button)
        wait(400)

        def press(name):
            """The button itself, clicked; what is selected at that moment is written down."""
            chosen = dict(segments=sorted(timeline.selected_segment_ids), clip=timeline.selected_video_clip_id)
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            opened = wait(6000, until=lambda: getattr(page, '_looks_studio', None) is not None and page._looks_studio.isVisible())
            wait(2500 if opened else 300)
            (page._looks_studio if opened else window).grab().save(str(output / f'C-{name}.png'))
            facts = dict(chosen, opened=opened, said=page._color_panel.status.text())
            if opened:
                page._looks_studio.reject()
                wait(1500)
            return opened, facts

        cue = page.project.cues[0]
        page.select_cue(cue.id)
        timeline.selected_segment_ids = set()
        timeline.selected_video_clip_id = ''
        wait(600)
        opened, facts = press('nothing-selected')
        check('C: 没选视频片段时点按钮也能打开 Looks 工作室', opened and not facts['segments'] and not facts['clip'], facts)
        track, film = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
        page._video_clip_selected(track.id, film.id)
        wait(600)
        opened, facts = press('film-selected')
        check('C: 选中视频片段时也能打开', opened, facts)
        page._video_track_action(track.id, 'locked')
        wait(600)
        opened, facts = press('locked')
        check('C: 轨道锁住时不打开，并说明要点哪个锁', not opened and '锁' in facts['said'], facts)
        page._video_track_action(track.id, 'locked')
        wait(500)

    def picture():
        page.timeline.set_visible_window(0, 20000)
        page.timeline.set_snap_enabled(False)
        page.timeline.set_tool_mode('selection')
        track, clip = put('photo.png', 9000)
        before = track_of(clip)[1]
        out_ms, index = int(before.timeline_out_ms), page.undo_stack.index()
        wait(800)
        edge_drag(page.timeline._video_track_rects()[track], 9000, 4000)
        now = track_of(clip)[1]
        facts = dict(now=(now.timeline_in_ms, now.timeline_out_ms), before=(9000, out_ms), steps=page.undo_stack.index() - index)
        check('D: 图片的左边可以往前拉，右边不动，只记一步', abs(now.timeline_in_ms - 4000) < 120 and now.timeline_out_ms == out_ms
              and facts['steps'] == 1, facts)
        page._video_track_action(page.project.video_tracks[0].id, 'enabled')
        seek(4600)
        rgb, _ = canvas('D-picture')
        check('D: 新拉出来的那一段看得到图片', float((rgb.max(axis=2) > 60).mean()) > .2, round(float((rgb.max(axis=2) > 60).mean()), 3))
        page.undo_stack.undo()
        page.undo_stack.undo()
        wait(700)
        check('D: 撤销回到原来的长度', track_of(clip)[1].timeline_in_ms == 9000)
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        wait(1200)

    def waveform():
        from ..studio import timeline_track_gain as gain
        timeline = page.timeline
        timeline.set_waveform_visible(True)
        timeline.set_visible_window(0, 20000)
        wait(30000, until=lambda: page.timeline.waveform_state not in ('LOADING', '') and bool(
            getattr(timeline, '_waveform_tile_cache', None)))
        wait(2500)
        key = next(iter(timeline._audio_track_rects()))
        row = timeline._audio_track_rects()[key]

        def height(name):
            wait(350)
            image = timeline.grab().toImage()
            ratio = image.width() / max(1, timeline.width())
            strip = image.copy(round(timeline.TRACK_HEADER_WIDTH * ratio) + 4, round((row.top() + 8) * ratio),
                               round((timeline._content_right() - timeline.TRACK_HEADER_WIDTH) * ratio) - 8, round((row.height() - 16) * ratio))
            strip.save(str(output / f'E-{name}.png'))
            gray = strip.convertToFormat(QImage.Format.Format_Grayscale8)
            data = np.frombuffer(bytes(gray.constBits()), np.uint8).reshape(gray.height(), gray.bytesPerLine())[:, :gray.width()].astype(int)
            card = int(np.median(data[:3]))
            return round(float((np.abs(data - card) > 10).sum(axis=0).mean()) / ratio, 2)

        def send(kind, y, buttons):
            point = QPointF(x, y)
            button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
            app.sendEvent(timeline, QMouseEvent(kind, point, QPointF(timeline.mapToGlobal(point)), button, buttons,
                                                Qt.KeyboardModifier.NoModifier))
        tall = dict(start=height('0-start'))
        line = gain.segments(timeline, key, row)[0]
        x, y = line.left() + line.width() / 2, line.center().y()
        send(QEvent.Type.MouseButtonPress, y, Qt.MouseButton.LeftButton)
        spent = []
        for name, delta in (('1-held-up', -14), ('2-held-down', 18)):
            for step in range(1, 7):
                began = time.perf_counter()
                send(QEvent.Type.MouseMove, y + delta * step / 6, Qt.MouseButton.LeftButton)
                timeline.repaint()
                spent.append((time.perf_counter() - began) * 1000)
                wait(16)
            tall[name[2:]] = height(name)
            tall[name[2:] + '_db'] = gain.shown_gain(timeline, key)
        window.grab().save(str(output / 'E-window-held.png'))
        send(QEvent.Type.MouseButtonRelease, y + 18, Qt.MouseButton.NoButton)
        tall['released'] = height('3-released')
        page.undo_stack.undo()
        tall['undone'] = height('4-undone')
        tall['step_ms'] = [round(v, 1) for v in spent]
        result['metrics']['waveform'] = tall
        check('E: 按住音量线往上拉，波形变高；往下拉，波形变矮', tall['held-up'] > tall['start'] + 1 > tall['start'] > tall['held-down'] + 1, tall)
        check('E: 松手后保持，撤销回到原样', abs(tall['released'] - tall['held-down']) < 1.5 and abs(tall['undone'] - tall['start']) < 1.5, tall)

    def cut(at):
        """The film in two at ``at``; its two clips."""
        page.timeline.set_visible_window(0, 20000)
        seek(at)
        page._shortcut_split_playhead() if hasattr(page, '_shortcut_split_playhead') else page._command_callbacks['split_at_playhead']()
        wait(1500)
        return page.project.video_tracks[0], *page.project.video_tracks[0].clips[:2]

    def menu_of(track, clip, at_ms, choose=None, name=''):
        """The clip's own right-click menu, opened with a right click on the timeline; ``choose`` is the start of an entry."""
        from PySide6.QtGui import QContextMenuEvent
        from PySide6.QtWidgets import QMenu
        timeline = page.timeline
        row = timeline._video_track_rects()[track.id]
        spot = QPoint(round(timeline._time_to_x(at_ms)), round(row.center().y()))
        done = {}

        def inside():
            menu = QApplication.activePopupWidget()
            if not isinstance(menu, QMenu):
                done['error'] = 'no menu'
                return
            done['entries'] = [action.text() for action in menu.actions() if action.text()]
            if name:
                menu.grab().save(str(output / f'{name}-menu.png'))
            wanted = None
            rows = done['keep'] = [(action, action.menu()) for action in menu.actions()]     # PySide deletes a submenu with the action it came from
            for action, sub in rows:
                for one in (sub.actions() if sub else [action]):
                    if choose and one.text().startswith(choose):
                        wanted = one
                        if sub and name:
                            sub.popup(menu.mapToGlobal(menu.actionGeometry(action).topRight()))
                            wait(300)
                            sub.grab().save(str(output / f'{name}-submenu.png'))
                            sub.close()
            menu.close()
            done['act'] = wanted
        QTimer.singleShot(700, inside)
        app.sendEvent(timeline, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, spot, timeline.mapToGlobal(spot)))
        wait(300)
        if done.get('act') is not None:
            done['act'].trigger()
            wait(1800)
        return done

    def one_clip_volume():
        from PySide6.QtTest import QTest
        timeline = page.timeline
        timeline.set_waveform_visible(True)
        track, left, right = cut(8000)
        page._video_clip_selected(track.id, left.id)
        wait(500)
        page.timeline.setFocus()
        page._command_callbacks['track_gain']()
        wait(900)
        popup = QApplication.activePopupWidget()
        opened = popup is not None and popup.objectName() == 'clipGainPopup'
        if opened:
            popup.spin.setValue(9.)
            wait(700)
            shot = window.grab()
            painter = QPainter(shot)
            painter.drawPixmap(window.mapFromGlobal(popup.mapToGlobal(QPoint(0, 0))), popup.grab())
            painter.end()
            shot.save(str(output / 'F-popup.png'))
            QTest.keyClick(popup.spin, Qt.Key.Key_Return)
            wait(900)
        levels = {clip.linked_video_clip_id: clip.gain_db for lane in page.project.audio_tracks for clip in lane.clips}
        timeline.grab().save(str(output / 'F-after.png'))
        check('F: 选中一段按 G，只有那一段变大声，Enter 确定', opened and levels.get(left.id) == 9. and levels.get(right.id) == 0.
              and QApplication.activePopupWidget() is None, levels)
        page.undo_stack.undo()
        wait(500)
        check('F: 撤销一步就回去', {clip.gain_db for lane in page.project.audio_tracks for clip in lane.clips} == {0.})
        timeline._publish_clip_selection(type(timeline.clip_selection())(set(), set(), set(), 'original'))
        timeline.selected_video_clip_id = ''
        page._command_callbacks['track_gain']()
        wait(900)
        window.grab().save(str(output / 'F-mixer.png'))
        popup = QApplication.activePopupWidget()
        check('F: 什么都没选时 G 还是打开整条音轨的音量', popup is None or popup.objectName() != 'clipGainPopup')
        for widget in app.topLevelWidgets():
            if widget is not window and widget.isVisible():
                widget.close()
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        wait(800)

    def frame_holds():
        track, film = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
        page.timeline.set_visible_window(0, 24000)
        seek(4000)
        there, _ = canvas('G0-at-four', whole=False)
        seek(5500)
        later, _ = canvas('G0-later', whole=False)

        def apart(one, two):
            if one.shape != two.shape:          # a notice above the player made it smaller in between
                rows, columns = (np.linspace(0, two.shape[i] - 1, one.shape[i]).round().astype(int) for i in (0, 1))
                two = two[rows][:, columns]
            return round(float(np.abs(one - two).mean()), 2)
        seek(4000)
        done = menu_of(track, film, 3000, '在播放头插入', 'G')
        spans = [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in page.project.video_tracks[0].clips]       # an edit makes new records
        check('G: 右键「静止帧」插入 2 秒定格，后面往后移', spans[:2] == [(0, 4000), (4000, 6000)] and spans[2][0] == 6000,
              dict(spans=spans, entries=done.get('entries'), error=done.get('error')))
        seek(4300)
        first, _ = canvas('G1-held-first')
        seek(5800)
        second, _ = canvas('G1-held-last', whole=False)
        seek(7500)
        after, _ = canvas('G1-after', whole=False)
        facts = dict(held=apart(first, second), same_as_before=apart(first, there), goes_on=apart(after, later), control=apart(there, later))
        check('G: 定格的 2 秒是同一张画面，过后从原来的地方接着播', facts['held'] < 2 and facts['same_as_before'] < 6 and facts['goes_on'] < 6
              and facts['control'] > 8, facts)
        page.timeline.grab().save(str(output / 'G1-timeline.png'))
        page.undo_stack.undo()
        wait(1500)
        seek(4000)
        menu_of(page.project.video_tracks[0], page.project.video_tracks[0].clips[0], 3000, '从播放头开始定住')
        spans = [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in page.project.video_tracks[0].clips]
        seek(4100)
        first, _ = canvas('G2-held-first', whole=False)
        seek(9000)
        second, _ = canvas('G2-held-last')
        sounds = [(clip.timeline_in_ms, clip.timeline_out_ms) for lane in page.project.audio_tracks for clip in lane.clips]
        facts = dict(spans=spans, held=apart(first, second), same_as_before=apart(second, there), sounds=sounds)
        check('G: 从播放头定住到片段结束，声音还在', len(spans) == 2 and facts['held'] < 2 and facts['same_as_before'] < 6
              and max(end for _, end in sounds) >= spans[-1][1] - 50, facts)
        page.timeline.grab().save(str(output / 'G2-timeline.png'))
        page.undo_stack.undo()
        wait(1500)

    def attributes():
        from ..studio.clip_attributes_ui import PasteAttributesDialog
        from ..timeline.studio_selection import ClipSelection
        _, green = put('green.mp4', 0, dict(chromaKey=dict(enabled=True, color='#00FF00', similarity=.3, smoothness=.08)))
        lane, other = put('green.mp4', 12000)
        track_of(green)[1].transform.scale_x = track_of(green)[1].transform.scale_y = .5
        page._video_track_action(page.project.video_tracks[0].id, 'enabled')
        page.timeline.set_visible_window(0, 26000)
        wait(1000)
        seek(14000)
        before, _ = canvas('H0-not-keyed', whole=False)
        menu_of(track_of(green)[0], track_of(green)[1], 4000, '复制', 'H')
        seen = {}

        def answer():
            dialog = next((w for w in app.topLevelWidgets() if isinstance(w, PasteAttributesDialog) and w.isVisible()), None)
            if dialog is None:
                return
            wait(500)
            dialog.grab().save(str(output / 'H-dialog.png'))
            seen['ticked'] = sorted(dialog.chosen())
            dialog.paste_button.click()
        timer = QTimer(page)
        timer.timeout.connect(lambda: seen or answer())
        timer.start(400)
        menu_of(track_of(other)[0], track_of(other)[1], 15000, '粘贴属性')
        timer.stop()
        wait(1500)
        seek(14000)
        rgb, _ = canvas('H1-pasted')

        def green_share(value):
            return round(float(((value[..., 1] > value[..., 0] + 60) & (value[..., 1] > value[..., 2] + 60)).mean()), 4)
        facts = dict(seen, before=green_share(before), after=green_share(rgb), scale=track_of(other)[1].transform.scale_x)
        check('H: 右键复制、粘贴属性，勾好原片段改过的几项，抠像和大小都贴过去', facts.get('ticked') == ['key', 'place'] and facts['before'] > .1
              and facts['after'] < .002 and facts['scale'] == .5, facts)
        page._video_track_action(page.project.video_tracks[0].id, 'enabled')
        seek(1500)
        page.timeline._publish_clip_selection(ClipSelection(set(), set(), {page.project.cues[0].id}, 'original'))
        page.timeline.selected_video_clip_id = ''
        from ..studio.looks_studio_dialog import open_looks_studio
        dialog = open_looks_studio(page)
        wait(2500)
        said = (dialog.status.text() if dialog else '', page.save_state.text())
        if dialog is not None:
            dialog.grab().save(str(output / 'H-looks.png'))
            dialog.reject()
            wait(1200)
        check('H: 选到字幕时打开 Looks，说明打开的是哪个视频', dialog is not None and '字幕' in said[0] and '字幕' in said[1], said)
        while page.undo_stack.canUndo():
            page.undo_stack.undo()
        wait(800)

    def run_all():
        nonlocal page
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
                page.volume_slider.setValue(0)
                wait(3000)
                parts = [p for p in (os.environ.get('TWOBYTEASR_ACCEPTANCE_PARTS') or 'A,B,C,D,E').split(',') if p]
                whole = 16 / 9
                for name, part in (('A', one_canvas), ('B', lambda: green_screen(whole)), ('C', looks), ('D', picture), ('E', waveform),
                                   ('F', one_clip_volume), ('G', frame_holds), ('H', attributes)):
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
