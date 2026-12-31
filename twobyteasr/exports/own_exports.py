"""Which subtitle files in the user's folders are our own unchanged exports.

2026-12-25: 「导出字幕」 on the finished page put its film.srt and film.ass over files of that name without a word.
The name is the film's, so what lay there was often the version the user had worked on for hours in another
program. A file is replaced only when it still is what we wrote; anything else is renamed first and stays beside it.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import os
from pathlib import Path

from ..storage.atomic_files import replace_atomic

REMEMBERED = 2000


def _register() -> Path:
    from ..runtime_paths import user_data_root
    return user_data_root() / 'SubtitleStudio' / 'exported-files.json'


def _known() -> dict:
    from ..storage import kept_copy
    try:
        return (kept_copy.load(_register()) or {}).get('files') or {}
    except (OSError, ValueError, AttributeError):
        return {}


def _digest(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _key(path) -> str:
    return os.path.normcase(os.path.abspath(path))


def keep_the_users(target, incoming) -> Path | None:
    """Rename ``target`` when somebody else wrote or changed it; its new name, None when there was nothing to keep."""
    target = Path(target)
    if not target.is_file():
        return None
    there = _digest(target)
    if there in (_digest(incoming), _known().get(_key(target))):
        return None
    stamp = datetime.now().strftime('%m-%d %H%M%S')
    for number in range(1, 100):
        ending = f" (原来的 {stamp}{f' {number}' if number > 1 else ''}){target.suffix}"
        room = min(255, max(60, 259 - len(str(target.parent)) - 1)) - len(ending)
        kept = target.with_name(target.stem[:room] + ending)
        if not kept.exists():           # two long names may be the same once they are cut
            break
    os.rename(target, kept)             # fails when it exists; then nothing is replaced either
    return kept


def publish(candidate, target) -> Path | None:
    """``candidate`` becomes ``target``. The name an earlier file of the user went to, or None."""
    kept = keep_the_users(target, candidate)
    try:
        replace_atomic(candidate, target)
    except OSError:
        if kept is not None:
            try:
                os.rename(kept, target)         # nothing was published: theirs has its own name again
            except OSError as error:
                raise OSError(f'你原来的 {Path(target).name} 现在叫 {kept.name}，还在同一个文件夹') from error
        raise
    remember(target)
    return kept


def remember(path) -> None:
    import tempfile
    from ..storage import kept_copy
    if Path(path).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return                          # a preview
    files = _known()
    files.pop(_key(path), None)
    files[_key(path)] = _digest(path)
    try:
        kept_copy.write_json(_register(), dict(version=1, files=dict(list(files.items())[-REMEMBERED:])), indent=None)
    except OSError:
        pass                            # not remembered: the next export keeps this one beside it
