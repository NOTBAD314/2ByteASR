"""Studio integration. Freeze on Qt, resolve and archive off the event loop."""
import logging
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue
from threading import BoundedSemaphore

from .version_vault import Vault, AUTO, FORMAL, mirror

_writer = ThreadPoolExecutor(1, "project-version")
_replica = ThreadPoolExecutor(1, "version-mirror")
_slots = BoundedSemaphore(5)
alerts = SimpleQueue()
active = False


def failure(error):
    logging.getLogger(__name__).warning("版本备份失败: %s",error)
    alerts.put(str(error))


def enqueue(work,wait=0):
    if not _slots.acquire(timeout=wait):
        failure("备份队列已满，本次快照未建立")
        return None

    def run():
        try:
            vault = Vault()
            key = work(vault)
            vault.safeguard(key)
            policy = vault.options()
            if policy["external"]:
                def copy():
                    try:
                        mirror(vault,key,policy["external"])
                    except Exception as error:
                        failure(f"本机已备份，外部副本失败：{error}")
                _replica.submit(copy)
            if vault.prune(policy)>policy["mib"]*1048576:
                failure("受保护版本超过容量目标，请增加容量或更改保留策略")
            return key
        except Exception as error:
            failure(error)
            raise
        finally:
            _slots.release()
    try:
        return _writer.submit(run)
    except RuntimeError as error:
        _slots.release()
        failure(error)


def after_save(source,prefix,frame,recovery):
    if active:
        kind = AUTO if recovery else FORMAL
        enqueue(lambda v:v.archive(prefix+frame,source,kind))


def snapshot(page,title,important=False,kind="快照",wait=0):
    if not getattr(page,"_versions_enabled",False):
        return None
    try:
        from .unified_background import capture_background
        from .unified_document import attached
        project = page.project
        if project is None or not attached(project):
            return None
        path = page.project_path or (Vault().root / project.project_id)
        frozen = capture_background(page,project,attached(project).client.revision,storage=True)
        return enqueue(lambda v:v.capture(frozen,path,title,important,kind),wait)
    except Exception as error:
        failure(error)


def before_command(page,text):
    if not getattr(page,"_versions_enabled",False):
        return
    if any(word in str(text).lower() for word in (
        "删除","移除","清空","替换","粗剪","翻译","识别","重置","批量","合并轨道","波纹",
        "delete","remove","replace","translate","ripple","ai ")):
        snapshot(page,str(text)+"前")


def keep_discarded(page):
    """「不保存」 throws the recovery points away. The work goes into the version history first (2026-12-31).

    Waits for it: closing the project ends the worker that still has to hand the content over. False: it is not
    there. None: this window keeps no versions, and nothing was promised."""
    if not getattr(page,"_versions_enabled",False):
        return None
    future = snapshot(page,"按「不保存」时的修改",wait=10)
    if future is None:
        return False
    try:
        future.result(timeout=20)
        return True
    except Exception as error:
        failure(error)
        return False


def install(page):
    global active
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QToolTip
    from .version_browser import show_center
    from ..system.studio_mode import writer_home
    if not writer_home():
        return
    active = page._versions_enabled = True
    action = QAction("版本历史与恢复中心…",page.save_button)
    action.triggered.connect(lambda:show_center(page))
    page.save_button.addAction(action)
    timer = page._version_timer = QTimer(page)

    def tick():
        if page.project and not page.undo_stack.isClean():
            snapshot(page,"定时快照 · "+page.undo_stack.undoText())
    timer.timeout.connect(tick)
    try:
        timer.start(Vault().options()["minutes"]*60000)
    except Exception as error:
        failure(error)
    notice = page._version_notice = QTimer(page)
    def notify():
        if not alerts.empty() and page.isVisible():
            button = page.save_button
            QToolTip.showText(button.mapToGlobal(button.rect().bottomLeft()),
                              "备份提醒 · "+alerts.get(),button)
    notice.timeout.connect(notify)
    notice.start(1800)


def discover():
    """Find autosaves that survived an exit before the catalog transaction committed."""
    from .studio_project import _local_autosaves
    from .version_vault import inspect_file
    from ..storage.studio_checkpoint import MAGIC
    vault = Vault()
    try:
        rows = vault.startup_rows()
    except Exception as error:
        failure(f"保护副本补写失败，已暂停回收。请检查磁盘空间和备份库：{error}")
        return True
    if any(r.get("fallback") for r in rows):
        return True
    reviewed = vault.options()["reviewed"]
    places = {_local_autosaves()}
    import json
    imported = False
    known = {}
    for r in rows:
        if r["kind"]==AUTO:
            identity = json.loads(r["info"]).get("autosave_key")
            if identity:
                known[identity] = max(known.get(identity,0), r["stamp"])
    for folder in places:
        try:
            for path in folder.glob("*.2byteproj"):
                try:
                    if path.is_symlink() or path.stat().st_mtime <= reviewed:
                        continue
                    with path.open("rb") as stream:
                        if stream.read(8)!=MAGIC:
                            continue
                    if known.get(path.stem.split(".")[0],0)<path.stat().st_mtime:
                        key=inspect_file(vault,path,automatic=True)
                        if key:
                            imported = True
                            vault.safeguard(key)
                except Exception as error:
                    failure(error)
        except OSError as error:
            failure(error)
    latest = {}
    for row in (vault.list() if imported else rows):
        latest.setdefault((row["source"],row["pid"]),row)
    return any(r["kind"]!=FORMAL and r["stamp"]>reviewed for r in latest.values())


def startup(window):
    from ..system.studio_mode import writer_home
    if not writer_home():
        return
    from PySide6.QtCore import QTimer
    from .version_browser import show_center
    result = _replica.submit(discover)
    poll = QTimer(window)
    def finished():
        if not result.done():
            return
        poll.stop()
        poll.deleteLater()
        try:
            if result.result():
                show_center(window,startup=True)
        except Exception as error:
            failure(error)
    poll.timeout.connect(finished)
    poll.start(150)


def opened(page,path):
    if not path:
        return
    path = Path(path)
    from .unified_document import attached
    from .unified_background import capture_background
    if not attached(page.project):
        return
    try:
        frozen = capture_background(page,page.project,attached(page.project).client.revision,storage=True)
        def work(v):
            from ..storage.studio_checkpoint import MAGIC
            with path.open("rb") as f:
                if f.read(8)==MAGIC:
                    raw = MAGIC + f.read()
                    return v.archive(raw,path,FORMAL,"打开时的正式文件",when=os.fstat(f.fileno()).st_mtime)
            return v.capture(frozen,path,"工程格式升级前",True,"旧版导入")
        enqueue(work)
    except Exception as error:
        failure(error)
