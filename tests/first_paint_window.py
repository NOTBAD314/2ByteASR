"""The main window for the first-paint tests (2026-12-21): what a page shows in the first frame
the user sees, against everything it shows after it."""
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QApplication, QComboBox, QLabel, QLineEdit, QProgressBar, QWidget,
)

import subtitle_core as legacy

ROOT = Path(__file__).resolve().parents[1]


def large_screen():
    """Qt's offscreen screen is 800 x 800 and the main window keeps to it. Only before the
    application exists; the test files import this module first."""
    if QApplication.instance() is not None or os.environ.get('QT_QPA_PLATFORM', 'offscreen') != 'offscreen':
        return
    path = Path(os.environ['TWOBYTEASR_TEST_ROOT']) / 'screens.json'
    path.write_text(json.dumps({'screens': [dict(name='test', x=0, y=0, width=1920, height=1080, logicalDpi=96,
                                                 logicalBaseDpi=96, dpr=1)]}), 'utf8')
    try:
        name = os.path.relpath(path)
    except ValueError:                         # another drive, or the checkout's drive is a network share
        name = str(path)
    if ':' not in name:                        # the option's value ends at a colon
        os.environ['QT_QPA_PLATFORM'] = 'offscreen:configfile=' + name.replace(os.sep, '/')


large_screen()
INSTALLED = ('moss', 'firered_vad', 'firered_aed', 'speaker_embedding', 'qwen_asr', 'sensevoice')


def _value(widget):
    if isinstance(widget, QLabel):
        return widget.text()
    if isinstance(widget, QAbstractButton):
        return f'{widget.text()}|{widget.isEnabled()}|{widget.isChecked()}'
    if isinstance(widget, QProgressBar):
        return f'{widget.value()}/{widget.maximum()}'
    if isinstance(widget, QComboBox):
        return widget.currentText()
    if isinstance(widget, QLineEdit):
        return widget.text()
    if isinstance(widget, QAbstractItemView):
        return f'{widget.model().rowCount() if widget.model() else 0} rows'
    return ''


def snapshot(page):
    """{id: (name, value, rectangle)} of every widget that can be seen on ``page``."""
    found = {}

    def visit(parent, clip):
        for child in parent.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if child.isHidden() or child.isWindow():
                continue
            rect = QRect(child.mapTo(page, QPoint()), child.size())
            seen = rect.intersected(clip)
            if seen.isEmpty():
                continue
            # The list's host is taller than the page; how far it goes on below is not seen.
            found[id(child)] = (f'{type(child).__name__}#{child.objectName()}', _value(child),
                                (rect.x(), rect.y(), rect.width(), seen.height()))
            visit(child, seen)
    visit(page, page.rect())
    return found


def differences(before, after):
    result = []
    for key in before.keys() | after.keys():
        old, new = before.get(key), after.get(key)
        if old != new:
            name = (old or new)[0]
            result.append((name, old and old[1:], new and new[1:]))
    return sorted(result, key=str)


class Frames(QObject):
    """The page at every paint: ``first`` is the picture the page switch moves in."""

    def __init__(self, monkeypatch):
        super().__init__()
        from twobyteasr.design import transitions
        self.page, self.first, self.frames, self.busy = None, None, [], False
        begin = transitions.PageHold._begin_fade

        def begin_fade(hold):
            if self.page is not None and self.first is None:
                self.first = snapshot(self.page)
                self.frames.clear()          # painted under the old page's picture: not seen
            begin(hold)
        monkeypatch.setattr(transitions.PageHold, '_begin_fade', begin_fade)
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if (event.type() == QEvent.Type.Paint and self.page is not None and not self.busy
                and isinstance(watched, QWidget) and (watched is self.page or self.page.isAncestorOf(watched))):
            self.busy = True
            try:
                self.frames.append(snapshot(self.page))
            finally:
                self.busy = False
        return False

    def visit(self, page, action, seconds=1.4):
        """Everything seen on ``page`` after ``action``, the first visible frame first."""
        self.page, self.first = page, None
        self.frames.clear()
        action()
        held = self.first is not None or _holding(page)
        spin(seconds)
        self.page = None
        seen = list(self.frames) + [snapshot(page)]
        assert self.first is not None or not held
        return ([self.first] if self.first is not None else []) + seen


def _holding(page):
    from twobyteasr.design.transitions import is_held
    return is_held(page)


def spin(seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not (until is not None and until()):
        QApplication.processEvents()
        time.sleep(.002)
    return until is None or until()


def changed(frames):
    """Every difference from one frame to the next."""
    return [item for one, two in zip(frames, frames[1:]) for item in differences(one, two)]


def install_models(keys=INSTALLED):
    specs = json.loads((ROOT / 'dependencies.lock.json').read_text('utf8'))['models']
    root = Path(os.environ['2BYTEASR_MODEL_ROOT'])
    for key in keys:
        for name in specs[key]['required_files']:
            path = root / Path(specs[key]['path']).name / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('x')
    return root, specs


def write_terms(libraries):
    games = {}
    for name, count in libraries.items():
        games[legacy.runtime_game_identity(name)] = dict(game=name, content_type='game', mappings=[
            {'from': f'{name}{i}號', 'to': f'{name}{i}号', 'category': '角色', 'confirmed': True,
             'origin': '手动', 'updated': '2026-08-13'} for i in range(count)])
    path = Path(legacy.LEARNED_TERMS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'schema': 1, 'games': games}, ensure_ascii=False), 'utf8')


def main_window(size=(1440, 900)):
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.design.theme_manager import apply_theme
    from twobyteasr.design.typography import install_application_fonts
    app = QApplication.instance() or QApplication([])
    app.setProperty('reduceMotion', False)
    install_application_fonts(app)
    apply_theme('sand', app)
    window = MainWindow([], legacy, object(), None)
    window.resize(*size)
    window.show()
    spin(.3)
    assert app.primaryScreen().geometry().width() >= size[0], f'large_screen() did not work: {app.primaryScreen().geometry()}, window {window.size()}'
    return window


def prepare(steps, seconds=20):
    """What Home's idle time does (``idle_prepare``): one step an event-loop turn."""
    end = time.monotonic() + seconds
    for _ in steps:
        QApplication.processEvents()
        time.sleep(.002)
        assert time.monotonic() < end
    spin(.2)


def close(window):
    from twobyteasr.design import transitions
    window.close()
    window.deleteLater()
    spin(.05)
    transitions._SUSPENDED_UNTIL = 0.0     # closing the application's window pauses all motion
