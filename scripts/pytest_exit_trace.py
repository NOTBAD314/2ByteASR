"""Optional exit trace: scripts/isolated_pytest.py -p scripts.pytest_exit_trace -s ..."""
import atexit
import faulthandler
import gc
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import weakref

import psutil
from PySide6.QtCore import QCoreApplication, QProcess, QThread, QThreadPool

start = time.monotonic()
root = Path(os.environ["TWOBYTEASR_TEST_ROOT"])
root.mkdir(parents=True, exist_ok=True)
log = (root / "exit.log").open("w", encoding="utf-8", buffering=1)
owner = psutil.Process()
children = weakref.WeakSet()
original = subprocess.Popen.__init__


def event(stage, **data):
    print(json.dumps(dict(seconds=round(time.monotonic()-start, 4), stage=stage, **data)), file=log)


def launch(self, *args, **kwargs):
    original(self, *args, **kwargs)
    children.add(self)
    binary = self.args[0] if isinstance(self.args, (tuple, list)) else self.args
    event("spawn", pid=self.pid, binary=Path(os.fsdecode(binary)).name,
          pipes=[k for k in ("stdin", "stdout", "stderr") if getattr(self, k) is not None])


def snapshot(stage):
    app = QCoreApplication.instance()
    qt = {}
    if app:
        qt = dict(pool=QThreadPool.globalInstance().activeThreadCount(),
                  running=[t.objectName() for t in app.findChildren(QThread) if t.isRunning()],
                  processes=[p.processId() for p in app.findChildren(QProcess) if p.processId()])
    event(stage, qt=qt, threads=[(t.name, t.daemon) for t in threading.enumerate()],
          children=[p.pid for p in owner.children(recursive=True)],
          pipes=[(p.pid, k) for p in list(children) for k in ("stdin", "stdout", "stderr")
                 if getattr(p, k) is not None and not getattr(p, k).closed],
          files=[p.name for p in gc.get_objects() if isinstance(p, io.FileIO) and not p.closed
                 and isinstance(p.name, str) and Path(p.name).is_relative_to(root)])
    faulthandler.dump_traceback(file=log)


def pytest_runtest_logreport(report):
    event(report.when, test=report.nodeid, duration=report.duration, outcome=report.outcome)


def pytest_sessionfinish(session, exitstatus):
    snapshot("sessionfinish")


def pytest_unconfigure(config):
    subprocess.Popen.__init__ = original
    snapshot("unconfigure")


event("plugin")
subprocess.Popen.__init__ = launch
atexit.register(log.close)
atexit.register(faulthandler.cancel_dump_traceback_later)
atexit.register(snapshot, "atexit")
faulthandler.dump_traceback_later(5, repeat=True, file=log)
