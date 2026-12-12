"""「加入群聊」 (2026-12-03, back 2026-12-10): one list of channels, five entries, and the first
start of a version opens it by itself, once, before the first-run chooser and the tutorial."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QWidget

from twobyteasr import i18n
from twobyteasr.app import community_links as community

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    'qq': '1124254900',
    'discord': 'https://discord.gg/CkfEB5sTRF',
    'bilibili': 'https://space.bilibili.com/3546811079854617',
    'youtube': 'https://www.youtube.com/@2byte314',
    'github': 'https://github.com/NOTBAD314/2ByteASR',
    'gitcode': 'https://gitcode.com/Notbad314/2ByteASR',
}


@pytest.fixture
def app(monkeypatch):
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(i18n, '_CURRENT_LANGUAGE_CACHE', 'zh')
    yield application
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QDialog) and widget.isVisible():
            widget.close()
    QApplication.processEvents()


@pytest.fixture
def state(monkeypatch):
    """The first-run record in memory, an upgraded user, version 1.2.4 starting."""
    from twobyteasr.app import onboarding, updater
    store = {'version': onboarding.STATE_VERSION, 'fresh': False, 'guide': False, 'first_task_done': True}
    monkeypatch.setattr(onboarding, 'load_state', lambda: dict(store))
    monkeypatch.setattr(onboarding, 'save_state', lambda value: (store.clear(), store.update(value)))
    monkeypatch.setattr(updater, 'current_version', lambda *_a, **_k: '1.2.4')
    monkeypatch.setattr(community, 'auto_popup_suppressed', lambda: False)
    monkeypatch.setattr(community, 'FOLLOW_MS', 0)
    return store


def _shown_window(cls=QWidget):
    window = cls()
    window.resize(900, 640)
    window.show()
    return window


def test_every_channel_is_listed_with_its_number_or_link(app):
    dialog = community.CommunityDialog(None)
    assert {key: row.value.text() for key, row in dialog.rows.items()} == EXPECTED
    assert dialog.rows['qq'].open_button is None  # a group number: copy only
    assert dialog.rows['qq'].copy_button.text() == '复制群号'
    for key in EXPECTED.keys() - {'qq'}:
        assert dialog.rows[key].open_button.text() == '打开'
        assert dialog.rows[key].copy_button.text() == '复制链接'
    assert dialog.windowTitle() == '加入群聊'
    assert dialog.windowFlags() & Qt.WindowType.FramelessWindowHint  # the app's own frame
    assert [perk.label.text() for perk in dialog.perk_items] == [text for _icon, text, _color in community.PERKS]
    assert not dialog.auto_box.isVisibleTo(dialog)  # only when it opened by itself
    lines = community.community_text('zh').splitlines()
    assert lines[0] == 'QQ 群：1124254900' and len(lines) == len(EXPECTED)
    assert [line.split('：', 1)[1] for line in lines] == list(EXPECTED.values())
    assert community.community_text('en').splitlines()[1] == 'Discord: ' + EXPECTED['discord']


def test_copy_shows_copied_then_restores(app, monkeypatch):
    monkeypatch.setattr(community, 'COPIED_MS', 30)
    dialog = community.CommunityDialog(None)
    row = dialog.rows['qq']
    row.copy_button.click()
    assert QApplication.clipboard().text() == '1124254900'
    assert row.copy_button.text() == '已复制 ✓'
    row.copy_button.click()  # clicked again while "copied": restores the original, not 已复制
    QTest.qWait(120)
    assert row.copy_button.text() == '复制群号'
    dialog.rows['discord'].copy_button.click()
    assert QApplication.clipboard().text() == EXPECTED['discord']
    dialog.copy_all_button.click()
    assert QApplication.clipboard().text() == community.community_text()


def test_open_uses_the_default_browser_and_warns_on_failure(app, monkeypatch):
    opened, warned = [], []
    monkeypatch.setattr(community.QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()) or True)
    dialog = community.CommunityDialog(None)
    dialog.rows['bilibili'].open_button.click()
    assert opened == [EXPECTED['bilibili']]
    monkeypatch.setattr(community.QDesktopServices, 'openUrl', lambda url: False)
    monkeypatch.setattr(community.QMessageBox, 'warning', lambda *args: warned.append(args[2]))
    dialog.rows['youtube'].open_button.click()
    assert warned and EXPECTED['youtube'] in warned[0]


def test_one_window_per_owner_and_reuse_drops_the_auto_box(app):
    owner = _shown_window()
    first = community.open_community_dialog(owner, auto=True)
    assert first.auto and first.auto_box.isVisible()
    assert first.windowModality() == Qt.WindowModality.WindowModal
    assert community.open_community_dialog(owner) is first  # open: raised, never stacked
    first.close_button.click()
    assert not first.isVisible()
    again = community.open_community_dialog(owner)
    assert again is first and again.isVisible()  # kept and shown again
    assert not again.auto_box.isVisible() and again.windowModality() == Qt.WindowModality.NonModal
    again.close()
    owner.close()


def test_links_are_defined_only_in_community_links():
    """No other module writes the group number or a channel link (the repository's issue pages
    in feature_search are other addresses and stay there)."""
    import ast
    import warnings
    own = ROOT / 'twobyteasr' / 'app' / 'community_links.py'
    only_here = [EXPECTED[key] for key in ('qq', 'discord', 'bilibili', 'youtube')]
    found = {}
    for path in (ROOT / 'twobyteasr').rglob('*.py'):
        if '__pycache__' in path.parts or path == own:
            continue
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            tree = ast.parse(path.read_text(encoding='utf-8-sig', errors='replace'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value.rstrip('/')
                if text in EXPECTED.values() or any(value in text for value in only_here):
                    found.setdefault(text, []).append(str(path.relative_to(ROOT)))
    assert not found, found
    assert [channel.value for channel in community.COMMUNITY_CHANNELS] == list(EXPECTED.values())


def test_release_notes_rule_carries_the_same_links():
    rules = (ROOT / 'RELEASING.md').read_text(encoding='utf-8')
    assert '5. `### 加入群聊`' in rules and '只有这五部分' in rules
    block = rules.split('**加入群聊（固定写法）**', 1)[1].split('```markdown', 1)[1].split('```', 1)[0]
    assert block.strip().startswith('### 加入群聊')
    listed = re.findall(r'^- [^：\n]+：(\S+)$', block, flags=re.M)
    assert listed == list(EXPECTED.values())


def test_support_letter_offers_community(app, monkeypatch, tmp_path):
    from twobyteasr.app import support_entry as support
    monkeypatch.setattr(support, '_settings', lambda: QSettings(str(tmp_path / 's.ini'), QSettings.Format.IniFormat))
    dialog = support.SupportDialog(None)
    footer = dialog.surface.footer_layout
    widgets = [footer.itemAt(i).widget() for i in range(footer.count()) if footer.itemAt(i).widget() is not None]
    assert widgets == [dialog.hide_button, dialog.community_button, dialog.close_button]
    assert dialog.community_button.text() == '加入群聊'
    assert not dialog.community_button.autoDefault() and dialog.close_button.isDefault()
    dialog.community_button.click()
    assert isinstance(dialog.__dict__.get('_community_dialog'), community.CommunityDialog)
    assert not support.support_entry_hidden()  # nothing else changed
    dialog.close()


def test_update_offer_offers_community_without_answering(app):
    from twobyteasr.app.update_dialog import UpdateOfferDialog
    check = SimpleNamespace(manifest=SimpleNamespace(note_for=lambda language: '新增：加入群聊'), plan=None,
                            latest_version='1.2.4', current_version='1.2.3')
    dialog = UpdateOfferDialog(check, reminder=True)
    dialog.show()
    line = dialog.community_line
    assert '加入群聊' in line.text() and 'href="community"' in line.text()
    line.linkActivated.emit('community')
    opened = dialog.__dict__.get('_community_dialog')
    assert isinstance(opened, community.CommunityDialog) and opened.isVisible()
    assert dialog.choice is None and dialog.isVisible()  # the offer is still open and unanswered
    opened.close()
    dialog.reject()


def test_settings_footer_has_community_beside_report(app, monkeypatch, tmp_path):
    from twobyteasr.app import application_settings as settings
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    holder = QWidget()
    fake = SimpleNamespace(_footer=QHBoxLayout(holder))
    fake._footer.addStretch(1)
    report = ApplicationSettingsDialog.add_report_button(fake, '回报问题／导出诊断')
    link = ApplicationSettingsDialog.add_report_button(fake, '加入群聊', name='settingsCommunity', position=1)
    assert [fake._footer.itemAt(i).widget() for i in range(2)] == [report, link]
    assert report.objectName() == 'settingsReport' and link.objectName() == 'settingsCommunity'
    assert not link.autoDefault()
    # The real window: the link sits right of 回报问题 and opens the window over the settings.
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    owner = _shown_window()
    prefs, _ = settings._preferences_snapshot()
    dialog = settings._new_dialog(owner, owner, prefs, (), clear_recent=None, reset_layout=None)
    footer = dialog._footer
    names = [footer.itemAt(i).widget().objectName() for i in range(footer.count()) if footer.itemAt(i).widget()]
    assert names[:2] == ['settingsReport', 'settingsCommunity']
    dialog.findChild(QWidget, 'settingsCommunity').click()
    opened = dialog.__dict__.get('_community_dialog')
    assert isinstance(opened, community.CommunityDialog) and opened.parentWidget() is dialog
    opened.close()
    dialog.reject()
    owner.close()


def test_report_window_invites_to_send_after_export(app, monkeypatch, tmp_path):
    import time
    from shiboken6 import isValid
    from twobyteasr.diagnostics import editor_diagnostics, support_dialog as report_ui
    from twobyteasr.diagnostics.event_log import EventStore
    store = EventStore(tmp_path / 'logs')
    monkeypatch.setattr(editor_diagnostics, '_INSTANCE', store)
    monkeypatch.setattr(editor_diagnostics, 'install_early', lambda: store)
    owner = QWidget()
    view = report_ui.open_support_dialog(owner)
    try:
        button = view.findChild(QWidget, 'diagnosticCommunity')
        assert button is not None and button.text() == '加入群聊' and button.property('buttonRole') == 'secondary'
        button.click()
        assert isinstance(view.__dict__.get('_community_dialog'), community.CommunityDialog)
        view._community_dialog.close()
        view._export_to(tmp_path / 'report.zip')
        limit = time.monotonic() + 8
        while view._exporting and time.monotonic() < limit:
            QApplication.processEvents()
            time.sleep(.003)
        assert not view._exporting and (tmp_path / 'report.zip').is_file()
        assert button.text() == '加群发给我' and button.property('buttonRole') == 'primary'
    finally:
        if isValid(view):
            view.close()
        limit = time.monotonic() + 5
        while isValid(view) and view._jobs and time.monotonic() < limit:
            QApplication.processEvents()
            time.sleep(.003)
        owner.deleteLater()
        store.close_store(clean=True)


def test_auto_popup_is_due_once_per_version_unless_turned_off():
    assert community.auto_popup_due({}, '1.2.4')                                   # first run: no record
    assert community.auto_popup_due({'community_version': '1.2.3'}, '1.2.4')      # upgraded
    assert not community.auto_popup_due({'community_version': '1.2.4'}, '1.2.4')  # second start
    assert not community.auto_popup_due({'community_version': '1.2.3', 'community_auto': False}, '1.2.4')


def test_automated_runs_are_not_interrupted(monkeypatch):
    names = ('TWOBYTEASR_SKIP_COMMUNITY_POPUP', 'TWOBYTEASR_SKIP_FIRST_RUN_WIZARD', 'TWOBYTEASR_ACCEPTANCE_DIR',
             'PYTEST_CURRENT_TEST', 'TWOBYTEASR_STARTUP_OPEN_STUDIO', 'TWOBYTEASR_STARTUP_EXIT_AFTER_INTERACTIVE')
    for name in names:
        monkeypatch.delenv(name, raising=False)
    assert not community.auto_popup_suppressed()
    for name, value in zip(names, ('1', '1', 'C:/audit', 'test_x.py::t (call)', '1', '1')):
        monkeypatch.setenv(name, value)
        assert community.auto_popup_suppressed(), name
        monkeypatch.delenv(name)


def test_first_start_of_a_version_opens_it_before_the_first_run_flow(app, state):
    window = _shown_window()
    order = []
    dialog = community.offer_community_once(window, lambda: order.append('first run'))
    assert isinstance(dialog, community.CommunityDialog) and dialog.isVisible()
    assert dialog.auto_box.isVisible() and dialog.windowModality() == Qt.WindowModality.WindowModal
    assert state['community_version'] == '1.2.4'
    assert order == []  # the chooser and tutorial wait for it
    dialog.close_button.click()
    QTest.qWait(40)
    assert order == ['first run'] and state.get('community_auto', True) is True
    # The second start of the same version: nothing opens, the first-run flow goes on at once.
    assert community.offer_community_once(window, lambda: order.append('again')) is None
    assert order == ['first run', 'again'] and not dialog.isVisible()
    window.close()


def test_the_box_turns_the_automatic_opening_off(app, state, monkeypatch):
    from twobyteasr.app import updater
    window = _shown_window()
    dialog = community.offer_community_once(window)
    dialog.auto_box.setChecked(True)
    dialog.close_button.click()
    QTest.qWait(40)
    assert state['community_auto'] is False
    monkeypatch.setattr(updater, 'current_version', lambda *_a, **_k: '1.3.0')
    assert community.offer_community_once(window) is None  # a newer version: still off
    assert state['community_version'] == '1.2.4'
    window.close()


def test_a_fresh_install_gets_it_first_too(app, state, monkeypatch):
    from twobyteasr.app import onboarding
    state.clear()  # nothing recorded yet: the very first run
    monkeypatch.setattr(onboarding, 'looks_like_existing_user', lambda: False)
    window = _shown_window()
    dialog = community.offer_community_once(window)
    assert dialog is not None and state['fresh'] is True and state['community_version'] == '1.2.4'
    dialog.reject()
    window.close()


def test_it_waits_for_a_painted_free_window(app, state, monkeypatch):
    monkeypatch.setattr(community, 'READY_RETRY_MS', 10)

    class Main(QWidget):
        def _after_startup_interactive(self):  # the main window says when it has painted
            pass

    window = Main()
    window.resize(900, 640)
    order = []
    assert community.offer_community_once(window, lambda: order.append('next')) is None
    assert 'community_version' not in state and order == []
    window.show()
    QTest.qWait(60)
    assert window.__dict__.get('_community_dialog') is None  # shown but not painted yet
    blocker = QDialog(window)
    blocker.setModal(True)
    blocker.show()  # something modal is up: wait, do not stack
    window._startup_has_painted = True
    QTest.qWait(60)
    assert window.__dict__.get('_community_dialog') is None
    blocker.reject()
    # The app's backdrop dialogs (settings, update offer, quick chooser) keep Qt modality off and
    # list themselves on the application instead: wait for those too.
    spring = QDialog(window)
    spring.show()
    monkeypatch.setattr(app, '_spring_visible_dialogs', [spring], raising=False)
    QTest.qWait(60)
    assert window.__dict__.get('_community_dialog') is None
    spring.reject()  # hidden (still listed): no longer in the way
    QTest.qWait(80)
    dialog = window.__dict__.get('_community_dialog')
    assert dialog is not None and dialog.isVisible() and state['community_version'] == '1.2.4' and order == []
    dialog.reject()
    QTest.qWait(40)
    assert order == ['next']
    window.close()


def test_startup_offers_it_before_the_first_run_chooser():
    source = (ROOT / 'twobyteasr' / 'app' / 'ui.py').read_text(encoding='utf-8-sig')
    body = source[source.index('def run_desktop_app('):]
    assert 'offer_community_once(window, (lambda: _offer_first_run_setup(window))' in body
    assert 'QTimer.singleShot(600, offer_community_then_first_run)' in body
    assert 'QTimer.singleShot(600, lambda: _offer_first_run_setup(window))' not in body


def test_help_menu_row_opens_it(app, monkeypatch):
    from PySide6.QtWidgets import QPushButton
    from twobyteasr.app import help_menu
    from twobyteasr.app.ui import MainWindow
    shown = []
    monkeypatch.setattr(help_menu.CuteMenu, 'exec', lambda menu, *a, **k: shown.append(menu))
    window = _shown_window()
    window.help_button = QPushButton('说明', window)
    for name in ('_show_tutorial_menu', '_open_sample_project', '_next_step_action', '_open_diagnostics_dialog',
                 '_reset_teach_hints'):
        setattr(window, name, lambda *_a: None)
    window._open_community_dialog = lambda: MainWindow._open_community_dialog(window)
    MainWindow._show_help_menu(window)
    rows = [a for a in shown[0].actions() if isinstance(a, help_menu.CuteMenuAction)]
    entry = next(a for a in rows if a.text() == '加入群聊')
    assert entry.caption == '第一时间知道新版，问题直接找我'
    entry.trigger()
    assert isinstance(window.__dict__.get('_community_dialog'), community.CommunityDialog)
    window._community_dialog.close()
    window.close()
