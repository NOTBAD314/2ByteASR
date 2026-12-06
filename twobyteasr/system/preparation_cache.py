"""Small disposable JSON receipts for recognition preparation."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

from ..runtime_paths import get_runtime_paths


def receipt_path(group, key):
    name = hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    return get_runtime_paths().cache_root / group / (name + ".json")


def read(path):
    try:
        return json.loads(path.read_text("utf8"))
    except (OSError, ValueError):
        return None


def save(path, value):
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            json.dump(value, out, ensure_ascii=True)
        os.replace(temporary, path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def change_time(stream):
    """Windows st_ctime is creation time. Read the filesystem change clock."""
    if os.name != "nt":
        return os.fstat(stream.fileno()).st_ctime_ns
    import ctypes
    import msvcrt
    data = (ctypes.c_longlong * 5)()
    ok = ctypes.windll.kernel32.GetFileInformationByHandleEx(
        ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno())), 0, ctypes.byref(data), ctypes.sizeof(data))
    return data[3] if ok and data[3] else None
