"""Serialized bounded work for Studio and the management page. No QObject crosses this boundary."""
from __future__ import annotations

import atexit
from collections import deque
from concurrent.futures import Future
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
import uuid

from .adaptive_intent import DEFAULTS, settings_patch
from ..i18n import tr
from .adaptive_memory import Outdated, Store, path_for_memory


def _repair(path):
    """Only on an explicit recovery request. Never rotate a busy or newer database."""
    if path.is_file():
        try:
            with closing(sqlite3.connect(path,timeout=.25)) as db:
                if db.execute("PRAGMA quick_check").fetchone()[0]=="ok":
                    if db.execute("PRAGMA user_version").fetchone()[0]>2:
                        raise ValueError("此数据库需要更新版本。")
                    return "数据库检查正常"
        except sqlite3.DatabaseError as exc:
            if getattr(exc,"sqlite_errorcode",None) not in (11,26) and not any(
                    t in str(exc).lower() for t in ("not a database","malformed","corrupt")):
                raise
        from . import memory_copies as copies
        quarantine=copies.set_aside(path)
        fresh=path.with_name("."+uuid.uuid4().hex+".mending")
        try:
            earlier=copies.newest_sound(path)
            if earlier is not None:                 # what the damage took is in there; what is newer comes on top
                shutil.copyfile(earlier,fresh)
            Store(fresh).close()
            kept=copies.salvage(quarantine/path.name,fresh)
            if kept and copies.sound(fresh):
                with closing(sqlite3.connect(fresh)) as db:
                    db.execute("PRAGMA journal_mode=DELETE")
                os.replace(fresh,path)
                if earlier is not None:
                    return tr("读得出来的内容和最近一天的备份合在一起，共 {count} 条，学习设置照旧。坏掉的原库留在 {name}。",count=kept,name=quarantine.name)
                return tr("读得出来的 {count} 条都搬进了新库，学习设置照旧。坏掉的原库留在 {name}。",count=kept,name=quarantine.name)
        except (sqlite3.Error,OSError):
            pass
        finally:
            for suffix in ("-wal","-shm",""):
                Path(str(fresh)+suffix).unlink(missing_ok=True)
        if copies.put_back_if_gone(path):
            return tr("原库读不出来，已换回最近一天的备份。坏掉的原库留在 {name}。",name=quarantine.name)
    with Store(path) as store:
        store.configure({"mode":"off"})
    return "原库已隔离，新库已建好，学习已关闭。可从导出的记忆文件恢复。"


class Engine:
    """Single FIFO. Reads receive data or an exception in a Future, never a GUI callback."""
    LIMIT=384

    def __init__(self,path=None):
        self.path=Path(path) if path else path_for_memory()
        self._pending=deque()
        self._wake=threading.Condition()
        self._closing=False
        self._serial=0
        self._settings=dict(DEFAULTS,mode="off")
        self.failures=self.dropped=0
        self._thread=threading.Thread(name="adaptive-asr-storage",target=self._run,daemon=True)
        self._thread.start()
        self.ready=self.submit("settings")

    @property
    def config(self):
        return self._settings.copy()

    def submit(self,operation,*args,**kwargs):
        """Operations on a Store or a callable(store, *args, **kwargs) on the worker."""
        answer=Future()
        with self._wake:
            if self._closing or len(self._pending)>=self.LIMIT:
                self.dropped+=1
                answer.set_exception(RuntimeError("学习队列已满或已关闭，请稍后重试"))
                return answer
            if operation in ("clear","repair"):
                self._serial+=1
                self._settings=dict(DEFAULTS,mode="off")
            if operation=="configure" and args and (args[0].get("mode")=="off" or args[0].get("learn") is False):
                self._settings={**self._settings,**settings_patch(args[0])}
            self._pending.append((operation,args,kwargs,answer,self._serial))
            self._wake.notify()
        return answer

    def capture(self,items):
        cfg=self._settings
        if not items or cfg["mode"]=="off" or not cfg["learn"]:
            return None
        return self.submit("record",items,expected={"epoch":cfg["epoch"]})

    def _run(self):
        store=None
        try:
            while True:
                with self._wake:
                    self._wake.wait_for(lambda:self._pending or self._closing)
                    if not self._pending:
                        return
                    op,args,kwargs,future,serial=self._pending.popleft()
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    if serial!=self._serial and op not in ("clear","repair"):
                        raise Outdated("任务已过期")
                    if op=="repair":
                        if store is not None:
                            store.close()
                            store=None
                        result=_repair(self.path)
                        store=Store(self.path)
                    else:
                        if store is None:
                            store=Store(self.path)
                            from .memory_copies import copy_today
                            copy_today(store.db,self.path)
                        if callable(op):
                            result=op(store,*args,**kwargs)
                        else:
                            result=getattr(store,op)(*args,**kwargs)
                    if serial==self._serial:
                        self._settings=store.settings()
                    future.set_result(result)
                except Exception as exc:
                    self.failures+=1
                    if isinstance(exc,Outdated) and store is not None and serial==self._serial:
                        self._settings=store.settings()     # another program changed them: only this one is lost
                    if isinstance(exc,sqlite3.DatabaseError) and store is not None:
                        store.close()
                        store=None
                    future.set_exception(exc.with_traceback(None))
                finally:
                    del args,kwargs,op,future
        finally:
            if store is not None:
                store.close()

    def close(self,timeout=1.5):
        with self._wake:
            self._closing=True
            self._wake.notify_all()
        if threading.current_thread()!=self._thread:
            self._thread.join(timeout)


_instance=None
_lock=threading.Lock()


def engine():
    global _instance
    with _lock:
        if _instance is None or _instance._closing:
            _instance=Engine()
        return _instance


def shutdown():
    global _instance
    with _lock:
        old,_instance=_instance,None
    if old is not None:
        old.close()


atexit.register(shutdown)
