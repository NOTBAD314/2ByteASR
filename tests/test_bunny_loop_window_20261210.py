"""兔白's hand-over to her loading player is one clean step (2026-12-10).

User (2026-12-10): 「現在進入工程時兔白會消失再出現然後再消失閃爍。」 Where Windows animations are on,
Windows faded the player's new window in (and out) while she had already stopped (or started)
drawing herself. The player's window is now shown and hidden at once, and the order of the
hand-over is pinned here: her picture is up in the player before she stops drawing, and she is
drawn again before the player's window goes. No real window is opened: the player runs against
stand-ins for user32 / gdi32 / dwmapi.
"""
from __future__ import annotations

import ctypes
import io
import json
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

HWND = 777
OWNER = 4242


class _Function:
    """A stand-in for one DLL function: records its calls in the shared log."""

    _as_parameter_ = 0x1000              # ``ctypes.cast(user.DefWindowProcW, c_void_p)`` works on it

    def __init__(self, log, name, result, effect):
        self.log, self.name, self.result, self.effect = log, name, result, effect
        self.restype = self.argtypes = None

    def __call__(self, *args):
        self.log.append((self.name, *args))
        if self.effect is not None:
            return self.effect(*args)
        return self.result


class _Library:
    def __init__(self, log, prefix, results=None, effects=None):
        self.__dict__.update(_log=log, _prefix=prefix, _results=results or {}, _effects=effects or {})

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)
        function = _Function(self._log, f'{self._prefix}.{name}', self._results.get(name, 1),
                             self._effects.get(name))
        self.__dict__[name] = function
        return function


class _Out:
    """The player's stdout, written into the same log as its calls."""

    def __init__(self, log):
        self.log = log

    def write(self, text):
        for line in text.splitlines():
            self.log.append(('stdout', line))

    def flush(self):
        pass


def _run_player(monkeypatch, tmp_path, commands: bytes, drawn=1):
    from twobyteasr.app import bunny_loop_player
    log = []
    pixels = (ctypes.c_ubyte * 64)()

    def dib(_dc, _header, _usage, bits, _section, _offset):
        bits._obj.value = ctypes.addressof(pixels)          # byref(bits): the pictures' memory
        return 99

    libraries = {
        'user32': _Library(log, 'user32',
                           results=dict(CreateWindowExW=HWND, GetWindow=None, PeekMessageW=0, IsIconic=0,
                                        GetAncestor=555, UpdateLayeredWindow=drawn)),
        'gdi32': _Library(log, 'gdi32', effects=dict(CreateDIBSection=dib)),
        'kernel32': _Library(log, 'kernel32'),
        'winmm': _Library(log, 'winmm'),
        'dwmapi': _Library(log, 'dwmapi', results=dict(DwmSetWindowAttribute=0)),
    }
    monkeypatch.setattr(ctypes, 'WinDLL', lambda name, *a, **k: libraries[name], raising=False)
    monkeypatch.setattr(ctypes, 'windll', SimpleNamespace(
        user32=SimpleNamespace(SetProcessDpiAwarenessContext=lambda *_a: 1)), raising=False)
    (tmp_path / 'loop-1.json').write_text(json.dumps(dict(width=4, height=4, frames=1, blinks=[], fps=30,
                                                          loop_s=2.4)), encoding='utf-8')
    (tmp_path / 'loop-1.bin').write_bytes(bytes(range(64)))
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(commands)))
    monkeypatch.setattr(sys, 'stdout', _Out(log))
    result = bunny_loop_player.child_main(str(tmp_path))
    return result, log


@pytest.mark.skipif(sys.platform != 'win32', reason='the player is Windows only')
def test_failed_native_paint_does_not_acknowledge_handoff(monkeypatch, tmp_path):
    result, log = _run_player(monkeypatch, tmp_path, b'load 1\nshow %d 3 4 0.0\nhide\nquit\n' % OWNER, drawn=0)
    assert result == 0
    assert any(e[0] == 'user32.UpdateLayeredWindow' for e in log)
    assert ('stdout', 'shown') not in log


def _index(log, predicate, what):
    for index, entry in enumerate(log):
        if predicate(entry):
            return index
    raise AssertionError(f'{what} never happened: {log}')


@pytest.mark.skipif(sys.platform != 'win32', reason='the player is Windows only')
def test_the_players_window_is_never_animated_by_windows(monkeypatch, tmp_path):
    result, log = _run_player(monkeypatch, tmp_path, b'load 1\nshow %d 3 4 0.0\nhide\nquit\n' % OWNER)
    assert result == 0
    quiet = _index(log, lambda e: e[0] == 'dwmapi.DwmSetWindowAttribute' and e[1] == HWND and e[2] == 3,
                   'turning off Windows\' open/close animation (DWMWA_TRANSITIONS_FORCEDISABLED)')
    assert log[quiet][3]._obj.value == 1, 'the animation is turned off, not on'
    shown = _index(log, lambda e: e[0] == 'user32.ShowWindow' and e[1:] == (HWND, 4), 'showing her window')
    hidden = _index(log, lambda e: e[0] == 'user32.ShowWindow' and e[1:] == (HWND, 0), 'hiding her window')
    assert quiet < shown, 'turned off before her window is first shown: a fade-in there is the flicker'
    answered = _index(log, lambda e: e == ('stdout', 'shown'), 'answering "shown"')
    picture = _index(log, lambda e: e[0] == 'user32.UpdateLayeredWindow' and e[1] == HWND, 'putting up her picture')
    assert picture < shown < answered < hidden, 'her picture is up before "shown" lets the main window stop drawing her'


class _Away:
    """``BunnyAway`` as the widget sees it; it logs into the widget's own log."""

    def __init__(self, calls):
        self.calls = calls

    def begin(self, _mascot):
        self.calls.append('player up')
        return True

    def end(self):
        self.calls.append('player down')


def test_she_stops_drawing_only_after_the_player_is_up_and_draws_again_before_it_goes():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.design.bunny_mascot import BunnyMascot
    app = QApplication.instance() or QApplication([])
    mascot = BunnyMascot(None, height=120)
    mascot.reduced_motion = False
    mascot.show()
    app.processEvents()
    calls = []
    original = mascot.repaint

    def repaint(*args):
        calls.append('drawn away' if mascot.drawn_away else 'drawn here')   # repaint: on the screen now
        return original(*args)

    mascot.repaint = repaint
    mascot.away = _Away(calls)
    try:
        mascot.hold_still(True, 'loading')
        assert calls[0] == 'player up' and mascot.drawn_away
        assert calls[1:] == ['drawn away'], 'cleared here at once (repaint), only after the player is up'
        calls.clear()
        mascot.hold_still(False, 'loading')
        assert calls == ['drawn here', 'player down'], 'herself again here before the player\'s window goes'
        assert not mascot.drawn_away and not mascot.held_still
    finally:
        mascot.deleteLater()
        app.processEvents()
