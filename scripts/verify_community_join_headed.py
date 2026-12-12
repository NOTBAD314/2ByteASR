"""Real-window check of 「加入群聊」 (2026-12-10).

Starts the real app from source on a private desktop (never the operator's desktop, never the
real mouse) with isolated data, once per scenario:

- ``upgrade1`` / ``upgrade2``: an upgraded user (last version 1.2.2) gets the window by itself
  at the first start of this version, ahead of everything else; the second start gets nothing.
  The first start also copies the group number and checks the system clipboard (restored after).
- ``optout1`` / ``optout2``: 「不再自动弹出」 ticked, then a newer version starts: nothing opens.
- ``fresh``: a first install gets it first; the quick chooser only after it is closed.
- ``entries-<theme>``: every entry (说明, 设置, 支持我！, 回报问题 before and after an export,
  the update offer) in zh / en / ja, with screenshots and a text-fit check.

``--additions`` merges a ``{"en": {...}, "ja": {...}}`` translation file in memory only
(the locale catalogs are not written). Screenshots and ``summary.json`` land in ``--output``;
the isolated profiles live in ``--work``.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = '.community-headed'
UPGRADED = dict(fresh=False, guide=False, first_task_done=True, tour_done=True, setup_offered=True)
SCENARIOS = {
    'upgrade1': dict(profile='upgrade', seed=dict(UPGRADED, community_version='1.2.2'), theme='warm', lang='zh'),
    'upgrade2': dict(profile='upgrade', theme='warm', lang='zh'),
    'optout1': dict(profile='optout', seed=dict(UPGRADED, community_version='1.2.2'), theme='grape', lang='zh'),
    'optout2': dict(profile='optout', theme='grape', lang='zh', fake_version='9.9.9'),
    'fresh': dict(profile='fresh', theme='warm', lang='zh'),
    'entries-warm': dict(profile='entries-warm', seed=dict(UPGRADED, community_version='CURRENT'), theme='warm',
                         lang='zh', langs='zh,en,ja'),
    'entries-grape': dict(profile='entries-grape', seed=dict(UPGRADED, community_version='CURRENT'), theme='grape',
                          lang='zh', langs='zh,en,ja'),
}


# ---------------------------------------------------------------- inside the private desktop
def child() -> None:
    started = time.monotonic()
    out = Path(os.environ['COMMUNITY_AUDIT_OUT'])
    scenario = os.environ['COMMUNITY_AUDIT_SCENARIO']
    sys.path.insert(0, str(ROOT))
    sys.argv = [str(ROOT / 'quick_start.py')]
    from twobyteasr import i18n
    from twobyteasr.app import onboarding, updater
    additions = os.environ.get('COMMUNITY_ADDITIONS')
    if additions:
        for language, table in json.loads(Path(additions).read_text('utf-8')).items():
            if language in ('en', 'ja'):
                i18n.language_table(language).update(table)
                i18n._KNOWN_KEYS = i18n._KNOWN_KEYS | frozenset(table)
    if os.environ.get('COMMUNITY_FAKE_VERSION'):
        fake = os.environ['COMMUNITY_FAKE_VERSION']
        updater.current_version = lambda *_a, **_k: fake
    seed = json.loads(os.environ.get('COMMUNITY_SEED') or 'null')
    if seed is not None:
        if seed.get('community_version') == 'CURRENT':
            seed['community_version'] = updater.current_version()
        onboarding.save_state(seed)
    from twobyteasr.design.theme_manager import save_theme_key
    save_theme_key(os.environ['COMMUNITY_THEME'])
    settings, _path, _warnings = i18n.load_runtime_settings()
    settings.setdefault('ui', {})['language'] = os.environ['COMMUNITY_LANG']
    i18n.save_runtime_settings(settings)
    i18n.invalidate_language_cache()
    from twobyteasr.app import ui
    audit = Audit(out, scenario, started)
    ui.after_startup_idle(audit.start)
    import runpy
    runpy.run_path(str(ROOT / 'quick_start.py'), run_name='__main__')


def system_clipboard_text():
    """CF_UNICODETEXT straight from Windows, not Qt's copy of what it set."""
    import ctypes
    from ctypes import wintypes as W
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    user.OpenClipboard.argtypes = [W.HWND]
    user.GetClipboardData.argtypes = [W.UINT]
    user.GetClipboardData.restype = W.HANDLE
    kernel.GlobalLock.argtypes = [W.HGLOBAL]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [W.HGLOBAL]
    for _ in range(20):
        if user.OpenClipboard(None):
            break
        time.sleep(.05)
    else:
        return None
    try:
        handle = user.GetClipboardData(13)
        if not handle:
            return ''
        pointer = kernel.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel.GlobalUnlock(handle)
    finally:
        user.CloseClipboard()


class Audit:
    def __init__(self, out: Path, scenario: str, started: float):
        self.out, self.scenario, self.started = out, scenario, started
        self.result = dict(scenario=scenario, checks=[], shots=[], fit=[], notes={})
        self.window = None

    # -- plumbing
    def check(self, name, passed, detail=''):
        self.result['checks'].append(dict(name=name, passed=bool(passed), detail=str(detail)[:600]))

    def shot(self, widget, name):
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        path = self.out / f'{self.scenario}-{name}.png'
        widget.grab().save(str(path))
        self.result['shots'].append(path.name)

    def shot_over(self, base, top, name):
        """Two real grabs put together where they sit on screen (the dialog over its window)."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPainter
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        canvas = base.grab()
        painter = QPainter(canvas)
        painter.drawPixmap(top.mapToGlobal(QPoint(0, 0)) - base.mapToGlobal(QPoint(0, 0)), top.grab())
        painter.end()
        path = self.out / f'{self.scenario}-{name}-composite.png'
        canvas.save(str(path))
        self.result['shots'].append(path.name)

    def start(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from twobyteasr.app.ui import MainWindow
        self.idle_at = time.monotonic()
        self.window = next(w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow))
        self.steps = getattr(self, 'scenario_' + self.scenario.split('-')[0].rstrip('12'))()
        threading.Thread(target=self._watchdog, daemon=True).start()
        QTimer.singleShot(0, self._next)

    def _watchdog(self):
        time.sleep(260)
        self.result['error'] = 'watchdog: the scenario did not finish'
        self._write()
        os._exit(3)

    def _next(self):
        from PySide6.QtCore import QTimer
        try:
            delay = next(self.steps)
        except StopIteration:
            return self._finish(None)
        except Exception:  # noqa: BLE001 - recorded in the result
            return self._finish(traceback.format_exc())
        QTimer.singleShot(int(delay), self._next)

    def _write(self):
        checks = self.result['checks']
        self.result['passed'] = bool(checks) and all(c['passed'] for c in checks) and not self.result.get('error')
        (self.out / f'{self.scenario}-result.json').write_text(
            json.dumps(self.result, ensure_ascii=False, indent=1), 'utf-8')

    def _finish(self, error):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        if error:
            self.result['error'] = error
        self._write()
        QTimer.singleShot(300, QApplication.quit)
        threading.Timer(25, lambda: os._exit(0 if self.result['passed'] else 1)).start()

    @staticmethod
    def wait_for(condition, timeout_ms, step=100):
        limit = time.monotonic() + timeout_ms / 1000
        while not condition():
            if time.monotonic() > limit:
                return False
            yield step
        return True

    # -- helpers
    def community_dialog(self, holder=None):
        from twobyteasr.app.community_links import CommunityDialog
        from shiboken6 import isValid
        dialog = (holder or self.window).__dict__.get('_community_dialog')
        return dialog if isinstance(dialog, CommunityDialog) and isValid(dialog) else None

    @staticmethod
    def shown(kind):
        """The visible top-level window of a kind (the app's backdrop dialogs keep Qt modality off,
        so activeModalWidget() does not name them)."""
        from PySide6.QtWidgets import QApplication
        return next((w for w in QApplication.topLevelWidgets() if isinstance(w, kind) and w.isVisible()), None)

    def visible_dialogs(self, *, besides=None):
        from PySide6.QtWidgets import QApplication, QDialog
        return [type(w).__name__ for w in QApplication.topLevelWidgets()
                if isinstance(w, QDialog) and w.isVisible() and w is not besides]

    def fit(self, root, where, *, inside=False, only=None):
        """Text that does not fit its widget (buttons below their size hint, labels clipped)."""
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QAbstractButton, QLabel, QScrollArea, QWidget
        from twobyteasr.app.community_links import _ValueLabel
        problems, elided = [], []
        widgets = [w for w in only if w is not None] if only is not None else [root, *root.findChildren(QWidget)]
        for widget in widgets:
            if not widget.isVisible() or widget.width() <= 0:
                continue
            name = widget.objectName() or type(widget).__name__
            if isinstance(widget, QAbstractButton) and widget.text():
                hint = widget.sizeHint()
                if widget.width() + 1 < hint.width() or widget.height() + 1 < hint.height():
                    problems.append(f'{name} "{widget.text()}" {widget.width()}x{widget.height()} '
                                    f'< {hint.width()}x{hint.height()}')
            elif isinstance(widget, _ValueLabel):
                if widget.fontMetrics().horizontalAdvance(widget.text()) > widget.contentsRect().width():
                    elided.append(widget.text())
            elif isinstance(widget, QLabel) and widget.text():
                if widget.wordWrap():
                    need = widget.heightForWidth(widget.width())
                    if need > widget.height() + 2:
                        problems.append(f'{name} "{widget.text()[:60]}" needs {need}px, has {widget.height()}')
                elif not Qt.mightBeRichText(widget.text()):
                    lines = widget.text().split('\n')
                    wide = max(widget.fontMetrics().horizontalAdvance(line) for line in lines)
                    if wide > widget.contentsRect().width() + 1:
                        problems.append(f'{name} "{widget.text()[:60]}" {wide}px > {widget.contentsRect().width()}')
            if inside and widget is not root and widget.parentWidget() is not None:
                if any(isinstance(p, QScrollArea) for p in _ancestors(widget, root)):
                    continue
                corner = widget.mapTo(root, QPoint(0, 0))
                if (corner.x() < 0 or corner.y() < 0 or corner.x() + widget.width() > root.width() + 1
                        or corner.y() + widget.height() > root.height() + 1):
                    problems.append(f'{name} outside the window at {corner.x()},{corner.y()}')
        if inside:
            screen = (root.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            if root.frameGeometry().height() > screen.height():
                problems.append(f'window {root.frameGeometry().height()}px taller than the screen {screen.height()}')
        self.result['fit'].append(dict(where=where, problems=problems, elided=elided))
        self.check(f'text fits: {where}', not problems, '; '.join(problems))
        return problems

    def open_entry_checks(self, dialog, where):
        from PySide6.QtCore import Qt
        ok = dialog is not None and dialog.isVisible()
        self.check(f'{where}: 加入群聊 opens', ok)
        if ok:
            self.check(f'{where}: frameless, no 「不再自动弹出」 when opened by hand',
                       bool(dialog.windowFlags() & Qt.WindowType.FramelessWindowHint)
                       and not dialog.auto_box.isVisible())
            self.fit(dialog, f'{where} dialog', inside=True)
        return ok

    def close_community(self, holder=None):
        dialog = self.community_dialog(holder)
        if dialog is not None and dialog.isVisible():
            dialog.close_button.click()
        yield 250

    # -- scenarios
    def wait_auto_popup(self, timeout_ms=30000):
        appeared = yield from self.wait_for(
            lambda: self.community_dialog() is not None and self.community_dialog().isVisible(), timeout_ms)
        now = time.monotonic()
        self.result['notes'].update(popup_after_idle_ms=round((now - self.idle_at) * 1000),
                                    popup_after_process_start_ms=round((now - self.started) * 1000),
                                    painted=bool(self.window.__dict__.get('_startup_has_painted')))
        return appeared

    def state(self):
        from twobyteasr.app import onboarding
        return onboarding.load_state()

    def scenario_upgrade(self):
        from twobyteasr.app import updater
        if self.scenario == 'upgrade2':
            yield from self.scenario_quiet('second start of the same version')
            return
        from PySide6.QtCore import QMimeData, Qt
        from PySide6.QtWidgets import QApplication
        from twobyteasr import i18n
        from twobyteasr.app import community_links as community
        version = updater.current_version()
        appeared = yield from self.wait_auto_popup()
        self.check('upgrade: 加入群聊 opens by itself at the first start of this version', appeared)
        if not appeared:
            return
        dialog = self.community_dialog()
        yield 600
        self.check('upgrade: nothing else is open with it', not self.visible_dialogs(besides=dialog),
                   self.visible_dialogs(besides=dialog))
        self.check('upgrade: it shows 「不再自动弹出」 and holds the window (window-modal)',
                   dialog.auto_box.isVisible() and dialog.windowModality() == Qt.WindowModality.WindowModal)
        self.check('upgrade: this version is recorded', self.state().get('community_version') == version,
                   self.state())
        self.shot(dialog, 'auto-popup')
        self.shot_over(self.window, dialog, 'auto-popup-over-main')
        self.fit(dialog, 'auto popup', inside=True)
        board = QApplication.clipboard()
        before = board.mimeData()
        backup = QMimeData()
        for kind in before.formats():
            backup.setData(kind, before.data(kind))
        try:
            dialog.rows['qq'].copy_button.click()
            yield 300
            self.check('copy group number: the clipboard holds 1124254900',
                       system_clipboard_text() == community.QQ_GROUP == board.text(), repr(system_clipboard_text()))
            self.check('copy group number: the button says 已复制 ✓',
                       dialog.rows['qq'].copy_button.text() == i18n.tr('已复制 ✓'))
            self.shot(dialog, 'copied')
            yield community.COPIED_MS + 300
            self.check('copy group number: the button comes back',
                       dialog.rows['qq'].copy_button.text() == i18n.tr('复制群号'))
            dialog.copy_all_button.click()
            yield 300
            # Windows keeps CRLF on the clipboard (Qt converts the newlines): pasted, it is the same lines.
            pasted = (system_clipboard_text() or '').replace('\r\n', '\n')
            self.check('copy all: every channel on the clipboard', pasted == community.community_text(), repr(pasted))
        finally:
            board.setMimeData(backup)
            yield 200
            self.result['notes']['clipboard_restored'] = True
        dialog.close_button.click()
        yield 1500
        self.check('upgrade: nothing follows it for an upgraded user', not self.visible_dialogs(),
                   self.visible_dialogs())
        self.check('upgrade: automatic opening stays on', self.state().get('community_auto', True) is not False)
        self.result['notes']['state'] = self.state()

    def scenario_quiet(self, what):
        from twobyteasr.app import updater
        before = self.state()
        yield from self.wait_for(lambda: bool(self.window.__dict__.get('_startup_has_painted')), 20000)
        yield 8000
        self.check(f'{what}: nothing opens by itself', self.community_dialog() is None and not self.visible_dialogs(),
                   self.visible_dialogs())
        self.result['notes'].update(state=self.state(), version=updater.current_version(), state_before=before)
        self.shot(self.window, 'main-window')

    def scenario_optout(self):
        if self.scenario == 'optout2':
            yield from self.scenario_quiet('newer version after 「不再自动弹出」')
            state = self.state()
            self.check('optout: the record still says off', state.get('community_auto') is False, state)
            return
        appeared = yield from self.wait_auto_popup()
        self.check('optout: 加入群聊 opens by itself', appeared)
        if not appeared:
            return
        dialog = self.community_dialog()
        yield 500
        dialog.auto_box.setChecked(True)
        yield 200
        self.shot(dialog, 'auto-box-ticked')
        dialog.close_button.click()
        yield 800
        self.check('optout: 「不再自动弹出」 is recorded', self.state().get('community_auto') is False, self.state())

    def scenario_fresh(self):
        from twobyteasr.app.quick_setup import QuickSetupDialog
        from PySide6.QtWidgets import QApplication
        appeared = yield from self.wait_auto_popup()
        self.check('fresh install: 加入群聊 opens first', appeared)
        if not appeared:
            return
        dialog = self.community_dialog()
        yield 1500
        self.check('fresh install: the quick chooser waits (not stacked)',
                   not self.visible_dialogs(besides=dialog), self.visible_dialogs(besides=dialog))
        self.check('fresh install: recorded as a fresh install with this version',
                   self.state().get('fresh') is True and bool(self.state().get('community_version')), self.state())
        self.shot(dialog, 'auto-popup')
        self.shot_over(self.window, dialog, 'auto-popup-over-main')
        dialog.close_button.click()
        closed = time.monotonic()
        follows = yield from self.wait_for(
            lambda: self.shown(QuickSetupDialog) is not None, 15000)
        self.result['notes'].update(
            chooser_after_close_ms=round((time.monotonic() - closed) * 1000),
            visible_after_close=[type(w).__name__ for w in QApplication.topLevelWidgets() if w.isVisible()],
            modal_after_close=type(QApplication.activeModalWidget()).__name__,
            first_run_required=getattr(self.window, '_first_run_required', None), state_after_close=self.state())
        self.check('fresh install: the quick chooser comes after it is closed', follows)
        if follows:
            chooser = self.shown(QuickSetupDialog)
            yield 600
            self.shot(chooser, 'quick-chooser-after')
            self.shot_over(self.window, chooser, 'quick-chooser-over-main')
            self.check('fresh install: the chooser is alone', self.community_dialog().isVisible() is False)
            chooser.reject()
        yield 500

    def scenario_entries(self):
        from twobyteasr import i18n
        for language in os.environ.get('COMMUNITY_LANGS', 'zh').split(','):
            i18n.save_language(language)
            yield 900
            self.check(f'{language}: interface language switched', i18n.current_language() == language)
            self.lang = language
            yield from self.entry_help()
            yield from self.entry_settings()
            yield from self.entry_support()
            yield from self.entry_report()
            yield from self.entry_update()

    def tag(self, name):
        return f'{self.lang}-{name}'

    def entry_help(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from twobyteasr import i18n
        from twobyteasr.app.help_menu import CuteMenu, CuteMenuAction
        QTimer.singleShot(0, self.window._show_help_menu)
        shown = yield from self.wait_for(
            lambda: any(isinstance(w, CuteMenu) and w.isVisible() for w in QApplication.topLevelWidgets()), 5000)
        self.check(f'{self.lang} 说明: menu opens', shown)
        if not shown:
            return
        yield 400
        menu = next(w for w in QApplication.topLevelWidgets() if isinstance(w, CuteMenu) and w.isVisible())
        rows = [a for a in menu.actions() if isinstance(a, CuteMenuAction)]
        entry = next((a for a in rows if a.text() == i18n.tr('加入群聊')), None)
        self.check(f'{self.lang} 说明: 加入群聊 row', entry is not None, [a.text() for a in rows])
        self.check(f'{self.lang} 说明: menu wide enough', menu.width() >= menu.sizeHint().width(),
                   f'{menu.width()} < {menu.sizeHint().width()}')
        self.shot(menu, self.tag('help-menu'))
        if entry is None:
            menu.close()
            return
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(entry).center())
        opened = yield from self.wait_for(lambda: self.community_dialog() is not None
                                          and self.community_dialog().isVisible(), 3000)
        if not opened:
            self.result['notes'][self.tag('help-click-fallback')] = True
            menu.close()
            entry.trigger()
            yield 500
        yield 500
        dialog = self.community_dialog()
        if self.open_entry_checks(dialog, f'{self.lang} 说明'):
            self.shot(dialog, self.tag('dialog-from-help'))
        yield from self.close_community()

    def entry_settings(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
        QTimer.singleShot(0, self.window._open_application_settings)
        shown = yield from self.wait_for(
            lambda: self.shown(ApplicationSettingsDialog) is not None, 8000)
        self.check(f'{self.lang} 设置: opens', shown)
        if not shown:
            return
        settings = self.shown(ApplicationSettingsDialog)
        yield 900
        report = settings.findChild(QPushButton, 'settingsReport')
        link = settings.findChild(QPushButton, 'settingsCommunity')
        others = [b for b in settings.findChildren(QPushButton)
                  if b.isVisible() and b.parentWidget() is (link.parentWidget() if link else None)
                  and b not in (report, link)]
        self.check(f'{self.lang} 设置: 加入群聊 sits right of 回报问题, left of the save buttons (bottom left)',
                   link is not None and report is not None and link.isVisible()
                   and link.geometry().left() >= report.geometry().right()
                   and all(link.geometry().right() < b.geometry().left() for b in others)
                   and link.mapTo(settings, link.rect().center()).y() > settings.height() * 0.8,
                   [(b.text(), b.geometry().left()) for b in others])
        if link is not None:
            self.fit(settings, f'{self.lang} 设置 footer', only=[report, link])
        self.shot(settings, self.tag('settings'))
        if link is not None:
            QTest.mouseClick(link, Qt.MouseButton.LeftButton)
            yield 700
            dialog = self.community_dialog(settings)
            if self.open_entry_checks(dialog, f'{self.lang} 设置'):
                self.check(f'{self.lang} 设置: over the settings window', dialog.parentWidget() is settings)
                self.shot(dialog, self.tag('dialog-from-settings'))
                self.shot_over(settings, dialog, self.tag('dialog-over-settings'))
            yield from self.close_community(settings)
        settings.reject()
        yield 600

    def entry_support(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self.window._open_support()
        yield 900
        letter = self.window.__dict__.get('_support_entry_dialog')
        self.check(f'{self.lang} 支持我！: opens', letter is not None and letter.isVisible())
        if letter is None:
            return
        button = letter.community_button
        self.check(f'{self.lang} 支持我！: 加入群聊 in the footer', button.isVisible())
        self.fit(letter, f'{self.lang} 支持我！ footer', only=[letter.hide_button, button, letter.close_button])
        self.shot(letter, self.tag('support-letter'))
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        yield 700
        dialog = self.community_dialog(letter)
        if self.open_entry_checks(dialog, f'{self.lang} 支持我！'):
            self.shot(dialog, self.tag('dialog-from-support'))
        yield from self.close_community(letter)
        letter.close_button.click()
        yield 600

    def entry_report(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        from twobyteasr import i18n
        from twobyteasr.diagnostics.support_dialog import open_support_dialog
        view = open_support_dialog(self.window)
        yield 1200
        button = view.findChild(QPushButton, 'diagnosticCommunity')
        self.check(f'{self.lang} 回报问题: 加入群聊 beside the export', button is not None and button.isVisible())
        if button is None:
            view.close()
            return
        self.fit(view, f'{self.lang} 回报问题 before export',
                 only=[button, view.export, *([view.folder] if view.folder.isVisible() else [])])
        self.shot(view, self.tag('report-before-export'))
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        yield 700
        dialog = self.community_dialog(view)
        if self.open_entry_checks(dialog, f'{self.lang} 回报问题'):
            self.shot(dialog, self.tag('dialog-from-report'))
        yield from self.close_community(view)
        target = Path(os.environ['COMMUNITY_AUDIT_WORK']) / f'{self.scenario}-{self.lang}-report.zip'
        target.unlink(missing_ok=True)
        view._export_to(target)
        done = yield from self.wait_for(lambda: not view._exporting, 60000)
        yield 500
        self.check(f'{self.lang} 回报问题: export finished', done and target.is_file())
        self.check(f'{self.lang} 回报问题: after export it says 加群发给我 (primary)',
                   button.text() == i18n.tr('加群发给我') and button.property('buttonRole') == 'primary',
                   f'{button.text()} / {button.property("buttonRole")}')
        self.fit(view, f'{self.lang} 回报问题 after export',
                 only=[button, view.export, *([view.folder] if view.folder.isVisible() else [])])
        self.shot(view, self.tag('report-after-export'))
        view.close()
        yield 800

    def entry_update(self):
        from types import SimpleNamespace
        from PySide6.QtCore import QTimer
        from twobyteasr.app import updater
        from twobyteasr.app.update_dialog import UpdateOfferDialog
        current = updater.current_version()
        check = SimpleNamespace(manifest=SimpleNamespace(note_for=lambda _language: '• 模拟发布说明\n• 验证用'),
                                plan=None, latest_version='9.9.9', current_version=current, newer=True,
                                release_url='', installer_url='')
        QTimer.singleShot(0, lambda: self.window._offer_update(check, reminder=True))
        shown = yield from self.wait_for(lambda: self.shown(UpdateOfferDialog) is not None, 5000)
        self.check(f'{self.lang} 更新提示: opens (simulated release 9.9.9)', shown)
        if not shown:
            return
        offer = self.shown(UpdateOfferDialog)
        yield 900
        line = offer.community_line
        self.check(f'{self.lang} 更新提示: the 加入群聊 line', line.isVisible() and 'href="community"' in line.text())
        self.fit(offer, f'{self.lang} 更新提示 加群一行', only=[line])
        box = getattr(offer, 'remind_box', None)
        if box is not None and box.width() + 1 < box.sizeHint().width():
            # Not part of this change (same on the tree without it); recorded, not counted.
            self.result['notes'][self.tag('update-reminder-box-squeezed')] = (
                f'{box.text()} {box.width()} < {box.sizeHint().width()}')
        self.shot(offer, self.tag('update-offer'))
        line.linkActivated.emit('community')
        yield 700
        dialog = self.community_dialog(offer)
        if self.open_entry_checks(dialog, f'{self.lang} 更新提示'):
            self.check(f'{self.lang} 更新提示: still open and unanswered', offer.isVisible() and offer.choice is None)
            self.shot(dialog, self.tag('dialog-from-update'))
        yield from self.close_community(offer)
        offer.reject()
        yield 600


def _ancestors(widget, root):
    parent = widget.parentWidget()
    while parent is not None and parent is not root:
        yield parent
        parent = parent.parentWidget()


# ---------------------------------------------------------------- operator side
def _clean(folder: Path) -> None:
    if folder.exists():
        if not (folder / MARK).exists():
            raise ValueError(f'{folder} exists and was not made by this script')
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / MARK).write_text('verify_community_join_headed', 'utf-8')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, required=True, help='screenshots and results')
    parser.add_argument('--work', type=Path, required=True, help='isolated profiles (on a local disk)')
    parser.add_argument('--scenarios', default=','.join(SCENARIOS))
    parser.add_argument('--additions', type=Path, help='translations to merge in memory')
    parser.add_argument('--timeout', type=int, default=300)
    parser.add_argument('--keep', action='store_true', help='reuse the output and profiles (later scenarios)')
    args = parser.parse_args()
    out, work = args.output.resolve(), args.work.resolve()
    if not args.keep:
        _clean(out)
        _clean(work)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    summary = dict(scenarios={})
    for name in args.scenarios.split(','):
        spec = SCENARIOS[name]
        profile = work / spec['profile']
        local, roaming, root = profile / 'local', profile / 'roaming', profile / 'root'
        for folder in (local, roaming, root):
            folder.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('TWOBYTEASR_', 'COMMUNITY_', 'PYTEST'))}
        env.update(LOCALAPPDATA=str(local), APPDATA=str(roaming), **{'2BYTEASR_USER_DATA_ROOT': str(local)},
                   TWOBYTEASR_TEST_ROOT=str(root), TWOBYTEASR_INVOKER_ROOT=str(ROOT), PYTHONUTF8='1',
                   PYTHONFAULTHANDLER='1', HF_HUB_OFFLINE='1', QT_QPA_PLATFORM='windows',
                   HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', NO_PROXY='127.0.0.1,localhost',
                   COMMUNITY_AUDIT_OUT=str(out), COMMUNITY_AUDIT_WORK=str(work), COMMUNITY_AUDIT_SCENARIO=name,
                   COMMUNITY_THEME=spec['theme'], COMMUNITY_LANG=spec['lang'], COMMUNITY_LANGS=spec.get('langs', ''))
        if 'seed' in spec:
            env['COMMUNITY_SEED'] = json.dumps(spec['seed'])
        if spec.get('fake_version'):
            env['COMMUNITY_FAKE_VERSION'] = spec['fake_version']
        if args.additions:
            env['COMMUNITY_ADDITIONS'] = str(args.additions.resolve())
        began = time.monotonic()
        code = run_on_desktop([sys.executable, '-B', str(Path(__file__).resolve()), '--child'], cwd=ROOT, env=env,
                              output=work / 'process' / name, timeout=args.timeout)
        path = out / f'{name}-result.json'
        result = json.loads(path.read_text('utf-8')) if path.exists() else dict(passed=False, error='no result')
        summary['scenarios'][name] = dict(
            passed=bool(result.get('passed')), exit=code, seconds=round(time.monotonic() - began, 1),
            checks=len(result.get('checks', [])), failed=[c for c in result.get('checks', []) if not c['passed']],
            notes=result.get('notes'), shots=len(result.get('shots', [])), error=(result.get('error') or '')[-1500:])
        print(name, json.dumps(summary['scenarios'][name], ensure_ascii=False)[:1500], flush=True)
    summary['passed'] = all(s['passed'] for s in summary['scenarios'].values())
    stamp = time.strftime('%H%M%S')
    (out / f'summary-{stamp}.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if summary['passed'] else 1


if __name__ == '__main__':
    if '--child' in sys.argv:
        child()
    else:
        raise SystemExit(main())
