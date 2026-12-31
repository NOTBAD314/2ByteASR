"""Where the AI put a clip, how long it made it and what it took away: listed right and taken back alone, or not at all
(2026-12-23). The timeline's own commands inside a ``Writing``, as the cutting tools use them."""
import json
from pathlib import Path

import pytest

from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import load_project
from twobyteasr.timeline import cut_compile as cc, edit_ledger as el
from twobyteasr.timeline.edit_ledger_commands import Writing, withdraw_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, reassign_clips_command, ripple_ranges_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition
from twobyteasr.timeline.studio_media_commands import media_graph_command

from .layer_parity import pattern
from .test_ai_cut import app, media  # noqa: F401  (fixtures)
from .test_mcp_effects import desk, movie, second  # noqa: F401  (desk and movie are fixtures)

TOUCHED = '之后又动过，请手动改'
OLD = Path(__file__).with_name('fixtures')/'ai_edits_step1.json'


# ---------------------------------------------------------------- what the tools and the person do

def ai(desk, what, *makes, fixed=False, **row):  # noqa: F811
    """One action of the AI's, noted as a tool does it: the id of its row."""
    desk.stack.beginMacro(what)
    writing = Writing(desk.project, desk.stack.push)
    for make in makes:
        desk.stack.push(make())
    change = writing.note(what, fixed=fixed, **row)
    writing.close()
    desk.stack.endMacro()
    return change['id']


def lane_of(desk, clip_id):  # noqa: F811
    return next(track for track in desk.project.video_tracks for clip in track.clips if clip.id == clip_id)


def put(desk, start, length=2000, track='图片'):  # noqa: F811
    """The command that puts a picture on a track of this name."""
    def drop(working):
        lane = next((item for item in working.video_tracks if item.name == track), None) or create_video_track(working, track)
        add_video_clip(working, lane.id, working.media_pool[-1].asset_id, timeline_in_ms=start, source_in_ms=0,
                       source_out_ms=length, audio_enabled=False)
    return lambda: media_graph_command(desk.project, '放一张图', drop)


def newest(desk, before):  # noqa: F811
    return next(clip.id for track in desk.project.video_tracks for clip in track.clips if clip.id not in before)


def ids(desk):  # noqa: F811
    return {clip.id for track in desk.project.video_tracks for clip in track.clips}


def card(desk, start, length=2000, track='图片', person=False):  # noqa: F811
    """A picture on the timeline, the AI's or a person's: ``(clip id, row id)``."""
    if len(desk.project.media_pool) == 1:
        from PIL import Image
        Image.fromarray(pattern(0, (160, 90))).save(desk.folder/'card.png')
        add_media_asset(desk.project, desk.folder/'card.png', duration_ms=5000,
                        video_metadata=dict(has_video=True, width=160, height=90))
    before, make, row = ids(desk), put(desk, start, length, track), ''
    if person:
        desk.stack.push(make())
    else:
        row = ai(desk, '放一张图', make)
    return newest(desk, before), row


def trimmed(desk, clip_id, start, end):  # noqa: F811
    return lambda: clip_edit_command(desk.project, lane_of(desk, clip_id).id, 'trim', clip_id=clip_id, start=start, end=end)


def moved(desk, clip_id, start):  # noqa: F811
    return lambda: clip_edit_command(desk.project, lane_of(desk, clip_id).id, 'move', clip_id=clip_id, start=start)


def split(desk, clip_id, at):  # noqa: F811
    return lambda: clip_edit_command(desk.project, lane_of(desk, clip_id).id, 'split', clip_id=clip_id, time_ms=at)


def deleted(desk, clip_id):  # noqa: F811
    return lambda: delete_selection_command(desk.project, ClipSelection(video_ids={clip_id}))


def onto(desk, clip_id, track, start):  # noqa: F811
    return lambda: reassign_clips_command(desk.project, lane_of(desk, clip_id).id, track.id, [clip_id], start=start)


def cut(desk, start, end):  # noqa: F811
    return lambda: ripple_ranges_command(desk.project, [(start, end)])


def where(desk, clip_id):  # noqa: F811
    clip = desk.clip(clip_id)
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms


def take(desk, *rows, **how):  # noqa: F811
    command, result = withdraw_command(desk.project, list(rows), **how)
    if command is not None:
        desk.stack.push(command)
    return result


def refused(desk, row, said):  # noqa: F811
    """Not taken back by anybody however they ask, and nothing changed."""
    before = el.capture(desk.project).rows
    for how in ({}, {'force': True}, {'by': 'ai'}, {'by': 'ai', 'force': True}):
        assert withdraw_command(desk.project, [row], **how) == (None, {'taken': [], 'kept': [(row, said)]})
    assert el.capture(desk.project).rows == before


def seen(desk):  # noqa: F811
    """``{row id: what a person did to it}`` of the rows that stand; ``你删掉了`` when all of it is gone."""
    return {row['id']: '没了' if row['gone'] else row['hand'] for row in desk.rows() if row['state'] == 'on'}


def state(desk, row_id):  # noqa: F811
    return next(row['state'] for row in desk.rows() if row['id'] == row_id)


# ---------------------------------------------------------------- moved

def test_a_move_taken_back_to_where_the_person_had_it_leaves_a_list_to_read(desk):  # noqa: F811
    clip, made = card(desk, 8000)
    desk.stack.push(moved(desk, clip, 9500)())                          # the person's
    row = ai(desk, '移到 3 秒', moved(desk, clip, 3000))
    assert take(desk, row)['taken'] == [row] and where(desk, clip) == (9500, 11_500, 0, 2000)
    assert seen(desk) == {made: '时间'}
    shorter = ai(desk, '剪短', trimmed(desk, clip, 9500, 10_500))       # and it goes on from there
    assert seen(desk) == {made: '时间', shorter: ''}
    assert take(desk, shorter)['taken'] == [shorter] and where(desk, clip) == (9500, 11_500, 0, 2000)


def test_a_table_that_lost_a_place_is_still_read(desk):  # noqa: F811
    """Step 1 took the values out of the table for good when it took such a move back."""
    clip, made = card(desk, 8000)
    item = next(iter(desk.project.studio_state[el.KEY]['objects'].values()))
    del item['wrote']['start'], item['wrote']['end']
    assert seen(desk) == {made: '时间'}


def test_what_only_moved_with_the_film_is_the_ais_again(desk):  # noqa: F811
    clip, made = card(desk, 8000)
    desk.cut((1, 2))
    row = ai(desk, '移到 3 秒', moved(desk, clip, 3000))
    assert take(desk, row)['taken'] == [row] and where(desk, clip) == (7000, 9000, 0, 2000)
    assert seen(desk) == {made: ''}


@pytest.mark.parametrize('spans, there', [([(1, 2)], 7000), ([(11, 11.5)], 8000), ([(1, 2), (.5, 1)], 6500)])
def test_a_move_goes_back_to_the_same_picture_of_the_film(desk, spans, there):  # noqa: F811
    clip, made = card(desk, 8000)
    row = ai(desk, '移到 4 秒', moved(desk, clip, 4000))
    for span in spans:
        desk.cut(span)
    assert seen(desk) == {made: '', row: ''}
    assert take(desk, row)['taken'] == [row] and where(desk, clip) == (there, there + 2000, 0, 2000)
    assert seen(desk) == {made: ''}


@pytest.mark.parametrize('start, to, span', [(2000, 9000, (5, 6)), (9000, 2000, (5, 6)), (2000, 9000, (1.5, 2.5))])
def test_a_move_over_a_later_cut_does_not_go_back_alone(desk, start, to, span):  # noqa: F811
    clip, made = card(desk, start)
    row = ai(desk, '移走', moved(desk, clip, to))
    desk.cut(span)
    assert seen(desk) == {made: '', row: ''}                            # nobody touched it
    refused(desk, row, '前面后来删过一段，和原来的位置对不上了，请手动改')


@pytest.mark.parametrize('hand', ['moved', 'same edge', 'other edge', 'razor', 'track'])
def test_a_trim_the_person_moved_or_cut_since_stays(desk, hand):  # noqa: F811
    clip, made = card(desk, 4000)
    row = ai(desk, '剪短到 5 秒', trimmed(desk, clip, 4000, 5000))
    other = card(desk, 9000, track='别的', person=True)[0]
    desk.stack.push({'moved': moved(desk, clip, 6000), 'same edge': trimmed(desk, clip, 4000, 4500),
                     'other edge': trimmed(desk, clip, 4500, 5000), 'razor': split(desk, clip, 4500),
                     'track': onto(desk, clip, lane_of(desk, other), 4000)}[hand]())
    assert all(seen(desk).values())
    refused(desk, row, TOUCHED)
    result = desk('withdraw_edits', ids=[row], asked=True)
    assert result['withdrawn'] == [] and result['kept'] == [{'id': row, 'why': TOUCHED}]


def test_a_look_the_person_gave_it_does_not_hold_a_trim(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    row = ai(desk, '剪短到 5 秒', trimmed(desk, clip, 4000, 5000))
    desk.by_hand(lambda working: setattr(next(c for t in working.video_tracks for c in t.clips if c.id == clip).transform,
                                         'rotation', 9.))
    assert seen(desk) == {made: '旋转', row: ''}
    assert take(desk, row)['taken'] == [row] and where(desk, clip) == (4000, 6000, 0, 2000)
    assert desk.clip(clip).transform.rotation == 9. and seen(desk) == {made: '旋转'}


def test_the_last_of_several_goes_first(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    first = ai(desk, '剪短', trimmed(desk, clip, 4000, 5000))
    second = ai(desk, '移走', moved(desk, clip, 7000))
    assert seen(desk) == {made: '', first: '', second: ''}
    refused(desk, first, 'AI 后来又改过这里，请先撤掉后面那一处')
    assert set(take(desk, first, second)['taken']) == {first, second} and where(desk, clip) == (4000, 6000, 0, 2000)


def test_a_trim_does_not_grow_over_what_was_put_there(desk):  # noqa: F811
    clip, _made = card(desk, 4000)
    row = ai(desk, '剪短到 5 秒', trimmed(desk, clip, 4000, 5000))
    card(desk, 5200, 500, person=True)
    refused(desk, row, '那里已经放了别的东西，请手动改')


def test_the_transitions_of_a_clip_follow_it_back(desk):  # noqa: F811
    clip, _made = card(desk, 4000)
    lane = lane_of(desk, clip).id
    desk.by_hand(lambda working: set_transition(working, 'video', lane, left_clip_id=clip, edge='out', duration_ms=400))
    row = ai(desk, '移走', moved(desk, clip, 7000))
    assert take(desk, row)['taken'] == [row]
    record, = desk.project.studio_state[TRANSITIONS]
    assert (record['start_ms'], record['end_ms'], record['duration_ms']) == (5600, 6000, 400)


# ---------------------------------------------------------------- on another track

def loud(desk, media):  # noqa: F811
    """A clip with sound of its own on a track above, and a second one that keeps the track there: their ids."""
    path = media/'pv.mp4'
    add_media_asset(desk.project, path, duration_ms=20_000, video_metadata=dict(has_video=True, width=320, height=180, fps=30),
                    audio_metadata=dict(has_audio=True, sample_rate=48_000, channels=1))
    made = []

    def drop(working):
        lane = create_video_track(working, '回放')
        for start in (1000, 6000):
            made.append(add_video_clip(working, lane.id, working.media_pool[-1].asset_id, timeline_in_ms=start,
                                       source_in_ms=start, source_out_ms=start + 1500).id)
        create_video_track(working, '另一条')
    desk.by_hand(drop)
    return made


def sound(project, clip_id):
    track, clip = el.sounds_of(project)[clip_id][0]
    group = next(group for group in project.av_track_groups if group.audio_track_id == track.id)
    return group.video_track_id, clip.id, clip.gain_db, clip.enabled, clip.timeline_in_ms


def test_a_clip_goes_back_to_its_track_with_its_sound(app, desk, media):  # noqa: F811
    clip, _stays = loud(desk, media)

    def quieter(working):
        found = el.sounds_of(working)[clip][0][1]
        found.gain_db, found.enabled = -7., False
    desk.by_hand(quieter)
    home, before = lane_of(desk, clip), sound(desk.project, clip)
    other = next(track for track in desk.project.video_tracks if track.name == '另一条')
    row = ai(desk, '换到另一条轨道', onto(desk, clip, other, 2000))
    assert lane_of(desk, clip).name == '另一条' and sound(desk.project, clip)[2:] == (-7., False, 2000)
    assert take(desk, row)['taken'] == [row]
    assert lane_of(desk, clip).id == home.id and sound(desk.project, clip) == before and seen(desk) == {}


def test_a_track_that_is_gone_or_locked_takes_nothing_back(app, desk, media):  # noqa: F811
    clip, stays = loud(desk, media)
    home = lane_of(desk, clip).id
    other = next(track for track in desk.project.video_tracks if track.name == '另一条')
    row = ai(desk, '换到另一条轨道', onto(desk, clip, other, 2000))
    desk.by_hand(lambda working: setattr(next(t for t in working.video_tracks if t.id == home), 'locked', True))
    refused(desk, row, '它原来的轨道锁着，请先解锁')
    desk.stack.undo()
    desk.stack.push(deleted(desk, stays)())
    assert all(track.id != home for track in desk.project.video_tracks)
    refused(desk, row, '它原来的轨道已经没有了，请手动改')


# ---------------------------------------------------------------- taken away

def test_a_deleted_clip_comes_back_where_its_moment_is(desk):  # noqa: F811
    clip, made = card(desk, 8000)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((1, 2))
    assert seen(desk) == {made: '', row: ''}                            # the AI took it off, not the person
    refused(desk, made, 'AI 后来又改过这里，请先撤掉后面那一处')
    assert take(desk, row, by='ai')['taken'] == [row] and where(desk, clip) == (7000, 9000, 0, 2000)
    assert seen(desk) == {made: ''} and lane_of(desk, clip).name == '图片'


def test_a_deleted_clip_gets_a_track_of_the_same_name_when_its_place_is_taken(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    move = ai(desk, '移到 8 秒', moved(desk, clip, 8000))
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((1, 2))
    other, _row = card(desk, 8500, person=True)
    assert take(desk, row, by='ai')['taken'] == [row] and where(desk, clip)[:2] == (7000, 9000)
    assert lane_of(desk, clip).name == lane_of(desk, other).name == '图片' and lane_of(desk, clip).id != lane_of(desk, other).id
    assert seen(desk) == {made: '', move: ''}                           # the person did not change its track
    assert take(desk, move)['taken'] == [move] and where(desk, clip)[:2] == (3000, 5000)


def heights(desk):  # noqa: F811
    tracks = desk.project.video_tracks
    assert [track.z_index for track in tracks] == list(range(len(tracks)))
    return [track.name for track in tracks]


def test_a_deleted_clip_comes_back_at_the_height_it_had(desk):  # noqa: F811
    back, _row = card(desk, 2000, track='背景', person=True)
    title, _row = card(desk, 2000, track='标题', person=True)
    before = heights(desk)
    row = ai(desk, '删掉', deleted(desk, back))
    assert before == [desk.main.name, '背景', '标题'] and heights(desk) == [desk.main.name, '标题']
    assert take(desk, row)['taken'] == [row] and heights(desk) == before
    row = ai(desk, '删掉', deleted(desk, title))

    def lower(working):                                 # a track that came in under both since
        track = create_video_track(working, '底图')
        working.video_tracks.remove(track)
        working.video_tracks.insert(1, track)
        for at, lane in enumerate(working.video_tracks):
            lane.z_index = at
        add_video_clip(working, track.id, working.media_pool[-1].asset_id, timeline_in_ms=0, source_in_ms=0, source_out_ms=9000)
    desk.by_hand(lower)
    assert take(desk, row)['taken'] == [row] and heights(desk) == [desk.main.name, '底图', '背景', '标题']
    row = ai(desk, '删掉', deleted(desk, back))
    table = el.read(desk.project)                       # an older build did not write down what lay under it
    for part in table['changes'][-1]['parts']:
        part.pop('under')
    desk.project.studio_state[el.KEY] = table
    assert take(desk, row)['taken'] == [row] and heights(desk) == [desk.main.name, '底图', '背景', '标题']


def test_two_tracks_that_went_come_back_as_two(desk):  # noqa: F811
    """The first must not get the number the second had, or the second clip lands on it."""
    back, _row = card(desk, 2000, track='背景', person=True)
    title, _row = card(desk, 7000, track='标题', person=True)
    card(desk, 2000, track='角标', person=True)
    before = heights(desk)
    rows = [ai(desk, '删掉标题', deleted(desk, title)), ai(desk, '删掉背景', deleted(desk, back))]
    for row in reversed(rows):
        assert take(desk, row)['taken'] == [row]
    assert heights(desk) == before


def test_a_deleted_clip_whose_moment_was_cut_away_stays_away(desk):  # noqa: F811
    clip, _made = card(desk, 8000)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((7, 9))
    refused(desk, row, '它原来在的那一段后来删掉了，请手动放回')


def test_over_a_second_file_a_place_moves_with_it(desk):  # noqa: F811
    second(desk)
    clip, made = card(desk, 14_000, 1000)
    other, laid = card(desk, 18_000, 1000)
    move = ai(desk, '移到 20 秒', moved(desk, other, 20_000))
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((2, 3))
    assert seen(desk) == {made: '', laid: '', move: '', row: ''}
    assert {line['id']: line['start_ms'] for line in el.rows(desk.project)}[row] == 13_000
    assert take(desk, move)['taken'] == [move] and where(desk, other)[:2] == (17_000, 18_000)
    assert take(desk, row)['taken'] == [row] and where(desk, clip)[:2] == (13_000, 14_000)
    assert '撤掉过' in el.refusal(desk.project, el.read(desk.project), '', 13_000)       # and that is where it stays unwanted
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((12.5, 13.5))
    refused(desk, row, '它原来在的那一段后来删掉了，请手动放回')


def opened_cold(desk):  # noqa: F811
    """Its best moment first: 6-8 s of the recording, then all of it from 2 s on."""
    def lay(working):
        track = working.video_tracks[0]
        track.clips[0].timeline_in_ms, track.clips[0].timeline_out_ms = 2000, 14_000
        add_video_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=0, source_in_ms=6000, source_out_ms=8000)
        track.clips.sort(key=lambda clip: clip.timeline_in_ms)
    desk.by_hand(lay)


def test_a_moment_the_film_shows_twice_is_where_it_was_worked_on(desk):  # noqa: F811
    opened_cold(desk)
    clip, made = card(desk, 8500, 1000)
    move = ai(desk, '移到 11 秒', moved(desk, clip, 11_000))
    assert take(desk, move, by='ai')['taken'] == [move] and where(desk, clip)[:2] == (8500, 9500)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    assert {line['id']: line['start_ms'] for line in el.rows(desk.project)}[row] == 8500
    assert take(desk, row, by='ai')['taken'] == [row] and where(desk, clip)[:2] == (8500, 9500)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((.2, .7))
    assert take(desk, row)['taken'] == [row] and where(desk, clip)[:2] == (8000, 9000) and seen(desk)[made] == ''
    table = el.read(desk.project)
    assert '撤掉过' in el.refusal(desk.project, table, '', 8000) and el.refusal(desk.project, table, '', 300) == ''
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((7, 9))                                    # the other showing is still there, and it is another place
    refused(desk, row, '它原来在的那一段后来删掉了，请手动放回')


def test_a_place_behind_the_film_moves_with_its_end(desk):  # noqa: F811
    clip, made = card(desk, 12_500, 1000)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.cut((2, 3))
    assert take(desk, row)['taken'] == [row] and where(desk, clip)[:2] == (11_500, 12_500) and seen(desk)[made] == ''


def test_a_place_is_found_again_when_its_piece_is(desk):  # noqa: F811
    """The person took the piece out and dragged the file in again, or pulled the piece beside it over that place."""
    desk.razor(5000)
    left, right = (clip.id for clip in desk.main.clips)
    clip, _made = card(desk, 8000, 1000)
    row = ai(desk, '拿掉这张图', deleted(desk, clip))
    desk.stack.push(deleted(desk, right)())
    refused(desk, row, '它原来在的那一段后来删掉了，请手动放回')
    desk.stack.push(trimmed(desk, left, 0, 12_000)())
    assert take(desk, row)['taken'] == [row] and where(desk, clip)[:2] == (8000, 9000)


# ---------------------------------------------------------------- cut in two

def halves(desk, at=9000):  # noqa: F811
    """A picture of the AI's, razored by the AI: ``(left id, right id, row that made it)``."""
    clip, made = card(desk, 8000)
    ai(desk, '切开', split(desk, clip, at), fixed=True, span=(at, at))
    return clip, el.family(desk.project, clip)[1][1].id, made


@pytest.mark.parametrize('half', ['left', 'right'])
def test_what_is_left_of_a_clip_the_ai_halved_is_still_the_ais(desk, half):  # noqa: F811
    left, right, made = halves(desk)
    away, stays = (left, right) if half == 'left' else (right, left)
    row = ai(desk, '拿掉半张', deleted(desk, away))
    assert seen(desk) == {made: '', row: ''}
    assert set(cc.ai_clips(desk.project, el.read(desk.project))) == {stays}
    ai(desk, '删一段', cut(desk, 1000, 2000), fixed=True, span=(1000, 1000))
    assert seen(desk) == {made: '', row: ''} and set(cc.ai_clips(desk.project, el.read(desk.project))) == {stays}
    assert take(desk, row, by='ai')['taken'] == [row] and seen(desk) == {made: ''}
    assert [clip.timeline_in_ms for _track, clip in el.family(desk.project, left)] == [7000, 8000]
    desk.stack.undo()
    at = desk.clip(stays).timeline_in_ms + 500
    desk.stack.push(split(desk, stays, at)())                           # the person's razor is told apart
    assert seen(desk)[made] == '切开'
    desk.stack.undo()
    assert take(desk, made)['taken'] == [made] and stays not in ids(desk)


def test_a_half_the_person_deleted_is_theirs(desk):  # noqa: F811
    left, right, made = halves(desk)
    desk.stack.push(deleted(desk, left)())
    assert seen(desk)[made]


def test_both_halves_taken_off_by_the_ai_were_not_deleted_by_the_person(desk):  # noqa: F811
    left, right, made = halves(desk)
    first, second = ai(desk, '拿掉左半', deleted(desk, left)), ai(desk, '拿掉右半', deleted(desk, right))
    assert seen(desk) == {made: '', first: '', second: ''} and el.read(desk.project)['objects'] == {}
    assert [row['id'] for row in desk.rows() if row['off']] == [made]
    assert take(desk, first, by='ai')['taken'] == [first] and seen(desk) == {made: '', second: ''}
    assert not any(row['off'] for row in desk.rows())
    desk.stack.undo()
    assert take(desk, second, by='ai')['taken'] == [second] and seen(desk) == {made: '', first: ''}
    desk.stack.undo()
    assert set(take(desk, first, second, by='ai')['taken']) == {first, second} and seen(desk) == {made: ''}


@pytest.mark.parametrize('person', [False, True])
def test_a_trim_the_ai_cut_since_goes_back_with_undo_only(desk, person):  # noqa: F811
    clip, made = card(desk, 4000, person=person)
    row = ai(desk, '剪短到 5.5 秒', trimmed(desk, clip, 4000, 5500))
    look = ai(desk, '压暗', lambda: media_graph_command(desk.project, '压暗', lambda working: setattr(next(
        c for t in working.video_tracks for c in t.clips if c.id == clip).transform, 'opacity', .5)))
    ai(desk, '切开', split(desk, clip, 4700), fixed=True, span=(4700, 4700))
    assert state(desk, row) == 'fixed' and not any(seen(desk).values())
    refused(desk, row, '切开、删段和换顺序只能用 Ctrl+Z 退回')
    assert take(desk, look)['taken'] == [look] and {c.transform.opacity for _t, c in el.family(desk.project, clip)} == {1.}
    for _ in range(2):
        desk.stack.undo()
    assert state(desk, row) == 'on' and take(desk, row)['taken'] == [row] and where(desk, clip) == (4000, 6000, 0, 2000)


# ---------------------------------------------------------------- a cut of the AI's

def test_a_fade_the_ais_cut_shortened_was_not_shortened_by_the_person(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    lane = lane_of(desk, clip).id
    row = ai(desk, '淡出 1 秒', lambda: media_graph_command(desk.project, '淡出', lambda working: set_transition(
        working, 'video', lane, left_clip_id=clip, edge='out', duration_ms=1000)))
    ai(desk, '删一段', cut(desk, 4500, 6000), fixed=True, span=(4500, 4500))
    assert desk.project.studio_state[TRANSITIONS][0]['duration_ms'] == 500
    assert seen(desk) == {made: '', row: ''}
    desk.by_hand(lambda working: working.studio_state[TRANSITIONS][0].update(duration_ms=200))
    assert seen(desk) == {made: '', row: '转场长度'}


def test_a_persons_fade_the_ai_made_longer_and_then_cut(desk):  # noqa: F811
    clip, _row = card(desk, 4000, person=True)
    lane = lane_of(desk, clip).id

    def fade(length):
        return lambda: media_graph_command(desk.project, '淡出', lambda working: set_transition(
            working, 'video', lane, left_clip_id=clip, edge='out', duration_ms=length))
    desk.stack.push(fade(300)())
    row = ai(desk, '淡出 1 秒', fade(1000))
    ai(desk, '删一段', cut(desk, 4500, 6000), fixed=True, span=(4500, 4500))
    assert state(desk, row) == 'fixed' and not any(seen(desk).values())


def test_what_the_ais_cut_took_away_was_not_deleted_by_the_person(desk):  # noqa: F811
    clip, made = card(desk, 4000, 1000)
    row = ai(desk, '压暗', lambda: media_graph_command(desk.project, '压暗', lambda working: setattr(next(
        c for t in working.video_tracks for c in t.clips if c.id == clip).transform, 'opacity', .5)))
    ai(desk, '删一段', cut(desk, 3500, 5500), fixed=True, span=(3500, 3500))
    assert clip not in ids(desk) and seen(desk) == {} and state(desk, made) == state(desk, row) == 'fixed'
    desk.stack.undo()
    assert seen(desk) == {made: '', row: ''}


def test_a_faster_clip_goes_back_to_its_length(desk):  # noqa: F811
    clip, made = card(desk, 4000)

    def faster(working):
        found = next(c for t in working.video_tracks for c in t.clips if c.id == clip)
        found.playback_rate, found.timeline_out_ms = 2., found.timeline_in_ms + 1000
    row = ai(desk, '变速 2 倍', lambda: media_graph_command(desk.project, '变速', faster))
    desk.cut((1, 2))
    assert seen(desk) == {made: '', row: ''} and where(desk, clip)[:2] == (3000, 4000)
    assert take(desk, row)['taken'] == [row] and where(desk, clip) == (3000, 5000, 0, 2000)
    assert desk.clip(clip).playback_rate == 1.


# ---------------------------------------------------------------- the rest

def test_all_a_step_touched_is_kept_for_who_asks(desk):  # noqa: F811
    """A fixed row has no parts in the table; what it changed is still told, and none of it is saved."""
    clip, _made = card(desk, 4000)
    desk.stack.beginMacro('两步')
    writing = Writing(desk.project, desk.stack.push)
    desk.stack.push(moved(desk, clip, 5000)())
    writing.note('移走')
    desk.stack.push(cut(desk, 1000, 2000)())
    fixed = writing.note('删一段', fixed=True, span=(1000, 1000))
    writing.close()
    desk.stack.endMacro()
    assert fixed['parts'] == []
    assert [(part['id'], part['field'], part['before'], part['after']) for part in writing.touched if part['id'] == clip] == [
        (clip, 'start', 4000, 5000), (clip, 'end', 6000, 7000), (clip, 'start', 5000, 4000), (clip, 'end', 7000, 6000)]


def test_masks_crops_and_mattes_have_a_name():
    assert [el.words([name]) for name in ('e.object_masks', 'e.crop', 'e.trackMatte', 'e.matteSource')] == [
        '蒙版', '裁剪', '遮罩', '遮罩']


def test_the_window_is_refreshed_whole_when_something_is_taken_back(desk):  # noqa: F811
    done, page = [], desk.window.studio_page
    for name in ('_ensure_timeline_lane_space', '_sync_video_empty_state', '_refresh_edit_playback_state'):
        setattr(page, name, lambda name=name: done.append(name))
    page.timeline.refresh_media_graph = lambda: done.append('timeline')
    clip, _made = card(desk, 4000)
    row = ai(desk, '剪短', trimmed(desk, clip, 4000, 5000))
    assert desk('withdraw_edits', ids=['e99'])['undoable'] is False and done == []
    assert desk('withdraw_edits', ids=[row])['withdrawn'] == [row]
    assert {'_sync_video_empty_state', '_refresh_edit_playback_state', 'timeline'} <= set(done)


# ---------------------------------------------------------------- a table of step 1

@pytest.fixture
def old(app, media, movie, tmp_path):  # noqa: F811
    """A project step 1 saved: a camera move, an effect, a sheet applied twice, a cut, and a person's changes after it."""
    text = OLD.read_text(encoding='utf-8')
    for name, path in (('film', movie), ('media', media), ('work', tmp_path)):
        text = text.replace(f'<{name}>', json.dumps(str(path))[1:-1])
    path = tmp_path/'old.2byteproj'
    path.write_text(text, encoding='utf-8')
    project = load_project(path)
    bind_studio_reader(project)
    return project


def test_a_table_of_step_1_is_listed_as_before(old):
    assert old.studio_state[el.KEY]['v'] == el.VERSION == 1
    assert [(row['id'], row['start_ms'], row['end_ms'], row['state'], row['hand'], row['gone']) for row in el.rows(old)] == [
        ('e1', 500, 1700, 'on', '', False), ('e3', 4000, 5500, 'on', '', False), ('e4', 4000, 5000, 'on', '旋转', False),
        ('e6', 4000, 5500, 'on', '', False), ('e7', 4000, 5000, 'on', '', False), ('e5', 6500, 6500, 'fixed', '', False),
        ('e2', 8000, 8500, 'on', '', False)]


@pytest.mark.parametrize('row, track, there', [
    ('e1', '旁白', [(0, 6500), (6500, 11_000)]), ('e2', 'AI 效果', []), ('e3', '字卡', []), ('e4', '图片', None),
    ('e5', '旁白', None), ('e6', '字卡', [(2000, 3500)]), ('e7', '图片', [(2000, 3000)])])
def test_a_table_of_step_1_is_taken_back_as_before(old, row, track, there):
    command, result = withdraw_command(old, [row])
    if there is None:
        assert command is None and result['kept'][0][1].startswith({'e4': '你后来改过旋转', 'e5': '切开、删段'}[row])
        return
    command.redo()
    assert result == {'taken': [row], 'kept': []}
    assert [(c.timeline_in_ms, c.timeline_out_ms) for t in old.video_tracks if t.name == track for c in t.clips] == there
    assert all(not found['hand'] for found in el.rows(old) if found['id'] != 'e4' and found['state'] == 'on')


def test_a_move_of_step_1_the_person_went_over_stays_too(old):
    title = next(track for track in old.video_tracks if track.name == '字卡')
    clip_edit_command(old, title.id, 'move', clip_id=title.clips[0].id, start=5000).redo()
    assert withdraw_command(old, ['e6'], force=True) == (None, {'taken': [], 'kept': [('e6', TOUCHED)]})


def shown(desk, clip_id, opacity):  # noqa: F811
    return lambda: media_graph_command(desk.project, '压暗', lambda working: setattr(next(
        c for t in working.video_tracks for c in t.clips if c.id == clip_id).transform, 'opacity', opacity))


def test_a_half_that_comes_back_did_not_get_what_the_other_got_meanwhile(desk):  # noqa: F811
    left, right, made = halves(desk)
    row = ai(desk, '拿掉右半', deleted(desk, right))
    look = ai(desk, '压暗', shown(desk, left, .5))
    assert take(desk, row, by='ai')['taken'] == [row] and seen(desk) == {made: '', look: ''}
    assert take(desk, look)['taken'] == [look] and desk.clip(right).transform.opacity == desk.clip(left).transform.opacity == 1.


def test_a_cut_of_the_ais_through_the_other_half_leaves_a_trim(desk):  # noqa: F811
    left, right, made = halves(desk)
    row = ai(desk, '剪短左半', trimmed(desk, left, 8000, 8800))
    ai(desk, '再切右半', split(desk, right, 9500), fixed=True, span=(9500, 9500))
    assert not any(seen(desk).values()) and take(desk, row)['taken'] == [row] and where(desk, left)[:2] == (8000, 9000)


def test_a_cut_of_the_ais_over_the_beginning_of_a_trimmed_clip(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    row = ai(desk, '剪短', trimmed(desk, clip, 4000, 5000))
    ai(desk, '删一段', cut(desk, 3500, 4500), fixed=True, span=(3500, 3500))
    assert seen(desk) == {made: ''} and state(desk, row) == 'fixed'


@pytest.mark.parametrize('person', [False, True])
def test_what_the_ais_cut_left_of_a_clip_was_taken_off_by_the_ai(desk, person):  # noqa: F811
    clip, made = card(desk, 4000, person=person)
    look = ai(desk, '压暗', shown(desk, clip, .5))
    ai(desk, '删一段', cut(desk, 3500, 4500), fixed=True, span=(3500, 3500))
    left, = el.family(desk.project, clip)
    row = ai(desk, '拿掉剩下的', deleted(desk, left[1].id))
    assert not any(seen(desk).values()) and {look, row} <= set(seen(desk))
    refused(desk, look, 'AI 后来又改过这里，请先撤掉后面那一处')


def test_a_look_of_the_ais_on_one_half_later_is_the_ais(desk):  # noqa: F811
    clip, made = card(desk, 4000)
    first, second = ai(desk, '压暗', shown(desk, clip, .5)), ai(desk, '再暗', shown(desk, clip, .4))
    ai(desk, '切开', split(desk, clip, 5000), fixed=True, span=(5000, 5000))
    third = ai(desk, '左半亮些', shown(desk, clip, .7))
    assert seen(desk) == {made: '', first: '', second: '', third: ''}
    refused(desk, first, 'AI 后来又改过这里，请先撤掉后面那一处')


# ---------------------------------------------------------------- a clip a person razored

@pytest.mark.parametrize('half', ['left', 'right'])
def test_a_clip_the_person_razored_stays_theirs_when_the_ai_takes_a_half(desk, half):  # noqa: F811
    clip, made = card(desk, 8000)
    desk.stack.push(split(desk, clip, 9000)())
    right = el.family(desk.project, clip)[1][1].id
    row = ai(desk, '拿掉半张', deleted(desk, clip if half == 'left' else right))
    assert seen(desk)[made] and seen(desk)[row] == ''
    assert take(desk, made)['kept'][0][0] == made
    assert take(desk, row, by='ai')['taken'] == [row] and seen(desk)[made]
