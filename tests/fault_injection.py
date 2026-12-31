"""Fault injection for one Python process: stop at the N-th file operation, lose what was never flushed, fill the disk.

    from tests.fault_injection import Faults
    f = Faults(root)                    # only files under ``root`` are watched
    with f: save()                      # f.log = every operation, in order
    with Faults(root, stop_at=3):       # the process ends just before operation 3 (exit code 77)
    with Faults(root, stop_at=3, power=True):   # and everything never fsynced turns to zeros, as NTFS leaves it
    with Faults(root, full_after=1000): # after 1000 written bytes every write raises OSError(ENOSPC)
    with Faults(root, deny=lambda op, path: op == 'replace'):   # PermissionError (WinError 5)

``each_stop(make, act, look)`` runs ``act`` in a child process once per operation, stopping there, and reports what
``look`` sees afterwards. ``make``/``act``/``look`` are names of functions in the calling script (no closures).

A process that is killed keeps what it wrote (the system's cache survives); only ``power=True`` models a power failure.
SQLite does its own writing in C: this file does not see it. For a database kill the process instead.
"""
from __future__ import annotations

import builtins
import errno
import io
import json
import os
from pathlib import Path
import subprocess
import sys

STOPPED = 77


class _File:
    """A file opened for writing: counts bytes, reports every write, remembers what was flushed to the disk."""
    def __init__(self, faults, path, real):
        self.__dict__.update(_f=faults, _p=path, _r=real)

    def write(self, data):
        size = len(data.encode('utf-8', 'surrogatepass')) if isinstance(data, str) else len(data)
        self._f._op('write', self._p, size)
        if self._f.full_after is not None and self._f.written + size > self._f.full_after:
            room = max(0, self._f.full_after - self._f.written)
            if room and not isinstance(data, str):
                self._r.write(bytes(data)[:room])
            self._f.written = self._f.full_after
            raise OSError(errno.ENOSPC, 'No space left on device', str(self._p))
        self._f.written += size
        self._f.unsynced[self._p] = True
        return self._r.write(data)

    def writelines(self, rows):
        for row in rows:
            self.write(row)

    def __enter__(self):
        self._r.__enter__()
        return self

    def __exit__(self, *a):
        return self._r.__exit__(*a)

    def __iter__(self):
        return iter(self._r)

    def __getattr__(self, name):
        return getattr(self._r, name)

    def __setattr__(self, name, value):
        setattr(self._r, name, value)


class Faults:
    def __init__(self, root, *, stop_at=None, power=False, full_after=None, deny=None, only=None):
        self.root = os.path.normcase(os.path.abspath(root))
        self.stop_at, self.power, self.full_after, self.deny, self.only = stop_at, power, full_after, deny, only
        self.log, self.written, self.unsynced, self.fds = [], 0, {}, {}

    def _mine(self, path):
        try:
            text = os.path.normcase(os.path.abspath(os.fspath(path)))
        except TypeError:
            return False
        return text.startswith(self.root + os.sep) and (self.only is None or self.only(text))

    def _op(self, name, path, size=None):
        path = os.path.abspath(os.fspath(path))
        if self.stop_at is not None and len(self.log) == self.stop_at:
            self.stop()
        self.log.append((name, os.path.relpath(path, self.root), size))
        if self.deny and self.deny(name, path):
            error = PermissionError(errno.EACCES, 'Access is denied', path)
            error.winerror = 5
            raise error

    def stop(self):
        if self.power:
            for path in list(self.unsynced):
                try:
                    size = os.path.getsize(path)
                    with self._open(path, 'r+b') as f:
                        f.write(b'\0' * size)
                except OSError:
                    pass
        os._exit(STOPPED)

    def __enter__(self):
        self._saved = dict(open=builtins.open, io=io.open, replace=os.replace, rename=os.rename, unlink=os.unlink,
                           remove=os.remove, link=os.link, fsync=os.fsync, osopen=os.open, fdopen=os.fdopen, close=os.close)
        self._open = builtins.open
        me = self

        def opened(file, mode='r', *a, **k):
            if isinstance(file, int):
                path = me.fds.get(file)
                real = me._saved['io'](file, mode, *a, **k)
                return _File(me, path, real) if path and set(mode) & set('wax+') else real
            if set(mode) & set('wax+') and me._mine(file):
                me._op('open:' + mode, file)
                real = me._saved['io'](file, mode, *a, **k)
                path = os.path.abspath(os.fspath(file))
                try:
                    me.fds[real.fileno()] = path
                except (OSError, ValueError):
                    pass
                if set(mode) & set('wx'):
                    me.unsynced[path] = True
                return _File(me, path, real)
            real = me._saved['io'](file, mode, *a, **k)
            try:
                me.fds.pop(real.fileno(), None)
            except (OSError, ValueError):
                pass
            return real

        def os_open(path, flags, *a, **k):
            fd = me._saved['osopen'](path, flags, *a, **k)
            if me._mine(path) and flags & (os.O_WRONLY | os.O_RDWR):
                me.fds[fd] = os.path.abspath(os.fspath(path))
            else:
                me.fds.pop(fd, None)            # the number of a file closed before
            return fd

        def moved(name):
            def run(src, dst, *a, **k):
                if me._mine(src) or me._mine(dst):
                    me._op(name, dst)
                    result = me._saved[name](src, dst, *a, **k)
                    src, dst = os.path.abspath(os.fspath(src)), os.path.abspath(os.fspath(dst))
                    if src in me.unsynced:
                        me.unsynced[dst] = me.unsynced.pop(src) if name != 'link' else True
                    else:
                        me.unsynced.pop(dst, None)
                    return result
                return me._saved[name](src, dst, *a, **k)
            return run

        def gone(name):
            def run(path, *a, **k):
                if me._mine(path):
                    me._op('unlink', path)
                    me.unsynced.pop(os.path.abspath(os.fspath(path)), None)
                return me._saved[name](path, *a, **k)
            return run

        def fsync(fd):
            number = fd if isinstance(fd, int) else fd.fileno()
            path = me.fds.get(number)
            if path:
                me._op('fsync', path)
            result = me._saved['fsync'](number)
            if path:
                me.unsynced.pop(path, None)
            return result
        builtins.open = io.open = opened
        os.replace, os.rename, os.link = moved('replace'), moved('rename'), moved('link')
        os.unlink, os.remove, os.fsync, os.open = gone('unlink'), gone('remove'), fsync, os_open
        os.fdopen = opened
        # pathlib of Python 3.10 keeps its own references
        import pathlib
        accessor = getattr(pathlib, '_NormalAccessor', None)
        self._accessor = {}
        if accessor is not None:
            for name, function in dict(open=opened, replace=os.replace, rename=os.rename, unlink=os.unlink, link=os.link).items():
                if hasattr(accessor, name):
                    self._accessor[name] = accessor.__dict__[name]
                    setattr(accessor, name, staticmethod(function))
        return self

    def __exit__(self, *exc):
        s = self._saved
        builtins.open, io.open = s['open'], s['io']
        os.replace, os.rename, os.link, os.unlink, os.remove = s['replace'], s['rename'], s['link'], s['unlink'], s['remove']
        os.fsync, os.open, os.fdopen = s['fsync'], s['osopen'], s['fdopen']
        import pathlib
        for name, function in self._accessor.items():
            setattr(pathlib._NormalAccessor, name, function)
        return False


def _child(script, folder, act, stop_at, power):
    code = ('import runpy,sys,os; sys.path.insert(0, os.getcwd()); sys.path.insert(0, %r)\n'
            'g = runpy.run_path(%r, run_name="child")\n'
            'from tests.fault_injection import Faults\nfrom pathlib import Path\nimport json\n'
            'f = Faults(%r, stop_at=%r, power=%r)\n'
            'with f:\n    g[%r](Path(%r))\n'
            '    if f.stop_at is not None and len(f.log) <= f.stop_at: f.stop()\n'
            'print("OPS " + json.dumps(f.log))') % (str(Path(__file__).parent), str(script), str(folder), stop_at, power, act, str(folder))
    return subprocess.run([sys.executable, '-X', 'utf8', '-c', code], capture_output=True, text=True, encoding='utf-8', errors='replace')


def each_stop(make, act, look, *, base, power=False, script=None, limit=80):
    """[(operation number, operation, look's answer)] for a stop before each file operation of ``act``."""
    script = script or sys.argv[0]
    here = runpy_globals(script)
    base = Path(base)
    folder = base / 'whole'
    folder.mkdir(parents=True)
    here[make](folder)
    done = _child(script, folder, act, None, False)
    if 'OPS ' not in done.stdout:
        raise RuntimeError(done.stdout[-1500:] + done.stderr[-3000:])
    ops = json.loads(done.stdout.rsplit('OPS ', 1)[1])
    rows = [('end', 'finished', here[look](folder))]
    for number in range(min(len(ops), limit) + (1 if power else 0)):     # power: also right after the last operation
        folder = base / f'stop{number}{"p" if power else ""}'
        folder.mkdir(parents=True)
        here[make](folder)
        ran = _child(script, folder, act, number, power)
        op = ops[number] if number < len(ops) else 'right after the last operation'
        if ran.returncode != STOPPED:
            rows.append((number, op, f'NOT STOPPED exit {ran.returncode} {ran.stderr[-300:]}'))
            continue
        try:
            seen = here[look](folder)
        except Exception as error:
            seen = f'RAISES {type(error).__name__}: {str(error)[:160]}'
        rows.append((number, op, seen))
    return rows


def runpy_globals(script):
    import runpy
    return runpy.run_path(str(script), run_name='child')
