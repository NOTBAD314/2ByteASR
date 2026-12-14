"""``picture.simulate``: a clip's sway worked out on the preview lane, in pieces, with the preview's frames in
between. The painter is a stand-in driven by events; every one that waits is released in ``finally``."""
from __future__ import annotations

import logging
import os
import threading
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.puppet_fakes import Mirror, Raising, quiet_hooks  # noqa: E402,F401
from tests.test_puppet_picture_lanes import EFFECTS, _logged, _pixels, _soon, picture, recovered  # noqa: E402,F401

LOGGER = 'twobyteasr.puppet.picture'
PIECE = 10                                  # frames in one of the stand-in's pieces


class Swaying:
    """Mirrors, and simulates pin 'a' in pieces of PIECE frames. ``log`` is what it was asked, in order;
    ``gates[n]`` (an Event) holds piece n until it is set, ``errors[n]`` is raised by it; ``running`` as the
    engine painter's. ``begun[n]`` is set when piece n begins."""

    def __init__(self, *, gates=None, errors=None, error_ends_engine=False):
        self.log, self.threads = [], set()
        self.gates, self.errors, self.error_ends_engine = gates or {}, errors or {}, error_ends_engine
        self.begun = [threading.Event() for _ in range(20)]
        self.running, self.closed = False, threading.Event()

    def _note(self, what):
        self.log.append(what)
        self.threads.add(threading.current_thread().name)

    def warm(self):
        self._note('warm')
        self.running = True

    def render(self, request):
        self._note(f'frame {request.frame}')
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def simulation(self, binding, last_frame):
        values = []
        for n, first in enumerate(range(0, last_frame + 1, PIECE)):
            if n:
                yield
            self._note(f'piece {n}')
            self.begun[n].set()
            if n in self.gates:
                self.gates[n].wait(30)
            if n in self.errors:
                self.running = not self.error_ends_engine
                raise self.errors[n]
            values += [float(value) for frame in range(first, min(first + PIECE, last_frame + 1)) for value in (frame, -frame)]
        return {'a': values}

    def close(self):
        self.running = False
        self.closed.set()


class Asking(threading.Thread):
    """``picture.simulate`` on a thread of its own."""

    def __init__(self, picture, last_frame=25, effects=EFFECTS, cancelled=None):  # noqa: F811
        super().__init__(name='asking', daemon=True)
        self.told = (effects, last_frame)
        self.options, self.picture = {} if cancelled is None else {'cancelled': cancelled}, picture
        self.positions = self.error = self.took = None
        self.start()

    def run(self):
        began = time.monotonic()
        try:
            self.positions = self.picture.simulate(*self.told, **self.options)
        except BaseException as exc:
            self.error = exc
        self.took = time.monotonic() - began

    def result(self, within=10.0):
        self.join(within)
        assert not self.is_alive(), 'simulate did not come back'
        if self.error is not None:
            raise self.error
        return self.positions

    def code(self):
        with pytest.raises(self.picture.SimulationFailed) as caught:
            self.result()
        return caught.value.code


def _expected(last_frame):
    return {'a': [value for n in range(last_frame + 1) for value in (float(n), -float(n))]}


def _painting(picture, fake):  # noqa: F811
    """The lane drawing with ``fake``, its painter warmed up and one frame drawn."""
    picture.set_renderer_factory(lambda purpose: fake)
    assert _soon(lambda: picture.puppet_picture(_pixels(), EFFECTS, 0) is not None and 'frame 0' in fake.log)
    del fake.log[:]
    return fake


def test_the_positions_come_from_the_lanes_own_thread(picture):
    fake = Swaying()
    picture.set_renderer_factory(lambda purpose: fake)
    assert Asking(picture, 25).result() == _expected(25)
    assert fake.log == ['warm', 'piece 0', 'piece 1', 'piece 2'] and fake.threads == {'puppet-preview'}
    assert Asking(picture, 0).result() == _expected(0)
    assert picture.lane_state('preview') == 'ready' and picture.lane_state('export') == 'idle'


def test_it_is_refused_on_the_gui_thread_and_on_the_lanes_own(picture):
    """Either would stop what it waits for: the window, or the lane itself."""
    fake, caught = Swaying(), []
    picture.set_renderer_factory(lambda purpose: fake)
    with pytest.raises(AssertionError):
        picture.simulate(EFFECTS, 3)
    assert picture.lane_state('preview') == 'idle' and fake.log == []

    def from_the_lane(purpose):
        try:
            picture.simulate(EFFECTS, 3)
        except AssertionError as exc:
            caught.append(exc)
    leave = picture.on_recovered(from_the_lane)
    try:
        assert Asking(picture, 3).result() == _expected(3)
    finally:
        leave()
    assert len(caught) == 1


@pytest.mark.parametrize('effects', [None, {}, {'puppet': {'id': 'p'}}, {'puppet': 'junk'}])
def test_a_clip_without_a_puppet_is_a_document_error_and_makes_no_lane(picture, effects):
    assert Asking(picture, 3, effects).code() == 'document'
    assert picture.lane_state('preview') == 'idle'


def test_a_frame_asked_meanwhile_is_drawn_before_the_next_piece(picture, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    gate = threading.Event()
    fake = _painting(picture, Swaying(gates={0: gate}))
    pixels = _pixels()
    try:
        asking = Asking(picture, 25)
        assert fake.begun[0].wait(5)
        threading.Timer(0.1, gate.set).start()
        assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 100), pixels[:, ::-1])
        assert asking.result() == _expected(25)
        assert fake.log == ['piece 0', 'frame 3', 'piece 1', 'piece 2']
        assert _logged(caplog) == []
    finally:
        gate.set()


def test_a_frame_a_piece_held_up_fails_nothing_and_is_announced(picture, recovered, caplog):
    """The caller waits its half second, gets the source, and is told when the piece is over; the frame it asks
    for then comes before the next piece. Nothing rests: the painter was busy, not broken."""
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    gate, pixels, again = threading.Event(), _pixels(), []
    fake = _painting(picture, Swaying(gates={0: gate}))
    event, _seen = recovered
    event.clear()
    ask_again = threading.Event()

    def repaint():
        ask_again.wait(10)
        event.wait(10)
        again.append(picture.puppet_picture(pixels, EFFECTS, 200))
    repainting = threading.Thread(target=repaint, daemon=True)
    repainting.start()
    try:
        asking = Asking(picture, 25)
        assert fake.begun[0].wait(5)
        began = time.monotonic()
        assert picture.puppet_picture(pixels, EFFECTS, 100) is pixels
        took = time.monotonic() - began
        assert picture.TIMEOUT_S['preview'] - .02 <= took < picture.TIMEOUT_S['preview'] + .4, took
        assert picture.lane_state('preview') == 'ready' and picture.would_ask(EFFECTS) and not event.is_set()
        ask_again.set()
        gate.set()
        assert asking.result() == _expected(25)
        repainting.join(5)
        assert np.array_equal(again[0], pixels[:, ::-1])
        assert fake.log == ['piece 0', 'frame 6', 'piece 1', 'piece 2'], 'the abandoned frame 3 is not drawn'
        assert _logged(caplog) == []
    finally:
        gate.set()
        ask_again.set()


def test_a_frame_cancelled_during_a_piece_does_not_hold_up_the_next(picture):
    """Scrubbing: the painter never began the cancelled frame, so the lane takes the next one."""
    gate, pixels = threading.Event(), _pixels()
    fake = _painting(picture, Swaying(gates={0: gate}))
    try:
        asking = Asking(picture, 15)
        assert fake.begun[0].wait(5)
        asked = []
        assert picture.puppet_picture(pixels, EFFECTS, 100, cancelled=lambda: asked.append(1) or len(asked) > 2) is pixels
        threading.Timer(0.1, gate.set).start()
        assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 200), pixels[:, ::-1])
        assert asking.result() == _expected(15) and fake.log == ['piece 0', 'frame 6', 'piece 1']
    finally:
        gate.set()


def test_cancelling_comes_back_at_once_and_the_rest_is_not_worked_out(picture):
    gate, stop = threading.Event(), threading.Event()
    fake = _painting(picture, Swaying(gates={0: gate}))
    try:
        asking = Asking(picture, 95, cancelled=stop.is_set)
        assert fake.begun[0].wait(5)
        began = time.monotonic()
        stop.set()
        assert asking.code() == 'cancelled' and time.monotonic() - began < 1
        gate.set()
        pixels = _pixels()
        assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 100), pixels[:, ::-1])
        assert Asking(picture, 5).result() == _expected(5)
        assert fake.log == ['piece 0', 'frame 3', 'piece 0'], 'the cancelled one had nine pieces to go'
    finally:
        gate.set()
    assert Asking(picture, 5, cancelled=lambda: True).code() == 'cancelled'


def test_closing_the_lane_ends_it_at_once(picture):
    """The page closed or the core pack is being removed, in the middle of a piece: the caller is told right
    away, and the painter is closed as soon as the piece is over, with no other begun."""
    gate = threading.Event()
    fake = _painting(picture, Swaying(gates={0: gate}))
    try:
        first, second = Asking(picture, 95), None
        assert fake.begun[0].wait(5)
        second = Asking(picture, 5)
        closing = threading.Thread(target=picture.close_all, daemon=True)
        closing.start()
        assert first.code() == 'closed' and second.code() == 'closed'
        assert first.took < 5 and not fake.closed.is_set()
        gate.set()
        assert fake.closed.wait(5) and fake.log == ['piece 0']
        closing.join(5)
    finally:
        gate.set()


def test_several_at_once_are_answered_one_after_the_other(picture):
    gate = threading.Event()
    fake = _painting(picture, Swaying(gates={0: gate}))
    try:
        first = Asking(picture, 25)
        assert fake.begun[0].wait(5)
        second = Asking(picture, 15)
        gate.set()
        assert first.result() == _expected(25) and second.result() == _expected(15)
        assert fake.log == ['piece 0', 'piece 1', 'piece 2', 'piece 0', 'piece 1']
    finally:
        gate.set()


# ---------------------------------------------------------------- what goes wrong

def test_no_painter_is_told_by_its_reason_also_during_the_rest(picture):
    made = []

    def factory(purpose):
        made.append(purpose)
        raise picture.Unavailable('not_installed')
    picture.set_renderer_factory(factory)
    assert Asking(picture).code() == 'not_installed' and picture.lane_state('preview') == 'resting'
    assert Asking(picture).code() == 'not_installed' and made == ['preview'], 'the rest holds for a simulation too'


class Refused(Exception):
    """As ``engine_process.EngineUnavailable``."""

    def __init__(self, code, remote_code=''):
        super().__init__(code)
        self.code, self.remote_code = code, remote_code


@pytest.mark.parametrize('error, code', [
    (Refused('remote', 'bad_texture'), 'bad_texture'), (ValueError('no such document'), 'document'),
    (RuntimeError('a defect'), 'error')])
def test_a_refusal_fails_the_simulation_and_leaves_the_lane_alone(picture, error, code, recovered):
    fake = _painting(picture, Swaying(errors={1: error}))
    recovered[1].clear()
    pixels = _pixels()
    asking = Asking(picture)
    assert asking.code() == code and asking.error.__cause__ is error
    assert picture.lane_state('preview') == 'ready' and recovered[1] == []
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 100), pixels[:, ::-1])
    assert fake.log == ['piece 0', 'piece 1', 'frame 3'], 'not warmed up again'


def test_an_engine_that_went_down_rests_the_lane_as_a_failed_frame_does(picture, monkeypatch, caplog):
    fake = _painting(picture, Swaying(errors={1: Refused('crashed')}, error_ends_engine=True))
    assert Asking(picture).code() == 'crashed'
    assert picture.lane_state('preview') == 'resting' and _logged(caplog)[0][1:] == ('preview', 'simulation')
    pixels = _pixels()
    assert picture.puppet_picture(pixels, EFFECTS, 100) is pixels
    assert Asking(picture).code() == 'resting', 'an engine is not started again during the rest'
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.05)
    fake.errors.clear()
    time.sleep(.1)
    assert Asking(picture).result() == _expected(25)
    assert fake.log[:3] == ['piece 0', 'piece 1', 'warm'] and fake.log.count('warm') == 2 - (fake.log[3] != 'warm')


def test_a_core_pack_that_changed_fails_it_without_a_rest(picture):
    fake = _painting(picture, Swaying(errors={1: picture.Unavailable('core_pack_changed')}, error_ends_engine=True))
    assert Asking(picture).code() == 'core_pack_changed' and picture.lane_state('preview') == 'ready'
    fake.errors.clear()
    assert Asking(picture).result() == _expected(25)
    assert fake.log == ['piece 0', 'piece 1', 'warm', 'piece 0', 'piece 1', 'piece 2']


def test_a_painter_that_is_only_resting_still_simulates(picture, monkeypatch):
    """After a slow frame the preview rests; its engine is fine."""
    fake = _painting(picture, Swaying())
    slow, draw = threading.Event(), fake.render
    monkeypatch.setattr(fake, 'render', lambda request: slow.wait(30) and draw(request) is None or None)
    try:
        assert picture.puppet_picture(pixels := _pixels(), EFFECTS, 100) is pixels
        asking = Asking(picture, 5)
        slow.set()
        assert asking.result() == _expected(5) and picture.lane_state('preview') == 'resting'
    finally:
        slow.set()


def test_a_painter_that_cannot_simulate_is_an_error(picture):
    picture.set_renderer_factory(lambda purpose: Mirror())
    assert Asking(picture).code() == 'error' and picture.lane_state('preview') == 'ready'


# ---------------------------------------------------------------- starting up

def test_the_painter_is_started_for_it_and_the_preview_stays_on_the_source_quietly(picture, recovered):
    fake, warmed, warming, warm = Swaying(), threading.Event(), threading.Event(), Swaying.warm
    fake.warm = lambda: (warming.set(), warmed.wait(30), warm(fake))
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        asking = Asking(picture)
        assert warming.wait(5) and picture.lane_state('preview') == 'warming'
        assert picture.puppet_picture(pixels, EFFECTS, 100) is pixels
        warmed.set()
        assert asking.result() == _expected(25) and recovered[0].is_set()
        assert fake.log == ['warm', 'piece 0', 'piece 1', 'piece 2']
    finally:
        warmed.set()


def test_a_start_that_overruns_is_not_waited_for(picture, monkeypatch):
    monkeypatch.setitem(picture.START_TIMEOUT_S, 'preview', 0.2)
    fake, warmed = Swaying(), threading.Event()
    fake.warm = lambda: warmed.wait(30)
    picture.set_renderer_factory(lambda purpose: fake)
    try:
        asking = Asking(picture)
        assert asking.code() == 'start_timeout' and asking.took < 5
    finally:
        warmed.set()


def test_a_frame_that_fails_between_two_pieces_ends_a_simulation_that_needs_the_engine_again(picture):
    gate = threading.Event()
    fake = _painting(picture, Swaying(gates={0: gate}))
    fake.render = Raising().render
    try:
        asking = Asking(picture)
        assert fake.begun[0].wait(5)
        threading.Timer(0.1, gate.set).start()
        assert picture.puppet_picture(pixels := _pixels(), EFFECTS, 100) is pixels
        assert asking.code() == 'resting' and fake.log == ['piece 0']
    finally:
        gate.set()
