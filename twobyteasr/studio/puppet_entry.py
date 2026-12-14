"""The ways into puppet animation: 「做成木偶」 on a still picture's right-click menu (2026-12-10), and
「导入分层角色…」 on every video track's and in the media pool's 新建 menu (2026-12-12, ``puppet_import``).

They are in the menus only while the core pack can be downloaded or is installed (``entry_visible``). No
build ships the pack's archive yet, so without the local lock override
(``optional_components.LOCK_OVERRIDE_ENV``) they do not show. The menu imports this module only
while it is built, and it imports nothing of ``twobyteasr.puppet`` and starts nothing until the
user picks an entry.

Picking one: with the pack installed, the picture is made a puppet (``puppet_make``) or the file is
asked for. Otherwise the app asks once and downloads only on 下载 / 更新, with a progress window that can
cancel, as the SAM 2.1 download does (studio/sam2_setup.py). A pick while either is running starts nothing; one of another
picture than the one being made says why.

What the user has to read (a failure and its advice) is a notice; the status line, 110-220 px wide
and eliding, only gets the short 木偶核心包已就绪 / 已取消下载 / 已做成木偶.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Qt, Slot

from ..i18n import tr
from ..local_models import optional_components

CORE = 'puppet-core-pack'   # puppet/engine_process.CORE; not imported, so building a menu never loads the puppet package
RUNNING = '_puppet_entry_running'     # on the page: True while the pack is asked for or loaded, a clip's id while it is made
_log = logging.getLogger(__name__)
_visible: bool | None = None


def entry_visible() -> bool:
    """Whether the core pack can be downloaded or is installed; the registry is read once per run."""
    global _visible
    if _visible is None:
        try:
            _visible = optional_components.status(CORE) != 'unavailable'
        except Exception as exc:  # a broken lock or override hides the entry and never breaks a menu
            _log.warning('the puppet animation entry is hidden: %s', exc)
            _visible = False
    return _visible


def forget_entry_visibility() -> None:
    """Read the registry again at the next ``entry_visible`` (for tests that change the lock override)."""
    global _visible
    _visible = None


def located(project, clip_id):
    """(track, clip, its media) of a clip on the timeline, or None."""
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.id == clip_id:
                asset = next((asset for asset in project.media_pool if asset.asset_id == clip.asset_id), None)
                return None if asset is None else (track, clip, asset)
    return None


def picture_name(asset) -> str:
    """What a picture is called, without the ending of its file. A name the user gave it may have a dot of its own."""
    from ..media.animated_gif import is_still_image
    return asset.display_name.rpartition('.')[0] if is_still_image(asset.display_name) else asset.display_name


def refusal(project, track, asset) -> str:
    """Why a picture cannot be made a puppet where it is now; '' when it can."""
    if track.locked:
        return tr('轨道已锁定')
    return tr('素材离线') if asset.offline else ''


def add_menu(page, menu, track, clip, asset) -> None:
    """The entry on a still picture's menu, off with the reason when it cannot be used here; a puppet only 「AI 拆层…」."""
    if not entry_visible():
        return
    if 'puppet' not in clip.effects:
        why, clip_id = refusal(page.project, track, asset), clip.id
        action = menu.addAction(tr('做成木偶（{reason}）', reason=why) if why else tr('做成木偶'), lambda: open_entry(page, clip_id))
        action.setEnabled(not why)
    else:
        from . import puppet_export
        puppet_export.add_menu(page, menu, clip)                   # 「导出木偶…」
    from . import puppet_decompose
    puppet_decompose.add_menu(page, menu, track, clip, asset)      # 「AI 拆层…」, also on a puppet that is one picture


def add_import(page, menu) -> None:
    """「导入分层角色…」: a character in layers comes from a file, so it needs no picture on the timeline."""
    if entry_visible():
        menu.addAction(tr('导入分层角色…'), lambda: open_import(page)).setEnabled(page.project is not None)


def open_entry(page, clip_id) -> None:
    """What 「做成木偶」 does."""
    running = getattr(page, RUNNING, False)
    if running:
        if running not in (True, clip_id):
            page._show_studio_hint(tr('上一个木偶还没做好'))
        return
    found = located(page.project, clip_id)
    if not found or 'puppet' in found[1].effects:
        return
    why = refusal(page.project, found[0], found[2])
    if why:
        page._show_studio_hint(why)
        return
    if _core_ready(page):
        from . import puppet_make
        puppet_make.start(page, clip_id)


def open_import(page) -> None:
    """What 「导入分层角色…」 does."""
    if getattr(page, RUNNING, False):
        page._show_studio_hint(tr('上一个木偶还没做好'))
    elif _core_ready(page):
        from . import puppet_import
        puppet_import.start(page)


def _core_ready(page) -> bool:
    """Whether the core pack is installed; when it is not, the user is asked or told what to do."""
    from ..local_models.optional_components_ui import failure_text
    try:
        item = optional_components.component(CORE)
        state = optional_components.status(CORE)
    except Exception as exc:
        _log.warning('puppet animation entry: the component registry cannot be read: %s', exc)
        notice(page, tr('木偶动画核心包'), failure_text('unavailable'))
        return False
    if state == 'ready':
        return True
    if state == 'unavailable' or item.archive is None:
        notice(page, tr('木偶动画核心包'), failure_text('unavailable'))
    else:
        _offer_download(page, item, state)
    return False


def notice(page, heading, detail) -> None:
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
    setattr(page, RUNNING, True)
    try:
        answer = ask_candy(page, title=tr('木偶动画'), heading=tr(item.title), detail=detail,
                           icon='fa5s.puzzle-piece', default='download', cancel_value='later',
                           choices=[CandyChoice('download', str(action), tone='save', icon='fa5s.download'),
                                    CandyChoice('later', str(tr('以后再说')), tone='back', icon='fa5s.clock')])
    finally:
        setattr(page, RUNNING, False)
    if answer == 'download':
        _Download(page)


class _Download(QObject):
    """One install of the core pack after the user said 下载 / 更新: progress window, cancel, result line."""

    def __init__(self, page):
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        from ..local_models.optional_components_ui import InstallThread
        self.page = page
        setattr(page, RUNNING, True)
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
            setattr(page, RUNNING, False)
        if not code:
            page._show_studio_hint(tr('木偶核心包已就绪'))   # no notice: picking the entry again goes on
        elif code == 'cancelled':
            page._show_studio_hint(tr('已取消下载'))
        else:
            _log.warning('puppet core pack install failed (%s): %s', code, self.install.message)
            notice(page, tr('木偶动画核心包没有下载完成'), failure_text(code))
