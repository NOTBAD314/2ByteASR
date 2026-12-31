"""Same clip and same PTS do not imply that the decoder returned the same pixels."""
from types import SimpleNamespace

from PySide6.QtGui import QImage

from twobyteasr.playback.video_compositor import VideoCompositionScene


def test_paused_chroma_picture_can_change_at_the_same_pts():
    scene = SimpleNamespace(_chroma_cache={})
    keyer = dict(color="#00FF00", similarity=.16, smoothness=.05, spillSuppression=True)
    def draw(image):
        return VideoCompositionScene._chroma_keyed_image(scene, "same-clip", image, keyer, 0)
    image = QImage(144, 90, QImage.Format_ARGB32)
    image.fill(0xffff0000)
    first = draw(image)
    assert draw(image) is first
    image.fill(0xff0000ff)
    second = draw(image)
    print("chroma", first.pixelColor(50, 30).name(), second.pixelColor(50, 30).name())
    assert first.pixelColor(50, 30).red() == 255
    assert second.pixelColor(50, 30).blue() == 255
    assert draw(image) is second


def test_replacing_one_source_retires_its_proxy_and_its_paused_original():
    retired = []
    state = SimpleNamespace(
        _players={"one": SimpleNamespace(path="old-preview.mkv"),
                  "idle": SimpleNamespace(path="original.bmp"),
                  "other": SimpleNamespace(path="B.mp4")},
        _warm_ids={"one", "idle", "other"}, _chroma_cache={"one": 1, "idle": 2, "other": 3},
        _retire=retired.append, hide=lambda: None,
        _rendered_frames=object(), _native_frames=object(),
        _rendered_binding=object(), _render_run_binding=object())
    VideoCompositionScene.retire_media(state, {"original.bmp"}, {"one"})
    assert set(retired) == {"one", "idle"}
    assert state._warm_ids == {"other"} and state._chroma_cache == {"other": 3}
    assert state._rendered_frames is state._native_frames is None
    assert state._render_run_binding is state._rendered_binding is None


def test_offline_generation_keeps_other_slots_and_resumes_at_a_legal_sample(tmp_path):
    from threading import Event, Lock
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.media.media_availability import apply_availability
    from twobyteasr.studio.studio_media_availability import StudioMediaAvailability
    from twobyteasr.studio.studio_media_flow import StudioMediaFlowMixin

    path = str(tmp_path / "a.mov")
    project = SubtitleProject(StudioMedia(path, duration_ms=3600, width=96, height=64))
    project.validate()
    online = dict(path=path, status="available", signature=[42, 1], reason="")
    apply_availability(project, {path: online})
    asset = project.media_pool[0].asset_id
    events, samples, requests = [], [], []
    def noop(*args, **kwargs):
        pass
    timeline = SimpleNamespace(playhead_ms=3600, _project_duration_ms=3600,
        waveform_caches={asset: "old", asset + "#a2": "old second stream", "other": "keep"},
        waveform_clip_keys={}, set_cache=events.append, set_waveform_state=noop)
    page = SimpleNamespace(project=project, timeline=timeline, media_pool_panel=SimpleNamespace(refresh=noop),
        _waveform_generation=4, _waveform_pending_media=[path], _waveform_cancel_event=Event(),
        _waveform_inflight_lock=Lock(), _studio_trace=noop, _studio_mark_startup_milestone=noop,
        _start_next_project_waveform=noop, _sync_multitrack_preview_at=samples.append,
        ensure_active_subtitle_renderer=noop, _generate_project_waveforms=lambda: requests.append("back"),
        _multitrack_preview_target=lambda ms: None if ms >= 3600 else dict(clip_id="p", timeline_in_ms=0,
            timeline_out_ms=3600, source_in_ms=0, source_out_ms=3600, source_ms=ms))
    page._cancel_waveform_jobs = lambda: StudioMediaFlowMixin._cancel_waveform_jobs(page)
    owner = SimpleNamespace(page=page, refresh=noop, banner=SimpleNamespace(isVisible=lambda: False))
    def apply(row):
        StudioMediaAvailability.apply(owner, project, (path,), {path: row})
    apply(dict(path=path, status="missing", reason="gone"))
    assert timeline.waveform_caches == {"other": "keep"}
    assert page._waveform_generation == 5 and not requests
    StudioMediaFlowMixin._waveform_ready(page, 4, path, "full", "stale")
    apply(online)
    assert (timeline.playhead_ms, samples[-1]) == (3600, 3599)
    StudioMediaFlowMixin._waveform_ready(page, 5, path, "full", "stale")
    apply(dict(online, checked_monotonic=456))
    assert page._waveform_generation == 6 and "stale" not in events and requests == ["back"]


def test_last_sample_echo_keeps_the_cursor_but_does_not_override_a_new_seek():
    from twobyteasr.studio.studio_media_availability import StudioMediaAvailability
    from twobyteasr.studio.studio_helpers import format_timeline_timecode
    text = []
    timeline = SimpleNamespace(playhead_ms=3600)
    timeline.set_playhead = lambda ms: setattr(timeline, "playhead_ms", ms)
    page = SimpleNamespace(project=object(), timeline=timeline, video=SimpleNamespace(_paused=True),
                           position_label=SimpleNamespace(setText=text.append),
                           _sync_multitrack_preview_at=timeline.set_playhead)
    StudioMediaAvailability._sync_at_cursor(page, 3600, 3599)
    assert timeline.playhead_ms == 3600 and text == [format_timeline_timecode(3600)]
    page._sync_multitrack_preview_at = lambda ms: timeline.set_playhead(700)
    StudioMediaAvailability._sync_at_cursor(page, 3600, 3599)
    assert timeline.playhead_ms == 700
    page.video._paused = False
    page._sync_multitrack_preview_at = timeline.set_playhead
    StudioMediaAvailability._sync_at_cursor(page, 3600, 3599)
    assert timeline.playhead_ms == 3599 and len(text) == 1
