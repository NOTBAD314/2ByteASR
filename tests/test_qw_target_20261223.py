"""Q / W find the film at the playhead: rules 1-12 of 2026-12-23."""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from types import SimpleNamespace
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, StudioCue, StudioMedia, SubtitleProject, VideoClip,
                                                VideoTrack)
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, push_playhead_edit
from twobyteasr.timeline.studio_ripple_target import NothingToCut, resolve


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def film():
    """V1: three clips up to 90 s, a hole, one more; V2: one clip over the second."""
    project = SubtitleProject(StudioMedia('film.mp4', duration_ms=200_000, width=1280, height=720),
                              cues=[StudioCue('early', 84_000, 86_000, '然后这个万毒鸠羽', 'S00'),
                                    StudioCue('later', 95_000, 97_000, '后面一句', 'S00')])
    project.render_settings['_cue_domain'] = 'timeline'
    project.validate()
    v1 = project.video_tracks[0]
    for at in (30_000, 60_000, 90_000, 120_000):
        clip = next(c for c in v1.clips if c.timeline_in_ms < at < c.timeline_out_ms)
        clip_edit_command(project, v1.id, 'split', clip_id=clip.id, time_ms=at).redo()
        v1 = project.video_tracks[0]
    return project


def timeline(**values):
    return SimpleNamespace(**{**dict(selected_track_header=None, selected_video_track_id='', selected_video_clip_id='',
                                     selected_segment_ids=set(), selected_audio_clip_ids=set(), selected_audio_track_id='',
                                     locked_speakers=set()), **values})


def layer(project, start, end, *, locked=False):
    asset = project.media_pool[0].asset_id
    project.video_tracks.append(VideoTrack(id='V2', name='V2', locked=locked, clips=[
        VideoClip(id='over', asset_id=asset, source_in_ms=0, source_out_ms=end - start, timeline_in_ms=start, timeline_out_ms=end)]))


def film_clip(project, at):
    return next(c for c in project.video_tracks[0].clips if c.timeline_in_ms <= at < c.timeline_out_ms)


@pytest.mark.parametrize('before, expected', [(True, (30_000, 33_217)), (False, (33_217, 60_000))])
def test_nothing_chosen_takes_the_main_clip(film, before, expected):
    target = resolve(film, 33_217, before, timeline=timeline())
    assert (target.start, target.end, target.clip_id) == (*expected, film_clip(film, 33_217).id)


def test_an_unchosen_upper_track_does_not_win_over_v1(film):
    layer(film, 31_000, 40_000)
    assert resolve(film, 33_000, True, timeline=timeline()).start == 30_000


def test_a_chosen_clip_counts_only_under_the_playhead(film):
    layer(film, 31_000, 40_000)
    chosen = timeline(selected_video_track_id='V2', selected_video_clip_id='over')
    assert resolve(film, 33_000, True, timeline=chosen).start == 31_000
    assert resolve(film, 70_000, True, timeline=chosen).start == 60_000
    far = timeline(selected_video_track_id=film.video_tracks[0].id, selected_video_clip_id=film.video_tracks[0].clips[0].id)
    assert resolve(film, 70_000, False, timeline=far).end == 90_000


def test_a_chosen_track_header_is_respected(film):
    layer(film, 31_000, 40_000)
    assert resolve(film, 33_000, False, timeline=timeline(selected_track_header=('video', 'V2'))).end == 40_000


def test_a_locked_main_track_is_left_alone(film):
    film.video_tracks[0].locked = True
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    sequence_of(film).video_track_locked = True
    with pytest.raises(NothingToCut) as said:
        resolve(film, 33_000, True, timeline=timeline())
    assert said.value.reason == 'track_locked'


@pytest.mark.parametrize('before', [True, False])
def test_exactly_on_a_cut_nothing_is_removed(film, before):
    with pytest.raises(NothingToCut) as said:
        resolve(film, 60_000, before, timeline=timeline())
    assert said.value.reason == 'exact_boundary'


def hole(film, start=60_000):
    v1 = film.video_tracks[0]
    v1.clips = [c for c in v1.clips if c.timeline_in_ms != start]


def music(film, start, end):
    film.audio_tracks.append(AudioTrack(id='A9', name='A9', clips=[AudioClip(
        id='music', asset_id=film.media_pool[0].asset_id, source_in_ms=0, source_out_ms=end - start,
        timeline_in_ms=start, timeline_out_ms=end)]))


def test_where_v1_ends_the_clip_that_goes_on_is_cut_only_inside_the_hole(film):
    hole(film)
    layer(film, 55_000, 70_000)
    target = resolve(film, 60_000, False, timeline=timeline())
    assert (target.clip_id, target.start, target.end) == ('over', 60_000, 70_000)
    with pytest.raises(NothingToCut):                       # to the left is the end of a clip of V1
        resolve(film, 60_000, True, timeline=timeline())


@pytest.mark.parametrize('over', [layer, music])
@pytest.mark.parametrize('before, expected', [(True, (60_000, 75_000)), (False, (75_000, 90_000))])
def test_nothing_beyond_a_hole_of_v1_goes_without_a_choice(film, over, before, expected):
    film.cues.clear()
    hole(film)
    over(film, 10_000, 180_000)
    target = resolve(film, 75_000, before, timeline=timeline())
    assert (target.start, target.end) == expected
    assert target.gap == (over is music) and not target.independent_audio
    if over is music:
        stack = QUndoStack()
        push_playhead_edit(stack, film, 'ripple_start' if before else 'ripple_end', 75_000)
        sound = next(t for t in film.audio_tracks if t.id == 'A9').clips
        assert [(c.timeline_in_ms, c.timeline_out_ms) for c in sound] == [(10_000, 180_000)]
        assert next(c.timeline_in_ms for c in film.video_tracks[0].clips if c.timeline_in_ms >= 60_000) == 75_000


def test_sound_after_the_end_of_the_film_can_be_cut(film):
    v1 = film.video_tracks[0]
    v1.clips = [c for c in v1.clips if c.timeline_in_ms < 90_000]
    film.cues.clear()
    music(film, 10_000, 180_000)
    tail, head = (resolve(film, 150_000, before, timeline=timeline()) for before in (False, True))
    assert (tail.start, tail.end, head.start, head.end) == (150_000, 180_000, 90_000, 150_000)


@pytest.mark.parametrize('over', [layer, music])
def test_a_locked_main_track_keeps_its_captions(film, over):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    over(film, 10_000, 180_000)
    film.video_tracks[0].locked = sequence_of(film).video_track_locked = True
    with pytest.raises(NothingToCut) as said:
        resolve(film, 33_000, True, timeline=timeline())
    assert said.value.reason == 'track_locked' and '点选' in str(said.value)
    if over is layer:                                       # what the user points at is still theirs to cut
        assert resolve(film, 33_000, True, timeline=timeline(
            selected_video_track_id='V2', selected_video_clip_id='over')).clip_id == 'over'


@pytest.mark.parametrize('before, expected', [(True, (30_000, 40_000)), (False, (40_000, 60_000))])
def test_a_chosen_clip_that_ends_at_the_playhead_is_elsewhere(film, before, expected):
    layer(film, 31_000, 40_000)
    target = resolve(film, 40_000, before, timeline=timeline(selected_video_track_id='V2', selected_video_clip_id='over'))
    assert (target.start, target.end) == expected


@pytest.mark.parametrize('action, length', [('ripple_start', 3_217), ('ripple_end', 26_783)])
def test_one_step_back_and_forth(film, action, length):
    stack, before = QUndoStack(), film.to_dict()
    push_playhead_edit(stack, film, action, 33_217)
    after = film.to_dict()
    assert stack.count() == 1
    assert [c.start_ms for c in film.cues] == [84_000 - length, 95_000 - length]
    stack.undo()
    assert film.to_dict() == before
    stack.redo()
    assert film.to_dict() == after


@pytest.mark.parametrize('off', ['clip', 'track'])
@pytest.mark.parametrize('before, expected', [(True, (30_000, 40_000)), (False, (40_000, 60_000))])
def test_a_switched_off_piece_of_v1_is_still_the_piece_that_is_cut(film, off, before, expected):
    layer(film, 5_000, 100_000)
    if off == 'clip':
        film_clip(film, 40_000).enabled = False
    else:
        film.video_tracks[0].enabled = False
    target = resolve(film, 40_000, before, timeline=timeline())
    assert (target.start, target.end) == expected
