"""Bounded, process-local SHA-256 reuse for stable render inputs only."""
from collections import OrderedDict
from contextlib import contextmanager
from functools import lru_cache
import os
from pathlib import Path
from threading import Lock
from time import time_ns

from ..system.preparation_cache import change_time

_CACHE = OrderedDict()
_LOCK = Lock()
_LIMIT = 4096
_FILETIME_EPOCH = 116444736000000000  # 100 ns ticks between 1601 and 1970
_CLOCK_MARGIN_NS = 100_000_000  # allow several coarse Windows clock ticks


@lru_cache(maxsize=1)
def _kernel():
    import ctypes as c
    from ctypes import wintypes as w
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetDriveTypeW.argtypes = [w.LPCWSTR]
    kernel.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
    kernel.GetVolumeInformationByHandleW.argtypes = [
        w.HANDLE, w.LPWSTR, w.DWORD, w.LPDWORD, w.LPDWORD, w.LPDWORD, w.LPWSTR, w.DWORD]
    return kernel


@contextmanager
def _reader(path):
    """A writer can keep the Windows change clock stale until its last handle closes."""
    if os.name != 'nt':
        with path.open('rb') as stream:
            yield stream, False
        return
    import ctypes as c
    import msvcrt
    kernel = _kernel()
    # Read sharing only, during the check. No lock spans the encode or a cache lookup on disk.
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == c.c_void_p(-1).value:
        err = c.get_last_error()
        if err in (32, 33):
            from .parallel_video_export import SourceChanged
            raise SourceChanged('导出所用文件正在写入，请等待保存完成后重试')
        raise c.WinError(err)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, 'rb') as stream:
        name = c.create_unicode_buffer(32)
        # A local junction can lead to a network file whose server says NTFS.
        # Trust only a fixed volume identified from the open handle itself.
        resolved = c.create_unicode_buffer(1024)
        size = kernel.GetFinalPathNameByHandleW(handle, resolved, len(resolved), 0)
        trusted = (0 < size < len(resolved) and kernel.GetDriveTypeW(Path(resolved.value).anchor) == 3
                   and kernel.GetVolumeInformationByHandleW(handle, None, 0, None, None, None, name, len(name))
                   and name.value.upper() in ('NTFS', 'REFS'))
        yield stream, trusted


def _version(stream):
    stat = os.fstat(stream.fileno())
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, change_time(stream)


def _settled(version):
    # Two closed NTFS writes can share modification and change times. Only
    # reuse bytes once the stamp is safely in the past. The read handle
    # excludes new writers until after this check. Never sleep on an export.
    return version[-1] < _FILETIME_EPOCH + (time_ns() - _CLOCK_MARGIN_NS) // 100


def verified_digest(name, cancelled, transfer, counters):
    """Reopen each input for each verification. Never trust a manifest, size or mtime alone."""
    from .parallel_video_export import SourceChanged
    from .export_validation import _check_cancelled
    _check_cancelled(cancelled)
    path = Path(name)
    with _reader(path) as (stream, trusted):
        version = _version(stream)
        cacheable = trusted and all((version[0], version[1], version[-1]))
        key = str(path), version
        value = None
        if cacheable and _settled(version):
            with _LOCK:
                value = _CACHE.get(key)
                if value is not None:
                    _CACHE.move_to_end(key)
        if value is None:
            value = transfer(path, cancelled, source=stream)
            counters['read_bytes'] += version[2]
            counters['scans'] += 1
            if _version(stream) != version:
                raise SourceChanged('计算摘要时导出所用文件已改变')
            # A long scan may itself have carried the input past the clock margin.
            if cacheable and _settled(version):
                with _LOCK:
                    _CACHE[key] = value
                    _CACHE.move_to_end(key)
                    while len(_CACHE) > _LIMIT:
                        _CACHE.popitem(last=False)
        else:
            counters['hits'] += 1
        stat = path.stat()
        if (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns) != version[:4]:
            raise SourceChanged('计算摘要时导出所用文件被替换')
        return value
