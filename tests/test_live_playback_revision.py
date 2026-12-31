from types import SimpleNamespace as NS


def test_live_seek_wakes_on_both_owners_without_resubmitting_paused_pcm(monkeypatch):
    from tests.test_caption_seek_preparation import fixture
    page, prep, _, _, video_ready, captions_ready, _ = fixture(monkeypatch)
    video = page.video
    video._seek_hold_active = video.playback_intended = True
    video._seek_hold_token = 4
    ready = [False]
    page._playback_buffers_ready = lambda **_: ready[0]
    video.playback_ready = lambda: ready[0]
    video._apply_requested_pause = lambda paused, buffers_prepared: page.calls.append((paused, buffers_prepared))
    video._resume_after_seek_hold = lambda _: page.calls.append('redundant preparation')
    assert prep.request(2, True, transport_first=True)
    prep._check_live_seek()
    assert prep.pending is not None
    video_ready[0] = captions_ready[0] = True
    video._prepared_caption_publications.append(dict(applied=True, scene_token=('scene',), sample_ms=42))
    prep._check_live_seek()
    assert prep.pending is not None
    ready[0] = True
    prep._check_live_seek()
    prep._check_live_seek()
    assert page.calls == [2., (False, True)]
    assert prep.pending is None


def test_ack_wakes_only_last_ready_live_request():
    from twobyteasr.playback.audio_engine import StudioAudioEngine
    receipts = []
    video = NS(_seek_hold_active=True)
    engine = NS(_sync_inflight=True, _last_payload={'paused': True}, parent=lambda: NS(video=video),
                ready_for_playback=lambda: True, _telemetry={'state': 'BUFFERED'},
                telemetry_changed=NS(emit=receipts.append))
    engine._flush_sync = lambda: setattr(engine, '_sync_inflight', True)
    StudioAudioEngine._synchronize_complete(engine)
    assert not receipts
    engine._flush_sync = lambda: None
    StudioAudioEngine._synchronize_complete(engine)
    StudioAudioEngine._synchronize_complete(engine)
    assert receipts == [{'state': 'BUFFERED'}]


def test_native_decoder_runs_match_full_graph_across_branch_and_ripple(tmp_path, monkeypatch):
    from dataclasses import asdict
    from scripts.verify_document_matched import fixture
    from tests.test_native_projection import left_cut, reverse
    from twobyteasr.projects import unified_document
    from twobyteasr.playback.playback_plan import PlaybackPlan
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
    from twobyteasr.projects.studio_project import SubtitleProject
    from twobyteasr.timeline.native_projection import apply_patch
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    project = SubtitleProject.from_dict(fixture(tmp_path / 'media.mp4', 160, 80))
    project.media_pool[0].offline = False
    own_loaded_project(project)
    bind_studio_reader(project)
    state = state_for(project)
    monkeypatch.setattr(unified_document, 'attached', lambda p: True)
    state._playback_plan = PlaybackPlan(project, state.playback_revision)
    assert state._playback_plan.linked_preview is not None
    cut = left_cut(project, 80, 160)
    split, delete = [], []
    for kind, track in (('video', project.video_tracks[0]), ('audio', project.audio_tracks[0])):
        old = dict(asdict(track.clips[1]), _track=track.id)
        left = dict(old, source_out_ms=6000, timeline_out_ms=6000)
        right = dict(old, id=old['id']+'-r', source_in_ms=6000, timeline_in_ms=6000)
        if kind == 'audio':
            right['linked_video_clip_id'] = 'v1-r'
        split.extend([[kind+':'+old['id'], old, left], [kind+':'+right['id'], None, right]])
        delete.append([kind+':'+right['id'], right, None])
    split = dict(op='split', rows=split)
    delete = dict(op='delete', rows=delete)
    for patch in (cut, reverse(cut), split, delete, reverse(delete), reverse(split), cut, reverse(cut)):
        apply_patch(project, patch)
        fast = state._playback_plan
        assert fast is not None
        expected = PlaybackPlan(project, state.playback_revision)
        assert fast.revision == expected.revision
        assert fast.duration_ms == expected.duration_ms
        assert fast.linked_preview.runs == expected.linked_preview.runs
        assert fast.linked_preview.edl == expected.linked_preview.edl
        assert fast.linked_preview.preview == expected.linked_preview.preview
        assert fast.audio_graph == expected.audio_graph
        for t in (0, 1999, 2000, 3999, 4000, 5999, 6000, 7999, 8000, 99999, 100000, 319999, 320000):
            assert fast.audio_at(t, decoder_spans=True) == expected.audio_at(t, decoder_spans=True)
            assert fast.video_at(t) == expected.video_at(t)
            assert fast.next_video_boundary(t) == expected.next_video_boundary(t)
    # An edited audio gain invalidates compact decoder ownership.
    cut['rows'][1][2]['gain_db'] = -3
    apply_patch(project, cut)
    assert state._playback_plan is None


def test_live_pcm_reuse_requires_identical_sample_stream_rate_gain_and_end():
    from twobyteasr.playback.audio_engine import can_keep_live_pcm
    old = dict(source_path='film.mp4', asset_id='film', source_ms=4150, project_ms=2150,
               audio_track_id='A1', track_id='V1', audible=True, paused=False, stream_index=0,
               transport_rate=1, clip_rate=1, playback_rate=1, gain_db=0,
               decoder_span=(2000, 6000, 4000, 8000, 'film', 0, 0.))
    joined = dict(old, project_ms=4150, decoder_span=(0, 8000, 0, 8000, 'film', 0, 0.))
    assert can_keep_live_pcm(old, joined)
    assert can_keep_live_pcm(joined, old)
    for changed in (dict(clip_rate=2, playback_rate=2), dict(stream_index=1), dict(gain_db=-3),
                    dict(source_ms=4149), dict(source_path='different.mp4'), dict(audio_envelopes=[{}]),
                    dict(decoder_span=(0, 7000, 0, 7000, 'film', 0, 0.)), dict(mix_layers=[{}]),
                    dict(av_sync_map={'start': 0}), dict(project_pcm=True), dict(decode_source='copy')):
        assert not can_keep_live_pcm(old, dict(joined, **changed))
    assert not can_keep_live_pcm(dict(old, paused=True), joined)


def test_old_device_queue_must_drain_before_video_resumes():
    from twobyteasr.playback.audio_readiness import audio_readiness
    request = dict(audible=True, source_path='film', session_generation=1, transport_generation=[21, 3])
    state = dict(request, state='BUFFERED', buffer_bytes=192000, paused=True, retiring_output=True)
    assert not audio_readiness(request, state).ready
    state['retiring_output'] = False
    assert audio_readiness(request, state).ready
