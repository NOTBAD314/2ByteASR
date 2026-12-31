"""Central foreground/background resource policy for Studio work."""

from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterator


class ResourceKind(str, Enum):
    PLAYBACK = "PLAYBACK"
    DRAGGING = "DRAGGING"
    ASR = "ASR"
    PROXY = "PROXY"
    WAVEFORM = "WAVEFORM"
    WAVEFORM_TILE = "WAVEFORM_TILE"
    THUMBNAIL_PREFETCH = "THUMBNAIL_PREFETCH"
    ADVANCED_PREVIEW = "ADVANCED_PREVIEW"
    EXPORT = "EXPORT"
    AI = "AI"


@dataclass(frozen=True)
class ResourceSnapshot:
    playback: bool
    dragging: bool
    active: dict[str, int]
    background_limit: int
    foreground_active: dict[str, int] = field(default_factory=dict)
    yield_counts: dict[str, int] = field(default_factory=dict)


class ResourceGovernor:
    """Bound background concurrency and expose cooperative yield decisions."""

    CARD_YIELD_S = 120.0
    CARD_NEWS_S = 5.0

    # Only the worker between waveform tiles and the filmstrip prefetch loop
    # use these limits. Foreground work never acquires or waits for a turn.
    EDIT_TAIL_S = .075
    TRIM_TAIL_S = .145
    MAX_YIELD_S = .080
    STEP_S = {ResourceKind.WAVEFORM_TILE: .020, ResourceKind.THUMBNAIL_PREFETCH: .040}

    def __init__(self, *, background_limit: int = 2, clock=None) -> None:
        self.background_limit = max(1, int(background_limit))
        self._condition = threading.Condition()
        self._active: dict[ResourceKind, int] = {kind: 0 for kind in ResourceKind}
        self._active_foreground: dict[ResourceKind, int] = {
            kind: 0 for kind in ResourceKind
        }
        self._yield_counts: dict[ResourceKind, int] = {
            kind: 0 for kind in ResourceKind
        }
        self._playback = False
        self._dragging = False
        self._card_short_since: float | None = None
        self._card_told_at = 0.0
        self._clock = clock or time.monotonic
        self._reviewing = False
        self._settle_until = self._trim_until = 0.
        self._trim_key = ""
        self._waiting = {}
        self._last_turn = {}
        self._last_yield = None
        self._clock_faults = 0

    def set_card_short(self, active: bool) -> None:
        """Work that draws or encodes on the card waits while the card is short.

        Whoever says so says it again while it lasts: a preview that was closed
        or hidden meanwhile has no news of the card, and stops nobody.
        """
        with self._condition:
            stale = time.monotonic() - self._card_told_at >= self.CARD_NEWS_S
            self._card_told_at = time.monotonic()
            if bool(active) == (self._card_short_since is not None) and not (active and stale):
                return
            self._card_short_since = time.monotonic() if active else None
            self._condition.notify_all()

    def _now(self):
        try:
            value = self._clock()
            if math.isfinite(value) and value >= 0:
                return value
        except (OSError, TypeError, ValueError, RuntimeError, OverflowError):
            pass
        self._clock_faults += 1
        return None

    def _activity(self, attr, active):
        with self._condition:
            if getattr(self, attr) and not active:
                now = self._now()
                if now is not None:
                    self._settle_until = now + self.EDIT_TAIL_S
            setattr(self, attr, bool(active))
            self._condition.notify_all()

    def set_playback(self, active: bool) -> None:
        self._activity("_playback", active)

    def set_dragging(self, active: bool) -> None:
        self._activity("_dragging", active)

    def set_review(self, active: bool) -> None:
        self._activity("_reviewing", active)

    def note_trim(self, edge: str) -> None:
        with self._condition:
            now = self._now()
            if now is not None:
                self._trim_key = "Q" if edge == "start" else "W"
                self._trim_until = now + self.TRIM_TAIL_S
                self._condition.notify_all()

    def _reason(self, now):
        if now is None:
            return ""
        if self._dragging:
            return "拖曳"
        if now < self._trim_until:
            return self._trim_key + " 剪辑"
        if self._reviewing:
            return "连播复查"
        if self._playback:
            return "播放"
        return "操作刚结束" if now < self._settle_until else ""

    def wait_for_refinement(self, kind, *, cancelled):
        """A bounded pause at an existing worker boundary. Never gate visible
        first tiles, a decoder in flight, or a transaction. False only if the
        owner's normal retirement predicate says this request is obsolete.
        """
        if kind not in self.STEP_S:
            return True
        with self._condition:
            if cancelled():
                return False
            started = self._now()
            reason = self._reason(started)
            if not reason:
                self._last_turn.pop(kind, None)
                return True
            last = self._last_turn.get(kind)
            if last is None or started - last > self.TRIM_TAIL_S or started < last:
                until = started + self.MAX_YIELD_S
            else:
                until = last + self.STEP_S[kind]
            if until <= started:
                self._last_turn[kind] = started
                return True
            # New keypresses can change the reason, never this deadline.
            hard_stop = time.monotonic() + self.MAX_YIELD_S
            self._yield_counts[kind] += 1
            self._waiting[kind] = self._waiting.get(kind, 0) + 1
            now = started
            granted = False
            try:
                while not cancelled():
                    remaining = min(until - now, hard_stop - time.monotonic())
                    if remaining <= 0 or not self._reason(now):
                        break
                    try:
                        self._condition.wait(min(.020, remaining))
                    except (RuntimeError, OSError):
                        # A faulty timer may cost a yield, never a work item.
                        self._clock_faults += 1
                        break
                    now = self._now()
                    if now is None or now < started:
                        now = started
                        break
                granted = not cancelled()
                if granted:
                    self._last_turn[kind] = now
                return granted
            finally:
                self._waiting[kind] -= 1
                self._last_yield = dict(kind=kind.value, reason=reason, resumed=granted,
                                        ms=round(1000 * (now - started), 1))

    def editing_snapshot(self):
        with self._condition:
            return dict(reason=self._reason(self._now()),
                        waiting={k.value: n for k, n in self._waiting.items() if n},
                        yields={k.value: self._yield_counts[k] for k in self.STEP_S},
                        last=dict(self._last_yield) if self._last_yield else None,
                        clock_faults=self._clock_faults)

    def should_yield(self, kind: ResourceKind, *, foreground: bool = False) -> bool:
        with self._condition:
            return self._should_yield_locked(kind, foreground=foreground)

    def _should_yield_locked(self, kind: ResourceKind, *, foreground: bool = False) -> bool:
        if foreground:
            return False
        if (self._card_short_since is not None
                and time.monotonic() - self._card_told_at < self.CARD_NEWS_S
                and kind in {ResourceKind.PROXY, ResourceKind.ADVANCED_PREVIEW}
                # A card another program keeps full all day delays this work; it does not cancel it.
                and time.monotonic() - self._card_short_since < self.CARD_YIELD_S):
            return True
        if not (self._playback or self._dragging):
            return False
        if kind == ResourceKind.AI:
            active_ai_background = (
                self._active[kind] - self._active_foreground[kind]
            )
            return active_ai_background >= 1
        return kind in {
            ResourceKind.PROXY,
            ResourceKind.WAVEFORM,
            ResourceKind.ADVANCED_PREVIEW,
        }

    def wait_until_allowed(
        self,
        kind: ResourceKind,
        *,
        foreground: bool = False,
        cancelled=None,
        timeout: float | None = None,
    ) -> bool:
        deadline = None if timeout is None else time.monotonic() + max(0.0, float(timeout))
        with self._condition:
            yielded = False
            while self._should_yield_locked(kind, foreground=foreground):
                if not yielded:
                    self._yield_counts[kind] += 1
                    yielded = True
                if cancelled and cancelled():
                    return False
                if deadline is not None and time.monotonic() >= deadline:
                    return False
                self._condition.wait(0.05)
            return True

    @contextmanager
    def lease(
        self,
        kind: ResourceKind,
        *,
        foreground: bool = False,
        cancelled=None,
    ) -> Iterator[bool]:
        allowed = self.wait_until_allowed(
            kind, foreground=foreground, cancelled=cancelled,
        )
        if not allowed:
            yield False
            return
        acquired = False
        with self._condition:
            while True:
                if cancelled and cancelled():
                    break
                if self._should_yield_locked(kind, foreground=foreground):
                    self._condition.wait(0.05)
                    continue
                active_background = sum(
                    self._active[item] - self._active_foreground[item]
                    for item in ResourceKind
                    if item not in {ResourceKind.PLAYBACK, ResourceKind.DRAGGING, ResourceKind.AI}
                )
                # Network AI slots are bounded by ProviderService, independently
                # of CPU-heavy proxy/waveform work. Interactive AI remains one
                # through _should_yield_locked above.
                if foreground or kind == ResourceKind.AI or active_background < self.background_limit:
                    self._active[kind] += 1
                    if foreground:
                        self._active_foreground[kind] += 1
                    acquired = True
                    break
                self._condition.wait(0.05)
        if not acquired:
            yield False
            return
        try:
            yield True
        finally:
            with self._condition:
                self._active[kind] = max(0, self._active[kind] - 1)
                if foreground:
                    self._active_foreground[kind] = max(
                        0, self._active_foreground[kind] - 1,
                    )
                self._condition.notify_all()

    def snapshot(self) -> ResourceSnapshot:
        with self._condition:
            return ResourceSnapshot(
                playback=self._playback,
                dragging=self._dragging,
                active={kind.value: count for kind, count in self._active.items() if count},
                background_limit=self.background_limit,
                foreground_active={
                    kind.value: count
                    for kind, count in self._active_foreground.items()
                    if count
                },
                yield_counts={
                    kind.value: count
                    for kind, count in self._yield_counts.items()
                    if count
                },
            )


GLOBAL_RESOURCE_GOVERNOR = ResourceGovernor()


__all__ = [
    "ResourceKind", "ResourceSnapshot", "ResourceGovernor", "GLOBAL_RESOURCE_GOVERNOR",
]
