"""Opt-in theme picker and palette check in the real window (2026-10-14).

Also embedded in the frozen EXE (scenario ``theme-gallery``): opens 应用设置 →
外观 → 换主题, clicks cards (each changes the app at once and stays after
closing), opens it again (the chosen card must be scrolled into view), tries
the user's own picture (``TWOBYTEASR_THEME_PICTURE``), then shows every theme on
the home page and in Studio. Pixels are grabs of the visible native window.
"""
import json
import os
import sys
import time
import traceback


def start(window, output):
    from PySide6.QtCore import QObject, QTimer, Qt
    from PySide6.QtGui import QPalette
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    from ..diagnostics.build_identity import load_build_identity
    from ..design.theme_manager import apply_theme, theme_key
    from ..design.ui_theme import DEFAULT_THEME_KEY, THEME_ORDER, THEMES

    app = QApplication.instance()

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.result = {'passed': False, 'identity': load_build_identity().to_dict(), 'checks': [],
                           'pid': os.getpid(), 'executable': sys.executable, 'apply_ms': {}, 'click_ms': {}}
            self.steps = self.run()
            self.wait_until = 0
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(80)

        def check(self, name, value, detail=None):
            self.result['checks'].append({'name': name, 'passed': bool(value), 'detail': detail})
            if not value:
                raise AssertionError(name)

        def tick(self):
            if time.monotonic() < self.wait_until:
                return
            try:
                self.wait_until = time.monotonic() + next(self.steps)
            except StopIteration:
                self.finish()
            except Exception:
                self.result['error'] = traceback.format_exc()
                self.finish()

        def window_color(self):
            return app.palette().color(QPalette.ColorRole.Window).name()

        def picker(self, drive):
            """设置 → 外观 → 换主题, for real, and run ``drive(picker, state)`` inside the two modal loops."""
            state = {}

            def visible(name):
                return next(w for w in app.topLevelWidgets() if w.objectName() == name and w.isVisible())

            def inside():
                try:
                    for _ in range(6):
                        app.processEvents()
                    drive(visible('themePicker'), state)
                except Exception:
                    state['error'] = traceback.format_exc()
                finally:
                    for name in ('themePicker', 'applicationSettings'):
                        for item in app.topLevelWidgets():
                            if item.objectName() == name and item.isVisible():
                                item.done(0)

            def go():
                try:
                    dialog = visible('applicationSettings')
                    dialog.ensure_section('外观')
                    page = next(i for i in range(dialog.pages.count()) if dialog.pages.widget(i).isAncestorOf(dialog.theme_now))
                    dialog.navigation.setCurrentRow(page)
                    for _ in range(5):
                        app.processEvents()
                    dialog.grab().save(str(output / 'settings-appearance.png'))
                    QTimer.singleShot(700, inside)
                    QTest.mouseClick(dialog.theme_now.button, Qt.MouseButton.LeftButton)
                except Exception:
                    state['error'] = traceback.format_exc()
                    for item in app.topLevelWidgets():
                        if isinstance(item, QDialog) and item.isVisible():
                            item.done(0)

            # The modal dialogs run nested loops; pause the step timer meanwhile.
            self.timer.stop()
            QTimer.singleShot(900, go)
            try:
                window._open_application_settings()
            finally:
                self.timer.start(80)
            if state.get('error'):
                raise AssertionError(state['error'])
            return state

        def settle(self, seconds=0.5):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()

        def run(self):
            yield 1.5
            self.check('fresh profile starts on the default theme', theme_key() == DEFAULT_THEME_KEY, theme_key())

            def click_cards(picker, state):
                gallery = picker.gallery
                state['count'] = gallery.count()
                state['start'] = gallery.currentData()
                state['clicks'] = []
                for key in ('bunny_night', 'matcha', 'obsidian'):
                    begin = time.monotonic()
                    QTest.mouseClick(gallery.card(key), Qt.MouseButton.LeftButton)
                    while theme_key() != key and time.monotonic() - begin < 4:
                        app.processEvents()
                    took = self.result['click_ms'][key] = round((time.monotonic() - begin) * 1000)
                    self.settle()
                    state['clicks'].append(dict(key=key, applied=theme_key(), window=self.window_color(), ms=took))
                    picker.grab().save(str(output / f'picker-{key}.png'))

            state = self.picker(click_cards)
            yield 0.8
            self.check('the window lists every theme', state['count'] == len(THEMES), state['count'])
            self.check('it starts on the theme in use', state['start'] == DEFAULT_THEME_KEY, state['start'])
            for item in state['clicks']:
                self.check(f"a click changes to {item['key']} at once",
                           item['applied'] == item['key'] and item['window'] == THEMES[item['key']].app_background, item)
            from PySide6.QtCore import QSettings
            stored = QSettings('2ByteASR', '2ByteASR').value('appearance/theme')
            self.check('closing keeps the chosen theme', theme_key() == 'obsidian' and stored == 'obsidian', stored)
            left = [(type(w).__name__, w.objectName(), w.isVisible()) for w in app.topLevelWidgets()
                    if w.objectName() in ('applicationSettings', 'themePicker')]
            # The settings window is kept for the next opening; the picker is not.
            self.check('the picker is released, the settings window waits',
                       left in ([], [('ApplicationSettingsDialog', 'applicationSettings', False)]), left)

            def reopen(picker, state):
                card = picker.gallery.card(picker.gallery.currentData())
                state['current'] = picker.gallery.currentData()
                state['visible'] = not card.visibleRegion().isEmpty()

            state = self.picker(reopen)
            yield 0.6
            self.check('opened again it shows the theme in use', state['current'] == 'obsidian', state['current'])
            self.check('chosen card is scrolled into view', state['visible'])

            picture = os.environ.get('TWOBYTEASR_THEME_PICTURE', '')
            if picture:
                def own_picture(picker, state):
                    picker.panel.take(picture)
                    self.settle(1.2)
                    state['key'] = theme_key()
                    picker.grab().save(str(output / 'picker-picture.png'))

                state = self.picker(own_picture)
                yield 1.0
                self.check('the own picture is a theme', state['key'].startswith('photo-') and theme_key() == state['key'], state)
                window.grab().save(str(output / 'home-picture.png'))

            project = os.environ.get('TWOBYTEASR_STARTUP_PROJECT', '')
            studio_ready = {'done': False}
            if project:
                window.open_studio_project(project, mode='edit', source='startup_audit',
                                           on_ready=lambda *a, **k: studio_ready.__setitem__('done', True))
                deadline = time.monotonic() + 60
                while not studio_ready['done'] and time.monotonic() < deadline:
                    yield 0.3
            for key in THEME_ORDER:
                started = time.perf_counter()
                apply_theme(key, app)
                self.result['apply_ms'][key] = round((time.perf_counter() - started) * 1000, 1)
                window._return_to_settings()
                yield 0.6
                self.check(f'{key}: palette applied', self.window_color() == THEMES[key].app_background,
                           self.window_color())
                window.grab().save(str(output / f'home-{key}.png'))
                page = getattr(window, '_studio_page_instance', None)
                if page is not None and studio_ready['done']:
                    window._switch_page(page)
                    yield 0.8
                    window.grab().save(str(output / f'studio-{key}.png'))
            apply_theme(DEFAULT_THEME_KEY, app)
            yield 0.4

        def finish(self):
            self.timer.stop()
            self.result['passed'] = 'error' not in self.result
            self.result['gui_shutdown'] = True
            (output / 'result.json').write_text(json.dumps(self.result, ensure_ascii=False, indent=2), 'utf-8')
            window.result_exit_code = 0 if self.result['passed'] else 1
            QTimer.singleShot(100, window.close)

    window._theme_gallery_audit = Audit()
