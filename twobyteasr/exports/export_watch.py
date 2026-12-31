"""Writes down what a silent export is doing, while it is silent.

2026-12-23: an export stood at 0 % for a minute and the diagnostics only held GUI stalls; that the
worker was copying the project had to be read out of a chance stack. A thread of its own looks at
the export's heartbeat (``ExportSteps``) and, once nothing moved for ``QUIET_S``, records the
worker's stacks, what the processor, the graphics card and the child processes do, what is being
waited for, and the output file.
"""
from __future__ import annotations

import os
from pathlib import Path
import threading
import time

QUIET_S = 12.
AGAIN_S = (30., 60., 120., 300.)            # a long silence is looked at again, less and less often
FRAMES = 24
_WAITING = {'wait': 'event', 'acquire': 'lock', 'join': 'thread', 'get': 'queue', 'put': 'queue', 'select': 'socket',
            'communicate': 'child process', '_wait': 'child process', 'readline': 'pipe', 'read': 'pipe', 'recv': 'pipe',
            'poll': 'pipe', '_wait_for_tstate_lock': 'thread'}
_NAMES = ('studio-export', 'studio-render-queue', 'export', 'parallel', 'effect', 'compose', 'streaming-process',
          'advanced-render')


def waiting_for(stack):
    """'lock', 'queue' ... when the innermost call only waits, '' when it works."""
    name = stack[0].rpartition(' ')[2] if stack else ''
    return _WAITING.get(name, '')


def _threads(worker):
    # Filtering by export thread after capturing every live frame still
    # retains GUI locals. Collect only plain strings, under the existing lock.
    from ..diagnostics.thread_stacks import ThreadStacks
    frames = ThreadStacks().read()
    rows = []
    for thread in threading.enumerate():
        if thread is not worker and not thread.name.startswith(_NAMES):
            continue
        stack = [f"{Path(path).name}:{number} {function}"
                 for path, number, function in frames.get(thread.ident, ())[:FRAMES]]
        rows.append(dict(thread=thread.name, worker=thread is worker, waiting_for=waiting_for(stack), stack=stack))
    return sorted(rows, key=lambda row: not row['worker'])[:12]


def _children(parent):
    import psutil
    rows = []
    for child in parent.children(recursive=True)[:24]:
        try:
            times = child.cpu_times()
            rows.append(dict(pid=child.pid, tool=child.name(), status=child.status(), rss=child.memory_info().rss,
                             cpu_s=round(times.user + times.system, 2)))
        except psutil.Error:
            continue
    return rows


def _graphics():
    from ..system.processes import run_hidden_subprocess
    try:
        answer = run_hidden_subprocess(['nvidia-smi', '--format=csv,noheader,nounits', '--query-gpu=utilization.gpu,'
                                        'utilization.encoder,utilization.decoder,memory.used,memory.total,encoder.stats.sessionCount'],
                                       purpose='export standstill record', capture_output=True, text=True, timeout=5)
        values = [part.strip() for part in str(answer.stdout or '').splitlines()[0].split(',')]
        return dict(zip(('gpu', 'encoder', 'decoder', 'memory_mb', 'memory_total_mb', 'encoder_sessions'), values))
    except Exception as exc:                # no NVIDIA card, or its driver does not answer
        return dict(unavailable=type(exc).__name__)


def _written(output):
    """The finished file, and the partial one beside it."""
    output = Path(output)
    rows = {}
    try:
        for path in [output, *output.parent.glob(f'.{output.stem}.*.partial{output.suffix}')][:4]:
            if path.is_file():
                found = path.stat()
                rows['finished' if path == output else 'partial'] = dict(bytes=found.st_size,
                                                                         age_s=round(time.time() - found.st_mtime, 1))
    except OSError as exc:
        rows['unavailable'] = type(exc).__name__
    return rows


def standstill(steps, worker, output, *, run=None):
    """One record. Takes about half a second (the processor load is measured over that time)."""
    import psutil
    record = dict(steps.state(), state=getattr(run, 'state', None))
    record['finished'] = [f'{step} {seconds}s' for step, seconds in record['finished']][-12:]
    record['source_path'] = record.pop('media')
    record['threads'] = _threads(worker)
    process = psutil.Process()
    before, children = process.cpu_times(), {row['pid']: row for row in _children(process)}
    time.sleep(.4)
    after = process.cpu_times()
    record['cpu_percent'] = round(((after.user + after.system) - (before.user + before.system)) / .4 * 100)
    record['rss'] = process.memory_info().rss
    record['children'] = [dict(row, cpu_s=round(row['cpu_s'] - children.get(row['pid'], row)['cpu_s'], 2))
                          for row in _children(process)]
    record['graphics'] = _graphics()
    record['output'] = _written(output)
    return record


class ExportWatch:
    """Runs beside one export until ``close``."""

    def __init__(self, steps, worker, output, *, run=None, quiet=QUIET_S, note=None):
        self._steps, self._worker, self._output, self._run = steps, worker, output, run
        self._quiet, self._note = quiet, note
        self._stop = threading.Event()
        self.records = 0
        self._thread = threading.Thread(target=self._watch, name='export-watch', daemon=True)

    def start(self):
        self._thread.start()
        return self

    def close(self):
        self._stop.set()

    def _watch(self):
        due = self._quiet
        while not self._stop.wait(min(1., self._quiet / 4)):
            state = self._steps.state()
            silent = state['beat_age_s']
            if silent < self._quiet:
                due = self._quiet
            if silent < due:
                continue
            due = next((limit for limit in AGAIN_S if limit > silent), silent + AGAIN_S[-1])
            try:
                record = standstill(self._steps, self._worker, self._output, run=self._run)
                self.records += 1
                self._tell(record)
            except Exception as exc:        # never the export's problem
                self._tell(dict(unavailable=type(exc).__name__, step=state['step']))

    def _tell(self, record):
        from ..diagnostics.event_log import emit
        # An event has a size limit: the export's own log keeps the whole record.
        short = [dict(row, stack=row['stack'][:FRAMES if row['worker'] else 5]) for row in record.get('threads', ())][:8]
        emit('export.standstill', level='WARN', result='observed', pid=os.getpid(), **dict(record, threads=short))
        if self._steps.run_log is not None:
            self._steps.run_log.note('standstill', record)
        if self._note is not None:
            self._note(record)
