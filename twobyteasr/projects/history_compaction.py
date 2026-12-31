"""An opened project's long history steps, put in their short form in the background.

2026-12-23: projects saved before ``compact_history`` carry every step in full, up to several
hundred megabytes. They open as before, with those steps as the bytes they were read from. This
thread hands them to the save's worker process a few at a time and swaps each one in place once the
worker has proved that the short form gives the very same records back. Nothing here changes the
document: a save before the end writes the remaining steps as they were, the next one is small.

The cuts of the running session take the same way: right after an edit its step still stands for the
captions before and after it, and the save had to write that out (0.3 s for each cut since the last).
"""
from __future__ import annotations

import threading
import time

BATCH_BYTES = 8 * 1024 * 1024
BUSY_SECONDS = 0.5
REFUSALS = 600              # how often in a row the worker may be busy; a failure counts for a third
JOB = 'twobyteasr.projects.edit_journal:shorten_steps'


def batches(steps, limit=BATCH_BYTES):
    from .edit_journal import _part_size
    batch, size = [], 0
    for step in steps:
        length = sum(map(_part_size, step.parts))
        if batch and size + length > limit:
            yield batch
            batch, size = [], 0
        batch.append(step)
        size += length
    if batch:
        yield batch


def compact(steps, known, alive, call):
    """Shorten ``steps`` in place; ``(done, bytes before, bytes after)``.

    ``call(payload)`` answers None while the worker has something better to do."""
    from .edit_journal import _part_size
    shapes = list(known)
    done = before = after = 0
    for batch in batches(steps):
        held = [step.parts for step in batch]
        while True:
            if not alive():
                return done, before, after
            answer = call((held, shapes))
            if answer is not None:
                break
            time.sleep(BUSY_SECONDS)
        for step, parts, short in zip(batch, held, answer, strict=True):
            if step.short is not None:
                continue
            step.tried = True
            if short is None:
                continue
            step.settle(short, checked_parts=parts)
            if step.short is None:              # small: written out, but not as shapes
                continue
            if short.own is not None:
                shapes.append(short.own)
            done += 1
            before += sum(map(_part_size, parts))
            after += short.size
    return done, before, after


def start(graph, alive=lambda: True, finished=None):
    """Compact the long steps of ``graph`` in a thread of their own; None when it has none."""
    from .edit_journal import long_steps, shapes_of
    steps = long_steps(graph)
    if not steps:
        return None
    known = shapes_of(graph['nodes'].values())

    def run():
        from ..system.resident_worker import persistence_worker
        from ..timeline.caption_revision_wire import qc_transport
        worker = persistence_worker(wait=True)
        if worker is None:
            return
        refused = 0

        def call(payload):
            nonlocal refused
            before = list(worker.failures)
            with qc_transport():        # a step needs its captions, not the history they came with
                answer = worker.call(JOB, payload, wait=False)
            refused = 0 if answer is not None else refused + (1 if worker.failures == before else REFUSALS // 3)
            return answer
        result = compact(steps, known, lambda: refused < REFUSALS and not worker.closed and alive(), call)
        if finished is not None:
            finished(*result)
    thread = threading.Thread(target=run, name='history-compaction', daemon=True)
    thread.start()
    return thread
