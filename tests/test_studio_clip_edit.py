"""Video edit invariants: authored clocks, atomic linked graphs, and recovery."""
import copy
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QUndoStack

from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project, load_project
from twobyteasr.timeline.studio_media_pool import add_media_asset, create_video_track, add_video_clip
from twobyteasr.timeline.studio_edit_sequence import sequence_of, projected_cues, timeline_duration_ms
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, lane_gap
from twobyteasr.timeline.clip_time_mapper import project_to_source


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def project():
    p = SubtitleProject(media=StudioMedia(path='long.mp4', duration_ms=3600000),
        cues=[StudioCue('cross', 1799000, 1801000, '人工跨界', speaker_id='S1'),
              StudioCue('kept', 2100000, 2102000, '人工文字', speaker_id='S1')])
    p.validate()
    p.video_tracks[0].locked = False
    sequence_of(p).video_track_locked = False
    return p


def test_continuous_razor_preserves_inflight_qc_but_ripple_retires_it():
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.subtitle_rules.studio_qc import SubtitleQCEngine
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    from twobyteasr.timeline.razor_splice import RazorSplice

    p = project()
    p.render_settings["_cue_domain"] = "timeline"
    p.generation_metadata["translations"] = {"cross":"保留已校對譯文"}
    p.asr_evidence["word:1"] = dict(text="人工跨界",start_ms=1799000,end_ms=1801000)
    p.cues[0].evidence_refs = ["word:1"]
    state = state_for(p)
    original_epoch = state.qc_revision
    expected = SubtitleQCEngine().analyze(p).issues_by_cue
    stack = QUndoStack()
    command = playhead_edit_command(p, "split", 1800000)
    assert isinstance(command, RazorSplice)
    stack.push(command)
    for action in (None,stack.undo,stack.redo):
        if action:
            action()
        assert SubtitleQCEngine().analyze(p).issues_by_cue == expected
        assert state.qc_revision == original_epoch
    stack.push(playhead_edit_command(p, "ripple_end", 2700000))
    assert state.qc_revision > original_epoch


def test_immediate_ripple_consumes_draft_once_and_retains_owned_undo(monkeypatch):
    from twobyteasr.timeline.studio_clip_edit import ClipEditCommand, push_playhead_edit
    p = project()
    p.render_settings["_cue_domain"] = "timeline"
    p.generation_metadata["translations"] = {"cross":"翻譯","kept":"保留"}
    stack = QUndoStack()
    materialized = []
    original = ClipEditCommand._materialize
    def observe(command, snapshot):
        materialized.append(snapshot is command._after)
        return original(command, snapshot)
    monkeypatch.setattr(ClipEditCommand, "_materialize", observe)
    def content():
        return copy.deepcopy((p.video_tracks,p.audio_tracks,p.av_track_groups,sequence_of(p).to_dict(),
                              p.cues,p.generation_metadata,p.studio_state))
    before = content()
    push_playhead_edit(stack,p,"ripple_end",2000000)
    after = content()
    assert before != after and not materialized
    p.video_tracks[0].clips[0].effects["extra"] = "transient"
    stack.undo()
    assert content()==before
    stack.redo()
    assert content()==after and materialized==[False,True]


def test_prepared_media_replacement_restores_original_graph_on_rejection():
    from twobyteasr.projects.studio_runtime_state import DirtyDomain as D, state_for
    from twobyteasr.timeline.studio_edit_sequence import replace_runtime_sequence

    p = project()
    old_videos, old_audios, old_sequence = p.video_tracks, p.audio_tracks, sequence_of(p)
    new_videos = copy.deepcopy(old_videos)
    new_videos[0].clips.append(copy.deepcopy(new_videos[0].clips[0]))
    state = state_for(p)
    before = state.revision
    with pytest.raises(ValueError, match="duplicate"):
        with state.transaction(p, action_id="prepared-rollback",
                               dirty=D.VIDEO_TRACKS | D.SEQUENCE_STRUCTURE, replace_media=True):
            p.video_tracks = new_videos
            p.audio_tracks = copy.deepcopy(old_audios)
            replace_runtime_sequence(p, copy.deepcopy(old_sequence), validate=False)
    assert state.revision == before
    assert p.video_tracks is old_videos and p.audio_tracks is old_audios
    assert sequence_of(p) is old_sequence
    assert len(old_videos[0].clips) == 1


def test_failed_ripple_restores_original_translation_maps_and_untouched_history(monkeypatch):
    from twobyteasr.projects import studio_runtime_state as runtime
    from twobyteasr.timeline.studio_clip_edit import push_playhead_edit
    from twobyteasr.timeline.caption_translation_splice import TranslationSplice
    p=project()
    p.render_settings["_cue_domain"]="timeline"
    view={"kept":"人工譯稿","cross":"跨界"}
    stored={"version":1,"records":{k:dict(text=v,keep_notes=[1,2]) for k,v in view.items()}}
    p.generation_metadata.update(translations=view,translation_records=stored)
    unrelated=stored["records"]["cross"]
    original=TranslationSplice.apply
    with pytest.raises(ValueError,match="reject prepared translation"):
        # Raise before QUndoStack takes ownership, using its synchronous
        # push contract so the Python exception is directly observable.
        class RejectingStack:
            def push(self,command): command.redo()
        def reject(splice,project,forward,**kwargs):
            original(splice,project,forward,**kwargs)
            assert project.generation_metadata["translations"] is not view
            assert project.generation_metadata["translation_records"]["records"]["cross"] is unrelated
            raise ValueError("reject prepared translation")
        monkeypatch.setattr(TranslationSplice,"apply",reject)
        push_playhead_edit(RejectingStack(),p,"ripple_end",2000000)
    assert p.generation_metadata["translations"] is view
    assert p.generation_metadata["translation_records"] is stored
    assert view=={"kept":"人工譯稿","cross":"跨界"}
    assert runtime.state_for(p)._active is None


def test_timeline_ripple_shares_unchanged_caption_and_restores_changed_row():
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

    p = project()
    p.render_settings["_cue_domain"] = "timeline"
    untouched, shifted = p.cues
    revisions = StudioRevisionStore(p)
    state_for(p).subscribe(revisions.consume)
    original_render_row = next(item for item in revisions.render.timeline_cues if item.id == untouched.id)
    original_interval = shifted.start_ms, shifted.end_ms
    shifted_render_row = next(item for item in revisions.render.timeline_cues if item.id == shifted.id)
    command = ripple_ranges_command(p, [(1_804_000, 1_805_000)])
    assert (shifted.start_ms, shifted.end_ms) == original_interval
    assert command.affected_cues == {shifted.id}

    command.redo()
    assert p.cues[0] is untouched
    assert next(item for item in revisions.render.timeline_cues if item.id == untouched.id) is original_render_row
    assert (p.cues[1].start_ms, p.cues[1].end_ms) == tuple(point - 1_000 for point in original_interval)
    moved_render_row = next(item for item in revisions.render.timeline_cues if item.id == shifted.id)
    assert moved_render_row.transform is shifted_render_row.transform
    assert moved_render_row.appearance_override is shifted_render_row.appearance_override
    assert moved_render_row.to_dict() == dict(shifted_render_row.to_dict(),
                                            start_ms=p.cues[1].start_ms, end_ms=p.cues[1].end_ms)
    command.undo()
    assert p.cues[0] is untouched
    assert (p.cues[1].start_ms, p.cues[1].end_ms) == original_interval
    command.redo()
    assert p.cues[0] is untouched


def test_prepared_caption_replacement_restores_original_list_on_rejection():
    from twobyteasr.projects.studio_runtime_state import DirtyDomain as D, state_for

    p = project()
    original = p.cues
    state = state_for(p)
    with pytest.raises(ValueError, match="duplicate cue"):
        with state.transaction(p, action_id="caption-rollback", dirty=D.CUE_MODEL,
                               replace_cues=True, affected_cue_ids={original[0].id}):
            p.cues = [original[0], copy.deepcopy(original[0])]
    assert p.cues is original
    assert state.cue_by_id[original[1].id] is original[1]


def test_media_snapshot_owns_transform_effects_and_linked_audio():
    from twobyteasr.timeline.studio_clip_edit import _snapshot

    p = project()
    video = p.video_tracks[0].clips[0]
    original_color = video.effects["chromaKey"]["color"]
    original_rotation = video.transform.rotation
    original_gain = p.audio_tracks[0].clips[0].gain_db
    tracks, audio, _, _ = _snapshot(p)
    tracks[0].clips[0].transform.rotation = 30
    tracks[0].clips[0].effects["chromaKey"]["color"] = "#0000FF"
    audio[0].clips[0].gain_db = 2.0
    assert video.effects["chromaKey"]["color"] == original_color
    assert video.transform.rotation == original_rotation
    assert p.audio_tracks[0].clips[0].gain_db == original_gain


def clip(p, lane='V1', index=0):
    return next(t for t in p.video_tracks if t.id == lane).clips[index]


@pytest.mark.parametrize("online",[False,True])
def test_local_keyboard_razor_retains_unaffected_clips_and_survives_reopen(tmp_path,online):
    from twobyteasr.timeline.razor_splice import RazorSplice
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    from twobyteasr.playback.playback_plan import playback_plan, PlaybackPlan

    p = project()
    p.render_settings["_cue_domain"] = "timeline"
    edit(p, "V1", "split", time_ms=4000)
    if online:
        media=tmp_path/'long.mp4'
        media.touch()
        p.media.path=p.media_pool[0].canonical_source=sequence_of(p).source_path=str(media)
        p.media_pool[0].offline=False
        for segment in sequence_of(p).segments:
            segment.source_path=str(media)
    untouched = p.video_tracks[0].clips[1]
    audio = p.audio_tracks[0].clips[1]
    original = copy.deepcopy(p.video_tracks)
    previous_plan = playback_plan(p)
    prior_audio=previous_plan.audio_at(2000,decoder_spans=True)
    command = playhead_edit_command(p, "split", 2000)
    assert isinstance(command, RazorSplice)
    command.redo()
    patched = playback_plan(p)
    reference = PlaybackPlan(p,patched.revision)
    assert patched.audio_graph == reference.audio_graph
    if online:
        from twobyteasr.playback.audio_engine import _decoder_owner, _with_decode_source
        next_audio=patched.audio_at(2000,decoder_spans=True)
        prior=_with_decode_source(dict(prior_audio[0]))
        current=_with_decode_source(dict(next_audio[0]))
        assert prior['clip_id']!=current['clip_id']
        assert _decoder_owner(prior)==_decoder_owner(current)
        assert prior['source_out_ms']==current['source_out_ms']
        assert patched.audio_graph['segments'][-1] is previous_plan.audio_graph['segments'][-1]
        assert previous_plan.video_at(2000)[0][1].id != patched.video_at(2000)[0][1].id
    for point in (0,1999,2000,3999,4000,5000):
        assert patched.video_at(point)==reference.video_at(point)
        assert patched.audio_at(point)==reference.audio_at(point)
    assert p.video_tracks[0].clips[2] is untouched
    assert p.audio_tracks[0].clips[2] is audio
    child = p.video_tracks[0].clips[1].id
    assert_linked(p)
    command.undo()
    assert p.video_tracks == original
    command.redo()
    reopened = load_project(save_project(p, tmp_path / "local.2byteproj"))
    assert reopened.video_tracks[0].clips[1].id == child
    assert_linked(reopened)


def edit(p, lane, action, **kwargs):
    if action != 'gap':
        kwargs.setdefault('clip_id', clip(p, lane).id)
    command = clip_edit_command(p, lane, action, **kwargs)
    command.redo()
    return command


def add_v2(p):
    a = add_media_asset(p, 'overlay.mp4', duration_ms=60000)
    t = create_video_track(p, 'V2')
    add_video_clip(p, t.id, a.asset_id, timeline_in_ms=5000)
    return t.id


def assert_linked(p, lane='V1'):
    group = next(g for g in p.av_track_groups if g.video_track_id == lane)
    audio = next(a for a in p.audio_tracks if a.id == group.audio_track_id)
    for c in next(t for t in p.video_tracks if t.id == lane).clips:
        sound = next(a for a in audio.clips if a.linked_video_clip_id == c.id)
        assert (sound.source_in_ms, sound.source_out_ms, sound.timeline_in_ms, sound.timeline_out_ms) == (c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
    if lane == 'V1':
        assert [(s.id, s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms) for s in sequence_of(p).segments] == [(c.id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms) for c in p.video_tracks[0].clips]


def test_legacy_clip_identity_uses_unique_source_coordinates(monkeypatch):
    from twobyteasr.projects import studio_project
    from twobyteasr.timeline.studio_clip_edit import _working_copy

    p = project()
    edit(p, 'V1', 'split', time_ms=2000)
    edit(p, 'V1', 'split', clip_id=clip(p, index=1).id, time_ms=4000)
    original = sequence_of(p).segments[1].id
    clip(p, index=1).id = 'legacy-hydrated-id'
    normalization_calls = []
    normalize = studio_project._normalized_media_source

    def record(source):
        normalization_calls.append(source)
        return normalize(source)

    monkeypatch.setattr(studio_project, '_normalized_media_source', record)
    working = _working_copy(p, independent=False)

    assert original in sequence_of(working).segment_lineage['legacy-hydrated-id']
    assert 'legacy-hydrated-id' not in sequence_of(p).segment_lineage
    assert len(normalization_calls) == len(set(normalization_calls))


@pytest.mark.parametrize('lane', ['V1','V2'])
def test_move_split_trim_undo_reopen(tmp_path, lane):
    p = project()
    add_v2(p)
    original_cues = copy.deepcopy(p.cues)
    c = clip(p, lane)
    c.transform.position_x = .2
    c.effects['blendMode'] = 'screen'
    c.audio_enabled = False
    duration = c.timeline_out_ms - c.timeline_in_ms
    original_source = (c.source_in_ms, c.source_out_ms, c.playback_rate)
    stack = QUndoStack()
    command = clip_edit_command(p, lane, 'move', clip_id=c.id, start=20000)
    stack.push(command)
    c = clip(p, lane)
    assert (c.source_in_ms, c.source_out_ms, c.playback_rate) == original_source
    assert c.timeline_out_ms == 20000 + duration
    assert_linked(p, lane)
    edit(p, lane, 'split', time_ms=25000)
    edit(p, lane, 'split', clip_id=clip(p, lane, 1).id, time_ms=30000)
    pieces = next(t for t in p.video_tracks if t.id == lane).clips
    assert len(pieces) == 3
    assert all(c.transform.position_x == .2 and c.effects['blendMode'] == 'screen' and not c.audio_enabled for c in pieces)
    assert pieces[0].source_out_ms == pieces[1].source_in_ms
    assert pieces[1].source_out_ms == pieces[2].source_in_ms
    assert_linked(p, lane)
    saved = load_project(save_project(p, tmp_path / 'edit.2byteproj'))
    assert saved.video_tracks == p.video_tracks
    assert p.cues == original_cues == saved.cues
    command.undo()
    assert clip(p, lane).timeline_in_ms == (0 if lane == 'V1' else 5000)
    command.redo()
    assert clip(p, lane).timeline_in_ms == 20000
    assert_linked(p, lane)


def test_q_30min_w_50min_and_io(tmp_path):
    p = project()
    from twobyteasr.projects.studio_runtime_state import state_for
    runtime = state_for(p)
    original = copy.deepcopy(p.cues)
    seq = sequence_of(p)
    seq.in_point_ms, seq.out_point_ms = 1800000, 3000000
    q = edit(p, 'V1', 'ripple_start', time_ms=1800000)
    assert (clip(p).source_in_ms, clip(p).timeline_in_ms, timeline_duration_ms(p)) == (1800000, 0, 1800000)
    assert project_to_source(clip(p), 0) == 1800000
    assert runtime.cues_at(0)[0].text == '人工跨界'
    assert (sequence_of(p).in_point_ms, sequence_of(p).out_point_ms) == (0, 1200000)
    edit(p, 'V1', 'ripple_end', time_ms=1200000)
    assert (clip(p).source_in_ms, clip(p).source_out_ms, timeline_duration_ms(p)) == (1800000,3000000,1200000)
    assert p.studio_state['caption_timeline']['source_archive'] == [__import__('dataclasses').asdict(c) for c in original]
    assert [(c.start_ms,c.end_ms) for c in projected_cues(p)] == [(0,1000),(300000,302000)]
    loaded = load_project(save_project(p, tmp_path/'twenty-minutes.2byteproj'))
    assert_linked(loaded)
    assert project_to_source(clip(loaded),0) == 1800000
    q.undo()
    assert timeline_duration_ms(p) == 3600000


def test_gap_local_scope_and_nonripple_delete(tmp_path):
    p = project()
    lane = add_v2(p)
    overlay_before = copy.deepcopy(p.video_tracks[1])
    edit(p, 'V1', 'trim', start=1800000, end=3000000)
    assert lane_gap(p,'V1',1000) == (0,1800000)
    before = copy.deepcopy(p.to_dict())
    with pytest.raises(ValueError, match='在所选空隙内有素材'):
        edit(p,'V1','gap',start=0,end=1800000)
    assert p.to_dict() == before
    from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command
    delete = delete_selection_command(p, ClipSelection(video_ids={clip(p,lane).id}))
    delete.redo()
    assert len(p.video_tracks) == 1
    delete.undo()
    assert p.video_tracks[1] == overlay_before
    delete.redo()
    command = edit(p,'V1','gap',start=0,end=1800000)
    assert (clip(p).timeline_in_ms,clip(p).source_in_ms) == (0,1800000)
    assert [t.id for t in p.video_tracks] == ["V1"]
    command.undo()
    assert clip(p).timeline_in_ms == 1800000
    command.redo()
    assert lane_gap(p,'V1',1200001) is None
    edit(p,'V1','split',time_ms=5000)
    edit(p,'V1','move',clip_id=clip(p,'V1',1).id,start=10000)
    c = edit(p,'V1','gap',start=5000,end=10000)
    assert clip(p,'V1',1).timeline_in_ms == 5000
    c.undo()
    assert clip(p,'V1',1).timeline_in_ms == 10000


@pytest.mark.parametrize('lock', ['video','audio'])
def test_locked_objects_reject_before_mutation(lock):
    p = project()
    if lock == 'video': p.video_tracks[0].locked=True
    if lock == 'audio': p.audio_tracks[0].locked=True
    before = p.to_dict()
    with pytest.raises(ValueError, match='锁定'):
        clip_edit_command(p,'V1','move',clip_id=clip(p).id,start=1000,
                          locked_speakers={'S1'} if lock=='subtitle' else ())
    assert p.to_dict() == before


def test_source_limits_collision_and_unrelated_gaps():
    p=project()
    edit(p,'V1','trim',start=10000,end=20000)
    edit(p,'V1','split',time_ms=15000)
    edit(p,'V1','move',clip_id=clip(p,'V1',1).id,start=30000)
    edit(p,'V1','ripple_end',time_ms=12000)
    assert [(c.timeline_in_ms,c.timeline_out_ms) for c in p.video_tracks[0].clips] == [(10000,12000),(27000,32000)]
    with pytest.raises(ValueError, match='重叠'):
        clip_edit_command(p,'V1','move',clip_id=clip(p,'V1',1).id,start=11000)
    with pytest.raises(ValueError, match='素材范围'):
        clip_edit_command(p,'V1','trim',clip_id=clip(p).id,start=0,end=4000000)


def test_recognized_independent_gap_caption_survives_primary_edit():
    p=project()
    edit(p,'V1','trim',start=0,end=1000)
    p.generation_metadata['timeline_recognition']={'sequence':copy.deepcopy(sequence_of(p).to_dict())}
    p.cues=[StudioCue('independent',3000,4000,'独立字幕')]
    edit(p,'V1','move',start=1000)
    assert [(c.start_ms,c.end_ms,c.text) for c in projected_cues(p)] == [(3000,4000,'独立字幕')]


def test_recognized_crossing_video_edge_survives_pure_split():
    p=project();edit(p,'V1','trim',start=0,end=5000)
    p.generation_metadata['timeline_recognition']={'sequence':copy.deepcopy(sequence_of(p).to_dict())}
    p.cues=[StudioCue('cross-edge',4000,6000,'跨视频边界')]
    edit(p,'V1','split',time_ms=2000)
    assert [(c.start_ms,c.end_ms,c.text) for c in projected_cues(p)] == [(4000,6000,'跨视频边界')]


def test_empty_video_preserves_own_locked_caption_track():
    p=project();original=copy.deepcopy(p.cues)
    command=clip_edit_command(p,'V1','ripple_start',clip_id=clip(p).id,time_ms=3600000,locked_speakers={'S1'})
    command.redo()
    assert not p.video_tracks[0].clips and p.cues==original
    assert command.skipped_caption_speakers=={'S1'}
    command.undo()
    edit(p,'V1','ripple_start',time_ms=3600000)
    assert not projected_cues(p) and not p.cues
    assert len(p.studio_state['caption_timeline']['source_archive'])==2


@pytest.mark.parametrize('action',['split','trim'])
def test_fractional_rate_repeated_edits_keep_endpoints(tmp_path,action):
    p=project()
    c=clip(p);c.playback_rate=2.5;c.source_out_ms=60001;c.timeline_out_ms=24000
    edit(p,'V1','move',start=0)
    for point in (1001,2002,3003,4004,5005,6006):
        c=p.video_tracks[0].clips[-1]
        edit(p,'V1',action,clip_id=c.id,**({'time_ms':point} if action=='split' else {'start':point,'end':24000}))
        assert p.video_tracks[0].clips[-1].timeline_out_ms==24000
        assert_linked(p)
    saved=load_project(save_project(p,tmp_path/'rate.2byteproj'))
    assert saved.video_tracks==p.video_tracks
    assert all(c.playback_rate==2.5 for c in saved.video_tracks[0].clips)


def test_delete_locked_caption_io_and_source_ownership():
    from types import SimpleNamespace
    from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
    p=project();edit(p,'V1','trim',start=0,end=10000)
    p.cues=[StudioCue('bound',1000,2000,'A ONLY',speaker_id='S1')]
    edit(p,'V1','split',time_ms=5000)
    page=SimpleNamespace(timeline=SimpleNamespace(locked_speakers={'S1'},playhead_ms=1000))
    # An ordinary video Delete never owns or inherits the caption lock.
    DeleteTrackCommand(p,'video','V1',page,clip_ids=[clip(p).id])
    sequence_of(p).in_point_ms=0;sequence_of(p).out_point_ms=10000
    DeleteTrackCommand(p,'video','V1',clip_ids=[clip(p,'V1',1).id]).redo()
    assert sequence_of(p).out_point_ms==5000
    add_v2(p)
    DeleteTrackCommand(p,'video','V1',clip_ids=[clip(p).id]).redo()
    assert [(c.start_ms,c.end_ms,c.text) for c in projected_cues(p)]==[(1000,2000,'A ONLY')]
    assert p.cues[0].text=='A ONLY'


def test_mapper_split_undo_returns_same_source_instance():
    from twobyteasr.timeline.studio_sequence_mapper import map_playhead_between_sequences
    p=project();before=copy.deepcopy(sequence_of(p))
    edit(p,'V1','split',time_ms=5000)
    mapped=map_playhead_between_sequences(sequence_of(p),before,7000)
    assert mapped.timeline_ms==mapped.source_ms==7000


def test_gap_preserves_unlinked_music_and_independent_caption():
    from twobyteasr.projects.studio_project import AudioTrack,AudioClip
    p=project();add_v2(p)
    edit(p,'V1','trim',start=0,end=5000)
    p.generation_metadata['timeline_recognition']={'sequence':copy.deepcopy(sequence_of(p).to_dict())}
    p.cues=[StudioCue('independent',7000,9000,'独立字幕')]
    p.audio_tracks.append(AudioTrack('music','背景音乐',[AudioClip('music-clip',p.media_pool[0].asset_id,0,10000,0,10000)]))
    before=copy.deepcopy(p.audio_tracks[-1])
    original = copy.deepcopy(p.to_dict())
    with pytest.raises(ValueError, match='在所选空隙内有素材'):
        edit(p,'V2','gap',start=0,end=5000)
    assert p.to_dict() == original
    assert p.audio_tracks[-1]==before
    assert [(c.start_ms,c.end_ms) for c in projected_cues(p)]==[(7000,9000)]
