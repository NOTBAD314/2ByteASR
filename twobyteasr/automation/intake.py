"""Media discovery shared by drag and drop, the command line and the watcher."""
from __future__ import annotations

import glob
import os
from pathlib import Path
import time

from ..media.media_intake import SUPPORTED_MEDIA_SUFFIXES
from .publication import OWNER
from .queue_store import file_stamp


def _folder_media(directory, check=lambda: None):
    for root, dirs, files in os.walk(directory):
        check()
        if OWNER in files:
            dirs.clear()
            continue
        dirs[:] = sorted((d for d in dirs if not d.startswith(".batch-")
                          and not (Path(root) / d).is_symlink()), key=str.casefold)
        for name in sorted(files, key=str.casefold):
            if Path(name).suffix.lower() in SUPPORTED_MEDIA_SUFFIXES:
                yield Path(root) / name


def discover(inputs, check=lambda: None):
    seen, paths, missing, protected = set(), [], [], {}
    for raw in inputs:
        check()
        path = Path(raw).expanduser()
        if path.is_dir():
            matches = _folder_media(path, check)
        elif path.is_file():
            if path.suffix.lower() not in SUPPORTED_MEDIA_SUFFIXES:
                raise ValueError(f"不支持此素材格式 {path.name}")
            matches = [path]
        elif glob.has_magic(str(path)):
            matches = sorted((Path(p) for p in glob.iglob(str(path), recursive=True)), key=lambda p: str(p).casefold())
        elif path.suffix.lower() in SUPPORTED_MEDIA_SUFFIXES:
            # Keep a missing explicit media path as a retryable item in a larger batch.
            source = path.resolve()
            if source not in seen:
                paths.append(source)
                missing.append(source)
                seen.add(source)
            continue
        else:
            raise ValueError(f"找不到输入 {path}")
        for match in matches:
            check()
            if match.suffix.lower() not in SUPPORTED_MEDIA_SUFFIXES or not match.is_file():
                continue
            source = match.resolve()
            if source.parent not in protected:
                protected[source.parent] = any((parent / OWNER).exists() for parent in source.parents)
            if source in seen or protected[source.parent]:
                continue
            seen.add(source)
            paths.append(source)
    if missing and len(missing) == len(paths):
        raise ValueError(f"找不到输入 {missing[0]}")
    return paths


class StableFiles:
    """Require the same nonempty file on successive scans over a real time interval."""

    def __init__(self, directory, *, stable_seconds=3., known=()):
        self.directory = Path(directory)
        self.stable_seconds = stable_seconds
        self._sent = {Path(r.source): r.input_stamp for r in known if r.input_stamp}
        self._pending = {}

    def poll(self, now, check=lambda: None):
        if not self.directory.is_dir():
            raise OSError(f"监听目录不可用 {self.directory}")
        ready, present = [], set()
        for path in _folder_media(self.directory, check):
            check()
            try:
                path = path.resolve()
                present.add(path)
                stat = file_stamp(path)
                if not stat[0] or self._sent.get(path) == stat:
                    self._pending.pop(path, None)
                    continue
                old, since = self._pending.get(path, (None, now))
                if old != stat:
                    self._pending[path] = (stat, now)
                elif now - since >= self.stable_seconds:
                    with path.open("rb") as stream:
                        if not stream.read(1) or file_stamp(path) != stat:
                            continue
                    ready.append(path)
                    self._sent[path] = stat
                    self._pending.pop(path, None)
            except (OSError, ValueError):
                self._pending.pop(path, None)
        for entries in (self._pending, self._sent):
            for missing in entries.keys() - present:
                del entries[missing]
        return ready

    def watch(self, control):
        while True:
            control.check()
            ready = self.poll(time.monotonic(), control.check)
            if ready:
                yield ready
            control.wait(min(1., self.stable_seconds / 2))
