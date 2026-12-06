"""2026-12-04 user feedback: the window hidden behind others after starting, the muddy blurred
cover behind the opening card, and the word 「Impact」 before ten effect names."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication


def test_startup_lifts_a_window_left_behind_once(monkeypatch):
    from twobyteasr.app import startup_window as module
    app = QApplication.instance() or QApplication([])
    calls = []
    user32 = SimpleNamespace(SetWindowPos=lambda *args: calls.append(('pos', args[1].value)),
                             SetForegroundWindow=lambda hwnd: calls.append(('fg',)) or 0)
    monkeypatch.setattr(module, 'ctypes', SimpleNamespace(windll=SimpleNamespace(user32=user32)))
    monkeypatch.setattr(module.os, 'name', 'nt')
    monkeypatch.setattr(module.QGuiApplication, 'platformName', staticmethod(lambda: 'windows'))
    state = dict(hwnd=42, visible=True, minimized=False, native_minimized=False, native_owner=None,
                 native_foreground=False)
    monkeypatch.setattr(module, 'window_state', lambda window: dict(state))
    monkeypatch.setattr(module, 'trace', lambda *args, **kwargs: None)
    owner = SimpleNamespace()
    lifter = SimpleNamespace(phase=module.StartupPhase.RUNNING, window=owner)
    module.StartupWindow._lift_if_behind(lifter)
    assert [call[0] for call in calls] == ['pos', 'pos', 'fg']
    wrap = 1 << (8 * __import__('ctypes').sizeof(__import__('ctypes').c_void_p))
    # HWND_TOPMOST (-1) on, then HWND_NOTOPMOST (-2): lifted, not pinned on top.
    assert calls[0][1] % wrap == wrap - 1 and calls[1][1] % wrap == wrap - 2
    module.StartupWindow._lift_if_behind(lifter)              # only once
    assert len(calls) == 3
    # A window in front, or one the user minimized, is left alone.
    for change in (dict(native_foreground=True), dict(minimized=True), dict(native_minimized=True)):
        calls.clear()
        state.update({'native_foreground': False, 'minimized': False, 'native_minimized': False, **change})
        module.StartupWindow._lift_if_behind(SimpleNamespace(phase=module.StartupPhase.RUNNING, window=owner))
        assert not calls, change
    assert app is not None


def test_opening_backdrop_is_soft_corner_light_with_a_clean_middle():
    from twobyteasr.design.soft_blur import ambient_glow
    app = QApplication.instance() or QApplication([])
    cover = QImage(640, 360, QImage.Format.Format_RGB32)
    cover.fill(QColor('#2f8f3a'))
    for x in range(320, 640):                          # a sharp edge in the cover
        for y in range(360):
            cover.setPixelColor(x, y, QColor('#c03030'))
    glow = ambient_glow(cover, '#faf7f1').toImage()
    assert glow.size().width() == 640
    middle = glow.pixelColor(320, 180)
    corner = glow.pixelColor(2, 2)
    assert middle.alpha() < corner.alpha()             # the card's area stays the theme's own colour
    # No picture detail: across the cover's hard edge the light changes only gently.
    left, right = glow.pixelColor(310, 20), glow.pixelColor(330, 20)
    assert abs(left.red() - right.red()) < 40 and abs(left.alpha() - right.alpha()) < 40
    # Light themes get pastel light (eased toward the background), not the raw colour.
    assert corner.green() > 140 and corner.red() > 120
    assert app is not None


def test_impact_word_is_gone_from_names_but_still_found():
    from twobyteasr.playback.video_effects_catalog import CATALOG, resolve, search
    impact = [preset for key, preset in CATALOG.items() if key.startswith('impact_')]
    assert len(impact) == 10
    assert all(not preset.title.startswith('Impact') for preset in impact)
    assert CATALOG['impact_push'].title == 'Push 推镜'
    assert resolve('Film Impact Push', 'transition').id == 'impact_push'
    assert search('Impact Dissolve')[0].id == 'impact_dissolve'
