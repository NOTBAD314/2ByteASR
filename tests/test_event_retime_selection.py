"""Retime selection is an editor decision, not an observation of source time."""
from types import SimpleNamespace
import pytest
from PySide6.QtWidgets import QApplication
from tests.test_clip_speed import film
from twobyteasr.studio.clip_speed_panel import ClipSpeedCard
from twobyteasr.studio.studio_timeline import WaveformTimeline
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_selection import ClipSelection, expand_linked_selection


def settle():
    for _ in range(5):
        QApplication.processEvents()


@pytest.fixture
def desk(film):
    page = SubtitleStudioPage()
    page._defer_clip_edit_seek = True
    page.project = project = film.project
    t = page.timeline
    t.set_project(project)
    t.thumbnail_requests_enabled = False
    t._thumbnails.set_paused(True)
    page.cue_model.set_project(project)
    card = page.clip_speed_card
    card.set_expanded(True)
    card._watch()
    ids = [v.id for v in film.main]
    try:
        yield page, t, card, ids
    finally:
        page.close_page()
        page.deleteLater()
        settle()


def pick(t, ids, linked=False):
    selection = ClipSelection(video_ids=set(ids))
    if linked:
        selection = expand_linked_selection(t.project, selection)
    t._publish_clip_selection(selection)
    settle()


def apply(card, value):
    card.presets[value].click()
    assert card.apply_button.isEnabled(), card.status.text()
    card.apply_button.click()
    settle()


def check(t, card, ids):
    # A hidden inspector can refresh on show, but must resolve the right IDs.
    assert t.selected_segment_ids == set(ids)
    assert t.selected_segment_id in ids if ids else not t.selected_segment_id
    assert t.selected_video_clip_id in ids if ids else not t.selected_video_clip_id
    card.refresh()
    assert {x.clip for x in card._targets} == set(ids)


@pytest.mark.parametrize('batch,linked', [(False,False),(True,False),(False,True),(True,True)])
def test_second_command_and_history_keep_the_actual_selection(desk, batch, linked):
    page, t, card, ids = desk
    chosen = ids[1:] if batch else ids[1:2]
    t.set_playhead(0)
    pick(t, chosen, linked)
    card.refresh()
    audio = set(t.selected_audio_clip_ids)
    apply(card, 2.)
    check(t, card, chosen)
    assert t.playhead_ms == 0 and t.selected_audio_clip_ids == audio
    apply(card, 1.)
    assert [v.playback_rate for v in page.project.video_tracks[0].clips] == [1.,1.,1.]
    pick(t, ids[:1])
    page.undo_stack.undo()
    settle()
    check(t, card, ids[:1])
    assert [v.playback_rate for v in page.project.video_tracks[0].clips] == [1.,2.,2. if batch else 1.]
    pick(t, ids[2:])
    page.undo_stack.redo()
    settle()
    check(t, card, ids[2:])
    assert not page.session.runtime.subscriber_errors


@pytest.mark.parametrize('at,expected', [(4250,4125),(9500,7500)])
def test_mapping_and_explicit_seek_still_work(desk,at,expected):
    page,t,card,ids = desk
    t.set_playhead(at)
    pick(t,ids[1:2])
    card.refresh()
    apply(card,2.)
    assert t.playhead_ms == expected
    check(t,card,ids[1:2])
    page._seek(.8)
    assert t.playhead_ms == 800
    pick(t,[])
    page.undo_stack.undo()
    settle()
    assert t.playhead_ms == 800
    check(t,card,[])


@pytest.mark.parametrize('context', ['different','roundtrip','generation','rebind','detach','same','seek'])
def test_draft_requires_current_binding(film,context):
    t = WaveformTimeline()
    t.set_project(film.project)
    t.thumbnail_requests_enabled = False
    t._thumbnails.set_paused(True)
    session = SimpleNamespace(generation=1)
    page = SimpleNamespace(project=film.project, timeline=t, undo_stack=film.stack, session=session)
    card = ClipSpeedCard(page)
    first, second = [x.id for x in film.main[:2]]
    try:
        pick(t,[second])
        card.set_expanded(True)
        card._watch()
        card.refresh()
        card.presets[2.].click()
        before = film.stack.index()
        if context=='generation':
            session.generation += 1
        elif context in ('rebind','detach'):
            if context=='detach':
                t.set_project(None)
            t.set_project(film.project)
            pick(t,[second])
        elif context=='seek':
            t.set_playhead(500)
        elif context=='same':
            pick(t,[second])
        else:
            t._publish_clip_selection(ClipSelection(video_ids={first}))
            if context=='roundtrip':
                t._publish_clip_selection(ClipSelection(video_ids={second}))
        card.apply_button.click()
        settle()
        accepted = context in ('same','seek')
        assert film.stack.index() == before + int(accepted)
        assert film.find(first).playback_rate == 1.
        assert film.find(second).playback_rate == (2. if accepted else 1.)
    finally:
        card.close()
        t.close()
        t.deleteLater()
        card.deleteLater()
        settle()


@pytest.mark.parametrize('rebind', [False, True])
def test_undo_does_not_expand_new_subset_with_same_focus_and_sound(desk,rebind):
    page,t,card,ids = desk
    linked = expand_linked_selection(page.project, ClipSelection(video_ids={ids[1]}))
    assert linked.audio_ids
    t.set_playhead(0)
    pick(t, ids[1:2])  # preserve the focus irrespective of UUID sort order
    t._publish_clip_selection(ClipSelection(video_ids=set(ids[1:]),audio_ids=set(linked.audio_ids)))
    assert t.selected_video_clip_id == ids[1]
    settle()
    card.refresh()
    apply(card,2.)
    check(t,card,ids[1:])
    if rebind:
        t.set_project(page.project)
        t.thumbnail_requests_enabled = False
    t._publish_clip_selection(linked)
    settle()
    check(t,card,ids[1:2])
    for go in (page.undo_stack.undo,page.undo_stack.redo):
        go()
        settle()
        check(t,card,ids[1:2])
        assert t.selected_audio_clip_ids == linked.audio_ids
    apply(card,1.)
    assert [v.playback_rate for v in page.project.video_tracks[0].clips] == [1.,1.,2.]
