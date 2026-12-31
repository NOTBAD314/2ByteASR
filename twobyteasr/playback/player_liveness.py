"""Tell a player that is slow from one that is gone.

mpv serves every connection from a thread of its own. That thread answers
``get_time_us`` by itself; reading a property needs the player's core. While
the core waits for a full or overloaded card, the first connection is silent
and a second one still answers at once. A process that is gone, or stands
still as a whole, answers on neither.
"""
from __future__ import annotations

import json


class PlayerLiveness:
    """A second connection, opened only while the first one is silent. Never blocks."""

    ASK_EVERY_S = .25
    FRESH_S = 1.0
    PROMPT_S = .5                                 # an unhurried machine answers in a millisecond

    def __init__(self, connect):
        self._connect = connect
        self._pipe = None
        self._buffer = b''
        self._waiting = False
        self._next = float('-inf')
        self._sequence = 0
        self._asked_at = None
        self._took = 0.0
        self.answered_at = None

    def poll(self, now) -> bool:
        """Ask again when due; True while the process has answered lately."""
        try:
            if self._pipe is None:
                if now < self._next:
                    return self.fresh(now)
                self._next = now + self.ASK_EVERY_S
                self._pipe = self._connect()
                self._buffer, self._waiting = b'', False
                # Without this every event would pile up here, unread.
                self._ask(['disable_event', 'all'], now)
            chunk = self._pipe.read_ready(0)
            if chunk:
                self._buffer += chunk
                *lines, self._buffer = self._buffer.split(b'\n')
                if any(line and 'request_id' in json.loads(line) for line in lines):
                    self._waiting = False
                    self.answered_at = now
                    self._took = now - self._asked_at
            if not self._waiting and now >= self._next:
                self._ask(['get_time_us'], now)
                self._next = now + self.ASK_EVERY_S
        except (OSError, ValueError, AttributeError):
            self._drop()
        return self.fresh(now)

    def fresh(self, now) -> bool:
        return self.answered_at is not None and now - self.answered_at <= self.FRESH_S

    def slow(self, now) -> bool:
        """This connection needs no core. Late here as well: the whole process waits for its turn."""
        return (self._waiting and self._asked_at is not None and now - self._asked_at > self.PROMPT_S
                or self._took > self.PROMPT_S)

    def _ask(self, command, now):
        self._sequence += 1
        self._asked_at = now
        self._waiting = True                      # one question at a time: the pipe cannot fill
        self._pipe.write((json.dumps(dict(command=command, request_id=self._sequence)) + '\n').encode())

    def _drop(self):
        pipe, self._pipe = self._pipe, None
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass

    def close(self):
        self._drop()
        self.answered_at = None
        self._next = float('-inf')
