"""Results by content: the same input is never worked out, embedded or asked for twice.

A key is a hash of everything the result depends on, so nothing has to be invalidated: a changed caption
simply has another key. Times are not part of a key, which is why a ripple edit reuses everything.
Captions are cheap to read again and stay in memory; chapter wording, vectors and model replies are kept in
one SQLite file when a path is given. The file is a cache: deleting it only costs work.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sqlite3


class Cache:
    def __init__(self, path=None):
        self.memory: dict = {}
        self.made: Counter = Counter()
        self.reused: Counter = Counter()
        self.file = None
        if path is not None:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.file = sqlite3.connect(path)
            self.file.execute('CREATE TABLE IF NOT EXISTS results (kind TEXT, key TEXT, value TEXT, PRIMARY KEY (kind, key)) WITHOUT ROWID')

    def get(self, kind: str, key: str):
        """The stored result or None. Counts nothing."""
        found = self.memory.get((kind, key))
        if found is None and self.file is not None:
            row = self.file.execute('SELECT value FROM results WHERE kind = ? AND key = ?', (kind, key)).fetchone()
            if row:
                found = self.memory[kind, key] = json.loads(row[0])
        return found

    def put(self, kind: str, key: str, value, *, keep=True) -> None:
        self.memory[kind, key] = value
        if keep and self.file is not None:
            self.file.execute('INSERT OR REPLACE INTO results VALUES (?, ?, ?)', (kind, key, json.dumps(value, ensure_ascii=False)))

    def take(self, kind: str, key: str, make, *, keep=True):
        """The stored result, or ``make()`` stored under ``key``. ``keep=False`` leaves it out of the file."""
        found = self.get(kind, key) if keep else self.memory.get((kind, key))
        if found is not None:
            self.reused[kind] += 1
            return found
        found = make()
        self.made[kind] += 1
        self.put(kind, key, found, keep=keep)
        return found

    def counts(self) -> dict[str, dict[str, int]]:
        """How much was worked out and how much was reused since the last call, by kind."""
        kinds = sorted({*self.made, *self.reused})
        result = {kind: {'made': self.made[kind], 'reused': self.reused[kind]} for kind in kinds}
        self.made.clear()
        self.reused.clear()
        return result

    def save(self) -> None:
        if self.file is not None:
            self.file.commit()

    def close(self) -> None:
        if self.file is not None:
            self.file.commit()
            self.file.close()
            self.file = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
