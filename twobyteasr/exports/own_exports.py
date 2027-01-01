"""Which subtitle files in the user's folders are our own unchanged exports.

2026-12-25: 「导出字幕」 on the finished page put its film.srt and film.ass over files of that name without a word.
The name is the film's, so what lay there was often the version the user had worked on for hours in another
program. A file is replaced only when it still is what we wrote; anything else is copied first and stays beside it.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import os
from pathlib import Path

from ..storage.atomic_files import replace_atomic
from ..storage import guarded_publish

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


def _keep_original(target, expected):
    """Leave the original in place until the guarded exchange has verified the displaced bytes."""
    original = target.read_bytes()
    if hashlib.sha256(original).digest() != expected:
        raise OSError(f'{target.name} 已在别处修改，请先检查原文件')
    stamp = datetime.now().strftime('%m-%d %H%M%S')
    for number in range(1, 100):
        ending = f" (原来的 {stamp}{f' {number}' if number > 1 else ''}){target.suffix}"
        room = min(255, max(60, 259 - len(str(target.parent)) - 1)) - len(ending)
        kept = target.with_name(target.stem[:room] + ending)
        try:
            with kept.open('xb') as file:
                file.write(original)
                file.flush()
                os.fsync(file.fileno())
        except FileExistsError:
            continue
        return kept
    raise FileExistsError(f'找不到可用的备份名称：{target.name}')


def publish(candidate, target) -> Path | None:
    """Publish only against the version used for the keep decision."""
    target = Path(target)
    if target.is_symlink():
        raise OSError(f'不能覆盖符号链接：{target.name}')
    incoming = _digest(candidate)
    kept = None
    with guarded_publish.protect(target) as state:
        expected = state[1]
        if expected is not None and expected.hex() not in (incoming, _known().get(_key(target))):
            kept = _keep_original(target, expected)
        try:
            replace_atomic(candidate, target)
        except (OSError, ValueError) as exc:
            if kept is not None:
                try:
                    if guarded_publish.digest(target) == expected == guarded_publish.digest(kept):
                        kept.unlink()
                except OSError:
                    pass  # A locked or modified copy remains beside the target.
            if isinstance(exc, ValueError):
                raise OSError(f'{target.name} 已在别处修改，请先检查原文件') from exc
            raise
    remember(target, incoming)
    return kept


def remember(path, incoming: str) -> None:
    import tempfile
    from ..storage import kept_copy
    if Path(path).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
        return                          # a preview
    files = _known()
    files.pop(_key(path), None)
    files[_key(path)] = incoming
    try:
        kept_copy.write_json(_register(), dict(version=1, files=dict(list(files.items())[-REMEMBERED:])), indent=None)
    except OSError:
        pass                            # not remembered: the next export keeps this one beside it
