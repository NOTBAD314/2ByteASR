"""Real-window check: 兔白 keeps moving while the GUI thread is busy loading (2026-12-04).

Puts the big 兔白 on a floating layer like the app's (``bunny_puck._Carrier``: frameless,
translucent tool window), lets ``BunnyAway`` draw her loop and start the ``--bunny-loop`` helper,
then asks her to stand still for a loading project and holds the GUI thread for ``--busy`` seconds
— pure Python work and one long call that never lets go of Python's lock, like the worst moments
of opening a project. A separate sampler process grabs her part of the screen ~30 times a second
the whole time and counts how many different pictures it saw and the longest stretch without one.
Run once with ``--off`` (``TWOBYTEASR_BUNNY_AWAY=0``) for the 2026-12-03 behaviour.

    python -X utf8 scripts/verify_bunny_loading_away_headed.py --output tmp/<new> [--off]
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SAMPLER = r'''
import ctypes, hashlib, json, sys, time
from ctypes import wintypes
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
x, y, w, h, seconds, out = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), float(sys.argv[5]), sys.argv[6]
user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
user.GetDC.restype = ctypes.c_void_p
gdi.CreateCompatibleDC.restype = ctypes.c_void_p; gdi.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi.CreateCompatibleBitmap.restype = ctypes.c_void_p; gdi.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
gdi.GetBitmapBits.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
screen = user.GetDC(None); memory = gdi.CreateCompatibleDC(screen)
bitmap = gdi.CreateCompatibleBitmap(screen, w, h); gdi.SelectObject(memory, bitmap)
buffer = (ctypes.c_ubyte * (w * h * 4))()
began = time.perf_counter(); seen = []; previous = None
print('ready', flush=True)
while time.perf_counter() - began < seconds:
    gdi.BitBlt(memory, 0, 0, w, h, screen, x, y, 0x00CC0020 | 0x40000000)
    gdi.GetBitmapBits(bitmap, len(buffer), buffer)
    digest = hashlib.md5(bytes(buffer)).hexdigest()
    now = time.perf_counter() - began
    if digest != previous:
        seen.append([round(now, 3), digest]); previous = digest
    time.sleep(0.03)
json.dump(seen, open(out, 'w'))
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--busy', type=float, default=3.0)
    parser.add_argument('--off', action='store_true', help='TWOBYTEASR_BUNNY_AWAY=0 (2026-12-03: she stands still)')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault('2BYTEASR_USER_DATA_ROOT', str(output / 'user-data'))
    if args.off:
        os.environ['TWOBYTEASR_BUNNY_AWAY'] = '0'
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    from twobyteasr.app import bunny_loop_player
    from twobyteasr.design.bunny_mascot import BunnyMascot

    def wait(condition, seconds=15):
        for _ in range(int(seconds * 50)):
            app.processEvents()
            if condition():
                return True
            QTest.qWait(20)
        return bool(condition())

    # A plain window under her, and her floating layer above it (as bunny_puck._Carrier).
    under = QWidget()
    under.setStyleSheet('background: #f4efe6;')
    under.setGeometry(200, 160, 760, 560)
    under.show()
    flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
    carrier = QWidget(under, flags | Qt.WindowType.WindowDoesNotAcceptFocus)
    carrier.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    carrier.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    carrier.setGeometry(under.geometry())
    mascot = BunnyMascot(carrier, height=150)
    mascot.reduced_motion = False                       # this machine may have Windows animations off
    mascot.move(420, 260)
    carrier.show()
    mascot.show()
    puck = type('Puck', (), {})()
    puck.carrier, puck.floating = carrier, True
    away = bunny_loop_player.BunnyAway(puck)
    mascot.away = away
    results = dict(off=args.off, enabled=bunny_loop_player.enabled())
    try:
        assert wait(lambda: mascot._layers() is not None), 'her layers never came'
        QTest.qWait(300)
        began = time.perf_counter()
        away.prepare(mascot)
        ready = wait(lambda: away.loop is not None and away.helper is not None and away.helper.ready(away.loop.key), 20)
        results['prepared_s'] = round(time.perf_counter() - began, 2)
        results['helper_ready'] = ready
        # Her part of the screen, in physical pixels.
        ratio = carrier.devicePixelRatioF()
        top_left = mascot.mapToGlobal(QPoint(0, 0))
        region = [round(top_left.x() * ratio), round(top_left.y() * ratio),
                  round(mascot.width() * ratio), round(mascot.height() * ratio)]
        seconds = args.busy + 2.0
        sampler = subprocess.Popen([sys.executable, '-c', SAMPLER, *map(str, region), str(seconds),
                                    str(output / 'samples.json')], stdout=subprocess.PIPE)
        sampler.stdout.readline()
        wait(lambda: False, .6)                          # she moves on her own first
        screen = app.primaryScreen()
        screen.grabWindow(0, *[round(v / ratio) for v in region]).save(str(output / 'before.png'))
        handed = time.perf_counter()
        mascot.hold_still(True, 'loading')
        results['begin_ms'] = round((time.perf_counter() - handed) * 1000, 1)
        results['drawn_away'] = mascot.drawn_away
        busy_from = time.perf_counter()
        # The busy GUI thread: Python work, then one call that holds Python's lock throughout.
        end = busy_from + args.busy * .5
        count = 0
        while time.perf_counter() < end:
            count += 1
        data = list(range(6_000_000, 0, -1))
        while time.perf_counter() < busy_from + args.busy:
            data.sort()
            data.reverse()
        busy_to = time.perf_counter()
        app.processEvents()
        screen.grabWindow(0, *[round(v / ratio) for v in region]).save(str(output / 'during-end.png'))
        mascot.hold_still(False, 'loading')
        app.processEvents()
        sampler.wait(15)
        samples = json.loads((output / 'samples.json').read_text())
        # Changes while the GUI thread was busy (sampler time is from its own start).
        sampler_start = handed - .6 - 0.05
        window = [s for s in samples if busy_from - sampler_start + .1 <= s[0] <= busy_to - sampler_start - .05]
        times = [s[0] for s in window]
        gaps = [b - a for a, b in zip(times, times[1:])]
        results['busy_s'] = round(busy_to - busy_from, 2)
        results['pictures_while_busy'] = len(window)
        results['distinct_while_busy'] = len({s[1] for s in window})
        results['longest_gap_s'] = round(max(gaps) if gaps else args.busy, 3)
        helper_window = None
        try:
            import ctypes
            ctypes.windll.user32.FindWindowW.restype = ctypes.c_void_p
            helper_window = ctypes.windll.user32.FindWindowW('2ByteASRBunnyLoop', None)
            results['helper_window_hidden_after'] = not bool(ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(helper_window))) if helper_window else None
        except Exception:  # noqa: BLE001
            pass
        results['back_drawn_here'] = not mascot.drawn_away and mascot._timer.isActive()
    finally:
        away.close()
        carrier.close()
        under.close()
        app.processEvents()
    (output / 'result.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if args.off:
        return 0 if results.get('distinct_while_busy', 0) <= 1 else 1
    ok = (results.get('drawn_away') and results.get('distinct_while_busy', 0) >= 20
          and results.get('longest_gap_s', 9) <= .25 and results.get('back_drawn_here'))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
