"""Own the batch child and its pipes off the GUI thread. No in-process model or Qt state."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import tempfile
import threading
import time

from ..recognition.service import CancelledError
from ..system.processes import popen_hidden_subprocess, stop_process_tree
from .queue_store import QueueStore
from .report import launcher, reason
from .runner import BatchControl


class DesktopSession:
    def __init__(self):
        self.events = queue.SimpleQueue()
        self.thread = None
        self.process = None
        self.control = BatchControl()
        self.stopping = False
        self.reclaim_timer = None
        self._lock = threading.Lock()

    @property
    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, *, profile=None, inputs=(), store=None, only=None, local_only=True, watch=None):
        if self.active:
            raise RuntimeError("当前队列仍在运行")
        self.control = BatchControl()
        self.stopping = False
        self.thread = threading.Thread(target=self._run, args=(profile, list(inputs), store, only, local_only, watch),
                                       name="automation-supervisor", daemon=True)
        self.thread.start()

    def _run(self, profile, inputs, store, only, local_only, watch):
        code, error = 1, ""
        try:
            if store is None:
                store = QueueStore.create(profile, inputs, watch=watch, max_cost_usd=0 if local_only else None,
                                          check=self.control.check)
            self.control.check()
            command = [*launcher(), "--batch", "--resume", str(store.directory), "--json-events", "--control-stdin"]
            if only:
                command += ["--only", str(only)]
            elif store.watch:
                command += ["--watch", store.watch]
            if local_only and store.max_cost_usd is None:
                command += ["--max-cost-usd", "0"]
            with tempfile.TemporaryFile() as log:
                self.control.check()
                proc = popen_hidden_subprocess(command, purpose="batch automation", own_process_tree=True,
                    env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE, stderr=log)
                try:
                    with self._lock:
                        self.process = proc
                        if self.control.is_cancelled:
                            self._cancel_process()
                        elif self.control.paused.is_set():
                            self._write("pause")
                    for raw in proc.stdout:
                        event = json.loads(raw.decode("utf-8"))
                        self.events.put(event)
                        if event["event"] == "error":
                            error = event["message"]
                    code = proc.wait(timeout=12)
                    if code not in (0, 3, 4, 130) and not error:
                        log.seek(max(0, log.tell() - 640))
                        error = reason(log.read().decode("utf-8", errors="replace")) or f"进程退出码 {code}"
                finally:
                    with self._lock:
                        self.process = None
                    if proc.poll() is None:
                        stop_process_tree(proc)
                    proc.stdout.close()
                    proc.stdin.close()
        except CancelledError:
            code = 130
        except Exception as exc:
            error = reason(exc) or type(exc).__name__
        finally:
            if self.reclaim_timer:
                self.reclaim_timer.cancel()
                self.reclaim_timer = None
            self.events.put(dict(event="exit", code=code, error=error))

    def _write(self, command):
        process = self.process
        if process is not None and process.poll() is None:
            try:
                process.stdin.write((command + "\n").encode("ascii"))
                process.stdin.flush()
            except (OSError, ValueError):
                pass

    def command(self, key):
        with self._lock:
            if self.stopping:
                return
            if key == "cancel":
                self.stopping = True
                self.control.cancel()
                self._cancel_process()
                return
            elif key == "pause":
                self.control.pause()
            elif key == "resume":
                self.control.resume()
            self._write(key)

    def _cancel_process(self):
        if self.process is not None:
            self.reclaim_timer = timer = threading.Timer(25, self._reclaim, args=[self.process])
            timer.daemon = True
            timer.start()
            self._write("cancel")

    def _reclaim(self, process):
        if self.process is process and process.poll() is None:
            stop_process_tree(process, deadline_monotonic=time.monotonic() + 4.)

    def shutdown(self):
        if self.active:
            self.command("cancel")
            self.thread.join(timeout=20)
            process = self.process
            if process is not None:
                self._reclaim(process)
                self.thread.join(timeout=5)
