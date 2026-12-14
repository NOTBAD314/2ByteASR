"""See-through's own Python runtime: where it lives, and fetching it when the user asks (2026-12-14).

User (2026-12-14): 「授權登記」. The runtime See-through runs in (Python 3.12, CUDA 12.8 torch, diffusers) is registered in
``dependencies.lock.json`` (``environments.see_through``) and every file of it, with its size and SHA-256, is in
``scripts/see_through_runtime_packages.json``. It is not in the installer or its updates. When the user clicks the
download in the AI split window, ``install()`` runs ``setup_managed_backend.ps1 -Component see-through``: that makes sure
the app's private uv and Python 3.12.13 exist and starts ``scripts/install_see_through_runtime.py``, which fetches the
files with the app's downloader (sources measured, resumed, switched when slow, each file checked against its SHA-256;
torch from the PyTorch index or its mainland mirrors into the cache the recognition runtimes share, so a torch already
there is not fetched again), installs them offline and checks that torch sees the graphics card.

Like the picture-text scan's RapidOCR runtime it is a folder of its own, ``<runtime root>\\see_through\\see-through-<lock
id>``, not a recognition runtime role: the recognition runtimes, their hash table and their repair know nothing of it.

Only the standard library is imported here: the installer loads this module under the bare private Python.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from ..runtime_paths import RUNTIME_ROOT_ENV, detect_install_root, managed_runtime_root

FOLDER = 'see_through'
MARKER = 'see-through-runtime.json'
LOCK = 'scripts/see_through_runtime_packages.json'
INSTALLER = 'scripts/install_see_through_runtime.py'
PYTHON = '3.12.13'
# Shared with scripts/install_managed_backend.py: torch fetched for a recognition runtime is used here and the other way.
WHEELHOUSE = Path('download-cache/2byteasr-pytorch-wheels')
HOUSE = Path('download-cache/2byteasr-pypi-files')
# install_see_through_runtime.py's steps, as install() tells them: 'prepare', 'download', 'install', 'check'.
_STEPS = {'tools_preparing': 'prepare', 'interpreter_preparing': 'prepare', 'see_through_downloading': 'download',
          'see_through_installing': 'install', 'see_through_checking': 'check'}


class InstallFailed(RuntimeError):
    """The runtime was not installed; the text is the installer's own reason (Chinese, from its log)."""


def install_root() -> Path:
    return Path(detect_install_root())


def runtimes_root() -> Path:
    return Path(managed_runtime_root())


def load_lock(root=None) -> dict:
    return json.loads((Path(root or install_root())/LOCK).read_text('utf8'))


def lock_id(root=None) -> str:
    return hashlib.sha256((Path(root or install_root())/LOCK).read_bytes()).hexdigest()[:12]


def runtime_folder(root=None) -> Path:
    return runtimes_root()/FOLDER/f'see-through-{lock_id(root)}'


def python_path(folder) -> Path:
    return Path(folder)/'Scripts'/'python.exe'


def ready(folder) -> bool:
    return python_path(folder).is_file() and (Path(folder)/MARKER).is_file()


def available(root=None) -> bool:
    """This program on this system can install the runtime (Windows, and a build that has the installer)."""
    root = Path(root or install_root())
    return os.name == 'nt' and all((root/name).is_file() for name in (LOCK, INSTALLER, 'scripts/setup_managed_backend.ps1'))


def runtime_python() -> str:
    """The installed runtime's interpreter, '' when it is not there."""
    try:
        folder = runtime_folder()
        return str(python_path(folder)) if ready(folder) else ''
    except (OSError, ValueError):
        return ''


def cache_path(item, managed=None) -> Path:
    """Where the installer keeps one locked file while it installs."""
    return Path(managed or runtimes_root())/(WHEELHOUSE if item['source'] == 'pytorch' else HOUSE)/item['file']


def download_bytes(root=None) -> int:
    """What ``install`` still has to fetch: the files not already in the cache at their size (0 once installed)."""
    if runtime_python():
        return 0
    managed = runtimes_root()
    out = 0
    for item in load_lock(root)['packages'].values():
        try:
            if cache_path(item, managed).stat().st_size == int(item['size']):
                continue
        except OSError:
            pass
        out += int(item['size'])
    return out


def install(told=lambda step, done=0, total=0: None, stopped=lambda: False, *, preference='auto', timeout=7800) -> None:
    """Fetch and install the runtime; returns when it is ready. For a thread.

    ``told(step, done, total)``: step is 'prepare' (uv and the private Python), 'download' (``done`` of ``total`` bytes
    that were not in the cache), 'install' or 'check'. ``InterruptedError`` when ``stopped()``, ``InstallFailed`` when it
    did not work. What was fetched is kept and checked again next time.
    """
    from ..system.deployment import managed_environment
    from ..system.processes import hidden_subprocess_kwargs, stop_process_tree

    if runtime_python():
        return
    root, managed = install_root(), runtimes_root()
    if not available(root):
        raise InstallFailed('这份程序不能安装 See-through 的运行环境')
    lock = load_lock(root)
    need = download_bytes(root)
    # The cached files count as fetched as soon as they are checked; ``done`` is what came over the network.
    cached = sum(int(item['size']) for item in lock['packages'].values()) - need
    managed.mkdir(parents=True, exist_ok=True)
    powershell = Path(os.environ.get('SystemRoot') or r'C:\Windows')/'System32/WindowsPowerShell/v1.0/powershell.exe'
    env = managed_environment(runtime=managed)
    env[RUNTIME_ROOT_ENV] = str(managed)
    env['2BYTEASR_RUNTIME_SOURCE'] = preference if preference in ('mirror', 'official') else 'auto'
    process = subprocess.Popen(
        [str(powershell), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
         str(root/'scripts/setup_managed_backend.ps1'), '-Component', 'see-through'],
        cwd=str(managed), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        **hidden_subprocess_kwargs())
    lines = queue.Queue()

    def relay(stream=process.stdout):
        try:
            for raw in stream:
                lines.put(raw)
        finally:
            lines.put(None)

    try:
        threading.Thread(target=relay, daemon=True, name='see-through-runtime-install').start()
        told('prepare')
        batches, tail, failure = {}, collections.deque(maxlen=12), ''
        deadline = time.monotonic() + timeout
        while True:
            if stopped():
                raise InterruptedError
            if time.monotonic() > deadline:
                raise InstallFailed(f'超过 {timeout // 60} 分钟没有装完')
            try:
                raw = lines.get(timeout=.2)
            except queue.Empty:
                continue
            if raw is None:
                break
            line = raw.decode('utf-8', 'replace').strip()
            marker, _, rest = line.partition(' ')
            try:
                if marker == '[2BYTEASR_RUNTIME_DOWNLOAD]':
                    payload = json.loads(rest)
                    if str(payload.get('package', '')).startswith('See-through'):
                        batches[payload['package']] = int(payload.get('downloaded') or 0)
                        told('download', min(need, max(0, sum(batches.values()) - cached)), need)
                    continue
                if marker == '[2BYTEASR_PHASE]':
                    step = _STEPS.get(json.loads(rest).get('phase'))
                    if step:
                        told(step, 0, need)
                    continue
                if marker == '[2BYTEASR_INSTALL_ERROR]':
                    failure = failure or str(json.loads(rest).get('message') or '')
                    continue
            except (ValueError, AttributeError, TypeError, KeyError):
                pass
            if marker == '[错误]':
                failure = rest
            elif line and not marker.startswith('[2BYTEASR_'):
                tail.append(line)
        code = process.wait()
        if code or not runtime_python():
            raise InstallFailed((failure or '；'.join(list(tail)[-3:]) or f'退出码 {code}')[:400])
    finally:
        if process.poll() is None:
            stop_process_tree(process)
