"""控制端：啟動多個工作者、分派工作、收集事件；工作者死掉就換新的。"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

from .offline import OfflineProxy

HERE = Path(__file__).resolve().parent


def platform_code():
    """工作者會載入的平台程式碼；新舊混用會寫出兩種格式的紀錄。"""
    return {path.name: path.read_bytes() for path in sorted(HERE.glob("*.py"))}


class Worker:
    def __init__(self, sandbox: Path, index: int, python: str, spawn: bool):
        self.sandbox, self.index, self.python, self.spawn = sandbox, index, python, spawn
        self.process = None
        self.offline = None
        self.code = platform_code()

    def start(self):
        if platform_code() != self.code:
            raise RuntimeError("the mutation testing code changed while it was running; start the command again")
        env = dict(os.environ)
        for name in list(env):
            if name.endswith(("_API_KEY", "_ACCESS_TOKEN", "_REFRESH_TOKEN", "_AUTH_TOKEN")) or name.upper() == "PSMODULEPATH":
                env.pop(name)
        env.pop("TWOBYTEASR_TEST_ROOT", None)
        env.update(TWOBYTEASR_MUTATION_REPO=str(self.sandbox), PYTHONHASHSEED="0", PYTHONUTF8="1",
                   PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(HERE / "site"),
                   DASHSCOPE_API_KEY="sk-local-test-dummy", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        self.offline = self.offline or OfflineProxy()
        env.update(self.offline.environment())
        log = self.sandbox / "tmp" / f"worker{self.index}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        command = [self.python, str(HERE / "worker.py"), "--log", str(log)]
        if self.spawn:
            command.append("--spawn")
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env,
                                        cwd=self.sandbox, start_new_session=os.name != "nt")
        first = self.process.stdout.readline()
        if not first:
            raise RuntimeError(f"mutation worker did not start; see {log}")

    def run(self, job, on_event):
        """跑一個工作；回傳 False 表示工作者中途死亡。"""
        if self.process is None or self.process.poll() is not None:
            self.start()
        self.offline.take()
        job = dict(job, root=str(self.sandbox / "tmp" / "mut" / f"w{self.index}" / str(job["job"])))
        try:
            self.process.stdin.write((json.dumps(job) + "\n").encode("utf-8"))
            self.process.stdin.flush()
            while True:
                line = self.process.stdout.readline()
                if not line:
                    self.process.wait(10)
                    self.process = None
                    return False
                event = json.loads(line)
                if event["event"] == "done":
                    return True
                if event["event"] == "baseline":
                    event["network"] = self.offline.take()
                on_event(event)
        except (BrokenPipeError, OSError):
            self.process = None
            return False

    def close(self):
        if self.process and self.process.poll() is None:
            try:
                self.process.stdin.close()
                self.process.wait(15)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
        if self.offline:
            self.offline.close()
            self.offline = None


class Pool:
    def __init__(self, sandboxes, workers, python=None, spawn=False):
        python = python or sys.executable
        self.workers = [Worker(sandboxes[i % len(sandboxes)], i, python, spawn) for i in range(workers)]

    def run(self, jobs, handle, on_done=None):
        """handle(job, event) 與 on_done(job, ok) 都在鎖內呼叫，不必自己處理並行。"""
        todo, lock, errors = queue.Queue(), threading.Lock(), []
        for job in jobs:
            todo.put(job)

        def loop(worker):
            while True:
                try:
                    job = todo.get_nowait()
                except queue.Empty:
                    return

                def on_event(event):
                    with lock:
                        handle(job, event)
                try:
                    ok = worker.run(job, on_event)
                    with lock:
                        if on_done:
                            on_done(job, ok)
                except Exception as exc:  # 控制端錯誤必須浮出來，不可算成測試結果
                    errors.append(exc)
                    while not todo.empty():
                        try:
                            todo.get_nowait()
                        except queue.Empty:
                            break
                    return
        threads = [threading.Thread(target=loop, args=(worker,)) for worker in self.workers]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        for worker in self.workers:
            worker.close()
        if errors:
            raise errors[0]
