"""Batch actions on the real Rust history and the persistent caption tree."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from tests.test_unified_native_lifecycle import shell  # noqa: F401
from twobyteasr.local_mcp.production import ProductionCore
from twobyteasr.local_mcp.production_layers import LayerOperations
from twobyteasr.local_mcp.revision_book import Seen
from twobyteasr.projects.document_read import read_cues
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand, delete_cues_command
from twobyteasr.timeline.studio_media_commands import MediaGraphCommand


class Service(LayerOperations):
    refuse_clashes = staticmethod(ProductionCore.refuse_clashes)


def apply(page, plan, seen=None):
    page.session = SimpleNamespace(project=page.project, project_path=None)
    return Service()._layer_steps(page, page.project, 'test', plan,
                                  seen or Seen(page.project.project_id, 0, {}), numbered=True)


def test_grouped_cut_reaches_writer_once_and_keeps_each_receipt(shell, monkeypatch):
    from twobyteasr.timeline import studio_clip_edit

    page, core = shell
    old = core.client.request('studio_snapshot')
    calls = []
    cut = studio_clip_edit.ripple_ranges_command

    def record(project, ranges, **options):
        calls.append(list(ranges))
        return cut(project, ranges, **options)

    monkeypatch.setattr(studio_clip_edit, 'ripple_ranges_command', record)
    result = apply(page, [('cut_out', dict(start_s=a, end_s=a+.8, why=f'why {a}')) for a in (68, 64, 60)])
    assert calls == [[(60000, 60800), (64000, 64800), (68000, 68800)]]
    assert [item['film_s'] for item in result] == [99.2, 98.4, 97.6]
    assert [item['captions_removed'] for item in result] == [['c10'], ['c5'], ['c0']]
    assert len({item['edit_id'] for item in result}) == 3
    assert len(read_cues(page.project)) == 47
    assert page.undo_stack.count() == 1
    new = core.client.request('studio_snapshot')
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot') == old
    page.undo_stack.redo()
    assert core.client.request('studio_snapshot') == new


def test_plan_failure_stays_atomic_including_redo_branch(shell):
    from twobyteasr.local_mcp.production_layers import BridgeError
    page, core = shell
    page.undo_stack.push(BatchReplaceTextCommand(page.project, {'c3': 'mine'}))
    page.undo_stack.undo()
    before = core.client.request('studio_snapshot')
    with pytest.raises(BridgeError, match='第 2 步'):
        apply(page, [('cut_out', dict(start_s=64, end_s=65)), ('cut_out', dict(start_s=66, end_s=66))])
    assert core.client.request('studio_snapshot') == before
    assert page.undo_stack.canRedo()
    page.undo_stack.redo()
    assert read_cues(page.project)[3].text == 'mine'


def test_multi_delete_keeps_document_order_and_receipts(shell):
    page, core = shell
    before = core.client.request('studio_snapshot')
    targets = {f'c{i}' for i in range(0, 50, 3)}
    page.undo_stack.push(delete_cues_command(page.project, targets))
    after = core.client.request('studio_snapshot')
    assert after['cues'] == [row for row in before['cues'] if row['id'] not in targets]
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot') == before
    page.undo_stack.redo()
    assert core.client.request('studio_snapshot') == after


def test_media_delta_isolated_from_mutable_inputs_and_stale_project(shell):
    page, core = shell
    p = page.project
    tracks = deepcopy(p.video_tracks)
    tracks[0].clips[1].transform.scale_x = 1.7
    cmd = MediaGraphCommand(p, p.media_pool, tracks, p.audio_tracks, p.av_track_groups, 'scale')
    tracks[0].clips[1].transform.scale_x = 1.8
    leaked = cmd.video_tracks_after()
    for clip in leaked[0].clips:
        clip.effects['chromaKey']['enabled'] = True
        clip.transform.scale_x = 2
    for collection in (p.video_tracks, cmd.before_tracks, cmd.after_tracks):
        assert not any(c.effects['chromaKey']['enabled'] for c in collection[0].clips)
    before = core.client.request('studio_snapshot')
    page.undo_stack.push(cmd)
    assert p.video_tracks[0].clips[1].transform.scale_x == 1.7
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot') == before
    page.undo_stack.redo()
    assert p.video_tracks[0].clips[1].transform.scale_x == 1.7


def test_batch_refuses_stale_member_before_changing_other_cues(shell):
    page, core = shell
    cmd = BatchReplaceTextCommand(page.project, {f'c{i}': f'new {i}' for i in range(50)})
    page.undo_stack.push(BatchReplaceTextCommand(page.project, {'c11': 'mine'}))
    before = core.client.request('studio_snapshot')
    with pytest.raises((ValueError, RuntimeError)):
        page.undo_stack.push(cmd)
    assert page.undo_stack.count() == 1
    assert core.client.request('studio_snapshot') == before


def test_forward_cuts_preserve_each_steps_clock(shell):
    page, core = shell
    initial = core.client.request('studio_snapshot')
    result = apply(page, [('cut_out', dict(start_s=a, end_s=a+.8)) for a in (60, 63.2, 66.4)])
    assert [item['captions_removed'] for item in result] == [['c0'], ['c5'], ['c10']]
    assert [item['start_s'] for item in result] == [60, 63.2, 66.4]
    assert [item['film_s'] for item in result] == [99.2, 98.4, 97.6]
    assert read_cues(page.project)[0].id == 'c1' and read_cues(page.project)[0].start_ms == 60000
    page.undo_stack.undo()
    assert core.client.request('studio_snapshot') == initial


def test_graph_delta_rejects_changes_to_an_unmentioned_clip(shell):
    page, core = shell
    p = page.project
    def scale(which):
        tracks = deepcopy(p.video_tracks)
        tracks[0].clips[which].transform.scale_y = 1.2
        return MediaGraphCommand(p, p.media_pool, tracks, p.audio_tracks, p.av_track_groups, 'scale')
    first, stale = scale(0), scale(1)
    assert stale.changed_media_fields == {'video_tracks'}
    assert [len(side.rows) for side in stale._edits['video_tracks']] == [1, 1]
    page.undo_stack.push(first)
    before = core.client.request('studio_snapshot')
    with pytest.raises(ValueError, match='时间轴已变化'):
        page.undo_stack.push(stale)
    assert core.client.request('studio_snapshot') == before


@pytest.mark.parametrize('reverse', [False, True])
def test_prune_sparse_rows_matches_serial_deletes_for_each_lane(reverse):
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost

    rows = [RenderCueDTO.capture(StudioCue(str(i), i*1000, i*1000+700, str(i), str(i%3))) for i in range(720)]
    tree = CaptionTree.capture(rows[::-1] if reverse else rows)
    selected = [str(i) for i in range(0, 720, 2)]
    cost = EditCost()
    pruned = tree.without_rows(selected, cost)
    reference = tree
    serial = EditCost()
    for key in selected:
        reference = reference.replace_row(key, (), serial)
    assert list(pruned) == list(reference)
    assert pruned.identities_in_order() == reference.identities_in_order()
    assert len(tree) == 720 and len(pruned) == 360 and cost.nodes < serial.nodes
