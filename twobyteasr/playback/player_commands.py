"""Bounded mpv transport requests. A command ACK is not a decoded frame."""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from enum import Enum
from threading import RLock
from time import monotonic


class PlayerState(str, Enum):
    IDLE = "Idle"
    LOADING = "Loading"
    READY = "Ready"
    PLAYING = "Playing"
    PAUSED = "Paused"
    SEEKING = "Seeking"
    UPDATING = "UpdatingTimeline"
    RECOVERING = "Recovering"
    ERROR = "Error"
    CLOSING = "Closing"


@dataclass(eq=False)
class PlayerCommand:
    """Only PlayerCommands changes one, and only its times."""
    command_id: str
    kind: str
    revision: int
    media_epoch: int
    source_epoch: int
    submitted: float
    deadline: float
    target_seconds: float | None = None
    source_out_ms: int | None = None
    issued: float = 0.0                           # in player time, like the deadline


class PlayerTime:
    """Time as commands count it: it stands still while the player is proven busy.

    A command's two seconds say that a player able to answer did not. Time in
    which the player's core was waiting for the card says nothing about that.
    """

    def __init__(self):
        self._lock = RLock()
        self._held = 0.0
        self._since = None
        self._released = float('-inf')

    def now(self):
        with self._lock:
            return (monotonic() if self._since is None else self._since) - self._held

    def hold(self, silent_for=0.0):
        with self._lock:
            if self._since is None:
                # The part of this silence that was held before is not held twice.
                self._since = max(monotonic() - silent_for, self._released)

    def release(self):
        with self._lock:
            if self._since is not None:
                self._released = monotonic()
                self._held += max(0.0, self._released - self._since)
                self._since = None

    def wall(self, moment):
        """The monotonic() reading at which this moment was, or will be, reached."""
        with self._lock:
            return moment + self._held + (0.0 if self._since is None else max(0.0, monotonic() - self._since))


class PlayerCommands:
    """One owner per controller. Never hold this lock across IPC or GUI calls."""

    def __init__(self, instance_id):
        self.instance_id = instance_id
        self.clock = PlayerTime()
        self._lock = RLock()
        self._revision = 0
        self._media_epoch = 0
        self._sequence = 0
        self._pending = {}
        self._receipts = deque(maxlen=128)
        self._counts = Counter()
        self._state = PlayerState.IDLE
        self._transitions = deque(maxlen=32)
        self._expired: dict[str, PlayerCommand] = {}

    def _transition(self, state):
        if self._state not in (state, PlayerState.CLOSING):
            self._state = state
            self._transitions.append(state.value)

    def timeline(self, project):
        runtime = getattr(project, '_studio_state_runtime', None)
        revision = int(getattr(runtime, 'revision', 0) or 0)
        with self._lock:
            if self._revision != revision:
                previous = self._state
                self._transition(PlayerState.UPDATING)
                self._revision = revision
                # Text and gain edits may retain the decoded sample. A
                # changed decoder mapping issues its own load/seek epoch.
                self._transition(previous)

    def bind(self, epoch, loaded):
        with self._lock:
            for ticket in tuple(self._pending.values()):
                self.finish(ticket, 'cancelled')
            self._media_epoch = epoch
            self._expired.clear()
            self._transition(PlayerState.LOADING if loaded else PlayerState.IDLE)

    def issue(self, kind, source_epoch, *, target_seconds=None, source_out_ms=None):
        with self._lock:
            self._expired.pop(kind, None)
            old = self._pending.get(kind)
            if old is not None:
                self.finish(old, 'superseded')
            self._sequence += 1
            now = self.clock.now()
            ticket = PlayerCommand(f'{self.instance_id}/{self._sequence}', kind, self._revision,
                                   self._media_epoch, source_epoch, monotonic(), now + 2.0,
                                   target_seconds, source_out_ms, now)
            self._pending[kind] = ticket
            self._counts['submitted'] += 1
            if kind == 'seek':
                self._transition(PlayerState.SEEKING)
            elif kind == 'load':
                self._transition(PlayerState.LOADING)
            if self._state == PlayerState.CLOSING:
                self.finish(ticket, 'cancelled')
            return ticket

    def wait_for_file(self, ticket):
        """The player took this command and keeps it until its file is open: no answer is overdue."""
        with self._lock:
            if self._pending.get(ticket.kind) is ticket:
                ticket.deadline = float('inf')

    def waiting(self, kind=None):
        with self._lock:
            return bool(self._pending) if kind is None else kind in self._pending

    # Commands may stand in line behind each other this long while the player answers them one by one.
    IN_LINE_S = 15.0

    def progressed(self):
        """The player answered one of its commands: those behind it have not been waiting for an answer yet."""
        with self._lock:
            now = self.clock.now()
            for ticket in self._pending.values():
                ticket.deadline = max(ticket.deadline, min(now + 2.0, ticket.issued + self.IN_LINE_S))

    def file_open(self, ticket):
        with self._lock:
            if self._pending.get(ticket.kind) is ticket:
                ticket.issued = self.clock.now()
                ticket.deadline = ticket.issued + 2.0

    def answered_late(self, ticket):
        """The player did what was given up. True while that is still what is wanted."""
        with self._lock:
            if self._expired.get(ticket.kind) is not ticket or ticket.media_epoch != self._media_epoch:
                return False
            del self._expired[ticket.kind]
            self._counts['answered_late'] += 1
            if not self._expired and not self._pending and self._state == PlayerState.ERROR:
                self._transition(PlayerState.RECOVERING)
            return True

    def current(self, ticket):
        with self._lock:
            if self._pending.get(ticket.kind) is not ticket or ticket.media_epoch != self._media_epoch:
                return False
            if self.clock.now() >= ticket.deadline:
                self.finish(ticket, 'timeout')
                return False
            return True

    def check_deadlines(self):
        """Called by the GUI even when the actor is stuck in a backend operation."""
        with self._lock:
            now = self.clock.now()
            for ticket in tuple(self._pending.values()):
                if now >= ticket.deadline:
                    self.finish(ticket, 'timeout')
            # A matching pause observation does not settle a missing frame.
            # Loading rebinds the latest seek, then speed and playback intent.
            return next((self._expired[k] for k in ('load', 'seek', 'speed', 'pause')
                         if k in self._expired), None)

    def latest_seek(self, source_epoch):
        with self._lock:
            seek = self._pending.get('seek') or self._expired.get('seek')
            return seek if seek is not None and seek.source_epoch == source_epoch else None

    def claim_expiry(self, ticket):
        """Allow one reconciliation of an expired intent, never a polling loop."""
        with self._lock:
            if self._expired.get(ticket.kind) is not ticket:
                return False
            del self._expired[ticket.kind]
            self._transition(PlayerState.RECOVERING)
            return True

    def finish(self, ticket, outcome):
        with self._lock:
            if self._pending.get(ticket.kind) is not ticket:
                return
            if outcome == 'completed' and self.clock.now() >= ticket.deadline:
                outcome = 'timeout'
            if outcome == 'timeout' and ticket.kind in {'load', 'pause', 'seek', 'speed'}:
                self._expired[ticket.kind] = ticket
            del self._pending[ticket.kind]
            self._counts[outcome] += 1
            self._receipts.append(dict(vars(ticket), outcome=outcome,
                deadline=ticket.deadline if ticket.deadline < float('inf') else None,
                duration_ms=round((monotonic() - ticket.submitted) * 1000, 3)))
            if outcome in {'timeout', 'failed', 'rejected'}:
                self._transition(PlayerState.ERROR)
            elif outcome == 'completed' and ticket.kind == 'clear':
                self._transition(PlayerState.IDLE)

    def observed(self, paused, *, ready=False):
        with self._lock:
            if self._state == PlayerState.IDLE:
                return
            if (ready and self._state in (PlayerState.LOADING, PlayerState.SEEKING, PlayerState.RECOVERING)
                    and not self._pending.keys() & {'load', 'seek'}):
                self._transition(PlayerState.READY)
            if self._state in (PlayerState.READY, PlayerState.PLAYING, PlayerState.PAUSED):
                self._transition(PlayerState.PAUSED if paused else PlayerState.PLAYING)

    def fail(self):
        with self._lock:
            for ticket in tuple(self._pending.values()):
                self.finish(ticket, 'cancelled')
            self._expired.clear()
            self._transition(PlayerState.ERROR)

    def recovering(self):
        with self._lock:
            self._transition(PlayerState.RECOVERING)

    def close(self):
        with self._lock:
            self._transition(PlayerState.CLOSING)
            self._expired.clear()
            for ticket in tuple(self._pending.values()):
                self.finish(ticket, 'cancelled')

    def history(self):
        with self._lock:
            return [dict(row) for row in self._receipts]

    def status(self):
        with self._lock:
            return dict(state=self._state.value, revision=self._revision, media_epoch=self._media_epoch,
                        counts=dict(self._counts), pending=len(self._pending),
                        transitions=list(self._transitions),
                        last=dict(self._receipts[-1]) if self._receipts else None)
