"""Playback delivery during edits: what is played, what can still be stopped, what cannot be taken back.

Everything here is synthetic. A PCM sample says which clip it is from and which frame it is, a fake player
answers with events in a given order. No device, no video file and no clock take part, so a failure repeats.
"""
from __future__ import annotations

import json
import queue
import random
import subprocess
import sys
import threading
import time
import wave
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtMultimedia import QAudioFormat

from twobyteasr.playback import audio_engine
from twobyteasr.playback.audio_engine import AudioOutputSpec, _AudioEngineWorker, _PcmRingDevice

APP = QCoreApplication.instance() or QCoreApplication([])
UNIT = 1 << 20          # frame n of a clip has the value (n+1)/UNIT: exact as float32, and never silence


def spec_of(rate=48000):
    return AudioOutputSpec(rate, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le')


def lane(frames, side, sign=1):
    """The clip's own sound is on the left side (film B negative), the BGM on the right."""
    out = np.zeros((len(frames), 2), dtype='<f4')
    out[:, side] = sign * (np.asarray(frames) + 1) / UNIT
    return out


def both(v1, bgm):
    return np.stack([v1, bgm], axis=1)


def numbers(payload):
    """(clip frames, bgm frames) of what was delivered; -1 is silence, the clip's sign is kept in its own array."""
    values = np.frombuffer(payload, dtype='<f4').reshape(-1, 2) * UNIT
    return np.where(values[:, 0] == 0, 0, values[:, 0]), np.round(values[:, 1]).astype(int) - 1


def ring(rate=48000, start=0):
    device = _PcmRingDevice(sample_format=QAudioFormat.SampleFormat.Float, capacity_bytes=rate * 8 * 4)
    device.open(device.OpenModeFlag.ReadOnly)
    generation = device.reset_stream()
    device.configure_mix(('A1', 'A2'), spec_of(rate), (1., 1.))
    device.timeline_frame = start
    return device, generation


def running(rate=48000, seconds=1., start=0):
    device, generation = ring(rate, start)
    frames = np.arange(start, start + round(rate * seconds))
    assert device.append(both(lane(frames, 0), lane(frames, 1)).tobytes(), generation, threading.Event())
    device.publish_enabled = True
    return device, generation


def pull(device, frames):
    return bytes(device.readData(frames * 8))


# ---- the ring against Qt's sink

def test_pcm_that_is_refused_is_not_announced():
    """Qt sizes its write from bytesAvailable(). Announced and then refused, it plays its last 80 ms once more."""
    device, _ = running()
    pull(device, 100)
    device.quiesce_output()
    assert pull(device, 100) == b''
    assert device.bytesAvailable() == 0
    assert device._size > 0         # still there, for the gate that starts the stream


def test_an_announcement_is_whole_frames():
    device, generation = ring()
    frames = both(lane(np.arange(4), 0), lane(np.arange(4), 1)).tobytes()
    device.append(frames[:32], generation, threading.Event())
    device.append(frames[32:32 + 24], generation, threading.Event())        # a pipe may end a block inside a frame
    device.publish_enabled = True
    announced = device.bytesAvailable()
    assert announced % 8 == 0 and len(pull(device, announced // 8)) == announced


def test_a_decoder_thread_never_emits_ready_read():
    """That call would run in Qt's stream after reset() has destroyed it, and the endpoint process would die."""
    device, generation = ring()
    seen = []
    device.readyRead.connect(lambda: seen.append(threading.current_thread().name))
    frames = both(lane(np.arange(64), 0), lane(np.arange(64), 1)).tobytes()
    feeder = threading.Thread(target=device.append, args=(frames, generation, threading.Event()), name='decoder')
    feeder.start()
    feeder.join()
    APP.processEvents()
    assert seen == []


@pytest.mark.parametrize('frames', [1, 7, 7681, 12345, 48000, 100001])
def test_the_old_stream_is_retired_at_a_time_the_sink_reports(frames):
    """processedUSecs() is rounded down. A target that is rounded up is not reached: 160 ms of waiting."""
    device, _ = running(seconds=3)
    pull(device, frames)
    calls = []
    sink = SimpleNamespace(setVolume=calls.append, resume=lambda: calls.append('resume'))
    worker = SimpleNamespace(device=device, sink=sink, _output_resident=True, _sink_started=True, _processed_origin_us=0,
                             _output_spec=spec_of())
    _AudioEngineWorker._quiesce_output(worker)
    reported = frames * 1_000_000 // 48000
    assert worker._retire_until_us <= reported < worker._retire_until_us + 1000


# ---- an edited plan takes over from the running sound

@pytest.mark.parametrize('rate', [44100, 48000])
def test_splice_keeps_the_bgm_to_the_sample_and_changes_the_clip(rate):
    device, old = running(rate, 1.)
    before = pull(device, 5000)
    generation = device.splice(4900, [both(lane(np.arange(4900, 30000), 0, -1), lane(np.arange(4900, 30000), 1)).tobytes()],
                               ('A1', 'A2'), (1., 1.), 0, threading.Event())
    after = pull(device, 9000)
    fade = round(rate * .005)
    clip, bgm = numbers(before + after)
    assert np.array_equal(bgm, np.arange(14000))        # delivered, spliced and new: one unbroken BGM
    assert (clip[:5000] > 0).all()
    assert np.array_equal(np.round(clip[5000 + fade:]).astype(int), -(np.arange(5000 + fade, 14000) + 1))
    assert generation != old and not device.append(before, old, threading.Event())      # the old decoder is fenced out
    assert device.timeline_position() == 14000


def test_a_gate_silences_one_lane_and_only_what_is_not_delivered():
    device, _ = running()
    delivered = pull(device, 1000)
    device.gate_lanes(['A1'])
    clip, bgm = numbers(delivered + pull(device, 4000))
    assert np.array_equal(bgm, np.arange(5000))
    assert (clip[:1000] > 0).all() and not clip[1240:].any()        # 5 ms of ramp, no click
    assert (np.diff(clip[1000:1240]) < 0).all()


def test_a_splice_lifts_the_gate():
    device, _ = running()
    device.gate_lanes(['A1'])
    pull(device, 500)
    new = np.arange(500, 9000)
    device.splice(500, [both(lane(new, 0, -1), lane(new, 1)).tobytes()], ('A1', 'A2'), (1., 1.), 0, threading.Event())
    clip, _ = numbers(pull(device, 2000))
    assert (clip[300:] < 0).all()


@pytest.mark.parametrize('spoil', ['late', 'stopped', 'fenced', 'unknown'])
def test_a_splice_that_does_not_fit_changes_nothing(spoil):
    device, _ = running()
    pull(device, 1000)
    stop, first = threading.Event(), 1000
    if spoil == 'late':
        first = 1001            # the new plan begins after what the sink takes next
    elif spoil == 'stopped':
        stop.set()
    elif spoil == 'fenced':
        device.quiesce_output()
    else:
        device.timeline_frame = None
    held = device._size, device._generation
    assert device.splice(first, [lane([1], 1).tobytes() * 2], ('A1', 'A2'), (1., 1.), 0, stop) is None
    assert (device._size, device._generation) == held


def test_a_moved_timeline_is_followed():
    """Q takes two seconds away: the project time of the running sound goes back by them at the splice."""
    device, _ = running(seconds=3., start=96000)
    pull(device, 480)
    new = np.arange(480, 20000)
    assert device.splice(480, [both(lane(new + 96000, 0), lane(new, 1)).tobytes()], ('A1', 'A2'), (1., 1.), -96000,
                         threading.Event()) is not None
    clip, bgm = numbers(pull(device, 4800))
    fade = 240
    assert np.array_equal(np.round(clip).astype(int), np.arange(96480, 101280) + 1)        # the picture's own sound: unbroken
    assert np.array_equal(bgm[fade:], np.arange(480 + fade, 480 + 4800))        # the BGM: one move with the edit


# ---- interleavings, by seed

class Model:
    """The edit, the ring and the host's buffer in one thread; the seed says who is next.

    ``host`` is what the sink has taken: it will be heard and nothing brings it back.
    """
    HOST = 3840         # 80 ms at 48 kHz
    AHEAD = 36000       # decoded at once

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.host, self.heard, self.log = [], [], []
        self.cut = None                 # W: from here on the clip is film B from its start
        self.undo = []
        self.pending = None             # (cut, the plan's stop event)
        self.gated_at = None
        self.offset = 0
        self.start(0)

    def content(self, frames, cut):
        frames = np.asarray(frames)
        if cut is None:
            return both(lane(frames, 0), lane(frames, 1))
        clip = lane(frames, 0)
        late = frames >= cut
        clip[late] = lane(frames[late] - cut, 0, -1)
        return both(clip, lane(frames, 1))

    def start(self, at):
        """A seek, and an endpoint switch: the ring begins a new stream."""
        self.device, generation = ring(start=at)
        self.generation = generation
        self.device.append(self.content(np.arange(at, at + self.AHEAD), self.cut).tobytes(), generation, threading.Event())
        self.device.publish_enabled = True
        self.expected = at
        self.gated_at = None

    # -- steps
    def sink(self):
        room = self.HOST - len(self.host)
        wanted = min(room, self.random.choice((64, 480, 1024, 3840)), self.device.bytesAvailable() // 8)
        payload = pull(self.device, wanted) if wanted > 0 else b''
        assert len(payload) == max(0, wanted) * 8         # announced and delivered are the same
        clip, bgm = numbers(payload)
        self.check(clip, bgm)
        self.host.extend(zip(clip.tolist(), bgm.tolist()))

    def play(self):
        count = self.random.choice((120, 480, 960))
        self.heard += self.host[:count]
        del self.host[:count]

    def edit(self, cut):
        self.cut = cut
        if self.pending:
            self.pending[1].set()       # the next edit replaces a plan that is not in yet
        self.pending = cut, threading.Event()

    def w(self):
        self.undo.append(self.cut)
        at = self.device.timeline_position()
        self.device.gate_lanes(['A1'])
        self.gated_at = at
        self.edit(at)

    def undo_w(self):
        if self.undo:
            self.edit(self.undo.pop())

    def plan_ready(self):
        if self.pending is None:
            return
        cut, stop = self.pending
        at = self.device.timeline_position()
        first = at - self.random.choice((0, 0, 7, 480))
        first = max(0, first)
        frames = np.arange(first, at + self.AHEAD)
        generation = self.device.splice(first, [self.content(frames, cut).tobytes()], ('A1', 'A2'), (1., 1.), 0, stop)
        assert generation is not None
        assert not self.device.append(self.content(frames, None).tobytes(), self.generation, threading.Event())
        self.generation, self.pending, self.gated_at = generation, None, None
        self.playing, self.blend = cut, at + 240

    def stale_plan(self):
        """A plan that a newer edit has replaced arrives after all."""
        stop = threading.Event()
        stop.set()
        size = self.device._size
        assert self.device.splice(0, [b'\0' * 1600], ('A1', 'A2'), (1., 1.), 0, stop) is None
        assert self.device._size == size

    def seek(self):
        old, generation = self.device, self.generation
        old.quiesce_output()
        assert old.bytesAvailable() == 0 and pull(old, 480) == b''
        if self.pending:
            self.pending[1].set()
            self.pending = None
        self.start(self.random.randrange(0, 48000 * 4))
        self.playing, self.blend = self.cut, -1

    def switch_endpoint(self):
        """The sound goes on at another device: what the old host still held is lost, not repeated."""
        at = self.device.timeline_position()
        lost = len(self.host)
        self.host.clear()
        self.seek_to(at)
        assert lost <= self.HOST

    def seek_to(self, at):
        self.device.quiesce_output()
        if self.pending:
            self.pending[1].set()
            self.pending = None
        self.start(at)
        self.playing, self.blend = self.cut, -1

    # -- what every delivered frame has to be
    playing, blend = None, -1

    def check(self, clip, bgm):
        frames = np.arange(self.expected, self.expected + len(bgm))
        self.expected += len(bgm)
        assert np.array_equal(bgm, frames), 'the BGM is broken'
        solid = frames >= self.blend
        if self.gated_at is not None:
            assert not clip[(frames >= self.gated_at + 240)].any(), 'a gated lane was delivered'
            return
        wanted = self.content(frames, self.playing)[:, 0, 0] * UNIT
        assert np.array_equal(np.round(clip[solid]), np.round(wanted[solid])), 'the clip is not the one of the edit'


@pytest.mark.parametrize('seed', range(60))
def test_any_order_of_edits_seeks_and_switches(seed):
    model = Model(seed)
    steps = [model.sink] * 6 + [model.play] * 6 + [model.w, model.w, model.undo_w, model.plan_ready, model.plan_ready,
                                                   model.plan_ready, model.stale_plan, model.seek, model.switch_endpoint]
    for _ in range(400):
        if model.device._size < 8000 * 16:
            model.switch_endpoint()
        step = model.random.choice(steps)
        if step == model.w and model.device.timeline_position() < 1000:
            continue
        step()
        assert len(model.host) <= Model.HOST


def test_what_a_w_can_and_cannot_take_back():
    """The bound itself: after W only the host's buffer and 5 ms of ramp still carry the removed film."""
    model = Model(1)
    for _ in range(40):
        model.sink()
    for _ in range(3):
        model.play()
        model.sink()
    delivered, host, ringed = len(model.heard), len(model.host), model.device._size // 16
    model.w()
    for _ in range(20):
        model.play()
        model.sink()
    model.plan_ready()
    for _ in range(60):
        model.play()
        model.sink()
    cut = model.cut
    late = [c for c, b in model.heard[delivered:] if c > 0 and b >= cut]
    assert delivered > 0 and 0 < host <= Model.HOST and ringed > 0
    assert len(late) <= 240                                                 # only the ramp, none of the ring
    assert sum(1 for c, b in model.heard[delivered:] if c > 0) <= host + 240
    assert [b for _, b in model.heard] == list(range(len(model.heard)))     # and the BGM never stopped


# ---- the real feeder

def write_wav(path, values, rate):
    with wave.open(str(path), 'wb') as out:
        out.setnchannels(2), out.setsampwidth(2), out.setframerate(rate)
        out.writeframes(np.asarray(values, dtype='<i2').tobytes())


def counters(path, side, rate, sign=1, seconds=6):
    data = np.zeros((rate * seconds, 2), dtype='<i2')
    data[:, side] = sign * (np.arange(len(data)) % 32000 + 1)
    write_wav(path, data, rate)
    return str(path)


class Feeder:
    """The part of the worker that a continuation uses."""

    def __init__(self, device, rate):
        pytest.importorskip('av')
        from twobyteasr.playback.av_audio_decoder import AvSourceCache
        self.device, self._output_spec = device, spec_of(rate)
        self._av_cache, self._av_rejected, self.process = AvSourceCache(), set(), None
        self.ready = queue.Queue()
        self.continuation_ready = SimpleNamespace(emit=self.ready.put)

    def _has_audio(self, _layer):
        return True

    def go(self, request, shift=0, phase=0):
        from twobyteasr.playback import continuous_pcm
        from twobyteasr.playback.av_audio_decoder import AvDecodeHandle
        task = continuous_pcm.Continuation(request, 0)
        self.process = task.handle = AvDecodeHandle()
        task.thread = threading.Thread(target=continuous_pcm.run, args=(self, task, shift, phase), daemon=True)
        task.thread.start()
        assert self.ready.get(timeout=20) is task
        return task


def layers(clip, bgm, at, clip_at):
    return [dict(track_id='A1', audio_track_id='A1', source_path=clip, source_ms=clip_at, project_ms=at, gain_db=0.),
            dict(track_id='A2', audio_track_id='A2', source_path=bgm, source_ms=at, project_ms=at, gain_db=0.)]


@pytest.mark.parametrize('rate', [44100, 48000])
@pytest.mark.parametrize('taken', [1, 4801, 12345])
def test_the_edited_plan_is_decoded_beside_and_joins_to_the_sample(tmp_path, rate, taken):
    film_b, bgm = counters(tmp_path / 'b.wav', 0, rate, -1), counters(tmp_path / 'bgm.wav', 1, rate)
    device, generation = ring(rate)
    frames = np.arange(rate * 3)
    old = np.zeros((len(frames), 2, 2), dtype='<f4')
    old[:, 0, 0] = old[:, 1, 1] = (frames % 32000 + 1) / 32768
    device.append(old.tobytes(), generation, threading.Event())
    device.publish_enabled = True
    out = pull(device, taken)
    feeder = Feeder(device, rate)
    task = feeder.go(dict(source_path=film_b, mix_layers=layers(film_b, bgm, 1000, 1000)))
    try:
        assert task.generation is not None, getattr(task, 'error', '')
        out += pull(device, rate // 10)
    finally:
        with device._condition:
            task.stop.set()
        task.thread.join(10)
    got = np.round(np.frombuffer(out, dtype='<f4').reshape(-1, 2) * 32768).astype(int)
    count, fade = len(got), round(rate * .005)
    assert np.array_equal(got[:, 1], np.arange(count) % 32000 + 1)
    assert np.array_equal(got[taken + fade:, 0], -(np.arange(taken + fade, count) % 32000 + 1))
    assert not task.thread.is_alive() and task.handle.returncode == 0


def test_a_bgm_that_starts_elsewhere_in_its_file_does_not_move_by_a_sample(tmp_path):
    """At 44.1 kHz a millisecond is no whole number of samples: both decoder starts have to round alike."""
    rate, start, offset = 44100, 1003, 333
    bgm = counters(tmp_path / 'bgm.wav', 1, rate)
    first, source = round(start * rate / 1000), round((start + offset) * rate / 1000)
    for taken in (1, 170, 400, 1000):
        device, generation = ring(rate, first)
        old = np.zeros((rate, 2, 2), dtype='<f4')
        old[:, 1, 1] = ((np.arange(rate) + source) % 32000 + 1) / 32768
        device.append(old.tobytes(), generation, threading.Event())
        device.publish_enabled = True
        out = pull(device, taken)
        plan = [dict(layer, source_ms=start + offset) for layer in layers(bgm, bgm, start, start)[1:]]
        task = Feeder(device, rate).go(dict(source_path=bgm, mix_layers=plan), phase=start)
        assert task.generation is not None, getattr(task, 'error', '')
        out += pull(device, rate // 10)
        with device._condition:
            task.stop.set()
        task.thread.join(10)
        got = np.round(np.frombuffer(out, dtype='<f4').reshape(-1, 2)[:, 1] * 32768).astype(int)
        assert np.array_equal(got, (np.arange(len(got)) + source) % 32000 + 1)


@pytest.mark.parametrize('change', [dict(playback_rate=1.5), dict(source_ms=-5), dict(source_path='missing.wav')])
def test_a_plan_the_feeder_cannot_join_says_so_and_leaves_the_sound(tmp_path, change):
    bgm = counters(tmp_path / 'bgm.wav', 1, 48000)
    device, _ = running()
    held = device._size, device._generation
    plan = layers(bgm, bgm, 0, 0)
    plan[0].update(change)
    if 'source_path' in change:
        plan[0]['source_path'] = str(tmp_path / change['source_path'])
    task = Feeder(device, 48000).go(dict(source_path=bgm, mix_layers=plan))
    task.thread.join(10)
    assert task.generation is None and task.error and task.handle.returncode == 1
    assert (device._size, device._generation) == held


def test_a_refused_continuation_becomes_the_ordinary_fence():
    calls = []
    task = SimpleNamespace(generation=None, request=dict(source_path='x', timeline=dict(epoch=3, offset_ms=0, continuous=True)))
    worker = SimpleNamespace(_continuation=task, _trace_decoder=lambda *a, **k: None, _synchronize=calls.append)
    _AudioEngineWorker._continuation_ready(worker, task)
    assert worker._continuation is None
    assert calls == [dict(source_path='x', timeline=dict(epoch=3, offset_ms=0, continuous=False))]
    _AudioEngineWorker._continuation_ready(worker, task)        # and a late second word of it means nothing
    assert len(calls) == 1


def test_levels_that_change_with_the_edit_are_heard_at_once():
    """A request that goes on in the running stream carries the volume and the gains as well."""
    device, _ = running()
    volumes = []
    worker = SimpleNamespace(device=device, sink=SimpleNamespace(setVolume=volumes.append), _continuation=None, _has_audio=lambda _x: True)
    plan = [dict(audio_track_id='A1', gain_db=0.), dict(audio_track_id='A2', gain_db=-20.)]
    _AudioEngineWorker._follow_levels(worker, dict(volume=.4, mix_layers=plan))
    assert volumes == [.4] and device._mix_gains == pytest.approx([1., .1])
    worker._continuation = object()         # its own gains come with the splice; the lanes that still play keep theirs
    _AudioEngineWorker._follow_levels(worker, dict(volume=1., mix_layers=plan[:1]))
    assert volumes == [.4, 1.] and device._mix_gains == pytest.approx([1., .1])


def landing(device, start_ms, wanted_ms, *, rate=1., spec=spec_of()):
    worker = SimpleNamespace(device=device, _ring_start_ms=start_ms, _timeline_start_ms=wanted_ms, _transport_rate=rate, _effective_rate=rate,
                             _output_spec=spec, _source_start_ms=9000, _timeline_origin_ms=start_ms if rate == 1. else None)
    worker._landing_frames = lambda: _AudioEngineWorker._landing_frames(worker)
    _AudioEngineWorker._start_at_the_picture(worker)
    return worker


@pytest.mark.parametrize('blocks', [1, 7, 480])
def test_sound_begins_where_the_picture_has_landed(blocks):
    """After a cut between two frames a jump to 4500 lands on the picture of 4521. The sound began at 4500 and stayed 21 ms behind."""
    device, generation = ring(start=4500 * 48)
    frames = np.arange(4500 * 48, 4600 * 48)
    for part in np.array_split(frames, blocks):
        device.append(both(lane(part, 0), lane(part, 1)).tobytes(), generation, threading.Event(), source_start_ms=9000)
    worker = landing(device, 4500, 4521)
    assert (worker._ring_start_ms, worker._timeline_origin_ms, worker._source_start_ms) == (4521, 4521, 9021)
    assert device.source_start_snapshot()[1] == pytest.approx(9021)
    assert device.buffered_bytes() == 79 * 48 * 8 == device.produced_bytes
    device.publish_enabled = True
    clip, bgm = numbers(pull(device, 480))
    assert np.array_equal(bgm, np.arange(4521 * 48, 4521 * 48 + 480)) and np.array_equal(clip, bgm + 1)
    assert device.timeline_position() == 4521 * 48 + 480


def test_at_another_speed_the_way_to_the_picture_is_as_long_in_the_film():
    device, generation = ring()
    device.timeline_frame = None
    device.append(both(lane(np.arange(9600), 0), lane(np.arange(9600), 1)).tobytes(), generation, threading.Event(), source_start_ms=9000)
    worker = landing(device, 4500, 4530, rate=1.5)
    device.publish_enabled = True
    assert numbers(pull(device, 1))[1][0] == 20 * 48 and worker._source_start_ms == 9030 and worker._timeline_origin_ms is None


@pytest.mark.parametrize('start, wanted, played, buffered', [(4500, 4500, 0, 100), (4500, 4480, 0, 100), (4500, 4700, 0, 300), (None, 4521, 0, 100),
                                                             (4500, None, 0, 100), (4500, 4521, 5, 100), (4500, 4521, 0, 20)])
def test_sound_that_need_not_or_cannot_move_stays_whole(start, wanted, played, buffered):
    device, generation = ring()
    frames = np.arange(buffered * 48)
    device.append(both(lane(frames, 0), lane(frames, 1)).tobytes(), generation, threading.Event(), source_start_ms=9000)
    device.publish_enabled = True
    pull(device, played * 48)
    worker = landing(device, start, wanted)
    assert worker._ring_start_ms == start and worker._source_start_ms == 9000
    assert numbers(pull(device, 1))[1][0] == played * 48


class Sink:
    """What the endpoint asks of QAudioSink. It takes PCM only when the test pulls."""
    processed = 0

    def processedUSecs(self): return self.processed
    def elapsedUSecs(self): return self.processed
    def error(self): return SimpleNamespace(name='NoError')
    def state(self): return SimpleNamespace(name='ActiveState')
    def volume(self): return 1.
    def bytesFree(self): return 0
    def bufferSize(self): return 0
    def setVolume(self, _value): pass
    def resume(self): pass
    suspend = start = stop = reset = lambda self, *_a: None


@pytest.fixture
def endpoint(tmp_path):
    worker = _AudioEngineWorker(tmp_path / 'no-ffmpeg')
    worker.sink, worker.device, worker._output_spec = Sink(), _PcmRingDevice(worker, sample_format=QAudioFormat.SampleFormat.Float,
                                                                             capacity_bytes=48000 * 8), spec_of()
    worker._ensure_sink, worker._last_device_check = lambda: True, 1e18
    worker.said = []
    worker.telemetry.connect(worker.said.append)
    yield worker
    worker._stop_decoder()
    worker.device.close()


def buffered(worker, frames):
    until = time.monotonic() + 10
    while worker.device.buffered_bytes() < frames * 8:
        assert time.monotonic() < until, worker.said[-1:]
        time.sleep(.002)


def test_from_the_jump_to_the_first_new_sample(endpoint, tmp_path):
    """The endpoint says how long the old sound still lasts, and begins the new one at the last place it was given."""
    film = counters(tmp_path / 'a.wav', 0, 48000)

    def ask(generation, ms, paused):
        endpoint.synchronize(dict(source_path=film, source_ms=ms, project_ms=ms, audible=True, paused=paused, transport_rate=1., clip_rate=1.,
                                  volume=1., session_generation=1, track_id='A1', transport_generation=(generation, 0)))
    ask(1, 0, True)
    buffered(endpoint, 9600)
    ask(1, 0, False)
    assert len(pull(endpoint.device, 4800)) == 4800 * 8         # 100 ms with the sink, 20 ms of them heard
    endpoint.sink.processed = 20_000
    ask(2, 500, True)
    assert endpoint.said[-1]['retired_at'] - time.monotonic() == pytest.approx(.08, abs=.03)
    assert pull(endpoint.device, 480) == b''
    buffered(endpoint, 9600)
    ask(2, 521, True)
    endpoint.sink.processed = 100_000
    ask(2, 521, False)
    first = np.round(np.frombuffer(pull(endpoint.device, 480), dtype='<f4').reshape(-1, 2)[:, 0] * 32768).astype(int)
    assert np.array_equal(first, np.arange(521 * 48, 521 * 48 + 480) % 32000 + 1)
    assert 'retired_at' not in endpoint.said[-1] and endpoint.said[-1]['estimated_source_ms'] == 521


def test_a_decoder_at_the_full_pipe_does_not_hold_up_the_next_sound(endpoint):
    """FFmpeg does not end on request while it waits to write (POSIX). A jump at 1.5x was silent for 350 ms more."""
    child = subprocess.Popen([sys.executable, '-c', 'import signal, sys\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint(1, flush=True)\nsys.stdin.read()'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    child.stdout.readline()
    waits = []
    wait, child.wait = child.wait, lambda timeout=None: waits.append(timeout) or wait(timeout)
    endpoint.process = child
    try:
        endpoint._stop_decoder()
        assert len(waits) == 1 and child.poll() is not None
    finally:
        child.kill(), child.stdin.close(), wait()


def test_the_start_waits_for_the_part_that_is_left_out_as_well(endpoint):
    """40 ms have to be in hand when the sound begins, after the way to the picture."""
    device, frames = endpoint.device, np.arange(4500 * 48, 4600 * 48)
    endpoint._ring_generation = generation = device.reset_stream()
    device.configure_mix(('A1', 'A2'), spec_of(), (1., 1.))
    endpoint._ring_start_ms, endpoint._timeline_start_ms, endpoint._paused, endpoint._active = 4500, 4521, False, True
    device.append(both(lane(frames[:2400], 0), lane(frames[:2400], 1)).tobytes(), generation, threading.Event(), source_start_ms=9000)
    endpoint._audio_data_available()
    assert not endpoint._sink_started                           # 50 ms, 21 of them not to be played
    device.append(both(lane(frames[2400:], 0), lane(frames[2400:], 1)).tobytes(), generation, threading.Event())
    endpoint._audio_data_available()
    assert endpoint._sink_started and numbers(pull(device, 1))[1][0] == 4521 * 48


def retired_in(processed_ms, *, submitted_ms=1000, started=False, resident=True, deadline_ms=160, paused=True):
    worker = SimpleNamespace(sink=SimpleNamespace(processedUSecs=lambda: processed_ms * 1000), _sink_started=started, _output_resident=resident,
                             _paused=paused, _retire_until_us=submitted_ms * 1000, _flush_deadline=time.monotonic() + deadline_ms / 1000)
    at = _AudioEngineWorker._retired_at(worker)
    return at and (at - time.monotonic()) * 1000


def test_the_end_of_what_the_native_buffer_still_plays_is_reported():
    assert retired_in(920) == pytest.approx(80, abs=5)
    assert retired_in(1000) == retired_in(1020) == 0.                       # played out
    assert retired_in(920, started=True) == retired_in(920, resident=False) == retired_in(920, paused=False) == 0.
    assert retired_in(200) == pytest.approx(160, abs=5)                     # never longer than the worker waits itself


@pytest.mark.parametrize('ends_in, ready', [(.08, False), (.02, False), (.004, True), (-5., True), (None, True)])
def test_the_picture_waits_until_the_old_sound_has_ended(ends_in, ready):
    """No new sound comes before that. The picture started at once and stayed 30 to 60 ms ahead after every jump."""
    from twobyteasr.playback.audio_readiness import audio_readiness
    request = dict(audible=True, paused=True, source_path='clip', transport_generation=(2, 3), session_generation=4)
    state = dict(state='PAUSED', source_path='clip', transport_generation=(2, 3), session_generation=4, effective_rate=1., buffer_bytes=99999)
    if ends_in is not None:
        state['retired_at'] = time.monotonic() + ends_in
    assert audio_readiness(request, state).ready is ready
    assert audio_readiness(dict(request, paused=False), state).ready


def test_the_tracks_of_a_plan_add_up_to_its_mix(tmp_path):
    pytest.importorskip('av')
    from twobyteasr.playback.av_audio_decoder import AvSourceCache
    from twobyteasr.playback.project_pcm import ProjectPcm
    a, bgm = counters(tmp_path / 'a.wav', 0, 48000), counters(tmp_path / 'bgm.wav', 1, 48000)
    rows = [[0, 1500, 0, 'A1', a, 0, 0., 0., []], [0, 4000, 0, 'A2', bgm, 0, -6., 0., []], [1500, 3000, 2500, 'A1', a, 0, 3., 0., []]]
    (tmp_path / 'plan.pcm.json').write_text(json.dumps(rows), encoding='utf8')
    cache = AvSourceCache()
    parts = [ProjectPcm(tmp_path / 'plan.edl', cache, spec_of(), 700, 3500, by_track=apart) for apart in (False, True)]
    assert parts[0].tracks == ('',) and parts[1].tracks == ('A1', 'A2')
    for _ in range(30):
        whole, apart = (part.read(4096) for part in parts)
        apart = apart.reshape(len(apart), -1, 2)
        assert whole.shape == (len(apart), 2)
        np.testing.assert_allclose(apart.sum(axis=1) if len(apart) else apart.reshape(-1, 2), whole, atol=1e-6)
        assert not apart[:, 0, 1].any() and not apart[:, 1, 0].any()        # A1 is on the left only, the BGM on the right
    for part in parts:
        part.close()


# ---- the facade

def test_the_place_of_the_sound_is_known_while_a_newer_request_is_on_its_way():
    """After an edit the endpoint still answers for the request before it; its place stays true."""
    engine = audio_engine.StudioAudioEngine.__new__(audio_engine.StudioAudioEngine)
    engine.__dict__.update(_shutdown_requested=False, _session_generation=4, _last_payload={'audible': True, 'transport_generation': (9, 3)},
                           _telemetry={}, _timeline_epoch=2, _timeline_offset_ms=0, _timeline_row=None)
    engine._endpoint_observation_current = lambda _t: True
    now = time.monotonic()
    row = dict(session_generation=4, transport_generation=(8, 3), timeline=(2, 5000., 0), clock_monotonic_ts=now)
    try:
        audio_engine.StudioAudioEngine._capture_telemetry(engine, row)
    except (AttributeError, RuntimeError):
        pass        # (whatever else the facade does with a row)
    assert engine._timeline_row == ((2, 5000., 0), now, 4)
    assert 5000. <= engine.timeline_position_ms() < 5200.
    engine._timeline_offset_ms = -2000          # Q: the sound will be there once the plan is in
    assert 3000. <= engine.timeline_position_ms() < 3200.
    engine._timeline_row = ((2, 5000., 0), now - 2., 4)
    assert engine.timeline_position_ms() is None        # too old to say
    engine._timeline_row = ((1, 5000., 0), now, 4)
    assert engine.timeline_position_ms() is None        # another stream


# ---- the player's channel

class Running:
    def poll(self):
        return None


@pytest.fixture
def transport(tmp_path, monkeypatch):
    from twobyteasr.playback.studio_mpv import MpvController, _MpvCommandActor
    monkeypatch.setattr(_MpvCommandActor, '_heartbeat', lambda self: None)
    exe = tmp_path / 'mpv.exe'
    exe.write_bytes(b'test')
    controller = MpvController(exe)
    controller._process = Running()
    actor = _MpvCommandActor(controller)
    controller._actor = actor
    try:
        yield controller, actor
    finally:
        actor.close()


def speak(actor, monkeypatch, *lines):
    """The player's next lines, in this order; '{id}' is the answer to the command."""
    pipe = SimpleNamespace(write=lambda data: sent.append(json.loads(data)['request_id']), close=lambda: None)
    sent, script = [], list(lines)

    def line(*_a, **_k):
        text = script.pop(0)
        return json.dumps(dict(request_id=sent[-1], error='success') if text == 'answer' else text).encode()
    actor._pipe = pipe
    monkeypatch.setattr(actor, '_readline_with_timeout', line)


def completed(actor):
    actor._remember_property('time-pos', 1.5)
    return actor.position_observation()['seek_completed']


def test_the_end_of_the_seek_before_does_not_open_the_gate(transport, monkeypatch):
    """Seek 1 finishes while seek 2 is being sent. Its picture is the old one; the sound must go on waiting."""
    _, actor = transport
    seek, restart = dict(event='seek'), dict(event='playback-restart')

    def second_seek():
        actor.begin_seek(2, 1.5)
        speak(actor, monkeypatch, seek, restart, 'answer')
        actor._exchange_on_pipe(['seek', 1.5, 'absolute+exact'])
        early = completed(actor)
        actor._handle_event(seek)
        between = completed(actor)
        actor._handle_event(restart)
        return early, between, completed(actor)
    assert actor.call(second_seek, 2) == (False, False, True)


def test_the_speed_outlives_a_load(transport):
    """mpv plays the next film at the same speed and does not say so again. It read as 1x, and the load after set it to 1x."""
    _, actor = transport

    def loads():
        actor._handle_event(dict(event='property-change', name='speed', data=1.25))
        actor._handle_event(dict(event='property-change', name='pause', data=False))
        actor.invalidate_observations('media_changed')
        actor._remember_property('time-pos', 1.5)
        after_load = actor.position_observation()['playback_rate'], actor.property('pause')
        actor.invalidate_observations()             # a new connection reports everything anew
        return after_load, actor.property('speed')
    assert actor.call(loads, 2) == ((1.25, None), None)


def test_a_seek_that_is_replaced_midway_is_not_complete(transport):
    _, actor = transport

    def run():
        actor.begin_seek(1, 1.)
        actor._handle_event(dict(event='seek'))
        actor._handle_event(dict(event='playback-restart'))
        first = completed(actor)
        actor._handle_event(dict(event='seek'))
        return first, completed(actor)
    assert actor.call(run, 2) == (True, False)


def commands(actor, monkeypatch):
    sent = []
    monkeypatch.setattr(actor, 'exchange', lambda command, **_k: sent.append(list(command)[:3]) or {'error': 'success'})
    return sent


@pytest.mark.parametrize('order', [('pause',), ('play', 'pause')])
def test_a_pause_outlives_the_load_that_overtakes_it(transport, tmp_path, monkeypatch, order):
    """The player answers a poll slowly, the edit pauses and loads the edited plan: the load goes first."""
    controller, actor = transport
    sent = commands(actor, monkeypatch)
    entered, busy = threading.Event(), threading.Event()
    actor.post(lambda: (entered.set(), busy.wait(5)))
    assert entered.wait(2)
    for what in order:
        controller.post_set_paused(what == 'pause')
    assert controller.post_load_at(tmp_path / 'edited.edl', 1.5, generation=1)
    busy.set()
    actor.call(lambda: None, 2)
    assert ['loadfile', str(tmp_path / 'edited.edl'), 'replace'] in sent
    assert [c for c in sent if c[1] == 'pause'][-1:] == [['set_property', 'pause', True]]


def test_a_late_play_does_not_start_the_next_film(transport, tmp_path, monkeypatch):
    controller, actor = transport
    sent = commands(actor, monkeypatch)
    entered, busy = threading.Event(), threading.Event()
    actor.post(lambda: (entered.set(), busy.wait(5)))
    assert entered.wait(2)
    controller.post_set_paused(False)
    controller.post_load_at(tmp_path / 'other.mkv', 0., generation=1)
    busy.set()
    actor.call(lambda: None, 2)
    assert ['set_property', 'pause', False] not in sent


CAPTIONS = '[Events]\nDialogue: 0,0:00:00.00,0:00:10.00,Default,,0,0,0,,x\n'


def test_a_hidden_caption_track_waits_until_it_is_shown(transport, tmp_path, monkeypatch):
    """mpv reads every font for a track it opens and does nothing else for 0.6 s: not for a hidden one while playing."""
    controller, actor = transport
    sent = commands(actor, monkeypatch)
    ass = tmp_path / 'a.ass'
    ass.write_text(CAPTIONS, encoding='utf8')
    controller._subtitle_media_ready = True
    controller.post_set_subtitle_visible(False)
    controller.post_subtitle_file(ass)
    actor.call(lambda: None, 2)
    assert not [c for c in sent if c[0] == 'sub-add']
    controller.post_set_subtitle_visible(True)
    actor.call(lambda: None, 2)
    names = [c[0] if c[0] == 'sub-add' else c[1] for c in sent]
    assert names.count('sub-add') == 1
    assert names.index('sub-add') < len(names) - 1 - names[::-1].index('sub-visibility')     # there before it is shown


def test_a_hidden_caption_track_is_opened_in_a_quiet_pause(tmp_path, monkeypatch):
    from twobyteasr.playback import studio_mpv
    exe = tmp_path / 'mpv.exe'
    exe.write_bytes(b'test')
    controller = studio_mpv.MpvController(exe)
    controller._process = Running()
    ass = tmp_path / 'a.ass'
    ass.write_text(CAPTIONS, encoding='utf8')
    sent = []
    actor = SimpleNamespace(controller=controller, _last_request_at=time.monotonic(), _pipe=None, _degraded=False, _source_generation=0,
                            recovery_exhausted=lambda: False, position_observation=dict, property=lambda name, d=None: state.get(name, d))
    monkeypatch.setattr(controller, '_send', lambda command, **_k: sent.append(list(command)[0]) or {})
    controller._subtitle_media_ready, controller._subtitle_visible = True, False
    controller.set_subtitle_file(ass)
    beat = lambda: studio_mpv._MpvCommandActor._heartbeat(actor)        # noqa: E731
    state = {'pause': False}
    actor._last_request_at -= 60
    beat()
    assert 'sub-add' not in sent        # playing
    state['pause'], actor._last_request_at = True, time.monotonic()
    beat()
    assert 'sub-add' not in sent        # just paused: the next Play must not wait behind it
    actor._last_request_at -= 60
    beat()
    beat()
    assert sent.count('sub-add') == 1 and controller._subtitle_deferred == ''
