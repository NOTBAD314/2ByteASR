"""Where the picture-text scan's RapidOCR runtime lives, and downloading it on first use.

User (2026-12-08): 「這 OCR 還是單獨首次下載吧，大部分人都不會用到」. RapidOCR, ONNX Runtime
and the PP-OCRv6 models are not in the installer or its updates. The first scan that wants
them asks, then ``install()`` runs ``setup_managed_backend.ps1 -Component ocr``: that makes
sure the app's private uv and Python 3.10 exist (reusing them when a recognition runtime was
prepared before) and starts ``scripts/install_ocr_runtime.py``. The scan then talks to
``scripts/visual_ocr_worker.py`` under that runtime, never importing RapidOCR itself.

Only the standard library is imported here: the installer loads this module under the bare
private Python.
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

FOLDER = 'ocr'
MARKER = 'ocr-runtime.json'
LOCK = 'scripts/ocr_runtime_packages.json'
_PHASES = {
    'tools_preparing': '正在准备下载工具',
    'interpreter_preparing': '正在准备 Python（只在第一次需要）',
    'ocr_downloading': '正在下载 RapidOCR 识别组件',
    'ocr_installing': '下载完成，正在安装 RapidOCR',
    'ocr_checking': '正在检查 RapidOCR 能否识字',
}
_installing = threading.Lock()


class InstallCancelled(Exception):
    pass


class InstallFailed(RuntimeError):
    pass


def install_root():
    return Path(detect_install_root())


def runtimes_root():
    return Path(managed_runtime_root())


def load_lock(root=None):
    return json.loads((Path(root or install_root()) / LOCK).read_text('utf8'))


def lock_id(root=None):
    return hashlib.sha256((Path(root or install_root()) / LOCK).read_bytes()).hexdigest()[:12]


def release(root=None):
    """The locked RapidOCR version, e.g. '3.10.0'."""
    return str(load_lock(root)['packages']['rapidocr']['version'])


def download_bytes(root=None):
    return sum(int(item['size']) for item in load_lock(root)['packages'].values())


def runtime_folder(root=None):
    return runtimes_root() / FOLDER / f'rapidocr-{release(root)}-{lock_id(root)}'


def python_path(folder):
    return Path(folder) / 'Scripts' / 'python.exe'


def ready(folder):
    return python_path(folder).is_file() and (Path(folder) / MARKER).is_file()


def worker_script(root=None):
    return Path(root or install_root()) / 'scripts' / 'visual_ocr_worker.py'


def status():
    """'ready', 'missing' (can be downloaded) or 'unsupported' (this build or system cannot)."""
    root = install_root()
    try:
        if os.name != 'nt' or not all((root / name).is_file() for name in (
                LOCK, 'scripts/visual_ocr_worker.py', 'scripts/install_ocr_runtime.py', 'scripts/setup_managed_backend.ps1')):
            return 'unsupported'
        return 'ready' if ready(runtime_folder(root)) else 'missing'
    except (OSError, ValueError, KeyError, TypeError):
        return 'unsupported'


def runtime_python():
    """The runtime's interpreter, or '' while it has not been downloaded."""
    return str(python_path(runtime_folder())) if status() == 'ready' else ''


def size_text(value):
    return f'{value / 2**20:.0f} MB'


def _progress_text(payload):
    done, total, speed = (float(payload.get(key) or 0) for key in ('downloaded', 'total', 'speed'))
    text = f'正在下载 RapidOCR 识别组件 {size_text(done)} / {size_text(total)}'
    return text + (f' · {speed / 2**20:.1f} MB/s' if speed else ''), (done / total if total else None)


def install(progress=None, cancel=None, *, preference='auto', timeout=3600):
    """Download and install the runtime; returns when it is ready.

    ``progress(text, fraction_or_None)`` and ``cancel() -> bool`` are called on this thread.
    Raises InstallCancelled, or InstallFailed with a sentence for the user. A cancelled or
    failed download keeps its verified and partial files and goes on from them next time.
    """
    from ..system.deployment import managed_environment
    from ..system.processes import hidden_subprocess_kwargs, stop_process_tree

    progress = progress or (lambda text, fraction: None)
    cancel = cancel or (lambda: False)
    if status() == 'ready':
        return
    if status() == 'unsupported':
        raise InstallFailed('这份程序或这个系统不能下载 RapidOCR 识别组件；可以改用 Windows OCR。')
    if not _installing.acquire(blocking=False):
        raise InstallFailed('RapidOCR 识别组件正在下载，请等它完成。')
    process = None
    try:
        root, managed = install_root(), runtimes_root()
        managed.mkdir(parents=True, exist_ok=True)
        powershell = Path(os.environ.get('SystemRoot') or r'C:\Windows') / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        env = managed_environment(runtime=managed)
        env[RUNTIME_ROOT_ENV] = str(managed)
        env['2BYTEASR_RUNTIME_SOURCE'] = preference if preference in ('mirror', 'official') else 'auto'
        process = subprocess.Popen(
            [str(powershell), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
             str(root / 'scripts/setup_managed_backend.ps1'), '-Component', 'ocr'],
            cwd=str(managed), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            **hidden_subprocess_kwargs())
        lines = queue.Queue()

        def relay(stream=process.stdout):
            try:
                for raw in stream:
                    lines.put(raw)
            finally:
                lines.put(None)

        threading.Thread(target=relay, daemon=True, name='ocr-runtime-install').start()
        progress('正在准备下载 RapidOCR 识别组件', None)
        tail, failure, deadline = collections.deque(maxlen=12), '', time.monotonic() + timeout
        while True:
            if cancel():
                raise InstallCancelled()
            if time.monotonic() > deadline:
                raise InstallFailed('RapidOCR 识别组件下载超时；已下载的部分会保留，可以稍后再试，或改用 Windows OCR。')
            try:
                raw = lines.get(timeout=.2)
            except queue.Empty:
                continue
            if raw is None:
                break
            line = raw.decode('utf-8', 'replace').strip()
            if not line:
                continue
            marker, _, rest = line.partition(' ')
            try:
                if marker == '[2BYTEASR_RUNTIME_DOWNLOAD]':
                    payload = json.loads(rest)
                    if payload.get('package') == 'RapidOCR' and payload.get('phase') == 'download':
                        progress(*_progress_text(payload))
                    continue
                if marker == '[2BYTEASR_PHASE]':
                    text = _PHASES.get(json.loads(rest).get('phase'))
                    if text:
                        progress(text, None)
                    continue
                if marker == '[2BYTEASR_INSTALL_ERROR]':
                    failure = failure or str(json.loads(rest).get('message') or '')
                    continue
            except (ValueError, AttributeError):
                pass
            if marker == '[错误]':
                failure = rest
            elif not marker.startswith('[2BYTEASR_'):
                tail.append(line)
        code = process.wait()
        if code or status() != 'ready':
            reason = failure or '；'.join(list(tail)[-3:]) or f'退出码 {code}'
            raise InstallFailed(f'RapidOCR 识别组件没有准备好：{reason[:400]}。已下载的部分会保留；可以再试一次，或改用 Windows OCR。')
    finally:
        if process is not None and process.poll() is None:
            stop_process_tree(process)
        _installing.release()
