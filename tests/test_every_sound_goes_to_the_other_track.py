"""A clip with several sounds (game and microphone, say) keeps all of them when it goes to another video track.

Dragging it there used to drop the second sound without a word: looking at the drag already noted that the new track
had been given its lanes, so none was made on release. Without a drag the new lane was there, but muted, and the
volume the user had set on the sound was gone."""
import copy

import pytest

from tests.sync_marks import capture_audio_graph, document, film, marks
from twobyteasr.projects.studio_project import VideoClip, load_project, save_project, stream_lane_tracks
from twobyteasr.timeline import further_sounds
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, preview_clip_edit, reassign_clips_command
from twobyteasr.timeline.studio_transitions import set_transition

LATER = 1500


@pytest.fixture
def project(tmp_path):
    return film(tmp_path)


def second(project, track='V2'):
    return next((lane for lane in stream_lane_tracks(project, track) if lane.stream_ordinal == 1), None)


def heard(project):
    """What plays of the clip at every tenth of a second, counted from its start."""
    start = next(item.timeline_in_ms for track in project.video_tracks for item in track.clips if item.id == 'x')
    return {(part['stream_index'], at - start): (part['source_in_ms'] + at - part['timeline_in_ms'], part['gain_db'],
                                                 [(row['role'], row['start_ms'] - start, row['end_ms'] - start) for row in part['audio_envelopes']])
            for part in capture_audio_graph(project)['segments'] if part['asset_id'] == 'x'
            for at in range(part['timeline_in_ms'], part['timeline_out_ms'], 100)}


def streams(rows):
    return {stream for stream, _at in rows}


def drag(project, source='V2', target='V3', by=LATER, look=True):
    """As the timeline does it: every place under the pointer is tried, then the clip is let go."""
    start = next(item.timeline_in_ms for track in project.video_tracks for item in track.clips if item.id == 'x')
    held = dict(track_id=source, clip_id='x', mode='move', origin_in=start, target_track_id=target)
    if not target:
        held['new_track_index'] = len(project.video_tracks)
    if look:
        for step in (by // 2, by):
            preview_clip_edit(project, dict(held, preview_in=start + step))
    command = reassign_clips_command(project, source, target, ['x'], start=start + by,
                                     **({} if target else dict(new_track_index=len(project.video_tracks))))
    command.redo()
    return command


@pytest.mark.parametrize('look', [True, False], ids=['dragged', 'at once'])
@pytest.mark.parametrize('target', ['V3', ''], ids=['to a track', 'to a new track'])
def test_both_sounds_are_heard_as_before(project, tmp_path, target, look):
    sound = second(project).clips[0]
    sound.gain_db = -9.
    set_transition(project, 'audio', second(project).id, sound.id, '', 'out', 400)
    then = heard(project)
    assert streams(then) == {0, 1} and then[1, 0][1:] == (-9., [('out', 5600, 6000)])
    before, command = document(project), drag(project, target=target, look=look)
    assert heard(project) == then
    after = document(project)
    command.undo()
    assert document(project) == before
    command.redo()
    assert document(project) == after
    assert heard(load_project(save_project(project, tmp_path/'saved.2byteproj'))) == then


def test_a_silent_sound_stays_silent_and_can_be_switched_on(project):
    second(project).muted = True
    then = heard(project)
    assert streams(then) == {0}
    drag(project)
    assert heard(project) == then and second(project, 'V3').muted
    second(project, 'V3').muted = False
    assert streams(heard(project)) == {0, 1}


def test_a_sound_switched_off_by_itself_stays_off(project):
    second(project).clips[0].enabled = False
    then = heard(project)
    drag(project)
    assert heard(project) == then and not second(project, 'V3').clips[0].enabled


def test_volume_and_solo_of_the_lane_go_along(project):
    lane = second(project)
    lane.soloed = True
    project.studio_state['audio_track_gain_db'] = {lane.id: -6.}
    then = heard(project)
    drag(project)
    assert heard(project) == then
    assert project.studio_state['audio_track_gain_db'][second(project, 'V3').id] == -6.


def test_looking_at_a_drag_changes_nothing(project):
    before = document(project)
    held = dict(track_id='V2', clip_id='x', mode='move', origin_in=10_000)
    preview_clip_edit(project, dict(held, target_track_id='V3', preview_in=12_000))
    preview_clip_edit(project, dict(held, new_track_index=4, preview_in=12_000))
    preview_clip_edit(project, dict(held, preview_in=12_000))
    assert document(project) == before


def test_there_and_back_and_there_again(project):
    second(project).clips[0].gain_db = -9.
    then = heard(project)
    for source, target in (('V2', 'V3'), ('V3', 'V2'), ('V2', '')):         # V3 goes away with its last clip
        drag(project, source, target)
        assert heard(project) == then, (source, target)
    assert len([lane for lane in project.audio_tracks if any(clip.asset_id == 'x' for clip in lane.clips)]) == 2


def test_a_move_that_was_undone_can_be_made_again(project):
    then = heard(project)
    drag(project).undo()
    drag(project, by=2 * LATER)
    assert heard(project) == then


def test_a_lane_that_is_there_already_is_used(project):
    """Its switches are its own, as they are for the first sound of a clip."""
    project.video_tracks[2].clips.append(VideoClip('other', 'x', 0, 5000, 40_000, 45_000))
    project.validate()
    lane, count = second(project, 'V3'), len(project.audio_tracks)
    assert lane.muted and [clip.linked_video_clip_id for clip in lane.clips] == ['other']
    second(project).clips[0].gain_db = -9.
    drag(project)
    lane = second(project, 'V3')
    assert lane.muted and [(clip.linked_video_clip_id, clip.gain_db) for clip in lane.clips] == [('x', -9.), ('other', 0.)]
    assert len(project.audio_tracks) == count


def test_a_deleted_sound_does_not_come_back(project):
    project.audio_tracks.remove(second(project))
    project.validate()
    assert second(project) is None
    then = heard(project)
    drag(project)
    project.validate()
    assert second(project, 'V3') is None and heard(project) == then


@pytest.mark.parametrize('look', [True, False], ids=['dragged', 'at once'])
def test_a_locked_sound_holds_the_clip(project, look):
    second(project).locked = True
    before = document(project)
    with pytest.raises(ValueError, match='锁定'):
        drag(project, look=look)
    assert document(project) == before


def test_other_clips_of_the_track_keep_their_sounds(project):
    before = {item: row for item, row in marks(project).items() if ' x' not in item and item != 'caption carried'}
    drag(project)
    after = marks(project)
    assert {item: after[item] for item in before} == before


def asset(project):
    return next(row for row in project.media_pool if row.asset_id == 'x')


@pytest.mark.parametrize('noted', [None, 3, '', ['V2']], ids=['no note', 'a number', 'empty', 'a list'])
@pytest.mark.parametrize('streams', [2, 'aac', None, [7, 'aac'], {'a': 1, 'b': 2}], ids=['a number', 'a word', 'none', 'odd rows', 'a mapping'])
def test_a_file_whose_sounds_are_noted_oddly_can_still_be_cut_and_moved(project, streams, noted):
    """An old project, or one changed by another program, may hold something else where the list of sounds belongs."""
    for lane in project.audio_tracks:
        if lane.stream_ordinal >= 0:
            lane.clips = []
    held = asset(project).audio_metadata = {'has_audio': True, 'streams': streams, **({} if noted is None else {'stream_lanes_for': noted})}
    before = document(project), dict(held)
    for make in (lambda: drag(project), lambda: cut(project)):
        command = make()
        assert document(project) != before[0]
        command.undo()
        assert (document(project), asset(project).audio_metadata) == before


def cut(project):
    command = clip_edit_command(project, 'V2', 'split', clip_id='x', time_ms=12_000)
    command.redo()
    return command


def test_a_file_that_now_has_one_sound_keeps_its_note_while_a_drag_is_looked_at(project):
    asset(project).audio_metadata['streams'] = asset(project).audio_metadata['streams'][:1]
    test_looking_at_a_drag_changes_nothing(project)


def test_undo_takes_the_first_note_of_a_file_away_again(project):
    before = {**asset(project).audio_metadata}
    before.pop('stream_lanes_for')
    after = {**before, 'stream_lanes_for': ['V3']}
    drafted = copy.copy(project)
    drafted.media_pool = [copy.copy(row) for row in project.media_pool]
    asset(project).audio_metadata, asset(drafted).audio_metadata = dict(before), dict(after)
    changed = further_sounds.changed_notes(project, drafted)
    further_sounds.put_notes(project, changed, True)
    assert asset(project).audio_metadata == after
    further_sounds.put_notes(project, changed, False)
    assert asset(project).audio_metadata == before
