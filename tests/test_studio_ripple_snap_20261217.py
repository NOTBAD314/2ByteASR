"""Short user-entry tests for the Q/W + lane snap repair."""
import os

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMainWindow

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, StudioCue, StudioMedia,
    SubtitleProject, save_project)
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_group_snap import snap_group_delta
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection
from twobyteasr.timeline.studio_snap_policy import SnapPoint, rank


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def open_studio(app, tmp_path, monkeypatch):
    from twobyteasr.studio import shortcut_registry
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    monkeypatch.setattr(shortcut_registry, 'settings_path', lambda: tmp_path / 'shortcut.json')
    window = QMainWindow()
    page = SubtitleStudioPage()
    window.setCentralWidget(page)
    window.resize(1180, 790)
    monkeypatch.setattr(page.video, 'load', lambda *_a, **_k: None)
    monkeypatch.setattr(page.video, 'visual_position', lambda: page.timeline.playhead_ms / 1000)
    monkeypatch.setattr(page, '_generate_waveform', lambda *_a, **_k: None)

    def opened(project):
        page.open_project(save_project(project, tmp_path / 'ripple.2byteproj'))
        window.show()
        window.activateWindow()
        page.timeline.setFocus()
        app.processEvents()
        assert page._project_view_state == 'open'
        return page
    yield opened
    page.close_page()
    window.close()
    window.deleteLater()
    app.processEvents()


def _span(clip):
    return (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms)


def _video(tmp_path, *, subtitle=False):
    p = SubtitleProject(StudioMedia(str(tmp_path / 'synthetic.mp4'), width=640, height=360, duration_ms=20000),
                        cues=[StudioCue('caption', 2000, 16000, 'Synthetic caption')] if subtitle else [])
    p.validate()
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    return p


@pytest.mark.parametrize('key,expected', [(Qt.Key_Q, (0,13000,7000,20000)),
                                         (Qt.Key_W, (0,7000,0,7000))])
def test_actual_workbench_qw_from_active_shell_without_focus_and_auto_caption(app, tmp_path, open_studio, key, expected):
    page = open_studio(_video(tmp_path, subtitle=True))
    timeline = page.timeline
    timeline.set_playhead(7000)
    page.cue_controller._mirror_clock_selection('caption')
    assert page.session.selected_cue_id == 'caption' and not page._manual_selection_hold
    assert not timeline.selected_track_header and not timeline.selected_video_clip_id
    original = _span(page.project.video_tracks[0].clips[0])
    # Text controls, including one outside the timeline, still get literal keys.
    field = QLineEdit(page)
    field.show()
    field.setFocus()
    app.processEvents()
    QTest.keyClicks(field, 'qw')
    assert field.text() == 'qw' and not page.undo_stack.index()
    field.clearFocus()
    field.hide()
    app.processEvents()
    focus = QApplication.focusWidget()
    if focus is not None:
        focus.clearFocus()
    assert QApplication.focusWidget() is None
    QTest.keyClick(page.window(), key)
    assert page.undo_stack.index() == 1
    assert _span(page.project.video_tracks[0].clips[0]) == expected
    # Held key autorepeat and rapid second tap at the edit point never remove its neighbor.
    QApplication.sendEvent(timeline, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, '', True))
    QTest.keyClick(timeline, key)
    assert page.undo_stack.index() == 1 and _span(page.project.video_tracks[0].clips[0]) == expected
    QTest.keyClick(timeline, Qt.Key_Z, Qt.ControlModifier)
    assert _span(page.project.video_tracks[0].clips[0]) == original
    QTest.keyClick(timeline, Qt.Key_Z, Qt.ControlModifier | Qt.ShiftModifier)
    assert _span(page.project.video_tracks[0].clips[0]) == expected


def test_actual_workbench_audio_only_no_selection_and_all_locked(app, tmp_path, open_studio):
    p = SubtitleProject(StudioMedia(str(tmp_path / 'sound.wav'), duration_ms=10000))
    p.validate()
    source = p.media_pool[0]
    p.video_tracks.clear()
    p.av_track_groups.clear()
    p.edit_sequence = {'empty_timeline': True}
    p.audio_tracks = [AudioTrack('standalone','Stand-alone sound',
                                 [AudioClip('sound', source.asset_id, 0, 10000, 0, 10000)])]
    p.validate()
    assert not any(t.clips for t in p.video_tracks) and p.audio_tracks
    page = open_studio(p)
    page.timeline.set_playhead(4000)
    QTest.keyClick(page.timeline, Qt.Key_Q)
    assert page.undo_stack.index() == 1
    assert _span(page.project.audio_tracks[0].clips[0]) == (0,6000,4000,10000)
    page.undo_stack.undo()
    assert _span(page.project.audio_tracks[0].clips[0]) == (0,10000,0,10000)
    for track in page.project.audio_tracks:
        track.locked = True
    page.timeline.set_playhead(4000)
    QTest.keyClick(page.timeline, Qt.Key_W)
    assert not page.undo_stack.index() and _span(page.project.audio_tracks[0].clips[0]) == (0,10000,0,10000)


def test_actual_workbench_qw_in_empty_gap_commits_and_undoes(app,tmp_path,open_studio):
    p = _video(tmp_path)
    first = p.video_tracks[0].clips[0]
    clip_edit_command(p, 'V1', 'split', clip_id=first.id, time_ms=7000).redo()
    clip_edit_command(p, 'V1', 'move', clip_id=p.video_tracks[0].clips[-1].id, start=10000).redo()
    page = open_studio(p)
    timeline = page.timeline
    timeline.set_playhead(9000)
    QTest.keyClick(timeline, Qt.Key_W)
    assert page.undo_stack.index() == 1
    assert [_span(c) for c in page.project.video_tracks[0].clips] == [(0,7000,0,7000),(9000,22000,7000,20000)]
    QTest.keyClick(timeline, Qt.Key_Z, Qt.ControlModifier)
    assert [_span(c) for c in page.project.video_tracks[0].clips] == [(0,7000,0,7000),(10000,23000,7000,20000)]


@pytest.mark.parametrize('action,shift', [('ripple_start',2000), ('ripple_end',1000)])
def test_qw_gap_moves_no_source_frames_and_rejects_blocked_boundaries(app, tmp_path, action, shift):
    p = _video(tmp_path)
    first = p.video_tracks[0].clips[0]
    clip_edit_command(p, 'V1', 'split', clip_id=first.id, time_ms=7000).redo()
    left, right = p.video_tracks[0].clips
    clip_edit_command(p, 'V1', 'move', clip_id=right.id, start=10000).redo()
    original = [_span(c) for c in p.video_tracks[0].clips]
    for point in (7000, 10000, 25000):
        with pytest.raises(ValueError):
            playhead_edit_command(p, action, point)
    command = playhead_edit_command(p, action, 9000)
    command.redo()
    assert [_span(c) for c in p.video_tracks[0].clips] == [original[0], (10000-shift,23000-shift,7000,20000)]
    command.undo()
    assert [_span(c) for c in p.video_tracks[0].clips] == original
    p.render_settings['_cue_domain'] = 'timeline'
    p.cues = [StudioCue('gapcue',7450,9700,'Do not trim authored text')]
    with pytest.raises(ValueError, match='字幕'):
        playhead_edit_command(p, action, 9000)


def _snap_graph(tmp_path):
    p = _video(tmp_path)
    clip_edit_command(p, 'V1', 'trim', clip_id=p.video_tracks[0].clips[0].id, start=0,end=11935).redo()
    source = add_media_asset(p, str(tmp_path / 'other.mp4'), duration_ms=16000)
    target = create_video_track(p, 'V2')
    moving = add_video_clip(p, target.id, source.asset_id, timeline_in_ms=2000, source_in_ms=0, source_out_ms=3000)
    add_video_clip(p, target.id, source.asset_id, timeline_in_ms=12000, source_in_ms=3000, source_out_ms=5500)
    return p, moving


@pytest.mark.parametrize('zoom',[18000,24000])
def test_real_qt_video_drag_keeps_own_lane_snap_and_alt_bypasses(app,tmp_path,zoom):
    p,moving = _snap_graph(tmp_path)
    t = WaveformTimeline()
    t.resize(1000,640)
    t.set_project(p)
    t.set_visible_window(0,zoom)
    t.set_playhead(15500)
    t.set_snap_enabled(True)
    t.show()
    app.processEvents()
    try:
        y = round(t._video_track_rect('V2').center().y())
        origin = QPoint(round(t._time_to_x(3500)), y)
        logical = round(t._time_to_x(11935-1500))
        mouse = QPoint(logical, y)
        QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, origin)
        QTest.mouseMove(t, mouse)
        assert t._clip_drag and t._clip_drag['mode'] == 'move'
        assert t._clip_drag['preview_out'] == 12000
        assert t._snap_target['snap_key'][2] == ('video','V2')
        moves = []
        t.video_clip_move_committed.connect(lambda *_values: moves.append(_values[-1]))
        alt = QMouseEvent(QEvent.MouseMove, QPointF(mouse), QPointF(t.mapToGlobal(mouse)), Qt.NoButton,
                          Qt.LeftButton, Qt.AltModifier)
        QApplication.sendEvent(t, alt)
        assert t._snap_target is None and t._clip_drag['preview_out'] != 12000
        raw = t._clip_drag['preview_in']
        QTest.mouseRelease(t, Qt.LeftButton, Qt.AltModifier, mouse)
        assert moves == [raw]
        assert t.devicePixelRatioF() >= float(os.getenv('TWOBYTEASR_TEST_MIN_DPR', '1'))
    finally:
        t.close()
        t.deleteLater()
        app.processEvents()


def test_real_qt_linked_group_snap_emits_one_rigid_delta(app,tmp_path):
    from twobyteasr.timeline.studio_selection import expand_linked_selection
    p,moving = _snap_graph(tmp_path)
    t = WaveformTimeline()
    t.resize(1000,640)
    t.set_project(p)
    t.set_visible_window(0,24000)
    t.set_playhead(15500)
    t.set_snap_enabled(True)
    t.show()
    app.processEvents()
    try:
        selection = expand_linked_selection(p, ClipSelection(video_ids={moving.id}))
        assert selection.audio_ids
        t._publish_clip_selection(selection)
        commits = []
        t.group_move_committed.connect(lambda selected, delta:(commits.append((selected,delta))))
        y = round(t._video_track_rect('V2').center().y())
        origin = QPoint(round(t._time_to_x(3500)), y)
        goal = QPoint(round(t._time_to_x(11935-1500)), y)
        QTest.mousePress(t,Qt.LeftButton,Qt.NoModifier,origin)
        QTest.mouseMove(t,goal)
        assert t._group_drag['delta'] == 7000
        QTest.mouseRelease(t,Qt.LeftButton,Qt.NoModifier,goal)
        assert len(commits) == 1 and commits[0][0].audio_ids == selection.audio_ids and commits[0][1] == 7000
    finally:
        t.close()
        t.deleteLater()
        app.processEvents()


def test_group_honors_per_lane_strength_and_hysteresis(app,tmp_path):
    p,moving = _snap_graph(tmp_path)
    # 8 px = 200 ms at this test zoom; a coincident linked A edge is
    # excluded from the attractive set when its picture moves.
    selection = ClipSelection(video_ids={moving.id})
    delta, guide = snap_group_delta(p, selection, 6936, playhead=15500, threshold=200)
    assert (delta, guide['time']) == (7000,12000)
    assert guide['snap_key'][2] == guide['moving_edge'][0]  # same video or linked same audio lane
    own = SnapPoint(12000,'own',('video','V2'))
    weak = SnapPoint(11935,'weak',('video','V1'))
    lane = ('video','V2')
    held = weak.guide('right')
    assert rank(weak,12025,lane,200,held=held,moving_edge='right') == (True,False,90)
    assert rank(weak,12050,lane,200,held=held,moving_edge='right') is None
    assert rank(weak,12025,lane,200,moving_edge='right') is None
    assert rank(own,12025,lane,200,moving_edge='right') < rank(weak,12025,lane,200,held=held,moving_edge='right')
