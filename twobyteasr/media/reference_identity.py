"""Opt-in provenance for explicitly referenced media, in existing asset metadata."""
from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from .shot_cache import source_stamp

KEY = 'projectReference'
REVIEW = '跨工程引用已变化或失联，请在媒体池右键「预览引用更新…」确认，未替换'


def local_path(path, *, new=False):
    """No URL, network mount, device path, reparse ancestor or implicit current directory."""
    from ..storage.storage_service import safe_path
    value = str(path or '')
    target = Path(value)
    if (not target.is_absolute() or '..' in target.parts or value.replace('\\', '/').startswith('//')
            or '://' in value or ':' in value[len(target.drive):] or target == target.parent):
        raise ValueError('请选择本机文件，不能使用网络位置或相对路径')
    if os.name == 'nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(target.anchor) not in (2, 3, 6):
            raise ValueError('仅支持已挂载的本机磁盘')
    if not safe_path(target, (target.parent,)):
        raise ValueError('不接受链接或重定向的文件夹')
    if not new and not target.is_file():
        raise ValueError('文件已移动或失联，请选择新位置并预览')
    return target


def stamp(path, cancel=None):
    # Match the recording search's identity, including the file change clock
    # (also catches same-length replacement with a copied modification time).
    return list(source_stamp(local_path(path), cancelled=cancel))


def origin(asset):
    meta = asset.get('video_metadata') if isinstance(asset, Mapping) else getattr(asset, 'video_metadata', None)
    row = (meta or {}).get(KEY)
    return row if isinstance(row, Mapping) else {}


def require_current(asset):
    ref = origin(asset)
    if not ref or ref.get('kind') == 'sequence':
        return
    path = asset['canonical_source'] if isinstance(asset, Mapping) else asset.canonical_source
    try:
        if stamp(path) == ref.get('stamp'):
            return
    except (OSError, ValueError, RuntimeError):
        pass
    raise ValueError(REVIEW)


def pins(project):
    """Capture only the linked paths. Background probes never read the live project."""
    return {a.canonical_source: origin(a).get('stamp') for a in project.media_pool
            if origin(a).get('kind') == 'asset'}


def checked_results(selected, results):
    """Narrow the regular availability verdict before handing it to the GUI."""
    if not selected:
        return results
    results = dict(results)
    for path, expected in selected.items():
        row = results.get(path)
        if not row or not (row.get('status') == 'available' or row.get('verified_available')):
            continue
        try:
            if expected and stamp(path) == expected:
                continue
        except (OSError, ValueError, RuntimeError):
            pass
        results[path] = dict(row, status='reference_changed', reason=REVIEW, verified_available=False)
    return results
