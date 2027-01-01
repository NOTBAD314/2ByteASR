"""Timing and handoff contracts for the player, without a real decoder or account."""
from fractions import Fraction
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.playback_clock import PlaybackClock
from twobyteasr.playback.playback_plan import playback_plan, source_rates, invalidate_playback_plan
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.rendering.caption_scene import CaptionScene
from twobyteasr.studio.studio_cut_preview import StudioCutPreview
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline.caption_frame_time import observed_frame_ms, observed_project_ms
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class Page(QObject, StudioPlaybackFlowMixin, StudioVideoFlowMixin):
    def _multitrack_preview_target(self, at):
        return None


def page_for(path):
    project = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=90_000),
                              cues=[StudioCue("cue", 1001, 3000, "A")])
    project.validate()
    project.render_settings["fps"] = 120
    project.media_pool[0].video_metadata.update(fps=25)
    page = Page()
    page.project = project
    page.timeline = NS(playhead_ms=1009)
    page.session = NS(runtime=state_for(project))
    page.video = NS(_paused=False, _playback_clock=PlaybackClock(now=0.), _media_path=str(path),
                    _playback_rate=1., _media_has_video=True, _observe_cached_video_clock=lambda: None)
    page._revision_store = NS(render=NS(mapping_revision=1))
    return page


def observe(clock, milliseconds, seq=1):
    _, accepted, why = clock.observe(milliseconds, source_generation=clock.generation,
                                     actor_sequence=seq, paused=False, seeking=False, playback_rate=1.,
                                     observed_monotonic_ts=1., observed_perf_counter_ts=20.,
                                     now=1., decoder_owned=True)
    assert accepted, why
    clock.sample_presentation(now=1.010)


@pytest.mark.parametrize("rate", [None, Fraction(25), Fraction(60000, 1001)])
def test_irregular_pts_do_not_follow_wall_time_or_average_fps(rate):
    clock = PlaybackClock(now=0.)
    observe(clock, 999.75)
    assert clock.snapshot().presentation_media_ms > 1000
    assert clock.media_frame_ms(rate) == 999.75
    assert clock.milliseconds_until_media_frame(1020, rate, now_perf=20.01) == pytest.approx(10.25)
    clock.begin_seek(5000, now=1.1)
    assert clock.media_frame_ms(rate) == 5000
    clock.begin_unattached_position(6000, paused=False)
    assert clock.media_frame_ms(rate) == 6000


def test_preserve_ntsc_ipc_precision_without_snapping_a_real_offset():
    ntsc = Fraction(60000, 1001)
    assert observed_frame_ms(1017.683, ntsc) == Fraction(61061, 60)
    assert observed_frame_ms(1017.689, ntsc) == 1017.689
    assert observed_frame_ms(1001., Fraction(25)) == 1001.
    assert observed_frame_ms(1001., None) == 1001.


def test_pool_index_no_rescan_and_refresh_on_same_length_relink(app, tmp_path):
    class Pool(list):
        scans = 0

        def __iter__(self):
            self.scans += 1
            return super().__iter__()

    page = page_for(tmp_path / "ref.mp4")
    project = page.project
    path = str(tmp_path / "B.mp4")
    project.media_pool = pool = Pool([*project.media_pool, MediaAsset("b", path,
                                   video_metadata=dict(frame_rate="60000/1001"))])
    playback_plan(project)
    pool.scans = 0
    clock = page.video._playback_clock
    observe(clock, 999.75)
    assert page._caption_clock_rate() == 25
    page._active_video_preview_source_path = path.lower().replace("\\", "/")
    page._active_video_preview_asset_id = "b"
    for i in range(100):
        assert page._caption_clock_rate() == Fraction(60000, 1001)
        page._arm_caption_boundary(i)
        page._caption_observation_ready(dict(actor_sequence=i+1, source_generation=0))
        page._subframe_seam_target(i)
        assert page._caption_sample_ms() == 999.75
    assert pool.scans == 0
    assert page._caption_boundary_deadline[2] == 1001
    pool[-1].video_metadata.update(vfr=True)
    assert page._caption_clock_rate() is None
    pool[-1] = MediaAsset("b", path, fingerprint="relinked", video_metadata=dict(fps=24))
    page._revision_store.render.mapping_revision += 1
    assert page._caption_clock_rate() == 24
    assert pool.scans == 1
    page._caption_boundary_due()
    assert page._caption_boundary_deadline is None
    invalidate_playback_plan(project, "undo")
    pool[-1].video_metadata = {}
    assert page._caption_clock_rate() is None
    assert page._caption_sample_ms() == 999.75
    page.video._clock_only = True
    assert page._caption_sample_ms() == 1009


def test_two_assets_with_the_same_path_use_the_chosen_identity(app, tmp_path):
    source = str(tmp_path / "shared.mp4")
    page = page_for(source)
    page.project.media_pool.append(MediaAsset("duplicate", source, video_metadata=dict(fps=50, vfr=True)))
    playback_plan(page.project)
    assert source_rates(page.project, source) == (25, 25)
    assert source_rates(page.project, source, asset_id="duplicate") == (50, None)


def test_mapped_deadline_and_sample_keep_fractional_piece_position(app, tmp_path):
    source = str(tmp_path / "source.mp4")
    page = page_for(source)
    segment = VideoSegment("retained", source, 7508, 9008, 500, 1500)
    store_sequence(page.project, EditSequence(source_path=source, source_duration_ms=90000, segments=[
        VideoSegment("first", source, 7508, 8008, 0, 500), segment]))
    page._active_video_preview_clip_id = segment.id
    page._playback_mode = "mapped"
    observe(page.video._playback_clock, 8259.125)
    assert page._caption_sample_ms() == pytest.approx(1000.75)
    page._arm_caption_boundary(1000)
    assert page._caption_boundary_deadline[2] == Fraction(16519, 2)
    page._caption_boundary_timer.stop()
    assert observed_project_ms(segment, 9008) is None
    observe(page.video._playback_clock, 9008, seq=2)
    assert page._caption_sample_ms(1500) == 1500


@pytest.mark.parametrize("mode", ["multitrack", "cut_preview"])
def test_retimed_canvas_already_publishes_project_time(mode, app, tmp_path):
    page = page_for(tmp_path / "master.mp4")
    page._playback_mode = mode
    observe(page.video._playback_clock, 1000.0005)
    assert page._caption_clock_rate() is None
    assert page._caption_sample_ms() == 1000.0005


def test_first_play_only_primes_two_cards_and_yields_to_active_seek():
    calls = []
    page = NS(session=NS(runtime=NS(started_by=lambda ms: 1, _cue_starts=[0, 125, 380, 660])),
              _revision_store=NS(render=NS(mapping_revision=7, visual_revision=2)),
              _caption_seek_preparation=NS(pending=dict(phase="prepare")))
    scene = NS(page=page, active=True, closed=False, _started_playing=False,
               _primed=None, wanted_times=[], warm_times=calls.append)
    rect = NS(getRect=lambda: (0, 0, 1280, 720))
    CaptionScene._prime_first_play(scene, 45, rect)
    assert not calls
    page._caption_seek_preparation.pending = None
    for _ in range(8):
        CaptionScene._prime_first_play(scene, 45, rect)
    assert calls == [(125, 380)]
    page._revision_store.render.visual_revision += 1
    CaptionScene._prime_first_play(scene, 45, rect)
    scene._started_playing = True
    page._revision_store.render.mapping_revision += 1
    CaptionScene._prime_first_play(scene, 45, rect)
    assert calls == [(125, 380)] * 2


def test_gap_handoff_is_coalesced_and_a_new_intent_cancels_it(app, tmp_path):
    from tests.test_cut_preview import project_for
    page = QWidget()
    page.project = project_for(tmp_path / "source.mp4", [(0, 700), (1300, 2000)])
    page._close_requested = False
    page.video = NS(_paused=True, playback_intended=False, _navigation_visible=True,
                    playback_source_dead=False, _startup_state="READY", _seek_hold_active=False,
                    _buffered_play_pending=False, playback_position_snapshot=lambda: NS(exact_seek_pending=False))
    page.timeline = NS(playhead_ms=201)
    page.show()
    cut = StudioCutPreview(page, automatic=True)
    try:
        p = page.project
        p.video_tracks[0].clips[1].timeline_in_ms = 1300
        p.video_tracks[0].clips[1].timeline_out_ms = 2000
        plan = playback_plan(p)
        spec = cut._request(p, plan)
        assert cut._has_gap
        cut.ready = (plan, spec, "preview.edl")
        cut.settle()
        assert cut.settling.isActive() and cut.settling.interval() < cut.SETTLE_MS
        timer_id = cut.settling.timerId()
        cut.settle()
        assert cut.settling.timerId() == timer_id
        calls = []
        cut.bind = lambda point: calls.append(point)
        page.video.playback_intended = True
        cut._settled()
        assert calls == []
        page.video.playback_intended = False
        cut._settled()
        assert calls == [201]
    finally:
        cut.close()
        page.close()


@pytest.mark.parametrize("shape", [(640, 360, 25), (360, 640, 30), (1280, 720, 60)])
def test_matching_gap_decodes_ten_seconds_of_true_black_with_no_pts_hole(tmp_path, shape):
    import av
    from twobyteasr.playback import project_edl

    path = project_edl._black_clip(tmp_path, shape)
    assert project_edl._black_clip(tmp_path, shape) == path
    width, height, fps = shape
    with av.open(path) as movie:
        assert movie.duration == 10_000_000
        last = None
        for idx, frame in enumerate(movie.decode(video=0)):
            assert frame.width == width and frame.height == height
            assert frame.pts * frame.time_base == Fraction(idx, fps)
            if idx in (0, fps * 5, fps * 10 - 1):
                assert not frame.to_ndarray(format="rgb24").any()
            last = idx
        assert last == fps * 10 - 1


def test_leading_trailing_and_adjacent_gaps_reuse_nearest_shape_and_preserve_pcm(tmp_path):
    import json
    from pathlib import Path
    from twobyteasr.playback import project_edl
    from twobyteasr.playback.cut_preview import CutRun

    source = tmp_path / "inputs"
    source.mkdir()
    left = project_edl._black_clip(source, (320, 180, 24))
    right = project_edl._black_clip(source, (640, 360, 30))
    rows = [("", 100), (left, 400), ("", 150), ("", 200), (right, 450), ("", 10200)]
    runs = tuple(CutRun(path, 0, duration, None, 0.) for path, duration in rows)
    sound = ((100, 500, 0, "A1", left, 0, 0., []),)
    spec = project_edl.EditList("V1", runs, sum(d for _, d in rows), sound)
    path = project_edl.prepare(spec, tmp_path)
    lines = path.read_text("utf8").splitlines()[1:]
    assert len(lines) == 7
    for i in (0, 2, 3):
        assert "/gap-320x180-24.mp4" in lines[i]
    for i in (5, 6):
        assert "/gap-640x360-30.mp4" in lines[i]
    assert [float(s.rsplit(",", 1)[1]) for s in lines] == [.1, .4, .15, .2, .45, 10., .2]
    assert json.loads(path.with_suffix(".pcm.json").read_text("utf8")) == [list(sound[0])]
    assert Path(project_edl._black_clip(tmp_path, (1280, 720, 60))).name == "gap.mp4"


def test_4k_and_odd_geometry_keep_bounded_fallback_and_raw_origin(monkeypatch):
    from contextlib import nullcontext
    from twobyteasr.playback import project_edl
    import av

    for width, height, rate, expected in [
            (3840, 2160, 60, None), (321, 180, 30, None),
            (1920, 1080, Fraction(30000, 1001), (1920, 1080, 30)),
            (1280, 720, Fraction(24000, 1001), (1280, 720, 24))]:
        stream = NS(codec_context=NS(name="h264"), width=width, height=height,
                    pix_fmt="yuv420p", average_rate=rate)
        movie = NS(streams=NS(video=[stream]), start_time=7_000_000)
        monkeypatch.setattr(av, "open", lambda path: nullcontext(movie))
        assert project_edl._source_info("example", width, height) == (7000., expected)


def test_plan_reads_replaced_probe_without_iterating_pool_or_rounding_vfr(app, tmp_path):
    page = page_for(tmp_path / "source.mp4")
    project = page.project
    asset = project.media_pool[0]
    asset.video_metadata["fps"] = "24000/1001"
    plan = playback_plan(project)
    assert plan.frame_ms == pytest.approx(1001 / 24.)
    assert page._caption_clock_rate() == Fraction(24000, 1001)

    class Guard(list):
        def __iter__(self):
            pytest.fail("scanned all media when a new observation arrived")

    project.media_pool = Guard(project.media_pool)
    project.media_pool[0] = MediaAsset(asset.asset_id, asset.canonical_source,
                                       fingerprint="reprobed", video_metadata=dict(fps=60, vfr=True))
    assert page._caption_clock_rate() is None
    observe(page.video._playback_clock, 999.999)
    assert page._caption_sample_ms() == 999.999
    assert observed_frame_ms(999.999, 25) == 999.999


def test_ctrl_f_can_claim_a_deferred_hidden_panel_during_playback(app):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage

    class Owner(QObject):
        _advance_find_preparation = SubtitleStudioPage._advance_find_preparation
        _prepare_find_dialog = SubtitleStudioPage._prepare_find_dialog

    calls = []
    owner = Owner()
    owner.video = NS(_paused=False, playback_intended=True)
    owner._close_requested = False
    dialog = owner._preparing_find_dialog = NS(
        advance_preparation=lambda: pytest.fail("polished the hidden dialog while playing"),
        finish_preparation=lambda: calls.append("finish"))
    owner._install_find_dialog = lambda value: calls.append(value)
    owner._advance_find_preparation()
    assert owner._find_preparation_waiting and not calls
    assert owner._prepare_find_dialog() is dialog
    owner._advance_find_preparation()
    assert calls == ["finish", dialog] and owner._preparing_find_dialog is None


def test_close_during_deferred_find_retires_hidden_form(app):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    retired = []
    owner = NS(_close_requested=True, _preparing_find_dialog=NS(deleteLater=lambda: retired.append(True)))
    SubtitleStudioPage._advance_find_preparation(owner)
    assert retired == [True] and owner._preparing_find_dialog is None


def test_opening_in_a_gap_primes_first_two_even_if_cache_is_hot(app):
    from tests.test_caption_scene_handoff import _page
    page = _page()
    page.video._paused = True
    page.project.cues = page.project.cues[1:]
    page.session.runtime = state_for(page.project)
    scene = CaptionScene(page)
    scene.active = True
    calls = []
    scene.warm_times = lambda times: calls.append(tuple(times))
    try:
        for ms in (0, 1, 2):
            assert scene.present([], ms)
        assert calls == [(1000, 3000)]
    finally:
        scene.close()


def test_close_retires_timer_and_queued_caption_observations(app, tmp_path):
    page = page_for(tmp_path / "closing.mp4")
    controller = page.video.controller = NS(observed_position=lambda: {})
    observe(page.video._playback_clock, 400)
    page._arm_caption_boundary(400)
    assert page._caption_boundary_timer.isActive()
    assert page._caption_boundary_deadline
    late = controller._position_observer
    page.video._observe_cached_video_clock = lambda: pytest.fail("read a retired decoder")
    page._closing_project = True
    page._caption_boundary_due()
    assert page._caption_boundary_deadline is None
    page._close_requested = True
    page._retire_caption_clock()
    assert not page._caption_boundary_timer.isActive()
    assert controller._position_observer is page._caption_frame_bridge is None
    late(dict(actor_sequence=12, source_generation=0))
    page._arm_caption_boundary(400)
    assert not page._caption_boundary_timer.isActive()


def test_in_place_reorder_and_relink_before_mapping_notification(app, tmp_path):
    page = page_for(tmp_path / "main.mp4")
    pool = page.project.media_pool
    pool[0].video_metadata.update(frame_rate="24000/1001")
    other = MediaAsset("other", "other.mp4", video_metadata=dict(fps=60))
    pool.append(other)
    plan = playback_plan(page.project)
    assert plan.frame_ms == pytest.approx(1001/24.)
    assert source_rates(page.project, "other.mp4") == (60, 60)
    pool.reverse()
    assert source_rates(page.project, "other.mp4") == (60, 60)
    other.canonical_source = "moved.mp4"
    other.video_metadata.update(fps=48)
    assert source_rates(page.project, "moved.mp4") == (48, 48)
    assert source_rates(page.project, "other.mp4") == (None, None)


def test_failed_switch_does_not_commit_requested_asset_id(app, tmp_path, monkeypatch):
    from tests.test_gap_keepalive_20261206 import _page, _seam_project
    page = _page(_seam_project(tmp_path, gap_ms=500), monkeypatch)
    try:
        page._resolve_multitrack_preview(3000)
        old = page._active_video_preview_source_path, page._active_video_preview_asset_id
        assert old[0] and old[1]
        page.video.switch_media_at_async = page.video.switch_media_async = lambda *a, **kw: False
        assert page._resolve_multitrack_preview(8300) is None
        assert (page._active_video_preview_source_path, page._active_video_preview_asset_id) == old
        page._resolve_multitrack_preview(6700)
        assert page._active_video_preview_asset_id is None
    finally:
        page.close_page()
        page.deleteLater()


def test_replaced_file_retires_edl_probe_and_previously_bound_map(tmp_path):
    import os
    from pathlib import Path
    from twobyteasr.playback import project_edl
    from twobyteasr.playback.cut_preview import CutRun
    from twobyteasr.system.cache_identity import file_revision

    media = Path(project_edl._black_clip(tmp_path, (320, 180, 30)))
    path = str(media)
    run = CutRun(path, 0, 400, None, 0.)
    spec = project_edl.EditList('v', (run, CutRun('', 0, 200, None, 0.)), 600, None)
    project = NS(_media_availability={path: dict(file_revision=file_revision(path))})
    old = project_edl._with_versions(project, spec)
    project_edl.prepare(old, tmp_path)
    misses = project_edl._source_info.cache_info().misses
    before = media.stat()
    replacement = tmp_path / 'replacement.mp4'
    replacement.write_bytes(media.read_bytes())
    replacement.replace(media)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    project._media_availability[path]['file_revision'] = file_revision(path)
    new = project_edl._with_versions(project, spec)
    assert new != old
    project_edl.prepare(new, tmp_path)
    assert project_edl._source_info.cache_info().misses > misses
    plan = NS(project_identity=1)
    controller = NS(automatic=True, requested=(plan, new), bound=(plan, old, 'stale'))
    assert StudioCutPreview._film(controller) is None
    controller.bound = (plan, new, 'current')
    assert StudioCutPreview._film(controller) is new
