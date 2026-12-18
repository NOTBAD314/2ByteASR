"""Cue loops are playback bounds, not a fence on user navigation."""
import os
from pathlib import Path
from time import monotonic

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_quick_palette_and_ecopaste import app, workbench  # noqa: F401


def test_loop_stays_on_in_range_and_stops_on_either_side(workbench, monkeypatch):
    from twobyteasr.studio import caption_seek_preparation
    page = workbench
    monkeypatch.setattr(caption_seek_preparation, 'coordinate_caption_seek', lambda *_: True)
    page.select_cue('cue-1')
    page._toggle_loop_current()
    assert page.loop_cue_button.isCheckable() and page.loop_cue_button.isChecked()
    assert page._loop_region_ms == (950, 2050)
    page._seek(1.3)
    assert page._loop_enabled
    page._seek(.45, accurate=False)
    assert page._loop_enabled  # coarse scrub sample; the user may release inside
    page._seek(.45)
    assert not page._loop_enabled and not page.loop_cue_button.isChecked()
    assert page.timeline.playhead_ms == 450
    page._toggle_loop_current()
    page._seek(3.5)
    assert not page._loop_enabled and page.timeline.playhead_ms == 3500


def test_showing_paused_clock_or_seek_positions_cannot_wrap(workbench, monkeypatch):
    page = workbench
    page._loop_enabled = True
    page._loop_region_ms = (950, 2050)
    dispatched = []
    monkeypatch.setattr(page, '_seek', lambda seconds: dispatched.append(seconds))
    for field in ('_paused', '_seek_hold_active', '_seek_hold_entering'):
        page.video._paused = False
        setattr(page.video, field, True)
        assert not page._restart_cue_loop_at(2060)
        setattr(page.video, field, False)
    page._timeline_scrub_active = True
    assert not page._restart_cue_loop_at(2060)
    page._timeline_scrub_active = False
    page._dispatching_project_seek = True
    assert not page._restart_cue_loop_at(2060)
    page._dispatching_project_seek = False
    assert not dispatched
    assert not page._restart_cue_loop_at(2049)
    assert page._restart_cue_loop_at(2050)
    assert not page._restart_cue_loop_at(2055)  # previous epoch's late sample

    assert dispatched == [.95]


def test_loop_off_remains_available_if_subtitle_selection_is_empty(workbench):
    page = workbench
    page.select_cue('cue-1')
    page._toggle_loop_current()
    page.cue_controller.cancel_selection()
    page._toggle_loop_current()
    assert not page._loop_enabled and not page.loop_cue_button.isChecked()


@pytest.mark.skipif(os.environ.get('TWOBYTEASR_CUE_LOOP_NATIVE') != '1', reason='needs private Windows desktop and bundled mpv')
def test_real_studio_transition_loop_scrub_escape_and_resume(tmp_path):
    import json
    from twobyteasr.acceptance.video_transition_looks_audit import make_fixture
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.timeline.studio_transitions import transition_records
    qt = QApplication.instance() or QApplication([])
    apply_application_theme(qt, 'grape')
    ffmpeg = Path(os.environ['TWOBYTEASR_CUE_LOOP_FFMPEG'])
    source = load_project(make_fixture(tmp_path, ffmpeg))
    source.cues[0].start_ms, source.cues[0].end_ms = 1800, 3800
    source.render_settings['_cue_domain'] = 'timeline'
    saved = save_project(source, tmp_path / 'loop.2byteproj')
    page = SubtitleStudioPage()
    page.resize(1350,900)
    page.show()
    page.activateWindow()
    trace = []
    log = page._studio_trace

    def note(event, **fields):
        if event.startswith('CUE_LOOP'):
            trace.append((event, fields))
        log(event, **fields)

    page._studio_trace = note

    def wait(predicate, label, seconds=8):
        t = monotonic()+seconds
        while monotonic() < t:
            if predicate():
                return
            QTest.qWait(30)
        pytest.fail(f'{label}: position={page.timeline.playhead_ms}, clock={page.video.playback_position_snapshot()}, trace={trace}')

    def keyboard(key, modifiers=Qt.NoModifier):
        page.timeline.setFocus()
        QTest.keyClick(page.timeline, key, modifiers)

    def wrap_count():
        return sum(e == 'CUE_LOOP_WRAP' for e, _ in trace)

    def visual_ms():
        return page.timeline.playhead_ms

    try:
        page.open_project(saved, skip_dirty_guard=True)
        wait(lambda: page.project and page._readiness.ready and not page._readiness.active, 'open pipeline and decode', 14)
        page.volume_slider.setValue(0)
        assert page.video.controller is not None and page.video.controller.running
        t = page.timeline
        t.set_visible_window(0, 9000)

        # Add the transition through the normal keyboard entry at the V2 seam.
        row=t._video_track_rect('V2')
        QTest.mouseClick(t,Qt.LeftButton,Qt.NoModifier,QPoint(round(t._time_to_x(2550)),round(row.center().y())))
        page._seek(3.)
        wait(lambda: abs(t.playhead_ms-3000)<70, 'seek to seam for adding transition')
        keyboard(Qt.Key_D,Qt.ControlModifier)
        wait(lambda: bool(transition_records(page.project,'video')), 'Ctrl+D added real transition')
        wait(lambda: not page.video.playback_position_snapshot().seeking, 'transition redraw settles')
        page.select_cue('c1')
        keyboard(Qt.Key_L,Qt.ControlModifier)
        wait(lambda: page._loop_enabled and abs(t.playhead_ms-1550)<70, 'enable loop through Ctrl+L')
        assert page.loop_cue_button.isChecked()
        keyboard(Qt.Key_Space)
        wait(lambda: not page.video._paused and 3180 < visual_ms() < 4070, 'real playback crossed transition')
        wait(lambda: wrap_count() >= 1, 'natural loop used the same bounds', 8)
        wait(lambda: not page.video.playback_position_snapshot().seeking and 1530 <= visual_ms() < 3600, 'resumed at loop start')
        keyboard(Qt.Key_Space)
        wait(lambda: page.video._paused, 'pause during active loop')
        count = wrap_count()

        # Precise ruler click before the range must exit and stay put.
        x = lambda ms: round(t._time_to_x(ms))
        QTest.mouseClick(t,Qt.LeftButton,Qt.NoModifier,QPoint(x(650),10))
        wait(lambda: not page._loop_enabled and abs(visual_ms()-650)<80
             and not page.video.playback_position_snapshot().seeking, 'click before loop stopped and stayed')
        assert not page.loop_cue_button.isChecked()
        QTest.qWait(180)
        assert wrap_count()==count and abs(visual_ms()-650)<85

        # Enable again, start playback, then drag the ruler beyond the loop.
        page.select_cue('c1')
        keyboard(Qt.Key_L,Qt.ControlModifier)
        wait(lambda: page._loop_enabled and abs(visual_ms()-1550)<80, 'enable the same cue again')
        keyboard(Qt.Key_Space)
        wait(lambda: not page.video._paused and 1560<visual_ms()<3800, 'running before scrub')
        QTest.mousePress(t,Qt.LeftButton,Qt.NoModifier,QPoint(x(2500),10))
        QTest.mouseMove(t,QPoint(x(4650),10),10)
        QTest.mouseMove(t,QPoint(x(5050),10),45)
        QTest.mouseRelease(t,Qt.LeftButton,Qt.NoModifier,QPoint(x(5050),10))
        wait(lambda: not page._loop_enabled and visual_ms()>=4900, 'release drag after loop')
        wait(lambda: not page.video._paused and visual_ms()>6300, 'continuous playback went through next source cut')
        assert not page.loop_cue_button.isChecked()
        assert wrap_count()==count
        keyboard(Qt.Key_Space)
        wait(lambda: page.video._paused, 'pause after leaving loop')
        wait(lambda: not page.video.playback_position_snapshot().seeking, 'final media position stable')
        now=visual_ms()
        QTest.qWait(220)
        assert abs(visual_ms()-now)<65
        out=os.environ.get('TWOBYTEASR_CUE_LOOP_RECEIPT')
        if out:
            Path(out).write_text(json.dumps(dict(ok=True, trace=trace, final_ms=visual_ms(), qt=qt.platformName()),indent=2),'utf8')
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        qt.processEvents()
