"""Version-keyed bounded immutable payload cache and coalesced disk reads.

Never lend a mutable document to another consumer. Cached row bytes have no
Qt objects or references to a live project, undo stack, view, or worker.
"""
from collections import OrderedDict
from concurrent.futures import Future
import json,marshal,threading,time,os
from pathlib import Path

_lock=threading.RLock();_entries=OrderedDict();_flights={}
_read_slots=threading.BoundedSemaphore(2)
_stats=dict(hits=0,misses=0,joined=0,evictions=0,bytes=0,reads=0)
_parked=OrderedDict()
PARK_SECONDS = 420

def identity(path):
    path=Path(path).resolve();st=path.stat()
    return (os.path.normcase(str(path)),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)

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

def _thaw(frozen):
    result={};deadline=time.perf_counter()+.006
    for field,(kind,rows) in frozen.items():
        if kind=='value':result[field]=marshal.loads(rows);continue
        value={} if kind=='dict' else []
        for key,blob in rows:
            item=marshal.loads(blob)
            if kind=='dict':value[key]=item
            else:value.append(item)
            if time.perf_counter()>=deadline:time.sleep(.001);deadline=time.perf_counter()+.006
        result[field]=value
    return result

def _pack_history(payload):
    """The edit history of a large project as compressed text: the window need not take apart what it only keeps."""
    from .document_read import EDIT_JOURNAL_KEY
    from .edit_journal import packed_node, well_formed
    state = payload.get('studio_state') if isinstance(payload, dict) else None
    graph = state.get(EDIT_JOURNAL_KEY) if isinstance(state, dict) else None
    if well_formed(graph):
        nodes = graph['nodes']
        for key in nodes:
            nodes[key] = packed_node(nodes[key])        # one after the other: each is freed at once


def _load_steps_apart(raw):
    """The document with its history packed, reading the history one step at a time; None: read it as a whole.

    All steps of 40 cuts at once are 10 million objects, 700 MB, and the collector went through them again and
    again while they were made (3 of the 4.3 seconds). Only the compact text of a formal save is read like this,
    and only when the history's name stands in it once. Every character is still read by the JSON reader."""
    from json.decoder import scanstring
    from .document_read import EDIT_JOURNAL_KEY
    from .edit_journal import packed_node
    mark = f'"{EDIT_JOURNAL_KEY}":{{'.encode()
    place = raw.find(mark)
    if place < 0 or raw.count(EDIT_JOURNAL_KEY.encode()) != 1:
        return None
    scan = json.JSONDecoder().scan_once

    def members(at, read):
        """``{name: value}`` of the object at ``at`` and the place behind it."""
        found = {}
        if text[at:at+2] == '{}':
            return found, at+2
        while text[at] in '{,' and text[at+1] == '"' and (text[at] == '{') == (not found):
            name, at = scanstring(text, at+2, True)
            if text[at] != ':' or name in found:
                break
            found[name], at = read(name, at+1)
            if text[at] == '}':
                return found, at+1
        raise ValueError('not the compact form')

    def step(_name, at):
        node, at = scan(text, at)
        return packed_node(node), at
    try:
        text = raw[place+len(mark)-1:].decode('utf-8')
        history, end = members(0, lambda name, at: members(at, step) if name == 'nodes' and text[at] == '{' else scan(text, at))
        payload = json.loads(b'%bnull%b' % (raw[:place+len(mark)-1], text[end:].encode('utf-8')))
        state = payload['studio_state']
        if state[EDIT_JOURNAL_KEY] is not None:
            return None
    except (ValueError, StopIteration, IndexError, KeyError, TypeError, RecursionError):
        return None                         # damaged, or written by somebody else: the ordinary reader says which
    state[EDIT_JOURNAL_KEY] = history
    return payload


def parse_document(path):
    started = time.perf_counter()
    raw = Path(path).read_bytes()
    payload = _load_steps_apart(raw)
    try:
        if payload is None:
            import orjson
            import re
            # orjson can coerce out-of-range integer literals to float. Preserve
            # exact numeric metadata and legacy JSON through the standard reader.
            if re.search(rb'[0-9]{19}', raw):
                payload = json.loads(raw)
            else:
                payload = orjson.loads(raw)
    except (ImportError, ValueError):
        payload = json.loads(raw)
    del raw
    _pack_history(payload)
    decoded = time.perf_counter()
    frozen = _freeze(payload, cooperative=False)
    return frozen, {'decode_ms': (decoded-started)*1000, 'encode_ms': (time.perf_counter()-decoded)*1000}


def _parse_worker(connection,path):
    """Pure-data spawn target. Never import or receive GUI/runtime objects."""
    try:
        connection.send((True, parse_document(path)))
    except BaseException as exc:
        connection.send((False,(type(exc).__name__,str(exc))))
    finally:connection.close()

def _read_large(path):
    # stdlib JSON's C decoder holds the GIL. A Python reader thread alone
    # cannot keep the animation moving while it decodes a 130 MB document.
    import multiprocessing
    with _read_slots:
        from ..system.resident_worker import shared_worker
        worker = shared_worker()
        if worker is not None:
            value = worker.call('twobyteasr.projects.project_read_cache:parse_document', str(path), wait=False)
            if value is not None:
                return value
        context=multiprocessing.get_context('spawn')
        receiver,sender=context.Pipe(duplex=False)
        process=context.Process(target=_parse_worker,args=(sender,str(path)),name='project-json-reader',daemon=True)
        try:
            process.start();sender.close()
            if not receiver.poll(120):raise TimeoutError('Project JSON reader timed out')
            ok,value=receiver.recv()
            if not ok:raise ValueError(f'{value[0]}: {value[1]}')
            return value
        finally:
            receiver.close();sender.close()
            if process.pid is not None:
                process.join(1)
                if process.is_alive():process.terminate();process.join(2)
                process.close()

def read_payload(path, *, evidence_rows=None):
    def deliver(payload, frozen):
        if evidence_rows is not None:
            kind, rows = frozen.get('asr_evidence', (None, ()))
            if kind == 'dict':
                evidence = payload['asr_evidence']
                evidence_rows.update((key, (evidence[key], data)) for key, data in rows)
        return payload

    key=identity(path)
    with _lock:
        entry=_entries.get(key)
        if entry is not None:
            _entries.move_to_end(key);_stats['hits']+=1
        future=_flights.get(key)
        owner=entry is None and future is None
        if owner:future=_flights[key]=Future();_stats['misses']+=1
        elif entry is None:_stats['joined']+=1
    if entry is not None or not owner:
        frozen = entry[0] if entry is not None else future.result()
        return deliver(_thaw(frozen), frozen)
    try:
        if key[3]>=4*1024*1024:
            frozen,phases=_read_large(path)
            started=time.perf_counter();payload=_thaw(frozen)
            phases['materialize_ms']=(time.perf_counter()-started)*1000
            with _lock:_stats['last_large_read']=phases
        else:
            with Path(path).open('rb') as stream:
                payload=json.load(stream)
            frozen=_freeze(payload)
        if identity(path)!=key:raise OSError('Project changed while reading; reopen its current version')
        if not isinstance(payload,dict):raise ValueError('Expected project object')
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
            future.set_result(frozen)
        return deliver(payload, frozen)
    except BaseException as exc:
        future.set_exception(exc);raise
    finally:
        with _lock:_flights.pop(key,None)

def clear():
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
