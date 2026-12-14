"""Notice an FFmpeg child that has stopped doing anything at all.

2026-12-12: a hung video driver left an export (and every export queued behind it) standing still for
ever. FFmpeg keeps printing progress lines while its encoder thread hangs, so a line is no sign of
life. Signs of life are: a new frame, a later output time, a bigger file, data read or written, or
processor time. Slow work always shows at least one of them, so this is not an encoding time limit.
"""
from __future__ import annotations

import re
import time

SAMPLE_SECONDS = 2.0
IDLE_SECONDS = 180.0          # nothing at all: no frame, no data, no processor time
FED_IDLE_SECONDS = 900.0      # the same, while the app itself supplies the frames (it may be drawing one)
BUSY_SECONDS = 1200.0         # computing, yet not one new frame and no data
_IO_BYTES = 64 * 1024         # per sample; the progress lines themselves are a few hundred bytes
_CPU_SHARE = .02              # of one core
_KEYS = re.compile(r'(frame|out_time_us|out_time|total_size|fx\d+)=(.+)')      # fx: a shared command's segments


class StuckWatch:
    """``line(text)`` for the child's output, ``stuck()`` often; True once, when it should be stopped."""

    def __init__(self, pid, *, fed=False):
        self.fed = fed
        self.idle = self.busy = 0.0
        self.values = {}
        self.moved = False
        self.sampled = time.monotonic()
        try:
            import psutil
            self.process = psutil.Process(pid)
        except Exception:  # noqa: BLE001 - it has ended, or psutil is missing: nothing to watch
            self.process = None
        self.cpu, self.io = self._usage() or (0.0, None)

    def line(self, text):
        found = _KEYS.fullmatch(text)
        if found and found[2] != 'N/A' and self.values.get(found[1]) != found[2]:
            self.values[found[1]] = found[2]
            self.moved = True

    def _usage(self):
        if self.process is None:
            return None
        try:
            cpu = self.process.cpu_times()
            counters = getattr(self.process, 'io_counters', None)     # not on macOS
            io = counters() if counters else None
            return cpu.user + cpu.system, (io.read_bytes + io.write_bytes) if io else None
        except Exception:  # noqa: BLE001 - it has ended
            return None

    def stuck(self):
        now = time.monotonic()
        passed = now - self.sampled
        if passed < SAMPLE_SECONDS:
            return False
        self.sampled = now
        usage = self._usage()
        if usage is None:
            return False
        cpu, io = usage
        computing = cpu - self.cpu > passed * _CPU_SHARE
        moving = self.moved or (io is not None and self.io is not None and io - self.io >= _IO_BYTES)
        self.cpu, self.io, self.moved = cpu, io, False
        # A computer that slept returns with one enormous step: it counts as one sample.
        step = min(passed, 2 * SAMPLE_SECONDS)
        self.busy = 0.0 if moving else self.busy + step
        self.idle = 0.0 if moving or computing else self.idle + step
        return self.idle >= (FED_IDLE_SECONDS if self.fed else IDLE_SECONDS) or self.busy >= BUSY_SECONDS


def stuck_failure(command, watch, evidence):
    """The error an export raises after its stuck child was stopped."""
    from .export_failure import ExportFailure
    encoder = command[command.index('-c:v') + 1] if '-c:v' in command else None
    hardware = str(encoder or '').endswith(('_nvenc', '_qsv', '_amf', '_mf'))
    minutes = max(1, round(max(watch.idle, watch.busy) / 60))
    reason = f'压制进程约 {minutes} 分钟没有任何进展，已经自动停下。'
    advice = ('多半是显卡编码没有反应。可以改用 CPU 编码重做，时间会长一些；也请检查显卡驱动，'
              '以及素材和输出所在的磁盘是否还连着。' if hardware else
              '请检查素材和输出所在的磁盘是否还连着、空间是否够，再重新导出。')
    return ExportFailure(reason, stage='encode', category='stuck', encoder=encoder,
                         progress=getattr(evidence, 'progress', {}), suggestion=advice, retry_cpu=hardware,
                         stderr_tail=str(evidence), first_errors=getattr(evidence, 'errors', []),
                         idle_seconds=round(watch.idle), busy_seconds=round(watch.busy))


__all__ = ['StuckWatch', 'stuck_failure']
