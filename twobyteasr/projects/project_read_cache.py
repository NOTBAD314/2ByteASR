"""Version-keyed bounded immutable payload cache and coalesced disk reads.

Never lend a mutable document to another consumer. Cached row bytes have no
Qt objects or references to a live project, undo stack, view, or worker.
"""
from collections import OrderedDict
from concurrent.futures import CancelledError, Future, wait
from functools import lru_cache
import json,marshal,re,threading,time,os
from pathlib import Path

_lock=threading.RLock();_entries=OrderedDict();_flights={}
_read_slots=threading.BoundedSemaphore(2)
_stats=dict(hits=0,misses=0,joined=0,evictions=0,bytes=0,reads=0)
_parked=OrderedDict()
PARK_SECONDS = 420

def _stat_fields(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


class _VersionRead:
    """Single-flight digest for an exact file version, never a mutable project."""
    def __init__(self):
        self.lock = threading.Lock()
        self.digest = self.first_read = None

    def read(self, path, fields, change, capture):
        from hashlib import sha256
        from .project_recovery_inspection import _changed_at
        with self.lock:
            if self.digest is not None:
                return self.digest
            total = sha256()
            parts = [] if capture and fields[2] < 4*1024*1024 else None
            size = 0
            with path.open('rb') as stream:
                if _stat_fields(os.fstat(stream.fileno())) != fields:
                    raise OSError('读取时工程已改变，请重新打开。')
                while chunk := stream.read(1024*1024):
                    size += len(chunk)
                    if size > fields[2]:
                        raise OSError('读取时工程已改变，请重新打开。')
                    total.update(chunk)
                    if parts is not None:
                        parts.append(chunk)
            now = path.stat()
            if size != fields[2] or _stat_fields(now) != fields or _changed_at(path, now) != change:
                raise OSError('读取时工程已改变，请重新打开。')
            self.first_read = b''.join(parts) if parts is not None else None
            self.digest = total.hexdigest()
            return self.digest


@lru_cache(maxsize=128)
def _known_digest(path, fields, change):
    # The cache contains locks and digests. The elected reader takes the
    # bytes immediately, below, so a hit never retains a second manuscript.
    return _VersionRead()


def _identify(path, *, capture=False):
    from .project_recovery_inspection import _changed_at
    path = Path(path).resolve()
    st = path.stat()
    fields = _stat_fields(st)
    change = _changed_at(path, st)
    # Never trust mtime + size on a volume without a change clock.
    with _lock:
        read = _known_digest(path, fields, change) if change is not None and st.st_ino else _VersionRead()
    digest = read.read(path, fields, change, capture)
    return (os.path.normcase(str(path)), *fields, digest), read


def identity(path):
    return _identify(path)[0]


def budget():
    from ..system.memory_budget import memory_status
    status=memory_status()
    limit=min(768*1024**2,max(0,status['available']//8))
    if status['rss']>status['total']//4:limit=min(limit,128*1024**2)
    return limit


def stats():
    with _lock:return dict(_stats,entries=len(_entries),inflight=len(_flights),budget=budget(),
        parked=len(_parked),parked_estimated_bytes=sum(row[3] for row in _parked.values()))

def park(path,project,store,consistency):
    """Keep at most one clean detached document for the next library reopen.

    Ownership is transferred, never shared: checkout removes it atomically.
    The estimate is deliberately conservative and independent of byte cache.
    """
    if project is None or store is None:return
    runtime=getattr(project,'_studio_state_runtime',None)
    if runtime is None or runtime.has_subscribers or runtime._active is not None:return
    try:key=identity(path)
    except OSError:return
    if getattr(project, '_studio_disk_version', key) != key:
        return  # never park a stale view under another writer's file identity
    estimate=key[3]*8
    if estimate>budget()*2:return
    with _lock:
        _parked.clear()
        _parked[key]=(project,store,consistency,estimate,time.monotonic())
        if cached:=_entries.pop(key,None):
            _stats['bytes']-=cached[1]

def take(path):
    try:key=identity(path)
    except OSError:return None
    with _lock:
        for old in list(_parked):
            if old!=key or time.monotonic()-_parked[old][4]>=PARK_SECONDS or _parked[old][3]>budget()*2:
                _parked.pop(old,None)
        row=_parked.pop(key,None)
        if row is None:return None
        _stats['parked_hits']=_stats.get('parked_hits',0)+1
    project,store,consistency,_,_=row
    runtime=project._studio_state_runtime
    project._prepared_open=(project.project_id,runtime.revision,consistency,0,store)
    return project

def release_open_bytes(path):
    """The open document owns these rows now. Coalesced readers retain their own reference."""
    try:
        key=identity(path)
    except OSError:
        return
    with _lock:
        if entry:=_entries.pop(key,None):
            _stats['bytes']-=entry[1]


def _freeze(payload, *, cooperative=True):
    if not isinstance(payload, dict):
        raise ValueError('Expected project object')
    result={};deadline=time.perf_counter()+.006
    for field,value in payload.items():
        if isinstance(value,dict):items=value.items();kind='dict'
        elif isinstance(value,list):items=enumerate(value);kind='list'
        else:result[field]=('value',marshal.dumps(value));continue
        rows=[]
        for key,row in items:
            rows.append((key,marshal.dumps(row, 2 if field == 'asr_evidence' else 4)))
            if cooperative and time.perf_counter()>=deadline:time.sleep(.001);deadline=time.perf_counter()+.006
        result[field]=(kind,tuple(rows))
    return result

_HISTORY = 'editor_branch_journal_v1'


def _attach_deltas(state, rows, *, deferred):
    # Tuple keys only come from our private reader below. JSON keys are always
    # strings. Never pass a byte range taken from a project file to marshal.
    nodes = state[_HISTORY]['nodes']
    if deferred:
        from .edit_journal import JournalRecords, JsonDelta
    for key, data in rows:
        node = nodes[key]
        if node.get('delta') != []:
            raise ValueError('unexpected edit journal placeholder')
        node['delta'] = JournalRecords(JsonDelta(data)) if deferred else json.loads(data)


def _thaw(frozen, *, defer_journal=False):
    result={};deadline=time.perf_counter()+.006
    for field,(kind,rows) in frozen.items():
        if kind=='value':result[field]=marshal.loads(rows);continue
        value={} if kind=='dict' else []
        detached = []
        for key,blob in rows:
            if field == 'studio_state' and type(key) is tuple:
                detached.append((key[0], blob))
                continue
            item=marshal.loads(blob)
            if kind=='dict':value[key]=item
            else:value.append(item)
            if time.perf_counter()>=deadline:time.sleep(.001);deadline=time.perf_counter()+.006
        if detached:
            _attach_deltas(value, detached, deferred=defer_journal)
        result[field]=value
    return result

_DIGITS = bytes.maketrans(b"0123456789", b"0"*10)


def _large_integer_possible(raw):
    # Conservative fast path. bytes.translate runs in C and adjacent blocks
    # overlap, so no 19+ digit run can fall through a seam. Exclude only
    # runs whose preceding byte cannot start a JSON integer token.
    size = 1024*1024
    for offset in range(0, len(raw), size):
        left = max(0, offset-19)
        data = raw[left:offset+size].translate(_DIGITS)
        pos = data.find(b"0"*19)
        while pos >= 0:
            absolute = left+pos
            if absolute == 0 or raw[absolute-1] in b" \t\r\n[,:-":
                # All positive 19-digit integers (notably mtime_ns) fit
                # uint64. Signed negatives and longer runs take the exact
                # stdlib path. Inspect the original bytes across seams.
                if ((absolute and raw[absolute-1] == 45)
                        or raw[absolute+19:absolute+20].isdigit()):
                    return True
            pos = data.find(b"0"*19, pos+19)
    return False


_HALVES = re.compile(rb'\\u[dD][89a-fA-F]..')
_PAIRS = re.compile(rb'\\u[dD][89abAB]..\\u[dD][c-fC-F]..')


def plain_json(raw):
    """A project as text, with nothing in it that only Python can hold.

    Python wrote ``NaN`` and ``Infinity`` into projects without a word. The writer reads them as null; the window
    kept the number, and the two never agreed again: every save and every recovery point was refused."""
    from ..storage.atomic_files import whole_number, whole_value
    changed = []
    wide = False

    def constant(name):
        changed.append(name)

    def number(text):
        nonlocal wide
        value = whole_number(text)
        if type(value) is not int:
            wide = True
            changed.append(text)
        return value
    payload = json.loads(raw, parse_constant=constant, **(dict(parse_int=number) if _large_integer_possible(raw) else {}))
    if wide and isinstance(payload, dict):
        # Opaque top-level values travel outside the Rust numeric projection.
        # Recover their actual JSON integers rather than an approximate float.
        from .studio_project import SubtitleProject
        exact = json.loads(raw, parse_constant=lambda _: None)
        for key, value in exact.items():
            if key not in SubtitleProject.__dataclass_fields__ and key not in ('autosave', 'recognition_evidence_files'):
                payload[key] = value
            elif value != payload[key]:
                raise ValueError('工程包含无法精确保存的整数，未继续转换。请保留原文件。')
            else:
                # Passing the numeric gate only proves equal values. For
                # example, float(2**70) compares equal to the integer. Keep
                # the exact JSON type for the file reader and its seals.
                payload[key] = value
    if (b'\\ud' in raw or b'\\uD' in raw) and len(_HALVES.findall(raw)) != 2*len(_PAIRS.findall(raw)):
        payload = whole_value(payload)          # half an emoji
        changed.append('half')
    if changed and isinstance(payload, dict):
        _seal_again(payload, raw)
    return payload


def _seal_again(payload, raw):
    """The mark of a recovery point was made of the values as they stood in the file: compare it with those."""
    from .media_graph_integrity import graph_integrity
    note = payload.get('autosave')
    mark = note.get('media_graph_integrity') if isinstance(note, dict) else None
    if isinstance(mark, dict) and mark.get('sealed') is not True and mark == graph_integrity(json.loads(raw)):
        note['media_graph_integrity'] = graph_integrity(payload)


_EXTENSIONS = ('checkpoint_extensions',)  # A private key that cannot occur in JSON.


def _checkpoint(raw):
    from ..storage.studio_checkpoint import decode
    extensions = {}
    payload = decode(raw, extensions=extensions)
    if extensions:
        payload[_EXTENSIONS] = extensions
    return payload


def parse_document(path, *, failed_worker=None):
    started = time.perf_counter()
    raw = Path(path).read_bytes()
    read = time.perf_counter()
    if raw.startswith(b'2BYTES'):
        payload = _checkpoint(raw)
        decoded = time.perf_counter()
        frozen = _freeze(payload, cooperative=False)
        return frozen, dict(decode_ms=(decoded-started)*1000, encode_ms=(time.perf_counter()-decoded)*1000,
                            read_ms=(read-started)*1000, journal=dict(backend='studio'))
    from . import native_journal
    split = None if failed_worker else native_journal.detach(raw)
    deltas = {}
    if split is not None:
        raw, deltas = split
    separated = time.perf_counter()
    if failed_worker:
        # A lost IPC connection cannot identify the offending library.
        # Retry once without either native fast path in a fresh process.
        journal = dict(backend='legacy', calls=0, fallback='worker_lost', **failed_worker)
        payload = plain_json(raw)
    else:
        journal = native_journal.status()
        try:
            import orjson
            # orjson can coerce out-of-range integer literals to float.
            payload = plain_json(raw) if _large_integer_possible(raw) else orjson.loads(raw)
        except (ImportError, ValueError):
            payload = plain_json(raw)
    decoded = time.perf_counter()
    frozen = _freeze(payload, cooperative=False)
    if deltas:
        kind, rows = frozen['studio_state']
        frozen['studio_state'] = kind, rows + tuple(((key,), blob) for key, blob in deltas.items())
    return frozen, {'decode_ms': (decoded-started)*1000, 'encode_ms': (time.perf_counter()-decoded)*1000,
                    'read_ms': (read-started)*1000, 'detach_ms': (separated-read)*1000,
                    'parse_ms': (decoded-separated)*1000, 'detached_nodes': len(deltas),
                    'detached_bytes': sum(map(len, deltas.values())), 'journal': journal}


def _parse_worker(connection, path, failed_worker, fault_file):
    """Pure-data spawn target. Never import or receive GUI/runtime objects."""
    from ..diagnostics.worker_faults import enable_worker_faults
    enable_worker_faults(fault_file)
    try:
        connection.send((True, parse_document(path, failed_worker=failed_worker)))
    except BaseException as exc:
        connection.send((False,(type(exc).__name__,str(exc))))
    finally:connection.close()

def _check_cancel(cancel_check):
    if cancel_check and cancel_check():
        raise CancelledError('Project reader retired')


def _read_large(path, cancel_check=None):
    # stdlib JSON's C decoder holds the GIL. A Python reader thread alone
    # cannot keep the animation moving while it decodes a 130 MB document.
    while not _read_slots.acquire(timeout=0.05):
        _check_cancel(cancel_check)
    try:
        _check_cancel(cancel_check)
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        failure = {}
        if worker is not None:
            value = worker.call('twobyteasr.projects.project_read_cache:parse_document', str(path),
                                wait=False, cancel_check=cancel_check, transport_failure=failure)
            _check_cancel(cancel_check)
            if value is not None:
                return value
            if worker.closed:
                # Shutdown is intentional. Do not launch another child from
                # the retiring application to replace this one.
                raise CancelledError('Project worker closed')
        if not failure:
            value = _spawn_reader(path, cancel_check, failure)
            if value is not None:
                return value
        _check_cancel(cancel_check)
        return _spawn_reader(path, cancel_check, failure)
    finally:
        _read_slots.release()


def _spawn_reader(path, cancel_check, failure):
    import multiprocessing
    from ..diagnostics.worker_faults import fault_target, report_lost_worker
    context = multiprocessing.get_context('spawn')
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=_parse_worker, args=(sender, str(path), failure, fault_target()),
                              name='project-json-reader', daemon=True)
    try:
        process.start()
        sender.close()
        deadline = time.monotonic() + 120
        try:
            while not receiver.poll(0.05):
                _check_cancel(cancel_check)
                if time.monotonic() >= deadline:
                    raise TimeoutError('Project JSON reader timed out')
            ok, value = receiver.recv()
        except TimeoutError:
            raise
        except (EOFError, OSError) as error:
            status = report_lost_worker(process, 'project-json-reader', error)
            if failure:
                raise OSError(f'Compatibility reader failed ({status})') from error
            failure.update(exit_status=status, error=type(error).__name__)
            return None
        if not ok:
            raise ValueError(f'{value[0]}: {value[1]}')
        return value
    finally:
        receiver.close()
        sender.close()
        if process.pid is not None:
            process.join(0 if cancel_check and cancel_check() else 1)
            if process.is_alive():
                process.terminate()
                process.join(2)
            process.close()

def read_payload(path, *, evidence_rows=None, defer_journal=False, cancel_check=None, extensions=None):
    def deliver(payload, frozen):
        groups = payload.pop(_EXTENSIONS, None)
        if extensions is not None and groups:
            extensions.update(groups)
        if evidence_rows is not None:
            kind, rows = frozen.get('asr_evidence', (None, ()))
            if kind == 'dict':
                evidence = payload['asr_evidence']
                evidence_rows.update((key, (evidence[key], data)) for key, data in rows)
        return payload

    while True:
        _check_cancel(cancel_check)
        key, checked = _identify(path, capture=True)
        with _lock:
            # One caller, and only the one that owns the decode, takes
            # the exact small JSON/checkpoint bytes that produced this key.
            raw, checked.first_read = checked.first_read, None
            entry = _entries.get(key)
            if entry is not None:
                _entries.move_to_end(key)
                _stats['hits'] += 1
            elif key not in _flights:
                future = _flights[key] = Future()
                _stats['misses'] += 1
                break
            else:
                future = _flights[key]
                _stats['joined'] += 1
        if entry is not None:
            frozen = entry[0]
        else:
            if cancel_check:
                while not wait([future], timeout=0.05).done:
                    _check_cancel(cancel_check)
            try:
                frozen = future.result()
            except CancelledError:
                # A retired Studio tab cannot cancel a different reader.
                continue
        _check_cancel(cancel_check)
        return deliver(_thaw(frozen, defer_journal=defer_journal), frozen)
    try:
        if key[3]>=4*1024*1024:
            frozen,phases=_read_large(path, cancel_check) if cancel_check else _read_large(path)
            _check_cancel(cancel_check)
            started=time.perf_counter();payload=_thaw(frozen, defer_journal=defer_journal)
            phases['materialize_ms']=(time.perf_counter()-started)*1000
            with _lock:_stats['last_large_read']=phases
        else:
            if raw is None:
                with Path(path).open('rb') as stream:
                    raw = stream.read()
                from hashlib import sha256
                if sha256(raw).hexdigest() != key[-1]:
                    raise OSError('读取时工程已改变，请重新打开。')
            if raw.startswith(b'2BYTES'):
                payload = _checkpoint(raw)
            else:
                payload=plain_json(raw)
            frozen=_freeze(payload)
        _check_cancel(cancel_check)
        if identity(path)!=key:raise OSError('Project changed while reading; reopen its current version')
        size=sum(len(rows) if kind=='value' else sum(len(blob) for _,blob in rows) for kind,rows in frozen.values())
        with _lock:
            _stats['reads']+=1
            limit=budget()
            for old in list(_entries):
                if old[0]==key[0]:
                    _stats['bytes']-=_entries.pop(old)[1];_stats['evictions']+=1
            if size<=limit:_entries[key]=(frozen,size);_stats['bytes']+=size
            while _entries and _stats['bytes']>limit:
                _,(_,released)=_entries.popitem(last=False);_stats['bytes']-=released;_stats['evictions']+=1
            _flights.pop(key)
            future.set_result(frozen)
        return deliver(payload, frozen)
    except BaseException as exc:
        with _lock:
            if _flights.get(key) is future:
                _flights.pop(key)
                future.set_exception(exc)
        raise

def clear():
    _known_digest.cache_clear()
    with _lock:
        _entries.clear();_parked.clear();_stats['bytes']=0

def trim():
    """Idle pressure recovery; called only on the GUI's safe collection turn."""
    limit=budget()
    with _lock:
        while _entries and _stats['bytes']>limit:
            _,(_,released)=_entries.popitem(last=False)
            _stats['bytes']-=released;_stats['evictions']+=1
        for key in list(_parked):
            if _parked[key][3]>limit*2 or time.monotonic()-_parked[key][4]>=PARK_SECONDS:
                _parked.pop(key,None);_stats['evictions']+=1
