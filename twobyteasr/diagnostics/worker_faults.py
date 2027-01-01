"""Crash stacks for spawn workers in the parent's existing diagnostic session."""
from __future__ import annotations

import faulthandler
import logging
from pathlib import Path
import sys

_fault_stream = None


def fault_target():
    # Never start a new session or import the GUI from a child process.
    diagnostics = sys.modules.get("twobyteasr.diagnostics.editor_diagnostics")
    directory = getattr(getattr(diagnostics, "_INSTANCE", None), "directory", None)
    return str(Path(directory) / "worker-fault.txt") if directory else None


def enable_worker_faults(target):
    global _fault_stream
    if not target or faulthandler.is_enabled():
        return
    stream = None
    try:
        stream = open(target, "ab", buffering=0)
        if stream.tell() >= 1024 * 1024:
            stream.close()
            return
        # Keep a single descriptor until interpreter shutdown, not per job.
        faulthandler.enable(file=stream, all_threads=False)
        _fault_stream = stream
    except (OSError, RuntimeError, ValueError):
        if stream is not None:
            stream.close()


def report_lost_worker(process, job, error):
    # An EOF may precede publication of the Windows exit status by a few ms.
    # Capture the original status before a timeout cleanup terminates the job.
    process.join(timeout=0.1)
    code = process.exitcode
    status = "still_running" if code is None else f"0x{code & 0xffffffff:08X}"
    logging.getLogger(__name__).warning(
        "Worker transport failed job=%s pid=%s exit=%s error=%s",
        job, process.pid, status, type(error).__name__)
    return status
