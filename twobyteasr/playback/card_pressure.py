"""Is the graphics card short of room or time right now, whoever uses it?

Other programs can fill the card while the preview needs little. The player
then answers late although nothing is wrong with it, so whoever judges the
player has to know about the card. Read through NVIDIA's management library;
on other cards the reading is ``None`` and nobody may treat that as calm.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from dataclasses import dataclass

SAMPLE_EVERY_S = 1.0
CALM_EVERY_S = 5.0                                # nothing depends on a second then
# The reader rests when nobody has asked for this long.
IDLE_AFTER_S = 20.0
# The long editing run: every bad minute had 15.67-15.95 of 16 GB in use, every
# good one less than 15.4. The gap between the two limits keeps the answer from
# flapping while a program near the edge allocates and frees.
SHORT_FREE_FRACTION = 0.055
EASED_FREE_FRACTION = 0.10
SHORT_FREE_BYTES = 900 << 20
EASED_FREE_BYTES = 1600 << 20
BUSY_PERCENT = 92
EASED_AFTER = 5                                   # readings in a row


@dataclass(frozen=True)
class Card:
    """``memory_short`` and ``busy`` are None while nothing is known."""
    memory_short: bool | None = None
    busy: bool | None = None
    free: int | None = None
    total: int | None = None
    load: int | None = None

    @property
    def short(self) -> bool:
        return bool(self.memory_short or self.busy)

    @property
    def known(self) -> bool:
        return self.memory_short is not None


UNKNOWN = Card()


class Judge:
    """Turns readings into a steady answer: worse at once, better after a while."""

    def __init__(self):
        self.card = UNKNOWN
        self._calm_memory = self._calm_load = 0

    def reading(self, free, total, load):
        before = self.card
        full = free < min(SHORT_FREE_BYTES, total * SHORT_FREE_FRACTION)
        roomy = free >= min(EASED_FREE_BYTES, total * EASED_FREE_FRACTION)
        self._calm_memory = self._calm_memory + 1 if roomy else 0
        self._calm_load = self._calm_load + 1 if load < BUSY_PERCENT else 0
        self.card = Card(
            memory_short=full or bool(before.memory_short) and self._calm_memory < EASED_AFTER,
            busy=load >= BUSY_PERCENT or bool(before.busy) and self._calm_load < EASED_AFTER,
            free=free, total=total, load=load)
        return self.card


class _Nvidia:
    def __init__(self):
        if os.name == 'nt':
            library = ctypes.WinDLL('nvml.dll', winmode=0x800)       # System32 only
        else:
            library = ctypes.CDLL('libnvidia-ml.so.1')
        self.library = library
        if library.nvmlInit_v2():
            raise OSError('NVML initialization failed')
        self.device = ctypes.c_void_p()
        count = ctypes.c_uint()
        library.nvmlDeviceGetCount_v2(ctypes.byref(count))
        memory = (ctypes.c_ulonglong * 3)()
        largest = -1
        for index in range(count.value):
            device = ctypes.c_void_p()
            # The preview runs on the card with the most memory of its own.
            if (not library.nvmlDeviceGetHandleByIndex_v2(index, ctypes.byref(device))
                    and not library.nvmlDeviceGetMemoryInfo(device, memory) and memory[0] > largest):
                largest, self.device = memory[0], device
        if largest < 0:
            raise OSError('no NVIDIA card')

    def __call__(self):
        memory, load = (ctypes.c_ulonglong * 3)(), (ctypes.c_uint * 2)()
        if (self.library.nvmlDeviceGetMemoryInfo(self.device, memory)
                or self.library.nvmlDeviceGetUtilizationRates(self.device, load)):
            raise OSError('NVML reading failed')
        return int(memory[1]), int(memory[0]), int(load[0])


class CardMonitor:
    """One background reader, awake only while somebody keeps asking."""

    def __init__(self, reader=_Nvidia, *, clock=time.monotonic):
        self._open = reader
        self._clock = clock
        self._lock = threading.Lock()
        self._judge = Judge()
        self._asked = 0.0
        self._thread = None
        self._unavailable = False
        self._hurry = threading.Event()

    def current(self, *, fresh=False) -> Card:
        """The last answer, without waiting for the card's driver. ``fresh``: and read again now."""
        if fresh:
            self._hurry.set()
        with self._lock:
            self._asked = self._clock()
            if self._thread is None and not self._unavailable:
                self._thread = threading.Thread(target=self._read, name='card-pressure', daemon=True)
                self._thread.start()
            return self._judge.card

    def _read(self):
        try:
            read = self._open()
        except (OSError, AttributeError):
            with self._lock:
                self._unavailable, self._thread = True, None
            return
        while True:
            try:
                values = read()
            except OSError:
                values = None
            with self._lock:
                if values is None:
                    self._judge = Judge()         # a driver restart: nothing is known
                else:
                    self._judge.reading(*values)
                if self._clock() - self._asked > IDLE_AFTER_S:
                    self._judge, self._thread = Judge(), None
                    return
                short = self._judge.card.short
            self._hurry.wait(SAMPLE_EVERY_S if short else CALM_EVERY_S)
            self._hurry.clear()


_MONITOR = CardMonitor()


def current(*, fresh=False) -> Card:
    return _MONITOR.current(fresh=fresh)
