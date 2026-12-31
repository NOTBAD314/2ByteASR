"""Return canvas cache leases only after their own player has stopped reading."""
from __future__ import annotations

from dataclasses import dataclass, field
import logging
import threading
import time

_log = logging.getLogger(__name__)


@dataclass
class _Player:
    controller: object
    waiting: list[dict] = field(default_factory=list)
    closing: bool = False
    running: bool = False
    deadline: float = 0.


class MediaLeaseRetirement:
    """One short-lived waiter per controller, with no reference back to the canvas."""

    TIMEOUT = 5.

    def __init__(self):
        self._lock = threading.Lock()
        self._players = {}

    def submit(self, controller, leases, *, closing=False):
        with self._lock:
            key = id(controller)
            if not leases and key not in self._players:
                return
            player = self._players.setdefault(key, _Player(controller))
            if leases:
                player.waiting.append(leases)
            player.closing |= closing
            player.deadline = time.monotonic() + self.TIMEOUT
            if player.running:
                return
            player.running = True
        threading.Thread(target=self._drain, args=(player,), name="media-cache-lease-release",
                         daemon=True).start()

    @staticmethod
    def _confirmed(controller, closing):
        if controller is None or not controller.running:
            return True
        if closing:
            return False
        observe = getattr(controller, "observed_properties", None)
        state = observe() if callable(observe) else {}
        if state and "idle-active" in state:
            return state["idle-active"] is True
        # post_clear_media invalidates the previous binding. Once stopped,
        # its cached observation can stay empty until the next load. Only
        # this worker may ask for a fresh ACK on the existing actor.
        query = getattr(controller, "get_property", None)
        return callable(query) and query("idle-active") is True

    def _drain(self, player):
        while True:
            with self._lock:
                count = len(player.waiting)
                closing = player.closing
                if not count:
                    self._players.pop(id(player.controller))
                    return
                if time.monotonic() >= player.deadline:
                    # Keep unconfirmed batches for the next unload or final
                    # close. Never merge them back into the new live leases.
                    player.running = False
                    return
            try:
                confirmed = self._confirmed(player.controller, closing)
            except Exception:
                # An unavailable actor is not evidence that the file is free.
                confirmed = False
            if not confirmed:
                time.sleep(.05)
                continue
            with self._lock:
                # A reply covers only leases handed off before the query.
                # A final close supersedes an idle check already in flight.
                if player.closing != closing:
                    continue
                ready = player.waiting[:count]
                del player.waiting[:count]
            for batch in ready:
                for lease in batch.values():
                    try:
                        lease.__exit__(None, None, None)
                    except Exception as exc:
                        _log.warning("Media lease cleanup failed (%s)", type(exc).__name__)
