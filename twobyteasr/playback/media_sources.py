"""Which files a player reads for a path, and whether they can be read at this moment."""
from __future__ import annotations

import os
import threading
import time


def files_of(path) -> set[str]:
    path = str(path)
    if path.lower().endswith('.edl'):
        try:
            with open(path, 'rb') as stream:
                lines = stream.read(4_000_000).splitlines()
        except OSError:
            lines = []
        named = set()
        for line in lines:
            # "%<bytes>%<path>,<start>,<length>": the count covers commas in a name.
            if not line.startswith(b'%'):
                continue
            count, _, rest = line[1:].partition(b'%')
            if count.isdigit():
                named.add(rest[:int(count)].decode('utf-8', 'replace'))
        if named:
            return {_same(name) for name in named}
    return {_same(path)}


class FileCheck:
    """Reads a little of every file, on its own thread: a dead drive holds that thread only.

    ``readable`` is None while nobody knows, and False when it failed or was slow.
    """
    QUICK_S = 1.0

    def __init__(self, paths):
        self.paths = sorted(paths)
        self.asked = time.perf_counter()
        self.readable = None
        self._start()

    def _start(self):
        threading.Thread(target=self._read, name='media-file-check', daemon=True).start()

    def _read(self):
        try:
            for path in self.paths:
                # Several places: the system still holds what was read last.
                with open(path, 'rb', buffering=0) as stream:
                    size = os.fstat(stream.fileno()).st_size
                    for part in range(5):
                        stream.seek(size * part // 5)
                        stream.read(65536)
        except OSError:
            self.readable = False
            return
        self.readable = time.perf_counter() - self.asked <= self.QUICK_S


def _same(path):
    return path if '://' in path else os.path.normcase(os.path.abspath(path))
