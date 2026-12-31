"""Atomic text writes, tolerating a brief Windows reader/scanner share lock.

Formerly ``twobyteasr/theme_persistence.py``: it started with theme drafts
but is now the shared atomic writer for model, download, speaker and design
records.
"""
import codecs
import json
import os
from pathlib import Path
import time
import uuid


def whole_characters(text: str) -> str:
    """Two halves of an emoji become the emoji, a half on its own becomes U+FFFD."""
    return text.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')


def whole_value(value):
    """An answer from outside with every half emoji marked, the same object when it has none."""
    text = json.dumps(value, ensure_ascii=False)
    try:
        text.encode('utf-8')
        return value
    except UnicodeEncodeError:
        return json.loads(whole_characters(text))


def whole_number(text):
    """An integer that fits 64 bits, or the nearest number. A longer one was never a time, a place or a count."""
    value = int(text)
    return value if -2**63 <= value < 2**64 else float(value)


def plain_value(value, found=None, *, bare=False):
    """``value`` as the writer can hold it too: its JSON knows no NaN, no half emoji and no longer integer.
    ``bare``: bytes, which have no form there, are left empty instead of refused."""
    text = json.dumps(storable(value, found, bare=bare), ensure_ascii=False)
    return json.loads(whole_characters(text), parse_int=whole_number, parse_constant=lambda _name: None)


def storable(value, found=None, depth=0, *, bare=False):
    """``value`` as JSON can hold it; the names of the types that had to be changed go into ``found``.

    Only after an encoder refused: one number of numpy's, one set or one date anywhere in a project stopped
    its saving and its recovery point together."""
    kind = type(value)
    if value is None or kind in (str, int, float, bool):
        return value
    if depth > 400:
        found is not None and found.add('nesting')
        return None
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str):
                key = json.dumps(key) if key is None or isinstance(key, (bool, int, float)) else str(key)
            result[key] = storable(item, found, depth + 1, bare=bare)
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value:
            result.append(storable(item, found, depth + 1, bare=bare))
        return result
    if isinstance(value, (str, int, float)):
        return value
    found is not None and found.add(kind.__name__)
    if isinstance(value, (set, frozenset)):
        return storable(sorted(value, key=str), found, depth + 1, bare=bare)
    if isinstance(value, (bytes, bytearray)):
        # marshal turns numpy's numbers into their raw bytes. Text made of those would be a wrong value without a word.
        if bare:
            return None
        raise TypeError('bytes have no form in a project file')
    for name in ('tolist', 'isoformat'):                # numpy's numbers and arrays, dates
        if callable(getattr(value, name, None)):
            return storable(getattr(value, name)(), found, depth + 1, bare=bare)
    return str(value)


def _whole(error):
    # Bytes, not text: the UTF-8 encoder takes only ASCII text from an error handler.
    return whole_characters(error.object[error.start:error.end]).encode('utf-8'), error.end


# ``errors='whole-characters'`` for every file that holds the user's words. An AI answer can carry half an
# emoji (the escape d83d without its second half). UTF-8 has no form for it, and one such letter in one
# caption stopped every later save of the whole project.
codecs.register_error('whole-characters', _whole)


def replace_atomic(temporary, target):
    """Publish complete bytes, waiting out a Windows share lock (virus scanner, sync tool) for 0.6 s."""
    for attempt in range(7):
        try:
            from .guarded_publish import publish_if_guarded
            if not publish_if_guarded(temporary, target):
                os.replace(temporary, target)
            return
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32) or attempt == 6:
                raise
            time.sleep(.01 * (2 ** attempt))


def write_text_atomic(path,text):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('w',encoding='utf8',newline='\n',errors='whole-characters') as handle:
            handle.write(text);handle.flush();os.fsync(handle.fileno())
        replace_atomic(temporary, path)
        return path
    finally:
        temporary.unlink(missing_ok=True)


def write_bytes_atomic(path, content: bytes, *, flush=True) -> Path:
    """``flush=False``: whoever asks sees to it that the disk really has it (``paint_store``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as handle:
            handle.write(content)
            if flush:
                handle.flush()
                os.fsync(handle.fileno())
        replace_atomic(temporary, path)
        return path
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
