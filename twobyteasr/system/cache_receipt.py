"""Versioned receipts for rebuildable stream copies and timestamp maps."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .cache_identity import checksum


def read_receipt(path, domain):
    """A torn, displaced, old or edited receipt is a miss."""
    path = Path(path)
    try:
        data = json.loads(path.read_text("utf-8"))
        proof = data.pop("cache_proof")
        if proof == checksum([domain, path.parent.name, path.name, data]):
            return data
    except (OSError, AttributeError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return {}


def write_receipt(path, domain, data):
    """Commit the marker last. A reader must still verify the referenced file."""
    path = Path(path)
    proof = checksum([domain, path.parent.name, path.name, data])
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            json.dump(dict(data, cache_proof=proof), out, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path
