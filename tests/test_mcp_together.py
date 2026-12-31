"""The user edits by hand while the AI works (2026-12-23).

The AI passes the revision it read. A write goes through when nothing it is about to change, or went by, was changed by
the user since; otherwise it is refused and says which clip and what. ``rev`` is always a revision an answer gave.
"""
import pytest
from PySide6.QtGui import QUndoCommand

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_commands import EditCueIntervalsCommand, SetCueFieldsCommand
from twobyteasr.timeline.studio_media_pool import set_clip_effect_keys, update_video_clip_transform
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.video_keyframes import MOTION

from .test_mcp_clips import Table, desk, everything  # noqa: F401  (desk is a fixture)
from .test_mcp_effects import SIZE, movie, still  # noqa: F401  (movie is a fixture)
from .test_mcp_sound import film  # noqa: F401  (fixture)

SMALL = dict(scale_x=.3, scale_y=.3)


def call(desk, tool, rev, **args):  # noqa: F811
    return desk.bridge._production_call(tool, dict(args, project_id=desk.project.project_id, revision=rev))


def refused(desk, tool, rev, code='changed_by_user', **args):  # noqa: F811
    """The words of a refusal, which must leave everything as it was."""
    before, count = everything(desk.project), desk.stack.count()
    with pytest.raises(BridgeError) as caught:
        call(desk, tool, rev, **args)
    assert caught.value.code == code, str(caught.value)
    assert everything(desk.project) == before and desk.stack.count() == count
    return str(caught.value)


def read(desk, start_s=None, end_s=None):  # noqa: F811
    return desk('inspect_timeline_layers', start_s=start_s, end_s=end_s)['revision']


def track_of(desk, clip_id):  # noqa: F811
    return next(track for track in desk.project.video_tracks if any(clip.id == clip_id for clip in track.clips))


def set_by_hand(desk, clip_id, **values):  # noqa: F811
    track = track_of(desk, clip_id).id
    desk.by_hand(lambda working: update_video_clip_transform(working, track, clip_id, values))


def move_by_hand(desk, clip_id, to_ms):  # noqa: F811
    desk.stack.push(clip_edit_command(desk.project, track_of(desk, clip_id).id, 'move', clip_id=clip_id, start=to_ms))


def delete_by_hand(desk, clip_id):  # noqa: F811
    desk.stack.push(delete_selection_command(desk.project, ClipSelection(video_ids={clip_id})))


def zoom_by_hand(desk, *keys):  # noqa: F811
    """Keyframes of the recording's size, ``(ms, zoom)``, as the property panel sets them."""
    lane = [[ms, value, 'linear'] for ms, value in keys]
    clip = desk.main.clips[0].id
    desk.by_hand(lambda working: set_clip_effect_keys(working, desk.main.id, clip, {MOTION: {'scale_x': lane, 'scale_y': lane}}))


def say_by_hand(desk, cue_id, text):  # noqa: F811
    desk.stack.push(SetCueFieldsCommand(desk.project, cue_id, {'text': text}, '改字'))


def time_by_hand(desk, cue_id, start_ms, end_ms):  # noqa: F811
    from types import SimpleNamespace
    speaker = next(cue.speaker_id for cue in desk.project.cues if cue.id == cue_id)
    desk.stack.push(EditCueIntervalsCommand(desk.project, {cue_id: SimpleNamespace(
        start_ms=start_ms, end_ms=end_ms, speaker_id=speaker)}))


@pytest.fixture
def two(desk, tmp_path):  # noqa: F811
    """Two small pictures: ``a`` from 1 to 4 s, ``b`` from 6 to 9 s."""
    a = still(desk, tmp_path/'甲.png', (64, 64), 1000, **SMALL)
    return desk, a, still(desk, tmp_path/'乙.png', (64, 64), 6000, **SMALL)


# ---------------------------------------------------------------- another clip, the same clip

def test_another_clip_goes_through_and_the_same_one_is_refused(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    set_by_hand(desk, a, scale_x=.5, scale_y=.5)
    done = call(desk, 'set_clip_transform', rev, clip_id=b, rotation=10)
    assert desk.clip(b).transform.rotation == 10 and desk.clip(a).transform.scale_x == .5
    line, = done['changed_meanwhile']
    assert '甲' in line and '大小' in line and '用户' in line
    said = refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    assert '甲' in said and '大小' in said and '用户' in said and 'inspect_timeline_layers' in said
    done = call(desk, 'set_clip_transform', read(desk), clip_id=a, rotation=10)
    assert desk.clip(a).transform.rotation == 10 and desk.clip(a).transform.scale_x == .5
    assert 'changed_meanwhile' not in done


def test_what_the_first_write_told_but_the_ai_did_not_read_is_refused_by_the_second(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    move_by_hand(desk, a, 2000)
    after = call(desk, 'set_clip_transform', rev, clip_id=b, rotation=10)['revision']
    assert '2' in refused(desk, 'delete_clip', after, clip_id=a, asked=True)
    for tool, args in (('list_edits', dict(start_s=6, end_s=9)), ('inspect_timeline_layers', dict(start_s=6, end_s=9)),
                       ('get_cut_context', dict(start_s=6, end_s=9)), ('list_effects', {})):
        rev = desk(tool, **args).get('revision', after)                 # none of them showed where it is now
        refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    status = desk.bridge.op_status()['project']['revision']
    refused(desk, 'set_clip_transform', status, clip_id=a, rotation=10)
    call(desk, 'set_clip_transform', read(desk, 4, 5), clip_id=a, rotation=10)


def test_an_answer_counts_only_for_what_it_shows(two):
    """The timeline of ``get_cut_context`` says where clips are, not how large, and not how loud the recording is."""
    desk, a, _b = two  # noqa: F811
    read(desk)
    set_by_hand(desk, a, scale_x=.5)
    rev = desk('get_cut_context')['revision']
    assert '大小' in refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    move_by_hand(desk, a, 2000)
    rev = desk('get_cut_context')['revision']
    said = refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    assert '大小' in said and '移' not in said
    main = desk.main.clips[0].id

    def quieter(working):
        next(clip for track in working.audio_tracks for clip in track.clips if clip.linked_video_clip_id == main).gain_db = -9.
    read(desk)
    desk.by_hand(quieter)
    assert '音量' in refused(desk, 'set_fade', desk('get_cut_context')['revision'], clip_id=main, in_s=.5, what='sound')
    layers = [clip for track in desk('inspect_timeline_layers')['video_tracks'] for clip in track['clips']]
    assert [clip['volume_db'] for clip in layers if clip['clip_id'] == main] == [-9.]
    call(desk, 'set_fade', desk.bridge.revision, clip_id=main, in_s=.5, what='sound')


def test_a_clip_the_user_deleted(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    delete_by_hand(desk, a)
    said = refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    assert '甲' in said and '删' in said and '用户' in said
    assert '甲' in call(desk, 'set_clip_transform', rev, clip_id=b, rotation=10)['changed_meanwhile'][0]
    refused(desk, 'set_clip_transform', read(desk), 'not_found', clip_id=a, rotation=10)        # it has seen that it is gone


def test_a_clip_the_user_cut_in_two(two):
    desk, a, _b = two  # noqa: F811
    rev = read(desk)
    desk.stack.push(clip_edit_command(desk.project, track_of(desk, a).id, 'split', clip_id=a, time_ms=2000))
    assert '切开' in refused(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)


# ---------------------------------------------------------------- times

def test_an_old_time_after_the_user_cut_something_out_before_it(desk):  # noqa: F811
    rev = read(desk)
    desk.cut((1, 3))
    said = refused(desk, 'add_effect', rev, effect='saturation', start_s=6, end_s=7)
    assert '用户' in said and '4' in said and 'inspect_timeline_layers' in said            # where that moment is now
    assert refused(desk, 'camera_move', rev, start_s=6, end_s=7, zoom=1.2)
    done = call(desk, 'add_effect', rev, effect='saturation', start_s=.2, end_s=.8)         # before the cut nothing moved
    assert '提前' in ''.join(done['changed_meanwhile'])
    refused(desk, 'add_effect', done['revision'], effect='saturation', start_s=6, end_s=7)
    call(desk, 'add_effect', read(desk), effect='saturation', start_s=4, end_s=5)


def test_a_change_at_another_time_of_the_same_clip(desk):  # noqa: F811
    """A recording is one clip: a zoom of the user's at its end is not in the way of the AI at its beginning."""
    rev = read(desk)
    zoom_by_hand(desk, (8000, 1.), (9000, 1.5), (10_000, 1.))
    call(desk, 'camera_move', rev, start_s=2, end_s=3, zoom=1.2, back_s=.5)
    assert '运镜' in refused(desk, 'camera_move', rev, start_s=8.5, end_s=9.2, zoom=1.2)
    done = call(desk, 'add_effect', rev, effect='saturation', start_s=2.2, end_s=2.8)       # its own zoom there is no news to it
    call(desk, 'camera_move', done['revision'], start_s=5, end_s=6, zoom=1.3, back_s=.5)
    assert '运镜' in refused(desk, 'camera_move', done['revision'], start_s=8.5, end_s=9.2, zoom=1.2)


def test_a_clip_the_ai_was_only_told_of(two, tmp_path):
    """``get_cut_context`` says that a clip is there, not how it looks. A piece of a clip it knows looks like that one."""
    desk, a, _b = two  # noqa: F811
    read(desk)
    new = still(desk, tmp_path/'新的.png', (64, 64), 10_000, **SMALL)
    desk.stack.push(clip_edit_command(desk.project, track_of(desk, a).id, 'split', clip_id=a, time_ms=2000))
    piece = next(clip.id for clip in track_of(desk, a).clips if clip.timeline_in_ms == 2000)
    rev = desk('get_cut_context')['revision']
    call(desk, 'set_clip_transform', rev, clip_id=piece, rotation=10)
    assert '新的' in refused(desk, 'set_clip_transform', rev, clip_id=new, rotation=10)
    call(desk, 'set_clip_transform', read(desk), clip_id=new, rotation=10)


def test_what_covers_the_picture_counts_and_a_sticker_does_not(desk, tmp_path):  # noqa: F811
    rev = read(desk)
    still(desk, tmp_path/'贴纸.png', (64, 64), 2000, **SMALL)
    call(desk, 'camera_move', rev, start_s=2, end_s=3, zoom=1.2)
    rev = read(desk)
    still(desk, tmp_path/'整屏.png', SIZE, 5000)
    assert '整屏' in refused(desk, 'camera_move', rev, start_s=5.5, end_s=6, zoom=1.2)
    call(desk, 'camera_move', rev, start_s=9, end_s=10, zoom=1.5)


def test_the_sound_of_a_clip_is_no_business_of_its_picture(two):
    desk, _a, _b = two  # noqa: F811
    main, rev = desk.main.clips[0].id, read(desk)

    def quieter(working):
        next(clip for track in working.audio_tracks for clip in track.clips if clip.linked_video_clip_id == main).gain_db = -9.
    desk.by_hand(quieter)
    call(desk, 'grade_clip', rev, clip_id=main, grade={'exposure': .2})
    assert '音量' in refused(desk, 'set_fade', rev, clip_id=main, in_s=.5, what='sound')


def test_a_cut_takes_only_what_the_ai_knows_is_there(two):
    desk, a, _b = two  # noqa: F811
    rev = read(desk)
    say_by_hand(desk, '2', '用户改过的话')
    said = refused(desk, 'cut_out', rev, start_s=3.9, end_s=5, asked=True)
    assert '用户改过的话' in said
    desk.razor(10_500)                                      # a cut nobody sees
    zoom_by_hand(desk, (7000, 1.), (7500, 1.5), (8000, 1.))
    assert '运镜' in refused(desk, 'cut_out', rev, start_s=7.2, end_s=7.8, asked=True)
    done = call(desk, 'cut_out', rev, start_s=10, end_s=11)             # the zoom is on the same clip, not in there
    assert done['cut_s'] == 1 and any('第 2' in line or '用户改过的话' in line for line in done['changed_meanwhile'])


# ---------------------------------------------------------------- captions

def test_a_caption_by_its_number(two):
    desk, a, _b = two  # noqa: F811
    rev = read(desk)
    say_by_hand(desk, '2', '用户改过的话')
    said = refused(desk, 'set_parent', rev, parent_clip_id=a, cue_ids=['1', '2'])
    assert '用户改过的话' in said and '用户' in said and '第 1 句' not in said
    after = call(desk, 'set_parent', rev, parent_clip_id=a, cue_ids=['1'])['revision']
    refused(desk, 'set_parent', after, parent_clip_id=a, cue_ids=['2'])
    desk.bridge.op_get_cues(limit=1)                        # not that one
    refused(desk, 'set_parent', after, parent_clip_id=a, cue_ids=['2'])
    call(desk, 'set_parent', desk.bridge.op_get_cues()['project']['revision'], parent_clip_id=a, cue_ids=['2'])


# ---------------------------------------------------------------- undo, and the AI's own writes

def test_undoing_between_reading_and_writing(two):
    desk, a, _b = two  # noqa: F811
    set_by_hand(desk, a, scale_x=.5)
    rev = read(desk)
    desk.stack.undo()
    assert '大小' in refused(desk, 'grade_clip', rev, clip_id=a, grade={'exposure': .2})
    desk.stack.redo()                                       # as the AI read it again
    done = call(desk, 'grade_clip', rev, clip_id=a, grade={'exposure': .2})
    assert '没有变' in done['changed_meanwhile'][0]
    desk.stack.undo()                                       # the user takes the AI's own edit back
    assert '调色' in refused(desk, 'set_clip_transform', done['revision'], clip_id=a, rotation=10)


def test_what_the_ai_wrote_itself_is_never_called_the_users(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    first = call(desk, 'set_clip_transform', rev, clip_id=a, rotation=10)
    second = call(desk, 'set_clip_transform', rev, clip_id=a, rotation=20)          # with the old number, as in one go
    third = call(desk, 'run_edit_plan', second['revision'], steps=[
        dict(tool='grade_clip', args=dict(clip_id=a, grade={'exposure': .2})),
        dict(tool='move_clip', args=dict(clip_id=b, to_s=5, asked=True))])
    fourth = call(desk, 'withdraw_edits', first['revision'], ids=[third['steps'][0]['edit_id']])
    assert fourth['withdrawn'] and all('changed_meanwhile' not in done for done in (first, second, third, fourth))


def test_what_bunnys_other_tools_change_is_hers_too(two):
    """She also has tools that know no revision; one of them may even call a timeline tool on its way."""
    from twobyteasr.app import bunny_tools
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    desk.window._bunny_bridge = desk.bridge

    def run(_window, _args):
        set_by_hand(desk, a, scale_x=.5)
        call(desk, 'set_clip_transform', desk.bridge.revision, clip_id=b, rotation=5)
        return '好了'
    turn = bunny_tools.TurnResult()
    bunny_tools._run_one(desk.window, bunny_tools.Tool('x', '', '', run), 'x', {}, None, True, turn)
    assert '成功' in turn.receipts[0]
    for clip in (a, b):
        assert 'changed_meanwhile' not in call(desk, 'set_clip_transform', rev, clip_id=clip, rotation=10)


def test_after_a_cut_of_its_own_the_ai_must_use_the_new_times(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    done = call(desk, 'cut_out', rev, start_s=4.5, end_s=5.5)
    refused(desk, 'camera_move', rev, 'stale_revision', start_s=8, end_s=9, zoom=1.2)
    call(desk, 'camera_move', done['revision'], start_s=8, end_s=9, zoom=1.2)


def test_a_cut_of_the_ais_keeps_what_it_has_not_read(two):
    """The user moved the second picture; the AI cuts before it without having read that."""
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    set_by_hand(desk, b, scale_x=.5)
    done = call(desk, 'cut_out', rev, start_s=4.5, end_s=5.5)
    line, = done['changed_meanwhile']
    assert '乙' in line and '大小' in line and '时间' not in line
    assert '大小' in refused(desk, 'grade_clip', done['revision'], clip_id=b, grade={'exposure': .2})


# ---------------------------------------------------------------- plans, lists, sheets

def test_a_plan_whose_later_steps_go_by_the_times_after_its_own_cut(two):
    desk, a, b = two  # noqa: F811
    rev = read(desk)
    set_by_hand(desk, a, scale_x=.5)
    steps = [dict(tool='cut_out', args=dict(start_s=4.5, end_s=5.5)),
             dict(tool='camera_move', args=dict(start_s=8, end_s=9, zoom=1.2))]
    assert len(call(desk, 'run_edit_plan', rev, steps=steps)['steps']) == 2
    desk.stack.undo()
    rev = read(desk)
    zoom_by_hand(desk, (6000, 1.), (6500, 1.5), (7000, 1.))
    said = refused(desk, 'run_edit_plan', rev, steps=[
        dict(tool='cut_out', args=dict(start_s=.1, end_s=.9)), dict(tool='camera_move', args=dict(start_s=5.4, end_s=6, zoom=1.1))])
    assert '第 2 步' in said


def test_an_edit_is_taken_back_whatever_the_user_did_elsewhere(two):
    desk, a, b = two  # noqa: F811
    done = call(desk, 'grade_clip', read(desk), clip_id=a, grade={'exposure': .2})
    set_by_hand(desk, b, scale_x=.5)
    back = call(desk, 'withdraw_edits', done['revision'], ids=[done['edit_id']])
    assert back['withdrawn'] == [done['edit_id']] and '乙' in back['changed_meanwhile'][0]


def sheet(start, end):
    return {'format': '2byteasr-cut/1', 'narration': {'drop': [{'vo_from': start, 'vo_to': end, 'why': '停顿'}]}}


def test_a_cut_sheet_goes_by_the_captions_and_the_recording(two):
    desk, a, _b = two  # noqa: F811
    rev = desk('get_cut_context')['revision']
    set_by_hand(desk, a, scale_x=.5)
    say_by_hand(desk, '2', '用户改过的话')
    desk.razor(10_500)
    done = call(desk, 'apply_cut_sheet', rev, sheet=sheet(10, 11), action='apply')
    assert done['applied'] and any('甲' in line for line in done['changed_meanwhile'])
    rev = desk('get_cut_context')['revision']
    time_by_hand(desk, '3', 6200, 7500)
    for action in ('preview', 'apply'):
        assert '第 3 句' in refused(desk, 'apply_cut_sheet', rev, sheet=sheet(9.6, 9.9), action=action)
    rev = desk('get_cut_context')['revision']
    desk.cut((9.6, 9.8))
    assert '录像' in refused(desk, 'apply_cut_sheet', rev, sheet=sheet(9.2, 9.5), action='apply')


def test_the_lists_can_be_read_a_stretch_at_a_time(two):
    desk, a, b = two  # noqa: F811
    for clip in (a, b):
        desk('grade_clip', clip_id=clip, grade={'exposure': .2}, )
    found = desk('list_edits', start_s=5, end_s=10)
    assert [row['start_s'] for row in found['edits']] == [6.] and [row['id'] for row in found['user_clips']] == [b]
    found = desk('get_cut_context', start_s=5, end_s=10)
    assert '第 3 句' in found['transcript'] and '第 1 句' not in found['transcript']
    assert '乙' in found['timeline'] and '甲' not in found['timeline'] and [row['id'] for row in found['user_clips']] == [b]
    assert len(desk('get_cut_context')['user_clips']) == 2
    with pytest.raises(BridgeError):
        desk('list_edits', start_s=5, end_s=5)


# ---------------------------------------------------------------- refused as before

def test_what_nobody_knows_and_a_drag_are_refused_as_before(two):
    desk, a, _b = two  # noqa: F811
    before = desk.bridge.revision - 1
    rev = read(desk)
    for unknown in (rev + 7, before, None, True, str(rev)):
        refused(desk, 'set_clip_transform', unknown, 'stale_revision', clip_id=a, rotation=10)
    with pytest.raises(BridgeError) as other:
        desk.bridge._production_call('grade_clip', dict(project_id='x', revision=rev, clip_id=a, grade={}))
    assert other.value.code == 'wrong_project'
    desk.window.studio_page.timeline._clip_drag = object()
    refused(desk, 'set_clip_transform', rev, 'busy', clip_id=a, rotation=10)
    desk.window.studio_page.timeline._clip_drag = None
    desk.bridge.settings['allow_edits'] = False
    refused(desk, 'set_clip_transform', rev, 'not_permitted', clip_id=a, rotation=10)


def test_only_the_last_sixteen_revisions_are_known(two):
    desk, a, _b = two  # noqa: F811
    first = read(desk)
    for _n in range(17):
        desk.stack.push(QUndoCommand('别的'))
        last = read(desk)
    refused(desk, 'set_clip_transform', first, 'stale_revision', clip_id=a, rotation=10)
    call(desk, 'set_clip_transform', last - 3, clip_id=a, rotation=10)


# ---------------------------------------------------------------- jobs: at the call and again when they write

def during(at, tool, change, **args):
    """The result of a job while which the user did ``change``."""
    from .test_w2e_object_mask_and_tracking import await_gui
    asked = at.call(tool, **args)
    change()
    found = lambda: at.bridge._production_call('get_job', {'job_id': asked['job_id']})  # noqa: E731
    await_gui(lambda: found()['status'] not in ('running', 'cancelling'), found, seconds=60)
    done = found()
    if done['status'] != 'completed':
        raise BridgeError(done['error']['code'], done['error']['message'])
    return done['result']


def test_sounds_are_placed_though_the_user_went_on_editing(film):  # noqa: F811
    from twobyteasr.app.bunny_mcp import verify_completion
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    at = film([-20, -20, -20, -20])
    stack = at.page.undo_stack

    def say():
        stack.push(SetCueFieldsCommand(at.project, 'c4', {'text': '用户改过的话'}, '改字'))

    def cut():
        stack.push(ripple_ranges_command(at.project, [(0, 500)]))
    at.call('inspect_timeline_layers')
    done = during(at, 'add_sounds', say, sounds=[dict(sound='hit', at_s=2)])
    assert done['sounds'][0]['at_s'] == 2 and '用户改过的话' in done['changed_meanwhile'][0]
    stack.push(SetCueFieldsCommand(at.project, 'c1', {'text': '再改一句'}, '改字'))       # before the app's own chat looks
    verify_completion(at.bridge, at.bridge._production.public_job(max(
        at.bridge._production.jobs.values(), key=lambda job: job['created_at'])))
    count, at_call = stack.count(), at.bridge.revision
    with pytest.raises(BridgeError) as caught:
        during(at, 'add_sounds', cut, sounds=[dict(sound='hit', at_s=4)])
    assert caught.value.code == 'changed_by_user' and stack.count() == count + 1
    with pytest.raises(BridgeError) as caught:                                              # known at the call already
        at.bridge._production_call('add_sounds', dict(project_id=at.project.project_id, revision=at_call,
                                                      sounds=[dict(sound='hit', at_s=4)]))
    assert caught.value.code == 'changed_by_user'


def test_a_shout_is_lowered_unless_the_user_changed_that_line(film):  # noqa: F811
    at = film([-20, -8, -20, -8, -20])
    stack = at.page.undo_stack

    def words(cue_id):
        stack.push(SetCueFieldsCommand(at.project, cue_id, {'text': '用户改过的话'}, '改字'))

    def louder():
        from twobyteasr.timeline.studio_media_commands import media_graph_command
        stack.push(clip_edit_command(at.project, at.project.video_tracks[0].id, 'split',
                                     clip_id=at.project.video_tracks[0].clips[0].id, time_ms=4000))
        words('c2')

        def change(working):
            max((clip for track in working.audio_tracks for clip in track.clips), key=lambda clip: clip.timeline_in_ms).gain_db = -6.
        stack.push(media_graph_command(at.project, '手改', change))
    at.call('inspect_timeline_layers')
    done = during(at, 'lower_loud_lines', louder)
    assert [row['cue_id'] for row in done['lowered']] == ['c2'] and done['lowered'][0]['text'] == '用户改过的话'
    row, = done['skipped']
    assert row['cue_id'] == 'c4' and '用户' in row['why']
    assert done['changed_meanwhile']
    rev = at.call('get_cut_context')['revision']
    words('c4')
    with pytest.raises(BridgeError) as caught:
        at.bridge._production_call('lower_loud_lines', dict(project_id=at.project.project_id, revision=rev, cue_ids=['c4']))
    assert caught.value.code == 'changed_by_user' and '用户改过的话' in str(caught.value)


def test_a_job_does_not_write_where_it_may_not_any_more(film):  # noqa: F811
    """The user locked the sound of the recording, or stored the film somewhere else, while it was measured."""
    at = film([-20, -8, -20])
    lane, count = at.project.audio_tracks[0], at.page.undo_stack.count()
    path = at.page.session.project_path

    def lock():
        lane.locked = True

    def elsewhere():
        at.page.session.project_path = str(at.folder/'别处'/'x.2byteasr')
    for change, code, tool, args in ((lock, 'locked', 'lower_loud_lines', {}),
                                     (elsewhere, 'stale_project', 'lower_loud_lines', {}),
                                     (elsewhere, 'stale_project', 'add_sounds', dict(sounds=[dict(sound='hit', at_s=2)]))):
        with pytest.raises(BridgeError) as caught:
            during(at, tool, change, **args)
        assert caught.value.code == code and at.page.undo_stack.count() == count
        lane.locked, at.page.session.project_path = False, path
    assert during(at, 'lower_loud_lines', lambda: None)['lowered']
