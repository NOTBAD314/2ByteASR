"""One way to keep a small file the user cannot make again: glossary, curves, registers, presets, notes.

The mistake this module makes impossible: a file that could not be read is answered with an empty value, and
the next save writes that value over it. Here a value can only be saved out of ``edit()``, and ``edit()`` only
gives one out after the file was read, or after what could not be read was put aside.

    curves = Durable(path, schema=1, empty=lambda: {'schema_version': 1, 'presets': []})
    shown = curves.read().value                    # never raises, for showing; ``.state`` says how it went
    with curves.edit() as edit:                    # one process at a time, always on the newest content
        edit.value['presets'].append(new)
    edit.receipt                                   # what is on the disk now: its sha256, read back

Beside ``name`` it keeps, with the names ``kept_copy`` already uses, so that both can look after one file:

    name.last-good           the content of the last save or good reading
    name.kept/<time>-<sha>   earlier content: the newest three, one a day for two weeks, and what was there
                             before the content shrank to less than half
    name.damaged-<time>      bytes nobody could read; the same bytes only once
    name.recovery-notice     for the window to say so once
    name.lock                never deleted; the lock is on the open file, so a crash releases it

Not for caches (a bad one is thrown away, no flushing, no copies) and not for projects (they have their own
chain of saves). ``Together`` changes several files or none. ``PaidResults`` keeps answers that cost money
until they are inside a saved project.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import errno
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
import uuid

from . import kept_copy
from .atomic_files import replace_atomic

_log = logging.getLogger(__name__)
KEEP_NEWEST, KEEP_DAYS, KEEP_SHRUNK = 3, 14, 5
_THREADS: dict[str, threading.RLock] = {}
_THREADS_GUARD = threading.Lock()
_HELD = threading.local()


class CannotSave(OSError):
    """Nothing was written, and what is on the disk is as it was. ``reason``: busy, newer, full, refused."""
    def __init__(self, path, reason, message):
        super().__init__(message)
        self.path, self.reason = Path(path), reason


@dataclass(frozen=True)
class Receipt:
    """Proof of a finished save: the file was read back after it was put in place."""
    path: str
    sha256: str
    bytes: int
    at: str


@dataclass(frozen=True)
class Reading:
    """``state``: ok, missing, restored (a copy took the damaged file's place), damaged, newer, busy."""
    value: object
    state: str
    raw: bytes | None = None
    aside: Path | None = None


@dataclass
class Edit:
    value: object
    state: str
    receipt: Receipt | None = field(default=None)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode(value) -> bytes:
    """JSON that can always be read again. Half an emoji cannot be written as UTF-8: it becomes U+FFFD."""
    text = json.dumps(value, ensure_ascii=False, indent=1, allow_nan=False) + '\n'
    try:
        return text.encode('utf-8')
    except UnicodeEncodeError:
        return whole_characters(text).encode('utf-8')


def whole_characters(text: str) -> str:
    """Two halves of an emoji become the emoji, a half on its own becomes U+FFFD."""
    return text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')


def entries(value) -> int:
    """How much the user would miss: the entries of every list and object."""
    if isinstance(value, dict):
        return len(value) + sum(map(entries, value.values()))
    return len(value) + sum(map(entries, value)) if isinstance(value, list) else 0


@contextmanager
def locked(path, timeout: float = 5.0):
    """One writer at a time over threads and processes; also over a network share."""
    path = Path(path)
    key = os.path.normcase(os.path.abspath(path))
    with _THREADS_GUARD:
        mutex = _THREADS.setdefault(key, threading.RLock())
    deadline = time.monotonic() + timeout
    if not mutex.acquire(timeout=timeout):
        raise CannotSave(path, 'busy', f'{path.name} 正在写入，请稍后再试')
    depth = getattr(_HELD, 'depth', None)
    if depth is None:
        depth = _HELD.depth = {}
    stream = None
    try:
        if not depth.get(key):
            path.parent.mkdir(parents=True, exist_ok=True)
            stream = open(path.with_name(path.name + '.lock'), 'a+b')
            _acquire(stream, deadline, path)
        depth[key] = depth.get(key, 0) + 1
        try:
            yield
        finally:
            depth[key] -= 1
    finally:
        if stream is not None:
            stream.close()              # closing the handle releases the lock, whatever happened
        mutex.release()


def _acquire(stream, deadline, path) -> None:
    while True:
        try:
            if os.name == 'nt':
                import msvcrt
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) and getattr(error, 'winerror', None) != 33:
                raise
            if time.monotonic() >= deadline:
                raise CannotSave(path, 'busy', f'{path.name} 正由另一个窗口写入，这次没有保存，请再试一次') from error
            time.sleep(.02)


def put(path, raw: bytes) -> Receipt:
    """The whole new content or the old one, never a part; on the disk before the name changes; then read back."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        try:
            with open(temporary, 'xb') as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            replace_atomic(temporary, path)
        except OSError as error:
            if error.errno == errno.ENOSPC or getattr(error, 'winerror', None) in (39, 112):
                raise CannotSave(path, 'full', f'磁盘满了，{path.name} 没有保存，原来的内容还在') from error
            if isinstance(error, PermissionError):
                raise CannotSave(path, 'refused', f'{path.name} 被占用或不能写入，没有保存，原来的内容还在') from error
            raise
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    seen = kept_copy._bytes(path)
    if seen != raw:
        raise CannotSave(path, 'refused', f'{path.name} 写进去后读回来不一样，请检查磁盘')
    return Receipt(str(path), sha(raw), len(raw), datetime.now(timezone.utc).isoformat(timespec='seconds'))


class Durable:
    """One JSON file. ``schema`` is the newest version this program understands; ``version`` finds it in a value."""

    def __init__(self, path, *, empty=dict, schema: int | None = None, version='schema_version', check=None):
        self.path, self._empty, self.schema, self._version, self._check = Path(path), empty, schema, version, check

    # ------------------------------------------------------------ reading
    def _decode(self, raw: bytes):
        value = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(value, type(self._empty())):
            raise ValueError('not the expected kind of value')
        if self._check is not None and not self._newer(value):
            self._check(value)
        return value

    def _newer(self, value) -> bool:
        found = value.get(self._version) if isinstance(value, dict) else None
        return self.schema is not None and isinstance(found, int) and not isinstance(found, bool) and found > self.schema

    def read(self) -> Reading:
        """For showing. Repairs a damaged file from its copies when it can; never raises, never writes a default."""
        try:
            with locked(self.path, timeout=.5):
                return self._read()
        except OSError:
            try:                                    # somebody is writing: an atomic save leaves the old one readable
                return self._read(repair=False)
            except OSError:
                return Reading(self._empty(), 'busy')

    def _read(self, *, repair=True) -> Reading:
        raw = kept_copy._bytes(self.path)           # waits out a scanner; raises while the file is held
        if raw is not None:
            value, readable = kept_copy._decoded(raw, self._decode)
            if readable:
                if repair and not self._newer(value):
                    self._remember(raw)
                return Reading(value, 'newer' if self._newer(value) else 'ok', raw)
        for good, value in self._copies():
            aside = None
            if repair:
                aside = self._put_aside(raw) if raw is not None else None
                put(self.path, good)
                self._notice(aside, restored=True)
            return Reading(value, 'restored', good, aside)
        return Reading(self._empty(), 'missing' if raw is None else 'damaged', raw)

    def _copies(self):
        """Good copies, newest first. Each is checked: a copy that rotted is not a copy."""
        spare = kept_copy.good_path(self.path)
        for path in [spare, *sorted(self._shelf(), reverse=True)]:
            try:
                raw = kept_copy._bytes(path)
            except OSError:
                continue
            if raw is None or path != spare and not sha(raw).startswith(path.stem.rsplit('-', 1)[-1]):
                continue
            value, readable = kept_copy._decoded(raw, self._decode)
            if readable:
                yield raw, value

    # ------------------------------------------------------------ writing
    @contextmanager
    def edit(self, *, timeout: float = 5.0):
        """The newest content to change. Refuses (``CannotSave``) while it cannot be read or is from a newer program."""
        with locked(self.path, timeout):
            try:
                seen = self._read()
            except OSError as error:
                raise CannotSave(self.path, 'busy', f'{self.path.name} 正被别的程序占用，没有读到原来的内容，这次没有保存') from error
            if seen.state == 'newer':
                raise CannotSave(self.path, 'newer', f'{self.path.name} 是较新版本的程序保存的，这个版本只能看，不能改')
            aside = self._put_aside(seen.raw) if seen.state == 'damaged' else None
            edit = Edit(seen.value, 'started over' if aside else seen.state)
            had = entries(seen.value)               # counted now: the caller changes this very object
            yield edit
            raw = encode(edit.value)
            value = self._decode(raw)               # what is written can be read; a wrong kind of value stops here
            if raw != seen.raw:
                if seen.raw is not None and aside is None:
                    self._shelve(seen.raw, had, entries(value))
                edit.receipt = put(self.path, raw)
                self._remember(raw)
            else:
                edit.receipt = Receipt(str(self.path), sha(raw), len(raw), '')
            if aside:
                self._notice(aside, restored=False)

    def replace(self, value) -> Receipt:
        """Save a whole value made without reading, such as an import. The same checks apply."""
        with self.edit() as edit:
            edit.value = value
        return edit.receipt

    # ------------------------------------------------------------ copies
    def _shelf_folder(self) -> Path:
        return self.path.with_name(self.path.name + '.kept')

    def _shelf(self):
        try:
            return [p for p in self._shelf_folder().iterdir() if re.fullmatch(r'\d{8}-\d{12}(-shrunk)?-[0-9a-f]{16}', p.stem)]
        except OSError:
            return []

    def _remember(self, raw: bytes) -> None:
        spare = kept_copy.good_path(self.path)
        try:
            if kept_copy._bytes(spare) != raw:
                kept_copy.remember(self.path, raw)
        except OSError:
            pass

    def _shelve(self, raw: bytes, had: int, has: int) -> None:
        """Keep what is about to be replaced. A copy that cannot be made does not stop the user's save."""
        shrunk = '-shrunk' if had >= 10 and has < had / 2 else ''
        name = f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S%f')}{shrunk}-{sha(raw)[:16]}.json"
        try:
            folder = self._shelf_folder()
            folder.mkdir(exist_ok=True)
            put(folder / name, raw)
            self._prune()
        except OSError:
            _log.warning('没有留下 %s 上一次的内容', self.path, exc_info=True)

    def _prune(self) -> None:
        kept = sorted(self._shelf(), reverse=True)
        shrunk = [p for p in kept if '-shrunk-' in p.name]
        days: dict[str, Path] = {}
        for path in kept:
            days.setdefault(path.name[:8], path)
        stay = {*kept[:KEEP_NEWEST], *shrunk[:KEEP_SHRUNK], *[days[d] for d in sorted(days, reverse=True)[:KEEP_DAYS]]}
        for path in kept:
            if path not in stay:
                path.unlink(missing_ok=True)

    def _put_aside(self, raw: bytes) -> Path:
        for path in self.path.parent.glob(self.path.name + '.damaged-*'):
            try:
                if path.read_bytes() == raw:
                    return path
            except OSError:
                continue
        return kept_copy.set_aside(self.path, raw)

    def _notice(self, aside, *, restored: bool) -> None:
        if aside is not None:
            kept_copy.leave_notice(self.path, aside, restored=restored)


# ---------------------------------------------------------------- several files, or none
class Together:
    """Change several files as one step.

        with Together(folder, 'install-dictionary') as step:
            step.put(database, raw)
            step.put(register, encode(value))

    Everything is written and flushed under other names first, then a small journal says what belongs where, then
    the names change. ``finish(folder)`` completes a step that was interrupted after its journal was written; before
    that nothing had changed, and the leftovers are removed.
    """
    def __init__(self, folder, name: str):
        self.folder, self.journal = Path(folder), Path(folder) / f'.{name}-{uuid.uuid4().hex}.journal'
        self._rows, self.receipts = [], []

    def put(self, path, raw: bytes) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f'{path.name}.{uuid.uuid4().hex}.staged')
        self._rows.append(dict(staged=str(staged), target=str(path), sha256=sha(raw)))
        with open(staged, 'xb') as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if kind is not None or not self._rows:
            for row in self._rows:
                Path(row['staged']).unlink(missing_ok=True)
            return False
        self.folder.mkdir(parents=True, exist_ok=True)
        put(self.journal, encode(dict(rows=self._rows)))
        self.receipts = _complete(self.journal, self._rows)
        return False

    @staticmethod
    def finish(folder) -> list[str]:
        """Complete what was interrupted, at start-up. Returns the files that got their new content."""
        done = []
        for journal in sorted(Path(folder).glob('.*.journal')):
            rows = json.loads(journal.read_text('utf-8'))['rows']
            done += [r.path for r in _complete(journal, rows)]
        return done


def _complete(journal, rows) -> list[Receipt]:
    receipts = []
    for row in rows:
        staged, target = Path(row['staged']), Path(row['target'])
        raw = kept_copy._bytes(staged)
        if raw is not None and sha(raw) == row['sha256']:
            replace_atomic(staged, target)
        elif sha(kept_copy._bytes(target) or b'') != row['sha256']:
            raise CannotSave(target, 'refused', f'{target.name} 的新内容不见了，这一步没有完成')
        receipts.append(Receipt(str(target), row['sha256'], target.stat().st_size, ''))
    Path(journal).unlink(missing_ok=True)
    return receipts


# ---------------------------------------------------------------- answers that cost money
class PaidResults:
    """Answers wait here from the moment they arrive until a saved project contains them.

        job = box.ask(key, what='翻译', project=project_id)
        answer = job.answer or job.answered(service(...))      # on the disk before anything looks at it
        ... write it into the project, save the project ...
        job.delivered(receipt)

    ``ask`` writes down that a request is about to go out, so a crash leaves a trace of money that may be spent.
    ``waiting()`` lists answers no saved project has. Only delivered ones are ever removed.
    """
    def __init__(self, folder):
        self.folder = Path(folder)

    def ask(self, key: str, **about) -> 'PaidJob':
        """``key``: a hash of everything that shapes the answer. A second process asking the same waits for nobody
        and is told (``job.asked_elsewhere``) that the first may still be paying for it."""
        job = PaidJob(self, sha(key.encode('utf-8', 'surrogatepass')))
        with locked(job.path):
            seen = job.record()
            if seen is None:
                job.write(dict(state='asked', about=about, asked_at=_now(), pid=os.getpid()))
            elif seen['state'] == 'asked':
                job.asked_elsewhere = seen['pid'] != os.getpid() and _alive(seen['pid'])
        return job

    def _records(self):
        for path in sorted(self.folder.glob('*.paid.json')):
            record = PaidJob(self, path.name.split('.')[0]).record()
            if record is not None:
                yield path, record

    def waiting(self, **about) -> list[dict]:
        return [r for _, r in self._records() if r['state'] == 'answered' and all(r['about'].get(k) == v for k, v in about.items())]

    def maybe_paid(self) -> list[dict]:
        """Asked, never answered, and the process is gone: say so before asking again."""
        return [r for _, r in self._records() if r['state'] == 'asked' and not _alive(r['pid'])]

    def tidy(self, days: int = 30) -> int:
        old, gone = time.time() - days * 86400, 0
        for path, record in self._records():
            if record['state'] == 'delivered' and path.stat().st_mtime < old:
                path.unlink(missing_ok=True)
                kept_copy.good_path(path).unlink(missing_ok=True)
                gone += 1
        return gone


class PaidJob:
    def __init__(self, box: PaidResults, name: str):
        self.box, self.path, self.asked_elsewhere = box, box.folder / f'{name}.paid.json', False

    def record(self) -> dict | None:
        try:
            return kept_copy.load(self.path, _checked)
        except ValueError:                          # damaged and no copy: put aside, asked again
            kept_copy.make_room(self.path, _checked)
            return None

    def write(self, record: dict) -> Receipt:
        body = json.loads(encode(record))
        receipt = put(self.path, encode(dict(body, sha256=sha(encode(body)))))
        kept_copy.remember(self.path, self.path.read_bytes())
        return receipt

    @property
    def answer(self):
        record = self.record()
        return record.get('answer') if record and record['state'] != 'asked' else None

    def answered(self, answer):
        """Keep it first, then return it. A full disk must not lose an answer that is in memory: that is only logged."""
        try:
            with locked(self.path):
                record = self.record() or dict(about={}, pid=os.getpid())
                record.pop('sha256', None)
                self.write(dict(record, state='answered', answer=answer, answered_at=_now()))
        except (OSError, ValueError):
            _log.warning('付费结果没有另外留下，只在内存里', exc_info=True)
        return answer

    def delivered(self, receipt: Receipt) -> None:
        with locked(self.path):
            record = self.record()
            if record is not None and record['state'] == 'answered':
                record.pop('sha256', None)
                self.write(dict(record, state='delivered', delivered_at=_now(), into=receipt.path, saved_as=receipt.sha256))


def _checked(raw: bytes) -> dict:
    record = kept_copy.json_object(raw)
    if sha(encode({k: v for k, v in record.items() if k != 'sha256'})) != record.get('sha256'):
        raise ValueError('checksum')
    return record


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _alive(pid) -> bool:
    import psutil
    return bool(pid) and psutil.pid_exists(int(pid))
