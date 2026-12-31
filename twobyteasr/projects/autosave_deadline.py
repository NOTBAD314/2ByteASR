"""Autosave timing contract with idle debounce and a hard dirty-age bound."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class AutosaveDeadline:
    interval_seconds: float = 30.0
    idle_seconds: float = 3.0
    dirty_since: float | None = None
    last_edit_at: float | None = None
    saving: bool = False
    retry_at: float | None = None

    def configure(self, interval_seconds: float, idle_seconds: float | None = None) -> None:
        self.interval_seconds = max(5.0, float(interval_seconds))
        if idle_seconds is not None:
            self.idle_seconds = max(0.1, min(float(idle_seconds), self.interval_seconds))

    def mark_dirty(self, now: float) -> float:
        timestamp = float(now)
        if self.dirty_since is None:
            self.dirty_since = timestamp
        self.last_edit_at = timestamp
        return self.delay_seconds(timestamp)

    def delay_seconds(self, now: float) -> float:
        if self.dirty_since is None:
            return self.interval_seconds
        timestamp = float(now)
        idle_due = (self.last_edit_at if self.last_edit_at is not None else timestamp) + self.idle_seconds
        hard_due = self.dirty_since + self.interval_seconds
        due = min(idle_due, hard_due)
        # Queue.idle also schedules the next recovery. The expired dirty
        # interval must not override the retry chosen by a failed write.
        if self.retry_at is not None:
            due = max(due, self.retry_at)
        return max(0.0, due - timestamp)

    def due(self, now: float) -> bool:
        return self.dirty_since is not None and self.delay_seconds(now) <= 0.0

    def mark_started(self) -> None:
        self.saving = True
        self.retry_at = None

    def mark_older_checkpoint(self, captured_at: float) -> None:
        """An earlier snapshot reached disk while newer edits stayed dirty.

        Start the next hard interval at capture, never at completion. Even a
        slow write cannot extend the deadline of edits made during that write.
        """
        self.saving = False
        if self.dirty_since is None or self.dirty_since < captured_at:
            self.dirty_since = captured_at
        if self.last_edit_at is None or self.last_edit_at < self.dirty_since:
            self.last_edit_at = self.dirty_since

    def mark_succeeded(self) -> None:
        self.saving = False
        self.dirty_since = None
        self.retry_at = None
        self.last_edit_at = None

    def mark_failed(self, now: float) -> float:
        self.saving = False
        timestamp = float(now)
        if self.dirty_since is None:
            self.dirty_since = timestamp
        self.last_edit_at = timestamp
        retry = min(5.0, self.interval_seconds)
        self.retry_at = timestamp + retry
        return retry
