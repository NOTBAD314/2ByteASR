"""Lock overrides for the optional components, spelled out so the guards do not depend on what the
shipped ``dependencies.lock.json`` happens to offer (tests/test_puppet_zero_burden.py,
tests/test_optional_components_ui.py).

``NOTHING_OFFERED`` is the state every build ships today: the three components registered, none with
an ``archive``. ``core_offered`` adds a small local archive to the core pack, so its status is
``missing`` (offered, not installed) and installing it needs no network.
"""
from __future__ import annotations

import copy
import hashlib
import json
import zipfile
from pathlib import Path

CORE = 'puppet-core-pack'
NOTHING_OFFERED = {
    CORE: {'title': '木偶动画核心包', 'summary': '给立绘放图钉、让头发和衣摆摆动，以及骨骼与参数变形用的引擎和编辑器',
           'version': '0.1.0', 'license': 'GPL-3.0-only', 'entry': 'engine/index.ts', 'entry_sha256': ''},
    'puppet-ai-decompose': {'title': '木偶 AI 拆层', 'summary': '把单张立绘拆成分层并补全被遮住的部分',
                            'version': '0.0.0', 'license': '见组件说明', 'entry': '', 'entry_sha256': ''},
    'puppet-ai-autorig': {'title': '木偶 AI 绑骨', 'summary': '从单张图找出关节并生成骨架',
                          'version': '0.0.0', 'license': '见组件说明', 'entry': '', 'entry_sha256': ''},
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def core_offered(folder: Path) -> dict:
    """``NOTHING_OFFERED`` with a downloadable core pack: a zip written into ``folder``."""
    files = {'engine/index.ts': b'export const protocol = 1;\n', 'LICENSES/GPL-3.0.txt': b'GNU GPL\n'}
    rows = [{'path': name, 'size': len(data), 'sha256': _sha(data)} for name, data in files.items()]
    folder.mkdir(parents=True, exist_ok=True)
    archive = folder / f'{CORE}-0.1.0.zip'
    with zipfile.ZipFile(archive, 'w') as bundle:
        bundle.writestr('manifest.json', json.dumps({'id': CORE, 'version': '0.1.0', 'files': rows}))
        for name, data in files.items():
            bundle.writestr(name, data)
    data = archive.read_bytes()
    entries = copy.deepcopy(NOTHING_OFFERED)
    entries[CORE].update(entry_sha256=_sha(files['engine/index.ts']),
                         archive={'file': archive.name, 'sha256': _sha(data), 'size': len(data),
                                  'sources': [str(archive)]})
    return entries


def write_lock(path: Path, entries: dict) -> Path:
    path.write_text(json.dumps(entries, ensure_ascii=False), encoding='utf-8', newline='\n')
    return path


def count_processes_and_connections(monkeypatch) -> tuple[list, list]:
    """Record every process start (any ``subprocess.Popen``, however it was imported) and every
    socket connection attempt from now on; returns the two lists, which the caller may clear."""
    import socket
    import subprocess
    started, connected = [], []
    execute = subprocess.Popen._execute_child

    def counting_execute(self, args, *rest, **options):
        started.append(args)
        return execute(self, args, *rest, **options)
    monkeypatch.setattr(subprocess.Popen, '_execute_child', counting_execute)
    for name in ('connect', 'connect_ex'):
        original = getattr(socket.socket, name)

        def counting_connect(self, address, _original=original):
            connected.append(address)
            return _original(self, address)
        monkeypatch.setattr(socket.socket, name, counting_connect)
    return started, connected
