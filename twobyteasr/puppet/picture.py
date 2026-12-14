"""What a clip bound to a puppet shows instead of its source picture (no Qt).

``puppet_picture(pixels, effects, source_ms)`` asks a painter for the puppet's frame nearest that
source time and returns the painter's picture, or ``pixels`` itself whenever nothing was drawn: no
valid binding, no painter, a painter that is still starting, failed or is too slow, a caller that
cancelled, or a painter that answered "use the source". Getting ``pixels`` back is how a caller knows
(``playback/puppet_layer.drawn``), and such a picture is never kept in a cache. The four picture
outputs (pause preview, playback, colour snapshots, export) reach it through
``playback/puppet_layer.py``; ``would_ask`` tells them, without waiting, whether it would ask now.

Each purpose has its own lane: one daemon thread and one queue. The factory and its painter's
``warm``, ``render`` and ``close`` are called only on their lane's thread, so none has to be
thread-safe, and export has its own painter. ``lane_state`` says where a lane is:

- 'idle': no painter yet; the next call makes one.
- 'warming': the lane is starting its painter: the factory, then the painter's ``warm()``, which may
  take up to ``START_TIMEOUT_S`` (a painter without ``warm`` is ready as soon as it is made). While
  ``warm()`` runs a preview call gets the source picture at once and nothing counts as a failure; an
  export call waits for the warm-up, then for its frame. (During the factory call a preview caller
  waits up to ``TIMEOUT_S['preview']``, then takes the source quietly.) A painter with ``warm`` one of
  whose frames failed (raised or answered a wrong shape: its engine may be gone) is warmed up again
  this way, after the rest and before its next frame, so restarting an engine is never charged to a
  frame's wait; if that warm-up fails the painter is closed and the next call makes a new one. A
  ``render`` that raises ``Unavailable`` (what it drew with is gone: its core pack was updated or
  removed) is not a failure: the painter is warmed up again this way at once, with no rest, and asked
  for that frame again (a preview caller has the source by then, and the notice follows); a second
  ``Unavailable`` right after is a failure.
- 'ready': a caller waits at most ``TIMEOUT_S[purpose]`` for its frame.
- 'resting': for ``RETRY_AFTER_S`` after a failure (the painter timed out, raised or answered a wrong
  shape; the factory had no painter; ``warm()`` raised or overran its bound), and, for the preview, while a
  frame its caller gave up on (timed out or cancelled) is still being drawn. Calls get the source picture
  at once. A preview frame that timed out and is then drawn after all (the painter answered with a picture:
  it was slow, an engine opening a large document, not broken) ends the rest at once, and a caller that went
  without a picture is told as after a rest (``on_recovered``, counted towards ``AUTO_RECOVERIES``); one
  that fails or answers "use the source" changes nothing. The export lane rests as before. An export call
  made while an export frame its caller cancelled is still being drawn (a catch-up can take seconds) is not
  refused: it queues behind that frame and waits its own ``TIMEOUT_S['export']`` from the call; one that
  times out behind it rests the lane like any timeout.

A waiting caller looks at its ``cancelled`` check at least every 50 ms and, once it is true, gets the
source picture; the lane is not failed for that. ``on_recovered`` callbacks run on the lane's thread
when a lane becomes ready after warming up or resting. A lane that still has its painter and turned
callers away during a rest says so by itself once the rest is over, so a paused picture that showed the
source can be drawn again without anyone polling. A preview caller whose frame failed or timed out
counts as turned away. So that a painter that keeps failing is not warmed up again every rest with
nobody watching, after ``AUTO_RECOVERIES`` such recoveries in a row with no frame drawn for its caller
in between (one drawn after its caller gave up does not count), a failed frame no longer counts until
a frame is drawn again (a call refused during a rest still does,
and a call after the rest warms the painter up as usual). Export callers never count: an export always
asks again. (A lane whose painter could not be made or started makes a new one at the next call, as
before.)

``simulate(effects, last_frame)`` works a clip's sway out on the preview lane, for a worker thread that
waits for it: the painter's ``simulation`` one piece at a time, and before every piece all that waits in the
queue, so the preview goes on being drawn. It starts the painter as a frame would and is bound by the same
rest: during one, a painter that would have to be started (again) is refused, one that is only resting (a
slow frame) is used. A frame whose caller gave up on it because of a piece (one was running, or ended while
it waited) fails nothing: the caller has the source, and ``on_recovered`` is called once the piece is over
(once that frame is, when it is being drawn by then); the next piece waits ``_TURN_S`` for the frame asked
for on that notice. A piece that raises fails the simulation only. The lane rests after it as after a failed
frame when the painter says it has no engine any more (``running``), and warms the painter up again, without
a rest, after ``Unavailable``. Closing the lane ends every simulation; the piece being worked out is the
last thing the painter is asked.

``renderer_identity()`` names what draws, for cache keys, from the core pack's install record alone.
No ThreadPoolExecutor: it joins its threads at exit, and a painter that hangs would hold the app. The
default factory's painter is ``engine_renderer.EngineRenderer``, the engine of the installed core pack
(M1.2); while the pack is not installed the factory answers ``Unavailable('not_installed')`` from the
same install-record answer, starting nothing. An engine works in the pack's folder, so the first engine
painter of a run registers ``_release_core_pack`` with ``optional_components.on_release``: before the
pack's files are replaced or deleted, both lanes are closed and waited for as ``close_all`` does, which
ends their engines, and the next call makes a new lane. Until that install or removal is over the factory
answers ``Unavailable('core_pack_busy')``, so a lane made by a frame asked meanwhile rests instead of
starting an engine in the folder. ``reset()`` takes the registration back and clears that; a test factory
(``set_renderer_factory``) registers nothing.
"""
from __future__ import annotations

import atexit
import json
import logging
import math
import os
import queue
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Protocol

import numpy as np

from . import clip_binding

DEFAULT_FPS = clip_binding.DEFAULT_FPS
PURPOSES = ('preview', 'export')
TIMEOUT_S = {'preview': 0.5, 'export': 10.0}
START_TIMEOUT_S = {'preview': 15.0, 'export': 30.0}
RETRY_AFTER_S = 20.0
AUTO_RECOVERIES = 3        # a preview lane whose frames keep failing announces itself at most this often in a row
CORE_PACK = 'puppet-core-pack'
IDENTITY_FRESH_S = 0.5     # renderer_identity() looks at the install record again at most this often
_IDENTITY_FULL_S = 10.0    # and reads it in full at least this often, changed or not
_POLL_S = 0.05             # a waiting caller looks at its ``cancelled`` check at least this often
_CLOSE_WAIT_S = 1.0        # closing waits this long in all for the lanes to close their painters
_TURN_S = 0.25             # after a notice a simulation leaves the lane free this long for the frame it brings

_log = logging.getLogger('twobyteasr.puppet.picture')


@dataclass(frozen=True)
class PuppetFrame:
    """One request to a painter. ``pixels``: the source picture, (H, W, 4) uint8 BGRA, straight alpha, read-only;
    while ``reads_pixels()`` is False a caller may hand zeros of that shape instead (``size_only``)."""
    binding: Mapping
    frame: int
    fps: float
    time_ms: float
    pixels: np.ndarray
    purpose: str


class Renderer(Protocol):
    """A painter: ``render`` and ``close``, ``warm`` if it has an engine to start, and ``simulation`` if
    ``simulate`` is to work. A ``running`` that is false after a piece failed says its engine is gone. Any other
    attribute (an ``identity``, say) is its own."""

    def warm(self) -> None:
        """Optional: the lane looks it up with ``getattr`` and a painter without it is ready at once. Start
        the engine, on the lane's thread right after the factory made the painter, within
        ``START_TIMEOUT_S``; raise ``Unavailable`` or any error if it cannot. It is called again before the
        next frame after a frame failed, so it starts the engine only when the painter has none that still
        answers."""

    def render(self, request: PuppetFrame) -> np.ndarray | None:
        """None: show the source picture; otherwise an array of the same shape and dtype, which the caller may
        keep: the painter does not write into it afterwards. ``Unavailable``: warm me up again and ask again
        (see the module's text); any other error is a failure."""

    def simulation(self, binding: Mapping, last_frame: int) -> Iterator[None]:
        """Optional: a generator that works out one piece at each ``next`` and returns what ``simulate`` gives.
        ``render`` and ``warm`` are called between two pieces. ValueError: no such document, or none it can use."""

    def close(self) -> None: ...


class Unavailable(Exception):
    """No painter. ``reason``: 'not_installed', 'protocol_mismatch' or another short word."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class SimulationFailed(Exception):
    """``simulate`` gives no positions; the error it comes from, if any, is the ``__cause__``. ``code``:

        cancelled       the caller's ``cancelled`` said so
        closed          the lane was closed meanwhile (the page, the app, or the core pack's files are to change)
        document        no puppet on the clip, or its document is missing, damaged or not one to simulate
        resting         the engine failed a moment ago and is not started again yet
        start_timeout   the engine did not start in time
        error           a defect
        anything else   ``Unavailable.reason`` ('not_installed', 'outdated', 'core_pack_changed', ...), or the code
                        of an ``engine_process.EngineUnavailable``: the engine's own ('bad_texture', ...) when it
                        refused the request, else 'crashed', 'timeout', 'protocol_mismatch', ...
    """

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _failure(exc: Exception) -> SimulationFailed:
    """What ``simulate`` raises for an error of the painter."""
    if isinstance(exc, Unavailable):
        code = exc.reason
    elif isinstance(exc, ValueError):
        code = 'document'
    else:
        code = getattr(exc, 'remote_code', '') or getattr(exc, 'code', '') or 'error'
    failed = SimulationFailed(str(code))
    failed.__cause__ = exc
    return failed


def frame_index(source_ms, fps: float) -> int:
    """The puppet frame nearest a source time in ms (int, float or Fraction)."""
    return math.floor(max(0, source_ms) * fps / 1000 + 0.5)


_WAKE = object()           # in a lane's queue: work out how long to rest again
_PIECE = object()          # what a lane does with nothing in its queue: the next piece of a simulation
_STARTING = ('making', 'warming')


class _Job:
    __slots__ = ('request', 'done', 'answer', 'abandoned', 'late')

    def __init__(self, request: PuppetFrame):
        self.request = request
        self.done = False                # these four under the lane's lock
        self.answer = None
        self.abandoned = False           # its caller stopped waiting: the lane does not draw it
        self.late = False                # counted in the lane's ``_late`` until the lane is done with it


class _Simulation:
    __slots__ = ('binding', 'last_frame', 'pieces', 'done', 'positions', 'error', 'abandoned')

    def __init__(self, binding: Mapping, last_frame: int):
        self.binding, self.last_frame = binding, last_frame
        self.pieces = None               # lane thread only: the painter's generator, once begun
        self.done = False                # these four under the lane's lock
        self.positions = self.error = None
        self.abandoned = False           # its caller stopped waiting: no other piece of it is begun


class _Lane:
    def __init__(self, purpose: str, factory: Callable[[str], Renderer]):
        self.purpose = purpose
        self._factory = factory
        self._jobs = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)    # a job was answered, or starting up moved on
        self._renderer = None            # touched on the lane thread only
        self._stale = False              # lane thread only: a frame of this painter failed; warm() it again first
        self._phase = 'idle'             # 'idle' | 'making' (the factory) | 'warming' (warm()) | 'ready'
        self._since = 0.0                # time.monotonic() when the current 'making' or 'warming' began
        self._ready_at = 0.0             # time.monotonic() when the painter became ready
        self._overran = False            # this start-up overran START_TIMEOUT_S (noted as a failure)
        self._failed_at = None           # time.monotonic() of the last failure not yet followed by a proper answer
        self._late = 0                   # calls given up on that the lane is not done with yet
        self._wanted = False             # a caller went without a picture while the lane rested or started up
        self._auto = 0                   # recoveries _retry made in a row with no frame drawn for its caller since
        self._no_painter = ''            # lane thread only: why the last start-up left no painter; '' after a good one
        self._simulations = deque()      # lane thread only: asked for and not over; the first is being worked out
        self._hold = 0.0                 # lane thread only: no piece before this time.monotonic()
        self._simulating = False         # a piece is being worked out
        self._free_at = 0.0              # time.monotonic() when the last piece was over
        self._passed = False             # a preview caller took the source because a piece held its frame up
        self._closed = False
        self.thread = threading.Thread(target=self._run, name=f'puppet-{purpose}', daemon=True)
        self.thread.start()

    # ---- with the lock held

    def _cooling(self, now: float) -> bool:
        return self._failed_at is not None and now - self._failed_at < RETRY_AFTER_S

    def _check_start(self, now: float) -> str | None:
        """Note a start-up that overran its bound as a failure; returns what to log, or None."""
        if self._phase in _STARTING and not self._overran and now - self._since > START_TIMEOUT_S[self.purpose]:
            self._overran, self._failed_at = True, now
            self._changed.notify_all()
            return f'画图者 {START_TIMEOUT_S[self.purpose]} 秒没有准备好'
        return None

    def _refuses(self, now: float) -> bool:
        """Asking now would give the source picture at once. A frame given up on refuses only preview calls:
        an export call queues behind it and waits its own ``TIMEOUT_S['export']``."""
        return (self._closed or self._cooling(now)
                or self.purpose == 'preview' and bool(self._late)
                or self._phase in _STARTING and self._overran
                or self.purpose == 'preview' and self._phase == 'warming')

    def _want(self) -> None:
        """A caller went without a picture: tell ``on_recovered`` when the lane is ready again."""
        if not self._wanted and not self._closed:
            self._wanted = True
            self._jobs.put(_WAKE)

    def _want_redraw(self) -> None:
        """A preview caller's frame failed or timed out: it showed the source, so it wants the redraw too,
        unless ``AUTO_RECOVERIES`` recoveries in a row have drawn nothing (a painter that keeps failing)."""
        if self.purpose == 'preview' and self._auto < AUTO_RECOVERIES:
            self._want()

    def _give_up(self, job: _Job, *, late: bool) -> None:
        job.abandoned = True
        if late and not job.late:
            job.late = True
            self._late += 1

    # ---- callers

    def _log_start(self, note: str | None) -> None:
        if note:
            _log_once(self.purpose, 'start_timeout', logging.WARNING, note)

    def state(self) -> str:
        now = time.monotonic()
        with self._lock:
            note = self._check_start(now)
            if self._closed:
                state = 'idle'
            elif self._cooling(now) or self._phase in _STARTING and self._overran:
                state = 'resting'
            elif self._phase in _STARTING:
                state = 'warming'
            elif self._late and self.purpose == 'preview':
                state = 'resting'
            else:
                state = 'ready' if self._phase == 'ready' else 'idle'
        self._log_start(note)
        return state

    def would_ask(self) -> bool:
        now = time.monotonic()
        with self._lock:
            note = self._check_start(now)
            refused = self._refuses(now)
            if refused:
                self._want()
        self._log_start(note)
        return not refused

    def ask(self, request: PuppetFrame, cancelled=None):
        """The painter's picture, or None for the source picture."""
        job = _Job(request)
        began = time.monotonic()
        with self._lock:
            note = self._check_start(began)
            refused = self._refuses(began)
            if refused:
                self._want()
            else:
                self._jobs.put(job)
        self._log_start(note)
        return None if refused else self._wait(job, began, cancelled)

    def _wait(self, job: _Job, began: float, cancelled):
        """Wait for ``job``, looking at ``cancelled`` every ``_POLL_S`` (see the module's text for how long)."""
        while True:
            if cancelled is not None and cancelled():
                with self._lock:
                    if job.done:
                        return job.answer
                    # Late (the lane rests until it is done with the job) only if the painter may be drawing
                    # it; before the painter is ready, and while it works out a piece of a simulation, the job
                    # is merely dropped, so it holds up no next call.
                    self._give_up(job, late=self._phase == 'ready' and not self._simulating)
                return None
            outcome, late = None, False
            with self._lock:
                if job.done:
                    return job.answer
                now = time.monotonic()
                note = self._check_start(now)
                starting = self._phase in _STARTING
                if starting and self._overran:
                    outcome = 'quiet'                     # the failure is noted already
                elif starting and self.purpose == 'export':
                    self._changed.wait(max(0.001, min(_POLL_S, self._since + START_TIMEOUT_S['export'] - now)))
                else:
                    limit = began + TIMEOUT_S[self.purpose]
                    if self.purpose == 'export':
                        limit = max(began, self._ready_at) + TIMEOUT_S['export']
                    if self.purpose == 'preview' and (self._phase == 'warming' or starting and now >= limit):
                        outcome = 'quiet'
                        self._want()
                    elif now >= limit and (self._simulating or self._free_at > began):
                        # A piece of a simulation took its time. The lane says when it is free again; late
                        # if the painter may have begun the frame since.
                        outcome, late, self._passed = 'quiet', not self._simulating, True
                    elif now >= limit:
                        # Failed, wanting the redraw and given up on in one go: the lane thread, which may
                        # be finishing this very frame, sees all of it or none of it.
                        outcome, late = 'timeout', True
                        self._want_redraw()
                        self._failed_at = now
                        self._changed.notify_all()
                    else:
                        self._changed.wait(min(_POLL_S, limit - now))
                if outcome is not None:
                    self._give_up(job, late=late)
            self._log_start(note)
            if outcome == 'timeout':
                _log_once(self.purpose, 'timeout', logging.WARNING, f'画图者 {TIMEOUT_S[self.purpose]} 秒没有交回')
            if outcome is not None:
                return None

    def simulate(self, binding: Mapping, last_frame: int, cancelled=None) -> dict[str, list[float]]:
        """The positions, or SimulationFailed; looks at ``cancelled`` and at the lane every ``_POLL_S``."""
        job = _Simulation(binding, last_frame)
        self._jobs.put(job)              # a closed lane does not read it, and is seen to be closed below
        try:
            while True:
                if cancelled is not None and cancelled():
                    raise SimulationFailed('cancelled')
                with self._lock:
                    if job.done:
                        break
                    note = self._check_start(time.monotonic())
                    closed, overran = self._closed, self._phase in _STARTING and self._overran
                    if not closed and not overran:
                        self._changed.wait(_POLL_S)
                self._log_start(note)
                if closed or overran:
                    raise SimulationFailed('closed' if closed else 'start_timeout')
        finally:
            with self._lock:
                job.abandoned = True
        if job.error is not None:
            raise job.error
        return job.positions

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._jobs.put(None)
                self._changed.notify_all()

    def _fail(self, reason: str, level: int, detail: str) -> None:
        with self._lock:
            self._failed_at = time.monotonic()
            self._changed.notify_all()
        _log_once(self.purpose, reason, level, detail)

    # ---- the lane thread

    def _run(self) -> None:
        while (job := self._next()) is not None:
            if job is _PIECE:
                self._work()
            elif isinstance(job, _Simulation):
                self._simulations.append(job)
            elif job is not _WAKE:
                self._frame(job)
        if self._renderer is not None:
            self._close_painter(self._renderer)

    def _next(self):
        """The next thing in the queue, in the order it came; ``_PIECE`` when there is nothing in it and a
        simulation is to go on; None when the lane was closed."""
        with self._lock:
            now = time.monotonic()
            # The same sum as _cooling, so a rest left > 0 and _cooling agree for the same clock reading.
            rest = (RETRY_AFTER_S - (now - self._failed_at)
                    if self._wanted and self._failed_at is not None else None)
        hold = max(0.0, self._hold - now) if self._simulations else None
        waits = [wait for wait in (rest, hold) if wait is not None]
        try:
            return self._jobs.get(timeout=max(0.0, min(waits))) if waits else self._jobs.get()
        except queue.Empty:
            if rest is None or hold is not None and hold < rest:
                return _PIECE
            self._retry()
            return _WAKE

    def _frame(self, job: _Job) -> None:
        answer, healthy = self._serve(job)
        with self._lock:
            if job.late:
                self._late -= 1
            recovered = healthy and not job.abandoned and not self._closed and self._failed_at is not None
            if recovered:
                self._failed_at, self._wanted = None, False
            elif (healthy and answer is not None and job.abandoned and self.purpose == 'preview'
                  and not self._closed and self._failed_at is not None):
                # A preview frame drawn after its caller gave up: the painter is fine after all. The rest
                # ends now, and a caller that went without a picture is told, as _retry would after it.
                recovered = self._wanted
                self._failed_at, self._wanted = None, False
                self._auto += recovered
                self._changed.notify_all()
            if answer is not None and not job.abandoned:
                self._auto = 0
            elif not healthy and not job.abandoned:
                self._want_redraw()
            job.answer, job.done = answer, True
            recovered = self._free_again() or recovered
            self._changed.notify_all()
        if recovered:
            self._announce()

    def _free_again(self) -> bool:
        """With the lock held, after a frame or a piece: whether to tell a preview caller whose frame a piece
        held up that the lane is free (not while a frame given up on is still to be drawn or dropped)."""
        free = self._passed and not self._late and not self._closed
        if free:
            self._passed = False
        return free

    def _announce(self) -> None:
        self._hold = time.monotonic() + _TURN_S
        _recovered(self.purpose)

    def _work(self) -> None:
        """One step of the first simulation: give it up, start the painter for it, or work out a piece."""
        job, stopped = self._simulations[0], self._renderer is None or self._stale
        with self._lock:
            dropped = job.abandoned or self._closed
            refused = stopped and self._cooling(time.monotonic())
            self._simulating = not dropped and not stopped
        if dropped:
            self._simulations.popleft()
            return
        if stopped:
            if refused or not self._start():
                self._end(job, error=SimulationFailed(self._no_painter or 'resting'))
            else:
                self._hold = time.monotonic() + _TURN_S      # ready: a paused picture asks for its frame now
            return
        over, positions, error = True, None, None
        try:
            if job.pieces is None:
                job.pieces = self._renderer.simulation(job.binding, job.last_frame)
            next(job.pieces)
            over = False
        except StopIteration as done:
            positions = done.value
        except Exception as exc:
            error = _failure(exc)
            gone = not getattr(self._renderer, 'running', True)
            if gone or isinstance(exc, Unavailable):
                self._stale = callable(getattr(self._renderer, 'warm', None))
            if gone and not isinstance(exc, Unavailable):
                self._fail('simulation', logging.WARNING, f'模拟摆动时引擎停了：{exc!r}')
        with self._lock:
            self._simulating, self._free_at = False, time.monotonic()
            free = self._free_again()
        if over:
            self._end(job, positions, error)
        if free:
            self._announce()

    def _end(self, job: _Simulation, positions=None, error: SimulationFailed | None = None) -> None:
        self._simulations.remove(job)
        with self._lock:
            job.positions, job.error, job.done = positions, error, True
            self._changed.notify_all()

    def _retry(self) -> None:
        """The rest is over and a caller went without a picture during it: a lane that has its painter is
        ready again and says so without waiting for a call, after warming the painter up again when one of
        its frames failed. One without stays idle until the next call."""
        with self._lock:
            if self._wanted and self._cooling(time.monotonic()):
                return          # the timed wait came back early (a coarse clock): _run waits out the rest
            wanted, self._wanted = self._wanted, False
            ready = wanted and not self._closed and self._renderer is not None and self._failed_at is not None
            self._auto += ready
            if ready and not self._stale:
                self._failed_at = None
                self._changed.notify_all()
        if ready and self._stale:
            self._start()       # says the lane is ready once the painter has warmed up again
        elif ready:
            _recovered(self.purpose)

    def _serve(self, job: _Job):
        """(picture or None, whether factory and painter answered properly). A painter whose ``render``
        raised ``Unavailable`` is warmed up again at once and asked for the frame again, once."""
        for last in (False, True):
            with self._lock:
                if job.abandoned or self._cooling(time.monotonic()):
                    return None, False
            if (self._renderer is None or self._stale) and not self._start():
                return None, False
            with self._lock:
                if job.abandoned or self._cooling(time.monotonic()):
                    return None, False
            try:
                return self._draw(job.request, last)
            except Unavailable:
                self._stale = True

    def _start(self) -> bool:
        """Make the painter if there is none and warm it up; a painter one of whose frames failed
        (``_stale``) is warmed up again the same way. False when there is none; the failure is noted."""
        renderer = self._renderer
        with self._lock:
            self._phase = 'making' if renderer is None else 'warming'
            self._since, self._overran, self._wanted = time.monotonic(), False, False
        if renderer is None:
            try:
                renderer = self._factory(self.purpose)
            except Unavailable as exc:
                return self._not_started(None, str(exc.reason), logging.INFO, '没有画图者')
            except Exception as exc:
                return self._not_started(None, 'error', logging.WARNING, f'没能建立画图者：{exc!r}')
        warm = getattr(renderer, 'warm', None)
        if callable(warm):
            with self._lock:
                self._phase, self._since = 'warming', time.monotonic()
                self._changed.notify_all()               # a waiting preview caller takes the source now
            try:
                warm()
            except Unavailable as exc:
                return self._not_started(renderer, str(exc.reason), logging.INFO, '画图者没能启动')
            except Exception as exc:
                return self._not_started(renderer, 'start_failed', logging.WARNING, f'画图者没能启动：{exc!r}')
        now = time.monotonic()
        with self._lock:
            note = self._check_start(now)                 # it overran while nobody was waiting to notice
            recovered = (not self._closed and not self._overran
                         and (callable(warm) or self._wanted or self._failed_at is not None))
            if recovered:
                self._failed_at, self._wanted = None, False
            self._renderer, self._phase, self._ready_at = renderer, 'ready', now
            self._changed.notify_all()
        self._stale, self._no_painter = False, ''
        self._log_start(note)
        if recovered:
            _recovered(self.purpose)
        return True

    def _not_started(self, renderer, reason: str, level: int, detail: str) -> bool:
        if renderer is not None:
            self._close_painter(renderer)
        self._renderer, self._stale, self._no_painter = None, False, reason     # the next call makes a new painter
        with self._lock:
            self._phase = 'idle'
        self._fail(reason, level, detail)
        return False

    def _close_painter(self, renderer) -> None:
        try:
            renderer.close()
        except Exception as exc:
            _log.warning('木偶画图者（%s）没能关闭：%r', self.purpose, exc)

    def _draw(self, request: PuppetFrame, last: bool = True):
        try:
            out = self._renderer.render(request)
        except Exception as exc:
            if isinstance(exc, Unavailable) and not last:
                raise                                     # _serve warms the painter up again first
            self._stale = callable(getattr(self._renderer, 'warm', None))
            self._fail('error', logging.WARNING, f'画图者出错：{exc!r}')
            return None, False
        if out is None or out is request.pixels:
            return None, True
        want = request.pixels
        if not isinstance(out, np.ndarray) or out.shape != want.shape or out.dtype != want.dtype:
            got = f'{out.shape} {out.dtype}' if isinstance(out, np.ndarray) else type(out).__name__
            self._stale = callable(getattr(self._renderer, 'warm', None))
            self._fail('error', logging.WARNING, f'画图者交回 {got}，要的是 {want.shape} {want.dtype}')
            return None, False
        return out, True


_lock = threading.Lock()
_lanes: dict[str, _Lane] = {}
_factory: Callable[[str], Renderer] | None = None
_logged: set[tuple[str, str]] = set()
_recovery: dict[object, Callable[[str], object]] = {}     # on_recovered callbacks, by a token of their own
_unhold: Callable[[], None] | None = None                 # takes back the core pack's holder (_hold_core_pack)
_core_pack_busy = False                                   # the core pack is being installed or removed (_release_core_pack)


def _log_once(purpose: str, reason: str, level: int, detail: str) -> None:
    with _lock:
        if (purpose, reason) in _logged:
            return
        _logged.add((purpose, reason))
    _log.log(level, '木偶画面（%s）用原图：%s（%s）', purpose, reason, detail)


def _recovered(purpose: str) -> None:
    """Call the ``on_recovered`` callbacks (on the lane thread); one that raises is logged and dropped."""
    with _lock:
        callbacks = list(_recovery.items())
    for token, callback in callbacks:
        try:
            callback(purpose)
        except Exception as exc:
            with _lock:
                _recovery.pop(token, None)
            _log.warning('木偶画图线（%s）准备好的通知出错，去掉这个回调：%r', purpose, exc, exc_info=exc)


def on_recovered(callback: Callable[[str], object]) -> Callable[[], None]:
    """Call ``callback(purpose)`` on a lane's thread whenever that lane becomes ready after warming up or
    resting. Returns the function that takes it off again. A callback that raises is logged and dropped.
    Callbacks stay through ``reset`` and ``set_renderer_factory``."""
    token = object()
    with _lock:
        _recovery[token] = callback

    def unsubscribe() -> None:
        with _lock:
            _recovery.pop(token, None)
    return unsubscribe


def _default_factory(purpose: str) -> Renderer:
    """The installed core pack's engine draws: ``engine_renderer.EngineRenderer`` (imported here only), made
    without starting anything; ``warm()`` starts the engine. While ``renderer_identity()`` says 'none' (the
    pack is not ready) ``Unavailable('not_installed')``, and while the pack is being installed or removed
    (``_release_core_pack``) ``Unavailable('core_pack_busy')`` before anything else is looked at, imported or
    started: either way the lane rests and calls this again at its next call after the rest. The first
    painter made registers the core pack's holder (``_hold_core_pack``) before it is made."""
    with _lock:
        busy = _core_pack_busy
    if busy:
        raise Unavailable('core_pack_busy')
    if renderer_identity() == 'none':
        raise Unavailable('not_installed')
    _hold_core_pack()
    from .engine_renderer import EngineRenderer
    return EngineRenderer(purpose)


def _release_core_pack() -> Callable[[], None]:
    """Called by ``optional_components`` on the thread installing or removing the core pack, before its files
    are replaced or deleted. From now until the function returned is called (once that install or removal is
    over, whatever happened) the default factory makes no painter, so a frame asked meanwhile, which makes a
    new lane, starts no engine in the folder. Then close both lanes, each ending its painter's engine on its
    own thread, and wait for them at most ``_CLOSE_WAIT_S`` in all (``close_all``). A lane in the middle of a
    frame or a start-up finishes that first and is not waited for beyond the bound; on Windows its engine
    then still holds the folder and a removal is refused, changing nothing."""
    global _core_pack_busy
    with _lock:
        _core_pack_busy = True
    try:
        close_all()
    except BaseException:
        _core_pack_free()
        raise
    return _core_pack_free


def _core_pack_free() -> None:
    """The install or removal of the core pack is over. In one step: ``renderer_identity()`` reads the install
    record again at its next call, the default factory makes painters again, and the lanes made meanwhile
    (resting after ``core_pack_busy``, which would keep their frames on the source for ``RETRY_AFTER_S``) are
    closed and forgotten, so the next frame makes a new lane at once."""
    global _core_pack_busy, _identity
    with _identity_lock:
        _identity = (None, 'none')
    with _lock:
        _core_pack_busy = False
        lanes = list(_lanes.values())         # every lane now was made after _release_core_pack closed the others
        _lanes.clear()
    for lane in lanes:
        lane.close()                          # no painter to end: not waited for


def core_pack_busy() -> bool:
    """The core pack is being installed or removed (``_release_core_pack``): no engine may start in its folder."""
    with _lock:
        return _core_pack_busy


def _hold_core_pack() -> None:
    """Register ``_release_core_pack`` for the core pack, once until ``reset``."""
    global _unhold
    from ..local_models import optional_components
    with _lock:
        if _unhold is None:
            _unhold = optional_components.on_release(CORE_PACK, _release_core_pack)


def _checked(purpose: str) -> str:
    if purpose not in PURPOSES:
        raise ValueError(f'木偶画面的用途只能是 {PURPOSES}（现在是 {purpose!r}）')
    return purpose


def _lane(purpose: str) -> _Lane:
    _checked(purpose)
    with _lock:
        lane = _lanes.get(purpose)
        if lane is None:
            lane = _lanes[purpose] = _Lane(purpose, _factory or _default_factory)
        return lane


def _close(lanes: list[_Lane]) -> None:
    for lane in lanes:
        lane.close()
    deadline = time.monotonic() + _CLOSE_WAIT_S
    for lane in lanes:
        if lane.thread is not threading.current_thread():
            lane.thread.join(max(0.0, deadline - time.monotonic()))


def set_renderer_factory(factory: Callable[[str], Renderer] | None) -> None:
    """Paint with ``factory(purpose)`` from now on (None: the default); the current lanes close first."""
    global _factory
    with _lock:
        _factory = factory
        lanes = list(_lanes.values())
        _lanes.clear()
    _close(lanes)


def close_all() -> None:
    with _lock:
        lanes = list(_lanes.values())
        _lanes.clear()
    _close(lanes)


_identity: tuple[float | None, str] = (None, 'none')     # (time.monotonic() when read, what renderer_identity said)
_identity_lock = threading.Lock()
# Under _identity_lock: (_identity_basis before the last full read, the pack files its record listed,
# time.monotonic() of that read); None: read in full next time.
_identity_seen: tuple[tuple, tuple[str, ...], float] | None = None
_LOCK_FILE = 'dependencies.lock.json'   # optional_components' registry, in the install root
_RECORD = 'installed.json'              # optional_components' install record, in <components root>/<id>


def reset() -> None:
    """Close the lanes, forget which failures were logged, read the install record again next time and take
    back the core pack's holder (the next engine painter registers it again) and its busy mark.
    ``on_recovered`` callbacks stay."""
    global _identity, _unhold, _core_pack_busy
    close_all()
    with _lock:
        _logged.clear()
        unhold, _unhold = _unhold, None
        _core_pack_busy = False
    if unhold is not None:
        unhold()
    with _identity_lock:
        _identity = (None, 'none')


def _read_identity() -> str:
    try:
        from ..local_models import optional_components
        item = optional_components.component(CORE_PACK)
        if item.archive is None or optional_components.status(CORE_PACK) != 'ready':
            return 'none'
        # 'ready': the install record names exactly this version and archive.
        return f'{item.version}:{item.archive.sha256[:16]}'
    except Exception:            # an unreadable lock or record: nothing draws
        return 'none'


def _stat(path: str) -> tuple[int, int, int] | None:
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return (info.st_size, info.st_mtime_ns, info.st_ino)


def _listed_files() -> tuple[str, ...]:
    """The core pack's files as its install record lists them, by path; none when it cannot be read."""
    from ..local_models import optional_components
    home = optional_components.components_root() / CORE_PACK
    try:
        record = json.loads((home / _RECORD).read_text(encoding='utf-8'))
        return tuple(str(home / record['version'] / row['path']) for row in record['files'])
    except Exception:
        return ()


def _identity_basis(files: tuple[str, ...]) -> tuple:
    """Size, modification time and file id (None: absent), by path, of what ``_read_identity`` reads: the
    dependency lock, the override file ``LOCK_OVERRIDE_ENV`` names, the core pack's install record, and
    ``files``, the pack's files that record listed. Short of a rewrite that keeps a file's size and time,
    the same basis gives the same answer."""
    from ..local_models import optional_components
    from ..runtime_paths import get_runtime_paths
    override = os.environ.get(optional_components.LOCK_OVERRIDE_ENV, '').strip()
    record = optional_components.components_root() / CORE_PACK / _RECORD
    paths = (str(get_runtime_paths().install_root / _LOCK_FILE), override, str(record), *files)
    return tuple((path, _stat(path) if path else None) for path in paths)


def _look_again(read_at: float | None, identity: str) -> str:
    """``renderer_identity``'s answer now, with _identity_lock held: the last one while its basis is unchanged
    and the last full read is younger than ``_IDENTITY_FULL_S``, else ``_read_identity()``. The basis is taken
    before that read, so a change during it shows as a changed basis next time."""
    global _identity_seen
    seen = _identity_seen
    try:
        if (read_at is not None and seen is not None and time.monotonic() - seen[2] < _IDENTITY_FULL_S
                and _identity_basis(seen[1]) == seen[0]):
            return identity
        files = _listed_files()
        basis = _identity_basis(files)
    except Exception:            # no basis: read in full every time
        basis = None
    identity = _read_identity()
    _identity_seen = None if basis is None else (basis, files, time.monotonic())
    return identity


def renderer_identity() -> str:
    """What draws the puppets, for cache keys: '<core pack version>:<first 16 hex digits of its archive's
    SHA-256>', or 'none' while the core pack is not ready. From the install record alone, looked at again at
    most every ``IDENTITY_FRESH_S`` (so an install, update or removal in this process shows within that):
    a look stats the files ``_identity_basis`` names, and only when one of them changed (or the last full
    read is ``_IDENTITY_FULL_S`` old) are the lock and the record read and parsed again. It never makes a
    lane or waits for one. While another thread looks, the last answer stands."""
    global _identity
    read_at, identity = _identity
    if read_at is not None and time.monotonic() - read_at < IDENTITY_FRESH_S:
        return identity
    if not _identity_lock.acquire(blocking=read_at is None):
        return identity
    try:
        read_at, identity = _identity
        if read_at is None or time.monotonic() - read_at >= IDENTITY_FRESH_S:
            identity = _look_again(read_at, identity)
            _identity = (time.monotonic(), identity)
        return identity
    finally:
        _identity_lock.release()


def can_draw() -> bool:
    """Whether a painter can be had at all: the core pack is ready (``renderer_identity``), or a factory was given
    (``set_renderer_factory``). Without one a puppet shows its plain picture everywhere, and asking again changes
    nothing; with one a plain picture was a moment's trouble (warming, resting, too slow). Waits for nothing."""
    with _lock:
        factory = _factory
    return factory is not None or renderer_identity() != 'none'


def lane_state(purpose: str) -> str:
    """'idle' | 'warming' | 'ready' | 'resting' (see the module's text). Makes no lane, waits for nothing."""
    _checked(purpose)
    with _lock:
        lane = _lanes.get(purpose)
    return 'idle' if lane is None else lane.state()


def reads_pixels() -> bool:
    """Whether the painters read the values of ``puppet_picture``'s ``pixels`` or only their shape. The default
    factory's painter (the engine) draws at the picture's size and reads nothing else of it, so a caller need
    not copy its picture for it (``size_only``); the painters of a factory given to ``set_renderer_factory``
    are taken to read them unless the factory has ``reads_pixels = False``."""
    with _lock:
        factory = _factory
    return factory is not None and getattr(factory, 'reads_pixels', True) is not False


def size_only(height: int, width: int) -> np.ndarray:
    """A read-only (height, width, 4) uint8 array of zeros that holds no pixels of its own: what a caller may
    hand ``puppet_picture`` in place of its picture while ``reads_pixels()`` is False."""
    return np.broadcast_to(np.zeros(4, np.uint8), (height, width, 4))


def would_ask(effects, purpose: str = 'preview') -> bool:
    """Whether ``puppet_picture`` would ask the painter now instead of handing ``pixels`` straight back:
    a valid binding, and a lane neither resting nor, for the preview, warming up (a lane not made yet
    would ask). Makes no lane, starts nothing, waits for nothing."""
    if clip_binding.binding(effects) is None:
        return False
    with _lock:
        lane = _lanes.get(purpose)
    return lane is None or lane.would_ask()


def puppet_picture(pixels: np.ndarray, effects, source_ms, *, purpose: str = 'preview',
                   cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """The puppet's frame at ``source_ms`` in place of ``pixels`` ((H, W, 4) uint8 BGRA); ``pixels`` itself
    when none was drawn. ``cancelled``: looked at while waiting; once it is true, ``pixels`` comes back."""
    found = clip_binding.binding(effects)
    if found is None or cancelled is not None and cancelled():
        return pixels
    fps = clip_binding.frame_rate(found)
    frame = frame_index(source_ms, fps)
    view = pixels.view()
    view.flags.writeable = False
    out = _lane(purpose).ask(PuppetFrame(found, frame, fps, frame * 1000 / fps, view, purpose), cancelled)
    return pixels if out is None else out


def simulate(effects, last_frame: int, *, cancelled: Callable[[], bool] | None = None) -> dict[str, list[float]]:
    """``{pin id: [x0, y0, x1, y1, ...]}``: where every pin the clip's active sway chains move is drawn in frames
    0..``last_frame``, as ``EngineRenderer.simulate`` gives it; ``{}`` when no chain sways. Worked out on the
    preview lane (see the module's text) while the calling thread waits, however long it takes: call it on a
    worker thread, never on the GUI's. ``cancelled``: looked at every 50 ms. SimulationFailed when there are none."""
    thread = threading.current_thread()
    if thread is threading.main_thread():
        raise AssertionError('模拟摆动要等好几秒，不能在界面线程上调用')
    found = clip_binding.binding(effects)
    if found is None:
        raise SimulationFailed('document')
    lane = _lane('preview')
    if thread is lane.thread:
        raise AssertionError('模拟摆动由预览画图线自己算，不能在那条线程上等它')
    return lane.simulate(found, last_frame, cancelled)


atexit.register(close_all)
