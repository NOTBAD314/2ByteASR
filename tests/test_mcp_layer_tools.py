"""MCP layer tools: crop, transform, motion, adjustment layers, parents, looks and grades.

Each write is one undo step under the existing MCP edit permission and revision check; an edit
plan applies all of its steps as one undo step, or none of them.
"""
import asyncio

import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.timeline import parenting

from .studio_layers import planted, add_adjustment, studio


@pytest.fixture
def mcp(tmp_path, monkeypatch):
    from PySide6.QtCore import QObject
    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path / 'settings')
    with studio(tmp_path, monkeypatch) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()                                   # follows the undo stack from now on

        def call(method, **params):
            return bridge._production_call(method, dict(params, project_id=page.project.project_id,
                                                        revision=bridge.revision))
        yield page, bridge, call
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')


def main_clip(page):
    track = page.project.video_tracks[0]
    return track, track.clips[0]


def find(page, clip_id):
    """The clip as it is now: a write replaces the track list with copies."""
    return next(clip for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)


def test_the_new_tools_are_listed_beside_the_old_ones():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production_layers import LAYER_OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert LAYER_OPERATIONS <= set(tools) and len(LAYER_OPERATIONS) == 25
    assert {'inspect_timeline_layers', 'set_clip_crop', 'set_clip_transform', 'set_motion_modifier',
            'create_adjustment_layer', 'set_parent', 'clear_parent', 'bind_to_mask_anchor', 'list_looks_presets',
            'apply_looks_preset', 'configure_looks_toolchain', 'grade_clip', 'run_edit_plan',
            'camera_move', 'add_effect', 'add_transition', 'set_blend_mode', 'set_fade', 'split_clip', 'trim_clip',
            'move_clip', 'delete_clip', 'cut_out', 'set_clip_speed', 'place_code_clip'} == LAYER_OPERATIONS
    assert tools['inspect_timeline_layers'].annotations.read_only_hint
    assert not tools['run_edit_plan'].annotations.read_only_hint
    assert {'project_id', 'revision', 'steps'} <= set(tools['run_edit_plan'].input_schema['properties'])


def test_inspect_shows_the_whole_layer_stack_without_changing_anything(mcp):
    page, bridge, call = mcp
    adjustment_track, adjustment = add_adjustment(page)
    track, clip = main_clip(page)
    clip.effects = dict(clip.effects, crop=dict(left=10., right=0., top=0., bottom=0., feather=0., zoom_to_fill=False),
                        video_keyframes={'position_x': [[0, .3, 'linear'], [500, .7, 'linear']]})
    stack = page.undo_stack.count()
    found = call('inspect_timeline_layers')
    assert page.undo_stack.count() == stack
    layers = {layer['clip_id']: layer for lane in found['video_tracks'] for layer in lane['clips']}
    main, extra = layers[clip.id], layers[adjustment.id]
    assert main['kind'] == 'video' and extra['kind'] == 'adjustment'
    assert main['crop']['left'] == 10. and main['keyframes']['position_x'][1] == [.5, .7, 'linear']
    assert main['transform']['scale_x'] == 1. and main['start_s'] == 0.
    assert found['project_id'] == page.project.project_id and found['revision'] == bridge.revision
    assert [cue['cue_id'] for cue in found['captions']] == ['cue']
    planted(page)


def test_writes_are_one_undo_step_each_and_check_permission_and_revision(mcp):
    page, bridge, call = mcp
    track, clip = main_clip(page)
    clip_id = clip.id
    count = page.undo_stack.count()
    result = call('set_clip_crop', track_id=track.id, clip_id=clip.id, left=12.5, bottom=8, feather=4)
    assert find(page, clip_id).effects['crop'] == dict(left=12.5, right=0., top=0., bottom=8., feather=4., zoom_to_fill=False)
    assert page.undo_stack.count() == count + 1 and result['undoable'] and result['revision'] == bridge.revision
    call('set_clip_transform', track_id=track.id, clip_id=clip.id, position_x=.4, scale_x=.5, scale_y=.5, rotation=15)
    assert (find(page, clip_id).transform.position_x, find(page, clip_id).transform.scale_x, find(page, clip_id).transform.rotation) == (.4, .5, 15.)
    call('set_clip_transform', track_id=track.id, clip_id=clip.id, at_s=.5, position_y=.2)
    assert find(page, clip_id).effects['video_keyframes']['position_y'] == [[500, .2, 'linear']]
    with pytest.raises(BridgeError, match='关键帧'):
        call('set_clip_transform', track_id=track.id, clip_id=clip.id, position_y=.3)
    call('set_motion_modifier', track_id=track.id, clip_id=clip.id, group='rotation', kind='wiggle',
         params={'amplitude': 5, 'frequency': 3})
    assert find(page, clip_id).effects['video_keyframe_modifiers']['rotation'] == dict(kind='wiggle', amplitude=5., frequency=3., octaves=1, seed=0)
    assert page.undo_stack.count() == count + 4
    page.undo_stack.undo()
    assert 'video_keyframe_modifiers' not in find(page, clip_id).effects
    # the revision guard, the edit permission and unknown values
    for revision, code in ((bridge.revision - 1, 'changed_by_user'), (bridge.revision + 1, 'stale_revision')):
        with pytest.raises(BridgeError) as stale:               # the undo above was the user's; nobody gave the other one
            bridge._production_call('set_clip_crop', dict(project_id=page.project.project_id, revision=revision,
                                                          track_id=track.id, clip_id=clip.id, left=1))
        assert stale.value.code == code
    with pytest.raises(BridgeError) as unknown:
        call('set_motion_modifier', track_id=track.id, clip_id=clip.id, group='rotation', kind='wobble')
    assert unknown.value.code == 'bad_params'
    bridge.settings['allow_edits'] = False
    with pytest.raises(BridgeError) as refused:
        call('set_clip_crop', track_id=track.id, clip_id=clip.id, left=1)
    assert refused.value.code == 'not_permitted'
    assert call('inspect_timeline_layers')['video_tracks']                      # reading still works


def test_adjustment_layers_parents_and_mask_anchors(mcp):
    page, bridge, call = mcp
    track, clip = main_clip(page)
    clip_id = clip.id
    count = page.undo_stack.count()
    made = call('create_adjustment_layer', start_s=0, end_s=.8, affect_below=False, edge_mode='mirror',
                shutter_angle=180, transform={'scale_x': .5, 'scale_y': .5})
    control = find(page, made['clip_id'])
    assert page.undo_stack.count() == count + 1
    assert find(page, control.id).effects['affectBelow'] is False and find(page, control.id).effects['adjustmentTransform'] == dict(edge_mode='mirror', shutter_angle=180.)
    assert find(page, control.id).transform.scale_x == .5 and control.timeline_out_ms == 800
    call('set_parent', track_id=track.id, clip_id=clip.id, parent_clip_id=control.id)
    assert find(page, clip_id).effects[parenting.KEY]['clip_id'] == control.id
    with pytest.raises(BridgeError, match='循环'):
        call('set_parent', track_id=made['track_id'], clip_id=control.id, parent_clip_id=clip.id)
    call('set_parent', cue_ids=['cue'], parent_clip_id=control.id)
    from twobyteasr.caption_style import caption_parents
    assert caption_parents.ref_of(page.project, 'cue')['clip_id'] == control.id
    tree = call('inspect_timeline_layers')['parents']
    assert tree[control.id] == {'clips': [clip.id], 'captions': ['cue']}
    call('clear_parent', track_id=track.id, clip_id=clip.id)
    assert parenting.KEY not in find(page, clip_id).effects
    from .test_parenting import mask
    find(page, clip_id).effects = dict(find(page, clip_id).effects, object_masks=[mask([(0, [.2, .2, .4, .6]), (900, [.5, .2, .7, .6])], 'm1')])
    call('bind_to_mask_anchor', cue_ids=['cue'], mask_clip_id=clip.id, mask_id='m1')
    anchor = caption_parents.ref_of(page.project, 'cue')
    assert (anchor['kind'], anchor['clip_id'], anchor['mask_id']) == ('mask_anchor', clip.id, 'm1')
    assert page.undo_stack.count() == count + 5          # five writes; the refused cycle added nothing
    planted(page)


def test_looks_and_grades(mcp):
    page, bridge, call = mcp
    track, clip = main_clip(page)
    clip_id = clip.id
    presets = call('list_looks_presets')['presets']
    assert len(presets) >= 30 and {'id', 'name', 'category', 'tools'} <= set(presets[0])
    assert {stage['id'] for stage in call('list_looks_presets')['stages']} == {'subject', 'matte', 'lens', 'camera', 'post'}
    call('apply_looks_preset', track_id=track.id, clip_id=clip.id, preset_id='teal-orange', strength=.6)
    assert find(page, clip_id).effects['looksV1']['preset'] == 'teal-orange' and find(page, clip_id).effects['looksV1']['strength'] == .6
    call('configure_looks_toolchain', track_id=track.id, clip_id=clip.id, tools={'grain': {'amount': .5}})
    assert find(page, clip_id).effects['looksV1']['tools']['grain'] == {'amount': .5} and 'preset' not in find(page, clip_id).effects['looksV1']
    count = page.undo_stack.count()
    with pytest.raises(BridgeError) as bad:
        call('configure_looks_toolchain', track_id=track.id, clip_id=clip.id, tools={'sparkle': {}})
    assert bad.value.code == 'bad_params' and page.undo_stack.count() == count
    call('configure_looks_toolchain', track_id=track.id, clip_id=clip.id, tools={'grain': None}, strength=.9)
    assert 'grain' not in find(page, clip_id).effects['looksV1']['tools'] and find(page, clip_id).effects['looksV1']['strength'] == .9
    call('grade_clip', track_id=track.id, clip_id=clip.id, grade={'exposure': .3, 'gain': [1.1, 1., .9]})
    assert find(page, clip_id).effects['colorGradeV1'] == {'version': 1, 'exposure': .3, 'gain': [1.1, 1., .9]}
    call('grade_clip', track_id=track.id, clip_id=clip.id, grade={})
    assert 'colorGradeV1' not in find(page, clip_id).effects


def test_an_edit_plan_is_one_step_or_nothing(mcp):
    page, bridge, call = mcp
    track, clip = main_clip(page)
    clip_id = clip.id
    count = page.undo_stack.count()
    before = (dict(find(page, clip_id).effects), find(page, clip_id).transform.scale_x, len(page.project.video_tracks))
    with pytest.raises(BridgeError) as failed:
        call('run_edit_plan', label='三步', steps=[
            {'tool': 'set_clip_crop', 'args': {'track_id': track.id, 'clip_id': clip.id, 'left': 20}},
            {'tool': 'create_adjustment_layer', 'args': {'start_s': 0, 'end_s': .5, 'affect_below': False}},
            {'tool': 'apply_looks_preset', 'args': {'track_id': track.id, 'clip_id': clip.id, 'preset_id': 'no-such-look'}}])
    assert failed.value.code == 'plan_failed' and '第 3 步' in str(failed.value)
    assert (dict(find(page, clip_id).effects), find(page, clip_id).transform.scale_x, len(page.project.video_tracks)) == before
    assert page.undo_stack.count() == count and not page.undo_stack.canRedo()
    done = call('run_edit_plan', label='AI 编排', steps=[
        {'tool': 'create_adjustment_layer', 'args': {'start_s': 0, 'end_s': .9, 'affect_below': False}},
        {'tool': 'set_parent', 'args': {'track_id': track.id, 'clip_id': clip.id, 'parent_clip_id': '@1'}},
        {'tool': 'set_clip_transform', 'args': {'track_id': '@1', 'clip_id': '@1', 'rotation': 20}},
        {'tool': 'apply_looks_preset', 'args': {'track_id': track.id, 'clip_id': clip.id, 'preset_id': 'noir'}},
        {'tool': 'set_motion_modifier', 'args': {'track_id': track.id, 'clip_id': clip.id, 'group': 'position', 'kind': 'wiggle'}}])
    control = find(page, done['steps'][0]['clip_id'])
    assert page.undo_stack.count() == count + 1 and page.undo_stack.undoText() == 'AI 编排'
    assert find(page, clip_id).effects[parenting.KEY]['clip_id'] == control.id and find(page, control.id).transform.rotation == 20.
    assert find(page, clip_id).effects['looksV1']['preset'] == 'noir' and len(done['steps']) == 5
    page.undo_stack.undo()
    assert control.id not in {item.id for lane in page.project.video_tracks for item in lane.clips}
    assert 'looksV1' not in find(page, clip_id).effects and parenting.KEY not in find(page, clip_id).effects
    with pytest.raises(BridgeError) as nested:
        call('run_edit_plan', steps=[{'tool': 'inspect_timeline_layers', 'args': {}}])
    assert nested.value.code == 'bad_params'


def test_a_plan_changes_the_project_once(mcp):
    """Its steps are worked out on a copy: thirty commands would hold up the window for seconds on a long film."""
    page, bridge, call = mcp
    _track, clip = main_clip(page)
    changes, revision = [], bridge.revision
    page.undo_stack.indexChanged.connect(changes.append)
    call('run_edit_plan', label='三步', steps=[
        {'tool': 'add_effect', 'args': {'effect': 'mono', 'start_s': 0, 'end_s': .5}},
        {'tool': 'camera_move', 'args': {'start_s': .1, 'end_s': .4, 'zoom': 1.3}},
        {'tool': 'set_clip_crop', 'args': {'clip_id': clip.id, 'left': 10}}])
    command = page.undo_stack.command(page.undo_stack.count() - 1)
    assert command.childCount() == 0 and command.text() == '三步' and len(changes) == 1 and bridge.revision == revision + 1
    page.undo_stack.indexChanged.disconnect(changes.append)


def test_a_layer_on_an_empty_main_track_is_in_the_edit_too(mcp):
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    page, _bridge, call = mcp
    page.undo_stack.push(ripple_ranges_command(page.project, [(0, 1000)]))
    assert not page.project.video_tracks[0].clips
    made = call('create_adjustment_layer', start_s=0, end_s=.5)
    assert [item.id for item in sequence_of(page.project).segments] == [made['clip_id']] == [
        item.id for item in page.project.video_tracks[0].clips]
    page.undo_stack.undo()
    assert not sequence_of(page.project).segments and not page.project.video_tracks[0].clips


def test_a_step_that_fails_on_the_project_leaves_nothing(mcp, monkeypatch):
    """What captions follow is not in the media graph, so such a plan runs step by step on the project: when that fails
    halfway the first step must be undone, not only forgotten."""
    from twobyteasr.local_mcp import production_layers
    page, _bridge, call = mcp
    _track, clip = main_clip(page)
    before, count = dict(clip.effects), page.undo_stack.count()

    def fails_for_real(self, clip_id):
        if getattr(self.push, '__self__', None) is page.undo_stack:
            raise ValueError('磁盘满了')
        return dict(clip_id=clip_id)
    monkeypatch.setattr(production_layers._Run, 'grade_clip', fails_for_real)
    with pytest.raises(BridgeError, match='磁盘满了'):
        call('run_edit_plan', steps=[{'tool': 'set_clip_crop', 'args': {'clip_id': clip.id, 'left': 10}},
                                     {'tool': 'set_parent', 'args': {'parent_clip_id': clip.id, 'cue_ids': ['cue']}},
                                     {'tool': 'grade_clip', 'args': {'clip_id': clip.id}}])
    assert find(page, clip.id).effects == before
    assert page.undo_stack.count() == count and not page.undo_stack.canRedo()


def test_a_clip_being_dragged_lands_where_the_person_drops_it(mcp):
    """A new track of effects on top would move the lanes under a pointer that stands still."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
    page, _bridge, call = mcp

    def over(working):
        lane = create_video_track(working, '贴图')
        add_video_clip(working, lane.id, working.media_pool[0].asset_id, timeline_in_ms=100, source_in_ms=0, source_out_ms=300,
                       audio_enabled=False)
    page.undo_stack.push(media_graph_command(page.project, '手', over))
    page._ensure_timeline_lane_space()
    QApplication.processEvents()
    timeline, lane = page.timeline, page.project.video_tracks[-1]
    lane_id, clip_id, was = lane.id, lane.clips[0].id, lane.clips[0].timeline_in_ms
    middle = timeline._media_clip_rect('video', lane.id, clip_id).center()
    here, count = QPoint(round(middle.x()), round(middle.y())), page.undo_stack.count()
    QTest.mousePress(timeline, Qt.LeftButton, pos=here)
    for step in range(1, 12):
        QTest.mouseMove(timeline, here + QPoint(step*6, 0))
        QApplication.processEvents()
    assert timeline._clip_drag
    effect = dict(effect='impact_shake', start_s=.5, end_s=.8)
    sheet = {'format': '2byteasr-cut/1', 'narration': {'drop': [{'vo_from': .1, 'vo_to': .2, 'why': '停顿'}]}}
    for tool, args in (('add_effect', effect), ('apply_cut_sheet', dict(sheet=sheet, action='apply')),
                       ('add_sounds', dict(sounds=[dict(sound='flip', at_s=.2)])), ('withdraw_edits', dict(ids=['e1']))):
        with pytest.raises(BridgeError, match='拖动') as busy:
            call(tool, **args)
        assert busy.value.code == 'busy' and page.undo_stack.count() == count and timeline._clip_drag
    QTest.mouseRelease(timeline, Qt.LeftButton, pos=here + QPoint(66, 0))
    QApplication.processEvents()
    lane = next(track for track in page.project.video_tracks if track.id == lane_id)
    assert [clip.id for clip in lane.clips] == [clip_id] and lane.clips[0].timeline_in_ms > was
    call('add_effect', **effect)
    assert [track.name for track in page.project.video_tracks][1:] == ['贴图', 'AI 效果']


def test_every_step_is_on_the_list_of_the_ais_edits(mcp):
    from twobyteasr.timeline import edit_ledger
    page, _bridge, call = mcp
    _track, clip = main_clip(page)
    done = call('run_edit_plan', steps=[
        {'tool': 'set_clip_crop', 'args': {'clip_id': clip.id, 'left': 10, 'why': '挡住聊天框'}},
        {'tool': 'create_adjustment_layer', 'args': {'start_s': .1, 'end_s': .5}},
        {'tool': 'set_parent', 'args': {'parent_clip_id': '@2', 'cue_ids': ['cue']}}])
    rows = {row['id']: row for row in edit_ledger.rows(page.project)}
    assert [rows[step['edit_id']]['what'] for step in done['steps']] == ['裁剪画面', '加调整图层', '绑定跟随']
    assert rows[done['steps'][0]['edit_id']]['why'] == '挡住聊天框'
    assert rows[done['steps'][2]['edit_id']]['state'] == 'fixed'            # what captions follow: only Ctrl+Z
    page.undo_stack.undo()
    assert edit_ledger.rows(page.project) == []


def test_a_wrong_argument_in_a_plan_is_named(mcp):
    page, _bridge, call = mcp
    _track, clip = main_clip(page)
    with pytest.raises(BridgeError, match='没有参数 zoom；可用的参数：clip_id'):
        call('run_edit_plan', steps=[{'tool': 'set_clip_crop', 'args': {'clip_id': clip.id, 'zoom': 2}}])


def test_edits_of_a_newer_version_are_not_touched(mcp):
    from twobyteasr.timeline import edit_ledger
    page, _bridge, call = mcp
    page.project.studio_state[edit_ledger.KEY] = {'v': 99}
    _track, clip = main_clip(page)
    with pytest.raises(BridgeError, match='更新版本'):
        call('set_clip_crop', clip_id=clip.id, left=10)
    assert page.project.studio_state[edit_ledger.KEY] == {'v': 99}
    planted(page)


def test_an_autosave_does_not_make_a_job_stale(mcp):
    """Scrolling, zooming and the autosave's view fields are not the film; a changed clip is."""
    from twobyteasr.local_mcp.production import VIEW
    page, bridge, call = mcp
    _track, clip = main_clip(page)
    call('set_clip_crop', clip_id=clip.id, left=10)
    service = bridge._production
    ticket = service.snapshot(page, page.project)
    page.timeline.set_playhead(500) if hasattr(page.timeline, 'set_playhead') else None
    page._capture_studio_state()
    assert set(page._live_view_fields()) == VIEW and 'layout' in page.project.studio_state
    service.check_snapshot(ticket)
    find(page, clip.id).transform.opacity = .5
    with pytest.raises(BridgeError, match='已变化'):
        service.check_snapshot(ticket)
    planted(page)
