"""Transport time-domain contract shared by the Studio page and its canvas.

2026-12-06 (cut / undo infinite loop): the page kept ``_playback_mode`` and
the canvas kept ``_project_time_mapping_enabled`` as two independent facts.
After a razor cut or undo, ``_refresh_edit_playback_state`` rewrote the mode
to ``"mapped"`` while the canvas still published PROJECT time for a
multitrack clip. The next frame compared that project time with a SOURCE
in-point, sought to the in-point, the clock clamped the source value into the
project range and the transport looped on the same frame (user diagnostics:
128 seeks in 10 s, 160 programmatic seeks in 295 s).

This module is the single place that answers two questions:

* which clock domain the canvas publishes (``clock_domain_of``), derived only
  from the canvas' own mapping state so it can never disagree with it;
* which page mode is allowed for that domain (``coherent_playback_mode``):
  ``"mapped"`` means "positions are SOURCE time of the primary sequence" and is
  therefore invalid while the canvas publishes project time.

``SeekLoopBreaker`` is the last line of defence: a corrective seek that keeps
returning to the same target within a short window is a loop, not playback.

2026-12-07: ``TransportCoordinator`` owns the page's whole transport state and
is the only place that changes it: the mode, the clip prepared behind a gap,
the cut that is about to be jumped and the loop breaker. ``SeekHold`` is the
canvas' internal pause around a seek. ``phase`` names what the transport is
doing from these facts. The old attribute names (``page._playback_mode``,
``canvas._seek_hold_active`` ...) read and write the same state
(``Forwarded``), so there is no second copy that could disagree.

    PAUSED <-> PLAYING -> CUT_PENDING -> (SEEK_HOLD) -> PLAYING
                       -> GAP ------------------------> PLAYING
Pure Python, no Qt, so it can be unit-tested and reused by any transport.
"""

from __future__ import annotations

import time
from collections import deque
from contextlib import contextmanager
from typing import Callable, Literal

ClockDomain = Literal["project", "source"]

#: Page modes whose positions are already timeline/project time.
PROJECT_TIME_MODES = frozenset({"multitrack", "cut_preview"})


def clock_domain_of(canvas) -> ClockDomain:
    """Return the time domain the canvas publishes through ``position_changed``.

    ``project``: a clip mapping is active (secondary/imported clip, audio-only
    source) or no source is attached (timeline gap, GIF frame) and the
    unattached project clock is the only position. ``source``: the primary
    route publishes decoder (source) time.
    """
    domain = getattr(canvas, "clock_domain", None)
    if domain in ("project", "source"):
        return domain  # type: ignore[return-value]
    if bool(getattr(canvas, "_project_time_mapping_enabled", False)) or bool(
        getattr(canvas, "_clock_only", False)
    ):
        return "project"
    return "source"


def coherent_playback_mode(desired: str, domain: ClockDomain) -> str:
    """Never allow the SOURCE-time ``mapped`` mode on a project-time canvas."""
    if desired == "mapped" and domain == "project":
        return "multitrack"
    return desired


class SeekLoopBreaker:
    """Stop a corrective seek that keeps landing on the same target.

    ``allow(target_ms)`` returns False once ``limit`` seeks to (nearly) the
    same target happened within ``window_s``. A user seek elsewhere, or time
    passing, re-arms it. ``tripped`` counts refusals for diagnostics.
    """

    def __init__(
        self,
        *,
        window_s: float = 0.5,
        limit: int = 3,
        tolerance_ms: int = 40,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.window_s = float(window_s)
        self.limit = max(1, int(limit))
        self.tolerance_ms = max(0, int(tolerance_ms))
        self._clock = clock
        self._recent: deque[tuple[float, int]] = deque()
        self.tripped = 0

    def allow(self, target_ms: int) -> bool:
        now = self._clock()
        target = int(target_ms)
        recent = self._recent
        while recent and now - recent[0][0] > self.window_s:
            recent.popleft()
        same = sum(1 for _stamp, value in recent if abs(value - target) <= self.tolerance_ms)
        if same + 1 >= self.limit:
            self.tripped += 1
            return False
        recent.append((now, target))
        return True

    def reset(self) -> None:
        self._recent.clear()


class SeekHold:
    """Internal pause of a playing canvas until the new position's audio is ready."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.active = False
        self.entering = False       # inside the hold's own set_paused(True)
        self.token = 0              # a later seek makes earlier resumes void
        self.started = 0.0

    def begin(self) -> int:
        self.token += 1
        self.active = True
        self.started = self._clock()
        return self.token

    @contextmanager
    def pausing(self):
        """The pause made inside belongs to the hold, not to the user."""
        self.entering = True
        try:
            yield
        finally:
            self.entering = False

    def current(self, token: int) -> bool:
        return self.active and token == self.token

    def end(self) -> float:
        """Finish the hold; returns how long it lasted in ms."""
        self.active = False
        return (self._clock() - self.started) * 1000 if self.started else 0.0


class TransportCoordinator:
    """The page's transport state; every change goes through a named step."""

    def __init__(self) -> None:
        self.mode = "source"
        self.breaker = SeekLoopBreaker()
        self.predicted_cut: tuple | None = None
        self.gap_exit: tuple | None = None

    # ---- mode
    def enter_project_time(self) -> None:
        """A multitrack clip, a still image or an audio-only clip drives the canvas."""
        self.mode = "multitrack"

    def enter_gap(self) -> None:
        self.mode = "multitrack"
        self.gap_exit = None        # entering asks again once the decoder is parked
        self.predicted_cut = None

    def enter_cut_preview(self) -> None:
        self.mode = "cut_preview"

    def enter_primary(self, *, linear: bool, switched: bool) -> None:
        """The primary clip: positions are source time again."""
        if switched or self.mode not in ("source", "mapped"):
            self.mode = "source" if linear else "mapped"

    def refresh_after_edit(self, *, linear: bool, domain: ClockDomain) -> str:
        self.mode = coherent_playback_mode("source" if linear else "mapped", domain)
        return self.mode

    def repair_domain(self, domain: ClockDomain) -> bool:
        """True if a stale source-time mode was found on a project-time canvas."""
        if self.mode != "mapped" or domain != "project":
            return False
        self.mode = "multitrack"
        return True

    # ---- cut prediction
    def arm_cut(self, token: tuple) -> bool:
        """Plan one jump for this cut; False when it is planned already."""
        if self.predicted_cut == token:
            return False
        self.predicted_cut = token
        return True

    def take_cut(self, token: tuple) -> bool:
        if self.predicted_cut != token:
            return False
        self.predicted_cut = None
        return True

    def cancel_cut(self) -> None:
        self.predicted_cut = None

    # ---- gap
    def want_gap_exit(self, key: tuple) -> bool:
        """Prepare the clip behind the gap once per (edit, clip)."""
        if self.gap_exit == key:
            return False
        self.gap_exit = key
        return True

    # ---- what the transport is doing now
    def phase(self, canvas) -> str:
        hold = getattr(canvas, "seek_hold", None)
        if hold is not None and hold.active:
            return "seek_hold"
        if bool(getattr(canvas, "_paused", True)):
            return "paused"
        if bool(getattr(canvas, "_clock_only", False)):
            return "gap"
        return "cut_pending" if self.predicted_cut is not None else "playing"


class Forwarded:
    """An attribute that lives in an owned state object (created on first use)."""

    def __init__(self, owner: str, field: str, factory: Callable[[], object]) -> None:
        self.owner, self.field, self.factory = owner, field, factory

    def state(self, instance):
        values = vars(instance)
        if self.owner not in values:
            values[self.owner] = self.factory()
        return values[self.owner]

    def __get__(self, instance, kind=None):
        return self if instance is None else getattr(self.state(instance), self.field)

    def __set__(self, instance, value) -> None:
        setattr(self.state(instance), self.field, value)


def transport_of(page) -> TransportCoordinator:
    """The page's coordinator (pages built without ``__init__`` get one here)."""
    values = vars(page)
    if not isinstance(values.get("transport"), TransportCoordinator):
        values["transport"] = TransportCoordinator()
    return values["transport"]


__all__ = [
    "ClockDomain",
    "Forwarded",
    "PROJECT_TIME_MODES",
    "SeekHold",
    "SeekLoopBreaker",
    "TransportCoordinator",
    "clock_domain_of",
    "coherent_playback_mode",
    "transport_of",
]
