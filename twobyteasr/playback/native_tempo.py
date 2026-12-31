# SPDX-License-Identifier: GPL-3.0-only
"""Optional fixed-rate numerical kernel. It does not open codecs or devices."""
from __future__ import annotations

import ctypes
import hashlib
import json
import logging
from pathlib import Path
import sys
from functools import lru_cache
from weakref import finalize

import numpy as np

ABI = 0x00010001
HOST = 'x86_64-pc-windows-msvc'


def _open(root: Path):
    entry = root / 'artifacts/tb_tempo.dll'
    index = entry.with_suffix('.json')
    if not entry.is_file() or not index.is_file():
        return None
    if entry.resolve() != entry or index.resolve() != index:
        raise ValueError('Tempo artifact path changed')
    record = json.loads(index.read_bytes())
    if (not isinstance(record, dict) or record.get('abi') != ABI or record.get('host') != HOST
            or record.get('binary') != hashlib.sha256(entry.read_bytes()).hexdigest()
            or record.get('source') != hashlib.sha256((root / 'src/lib.rs').read_bytes()).hexdigest()):
        raise ValueError('Tempo build manifest mismatch')
    lib = ctypes.CDLL(str(entry))
    uint, size, buf = ctypes.c_uint64, ctypes.c_size_t, ctypes.c_void_p
    lib.tb_tempo_abi.argtypes = []
    lib.tb_tempo_abi.restype = ctypes.c_uint32
    if lib.tb_tempo_abi() != ABI:
        raise ValueError('Tempo ABI mismatch')
    lib.tb_tempo_new.argtypes = [ctypes.c_double, ctypes.c_uint32]
    lib.tb_tempo_new.restype = uint
    lib.tb_tempo_feed.argtypes = [uint, buf, buf, buf, size, size, ctypes.c_uint32, buf, size]
    lib.tb_tempo_feed.restype = ctypes.c_int64
    lib.tb_tempo_free.argtypes = [uint]
    lib.tb_tempo_free.restype = None
    return lib


@lru_cache(maxsize=1)
def library():
    if sys.platform != 'win32' or ctypes.sizeof(ctypes.c_void_p) != 8:
        return None
    app = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
    if not app.is_absolute():
        return None
    try:
        return _open(app / 'native/tb_tempo')
    except (OSError, ValueError, AttributeError) as exc:
        logging.getLogger(__name__).warning('Using portable audio stretch: %s', exc)
        return None


def chunks(lib, bank):
    """The CDLL releases the GIL. Keep each call below one FIR input block."""
    window = bank.window
    ch = window.channels
    if bank.factor != 4 or window.lane_width != 2 or ch not in (2, 4, 6, 8):
        raise ValueError('Unsupported native PCM layout')
    output = np.empty((int(8192 / window.speed) + 8192, ch), dtype='<f4')
    key = lib.tb_tempo_new(window.speed, ch)
    if not key:
        # No input was consumed. The reference reader can safely take over.
        return None
    release = finalize(bank, lib.tb_tempo_free, key)
    return _render(lib, key, bank, output, release)


def _render(lib, key, bank, output, release):
    ch = bank.window.channels
    try:
        while not bank.done and not bank.stop.is_set():
            bank._fill()
            if bank.stop.is_set():
                return
            buffers = bank.waiting
            bank.waiting = (bytearray(), bytearray(), bytearray())
            high, low, dry = (np.frombuffer(block, dtype='<f4') for block in buffers)
            if high.size != dry.size or high.size % ch or low.size != ((high.size // ch + 3) // 4) * ch:
                raise ValueError('Tempo band alignment failure')
            count = lib.tb_tempo_feed(key, high.ctypes.data, low.ctypes.data, dry.ctypes.data,
                                      high.size, low.size, int(bank.done), output.ctypes.data, output.size)
            if count < 0 or count > output.size or count % ch:
                raise RuntimeError('Invalid tempo block: %d' % count)
            if bank.done:
                # An exact-length consumer need not call read() again.
                release()
            if count and not bank.stop.is_set():
                yield output[:count // ch].tobytes()
    finally:
        release()
