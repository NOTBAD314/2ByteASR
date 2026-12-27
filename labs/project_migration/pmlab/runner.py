"""One child process per version, a sandbox folder, and nothing outside it."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .sources import LAB, Source

DRIVER = Path(__file__).with_name("driver.py")
RUNS = Path(os.environ.get("PMLAB_RUNS") or LAB / "runs")


def sandbox(name: str) -> Path:
    RUNS.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=name + "-", dir=RUNS)).resolve()


class Stopped(RuntimeError):
    """The child ended before it answered (a deliberate stop, or a crash)."""

    def __init__(self, code, tail):
        super().__init__(f"exit {code}: {tail[-400:]}")
        self.code = code


class Worker:
    """A historical version as a service: ``worker(op, **request)`` returns its answer."""

    def __init__(self, source: Source, folder: Path, timeout: float = 120.0):
        self.source, self.folder, self.timeout, self.process = source, Path(folder).resolve(), timeout, None

    def _start(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith(("TWOBYTE", "PYTHONPATH"))}
        environment.update(QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8",
                           PYTHONUTF8="1", **self.source.env)
        self.errors = tempfile.TemporaryFile()
        script = self.source.adapter or str(DRIVER)
        self.process = subprocess.Popen(
            (os.environ.get("PMLAB_PYTHON") or sys.executable, "-B", script, str(self.source.root), str(self.folder)),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, env=environment, cwd=str(self.folder))
        self.lines = queue.Queue()                  # a thread reads: Windows cannot wait on a pipe with a time limit
        threading.Thread(target=self._read, args=(self.process.stdout, self.lines), daemon=True).start()
        self._line(60)

    @staticmethod
    def _read(pipe, lines):
        with pipe:
            for line in pipe:
                lines.put(line)
        lines.put(None)

    def _line(self, timeout):
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty:
            self.close(kill=True)
            raise TimeoutError(f"{self.source.name}: {timeout:.0f} s") from None
        if line is None:
            code = self.process.wait()
            self.errors.seek(0)
            tail = self.errors.read()[-2000:].decode("utf-8", "replace")
            self.process = None
            raise Stopped(code, tail)
        return json.loads(line)

    def __call__(self, op, **request):
        if self.process is None:
            self._start()
        request["op"] = op
        self.process.stdin.write(json.dumps(request, ensure_ascii=True).encode() + b"\n")
        self.process.stdin.flush()
        return self._line(self.timeout)

    def close(self, kill=False):
        process, self.process = self.process, None
        if process is None:
            return
        if kill:
            process.kill()
        else:
            process.stdin.close()
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def each(sources, work, jobs: int = 0):
    """``work(source)`` for every source, a few at a time; results in the order of the sources."""
    with ThreadPoolExecutor(jobs or min(4, os.cpu_count() or 1)) as pool:
        return list(pool.map(work, sources))
