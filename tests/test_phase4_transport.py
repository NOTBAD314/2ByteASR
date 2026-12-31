"""Studio play/pause should reuse only the confirmed, current EDL prebuffer."""

from types import SimpleNamespace as NS
import time

import pytest

from twobyteasr.playback.audio_engine import StudioAudioEngine, _AudioEngineWorker
from twobyteasr.projects.studio_revisions import freeze_json
from twobyteasr.studio import studio_playback_flow as playback
from twobyteasr.studio.studio_ass_flow import StudioAssFlowMixin, _authored_style_ids


class AudioProbe:
    synchronize = StudioAudioEngine.synchronize
    _synchronize_complete = StudioAudioEngine._synchronize_complete
    _flush_sync = StudioAudioEngine._flush_sync
    _endpoint_observation_current = StudioAudioEngine._endpoint_observation_current
    playback_readiness = StudioAudioEngine.playback_readiness
    ready_for_playback = StudioAudioEngine.ready_for_playback

    def __init__(self):
        self.sent, self.wakes = [], []
        self._sync_call = NS(emit=self.sent.append)
        self.telemetry_changed = NS(emit=self.wakes.append)
        self.video = NS(_playback_clock=NS(generation=6), _buffered_play_pending=True)
        self._worker = NS(_control_epoch=2, _endpoint_generation=1, _ack_pending=False, _broken=False)
        self._session_generation, self._request_generation = 1, 0
        self._edl_pause_id = 0
        self._pending_sync = self._last_source_request = self._av_sync_map_payload = None
        self._draining = self._sync_inflight = self._shutdown_requested = False
        self._last_payload, self._telemetry = {}, {}
        self.layer = dict(source_path="preview.edl", source_ms=400, project_ms=400,
                          project_pcm=True, clip_id="cut", source_out_ms=8000)

    def parent(self):
        return self

    def prepare(self, *, paused=True, rate=1.):
        self.synchronize(self.layer, audible=True, paused=paused, transport_rate=rate, volume=.8)

    def buffered(self):
        self.prepare()
        self._telemetry = dict(state="PAUSED", paused=True, endpoint_generation=1,
                               endpoint_alive=True, session_generation=1, source_path="preview.edl",
                               transport_generation=[6, 0], buffer_bytes=48000, requested_source_ms=400,
                               edl_pause_id=self.sent[0]["edl_pause_id"],
                               device_checked_at=time.monotonic())


def test_paused_control_ack_wakes_pending_play_and_identical_prepare_does_not_block_it_again():
    engine = AudioProbe()
    engine.buffered()
    assert not engine.ready_for_playback()
    engine._synchronize_complete()
    assert engine.wakes == [engine._telemetry]
    engine.prepare()
    assert len(engine.sent) == 1 and engine.ready_for_playback()
    engine.prepare(paused=False)
    assert len(engine.sent) == 2 and not engine.sent[-1]["paused"]


@pytest.mark.parametrize("change", [
    lambda eng: setattr(eng, "_session_generation", 2),
    lambda eng: setattr(eng.video._playback_clock, "generation", 7),
    lambda eng: setattr(eng._worker, "_control_epoch", 3),
    lambda eng: setattr(eng._worker, "_endpoint_generation", 2),
    lambda eng: setattr(eng._worker, "_broken", True),
    lambda eng: eng._telemetry.update(state="RETRYING"),
    lambda eng: eng._telemetry.update(buffer_bytes=0),
    lambda eng: eng._telemetry.update(device_checked_at=0),
    lambda eng: eng._telemetry.update(sink_error="IOError"),
    lambda eng: eng._telemetry.update(edl_pause_id=0),
    lambda eng: eng._telemetry.update(decoder_eof=True),
    lambda eng: eng._telemetry.update(requested_source_ms=401),
    lambda eng: eng._telemetry.update(endpoint_alive=False),
    lambda eng: eng._telemetry.update(transport_generation=[5, 0]),
    lambda eng: eng.layer.update(source_ms=401),
    lambda eng: eng.layer.update(gain_db=-1.),
    lambda eng: eng.layer.update(source_path="revised.edl"),
    lambda eng: eng.layer.update(project_pcm=False),
])
def test_changed_or_unconfirmed_owner_requires_fresh_prepare(change):
    engine = AudioProbe()
    engine.buffered()
    engine._synchronize_complete()
    change(engine)
    engine.prepare()
    assert len(engine.sent) == 2 and not engine.ready_for_playback()


def test_late_ack_cannot_authorize_new_rate_or_release_another_pending_control():
    engine = AudioProbe()
    engine.buffered()
    engine.prepare(rate=2.)
    engine._synchronize_complete()
    assert not engine.wakes and not engine.ready_for_playback()
    assert engine.sent[-1]["transport_rate"] == 2.
    assert engine.sent[0]["edl_pause_id"] != engine.sent[1]["edl_pause_id"]
    engine._synchronize_complete()
    assert not engine.wakes and not engine.ready_for_playback()


def test_retry_gets_a_distinct_control_even_for_an_identical_layer():
    engine = AudioProbe()
    engine.buffered()
    engine.video._buffered_play_pending = False
    engine._synchronize_complete()
    engine._retry_call = NS(emit=lambda: None)
    engine.video._buffered_play_pending = True
    previous = engine._telemetry
    StudioAudioEngine.retry_playback_output(engine)
    assert engine.sent[-1]["edl_pause_id"] != previous["edl_pause_id"]
    engine._telemetry = previous
    engine._synchronize_complete()
    assert not engine.wakes
    engine.prepare()
    assert len(engine.sent) == 3


def test_worker_reports_dispatched_control_id_on_paused_and_buffered_events(tmp_path):
    engine = AudioProbe()
    engine.prepare()
    worker = _AudioEngineWorker(tmp_path / "unused.exe")
    worker._has_audio = lambda _: True
    worker._start_decoder = lambda *args: None
    reports = []
    worker.telemetry.connect(reports.append)
    worker.synchronize(engine.sent[0])
    worker._emit("BUFFERED")
    worker._emit("BUFFERED")
    assert [item["state"] for item in reports] == ["PAUSED", "BUFFERED", "BUFFERED"]
    assert all(item["edl_pause_id"] == engine.sent[0]["edl_pause_id"] for item in reports)
    assert reports[-1]["telemetry_partial"] and not reports[-1]["buffer_bytes"]


def test_hot_play_and_pause_need_no_duration_scan(monkeypatch):
    sent = []
    video = NS(controller=object(), at_eof=False, set_paused=sent.append,
               playback_position_snapshot=lambda: NS(paused=not sent))
    page = NS(project=object(), video=video, _sync_play_button=lambda _: None)
    monkeypatch.setattr(playback, "timeline_duration_ms", lambda _: pytest.fail("full duration read"))
    for _ in range(2):
        playback.StudioPlaybackFlowMixin._toggle_playback(page)
    assert sent == [False, True]


def test_stale_ass_completion_cannot_clear_busy_or_restart_compilation():
    starts = []
    owner = NS(_ass_generation=8, _ass_worker_running=True, _close_requested=False,
               _preview_timer=NS(start=lambda: starts.append(True)))
    StudioAssFlowMixin._ass_ready(owner, 7, "stale.ass")
    StudioAssFlowMixin._ass_failed(owner, 7, "stale")
    assert owner._ass_worker_running and not starts


def test_native_recipes_are_routed_once_and_unused_advanced_recipe_is_not_lost(monkeypatch):
    from twobyteasr.studio import studio_ass_flow
    monkeypatch.setattr(studio_ass_flow, "route_recipe", lambda _: NS(engine="native"))
    owner = NS()
    native = {"plain": {"engine": "native"}}
    revision = NS(style_recipes=freeze_json(native), cues=(NS(style_id="plain"),))
    assert not _authored_style_ids(owner, revision)
    revision.cues = None  # Native-only edit must not enumerate all the cue DTOs.
    assert not _authored_style_ids(owner, revision)
    revision.style_recipes = freeze_json({**native, "web": {"engine": "remotion"}})
    revision.cues = (NS(style_id="plain"),)
    assert not _authored_style_ids(owner, revision)
    revision.cues = (NS(style_id="web-cue-42"),)
    assert _authored_style_ids(owner, revision) == {"web-cue-42"}
