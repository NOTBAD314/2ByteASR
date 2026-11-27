"""Exact existing glossary statistics in an owned process, outside the GUI GIL."""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

MAX_BYTES = 64 * 1024 * 1024
_SUMMARY_TIMEOUT_SECONDS = 60.0


def source_request(legacy, enabled, active, current):
    """Capture lookup policy on its owner and let the worker read one JSON revision."""
    loader = getattr(legacy,"_FILE_PAYLOAD_LOADER",None)
    if loader is None or loader is not getattr(legacy,"load_learned_term_payload",None):
        return None
    from .query_index import file_identity, _source_digest
    path = str(legacy.LEARNED_TERMS_PATH)
    ids = {key:legacy.resolve_glossary_identity(key) for key in (*enabled,current) if key}
    identities, profiles, paths = {}, {}, {}
    for name, row in legacy.load_game_profiles().items():
        if not isinstance(row,dict):
            continue
        value = row.get("identity",name)
        resolved = legacy.runtime_game_identity(value)
        if resolved in ids.values():
            profiles[name] = row
            identities[value] = resolved
            paths[name] = list(map(str,legacy._profile_lexicon_paths_for(row)))
    return dict(source=path, digest=_source_digest(path,file_identity(path)), enabled=enabled,
                active=active, current=current, ids=ids, identities=identities, profiles=profiles, paths=paths)


def _source_summary(request):
    from hashlib import sha256
    from types import SimpleNamespace
    from .terminology import GlossarySnapshot, conflict_card_targets, snapshot_glossaries
    path = Path(request["source"])
    raw = path.read_bytes() if path.is_file() else b""
    if (sha256(raw).hexdigest() if raw else "") != request["digest"]:
        raise ValueError("Glossary revision changed")
    data = json.loads(raw.decode("utf-8-sig")) if raw else {}
    profiles = request["profiles"]
    paths = {id(row):request["paths"][name] for name,row in profiles.items()}
    owner = SimpleNamespace(load_game_profiles=lambda:profiles,load_learned_term_payload=lambda:data,
        resolve_glossary_identity=request["ids"].get,runtime_game_identity=request["identities"].get,
        _profile_lexicon_paths_for=lambda row:paths.get(id(row),()))
    enabled,active,current = request["enabled"],request["active"],request["current"]
    snapshot = snapshot_glossaries(owner,enabled if active else ())
    summary = snapshot.summary()
    if active and enabled == [current]:
        local, detail = snapshot, summary
    elif current:
        selected = next((lib for lib in snapshot.libraries if lib.id==current),None)
        local = GlossarySnapshot((selected,)) if selected else snapshot_glossaries(owner,(current,))
        detail = local.summary()
    else:
        local, detail = snapshot, {}
    conflicts = [*summary["conflicts"],*detail.get("conflicts",())]
    detail = dict(detail,conflict_card_targets=conflict_card_targets(local.libraries,conflicts,current))
    return [[lib.name for lib in snapshot.libraries],summary,detail]


def evaluate(payload):
    from .terminology import GlossarySnapshot
    if isinstance(payload,dict) and "source" in payload:
        return _source_summary(payload)
    if isinstance(payload,list):
        return [GlossarySnapshot.from_dict(item).summary() for item in payload]
    libraries = GlossarySnapshot.from_dict({"libraries":payload["libraries"]}).libraries
    return [GlossarySnapshot(tuple(libraries[i] for i in group)).summary() for group in payload["groups"]]


def summarize(snapshots, cancel):
    """Called by one daemon coordinator, never the GUI thread. Private pipes only."""
    from .terminology import GlossarySnapshot
    libraries = {}
    positions = {}
    groups = []
    for snapshot in snapshots:
        group = []
        for lib in snapshot.libraries:
            key = id(lib)
            if key not in positions:
                positions[key] = len(libraries)
                libraries[key] = lib
            group.append(positions[key])
        groups.append(group)
    wire = GlossarySnapshot(tuple(libraries.values())).to_dict()
    wire["groups"] = groups
    return process_request(wire,cancel)


def process_request(wire, cancel):
    from ..system.processes import popen_hidden_subprocess
    if cancel.is_set(): raise RuntimeError("Glossary summary cancelled")
    request = json.dumps(wire,ensure_ascii=False,separators=(",",":")).encode("utf8")
    if len(request) > MAX_BYTES: raise ValueError('Glossary summary exceeds bounded request size')
    root = Path(__file__).resolve().parents[2]
    command = [sys.executable, '--glossary-summary-worker'] if getattr(sys,'frozen',False) else [
        sys.executable, '-m', 'twobyteasr.glossary.summary_process']
    process = popen_hidden_subprocess(command, purpose='glossary summary', own_process_tree=True,
        cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.perf_counter()+_SUMMARY_TIMEOUT_SECONDS
    finished = threading.Event()
    aborted = []
    def monitor():
        while not finished.wait(.1):
            reason = 'cancelled' if cancel.is_set() else 'timed out' if time.perf_counter() >= deadline else ''
            if reason:
                aborted.append(reason)
                try: process.kill()
                except OSError: pass
                return
    watcher = threading.Thread(target=monitor, name='glossary-summary-cancel', daemon=True)
    watcher.start()
    try:
        # Keep stdin registered until the complete request and EOF are sent.
        # Retrying communicate(input=None) after a short POSIX timeout can
        # strand an unfinished large write. The watcher retains prompt cancel
        # and the original deadline even while Windows is writing to the pipe.
        try:
            output, _error = process.communicate(input=request, timeout=_SUMMARY_TIMEOUT_SECONDS+1)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('Glossary summary timed out') from exc
        if aborted or cancel.is_set():
            raise RuntimeError('Glossary summary '+(aborted[0] if aborted else 'cancelled'))
        if process.returncode or len(output)>MAX_BYTES:
            raise RuntimeError('Glossary summary worker failed')
        response = json.loads(output.decode('utf8'))
        if 'error' in response: raise RuntimeError(response['error'])
        return response['summaries']
    finally:
        finished.set()
        watcher.join(timeout=.3)
        if process.poll() is None:
            process.kill()
            try: process.communicate(timeout=2)
            except subprocess.TimeoutExpired: pass


def _ensure_stdio():
    if os.name!='nt': return
    import ctypes
    import io
    import msvcrt
    kernel=ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetStdHandle.argtypes=[ctypes.c_ulong]
    kernel.GetStdHandle.restype=ctypes.c_void_p
    for number,name,flags in ((-10,'stdin',os.O_RDONLY),(-11,'stdout',os.O_WRONLY)):
        if getattr(sys,name) is not None: continue
        handle=kernel.GetStdHandle(number & 0xffffffff)
        if handle in (None,0,ctypes.c_void_p(-1).value): raise RuntimeError('Private worker pipe missing')
        stream=os.fdopen(msvcrt.open_osfhandle(handle,os.O_BINARY|flags),'rb' if name=='stdin' else 'wb',buffering=0)
        setattr(sys,name,io.TextIOWrapper(stream,encoding='utf8',write_through=True))


def main():
    os.environ['TWOBYTEASR_PROCESS_ROLE']='glossary-summary'
    _ensure_stdio()
    try:
        data=sys.stdin.buffer.read(MAX_BYTES+1)
        if len(data)>MAX_BYTES: raise ValueError('Oversized glossary summary request')
        response={'summaries':evaluate(json.loads(data.decode('utf8')))}
    except Exception as exc:
        response={'error':type(exc).__name__}
    sys.stdout.buffer.write(json.dumps(response,ensure_ascii=False).encode('utf8'))
    sys.stdout.buffer.flush()
    return 0


if __name__=='__main__': raise SystemExit(main())
