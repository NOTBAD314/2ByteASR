"""list_edits and withdraw_edits: the AI reads its own changes and takes one back (2026-12-22)."""
import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.timeline import edit_ledger
from twobyteasr.timeline.edit_ledger_commands import withdraw_command
from twobyteasr.timeline.studio_media_commands import media_graph_command

from .test_mcp_layer_tools import find, main_clip, mcp  # noqa: F401  (fixture)


def test_the_steps_begin_with_what_was_done_before():
    from twobyteasr.timeline.editing_guide import STEPS
    assert STEPS.index('`list_edits`') < STEPS.index('`get_cut_context`')
    assert 'vo_from、vo_to 是录像里的秒数' in STEPS and '不用写 shots' in STEPS and 'land="peak"' in STEPS


def test_the_ai_lists_and_takes_back_its_own_edit_without_a_grudge(mcp):  # noqa: F811
    page, _bridge, call = mcp
    _track, clip = main_clip(page)
    crop = call('set_clip_crop', clip_id=clip.id, left=10, why='挡住聊天框')
    fade = call('set_clip_transform', clip_id=clip.id, opacity=.5)
    found = call('list_edits')
    assert [(row['id'], row['what'], row['why']) for row in found['edits']] == [
        (crop['edit_id'], '裁剪画面', '挡住聊天框'), (fade['edit_id'], '调整位置和大小', '')]
    count = page.undo_stack.count()
    result = call('withdraw_edits', ids=[crop['edit_id']])
    assert result['withdrawn'] == [crop['edit_id']] and result['kept'] == [] and page.undo_stack.count() == count + 1
    assert 'crop' not in find(page, clip.id).effects and find(page, clip.id).transform.opacity == .5
    assert [row['state'] for row in call('list_edits')['edits']] == ['withdrawn', 'on']
    assert [row['id'] for row in call('list_edits', state='on')['edits']] == [fade['edit_id']]
    again = call('set_clip_crop', clip_id=clip.id, left=20)
    assert find(page, clip.id).effects['crop']['left'] == 20 and again['edit_id'] != crop['edit_id']


def test_what_the_person_changed_stays_until_they_ask(mcp):  # noqa: F811
    page, _bridge, call = mcp
    _track, clip = main_clip(page)
    fade = call('set_clip_transform', clip_id=clip.id, opacity=.5)
    page.undo_stack.push(media_graph_command(page.project, '手改', lambda working: setattr(
        next(c for t in working.video_tracks for c in t.clips if c.id == clip.id).transform, 'opacity', .8)))
    assert call('list_edits')['edits'][0]['changed_by_user'] == '透明度'
    count = page.undo_stack.count()
    result = call('withdraw_edits', ids=[fade['edit_id'], 'e99'])
    assert result['withdrawn'] == [] and not result['undoable'] and page.undo_stack.count() == count
    assert {row['id']: row['why'] for row in result['kept']} == {fade['edit_id']: '用户后来改过透明度', 'e99': '没有这一处'}
    assert find(page, clip.id).transform.opacity == .8
    assert call('withdraw_edits', ids=[fade['edit_id']], asked=True)['withdrawn'] == [fade['edit_id']]
    assert find(page, clip.id).transform.opacity == 1.


def test_what_the_person_deleted_is_not_on_the_timeline(mcp):  # noqa: F811
    page, _bridge, call = mcp
    made = call('create_adjustment_layer', start_s=.1, end_s=.5)
    assert call('list_edits')['edits'][0]['state'] == 'on'
    page.undo_stack.push(media_graph_command(page.project, '删除', lambda working: setattr(
        working, 'video_tracks', [track for track in working.video_tracks if track.id != made['track_id']])))
    row = call('list_edits')['edits'][0]
    assert row['state'] == 'deleted' and 'changed_by_user' not in row
    assert call('list_edits', state='on')['edits'] == [] and len(call('list_edits', state='deleted')['edits']) == 1


def test_a_cut_is_listed_where_it_is_after_a_later_cut_in_front_of_it(mcp):  # noqa: F811
    _page, _bridge, call = mcp

    def cut(*stretches):
        return call('apply_cut_sheet', action='apply', sheet={'format': '2byteasr-cut/1', 'narration': {'drop': [
            {'vo_from': start, 'vo_to': end, 'why': why} for start, end, why in stretches]}})

    def listed():
        return {row['why']: row['start_s'] for row in call('list_edits')['edits']}
    two = (.4, .5, '中间那段'), (.7, .8, '后面那段')
    cut(*two)                                               # both at once: the second joins two pieces the first moved
    assert listed() == {'中间那段': .4, '后面那段': pytest.approx(.6, abs=.002)}
    assert cut(*two, (.1, .3, '前面那段'))['warnings'] == []
    assert listed() == {'前面那段': .1, '中间那段': pytest.approx(.2, abs=.002), '后面那段': pytest.approx(.4, abs=.002)}


@pytest.mark.parametrize('cut, seen', [((.2, .4), (.2, .3)), ((.35, .4), (.3, .45)), ((.45, .6), (.3, .45)),
                                       ((.1, .2), (.2, .4)), ((.6, .7), (.3, .5))])
def test_a_move_is_listed_without_what_a_later_cut_took_from_it(mcp, cut, seen):  # noqa: F811
    _page, _bridge, call = mcp
    call('camera_move', start_s=.3, end_s=.5, zoom=1.3, why='看清楚')
    call('apply_cut_sheet', action='apply', sheet={'format': '2byteasr-cut/1', 'narration': {'drop': [
        {'vo_from': cut[0], 'vo_to': cut[1], 'why': '停顿'}]}})
    row = next(row for row in call('list_edits')['edits'] if row['why'] == '看清楚')
    assert (row['start_s'], row['end_s']) == pytest.approx(seen, abs=.002)


def test_a_transition_over_a_cut_is_listed_whole(mcp):  # noqa: F811
    _page, _bridge, call = mcp
    first = {'vo_from': .4, 'vo_to': .55, 'why': '停顿'}
    def cut(*drops):
        call('apply_cut_sheet', action='apply', sheet={'format': '2byteasr-cut/1', 'narration': {'drop': list(drops)}})
    def seen():
        row = next(row for row in call('list_edits')['edits'] if row['why'] == '换地方')
        return row['start_s'], row['end_s']
    cut(first)
    call('add_transition', at_s=.4, look='impact_push', duration_s=.2, why='换地方')  # .1 s on each side of the cut
    assert seen() == pytest.approx((.3, .5), abs=.002)
    cut(first, {'vo_from': .1, 'vo_to': .2, 'why': '停顿'})
    assert seen() == pytest.approx((.2, .4), abs=.002)


def test_what_the_person_withdrew_is_told(mcp):  # noqa: F811
    page, _bridge, call = mcp
    made = call('create_adjustment_layer', start_s=.1, end_s=.5)
    page.undo_stack.push(withdraw_command(page.project, [made['edit_id']])[0])
    assert call('list_edits')['edits'][0]['state'] == 'withdrawn'
    assert edit_ledger.read(page.project)['unwanted'][0]['what'] == '加调整图层'


def test_reading_needs_no_permission_to_change_and_writing_does(mcp):  # noqa: F811
    page, bridge, call = mcp
    _track, clip = main_clip(page)
    made = call('set_clip_crop', clip_id=clip.id, left=10)
    bridge.settings['allow_edits'] = False
    assert len(call('list_edits')['edits']) == 1
    with pytest.raises(BridgeError):
        call('withdraw_edits', ids=[made['edit_id']])
    bridge.settings['allow_edits'] = True
    for wrong in ({'ids': []}, {'ids': 'e1'}):
        with pytest.raises(BridgeError, match='list_edits'):
            call('withdraw_edits', **wrong)
    with pytest.raises(BridgeError, match='state'):
        call('list_edits', state='gone')
