"""A local, locked ownership ledger. The selected directory is never a source of authority."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import time
import uuid

BLOCK = 1024 * 1024
RESERVE = 1024 * 1024
CHANGED = '来源已替换或内容有变化，请保留现有文件，另选空白目录重新复制'
FOREIGN = '交付目录出现其他文件，或者原文件身份已变化，不能续作或覆盖'


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_path(value, *, base=None):
    """Reject device, UNC, drive-relative, ADS, reparse and unmounted paths before opening."""
    from .storage_service import safe_path

    raw = str(value)
    name = Path(raw)
    if (not raw or '\0' in raw or raw.replace('\\', '/').startswith('//') or '://' in raw
            or ':' in raw[len(name.drive):] or name.anchor and not name.is_absolute()
            or any(part not in ('.', '..') and (part.endswith((' ', '.')) or Path(part).is_reserved())
                   for part in name.parts)):
        raise ValueError('不是可安全读取的本地文件')
    if not name.is_absolute():
        if base is None or not Path(base).is_absolute():
            raise ValueError('没有确定的工程目录，无法解释相对路径')
        name = Path(base) / name
    name = Path(os.path.abspath(name))
    if os.name == 'nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(name.anchor) not in (2, 3, 6):
            raise ValueError('未挂载或非本地磁盘')
    if name == name.parent or not safe_path(name, (name.parent,)):
        raise ValueError('路径含链接、重定向或不可核实')
    return name


def _owner(info, directory=False):
    if ((not stat.S_ISDIR(info.st_mode) if directory else not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)
            or getattr(info, 'st_file_attributes', 0) & 0x400 or not info.st_ino):
        raise ValueError('文件身份不可核实，拒绝链接或共享硬链接')
    # Windows st_ctime is the creation time. POSIX ctime changes on every write.
    return (info.st_dev, info.st_ino, info.st_ctime_ns if os.name == 'nt' else 0)


def identity(path, *, directory=False):
    return _owner(local_path(path).lstat(), directory)


def stamp(info):
    return (*_owner(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def file_stamp(path):
    return stamp(local_path(path).lstat())


def check_stop(cancel):
    if cancel and cancel():
        raise InterruptedError('已停止，已复制的内容可通过「继续搬家」复核后接续')


def checksum(path, cancel=None, *, expected=None, tick=None, size=None):
    source = local_path(path)
    before = stamp(source.lstat())
    if size is not None and before[3] != size:
        raise ValueError('交付文件大小变化，校验失败')
    if expected is not None and before != expected:
        raise ValueError(CHANGED)
    hasher = hashlib.sha256()
    with source.open('rb') as reader:
        if stamp(os.fstat(reader.fileno())) != before:
            raise ValueError(CHANGED)
        while True:
            check_stop(cancel)
            data = reader.read(BLOCK)
            if not data:
                break
            hasher.update(data)
            if tick:
                tick(len(data))
        if stamp(os.fstat(reader.fileno())) != before:
            raise ValueError(CHANGED)
    if file_stamp(source) != before:
        raise ValueError(CHANGED)
    return hasher.hexdigest()


@dataclass(frozen=True)
class Progress:
    phase: str
    name: str
    done: int
    total: int
    free: int
    remaining: int
    rate: float
    reused: int


@contextmanager
def _exclusive(path):
    """File lock is released by the OS after a crash. Never steal it by timeout."""
    local_path(path)
    try:
        stream = path.open('x+b', buffering=0)
    except FileExistsError:
        identity(path)
        stream = path.open('r+b', buffering=0)
    with stream:
        if _owner(os.fstat(stream.fileno())) != identity(path):
            raise ValueError('续作记录已变化')
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('这个目录已有搬家任务正在运行') from exc
        yield stream


def _no_replace(old, new):
    if os.name == 'nt':
        # MoveFileEx without REPLACE_EXISTING.
        os.rename(old, new)
    else:
        os.link(old, new)
        old.unlink()


class Transfer:
    """An append-only job. Files are never reopened for writing based on names alone."""
    def __init__(self, folder, service, ledger, cancel, progress=None):
        from .storage_media_assets import _destination
        self.root = local_path(folder)
        self.owner = identity(self.root, directory=True)
        self.service = service
        self.cancel = cancel
        self.callback = progress
        self.labels = {}
        self.ledger = local_path(ledger)
        if self.ledger.is_relative_to(self.root) or self.root.is_relative_to(self.ledger):
            raise ValueError('搬家目录不可用作本机的续作记录目录')
        self.free = shutil.disk_usage(self.root).free
        self._require_space(0)
        _destination(self.root/'.portable-check', service)
        self.stream = None
        self.owned = {}
        self.verified = {}
        self.done = self.total = self.reused = self.remaining = 0
        self.start = time.monotonic()
        self.last = 0.

    def _require_space(self, need):
        if self.free < need + RESERVE:
            raise OSError(f'目标磁盘空间不足，还需 {need + RESERVE:,} 字节，可用 {self.free:,} 字节')

    def _root(self):
        if identity(self.root, directory=True) != self.owner:
            raise ValueError(FOREIGN)

    def _record(self, **row):
        self.stream.seek(0, os.SEEK_END)
        raw = encode(row) + b'\n'
        if self.stream.write(raw) != len(raw):
            raise OSError('写入续作记录失败')
        os.fsync(self.stream.fileno())

    def _load(self):
        self.stream.seek(0)
        rows = []
        for raw in self.stream:
            if len(raw) > 4096 or not raw.endswith(b'\n'):
                raise ValueError('本机续作记录不完整，不能接续')
            row = json.loads(raw)
            if not isinstance(row, dict) or row.get('op') not in ('begin', 'own', 'plan', 'verified', 'end'):
                raise ValueError('本机续作记录无效')
            if row['op'] == 'begin':
                rows = []
            rows.append(row)
        return rows

    @contextmanager
    def open(self, binding, *, resume=False):
        self._root()
        if not resume and any(self.root.iterdir()):
            raise ValueError('请选择空白本地目录，已中断的任务请使用「继续搬家」')
        self.ledger.mkdir(exist_ok=True, parents=True)
        key = digest(encode([os.path.normcase(str(self.root)), self.owner]))
        self.lock_path = self.ledger/(key+'.jsonl')
        if resume and not self.lock_path.is_file():
            raise ValueError('找不到这台电脑创建的搬家记录，不能接续')
        with _exclusive(self.lock_path) as self.stream:
            self._root()
            rows = self._load()
            self.plan = None
            if resume:
                if (not rows or rows[0].get('op') != 'begin' or rows[0].get('root') != key
                        or rows[-1].get('op') == 'end'):
                    raise ValueError('没有可接续的本机搬家任务，或交付已经完成')
                if rows[0].get('binding') != binding:
                    raise ValueError(CHANGED+'（请核对原工程、收集范围和字体选择）')
                self.uid = uuid.UUID(hex=rows[0]['id']).hex
                for row in rows[1:]:
                    if row['op'] == 'plan':
                        self.plan = row['sha256']
                    elif row['op'] == 'verified':
                        if row['name'] not in self.owned:
                            raise ValueError(FOREIGN)
                        self.verified[row['name']] = (row['bytes'], row['sha256'])
                    elif row['op'] == 'own':
                        name = row['name']
                        if name in self.owned or self.path(name).relative_to(self.root).as_posix() != name:
                            raise ValueError(FOREIGN)
                        self.owned[name] = tuple(row['owner']), row['dir']
                self.review()
            else:
                if any(self.root.iterdir()):
                    raise ValueError(FOREIGN)
                self.uid = uuid.uuid4().hex
                self._record(op='begin', root=key, id=self.uid, binding=binding)
            self.staging = '.portable-'+self.uid+'.part'
            if self.staging not in self.owned:
                self._create(self.staging)
            yield self

    def seal(self, snapshot):
        actual = digest(encode(snapshot))
        if self.plan is None:
            self._record(op='plan', sha256=actual)
            self.plan = actual
        elif self.plan != actual:
            raise ValueError(CHANGED)

    def path(self, name):
        value = self.root / name
        if (not name or '\\' in name or ':' in name or Path(name).anchor or '..' in Path(name).parts
                or value == self.root or not value.is_relative_to(self.root)):
            raise ValueError('非法的交付相对路径')
        if any(part.endswith((' ', '.')) or Path(part).is_reserved() for part in Path(name).parts):
            raise ValueError('交付文件名不可用')
        return value

    def _check(self, name):
        who, directory = self.owned[name]
        # One physical walk checks every reparse ancestor, including the
        # root. Compare all of their recorded IDs before opening the file.
        path = local_path(self.path(name))
        if _owner(self.root.lstat(), True) != self.owner or _owner(path.lstat(), directory) != who:
            raise ValueError(FOREIGN)
        for parent in path.relative_to(self.root).parents:
            if parent == Path('.'):
                break
            old = self.owned.get(parent.as_posix())
            if not old or not old[1] or _owner((self.root/parent).lstat(), True) != old[0]:
                raise ValueError(FOREIGN)
        return path

    def review(self):
        self._root()
        entries = set()
        folders = [self.root]
        while folders:
            folder = folders.pop()
            if folder != self.root:
                self._check(folder.relative_to(self.root).as_posix())
            for child in folder.iterdir():
                name = child.relative_to(self.root).as_posix()
                if name not in self.owned:
                    raise ValueError(FOREIGN)
                owner, directory = self.owned[name]
                if _owner(child.lstat(), directory) != owner:
                    raise ValueError(FOREIGN)
                if directory:
                    folders.append(child)
                entries.add(name)
        self._root()
        if entries != set(self.owned):
            raise ValueError(FOREIGN)

    def _create(self, name, directory=False):
        from .storage_media_assets import _destination
        path = self.path(name)
        if path.parent != self.root:
            parent = path.parent.relative_to(self.root).as_posix()
            if parent not in self.owned:
                self._create(parent, directory=True)
            self._check(parent)
        # _destination walks the entire physical chain and refuses existing
        # paths and cache roots. The identified parent must still be ours.
        _destination(path, self.service)
        if _owner(self.root.lstat(), True) != self.owner:
            raise ValueError(FOREIGN)
        if directory:
            path.mkdir()
            owner = identity(path, directory=True)
        else:
            with path.open('xb') as f:
                owner = _owner(os.fstat(f.fileno()))
        self._record(op='own', name=name, dir=directory, owner=owner)
        self.owned[name] = owner, directory
        return self._check(name)

    def estimate(self, sizes, overhead):
        self.review()
        self.total = sum(sizes.values())
        partial = sum(self._check(n).stat().st_size for n in sizes if n in self.owned)
        self.remaining = max(0, self.total-partial) + overhead
        self.free = shutil.disk_usage(self.root).free
        self._require_space(self.remaining)
        self.start = time.monotonic()
        self.notify('空间核对', '')

    def notify(self, phase, name, *, force=True):
        now = time.monotonic()
        if self.callback and (force or now-self.last >= .08):
            self.last = now
            self.callback(Progress(phase, self.labels.get(name, name), self.done, self.total, self.free, self.remaining,
                                   (self.done-self.reused)/max(.001, now-self.start), self.reused))

    def put(self, name, source, sha256, *, track=True):
        """Verify any existing prefix against bytes, then append to the same regular file."""
        check_stop(self.cancel)
        path = self._check(name) if name in self.owned else self._create(name)
        existing = stamp(path.lstat())
        raw = isinstance(source, bytes)
        expected = None if raw else file_stamp(source)
        length = len(source) if raw else expected[3]
        prefix = existing[3]
        if name in self.verified:
            self.notify('核对已完成文件', name)
            if (prefix != length or self.verified[name] != (length, sha256)
                    or checksum(path, self.cancel, expected=existing) != sha256):
                raise ValueError('已完成的文件校验失败，未覆盖。请另选空白目录重新复制')
            if track:
                self.reused += length
                self.done += length
            return path
        if prefix > length:
            raise ValueError('副本比来源大，停止续作')
        self.notify('复核断点' if prefix else '复制', name)
        with (io.BytesIO(source) if raw else source.open('rb')) as reader, path.open('r+b') as writer:
            if stamp(os.fstat(writer.fileno())) != existing or existing[:3] != self.owned[name][0]:
                raise ValueError(FOREIGN)
            if not raw and stamp(os.fstat(reader.fileno())) != expected:
                raise ValueError(CHANGED)
            while writer.tell() < prefix:
                check_stop(self.cancel)
                step = min(BLOCK, prefix-writer.tell())
                data = reader.read(step)
                if len(data) != step or writer.read(step) != data:
                    raise ValueError('断点副本校验失败，未覆盖。请另选空白目录重新复制')
                if track:
                    self.done += step
                    self.reused += step
                    self.notify('复核断点', name, force=False)
            if stamp(self._check(name).lstat()) != existing:
                raise ValueError(FOREIGN)
            while writer.tell() < length:
                check_stop(self.cancel)
                data = reader.read(min(BLOCK, length-writer.tell()))
                if not data or writer.write(data) != len(data):
                    raise OSError('来源被截断或目标写入不完整')
                if track:
                    self.done += len(data)
                    self.remaining = max(0, self.remaining-len(data))
                    self.notify('复制', name, force=False)
            if length != prefix:
                writer.flush()
                os.fsync(writer.fileno())
            if not raw and (stamp(os.fstat(reader.fileno())) != expected or file_stamp(source) != expected):
                raise ValueError(CHANGED)
        self.notify('逐文件校验', name)
        # checksum opens its own identity-checked read handle. Bind it to
        # the recorded file before the first byte rather than just its name.
        after = stamp(path.lstat())
        if after[:3] != self.owned[name][0] or checksum(path, self.cancel, expected=after) != sha256:
            raise ValueError('副本校验失败，停止交付')
        self._record(op='verified', name=name, bytes=length, sha256=sha256)
        self.verified[name] = length, sha256
        return path

    def staged_document(self):
        # A crash after validation but before the no-replace rename leaves
        # a complete, attested document. Never guess from its extension.
        if self.staging not in self.verified:
            return None
        size, sha = self.verified[self.staging]
        path = self._check(self.staging)
        if path.stat().st_size != size:
            raise ValueError('交付工程的暂存文件大小已变化')
        with path.open('rb') as f:
            if _owner(os.fstat(f.fileno())) != self.owned[self.staging][0]:
                raise ValueError(FOREIGN)
            raw = f.read(size+1)
        if len(raw) != size or digest(raw) != sha:
            raise ValueError('交付工程的暂存文件校验失败')
        return raw

    def audit(self):
        self.review()
        for name, (length, sha) in self.verified.items():
            path = self.path(name)
            saved = stamp(path.lstat())
            if (saved[:3] != self.owned[name][0] or saved[3] != length
                    or checksum(path, self.cancel, expected=saved) != sha):
                raise ValueError('交付文件在核对后发生变化，未发布')

    def publish(self, name):
        from .storage_media_assets import _destination
        check_stop(self.cancel)
        self.audit()
        check_stop(self.cancel)
        self.review()
        if self.staging not in self.verified:
            raise ValueError('交付文件尚未核实')
        target = _destination(self.path(name), self.service)
        _no_replace(self._check(self.staging), target)
        if identity(target) != self.owned[self.staging][0]:
            raise ValueError(FOREIGN)
        self._record(op='end', id=self.uid)
        return target
