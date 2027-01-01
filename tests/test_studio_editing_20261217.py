"""Exercise the same timeline pointer, shortcuts and UI as the Studio workbench."""
from types import SimpleNamespace
from pathlib import Path
import os

import pytest
from PySide6.QtCore import Qt, QPoint, QRect, QMimeData
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_quick_palette_20261216 import app, workbench, page, choose, clips
from tests.test_studio_selection_transitions import project
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio import shortcut_registry as bindings
from twobyteasr.studio.palette_place import above_timeline
from twobyteasr.timeline.media_clipboard import capture, paste_command
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, lane_gap
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.projects.studio_project import save_project, load_project


def shot(widget, name):
    path = os.environ.get('STUDIO_TEST_IMAGES')
    if path:
        assert widget.grab().save(str(Path(path) / (name + '.png')))


def point(t, row, at, *, sound=False):
    rect = (t._audio_track_rects() if sound else t._video_track_rects())[row]
    return QPoint(round(t._time_to_x(at)), round(rect.top() + rect.height() * .76))


def click(t, row, at, *, sound=False, modifiers=Qt.NoModifier):
    QTest.mouseClick(t, Qt.LeftButton, modifiers, point(t, row, at, sound=sound))
    QApplication.processEvents()


@pytest.fixture
def timeline(app):
    t = WaveformTimeline()
    t.thumbnail_requests_enabled = False
    t.resize(1200, 660)
    t.set_project(project())
    t.set_visible_window(0, 20000)
    t.show()
    app.processEvents()
    yield t
    t.close()
    t.deleteLater()
    app.processEvents()


def audio(t):
    return next(a for a in t.project.audio_tracks if a.linked_video_track_id == 'V2')


def test_link_both_ways_toggle_and_forward_from_a_hole(timeline):
    t = timeline
    a = audio(t)
    click(t, 'V2', 2000)
    assert t.selected_segment_ids == {'v2a'} and t.selected_audio_clip_ids == {a.clips[0].id}
    QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier, QPoint(round(t._time_to_x(1500)), 8))
    assert t.selected_segment_ids == {'v2a'} and t.selected_audio_clip_ids == {a.clips[0].id}
    shot(t, 'linked')
    click(t, a.id, 7000, sound=True)
    assert t.selected_segment_ids == {'v2b'} and t.selected_audio_clip_ids == {a.clips[1].id}
    click(t, 'V2', 2500, modifiers=Qt.ControlModifier)
    assert t.selected_segment_ids == {'v2a', 'v2b'} and len(t.selected_audio_clip_ids) == 2
    click(t, a.id, 2500, sound=True, modifiers=Qt.ControlModifier)
    assert t.selected_segment_ids == {'v2b'} and t.selected_audio_clip_ids == {a.clips[1].id}
    t.set_tool_mode('track_forward')
    for row, sound in [('V2', False), (a.id, True)]:
        click(t, row, 11000, sound=sound)
        assert t.selected_segment_ids == {'v2c'} and t.selected_audio_clip_ids == {a.clips[2].id}
        assert t.selected_ids == {'c2'}
    click(t, a.id, 11000, sound=True, modifiers=Qt.ShiftModifier)
    assert not t.selected_segment_ids and t.selected_audio_clip_ids == {a.clips[2].id}
    from twobyteasr.studio.palette_effects import anchor, Picked
    anchored, center = anchor(SimpleNamespace(timeline=t), Picked(), 220)
    assert anchored.contains(t.mapToGlobal(point(t, a.id, 16500, sound=True)))
    assert center == anchored.center().x()
    click(t, 'V2', 19200)
    assert t.clip_selection().count == 0


def test_small_body_not_stolen_by_neighbour(timeline):
    t = timeline
    t.set_visible_window(0, 180000)
    x = point(t, 'V2', 3000)
    # 2026-12-23: 22 px wide, it has ends of its own now; its middle is still its own, not its neighbour's.
    assert 0 < t._trim_radius(t.project.video_tracks[1].clips[0]) < t.VIDEO_CLIP_TRIM_HANDLE_PX
    assert t._media_edge_at(x) is None
    assert t._media_edge_at(point(t, 'V2', 4800)) == ('V2', 'v2a', 'trim_right')
    QTest.mousePress(t, Qt.LeftButton, Qt.NoModifier, x)
    assert t._clip_drag['mode'] == 'move' and t.selected_segment_ids == {'v2a'}
    QTest.mouseRelease(t, Qt.LeftButton, Qt.NoModifier, x)
    t.set_visible_window(0, 16000)
    assert t._media_edge_at(point(t, 'V2', 5000))


def test_audio_gap_selected_and_protected(timeline):
    t = timeline
    a = audio(t)
    click(t, a.id, 11000, sound=True)
    assert t.selected_gap == (a.id, *lane_gap(t.project, a.id, 11000))
    shot(t, 'audio-gap')
    with pytest.raises(ValueError, match='有素材'):
        clip_edit_command(t.project, a.id, 'gap', start=t.selected_gap[1], end=t.selected_gap[2])
    a.locked = True
    click(t, a.id, 11000, sound=True)
    assert t.selected_gap is None


def test_audio_gap_closes_with_video_undo_and_redo(app):
    from tests.test_studio_clip_edit import project as single, edit
    p = single()
    edit(p, 'V1', 'split', time_ms=5000)
    left = p.video_tracks[0].clips[0]
    edit(p, 'V1', 'trim', clip_id=left.id, start=0, end=3000)
    aid = p.audio_tracks[0].id
    assert lane_gap(p, aid, 4000) == (3000, 5000)
    stack = QUndoStack()
    stack.push(clip_edit_command(p, aid, 'gap', start=3000, end=5000))
    for action, expected in [(None, 3000), (stack.undo, 5000), (stack.redo, 3000)]:
        if action:
            action()
        assert p.audio_tracks[0].clips[1].timeline_in_ms == p.video_tracks[0].clips[1].timeline_in_ms == expected
    assert lane_gap(p, aid, 3600001) is None


def test_cut_and_paste_snapshot_remaps_av_and_restores_emptied_lane(app, tmp_path):
    p = project()
    data = capture(p, ClipSelection({'v2a', 'v2b', 'v2c'}))
    stack = QUndoStack()
    stack.push(delete_selection_command(p, data.selection))
    assert not any(t.id == 'V2' for t in p.video_tracks)
    stack.push(paste_command(p, data, 3000))
    def check(proj):
        rows = next(t for t in proj.video_tracks if t.id == 'V2').clips
        assert len(rows) == 3 and [c.timeline_in_ms for c in rows[:2]] == [3000, 7000]
        linked = next(a for a in proj.audio_tracks if a.linked_video_track_id == 'V2').clips
        assert [c.linked_video_clip_id for c in linked] == [c.id for c in rows]
        assert all(c.id not in data.selection.video_ids for c in rows)
    check(p)
    stack.undo(); stack.undo()
    assert p.video_tracks[1].clips[0].id == 'v2a'
    stack.redo(); stack.redo()
    check(p)
    check(load_project(save_project(p, tmp_path / 'edit.2byteproj')))


def test_destination_and_collision_are_atomic(app):
    from twobyteasr.timeline.studio_media_pool import create_video_track
    p = project()
    data = capture(p, ClipSelection({'v2a', 'v2b'}))
    new = create_video_track(p)
    with pytest.raises(ValueError):
        paste_command(p, data, 1000, target=('video', 'V1'))
    with pytest.raises(ValueError):
        paste_command(p, data, 1000, target=('video', 'V2'))
    assert not new.clips
    paste_command(p, data, 1500, target=('video', new.id)).redo()
    assert len(next(t for t in p.video_tracks if t.id == new.id).clips) == 2
    assert len(next(t for t in p.audio_tracks if t.linked_video_track_id == new.id).clips) == 2


def test_defaults_custom_bindings_and_window_bounds(app):
    values, lost = bindings.load_values({'save': 'F', 'undo': 'Shift+D'})
    assert not values['match_frame'] and not values['audio_transition_quick']
    assert {'match_frame', 'audio_transition_quick'} <= set(lost)
    assert not bindings.blocking_conflicts(bindings.platform_defaults('win32'))
    for bounds in [QRect(-1600, -80, 1300, 810), QRect(30, 40, 460, 380)]:
        item = QRect(bounds.center().x(), bounds.bottom() - 70, 40, 36)
        spot = above_timeline(item, item.left(), 400, 330, bounds, 18)
        assert bounds.contains(spot.rect.adjusted(-18, -18, 18, 18))
        assert spot.upward and spot.rect.bottom() < item.top()


def test_real_page_source_match_and_double_click(page, app):
    t = page.timeline
    t.set_visible_window(0, 10000)
    track, clip = clips(page)[1]
    click(t, track.id, 6800)
    t.set_playhead(6700)
    assert t.selected_video_clip_id == clip.id
    assert t.selected_audio_clip_ids
    QTest.keyClick(t, Qt.Key_F)
    app.processEvents()
    monitor = page.source_monitor
    assert monitor.asset_id == clip.asset_id and monitor.range_ms() == (5000, 10000)
    assert monitor.position_ms == 6700
    assert t.playhead_ms == 6700
    shot(page, 'source')
    QTest.mouseDClick(t, Qt.LeftButton, Qt.NoModifier, point(t, track.id, 2100))
    app.processEvents()
    assert monitor.range_ms() == (0, 5000) and abs(monitor.position_ms - 2100) < 50
    assert t.playhead_ms == 6700


def test_real_page_clipboard_keyboard(page, app, monkeypatch):
    from twobyteasr.studio import media_clipboard
    # Never touch the person's clipboard in headed checks.
    class Private:
        current = None
        def setMimeData(self, mime): self.current = mime
        def mimeData(self): return self.current
    private = Private()
    monkeypatch.setattr(media_clipboard, 'QApplication', SimpleNamespace(clipboard=lambda:private))
    t = page.timeline
    t.set_tool_mode('selection')
    t.set_visible_window(0, 18000)
    track, clip = clips(page)[0]
    click(t, track.id, 2000)
    QTest.keyClick(t, Qt.Key_C, Qt.ControlModifier)
    assert private.current is not None
    assert page.undo_stack.count() == 0
    t.set_playhead(10000)
    QTest.keyClick(t, Qt.Key_V, Qt.ControlModifier)
    assert page.undo_stack.index() == 1 and len(clips(page)) == 3, page.save_state.text()
    assert clips(page)[-1][1].timeline_in_ms == 10000
    QTest.keyClick(t, Qt.Key_X, Qt.ControlModifier)
    assert page.undo_stack.index() == 2 and len(clips(page)) == 2, page.save_state.text()
    t.set_playhead(10000)
    QTest.keyClick(t, Qt.Key_V, Qt.ControlModifier)
    assert page.undo_stack.index() == 3 and len(clips(page)) == 3, page.save_state.text()
    for idx in (2, 3, 2):
        page.undo_stack.undo()
        assert len(clips(page)) == idx
    for idx in (3, 2, 3):
        page.undo_stack.redo()
        assert len(clips(page)) == idx
    private.setMimeData(QMimeData())
    assert not media_clipboard.paste_media(page)


def test_real_page_transitions_and_popup(page, app):
    t = page.timeline
    t.selected_transition_id = ''
    t.set_visible_window(0, 10000)
    track, clip = clips(page)[0]
    click(t, track.id, 2000)
    t.set_playhead(2000)
    QTest.keyClick(t, Qt.Key_D, Qt.ControlModifier)
    assert page.undo_stack.index() == 1, page.save_state.text()
    QTest.keyClick(t, Qt.Key_D, Qt.ShiftModifier)
    assert page.undo_stack.index() == 2, page.save_state.text()
    def kinds():
        return {r['media'] for r in page.project.studio_state.get('clip_transitions', [])}
    assert kinds() == {'video', 'audio'}
    page.undo_stack.undo(); assert kinds() == {'video'}
    page.undo_stack.redo(); assert kinds() == {'video', 'audio'}
    t.selected_transition_id = ''
    choose(page, 'clip', 0)
    t.setFocus()
    QTest.keyClick(t, Qt.Key_Space, Qt.ControlModifier)
    app.processEvents()
    dialog = page._quick_palette
    assert dialog and dialog.upward
    visible = dialog.panel_rect().toAlignedRect().translated(dialog.mapToGlobal(QPoint()))
    assert visible.bottom() < t.mapToGlobal(point(t, track.id, 2000)).y()
    shot(dialog, 'palette')


def test_real_page_forward_and_close_audio_gap(page, app):
    t = page.timeline
    t.set_visible_window(0, 10000)
    track, left = clips(page)[0]
    page.undo_stack.push(clip_edit_command(page.project, track.id, 'trim', page=page,
                                           clip_id=left.id, start=0, end=3000))
    aid = page.project.audio_tracks[0].id
    t.setFocus()
    QTest.keyClick(t, Qt.Key_A)
    click(t, aid, 4000, sound=True)
    assert t.selected_segment_ids == {clips(page)[1][1].id} and t.selected_audio_clip_ids
    QTest.keyClick(t, Qt.Key_V)
    assert t.tool_mode == 'selection'
    click(t, aid, 4000, sound=True)
    assert t.selected_gap == (aid, 3000, 5000)
    QTest.keyClick(t, Qt.Key_Delete)
    app.processEvents()
    assert page.undo_stack.index() == 2, page.save_state.text()
    for action, expected in [(None, 3000), (page.undo_stack.undo, 5000), (page.undo_stack.redo, 3000)]:
        if action:
            action()
        assert page.project.audio_tracks[0].clips[1].timeline_in_ms == clips(page)[1][1].timeline_in_ms == expected


def test_source_hour_on_playhead(timeline, app, monkeypatch):
    from twobyteasr.studio import timeline_paint
    t = timeline
    moment = 4016749
    observed = []
    formatter = timeline_paint.format_timeline_timecode

    def record(ms):
        text = formatter(ms)
        observed.append(text)
        return text

    monkeypatch.setattr(timeline_paint, 'format_timeline_timecode', record)
    monkeypatch.setattr(t, '_duration_ms', lambda: 6000000)
    t.set_visible_window(moment - 10000, 20000)
    t.set_playhead(moment)
    app.processEvents()
    t.grab()
    assert '01:06:56.749' in observed
    shot(t, 'hour')


def test_independent_audio_copy_and_target(app):
    from twobyteasr.projects.studio_project import AudioTrack, AudioClip
    p = project()
    clip = AudioClip('music-bed', p.media_pool[0].asset_id, 0, 4000, 2000, 6000)
    p.audio_tracks.extend([AudioTrack('background', '配乐', [clip]), AudioTrack('empty', '环境音', [])])
    data = capture(p, ClipSelection(audio_ids={clip.id}))
    assert not data.videos
    stack = QUndoStack()
    stack.push(paste_command(p, data, 8000, target=('audio', 'empty')))
    duplicate = next(a for a in p.audio_tracks if a.id == 'empty').clips[0]
    assert duplicate.timeline_in_ms == 8000 and duplicate.id != clip.id and not duplicate.linked_video_clip_id
    stack.undo()
    assert not next(a for a in p.audio_tracks if a.id == 'empty').clips


def test_clips_panel_request_uses_analysis_pipeline(app, monkeypatch):
    from tests.test_clip_ai_contract import fixture
    from twobyteasr.studio import studio_highlight_analyzer as analyzer
    from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
    project = fixture()
    requests = []

    class Provider:
        def complete(self, messages, **kwargs):
            requests.append(kwargs)
            return '{"candidates":[]}'

    monkeypatch.setattr(analyzer, 'provider_for_stage', lambda *a, **kwargs: Provider())
    panel = HighlightAssistantPanel()
    panel.resize(500, 700)
    panel.show()
    panel.set_project_status(project, '')
    panel.clips_tab_button.click()
    app.processEvents()
    options = []
    panel.analyze_requested.connect(options.append)
    button = panel.empty_analyze_subtitles if panel.empty_analyze_subtitles.isVisible() else panel.analyze_button
    assert button.isVisible()
    assert '候选窗口的文字与时间交给所选文字 AI' in button.toolTip()
    assert '未配置时仅在本地初筛' in button.toolTip()
    QTest.mouseClick(button, Qt.LeftButton)
    assert options and options[0]['mode'] == 'subtitles'
    result = analyzer.analyze_highlights(project, **options[0], runtime_settings={}, post=lambda: None)
    assert result['llm_status'] == 'completed' and not result['candidates']
    assert len(requests) == 1 and requests[0]['enable_thinking'] == 'high'
    panel.analysis_finished()
    panel.close()
    panel.deleteLater()
