"""W, Q, undo and track switches at 0.5x to 2x: an independent BGM goes on, and sound and picture stay together.

The speed filter is the last step before the sink. So an edit exchanges the film's own PCM in front of
it, to the sample as at 1x. Every order of events is written down here; no player and no sound card.
"""
from __future__ import annotations

import os
import random
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtMultimedia import QAudioFormat
from PySide6.QtWidgets import QApplication, QWidget

APP = QApplication.instance() or QApplication([])       # (before a module that would be content with less)

from twobyteasr.playback import audio_engine
from twobyteasr.playback.audio_engine import _atempo_chain, _PcmRingDevice
from twobyteasr.studio import edit_continuity
from twobyteasr.studio.edit_continuity import FASTEST, LEAD_MS, RETRY_MS, continuity_of

from tests.test_cut_preview import project_for
from tests.test_edit_continuity_20261228 import CLOCK, Page, Plan
from tests.test_playback_delivery_20261228 import endpoint, spec_of, write_wav  # noqa: F401 (endpoint is a fixture)

pytest.importorskip('av')
from twobyteasr.playback.project_pcm import LiveTempo  # noqa: E402

SPEEDS = [.5, 1.25, 1.5, 2.]
RATE = 48000
FILM_A, FILM_B, BGM = .2, -.2, .3


def tone(frames, start=0, hz=440.):
    return np.sin((np.arange(frames) + start) * 2 * np.pi * hz / RATE).astype('<f4') * .3


def reference(values, speed):
    """What FFmpeg makes of the whole input at once."""
    import av
    graph = av.filter.Graph()
    source = graph.add_abuffer(sample_rate=RATE, format='flt', layout='stereo', time_base='1/48000')
    chain = [graph.add(*item.split('=')) for item in _atempo_chain(speed).split(',')]
    graph.link_nodes(source, *chain, graph.add('abuffersink'))
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(values, dtype='<f4').reshape(1, -1), format='flt', layout='stereo')
    frame.sample_rate, frame.pts = RATE, 0
    graph.push(frame)
    graph.push(None)
    out = []
    while True:
        try:
            out.append(graph.pull().to_ndarray().reshape(-1, 2))
        except (av.error.BlockingIOError, av.error.EOFError):
            return np.concatenate(out)


def ring(speed, start=0, ids=('A1', 'A2')):
    device = _PcmRingDevice(sample_format=QAudioFormat.SampleFormat.Float, capacity_bytes=RATE * 8 * 4)
    generation = device.reset_stream()
    device.configure_mix(ids, spec_of(), (1.,) * len(ids), speed)
    device.timeline_frame, device.publish_enabled = start, True
    return device, generation


def lanes(clip, bgm):
    """(frames, 2 lanes, stereo): the clip's own sound on the left side, the BGM on the right."""
    out = np.zeros((len(bgm), 2, 2), dtype='<f4')
    out[:, 0, 0], out[:, 1, 1] = clip, bgm
    return out


def pull(device, frames):
    return np.frombuffer(bytes(device.readData(frames * 8)), dtype='<f4').reshape(-1, 2)


def gaps(channel, level):
    """The longest run of frames that is not at ``level``."""
    off = np.abs(channel - level) > .02
    edge = np.flatnonzero(np.diff(np.concatenate([[0], off.astype(int), [0]])))
    return max(edge[1::2] - edge[::2], default=0)


# ---- the filter

@pytest.mark.parametrize('speed', [.25, *SPEEDS, 4.])
def test_the_filter_says_only_what_is_certain_and_ends_on_the_sample(speed):
    tempo, rng = LiveTempo(RATE, 2, speed), random.Random(round(speed * 100))
    values = np.stack([tone(RATE), tone(RATE, hz=300.)], axis=1)
    at, out = 0, []
    while at < len(values):
        size = tempo.block * rng.choice((1, 1, 2, 5))
        sure = tempo.sure(len(values[at:at + size]))
        for _ in range(size // tempo.block):
            tempo.push(values[at:at + tempo.block])
            at += tempo.block
        assert tempo.ready >= sure
        out.append(tempo.take(rng.choice((0, 100, 960, 9000))))
    end = tempo.sure(0, ends=True)
    tempo.finish()
    assert tempo.ready == end
    out.append(tempo.take(10 ** 9))
    assert len(np.concatenate(out)) == round(RATE / speed)


@pytest.mark.parametrize('speed', SPEEDS)
def test_the_ring_plays_what_ffmpeg_makes_of_the_whole_film(speed):
    values = lanes(tone(RATE, hz=300.), tone(RATE))
    device, generation = ring(speed)
    assert device.append(values.tobytes(), generation, threading.Event())
    out = [pull(device, 960) for _ in range(20)]
    heard = np.concatenate(out)
    whole = reference(values.sum(axis=1), speed)
    # Below 1x the size of the blocks changes the samples by a few thousandths, never their place.
    assert np.abs(heard - whole[:len(heard)]).max() < .02


@pytest.mark.parametrize('speed', SPEEDS)
def test_what_is_announced_is_delivered(speed):
    """Qt takes the announced size for granted. One frame less and it plays its last 80 ms once more."""
    for seed in range(12):
        rng = random.Random(seed)
        device, generation = ring(speed)
        for _ in range(60):
            if rng.random() < .5:
                frames = rng.choice((7, 480, 1024, 4096))
                device.append(np.full((frames, 2, 2), .1, dtype='<f4').tobytes(), generation, threading.Event())
            told = device.bytesAvailable() // 8
            wanted = rng.choice((1, 33, 480, 960, 3840))
            assert len(pull(device, wanted)) >= min(told, wanted)


@pytest.mark.parametrize('speed', SPEEDS)
def test_the_end_of_the_film_is_complete(speed):
    device, generation = ring(speed)
    device.append(lanes(tone(30_000), tone(30_000)).tobytes(), generation, threading.Event())
    device.end_of_stream = True
    assert device.bytesAvailable() // 8 == round(30_000 / speed)
    out = 0
    while len(block := pull(device, 960)):
        out += len(block)
    assert out == round(30_000 / speed)


@pytest.mark.parametrize('speed', SPEEDS)
def test_the_filter_gets_whole_blocks_only(speed):
    """Its output comes in pieces as long as the input. So a rest is neither fed nor announced before the end."""
    values = lanes(tone(RATE, hz=300.), tone(RATE))
    device, generation = ring(speed)
    block = device._tempo.block
    device.append(values[:4 * block].tobytes(), generation, threading.Event())
    told = device.bytesAvailable()
    device.append(values[4 * block:5 * block - 1].tobytes(), generation, threading.Event())
    assert device.bytesAvailable() == told
    pull(device, 10 ** 5)
    assert device.timeline_frame == 4 * block
    device.append(values[5 * block - 1:5 * block].tobytes(), generation, threading.Event())
    pull(device, 10 ** 5)
    assert device.timeline_frame == 5 * block


def test_a_stream_whose_filter_has_ended_takes_no_edit():
    device, generation = ring(1.5)
    values = lanes(tone(RATE), tone(RATE))
    device.append(values[:9000].tobytes(), generation, threading.Event())
    device.end_of_stream = True
    pull(device, 10 ** 5)
    assert device.splice(9000, [values.tobytes()], ('A1', 'A2'), (1., 1.), 0, threading.Event()) is None
    assert device._generation == generation


# ---- an edit in front of the filter

@pytest.mark.parametrize('speed', SPEEDS)
@pytest.mark.parametrize('at', [960, 13_777])
def test_a_plan_that_sounds_the_same_changes_no_sample(speed, at):
    film, bgm = tone(4 * RATE, hz=300.), tone(4 * RATE)
    values = lanes(film, bgm)

    def play(splice):
        device, generation = ring(speed)
        device.append(values[:3 * RATE].tobytes(), generation, threading.Event())
        out = [pull(device, at)]
        if splice:
            first = device.timeline_frame // 480 * 480
            assert device.splice(first, [values[first:].tobytes()], ('A1', 'A2'), (1., 1.), 0, threading.Event())
        return np.concatenate([*out, *(pull(device, 960) for _ in range(20))])
    assert np.array_equal(play(True), play(False))


@pytest.mark.parametrize('speed', SPEEDS)
@pytest.mark.parametrize('shift', [0, -RATE])
def test_w_and_q_change_the_film_and_never_break_the_bgm(speed, shift):
    device, generation = ring(speed, start=2 * RATE)
    device.append(lanes(np.full(RATE, FILM_A), np.full(RATE, BGM)).tobytes(), generation, threading.Event())
    out = [pull(device, 7200)]
    taken = device.timeline_frame
    edited = lanes(np.full(2 * RATE, FILM_B), np.full(2 * RATE, BGM))
    first = (taken + shift) // 480 * 480
    assert device.splice(first, [edited.tobytes()], ('A1', 'A2'), (1., 1.), shift, threading.Event())
    assert device.timeline_frame == taken + shift
    out += [pull(device, 960) for _ in range(20)]
    heard = np.concatenate(out)
    assert gaps(heard[960:, 1], BGM) == 0
    turned = np.flatnonzero(heard[:, 0] < 0)[0]
    assert (heard[turned + RATE // 10:, 0] < -.18).all()
    # Nothing that was right is lost, and what is too late to change is at most the filter's window.
    assert 7200 <= turned <= 7200 + device._tempo.lag


@pytest.mark.parametrize('speed', SPEEDS)
def test_only_the_wrong_lane_ends_and_only_from_the_cut_on(speed):
    device, generation = ring(speed)
    device.append(lanes(np.full(2 * RATE, FILM_A), np.full(2 * RATE, BGM)).tobytes(), generation, threading.Event())
    out = [pull(device, 4800)]
    cut = device.timeline_frame + round(.1 * RATE)
    assert device.gate_lanes(('A1',), cut)
    out += [pull(device, 960) for _ in range(20)]
    heard = np.concatenate(out)
    ends = np.flatnonzero(np.abs(heard[1000:, 0] - FILM_A) > .02)[0] + 1000
    assert abs(ends * speed - cut) < .03 * RATE * max(1., speed)         # the film before the cut is whole
    assert np.abs(heard[ends + RATE // 20:, 0]).max() < 1e-3 and gaps(heard[960:, 1], BGM) == 0


def test_the_lane_ends_on_the_sample_of_the_cut():
    device, generation = ring(1.)
    device.append(lanes(np.full(RATE, FILM_A), np.full(RATE, BGM)).tobytes(), generation, threading.Event())
    device.gate_lanes(('A1',), 1000)
    heard = pull(device, 4800)
    ramp = round(RATE * .005)
    assert (heard[:1000, 0] == np.float32(FILM_A)).all() and (heard[1000 + ramp:, 0] == 0).all()
    assert (np.diff(heard[1000:1000 + ramp, 0]) < 0).all() and (heard[:, 1] == np.float32(BGM)).all()


def test_two_plans_at_once_join_what_was_heard_last():
    """W and its undo can both arrive between two reads of the sink. The first plan was never heard then."""
    device, generation = ring(1.)
    old, bgm = np.full(RATE, FILM_A), np.full(RATE, BGM)
    device.append(lanes(old, bgm).tobytes(), generation, threading.Event())
    out = [pull(device, 960)]
    for level in (FILM_B, FILM_A):
        assert device.splice(960, [lanes(np.full(RATE, level), bgm).tobytes()], ('A1', 'A2'), (1., 1.), 0, threading.Event())
    out.append(pull(device, 960))
    heard = np.concatenate(out)
    assert np.abs(np.diff(heard[:, 0])).max() < .01 and (heard[:, 1] == np.float32(BGM)).all()


def test_the_plan_of_the_first_edit_does_not_lift_the_silence_of_the_second():
    """W, W: the splice of the first W arrives while the second waits. The film behind the second cut stays silent."""
    device, generation = ring(1.5)
    device.append(lanes(np.full(RATE, FILM_A), np.full(RATE, BGM)).tobytes(), generation, threading.Event())
    pull(device, 960)
    device.gate_lanes(('A1',), 6000)
    first = device._gate_serial
    device.gate_lanes(('A1',), 9000, more=True)
    assert [at for _, _, at in device._gates] == [6000, 9000]
    values = lanes(np.full(RATE, FILM_B), np.full(RATE, BGM))
    at = device.timeline_frame
    assert device.splice(at, [values.tobytes()], ('A1', 'A2'), (1., 1.), -500, threading.Event(), first) is None      # no PCM for there
    assert device.splice(at - 960, [values.tobytes()], ('A1', 'A2'), (1., 1.), -500, threading.Event(), first)
    assert [at for _, _, at in device._gates] == [8500]           # it moves with the film
    heard = np.concatenate([pull(device, 960) for _ in range(12)])
    assert (heard[3000:4800, 0] < -.18).all() and np.abs(heard[-3000:, 0]).max() < 1e-3
    device.gate_lanes(('A1',))
    assert len(device._gates) == 1                                # a gate without ``more`` stands in the place of all


@pytest.mark.parametrize('speed', SPEEDS)
def test_any_order_of_edits_keeps_the_bgm(speed):
    """The BGM is a steady level: a gap, a repeat with a jump or a lost ramp would show in it."""
    for seed in range(10):
        rng = random.Random(seed)
        device, generation = ring(speed, start=5 * RATE)
        out, stop, serials = [], threading.Event(), []

        def fill():
            while device._size < RATE * 16 // 2:
                assert device.append(lanes(np.full(4096, rng.choice((FILM_A, FILM_B))), np.full(4096, BGM)).tobytes(), device._generation, stop)
        fill()
        for _ in range(60):
            what = rng.choice(('pull', 'pull', 'gate', 'gate', 'splice'))
            if what == 'gate':
                device.gate_lanes(('A1',), rng.choice((None, device.timeline_frame + rng.randrange(20_000))), more=rng.random() < .7)
                serials.append(device._gate_serial)
            elif what == 'splice':
                shift = rng.choice((0, 0, -4800, 9600))
                first = device.timeline_frame + shift - rng.randrange(480)
                block = lanes(np.full(RATE, rng.choice((FILM_A, FILM_B))), np.full(RATE, BGM))
                assert device.splice(first, [block.tobytes()], ('A1', 'A2'), (1., 1.), shift, stop, rng.choice([None, *serials[-2:]]))
            told = device.bytesAvailable() // 8
            block = pull(device, rng.choice((33, 480, 960, 3840)))
            assert len(block) and (len(block) >= told or len(block) in (33, 480, 960, 3840))
            out.append(block)
            fill()
        heard = np.concatenate(out)
        assert gaps(heard[960:, 1], BGM) == 0, seed


def test_the_place_in_the_film_is_the_film_that_was_taken():
    device, generation = ring(2., start=48_000)
    device.append(lanes(tone(RATE), tone(RATE)).tobytes(), generation, threading.Event())
    given = len(pull(device, 9600))
    assert given * 2 <= device.timeline_frame - 48_000 <= given * 2 + device.frames_for(0)
    assert device.speed == 2. and ring(1.)[0].speed == 1. and ring(1.)[0]._tempo is None         # 1x has no filter


# ---- the endpoint: request in, sound out

def film(path, left, right, seconds=8):
    write_wav(path, np.tile(np.array([[round(left * 32767), round(right * 32767)]], dtype='<i2'), (RATE * seconds, 1)), RATE)
    return str(path)


def buffered(worker, frames):
    until = time.monotonic() + 15
    while worker.device.buffered_bytes() < frames * 8 or worker._continuation is not None and worker._continuation.generation is None:
        assert time.monotonic() < until, worker.said[-1:]
        time.sleep(.002)


@pytest.mark.parametrize('speed', SPEEDS)
def test_from_the_edit_to_the_sound_of_the_next_film(endpoint, tmp_path, speed):   # noqa: F811
    a, b, bgm = film(tmp_path / 'a.wav', FILM_A, 0), film(tmp_path / 'b.wav', FILM_B, 0), film(tmp_path / 'bgm.wav', 0, BGM)

    def ask(clip, at, *, epoch=1, offset=0, on=False, paused=False, generation=1):
        layers = [dict(track_id=t, audio_track_id=t, source_path=p, source_ms=at, project_ms=at, gain_db=0., playback_rate=1.)
                  for t, p in (('A1', clip), ('A2', bgm)) if p]
        endpoint.synchronize(dict(layers[0], mix_layers=layers, audible=True, paused=paused, transport_rate=speed, clip_rate=1.,
                                  volume=1., session_generation=1, transport_generation=(generation, 0),
                                  timeline=dict(epoch=epoch, offset_ms=offset, continuous=on)))
    ask(a, 1000, paused=True)
    buffered(endpoint, 4800)
    ask(a, 1000)
    device = endpoint.device
    assert device.speed == speed
    out = [pull(device, 4800)]
    endpoint.sink.processed = 100_000
    endpoint._emit('PLAYING')
    epoch, place, applied, told = endpoint.said[-1]['timeline']
    assert (epoch, applied, told) == (1, 0, speed) and place == pytest.approx(1000 + 100 * speed, abs=1)
    endpoint.gate(dict(session_generation=1, timeline_epoch=1, tracks=['A1'], from_ms=None, offset_ms=0))
    ring_before, decoder = device._generation, endpoint.process
    ask(b, 1200, on=True, generation=2)
    out.append(pull(device, 480))
    buffered(endpoint, 4800)
    APP.processEvents()
    if endpoint._continuation is not None:
        endpoint._continuation_ready(endpoint._continuation)
    assert endpoint.said[-1]['transport_generation'] == (2, 0) and device._generation == ring_before + 1
    assert endpoint.process is not decoder and not device._gates
    for _ in range(12):
        buffered(endpoint, 960)
        out.append(pull(device, 960))
    # The next film is muted: one lane less in the same stream.
    ask('', 1500, on=True, generation=2)
    buffered(endpoint, 4800)
    if endpoint._continuation is not None:
        endpoint._continuation_ready(endpoint._continuation)
    for _ in range(12):
        buffered(endpoint, 960)
        out.append(pull(device, 960))
    heard = np.concatenate(out)
    assert gaps(heard[960:, 1], BGM) == 0
    assert heard[2400, 0] == pytest.approx(FILM_A, abs=.01) and (heard[14_000:15_000, 0] < -.18).all()
    assert np.abs(heard[-2000:, 0]).max() < 1e-3
    # A jump is still a jump: another epoch, a new stream.
    ask(a, 5000, epoch=2, paused=True, generation=3)
    assert pull(device, 480).size == 0 and endpoint._timeline_applied_ms == 0


def test_a_stream_that_begins_after_a_q_knows_that_q(endpoint, tmp_path):   # noqa: F811
    """The place it starts from is asked for in the edited project; a later edit adds only its own move."""
    bgm = film(tmp_path / 'bgm.wav', 0, BGM)
    endpoint.synchronize(dict(source_path=bgm, source_ms=1000, project_ms=1000, audible=True, paused=True, transport_rate=1.5, clip_rate=1.,
                              volume=1., session_generation=1, track_id='A2', transport_generation=(1, 0),
                              timeline=dict(epoch=1, offset_ms=-2000, continuous=False)))
    assert endpoint._timeline_applied_ms == -2000 and endpoint._timeline_origin_ms == 1000


def test_another_speed_is_no_continuation(endpoint, tmp_path):   # noqa: F811
    bgm = film(tmp_path / 'bgm.wav', 0, BGM)

    def ask(speed, on=False, paused=False):
        endpoint.synchronize(dict(source_path=bgm, source_ms=1000, project_ms=1000, audible=True, paused=paused, transport_rate=speed,
                                  clip_rate=1., volume=1., session_generation=1, track_id='A2', transport_generation=(1, 0),
                                  timeline=dict(epoch=1, offset_ms=0, continuous=on)))
    ask(1.5, paused=True)
    buffered(endpoint, 4800)
    ask(1.5)
    pull(endpoint.device, 960)
    before = endpoint.device._generation
    ask(1.5, on=True)
    assert endpoint.device._generation == before
    ask(1.25, on=True)
    assert endpoint._continuation is None and endpoint.device._generation != before and endpoint.device.speed == 1.25


# ---- the page's side of the sound

def facade(clock_generation=3):
    engine = audio_engine.StudioAudioEngine.__new__(audio_engine.StudioAudioEngine)
    engine.__dict__.update(_shutdown_requested=False, _session_generation=4, _telemetry={}, _timeline_epoch=2, _timeline_offset_ms=0,
                           _timeline_row=None, _timeline_held=False, _last_payload={'audible': True}, _last_source_request=None,
                           _request_generation=0, _output_suppressed=False, _pending_sync=None,
                           _av_sync_map_payload=None, _draining=False)
    engine._endpoint_observation_current = lambda _t: True
    engine._flush_sync = lambda: None
    page = SimpleNamespace(video=SimpleNamespace(_playback_clock=SimpleNamespace(generation=clock_generation)))
    engine.parent = lambda: page
    return engine, page


def test_the_place_of_the_sound_moves_at_the_speed_that_is_heard():
    engine, _ = facade()
    assert engine.timeline_speed() == 1.
    engine._timeline_row = ((2, 5000., 0, 2.), time.monotonic() - .5, 4)
    assert engine.timeline_speed() == 2.
    assert 6000. <= engine.timeline_position_ms() < 6200.


def test_a_hold_for_the_running_picture_ends_with_its_seek_or_pause():
    engine, page = facade()

    def continuous(paused=False):
        engine.synchronize(dict(source_path='bgm.wav', source_ms=100, project_ms=100, track_id='A2'), audible=True, paused=paused,
                           transport_rate=1., volume=1.)
        return engine._last_payload['timeline']['continuous']
    engine.hold_timeline(3)
    assert continuous() is True
    assert continuous(paused=True) is False
    page.video._playback_clock.generation = 4
    assert continuous() is False
    engine.hold_timeline()
    assert continuous() is True and continuous(paused=True) is True         # that of an edit does not ask
    engine.release_timeline()
    assert continuous() is False


def test_the_running_sound_is_the_one_asked_for_last_or_not_yet():
    engine, _ = facade()
    engine._last_payload = {'audible': True, 'transport_generation': (3, 2), 'source_path': 'a.mkv'}
    engine._telemetry = {'transport_generation': (3, 1)}
    assert not engine.timeline_taken() and engine.playing_layers() == (engine._last_payload,)
    engine._telemetry = {'transport_generation': (3, 2)}
    assert engine.timeline_taken()
    engine._last_payload = {'audible': False}         # (nothing to wait for)
    assert engine.timeline_taken() and engine.playing_layers() == ()
    engine._last_payload = {'audible': True, 'mix_layers': ['x', 'y']}
    assert engine.playing_layers() == ('x', 'y')


# ---- the picture meets the sound at another speed

@pytest.fixture
def page(monkeypatch):
    CLOCK.now = 100.
    monkeypatch.setattr(edit_continuity, 'time', CLOCK)
    monkeypatch.setattr('twobyteasr.playback.playback_plan.playback_plan', lambda project: project.plan)
    monkeypatch.setattr('twobyteasr.timeline.studio_edit_sequence.timeline_duration_ms', lambda _project: 60_000)
    return at_speed(Page(), 1.)


def at_speed(page, speed):
    """The stand-ins of the 1x tests, with a sound that goes through the film at ``speed``."""
    engine = page.audio_engine
    page.video._playback_rate = page._shuttle_speed = engine.speed = speed
    engine.timeline_speed = lambda: engine.speed
    engine.silent, engine.holds, engine.taken = [], [], False
    engine.silence_tracks = lambda tracks, *more: engine.silent.append((sorted(tracks), *more))

    def hold(clock_generation=None):
        engine.held = True
        engine.holds.append(clock_generation)
    engine.hold_timeline = hold
    engine.timeline_taken = lambda: engine.taken
    engine.playing_layers = lambda: tuple(dict(x, project_ms=round(engine.at)) for x in page.project.plan.audio_at(round(engine.at)))
    return page


def passes(page, ms):
    """Real milliseconds."""
    CLOCK.now += ms / 1000
    page.audio_engine.at += ms * page.audio_engine.speed


def w(page):
    playing = continuity_of(page)
    at = page.timeline.playhead_ms = round(page.audio_engine.timeline_position_ms())
    assert playing.begin(('A1',), at)
    page.project.plan = Plan(cut=at)
    playing.edited(at)
    page._seek(at / 1000)
    return playing


@pytest.mark.parametrize('speed', [1., *SPEEDS])
def test_the_picture_gets_the_same_real_time_at_every_speed(page, speed):
    at_speed(page, speed)
    playing = w(page)
    assert page.sought == [(5000, 5000 + round(LEAD_MS * speed))]
    page.landed()
    passes(page, LEAD_MS - 20)
    assert not playing.ready(lambda: True)
    assert playing.timer.remainingTime() <= 21          # real milliseconds until the sound is there
    passes(page, 19)
    assert playing.ready(lambda: True)
    assert page.audio_engine.silent[0] == (['A1'], 5000, True)          # up to the cut the film is right


@pytest.mark.parametrize('speed', [1., *SPEEDS])
@pytest.mark.parametrize('behind', [0, .7, 1.4, 25, 60])
def test_q_never_silences_the_film_that_goes_on(page, speed, behind):
    """The sound is often still short of the cut when Q is pressed. The film behind the cut is the one it is coming to."""
    at_speed(page, speed)
    playing = continuity_of(page)
    page.audio_engine.at = 5000. - behind
    assert playing.begin()
    page.project.plan = Plan(removed=2000)
    playing.edited(3000, 5000)
    page._seek(3.)
    assert playing.active and [call[0] for call in page.audio_engine.silent] == [[]]


@pytest.mark.parametrize('behind', [0, 25, 60])
def test_the_undo_of_a_q_never_silences_it_either(page, behind):
    playing = continuity_of(page)
    page.project.plan = Plan(removed=2000)
    page.audio_engine.at = 3000. - behind
    assert playing.begin()
    page.project.plan = Plan()
    playing.edited(5000, 3000)
    page._seek(5.)
    assert playing.active and [call[0] for call in page.audio_engine.silent] == [[]]


@pytest.mark.parametrize('behind', [0, 25, 60])
def test_a_film_that_does_change_there_is_silent_from_the_cut_on(page, behind):
    playing = continuity_of(page)
    page.audio_engine.at = 5000. - behind
    assert playing.begin()
    page.project.plan = Plan(cut=4900)              # as an undo of W does
    playing.edited(5000)
    page._seek(5.)
    assert page.audio_engine.silent == [(['A1'], 5000) if behind else (['A1'],)]


@pytest.mark.parametrize('path, away', [('a.mkv', 40), ('b.mkv', 0)])
def test_another_place_of_the_same_film_and_the_same_place_of_another_are_both_wrong(page, path, away):
    playing = continuity_of(page)
    assert playing.begin()
    page.project.plan = SimpleNamespace(audio_at=lambda at: [
        dict(audio_track_id='A1', source_path=path, source_ms=at + away), dict(audio_track_id='A2', source_path='bgm.wav', source_ms=at)])
    playing.edited(5000)
    page._seek(5.)
    assert page.audio_engine.silent == [(['A1'],)]


@pytest.mark.parametrize('speed', SPEEDS)
def test_too_late_is_too_late_in_real_time(page, speed):
    at_speed(page, speed)
    playing = w(page)
    page.landed()
    passes(page, LEAD_MS + 24)
    assert playing.ready(lambda: True)
    passes(page, 3)
    assert not playing.ready(lambda: True) and playing.tries == 1
    playing._again(playing.target_ms)
    here = round(page.audio_engine.timeline_position_ms())
    assert page.sought[-1] == (here, pytest.approx(here + (RETRY_MS + 50) * speed, abs=1))


@pytest.mark.parametrize('speed, shuttle, sound', [(4., 4., 4.), (1.5, 1.5, 1.), (1., 1., 1.5), (1.5, 1., 1.5), (1., 1.5, 1.5)])
def test_a_shuttle_and_a_change_of_speed_on_its_way_jump_as_before(page, speed, shuttle, sound):
    at_speed(page, speed)
    page._shuttle_speed, page.audio_engine.speed = shuttle, sound
    assert (sound > FASTEST) or speed != sound or shuttle != speed
    assert not continuity_of(page).begin(('A1',)) and not page.video._paused


@pytest.mark.parametrize('at', [4000.4, 4000.6])
def test_the_undo_to_the_very_start_does_not_leave_the_picture_standing(page, at):
    """A place that rounds to a hair before 0 ended the continuity: picture and BGM stood still for good."""
    playing = continuity_of(page)
    page.audio_engine.at = at
    playing.begin()
    playing.edited(0, 0)
    page._seek(0)
    assert playing.active and page.audio_engine.offset == -round(page.audio_engine.at)
    assert page.sought == [(0, LEAD_MS)]


def test_whatever_ends_the_continuity_lets_the_picture_go_on(page):
    playing = continuity_of(page)
    playing.begin(('A1',))
    playing.edited(5000)
    page._seek(9.)          # another seek than that of the edit
    APP.processEvents()
    assert not playing.active and page.sought == [(9000, 9000)] and page.video.resumed == [1]
    playing.hold_ended(True)
    page._seek(9.5)
    APP.processEvents()
    assert page.video.resumed == [1]            # a seek of its own is the canvas' own business


def test_an_edit_that_ended_the_continuity_and_never_seeks_gives_the_picture_back(page):
    playing = continuity_of(page)
    playing.begin()
    playing.stop()
    assert playing.forgotten.isActive()
    playing._forgotten()
    APP.processEvents()
    assert page.video.resumed == [1]


# ---- a track is switched

class Cut:
    """The list that mpv plays. ``fits``: the new plan shows the same pictures."""

    def __init__(self, page, fits=True):
        self.page, self.fits, self.bound = page, fits, (page.project.plan,)
        self.asked = 0

    def retune(self):
        self.asked += 1
        if self.fits:
            self.bound = (self.page.project.plan,)
        return self.fits


class Mix(Plan):
    def __init__(self, *tracks):
        super().__init__()
        self.tracks = tracks

    def audio_at(self, at):
        return [x for x in super().audio_at(at) if x['audio_track_id'] in self.tracks]


@pytest.mark.parametrize('listed', [True, False])
@pytest.mark.parametrize('speed', SPEEDS)
def test_a_muted_track_ends_at_once_and_neither_picture_nor_bgm_stops(page, speed, listed):
    at_speed(page, speed)
    if listed:
        page._cut_preview = Cut(page)
    before = page.project.plan
    page.project.plan = Mix('A2')
    if not listed:
        page.audio_engine.playing_layers = lambda: tuple(dict(x, project_ms=5000) for x in before.audio_at(5000))
    playing, engine = continuity_of(page), page.audio_engine
    assert playing.tracks_changed() is False            # (the page's own way hands over the new mix)
    assert engine.silent == [(['A1'],)] and engine.holds == [7] and engine.held
    assert not page.video._paused and page.sought == [] and not playing.active
    playing._taken()
    assert engine.held and playing.taken.isActive()
    engine.taken = True
    playing._taken()
    assert not engine.held and not playing.taken.isActive()


def test_a_track_that_comes_back_silences_nothing(page):
    page.project.plan = Mix('A2')
    page._cut_preview = Cut(page)
    page.project.plan = Mix('A1', 'A2')
    continuity_of(page).tracks_changed()
    assert page.audio_engine.silent == [] and page.audio_engine.held


def test_a_sound_that_never_answers_does_not_hold_for_good(page):
    page._cut_preview = Cut(page)
    playing = continuity_of(page)
    playing.tracks_changed()
    CLOCK.now += edit_continuity.TAKEN_LIMIT_S + .01
    playing._taken()
    assert not page.audio_engine.held


def test_a_seek_right_after_the_switch_is_a_jump(page):
    page._cut_preview = Cut(page)
    playing = continuity_of(page)
    playing.tracks_changed()
    page._seek(9.)
    assert page.sought == [(9000, 9000)] and not page.audio_engine.held and not playing.taken.isActive()


def test_an_edit_right_after_the_switch_keeps_the_hold(page):
    page._cut_preview = Cut(page)
    playing = continuity_of(page)
    playing.tracks_changed()
    w(page)
    playing._taken()
    assert playing.active and page.audio_engine.held and not playing.taken.isActive()


def test_a_switch_while_an_edit_waits_for_its_picture_asks_for_it_again(page):
    """The list that the picture was sought in is an old one by then."""
    page._cut_preview = Cut(page)
    playing = w(page)
    passes(page, 40)
    assert playing.tracks_changed() is True
    assert playing.active and page.sought[-1] == (5040, 5040 + LEAD_MS) and page._cut_preview.asked == 0
    assert page.audio_engine.offset == 0


def test_a_switch_inside_the_edit_itself_leaves_it_to_the_edit(page):
    playing = continuity_of(page)
    playing.begin()
    playing.edited(5000)
    assert playing.tracks_changed() is False and page.sought == [] and playing.expected == (5000, 5000)


@pytest.mark.parametrize('dark', [False, True])
def test_a_video_track_that_is_switched_goes_like_an_edit_that_moves_nothing(page, dark):
    """``dark``: no picture is there now, the switch brings it back."""
    page._cut_preview = Cut(page, fits=False)
    page.project.plan = Mix('A2')           # its linked sound goes and comes with it
    page.video._clock_only = dark
    playing = continuity_of(page)
    if dark:
        assert not playing.begin() and not page.video._paused          # an edit there is the page's own business
    assert playing.tracks_changed(pictures=False) is False and page.sought == [] and not page.audio_engine.held
    assert playing.tracks_changed(pictures=True) is True
    assert playing.active and page.video._paused and page.sought == [(5000, 5000 + LEAD_MS)]
    assert page.audio_engine.offset == 0 and page.audio_engine.held
    assert dark or page.audio_engine.silent == [(['A1'],)]


@pytest.mark.parametrize('why', ['paused', 'faster', 'no sound'])
def test_where_a_switch_cannot_go_on_the_page_does_what_it_did(page, why):
    page._cut_preview = Cut(page)
    if why == 'paused':
        page.video.playback_intended = False
    elif why == 'faster':
        at_speed(page, 4.)
    else:
        page.audio_engine.at = None
    assert continuity_of(page).tracks_changed(pictures=True) is False
    assert page._cut_preview.asked == 0 and page.sought == [] and not page.audio_engine.held


@pytest.mark.parametrize('change, same', [('mute', True), ('order', False)])
def test_mpv_keeps_its_list_while_only_the_sound_changes(tmp_path, change, same):
    from twobyteasr.playback.playback_plan import invalidate_playback_plan, playback_plan
    from twobyteasr.projects.studio_project import AudioClip, AudioTrack
    from twobyteasr.studio.studio_cut_preview import StudioCutPreview

    owner = QWidget()
    owner.project = project_for(tmp_path / 'two.mp4', [(0, 1000), (1500, 2000)])
    owner._close_requested, owner._studio_trace = False, lambda *_a, **_k: None
    states = []
    owner._refresh_edit_playback_state = lambda: states.append(cut.current() is not None)
    clips = [AudioClip(f'a{c.id}', c.asset_id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
             for c in owner.project.video_tracks[0].clips]
    owner.project.audio_tracks = [AudioTrack('A1', 'A1', clips=clips)]
    cut = StudioCutPreview(owner, automatic=True)
    try:
        assert cut._prepared(owner.project, 10.)
        cut.bound, cut.loaded = cut.ready, cut.ready[2]
        plan, _spec, playing = cut.bound
        assert cut.retune() and cut.bound[2] == playing and states == []       # nothing has changed
        if change == 'mute':
            owner.project.audio_tracks[0].muted = True
        else:
            clips = owner.project.video_tracks[0].clips
            clips[1].source_in_ms += 100
            clips[1].source_out_ms += 100
        invalidate_playback_plan(owner.project, change)
        assert playback_plan(owner.project) is not plan
        assert cut.retune(timeout=10.) is same
        if same:
            assert cut.current() is not None and states == [True]         # and the page still plays from the list
            for muted in (False, True):
                owner.project.audio_tracks[0].muted = muted
                invalidate_playback_plan(owner.project, change)
                assert cut.retune(timeout=10.)
            assert cut.loaded == playing and os.path.exists(playing)      # mpv may read it any time
        else:
            assert cut.bound[2] == playing and states == []
    finally:
        cut.close()
        owner.close()
