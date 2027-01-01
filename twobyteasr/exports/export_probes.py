"""Successful, versioned probe answers owned by one export and its copied contexts."""
from __future__ import annotations

from concurrent.futures import Future, TimeoutError
import os
from pathlib import Path
import threading


def _version(path):
    path = Path(path)
    stat = path.stat()
    return (os.path.normcase(os.path.abspath(path)), stat.st_dev, stat.st_ino,
            stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _key(command, media):
    return (_version(command[0]), tuple(command[1:-1] if media else command[1:]),
            _version(command[-1]) if media else None)


class ExportProbes:
    """Single-flight per command. No lock is held over a subprocess or a callback."""
    def __init__(self):
        self._lock = threading.Lock()
        self._answers = {}
        self._pcm = set()

    def remember_pcm(self, path):
        # Only the encoder of the private batch calls this, after a successful
        # exit with an explicitly mapped audio stream. Never trust graph flags.
        try:
            version = _version(path)
        except OSError:
            return
        if version[3] > 0:
            with self._lock:
                self._pcm.add(version)

    def known_pcm(self, path):
        try:
            version = _version(path)
        except OSError:
            return False
        with self._lock:
            return version in self._pcm

    def get(self, command, run, *, media=False, cancelled=None, **options):
        def check():
            if cancelled is not None and cancelled():
                raise InterruptedError('export probe cancelled')

        check()
        try:
            key = _key(command, media)
        except OSError:
            return run(command, cancelled=cancelled, **options)
        with self._lock:
            future = self._answers.get(key)
            owner = future is None
            if owner:
                future = self._answers[key] = Future()
        if not owner:
            while not future.done():
                check()
                try:
                    future.result(timeout=.1)
                except TimeoutError:
                    continue
            check()
            return future.result()

        keep = False
        try:
            answer = run(command, cancelled=cancelled, **options)
            check()
            if answer.returncode == 0:
                try:
                    keep = _key(command, media) == key
                except OSError:
                    pass
            future.set_result(answer)
            return answer
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            if not keep:
                with self._lock:
                    self._answers.pop(key, None)


def session():
    from .export_run_log import current_export_log
    return getattr(current_export_log(), 'probes', None)
