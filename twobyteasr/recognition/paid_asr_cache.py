"""Durable per-request receipts for paid cloud transcription, including split requests."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from ..storage.atomic_files import write_text_atomic


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class ChunkAddress:
    key: str
    file: Path
    legacy: Path


class PaidChunks:
    def __init__(self, root, endpoint, context, language, *, name='mai-paid-v1', same_account=True):
        # Hash the effective request, including account and prompt; save neither token nor prompt.
        # ``same_account=False``: a new key for the same model and address may reuse what the old
        # one paid for. Running out of money is exactly when the user changes the key.
        ignored = ('audit_root', 'audit_request') + (() if same_account else ('api_key', 'key_source'))
        parameters = {k:v for k,v in endpoint.items() if not k.startswith('_') and k not in ignored}
        self.scope = _digest([parameters, context, language])
        self.root = Path(root) / name

    def path(self, audio, index, start, end, lo, hi):
        import numpy as np
        view = np.ascontiguousarray(audio)
        audio_hash = hashlib.sha256(memoryview(view).cast('B')).hexdigest()
        key = _digest([audio_hash, view.dtype.str, len(view), index, start, end, lo, hi])
        return ChunkAddress(key, self.root / self.scope[:20] / (key[:19] + '.json'),
                            self.root / self.scope / (key + '.json'))

    def read(self, address):
        for path in (address.file, address.legacy):
            try:
                entry = json.loads(path.read_text(encoding='utf8'))
                if path == address.file and entry['scope'] != self.scope:
                    continue
                value = entry['value']
                if entry['key'] == address.key and entry['digest'] == _digest(value):
                    return value
            except (OSError, ValueError, TypeError, KeyError):
                continue
        return {}

    def save(self, address, **value):
        entry = dict(key=address.key, scope=self.scope, digest=_digest(value), value=value)
        write_text_atomic(address.file, json.dumps(entry, ensure_ascii=False))
