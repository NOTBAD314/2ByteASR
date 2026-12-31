"""Register bundled Qt fonts while application modules load.

PySide releases the interpreter lock while registering font files. Registration
is synchronized with the GUI thread.

The first text that needs a fallback font makes Qt load every installed family
(210-256 ms on a machine with few fonts, longer with many). Every PySide call
that starts this holds the interpreter lock, so from a thread it still stopped
the window; until 2026-12-23 the first model card built after Home paid it in
one piece. ``load_installed_families`` asks Qt itself, without that lock.
"""
from __future__ import annotations

import os
import sys
import threading

# A Chinese character, a Latin letter, and characters of scripts no user-interface font covers, so
# the fallback list is asked for whatever the default font is.
SAMPLE = '字 A ก ع ●'
_STATE = {'thread': None, 'ms': None, 'registered': None}
_REGISTER = threading.RLock()
# QStringList QFontDatabase::families(QFontDatabase::WritingSystem), as Qt 6 for Windows exports it.
_FAMILIES = '?families@QFontDatabase@@SA?AV?$QList@VQString@@@@W4WritingSystem@1@@Z'


def register_font(path) -> int:
    """Share Qt's ID for a bundled file across startup and artwork callers."""
    from PySide6.QtGui import QFontDatabase
    key = os.path.normcase(os.path.abspath(path))
    with _REGISTER:
        ids = _STATE.setdefault('ids', {})
        if key not in ids:
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id < 0:
                return font_id
            ids[key] = font_id
        return ids[key]


def bundled_font_files() -> list:
    """The font files shipped with the app, in the order they are registered."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    files = []
    for directory in (root / 'assets' / 'fonts', root / 'tools' / 'fonts'):
        if directory.is_dir():
            files += sorted(directory.glob('*.otf')) + sorted(directory.glob('*.ttf'))
    return files


def register_bundled_fonts() -> int:
    """Register the bundled fonts (once per process, whichever thread asks first; a second caller
    waits until they are in). Returns how many files were registered."""
    with _REGISTER:
        if _STATE['registered'] is None:
            found = 0
            for path in bundled_font_files():
                try:
                    if register_font(path) >= 0:
                        found += 1
                except Exception:  # noqa: BLE001 - one unreadable file does not stop the others
                    pass
            _STATE['registered'] = found
        return _STATE['registered']


def load_installed_families() -> bool:
    """Qt's own ``QFontDatabase::families(Latin)``: it fills in every installed family.

    Called through ctypes, which lets the interpreter go on meanwhile. False when this Qt does not
    offer the function; the GUI thread then loads the families at the first text that needs them.
    """
    if sys.platform != 'win32':
        return False
    import ctypes
    try:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetModuleHandleW.restype = ctypes.c_void_p
        kernel.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        handle = kernel.GetModuleHandleW('Qt6Gui.dll')
        if not handle:
            return False
        call = getattr(ctypes.CDLL('Qt6Gui.dll', handle=handle), _FAMILIES)
        call.restype, call.argtypes = ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_int]
        # Room for the returned list. Its few kilobytes stay until the program ends.
        _STATE['families'] = room = ctypes.create_string_buffer(64)
        call(room, 1)
        return True
    except (OSError, AttributeError, ValueError):
        return False


def _measure() -> None:
    """Register the bundled font files (the part that really runs beside the main thread)."""
    import time
    began = time.perf_counter()
    try:
        register_bundled_fonts()
    except Exception:  # noqa: BLE001 - the GUI thread registers them itself then
        return
    _STATE['ms'] = round((time.perf_counter() - began) * 1000, 1)
    began = time.perf_counter()
    if load_installed_families():
        _STATE['families_ms'] = round((time.perf_counter() - began) * 1000, 1)


def start() -> bool:
    """Begin (once) after QApplication exists. True when the thread was started."""
    if sys.platform != 'win32' or _STATE['thread'] is not None or os.environ.get('TWOBYTEASR_FONT_WARMUP', '1') == '0':
        return False
    thread = _STATE['thread'] = threading.Thread(target=_measure, name='font-database-warmup', daemon=True)
    thread.start()
    return True


def families_ms():
    """How long the installed families took, beside the start (None: not done that way)."""
    return _STATE.get('families_ms')


def elapsed_ms():
    """How long it took (None while it runs, when it failed or was not started)."""
    return _STATE['ms']


__all__ = ['SAMPLE', 'bundled_font_files', 'elapsed_ms', 'families_ms', 'load_installed_families', 'register_bundled_fonts', 'start']
