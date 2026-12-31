"""Real-window check of the workbench items of the report of 2026-12-31: 「字幕体检」 at the foot of 样式, the colour
page, 「片段变速」 under 「变换」, the clip suggestions, and whole captions on the timeline while playback is followed.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=report-items`` (isolated data; ``scripts/verify_report_items_headed.py``).
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path


def start(window, output: Path):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea
    from ..studio.tool_panel_pages import show_tool_panel
    from ..system.studio_mode import daily
    app = QApplication.instance()
    config = json.loads(os.environ['TWOBYTEASR_REPORT_ITEMS'])
    result = dict(checks=[], info={}, errors=[], passed=False, daily=daily(), executable=sys.executable)
    hook, page = sys.excepthook, None

    def unhandled(kind, error, trace):
        result['errors'].append(''.join(traceback.format_exception(kind, error, trace)))
        hook(kind, error, trace)
    sys.excepthook = unhandled

    def save_result():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), 'utf-8')

    def check(name, ok, detail=None):
        result['checks'].append(dict(name=name, passed=bool(ok), detail=detail))
        save_result()
        return bool(ok)

    def settle(ms=300):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(.005)

    def wait_for(predicate, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(.01)
        return False

    def grab(name, widget=None):
        (widget or window).grab().save(str(output / f'{name}.png'))

    def press(widget):
        """A press where the person would press: on whatever is really there."""
        area = widget.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(widget)
            settle(200)
        there = widget.window().childAt(widget.mapTo(widget.window(), widget.rect().center()))
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        return there is widget or widget.isAncestorOf(there) if there is not None else False

    def looks():
        return [(c.id, json.dumps(c.appearance_override or {}, sort_keys=True), json.dumps(c.transform or {}, sort_keys=True))
                for c in page.project.cues]

    def captions_check():
        show_tool_panel(page, 'style')
        settle(600)
        panel, before, steps = page.caption_check, looks(), page.undo_stack.index()
        foot = panel.parentWidget().layout()
        last = [foot.itemAt(i).widget() for i in range(foot.count()) if foot.itemAt(i).widget() is not None and foot.itemAt(i).widget().isVisible()][-1]
        check('字幕体检 is the last thing on the style page', last is panel, type(last).__name__)
        check('字幕体检 can be pressed', press(panel.button))
        check('the check ends', wait_for(lambda: panel.report is not None, 60), panel.note.text())
        settle(900)
        grab('caption-check')
        report = panel.report
        result['info']['check'] = dict(summary=panel.summary.text(), problems=[(p.id, p.kinds, bool(p.fix)) for p in report.problems])
        found = {p.id for p in report.problems}
        check('it finds the captions made wrong and no other', found == set(config['wrong']), sorted(found))
        check('looking changes nothing', looks() == before and page.undo_stack.index() == steps)
        check('one press repairs them all', panel.all.isVisible() and press(panel.all) and wait_for(lambda: not panel.open, 10), panel.summary.text())
        settle(600)
        grab('caption-check-repaired')
        check('the repair is one step', page.undo_stack.index() == steps + 1, (steps, page.undo_stack.index()))
        page.undo_stack.undo()
        settle(500)
        check('one undo brings the captions back', looks() == before)

    def select_film(at):
        line, track = page.timeline, page.project.video_tracks[0]
        line.set_visible_window(0, 20000)
        settle(300)
        spot = QPoint(round(line._time_to_x(at)), round(line._video_track_rect(track.id).center().y()))
        QTest.mouseClick(line, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
        return check('the film on the timeline is chosen', wait_for(lambda: line.selected_video_clip_id == track.clips[0].id, 5))

    def pages():
        select_film(2000)
        settle(500)
        show_tool_panel(page, 'color')
        settle(1500)
        grab('colour-page')
        show_tool_panel(page, 'video')
        settle(900)
        grab('video-page')
        host = page.context_drawer.widget(page.video_transform_tab_index)
        speed, moves = page.clip_speed_card, page.video_motion_card
        above = moves.mapTo(host, QPoint(0, moves.height())).y(), speed.mapTo(host, QPoint()).y()
        check('片段变速 lies under 变换', speed.isVisible() and moves.isVisible() and above[0] <= above[1], above)

    def suggestions():
        page._open_clip_assistant()
        settle(600)
        panel = page.highlight_panel
        QTest.mouseClick(panel.clips_tab_button, Qt.MouseButton.LeftButton)
        settle(300)
        panel.mode.setCurrentIndex(panel.mode.findData('local'))
        panel.min_box.setValue(6)
        panel.max_box.setValue(25)
        panel.count_box.setValue(3)
        settle(200)
        check('分析 can be pressed', press(panel.analyze_button))
        check('clip suggestions come back', wait_for(lambda: not panel._analyzing and panel.results.count() > 0, 90), panel.status.text())
        settle(900)
        grab('suggestions')
        grab('suggestions-panel', panel)

    def timeline():
        """What the timeline shows while playback is followed against the same view drawn from nothing."""
        line, faults, seen = page.timeline, [], 0
        page._seek(3.)
        settle(600)
        page.video.set_paused(False)
        for step in range(8):
            settle(1300)
            page.video.set_paused(True)
            settle(350)
            shown = line.grab().toImage()
            line._static_timeline_cache = None
            line.update()
            settle(120)
            whole = line.grab().toImage()
            different = sum(shown.pixel(x, y) != whole.pixel(x, y)
                            for x in range(200, shown.width(), 3) for y in range(0, shown.height(), 3))
            seen += 1
            if different > 60:
                faults.append((step, line.playhead_ms, different))
                shown.save(str(output / f'timeline-{step}-shown.png'))
                whole.save(str(output / f'timeline-{step}-whole.png'))
            page.video.set_paused(False)
        page.video.set_paused(True)
        grab('timeline', line)
        check('the timeline draws whole captions while playback is followed', seen == 8 and not faults, faults)

    def run():
        nonlocal page
        try:
            check('the studio is built', wait_for(lambda: window.built_page('studio') is not None, 60))
            page = window.built_page('studio')
            check('the project is open', wait_for(lambda: page.project is not None and page.video.controller is not None
                                                  and page.video.controller.running and page._readiness.ready, 90))
            page.volume_slider.setValue(0)
            settle(1200)
            for part in (captions_check, pages, suggestions, timeline):
                try:
                    part()
                except Exception:
                    result['errors'].append(traceback.format_exc())
                    grab(f'error-{part.__name__}')
            result['passed'] = not result['errors'] and all(c['passed'] for c in result['checks'])
        except Exception:
            result['errors'].append(traceback.format_exc())
        finally:
            save_result()
            if page is not None:
                if page.video.controller:
                    page.video.set_paused(True)
                page.undo_stack.setClean()
            app.aboutToQuit.connect(lambda: (result.update(gui_shutdown=True), save_result()))
            QTimer.singleShot(200, window.close)
    QTimer.singleShot(1500, window, run)
