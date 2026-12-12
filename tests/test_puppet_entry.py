"""The two puppet entries (studio/puppet_entry.py), offscreen: 「木偶图层」 in the timeline's "+"
menu and 「做成木偶」 on a picture clip's right-click menu.

They are in the menus only while the core pack can be downloaded. Picking one asks before anything
is downloaded, downloads with a progress window that can be cancelled, and with the pack installed
starts the engine once and names its version in a notice. Failures and their advice are notices
too; the status line only gets short texts that it shows whole. The model root is in tmp_path; the
pack is built here by scripts/build_puppet_pack.py and named by its local path in a lock override,
so nothing needs the network.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from twobyteasr import runtime_paths  # noqa: E402
from twobyteasr.local_models import optional_components as oc  # noqa: E402
from twobyteasr.studio import puppet_entry  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BUILD_SCRIPT = ROOT / 'scripts' / 'build_puppet_pack.py'
CORE = 'puppet-core-pack'
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
LAYER, MAKE = '木偶图层', '做成木偶'


@pytest.fixture(scope='module')
def built_lock(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp('pack')
    done = subprocess.run([sys.executable, '-X', 'utf8', str(BUILD_SCRIPT), '--out', str(out)], cwd=out,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60,
                          creationflags=NO_WINDOW)
    assert done.returncode == 0, done.stdout + done.stderr
    return out / 'optional_components.local.json'


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    (tmp_path / 'models').mkdir()
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path / 'models'))
    monkeypatch.delenv(oc.LOCK_OVERRIDE_ENV, raising=False)
    runtime_paths.reset_runtime_paths()
    puppet_entry.forget_entry_visibility()
    yield
    puppet_entry.forget_entry_visibility()
    runtime_paths.reset_runtime_paths()


@pytest.fixture
def offered(built_lock, monkeypatch) -> Path:
    """puppet-core-pack can be downloaded, from the zip built for this file."""
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(built_lock))
    puppet_entry.forget_entry_visibility()
    return built_lock


@pytest.fixture
def page(tmp_path, monkeypatch):
    """A Studio page on a short film (V1) with a still picture above it (V2)."""
    from PIL import Image
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline import studio_media_pool as pool
    from twobyteasr.timeline.source_selection import SourceInsertCommand, SourceSelection
    from .layer_parity import FPS, SIZE, write_movie
    from .studio_layers import opened
    QApplication.instance() or QApplication([])
    movie = write_movie(tmp_path / 'film.mkv')
    picture = tmp_path / 'portrait.png'
    Image.new('RGBA', (120, 160), (220, 120, 60, 255)).save(picture)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'puppet', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue('cue', 0, 900, '木偶入口')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    still = pool.add_media_asset(project, picture, fingerprint='portrait', duration_ms=5000,
                                 video_metadata=dict(has_video=True, width=120, height=160, fps=30.),
                                 audio_metadata=dict(has_audio=False), materialize_audio=False)
    SourceInsertCommand(project, SourceSelection(still.asset_id, 0, 5000, 'video'), 0, 'new').redo()
    project.validate()
    path = save_project(project, tmp_path / 'puppet.2byteproj')
    with opened(path, monkeypatch) as opened_page:
        yield opened_page


def _picture(page):
    asset = next(a for a in page.project.media_pool if a.canonical_source.endswith('portrait.png'))
    return next((t, c) for t in page.project.video_tracks for c in t.clips if c.asset_id == asset.asset_id)


def _film(page):
    track = page.project.video_tracks[0]
    return track, track.clips[0]


def _plus_action(page, text):
    button = page.timeline_add_track_button
    menu = button.menu()
    QTest.mouseClick(button, Qt.LeftButton)
    QTest.qWait(60)
    found = next((action for action in menu.actions() if action.text() == text), None)
    menu.close()
    return found


def _clip_action(page, monkeypatch, track, clip, text):
    from twobyteasr.studio import studio_video_flow
    shown = []

    class Shown(QMenu):
        def exec(self, *_args):                 # never block the test
            shown.append(self)
    monkeypatch.setattr(studio_video_flow, 'create_studio_menu', lambda parent=None, **_options: Shown(parent))
    page._show_video_track_menu(track.id, clip.id, page.mapToGlobal(page.rect().center()))
    return next((action for action in shown[-1].actions() if action.text() == text), None)


def _wait(condition, seconds=30):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.02)
    assert condition()


def _answer(monkeypatch, answer):
    """Replace the question with one that answers ``answer``; returns the options of every question asked.

    Notices are recorded apart (``_notices``) and never reach this replacement."""
    from twobyteasr.app import candy_message
    asked = []
    monkeypatch.setattr(candy_message, 'ask_candy', lambda parent, **options: asked.append(options) or answer)
    _notices(monkeypatch)
    return asked


def _notices(monkeypatch, page=None):
    """Replace the notice with a recorder of what it would say; with ``page``, also what was up then."""
    from twobyteasr.app import candy_message
    from twobyteasr.app.busy_dialog import BusyDialog
    told = getattr(candy_message.inform_candy, 'told', None)
    if told is not None:
        return told
    told = []

    def record(parent, *, title, heading, detail='', icon=''):
        told.append(dict(parent=parent, title=str(title), heading=str(heading), detail=str(detail),
                         busy=page is not None and any(d.isVisible() for d in page.findChildren(BusyDialog)),
                         guarded=page is not None and getattr(page, '_puppet_entry_running', False)))
    record.told = told
    monkeypatch.setattr(candy_message, 'inform_candy', record)
    return told


def _shown_whole(page, text):
    """The status line shows ``text`` without eliding it (StudioStatusLabel elides at its contents width)."""
    label = page.save_state
    room = label.contentsRect().width()
    return (label.fontMetrics().horizontalAdvance(text) <= room <= label.maximumWidth()
            and label.fontMetrics().elidedText(text, Qt.ElideRight, room) == text)


def _busy_dialogs(page):
    from twobyteasr.app.busy_dialog import BusyDialog
    return [dialog for dialog in page.findChildren(BusyDialog) if dialog.isVisible()]


# ---------------------------------------------------------------- whether the entries are there

def test_no_entries_without_a_downloadable_pack(page, monkeypatch):
    assert puppet_entry.entry_visible() is False
    assert _plus_action(page, LAYER) is None
    assert _plus_action(page, '新建摄像机') is not None
    assert _clip_action(page, monkeypatch, *_picture(page), MAKE) is None


def test_entries_shown_when_offered_and_only_on_still_pictures(page, monkeypatch, offered):
    assert puppet_entry.entry_visible() is True
    assert _plus_action(page, LAYER) is not None
    assert _clip_action(page, monkeypatch, *_picture(page), MAKE) is not None
    assert _clip_action(page, monkeypatch, *_film(page), MAKE) is None


def test_a_broken_override_hides_the_entries(page, monkeypatch, tmp_path):
    broken = tmp_path / 'broken.json'
    broken.write_text('{"puppet-core-pack": ', encoding='utf-8')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(broken))
    puppet_entry.forget_entry_visibility()
    assert puppet_entry.entry_visible() is False
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(tmp_path / 'absent.json'))
    puppet_entry.forget_entry_visibility()
    assert puppet_entry.entry_visible() is False
    assert _plus_action(page, LAYER) is None


def test_visibility_is_read_once_per_run(offered, monkeypatch):
    reads = []
    status = oc.status
    monkeypatch.setattr(oc, 'status', lambda key: reads.append(key) or status(key))
    assert puppet_entry.entry_visible() and puppet_entry.entry_visible()
    assert reads == [CORE]
    puppet_entry.forget_entry_visibility()
    assert puppet_entry.entry_visible() and reads == [CORE, CORE]


# ---------------------------------------------------------------- asking and downloading

def test_later_downloads_nothing(page, monkeypatch, offered):
    from twobyteasr.local_models.optional_components_ui import size_text
    asked = _answer(monkeypatch, 'later')
    _plus_action(page, LAYER).trigger()
    assert len(asked) == 1
    size = size_text(json.loads(offered.read_text(encoding='utf-8'))[CORE]['archive']['size'])
    assert str(asked[0]['detail']) == (f'木偶动画要先下载核心包（约 {size}，只下载一次）：'
                                       '给立绘放图钉，让头发和衣摆摆动。不下载不影响其他功能。')
    assert [str(choice.title) for choice in asked[0]['choices']] == ['下载', '以后再说']
    QTest.qWait(200)
    assert not _busy_dialogs(page) and oc.status(CORE) == 'missing'
    assert not (oc.components_root() / '.downloads' / CORE).exists()


def test_download_installs_and_says_it_is_ready(page, monkeypatch, offered):
    told = _notices(monkeypatch, page)
    asked = _answer(monkeypatch, 'download')
    _clip_action(page, monkeypatch, *_picture(page), MAKE).trigger()
    assert len(asked) == 1
    _wait(lambda: page.save_state.text() == '木偶核心包已就绪')
    assert oc.status(CORE) == 'ready' and not _busy_dialogs(page)
    assert _shown_whole(page, page.save_state.text())
    QTest.qWait(100)
    assert told == []                                       # the short status is enough


def test_progress_window_cancels_and_a_second_pick_waits(page, monkeypatch, offered):
    asked = _answer(monkeypatch, 'download')

    def slow_install(component_id, *, progress, cancelled):
        progress(10, 100)
        deadline = time.monotonic() + 20
        while not cancelled():
            if time.monotonic() > deadline:
                raise oc.ComponentError('download_failed', 'the test did not cancel')
            time.sleep(.01)
        raise oc.ComponentError('cancelled', '已取消安装')
    monkeypatch.setattr(oc, 'install', slow_install)
    _plus_action(page, LAYER).trigger()
    _wait(lambda: _busy_dialogs(page) and _busy_dialogs(page)[0].value() == 10)
    [dialog] = _busy_dialogs(page)
    assert dialog.label.text() == '正在下载木偶动画核心包' and dialog.cancel_button.text() == '取消'
    _plus_action(page, LAYER).trigger()                     # while it downloads: no second question
    assert len(asked) == 1
    dialog.cancel_button.click()
    _wait(lambda: page.save_state.text() == '已取消下载')
    assert oc.status(CORE) == 'missing' and not _busy_dialogs(page)
    assert _shown_whole(page, page.save_state.text())
    assert _notices(monkeypatch) == []


@pytest.mark.parametrize('code, said', [('download_failed', '没有下载完成，请检查网络后再试'),
                                        ('bad_archive', '下载的文件有问题，请重新下载'),
                                        ('io', '读写文件失败，请检查磁盘空间和文件权限'),
                                        ('busy', '这个组件正在安装或卸载，请等它结束')])
def test_failed_download_says_why_in_a_notice(page, monkeypatch, offered, code, said):
    told = _notices(monkeypatch, page)
    asked = _answer(monkeypatch, 'download')

    def failing(component_id, *, progress, cancelled):
        raise oc.ComponentError(code, 'test')
    monkeypatch.setattr(oc, 'install', failing)
    _plus_action(page, LAYER).trigger()
    _wait(lambda: told)
    [notice] = told
    assert (notice['title'], notice['heading'], notice['detail']) == ('木偶动画', '木偶动画核心包没有下载完成', said)
    assert notice['parent'] is page.window()
    assert not notice['busy'] and not notice['guarded']     # progress window gone, entry free again
    assert '木偶' not in page.save_state.text()               # the notice says it; the status line does not
    again = _answer(monkeypatch, 'later')
    _plus_action(page, LAYER).trigger()                     # picked again after the notice: asks again
    assert len(asked) == 1 and len(again) == 1


def test_outdated_pack_asks_to_update(page, monkeypatch, offered, tmp_path):
    from twobyteasr.local_models.optional_components_ui import size_text
    oc.install(CORE)
    lock = json.loads(offered.read_text(encoding='utf-8'))
    lock[CORE]['version'] = '9.9.9'
    newer = tmp_path / 'newer.json'
    newer.write_text(json.dumps(lock, ensure_ascii=False), encoding='utf-8', newline='\n')
    monkeypatch.setenv(oc.LOCK_OVERRIDE_ENV, str(newer))
    assert oc.status(CORE) == 'outdated'
    asked = _answer(monkeypatch, 'later')
    _plus_action(page, LAYER).trigger()
    size = size_text(lock[CORE]['archive']['size'])
    assert str(asked[0]['detail']) == f'木偶动画核心包有新版本，要先更新（约 {size}）。不下载不影响其他功能。'
    assert [str(choice.title) for choice in asked[0]['choices']] == ['更新', '以后再说']


# ---------------------------------------------------------------- installed: start the engine once

def test_installed_pack_starts_the_engine_and_names_its_version(page, monkeypatch, offered):
    from twobyteasr.puppet import engine_process
    if engine_process.node_binary() is None:
        pytest.skip('the app-owned Node (tools/node) is not in this tree: no engine can be started')
    oc.install(CORE)
    started = []
    original = subprocess.Popen

    class Recording(original):
        def __init__(self, args, *rest, **options):
            super().__init__(args, *rest, **options)
            if Path(str(list(args)[0])).stem.lower() == 'node':
                started.append(self)
    monkeypatch.setattr(subprocess, 'Popen', Recording)
    told = _notices(monkeypatch, page)
    asked = _answer(monkeypatch, 'later')
    try:
        _plus_action(page, LAYER).trigger()
        _plus_action(page, LAYER).trigger()                 # while the engine starts: nothing more
        _wait(lambda: told)
        version = json.loads(offered.read_text(encoding='utf-8'))[CORE]['version']
        [notice] = told
        assert (notice['title'], notice['heading'], notice['detail']) == (
            '木偶动画', '木偶动画核心包已就绪', f'引擎 {version}。图钉工具还在制作中。')
        assert notice['parent'] is page.window() and not notice['guarded']
        assert asked == [] and len(started) == 1 and '木偶' not in page.save_state.text()
        _wait(lambda: started[0].poll() is not None, 5)
    finally:
        for process in started:
            if process.poll() is None:
                process.kill()
                process.wait(10)


def test_installed_pack_that_cannot_start_says_why(page, monkeypatch, offered):
    oc.install(CORE)
    entry = oc.install_dir(CORE) / 'engine' / 'index.ts'
    data = bytearray(entry.read_bytes())
    data[0] ^= 0x01
    entry.write_bytes(bytes(data))
    told = _notices(monkeypatch, page)
    _answer(monkeypatch, 'later')
    _clip_action(page, monkeypatch, *_picture(page), MAKE).trigger()
    _wait(lambda: told)
    [notice] = told
    assert (notice['title'], notice['heading'], notice['detail']) == (
        '木偶动画', '木偶动画核心包不能启动', '木偶动画核心包的文件和登记的不一样，请重新下载')
    assert not notice['guarded']


def test_unexpected_engine_failure_shows_a_plain_sentence_and_logs_the_traceback(page, monkeypatch, offered, caplog):
    from twobyteasr.puppet import engine_process
    oc.install(CORE)

    def broken(**_options):
        raise RuntimeError(r'raw detail C:\Users\someone\secret')
    monkeypatch.setattr(engine_process, 'start', broken)
    told = _notices(monkeypatch, page)
    _answer(monkeypatch, 'later')
    with caplog.at_level(logging.ERROR, logger='twobyteasr.studio.puppet_entry'):
        _plus_action(page, LAYER).trigger()
        _wait(lambda: told)
    [notice] = told
    assert (notice['title'], notice['heading'], notice['detail']) == (
        '木偶动画', '木偶动画核心包不能启动', '检查引擎时出了意外的问题，详细情况已写进程序日志')
    assert 'raw detail' in caplog.text and 'Traceback' in caplog.text
    assert not notice['guarded']


def test_every_puppet_string_in_the_catalogs_is_still_used():
    """A catalogue entry about puppets that no source text uses any more is left over from an earlier wording."""
    used = '\n'.join(path.read_text(encoding='utf-8') for path in (ROOT / 'twobyteasr').rglob('*.py'))
    used += (ROOT / 'dependencies.lock.json').read_text(encoding='utf-8')
    for name in ('en', 'ja'):
        catalog = json.loads((ROOT / 'twobyteasr' / 'locales' / f'{name}.json').read_text(encoding='utf-8'))
        assert [key for key in catalog if '木偶' in key and key not in used] == [], name


# ---------------------------------------------------------------- what the status line and notices show

def test_short_statuses_fit_the_status_line_in_each_language(page):
    """木偶核心包已就绪 and its translations are shown whole; 已取消下载 in Chinese (its other
    translations are the components page's, shared and older)."""
    catalogs = {name: json.loads((ROOT / 'twobyteasr' / 'locales' / f'{name}.json').read_text(encoding='utf-8'))
                for name in ('en', 'ja')}
    texts = ['木偶核心包已就绪', '已取消下载'] + [catalog['木偶核心包已就绪'] for catalog in catalogs.values()]
    assert [text for text in texts if not _shown_whole(page, text)] == []


def test_a_notice_whose_window_closes_while_open_raises_nothing():
    """The page (and its window) may be closed while a notice is open: the notice goes with it."""
    from shiboken6 import delete, isValid
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.candy_message import CandyMessage
    QApplication.instance() or QApplication([])
    window = QWidget()
    window.resize(400, 300)
    window.show()

    class Page:
        def window(self):
            return window
    seen = []

    def close_under_it():
        if any(isinstance(w, CandyMessage) and w.isVisible() for w in QApplication.topLevelWidgets()):
            seen.append(True)
            poll.stop()
            delete(window)
    def never_hang():                                       # if the notice was not found, answer it
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, CandyMessage) and widget.isVisible():
                widget.reject()
    poll = QTimer()
    poll.setInterval(30)
    poll.timeout.connect(close_under_it)
    poll.start()
    QTimer.singleShot(10_000, never_hang)
    puppet_entry._notice(Page(), '木偶动画核心包不能启动', '原因')
    poll.stop()
    assert seen and not isValid(window)
