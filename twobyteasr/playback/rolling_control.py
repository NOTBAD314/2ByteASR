"""Control a single request-owned decode process without blocking the Qt thread."""
import json
import subprocess
import sys
import threading
from collections import deque

from ..system.processes import popen_hidden_subprocess, stop_process_tree


class RollingProcess:
    def __init__(self, initial, publish):
        self.initial, self.publish = initial, publish
        self.closed = threading.Event()
        self.stopped = threading.Event()
        self.condition = threading.Condition()
        self.commands = deque()
        self.process = None
        self.retirement = threading.Lock()
        self.thread = threading.Thread(target=self._run, name="rolling-process-owner", daemon=True)

    def send(self, command):
        with self.condition:
            if self.closed.is_set():
                return
            if command["command"] in {"edit", "transport", "clock"}:
                self.commands = deque(c for c in self.commands if c["command"] != command["command"])
            self.commands.append(command)
            self.condition.notify()

    def start(self):
        self.thread.start()

    def _write(self, process):
        try:
            def send(message):
                process.stdin.write(json.dumps(message, ensure_ascii=False)+"\n")
                process.stdin.flush()
            send(self.initial)
            while not self.closed.is_set():
                with self.condition:
                    self.condition.wait_for(lambda:self.commands or self.closed.is_set())
                    if self.closed.is_set():
                        break
                    cmd = self.commands.popleft()
                send(cmd)
            send({"command":"stop"})
        except (OSError, ValueError):
            pass
        finally:
            try:
                process.stdin.close()
            except (OSError, ValueError):
                pass

    def _terminate(self, process):
        with self.retirement:
            job = getattr(process, "_request_job", None)
            if job is not None:
                job.close(timeout=3)
            elif process.poll() is None:
                stop_process_tree(process)

    def _run(self):
        command = ([sys.executable, "--studio-video-worker", "--rolling-revisions-v1"] if getattr(sys, "frozen", False) else
                 [sys.executable, "-B", "-m", "twobyteasr.playback.video_decode_worker", "--rolling-revisions-v1"])
        writer = watcher = process = None
        try:
            process = popen_hidden_subprocess(command, purpose="Studio rolling preview", stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf8", own_process_tree=True)
            self.process = process
            def root_exit():
                process.wait()
                # A Windows venv redirector may exit before its model child;
                # close even a dead root's Job to unblock stdout and reap it.
                self._terminate(process)
            watcher = threading.Thread(target=root_exit, daemon=True, name="rolling-root-exit")
            watcher.start()
            writer = threading.Thread(target=self._write, args=(process,), name="rolling-controls", daemon=True)
            writer.start()
            finished = False
            for line in process.stdout:
                message = json.loads(line)
                finished = message["status"] in {"failed", "completed"}
                if not self.closed.is_set():
                    self.publish(message)
            if not finished and not self.closed.is_set():
                self.publish({"status":"failed", "reason":"preview decoder exited before completing the session"})
        except (ValueError, OSError, RuntimeError) as exc:
            if not self.closed.is_set():
                self.publish({"status":"failed", "reason":str(exc)})
        finally:
            self.closed.set()
            with self.condition:
                self.condition.notify_all()
            if process is not None:
                self._terminate(process)
                process.wait(timeout=3)
                process.stdout.close()
            if writer is not None:
                writer.join(timeout=2)
            if watcher is not None:
                watcher.join(timeout=3)
            handle = getattr(process, "_handle", None)
            if hasattr(handle, "Close"):
                handle.Close()
            self.stopped.set()

    def close(self):
        if self.closed.is_set():
            return
        self.closed.set()
        with self.condition:
            self.condition.notify_all()
        def reap():
            if not self.stopped.wait(.45):
                p = self.process
                if p is not None:
                    # Owner closes the Job including descendants after stdout EOF.
                    self._terminate(p)
        threading.Thread(target=reap, daemon=True, name="rolling-reap").start()
