"""Real-window check: 视频 page list, keyframe keys, 调色 live write and Looks, moved cards (2026-12-05).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=video-panel-color`` (isolated data, from
``scripts/verify_video_panel_color_headed.py``; source or frozen). It opens a copied sample
project through the normal entry, selects the video clip and then:

* 视频 page: one list (位置 / 缩放 / 旋转 / 不透明度) with the 等比 link, no preview picture;
* keys: Shift+→ moves a few frames, Ctrl+→ one second, Alt+K keys the chosen row, [ jumps back;
* easing: drag from 0% to 58% one point at a time, sampling the live transform and capturing the editor;
* main canvas: a right-click inside the selected clip asks for the fit menu; 铺满画布 is one step;
* 调色: a slider change shows on the canvas first and writes itself once (one undo step);
  a Look lays over it, thumbnails and the curve's channel levels appear;
* moved cards: 绿幕抠像 on 蒙版, 默认转场 under 动效 · 过渡, 画布背景 from 「•••」 设置, the two
  样式 sections hidden.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QContextMenuEvent, QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    result = dict(checks=[], metrics={}, errors=[], passed=False, pid=os.getpid(),
                  executable=os.path.realpath(__import__('sys').executable),
                  frozen=bool(getattr(__import__('sys'), 'frozen', False)))
    project_path = Path(os.environ['TWOBYTEASR_STARTUP_PROJECT'])

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(0.005)
        return until() if until is not None else True

    def shot(widget, name):
        try:
            widget.grab().save(str(output / name))
        except Exception:  # noqa: BLE001 - a picture is evidence, not a check
            pass

    def live_clip(page, clip_id):
        return next(c for t in page.project.video_tracks for c in t.clips if c.id == clip_id)

    def video_page(page, track, clip):
        from ..studio import video_property_keys as keys
        from ..studio.tool_panel_pages import show_tool_panel
        show_tool_panel(page, 'video')
        listing = page.video_motion_list
        check('视频 page shows the one list', settle(6000, until=lambda: listing.isVisible()
                                                     and listing.rows['opacity'].track.width() > 40))
        check('rows are 位置 / 缩放 / 旋转 / 不透明度, 等比 on the 缩放 row',
              list(listing.rows) == ['position', 'scale', 'rotation', 'opacity']
              and listing.rows['scale'].isAncestorOf(page.video_scale_link), list(listing.rows))
        check('no preview picture and no 适配 control on the page',
              getattr(page, 'video_transform_stage', None) is None and not page.video_fit_mode.isVisible())
        shot(page.context_panel, 'video-page.png')
        # Keys, as a user presses them, with the timeline focused.
        page.timeline.setFocus()
        page._seek(2.0, cut_jump=True)
        page.timeline.set_playhead(2000)
        settle(400)
        before = int(page.timeline.playhead_ms)
        QTest.keyClick(page.timeline, Qt.Key_Right, Qt.ShiftModifier)
        settle(400)
        five = int(page.timeline.playhead_ms) - before
        QTest.keyClick(page.timeline, Qt.Key_Right, Qt.ControlModifier)
        settle(400)
        second = int(page.timeline.playhead_ms) - before - five
        result['metrics']['keys'] = dict(shift_right_ms=five, ctrl_right_ms=second)
        check('Shift+→ moves a few frames (not a second)', 60 <= five <= 300, five)
        check('Ctrl+→ moves one second', 900 <= second <= 1100, second)
        QTest.mouseClick(page.video_rotation.lineEdit(), Qt.LeftButton, pos=QPoint(4, 6))  # picks the 旋转 row
        settle(200)
        group = keys.active_group(page)
        check('touching the 旋转 number picks that row', group == 'rotation', group)
        page.timeline.setFocus()
        QTest.keyClick(page.timeline, Qt.Key_K, Qt.AltModifier)
        settle(600)
        keyed = (live_clip(page, clip.id).effects or {}).get('video_keyframes') or {}
        check('Alt+K keys the chosen row at the playhead', bool(keyed.get('rotation')), dict(group=group, keyed=sorted(keyed)))
        at = int(page.timeline.playhead_ms)
        QTest.keyClick(page.timeline, Qt.Key_Right, Qt.ControlModifier)
        settle(300)
        QTest.keyClick(page.timeline, Qt.Key_BracketLeft)
        settle(500)
        check('[ jumps back to the keyframe', abs(int(page.timeline.playhead_ms) - at) <= 50,
              dict(key=at, now=int(page.timeline.playhead_ms)))
        page.undo_stack.undo()
        settle(300)

    def ease_rails(page, _track, clip):
        from ..studio import video_property_keys as keys
        from ..timeline import easing

        steps = page.undo_stack.index()

        def seek(at):
            page._seek(at / 1000, cut_jump=True)
            page.timeline.set_playhead(at)
            settle(140)

        def rotation():
            return page._multitrack_preview_layers(2200)[0]['transform']['rotation']

        editor = page.video_ease_editor
        graph = editor.curve

        def mouse(kind, pos, button, buttons):
            # The isolated desktop has no active system pointer. Deliver the
            # actual Qt mouse events to the graph in the open native window.
            event = QMouseEvent(kind, QPointF(pos), QPointF(graph.mapToGlobal(pos)),
                                button, buttons, Qt.NoModifier)
            QApplication.sendEvent(graph, event)

        try:
            page.video_motion_list.select('rotation')
            for at in (1000, 3400):
                seek(at)
                keys.key_active(page)
            page.video_rotation.setValue(30)
            page.video_rotation.editingFinished.emit()
            seek(2200)
            page.video_motion_list.refresh(force=True)
            area = page.context_drawer.currentWidget()
            area.ensureWidgetVisible(editor, 0, 12)
            settle(220)
            box = graph.box()
            start = box.bottomLeft()
            check('linear easing starts at both rail endpoints',
                  editor.shown_curve() == 'linear'
                  and (editor.influence('out'), editor.influence('in')) == (0, 0)
                  and graph.handle_points('linear') == {'out': box.bottomLeft(), 'in': box.topRight()}
                  and editor.modes['linear'].isChecked() and editor.presets[0].isChecked()
                  and not editor.visibleRegion().isEmpty() and graph.isVisible()
                  and abs(rotation() - 15) < .01,
                  dict(editable=editor.editable(), graph_visible=graph.isVisible(),
                       visible_region=str(editor.visibleRegion().boundingRect()), rotation=rotation()))
            check('easing screenshot at 0%', editor.grab().save(str(output / 'ease-00.png')))

            before_drag = page.undo_stack.index()
            rotations = [rotation()]
            percents = []
            mouse(QEvent.Type.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
            for target in range(1, 59):
                pos = start + QPointF(box.width() * target / 100, 0)
                mouse(QEvent.Type.MouseMove, pos, Qt.NoButton, Qt.LeftButton)
                settle(25)
                percents.append((editor.influence('out'), editor.influence('in')))
                rotations.append(rotation())
                if target in (10, 58):
                    check(f'easing screenshot at {target}%',
                          editor.grab().save(str(output / f'ease-{target:02d}.png')))
            jumps = [a - b for a, b in zip(rotations, rotations[1:])]
            result['metrics']['ease_drag'] = dict(percents=percents, rotation_at_0_10_58=[rotations[i] for i in (0, 10, 58)],
                                                  first_step_degrees=jumps[0], max_step_degrees=max(jumps))
            check('all 58 steps preview a continuous change on one side',
                  percents == [(i, 0) for i in range(1, 59)] and all(0 < step < .5 for step in jumps)
                  and page.undo_stack.index() == before_drag
                  and not any(button.isChecked() for button in (*editor.modes.values(), *editor.presets)))
            mouse(QEvent.Type.MouseButtonRelease, pos, Qt.LeftButton, Qt.NoButton)
            committed = live_clip(page, clip.id).effects['video_keyframes']['rotation'][0][2]
            check('releasing commits the 58% easing once',
                  committed == easing.from_influence(58, 0) and page.undo_stack.index() == before_drag + 1)
            if committed != easing.from_influence(58, 0):
                return
            mouse(QEvent.Type.MouseButtonDblClick, graph.handle_points(committed)['out'].toPoint(),
                  Qt.LeftButton, Qt.LeftButton)
            check('double-clicking the handle across the midpoint restores linear',
                  editor.shown_curve() == 'linear' and editor.modes['linear'].isChecked() and editor.presets[0].isChecked())
        finally:
            while page.undo_stack.index() > steps:
                page.undo_stack.undo()
            settle(200)

    def canvas(page, track, clip):
        from ..studio import canvas_fit_menu
        scene = page.video_compositor
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        settle(800)
        frame = scene._layer_frames.get(clip.id)
        asked = []
        scene.context_menu_requested.disconnect()
        scene.context_menu_requested.connect(asked.append)
        if frame is not None:
            inside = frame[1].map(frame[0].center()).toPoint()
            scene.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, inside, scene.mapToGlobal(inside)))
        check('right-click on the selected clip asks for the fit menu', frame is not None and len(asked) == 1)
        canvas_fit_menu.install(page)
        menu = canvas_fit_menu.fit_menu(page)
        check('fit menu says 适应画布 / 铺满画布', [a.text() for a in menu.actions()] == ['适应画布', '铺满画布'])
        steps = page.undo_stack.index()
        canvas_fit_menu.apply_fit(page, 'cover')
        settle(400)
        check('铺满画布 sets the fit as one undo step',
              live_clip(page, clip.id).transform.fit_mode == 'cover' and page.undo_stack.index() == steps + 1,
              dict(fit=live_clip(page, clip.id).transform.fit_mode, steps=page.undo_stack.index() - steps))
        page.undo_stack.undo()
        settle(300)

    def colour(page, track, clip):
        from ..playback import color_grading_engine as color
        from ..studio.tool_panel_pages import show_tool_panel
        show_tool_panel(page, 'color')
        panel = page._color_panel
        check('调色 opens on the clip', settle(6000, until=lambda: panel is not None and panel.isVisible() and panel.identity))
        check('基础校正, 色轮, Looks first; no 应用到片段',
              list(panel.sections)[:3] == ['basic', 'wheels', 'looks'] and not hasattr(panel, 'apply_button'))
        steps = page.undo_stack.index()
        slider = panel.basic['exposure'][0]
        for value in (15, 30, 45):
            slider.setValue(value)
            settle(40)
        previewed = (page._video_effects_preview_overrides.get(clip.id) or {}).get(color.GRADE) or {}
        check('the change shows before it is written', previewed.get('exposure') == .45
              and not (live_clip(page, clip.id).effects or {}).get(color.GRADE), previewed)
        # 2026-12-20 (user: the rows were thin): a thick track that fills from its middle mark, a 16 px
        # knob (the draft drew 20, the user asked for smaller) and a value that shows its sign.
        box = panel.basic['exposure'][1]
        look = dict(knob=slider.knob_rect().width(), track=slider.track_rect().height(), text=box.text(),
                    fill=[slider.fill_rect().left(), slider.fill_rect().right()], zero=slider.zero_x(),
                    at=slider.knob_rect().center().x(), box=box.height())
        check('调色 row: 16 px knob, 8 px track, the fill runs from the middle mark to the knob, +0.45 shown',
              look['knob'] == 16 and look['track'] == 8 and look['text'] == '+0.45'
              and look['fill'] == [look['zero'], look['at']] and look['at'] > look['zero'], look)
        result['metrics']['color_row'] = look
        wrote = settle(3000, until=lambda: page.undo_stack.index() == steps + 1)
        settle(500)
        check('it writes itself once (one undo step)', wrote and page.undo_stack.index() == steps + 1
              and (live_clip(page, clip.id).effects or {}).get(color.GRADE, {}).get('exposure') == .45,
              page.undo_stack.index() - steps)
        panel.look_buttons['film-warm'].click()
        settle(200)
        check('a Look lays over the grade', panel.look is not None and panel.draft.get('exposure') == .45
              and panel.draft.get('temperature', 0) > 0)
        ready = settle(10000, until=lambda: panel.curve.histogram is not None
                       and not panel.look_buttons['cyber-neon'].icon().isNull())
        check('Look thumbnails and the curve channel levels appear', ready)
        settle(800, until=lambda: not panel.commit_timer.isActive())
        panel.sections['curves'].set_expanded(True)
        settle(300)
        shot(panel, 'color-page.png')
        shot(panel.scroll.widget(), 'color-page-content.png')
        result['metrics']['color_steps'] = page.undo_stack.index() - steps

    def moved(page):
        from ..studio.tool_panel_pages import show_tool_panel
        check('绿幕抠像 is on the 蒙版 page', page.mask_page.isAncestorOf(page.video_chroma_card))
        show_tool_panel(page, 'motion')
        page.motion_page.show_segment(2)
        settle(1500)
        check('默认转场 is under 动效 · 过渡', page.default_transition_card.isVisibleTo(page.motion_page))
        shot(page.motion_page, 'motion-transition.png')
        page.motion_page.show_segment(0)
        settle(300)
        check('默认转场 hides on the other 动效 segments', not page.default_transition_card.isVisibleTo(page.motion_page))
        groups = dict(page._studio_overflow_groups)
        page.canvas_background_button.click()
        settle(600)
        dialog = getattr(page, '_canvas_background_dialog', None)
        check('画布背景 opens from 「•••」 设置', page.canvas_background_button in groups.get('设置', ())
              and dialog is not None and dialog.isVisible())
        if dialog is not None:
            shot(dialog, 'canvas-background.png')
            dialog.close()
        check('样式 page: 高级位置与对齐 and 当前字幕 are hidden',
              page.style_retired_sections.isHidden() and not page.cue_text.isVisibleTo(page))

    def edit_smoke(page, track, clip):
        import numpy as np
        from PIL import Image
        from ..studio.video_keyframe_editor import property_command, MOTION
        steps = page.undo_stack.index()
        try:
            page._seek(4.,cut_jump=True)
            settle(350)
            page.timeline.set_playhead(4000)
            begin = time.perf_counter()
            page._split_video_at_playhead()
            cut_ms = (time.perf_counter()-begin)*1000
            check('split committed without a one-second pause',page.undo_stack.index()==steps+1 and cut_ms<100,cut_ms)
            page.undo_stack.undo()
            track,clip = page._selected_video_clip()
            button = page.video_motion_list.rows['position'].keys.diamond
            n=page.undo_stack.index()
            begin=time.perf_counter()
            QTest.mouseClick(button,Qt.LeftButton)
            key_ms=(time.perf_counter()-begin)*1000
            check('key committed without a one-second pause',page.undo_stack.index()==n+1 and key_ms<100,key_ms)
            page.undo_stack.undo()
            keys = dict(position_x=[[2000,.50,'linear'],[6000,.56,'linear']],
                        scale_x=[[2000,1.,'linear'],[6000,1.2,'linear']],
                        scale_y=[[2000,1.,'linear'],[6000,1.2,'linear']])
            page.undo_stack.push(property_command(page.project,track.id,clip.id,MOTION,clip.effects.get(MOTION),keys,'窗口验收'))
            page._razor_video_clip_at(track.id,clip.id,4000)
            page._seek(2.8,cut_jump=True)
            settle(550)
            page._toggle_playback()
            settle(300)
            observations=[]
            for i in range(18):
                path=output/'motion-sample.png'
                page.video.controller.screenshot_to_file(path,mode='window',fast=True)
                with Image.open(path) as img:
                    brightness=float(np.asarray(img.convert('L').resize((80,45))).mean())
                observations.append([page.timeline.playhead_ms,brightness,page.video._video_overlay_epoch])
                settle(85)
            page.video.set_paused(True)
            result['metrics']['native_motion_samples']=observations
            check('native samples cover cut with no black or epoch reset',
                  observations[0][0]<4000<observations[-1][0] and min(x[1] for x in observations)>2
                  and len({x[2] for x in observations})==1,observations)
        finally:
            while page.undo_stack.index()>steps: page.undo_stack.undo()

    def run_all():
        page = None
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            settle(1500)
            studio = lambda: window.built_page('studio')  # noqa: E731
            window.open_studio_project(str(project_path))
            opened = settle(60000, until=lambda: studio() is not None and studio().project is not None
                            and studio().isVisible() and not window._studio_loading_session.active)
            check('the sample project opens in the editor', opened)
            if opened:
                page = studio()
                settle(2500)
                track = next((t for t in page.project.video_tracks if t.clips), None)
                check('the project has a video clip', track is not None)
                if track is not None:
                    clip = track.clips[0]
                    page._video_clip_selected(track.id, clip.id)
                    settle(800)
                    easing_only = os.environ.get('TWOBYTEASR_ACCEPTANCE_EASING_ONLY') == '1'
                    if easing_only:
                        from ..studio.tool_panel_pages import show_tool_panel
                        show_tool_panel(page, 'video')
                        settle(6000, until=lambda: getattr(page, 'video_ease_editor', None) is not None
                               and page.video_ease_editor.isVisible())
                    for step in ((ease_rails, edit_smoke) if easing_only and os.environ.get("TWOBYTEASR_ACCEPTANCE_EDIT_SMOKE") else (ease_rails,) if easing_only else (video_page, canvas, colour)):
                        try:
                            step(page, track, clip)
                        except Exception:  # noqa: BLE001 - keep checking the rest
                            result['errors'].append(traceback.format_exc())
                    if not easing_only:
                        moved(page)
                    shot(window, 'window.png')
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
        if page is not None:
            page.undo_stack.setClean()                              # a copied project: nothing to keep
        result['passed'] = bool(result['checks']) and all(c['passed'] for c in result['checks']) and not result['errors']
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
