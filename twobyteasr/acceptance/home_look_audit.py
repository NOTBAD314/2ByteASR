"""Opt-in check of the home page in the real window (2026-12-20): sizes, states, themes.

Scenario ``home-look`` (source or frozen EXE), started by ``scripts/verify_theme_gallery_headed.py --scenario
home-look``. At every window size the frames must lie inside the page, stand on the same vertical lines and
leave no words cut; then the states of the AI block, the buttons' press and a dropped file are looked at.
The recommended sets, the model list under a card and the pairing book are walked through once per theme.
``TWOBYTEASR_HOME_LOOK`` (JSON: sizes, themes, zooms, only_looks) replaces the default set; the theme ``picture`` is made
from ``TWOBYTEASR_THEME_PICTURE`` and also looked at on 识别记录 and in 设置. Pictures are grabs of the visible
native window.
"""
import json
import os
import sys
import time
import traceback

SIZES = ((1280, 720), (1366, 768), (1640, 912), (1920, 1080), (2560, 1440), (1600, 900))


def start(window, output):
    from PySide6.QtCore import QObject, QPoint, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from ..app import ui_zoom
    from ..app.home_ai_widgets import AiCardView
    from ..app.home_paint import InkLabel
    from ..design.theme_manager import apply_theme, theme_key
    from ..diagnostics.build_identity import load_build_identity
    from ..providers import ai_connection_record as record

    app = QApplication.instance()
    wanted = json.loads(os.environ.get('TWOBYTEASR_HOME_LOOK') or '{}')

    class Audit(QObject):
        def __init__(self):
            super().__init__(window)
            self.result = {'passed': False, 'identity': load_build_identity().to_dict(), 'checks': [],
                           'pid': os.getpid(), 'executable': sys.executable}
            self.steps = self.run()
            self.wait_until = 0
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.tick)
            self.timer.start(60)

        def check(self, name, value, detail=None):
            self.result['checks'].append({'name': name, 'passed': bool(value), 'detail': detail})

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

        def finish(self):
            self.timer.stop()
            self.result['passed'] = (not self.result.get('error') and bool(self.result['checks'])
                                     and all(item['passed'] for item in self.result['checks']))
            self.result['gui_shutdown'] = True
            (output / 'result.json').write_text(json.dumps(self.result, ensure_ascii=False, indent=2), 'utf8')
            window.result_exit_code = 0 if self.result['passed'] else 1
            QTimer.singleShot(100, window.close)

        # ---- what a window must hold
        def place(self, widget):
            corner = widget.mapTo(window, QPoint(0, 0))
            return corner.x(), corner.y(), corner.x() + widget.width(), corner.y() + widget.height()

        def look(self, name):
            window.grab().save(str(output / f'{name}.png'))
            page = window.settings_scroll
            view = self.place(page.viewport())
            frames = window.home_frames
            bottoms = [self.place(frame)[3] for frame in frames]
            card, slot = self.place(window.studio_entry_card), self.place(window.home_settings_card)
            # Drawn down to 1280 x 720; a lower window scrolls, a narrower one leaves out words.
            roomy = ui_zoom.logical(window.width()) >= 1240 and ui_zoom.logical(window.height()) >= 700
            if roomy:
                self.check(f'{name}: everything is on the page', max(bottoms) <= view[3] + 1, [view, bottoms])
            self.check(f'{name}: the project card stands beside the frames', card[1] == slot[1] and (
                abs(card[3] - slot[3]) <= 1 or not roomy), [card, slot])
            lines = set()
            for part in (*window.recognition_plan.cards.values(), window.spoken_language_field, window.translation_field,
                         window.translation_style_field):
                left, _top, right, _bottom = self.place(part)
                lines.add((left, right))
            self.check(f'{name}: cards and fields share three columns', len(lines) == 3, sorted(lines))
            button = self.place(window.ai_settings_button)
            self.check(f'{name}: the AI button stands on the third column', (button[0], button[2]) in lines or not
                       window.ai_settings_button.isVisible(), [button, sorted(lines)])
            cut = [label.text() for label in window.findChildren(InkLabel)
                   if label.isVisible() and label.objectName() != 'mediaName' and label.shown().endswith('…')]
            if roomy:
                self.check(f'{name}: no words are cut', not cut, cut)
            inside = [(type(part).__name__, self.place(part)) for frame in frames for part in frame.findChildren(InkLabel)
                      if part.isVisible() and self.place(part)[3] > self.place(frame)[3]]
            self.check(f'{name}: words stay in their frames', not inside, inside)

        def ready_view(self):
            window.home_process_card.set_view(AiCardView(
                record.READY, service='DeepSeek', model='deepseek-flash', tested_at='12-06 15:28', auxiliary_ready=True))

        def own_picture(self):
            from pathlib import Path
            from ..design import picture_theme
            choice = picture_theme.take_picture(Path(os.environ['TWOBYTEASR_THEME_PICTURE']))
            picture_theme.save(choice)
            return picture_theme.register(choice)

        def settings_look(self, name):
            """The settings window runs its own loop: look at it from a timer and close it."""
            def look():
                dialog = next(widget for widget in app.allWidgets()
                              if widget.objectName() == 'applicationSettings' and widget.isVisible())
                dialog.grab().save(str(output / f'{name}.png'))
                dialog.reject()
            QTimer.singleShot(1800, look)
            window._open_application_settings()

        def pairings(self, name):
            """推荐搭配: one click, a changed model, its list, the review switch, the book and a set of one's own."""
            from ..app.pairing_book import PairingBook
            desk, cards, left = window.pairing, window.recognition_plan.cards, Qt.MouseButton.LeftButton
            window._remind_plan_api_key = lambda _plan: None
            for key in ('japanese', 'quality'):
                QTest.mouseClick(window.plan_controls.chip('plan', key), left)
                yield .4
                self.check(f'{name}: {key} is in use after one click', desk.base() == ('plan', key) and not desk.changed(),
                           [desk.base(), desk.changed()])
            for role, card in cards.items():
                QTest.mouseClick(card, left, pos=QPoint(40, card.height() // 2))
                yield .4
                popup = desk._popup
                popup.grab().save(str(output / f'{name}-list-{role}.png'))
                inside = popup.screen().availableGeometry().contains(popup.frameGeometry())
                self.check(f'{name}: the {role} list opens on the screen', popup.isVisible() and inside and popup.rows,
                           [popup.geometry().getRect(), len(popup.rows)])
                if role == 'primary':
                    QTest.mouseClick(next(row for row in popup.rows if row.value == 'cloud:mai'), left)
                else:
                    popup.hide()
                yield .3
            self.check(f'{name}: one model is counted as changed', desk.changed() == ('primary',), desk.changed())
            cards['review'].switch.click()
            yield .4
            window.grab().save(str(output / f'{name}-changed.png'))
            self.check(f'{name}: the review is off', desk.models().review == 'off' and cards['review'].off)
            cards['review'].switch.click()
            cards['primary'].undo.click()
            yield .4
            self.check(f'{name}: everything is put back', desk.base() == ('plan', 'quality') and not desk.changed(),
                       [desk.base(), desk.changed()])
            QTest.mouseClick(window.plan_controls.book, left)
            yield 1.2
            book = window.findChild(PairingBook)
            window.grab().save(str(output / f'{name}-book.png'))
            QTest.mouseClick(book.row('english').cells['review'], left)
            yield .4
            QTest.mouseClick(next(row for row in book._popup.rows if row.value == 'local'), left)
            yield .6
            mine = [row for row in book.rows if row.own]
            self.check(f"{name}: a changed cell became a set of one's own", len(mine) == 1 and desk.base() == ('plan', 'quality'),
                       [[row.name for row in mine], desk.base()])
            window.grab().save(str(output / f'{name}-book-mine.png'))
            for row in mine:
                desk.delete_mine(row.key)
            book.close_book()
            yield .6

        def run(self):
            yield 2.0
            window.show()
            catalog = [str(row['id']) for row in window.legacy.glossary_catalog() if row.get('id')]
            if catalog:
                window.home_content.use(catalog[0], window.home_content._catalog[catalog[0]])
            self.ready_view()
            window._sync_translation_lock(True)
            window.subtitle_output.setCurrentIndex(window.subtitle_output.findData('bilingual'))
            self.ready_view()
            zooms = wanted.get('zooms') or [100]
            sizes = wanted.get('sizes') or SIZES
            for theme in wanted.get('themes') or [theme_key()]:
                name = theme
                if theme == 'picture':
                    theme = self.own_picture()
                if theme != theme_key():
                    apply_theme(theme, app)
                    yield .4
                for zoom in zooms:
                    if zoom != ui_zoom.zoom_percent():
                        ui_zoom.install(app, window).request(zoom)
                        yield 1.2
                    for width, height in sizes:
                        window.resize(width, height)
                        yield .5
                        self.ready_view()
                        yield .15
                        shown = window.width(), window.height()
                        self.look(f'{name}-{shown[0]}x{shown[1]}' + (f'-zoom{zoom}' if zoom != 100 else ''))
                if name == 'picture':
                    window._open_recognition_history()
                    yield 1.6
                    window.grab().save(str(output / 'picture-records.png'))
                    self.settings_look('picture-settings')
                    window._return_to_settings()
                    yield .8
            if wanted.get('only_looks'):
                return
            window.resize(1640, 912)
            yield .4
            yield from self.pairings(theme_key())
            yield .5
            # ---- the AI block's states
            tile = window.home_process_card
            for name, view in (('no-key', AiCardView(record.NO_KEY)), ('failed', AiCardView(record.FAILED, configured=True)),
                               ('untested', AiCardView(record.UNTESTED, configured=True))):
                tile.set_view(view)
                yield .2
                window.grab().save(str(output / f'ai-{name}.png'))
                self.check(f'AI {name}: it says what to press', tile.connect_button.isVisible() or tile.test_button.isVisible(),
                           [tile.connect_button.isVisible(), tile.test_button.isVisible()])
            self.ready_view()
            # ---- the press: down at once, up again after a moment
            button = window.home_task_settings_button
            QTest.mousePress(button, Qt.MouseButton.LeftButton)
            self.check('a pressed button is down at once', button._travel > 0.5, button._travel)
            yield .12
            self.check('and all the way while it is held', button._travel == 1.0, button._travel)
            button.grab().save(str(output / 'pressed.png'))
            button.setDown(False)
            button.released.emit()
            yield .5
            self.check('then it comes back', button._travel == 0.0, button._travel)
            # ---- a file in the bar
            sample = output / '双人实况 第 12 期 正片录像.mp4'
            sample.write_bytes(b'0')
            before = self.place(window.media_frame)
            window.import_media([str(sample)])
            yield .6
            self.check('the material bar keeps its place and height', self.place(window.media_frame) == before,
                       [before, self.place(window.media_frame)])
            window.grab().save(str(output / 'loaded.png'))
            window._clear_media_paths()
            yield .3

    window._home_look_audit = Audit()
