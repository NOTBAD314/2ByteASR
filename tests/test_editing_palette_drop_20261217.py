"""Selection-only changes, actual timeline MIME delivery and undo/redo."""
import copy

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_quick_palette_20261216 import app, workbench, page, choose, clips
from tests.test_independent_caption_ripple import fixture
from twobyteasr.studio.palette_drop import mime_for
from twobyteasr.studio.quick_command_palette import open_palette
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_media_pool import create_video_track, create_audio_track, remove_video_clip
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.projects.studio_project import AudioClip


def test_empty_only_affected_av_pair_and_restore():
    project = fixture()
    spare = create_video_track(project)
    initial = copy.deepcopy((project.video_tracks, project.audio_tracks, project.av_track_groups))
    clip = project.video_tracks[1].clips[0]
    command = delete_selection_command(project, ClipSelection(video_ids={clip.id}))
    command.redo()
    assert [t.id for t in project.video_tracks] == ['V1', spare.id]
    assert all(t.linked_video_track_id != 'V2' for t in project.audio_tracks)
    assert not any(g.video_track_id == 'V2' for g in project.av_track_groups)
    command.undo()
    assert initial == (project.video_tracks, project.audio_tracks, project.av_track_groups)
    remove_video_clip(project, 'V2', clip.id)
    assert [t.id for t in project.video_tracks] == ['V1', spare.id]


def test_independent_sound_ripple_split_and_remove():
    project = fixture()
    lane = create_audio_track(project)
    lane.clips = [AudioClip('s', project.video_tracks[1].clips[0].asset_id, 0, 13000, 0, 13000)]
    before = copy.deepcopy(project.audio_tracks)
    command = ripple_ranges_command(project, [(2000, 4000), (5000, 6000)], include_independent_audio=True)
    command.redo()
    assert [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
            for c in next(t for t in project.audio_tracks if t.id == lane.id).clips] == [
                (0, 2000, 0, 2000), (4000, 5000, 2000, 3000), (6000, 13000, 3000, 10000)]
    command.undo()
    assert project.audio_tracks == before
    remove = ripple_ranges_command(project, [(0, 13000)], include_independent_audio=True)
    remove.redo()
    assert all(t.id != lane.id for t in project.audio_tracks)
    remove.undo()
    assert project.audio_tracks == before


def test_selection_keeps_tools_closed(page):
    page._collapse_context_panel()
    choose(page, 'clip', 0)
    page.context_panel.show()
    QApplication.processEvents()
    assert page.context_panel.isHidden() and 'tools' not in page.panel_layout.open
    page._toggle_context_panel(True)
    QApplication.processEvents()
    assert not page.context_panel.isHidden()


@pytest.mark.parametrize("native", [False, True])
def test_ripple_shortcut_and_undo(page, native):
    choose(page, 'clip', 0)
    page.timeline.setFocus()
    QApplication.processEvents()
    if native:
        assert page._dispatch_shortcut_key("Shift+Del", native=True)
    else:
        QTest.keyClick(page.timeline, Qt.Key_Delete, Qt.ShiftModifier)
    QApplication.processEvents()
    assert page.undo_stack.index() == 1, page.save_state.text()
    assert len(clips(page)) == 1 and clips(page)[0][1].timeline_in_ms == 0
    assert [c.id for c in page.project.cues] == ['cue-3']
    page.undo_stack.undo()
    assert len(clips(page)) == 2 and len(page.project.cues) == 3
    page.undo_stack.redo()
    assert len(clips(page)) == 1


@pytest.mark.parametrize('ident', ['motion:entry:char_pop', 'effect:gaussian_blur', 'transition:impact_flash',
                                   'transition:impact_push', 'preset:'])
def test_drag_targets(page, ident):
    timeline = page.timeline
    page._collapse_context_panel()
    dialog = open_palette(page)
    assert dialog.results.dragEnabled()
    if ident == 'preset:':
        ident += str(page.style_preset.itemData(1))
    dialog.reject()
    QApplication.processEvents()
    if ident.startswith(('motion:', 'preset:')):
        point = timeline._active_cue_rect('cue-1').center().toPoint()
    else:
        at = {'effect:gaussian_blur': 1500, 'transition:impact_flash': 5000, 'transition:impact_push': 0}[ident]
        point = QPoint(round(timeline._time_to_x(at))+2, round(timeline._video_track_rect('V1').center().y()))
    mime = mime_for(ident)
    args = Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
    for event in (QDragEnterEvent(point, *args), QDragMoveEvent(point, *args), QDropEvent(QPointF(point), *args)):
        QApplication.sendEvent(timeline, event)
        assert event.isAccepted(), (point, page.save_state.text(), event.type(), ident)
        if type(event) is QDragMoveEvent:
            assert timeline._effect_drop_frame.isVisible()
    assert not timeline._effect_drop_frame.isVisible()
    assert page.undo_stack.index() == 1
    if ident.startswith('transition:'):
        record = page.project.studio_state['clip_transitions'][0]
        assert record['edge'] == ('in' if ident.endswith('push') else 'seam')
        assert record['look']['id'] == ident.split(':')[1]
        from twobyteasr.studio.studio_transition_ui import show_properties
        show_properties(page, record['id'])
        assert page.context_panel.isHidden() and 'tools' not in page.panel_layout.open
    if ident.startswith('motion:'):
        cue = page.project.cues[0]
        assert page.project.effects[cue.effect_id]['entry']['type'] == 'char_pop'
    page.undo_stack.undo()
    assert page.undo_stack.index() == 0


def test_transition_header_and_text_focus_never_cut_previous_clip(page):
    choose(page, 'clip', 0)
    t = page.timeline
    t.selected_transition_id = 'transition'
    page._ripple_delete()
    t.selected_transition_id = ''
    t.selected_track_header = ('video', 'V1')
    page._ripple_delete()
    t.selected_track_header = None
    from PySide6.QtWidgets import QLineEdit
    edit = QLineEdit(page)
    edit.show()
    edit.setFocus()
    QApplication.processEvents()
    QTest.keyClick(edit, Qt.Key_Delete, Qt.ShiftModifier)
    edit.hide()
    assert page.undo_stack.index() == 0


def test_selected_caption_takes_precedence_over_stale_clip(page):
    choose(page, 'clip', 0)
    choose(page, 'caption', 'cue-2')
    assert not page.timeline.selected_segment_ids
    page.timeline.setFocus()
    QApplication.processEvents()
    page._ripple_delete()
    assert page.undo_stack.index() == 1
    assert [c.id for c in page.project.cues] == ['cue-1', 'cue-3']
    assert page.project.cues[-1].start_ms == 5200
    page.undo_stack.undo()
    assert page.project.cues[-1].start_ms == 6000


@pytest.mark.parametrize('ident', ['motion:entry:char_pop', 'effect:gaussian_blur', 'transition:impact_flash'])
def test_palette_drag_distance_and_cleanup(page, monkeypatch, ident):
    """A real list press and move. Only the platform drag manager is replaced."""
    from PySide6 import QtGui
    from twobyteasr.studio.quick_command_palette import ROLE, HEADER
    seen = []
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, Qt.Key_Space, Qt.ControlModifier)
    QApplication.processEvents()
    dialog = page._quick_palette
    dialog.query.setText(next(hit.title for hit in dialog.catalog.hits if hit.ident == ident))
    view = dialog.results
    QApplication.processEvents()
    item = next(view.item(i) for i in range(view.count()) if view.item(i).data(ROLE)[0] != HEADER
                and dialog.hits[view.item(i).data(ROLE)[1]].ident == ident)
    view.scrollToItem(item)
    start = view.visualItemRect(item).center()

    class Drag(QtGui.QDrag):
        def exec(self, actions):
            assert dialog.isVisible() and dialog.away is None
            assert not any(s.geometry().intersects(dialog.frameGeometry()) for s in QApplication.screens())
            data = self.mimeData()
            seen.append((data.formats()[0], bytes(data.data(data.formats()[0]))))
            return Qt.CopyAction

    monkeypatch.setattr(QtGui, 'QDrag', Drag)
    viewport = view.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, pos=start)
    for step in (2, QApplication.startDragDistance() + 5):
        point = start + QPoint(step, 0)
        move = QtGui.QMouseEvent(QtGui.QMouseEvent.Type.MouseMove, QPointF(point),
                                 QPointF(viewport.mapToGlobal(point)), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(viewport, move)
        if step == 2:
            assert not seen
    QTest.mouseRelease(viewport, Qt.LeftButton, pos=start)
    QApplication.processEvents()
    expected = mime_for(ident)
    assert seen == [(expected.formats()[0], bytes(expected.data(expected.formats()[0])))]
    assert page._quick_palette is None


def test_locked_caption_rejects_drop(page):
    timeline = page.timeline
    cue = page.project.cues[0]
    timeline.locked_speakers.add(cue.speaker_id)
    try:
        point = timeline._active_cue_rect(cue.id).center().toPoint()
        mime = mime_for('motion:entry:char_pop')
        args = Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
        for event in (QDragEnterEvent(point, *args), QDragMoveEvent(point, *args), QDropEvent(QPointF(point), *args)):
            QApplication.sendEvent(timeline, event)
        assert not event.isAccepted()
        assert page.undo_stack.index() == 0
    finally:
        timeline.locked_speakers.discard(cue.speaker_id)


def test_delete_overlay_with_focus_elsewhere_then_ctrl_z(page):
    from twobyteasr.timeline.studio_clip_edit import reassign_clips_command
    clip = clips(page)[1][1]
    page.undo_stack.push(reassign_clips_command(page.project, 'V1', '', [clip.id],
                                                new_track_index=1, start=1000, page=page))
    QApplication.processEvents()
    selected = next(t for t in page.project.video_tracks if t.id != 'V1')
    before = copy.deepcopy((page.project.video_tracks, page.project.audio_tracks, page.project.av_track_groups))
    page.timeline.selected_segment_ids = {clip.id}
    page.timeline._unified_selection = False
    page._video_clip_selected(selected.id, clip.id)
    # Host a focusable non-text control even in the compact offscreen layout.
    from PySide6.QtWidgets import QPushButton
    other = QPushButton('Other', page)
    other.show()
    QApplication.processEvents()
    QApplication.setActiveWindow(page)
    other.setFocus(Qt.OtherFocusReason)
    assert other.hasFocus() and not page.timeline.hasFocus(), QApplication.focusWidget()
    QTest.keyClick(other, Qt.Key_Delete)
    other.deleteLater()
    QApplication.processEvents()
    assert len(page.project.video_tracks) == 1
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, Qt.Key_Z, Qt.ControlModifier)
    QApplication.processEvents()
    assert before == (page.project.video_tracks, page.project.audio_tracks, page.project.av_track_groups)
