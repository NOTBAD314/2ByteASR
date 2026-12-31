"""Completion-driven AIMD scheduling for native ASR chunks."""
from collections import deque
from contextvars import ContextVar
from concurrent.futures import CancelledError, FIRST_COMPLETED, wait
import math
import threading
import time

from ..recognition.run_context import ContextExecutor


_drained = ContextVar("chunk_reply_drained", default=None)


def mark_reply_drained():
    """Only the owner of a fully consumed response can enter the commit phase."""
    marker = _drained.get()
    if marker is not None:
        marker.set()


def dispatch(jobs, workers, load, consume, check, on_request, on_limit):
    waiting = deque(jobs)
    retries = {}
    pending = {}
    cap = min(2, workers)
    successes = 0
    latency = None
    cooldown = 0.0
    stopped = threading.Event()
    pool = ContextExecutor(max_workers=workers, thread_name_prefix="cloud-asr")

    def check_active():
        if stopped.is_set():
            raise CancelledError()
        check()

    def execute(job, drained):
        check_active()
        start = time.monotonic()
        token = _drained.set(drained)
        try:
            completion = load(job, check_active)
        finally:
            _drained.reset(token)
        return completion, time.monotonic()-start

    def change(new, reason):
        nonlocal cap, successes
        successes = 0
        if new != cap:
            cap = new
            on_limit(cap, reason)

    try:
        failed = False
        while pending or (waiting and not failed):
            check_active()
            while waiting and not failed and len(pending) < cap and time.monotonic() >= cooldown:
                check_active()
                job = waiting.popleft()
                on_request()
                drained = threading.Event()
                pending[pool.submit(execute, job, drained)] = job, drained
            if not pending:
                stopped.wait(min(.015, max(0.,cooldown-time.monotonic())))
                continue
            done, _ = wait(pending, timeout=.015, return_when=FIRST_COMPLETED)
            for future in done:
                job, _ = pending.pop(future)
                completion, elapsed = future.result()
                index, _, state, error = completion
                if error is not None:
                    if getattr(error, "retryable", False):
                        change(max(1,cap//2), "provider_rejected")
                        attempt = retries.get(index, 0)
                        delay = max(getattr(error,"retry_after",0.), .15 * 2**attempt)
                        if attempt < 2 and math.isfinite(delay) and delay <= 120:
                            retries[index] = attempt+1
                            cooldown = max(cooldown,time.monotonic()+delay)
                            waiting.appendleft(job)
                            continue
                    failed = True
                elif state == "received" and time.monotonic() >= cooldown:
                    if latency is not None and elapsed > max(.1,latency*2.5):
                        change(max(1,cap//2), "latency")
                    else:
                        successes += 1
                        if successes >= cap:
                            change(min(workers,cap+1), "success")
                    latency = elapsed if latency is None else latency*.8+elapsed*.2
                consume(completion)
    finally:
        stopped.set()
        pool.shutdown(wait=False, cancel_futures=True)
        # Do not join requests that are still reading from the network.
        # A completed reply, however, must release its file lease before
        # immediate resume. Never call consume while unwinding cancellation.
        committing = [f for f, (_, drained) in pending.items() if drained.is_set()]
        if committing:
            wait(committing)


def budgeted_subtitle_batches(rows, limits, *, isolate=None):
    """Preserve exact source objects/order and leave long evidence windows to their owner."""
    from ..subtitle_rules.correction import split_items_for_api

    row_limit, text_limit = limits
    if min(row_limit, text_limit) < 1:
        raise ValueError("Subtitle batch caps must be positive")
    pending, batches = [], []
    for row in rows:
        if isolate is not None and isolate(row):
            batches.extend(split_items_for_api(pending, max_cues=row_limit, max_chars=text_limit))
            pending.clear()
            batches.append([row])
        else:
            pending.append(row)
    batches.extend(split_items_for_api(pending, max_cues=row_limit, max_chars=text_limit))
    return batches


class SubtitleFormatIsolation:
    """A split admits both children together. A sick endpoint cannot expand to 2*N requests."""

    categories = frozenset({"structured_schema_error", "structured_json_parse_error", "structured_output_schema",
                            "structured_output", "structured_empty_response", "parse_failure", "empty_response",
                            "format_mismatch", "coverage_mismatch",
                            "structured_output_truncated", "structured_output_truncated_before_answer"})

    def __init__(self, row_count):
        self.remaining_pairs = min(16, 2 * (max(1, row_count) - 1).bit_length())

    def admit(self, category, count, *, expired=False, aborted=False):
        if category not in self.categories or count <= 1 or expired or aborted or self.remaining_pairs <= 0:
            return False
        self.remaining_pairs -= 1
        return True


def format_isolation_for(existing, snapshot, operation, language, category, row_count, depth):
    """Create a bounded split tree only for a large cloud response with a format failure."""
    if existing is not None or depth or row_count < 32 or category not in SubtitleFormatIsolation.categories:
        return existing
    from .subtitle_request_policy import remote_subtitle_batch_limits

    if remote_subtitle_batch_limits(snapshot, operation, language=language) is None:
        return None
    return SubtitleFormatIsolation(row_count)
