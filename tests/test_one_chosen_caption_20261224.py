"""Which caption is chosen is written down once: what the user sees chosen is what Delete, Alt+Right and the
style panel work on (review of 2026-12-24)."""
import copy

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest

from tests.test_playback_leaves_choices_alone_20261223 import play, studio  # noqa: F401


@pytest.fixture
def page(studio, monkeypatch):  # noqa: F811
    app, page = studio
    monkeypatch.setattr(page.video, 'seek', lambda *a, **k: None, raising=False)
    return page


def at(page, ms):
    page.timeline.playhead_ms = ms
    page._update_active_cues(ms)
    QTest.qWait(20)


def key(page, k, mods=Qt.NoModifier):
    page.timeline.setFocus()
    QTest.keyClick(page.timeline, k, mods)
    QTest.qWait(60)


ids = lambda page: [cue.id for cue in page.project.cues]


def chosen(page):
    """Every place that keeps or shows the choice; they have to agree."""
    session = page.session
    told = {session.selected_cue_id, page.timeline.selected_id or '', page.project._studio_state_runtime.selected_cue_id}
    assert len(told) == 1, told
    rows = [page.cue_model.cue_id(i.row()) if hasattr(page.cue_model, 'cue_id') else ids(page)[i.row()]
            for i in page.cue_table.selectionModel().selectedRows()]
    assert sorted(rows) == sorted(page.selected_cue_ids())
    return sorted(rows)


@pytest.mark.parametrize('trim', [Qt.Key.Key_Q, Qt.Key.Key_W])
def test_delete_after_esc_and_a_cut_removes_nothing(page, trim):
    page._timeline_cue_clicked('a')
    key(page, Qt.Key.Key_Escape)
    at(page, 8500)
    key(page, trim)
    left = ids(page)
    assert page.undo_stack.index() == 1 and chosen(page) == []
    key(page, Qt.Key.Key_Delete)
    assert ids(page) == left


def test_an_undo_never_brings_a_choice_nobody_sees(page, studio):  # noqa: F811
    at(page, 3400)
    page.cue_controller.merge_with_neighbor(1)
    play(studio[0], page, 3400, 8800)
    page.undo_stack.undo()
    QTest.qWait(40)
    shown = chosen(page)
    assert page.session.borrowed_selection_id == page.session.selected_cue_id
    before = ids(page)
    key(page, Qt.Key.Key_Delete)
    assert [k for k in before if k not in ids(page)] == shown
    play(studio[0], page, 2600, 8800)               # and it ends where the film moves on
    assert chosen(page) == []


def test_a_row_taken_back_out_leaves_the_other_one_chosen(page):
    at(page, 5000)
    model, rows = page.cue_table.selectionModel(), page.cue_model
    page.session.borrowed_selection_id = 'b'                # an edit had borrowed it a moment ago
    for row, how in ((1, QItemSelectionModel.ClearAndSelect), (3, QItemSelectionModel.Select), (3, QItemSelectionModel.Deselect)):
        model.select(rows.index(row, 0), how | QItemSelectionModel.Rows)
        QTest.qWait(40)
    assert chosen(page) == ['b'] and not page.session.borrowed_selection_id
    starts = {cue.id: cue.start_ms for cue in page.project.cues}
    key(page, Qt.Key.Key_Right, Qt.AltModifier)
    assert [cue.id for cue in page.project.cues if cue.start_ms != starts[cue.id]] == ['b']


@pytest.mark.parametrize('scope, changed', [('current', 'b'), ('selected', 'b'), ('speaker', 'abcd'), ('all', 'abcd')])
def test_the_style_panel_works_without_a_choice(page, scope, changed):
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    look = lambda: {cue.id: resolve_cue_visual(page.project, cue).style for cue in page.project.cues}
    at(page, 3400)
    page.show_tool_panel('style')
    QTest.qWait(80)
    page.style_scope.setCurrentIndex(page.style_scope.findData(scope))
    QTest.qWait(40)
    before = copy.deepcopy(look())
    size = page.style_font_size.value() + 9
    page.style_font_size.setValue(size)
    QTest.qWait(500)
    after = look()
    assert page.undo_stack.index() == 1
    assert ''.join(k for k in 'abcd' if after[k].font_size == size) == changed
    # Only what was typed: whatever else sets these captions apart stays theirs.
    for k in 'abcd':
        assert after[k].primary_color == before[k].primary_color and after[k].margin_v == before[k].margin_v
    page.undo_stack.undo()
    assert {k: v.font_size for k, v in look().items()} == {k: v.font_size for k, v in before.items()}


def test_with_no_caption_to_be_had_the_style_panel_says_so(page, monkeypatch):
    said = []
    monkeypatch.setattr(type(page.cue_controller), 'resolve_playhead_target', lambda self, ms: None)
    monkeypatch.setattr(page, '_show_studio_hint', lambda text, *a, **k: said.append(str(text)))
    at(page, 7000)
    page.show_tool_panel('style')
    QTest.qWait(80)
    page.style_scope.setCurrentIndex(page.style_scope.findData('current'))
    QTest.qWait(40)
    was = page.style_font_size.value()
    page.style_font_size.setValue(was + 9)
    QTest.qWait(500)
    assert page.undo_stack.index() == 0 and said and page.style_font_size.value() == was
    page._apply_style()
    assert page.undo_stack.index() == 0


def test_copying_and_pasting_a_style_takes_the_caption_under_the_playhead(page):
    at(page, 3400)
    key(page, Qt.Key.Key_C, Qt.ControlModifier | Qt.ShiftModifier)
    assert page._copied_style_payload
    page.cue_controller.cancel_selection()
    at(page, 8500)
    key(page, Qt.Key.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
    assert chosen(page) == ['d']


@pytest.mark.parametrize('picked, left', [('b', ''), ('bd', 'd')])
def test_a_cut_that_takes_the_chosen_caption_away_leaves_no_ghost(page, picked, left):
    from twobyteasr.timeline.selection_scope import SelectionScope
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    cue = next(cue for cue in page.project.cues if cue.id == 'b')
    page.cue_controller.apply_selection_scope(SelectionScope.explicit(tuple(picked), 'b'))
    QTest.qWait(40)
    page.undo_stack.push(ripple_ranges_command(page.project, [(cue.start_ms - 20, cue.end_ms + 20)]))
    QTest.qWait(60)
    assert 'b' not in ids(page) and chosen(page) == [k for k in left]
    starts = {cue.id: cue.start_ms for cue in page.project.cues}
    page.cue_controller.nudge(20)                                    # it raised: no such caption
    if left:
        assert [cue.id for cue in page.project.cues if cue.start_ms != starts[cue.id]] == [left]


def _sizes(page):
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    return {cue.id: resolve_cue_visual(page.project, cue).style.font_size for cue in page.project.cues}


@pytest.mark.parametrize('scope, changed', [('current', 'b'), ('all', 'abcd')])
@pytest.mark.parametrize('drag', [False, True])
def test_the_film_playing_on_does_not_take_a_style_edit_away(page, scope, changed, drag):
    at(page, 3400)
    page.show_tool_panel('style')
    QTest.qWait(80)
    page.style_scope.setCurrentIndex(page.style_scope.findData(scope))
    QTest.qWait(40)
    size = page.style_font_size.value()
    if drag:
        page._begin_style_scrub()
        page.style_font_size.setValue(size + 4)
        at(page, 5600)                                               # the next caption
        page.style_font_size.setValue(size + 9)
        page._finish_style_scrub()
    else:
        page.style_font_size.setValue(size + 9)
        at(page, 5600)
    QTest.qWait(400)
    assert ''.join(k for k, now in sorted(_sizes(page).items()) if now == size + 9) == changed
    assert set(_sizes(page).values()) == ({size + 9} if scope == 'all' else {size, size + 9}) and page.undo_stack.count() == 1
    assert chosen(page) == []                                        # and it goes where the film went on


def test_a_style_for_all_beside_a_chosen_clip_chooses_no_caption(page):
    track = page.project.video_tracks[0]
    page._video_clip_selected(track.id, track.clips[0].id)
    page.timeline.selected_video_clip_id = track.clips[0].id
    page.show_tool_panel('style')
    page.style_scope.setCurrentIndex(page.style_scope.findData('all'))
    QTest.qWait(80)
    size = page.style_font_size.value() + 9
    page.style_font_size.setValue(size)
    QTest.qWait(400)
    assert set(_sizes(page).values()) == {size}
    assert page.session.selected_cue_id == '' and page.timeline.selected_video_clip_id == track.clips[0].id
