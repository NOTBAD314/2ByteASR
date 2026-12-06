"""Cooperative VRAM reservations; acquire in the dispatcher around GPU worker lifetimes."""

from __future__ import annotations

import heapq
import itertools
import logging
import math
import os
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class VramLease:
    task_name: str
    estimated_mb: int
    priority: int
    ticket: int


def _empty_loaded_cuda_cache():
    cuda = getattr(sys.modules.get('torch'), 'cuda', None)
    if cuda is not None and cuda.is_initialized():
        cuda.empty_cache()


class VramScheduler:
    """Higher priority first, FIFO on ties. No preemption of active GPU kernels.

    None means unknown capacity: serialize rather than assume a GPU size. Accounting
    covers participating threads in one dispatcher; independent processes do not share it.
    The timeout bounds queueing, not the lifetime of an actively used allocation.
    """

    def __init__(self, capacity_mb=None, *, empty_cache=_empty_loaded_cuda_cache):
        if capacity_mb is not None and (type(capacity_mb) is not int or capacity_mb <= 0):
            raise ValueError('capacity_mb must be a positive integer or None')
        self.capacity_mb = capacity_mb
        self._empty_cache = empty_cache
        self._condition = threading.Condition()
        self._tickets = itertools.count()
        self._waiting = []
        self._active = {}
        self._used_mb = 0

    def snapshot(self):
        with self._condition:
            return {'capacity_mb': self.capacity_mb, 'used_mb': self._used_mb,
                    'active': tuple(self._active.values()),
                    'waiting': tuple(entry[2] for entry in sorted(self._waiting))}

    @contextmanager
    def lease(self, task_name, estimated_mb, priority=0, *, timeout=None):
        if not isinstance(task_name, str) or not task_name.strip():
            raise ValueError('task_name must not be empty')
        if type(estimated_mb) is not int or estimated_mb <= 0 or type(priority) is not int:
            raise ValueError('expected a positive integer MiB estimate and integer priority')
        if self.capacity_mb is not None and estimated_mb > self.capacity_mb:
            raise ValueError('reservation exceeds the VRAM budget')
        if timeout is not None and (not math.isfinite(timeout) or timeout < 0):
            raise ValueError('timeout must be finite and non-negative')
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            ticket = next(self._tickets)
            lease = VramLease(task_name.strip(), estimated_mb, priority, ticket)
            entry = (-priority, ticket, lease)
            heapq.heappush(self._waiting, entry)
            try:
                while True:
                    fits = (not self._active if self.capacity_mb is None else
                            self._used_mb + estimated_mb <= self.capacity_mb)
                    if self._waiting[0] is entry and fits:
                        heapq.heappop(self._waiting)
                        self._active[ticket] = lease
                        self._used_mb += estimated_mb
                        break
                    remaining = None if deadline is None else deadline - time.monotonic()
                    if remaining is not None and remaining <= 0:
                        raise TimeoutError(f'VRAM lease timed out: {task_name}')
                    self._condition.wait(remaining)
            finally:
                if ticket not in self._active:
                    self._waiting.remove(entry)
                    heapq.heapify(self._waiting)
                self._condition.notify_all()
        try:
            yield lease
        finally:
            try:
                if self._empty_cache is not None:
                    self._empty_cache()
            except Exception:
                logging.getLogger(__name__).warning('VRAM cache release failed', exc_info=True)
            finally:
                with self._condition:
                    del self._active[ticket]
                    self._used_mb -= estimated_mb
                    self._condition.notify_all()

    vram_lease = lease


_default = None
_default_lock = threading.Lock()


def shared_scheduler():
    global _default
    with _default_lock:
        if _default is None:
            configured = os.environ.get('TWOBYTEASR_VRAM_BUDGET_MB')
            if configured:
                budget = int(configured)
            else:
                from .vram_check import read_gpu_inventory
                total = read_gpu_inventory().total_mb
                budget = max(1, total - max(512, total // 8)) if total > 0 else None
            _default = VramScheduler(budget)
        return _default


def vram_lease(task_name, estimated_mb, priority=0, *, timeout=None):
    return shared_scheduler().lease(task_name, estimated_mb, priority, timeout=timeout)
