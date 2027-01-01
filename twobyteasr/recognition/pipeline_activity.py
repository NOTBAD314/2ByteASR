"""Observable work items, including work outside legacy numbered stages."""
from __future__ import annotations

import time
import contextvars
from contextlib import contextmanager

_PHASE=contextvars.ContextVar('2byteasr_pipeline_phase',default='')
# A local model reading many windows: at most one event / one log line this often.
WINDOW_EVENT_SECONDS = 5.0
WINDOW_LOG_SECONDS = 30.0


def current_phase():return _PHASE.get()


@contextmanager
def work(legacy, key, label, *, total=0, **details):
    from .run_context import get_runtime_context
    context = get_runtime_context()
    work_id = f'{getattr(context, "shard_id", "") or "media"}:{key}'
    started = time.perf_counter()
    token=_PHASE.set(key)
    last = {'state': 'running'}

    def report(done=0, state='running', **values):
        last['state'] = state
        legacy.record_run_event('pipeline_work_progress', work_id=work_id, label=label,
            state=state, done=int(done), total=int(total),phase=key,
            elapsed_seconds=round(time.perf_counter()-started,3),
            **dict(details, **values))
    report()
    try:
        yield report
    except BaseException as exc:
        report(state='cancelled' if exc.__class__.__name__ == 'CancelledError' else 'failed',
               error_type=type(exc).__name__)
        raise
    else:
        if last['state'] in {'running', 'queued', 'retry'}:
            report(total, 'completed')
    finally:
        _PHASE.reset(token)


@contextmanager
def model_windows(key, label, total):
    """Progress of one local model over ``total`` audio windows; yields ``step(done)``.

    Only finished windows are reported, never a timer: a model that really
    hangs must still look silent to ``queue_process`` (2026-12-11: a 6-hour
    review reported nothing and looked frozen).
    """
    from . import cache
    with work(cache, 'windows:' + key, label, total=total) as report:
        started = time.monotonic()
        state = {'done': 0, 'event': started, 'log': started}

        def step(done):
            now, done = time.monotonic(), min(int(done), total)
            if done <= state['done']:
                return
            state['done'] = done
            if done == total or now - state['event'] >= WINDOW_EVENT_SECONDS:
                state['event'] = now
                report(done)
            if done == total or now - state['log'] >= WINDOW_LOG_SECONDS:
                state['log'] = now
                print(f"   [{label}] 已完成 {done}/{total} 段", flush=True)
        yield step


def announce_device(label, device, total, *, hint=''):
    """One log line: where the model runs (the CPU can take an hour on a long recording), and what would help."""
    on_gpu = str(device or '').startswith('cuda')
    print(f"   [{label}] 正在用 {'NVIDIA 显卡' if on_gpu else 'CPU'} 识别 {total} 段"
          + ('。' if on_gpu else '，长素材会比较久。') + str(hint or ''), flush=True)
