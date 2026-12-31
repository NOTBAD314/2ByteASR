"""The AI's table in a project: what it wrote, what a person changed since, one edit taken back (2026-12-22)."""
import copy

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.projects.save_ownership import bind_studio_reader
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.timeline import edit_ledger as el
from twobyteasr.timeline.cut_compile import _metadata
from twobyteasr.timeline.edit_ledger_commands import Writing, drop_last_macro, withdraw_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import (add_media_asset, add_video_clip, create_video_track,
                                                   prune_emptied_tracks, remove_video_clip)
from twobyteasr.timeline.studio_selection import ClipSelection, copy_selection_command, delete_selection_command

from .test_ai_cut import app, media  # noqa: F401  (fixtures)


@pytest.fixture
def film(app, media, tmp_path):  # noqa: F811
    """A 20 s recording with captions, a picture in the pool and an undo stack; no clip of the AI's yet."""
    project = SubtitleProject(StudioMedia(str(media/'pv.mp4'), duration_ms=20_000, width=320, height=180),
                              cues=[StudioCue(str(n), n*2000, n*2000 + 1500, f'第 {n} 句') for n in range(10)])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=320, height=180, fps=30)
    duration, video, audio = _metadata(media/'kv.png', dict(width=320, height=180))
    add_media_asset(project, media/'kv.png', duration_ms=duration, video_metadata=video, audio_metadata=audio)
    path = save_project(project, tmp_path/'film.2byteproj')
    project = load_project(path)
    bind_studio_reader(project)
    return project, QUndoStack(), path


def write(project, stack, mutate, what='加一张图', why='', about='', **note):
    """One write of the AI's, the way every tool makes it."""
    stack.beginMacro(what)
    writing = Writing(project, stack.push)
    stack.push(media_graph_command(project, what, mutate))
    change = writing.note(what, why, about=about, **note)
    writing.close()
    stack.endMacro()
    return change


def place(start_ms=8000, length_ms=2000, track='图片'):
    def mutate(working):
        lane = next((t for t in working.video_tracks if t.name == track), None) or create_video_track(working, track)
        picture = next(a for a in working.media_pool if a.canonical_source.endswith('kv.png'))
        add_video_clip(working, lane.id, picture.asset_id, timeline_in_ms=start_ms, source_in_ms=0,
                       source_out_ms=length_ms, audio_enabled=False)
    return mutate


def lane(project, name='图片'):
    return next(t for t in project.video_tracks if t.name == name)


def clip_of(project, clip_id):
    return next(c for t in project.video_tracks for c in t.clips if c.id == clip_id)


def change_clip(project, stack, clip_id, change):
    """A person's change of one clip, as the property panels make it."""
    stack.push(media_graph_command(project, '手改', lambda working: change(clip_of(working, clip_id))))


def test_a_moved_clip_is_said_to_be_moved_not_made_longer():
    assert el.words({'start', 'end'}) == '时间' and el.words({'end'}) == '长度'


def only_key(project):
    keys = list(el.read(project)['objects'])
    assert len(keys) == 1
    return keys[0]


def test_what_the_ai_wrote_is_told_apart_from_what_a_person_changed(film):
    project, stack, _path = film
    change = write(project, stack, place())
    clip_id, key = change['parts'][0]['id'], only_key(project)
    assert el.by_hand(project, el.read(project), key) == set()

    change_clip(project, stack, clip_id, lambda clip: setattr(clip.transform, 'scale_x', .5))
    assert el.by_hand(project, el.read(project), key) == {'t.scale_x'}
    assert el.owner(project, el.read(project), clip_id, 't.scale_x') == 'person'
    stack.undo()

    stack.push(copy_selection_command(project, ClipSelection(video_ids={clip_id}), 3000))
    copies = [c.id for c in lane(project).clips if c.id != clip_id]
    assert len(copies) == 1 and copies[0] not in {i['id'] for i in el.read(project)['objects'].values()}
    assert el.by_hand(project, el.read(project), key) == set()
    stack.undo()

    stack.push(clip_edit_command(project, lane(project).id, 'split', clip_id=clip_id, time_ms=9000))
    assert 'split' in el.by_hand(project, el.read(project), key)
    assert len(el.family(project, clip_id)) == 2
    stack.undo()

    stack.push(delete_selection_command(project, ClipSelection(video_ids={clip_id})))
    assert el.by_hand(project, el.read(project), key) == {'gone'}


def test_a_ripple_before_it_is_not_a_hand_edit(film):
    project, stack, _path = film
    clip_id = write(project, stack, place(8000))['parts'][0]['id']
    key = only_key(project)
    stack.push(ripple_ranges_command(project, [(1000, 2000)]))
    assert clip_of(project, clip_id).timeline_in_ms == 7000
    assert el.by_hand(project, el.read(project), key) == set()
    assert el.rows(project)[0]['start_ms'] == 7000 and el.rows(project)[0]['hand'] == ''
    stack.push(clip_edit_command(project, lane(project).id, 'move', clip_id=clip_id, start=7500))
    assert el.by_hand(project, el.read(project), key) == {'start', 'end'}


def _fade(value):
    def mutate(working):
        clip = next(c for c in lane(working).clips)
        clip.transform.opacity = value
    return mutate


def _blur(working):
    clip = next(c for t in working.video_tracks if t.name == '第二张' for c in t.clips)
    clip.effects = dict(clip.effects, fxStack=[{'id': 'gaussian_blur', 'params': {}, 'keyframes': {}, 'instance': 'b1'}])


def test_withdrawing_one_edit_keeps_what_the_person_did_later(film):
    project, stack, _path = film
    first = write(project, stack, place())['parts'][0]['id']
    second = write(project, stack, place(12_000, track='第二张'))['parts'][0]['id']
    faded = write(project, stack, _fade(.4), '压暗一点')
    write(project, stack, _blur, '模糊')
    change_clip(project, stack, first, lambda clip: setattr(clip.transform, 'position_x', .2))

    command, result = withdraw_command(project, [faded['id']])
    before = el.capture(project).rows
    stack.push(command)
    assert result == {'taken': [faded['id']], 'kept': []}
    assert clip_of(project, first).transform.opacity == 1.
    assert clip_of(project, first).transform.position_x == .2
    assert [fx['id'] for fx in clip_of(project, second).effects['fxStack']] == ['gaussian_blur']
    assert next(row for row in el.rows(project) if row['id'] == faded['id'])['state'] == 'withdrawn'
    stack.undo()
    assert el.capture(project).rows == before
    assert next(row for row in el.rows(project) if row['id'] == faded['id'])['state'] == 'on'


def test_a_value_changed_since_is_kept_unless_asked(film):
    project, stack, _path = film
    first = write(project, stack, place())['parts'][0]['id']
    faded = write(project, stack, _fade(.4), '压暗一点')
    change_clip(project, stack, first, lambda clip: setattr(clip.transform, 'opacity', .7))

    command, result = withdraw_command(project, [faded['id']])
    assert command is None and result['taken'] == []
    assert result['kept'] == [(faded['id'], '你后来改过透明度')]
    assert clip_of(project, first).transform.opacity == .7

    command, result = withdraw_command(project, [faded['id']], force=True)
    stack.push(command)
    assert result['taken'] == [faded['id']] and clip_of(project, first).transform.opacity == 1.


def test_a_later_ai_edit_of_the_same_value_goes_first(film):
    project, stack, _path = film
    write(project, stack, place())
    dim, dimmer = write(project, stack, _fade(.6), '暗'), write(project, stack, _fade(.3), '更暗')
    assert withdraw_command(project, [dim['id']])[1]['kept'][0][1].startswith('AI 后来又改过')
    command, result = withdraw_command(project, [dim['id'], dimmer['id']])      # newest first, whatever the order asked
    stack.push(command)
    assert set(result['taken']) == {dim['id'], dimmer['id']} and lane(project).clips[0].transform.opacity == 1.


def test_the_earlier_value_is_the_ais_again_once_the_later_one_is_taken_back(film):
    """A person only pressed 撤掉: the row before must not say that they changed it. A value of their own is theirs."""
    project, stack, _path = film
    write(project, stack, place())
    clip = lane(project).clips[0].id
    dim, dimmer = write(project, stack, _fade(.6), '暗'), write(project, stack, _fade(.3), '更暗')
    stack.push(withdraw_command(project, [dimmer['id']])[0])
    assert clip_of(project, clip).transform.opacity == .6
    assert [row['hand'] for row in el.rows(project) if row['state'] == 'on'] == ['', '']
    assert el.owner(project, el.read(project), clip, 't.opacity') == 'ai'
    change_clip(project, stack, clip, lambda c: setattr(c.transform, 'opacity', .5))
    again = write(project, stack, _fade(.2), '再暗')
    stack.push(withdraw_command(project, [again['id']], by='ai')[0])
    assert clip_of(project, clip).transform.opacity == .5
    assert el.owner(project, el.read(project), clip, 't.opacity') == 'person'
    assert next(row for row in el.rows(project) if row['id'] == dim['id'])['hand']


def test_a_persons_copy_of_the_recording_is_not_the_recording(film):
    project, stack, _path = film

    def copied(working):
        track = create_video_track(working, '我的回放')
        add_video_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=12_000, source_in_ms=3000,
                       source_out_ms=5000, audio_enabled=False)
    stack.push(media_graph_command(project, '手动放回放', copied))
    assert [span[:3] for span in el.recording_spans(project)] == [(0, 20_000, 0)]


def test_a_removed_clip_comes_back_whole(film):
    project, stack, _path = film
    clip_id = write(project, stack, place())['parts'][0]['id']
    change_clip(project, stack, clip_id, lambda clip: setattr(clip.transform, 'rotation', 12.))
    before = el.capture(project).rows['video', clip_id]

    def remove(working):
        track = lane(working)
        remove_video_clip(working, track.id, clip_id)
        prune_emptied_tracks(working, {track.id})
    removed = write(project, stack, remove, '拿掉这张图')
    assert all(t.name != '图片' for t in project.video_tracks)

    command, result = withdraw_command(project, [removed['id']])
    stack.push(command)
    assert result['taken'] == [removed['id']]
    after = el.capture(project).rows['video', clip_id]
    assert after['clip'] == before['clip'] and after['track_name'] == '图片'


def test_withdrawing_what_the_ai_made_removes_every_piece_of_it(film):
    project, stack, _path = film
    made = write(project, stack, place())
    clip_id = made['parts'][0]['id']
    stack.push(clip_edit_command(project, lane(project).id, 'split', clip_id=clip_id, time_ms=9000))
    command, result = withdraw_command(project, [made['id']])
    assert command is None and result['kept'] == [(made['id'], '你后来把它切开了')]
    command, result = withdraw_command(project, [made['id']], force=True)
    stack.push(command)
    assert el.family(project, clip_id) == [] and el.read(project)['objects'] == {}


def test_withdrawn_things_are_refused_later(film):
    project, stack, _path = film
    made = write(project, stack, place(9660), '震动 0.3 秒', about='effect:impact_shake')
    stack.push(withdraw_command(project, [made['id']])[0])
    table = el.read(project)
    assert '震动 0.3 秒' in el.refusal(project, table, 'effect:impact_shake', 9700)
    assert el.refusal(project, table, 'effect:impact_shake', 13_000) == ''
    assert el.refusal(project, table, 'effect:gaussian_blur', 9700) == ''
    stack.push(ripple_ranges_command(project, [(1000, 3000)]))                  # the moment moved to 7.66 s
    assert el.refusal(project, el.read(project), 'effect:impact_shake', 7700)
    assert el.refusal(project, el.read(project), 'effect:impact_shake', 9700) == ''


def test_what_the_ai_takes_back_itself_may_come_again(film):
    project, stack, _path = film
    made = write(project, stack, place(9660), '震动', about='effect:impact_shake')
    stack.push(withdraw_command(project, [made['id']], by='ai')[0])
    assert el.refusal(project, el.read(project), 'effect:impact_shake', 9700) == ''


def test_deleting_it_by_hand_also_counts_as_not_wanted(film):
    project, stack, _path = film
    made = write(project, stack, place(9660), '震动', about='effect:impact_shake')
    stack.push(delete_selection_command(project, ClipSelection(video_ids={made['parts'][0]['id']})))
    assert '删掉过' in el.refusal(project, el.read(project), 'effect:impact_shake', 9700)


def test_the_ledger_survives_saving_and_undo(film):
    project, stack, path = film
    write(project, stack, place())
    first = el.read(project)
    write(project, stack, _fade(.4), '压暗一点', '台词要看得清')
    second = el.read(project)
    assert second != first and second['changes'][-1]['why'] == '台词要看得清'
    save_project(project, path)
    assert el.read(load_project(path)) == second
    stack.undo()
    assert el.read(project) == first
    stack.redo()
    assert el.read(project) == second
    stack.undo(), stack.undo()
    assert el.KEY not in project.studio_state


def test_a_newer_ledger_is_left_alone(film):
    project, stack, _path = film
    theirs = {'v': 2, 'objects': {'x': {'shape': 'unknown'}}}
    project.studio_state[el.KEY] = copy.deepcopy(theirs)
    assert el.newer(project) and el.rows(project) == []
    with pytest.raises(ValueError, match='更新版本'):
        Writing(project, stack.push)
    with pytest.raises(ValueError, match='更新版本'):
        withdraw_command(project, ['e1'])
    assert project.studio_state[el.KEY] == theirs


def test_a_cut_of_the_ais_own_is_not_a_persons_edit(film):
    project, stack, _path = film
    clip_id = write(project, stack, place(8000))['parts'][0]['id']
    key = only_key(project)
    stack.beginMacro('删一段')
    writing = Writing(project, stack.push)
    stack.push(ripple_ranges_command(project, [(9000, 9500)]))
    row = writing.note('删掉 0.5 秒', '没说话', fixed=True)
    writing.close()
    stack.endMacro()
    assert row['state'] == 'fixed' and row['parts'] == []
    pieces = el.family(project, clip_id)
    assert sum(c.timeline_out_ms - c.timeline_in_ms for _track, c in pieces) == 1500
    assert el.by_hand(project, el.read(project), key) == set()
    assert withdraw_command(project, [row['id']])[1]['kept'] == [(row['id'], '切开、删段和换顺序只能用 Ctrl+Z 退回')]


def test_a_failed_macro_leaves_nothing_behind(film):
    project, stack, _path = film
    write(project, stack, place())
    before, count = el.capture(project).rows, stack.count()
    stack.beginMacro('做一半')
    stack.push(media_graph_command(project, '改', _fade(.1)))
    stack.endMacro()
    drop_last_macro(stack)
    assert el.capture(project).rows == before and stack.count() == count and not stack.canRedo()


def test_what_one_note_leaves_out_is_in_the_next(film):
    project, stack, _path = film
    stack.beginMacro('两张图')
    writing = Writing(project, stack.push)
    stack.push(media_graph_command(project, '放两张', lambda working: (place()(working), place(12_000)(working))))
    first, second = [clip.id for clip in lane(project).clips]
    one, two = writing.note('第一张', only={first}), writing.note('第二张')
    writing.close()
    stack.endMacro()
    assert [part['id'] for part in one['parts']] == [first] and [part['id'] for part in two['parts']] == [second]
    assert [row['what'] for row in el.rows(project)] == ['第一张', '第二张']


def test_keyframes_effects_sounds_and_transitions_are_followed_and_come_back(film):
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, create_audio_track
    from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition
    project, stack, _path = film
    main = project.video_tracks[0]
    stack.push(clip_edit_command(project, main.id, 'split', clip_id=main.clips[0].id, time_ms=5000))
    left, right = [clip.id for clip in project.video_tracks[0].clips]
    keys = {'scale_x': [[1000, 1., 'linear'], [1500, 1.3, 'linear']]}

    def zoom(working):
        clip = clip_of(working, left)
        clip.effects = dict(clip.effects, video_keyframes=copy.deepcopy(keys))

    def sound(working):
        track = create_audio_track(working)
        source = working.media_pool[0].asset_id
        add_audio_clip(working, track.id, source, timeline_in_ms=6000, source_in_ms=0, source_out_ms=500).gain_db = -7.

    def seam(working):
        set_transition(working, 'video', working.video_tracks[0].id, left, right, duration_ms=400)
    zoomed = write(project, stack, zoom, '推近', about='camera')
    heard = write(project, stack, sound, '重击', about='sound:hit')
    joined = write(project, stack, seam, '转场', about='transition:fade')
    assert [part['field'] for part in zoomed['parts']] == ['kf.scale_x']
    assert el.read(project)['touched'] == {left: {'kf.scale_x': el.sealed(keys['scale_x'])}}
    assert el.owner(project, el.read(project), left, 'kf.scale_x') == 'ai'
    assert [row['hand'] for row in el.rows(project)] == ['', '', '']

    def by_hand(working):
        clip_of(working, left).effects['video_keyframes']['scale_x'][1][1] = 1.5
        next(c for t in working.audio_tracks for c in t.clips if c.gain_db == -7.).gain_db = -12.
        working.studio_state[TRANSITIONS][0]['duration_ms'] = 200
    stack.push(media_graph_command(project, '手改', by_hand))
    assert {row['what']: row['hand'] for row in el.rows(project)} == {'推近': '运镜', '重击': '音量', '转场': '转场长度'}
    ids = [row['id'] for row in (zoomed, heard, joined)]
    assert withdraw_command(project, ids)[0] is None
    command, result = withdraw_command(project, ids, force=True)
    stack.push(command)
    assert len(result['taken']) == 3 and 'video_keyframes' not in clip_of(project, left).effects
    assert project.studio_state[TRANSITIONS] == [] and all(c.gain_db != -12. for t in project.audio_tracks for c in t.clips)


def test_the_rows_of_several_cuts_follow_later_ones(film):
    """What lies after a cut is still the recording, not a clip the AI put there."""
    project, stack, _path = film

    def cut(*spans):
        stack.beginMacro('删几段')
        writing = Writing(project, stack.push)
        stack.push(ripple_ranges_command(project, list(spans)))
        gone, rows = 0, []
        for start, end in spans:
            rows.append(dict(what='删掉一段', about='cut', span=(start - gone, start - gone), fixed=True))
            gone += end - start
        writing.note_each(rows)
        writing.close()
        stack.endMacro()
    cut((5000, 6000), (12_000, 13_000))
    assert [row['start_ms'] for row in el.rows(project)] == [5000, 11_000]
    cut((1000, 3000))
    assert [row['start_ms'] for row in el.rows(project)] == [1000, 3000, 9000]


def test_a_piece_the_ai_cut_out_of_the_recording_stays_the_persons(film):
    """Lowering one shouted line cuts the recording beside it: only the volume is the AI's."""
    from twobyteasr.timeline.clip_gain import clip_gains_command
    project, stack, _path = film
    main = project.video_tracks[0]
    whole = main.clips[0].id
    stack.beginMacro('压低')
    writing = Writing(project, stack.push)
    for at in (4000, 5500):
        target = next(c for c in project.video_tracks[0].clips if c.timeline_in_ms < at < c.timeline_out_ms)
        stack.push(clip_edit_command(project, main.id, 'split', clip_id=target.id, time_ms=at))
    piece = next(c.id for c in project.video_tracks[0].clips if c.timeline_in_ms == 4000)
    sound = next((t.id, c.id) for t in project.audio_tracks for c in t.clips if c.linked_video_clip_id == piece)
    stack.push(clip_gains_command(project, {sound: -9.}))
    row = writing.note('压低一句喊叫', about='sound:lower', span=(4000, 5500))
    writing.close()
    stack.endMacro()
    assert [(part['id'], part['field'], part['after']) for part in row['parts']] == [(piece, 'gain', -9.)]
    table = el.read(project)
    assert table['objects'] == {} and table['touched'] == {piece: {'gain': -9.}}
    assert el.recording_spans(project) == [(0, 4000, 0, 1.), (4000, 5500, 4000, 1.), (5500, 20_000, 5500, 1.)]

    stack.push(ripple_ranges_command(project, [(1000, 2000)]))
    gains = {c.timeline_in_ms: c.gain_db for t in project.audio_tracks for c in t.clips}
    assert gains[3000] == -9. and sorted(gains.values())[1:] == [0.]*(len(gains) - 1)      # it moved with its line
    assert (el.rows(project)[0]['start_ms'], el.rows(project)[0]['hand']) == (3000, '')
    command, result = withdraw_command(project, [row['id']])
    stack.push(command)
    assert result['taken'] == [row['id']] and {c.gain_db for t in project.audio_tracks for c in t.clips} == {0.}
    assert whole in {c.id for c in project.video_tracks[0].clips}
    assert sum(c.timeline_out_ms - c.timeline_in_ms for c in project.video_tracks[0].clips) == 19_000


def test_sound_tracks_with_volumes_of_their_own_keep_them(film):
    """Microphone and game on two tracks: lowering one of them and taking that back must not make them equal."""
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    project, stack, _path = film
    main = project.video_tracks[0].clips[0]
    first = project.audio_tracks[0].clips[0]
    first.gain_db = -3.
    second = AudioTrack(id='A9', name='A9', stream_ordinal=1, linked_video_track_id=project.video_tracks[0].id)
    second.clips = [AudioClip(**dict(vars(first), id='audio-second', gain_db=-10.))]
    project.audio_tracks.append(second)

    def volume(working, lane, value):
        next(t for t in working.audio_tracks if t.id == lane).clips[0].gain_db = value
    before = el.capture(project)
    volume(project, 'A9', -20.)
    parts = el.diff(before, el.capture(project))
    assert [(part['id'], part['field'], part['before'], part['after']) for part in parts] == [
        (main.id, 'gain', {'A1': -3., 'A9': -10.}, {'A1': -3., 'A9': -20.})]
    from twobyteasr.timeline.edit_ledger_commands import _set
    _set(project, 'video', main.id, {'gain': parts[0]['before']})
    assert el.capture(project).rows == before.rows


def test_many_things_placed_together_are_rows_of_their_own(film):
    """A cut sheet's apply: one comparison, a row per item, the rest in the last row."""
    project, stack, _path = film
    stack.beginMacro('剪辑单')
    writing = Writing(project, stack.push)
    stack.push(media_graph_command(project, '放三张', lambda working: [place(at)(working) for at in (2000, 6000, 10_000)]))
    first, second, third = [clip.id for clip in lane(project).clips]
    rows = writing.note_each([dict(what='第一张', only={first}, keys={first: 's01/layer/l1'}, shot='s01'),
                              dict(what='没有的', only={'nothing'}), dict(what='第二张', only={second}), dict(what='其余')])
    writing.close(sheet={'shots': []})
    stack.endMacro()
    assert [row and [part['id'] for part in row['parts']] for row in rows] == [[first], None, [second], [third]]
    table = el.read(project)
    assert table['objects']['s01/layer/l1']['id'] == first and table['sheet'] == {'shots': []}
    assert [change['id'] for change in table['changes']] == ['e1', 'e2', 'e3']


def test_a_replay_the_ai_placed_is_not_the_recording(film):
    """The same recording shown again on another track must not decide where a moment of the film is."""
    project, stack, _path = film

    def replay(working):
        track = create_video_track(working, '画面')
        add_video_clip(working, track.id, working.media_pool[0].asset_id, timeline_in_ms=12_000, source_in_ms=3000,
                       source_out_ms=5000, audio_enabled=False)
    write(project, stack, replay, '重播')
    item = next(iter(el.read(project)['objects'].values()))
    assert item['source_ms'] == 12_000
    stack.push(ripple_ranges_command(project, [(1000, 2000)]))
    assert el.rows(project)[0]['start_ms'] == 11_000 and el.rows(project)[0]['hand'] == ''


def test_a_long_film_stays_quick(film):
    """1,500 pieces and 300 edits: listing them must not hold the window (it is done after every change)."""
    import time
    project, stack, _path = film

    def fill(working):
        working.video_tracks[0].clips[:] = []
        for n in range(1500):
            add = copy.deepcopy(base)
            add.id, add.timeline_in_ms, add.timeline_out_ms = f'clip-{n:04}', n*10, n*10 + 10
            add.source_in_ms, add.source_out_ms = n*10, n*10 + 10
            working.video_tracks[0].clips.append(add)
    base = copy.deepcopy(project.video_tracks[0].clips[0])
    fill(project)
    table = el.read(project)
    for n in range(300):
        table['touched'][f'clip-{n:04}'] = {'t.opacity': 1.}
        table['changes'].append({'id': f'e{n + 1}', 'start_ms': n*10, 'end_ms': n*10 + 10, 'source_ms': n*10, 'what': 'x',
                                 'state': 'on', 'parts': [{'kind': 'video', 'id': f'clip-{n:04}', 'field': 't.opacity',
                                                           'before': .5, 'after': 1.}]})
        table['objects'][f'k{n}'] = {'kind': 'video', 'id': f'clip-{n + 400:04}', 'wrote': {}, 'about': 'x'}
        table['changes'].append({'id': f'e{n + 1001}', 'start_ms': n*10, 'end_ms': n*10 + 10, 'source_ms': n*10, 'what': 'y',
                                 'state': 'on', 'parts': [{'kind': 'video', 'id': f'clip-{n + 400:04}', 'field': '',
                                                           'before': None, 'after': {}}]})
        table['objects'][f'k{n}']['wrote'] = dict(start=0, end=0, **{'in': 0, 'out': 0})
    project.studio_state[el.KEY] = table
    began = time.perf_counter()
    assert len(el.rows(project)) == 600
    listed = time.perf_counter() - began
    print(f'rows {listed*1000:.0f} ms')
    assert listed < .3
