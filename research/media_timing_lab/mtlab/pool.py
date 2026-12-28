"""Run many small jobs on a few processes and keep going when one of them fails."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import os
import traceback


def workers() -> int:
    return max(1, int(os.environ.get('MTLAB_WORKERS') or (os.cpu_count() or 2)))


def _guard(job):
    function, item = job
    try:
        return function(item)
    except Exception as error:                      # reported as a result; never silently dropped
        return {'item': str(item)[:300], 'error': f'{type(error).__name__}: {error}'[-900:],
                'trace': traceback.format_exc()[-1500:]}


def run(function, items, *, count: int | None = None) -> list:
    items = list(items)
    count = min(count or workers(), len(items) or 1)
    if count == 1:
        return [_guard((function, item)) for item in items]
    with ProcessPoolExecutor(count) as executor:
        return list(executor.map(_guard, [(function, item) for item in items], chunksize=1))
