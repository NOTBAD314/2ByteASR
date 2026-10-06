"""Owned cache inventory and deletion. A directory name never grants ownership.

Logical bytes removed and observed volume free-space delta are separate metrics.
SQLite transactions serialize registration, leases and deletion across processes.
Unknown and remotely rebuilt data is always excluded from ordinary maintenance.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import threading
import time

from .runtime_paths import get_runtime_paths

GiB = 1024 ** 3
DEFAULT_POLICY = dict(enabled=True, budget_bytes=10 * GiB, retention_days=7,
                      log_days=14, log_budget_bytes=200 * 1024 ** 2, resume_days=14)
LABELS = dict(overlay='一次性播放覆盖层', media='可重建中间媒体', waveform='波形',
              thumbnail='缩略图', audio='可重建音频', preview='字幕预览', log='诊断日志',
              download='已完成下载', evidence='识别文字证据', unknown='归属不明')
LABELS['uv']='运行库下载缓存（uv）'
LOCAL_CATEGORIES = {'overlay', 'media', 'waveform', 'thumbnail', 'audio', 'preview', 'log', 'download'}
_TOUCHES = {}
_TOUCH_LOCK = threading.Lock()
_UNTRACKED_ACTIVE = {}


def _source_unavailable(category,source):
    return (category=='media' and not source) or (
        category in {'media','audio','waveform','thumbnail'} and bool(source) and not Path(source).is_file())


def _pid_identity(pid=None):
    pid = pid or os.getpid()
    try:
        import psutil
        return f'{pid}:{psutil.Process(pid).create_time():.6f}'
    except Exception:
        return f'{pid}:unknown'


def _alive(identity):
    try:
        pid, created = identity.split(':', 1)
        import psutil
        process = psutil.Process(int(pid))
        return created == 'unknown' or abs(process.create_time() - float(created)) < .01
    except ImportError:
        return True  # Cannot prove dead; do not reclaim a lease.
    except Exception as exc:
        try:
            import psutil
            if isinstance(exc,psutil.NoSuchProcess):return False
        except ImportError:pass
        return True  # AccessDenied/malformed identity is not proof of death.


def safe_path(path, roots):
    """Validate lexical AND physical containment, including every reparse ancestor."""
    target = Path(os.path.abspath(path))
    for root in roots:
        root = Path(os.path.abspath(root))
        try:
            target.relative_to(root)
        except ValueError:
            continue
        current = target
        while True:
            try:
                info = current.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                    return False
            except FileNotFoundError:
                pass
            except OSError:
                return False
            if current == current.parent:
                break
            current = current.parent
        try:
            return target.resolve().is_relative_to(root.resolve()) and target != root
        except OSError:
            return False
    return False


@dataclass
class CacheItem:
    path: str
    category: str
    size: int
    last_used: float | None
    producer: str
    source: str = ''
    reason: str = ''
    rebuild: str = 'local'
    identity: tuple = ()
    @property
    def cleanable(self):
        return not self.reason and self.category in LOCAL_CATEGORIES and self.rebuild == 'local'


@dataclass
class ScanResult:
    items: list[CacheItem] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False
    roots: list[str] = field(default_factory=list)
    model_bytes: int | None = None
    @property
    def complete(self):
        return not self.cancelled and not self.errors
    @property
    def total_bytes(self):
        return sum(i.size for i in self.items)
    @property
    def cleanable_bytes(self):
        return sum(i.size for i in self.items if i.cleanable)


@dataclass
class CleanupResult:
    deleted: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    failed: list[dict] = field(default_factory=list)
    pending: list[dict] = field(default_factory=list)
    cancelled: bool = False
    logical_removed_bytes: int = 0
    observed_free_delta: dict[str, int] = field(default_factory=dict)
    note: str = '卷空闲空间变化含其他进程活动；逻辑删除量不等于物理释放量。'


class StorageService:
    def __init__(self, paths=None, *, roots=None, state_root=None, busy=None):
        self.paths = paths or get_runtime_paths()
        self.roots = tuple(Path(p).absolute() for p in (roots or (
            self.paths.cache_root, self.paths.temp_root, self.paths.log_root,
            self.paths.user_data_root / 'SubtitleStudioPreview',
            self.paths.user_data_root / 'runtimes' / 'download-cache',
        )))
        self.state_root = Path(state_root or self.paths.user_data_root / 'storage')
        self.db_path = self.state_root / 'cache.sqlite3'
        self.policy_path = self.state_root / 'policy.json'
        self.busy = busy or (lambda: False)

    @contextmanager
    def _db(self):
        if not safe_path(self.db_path,(self.state_root,)):
            raise OSError('存储索引路径含链接或不可确认祖先')
        self.state_root.mkdir(parents=True, exist_ok=True)
        if not safe_path(self.db_path,(self.state_root,)):
            raise OSError('存储索引路径在创建目录后变化')
        db = sqlite3.connect(self.db_path, timeout=5)
        db.execute('PRAGMA busy_timeout=5000')
        db.execute('CREATE TABLE IF NOT EXISTS entries(path TEXT PRIMARY KEY, category TEXT, producer TEXT, source TEXT, rebuild TEXT, protected TEXT, used REAL)')
        db.execute('CREATE TABLE IF NOT EXISTS leases(path TEXT, owner TEXT, token TEXT PRIMARY KEY)')
        try:
            with db:
                yield db
        finally:
            db.close()

    def register(self, path, category, *, source='', producer='', rebuild='local', protected_reason=''):
        path = str(Path(path).absolute())
        if not safe_path(path, self.roots):
            return False
        if category not in LABELS or not producer:
            return False
        with self._db() as db:
            db.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET category=excluded.category, producer=excluded.producer, source=excluded.source, rebuild=excluded.rebuild, protected=excluded.protected, used=excluded.used',
                       (path, category, producer, str(source), rebuild, protected_reason, time.time()))
        return True

    def touch(self, path):
        if not self.db_path.exists():
            return
        with self._db() as db:
            db.execute('UPDATE entries SET used=? WHERE path=?', (time.time(), str(Path(path).absolute())))

    @contextmanager
    def lease(self, path):
        import uuid
        token = uuid.uuid4().hex
        path = str(Path(path).absolute())
        if not safe_path(path, self.roots):
            yield
            return
        with self._db() as db:
            db.execute('INSERT INTO leases VALUES(?,?,?)', (path, _pid_identity(), token))
            db.execute('UPDATE entries SET used=? WHERE path=?', (time.time(), path))
        try:
            yield
        finally:
            with self._db() as db:
                db.execute('DELETE FROM leases WHERE token=?', (token,))

    def policy(self):
        policy = dict(DEFAULT_POLICY)
        try:
            value = json.loads(self.policy_path.read_text('utf8'))
            for key in policy:
                if key in value:
                    policy[key] = bool(value[key]) if key == 'enabled' else max(1, int(value[key]))
        except (OSError, ValueError, TypeError):
            pass
        return policy

    def save_policy(self, policy):
        data = dict(DEFAULT_POLICY)
        for key in data:
            if key in policy:
                data[key] = bool(policy[key]) if key == 'enabled' else max(1, int(policy[key]))
        self.write_state_json('policy.json',data)

    def write_state_json(self,name,payload):
        import uuid
        if Path(name).name!=name or not name.endswith('.json'):raise ValueError('Invalid state leaf')
        target=self.state_root/name
        if not safe_path(target,(self.state_root,)):raise OSError('状态目录／文件含链接，拒绝写入')
        self.state_root.mkdir(parents=True,exist_ok=True)
        temporary=self.state_root/('.'+name+'-'+uuid.uuid4().hex+'.part')
        try:
            if not safe_path(temporary,(self.state_root,)):raise OSError('状态临时路径不安全')
            with temporary.open('x',encoding='utf8') as stream:
                json.dump(payload,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
            if not safe_path(target,(self.state_root,)):raise OSError('状态路径在写入期间变化')
            os.replace(temporary,target)
        finally:
            try:temporary.unlink(missing_ok=True)
            except OSError:pass

    def forget_missing(self,limit=256):
        if not self.db_path.exists():return 0
        count=0
        with self._db() as db:
            for path, in db.execute('SELECT path FROM entries').fetchall():
                if count>=limit:break
                if not safe_path(path,self.roots) or os.path.lexists(path):continue
                owners=db.execute('SELECT owner FROM leases WHERE path=?',(path,)).fetchall()
                if any(_alive(o[0]) for o in owners):continue
                db.execute('DELETE FROM entries WHERE path=?',(path,));db.execute('DELETE FROM leases WHERE path=?',(path,));count+=1
        return count

    def _registered(self):
        if not self.db_path.exists():
            return {}, {}
        with self._db() as db:
            entries = {row[0]: row[1:] for row in db.execute('SELECT * FROM entries')}
            live = {}
            for path, owner, token in db.execute('SELECT * FROM leases').fetchall():
                if _alive(owner):
                    live[path] = owner
                else:
                    db.execute('DELETE FROM leases WHERE token=?', (token,))
        return entries, live

    def scan(self, cancel=None, *, include_models=True):
        cancel = cancel or threading.Event()
        result = ScanResult(roots=[str(r) for r in self.roots])
        registered, leases = self._registered()
        for root in self.roots:
            if not root.exists():
                continue
            if not safe_path(root/'.scan-sentinel',(root,)):
                result.errors.append(f'{root}: 根目录为链接或不可确认，未遍历')
                continue
            def visit(directory):
                if cancel.is_set():
                    result.cancelled = True
                    return
                try:
                    children = list(os.scandir(directory))
                except OSError as exc:
                    result.errors.append(f'{directory}: {exc}')
                    return
                for child in children:
                    if cancel.is_set():
                        result.cancelled = True
                        return
                    path = Path(child.path).absolute()
                    try:
                        # Windows DirEntry.stat may cache st_ino/st_dev as zero;
                        # deletion recheck uses lstat, so use the same source here.
                        st = path.lstat()
                        if not safe_path(path, self.roots):
                            result.items.append(CacheItem(str(path), 'unknown', st.st_size if child.is_file(follow_symlinks=False) else 0, None, '', reason='链接／目录越界；未遍历'))
                        elif child.is_dir(follow_symlinks=False):
                            visit(path)
                        else:
                            row = registered.get(str(path))
                            category, producer, source, rebuild, protected, used = row or ('unknown', '', '', 'unknown', '无法确认生成归属', None)
                            if path.is_relative_to(self.paths.user_data_root/'runtimes'/'download-cache'):
                                category,producer,rebuild,protected='uv','uv','download','包管理器缓存；仅通过官方 uv 维护入口处理'
                            reason = protected
                            if str(path) in leases:
                                reason = '正在生成或使用（活动进程租约）'
                            elif rebuild != 'local':
                                reason = reason or '需要重新下载／远程服务，普通清理排除'
                            elif _source_unavailable(category,source):
                                reason = '原素材不可访问；可能是唯一副本，请保存为工程资产或重新定位'
                            result.items.append(CacheItem(str(path), category, st.st_size, used, producer, source, reason, rebuild,
                                                          (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)))
                    except OSError as exc:
                        result.errors.append(f'{path}: {exc}')
            visit(root)
        if not result.cancelled:
            from .storage_legacy import candidates
            recognized=candidates(self.paths,result.items)
            result.items=[recognized.get(i.path,i) for i in result.items]
        if include_models and not cancel.is_set():
            try:
                total = 0
                model_errors=[]
                for directory, dirs, files in os.walk(self.paths.model_root, followlinks=False, onerror=lambda e:model_errors.append(str(e))):
                    dirs[:] = [d for d in dirs if safe_path(Path(directory)/d, (self.paths.model_root,))]
                    if cancel.is_set():
                        result.cancelled = True
                        break
                    for name in files:
                        path = Path(directory)/name
                        if safe_path(path, (self.paths.model_root,)):
                            total += path.stat().st_size
                if model_errors:
                    result.errors.extend('模型统计不完整: '+e for e in model_errors)
                elif not cancel.is_set():
                    result.model_bytes = total
            except OSError as exc:
                result.errors.append(f'模型统计不完整: {exc}')
        result.items.sort(key=lambda i:(i.category,-i.size,i.path))
        return result

    def recommended(self, scan, *, now=None):
        now = time.time() if now is None else now
        policy = self.policy()
        eligible = [i for i in scan.items if i.cleanable and i.last_used is not None]
        selected = {i.path: i for i in eligible if i.category=='overlay' or now-i.last_used > (policy['log_days'] if i.category=='log' else policy['retention_days'])*86400}
        for group, budget in (([i for i in eligible if i.category!='log'], policy['budget_bytes']),
                              ([i for i in eligible if i.category=='log'], policy['log_budget_bytes'])):
            total = sum(i.size for i in group if i.path not in selected)
            for item in sorted(group, key=lambda i:i.last_used):
                if total <= budget:
                    break
                if item.path not in selected:
                    selected[item.path] = item
                    total -= item.size
        return list(selected.values())

    def clean(self, items, cancel=None):
        cancel = cancel or threading.Event()
        result = CleanupResult()
        before = {}
        for item in items:
            if cancel.is_set():
                result.cancelled = True
                break
            record = dict(path=item.path, size=item.size)
            if self.busy():
                result.skipped.append(dict(record, reason='应用正在识别／播放／导出／安装；稍后重试'))
                continue
            if not item.cleanable or not safe_path(item.path, self.roots):
                result.skipped.append(dict(record, reason=item.reason or '归属／路径不符合普通清理'))
                continue
            path = Path(item.path)
            volume = path.anchor
            try:
                before.setdefault(volume, shutil.disk_usage(path.parent).free)
                with self._db() as db:
                    db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT category,producer,source,rebuild,protected,used FROM entries WHERE path=?', (item.path,)).fetchone()
                    owners = db.execute('SELECT owner FROM leases WHERE path=?', (item.path,)).fetchall()
                    if not row or row[0]!=item.category or not row[1] or row[3]!='local' or row[4] or any(_alive(o[0]) for o in owners):
                        result.skipped.append(dict(record, reason='删除前归属／占用状态已变化'))
                        continue
                    if item.last_used is not None and row[5]>item.last_used+.001:
                        result.skipped.append(dict(record, reason='扫描后已再次使用，需重新扫描'))
                        continue
                    with _TOUCH_LOCK:
                        untracked=bool(_UNTRACKED_ACTIVE.get(item.path))
                    if untracked:
                        result.skipped.append(dict(record,reason='消费者索引不可写，活动文件保持保护'));continue
                    if _source_unavailable(row[0],row[2]):
                        result.skipped.append(dict(record, reason='原素材丢失，唯一中间副本保护'))
                        continue
                    st = path.lstat()
                    if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != item.identity or not safe_path(path, self.roots):
                        result.skipped.append(dict(record, reason='文件已变化，需重新扫描'))
                        continue
                    if st.st_nlink > 1:
                        result.skipped.append(dict(record, reason='共享硬链接：需单独核对依赖'))
                        continue
                    path.unlink()
                    if path.exists():
                        raise OSError('文件仍存在')
                    db.execute('DELETE FROM entries WHERE path=?', (item.path,))
                    db.execute('DELETE FROM leases WHERE path=?', (item.path,))
                    result.deleted.append(record)
                    result.logical_removed_bytes += st.st_size
            except FileNotFoundError:
                result.skipped.append(dict(record, reason='已不存在；没有计算释放空间'))
            except PermissionError as exc:
                result.pending.append(dict(record, reason=f'权限／文件占用，等待释放后重试: {exc}'))
            except (OSError, sqlite3.Error) as exc:
                result.failed.append(dict(record, reason=str(exc)))
        for volume, free in before.items():
            try:
                result.observed_free_delta[volume] = shutil.disk_usage(volume).free-free
            except OSError:
                pass
        # One bounded receipt, not an ever-growing log. Failed entries remain registered.
        payload = asdict(result)
        payload['time'] = time.time()
        payload['counts']={key:len(payload[key]) for key in ('deleted','skipped','failed','pending')}
        payload['details_truncated']=any(len(payload[key])>200 for key in ('deleted','skipped','failed','pending'))
        for key in ('deleted', 'skipped', 'failed', 'pending'):
            payload[key] = payload[key][:200]
        self.write_state_json('last-cleanup.json',payload)
        return result


def register_cache(path, category, **kwargs):
    key=(str(Path(path).absolute()),category,str(kwargs))
    with _TOUCH_LOCK:
        now=time.monotonic()
        if now-_TOUCHES.get(key,-1000)<60:return True
        if len(_TOUCHES)>4096:_TOUCHES.clear()
    try:
        registered=StorageService().register(path, category, **kwargs)
        if registered:
            with _TOUCH_LOCK:_TOUCHES[key]=now
        return registered
    except (OSError,sqlite3.Error):return False


def touch_cache(path):
    key=(str(Path(path).absolute()),'touch')
    with _TOUCH_LOCK:
        now=time.monotonic()
        if now-_TOUCHES.get(key,-1000)<60:return
        if len(_TOUCHES)>4096:_TOUCHES.clear()
        _TOUCHES[key]=now
    try:StorageService().touch(path)
    except (OSError,sqlite3.Error):pass


@contextmanager
def cache_lease(path):
    lease=StorageService().lease(path)
    try:lease.__enter__()
    except (OSError,sqlite3.Error):
        key=str(Path(path).absolute());handle=None
        with _TOUCH_LOCK:_UNTRACKED_ACTIVE[key]=_UNTRACKED_ACTIVE.get(key,0)+1
        try:
            # Windows' ordinary read handle denies DeleteFile while this
            # fallback consumer is alive. Keep the in-process guard as well.
            if Path(path).is_file():handle=Path(path).open('rb')
            yield
        finally:
            if handle:handle.close()
            with _TOUCH_LOCK:
                _UNTRACKED_ACTIVE[key]-=1
                if not _UNTRACKED_ACTIVE[key]:_UNTRACKED_ACTIVE.pop(key,None)
        return
    try:yield
    finally:
        try:lease.__exit__(None,None,None)
        except (OSError,sqlite3.Error):pass
