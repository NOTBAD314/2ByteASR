"""Media preflight, projection and checkout on the real Studio document worker."""
import itertools
import uuid

import pytest

from tests.test_unified_native_lifecycle import shell
from scripts.verify_document_matched import fixture
from twobyteasr.media.media_ingest import MediaIngestResult
from twobyteasr.projects.save_ownership import access, bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, MediaAsset, load_project, save_project_revision
from twobyteasr.projects.studio_save import capture_manual_save
from twobyteasr.projects.unified_document import bind, release, verify_export
from twobyteasr.studio.asset_vault_ui import VaultInsert
from twobyteasr.studio.history_drawer_ui import _plain, HistoryStack
from twobyteasr.studio.studio_media_drop import PlacedMediaDropCommand, LibraryDropCommand
from twobyteasr.timeline.freeze_frame import FreezeFrameCommand
from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
from twobyteasr.timeline.studio_clip_edit import reassign_clips_command, ripple_ranges_command, split_audio_command
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand


def forbidden():
    raise AssertionError('Ran the mutable command instead of submitting its plan')


def build(action, p, tmp_path, monkeypatch):
    # The old and new paths plan independently but choose the same fresh clip IDs.
    with access(p), monkeypatch.context() as m:
        ids = itertools.count(1)
        m.setattr(uuid, 'uuid4', lambda: uuid.UUID(hex=f'{next(ids):012x}' + '0' * 20))
        if action == 'move':
            return reassign_clips_command(p, 'V1', '', ['v0'], start=6000, new_track_index=1)
        if action == 'ripple':
            return ripple_ranges_command(p, [(1000, 1500), (5000, 5900)])
        if action == 'alone':
            return delete_selection_command(p, ClipSelection(video_ids={'v1'}, alone=True))
        if action == 'delete':
            return DeleteTrackCommand(p, 'video', 'V1')
        if action == 'delete_sound':
            return DeleteTrackCommand(p, 'audio', 'A1')
        if action == 'drop':
            probe = MediaIngestResult(generation=0, project_token='p', source_path=str(tmp_path / 'new.mp4'),
                                      duration_ms=1300, width=320, height=180, fps=25, has_video=True,
                                      has_audio=True, sample_rate=48000, channels=2, fingerprint='new')
            return PlacedMediaDropCommand(p, [probe], 300, new_track_index=1)
        if action in ('hold','insert_hold'):
            from twobyteasr.timeline import frame_hold
            picture=tmp_path/'fixture.mkv'
            picture.touch()
            still=MediaAsset('still-0',str(picture),duration_ms=3600000,
                             video_metadata={'has_video':True},audio_metadata={'has_audio':False})
            m.setattr(frame_hold,'_picture',lambda *args:(1000,still))
            make=frame_hold.hold_from if action=='hold' else frame_hold.insert_hold
            return make(p,'V1','v0',1000)
        if action in ('freeze', 'vault', 'library'):
            path = tmp_path / 'still.png'
            path.touch()
            if action == 'freeze':
                asset = MediaAsset('frozen', str(path), duration_ms=3000,
                                   video_metadata={'has_video': True}, audio_metadata={'has_audio': False})
                return FreezeFrameCommand(p, asset, 1000, 'V1', duration_ms=3000)
            identity = dict(duration_ms=3000, width=320, height=180, fingerprint='image')
            if action == 'vault':
                return VaultInsert(p, str(path), identity, 1000, pip=True)
            return LibraryDropCommand(p, str(path), identity, 1000, new_index=1, pip=True)
        return SourceInsertCommand(p, SourceSelection('src', 300, 2300, 'av' if action == 'main' else action),
                                   100000 if action == 'main' else 2000, 'V1' if action == 'main' else 'new')


def projection(project):
    return {name: _plain(project, name) for name in ('media_pool', 'video_tracks', 'audio_tracks',
            'av_track_groups', 'edit_sequence', 'studio_state', 'cues', 'generation_metadata')}


@pytest.mark.parametrize('action', ['av', 'audio', 'video', 'main', 'drop', 'freeze', 'vault', 'library',
                                    'alone', 'move', 'delete', 'delete_sound', 'ripple','hold','insert_hold'])
def test_planned_media_matches_old_command_and_rust(shell, action, tmp_path, monkeypatch):
    page, core = shell
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'movie.mp4').touch()
    p, stack = page.project, page.undo_stack
    oracle = SubtitleProject.from_dict(fixture('movie.mp4', 50, 3))
    own_loaded_project(oracle)
    bind_studio_reader(oracle)
    previous = projection(p)
    old = build(action, oracle, tmp_path, monkeypatch)
    old.redo()
    expected = projection(oracle)
    assert previous != expected
    cmd = build(action, p, tmp_path, monkeypatch)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    monkeypatch.setattr(cmd, 'undo', forbidden)
    start = core.client.request('studio_snapshot')
    commit = core.commit

    def accept(*args):
        assert projection(p) == previous
        return commit(*args)

    monkeypatch.setattr(core, 'commit', accept)
    stack.push(cmd)
    assert stack.count() == 1 and core.head != 'root'
    assert projection(p) == expected
    after = core.client.request('studio_snapshot')
    verify_export(p)
    stack.undo()
    assert core.head == 'root' and start == core.client.request('studio_snapshot')
    assert projection(p) == previous
    verify_export(p)
    stack.redo()
    assert after == core.client.request('studio_snapshot')
    assert projection(p) == expected
    verify_export(p)


def test_mixed_media_save_and_branch_checkout(shell, tmp_path, monkeypatch):
    page, core = shell
    p, stack = page.project, page.undo_stack
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'movie.mp4').touch()
    stack.push(build('audio', p, tmp_path, monkeypatch))
    lane = p.audio_tracks[-1]
    with access(p):
        cut = split_audio_command(p, lane.id, lane.clips[0].id, 3000)
    monkeypatch.setattr(cut, 'redo', forbidden)
    stack.push(cut)
    left, sliced = core.head, projection(p)
    assert len(p.audio_tracks[-1].clips) == 2
    stack.undo()
    stack.push(build('drop', p, tmp_path, monkeypatch))
    right, dropped = core.head, projection(p)
    path, _ = save_project_revision(capture_manual_save(page, p, 4), tmp_path/'media.2byteproj', compact=True)
    release(p)
    page.project = p = load_project(path, apply_annotations=False)
    bind_studio_reader(p)
    core = bind(p)
    page.undo_stack = stack = HistoryStack(page)
    assert core.head == right and projection(p) == dropped
    assert stack.checkout(left) and projection(p) == sliced
    verify_export(p)
    stack.undo()
    assert core.head == right and projection(p) == dropped
    verify_export(p)


def test_media_refused_then_retried_and_view_tracks_owner(shell, monkeypatch):
    page, core = shell
    p, stack, timeline = page.project, page.undo_stack, page.timeline
    timeline.selected_video_track_id, timeline.selected_video_clip_id = 'V1', 'v0'
    timeline.selected_segment_id, timeline.selected_segment_ids = 'v0', {'v0'}
    timeline.selected_audio_clip_ids = {'a0'}
    timeline.selected_gap = None
    seeks = []
    page._seek = seeks.append
    with access(p):
        cmd = reassign_clips_command(p, 'V1', '', ['v0'], start=6000, new_track_index=1, page=page)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    previous = projection(p)
    with monkeypatch.context() as m:
        def reject(*args):
            assert projection(p) == previous and timeline.selected_video_track_id == 'V1'
            raise RuntimeError('rejected')
        m.setattr(core, 'commit', reject)
        with pytest.raises(RuntimeError, match='rejected'):
            stack.push(cmd)
    assert projection(p) == previous and not stack.count() and not seeks
    stack.push(cmd)
    assert timeline.selected_video_clip_id == 'v0' and timeline.selected_video_track_id == 'V2'
    assert seeks == [2.0]
    stack.undo()
    assert timeline.selected_video_track_id == 'V1' and timeline.selected_segment_ids == {'v0'}
    assert seeks == [2.0, 2.0]
    stack.redo()
    assert timeline.selected_video_track_id == 'V2'
    verify_export(p)


def test_delete_header_and_playhead_only_follow_accepted_graph(shell, monkeypatch):
    page, core = shell
    p, stack, timeline = page.project, page.undo_stack, page.timeline
    timeline.selected_track_header = ('video', 'V1')
    timeline.selected_video_clip_id = timeline.selected_segment_id = 'v0'
    timeline.selected_segment_ids, timeline.locked_speakers = {'v0'}, set()
    timeline.reindex_project = timeline.update = lambda: None
    page.select_cue = lambda _key: None
    page.ensure_active_subtitle_renderer = lambda **kw: None
    with access(p):
        cmd = DeleteTrackCommand(p, 'video', 'V1', page)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    stack.push(cmd)
    assert timeline.selected_track_header is None and not timeline.selected_segment_ids
    stack.undo()
    assert timeline.selected_track_header == ('video', 'V1') and timeline.selected_segment_ids == {'v0'}
    assert timeline.selected_video_clip_id == timeline.selected_segment_id == 'v0'
    verify_export(p)


def test_stale_plans_do_not_overwrite_parent_or_locked_lanes(shell, tmp_path, monkeypatch):
    from twobyteasr.timeline.studio_track_gain import toggle_lock_command
    from twobyteasr.projects.studio_runtime_state import state_for
    page, core = shell
    p, stack = page.project, page.undo_stack
    state_for(p)
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'movie.mp4').touch()
    stale = [build(name, p, tmp_path, monkeypatch) for name in ('drop', 'av', 'delete', 'move')]
    stack.push(toggle_lock_command(p, 'A1'))
    assert p.audio_tracks[0].locked
    before = core.client.request('studio_snapshot')
    for cmd in stale:
        monkeypatch.setattr(cmd, 'redo', forbidden)
        with pytest.raises(ValueError, match='已改变'):
            stack.push(cmd)
    assert core.client.request('studio_snapshot') == before
    stack.undo()
    with pytest.raises(ValueError, match='已改变'):
        stack.push(stale[1])  # A new playback revision even though the parent values match.
    assert stack.index() == 0
    verify_export(p)


def test_multiple_audio_streams_do_not_leak_lane_markers_on_undo(shell, tmp_path, monkeypatch):
    page, _ = shell
    release(page.project)
    movie = tmp_path / 'streams.mp4'
    movie.touch()
    payload = fixture(movie, 50, 3)
    payload['media_pool'][0]['audio_metadata']['streams'] = [
        {'ordinal': 0, 'index': 1}, {'ordinal': 1, 'index': 2}]
    page.project = p = SubtitleProject.from_dict(payload)
    own_loaded_project(p)
    bind_studio_reader(p)
    core = bind(p)
    stack = page.undo_stack
    previous = projection(p)
    with access(p):
        cmd = SourceInsertCommand(p, SourceSelection('src', 300, 2300, 'av'), 2000)
    monkeypatch.setattr(cmd, 'redo', forbidden)
    stack.push(cmd)
    assert p.media_pool[0].audio_metadata['stream_lanes_for'] == ['V1', 'V2']
    assert any(t.linked_video_track_id == 'V2' and t.stream_ordinal == 1 for t in p.audio_tracks)
    verify_export(p)
    stack.undo()
    assert core.head == 'root' and projection(p) == previous
    verify_export(p)
    stack.redo()
    verify_export(p)


def test_repeated_ripple_across_word_clocks_and_cut_rows(shell, monkeypatch, tmp_path):
    from twobyteasr.timeline.caption_revision import current
    page, _ = shell
    release(page.project)
    payload = fixture('movie.mp4', 50, 3)
    payload['asr_evidence'] = {'archive': {'words': ['unaltered']}}
    payload['studio_state']['caption_timeline'] = dict(version=1, instances={
        'c0': dict(text='Line 0', words=[dict(start_ms=60000, end_ms=60200, text='Line')],
                   evidence_clock_offset_ms=50, display_interval=[60000, 60400])})
    page.project = p = SubtitleProject.from_dict(payload)
    own_loaded_project(p)
    bind_studio_reader(p)
    core, stack = bind(p), page.undo_stack
    evidence = current(p).evidence
    previous = projection(p)
    for spans in ([(1200, 1500), (60050, 61700)], [(10, 200), (3200, 3500)]):
        with access(p):
            cmd = ripple_ranges_command(p, spans)
        monkeypatch.setattr(cmd, 'redo', forbidden)
        stack.push(cmd)
        assert current(p).evidence is evidence
        current(p).evidence['archive']['words'].clear()
        assert evidence['archive']['words'] == ['unaltered']
        verify_export(p)
    head, latest = core.head, projection(p)
    stack.undo()
    verify_export(p)
    stack.undo()
    assert core.head == 'root' and projection(p) == previous
    verify_export(p)
    path, _ = save_project_revision(capture_manual_save(page, p, 5), tmp_path/'clocks.2byteproj', compact=True)
    release(p)
    page.project = p = load_project(path, apply_annotations=False)
    bind_studio_reader(p)
    core = bind(p)
    page.undo_stack = stack = HistoryStack(page)
    assert core.head == 'root' and stack.checkout(head)
    assert projection(p) == latest
    verify_export(p)


def test_projection_fault_restores_media_and_caption_banks(shell, monkeypatch):
    from twobyteasr.timeline import studio_media_pool
    from twobyteasr.timeline.caption_revision import current
    page, core = shell
    p, stack = page.project, page.undo_stack
    root = current(p)
    previous = projection(p)
    with access(p):
        cmd = ripple_ranges_command(p, [(1200, 1500), (60050, 61700)])
    monkeypatch.setattr(cmd, 'redo', forbidden)
    validate = studio_media_pool.validate_media_graph

    def fail_on_publication(candidate):
        if candidate is p:
            assert core.head != 'root'
            raise RuntimeError('projection refused')
        validate(candidate)

    with monkeypatch.context() as m:
        m.setattr(studio_media_pool, 'validate_media_graph', fail_on_publication)
        with pytest.raises(RuntimeError, match='projection refused'):
            stack.push(cmd)
    assert core.head == 'root' and current(p) is root
    assert projection(p) == previous
    verify_export(p)
    with access(p):
        retry = ripple_ranges_command(p, [(1200, 1500), (60050, 61700)])
    monkeypatch.setattr(retry, 'redo', forbidden)
    stack.push(retry)
    verify_export(p)
