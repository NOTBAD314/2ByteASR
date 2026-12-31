"""A note stays with what it was written about, and an AI's 「done」 is only as good as what changed (2026-12-23)."""
import copy

import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.timeline import ai_review as ar
from twobyteasr.timeline import ai_review_commands as arc
from twobyteasr.timeline.clip_speed import clip_speed_command
from twobyteasr.timeline.studio_clip_edit import reassign_clips_command
from twobyteasr.timeline.studio_media_pool import add_media_asset

from .test_ai_review import RING, holds, move, push
from .test_mcp_clips import desk, everything  # noqa: F401  (desk is a fixture)
from .test_mcp_effects import movie, still  # noqa: F401  (movie is a fixture)


def at(desk, name='n1'):  # noqa: F811
    return next(note['at_ms'] for note in ar.notes(desk.project) if note['id'] == name)


def piece(desk, ms):  # noqa: F811
    return next(clip for clip in desk.main.clips if clip.timeline_in_ms <= ms < clip.timeline_out_ms)


def split_out(desk):  # noqa: F811
    """The piece from 5 to 7 s with the noted moment in it."""
    desk.razor(5000)
    desk.razor(7000)
    return piece(desk, 6000)


def to_another_track(desk, start=5000):  # noqa: F811
    push(desk, reassign_clips_command(desk.project, desk.main.id, '', [split_out(desk).id], start=start, new_track_index=1))


def gone_by_hand(desk):  # noqa: F811
    gone = split_out(desk).id
    desk.by_hand(lambda working: working.video_tracks[0].clips.__setitem__(
        slice(None), [clip for clip in working.video_tracks[0].clips if clip.id != gone]))


def shown_twice(desk, away):  # noqa: F811
    """The same two seconds of the file once more at the end; then the first of them goes."""
    first = split_out(desk).id

    def again(working):
        clips = working.video_tracks[0].clips
        other = copy.deepcopy(next(clip for clip in clips if clip.id == first))
        other.id, other.timeline_in_ms, other.timeline_out_ms = 'again', 12000, 14000
        clips.append(other)
    desk.by_hand(again)
    if away:
        gone_by_name(desk, first)


def gone_by_name(desk, name):  # noqa: F811
    def away(working):
        for track in working.video_tracks:
            track.clips[:] = [clip for clip in track.clips if clip.id != name]
    desk.by_hand(away)


@pytest.mark.parametrize('name, act, now', [
    ('a cut before it', lambda d: d.cut((1, 2)), 5000),
    ('three cuts before it, one behind', lambda d: d.cut((0, .5), (2, 2.5), (4, 5), (9, 10)), 4000),
    ('a cut over it', lambda d: d.cut((5, 7)), None),
    ('a cut that ends at it', lambda d: d.cut((5, 6)), 5000),
    ('a cut that begins at it', lambda d: d.cut((6, 7)), None),
    ('a cut behind it', lambda d: d.cut((8, 9)), 6000),
    ('split there', lambda d: d.razor(6000), 6000),
    ('split around it', split_out, 6000),
    ('moved up a track', to_another_track, 6000),
    ('moved up a track and later', lambda d: to_another_track(d, 9000), 10000),
    ('twice as fast', lambda d: push(d, clip_speed_command(d.project, d.main.id, d.main.clips[0].id, 2.)), 3000),
    ('deleted by hand', gone_by_hand, None),
    ('the same of the file is there twice', lambda d: shown_twice(d, False), 6000)])
def test_where_a_note_is_after_an_edit(desk, tmp_path, name, act, now):  # noqa: F811
    push(desk, arc.note_command(desk.project, 6000, '太快', RING))
    before = desk.stack.index()
    act(desk)
    assert at(desk) == now
    assert [note['at_ms'] for note in ar.notes(load_project(save_project(desk.project, tmp_path/'again.2byteproj')))] == [now]
    after = desk.stack.index()
    desk.stack.setIndex(before)
    assert at(desk) == 6000
    desk.stack.setIndex(after)
    assert at(desk) == now


def test_a_note_does_not_go_to_a_copy_that_was_there_already(desk):  # noqa: F811
    shown_twice(desk, False)
    push(desk, arc.note_command(desk.project, 6000, '太快'))
    push(desk, arc.note_command(desk.project, 13000, '这里也是'))
    gone_by_name(desk, piece(desk, 6000).id)
    assert at(desk, 'n1') is None and at(desk, 'n2') == 13000


def test_a_note_where_a_piece_was_dragged_up_stays_there(desk):  # noqa: F811
    """The film has a hole there: the note counts from the piece before it, not from the end of the last one."""
    to_another_track(desk)
    push(desk, arc.note_command(desk.project, 6000, '太快'))
    assert at(desk) == 6000
    desk.cut((1, 2))
    assert at(desk) == 5000


def test_a_lock_goes_up_a_track_with_its_picture(desk):  # noqa: F811
    edit = move(desk, 5.4)
    push(desk, arc.lock_command(desk.project, edit))

    def fainter(working):
        clip = next(clip for track in working.video_tracks[1:] for clip in track.clips)
        clip.transform.opacity = .5
    assert holds(desk, lambda: to_another_track(desk, 12_000)), 'out of the film and to another time'
    before = desk.stack.index()
    to_another_track(desk)
    row, = ar.stretches(desk.project)
    assert (row['start_ms'], row['end_ms']) == (5400, 6600) and ar.locked(desk.project) == {edit}
    assert holds(desk, lambda: desk.by_hand(fainter)) and not holds(desk, lambda: move(desk, 2.))
    here = desk.stack.index()
    with pytest.raises(BridgeError) as caught, desk.bridge.own_write(desk.bridge.revision):       # as each of the AI's tools writes
        desk.by_hand(fainter)
    assert caught.value.code == 'locked_by_user' and desk.stack.index() == here
    desk.stack.setIndex(before)
    to_another_track(desk, 9000)
    row, = ar.stretches(desk.project)
    assert (row['start_ms'], row['end_ms']) == (9400, 10_600)


# ------------------------------------------------------------------ what was on the picture
def told(desk):  # noqa: F811
    return {row['id']: row for row in desk('list_notes', pictures=False)['notes']}


def card(desk):  # noqa: F811
    """A clip of the AI's own over the film from 5 to 7 s."""
    return desk('create_adjustment_layer', start_s=5, end_s=7)


def test_a_note_about_a_card_names_that_card_wherever_it_went(desk):  # noqa: F811
    first = card(desk)
    push(desk, arc.note_command(desk.project, 6000, '这张图太大', RING))
    row = told(desk)['n1']
    assert row['edits_there'] == [first['edit_id']] and 'was_there' not in row

    def later(working):
        clip = next(clip for track in working.video_tracks for clip in track.clips if clip.id == first['clip_id'])
        clip.timeline_in_ms, clip.timeline_out_ms = 9000, 11000
    desk.by_hand(later)
    row, = told(desk).values()
    assert row['edits_there'] == [] and row['was_there'] == [
        dict(edit_id=first['edit_id'], clip_id=first['clip_id'], start_s=9, end_s=11)]
    desk.stack.undo()
    gone_by_name(desk, first['clip_id'])
    other = card(desk)                                     # one like it at the same place is not the one meant
    row, = told(desk).values()
    assert row['edits_there'] == [other['edit_id']]
    assert row['was_there'] == [dict(edit_id=first['edit_id'], clip_id=first['clip_id'], gone=True)]


def test_a_note_about_the_person_s_own_picture(desk, tmp_path):  # noqa: F811
    mine = still(desk, tmp_path/'mine.png', (64, 64), start_ms=5000, length_ms=2000)
    push(desk, arc.note_command(desk.project, 6000, '挡住血条了'))
    assert 'was_there' not in told(desk)['n1']
    gone_by_name(desk, mine)
    still(desk, tmp_path/'other.png', (64, 64), start_ms=5000, length_ms=2000)
    assert told(desk)['n1']['was_there'] == [dict(clip_id=mine, gone=True)]


def test_a_sound_of_the_person_s_that_went(desk, tmp_path):  # noqa: F811
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    (tmp_path/'bell.wav').write_bytes(b'RIFF')
    asset = add_media_asset(desk.project, tmp_path/'bell.wav', duration_ms=500, audio_metadata=dict(has_audio=True))
    sound = AudioClip('bell', asset.asset_id, 0, 500, 1200, 1700)
    desk.by_hand(lambda working: working.audio_tracks.append(AudioTrack('fx', '音效', clips=[sound])))
    push(desk, arc.note_command(desk.project, 1300, '太吵'))
    assert ar.read(desk.project)['notes'][0]['on']['sounds']['bell'] == asset.asset_id and 'was_there' not in told(desk)['n1']

    def later(working):
        clip = next(clip for track in working.audio_tracks for clip in track.clips if clip.id == 'bell')
        clip.timeline_in_ms, clip.timeline_out_ms = 3200, 3700
    desk.by_hand(later)
    assert told(desk)['n1']['was_there'] == [dict(clip_id='bell', start_s=3.2, end_s=3.7)]


# ------------------------------------------------------------------ done is what changed
def answer(desk, name, **more):  # noqa: F811
    return desk('answer_notes', answers=[dict(dict(id=name, done=True, say='放慢了'), **more)])


def state(desk, name='n1'):  # noqa: F811
    return next(note for note in ar.notes(desk.project) if note['id'] == name)


def test_done_without_a_change_is_not_done(desk):  # noqa: F811
    old = move(desk)
    push(desk, arc.note_command(desk.project, 1200, '太快'))
    push(desk, arc.note_command(desk.project, 1300, '太吵'))
    told(desk)
    said = answer(desk, 'n1', edits=[old])                  # an edit from before the note is no answer to it
    assert said['nothing_changed'] == ['n1'] and state(desk)['state'] == 'left' and state(desk)['claimed']
    new = move(desk, 6.)
    told(desk)                                              # read again after the work: still compared with before it
    said = answer(desk, 'n1', edits=[new])
    assert 'nothing_changed' not in said and state(desk)['state'] == 'done' and not state(desk).get('claimed')
    desk.stack.undo()
    desk.stack.undo()                                       # the move is gone again, and so is what it was the proof of
    assert state(desk)['state'] == 'left' and answer(desk, 'n2')['nothing_changed'] == ['n2']


def test_a_note_after_the_end_stays_behind_the_piece_it_followed(desk):  # noqa: F811
    """2026-12-23: with something cut before it and a longer last piece it jumped to where the cut was."""
    push(desk, arc.note_command(desk.project, piece_end(desk) + 500, '结尾再留一点'))
    desk.razor(5000)
    desk.razor(6000)
    middle = piece(desk, 5500).id
    desk.by_hand(lambda working: close(working, middle, 1000))
    assert at(desk) == piece_end(desk) + 500
    desk.by_hand(lambda working: stretch(working.video_tracks[0].clips[-1], -1500))
    assert at(desk) == piece_end(desk) + 500
    desk.by_hand(lambda working: stretch(working.video_tracks[0].clips[-1], 1500 + 300))      # further than it went at first
    assert abs(at(desk) - piece_end(desk)) <= 500


def piece_end(desk):  # noqa: F811
    return max(clip.timeline_out_ms for clip in desk.main.clips)


def close(working, gone, length):
    clips = working.video_tracks[0].clips
    clips[:] = [clip for clip in clips if clip.id != gone]
    clips[-1].timeline_in_ms -= length
    clips[-1].timeline_out_ms -= length


def stretch(clip, by):
    clip.source_out_ms += by
    clip.timeline_out_ms += by


def fade(desk, much):  # noqa: F811
    desk.by_hand(lambda working: setattr(working.video_tracks[0].clips[0].transform, 'opacity', much))


def test_done_counts_what_the_list_does_not_have(desk):  # noqa: F811
    """A caption the AI put right has no number in the list. What the person changed meanwhile is no work of the AI's."""
    push(desk, arc.note_command(desk.project, 1200, '这句错了'))
    told(desk)
    fade(desk, .5)
    said = answer(desk, 'n1')
    assert said['nothing_changed'] == ['n1'] and state(desk)['state'] == 'left' and state(desk)['claimed']
    with desk.bridge.own_write(desk.bridge.revision):       # as each of the AI's tools writes
        fade(desk, .6)
    said = answer(desk, 'n1')
    assert 'nothing_changed' not in said and said['not_named'] == ['n1']
    assert state(desk)['state'] == 'done' and state(desk)['unnamed'] and not state(desk).get('claimed')


def test_an_edit_made_and_taken_back_changed_nothing(desk):  # noqa: F811
    push(desk, arc.note_command(desk.project, 1200, '太快'))
    told(desk)
    new = move(desk, 6.)
    assert desk('withdraw_edits', ids=[new])['withdrawn'] == [new]
    assert answer(desk, 'n1', edits=[new])['nothing_changed'] == ['n1'] and state(desk)['claimed']


def test_taking_its_own_edit_back_is_what_the_note_asked_for(desk):  # noqa: F811
    old = move(desk)
    push(desk, arc.note_command(desk.project, 1500, '去掉这个运镜'))
    push(desk, arc.note_command(desk.project, 3000, '这里也看看'))      # the edit is not seen here, but it was there to be read
    told(desk)
    assert desk('withdraw_edits', ids=[old])['withdrawn'] == [old]
    for name in ('n1', 'n2'):
        said = answer(desk, name, edits=[old])
        assert 'nothing_changed' not in said and 'not_named' not in said
        assert state(desk, name)['state'] == 'done' and not state(desk, name).get('unnamed')
    push(desk, arc.note_command(desk.project, 4000, '还是不对'))
    told(desk)
    assert answer(desk, 'n3', edits=[old])['nothing_changed'] == ['n3']     # it was gone before this one was written


# ------------------------------------------------------------------ twice
def test_the_same_answer_twice_is_one_step(desk):  # noqa: F811
    push(desk, arc.note_command(desk.project, 1200, '太快'))
    told(desk)
    new = move(desk)
    revision = desk.bridge.revision
    args = dict(project_id=desk.project.project_id, revision=revision, answers=[dict(id='n1', done=True, say='放慢了', edits=[new])])
    desk.bridge._production_call('answer_notes', args)
    before, count = ar.read(desk.project), desk.stack.count()
    assert desk.bridge._production_call('answer_notes', args)['already_written']
    assert not desk.bridge._production_call('answer_notes', dict(args, revision=desk.bridge.revision))['undoable']
    assert ar.read(desk.project) == before and desk.stack.count() == count


@pytest.mark.parametrize('tool, args', [
    ('run_edit_plan', dict(steps=[dict(tool='camera_move', args=dict(start_s=6, end_s=7, zoom=1.2)),
                                  dict(tool='add_effect', args=dict(effect='impact_shake', start_s=2, end_s=2.5))])),
    ('run_edit_plan', dict(steps=[dict(tool='cut_out', args=dict(start_s=6, end_s=7)), dict(tool='cut_out', args=dict(start_s=2, end_s=3))])),
    ('add_effect', dict(effect='impact_shake', start_s=2, end_s=2.5)), ('cut_out', dict(start_s=2, end_s=3)),
    ('camera_move', dict(start_s=6, end_s=7, zoom=1.2)), ('create_adjustment_layer', dict(start_s=5, end_s=7))])
def test_the_same_call_sent_again_changes_nothing(desk, tool, args):  # noqa: F811
    """A client that waited too long sends the same call with the same revision once more."""
    call = dict(copy.deepcopy(args), project_id=desk.project.project_id, revision=desk.bridge.revision)
    first = desk.bridge._production_call(tool, copy.deepcopy(call))
    before, count = everything(desk.project), desk.stack.count()
    assert desk.bridge._production_call(tool, copy.deepcopy(call)) == dict(first, already_written=True)
    assert desk.stack.count() == count and everything(desk.project) == before
    desk.stack.undo()                                       # taken back by the user: now it is not written any more
    try:
        again = desk.bridge._production_call(tool, copy.deepcopy(call))
    except BridgeError as refused:
        assert refused.code in ('stale_revision', 'changed_by_user')
    else:
        assert 'already_written' not in again


# ------------------------------------------------------------------ half-way, and back
def test_a_plan_that_fails_half_way_leaves_everything(desk, tmp_path):  # noqa: F811
    edit = move(desk)
    push(desk, arc.lock_command(desk.project, edit))
    push(desk, arc.note_command(desk.project, 6000, '太快', RING))
    push(desk, arc.hand_command(desk.project))
    told(desk)
    before, count, revision = everything(desk.project), desk.stack.count(), desk.bridge.revision
    for steps in ([dict(tool='camera_move', args=dict(start_s=6, end_s=7, zoom=1.2)), dict(tool='trim_clip', args=dict(clip_id='none', end_s=3))],
                  [dict(tool='cut_out', args=dict(start_s=8, end_s=9)), dict(tool='cut_out', args=dict(start_s=99, end_s=100))]):
        with pytest.raises(BridgeError) as caught:
            desk('run_edit_plan', steps=steps)
        assert caught.value.code == 'plan_failed' and '整个计划都没有应用' in str(caught.value)
        assert everything(desk.project) == before and (desk.stack.count(), desk.bridge.revision) == (count, revision)
    assert ar.notes(desk.project)[0]['state'] == 'handed' and ar.locked(desk.project) == {edit}
    plan = desk('run_edit_plan', steps=[dict(tool='cut_out', args=dict(start_s=3, end_s=4)), dict(tool='camera_move', args=dict(start_s=5, end_s=6, zoom=1.2)),
                                        dict(tool='add_effect', args=dict(effect='impact_shake', start_s=7, end_s=7.4))])
    assert at(desk, 'n2') == 5000 and desk.stack.count() == count + 1         # the lock was number one
    answer(desk, 'n2', edits=[plan['steps'][1]['edit_id']])
    again = load_project(save_project(desk.project, tmp_path/'again.2byteproj'))
    assert ar.notes(again) == ar.notes(desk.project) and ar.stretches(again) == ar.stretches(desk.project) and ar.locked(again) == {edit}
    desk.stack.undo()                                       # the answer
    assert ar.notes(desk.project)[0]['state'] == 'handed'
    desk.stack.undo()                                       # all steps of the plan
    assert everything(desk.project) == before


def test_a_caption_that_went_and_another_in_its_place(desk):  # noqa: F811
    push(desk, arc.note_command(desk.project, 4500, '这句错了'))
    assert 'was_there' not in told(desk)['n1']
    line = next(cue for cue in desk.project.cues if cue.start_ms == 4000)
    name, line.id = line.id, 'another'
    assert told(desk)['n1']['was_there'] == [dict(cue_id=name, gone=True)]
