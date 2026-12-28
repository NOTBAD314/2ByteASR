"""With no film on the timeline, Q and W may make a caption shorter, never longer.

Decided on 2026-12-27. Driven through the page, as the keys do it.
"""
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.projects.studio_project_controller import save_project
from twobyteasr.timeline.studio_media_pool import primary_video_track_id
from twobyteasr.timeline.studio_track_delete import delete_clips

from .studio_layers import opened

CUES = {"first": (2000, 4000, "A"), "long": (8000, 14_000, "B"), "last": (16_000, 18_000, "A")}


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    folder = tmp_path_factory.mktemp("film")
    project = SubtitleProject(media=StudioMedia("D:/fixture.mp4", "fixture.mp4", 30_000, "film", width=1280, height=720),
                              speakers=[StudioSpeaker("A", "甲"), StudioSpeaker("B", "乙")],
                              cues=[StudioCue(key, start, end, f"字幕{key}", who) for key, (start, end, who) in CUES.items()])
    project.validate()
    with pytest.MonkeyPatch.context() as patch, \
            opened(save_project(project, folder / "film.2byteproj"), patch, seconds=30) as page:
        patch.setattr(page, "_seek", lambda _seconds: None)
        yield page


@pytest.fixture
def page(studio):
    yield studio
    studio.timeline.locked_speakers = set()
    studio.undo_stack.setIndex(0)


def times(page):
    return {cue.id: (cue.start_ms, cue.end_ms) for cue in page.project.cues}


def without_film(page):
    """The only picture is deleted; the steps on the undo stack from here on are the keys' own."""
    track = next(track for track in page.project.video_tracks if track.id == primary_video_track_id(page.project))
    delete_clips(page, track.id, [clip.id for clip in track.clips])
    assert not any(track.clips for track in (*page.project.video_tracks, *page.project.audio_tracks))
    assert page.undo_stack.index() == 1
    return times(page)


def steps(page):
    return page.undo_stack.index() - 1


def press(page, key, at, *, chosen=None, lane=None):
    page.timeline.selected_track_header = ("subtitle", lane) if lane else None
    page._manual_selection_hold = False
    if chosen:
        page.select_cue(chosen)
        page._manual_selection_hold = True
    page.timeline.set_playhead(at)
    page._trim_to_playhead({"Q": "start", "W": "end"}[key])


@pytest.mark.parametrize("key, at, nearest", [
    ("W", 4500, "first"), ("Q", 7500, "long"), ("W", 14_300, "long"), ("Q", 15_800, "last")])
@pytest.mark.parametrize("how", ["playhead", "track", "chosen"])
def test_a_caption_beside_the_playhead_keeps_its_length(page, key, at, nearest, how):
    before = without_film(page)
    press(page, key, at, chosen=nearest if how == "chosen" else None, lane=CUES[nearest][2] if how == "track" else None)
    assert times(page) == before and steps(page) == 0


@pytest.mark.parametrize("key, after", [("Q", (10_000, 14_000)), ("W", (8000, 10_000))])
@pytest.mark.parametrize("how", ["playhead", "track", "chosen"])
def test_a_caption_under_the_playhead_is_still_shortened(page, key, after, how):
    before = without_film(page)
    press(page, key, 10_000, chosen="long" if how == "chosen" else None, lane="B" if how == "track" else None)
    assert times(page) == {**before, "long": after} and steps(page) == 1
    page.undo_stack.undo()
    assert times(page) == before


@pytest.mark.parametrize("key, at", [("W", 8500), ("Q", 13_500)])
def test_a_locked_caption_under_the_playhead_does_not_hand_the_key_to_its_neighbour(page, key, at):
    before = without_film(page)
    page.timeline.locked_speakers = {"B"}
    press(page, key, at)
    assert times(page) == before and steps(page) == 0


@pytest.mark.parametrize("key, at", [("W", 4500), ("Q", 7500)])
def test_the_highlight_stays_where_it_was_when_there_is_nothing_to_shorten(page, key, at):
    without_film(page)
    page.select_cue("last")
    press(page, key, at)
    assert page.selected_cue_id == "last"


@pytest.mark.parametrize("key, at", [("Q", 8000), ("W", 14_000)])
def test_nothing_happens_exactly_at_the_edge(page, key, at):
    before = without_film(page)
    press(page, key, at)
    assert times(page) == before and steps(page) == 0


@pytest.mark.parametrize("key, at, after", [("W", 4500, (2000, 4500)), ("Q", 1500, (1500, 4000))])
def test_with_a_film_a_chosen_caption_can_still_be_made_longer(page, key, at, after):
    before = times(page)
    press(page, key, at, chosen="first")
    assert times(page) == {**before, "first": after}
