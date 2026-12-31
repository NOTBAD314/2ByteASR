"""The local daily and the released program use ordinary data roots. The old trial remains fenced."""
from __future__ import annotations

import os
from pathlib import Path

_daily = False
_released = False
_imported: dict[Path, tuple[int, int, int, int]] = {}


def daily() -> bool:
    return _daily


def released() -> bool:
    """The public program. It works like the daily, wherever it is installed, and takes updates."""
    return _released


def title_mark() -> str:
    """What the window title adds to the product name. A released program adds nothing."""
    if _daily:
        return '' if _released else '【2.0.0-dev】'
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
        return '【Rust Studio · 隔离副本】'
    if os.environ.get('TWOBYTEASR_PORTABLE_RC1') == '1':
        return '【RC1 · 内部试用 · 隔离测试】'
    return '【隔离测试】' if os.environ.get('TWOBYTEASR_TEST_ROOT') else ''


def isolated() -> bool:
    return not _daily and os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1"


def writer_home() -> Path | None:
    if _daily:
        from ..runtime_paths import user_data_root
        return user_data_root() / "StudioWriter"
    path = os.environ.get("TWOBYTE_UNIFIED_HOME")
    return Path(path) if path else None


def _identity(path: Path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def remember_import(path: Path):
    _imported[path.resolve(strict=True)] = _identity(path)


def _native(path: Path) -> bool:
    with path.open('rb') as stream:
        return stream.read(8) == b'2BYTES01'


def _own_files() -> Path:
    """The JSON projects this Studio wrote itself, one line for each save."""
    return writer_home() / 'own-projects.txt'


def _mark(path: Path) -> str:
    """Size and time: a renamed file keeps them, one that anything else wrote to does not."""
    stat = path.stat()
    return f'{stat.st_size:x}-{stat.st_mtime_ns:x}'


def remember_written(path: Path) -> None:
    """A project file this Studio is about to publish. Another process, or the next start, knows it again.

    2026-12-31: a recognition runs in its own process and writes JSON. The next reader took that new file for
    one of an older version, refused it, and every recognition ended as failed with its captions on the disk."""
    if not _daily or _native(path):
        return
    own = _own_files()
    own.parent.mkdir(parents=True, exist_ok=True)
    with own.open('a', encoding='ascii', newline='\n') as stream:
        stream.write(_mark(path) + '\n')


def editable(path: Path) -> bool:
    """Only native projects and JSON this Studio wrote itself may be replaced."""
    if not path.is_file():
        return False
    if _native(path) or _imported.get(path.resolve()) == _identity(path):
        return True
    try:
        return _mark(path) in _own_files().read_text('ascii', 'replace').split()
    except OSError:
        return False


def activate_daily(app: Path) -> None:
    """Only the daily build hook calls this. Never switch mode by an inherited flag."""
    global _daily
    if os.environ.get('TWOBYTE_UNIFIED_HOME'):
        raise RuntimeError("不能从试用会话打开日常工作目录")
    _use_core(app, redirected=False)
    os.environ['TWOBYTEASR_DISABLE_UPDATE_CHECK'] = '1'
    _daily = True


def activate_release(app: Path) -> None:
    """Only the release build hook calls this.

    People install anywhere: under any folder name, on a mapped or substituted drive, behind a directory link
    after moving AppData to another disk. So the place is not checked, only that every part is there."""
    global _daily, _released
    os.environ.pop('TWOBYTE_UNIFIED_HOME', None)
    _use_core(app, redirected=True)
    _daily = _released = True


def _use_core(app: Path, *, redirected: bool) -> None:
    native = app / 'native'
    paths = dict(TWOBYTE_DOCUMENT_EXE=native/'twobyte-document.exe',
                 TWOBYTE_RENDER_WORKER=native/'twobyte-render-worker.exe',
                 TWOBYTEASR_GPU_ENGINE=native/'twobyte_gpu.cp310-win_amd64.pyd',
                 TWOBYTEASR_MPV=app/'tools/mpv/mpv.exe')
    for path in (*paths.values(), app/'twobyteasr/projects/project_fields.json', app/'rust-render/snapshot.py'):
        if not path.is_file() or (not redirected and path.resolve() != path):
            raise FileNotFoundError(path)
    os.environ.update({key: str(path) for key, path in paths.items()})
    os.environ.update(TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native')
