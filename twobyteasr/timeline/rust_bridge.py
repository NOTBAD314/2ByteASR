"""Optional read-only Studio index backed by a resident Rust Timeline.

Python owns the project and history. After each committed change (including
undo/redo), publish either the affected rows via sync or a baseline via replace.
Only integer geometry and opaque IDs cross the ABI. No project or journal
references are retained. A None query result always means use Python, whereas
[] and snap's -1 are successful misses. Discard this index on project change.
"""
from __future__ import annotations

import ctypes as ct
import logging
import os
import threading
import weakref
from functools import lru_cache
from operator import index
from pathlib import Path

_LOG = logging.getLogger(__name__)
_I = ct.c_int64
_P = ct.POINTER(_I)
_MAX = (1 << 63) - 1


def _integer(value):
    # ctypes would silently truncate out-of-range Python ints.
    value = index(value)
    if not -_MAX - 1 <= value <= _MAX:
        raise OverflowError("timeline time exceeds signed 64 bits")
    return value


def _library(path, functions):
    if not Path(path).is_absolute():
        raise ValueError("TWOBYTE_TIMELINE_DLL must be an absolute path")
    dll = _load_library(str(path))
    dll.tl_version.argtypes = []
    dll.tl_version.restype = _I
    if dll.tl_version() != 1:
        raise ValueError("unsupported timeline ABI")
    for name, args in {
        "tl_new": [],
        "tl_free": [_I],
        "tl_sync": [_I, _P, _I, _P, _I],
        **functions,
    }.items():
        fn = getattr(dll, name)
        fn.argtypes = args
        fn.restype = _I
    return dll


@lru_cache(maxsize=4)
def _load_library(path):
    return ct.CDLL(path)


class _Session:
    """A private native handle. Optional features bind independently."""

    @classmethod
    def from_env(cls):
        path = os.environ.get("TWOBYTE_TIMELINE_DLL")
        if not path:
            return None
        try:
            return cls(path, shadow=os.environ.get("TWOBYTE_TIMELINE_SHADOW") == "1")
        except (AttributeError, OSError, ValueError, RuntimeError) as exc:
            _LOG.warning("Rust timeline unavailable, using Python: %s", exc)
            return None

    def __init__(self, path, *, shadow=False):
        self._dll = _library(path, self._functions)
        self._lock = threading.RLock()  # CDLL releases the GIL during each call.
        self._tracks = {}
        self.shadow = shadow
        self.error = None
        self.revision = 0
        self._handle = self._dll.tl_new()
        if self._handle <= 0:
            raise RuntimeError("tl_new failed")
        self._free = weakref.finalize(self, self._dll.tl_free, self._handle)

    def close(self):
        with self._lock:
            self._handle = 0
            self._free()
            self._tracks.clear()
            self._clear()

    def _disable(self, exc):
        self.error = str(exc)
        self.close()
        _LOG.warning("Rust timeline discarded, using Python: %s", self.error)

    def _transmit(self, fn, rows, removed):
        ids = (_I * len(removed))(*removed)
        packed = (_I * (5 * len(rows)))(*(v for row in rows for v in row))
        rev = fn(self._handle, packed, len(rows), ids, len(ids))
        if rev < 0:
            raise RuntimeError(f"{fn.__name__} failed ({rev})")
        self.revision = rev


class RustTimeline(_Session):
    """One disposable projection. Keys are stable, hashable IDs, never row numbers."""

    _functions = {
        "tl_query": [_I, _I, _I, _I, _P, _I],
        "tl_snap": [_I, _I, _I, _I, _I],
    }

    def __init__(self, path, *, shadow=False):
        super().__init__(path, shadow=shadow)
        self._out = (_I * 32)()
        self._rows = {}
        self._keys = {}
        self._next_id = 1

    def _clear(self):
        self._rows.clear()
        self._keys.clear()

    def replace(self, rows) -> bool:
        """Diff a full baseline, sending only changes to the native index."""
        return self._publish(rows, (), True)

    def sync(self, rows, removed=()) -> bool:
        """Publish (id, track_id, start_ms, end_ms, source_ms) rows and deleted IDs."""
        return self._publish(rows, removed, False)

    def _publish(self, rows, removed, replace):
        with self._lock:
            if not self._handle:
                return False
            try:
                seen = set()
                changed = {}
                for key, track, start, end, source in rows:
                    if key is None or track is None or key in seen:
                        raise ValueError("missing or duplicate timeline identity")
                    seen.add(key)
                    lane = self._tracks.setdefault(track, len(self._tracks) + 1)
                    old = self._rows.get(key)
                    uid = old[0] if old else self._next_id
                    if old is None:
                        self._next_id += 1
                    row = uid, lane, _integer(start), _integer(end), _integer(source)
                    if old != row:
                        changed[key] = row
                deleted = self._rows.keys() - seen if replace else set(removed)
                if seen & deleted:
                    raise ValueError("conflicting timeline delta")
                if not changed and not deleted:
                    return True
                self._transmit(self._dll.tl_sync, changed.values(), [self._rows[key][0] for key in deleted])
                for key in deleted:
                    del self._keys[self._rows.pop(key)[0]]
                for key, row in changed.items():
                    self._keys[row[0]] = key
                self._rows.update(changed)
                return True
            except Exception as exc:
                # Even if producing rows failed midway, never serve stale geometry.
                self._disable(exc)
                return False

    def _checked(self, result, reference):
        if self.shadow and reference is not None:
            expected = reference()
            if isinstance(result, list):
                expected = list(expected)
            if expected != result:
                raise RuntimeError(f"timeline shadow mismatch at revision {self.revision}")
        return result

    def point(self, ms, track_id=None, *, reference=None):
        try:
            value = _integer(ms)
        except (TypeError, OverflowError):
            return None
        return self.query(value, value + 1, track_id, reference=reference)

    def query(self, start_ms, end_ms, track_id=None, *, reference=None):
        """Return overlapping IDs in (start, first insertion) order for [start,end)."""
        with self._lock:
            if not self._handle:
                return None
            try:
                lane = 0 if track_id is None else self._tracks.get(track_id)
                start, end = _integer(start_ms), _integer(end_ms)
                if lane is None or end <= start:
                    return self._checked([], reference)
                count = self._dll.tl_query(self._handle, lane, start, end, self._out, len(self._out))
                if not 0 <= count <= len(self._rows):
                    raise RuntimeError(f"invalid tl_query count ({count})")
                if count > len(self._out):
                    self._out = (_I * count)()
                    if self._dll.tl_query(self._handle, lane, start, end, self._out, count) != count:
                        raise RuntimeError("unstable tl_query count")
                return self._checked([self._keys[i] for i in self._out[:count]], reference)
            except Exception as exc:
                self._disable(exc)
                return None

    def snap(self, ms, tolerance_ms, track_id=None, exclude_id=None, *, reference=None):
        """Nearest boundary (earlier on ties), -1 for a miss or None for fallback."""
        with self._lock:
            if not self._handle:
                return None
            try:
                lane = 0 if track_id is None else self._tracks.get(track_id)
                if lane is None:
                    return self._checked(-1, reference)
                excluded = self._rows.get(exclude_id)
                tick = self._dll.tl_snap(self._handle, lane, _integer(ms),
                                         _integer(tolerance_ms), excluded[0] if excluded else 0)
                if tick < -1:
                    raise RuntimeError(f"tl_snap failed ({tick})")
                return self._checked(tick, reference)
            except Exception as exc:
                self._disable(exc)
                return None


class RustHistory(_Session):
    """Independent geometry history for one Python command stream.

    Seed once, then mirror committed commands. Only call undo/redo for commands
    which advanced this revision. A new branch discards native redo. Object
    contents and non-geometric history stay exclusively in Studio. If history
    diverges or a command fails, discard the projection and keep Python's result.
    """

    _functions = {
        "tl_apply": [_I, _P, _I, _P, _I],
        "tl_get": [_I, _I, _P],
        "tl_undo": [_I],
        "tl_redo": [_I],
        "tl_split": [_I, _I, _I, _I],
        "tl_shift": [_I, _P, _I, _I],
        "tl_ripple": [_I, _I, _I, _P, _I, _P, _I],
        "tl_trim": [_I, _I, _I, _I, _P, _I, _P, _I],
        "tl_history": [_I, _P],
    }

    def __init__(self, path, *, shadow=False):
        super().__init__(path, shadow=shadow)
        self._seeded = False
        self._ids = {}
        self._lanes = {}

    def _clear(self):
        self._ids.clear()
        self._lanes.clear()

    def _intern(self, key):
        if key is None:
            raise ValueError("missing timeline identity")
        return self._ids.setdefault(key, len(self._ids) + 1)

    def seed(self, rows) -> bool:
        return self._write(rows, (), True)

    def apply(self, rows, removed=()) -> bool:
        return self._write(rows, removed, False)

    def _write(self, rows, removed, seed):
        with self._lock:
            if not self._handle or seed == self._seeded:
                return False
            try:
                delta = []
                for key, track, start, end, source in rows:
                    if track is None:
                        raise ValueError("missing timeline identity")
                    uid = self._intern(key)
                    lane = self._tracks.setdefault(track, len(self._tracks) + 1)
                    self._lanes[lane] = track
                    delta.append((uid, lane, _integer(start), _integer(end), _integer(source)))
                fn = self._dll.tl_sync if seed else self._dll.tl_apply
                self._transmit(fn, delta, [self._ids[key] for key in removed])
                self._seeded = True
                return True
            except Exception as exc:
                self._disable(exc)
                return False

    def undo(self) -> bool:
        return self._step(self._dll.tl_undo)

    def redo(self) -> bool:
        return self._step(self._dll.tl_redo)

    def split(self, clip_id, point, new_id) -> bool:
        """Split a unit-speed clip. The left piece keeps the existing ID."""
        return self._step(self._dll.tl_split,
                          lambda: (self._ids[clip_id], _integer(point), self._intern(new_id)))

    def shift(self, ids, by) -> bool:
        def args():
            keys = [self._ids[key] for key in ids]
            return (_I * len(keys))(*keys), len(keys), _integer(by)

        return self._step(self._dll.tl_shift, args)

    def _cut_args(self, tracks, right_pairs):
        lanes = [self._tracks[key] for key in tracks]
        pairs = []
        for old, new in right_pairs:
            pairs.extend((self._ids[old], self._intern(new)))
        return ((_I * len(lanes))(*lanes), len(lanes),
                (_I * len(pairs))(*pairs), len(pairs) // 2)

    def ripple(self, start, end, tracks, right_pairs=()) -> bool:
        """Unit-speed cut. Supply (old_id, new_right_id) for each straddling clip."""
        return self._step(self._dll.tl_ripple, lambda: (
            _integer(start), _integer(end), *self._cut_args(tracks, right_pairs)))

    def trim(self, clip_id, point, before, tracks, right_pairs=()) -> bool:
        """Q (before=True) or W on a resolved target and explicitly eligible lanes."""
        return self._step(self._dll.tl_trim, lambda: (
            self._ids[clip_id], _integer(point), _integer(before), *self._cut_args(tracks, right_pairs)))

    def _step(self, fn, arguments=tuple):
        with self._lock:
            if not self._handle or not self._seeded:
                return False
            try:
                rev = fn(self._handle, *arguments())
                if rev == -4:
                    return False
                if rev < 0:
                    raise RuntimeError(f"{fn.__name__} failed ({rev})")
                self.revision = rev
                return True
            except Exception as exc:
                self._disable(exc)
                return False

    def stats(self):
        """Return undo depth, redo depth and native delta capacity in bytes."""
        with self._lock:
            if not self._handle:
                return None
            try:
                result = (_I * 3)()
                if self._dll.tl_history(self._handle, result) != 0:
                    raise RuntimeError("tl_history failed")
                return tuple(result)
            except Exception as exc:
                self._disable(exc)
                return None

    def get(self, clip_id):
        """Return one live row or None (missing, closed or faulted)."""
        with self._lock:
            if not self._handle or clip_id not in self._ids:
                return None
            try:
                row = (_I * 5)()
                uid = self._ids[clip_id]
                result = self._dll.tl_get(self._handle, uid, row)
                if result == 0:
                    return None
                if result != 1 or row[0] != uid:
                    raise RuntimeError(f"invalid tl_get result ({result})")
                return clip_id, self._lanes[row[1]], row[2], row[3], row[4]
            except Exception as exc:
                self._disable(exc)
                return None
