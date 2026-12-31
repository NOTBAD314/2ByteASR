"""Playback ownership at the IPC and PCM delivery boundaries. No device or player."""
import json
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.playback.studio_mpv import MpvController, _MpvCommandActor, MpvCommandError


@pytest.fixture
def pipe_player(tmp_path):
    exe = tmp_path / 'mpv.exe'
    exe.write_bytes(b'fixture')
    c = MpvController(exe)
    c._process = SimpleNamespace(poll=lambda: None)
    a = c._actor = object.__new__(_MpvCommandActor)
    a.controller = c
    a._source_generation = c.source_epoch
    a._connection_generation = a._observation_media_epoch = a._property_sequence = 0
    a._properties_lock = threading.Lock()
    a._properties = {}
    a._position_observation = {}
    a._frame_observation = {}
    a._probe = a._active_request = None
    a._command_error_count = 0
    a._pipe = SimpleNamespace(write=lambda data: None)
    a._queue_frame_witness = lambda: None
    a.posts = []
    a.post = lambda fn, **kw: a.posts.append(fn) or True
    c._subtitle_media_path = str(tmp_path / 'film.mov')
    c._subtitle_media_ready = True
    c._clear_owned_overlays = lambda: None
    c._send = a._exchange_on_pipe
    a.events = []
    a._readline_with_timeout = lambda *args, **kw: json.dumps(a.events.pop(0)).encode()
    return c, a


def reply(c, number=1, error='success'):
    return {'request_id': c._request_id + number, 'error': error}


def restart(a):
    a._handle_event({'event': 'seek'})
    a._handle_event({'event': 'playback-restart'})


@pytest.mark.parametrize('limit', [None, 3060])
def test_retired_seek_events_do_not_finish_new_request(pipe_player, limit):
    c, a = pipe_player
    assert c.post_seek(3.0, generation=7, source_out_ms=limit)
    # Messages from the old decoder may arrive during the pause, limit or seek calls.
    old = [{'event': 'seek'}, {'event': 'playback-restart'}]
    if limit is not None:
        a.events.extend(old + [reply(c), reply(c, 2), reply(c, 3)])
    else:
        a.events.extend(old + [reply(c)])
    a.posts.pop(0)()
    a._remember_property('time-pos', 3.058)
    assert not a.position_observation()['seek_completed']
    restart(a)
    a._remember_property('time-pos', 3.0)
    assert a.position_observation()['seek_completed']
    a._handle_event({'event': 'seek'})
    a._remember_property('time-pos', 3.058)
    assert not a.position_observation()['seek_completed']


def test_ignored_or_rejected_seek_cannot_unlock_a_restart(pipe_player):
    c, a = pipe_player
    assert c.post_seek(6.0, generation=9)
    a.events.extend([reply(c, error='command failed')])
    with pytest.raises(MpvCommandError):
        a.posts.pop(0)()
    restart(a)
    a._remember_property('time-pos', 6.04)
    assert not a.position_observation()['seek_completed']


def test_hidden_seek_cannot_be_ready_before_its_own_reply(pipe_player):
    c, a = pipe_player
    c._video_masked = True
    c.post_prepare_gap_exit(1.0)
    a.events.extend([{'event': 'seek'}, {'event': 'playback-restart'}, reply(c)])
    a.posts.pop(0)()
    assert not c._gap_prepared['ready']
    restart(a)
    assert c._gap_prepared['ready']


def test_hidden_picture_expires_on_media_rebind(pipe_player, tmp_path):
    c, a = pipe_player
    c._video_masked = True
    c.post_prepare_gap_exit(1.0)
    a.events.append(reply(c))
    a.posts.pop(0)()
    restart(a)
    c._begin_subtitle_media(str(tmp_path / 'other.mp4'))
    assert c._take_gap_prepared(1.0) is None


@pytest.mark.parametrize('target', [1.0335, 1.034])
def test_paused_gap_exit_does_not_reuse_picture_two_frames_away(pipe_player, target):
    c, a = pipe_player
    c._video_masked = True
    c.post_prepare_gap_exit(1.0)
    a.events.append(reply(c))
    a.posts.pop(0)()
    restart(a)
    calls = []
    c._send = lambda cmd: calls.append(cmd) or {}
    assert c.post_unpark_at(target, generation=4, paused=True)
    a.posts.pop(0)()
    assert ['seek', target, 'absolute+exact'] in calls


@pytest.mark.parametrize('speed', [.5, .75, 1., 1.25, 1.5, 2., 4.])
def test_unchanged_speed_survives_new_media_observation(pipe_player, tmp_path, speed):
    c, a = pipe_player
    a._remember_property('speed', speed)
    c._begin_subtitle_media(str(tmp_path / 'second.mov'))
    assert c.current_speed() == speed


@pytest.mark.parametrize('cut', [0, 3, 9, 10])
def test_w_while_the_meter_runs_returns_only_retained_audio(cut):
    from PySide6.QtMultimedia import QAudioFormat
    from twobyteasr.playback.audio_engine import AudioOutputSpec, _PcmRingDevice
    from twobyteasr.playback.dual_cut import BED, Slot

    spec = AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le')
    ring = _PcmRingDevice(sample_format=spec.sample_format)
    try:
        gen = ring.reset_stream()
        ring.configure_mix(('source', 'bed'), spec, (1., .5))
        ring.publish_enabled = True
        # Use the production slot calculation with a deterministic shared word.
        slot = ring._dual_slot = object.__new__(Slot)
        slot.word = SimpleNamespace(value=0)
        data = np.zeros((480, 2, 2), '<f4')
        data[:, 0, :] = .25
        data[:, 1, :] = .125
        assert ring.append(data.tobytes(), gen, threading.Event(), source_start_ms=3000)
        ring.meter = SimpleNamespace(feed=lambda x: None, take_record=lambda: 1)
        ring.meter_callback = lambda rec: setattr(slot.word, 'value', (gen << 32) | BED | (3000 + cut))
        out = np.frombuffer(ring.readData(480 * 8), '<f4').reshape(-1, 2)
        expected = np.full((480, 2), .0625, '<f4')
        expected[:cut * 48] += .25
        np.testing.assert_array_equal(out, expected)
        assert ring.consumed_bytes == len(out) * 8
    finally:
        ring.close()


def test_normal_seek_invalidates_hidden_picture(pipe_player):
    c, a = pipe_player
    c._video_masked = True
    c.post_prepare_gap_exit(1.0)
    a.events.append(reply(c))
    a.posts.pop(0)()
    restart(a)
    assert c.post_seek(7.125, generation=4)
    a.events.append(reply(c))
    a.posts.pop(0)()
    assert c._take_gap_prepared(1.0) is None


def test_current_late_answer_accepts_only_subsequent_events(pipe_player):
    from twobyteasr.playback.studio_mpv import MpvIPCTimeoutError
    c, a = pipe_player
    c.post_seek(2.5, generation=5)
    def timeout(*args, **kwargs):
        raise MpvIPCTimeoutError('synthetic slow decode')
    a._readline_with_timeout = timeout
    with pytest.raises(MpvIPCTimeoutError):
        a.posts.pop(0)()
    restart(a)
    a._remember_property('time-pos', 2.55)
    assert not a.position_observation()['seek_completed']
    a._heard(reply(c, 0))
    restart(a)
    a._remember_property('time-pos', 2.5)
    assert a.position_observation()['seek_completed']


def test_second_restart_needs_new_seek_evidence(pipe_player):
    c, a = pipe_player
    c.post_seek(2., generation=3)
    a.events.append(reply(c))
    a.posts.pop(0)()
    restart(a)
    a._remember_property('time-pos', 2.)
    assert a.position_observation()['seek_completed']
    a._handle_event({'event': 'seek'})
    a._remember_property('time-pos', 2.058)
    assert not a.position_observation()['seek_completed']


@pytest.mark.parametrize('stamp', [0, 3, 7])
def test_cut_keeps_bed_gain_ramp_and_drops_delayed_previous_ring(stamp):
    from PySide6.QtMultimedia import QAudioFormat
    from twobyteasr.playback.audio_engine import AudioOutputSpec, _PcmRingDevice
    from twobyteasr.playback.dual_cut import BED, Slot

    spec = AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Int16, 2, 's16le')
    ring = _PcmRingDevice()
    try:
        gen = ring.reset_stream()
        ring.configure_mix(('source', 'bed'), spec, (1., .25))
        ring.set_gains({'source': 1., 'bed': .75})
        ring.publish_enabled = True
        slot = ring._dual_slot = object.__new__(Slot)
        slot.word = SimpleNamespace(value=(gen-1) << 32 | BED | 1000)
        audio = np.full((480, 2, 2), .125, '<f4')
        assert ring.append(audio.tobytes(), gen, threading.Event(), source_start_ms=3000)
        calls = []
        def cut(rec):
            calls.append(rec)
            slot.word.value = gen << 32 | BED | (3000 + stamp)
        ring.meter = SimpleNamespace(feed=lambda x: None, take_record=lambda: 1, reset=lambda: None)
        ring.meter_callback = cut
        out = np.frombuffer(ring.readData(480 * spec.bytes_per_frame), '<i2').reshape(-1, 2)
        expected = np.full(480, .75 * .125, '<f4')
        expected[:240] -= .5 * .125 * np.linspace(1., 0., 240, dtype=np.float32)
        expected[:stamp*48] += .125
        np.testing.assert_allclose(out[:, 0], (expected*32767).astype('<i2'), rtol=0, atol=1)
        assert calls == [1]
        ring.reset_stream()
        assert not ring.append(audio.tobytes(), gen, threading.Event())
        assert ring.readData(960) == b''
    finally:
        ring.close()
