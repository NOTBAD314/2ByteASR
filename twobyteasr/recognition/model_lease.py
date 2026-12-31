"""Serialize heavyweight model ownership and relinquish an idle accelerator on demand."""
import os
from pathlib import Path
import tempfile
import threading
import time

from .task_journal import FileLease, TaskBusy


class ModelLease:
    def __init__(self):
        self.gate = threading.Lock()
        self.guard = None
        self.key = None
        self.retire = self.alive = self.keep_warm = None
        self.handoff = None
        self.last_used = 0.
        self.monitor = None
        self.wake = None

    def drop(self):
        if self.retire is not None:
            self.retire()
        self.key = self.retire = self.alive = self.keep_warm = None
        if self.guard is not None:
            self.guard.close()
            self.guard = self.handoff = None

    def enter(self, key, accelerator, check, patience=None):
        """``patience``: seconds an optional check may queue for the device; TimeoutError after that."""
        until = None if patience is None else time.monotonic()+patience

        def waiting():
            check()
            if until is not None and time.monotonic() > until:
                raise TimeoutError("the accelerator is in use")
        while not self.gate.acquire(timeout=.025):
            waiting()
        try:
            check()
            if self.key != key:
                self.drop()
                if accelerator:
                    # Application profiles can point at different data roots
                    # on the same physical GPU. All of this user's production
                    # supervisors arbitrate through the same OS temp directory.
                    isolated = os.environ.get("TWOBYTEASR_TEST_ROOT")
                    folder = (Path(isolated) if isolated else Path(tempfile.gettempdir())) / (
                        "2ByteASR-asr-resources" + (f"-{os.getuid()}" if hasattr(os,"getuid") else ""))
                    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
                    if folder.is_symlink() or (hasattr(os,"getuid") and folder.stat().st_uid!=os.getuid()):
                        raise OSError("Invalid local model lease directory")
                    lease = FileLease(folder / "accelerator.lock")
                    notice = folder / "handoff"
                    while True:
                        waiting()
                        try:
                            lease.acquire()
                            break
                        except TaskBusy:
                            notice.touch()
                            time.sleep(.04)
                    self.guard, self.handoff = lease, notice
                    notice.unlink(missing_ok=True)
                self.key = key
            if self.monitor is None or not self.monitor.is_alive():
                self.wake = threading.Event()
                self.monitor = threading.Thread(target=self._watch,args=(self.wake,),daemon=True,name="ASR-idle-reclaimer")
                self.monitor.start()
        except BaseException:
            self.gate.release()
            raise

    def leave(self):
        self.last_used = time.monotonic()
        self.gate.release()

    def _watch(self,wake):
        while not wake.wait(.15):
            if not self.gate.acquire(blocking=False):
                continue
            try:
                try:
                    idle = max(.1, float(os.environ.get("TWOBYTEASR_RESIDENT_IDLE_SECONDS","30")))
                except ValueError:
                    idle = 30.
                warm = self.keep_warm and self.keep_warm() and "TWOBYTEASR_RESIDENT_IDLE_SECONDS" not in os.environ
                reclaim = (not warm and time.monotonic()-self.last_used >= idle or (self.handoff and self.handoff.exists())
                           or (self.alive and not self.alive()))
                if self.key is not None and reclaim:
                    self.drop()
                if self.key is None:
                    self.monitor = self.wake = None
                    return
            finally:
                self.gate.release()

    def close(self):
        with self.gate:
            self.drop()
            monitor = self.monitor
            if self.wake is not None:
                self.wake.set()
            self.monitor = self.wake = None
        if monitor is not None:
            monitor.join(timeout=1)


lane = ModelLease()
