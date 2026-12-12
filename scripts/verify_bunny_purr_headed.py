"""Real-window check of 兔白's purr, sound styles and new pointer games (2026-12-11).

A normal MainWindow on a private Windows desktop with isolated data and no network. 兔白 is shown
folded; an injected pointer (her errands read it, the real mouse is never moved) strokes her as she lies
on her back: she lies still purring, and her own audio process must receive purr breaths on the 'purr'
channel in the chosen style, then a fade once the stroking stops (she peeks: more?). A click on her tummy
kicks. Real mouse events sent to her widget: press-and-hold hugs, a double click twirls. Pointer paths
fed to her watch: round and round her (dizzy), creeping to her face (shy), resting at her nose (sniff).
The sound style switched to 小猫 reaches the audio process. Finally the settings page shows 「兔白声音风格」
next to her personality. Screenshots of each moment are saved next to result.json.

usage: python -X utf8 scripts/verify_bunny_purr_headed.py --output tmp/<fresh folder>
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def child(output: Path) -> int:
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(output / 'profile')
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
    from PySide6.QtGui import QMouseEvent, QPainter
    from PySide6.QtWidgets import QApplication
    import subtitle_core as legacy
    from twobyteasr.app.ui import MainWindow, _app_font, _register_bundled_fonts
    from twobyteasr.app import bunny_chat, bunny_errands, bunny_permissions
    from twobyteasr.app.tour_mascot import set_voice_enabled
    app = QApplication.instance() or QApplication([])
    _register_bundled_fonts()
    app.setFont(_app_font())
    set_voice_enabled(True)
    checks, notes, receipts = [], {}, []
    loop_done = {'code': None}
    from twobyteasr.diagnostics import editor_diagnostics
    original_record, began = editor_diagnostics.record, time.monotonic()

    def record(name, **values):
        if name.startswith('bunny.audio') and values.get('result') not in ('pcm_queued', 'faded'):
            notes.setdefault('audio_log', []).append((round(time.monotonic() - began, 2), name, values))
        return original_record(name, **values)
    editor_diagnostics.record = record

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))

    def shot(name, widget=None):
        if widget is not None:
            widget.grab().save(str(output / f'{name}.png'))
            return
        base = win.grab()
        painter = QPainter(base)
        origin = win.mapToGlobal(QPoint(0, 0))
        for top in QApplication.topLevelWidgets():
            if top is win or not top.isVisible() or top.width() < 2:
                continue
            painter.drawPixmap(top.mapToGlobal(QPoint(0, 0)) - origin, top.grab())
        painter.end()
        base.save(str(output / f'{name}.png'))

    def bunny_shot(name):
        """Her own window, a little larger than her (she floats above the main window)."""
        chat = win._bunny_chat
        shot(name, chat.puck.carrier if chat.puck.carrier.isWindow() else None)

    win = MainWindow([], legacy, object(), None)
    win.resize(1440, 900)
    win.show()
    pointer = {'at': None}

    def audio():
        chat = getattr(win, '_bunny_chat', None)
        return getattr(getattr(chat, 'voice', None), '_audio', None)

    def collect():
        """Every receipt her audio process sends (TWOBYTEASR_BUNNY_ENTRY_AUDIT: one per packet)."""
        live = audio()
        if live is not None:
            for key in ('last_pcm', 'last_fade'):
                status = getattr(live, key, None)
                if status is not None and (not receipts or receipts[-1] is not status) and status not in receipts:
                    receipts.append(status)
        QTimer.singleShot(15, collect)
    QTimer.singleShot(0, collect)

    def mouse(mascot, kind, local):
        held = kind != QEvent.Type.MouseButtonRelease
        button = Qt.MouseButton.LeftButton if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton
        return QMouseEvent(kind, QPointF(local), QPointF(mascot.mapToGlobal(local.toPoint())), button,
                           Qt.MouseButton.LeftButton if held else Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier)

    def since(mark, **match):
        return [r for r in receipts[mark:] if all(r.get(k) == v for k, v in match.items())]

    def script():
        yield 2.5
        chat = bunny_chat.show_bunny(win)
        yield (102, lambda: chat.mascot is not None and chat.mascot._layers() is not None)
        if not chat.collapsed:
            chat.collapse('user')
        yield (105, lambda: chat.collapsed and chat.puck is not None and chat.puck.mode == 'rest')
        yield 1.0
        errands, mascot, puck = chat.errands, chat.mascot, chat.puck
        errands._watcher.stop()
        errands._check.stop()
        errands.input_at = time.monotonic() - 60
        mascot.reduced_motion = False
        errands._cursor_point = lambda: QPointF(pointer['at'])
        voice = chat.voice
        from PySide6.QtGui import QGuiApplication
        notes['voice_before'] = dict(enabled=voice.enabled, platform=QGuiApplication.platformName())
        voice.warm_up()
        started = time.monotonic()
        while audio().device_status is None and time.monotonic() - started < 20:
            yield 0.1
        live = audio()
        notes['voice_after'] = dict(process=live._process is not None, failed=live._failed,
                                    state=str(live._process.state()) if live._process is not None else None,
                                    device=live.device_status)
        check('her audio process started on this desktop', (live.device_status or {}).get('result') == 'started',
              notes['voice_after'])
        timeline, t0 = notes.setdefault('timeline', []), time.monotonic()

        def sample():
            step = errands._step
            here = (mascot.current_move, getattr(step, 'state', type(step).__name__ if step is not None else ''))
            if not timeline or tuple(timeline[-1][1:]) != here:
                timeline.append((round(time.monotonic() - t0, 2), *here))
            if loop_done['code'] is None:
                QTimer.singleShot(20, sample)
        sample()

        # ---- on her back: stroke → purr, stop → fade and peek, click → kick
        bunny_errands.BELLY_LOOPS = (3, 3)
        centre = puck.window_point(bunny_errands.BELLY_CENTRE)
        pointer['at'] = QPointF(centre)
        mark = len(receipts)
        check('she lies down', errands.start('belly_up', False))
        yield (126, lambda: isinstance(errands._step, bunny_errands.BellyUp))
        stroke_from = time.monotonic()
        stroke_until = stroke_from + 5.0

        def stroking():
            # a hand rubbing to and fro over her tummy: 36 px each way, 0.7 s a round (peak ~320 px/s)
            t = time.monotonic() - stroke_from
            pointer['at'] = QPointF(centre.x() + 36 * math.sin(2 * math.pi * t / 0.7), centre.y())
            return time.monotonic() > stroke_until
        yield 0.05
        gaps, last = [], time.monotonic()
        while not stroking():
            gaps.append(time.monotonic() - last)
            last = time.monotonic()
            if mascot.current_move == 'belly_purr' and 'purring' not in notes:
                notes['purring'] = True
            yield 0.01
            if time.monotonic() > stroke_until - 2.5 and 'shot_purr' not in notes:
                notes['shot_purr'] = True
                bunny_shot('01-belly-purr')
        notes['stroke_gap_max_s'] = round(max(gaps), 3)
        check('stroked on her back she lies still and purrs', mascot.current_move == 'belly_purr', mascot.current_move)
        purrs = since(mark, channel='purr')
        notes['purr_receipts'] = [(r.get('effect'), r.get('style'), r.get('pcm_bytes')) for r in purrs]
        check('her audio process got purr breaths on the purr channel', len(purrs) >= 3
              and all(r.get('effect', '').startswith('purr') for r in purrs), notes['purr_receipts'])
        check('a deep purr after four seconds', any(r.get('effect') == 'purr_deep' for r in purrs), notes['purr_receipts'])
        check('no giggle for a belly rub', not since(mark, effect='giggle'))
        fade_mark = len(receipts)
        yield (150, lambda: mascot.current_move == 'belly_peek')
        yield 0.5
        bunny_shot('02-belly-peek-more')
        check('the hand stopped: the purr faded in her audio process', since(fade_mark, result='faded', channel='purr'),
              receipts[fade_mark:])
        check('…and she asks for more', since(fade_mark, effect='more'), receipts[fade_mark:])
        yield (156, lambda: mascot.current_move == 'belly_up')
        kick_mark = len(receipts)
        errands.touched('body')
        yield 0.15
        bunny_shot('03-belly-kick')
        check('a click on her tummy: a kick', mascot.current_move == 'belly_kick' and since(kick_mark, effect='kick'),
              [mascot.current_move, receipts[kick_mark:]])
        yield (163, lambda: not errands.busy())
        yield 1.0

        # ---- hug and twirl with real mouse events on her widget
        yield (167, lambda: puck.mode == 'rest')
        body = mascot.rig_to_widget(458, 470)
        hug_mark = len(receipts)
        app.sendEvent(mascot, mouse(mascot, QEvent.Type.MouseButtonPress, body))
        yield (171, lambda: mascot.current_move == 'hug')
        yield 1.2
        bunny_shot('04-hug')
        check('pressed and held: she hugs and purrs', since(hug_mark, effect='hug') and since(hug_mark, channel='purr'),
              receipts[hug_mark:])
        app.sendEvent(mascot, mouse(mascot, QEvent.Type.MouseButtonRelease, body))
        yield 0.2
        check('letting go of the hug does not open her card', chat.collapsed and mascot.current_move != 'hug')
        yield 1.0
        twirl_mark = len(receipts)
        app.sendEvent(mascot, mouse(mascot, QEvent.Type.MouseButtonDblClick, body))
        app.sendEvent(mascot, mouse(mascot, QEvent.Type.MouseButtonRelease, body))
        yield 0.3
        bunny_shot('05-twirl')
        check('a double click: she twirls with a jingle', mascot.current_move == 'twirl' and since(twirl_mark, effect='spin'),
              [mascot.current_move, receipts[twirl_mark:]])
        yield 1.0
        if not chat.collapsed:
            chat.collapse('user')
        yield (190, lambda: chat.collapsed and puck.mode == 'rest' and not errands.busy())
        yield 0.8

        # ---- pointer games fed to her watch
        def fresh():
            errands.input_at = errands.game_at = errands.pounce_at = -1e9
            errands._trail.clear()
        h = mascot.mascot_height
        middle = QPointF(errands._drawn(puck.pos).center())
        fresh()
        now = time.monotonic()
        for i in range(101):
            a = i / 100 * 4.4 * math.pi
            errands._trail.add(middle.x() + h * math.cos(a), middle.y() + h * math.sin(a), now - 3.5 + i * .035)
        check('round and round her: dizzy', errands._pointer_games(middle, 300.0, now) and mascot.current_move == 'dizzy')
        yield 0.6
        bunny_shot('06-dizzy')
        yield (207, lambda: not errands.busy())
        yield 0.5
        bunny_errands.SHY_CHANCE = 1.0
        nose = puck.window_point(bunny_errands.NOSE)
        fresh()
        now = time.monotonic()
        for i in range(40):
            errands._trail.add(nose.x() + h * (1 - .8 * i / 39), nose.y(), now - 1.3 + i * 1.3 / 39)
        check('creeping to her face: shy', errands._pointer_games(QPointF(nose.x() + .2 * h, nose.y()), 60.0, now)
              and mascot.current_move == 'shy')
        yield 0.8
        bunny_shot('07-shy')
        yield (219, lambda: not errands.busy())
        yield 0.5
        fresh()
        at = QPointF(nose.x() + 3, nose.y())
        now = time.monotonic()
        errands._pointer_games(at, 0.0, now)
        check('resting at her nose: a sniff', errands._pointer_games(at, 0.0, now + .7) and mascot.current_move == 'sniff')
        yield 0.5
        bunny_shot('08-sniff')
        yield (228, lambda: not errands.busy())

        # ---- the cat style reaches her audio process
        bunny_permissions.save({'sound_style': 'cat'})
        cat_mark = len(receipts)
        chat.sfx.play('pat', variant=1)
        yield (234, lambda: since(cat_mark, effect='pat'))
        check('小猫: her audio process makes the cat sounds', since(cat_mark, effect='pat', style='cat'), receipts[cat_mark:])
        bunny_permissions.save({'sound_style': 'bunny'})

        # ---- the setting
        from twobyteasr.app import application_settings_ui
        dialog = application_settings_ui.ApplicationSettingsDialog(
            win, {}, output / 'projects', browse=lambda *a: None, clear_recent=lambda: None, reset_layout=lambda: None)
        dialog.show()
        labels = [dialog.navigation.item(i).text() for i in range(dialog.navigation.count())]
        dialog.navigation.setCurrentRow(labels.index('兔白权限'))
        yield 0.6
        combo = dialog.bunny_sound_style
        area = combo
        while area is not None and not hasattr(area, 'ensureWidgetVisible'):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(combo, 40, 120)
        yield 0.4
        check('the settings show 「兔白声音风格」 next to her personality', combo.isVisible()
              and [combo.itemData(i) for i in range(combo.count())] == ['bunny', 'cat', 'quiet'])
        shot('09-settings-sound-style', dialog)
        dialog._input_baseline = dict(dialog._input_values())
        dialog.reject()
        notes['receipts'] = len(receipts)
        notes['device_at_end'] = audio().device_status
        loop_done['code'] = 0 if all(c['passed'] for c in checks) else 1

    steps = script()

    def drive():
        if loop_done['code'] is not None:
            return
        try:
            wanted = next(steps)
        except StopIteration:
            return
        except Exception as exc:  # noqa: BLE001
            import traceback
            notes['error'] = traceback.format_exc()
            check(f'no error ({exc})', False)
            loop_done['code'] = 1
            return
        label = ''
        if isinstance(wanted, tuple):
            label, wanted = wanted
        if callable(wanted):
            deadline = time.monotonic() + 25

            def wait():
                if wanted():
                    QTimer.singleShot(20, drive)
                elif time.monotonic() > deadline:
                    check(f'bounded wait (line {label})', False, notes.get('state'))
                    loop_done['code'] = 1
                else:
                    QTimer.singleShot(30, wait)
            QTimer.singleShot(0, wait)
        else:
            QTimer.singleShot(int(float(wanted) * 1000), drive)

    QTimer.singleShot(0, drive)
    deadline = time.monotonic() + 170
    while loop_done['code'] is None and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.005)
    result = dict(passed=loop_done['code'] == 0, checks=checks, notes=notes)
    (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    win.close()
    return 0 if result['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'tmp') and not output.is_relative_to(ROOT.parents[1] / 'tmp'):
        parser.error('output must stay inside a tmp folder')
    if args.child:
        code = child(output)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    output.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM='windows', TWOBYTEASR_TEST_ROOT=str(output / 'profile'),
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_BUNNY_ENTRY_AUDIT='1', HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', PYTHONUTF8='1')
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--output', str(output)],
                          cwd=ROOT, env=env, output=output / 'process', timeout=240)
    print(json.dumps(dict(exit_code=code, result=json.loads((output / 'result.json').read_text('utf-8'))
                          if (output / 'result.json').exists() else None), ensure_ascii=False, indent=1))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
