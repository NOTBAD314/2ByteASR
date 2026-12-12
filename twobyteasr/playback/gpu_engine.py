"""Finds the GPU compositing engine and decides whether this session uses it.

The engine is the extension module ``twobyte_gpu``, built from ``native/twobyte_engine`` by
``scripts/build_native_engine.py``. It is optional: on a machine where the module is missing,
does not load, or cannot open a graphics adapter, every function here answers "not available"
and the callers keep drawing with the original QPainter compositor. Each reason is logged once.

The switch
----------
``backend_choice()`` is ``'auto'`` (use the engine where it works) or ``'off'`` (never). It comes
from, in order: the environment variable ``TWOBYTEASR_COMPOSITOR`` (``off`` / ``0`` / ``qt``,
``auto`` / ``1`` / ``gpu``, or ``software`` to run the engine on the software rasteriser),
``configure()`` called by the settings dialog, then ``performance.compositor_backend`` in the
settings file.

After ``FAILURE_LIMIT`` rendering failures in a row the engine is switched off for the rest of
the session, so a driver that starts failing costs a few frames, not the preview.

This module does not import Qt and may be used from any thread.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import sys
import threading
from pathlib import Path

from . import gpu_scene

MODULE_NAME = 'twobyte_gpu'
CHOICES = ('auto', 'off')
FAILURE_LIMIT = 3
ENVIRONMENT_SWITCH = 'TWOBYTEASR_COMPOSITOR'
ENVIRONMENT_MODULE = 'TWOBYTEASR_GPU_ENGINE'
ENVIRONMENT_ADAPTER = 'TWOBYTEASR_GPU_ADAPTER'

log = logging.getLogger(__name__)

_lock = threading.RLock()
# Loading the module and opening the adapter take up to a second, on whichever thread asks first.
# They hold this lock, never ``_lock``: the Qt thread asking ``backend_choice()`` or ``status()``
# meanwhile must not wait for them (a 0.78 s pause in the 2026-12-10 report).
_opening = threading.RLock()
_configured: str | None = None
_module = None
_module_path = ''
_module_tried = False
_engine = None
_engine_tried = False
_error = ''
_failures = 0
_disabled = ''
_presents: bool | None = None
_said: set = set()


def _say_once(message: str) -> None:
    """Logs a reason the first time it happens; a preview redraws many times a second."""
    with _lock:
        if message in _said:
            return
        _said.add(message)
    log.warning('GPU compositor: %s', message)


def _environment_choice() -> tuple:
    """(choice or None, force_software) from the environment variable."""
    value = os.environ.get(ENVIRONMENT_SWITCH, '').strip().lower()
    if value in ('0', 'off', 'qt', 'false', 'no'):
        return 'off', False
    if value == 'software':
        return 'auto', True
    if value in ('1', 'auto', 'gpu', 'on', 'true', 'yes'):
        return 'auto', False
    return None, False


def normalise(choice) -> str:
    """Any stored or typed value as one of ``CHOICES``; anything unknown means the default."""
    return choice if choice in CHOICES else 'auto'


def configure(choice) -> None:
    """Sets the switch for this session, as the settings dialog does after saving."""
    global _configured
    with _lock:
        _configured = normalise(choice)


def backend_choice() -> str:
    forced, _software = _environment_choice()
    if forced is not None:
        return forced
    global _configured
    known = _configured
    if known is not None:
        return known
    with _lock:
        if _configured is None:
            try:
                from ..storage.settings import load_runtime_settings
                stored = load_runtime_settings()[0].get('performance', {}).get('compositor_backend')
            except Exception as error:                                  # a broken settings file must not stop the preview
                _say_once(f'the settings could not be read ({error}); using the default')
                stored = None
            _configured = normalise(stored)
        return _configured


def _candidates() -> list:
    """Where the extension module may be, most specific first."""
    found = []
    named = os.environ.get(ENVIRONMENT_MODULE, '').strip()
    if named:
        found.append(Path(named))
    folders = []
    bundle = getattr(sys, '_MEIPASS', None)
    if bundle:                                                          # the packaged application
        folders.append(Path(bundle) / 'native')
    folders.append(Path(__file__).resolve().parents[2] / 'native' / 'twobyte_engine' / 'artifacts')
    for folder in folders:
        try:
            found.extend(sorted(path for path in folder.iterdir()
                                if path.name.startswith(MODULE_NAME + '.') and path.suffix in ('.pyd', '.so')))
        except OSError:
            continue
    return found


def _load_file(path: Path):
    spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise ImportError(f'{path} is not an extension module for this Python')
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    sys.modules[MODULE_NAME] = loaded
    return loaded


def module():
    """The ``twobyte_gpu`` module, or None when it cannot be loaded."""
    global _module, _module_path, _module_tried, _error
    if _module_tried:               # set last, after the module itself: safe to read without a lock
        return _module
    with _opening:
        if _module_tried:
            return _module
        reasons = []
        loaded = None
        named = os.environ.get(ENVIRONMENT_MODULE, '').strip()
        if not named:
            try:
                loaded = importlib.import_module(MODULE_NAME)
            except ImportError:
                loaded = None
        for path in ([] if loaded is not None else _candidates()):
            try:
                loaded = _load_file(path)
                break
            except Exception as error:                                  # ImportError, OSError (a missing DLL), a wrong ABI
                reasons.append(f'{path}: {error}')
        problem = ''
        if loaded is None:
            problem = '; '.join(reasons) or 'the engine has not been built (scripts/build_native_engine.py)'
            _say_once(f'engine module not loaded: {problem}')
        elif getattr(loaded, 'IR_VERSION', None) != gpu_scene.IR_VERSION:
            problem = (f"the engine reads scene version {getattr(loaded, 'IR_VERSION', None)}, "
                       f'this application writes {gpu_scene.IR_VERSION}')
            _say_once(problem + '; rebuild it with scripts/build_native_engine.py')
        with _lock:
            if problem:
                _error = problem
            else:
                _module = loaded
                _module_path = str(getattr(loaded, '__file__', '') or '')
            _module_tried = True
        return _module


def shared():
    """The process-wide engine, or None when the switch is off or the engine does not work here.

    Opening the graphics adapter takes a noticeable fraction of a second the first time; call
    this from a worker thread, not from the Qt thread. Meanwhile the other functions here answer
    at once (see ``_opening``).
    """
    global _engine, _engine_tried, _error
    if backend_choice() == 'off' or _disabled:
        return None
    if _engine_tried:               # set last, after the engine itself: safe to read without a lock
        return _engine
    with _opening:
        if _engine_tried:
            return _engine
        native = module()
        engine = None
        if native is not None:
            try:
                engine = native.Engine(**_engine_options())
            except Exception as error:
                with _lock:
                    _error = str(error)
                _say_once(f'no usable graphics adapter: {error}')
        with _lock:
            _engine = engine
            _engine_tried = True
        if engine is not None:
            about = engine.adapter()
            log.info('GPU compositor: %s (%s, %s)', about.get('name'), about.get('backend'), about.get('device_type'))
        return engine


def _engine_options() -> dict:
    _forced, software = _environment_choice()
    options = {'force_software': software}
    adapter = os.environ.get(ENVIRONMENT_ADAPTER, '').strip()
    if adapter:
        options['adapter_name'] = adapter
    return options


def presents_to_windows(kind: str, window: int) -> bool:
    """Whether this machine's adapter can show frames in a native window. Found out once per session.

    Some drivers render offscreen without trouble but fail to set up a window, and when they
    fail the graphics library gives the whole device up for lost. So the first attempt is made
    on a second, throwaway device and on a window the caller made for the purpose (``window`` is
    its native handle); the shared engine is never put at risk. Call from a worker thread.
    """
    global _presents
    with _lock:
        if _presents is not None:
            return _presents
    native = module()
    works = False
    if native is not None:
        try:
            probe = native.Engine(**_engine_options())
            surface = probe.create_surface(kind, window, 16, 16)
            probe.render_to_surface(surface, gpu_scene.Scene(16, 16).to_json())
            probe.destroy_surface(surface)
            works = not probe.take_driver_errors()
            reason = 'the driver reported errors'
        except Exception as error:
            reason = str(error).splitlines()[0]
        if not works:
            _say_once(f'this adapter cannot show frames in a window ({reason}); views are drawn through Qt instead')
    with _lock:
        _presents = works
    return works


def available() -> bool:
    return shared() is not None


def blend_modes() -> tuple:
    """The blend modes the loaded engine draws (2026-12-10). It lists them in ``BLEND_MODES``; an
    engine built before that has no list and reads only the six modes it was built with."""
    loaded = module()
    names = getattr(loaded, 'BLEND_MODES', None) if loaded is not None else None
    return tuple(names) if names else gpu_scene.LEGACY_BLEND_MODES


def report_failure(error) -> None:
    """Called by a caller whose render failed and who fell back to the original compositor."""
    global _failures, _disabled
    with _lock:
        _failures += 1
        failures = _failures
        if failures >= FAILURE_LIMIT and not _disabled:
            _disabled = str(error)
    if failures >= FAILURE_LIMIT:
        _say_once(f'switched off for this session after {failures} failures in a row: {error}')
    else:
        log.warning('GPU compositor: a frame fell back to the original compositor: %s', error)


def report_success() -> None:
    global _failures
    with _lock:
        _failures = 0


def status() -> dict:
    """For the diagnostics page and bug reports. Does not open the adapter if it is not open yet."""
    with _lock:
        engine = _engine
        answer = {
            'choice': backend_choice(),
            'module': _module_path,
            'loaded': _module is not None,
            'engine': engine is not None,
            'disabled': _disabled,
            'error': _error,
            'presents_to_windows': _presents,
            'adapter': None,
            'textures': None,
        }
    if engine is not None:
        try:
            answer['adapter'] = dict(engine.adapter())
            answer['textures'] = dict(engine.texture_stats())
        except Exception as error:
            answer['error'] = str(error)
    return answer


def shutdown() -> None:
    """Drops the engine and forgets every decision, so the next call starts afresh. For tests and exit."""
    global _engine, _engine_tried, _module, _module_tried, _module_path, _error, _failures, _disabled, _configured
    global _presents
    with _opening, _lock:           # after an opening under way, which would otherwise set the engine again
        _engine = None
        _engine_tried = False
        _module = None
        _module_tried = False
        _module_path = ''
        _error = ''
        _failures = 0
        _disabled = ''
        _configured = None
        _presents = None
        _said.clear()
