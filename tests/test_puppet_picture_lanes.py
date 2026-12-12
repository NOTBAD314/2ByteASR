"""The painter lanes of the puppet picture hook (M1.2 task 0, 2026-12-10): the painter's warm-up, waits
a caller can cancel, and the notice that a lane is ready again.

A real engine needs time to start, can fail to and can be slow; ``tests/puppet_fakes.Warming`` stands in
for its start-up and is driven by events, not sleeps. Time bounds are generous. Every painter that waits
is released in ``finally``.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.puppet_fakes import Flaky, Mirror, Warming, hooks_may_warn, quiet_hooks  # noqa: E402,F401

LOGGER = 'twobyteasr.puppet.picture'
EFFECTS = {'puppet': {'id': 'p', 'doc': 'ab' * 32}}


def _pixels() -> np.ndarray:
    return np.random.default_rng(11).integers(0, 256, (6, 8, 4), dtype=np.uint8)


def _logged(caplog) -> list[tuple]:
    """(level, purpose, reason) of what the picture module logged."""
    return [(record.levelno, *record.args[:2]) for record in caplog.records if record.name == LOGGER]


def _soon(check, within=5.0) -> bool:
    deadline = time.monotonic() + within
    while not check():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _puppet_threads() -> list[str]:
    return [thread.name for thread in threading.enumerate() if thread.name.startswith('puppet-')]


class Asked:
    """Hangs until ``release`` is set (by the test or by ``close()``, at most 30 seconds), then mirrors;
    ``asked`` is set once a frame was asked for."""

    def __init__(self):
        self.asked, self.release = threading.Event(), threading.Event()
        self.requests = 0

    def render(self, request):
        self.requests += 1
        self.asked.set()
        self.release.wait(30)
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def close(self):
        self.release.set()


@pytest.fixture
def picture():
    from twobyteasr.puppet import picture
    picture.reset()
    try:
        yield picture
    finally:
        picture.set_renderer_factory(None)
        picture.reset()


@pytest.fixture
def recovered(picture):
    """(an event set by ``on_recovered``, the (purpose, thread name) of each call)."""
    seen, event = [], threading.Event()

    def note(purpose):
        seen.append((purpose, threading.current_thread().name))
        event.set()
    unsubscribe = picture.on_recovered(note)
    try:
        yield event, seen
    finally:
        unsubscribe()


def test_lane_state_makes_no_lane(picture):
    assert picture.lane_state('preview') == picture.lane_state('export') == 'idle'
    assert _puppet_threads() == []
    with pytest.raises(ValueError):
        picture.lane_state('print')


def test_warm_runs_on_the_lane_right_after_the_factory(picture, recovered, caplog):
    """A preview caller gets the source at once while the painter warms up; nothing is logged, nothing
    rests, and the lane says so when it is ready. The frame asked for meanwhile is not drawn later."""
    from tests.puppet_fakes import Counting
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    event, seen = recovered
    order = []
    fake = Warming(Counting(Mirror()))

    def factory(purpose):
        order.append(('factory', threading.current_thread().name))
        return fake
    picture.set_renderer_factory(factory)
    pixels = _pixels()
    try:
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
        assert time.perf_counter() - began < picture.TIMEOUT_S['preview']
        assert fake.warming.wait(5)
        assert order == [('factory', 'puppet-preview')] and fake.threads == ['puppet-preview']
        assert picture.lane_state('preview') == 'warming'
        took = []
        for ms in (40, 80, 120):
            began = time.perf_counter()
            assert picture.puppet_picture(pixels, EFFECTS, ms) is pixels
            took.append(time.perf_counter() - began)
        assert max(took) < 0.05, took
        assert picture.would_ask(EFFECTS) is False
        assert picture.lane_state('preview') == 'warming' and not event.is_set()
        assert _logged(caplog) == []
    finally:
        fake.ready.set()
    assert event.wait(5)
    assert seen == [('preview', 'puppet-preview')]
    assert picture.lane_state('preview') == 'ready' and picture.would_ask(EFFECTS) is True
    assert fake.inner.requests == [], 'a frame its caller stopped waiting for was drawn'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0), pixels[:, ::-1])
    assert _logged(caplog) == []


def test_a_painter_without_warm_is_ready_at_once(picture):
    picture.set_renderer_factory(lambda purpose: Mirror())
    pixels = _pixels()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0), pixels[:, ::-1])
    assert picture.lane_state('preview') == 'ready'


@pytest.mark.parametrize('kind', ['error', 'unavailable'])
def test_a_warm_up_that_raises_rests_the_lane(picture, caplog, kind):
    caplog.set_level(logging.INFO, logger=LOGGER)
    closed = threading.Event()

    class Closing(Mirror):
        def close(self):
            closed.set()
    error = RuntimeError('engine would not start') if kind == 'error' else picture.Unavailable('engine_missing')
    fake = Warming(Closing(), error=error)
    fake.ready.set()                                             # warm() raises at once
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
    assert _soon(lambda: picture.lane_state('preview') == 'resting'), picture.lane_state('preview')
    assert closed.wait(5), 'the painter that did not start was not closed'
    began = time.perf_counter()
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels
    assert time.perf_counter() - began < 0.05
    expected = (logging.WARNING, 'preview', 'start_failed') if kind == 'error' else (logging.INFO, 'preview', 'engine_missing')
    assert _logged(caplog) == [expected]


def test_a_warm_up_that_overruns_rests_the_lane_until_the_rest_is_over(picture, monkeypatch, caplog, recovered):
    """It counts as a failure once it overran ``START_TIMEOUT_S``; a warm-up that ends late leaves the lane
    resting, and the lane gets ready by itself after the rest, because a caller went without a picture."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    event, seen = recovered
    monkeypatch.setitem(picture.START_TIMEOUT_S, 'preview', 0.2)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 1.5)
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
        assert fake.warming.wait(5)
        assert _soon(lambda: picture.lane_state('preview') == 'resting'), picture.lane_state('preview')
        assert _logged(caplog) == [(logging.WARNING, 'preview', 'start_timeout')]
        assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels
    finally:
        fake.ready.set()                                         # the warm-up ends, late
    assert fake.warmed.wait(5)
    assert picture.lane_state('preview') == 'resting' and not event.is_set()
    assert event.wait(5), 'the lane did not get ready after the rest'
    assert seen == [('preview', 'puppet-preview')]
    assert picture.lane_state('preview') == 'ready'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 80), pixels[:, ::-1])
    assert _logged(caplog) == [(logging.WARNING, 'preview', 'start_timeout')]


def test_export_waits_for_the_warm_up_and_then_for_the_frame(picture, monkeypatch):
    """The frame's own wait starts when the painter is ready, so a warm-up longer than TIMEOUT_S is fine."""
    monkeypatch.setitem(picture.TIMEOUT_S, 'export', 0.2)
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    answers = []
    caller = threading.Thread(target=lambda: answers.append(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export')))
    caller.start()
    try:
        assert fake.warming.wait(5)
        assert picture.lane_state('export') == 'warming'
        caller.join(0.4)
        assert caller.is_alive() and answers == [], 'the export did not wait for the warm-up'
    finally:
        fake.ready.set()
    caller.join(5)
    assert not caller.is_alive()
    assert np.array_equal(answers[0], pixels[:, ::-1])
    assert picture.lane_state('export') == 'ready'


def test_export_takes_the_source_when_the_warm_up_overruns(picture, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    monkeypatch.setitem(picture.START_TIMEOUT_S, 'export', 0.3)
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 0, purpose='export') is pixels
        took = time.perf_counter() - began
        assert 0.25 <= took < 2, took
        assert picture.lane_state('export') == 'resting'
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 40, purpose='export') is pixels
        assert time.perf_counter() - began < 0.05
        assert _logged(caplog) == [(logging.WARNING, 'export', 'start_timeout')]
    finally:
        fake.ready.set()


def test_a_cancelled_wait_gives_the_source_soon_and_fails_nothing(picture, caplog):
    """Once ``cancelled`` says so the call returns within 0.5 s; the lane is not failed and logs nothing: an
    export asked while the painter is still busy with the frame nobody waits for waits behind it."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    fake = Asked()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    stop, answers = threading.Event(), []

    def call():
        answers.append(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export', cancelled=stop.is_set))
        answers.append(time.perf_counter())
    caller = threading.Thread(target=call)
    caller.start()
    try:
        assert fake.asked.wait(5)
        stopped = time.perf_counter()
        stop.set()
        caller.join(2)
        assert not caller.is_alive() and answers[0] is pixels
        assert answers[1] - stopped <= 0.5, answers[1] - stopped
        assert picture.lane_state('export') == 'ready'      # a next export would wait behind that frame
    finally:
        fake.release.set()
    assert _soon(lambda: picture.lane_state('export') == 'ready'), picture.lane_state('export')
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 40, purpose='export'), pixels[:, ::-1])
    assert _logged(caplog) == []


def test_a_cancelled_warm_up_wait_fails_nothing(picture, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    stop, answers = threading.Event(), []
    caller = threading.Thread(target=lambda: answers.append(
        picture.puppet_picture(pixels, EFFECTS, 0, purpose='export', cancelled=stop.is_set)))
    caller.start()
    try:
        assert fake.warming.wait(5)
        stop.set()
        caller.join(0.5)
        assert not caller.is_alive() and answers == [pixels]
    finally:
        fake.ready.set()
    assert _soon(lambda: picture.lane_state('export') == 'ready'), picture.lane_state('export')
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 40, purpose='export'), pixels[:, ::-1])
    assert _logged(caplog) == []


def test_a_call_cancelled_already_asks_nothing(picture):
    fake = Asked()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    for purpose in ('preview', 'export'):
        assert picture.puppet_picture(pixels, EFFECTS, 0, purpose=purpose, cancelled=lambda: True) is pixels
    assert fake.requests == 0 and _puppet_threads() == []


def test_waits_look_at_cancelled_every_50_ms(picture):
    fake = Asked()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    looked = []

    def cancelled():
        looked.append(time.perf_counter())
        return len(looked) > 12
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0, purpose='export', cancelled=cancelled) is pixels
    finally:
        fake.release.set()
    gaps = np.diff(looked)
    assert len(looked) == 13
    assert np.median(gaps) <= 0.07 and gaps.max() <= 0.25, gaps     # 50 ms, with room for a busy machine


def test_recovery_callbacks_can_leave_and_one_that_raises_is_dropped(picture, caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)
    calls, kept = [], threading.Event()

    def raising(purpose):
        calls.append('raising')
        raise RuntimeError('repaint broke')

    def leaving(purpose):
        calls.append('leaving')

    def staying(purpose):
        calls.append(('staying', purpose))
        kept.set()
    off = [picture.on_recovered(raising), picture.on_recovered(leaving), picture.on_recovered(staying)]
    try:
        off[1]()
        for purpose in ('preview', 'export'):
            kept.clear()
            fake = Warming(Mirror())
            fake.ready.set()
            picture.set_renderer_factory(lambda _purpose, fake=fake: fake)
            picture.puppet_picture(_pixels(), EFFECTS, 0, purpose=purpose)
            assert kept.wait(5)
        assert calls == ['raising', ('staying', 'preview'), ('staying', 'export')]
        warnings = [record for record in caplog.records if record.name == LOGGER and record.levelno == logging.WARNING]
        assert len(warnings) == 1 and 'repaint broke' in warnings[0].getMessage()
    finally:
        for unsubscribe in off:
            unsubscribe()


def test_a_lane_that_rested_after_an_error_is_ready_again_by_itself(picture, monkeypatch, recovered):
    """A painter that raised: a preview caller refused during the rest gets a recovery notice after it,
    without calling again, so a paused picture can be drawn again."""
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)

    class OnceBroken(Mirror):
        broken = True

        def render(self, request):
            if self.broken:
                raise RuntimeError('fake puppet renderer failed for now')
            return super().render(request)
    fake = OnceBroken()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels           # refused: resting
    assert picture.lane_state('preview') == 'resting' and not event.is_set()
    fake.broken = False
    assert event.wait(5)
    assert seen == [('preview', 'puppet-preview')] and picture.lane_state('preview') == 'ready'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 80), pixels[:, ::-1])


def test_a_lane_closed_while_warming_up_announces_nothing(picture, recovered):
    """``reset`` (or a new factory) while the painter warms up: when the warm-up ends at last, the closed
    lane closes its painter and says nothing; the next call makes a new lane."""
    event, seen = recovered
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
        assert fake.warming.wait(5)
        picture.reset()                          # closes the lane; its painter is still warming up
        fake.ready.set()
        assert fake.warmed.wait(5)
        assert _soon(lambda: _puppet_threads() == [])
        assert not event.is_set() and seen == []
        assert picture.lane_state('preview') == 'idle'
    finally:
        fake.ready.set()


def test_an_export_cancelled_during_the_warm_up_leaves_the_next_export_waiting(picture):
    """Review r1 finding 1: the cancelled export's frame was never being drawn (the painter was still
    warming up), so it holds nothing up: an export started again meanwhile waits for the warm-up and gets
    the drawn frame instead of the source picture at once."""
    fake = Warming(Mirror())
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    stop, first, second = threading.Event(), [], []
    one = threading.Thread(target=lambda: first.append(
        picture.puppet_picture(pixels, EFFECTS, 0, purpose='export', cancelled=stop.is_set)))
    two = threading.Thread(target=lambda: second.append(picture.puppet_picture(pixels, EFFECTS, 40, purpose='export')))
    one.start()
    try:
        assert fake.warming.wait(5)
        stop.set()
        one.join(2)
        assert not one.is_alive() and first == [pixels]
        assert picture.lane_state('export') == 'warming'
        two.start()
        two.join(0.4)
        assert two.is_alive() and second == [], 'the next export took the source picture at once'
    finally:
        fake.ready.set()
    two.join(5)
    assert not two.is_alive()
    assert np.array_equal(second[0], pixels[:, ::-1])
    assert picture.lane_state('export') == 'ready'


class EarlyWake:
    """A lane's queue whose first timed ``get`` gives up at once: ``SimpleQueue.get(timeout=...)`` can return
    a few ms before the rest is over by ``time.monotonic`` (coarse on Windows; the review measured 8 of 200)."""

    def __init__(self, inner):
        self.inner, self.woke = inner, threading.Event()

    def put(self, item):
        self.inner.put(item)

    def get(self, block=True, timeout=None):
        if timeout is not None and not self.woke.is_set():
            self.woke.set()
            raise queue.Empty
        return self.inner.get(block, timeout)


def test_a_rest_timer_that_wakes_early_still_brings_the_notice(picture, monkeypatch, recovered):
    """Review r1 finding 2: the timed wait at the end of a rest comes back while the lane is still cooling
    down; the lane waits out the rest of the rest and then says it is ready, as without the early wake."""
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)
    fake = Flaky(Mirror(), raises=True)
    picture.set_renderer_factory(lambda purpose: fake)
    lane = picture._lane('preview')
    early = lane._jobs = EarlyWake(lane._jobs)          # the lane thread waits on the same queue inside
    pixels = _pixels()
    assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels             # raises: the lane rests
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels            # refused: wanted after the rest
    assert early.woke.wait(5), 'the lane did not wait for the end of the rest'
    fake.broken = False
    assert event.wait(5), 'the early wake lost the notice'
    assert seen == [('preview', 'puppet-preview')] and picture.lane_state('preview') == 'ready'


class Rewarming:
    """A painter whose ``warm()`` can be held (``hold`` cleared) and raise (``warm_error``), and whose frames
    raise while ``broken``; it notes the thread of each ``warm()`` and counts ``close()``. Like an engine
    that died: the frame fails, and only a new warm-up brings it back."""

    def __init__(self):
        self.hold = threading.Event()
        self.hold.set()
        self.warms, self.broken, self.warm_error, self.closed = [], False, None, 0
        self.warming = threading.Event()

    def warm(self):
        self.warms.append(threading.current_thread().name)
        self.warming.set()
        self.hold.wait(30)
        if self.warm_error is not None:
            raise self.warm_error

    def render(self, request):
        if self.broken:
            raise RuntimeError('the engine went away')
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def close(self):
        self.closed += 1
        self.hold.set()


def _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls, painters=None):
    """Make ``fake`` the painter (then each of ``painters`` in turn), draw one preview frame, then let a
    frame fail: the lane rests."""
    event, _seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)
    made = iter([fake, *(painters or [])])

    def factory(purpose):
        factory_calls.append(purpose)
        return next(made)
    picture.set_renderer_factory(factory)
    pixels = _pixels()
    fake.hold.clear()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels         # warming up: the source
    finally:
        fake.hold.set()
    assert event.wait(5)
    event.clear()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0), pixels[:, ::-1])
    fake.broken = True
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels            # the frame fails: the lane rests
    assert picture.lane_state('preview') == 'resting'
    return pixels


def test_a_painter_whose_frame_failed_is_warmed_again_before_it_draws(picture, monkeypatch, recovered, caplog):
    """M1.2 task 5: a frame that raised means the engine may be gone. After the rest the lane warms the same
    painter again, on its thread, before it draws; a preview gets the source meanwhile without a new failure,
    and the notice comes once the warm-up is done, so the start-up is never charged to a frame."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    event, seen = recovered
    fake, factory_calls = Rewarming(), []
    pixels = _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls)
    assert picture.puppet_picture(pixels, EFFECTS, 80) is pixels            # refused during the rest: wanted
    fake.broken = False
    fake.hold.clear()
    fake.warming.clear()
    try:
        assert fake.warming.wait(5), 'the painter was not warmed up again after the rest'
        assert picture.lane_state('preview') == 'warming' and not event.is_set()
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 120) is pixels
        assert time.perf_counter() - began < 0.05
    finally:
        fake.hold.set()
    assert event.wait(5), 'no notice after the warm-up'
    assert picture.lane_state('preview') == 'ready'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 160), pixels[:, ::-1])
    assert fake.warms == ['puppet-preview', 'puppet-preview'] and factory_calls == ['preview']
    assert fake.closed == 0
    assert _logged(caplog) == [(logging.WARNING, 'preview', 'error')]          # the failed frame, nothing more
    assert [purpose for purpose, _thread in seen] == ['preview', 'preview']


def test_a_call_after_the_rest_warms_a_failed_painter_again_first(picture, monkeypatch, recovered, caplog):
    """Nobody asked during the rest: the next call finds the painter not warmed again. A preview gets the
    source at once (no timeout, no new failure) while the lane warms it, then the notice, then the frame.
    (Since review r1 the failed caller itself wants the redraw; with ``AUTO_RECOVERIES`` used up, as here,
    it does not, which is the case this test covers.)"""
    caplog.set_level(logging.INFO, logger=LOGGER)
    monkeypatch.setattr(picture, 'AUTO_RECOVERIES', 0)
    event, _seen = recovered
    fake, factory_calls = Rewarming(), []
    pixels = _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls)
    fake.broken = False
    time.sleep(0.6)                                                         # the rest is over
    assert not event.is_set() and len(fake.warms) == 1
    fake.hold.clear()
    fake.warming.clear()
    try:
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 80) is pixels
        assert time.perf_counter() - began < picture.TIMEOUT_S['preview']
        assert fake.warming.wait(5)
        assert picture.lane_state('preview') == 'warming'
    finally:
        fake.hold.set()
    assert event.wait(5)
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 120), pixels[:, ::-1])
    assert len(fake.warms) == 2 and factory_calls == ['preview']
    assert _logged(caplog) == [(logging.WARNING, 'preview', 'error')]


def test_a_failed_painter_that_cannot_warm_up_again_is_closed_and_made_anew(picture, monkeypatch, recovered, caplog):
    """The second warm-up raises: that painter is closed and the lane rests; the next call after that rest
    asks the factory for a new painter."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    event, _seen = recovered
    fake, fresh, factory_calls = Rewarming(), Rewarming(), []
    pixels = _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls, [fresh])
    fake.warm_error = RuntimeError('no engine today')
    assert picture.puppet_picture(pixels, EFFECTS, 80) is pixels            # wanted: warmed again after the rest
    assert _soon(lambda: fake.closed == 1 and picture.lane_state('preview') == 'resting'), \
        'the painter that did not warm up again was not closed'
    assert not event.is_set() and len(fake.warms) == 2
    time.sleep(0.6)
    fresh.hold.clear()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 120) is pixels       # a new painter warms up
    finally:
        fresh.hold.set()
    assert event.wait(5)
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 160), pixels[:, ::-1])
    assert factory_calls == ['preview', 'preview'] and len(fresh.warms) == 1
    assert _logged(caplog) == [(logging.WARNING, 'preview', 'error'), (logging.WARNING, 'preview', 'start_failed')]


def test_an_export_after_a_failed_frame_waits_for_the_warm_up_again(picture, monkeypatch):
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    fake = Rewarming()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export'), pixels[:, ::-1])
    fake.broken = True
    assert picture.puppet_picture(pixels, EFFECTS, 40, purpose='export') is pixels
    fake.broken = False
    time.sleep(0.4)
    fake.hold.clear()
    fake.warming.clear()
    answers = []
    caller = threading.Thread(target=lambda: answers.append(picture.puppet_picture(pixels, EFFECTS, 80, purpose='export')))
    caller.start()
    try:
        assert fake.warming.wait(5)
        assert picture.lane_state('export') == 'warming'
        caller.join(0.3)
        assert caller.is_alive() and answers == [], 'the export did not wait for the warm-up'
    finally:
        fake.hold.set()
    caller.join(5)
    assert np.array_equal(answers[0], pixels[:, ::-1]) and len(fake.warms) == 2


class Gated(Rewarming):
    """``Rewarming`` whose frames wait for ``gate`` (at most 5 s) while one is set up: a frame that times out."""

    def __init__(self):
        super().__init__()
        self.gate, self.wait_s = None, 5.0

    def render(self, request):
        gate = self.gate
        if gate is not None:
            gate.wait(self.wait_s)
        return super().render(request)


@pytest.mark.parametrize('how', ['raises', 'times out'])
def test_a_paused_preview_whose_frame_failed_is_drawn_again_after_the_rest(picture, monkeypatch, recovered, how):
    """Review r1 finding 2 (task 5): the caller whose frame failed or timed out showed the source, so it
    counts as wanting the redraw. With no further call (a paused picture) the lane says once, after the
    rest, that it is ready (warming a painter whose frame raised up again first), and the redraw draws."""
    event, seen = recovered
    fake, factory_calls = Gated(), []
    if how == 'raises':
        pixels = _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls)
        fake.broken = False
    else:
        monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)
        picture.set_renderer_factory(lambda purpose: fake)
        pixels = _pixels()
        fake.hold.clear()
        try:
            assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels     # warming up: the source
        finally:
            fake.hold.set()
        assert event.wait(5)
        event.clear()
        assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0), pixels[:, ::-1])
        fake.gate = threading.Event()
        assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels        # times out: the source
        fake.gate.set()
        fake.gate = None
    assert event.wait(5), 'no notice after the rest, with nobody calling'
    time.sleep(0.8)                                                         # longer than another rest
    assert len(seen) == 2, seen                                             # the warm-up's, then this one
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 80), pixels[:, ::-1])
    assert len(fake.warms) == (2 if how == 'raises' else 1)


def test_a_painter_that_keeps_failing_is_announced_three_times_then_left_alone(picture, monkeypatch, recovered):
    """Review r1 finding 2: each notice brings a redraw that fails again. After ``AUTO_RECOVERIES`` such
    recoveries with nothing drawn the lane stops by itself: no more warm-ups, no more notices, until a
    later call; a frame drawn again starts the count afresh."""
    event, seen = recovered
    fake, factory_calls = Rewarming(), []
    pixels = _drawn_once_then_broken(picture, monkeypatch, recovered, fake, factory_calls)
    for round_ in range(3):                                                 # AUTO_RECOVERIES, checked below
        assert event.wait(5), f'no notice {round_ + 1}'
        event.clear()
        assert picture.puppet_picture(pixels, EFFECTS, 80) is pixels        # the redraw fails again
    assert not event.wait(1.6), 'a fourth notice'                           # three rests' worth of silence
    assert len(fake.warms) == 4 and len(seen) == 4                          # the first warm-up, then three
    fake.broken = False
    fake.hold.clear()
    fake.warming.clear()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 120) is pixels       # a later call warms it up again
        assert fake.warming.wait(5)
    finally:
        fake.hold.set()
    assert event.wait(5)
    event.clear()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 160), pixels[:, ::-1])
    fake.broken = True
    assert picture.puppet_picture(pixels, EFFECTS, 200) is pixels           # fails after a drawn frame
    fake.broken = False
    assert event.wait(5), 'the count did not start afresh after a drawn frame'
    assert len(fake.warms) == 6 and factory_calls == ['preview'] and picture.AUTO_RECOVERIES == 3


def test_a_painter_always_too_slow_is_announced_three_times_then_left_alone(picture, monkeypatch, recovered):
    """Review r1 finding 2: frames drawn only after their callers gave up (0.7 s against the preview's
    0.5 s) are no frames drawn for the count, so a paused preview over an engine that is always too slow
    is not asked for a frame every rest for ever."""
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.5)
    fake = Gated()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    fake.hold.clear()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
    finally:
        fake.hold.set()
    assert event.wait(5)
    event.clear()
    fake.gate, fake.wait_s = threading.Event(), 0.7                         # never set: each frame takes 0.7 s
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels            # times out
    for round_ in range(3):
        assert event.wait(5), f'no notice {round_ + 1}'
        event.clear()
        assert picture.puppet_picture(pixels, EFFECTS, 80) is pixels        # the redraw times out again
    assert not event.wait(2.5), 'a fourth notice'
    assert len(seen) == 4 and len(fake.warms) == 1                          # never failed: never warmed again


@pytest.mark.parametrize('how', ['raises', 'times out'])
def test_an_export_whose_frame_failed_is_not_announced_by_itself(picture, monkeypatch, recovered, how):
    """Review r1 finding 2: only preview callers want the redraw; an export lane after a failed frame
    stays quiet after its rest until the next export call."""
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 0.3)
    monkeypatch.setitem(picture.TIMEOUT_S, 'export', 0.3)
    fake = Gated()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export'), pixels[:, ::-1])
    assert event.wait(5)
    event.clear()
    if how == 'raises':
        fake.broken = True
    else:
        fake.gate = threading.Event()
    assert picture.puppet_picture(pixels, EFFECTS, 40, purpose='export') is pixels
    if fake.gate is not None:
        fake.gate.set()
        fake.gate = None
    fake.broken = False
    assert not event.wait(1.0) and seen == [('export', 'puppet-export')]
    assert len(fake.warms) == 1
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 80, purpose='export'), pixels[:, ::-1])


class Swapped(Rewarming):
    """``Rewarming`` whose next ``changes`` frames say what it drew with is gone (``Unavailable``), as the
    engine painter does once the core pack was updated or removed."""

    def __init__(self):
        super().__init__()
        self.changes = 0

    def render(self, request):
        if self.changes:
            from twobyteasr.puppet.picture import Unavailable
            self.changes -= 1
            raise Unavailable('core_pack_changed')
        return super().render(request)


def test_a_preview_painter_that_says_unavailable_is_warmed_again_at_once_without_a_rest(picture, monkeypatch,
                                                                                        recovered, caplog):
    """Review r1 finding 1: ``Unavailable`` from ``render`` is no failure. The lane warms the painter up
    again at once (a preview gets the source meanwhile), says so, and the next frame is drawn."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)                     # a rest would outlast the test
    fake = Swapped()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    fake.hold.clear()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
    finally:
        fake.hold.set()
    assert event.wait(5)
    event.clear()
    fake.changes = 1
    fake.hold.clear()
    fake.warming.clear()
    try:
        began = time.perf_counter()
        assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels        # warming up again: the source
        assert time.perf_counter() - began < picture.TIMEOUT_S['preview']
        assert fake.warming.wait(5), 'the painter was not warmed up again at once'
        assert picture.lane_state('preview') == 'warming'
    finally:
        fake.hold.set()
    assert event.wait(5), 'no notice after the warm-up'
    assert picture.lane_state('preview') == 'ready'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 80), pixels[:, ::-1])
    assert len(fake.warms) == 2 and fake.closed == 0 and len(seen) == 2
    assert _logged(caplog) == []


def test_an_export_painter_that_says_unavailable_draws_that_frame_after_warming_again(picture, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)
    fake = Swapped()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export'), pixels[:, ::-1])
    fake.changes = 1
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 40, purpose='export'), pixels[:, ::-1])
    assert len(fake.warms) == 2 and picture.lane_state('export') == 'ready' and _logged(caplog) == []
    fake.changes = 2                                                        # again right after its warm-up
    assert picture.puppet_picture(pixels, EFFECTS, 80, purpose='export') is pixels
    assert len(fake.warms) == 3 and picture.lane_state('export') == 'resting'
    assert _logged(caplog) == [(logging.WARNING, 'export', 'error')]


class LateFirst:
    """Mirrors; its first frame waits for ``release`` (set by the test or by ``close()``, at most 5 s), like an
    engine opening a large document, and then draws, or raises when ``raises``. ``answered`` is set once that
    first frame has come back or raised."""

    def __init__(self, raises=False):
        self.release, self.answered, self.raises, self.frames = threading.Event(), threading.Event(), raises, 0

    def render(self, request):
        self.frames += 1
        if self.frames == 1:
            self.release.wait(5)
            self.answered.set()
            if self.raises:
                raise RuntimeError('the engine went away while opening')
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def close(self):
        self.release.set()


def test_a_preview_frame_drawn_after_its_caller_gave_up_ends_the_rest_and_announces_it(picture, monkeypatch,
                                                                                       recovered, caplog):
    """Final review A2: a first frame slower than the preview's wait (an ``open`` of a large document) gives
    its caller the source; once it comes back drawn, the painter is fine: the lane does not rest
    ``RETRY_AFTER_S``, says once that it is ready, and the next call is drawn."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)                     # a rest would outlast the test
    fake = LateFirst()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels         # times out: the source
        assert picture.lane_state('preview') == 'resting' and not event.is_set()
    finally:
        fake.release.set()                                                  # the frame comes, late and drawn
    assert event.wait(5), 'no notice after the late frame'
    assert seen == [('preview', 'puppet-preview')]
    assert picture.lane_state('preview') == 'ready'
    assert np.array_equal(picture.puppet_picture(pixels, EFFECTS, 40), pixels[:, ::-1])
    assert fake.frames == 2 and seen == [('preview', 'puppet-preview')]
    assert _logged(caplog) == [(logging.WARNING, 'preview', 'timeout')]


def test_a_preview_frame_that_raises_after_its_caller_gave_up_rests_the_lane(picture, monkeypatch, recovered):
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)
    fake = LateFirst(raises=True)
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0) is pixels
    finally:
        fake.release.set()
    assert fake.answered.wait(5)
    assert not event.wait(0.5) and seen == []
    assert picture.lane_state('preview') == 'resting'
    began = time.perf_counter()
    assert picture.puppet_picture(pixels, EFFECTS, 40) is pixels            # refused at once: resting
    assert time.perf_counter() - began < 0.05 and fake.frames == 1


def test_an_export_frame_drawn_after_its_caller_gave_up_still_rests_the_export_lane(picture, monkeypatch, recovered):
    """Only the preview lane ends its rest on a late frame; the export lane behaves as before."""
    event, seen = recovered
    monkeypatch.setattr(picture, 'RETRY_AFTER_S', 60.0)
    monkeypatch.setitem(picture.TIMEOUT_S, 'export', 0.3)
    fake = LateFirst()
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    try:
        assert picture.puppet_picture(pixels, EFFECTS, 0, purpose='export') is pixels
    finally:
        fake.release.set()
    assert fake.answered.wait(5)
    assert not event.wait(0.5) and seen == []
    assert _soon(lambda: picture.lane_state('export') == 'resting' and not picture._lane('export')._late)
    began = time.perf_counter()
    assert picture.puppet_picture(pixels, EFFECTS, 40, purpose='export') is pixels
    assert time.perf_counter() - began < 0.05 and fake.frames == 1


class SlowFirst:
    """Mirrors; its first frame takes ``slow_s`` (an engine catching a simulation up), the others are quick.
    ``began`` is set once that first frame is being drawn, ``answered`` once it came back."""

    def __init__(self, slow_s):
        self.slow_s, self.frames, self.began, self.answered = slow_s, 0, threading.Event(), threading.Event()
        self.closed = threading.Event()

    def render(self, request):
        self.frames += 1
        if self.frames == 1:
            self.began.set()
            self.closed.wait(self.slow_s)
            self.answered.set()
        return np.ascontiguousarray(request.pixels[:, ::-1])

    def close(self):
        self.closed.set()


def test_an_export_after_a_cancelled_slow_frame_waits_behind_it_and_is_drawn(picture, caplog):
    """Final review Important 1: a painter takes 1.5 s on one export frame (a catch-up) and that export is
    cancelled 0.1 s in: the cancelled call returns within 0.5 s, and the next export's frames 0..4 are drawn,
    the first once the slow frame is done, none handed back undrawn at once (the source picture would be
    written). The lane is not failed, and while the slow frame is drawn the export lane says 'ready'."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    fake = SlowFirst(1.5)
    picture.set_renderer_factory(lambda purpose: fake)
    pixels = _pixels()
    stop, first = threading.Event(), []

    def call():
        first.append(picture.puppet_picture(pixels, EFFECTS, 0, purpose='export', cancelled=stop.is_set))
        first.append(time.perf_counter())
    caller = threading.Thread(target=call)
    caller.start()
    try:
        assert fake.began.wait(5)
        time.sleep(0.1)
        stopped = time.perf_counter()
        stop.set()
        caller.join(2)
        assert not caller.is_alive() and first[0] is pixels
        assert first[1] - stopped <= 0.5, first[1] - stopped
        assert not fake.answered.is_set(), 'the slow frame was over before the next export asked: a weak check'
        assert picture.lane_state('export') == 'ready' and picture.would_ask(EFFECTS, 'export')
        frames = []
        for n in range(5):
            out = picture.puppet_picture(pixels, EFFECTS, n * 40, purpose='export')
            frames.append((out is not pixels and np.array_equal(out, pixels[:, ::-1]), fake.answered.is_set()))
    finally:
        fake.closed.set()
    assert frames == [(True, True)] * 5, frames
    assert fake.frames == 6 and _logged(caplog) == []
