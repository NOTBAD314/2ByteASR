"""Durable per-request receipts for paid cloud transcription, including split requests."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import threading
import time

from ..storage.atomic_files import write_text_atomic


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class ChunkAddress:
    key: str
    file: Path
    legacy: Path


_out, _out_lock = {}, threading.Lock()


@contextmanager
def one_at_a_time(address, check=lambda: None):
    """The same sound of a run that failed or was stopped may still be on its way: its answer is worth waiting for.

    ``check`` raises when this run is stopped meanwhile. Yields whether there was something to wait for."""
    waited = False
    while address is not None:
        with _out_lock:
            if address.file not in _out:
                _out[address.file] = threading.get_ident()
                break
        waited = True
        check()
        time.sleep(.05)
    try:
        if address is None:
            yield waited
            return
        # Separate recognition processes may outlive the cancelled parent.
        from .task_journal import FileLease, TaskBusy
        from .asr_request_budget import SubmissionUncertain
        try:
            lease = FileLease(address.file.with_suffix('.lock')).acquire()
        except (OSError, TaskBusy) as exc:
            raise SubmissionUncertain('分片正在处理或无法独占保存，未重复提交。') from exc
        try:
            yield waited
        finally:
            lease.close()
    finally:
        if address is not None:
            with _out_lock:
                _out.pop(address.file, None)


class PaidChunks:
    def __init__(self, root, endpoint, context, language, *, name='mai-paid-v1', same_account=True, earlier=()):
        # Hash the effective request, including account and prompt; save neither token nor prompt.
        # ``same_account=False``: a new key for the same model and address may reuse what the old
        # one paid for. Running out of money is exactly when the user changes the key.
        everything = {k:v for k,v in endpoint.items() if not k.startswith('_') and k not in ('audit_root', 'audit_request')}
        parameters = {k:v for k,v in everything.items() if same_account or k not in ('api_key', 'key_source')}
        self.scope = _digest([parameters, context, language])
        # ``earlier``: the prompts of this film under its earlier file names. What they were paid for counts, and so
        # does what was kept before 2026-12-26 under this key.
        self.scopes = [_digest([asked, prompt, language]) for asked in ([parameters] if parameters == everything else [parameters, everything])
                       for prompt in (context, *earlier)]
        self.root = Path(root) / name

    def path(self, audio, index, start, end, lo, hi):
        import numpy as np
        view = np.ascontiguousarray(audio)
        audio_hash = hashlib.sha256(memoryview(view).cast('B')).hexdigest()
        key = _digest([audio_hash, view.dtype.str, len(view), index, start, end, lo, hi])
        return ChunkAddress(key, *self._files(self.scope, key))

    def _files(self, scope, key):
        return self.root / scope[:20] / (key[:19] + '.json'), self.root / scope / (key + '.json')

    def read(self, address):
        from ..providers.response_json import loads
        for scope in self.scopes:
            file, legacy = self._files(scope, address.key)
            for path in (file, file.with_suffix('.hold'), legacy):
                try:
                    entry = loads(path.read_text(encoding='utf8'))
                    if path != legacy and entry['scope'] != scope:
                        continue
                    value = entry['value']
                    if (entry['key'] == address.key and isinstance(value, dict)
                            and set(value) in ({'response'}, {'split'}) and entry['digest'] == _digest(value)):
                        return value
                except (OSError, ValueError, TypeError, KeyError):
                    continue
        return {}

    def unresolved(self, address):
        """Only after a cache miss. An unreadable receipt is not proof of non-dispatch."""
        for scope in self.scopes:
            file, legacy = self._files(scope, address.key)
            for path in (file, file.with_suffix('.hold'), legacy):
                try:
                    path.stat()
                except FileNotFoundError:
                    continue
                except OSError:
                    return True
                return True
        return False

    def received(self, address, request):
        """The HTTP 200 body of an unresolved request that did come back but could not be read then.

        ``root`` keeps every reply as evidence, by request name only. It belongs to this hold when it
        came after the hold and no other attempt began under that name since."""
        from ..providers.response_json import loads
        for scope in self.scopes:
            hold = self._files(scope, address.key)[0].with_suffix('.hold')
            try:
                held, entry = hold.stat().st_mtime_ns, json.loads(hold.read_text(encoding='utf8'))
                if entry.get('state') != 'dispatching':
                    continue
                def later(kind):
                    files = self.root.parent.glob(f"{entry.get('request') or request}-attempt*-{kind}.json")
                    return [path for path in files if path.stat().st_mtime_ns >= held]
                replies = later('raw')
                if replies and not later('request'):
                    return loads(max(replies, key=lambda path: path.stat().st_mtime_ns).read_text(encoding='utf8'))
            except (OSError, ValueError, AttributeError):
                continue
        return None

    def reserve(self, address, request=''):
        # Flush before entering the transport. A kill here must leave a question,
        # not an empty cache that silently authorizes a second POST.
        write_text_atomic(address.file.with_suffix('.hold'), json.dumps(
            dict(key=address.key, scope=self.scope, state='dispatching', request=request)))

    def release(self, address):
        address.file.with_suffix('.hold').unlink(missing_ok=True)

    def _store(self, address, path, value):
        entry = dict(key=address.key, scope=self.scope, digest=_digest(value), value=value)
        write_text_atomic(path, json.dumps(entry, ensure_ascii=False))

    def save(self, address, **value):
        self._store(address, address.file, value)
        self.release(address)

    def save_alternate(self, address, **value):
        # Preserve a received answer even when the normal target is temporarily locked.
        self._store(address, address.file.with_suffix('.hold'), value)
