"""Launch a single Python entry with private Studio data and an SQLite fence."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import uuid

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE.parents[1]
BASE = ROOT / 'tmp/rust7'
TRIAL = ROOT / 'artifacts/rust-studio-2-dev/trials'


def _role_sid():
    """The same TokenUser SID in a role venv without the GUI's pywin32."""
    import ctypes as c
    from ctypes import wintypes as w

    api = c.WinDLL("advapi32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [c.c_void_p]
    kernel.LocalFree.restype = c.c_void_p
    api.GetTokenInformation.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
    api.ConvertSidToStringSidW.argtypes = [c.c_void_p, c.POINTER(w.LPWSTR)]
    current = w.HANDLE(-4)  # GetCurrentProcessToken pseudo-handle, never closed
    size = w.DWORD()
    api.GetTokenInformation(current, 1, None, 0, c.byref(size))
    if not size.value:
        raise c.WinError(c.get_last_error())
    data = c.create_string_buffer(size.value)
    if not api.GetTokenInformation(current, 1, data, size, c.byref(size)):
        raise c.WinError(c.get_last_error())
    sid = w.LPWSTR()
    if not api.ConvertSidToStringSidW(c.c_void_p.from_buffer(data), c.byref(sid)):
        raise c.WinError(c.get_last_error())
    try:
        return sid.value
    finally:
        kernel.LocalFree(sid)


def operator_data(*, isolated_role=False):
    """The signed-in user's own folder, whatever the environment says. Named by the account in ``HKEY_USERS``:
    a program under test may run with a registry of its own in place of ``HKEY_CURRENT_USER``."""
    import winreg
    if isolated_role:
        account = _role_sid()
    else:
        import win32api
        import win32security
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
        account = win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token, win32security.TokenUser)[0])
    with winreg.OpenKey(winreg.HKEY_USERS,
                        account + r'\Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders') as key:
        return (Path(winreg.QueryValueEx(key,'Local AppData')[0])/'2ByteASR').resolve()


def install(folder, *, isolated_role=False):
    folder = Path(folder).resolve()
    if not any(folder.is_relative_to(p) and folder != p for p in (BASE, TRIAL)):
        raise RuntimeError('Isolation directory outside approved trial roots')
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('LOCALAPPDATA','APPDATA','HOME','USERPROFILE','TEMP','XDG_CACHE_HOME',
                 'HF_HOME','TORCH_HOME','2BYTEASR_USER_DATA_ROOT'):
        path = folder / name.lower()
        path.mkdir(exist_ok=True)
        if not path.resolve().is_relative_to(folder):
            raise RuntimeError('redirected output path')
        os.environ[name] = str(path)
    os.environ['TMP'] = os.environ['TEMP']
    tempfile.tempdir = os.environ['TEMP']
    if sys.argv[1:3]==['-m','pytest']:
        os.environ['TWOBYTEASR_TEST_ROOT']=str(folder/'pytest')
    elif not os.environ.get("TWOBYTE_UNIFIED_HOME"):
        os.environ.pop('TWOBYTEASR_TEST_ROOT',None)
    os.environ.update(TWOBYTE_UNIFIED_HOME=str(folder), PYTHONDONTWRITEBYTECODE='1',
                      HF_HUB_OFFLINE='1', PYTHONPATH=os.pathsep.join((str(TREE/'scripts/unified_guard'),str(TREE))))
    sys.dont_write_bytecode=True
    if not isolated_role:
        sys.path.insert(0,str(TREE))
    real = operator_data(isolated_role=True) if isolated_role else operator_data()
    key = os.urandom(16)

    def refuse(event, zone, name, side="target"):
        # Correlate repeated denials within this process without persisting
        # a name, username, URI, host, or a reusable lookup key.
        tag = hashlib.blake2s(str(name).encode("utf8", "surrogatepass"),
                              key=key, digest_size=8).hexdigest()
        record = dict(pid=os.getpid(), time_ns=time.time_ns(), event=event,
                      side=side, path=f"<{zone}>/{tag}")
        log = folder / "denied.log"
        try:
            if log.resolve() == log:
                with log.open("a", encoding="utf8") as f:
                    f.write(json.dumps(record, separators=(",", ":")) + "\n")
        except (OSError, RuntimeError, ValueError):
            pass  # An unavailable log must never change the decision.
        raise PermissionError(f"Blocked {event} {side} {record['path']}") from None

    def audit(event, args):
        if event in ('socket.connect','socket.getaddrinfo','socket.sendto'):
            import ipaddress
            addr = args[0] if event=='socket.getaddrinfo' else args[-1]
            host = addr[0] if isinstance(addr,tuple) else addr
            if host not in ('localhost',None,''):
                try:
                    local = ipaddress.ip_address(host).is_loopback
                except ValueError:
                    local = False
                if not local:
                    refuse(event, "network", host)
            return
        sql = event == 'sqlite3.connect'
        if sql and str(args[0]) == ':memory:':
            return
        if not sql and event not in ('open','os.remove','os.rename','os.mkdir','os.rmdir','os.truncate'):
            return
        if event == 'open' and not args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
            return
        for index, raw in enumerate(args[:2 if event == "os.rename" else 1]):
            if not isinstance(raw, (str, bytes, os.PathLike)):
                continue
            side = "source" if event == "os.rename" and index == 0 else "target"
            name = os.fsdecode(raw)
            if sql and name.startswith("file:"):
                from urllib.parse import unquote, urlsplit
                try:
                    uri = urlsplit(name)
                except ValueError:
                    refuse(event, "unresolved", name, side)
                if uri.netloc and uri.netloc.lower() != "localhost":
                    refuse(event, "network", uri.netloc, side)
                name = unquote(uri.path)
                if os.name == "nt" and name.startswith("/") and name[2:3] == ":":
                    name = name[1:]
            # Do not probe network locations while determining containment.
            if name.replace("\\", "/").startswith("//"):
                refuse(event, "network", name, side)
            try:
                path = Path(name).resolve()
            except (OSError, RuntimeError, ValueError):
                refuse(event, "unresolved", name, side)
            # Check resolved destinations, including relative basenames.
            if path.is_relative_to(real):
                refuse(event, "operator", path, side)
            if path.is_relative_to(ROOT / "2ByteASR Projects"):
                refuse(event, "projects", path, side)
            if path.is_relative_to(ROOT / "reports"):
                refuse(event, "reports", path, side)
            if not path.is_relative_to(folder):
                refuse(event, "external", path, side)
    sys.addaudithook(audit)
    # Popen opens os.devnull with O_RDWR. Keep that write in this profile,
    # including when a Python worker starts with its own audit hook.
    sink = folder / ('null-' + uuid.uuid4().hex)
    with sink.open('xb'):
        pass
    os.devnull = str(sink)
    # QtAwesome otherwise registers temporary profile fonts in the Windows session.
    from twobyteasr import test_isolation
    test_isolation._keep_icon_fonts_in_process()
    from twobyteasr.runtime_paths import build_runtime_paths
    from twobyteasr.glossary.adaptive_memory import path_for_memory
    paths=build_runtime_paths(defer=True)
    targets=[paths.user_data_root,paths.project_root,paths.cache_root,paths.config_root,paths.log_root,
             paths.temp_root,path_for_memory(),path_for_memory().with_name('listen-samples.sqlite3')]
    if not all(p.resolve().is_relative_to(folder) for p in targets):
        raise RuntimeError('Unexpected Studio output path')
    (folder/f'roots-{os.getpid()}.json').write_text(json.dumps(list(map(str,targets)),indent=2),encoding='utf8')
    return folder


def main():
    args=sys.argv[1:]
    runs=BASE/'runs'
    folder=runs/uuid.uuid4().hex
    if '--reopen-run' in args:
        token=args[args.index('--reopen-run')+1]
        if uuid.UUID(token).hex!=token or not (runs/token/'home.jsonl').is_file():
            raise ValueError('Unknown test run')
        folder=runs/token
    folder=install(folder)
    print('isolated',folder,flush=True)
    if args[:1]==['-m']:
        sys.argv=args[1:]
        runpy.run_module(sys.argv[0],run_name='__main__',alter_sys=True)
    else:
        sys.argv=args
        sys.path.insert(0,str(Path(args[0]).resolve().parent))
        runpy.run_path(args[0],run_name='__main__')


if __name__=='__main__':
    main()
