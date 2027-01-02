"""Films with two sounds (game and microphone, say) that were moved to another video track, and W, Q and undo while they play.

The project, its edits and the plan are the real ones; only page, player and sound output are stand-ins. What is asked
for here is which tracks an edit silences: every sound of the film that changes, none of the film that goes on, never the BGM.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import subtitle_core  # noqa: F401  the load order of the product: this first

from tests.test_edit_continuity_20261228 import Page
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject, VideoClip,
                                                stream_lane_tracks)
from twobyteasr.studio.edit_continuity import continuity_of, linked_audio_tracks
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, reassign_clips_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of

AT = 3000


@pytest.fixture
def project(tmp_path):
    """V1: film a (0 to 6 s), then film b, both with two sounds. BGM under all of it."""
    for name in ('a.mkv', 'b.mkv', 'bgm.wav'):
        (tmp_path/name).write_bytes(b'x')
    sounds = [dict(index=number + 1, ordinal=number, codec='aac', channels=2) for number in range(2)]
    project = SubtitleProject(StudioMedia(str(tmp_path/'a.mkv'), duration_ms=20_000, width=1920, height=1080))
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    first = project.media_pool[0]
    first.audio_metadata.update(has_audio=True, streams=sounds)
    project.media_pool += [MediaAsset('b', str(tmp_path/'b.mkv'), 'b', 'b', 20_000, {'has_video': True}, {'has_audio': True, 'streams': sounds}),
                           MediaAsset('bgm', str(tmp_path/'bgm.wav'), 'bgm', 'bgm', 20_000, {'has_video': False}, {'has_audio': True})]
    project.video_tracks[0].clips = [VideoClip('a', first.asset_id, 0, 6000, 0, 6000), VideoClip('b', 'b', 1000, 15_000, 6000, 20_000)]
    from twobyteasr.timeline.studio_edit_sequence import VideoSegment, replace_runtime_sequence
    sequence = sequence_of(project)
    sequence.segments = [VideoSegment('a', str(tmp_path/'a.mkv'), 0, 6000, 0, 6000), VideoSegment('b', str(tmp_path/'b.mkv'), 1000, 15_000, 6000, 20_000)]
    replace_runtime_sequence(project, sequence)
    project.audio_tracks.append(AudioTrack('BGM', 'BGM', [AudioClip('bgm', 'bgm', 0, 20_000, 0, 20_000)]))
    project.validate()
    for lane in project.audio_tracks:
        lane.muted = False              # further sounds of a file start muted
    return project


def moved(project, clip):
    """One film goes to a new video track, with both its sounds."""
    start = 0 if clip == 'a' else 6000
    command = reassign_clips_command(project, project.video_tracks[0].id, '', [clip], start=start, new_track_index=1)
    command.redo()
    return command


def sounds(project, clip):
    """The audio tracks of a film's sounds."""
    return sorted(lane.id for lane in project.audio_tracks if any(sound.linked_video_clip_id == clip for sound in lane.clips))


def heard(project, at):
    return {(row['audio_track_id'], row['stream_index']) for row in playback_plan(project).audio_at(at)}


def silenced(project, before_ms, after_ms, cut_ms, target_ms, change):
    """What the page silences for an edit, given where the sound is when the edit is made."""
    page = Page()
    page.project = project
    page.audio_engine.silent = asked = []
    page.audio_engine.silence_tracks = lambda tracks, *place: asked.append((list(tracks), *place))
    owner = continuity_of(page)
    owner.plan = playback_plan(project)
    change()
    owner._silence_changed(before_ms, after_ms, cut_ms, target_ms)
    return asked[-1]


@pytest.mark.parametrize('who', ['', 'a', 'b'], ids=['both on V1', 'this one moved', 'the next one moved'])
def test_both_sounds_are_known_as_the_films_own(project, who):
    if who:
        moved(project, who)
    assert len(sounds(project, 'a')) == len(sounds(project, 'b')) == 2
    assert linked_audio_tracks(project, AT) == sounds(project, 'a')
    assert linked_audio_tracks(project, 8000) == sounds(project, 'b')
    assert {stream for track, stream in heard(project, AT) if track != 'BGM'} == {0, 1}
    assert ('BGM', 0) in heard(project, AT)


@pytest.mark.parametrize('behind', [0, 40])
@pytest.mark.parametrize('who', ['', 'a', 'b'], ids=['both on V1', 'this one moved', 'the next one moved'])
def test_w_ends_both_sounds_from_the_cut_on_and_not_the_bgm(project, who, behind):
    if who:
        moved(project, who)
    old = sounds(project, 'a')
    tracks, *place = silenced(project, AT - behind, AT - behind, AT, AT, lambda: playhead_edit_command(project, 'ripple_end', AT).redo())
    assert tracks == old and place == ([AT] if behind else [])
    assert {track for track, _ in heard(project, AT)} == {*sounds(project, 'b'), 'BGM'}


@pytest.mark.parametrize('who', ['', 'a'], ids=['both on V1', 'this one moved'])
def test_a_part_of_a_millisecond_before_the_cut_is_no_reason_to_let_the_film_go_on(project, who):
    """The place of the sound is no whole number. 2999.9999 used to be read as 2999, where the film is still right."""
    if who:
        moved(project, who)
    old = sounds(project, 'a')
    command = playhead_edit_command(project, 'ripple_end', AT)
    for behind in (.01, .4, .999, 1.01, *(k * 40 / 97 for k in range(3, 97))):
        tracks, *place = silenced(project, AT - behind, AT - behind, AT, AT, command.redo)
        assert (tracks, place) == (old, [AT] if behind > 1 else []), behind
        command.undo()


@pytest.mark.parametrize('behind', [0, 40])
@pytest.mark.parametrize('who', ['', 'a', 'b'], ids=['both on V1', 'this one moved', 'the next one moved'])
def test_q_and_its_undo_silence_neither_sound(project, who, behind):
    if who:
        moved(project, who)
    command = playhead_edit_command(project, 'ripple_start', AT)
    assert silenced(project, AT - behind, max(0, -behind), AT, 0, command.redo)[0] == []
    assert silenced(project, 500, AT + 500, 0, AT, command.undo)[0] == []


def test_the_undo_of_w_ends_both_sounds_of_the_other_film(project):
    moved(project, 'b')
    command = playhead_edit_command(project, 'ripple_end', AT)
    command.redo()
    now = sounds(project, 'b')
    assert silenced(project, AT + 700, AT + 700, AT, AT, command.undo)[0] == now
    assert {track for track, _ in heard(project, AT + 700)} == {*sounds(project, 'a'), 'BGM'}


@pytest.mark.parametrize('at, plays, moves', [(AT, 'a', 'a'), (8000, 'b', 'b'), (AT, 'a', 'b'), (8000, 'b', 'a')])
def test_a_move_to_another_track_silences_only_what_plays_and_moves(project, at, plays, moves):
    """There and back. The sounds that move get other tracks: theirs are the old ones until the new plan is spliced in."""
    made = []
    for change in (lambda: made.append(moved(project, moves)), lambda: made[0].undo()):
        old = sounds(project, moves)
        assert silenced(project, at, at, at, at, change)[0] == (old if plays == moves else [])


def test_the_lanes_of_the_other_track_are_the_ones_the_move_made(project):
    """What the edits above rest on: the second sound has a lane of its own on the new track, and it is heard."""
    command = moved(project, 'b')
    track = next(track.id for track in project.video_tracks if any(clip.id == 'b' for clip in track.clips))
    lane, = stream_lane_tracks(project, track)
    assert lane.stream_ordinal == 1 and not lane.muted and [clip.linked_video_clip_id for clip in lane.clips] == ['b']
    then = heard(project, 8000)
    command.undo()
    assert len(then) == len(heard(project, 8000)) == 3
