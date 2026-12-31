"""One edit of the AI's taken back alone: beside other moves on the same clip, and after the clip was cut (2026-12-22)."""
import copy

import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.timeline import edit_ledger as el
from twobyteasr.timeline.clip_gain import clip_gains_command
from twobyteasr.timeline.edit_ledger_commands import Writing, withdraw_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_media_pool import detach_clip_audio, set_clip_effect_keys
from twobyteasr.timeline.video_keyframes import FX, MOTION

from .test_mcp_effects import desk, movie  # noqa: F401  (fixtures)


def move(desk, at, **more):  # noqa: F811
    args = dict(dict(start_s=at, end_s=at + .4, zoom=1.3, hold_s=.4, back_s=.4), **more)
    return desk('camera_move', **{key: value for key, value in args.items() if value is not None})['edit_id']


def zoom(desk, *times):  # noqa: F811
    return [round(desk.pose(ms)['scale_x'], 2) for ms in times]


def take(desk, *ids, **how):  # noqa: F811
    command, result = withdraw_command(desk.project, list(ids), **how)
    if command is not None:
        desk.stack.push(command)
    return result


def hand(desk):  # noqa: F811
    return {row['id']: row['hand'] for row in el.rows(desk.project) if row['state'] == 'on'}


def change_keys(desk, clip, change):  # noqa: F811
    lanes = copy.deepcopy(clip.effects[MOTION])
    for lane in ('scale_x', 'scale_y'):
        lanes[lane] = change(lanes[lane])
    desk.by_hand(lambda working: set_clip_effect_keys(working, desk.main.id, clip.id, {MOTION: lanes}))


def test_any_of_several_moves_on_one_clip_can_go(desk):  # noqa: F811
    first, second, third = (move(desk, at) for at in (1, 4, 8))
    before = desk.project.to_dict()
    assert take(desk, first) == {'taken': [first], 'kept': []}
    assert zoom(desk, 1500, 4500, 8500) == [1., 1.3, 1.3] and hand(desk) == {second: '', third: ''}
    desk.stack.undo()
    assert desk.project.to_dict()['video_tracks'] == before['video_tracks']
    assert set(take(desk, second, third)['taken']) == {second, third}
    assert zoom(desk, 1500, 4500, 8500) == [1.3, 1., 1.]
    assert take(desk, first)['taken'] == [first] and MOTION not in desk.main.clips[0].effects


def test_a_change_by_hand_belongs_to_the_move_it_was_made_on(desk):  # noqa: F811
    first, second, third = (move(desk, at) for at in (1, 4, 8))
    change_keys(desk, desk.main.clips[0], lambda keys: [[ms, 1.6 if 8000 < ms < 9000 else value, ease] for ms, value, ease in keys])
    assert hand(desk) == {first: '', second: '', third: '运镜'}
    assert take(desk, first)['taken'] == [first] and zoom(desk, 1500, 4500, 8500) == [1., 1.3, 1.6]
    assert take(desk, third) == {'taken': [], 'kept': [(third, '你后来改过运镜')]}
    assert take(desk, third, by='ai')['kept'] == [(third, '用户后来改过运镜')]
    assert take(desk, third, force=True)['taken'] == [third]
    assert zoom(desk, 1500, 4500, 8500) == [1., 1.3, 1.] and hand(desk) == {second: ''}


def test_a_key_the_person_added_elsewhere_stays(desk):  # noqa: F811
    only = move(desk, 1)
    change_keys(desk, desk.main.clips[0], lambda keys: [*keys, [6000, 1., 'linear'], [6500, 1.5, 'linear']])
    assert hand(desk) == {only: ''} and take(desk, only)['taken'] == [only]
    assert zoom(desk, 1500, 6500) == [1., 1.5]


def test_a_move_another_one_stands_on_waits_for_it(desk):  # noqa: F811
    stays = move(desk, 1, back_s=None)
    further = move(desk, 4, zoom=1.8, back_s=None)
    assert take(desk, stays)['kept'] == [(stays, 'AI 后来又改过这里，请先撤掉后面那一处')]
    assert take(desk, stays, force=True)['kept'] and zoom(desk, 2000, 6000) == [1.3, 1.8]
    assert take(desk, further)['taken'] == [further] and zoom(desk, 2000, 6000) == [1.3, 1.3]
    assert take(desk, stays)['taken'] == [stays] and zoom(desk, 2000, 6000) == [1., 1.]


def test_a_move_that_begins_where_another_stopped_waits_too(desk):  # noqa: F811
    first = move(desk, 1, back_s=None)      # 1.3 from 1.4 on, held to 1.8
    second = move(desk, 1.8, zoom=1.6)
    assert take(desk, first)['kept'] == [(first, 'AI 后来又改过这里，请先撤掉后面那一处')]
    assert set(take(desk, first, second)['taken']) == {first, second} and MOTION not in desk.main.clips[0].effects


def test_moves_that_meet_do_not_hold_each_other(desk):  # noqa: F811
    first = move(desk, 1)               # ends at 2.2
    second = move(desk, 2.2)
    assert take(desk, first)['taken'] == [first] and zoom(desk, 1500, 2800) == [1., 1.3]
    assert hand(desk) == {second: ''} and take(desk, second)['taken'] == [second] and MOTION not in desk.main.clips[0].effects


@pytest.mark.parametrize('how', ['razor', 'ripple'])
def test_a_move_goes_from_every_piece_and_can_be_made_again(desk, how):  # noqa: F811
    done = move(desk, 8, hold_s=1)
    at = 8600
    if how == 'razor':
        desk.razor(3000)
        desk.razor(8600)                # inside the move
    else:
        desk.cut((1, 2))
        at -= 1000
    assert zoom(desk, at) == [1.3] and hand(desk) == {done: ''}
    assert take(desk, done, by='ai')['taken'] == [done] and zoom(desk, at) == [1.]
    assert all(MOTION not in clip.effects for clip in desk.main.clips)
    again = desk('camera_move', start_s=(at - 500) / 1000, end_s=(at - 100) / 1000, zoom=1.2)
    assert again['edit_id'] and zoom(desk, at) == [1.2]


def test_a_change_on_the_piece_that_shows_it_is_seen(desk):  # noqa: F811
    done = move(desk, 8, hold_s=1)
    desk.razor(3000)
    right = desk.main.clips[1]
    desk.by_hand(lambda working: set_clip_effect_keys(working, desk.main.id, right.id, {MOTION: None}))
    assert hand(desk) == {done: '运镜'} and take(desk, done)['kept'] == [(done, '你后来改过运镜')]
    with pytest.raises(BridgeError, match='用户改过或删掉了'):
        move(desk, 8)


def test_an_effect_goes_from_every_piece(desk):  # noqa: F811
    done = desk('add_effect', effect='gaussian_blur', start_s=8, end_s=9, clip_id=desk.main.clips[0].id)['edit_id']
    desk.razor(3000)
    assert take(desk, done)['taken'] == [done] and all(not clip.effects.get(FX) for clip in desk.main.clips)


def test_a_piece_the_person_deleted_does_not_hold_the_rest(desk):  # noqa: F811
    done = move(desk, 4, hold_s=2)
    desk.razor(5000)
    desk.by_hand(lambda working: desk_track(working, desk.main.id).clips.pop(0))
    assert zoom(desk, 5500) == [1.3] and take(desk, done)['taken'] == [done] and zoom(desk, 5500) == [1.]


def desk_track(working, track_id):
    return next(track for track in working.video_tracks if track.id == track_id)


def test_the_ai_takes_nothing_back_on_a_locked_track(desk):  # noqa: F811
    zoomed = move(desk, 1)
    effect = desk('add_effect', effect='gaussian_blur', start_s=4, end_s=5)['edit_id']
    for track in desk.project.video_tracks:
        desk.by_hand(lambda working, key=track.id: setattr(desk_track(working, key), 'locked', True))
    result = desk('withdraw_edits', ids=[zoomed, effect], asked=True)
    assert result['withdrawn'] == [] and {row['why'] for row in result['kept']} == {'轨道已锁定，请先在 Studio 里解锁'}
    assert set(take(desk, zoomed, effect)['taken']) == {zoomed, effect}             # the person themself may


def test_many_moves_on_one_clip_are_kept_small(desk):  # noqa: F811
    """Every change once held the whole lane twice: five megabytes, and seconds for every edit after that."""
    for at in range(1, 11):
        move(desk, at, end_s=at + .2, hold_s=.4, back_s=.2)
    parts = [part for change in el.read(desk.project)['changes'] for part in change['parts']]
    assert len(parts) == 20 and all(len(part['after']) == 4 and not part['kept'] for part in parts)


def lower(desk, start_ms, end_ms):  # noqa: F811
    """What ``lower_loud_lines`` does to one shout: the recording cut beside it and that piece's volume set."""
    desk.stack.beginMacro('压低')
    writing = Writing(desk.project, desk.stack.push)
    for at in (start_ms, end_ms):
        clip = next(clip for clip in desk.main.clips if clip.timeline_in_ms <= at < clip.timeline_out_ms)
        if clip.timeline_in_ms != at:
            desk.stack.push(clip_edit_command(desk.project, desk.main.id, 'split', clip_id=clip.id, time_ms=at))
    piece = next(clip for clip in desk.main.clips if clip.timeline_in_ms == start_ms)
    desk.stack.push(clip_gains_command(desk.project, {next(
        (track.id, sound.id) for track in desk.project.audio_tracks for sound in track.clips
        if sound.linked_video_clip_id == piece.id): -9.}))
    done = writing.note('压低一句喊叫', about='sound:lower')['id']
    writing.close()
    desk.stack.endMacro()
    return piece, done


def test_a_shout_lowered_inside_a_move_and_each_taken_back(desk):  # noqa: F811
    done = move(desk, 4, hold_s=3)
    _piece, lowered = lower(desk, 5000, 6500)
    assert hand(desk) == {done: '', lowered: ''}
    assert take(desk, done, by='ai')['taken'] == [done] and zoom(desk, 4600, 5500, 7000) == [1., 1., 1.]
    assert hand(desk) == {lowered: ''}
    again = move(desk, 4, hold_s=3)                     # its own leftovers never count as the person's
    assert zoom(desk, 4600, 5500, 7000) == [1.3, 1.3, 1.3] and hand(desk) == {lowered: '', again: ''}
    assert take(desk, lowered)['taken'] == [lowered]
    assert {sound.gain_db for track in desk.project.audio_tracks for sound in track.clips} == {0.}
    assert take(desk, again)['taken'] == [again] and all(MOTION not in clip.effects for clip in desk.main.clips)


def test_the_volume_comes_back_after_the_sound_was_separated(desk):  # noqa: F811
    clip, done = lower(desk, 4000, 5500)
    desk.by_hand(lambda working: detach_clip_audio(working, desk.main.id, clip.id))
    gains = lambda: {item.gain_db for track in desk.project.audio_tracks for item in track.clips}  # noqa: E731
    assert gains() == {0., -9.} and hand(desk) == {done: ''}
    assert take(desk, done)['taken'] == [done] and gains() == {0.}
    desk.stack.undo()

    def later(working):
        item = next(item for track in working.audio_tracks for item in track.clips if item.gain_db == -9.)
        item.timeline_in_ms, item.timeline_out_ms = item.timeline_in_ms + 500, item.timeline_out_ms + 500
    desk.by_hand(later)
    assert '直接调那段声音' in take(desk, done, force=True)['kept'][0][1] and gains() == {0., -9.}
