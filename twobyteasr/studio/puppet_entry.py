"""The ways into puppet animation: 「木偶图层」 in the timeline's "+" menu and 「做成木偶」 on a
still picture's right-click menu (2026-12-10, phase 0).

Both are in their menus only while the core pack can be downloaded or is installed
(``entry_visible``). No build ships the pack's archive yet, so without the local lock override
(``optional_components.LOCK_OVERRIDE_ENV``) neither shows. The menus import this module only
while they are built, and it imports nothing of ``twobyteasr.puppet`` and starts nothing until
the user picks an entry.

Picking one: with the pack installed, the engine is started on a thread and closed again and a
notice says it is ready (the pin tool comes later) or why it cannot start. Otherwise the app asks
once and downloads only on 下载 / 更新, with a progress window that can cancel, as the SAM 2.1
download does (studio/sam2_setup.py). A pick while either is running does nothing.

What the user has to read (a failure and its advice, the engine's version) is a notice; the
status line, 110-220 px wide and eliding, only gets the short 木偶核心包已就绪 / 已取消下载.
"""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Slot

from ..i18n import tr
from ..local_models import optional_components

CORE = 'puppet-core-pack'   # puppet/engine_process.CORE; not imported, so building a menu never loads the puppet package
_RUNNING = '_puppet_entry_running'
_log = logging.getLogger(__name__)
_visible: bool | None = None


def entry_visible() -> bool:
    """Whether the core pack can be downloaded or is installed; the registry is read once per run."""
    global _visible
    if _visible is None:
        try:
            _visible = optional_components.status(CORE) != 'unavailable'
        except Exception as exc:  # a broken lock or override hides the entries and never breaks a menu
            _log.warning('puppet animation entries are hidden: %s', exc)
            _visible = False
    return _visible


def forget_entry_visibility() -> None:
    """Read the registry again at the next ``entry_visible`` (for tests that change the lock override)."""
    global _visible
    _visible = None


def open_entry(page) -> None:
    """What both menu entries do."""
    if getattr(page, _RUNNING, False):
        return
    from ..local_models.optional_components_ui import failure_text
    try:
        item = optional_components.component(CORE)
        state = optional_components.status(CORE)
    except Exception as exc:
        _log.warning('puppet animation entry: the component registry cannot be read: %s', exc)
        _notice(page, tr('木偶动画核心包'), failure_text('unavailable'))
        return
    if state == 'ready':
        _check_engine(page)
    elif state == 'unavailable' or item.archive is None:
        _notice(page, tr('木偶动画核心包'), failure_text('unavailable'))
    else:
        _offer_download(page, item, state)


def _notice(page, heading, detail) -> None:
    """A message the user has to read, as a notice on the page's window (GUI thread only).

    Always the caller's last step: the page may be closed while the notice is open, so nothing of
    it is used afterwards. A window closed under the notice takes the notice with it.
    """
    from shiboken6 import isValid
    from ..app.candy_message import inform_candy
    window = page.window()
    try:
        inform_candy(window, title=tr('木偶动画'), heading=heading, detail=detail, icon='fa5s.puzzle-piece')
    except RuntimeError:
        if isValid(window):
            raise                                   # only the notice's own window going away is expected


def _offer_download(page, item, state: str) -> None:
    from ..app.candy_message import CandyChoice, ask_candy
    from ..local_models.storage_leftovers import size_text
    size = size_text(item.archive.size)
    if state == 'outdated':
        detail = tr('木偶动画核心包有新版本，要先更新（约 {size}）。不下载不影响其他功能。', size=size)
        action = tr('更新')
    else:
        detail = tr('木偶动画要先下载核心包（约 {size}，只下载一次）：给立绘放图钉，让头发和衣摆摆动。不下载不影响其他功能。',
                    size=size)
        action = tr('下载')
    setattr(page, _RUNNING, True)
    try:
        answer = ask_candy(page, title=tr('木偶动画'), heading=tr(item.title), detail=detail,
                           icon='fa5s.puzzle-piece', default='download', cancel_value='later',
                           choices=[CandyChoice('download', str(action), tone='save', icon='fa5s.download'),
                                    CandyChoice('later', str(tr('以后再说')), tone='back', icon='fa5s.clock')])
    finally:
        setattr(page, _RUNNING, False)
    if answer == 'download':
        _Download(page)


class _Download(QObject):
    """One install of the core pack after the user said 下载 / 更新: progress window, cancel, result line."""

    def __init__(self, page):
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        from ..local_models.optional_components_ui import InstallThread
        self.page = page
        setattr(page, _RUNNING, True)
        thread = self.install = InstallThread(CORE)   # no parent: the components module keeps it until it ends
        self.progress = BusyDialog(tr('正在下载木偶动画核心包'), tr('取消'), 0, 100, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.setMinimumDuration(0)
        self.progress.canceled.connect(thread.cancel)
        page.destroyed.connect(lambda *_: thread.cancel())
        thread.progress.connect(self._advance)
        thread.finished_with.connect(self._finish)
        self.progress.show()
        thread.start()

    @Slot('qlonglong', 'qlonglong')
    def _advance(self, done, total) -> None:
        self.progress.setValue(min(99, int(done * 100 / total)) if total > 0 else 0)

    @Slot(str)
    def _finish(self, code: str) -> None:
        from ..local_models.optional_components_ui import failure_text
        page = self.page
        try:
            self.progress.close()                   # gone before any notice
            self.progress.deleteLater()
            self.deleteLater()
        finally:
            setattr(page, _RUNNING, False)
        if not code:
            page._show_studio_hint(tr('木偶核心包已就绪'))   # no notice: picking the entry again goes on
        elif code == 'cancelled':
            page._show_studio_hint(tr('已取消下载'))
        else:
            _log.warning('puppet core pack install failed (%s): %s', code, self.install.message)
            _notice(page, tr('木偶动画核心包没有下载完成'), failure_text(code))


def _check_engine(page) -> None:
    """Start the engine on a thread, close it again, and say in a notice how it went."""
    setattr(page, _RUNNING, True)
    outcome = {}

    def work():
        try:
            from ..puppet import engine_process
            try:
                with engine_process.start() as engine:
                    outcome['version'] = str(engine.info.get('engine') or '?')
            except engine_process.EngineUnavailable as exc:
                outcome['error'] = str(exc)            # already a translated sentence
        except Exception:  # never raised on a thread: the notice gets a plain sentence, the log the traceback
            _log.exception('puppet engine check failed')
            outcome['unexpected'] = True

    worker = threading.Thread(target=work, name='puppet-engine-check', daemon=True)
    timer = QTimer(page)
    timer.setInterval(50)

    def collect():
        if worker.is_alive():
            return
        try:
            timer.stop()
            timer.deleteLater()
        finally:
            setattr(page, _RUNNING, False)
        if outcome.get('unexpected'):
            _notice(page, tr('木偶动画核心包不能启动'), tr('检查引擎时出了意外的问题，详细情况已写进程序日志'))
        elif 'error' in outcome:
            _notice(page, tr('木偶动画核心包不能启动'), outcome['error'])
        else:
            _notice(page, tr('木偶动画核心包已就绪'), tr('引擎 {version}。图钉工具还在制作中。', version=outcome['version']))

    timer.timeout.connect(collect)
    worker.start()
    timer.start()
