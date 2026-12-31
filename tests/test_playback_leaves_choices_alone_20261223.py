"""User, 2026-12-23: just playing the film kept choosing captions, rebuilt the position panel at every line
and the tool panel went back to 视频 by itself. Playing, choosing, editing and the open page are separate."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.studio.studio_cue_controller import StudioCueController

LINES = [('a', 1000, 2500, '第一句'), ('b', 2700, 4200, '第二句'), ('c', 4300, 6000, '第三句'), ('d', 8000, 9500, '第四句')]


@pytest.fixture
def studio(tmp_path, monkeypatch):
    from tests.test_review_replay_and_window_bounds import _page
    app, page = _page(tmp_path, monkeypatch, [StudioCue(*line) for line in LINES])
    page.cue_controller.cancel_selection()
    page.video.blockSignals(True)           # no decoder here: its own position is always 0
    monkeypatch.setattr(page.video, 'visual_position', lambda: page.timeline.playhead_ms / 1000)
    page._selection_bound = []
    original = StudioCueController._select_cue_ui

    def bound(self, cue_id, **kwargs):
        page._selection_bound.append(cue_id)
        return original(self, cue_id, **kwargs)
    monkeypatch.setattr(StudioCueController, '_select_cue_ui', bound)
    yield app, page
    page.close_page()
    page.deleteLater()
    app.processEvents()


def play(app, page, first, last, step=40):
    """What a running film tells the page, and the stop at its end."""
    page._playback_state_changed(False)
    for ms in range(first, last, step):
        page.timeline.playhead_ms = ms
        page._update_active_cues(ms)
    app.processEvents()
    page._playback_state_changed(True)
    QTest.qWait(30)


@pytest.mark.parametrize('chosen', ['', 'a', 'several'])
def test_playing_pausing_and_seeking_choose_nothing(studio, monkeypatch, chosen):
    app, page = studio
    if chosen == 'a':
        page._timeline_cue_clicked('a')
    elif chosen:
        from twobyteasr.timeline.selection_scope import SelectionScope
        page.cue_controller.apply_selection_scope(SelectionScope.explicit(['a', 'c'], 'a'))
    page.context_tools._select(1)
    QTest.qWait(60)
    rebuilt = []
    monkeypatch.setattr(type(page.caption_transform_panel), 'refresh', lambda self, **kw: rebuilt.append(kw))
    monkeypatch.setattr(type(page), '_load_style_inspector', lambda self, *a, **kw: rebuilt.append(kw), raising=False)
    state = lambda: (page.session.selected_cue_id, page.selection_model.scope, page._manual_selection_hold,
                     sorted(page.selected_cue_ids()), page.context_drawer.currentIndex(), page.undo_stack.index(),
                     sorted(i.row() for i in page.cue_table.selectionModel().selectedRows()), app.focusWidget(),
                     page.timeline.selected_id, page.project.studio_state.get('revision'))
    before = state()
    page._selection_bound.clear()
    play(app, page, 1000, 5000)
    assert page.session.active_cue_ids == page.cue_model.active_cue_ids == {'c'} == set(page.timeline.active_cue_ids)
    page._seek(8.5)
    page._update_active_cues(8500)
    assert page.session.playhead_target_id == 'd'
    assert state() == before and not page._selection_bound and not rebuilt


def test_a_tool_page_the_user_opened_stays_when_a_clip_is_chosen(studio):
    app, page = studio
    drawer, video = page.context_drawer, page.video_transform_tab_index
    track, clip = page.project.video_tracks[0], page.project.video_tracks[0].clips[0]
    page._video_clip_selected(track.id, clip.id)
    assert drawer.currentIndex() == video               # nobody asked for a page yet: the clip's own
    for index in page.context_tools.visible_order():
        if index != video:
            page.context_tools._select(index)
            page._video_clip_selected(track.id, clip.id)
            play(app, page, 1000, 3000)
            assert drawer.currentIndex() == index
    page.show_tool_panel('video')
    assert drawer.currentIndex() == video


def test_a_command_without_a_choice_is_about_the_caption_under_the_playhead(studio):
    app, page = studio
    page.timeline.playhead_ms = 3400
    page._update_active_cues(3400)
    page.cue_controller.nudge(20)
    assert page._cue_lookup['b'].start_ms == 2720
    assert page.session.selected_cue_id == 'b' and not page._manual_selection_hold      # for this edit only
    page.cue_controller.nudge(20)
    assert page._cue_lookup['b'].start_ms == 2740
    play(app, page, 3400, 5000)
    assert not page.selected_cue_ids() and page.session.playhead_target_id == 'c'
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page._cue_lookup['b'].start_ms == 2700


def test_a_choice_the_film_has_left_is_no_default_target_but_stays_chosen(studio):
    app, page = studio
    page._timeline_cue_clicked('a')
    play(app, page, 1200, 5000)
    assert page.selected_cue_ids() == ['a'] and page.cue_controller.current_cue_id() == 'c'
    page._step_cue(1)
    assert page.session.selected_cue_id == 'd'
    page._timeline_cue_clicked('a')                     # chosen again with the playhead elsewhere: that is meant
    assert page.cue_controller.current_cue_id() == 'a'
    page.timeline.playhead_ms = 7000                    # a gap, no other caption passed
    page._update_active_cues(7000)
    assert page.cue_controller.current_cue_id() == 'a'
    page.timeline.playhead_ms = 5000
    page._update_active_cues(5000)
    page.timeline.playhead_ms = 7000                    # the same gap after passing 'c'
    page._update_active_cues(7000)
    assert page.cue_controller.current_cue_id() == 'c' and page.selected_cue_ids() == ['a']


def test_delete_never_takes_the_caption_that_only_plays(studio):
    app, page = studio
    play(app, page, 1000, 3400)
    page._delete_current()
    assert [c.id for c in page.project.cues] == ['a', 'b', 'c', 'd'] and page.undo_stack.index() == 0


def test_escape_then_e_in_a_gap_and_e_after_moving_there(studio):
    app, page = studio
    page.timeline.playhead_ms = 7000
    page.cue_controller.sync_playhead_target(7000, force=True)
    page._edit_subtitle_at_playhead()
    assert page._caption_draft.target.cue_id == 'c' and not page.selected_cue_ids()
    page._cancel_canvas_inline_edit()
    QTest.keyClick(page.timeline, Qt.Key.Key_Escape)
    assert not page.selected_cue_ids()
