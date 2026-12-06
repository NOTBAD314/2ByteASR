"""Real-window check: object mask tool, 视频 page cards, keyframe section draft A, caption 视频 page (2026-12-06).

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=mask-keyframes`` (isolated data, from
``scripts/verify_video_panel_color_headed.py --scenario mask-keyframes``; source or frozen). It opens
a copied sample project through the normal entry, selects the video clip and then:

* tool panel: no 蒙版 page; the 对象蒙版 card and 绿幕抠像 are on 视频;
* mask tool: P turns it on, the paused picture takes a rectangle drag with a cross cursor,
  Esc twice leaves the tool;
* keyframe section (draft A): tight ‹ ◆ › per row (◀ ▶ too on a mask's 轮廓), a click on a key
  opens easing below its row and pushes the next row down, an empty click closes it, − / + / 适合
  and Alt + wheel zoom the time scale;
* caption 视频 page: the 位置 / 缩放 / 旋转 / 不透明度 list with key tracks.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QWheelEvent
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

    def panels(page, _track, _clip):
        from ..studio.tool_panel_pages import page_index, show_tool_panel
        drawer, tabs = page.context_drawer, page.context_tools
        shown = [drawer.tabText(i) for i in tabs.visible_order()]
        check('no 蒙版 page in the tool panel', page_index('mask') in tabs.hidden and '蒙版' not in shown, shown)
        show_tool_panel(page, 'video')
        video = drawer.widget(page_index('video'))
        check('对象蒙版 card and 绿幕抠像 are on 视频',
              video.isAncestorOf(page.video_mask_card) and video.isAncestorOf(page.video_chroma_card))

    def mask_tool(page, _track, _clip):
        control = page.video.object_masks
        page.video.set_paused(True)
        page.timeline.setFocus()
        settle(200)
        QTest.keyClick(page.timeline, Qt.Key.Key_P)
        opened = settle(8000, until=lambda: control.opened and control.frame is not None and control.canvas.isVisible())
        check('P turns the mask tool on over the paused picture', opened and page.object_mask_tool_button.isChecked(),
              dict(opened=control.opened, frame=control.frame is not None))
        if not opened:
            return
        check('the picture shows a cross cursor', control.canvas.cursor().shape() == Qt.CursorShape.CrossCursor,
              str(control.canvas.cursor().shape()))
        control.set_tool('rect')
        local, matrix = control.mapping()

        def at(fx, fy):
            return matrix.map(QPointF(local.left() + fx * local.width(), local.top() + fy * local.height())).toPoint()
        QTest.mousePress(control.canvas, Qt.LeftButton, pos=at(.3, .3))
        QTest.mouseMove(control.canvas, at(.6, .65))
        QTest.mouseRelease(control.canvas, Qt.LeftButton, pos=at(.6, .65))
        check('a rectangle drag makes a mask', settle(6000, until=lambda: control.selected is not None))
        shot(page.video, 'mask-tool.png')
        QTest.keyClick(control.canvas, Qt.Key.Key_Escape)
        QTest.keyClick(control.canvas, Qt.Key.Key_Escape)
        check('Esc twice leaves the tool', settle(3000, until=lambda: not control.opened)
              and not page.object_mask_tool_button.isChecked())

    def section(page, track, clip):
        from ..studio.tool_panel_pages import show_keyframe_section
        low, high = clip.source_in_ms, clip.source_out_ms
        stamps = [low + round((high - low) * part / 1000) * 1000 for part in (.15, .45, .8)]
        effect = dict(instance='audit', id='mono', params={'mix': .8},
                      source_keys={'mix': [[stamps[0], 0., 'linear'], [stamps[1], .8, 'ease-out'],
                                           [stamps[2], .3, 'linear']]})
        live = next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id)
        live.effects = dict(live.effects or {}, fxStack=[effect])
        page.keyframe_page._auto_clip = None
        page._video_clip_selected(track.id, clip.id)
        editor = show_keyframe_section(page)
        editor.invalidate()
        ready = settle(6000, until=lambda: editor.isVisible() and any(lane.group == 'effect' and lane.points
                                                                       for lane in editor.rows))
        check('the keyframe section lists the effect keys', ready, [lane.title for lane in editor.rows])
        if not ready:
            return
        strip = editor.strip
        rows = {entry[1]: entry for entry in strip.entries if entry[0] == 'lane'}
        widths = {}
        for index, entry in rows.items():
            buttons = strip.row_buttons(editor.rows[index], entry[2], entry[3])
            if buttons:
                widths[editor.rows[index].title] = buttons[-1][1].right() - buttons[0][1].left()
        result['metrics']['row_button_widths'] = widths
        mask_rows = [i for i in rows if editor.rows[i].mask is not None]
        check('row buttons sit tight beside the names', widths and max(widths.values()) <= 80, widths)
        check("a mask's 轮廓 row has ◀ ▶ too", bool(mask_rows) and [k for k, _ in strip.row_buttons(
            editor.rows[mask_rows[0]], rows[mask_rows[0]][2], rows[mask_rows[0]][3])][:2] == ['back', 'forward'],
            [editor.rows[i].title for i in mask_rows])
        check('no property dropdown or 只看有关键帧的 on the page',
              editor.selector.isHidden() and editor.keyed_button.isHidden())
        shot(editor, 'section.png')
        index = next(i for i in rows if editor.rows[i].group == 'effect' and editor.rows[i].field.key == 'mix')
        entry = rows[index]
        later = [e for e in strip.entries if e[0] == 'lane' and e[2] > entry[2]]
        middle = entry[2] + entry[3] // 2
        QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(round(strip.coordinate(stamps[1])), middle))
        opened = settle(4000, until=lambda: editor.detail.isVisible() and editor.ms == stamps[1])
        geometry = editor.detail.geometry()
        moved = [e for e in strip.entries if e[0] == 'lane' and later and e[1] == later[0][1]]
        check('a key click opens easing below its row', opened and editor.ease_buttons[0].isVisible()
              and geometry.top() >= entry[2] + entry[3], dict(ms=editor.ms, detail=geometry.getRect()))
        check('the next row moves down instead of being covered',
              not later or (moved and moved[0][2] >= geometry.bottom()), [e[2] for e in moved])
        shot(editor, 'section-detail.png')
        QTest.mouseClick(strip, Qt.LeftButton, pos=QPoint(strip.width() - 14, middle))
        check('an empty click closes it', settle(2000, until=lambda: editor.detail.isHidden()))
        whole = editor.view_range()
        editor.zoom_in.click()
        zoomed = editor.view_range()
        editor.zoom_fit.click()
        check('+ zooms in and 适合 shows the whole clip', zoomed[1] - zoomed[0] < whole[1] - whole[0]
              and editor.view_range() == whole, dict(whole=whole, zoomed=zoomed))
        spot = QPointF(strip.coordinate(stamps[1]), middle)
        event = QWheelEvent(spot, strip.mapToGlobal(spot), QPoint(), QPoint(0, 120), Qt.NoButton, Qt.AltModifier,
                            Qt.NoScrollPhase, False)
        QApplication.sendEvent(strip, event)
        after = editor.view_range()
        check('Alt + wheel zooms around the pointer', after[1] - after[0] < whole[1] - whole[0]
              and after[0] <= stamps[1] <= after[1], after)
        shot(editor, 'section-zoomed.png')
        editor.fit_view()

    def caption_page(page, _track, _clip):
        from ..studio.tool_panel_pages import show_tool_panel
        cue = page.project.cues[0]
        page.select_cue(cue.id)
        show_tool_panel(page, 'video')
        panel = page.caption_transform_panel
        visible = settle(4000, until=lambda: panel.motion_list.isVisible())
        check('the caption 视频 page shows the four-row key list', visible
              and sorted(panel.motion_list.rows) == sorted(['position', 'scale', 'rotation', 'opacity']),
              sorted(getattr(panel.motion_list, 'rows', {})))
        shot(page.context_drawer, 'caption-video-page.png')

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
                    for step in (panels, mask_tool, section, caption_page):
                        try:
                            step(page, track, clip)
                        except Exception:  # noqa: BLE001 - keep checking the rest
                            result['errors'].append(traceback.format_exc())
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
