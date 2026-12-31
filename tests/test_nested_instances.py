"""Nested v1 edit semantics. A real encode and Studio replay are in the workflow test."""
from copy import deepcopy
from dataclasses import asdict

import pytest

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline import studio_media_pool as pool
from twobyteasr.timeline import studio_transitions
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection


def scene(folder, *, linked=False):
    main = folder / 'main.mkv'
    main.write_bytes(b'primary')
    project = SubtitleProject(StudioMedia(str(main), main.name, 5000, 'main', 160, 90))
    project.validate()
    ids = []
    for i, name in enumerate(('one.mkv', 'two.mkv')):
        path = folder / name
        path.write_bytes(name.encode())
        source = pool.add_media_asset(project, path, duration_ms=4000, fingerprint=name, materialize_audio=False,
                                      video_metadata={'has_video': True, 'fps': 25},
                                      audio_metadata={'has_audio': linked and not i})
        lane = pool.create_video_track(project, synchronize=False)
        clip = pool.add_video_clip(project, lane.id, source.asset_id, timeline_in_ms=200, source_in_ms=200,
                                   source_out_ms=2200, audio_enabled=linked and not i)
        ids.append(clip.id)
    project.validate()
    return project, ids


def renderer(folder):
    def render(_project, record):
        key = str(len(list(folder.glob('render-*.mkv'))))
        path = folder / ('render-' + key + '.mkv')
        path.write_bytes(b'picture path stand-in')
        return dict(path=str(path), digest='test-' + key, width=160, height=90, fps=25)
    return render


def make_nest(folder, *, linked=False):
    project, ids = scene(folder, linked=linked)
    command, info = nests.nest_command(project, ids, name='子片', render=renderer(folder))
    command.redo()
    return project, info['sequence_id']


def source(project, sid):
    return next(a for a in project.media_pool if a.video_metadata.get(nests.CLIP_KEY) == sid)


def put(project, sid, at):
    selection = SourceSelection.capture(project, source(project, sid).asset_id)
    command = SourceInsertCommand(project, selection, at)
    command.redo()
    return command


def test_pool_reuse_is_an_instance_not_a_flat_render(tmp_path):
    project, sid = make_nest(tmp_path)
    command = put(project, sid, 2600)
    assert [(c.timeline_in_ms, c.audio_enabled) for _, c in nests.host_clips(project, sid)] == [(200, False), (2600, False)]
    command.undo()
    assert len(nests.host_clips(project, sid)) == 1
    command.redo()
    assert len(nests.host_clips(project, sid)) == 2


def test_remove_unused_preserves_the_sources_of_a_nest(tmp_path):
    project, sid = make_nest(tmp_path)
    used = {clip['asset_id'] for t in nests.record_of(project, sid)['video_tracks'] for clip in t['clips']}
    removed = pool.remove_unused_media(project)
    assert not used.intersection(removed)
    assert used <= {a.asset_id for a in nests.subproject(project, sid).media_pool}


def test_cycle_rejected_on_insert_and_before_drawing_even_with_malformed_effects(tmp_path):
    project, a = make_nest(tmp_path)
    inside = nests.subproject(project, a)
    with pytest.raises(ValueError, match='循环'):
        put(inside, a, 0)
    child = inside.video_tracks[-1].clips[0]
    new, info = nests.nest_command(inside, [child.id], render=renderer(tmp_path))
    new.redo()
    nests.write_back_command(project, a, inside, render=renderer(tmp_path)).redo()
    b = info['sequence_id']
    edit = nests.subproject(project, b)
    with pytest.raises(ValueError, match='循环'):
        put(edit, a, 0)
    host = deepcopy(nests.host_clips(project, a)[0][1])
    host.effects.pop(nests.CLIP_KEY)
    edit.video_tracks.append(VideoTrack('V9', 'V9', [host]))
    with pytest.raises(ValueError, match='循环'):
        nests.write_back_command(project, b, edit, render=lambda *_: pytest.fail('render started'))


def test_an_earlier_child_editor_cannot_replace_a_new_revision(tmp_path):
    project, sid = make_nest(tmp_path)
    earlier, current = (nests.subproject(project, sid) for _ in range(2))
    current.video_tracks[0].clips[0].transform.position_x = .23
    nests.write_back_command(project, sid, current, render=renderer(tmp_path)).redo()
    earlier.video_tracks[0].clips[0].transform.position_x = .65
    with pytest.raises(ValueError, match='已变化|已更新'):
        nests.write_back_command(project, sid, earlier, render=lambda *_: pytest.fail('stale render'))


def test_locked_host_blocks_shared_write_and_shortening_cannot_orphan_trim(tmp_path):
    project, sid = make_nest(tmp_path)
    track, host = nests.host_clips(project, sid)[0]
    pool.trim_video_clip_edges(project, track.id, host.id, timeline_in_ms=1400)
    edit = nests.subproject(project, sid)
    track.locked = True
    with pytest.raises(ValueError, match='锁定'):
        nests.write_back_command(project, sid, edit, render=renderer(tmp_path))
    track.locked = False
    for lane in edit.video_tracks:
        clip = lane.clips[0]
        clip.source_out_ms = clip.source_in_ms + 400
        clip.timeline_out_ms = 400
    before = asdict(host)
    with pytest.raises(ValueError, match='入点|范围'):
        nests.write_back_command(project, sid, edit, render=renderer(tmp_path))
    assert asdict(host) == before


def test_extension_preserves_parent_trims_and_shared_change_can_be_undone(tmp_path):
    project, sid = make_nest(tmp_path)
    put(project, sid, 2600)
    lane, clip = nests.host_clips(project, sid)[0]
    pool.trim_video_clip_edges(project, lane.id, clip.id, timeline_in_ms=600, timeline_out_ms=1800)
    before = [asdict(c) for _, c in nests.host_clips(project, sid)]
    edit = nests.subproject(project, sid)
    child = edit.video_tracks[-1].clips[0]
    child.timeline_out_ms = 2400
    child.source_out_ms = child.source_in_ms + 2400
    command = nests.write_back_command(project, sid, edit, render=renderer(tmp_path))
    command.redo()
    assert source(project, sid).duration_ms == 2400
    assert [asdict(c) for _, c in nests.host_clips(project, sid)] == before
    command.undo()
    assert source(project, sid).duration_ms == 2000
    command.redo()
    assert [asdict(c) for _, c in nests.host_clips(project, sid)] == before
    assert len(before) == 2


def test_audio_is_not_silently_lost_on_write_back(tmp_path):
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    project, sid = make_nest(tmp_path)
    edit = nests.subproject(project, sid)
    edit.audio_tracks.append(AudioTrack('extra', 'BGM', [AudioClip('sound', project.media_pool[0].asset_id, 0, 200, 0, 200)]))
    with pytest.raises(ValueError, match='音频|声音'):
        nests.write_back_command(project, sid, edit, render=renderer(tmp_path))


def test_crossing_transition_is_refused_before_nest(tmp_path):
    project, ids = scene(tmp_path)
    lane = project.video_tracks[1]
    second = pool.add_video_clip(project, lane.id, lane.clips[0].asset_id, timeline_in_ms=2200,
                                 source_in_ms=100, source_out_ms=1200, audio_enabled=False)
    studio_transitions.set_transition(project, 'video', lane.id, ids[0], second.id, duration_ms=200)
    assert '转场' in nests.refusal(project, ids)


def test_linked_audio_stays_on_parent_and_is_not_doubled(tmp_path):
    project, ids = scene(tmp_path, linked=True)
    def audio():
        return [(c.asset_id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms,
                 c.stream_index, c.gain_db, c.playback_rate) for t in project.audio_tracks for c in t.clips]
    before = audio()
    step, info = nests.nest_command(project, ids, render=renderer(tmp_path))
    step.redo()
    assert before == audio()
    assert len(before) == 2
    assert not any(c.audio_enabled for t in nests.subproject(project, info['sequence_id']).video_tracks for c in t.clips)
    step.undo()
    assert before == audio()


def test_reuse_then_unique_isolated_edit_and_undo(tmp_path):
    from twobyteasr.timeline import nested_instances as instances
    project, sid = make_nest(tmp_path)
    first = deepcopy(nests.record_of(project, sid))
    use, target = instances.reuse(project, sid, 2600)
    use.redo()
    assert len(nests.host_clips(project, sid)) == 2
    step, _ = instances.unique(project, *target)
    step.redo()
    _, clone, own = instances.host(project, *target)
    assert sid != own and clone.asset_id != source(project, sid).asset_id
    assert source(project, own).canonical_source == source(project, sid).canonical_source
    edited = nests.subproject(project, own)
    edited.video_tracks[0].clips[0].transform.opacity = .33
    write = nests.write_back_command(project, own, edited, render=renderer(tmp_path))
    write.redo()
    assert nests.record_of(project, sid) == first
    assert source(project, own).canonical_source != source(project, sid).canonical_source
    write.undo()
    step.undo()
    assert len(nests.host_clips(project, sid)) == 2
    assert not nests.record_of(project, own)
    use.undo()
    assert len(nests.host_clips(project, sid)) == 1


def test_expand_trimmed_mixed_speed_and_undo(tmp_path):
    from twobyteasr.timeline import nested_instances as instances
    project, ids = scene(tmp_path)
    fast = project.video_tracks[1].clips[0]
    fast.playback_rate = 2.0
    fast.timeline_out_ms = fast.timeline_in_ms + 1000
    slow = project.video_tracks[-1].clips[0]
    slow.playback_rate = .5
    slow.source_out_ms = slow.source_in_ms + 1000
    wrapper, info = nests.nest_command(project, ids, render=renderer(tmp_path))
    wrapper.redo()
    target = info['track_id'], info['clip_id']
    pool.trim_video_clip_edges(project, *target, timeline_in_ms=400, timeline_out_ms=1900)
    before = [asdict(t) for t in project.video_tracks]
    step, restored = instances.expand(project, *target)
    step.redo()
    assert len(restored) == 2
    clips = [c for t in project.video_tracks for c in t.clips if c.id in dict(restored).values()]
    assert [(c.playback_rate, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms) for c in clips] == [
        (2., 400, 1200, 600, 2200), (.5, 400, 1900, 300, 1050)]
    assert not any(c.audio_enabled for c in clips)
    step.undo()
    assert [asdict(t) for t in project.video_tracks] == before


def test_expand_remaps_internal_transition_and_refuses_unsafe_outer_effect(tmp_path):
    from twobyteasr.timeline import nested_instances as instances
    project, ids = scene(tmp_path)
    lane = project.video_tracks[1]
    right = pool.add_video_clip(project, lane.id, lane.clips[0].asset_id, timeline_in_ms=2200,
                                source_in_ms=400, source_out_ms=1400, audio_enabled=False)
    original = studio_transitions.set_transition(project, 'video', lane.id, ids[0], right.id, duration_ms=200)
    step, info = nests.nest_command(project, [*ids, right.id], render=renderer(tmp_path))
    step.redo()
    sid = info['sequence_id']
    assert nests.record_of(project, sid)[nests.TRANSITIONS][0]['start_ms'] == original['start_ms'] - 200
    _, host = nests.host_clips(project, sid)[0]
    host.transform.opacity = .6
    with pytest.raises(ValueError, match='变换'):
        instances.expand(project, info['track_id'], host.id)
    host.transform.opacity = 1.
    step, _ = instances.expand(project, info['track_id'], host.id)
    step.redo()
    [restored] = project.studio_state[nests.TRANSITIONS]
    assert restored['left_clip_id'] != original['left_clip_id']
    assert restored['right_clip_id'] != original['right_clip_id']
    assert restored['duration_ms'] == original['duration_ms'] and restored['start_ms'] == original['start_ms']
    assert set((restored['left_clip_id'], restored['right_clip_id'])) == {
        c.id for c in pool.track_by_id(project, restored['track_id']).clips}
    step.undo()
    assert len(nests.host_clips(project, sid)) == 1


def test_shorter_child_shortens_only_tail_overrun_and_respects_parent_rate(tmp_path):
    project, sid = make_nest(tmp_path)
    put(project, sid, 2600)
    (lane, first), (_, second) = nests.host_clips(project, sid)
    pool.trim_video_clip_edges(project, lane.id, first.id, timeline_out_ms=1000)
    second.playback_rate = 2.0
    second.timeline_out_ms = 3600
    first_before = asdict(first)
    edit = nests.subproject(project, sid)
    for t in edit.video_tracks:
        c = t.clips[0]
        c.timeline_out_ms = 1200
        c.source_out_ms = c.source_in_ms + 1200
    change = nests.write_back_command(project, sid, edit, render=renderer(tmp_path))
    change.redo()
    (_, a), (_, b) = nests.host_clips(project, sid)
    assert asdict(a) == first_before
    assert (b.source_out_ms, b.timeline_out_ms, b.playback_rate) == (1200, 3200, 2.0)
    change.undo()
    assert nests.host_clips(project, sid)[1][1].source_out_ms == 2000


def test_inflight_ancestor_and_locked_indirect_host_are_protected(tmp_path):
    project, a = make_nest(tmp_path)
    live = nests.subproject(project, a)
    child = live.video_tracks[-1].clips[0]
    step, info = nests.nest_command(live, [child.id], render=renderer(tmp_path))
    step.redo()
    b = info['sequence_id']
    # A has not been committed yet, so stored edges alone would miss this cycle.
    inside = nests.subproject(live, b)
    with pytest.raises(ValueError, match='循环'):
        put(inside, a, 0)
    nests.write_back_command(project, a, live, render=renderer(tmp_path)).redo()
    put(project, b, 2600)
    nests.host_clips(project, a)[0][0].locked = True
    direct = nests.subproject(project, b)
    direct.video_tracks[0].clips[0].transform.opacity = .7
    with pytest.raises(ValueError, match='锁定'):
        nests.write_back_command(project, b, direct, render=lambda *_: pytest.fail('ancestor locked'))


def test_unique_outer_forks_descendants_without_copying_footage(tmp_path):
    from twobyteasr.timeline import nested_instances as instances
    project, a = make_nest(tmp_path)
    live = nests.subproject(project, a)
    step, info = nests.nest_command(live, [live.video_tracks[-1].clips[0].id], render=renderer(tmp_path))
    step.redo()
    nests.write_back_command(project, a, live, render=renderer(tmp_path)).redo()
    use, second = instances.reuse(project, a, 2600)
    use.redo()
    before = {p for p in tmp_path.iterdir()}
    clone, _ = instances.unique(project, *second)
    clone.redo()
    own = instances.host(project, *second)[2]
    copied = nests.subproject(project, own)
    [b_copy] = [nests.nest_id(c.effects) for t in copied.video_tracks for c in t.clips if nests.nest_id(c.effects)]
    assert b_copy != info['sequence_id'] and nests.record_of(project, b_copy)
    assert {p for p in tmp_path.iterdir()} == before
    clone.undo()
    assert nests.record_of(project, b_copy) is None and len(nests.host_clips(project, a)) == 2


def test_multifilm_recut_explicitly_refuses_multiple_picture_lanes(tmp_path):
    """Keep OUTPUTS-22's one-recording contract. Never drop the overlay to force admission."""
    from twobyteasr.exports.output_delivery import compose
    project, sid = make_nest(tmp_path)
    before = deepcopy(nests.record_of(project, sid))
    with pytest.raises(ValueError, match='单一原始录播'):
        compose(deepcopy(project), dict(start=0, end=800, more=[[1200, 1400]], gain=0))
    assert nests.record_of(project, sid) == before
    assert len(nests.host_clips(project, sid)) == 1


def bound_caption(project, clip_id):
    from twobyteasr.caption_style import caption_parents
    from twobyteasr.projects.studio_project import StudioCue
    project.cues = [StudioCue('line', 320, 760, '保留原文')]
    project.validate()
    caption_parents.bind(project, ['line'], clip_id, 440)
    return caption_parents


@pytest.mark.parametrize('key,value', [('locked_speakers', 'S00'), ('locked_cue_ids', 'line')])
def test_expand_cannot_detach_a_locked_parent_caption(tmp_path, key, value):
    from twobyteasr.timeline import nested_instances as actions
    project, sid = make_nest(tmp_path)
    lane, host = nests.host_clips(project, sid)[0]
    captions = bound_caption(project, host.id)
    project.studio_state[key] = [value]
    original = deepcopy(captions.ref_of(project, 'line'))
    with pytest.raises(ValueError, match='字幕.*锁定'):
        actions.expand(project, lane.id, host.id)
    assert captions.ref_of(project, 'line') == original
    assert len(nests.host_clips(project, sid)) == 1


def test_build_cannot_detach_an_unselected_locked_caption(tmp_path):
    project, ids = scene(tmp_path)
    captions = bound_caption(project, ids[0])
    project.studio_state['locked_speakers'] = ['S00']
    assert '字幕' in nests.refusal(project, ids)
    with pytest.raises(ValueError, match='锁定'):
        nests.nest_command(project, ids, render=lambda *_: pytest.fail('drawing before lock check'))
    assert captions.ref_of(project, 'line')['clip_id'] == ids[0]


def test_unlocked_caption_stays_at_its_parent_time_and_undo_restores_binding(tmp_path):
    from twobyteasr.timeline import nested_instances as actions
    project, sid = make_nest(tmp_path)
    lane, host = nests.host_clips(project, sid)[0]
    captions = bound_caption(project, host.id)
    # A lock on an unrelated track never blocks the edit.
    project.studio_state['locked_speakers'] = ['another-speaker']
    original = deepcopy(captions.ref_of(project, 'line'))
    command, _ = actions.expand(project, lane.id, host.id)
    step = captions.keep_children(project, command, 440)
    step.redo()
    assert captions.ref_of(project, 'line') is None
    assert [(c.id, c.text, c.start_ms, c.end_ms) for c in project.cues] == [('line', '保留原文', 320, 760)]
    step.undo()
    assert captions.ref_of(project, 'line') == original


@pytest.mark.parametrize('locked', [False, True])
def test_first_open_keeps_a_saved_nested_caption_parent_and_its_lock(tmp_path, locked):
    from twobyteasr.timeline import nested_instances, studio_caption_timeline as timing
    from twobyteasr.projects.studio_project import save_project, load_project
    project, sid = make_nest(tmp_path)
    lane, host = nests.host_clips(project, sid)[0]
    parents = bound_caption(project, host.id)
    if locked:
        project.studio_state['locked_speakers'] = ['S00']
    assert not timing.independent_captions(project)
    saved = save_project(project, tmp_path / 'before-opening.2byteproj')
    original = saved.read_bytes()
    restored = load_project(saved)
    prior = deepcopy(parents.ref_of(restored, 'line'))
    assert prior['clip_id'] == host.id
    assert timing.ensure_independent_captions(restored)
    assert parents.ref_of(restored, 'line') == prior
    assert not timing.ensure_independent_captions(restored)
    assert [(c.id, c.text, c.start_ms, c.end_ms) for c in restored.cues] == [('line', '保留原文', 320, 760)]
    assert bool(nested_instances.caption_lock_reason(restored, {host.id})) == locked
    again = load_project(save_project(restored, tmp_path / 'current.2byteproj'))
    assert parents.ref_of(again, 'line') == prior
    assert saved.read_bytes() == original


def test_first_open_does_not_invent_a_binding_when_the_host_is_missing(tmp_path):
    from twobyteasr.timeline import studio_caption_timeline as timing
    project, sid = make_nest(tmp_path)
    lane, host = nests.host_clips(project, sid)[0]
    parents = bound_caption(project, host.id)
    data = project.studio_state[timing.KEY]['instances']['line']
    data['parentRef']['clip_id'] = 'removed-instance'
    assert timing.ensure_independent_captions(project)
    assert parents.ref_of(project, 'line') is None
