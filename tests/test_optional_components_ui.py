"""The 扩展组件 page of the model workshop and its rows in storage management (2026-12-10).

Every test points the model root at tmp_path. Tests that offer a component
write a lock override whose puppet-core-pack archive is a zip built here and
named by its local path, so installing needs no network.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from twobyteasr.local_models import optional_components as oc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CORE = 'puppet-core-pack'
UI_MODULE = 'twobyteasr.local_models.optional_components_ui'
ROLES = ['primary', 'timeline', 'review', 'api']


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _core_entry(folder: Path, version='0.1.0') -> dict:
    files = {'engine/index.ts': b'export const protocol = 1;\n', 'LICENSES/GPL-3.0.txt': b'GNU GPL\n'}
    rows = [{'path': name, 'size': len(data), 'sha256': _sha(data)} for name, data in files.items()]
    path = folder / f'{CORE}-{version}.zip'
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as bundle:
        bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': version, 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
    data = path.read_bytes()
    return {'title': '木偶动画核心包', 'summary': '测试用的核心包', 'version': version,
            'license': 'GPL-3.0-only', 'entry': 'engine/index.ts', 'entry_sha256': _sha(files['engine/index.ts']),
            'archive': {'file': path.name, 'sha256': _sha(data), 'size': len(data), 'sources': [str(path)]}}


def _use_lock(tmp_path, monkeypatch, entries) -> Path:
    path = tmp_path / 'optional_components.local.json'
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(path))
    return path


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    from twobyteasr.runtime_paths import MODEL_ROOT_ENV, USER_DATA_ENV, reset_runtime_paths
    (tmp_path / 'models').mkdir()
    monkeypatch.setenv('TWOBYTEASR_TEST_ROOT', str(tmp_path))
    monkeypatch.setenv(MODEL_ROOT_ENV, str(tmp_path / 'models'))
    monkeypatch.setenv(USER_DATA_ENV, str(tmp_path / 'local'))
    monkeypatch.delenv(oc.LOCK_OVERRIDE_ENV, raising=False)
    reset_runtime_paths()
    yield
    reset_runtime_paths()


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def offer(tmp_path, monkeypatch):
    """puppet-core-pack can be downloaded, from a zip on this machine."""
    entry = _core_entry(tmp_path / 'pack')
    _use_lock(tmp_path, monkeypatch, {CORE: entry})
    return entry


def _wait(app, condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.02)
    assert condition()


def _settle(app, rounds=6):
    for _ in range(rounds):
        app.processEvents()


def _page(app):
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage
    page = ModelWorkshopPage(ROOT, {'models': {}})
    page.resize(1600, 900)
    page.show()
    _settle(app)
    return page


def _close(app, widget):
    widget.close()
    widget.deleteLater()
    app.processEvents()


def _shown_cards(page) -> list[str]:
    layout = page.card_layout
    widgets = [layout.itemAt(index).widget() for index in range(layout.count())]
    return [widget.model.key for widget in widgets
            if widget is not None and hasattr(widget, 'model') and not widget.isHidden()]


def _extension_tab(page):
    found = [button for button in page.findChildren(QPushButton, 'workshopTab') if button.text() == '扩展组件']
    return found[0] if found else None


def _shown_button(card) -> QPushButton:
    shown = [button for button in card.findChildren(QPushButton) if not button.isHidden()]
    assert len(shown) == 1, [button.text() for button in shown]
    return shown[0]


# ---------------------------------------------------------------- the panel

def test_size_text():
    from twobyteasr.local_models.optional_components_ui import size_text
    assert size_text(12_900_000) == '12.3 MB'
    assert size_text(1_503_238_554) == '1.4 GB'


def test_panel_lists_only_available(app, offer):
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel, available_ids
    assert available_ids() == [CORE]
    panel = ComponentsPanel()
    try:
        assert panel.card_ids() == [CORE]
    finally:
        _close(app, panel)


def test_broken_registry_shows_nothing(app, tmp_path, monkeypatch):
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel, available_ids
    path = tmp_path / 'broken.json'
    path.write_text('{"puppet-core-pack": ', encoding='utf-8')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(path))
    assert available_ids() == []
    panel = ComponentsPanel()
    try:
        assert panel.card_ids() == []
    finally:
        _close(app, panel)
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(tmp_path / 'absent.json'))
    assert available_ids() == []
    page = _page(app)
    try:
        assert _extension_tab(page) is None
    finally:
        _close(app, page)


def test_card_states_follow_status(app, offer, tmp_path):
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel, size_text
    panel = ComponentsPanel()
    try:
        card = panel._cards[CORE]
        assert (card.title_label.text(), card.summary.text(), card.version_label.text()) == (
            '木偶动画核心包', '测试用的核心包', '版本 0.1.0')
        assert card.size_label.text() == size_text(offer['archive']['size'])  # the download, before installing
        assert (card.state.text(), _shown_button(card).text()) == ('未安装', '下载')
        staged = oc.components_root() / '.downloads' / CORE
        staged.mkdir(parents=True)
        (staged / 'part').write_bytes(b'x')
        panel.refresh()
        assert (card.state.text(), _shown_button(card).text()) == ('下载未完成', '继续下载')
        (staged / 'part').unlink()
        oc.install(CORE)
        panel.refresh()
        assert (card.state.text(), _shown_button(card).text()) == ('已就绪', '卸载')
        assert card.size_label.text() == size_text(oc.installed_size(CORE))
        record = oc.components_root() / CORE / 'installed.json'
        payload = json.loads(record.read_text(encoding='utf-8'))
        payload['version'] = '0.0.9'
        record.write_text(json.dumps(payload), encoding='utf-8')
        panel.refresh()
        assert (card.state.text(), _shown_button(card).text()) == ('需要更新', '更新')
    finally:
        _close(app, panel)


def test_install_thread_reports_ready(app, offer):
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel, InstallThread
    panel = ComponentsPanel()
    thread = InstallThread(CORE)
    results, progress = [], []
    thread.finished_with.connect(results.append)
    thread.progress.connect(lambda done, total: progress.append((done, total)))
    try:
        thread.start()
        _wait(app, lambda: results)
        assert thread.wait(10_000)
        assert results == [''] and oc.status(CORE) == 'ready'
        size = offer['archive']['size']
        assert progress and progress[-1] == (size, size)
        panel.refresh()
        assert _shown_button(panel._cards[CORE]).text() == '卸载'
    finally:
        thread.wait(10_000)
        _close(app, panel)


def test_progress_survives_sizes_over_two_gigabytes(app):
    from twobyteasr.local_models.optional_components_ui import InstallThread
    thread = InstallThread(CORE)
    seen = []
    thread.progress.connect(lambda done, total: seen.append((done, total)))
    thread._report(3_000_000_000, 6_000_000_000)
    _settle(app)
    assert seen == [(3_000_000_000, 6_000_000_000)]


def test_card_download_shows_progress_and_cancel(app, offer, monkeypatch):
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel
    calls = []

    def slow_install(component_id, *, progress, cancelled):
        calls.append(component_id)
        progress(10, 100)
        deadline = time.monotonic() + 20
        while not cancelled():
            if time.monotonic() > deadline:
                raise oc.ComponentError('download_failed', 'test did not cancel')
            time.sleep(.01)
        raise oc.ComponentError('cancelled', '已取消安装')

    monkeypatch.setattr(oc, 'install', slow_install)
    panel = ComponentsPanel()
    try:
        card = panel._cards[CORE]
        _shown_button(card).click()
        _wait(app, lambda: card.progress.value() > 0)
        assert calls == [CORE]
        assert not card.progress.isHidden() and not card.cancel_button.isHidden() and card.action.isHidden()
        assert card.cancel_button.text() == '取消'
        card.cancel_button.click()
        _wait(app, lambda: card.worker is None)
        assert card.progress.isHidden() and card.cancel_button.isHidden()
        assert _shown_button(card).text() == '下载' and card.note.text() == '已取消下载'
    finally:
        if panel._cards[CORE].worker is not None:
            panel._cards[CORE].worker.cancel()
            panel._cards[CORE].worker.wait(10_000)
        _close(app, panel)


def test_card_installs_and_asks_before_uninstalling(app, offer, monkeypatch):
    from twobyteasr.app import candy_message
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel
    answers, asked = ['cancel', 'remove'], []
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: asked.append(options) or answers.pop(0))
    panel = ComponentsPanel()
    try:
        card = panel._cards[CORE]
        _shown_button(card).click()
        _wait(app, lambda: card.worker is None and oc.status(CORE) == 'ready')
        assert _shown_button(card).text() == '卸载' and card.state.text() == '已就绪'
        _shown_button(card).click()  # answered 取消: nothing removed
        assert len(asked) == 1 and card.worker is None and oc.status(CORE) == 'ready'
        _shown_button(card).click()
        _wait(app, lambda: card.worker is None and oc.status(CORE) == 'missing')
        assert len(asked) == 2 and '木偶动画核心包' in str(asked[-1]['heading'])
        assert _shown_button(card).text() == '下载' and card.state.text() == '未安装'
    finally:
        _close(app, panel)


# ---------------------------------------------------------------- the workshop tab bar

@pytest.mark.parametrize('offered', [False, True], ids=['nothing-offered', 'offered-not-installed'])
def test_opening_the_workshop_loads_starts_and_connects_nothing_for_components(app, tmp_path, monkeypatch, offered):
    """With nothing offered there is no 扩展组件 tab. With the core pack offered but not installed the tab
    is there; either way opening the workshop loads neither the components page nor anything of
    twobyteasr.puppet, starts no process and opens no connection."""
    from twobyteasr.local_models import model_workshop as mw
    from .optional_component_locks import NOTHING_OFFERED, core_offered, count_processes_and_connections, write_lock
    entries = core_offered(tmp_path / 'pack') if offered else NOTHING_OFFERED
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(write_lock(tmp_path / 'lock.json', entries)))
    assert oc.status(CORE) == ('missing' if offered else 'unavailable')
    monkeypatch.delitem(sys.modules, UI_MODULE, raising=False)
    puppet_before = {name for name in sys.modules if name.startswith('twobyteasr.puppet')}
    started, connected = count_processes_and_connections(monkeypatch)
    page = _page(app)
    try:
        assert (_extension_tab(page) is not None) is offered
        assert (page.__dict__.get('components_tab') is not None) is offered
        assert [button.property('role') for button in page.tab_group.buttons()] == ROLES
        for role in ROLES:
            expected = sum(1 for model in mw.MODELS
                           if mw.model_platform_available(model) and role in mw._browser_groups(model))
            assert page.tab_counts[role].text() == str(expected)
        assert UI_MODULE not in sys.modules
        assert {name for name in sys.modules if name.startswith('twobyteasr.puppet')} == puppet_before
        assert started == [] and connected == []
    finally:
        _close(app, page)


def test_components_tab_hides_the_model_tools_and_puts_them_back(app, offer, monkeypatch):
    """While 扩展组件 shows, the search box, 排序与筛选, 模型详情 and the model detail column are hidden;
    any speech tab (clicked or chosen by code) brings back exactly what was there, also after the
    window was resized meanwhile."""
    page = _page(app)
    try:
        split = page._responsive_split
        tools = {'search': page.search, 'sort': page.sort_filter_button, 'details': page.compact_details_button,
                 'detail column': page._responsive_detail}

        def shown():
            return {name: widget.isVisible() for name, widget in tools.items()}
        primary = next(b for b in page.tab_group.buttons() if b.property('role') == 'primary')
        timeline = next(b for b in page.tab_group.buttons() if b.property('role') == 'timeline')
        page._view_model(_shown_cards(page)[1])
        page.search.setText('转写')
        _settle(app)
        before = shown()
        assert before == {'search': True, 'sort': True, 'details': False, 'detail column': True}
        sizes, selected, cards = split.sizes(), page.detail_model_key, _shown_cards(page)
        chips, sort_mode = set(page._filter_chips), page._sort_mode
        button = _extension_tab(page)

        button.click()
        _settle(app)
        assert page.components_panel.isVisible()
        assert shown() == dict.fromkeys(tools, False)
        assert page.ai_segmentation_button.isVisible() and page.task_settings_button.isVisible()
        for left in (page.ai_segmentation_button, page.task_settings_button):   # not stretched into the search's room
            assert left.width() <= left.sizeHint().width() + 2, (left.text(), left.width(), left.sizeHint().width())
        page.resize(1640, 900)                                   # a resize while the panel shows keeps them hidden
        _settle(app)
        assert shown() == dict.fromkeys(tools, False)
        page.resize(1600, 900)
        _settle(app)
        primary.click()
        _settle(app)
        assert shown() == before and split.sizes() == sizes
        assert page.search.text() == '转写' and page.detail_model_key == selected and _shown_cards(page) == cards
        assert page._filter_chips == chips and page._sort_mode == sort_mode

        button.click()
        _settle(app)
        page._set_role('timeline')                               # chosen by code
        _settle(app)
        assert timeline.isChecked() and shown() == before

        page.resize(1200, 900)                                   # laptop width: details open on demand
        _settle(app)
        compact = shown()
        assert compact == {'search': True, 'sort': True, 'details': True, 'detail column': False}
        button.click()
        _settle(app)
        assert shown() == dict.fromkeys(tools, False)
        page.resize(1600, 900)                                   # widened while the panel shows
        _settle(app)
        assert shown() == dict.fromkeys(tools, False)
        primary.click()
        _settle(app)
        assert shown() == before                                 # what the width calls for now
    finally:
        _close(app, page)


def test_components_tab_has_no_room_for_a_count(app, offer):
    """The speech tabs keep room on the right for their count badge; 扩展组件 has no count."""
    page = _page(app)
    try:
        button = _extension_tab(page)
        probe = QPushButton(button.text(), button.parentWidget())
        probe.setObjectName('workshopTab')
        probe.ensurePolished()
        button.ensurePolished()
        assert probe.sizeHint().width() - button.sizeHint().width() >= 24
        probe.deleteLater()
    finally:
        _close(app, page)


def test_workshop_extension_tab_keeps_roles(app, offer, monkeypatch):
    monkeypatch.delitem(sys.modules, UI_MODULE, raising=False)
    page = _page(app)
    try:
        scroll = page._drag_scroll.scroll
        before = _shown_cards(page)
        assert before
        button = _extension_tab(page)
        assert button is not None and button not in page.tab_group.buttons()
        assert [b.property('role') for b in page.tab_group.buttons()] == ROLES
        assert UI_MODULE not in sys.modules  # built on the first click only
        tabs = page.findChild(type(button.parentWidget()), 'workshopTabBar').layout()
        api = next(b for b in page.tab_group.buttons() if b.property('role') == 'api')
        assert tabs.indexOf(button) == tabs.indexOf(api) + 1

        roles_set = []
        set_role = page._set_role
        page._set_role = lambda role: roles_set.append(role) or set_role(role)  # the page is thrown away after
        button.click()
        _settle(app)
        assert page.browser_role in set(ROLES) and roles_set == []
        panel = page.components_panel
        assert panel.isVisible() and not scroll.isVisible()
        assert button.isChecked() and page.tab_group.checkedButton() is None
        assert panel.card_ids() == [CORE]
        button.click()  # clicking it again keeps the page
        assert button.isChecked() and panel.isVisible() and page.components_panel is panel

        primary = next(b for b in page.tab_group.buttons() if b.property('role') == 'primary')
        primary.click()
        _settle(app)
        assert page.browser_role == 'primary' and primary.isChecked() and not button.isChecked()
        assert scroll.isVisible() and not panel.isVisible()
        assert _shown_cards(page) == before

        # Another speech tab, or a role chosen by code, also brings the model list back.
        button.click()
        timeline = next(b for b in page.tab_group.buttons() if b.property('role') == 'timeline')
        timeline.click()
        _settle(app)
        assert page.browser_role == 'timeline' and scroll.isVisible() and not panel.isVisible()
        button.click()
        page._set_role('api')
        _settle(app)
        assert page.browser_role == 'api' and scroll.isVisible() and not panel.isVisible()
        assert not button.isChecked() and api.isChecked()
    finally:
        _close(app, page)


# ---------------------------------------------------------------- storage management

def _storage_dialog(app, tmp_path, monkeypatch):
    from twobyteasr.local_models.model_storage import ModelStorageDialog
    from twobyteasr.recognition import mfa_aligner
    monkeypatch.setenv(mfa_aligner.PREFIX_ENV, str(tmp_path / 'no-mfa'))
    dialog = ModelStorageDialog(ROOT, (), lambda: set(), lambda *a: None, lambda *a: None)
    _wait(app, lambda: dialog._scanner is None)
    return dialog


def _shown_texts(dialog) -> list[str]:
    return [label.text() for label in dialog.findChildren(QLabel) if label.isVisibleTo(dialog)]


def test_storage_lists_installed_component(app, offer, tmp_path, monkeypatch):
    from twobyteasr.app import candy_message
    oc.install(CORE)
    asked = []
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: asked.append(options) or 'remove')
    dialog = _storage_dialog(app, tmp_path, monkeypatch)
    try:
        assert '木偶动画核心包' in _shown_texts(dialog)
        uninstall = [b for b in dialog.findChildren(QPushButton) if b.text() == '卸载' and b.isVisibleTo(dialog)]
        assert len(uninstall) == 1
        uninstall[0].click()
        assert len(asked) == 1
        _wait(app, lambda: dialog._action_worker is None and dialog._scanner is None
              and oc.status(CORE) == 'missing')
        _wait(app, lambda: '木偶动画核心包' not in _shown_texts(dialog))
    finally:
        _close(app, dialog)


RAW = r'删除「木偶动画核心包」失败：[WinError 32] C:\Users\someone\models\components'
REMOVAL_IO = '文件正被使用或没有权限，关闭正在用它的窗口后再试'


def _failing_remove(component_id):
    raise oc.ComponentError('io', RAW)


def test_card_removal_failure_says_what_to_do_and_logs_the_detail(app, offer, monkeypatch, caplog):
    from twobyteasr.app import candy_message
    from twobyteasr.local_models.optional_components_ui import ComponentsPanel
    oc.install(CORE)
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: 'remove')
    monkeypatch.setattr(oc, 'remove', _failing_remove)
    panel = ComponentsPanel()
    try:
        card = panel._cards[CORE]
        with caplog.at_level(logging.WARNING):
            _shown_button(card).click()
            _wait(app, lambda: card.worker is None and not card.note.isHidden())
        assert card.note.text() == REMOVAL_IO and card.note.toolTip() == ''
        assert 'WinError 32' in caplog.text
        assert (card.state.text(), _shown_button(card).text()) == ('已就绪', '卸载')
    finally:
        _close(app, panel)


def test_storage_removal_failure_shows_advice_not_the_raw_error(app, offer, tmp_path, monkeypatch, caplog):
    from twobyteasr.app import candy_message
    from twobyteasr.local_models import removal_prompts
    oc.install(CORE)
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: 'remove')
    monkeypatch.setattr(oc, 'remove', _failing_remove)
    warned = []                             # the candy notice (2026-12-10): its heading and its one sentence

    def notice(prompt):
        warned.append((prompt.heading.text(), prompt.sentences[0].text()))
        return 'ok'
    monkeypatch.setattr(removal_prompts.RemovalPrompt, 'exec', notice)
    dialog = _storage_dialog(app, tmp_path, monkeypatch)
    try:
        uninstall = [b for b in dialog.findChildren(QPushButton) if b.text() == '卸载' and b.isVisibleTo(dialog)]
        with caplog.at_level(logging.WARNING):
            uninstall[0].click()
            _wait(app, lambda: warned and dialog._action_worker is None)
        assert warned == [('卸载失败', REMOVAL_IO)]
        assert 'WinError 32' in caplog.text
        assert oc.status(CORE) == 'ready'
    finally:
        _close(app, dialog)


def test_failure_text_for_a_removal():
    from twobyteasr.local_models.optional_components_ui import failure_text
    assert failure_text('io', removal=True) == REMOVAL_IO
    assert failure_text('busy', removal=True) == '这个组件正在安装或卸载，请等它结束'
    assert failure_text('unknown', removal=True) == '这个组件现在不能卸载'
    assert failure_text('io') == '读写文件失败，请检查磁盘空间和文件权限'      # an install keeps its wording


def test_storage_without_installed_components_does_not_load_the_page(app, offer, tmp_path, monkeypatch):
    monkeypatch.delitem(sys.modules, UI_MODULE, raising=False)
    dialog = _storage_dialog(app, tmp_path, monkeypatch)
    try:
        assert '木偶动画核心包' not in _shown_texts(dialog)
        assert UI_MODULE not in sys.modules
    finally:
        _close(app, dialog)
