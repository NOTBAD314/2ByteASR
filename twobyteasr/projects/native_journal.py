"""Release Rust journal scanner, with a portable reference and ordinary-reader fallback.

The worker owns one immutable input. The native side only writes an offset table.
A table or source error discards the whole result; there is no partially stripped
project. Status is carried in the reader's phase receipt, not in user documents.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import threading

ABI = 0x00010001
VERSION = "0.1.0"
LIMIT = 4096
THRESHOLD = 32 * 1024
JOURNAL = "editor_branch_journal_v1"
MODE = "TUBAI_JOURNAL_MODE"
_local = threading.local()
_lock = threading.Lock()
_loaded = None
_failed = None


class _Span(ctypes.Structure):
    _fields_ = [(k, ctypes.c_size_t) for k in ("key", "size", "start", "stop")]


def artifact():
    if getattr(sys, "frozen", False):
        root = Path(sys._MEIPASS)
        if not root.is_absolute():
            raise ValueError("absolute frozen resource path required")
        return root / "native" / "tubai_core.dll"
    return Path(__file__).resolve().parents[2] / "native/tubai_core/artifacts/tubai_core.dll"


def source_fingerprint(crate):
    return hashlib.sha256(b"\0".join((crate/name).read_bytes() for name in
        ("Cargo.toml","Cargo.lock","src/lib.rs"))).hexdigest()


def _open(path):
    if os.name != "nt" or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise OSError("unsupported platform")
    manifest = json.loads(path.with_suffix(".json").read_bytes())
    if (not isinstance(manifest, dict) or manifest.get("profile") != "release"
            or type(manifest.get("abi")) is not int or manifest["abi"] != ABI
            or not re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("source_sha256")))
            or manifest.get("version") != VERSION or manifest.get("arch") != "x86_64-pc-windows-msvc"
            or hashlib.sha256(path.read_bytes()).hexdigest() != manifest.get("sha256")):
        raise ValueError("native journal ABI, build type or binary mismatch")
    if not getattr(sys,"frozen",False) and manifest.get("source_sha256") != source_fingerprint(path.parents[1]):
        raise ValueError("rebuild the native journal library for these sources")
    # CDLL releases the GIL. Never load from the current directory or PATH.
    library = ctypes.CDLL(str(path.resolve()), winmode=0x00000800 | 0x00000100)
    library.tubai_journal_abi.argtypes = []
    library.tubai_journal_abi.restype = ctypes.c_uint32
    if library.tubai_journal_abi() != ABI:
        raise ValueError("native journal ABI check failed")
    library._build = {k: manifest[k] for k in ("sha256","source_sha256")}
    scan = library.tubai_journal_scan
    scan.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_Span), ctypes.c_size_t]
    scan.restype = ctypes.c_int32
    return library


def _library():
    global _loaded, _failed
    with _lock:
        if _loaded is None and _failed is None:
            try:
                _loaded = _open(artifact())
            except (OSError, ValueError, TypeError, AttributeError, RecursionError, ctypes.ArgumentError) as error:
                _failed = type(error).__name__
                logging.getLogger(__name__).warning("原生历史读取未启用，使用兼容读者 (%s)", _failed)
        return _loaded


def status():
    return dict(getattr(_local, "result", {"backend": "not_called", "calls": 0}))


def _assemble(raw, spans):
    cursor = 0
    arrays = {}
    pieces = []
    for key, left, right in spans:
        if (not key or key in arrays or not cursor <= left < right <= len(raw)
                or raw[left] != 91 or raw[right-1] != 93 or right-left < THRESHOLD):
            raise ValueError("invalid journal span")
        arrays[key] = raw[left:right]
        pieces.extend((memoryview(raw)[cursor:left], b"[]"))
        cursor = right
    if not arrays:
        return None
    pieces.append(memoryview(raw)[cursor:])
    return b"".join(pieces), arrays


def _native(library, raw):
    table = (_Span * LIMIT)()
    # bytes are kept alive throughout the call. No pointers escape the call.
    count = library.tubai_journal_scan(raw, len(raw), table, LIMIT)
    if count < 0 or count > LIMIT:
        raise ValueError("unsupported journal representation")
    spans = []
    for i in range(count):
        row = table[i]
        end = row.key + row.size
        if not (0 < row.size <= 512 and 0 < row.key < end < row.start < row.stop <= len(raw)
                and raw[row.key - 1] == raw[end] == 34):
            raise ValueError("invalid journal key")
        key = raw[row.key:row.key+row.size].decode("utf8")
        spans.append((key, row.start, row.stop))
    return _assemble(raw, spans)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _reject(value):
    raise ValueError("invalid JSON constant")


def _reference(raw):
    """One temporary array at a time, no persistent parsed history.

    Use a decoder to find the end of a candidate, then prove *all* substitutions
    are direct node deltas with a unique ID in the parsed remainder. The sentinels
    only exist in a private temporary copy. Never trust a sentinel from disk.
    """
    source = raw.decode("utf8")
    decoder = json.JSONDecoder(parse_constant=_reject)
    pattern = re.compile(r'(?<!\\)"delta"\s*:\s*(?=\[)')
    tag = "__tubai_" + os.urandom(16).hex()
    cursor = offset = scan = 0
    cuts, pieces = [], []
    while match := pattern.search(source, scan):
        start = match.end()
        value, end = decoder.raw_decode(source, start)
        del value
        scan = end
        if (end-start)*4 < THRESHOLD:
            continue
        size = len(source[start:end].encode("utf8"))
        if size < THRESHOLD:
            continue
        prefix = source[cursor:start]
        offset += len(prefix.encode("utf8"))
        pieces.extend((prefix, json.dumps(tag+str(len(cuts)))))
        cuts.append((offset, offset+size))
        if len(cuts) > LIMIT:
            raise ValueError("journal table limit")
        offset += size
        cursor = end
    if not cuts:
        return None
    pieces.append(source[cursor:])
    obj = json.loads("".join(pieces), object_pairs_hook=_unique, parse_constant=_reject)
    nodes = obj["studio_state"][JOURNAL]["nodes"]
    ids = {node["delta"]: key for key, node in nodes.items()
           if isinstance(node, dict) and isinstance(node.get("delta"), str)}
    return _assemble(raw, ((ids[tag+str(i)], a, b) for i,(a,b) in enumerate(cuts)))


def detach(raw):
    """Return (JSON with empty arrays, original JSON by node id) or None."""
    if type(raw) is not bytes:
        raise TypeError("immutable project bytes required")
    mode = os.environ.get(MODE, "native")
    receipt = _local.result = {"backend": "legacy", "calls": 0}
    if mode == "legacy" or len(raw) < THRESHOLD or JOURNAL.encode() not in raw:
        return None
    try:
        if mode == "python":
            receipt.update(backend="python")
            result = _reference(raw)
        else:
            library = _library()
            if not library:
                receipt.update(fallback=_failed or "unavailable")
                return None
            receipt.update(backend="rust", version=VERSION, profile="release", abi=ABI,
                           path=str(artifact()), calls=1, **library._build)
            result = _native(library, raw)
        receipt.update(nodes=len(result[1]) if result else 0)
        return result
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError,
            OSError, ctypes.ArgumentError) as error:
        receipt.update(backend="legacy", fallback=type(error).__name__)
        return None
