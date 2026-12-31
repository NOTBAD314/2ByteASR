"""No speaker or external player is used. The media files are local test fixtures."""
import json
import os
import threading
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.playback import av_audio_decoder as decoder
from twobyteasr.playback.audio_engine import StudioAudioEngine, _AudioEngineWorker
from twobyteasr.playback.audio_process import AudioProcessBridge


def _source(tmp_path, value=1000):
    path = tmp_path / 'sample.wav'
    with wave.open(str(path), 'wb') as f:
        f.setparams((1, 2, 48000, 0, 'NONE', ''))
        f.writeframes(np.full(48000, value, '<i2').tobytes())
    return path


def test_negative_audio_lane_is_not_the_last_stream(tmp_path):
    path = _source(tmp_path)
    with pytest.raises(ValueError, match='audio stream'):
        decoder.AvSource(path, -1).close()


def test_acquire_checks_expiration_before_same_path_reuse(tmp_path):
    path = _source(tmp_path)
    cache = decoder.AvSourceCache()
    prior = cache.acquire(path, 0)
    cache.release(prior)
    prior.last_used -= decoder.IDLE_CLOSE_SECONDS + 1
    again = cache.acquire(path, 0)
    try:
        assert again is not prior
        assert cache.opened == 2 and cache.reused == 0
    finally:
        cache.release(again)
        cache.close_all()


def test_late_feeder_cannot_put_previous_project_back_in_cache(tmp_path):
    path = _source(tmp_path)
    cache = decoder.AvSourceCache()
    old = cache.acquire(path, 0)
    cache.close_all()  # worker's bounded join expired; current lane still owns its decoder
    new = cache.acquire(path, 0)
    cache.release(new)
    cache.release(old)
    item = cache.acquire(path, 0)
    try:
        assert item is new
        assert item is not old
    finally:
        cache.release(item)
        cache.close_all()
    path.unlink()


def test_late_open_after_close_does_not_pin_the_file(tmp_path, monkeypatch):
    path = _source(tmp_path)
    cache = decoder.AvSourceCache()
    entered = threading.Event()
    resume = threading.Event()
    real = decoder.AvSource
    def slow_open(*args):
        entered.set()
        assert resume.wait(3)
        return real(*args)
    monkeypatch.setattr(decoder, 'AvSource', slow_open)
    finished = threading.Event()
    def action():
        cache.release(cache.acquire(path, 0))
        finished.set()
    thread = threading.Thread(target=action, daemon=True)
    thread.start()
    try:
        assert entered.wait(3)
        cache.close_all()
        resume.set()
        thread.join(4)
        assert finished.is_set()
        assert cache.idle_count() == 0
        os.remove(path)
    finally:
        resume.set()
        thread.join(4)
        cache.close_all()


def test_stale_request_cannot_clear_current_sync_map(tmp_path):
    w = _AudioEngineWorker(tmp_path / 'unneeded')
    w._session_generation = 8
    marker = w._av_sync_map = object()
    completed = []
    w.synchronize_complete.connect(lambda: completed.append(1))
    w.synchronize({'session_generation': 7, 'paused': True})
    assert w._av_sync_map is marker
    assert completed == [1]


def test_retired_bridge_packet_is_acknowledged_without_delivery(tmp_path):
    bridge = AudioProcessBridge(tmp_path / 'unused')
    bridge._session = 5
    sent, done = [], []
    bridge.connection = SimpleNamespace(send_bytes=sent.append)
    bridge._ensure = lambda epoch: None
    bridge.synchronize_complete.connect(lambda: done.append(1))
    bridge.synchronize({'session_generation': 4, 'audible': True, 'source_ms': 200})
    assert bridge._session == 5
    assert not sent and done == [1]


def _engine():
    e = SimpleNamespace(_output_suppressed=False, _av_sync_map_payload=None, _draining=False,
                        _last_source_request=None, _request_generation=0, _session_generation=1,
                        _shutdown_requested=False, _worker=None, _pending_sync=None, _last_payload={},
                        _last_transition=None, parent=lambda: None)
    e._flush_sync = lambda: None
    e.synchronize = lambda *a, **kw: StudioAudioEngine.synchronize(e, *a, **kw)
    return e


@pytest.mark.parametrize('mix', [False, True])
@pytest.mark.parametrize('change', [{'stream_index': 1}, {'stream_start_ms': 80.},
                                    {'source_path': 'next.mov'}, {'playback_rate': 1.5}])
def test_decoder_identity_follows_audio_stream_and_clock(mix, change):
    e = _engine()
    row = dict(clip_id='clip', audio_clip_id='voice', audio_track_id='A2', source_path='sample.mov',
               stream_index=0, stream_start_ms=0., source_ms=42, playback_rate=1., source_out_ms=1000)
    def submit(item):
        if mix:
            other = dict(row, audio_track_id='A1', audio_clip_id='source')
            StudioAudioEngine.synchronize_mix(e, [other, item], paused=False, transport_rate=1.25, volume=1.)
        else:
            e.synchronize(item, audible=True, paused=False, transport_rate=1.25, volume=1.)
        return e._last_payload['transport_generation']
    first = submit(row)
    assert first == submit(dict(row, source_ms=51, gain_db=-6))
    assert first != submit(dict(row, **change))


@pytest.mark.parametrize('mix', [False, True])
def test_worker_never_reuses_pcm_after_lane_switch(tmp_path, mix):
    w = _AudioEngineWorker(tmp_path / 'not-used')
    starts = []
    def start(path, ms, speed):
        w._source_path, w._source_start_ms, w._effective_rate = path, ms, speed
        w.process = SimpleNamespace(poll=lambda: None)
        starts.append([r['stream_index'] for r in w._mix_layers] if mix else [w._stream_index])
    w._start_decoder = start
    w._emit = lambda *args, **kw: None
    w._trace_decoder = lambda *args, **kw: None
    for stream in [0, 0, 1, 1, 0]:
        base = dict(source_path='a.mov', audio_track_id='A1', audio_clip_id='c1', stream_index=0,
                    source_ms=80, paused=True, audible=True, session_generation=2, transport_generation=(1, 1))
        payload = dict(base, mix_layers=[base, dict(base, audio_track_id='A2', audio_clip_id='c2', stream_index=stream)]) if mix else dict(base, stream_index=stream)
        w.synchronize(payload)
    assert starts == ([[0, 0], [0, 1], [0, 0]] if mix else [[0], [1], [0]])


def test_new_session_may_replace_the_unload_during_coalescing(tmp_path):
    w = _AudioEngineWorker(tmp_path / 'not-used')
    cache = w._av_cache = decoder.AvSourceCache()
    path = _source(tmp_path)
    cache.release(cache.acquire(path, 0))
    w._session_generation = 3
    w._av_rejected.add('previous')
    w._rejected_seek_copies.add('rejected')
    w._decode_recoveries.append(1.)
    w._start_decoder = lambda *args: None
    w._trace_decoder = w._emit = lambda *a, **kw: None
    try:
        w.synchronize(dict(session_generation=4, paused=True, audible=True, source_path='fresh.wav'))
        assert cache.idle_count() == 0
        assert not (w._av_rejected or w._rejected_seek_copies or w._decode_recoveries)
    finally:
        cache.close_all()


@pytest.mark.parametrize('rate', [.5, .75, 1., 1.25, 1.5, 2., 4.])
def test_recovery_does_not_replay_past_exclusive_outpoint(tmp_path, monkeypatch, rate):
    from twobyteasr.playback import audio_process
    bridge = AudioProcessBridge(tmp_path / 'unused')
    bridge._endpoint_generation = 1
    sent = []
    bridge.connection = SimpleNamespace(send_bytes=lambda raw: sent.append(json.loads(raw)['payload']))
    bridge._ensure = lambda epoch: setattr(bridge, '_endpoint_generation', 2)
    monkeypatch.setattr(audio_process, 'time', SimpleNamespace(monotonic=lambda: 20.))
    request = dict(session_generation=1, submitted_monotonic=19.9, audible=True, paused=False,
                   source_path='first.mov', source_ms=2990, source_out_ms=3000, project_ms=1200,
                   playback_rate=1., transport_rate=rate)
    bridge.synchronize(request)
    assert sent and not sent[0].get('audible')
    assert request['source_ms'] == 2990 and request['project_ms'] == 1200


@pytest.mark.parametrize('rate', [.5, .75, 1., 1.25, 1.5, 2., 4.])
def test_recovery_reanchors_to_still_valid_music_without_mutating_request(tmp_path, monkeypatch, rate):
    from twobyteasr.playback import audio_process
    bridge = AudioProcessBridge(tmp_path / 'test')
    bridge._endpoint_generation = 1
    sent = []
    bridge.connection = SimpleNamespace(send_bytes=lambda raw: sent.append(json.loads(raw)['payload']))
    bridge._ensure = lambda epoch: setattr(bridge, '_endpoint_generation', 2)
    monkeypatch.setattr(audio_process, 'time', SimpleNamespace(monotonic=lambda: 12.))
    original = dict(source_path='old.mov', source_ms=490, source_out_ms=500, project_ms=490,
                    stream_index=1, playback_rate=1., audio_clip_id='a', decoder_span=['a', 'v', 0, 500])
    bed = dict(source_path='bed.wav', source_ms=1000, source_out_ms=6000, project_ms=490,
               playback_rate=.5, audio_clip_id='b')
    request = dict(original, session_generation=1, submitted_monotonic=11.5, audible=True, paused=False,
                   transport_rate=rate, clip_rate=1., mix_layers=[original, bed])
    bridge.synchronize(request)
    assert len(sent)==1
    got=sent[0]
    assert got['audible'] and got['source_path']=='bed.wav' and got['clip_rate']==.5
    assert got['source_ms']==int(1000+250*rate) and got['project_ms']==int(490+500*rate)
    assert got['session_generation']==1 and got['audio_clip_id']=='b'
    assert 'decoder_span' not in got and 'stream_index' not in got
    assert len(got['mix_layers'])==1 and got['mix_layers'][0]['source_ms']==got['source_ms']
    assert request['source_path']=='old.mov' and bed['source_ms']==1000
