"""Ways round a lock that do not name what is locked (2026-12-23): every tool that writes the timeline, what carries or
cuts out a locked picture from elsewhere, and a lock on an edit the list no longer keeps in detail."""
import inspect
import json

import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.local_mcp.production import OPERATIONS, production_service_type
from twobyteasr.local_mcp.production_layers import WRITES
from twobyteasr.timeline import ai_review as ar, ai_review_commands as arc, edit_ledger as el

from .test_ai_review import move, push
from .test_mcp_clips import desk, everything  # noqa: F401  (desk is a fixture)
from .test_mcp_effects import movie, still  # noqa: F401  (movie is a fixture)
from .test_mcp_notes import lock, refusal
from .test_mcp_together import set_by_hand

SMALL = dict(scale_x=.3, scale_y=.3)
# Tools whose handler takes no revision, so that ``dispatch`` puts no guard round them: they write no open project, or
# (``revise_huazi``) only a plan the person agrees to first.
WITHOUT = {'get_editing_guide', 'open_project', 'create_media_project', 'get_job', 'cancel_job', 'get_huazi_preview',
           'revise_huazi', 'puppet_get_structure', 'puppet_get_bounds', 'puppet_observe_snapshot', 'puppet_list_layers',
           'puppet_render_preview_strip', 'puppet_get_capabilities', 'draw_code_clip'}
# Reads that take one if they are given it.
READS = {'get_cut_context', 'find_footage', 'inspect_timeline_layers', 'list_looks_presets', 'list_sounds', 'list_effects',
         'list_edits', 'list_notes', 'read_code_clip', 'look_at_timeline', 'render_preview'}


def test_a_new_tool_that_writes_goes_through_the_guard():
    """``dispatch`` looks at the locks for every call that comes with a revision. A tool that writes must ask for one."""
    service, loose = production_service_type(), set()
    for name in OPERATIONS:
        found = inspect.signature(getattr(service, 'op_' + name)).parameters.get('revision')
        if found is None or found.default is not inspect.Parameter.empty:
            loose.add(name)
    assert loose <= WITHOUT | READS, sorted(loose - WITHOUT - READS)


def test_every_timeline_tool_meets_the_lock(desk, tmp_path):  # noqa: F811
    """A camera move, a layer of the AI's and a sound are locked; each tool is asked for something that changes one."""
    from .test_parenting import mask
    whole = desk.main.clips[0].id
    lock(desk, move(desk))                                                          # 1.0-2.2 s
    refusal(desk, lambda: desk('set_clip_speed', clip_id=whole, speed=2, asked=True))
    layer = desk.layer(3, 4)
    lock(desk, desk.last()['id'])
    music = desk.sound(5000, 3000)
    lock(desk, desk('move_clip', clip_id=music, to_s=5.5, asked=True)['edit_id'])               # 5.5-8.5 s
    lead = still(desk, tmp_path/'远.png', (64, 64), 10_000, 1500, **SMALL)
    desk.by_hand(lambda working: next(clip for track in working.video_tracks for clip in track.clips if clip.id == lead)
                 .effects.update(object_masks=[mask([(0, [.2, .2, .4, .6]), (900, [.5, .2, .7, .6])], 'm1')]))
    lock(desk, desk('set_clip_transform', clip_id=lead, rotation=5)['edit_id'])     # 10.0-11.5 s
    ways = {
        'set_clip_crop': dict(clip_id=whole, left=10), 'set_clip_transform': dict(clip_id=whole, position_x=.6),
        'set_motion_modifier': dict(clip_id=whole, group='rotation', kind='wiggle'),
        'create_adjustment_layer': dict(start_s=3.2, end_s=3.6), 'set_parent': dict(clip_id=layer, parent_clip_id=lead),
        'bind_to_mask_anchor': dict(clip_id=layer, mask_clip_id=lead, mask_id='m1'),
        'apply_looks_preset': dict(clip_id=whole, preset_id='teal-orange'),
        'configure_looks_toolchain': dict(clip_id=whole, tools={'grain': {'amount': .5}}),
        'grade_clip': dict(clip_id=whole, grade={'exposure': .3}), 'set_blend_mode': dict(clip_id=lead, mode='screen', asked=True),
        'set_fade': dict(clip_id=music, in_s=.5, asked=True), 'camera_move': dict(start_s=1.8, end_s=2.4, zoom=1.5, asked=True),
        'add_effect': dict(effect='impact_shake', start_s=3.5, end_s=3.9, asked=True),
        'trim_clip': dict(clip_id=layer, end_s=3.5, asked=True), 'move_clip': dict(clip_id=music, to_s=6, asked=True),
        'delete_clip': dict(clip_id=music, asked=True), 'cut_out': dict(start_s=.5, end_s=3.5, asked=True)}
    # ``set_clip_speed``: above; ``clear_parent``: below; ``place_code_clip``: ``test_mcp_notes``; a cut or a seam alone shows the same film
    assert WRITES - ways.keys() == {'set_clip_speed', 'clear_parent', 'place_code_clip', 'split_clip', 'add_transition'}, 'a new tool needs a way here'
    before, let_by = everything(desk.project), []
    for tool, args in ways.items():
        for name, values in ((tool, args), ('run_edit_plan', dict(steps=[dict(tool=tool, args=args)]))):
            try:
                desk(name, **values)
            except BridgeError as error:
                if error.code == 'locked_by_user':
                    continue
                let_by.append((tool, error.code, str(error)))
            else:
                let_by.append((tool, 'written'))
                desk.stack.undo()
    assert not let_by and everything(desk.project) == before
    assert len(ar.locked(desk.project)) == 4


def test_what_carries_a_locked_picture_is_held_where_it_is_not_seen(desk, tmp_path):  # noqa: F811
    """A picture that follows another one moves with it also after that one has ended."""
    lead = still(desk, tmp_path/'甲.png', (64, 64), 1000, 2000, **SMALL)
    child, other = (still(desk, tmp_path/f'{name}.png', (64, 64), 6000, **SMALL) for name in '乙丙')
    lock(desk, desk('set_parent', clip_id=child, parent_clip_id=lead)['edit_id'])
    refusal(desk, lambda: desk('set_clip_transform', clip_id=lead, position_x=.8), '6.0–9.0 秒')
    set_by_hand(desk, lead, position_x=.6)                                          # the person may; now it hangs on it
    for tool, args in (('set_clip_transform', dict(clip_id=lead, position_x=.8)), ('delete_clip', dict(clip_id=lead, asked=True)),
                       ('set_clip_transform', dict(clip_id=lead, fit_mode='cover')),               # a square one: it grows
                       ('clear_parent', dict(clip_id=child))):
        refusal(desk, lambda: desk(tool, **args), '6.0–9.0 秒')
    refusal(desk, lambda: desk('run_edit_plan', steps=[dict(tool='set_clip_transform', args=dict(clip_id=lead, scale_x=.6))]), '6.0–9.0 秒')
    assert desk('set_clip_transform', clip_id=lead, opacity=.5)                     # that is not handed on
    assert desk('cut_out', start_s=4, end_s=5)                                      # both stay as they are to each other
    row, = ar.stretches(desk.project)
    assert (row['start_ms'], row['end_ms']) == (5000, 8000) and desk.when(other) == (5000, 8000)


@pytest.mark.parametrize('on', ['a picture', 'the recording'])
def test_a_tracked_path_is_not_solved_for_a_write_elsewhere(desk, tmp_path, monkeypatch, on):  # noqa: F811
    """It has a key for each frame: solving a long one at every write held the window up."""
    from .test_parenting import mask
    lead, child = (still(desk, tmp_path/f'{name}.png', (64, 64), 6000, **SMALL) for name in '甲乙')
    lead = lead if on == 'a picture' else desk.main.clips[0].id
    path = mask([(at, [.2 + at/50_000, .2, .4 + at/50_000, .6]) for at in range(0, 10_000, 40)], 'm1')
    desk.by_hand(lambda working: next(clip for track in working.video_tracks for clip in track.clips if clip.id == lead)
                 .effects.update(object_masks=[path]))
    lock(desk, desk('bind_to_mask_anchor', clip_id=child, mask_clip_id=lead, mask_id='m1')['edit_id'])
    solved, solve = [], ar.carry_in_space
    monkeypatch.setattr(ar, 'carry_in_space', lambda *args: solved.append(args) or solve(*args))
    assert desk('add_effect', effect='impact_shake', start_s=1, end_s=1.5) and not solved
    if on == 'a picture':
        assert desk('cut_out', start_s=4, end_s=5) and desk.when(child) == (5000, 8000) and not solved     # both move by as much
    else:
        assert move(desk, 2.) and len(solved) < 200                                 # its clip changed, not its path: 75 keys here


def test_a_hidden_picture_that_cuts_out_a_locked_one_is_held(desk, tmp_path):  # noqa: F811
    shape, shown = (still(desk, tmp_path/f'{name}.png', (64, 64), 6000, **SMALL) for name in '甲乙')

    def matte(working):
        for track in working.video_tracks:
            for clip in track.clips:
                if clip.id == shape:
                    clip.enabled = False                                            # a hidden one still serves
                    clip.effects['matteSource'] = dict(v=1, id='t', show=False)
                if clip.id == shown:
                    clip.effects['trackMatte'] = dict(v=1, source='t', use='alpha', invert=False)
    desk.by_hand(matte)
    lock(desk, desk('set_clip_transform', clip_id=shown, rotation=10)['edit_id'])
    refusal(desk, lambda: desk('set_clip_transform', clip_id=shape, position_x=.8), '6.0–9.0 秒')
    refusal(desk, lambda: desk('delete_clip', clip_id=shape, asked=True), '6.0–9.0 秒')


def test_a_hidden_track_is_no_way_to_take_a_locked_picture_off_or_put_one_over_it(desk, tmp_path):  # noqa: F811
    card, other = (still(desk, tmp_path/f'{name}.png', (64, 64), 6000, **SMALL) for name in '甲乙')
    tracks = {}

    def hide(working):
        from twobyteasr.timeline.studio_media_pool import create_video_track
        for name in ('空的', '藏着'):
            tracks[name] = create_video_track(working, name).id
        next(track for track in working.video_tracks if any(clip.id == other for clip in track.clips)).enabled = False
        next(track for track in working.video_tracks if track.id == tracks['藏着']).enabled = False
    desk.by_hand(hide)
    lock(desk, desk('set_clip_transform', clip_id=card, rotation=10)['edit_id'])
    refusal(desk, lambda: desk('move_clip', clip_id=card, track_id=tracks['藏着'], asked=True), '6.0–9.0 秒')
    refusal(desk, lambda: desk('move_clip', clip_id=other, track_id=tracks['空的'], asked=True), '6.0–9.0 秒')


@pytest.mark.parametrize('how', ['cut', 'many'])
def test_a_lock_outlasts_the_details_of_its_edit(desk, monkeypatch, how):  # noqa: F811
    """The list drops what an edit wrote when a cut goes over it, and that of old ones when there are too many."""
    music = desk.sound(500, 9000)
    edit = desk('trim_clip', clip_id=music, end_s=9, asked=True)['edit_id']
    lock(desk, edit)
    if how == 'cut':
        desk('cut_out', start_s=7.6, end_s=7.9)                                     # allowed: the music stops that much earlier
    else:
        monkeypatch.setattr(el, 'MOST_CHANGES', 2)
        for at in (1, 4, 7):
            move(desk, at)
    refusal(desk, lambda: desk('delete_clip', clip_id=music, asked=True), '0.5–')
    refusal(desk, lambda: desk('set_fade', clip_id=music, in_s=1, asked=True), '0.5–')
    assert ar.locked(desk.project) == {edit}


def test_a_muted_track_is_no_way_to_silence_a_locked_sound(desk):  # noqa: F811
    """A picture takes its sound along to a track whose sound is muted or turned down, and 兔白 can press the mute button."""
    music, film = desk.sound(500, 9000), desk.main.clips[0].id
    lock(desk, desk('trim_clip', clip_id=music, end_s=9, asked=True)['edit_id'])
    guard, was, project = ar.Guard(desk.project), el.capture(desk.project), desk.project

    def heard():
        return not guard.broken(project), ar._same_line(was, (0, 2000), el.capture(project), (0, 2000), film)
    lane = next(track for track in project.audio_tracks if any(clip.id == music for clip in track.clips))
    assert heard() == (True, True)
    lane.muted = True
    assert heard() == (False, True)
    lane.muted, desk.main.muted = False, True
    assert heard() == (True, False)
    desk.main.muted = False
    project.studio_state['audio_track_gain_db'] = {track.id: -60. for track in (lane, desk.main)}
    assert heard()[0] is False
    del project.studio_state['audio_track_gain_db']
    assert heard() == (True, True)


def test_only_the_person_unlocks_and_the_answer_is_what_is_there(desk):  # noqa: F811
    edit = move(desk)
    lock(desk, edit)
    assert not any('lock' in name.split('_') or 'unlock' in name for name in OPERATIONS)
    kept = desk('withdraw_edits', ids=[edit])
    assert not kept.get('withdrawn') and edit in json.dumps(kept, ensure_ascii=False)
    stale = desk.bridge.revision
    done = desk('camera_move', start_s=6, end_s=7, zoom=1.2)
    assert done['revision'] == desk.bridge.revision > stale
    assert any(row['id'] == done['edit_id'] and row['state'] == 'on' for row in desk.rows())
    push(desk, arc.note_command(desk.project, 0, '用户又写了一句'))
    with pytest.raises(BridgeError) as caught:                                      # one that does not compare by itself
        desk.bridge._production_call('set_caption_style', dict(project_id=desk.project.project_id, revision=stale, style=dict(font_size=40)))
    assert caught.value.code == 'stale_revision'
