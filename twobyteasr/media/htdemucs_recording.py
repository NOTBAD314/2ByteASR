"""The voice of a whole recording with the HTDemucs tool the app ships: several parts at once, one seamless result.

The tool itself works in windows of ``WINDOW`` samples, ``STRIDE`` apart, and blends their overlaps. A part that
starts on a window, with the window before it and the overlap after it, therefore gives exactly the samples one run
over the whole file would give. The tool hardly gains from more threads, so the parts are what uses the processor.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import math
import os
from pathlib import Path
import shutil
from threading import Event
import time
import wave

from . import vocal_enhancement as tool
from ..system.memory_budget import memory_status

WINDOW, STRIDE = 343980, 257985     # samples at 44.1 kHz, as crispasr 0.8.55 reports them
SHORTEST, LONGEST = 6, 24           # windows in one part: 35 s, so starting the tool pays off, to 140 s
PART_MEMORY = 3 * 2 ** 29           # a part of 140 s was measured at 1.1 GB
STALLED = 600                       # seconds without one finished window
FRAME = 4                           # bytes: 16-bit stereo


def cpu_workers():
    return max(1, min(4, (os.cpu_count() or 1) // 3, memory_status()['available'] // PART_MEMORY))


def parts(frames, workers=1):
    """(first, last, start, end) for each run: the samples it reads, and the ones kept from its result."""
    windows = math.ceil(frames / STRIDE)
    count = max(1, min(windows // SHORTEST, workers * math.ceil(windows / (workers * LONGEST))))
    size = math.ceil(windows / count) * STRIDE
    return [(max(0, start - STRIDE), min(frames, start + size + WINDOW - STRIDE), start, min(frames, start + size))
            for start in range(0, frames, size)]


def separate_recording(source, target, work, control, *, cpu_only=False):
    """``source`` and ``target``: 44.1 kHz stereo 16-bit samples without a header. Returns what did the work."""
    frames = Path(source).stat().st_size // FRAME
    failure = None
    for backend, folder, files, model in tool.installed_builds(control.check):
        if cpu_only and backend != 'cpu':
            continue
        try:
            tool.verify_build(folder, files, control.check)
            workers = 1 if backend == 'cuda' else cpu_workers()
            _run_parts(backend, folder, model, source, target, parts(frames, workers), workers, Path(work).resolve(), control)
            return backend
        except (OSError, ValueError, RuntimeError, wave.Error, EOFError) as error:
            control.check()                     # cancelled: not something the next build can do better
            failure = error
    raise ValueError(f'没有分离成功：{failure}') from failure


def _run_parts(backend, folder, model, source, target, plan, workers, work, control):
    stop, total = Event(), sum(math.ceil((last - first) / STRIDE) for first, last, _start, _end in plan)
    rooms = [work / f'part-{index}' for index in range(len(plan))]
    with open(target, 'wb') as output:
        output.truncate(plan[-1][3] * FRAME)

    def separate(room, part):
        first, last, start, end = part
        room.mkdir()
        clip = room / 'part.wav'
        with open(source, 'rb') as samples, wave.open(str(clip), 'wb') as output:
            output.setparams((2, 2, tool.SAMPLE_RATE, 0, 'NONE', 'not compressed'))
            samples.seek(first * FRAME)
            output.writeframes(samples.read((last - first) * FRAME))
        stem = tool.run_tool(folder, model, backend, clip, room, lambda: stop.is_set() or control.check(),
                             timeout=math.inf, fast=True, threads=2)
        with wave.open(str(stem), 'rb') as voice:
            if voice.getparams()[:4] != (2, 2, tool.SAMPLE_RATE, last - first):
                raise ValueError('分离出来的人声与原音长度不一致')
            voice.setpos(start - first)
            with open(target, 'r+b') as output:
                output.seek(start * FRAME)
                output.write(voice.readframes(end - start))
        return math.ceil((last - first) / STRIDE)

    def finished_windows():
        done = 0
        for room in rooms:
            try:
                done += (room / 'backend.log').read_bytes().count(b'htdemucs: separated ')
            except OSError:
                pass                            # not started yet
        return done
    reached, moved = 0, time.monotonic()
    try:
        with ThreadPoolExecutor(workers, thread_name_prefix='vocal-part') as pool:
            waiting = {pool.submit(separate, room, part) for room, part in zip(rooms, plan)}
            try:
                while waiting:
                    done, waiting = wait(waiting, timeout=.3, return_when=FIRST_COMPLETED)
                    control.check()
                    for job in done:
                        job.result()
                    now = min(total, finished_windows())
                    if now > reached:
                        reached, moved = now, time.monotonic()
                    elif time.monotonic() - moved > STALLED:
                        raise TimeoutError('分离工具没有反应')
                    control.progress(12 + 80 * reached / total, '正在分离人声…')
            except BaseException:
                stop.set()
                pool.shutdown(wait=False, cancel_futures=True)
                raise
    finally:
        for room in rooms:
            shutil.rmtree(room, ignore_errors=True)
