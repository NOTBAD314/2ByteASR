"""Limits shared by status queries for jobs the provider has already accepted."""
import math
import time


def transient(code):
    return code == 429 or 500 <= code < 600


def timeout(deadline):
    remaining = max(.01, (deadline-time.monotonic())/2)
    return min(10., remaining), min(60., remaining)


def wait(attempt, deadline, check, sleep, response=None):
    delay = min(60., 2. ** min(attempt, 6))
    try:
        retry = float((getattr(response, 'headers', {}) or {}).get('Retry-After', 0))
        if math.isfinite(retry):
            delay = max(delay, retry)
    except (ValueError,TypeError):
        pass
    remaining = min(delay, max(0., deadline-time.monotonic()))
    while remaining > .00001:
        check()
        step = min(.1, remaining, max(0., deadline-time.monotonic()))
        if step <= 0: break
        sleep(step)
        remaining -= step
