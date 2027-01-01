"""Space accounting for local version catalogs and Studio's disposable work.

File sizes are charged once. Free SQLite pages can be reused but are still on
disk. Only a subsequent measurement can say that bytes were actually released.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import errno
import os
from pathlib import Path
import shutil
import sqlite3
import stat

from .storage_service import FileByteCounter, safe_path

MIB = 1 << 20
RESERVE = 64 * MIB


def require_space(directory, estimate, purpose):
    """Worker only. Check the destination volume, including a margin for SQLite and the OS."""
    parent = Path(directory)
    while not parent.is_dir() and parent.parent != parent:
        parent = parent.parent
    free = shutil.disk_usage(parent).free
    reserve = max(RESERVE, (estimate + 9) // 10)
    if free < estimate + reserve:
        raise OSError(errno.ENOSPC, f"{purpose}空间不足。预计需要 {estimate/MIB:.1f} MiB，"
                      f"还需保留 {reserve/MIB:.1f} MiB，目前可用 {free/MIB:.1f} MiB")
    return free


def live_bytes(db):
    size = db.execute("PRAGMA page_size").fetchone()[0]
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    unused = db.execute("PRAGMA freelist_count").fetchone()[0]
    return (pages - unused) * size


@dataclass(frozen=True)
class CatalogSpace:
    file_bytes: int = 0
    sidecar_bytes: int = 0
    payload_bytes: int = 0
    free_bytes: int = 0
    index_bytes: int | None = None

    @property
    def total_bytes(self):
        return self.file_bytes + self.sidecar_bytes

    @property
    def overhead_bytes(self):
        # Includes indexes, refs, page headers, partly filled pages and metadata.
        return max(0, self.file_bytes - self.payload_bytes - self.free_bytes)


def catalog_space(vault):
    from contextlib import closing
    from .sqlite_paths import read_only_uri

    file = vault.file
    if not file.exists():
        return CatalogSpace()
    if not safe_path(file, (vault.root,)) or file.stat().st_nlink != 1:
        raise ValueError("备份库路径不安全，未统计")
    sidecars = 0
    for suffix in ('-wal', '-shm', '-journal'):
        other = file.with_name(file.name + suffix)
        if other.exists():
            if not safe_path(other, (vault.root,)) or other.stat().st_nlink != 1:
                raise ValueError("备份库辅助文件路径不安全")
            sidecars += other.stat().st_size
    with closing(sqlite3.connect(read_only_uri(file), uri=True, timeout=3)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        if db.execute("PRAGMA application_id").fetchone()[0] != 19262201:
            raise ValueError("无法确认备份库身份")
        free = db.execute("PRAGMA freelist_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
        payload = db.execute("SELECT coalesce(sum(length(data)),0) FROM blocks").fetchone()[0]
        payload += db.execute("SELECT coalesce(sum(length(manifest)),0) FROM versions").fetchone()[0]
        try:
            indexes = db.execute("""SELECT coalesce(sum(pgsize),0) FROM dbstat
                WHERE name IN (SELECT name FROM sqlite_master WHERE type='index')""").fetchone()[0]
        except sqlite3.OperationalError:
            # Some Windows SQLite builds omit dbstat. Overhead still includes every index.
            indexes = None
        return CatalogSpace(file.stat().st_size, sidecars, payload, free, indexes)


@dataclass
class VersionSpace:
    primary: CatalogSpace
    standby: CatalogSpace
    pending: int
    budget_bytes: int
    proxy: int = 0
    render: int = 0
    export: int = 0
    checkpoints: int = 0
    native_proxy: int = 0
    errors: list = field(default_factory=list)
    candidates: list = field(default_factory=list, repr=False)
    scratch: dict = field(default_factory=dict, repr=False)

    @property
    def vault_bytes(self):
        return self.primary.total_bytes + self.standby.total_bytes

    @property
    def total_bytes(self):
        return self.vault_bytes + self.proxy + self.render + self.export


def _files(path, problems):
    """Walk a verified, explicitly owned directory only. Do not follow reparse points."""
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            problems.append(f"已跳过链接 {path.name}")
        elif stat.S_ISREG(info.st_mode):
            yield path, info
        elif stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                yield from _files(child, problems)
    except OSError as error:
        problems.append(str(error))


def inventory(service, vault, *, proxy_base=None, cancel=None):
    from ..exports.export_scratch import reviewed_artifact, tracked_artifacts
    from ..projects.studio_project import STUDIO_DATA_DIRNAME
    from ..projects.version_vault import DEFAULTS

    report = VersionSpace(catalog_space(vault), catalog_space(vault.standby()),
                          len(vault.pending_mirrors()), (vault.options() if vault.file.exists() else DEFAULTS)['mib'] * MIB)
    studio = service.paths.user_data_root / STUDIO_DATA_DIRNAME
    media_proxy = service.paths.cache_root / 'media' / 'proxy'
    render = studio / 'render-cache'
    seek = Path(os.environ.get('TWOBYTEASR_SEEK_CACHE_ROOT') or service.paths.cache_root / 'media' / 'seek')
    checkpoints = studio / 'cache' / 'export-segments-v1'
    completion = studio / 'cache' / 'export-completion'
    notes = studio / 'render-queue-work'
    counter = FileByteCounter()
    scan = service.scan(cancel, include_models=False)
    report.errors.extend(scan.errors)
    if scan.cancelled:
        report.errors.append("清点已取消")
        return report
    for item in scan.items:
        path = Path(item.path)
        if (path.is_relative_to(media_proxy) or path.is_relative_to(seek)
                or item.producer in ('media_proxy', 'indexed_media')):
            report.proxy += counter.charge(item.size, item.identity)
            if item.category == 'media' and item.producer == 'media_proxy' and item.cleanable:
                report.candidates.append(item)
        elif path.is_relative_to(render) or item.producer in ('studio_render_cache', 'studio_render_run'):
            report.render += counter.charge(item.size, item.identity)
            if item.category == 'render' and item.cleanable and path.is_relative_to(render):
                report.candidates.append(item)
        elif any(path.is_relative_to(parent) for parent in (checkpoints, completion, notes)):
            amount = counter.charge(item.size, item.identity)
            report.export += amount
            if path.is_relative_to(checkpoints):
                report.checkpoints += amount
    if seek.is_absolute() and not any(seek.is_relative_to(root) for root in service.roots):
        if seek.exists() and safe_path(seek, (seek.parent,)):
            for _, info in _files(seek, report.errors):
                report.proxy += counter.charge(info.st_size, (info.st_dev, info.st_ino))
    base = proxy_base or os.environ.get('TUBAI_PROXY_CACHE')
    if base:
        folder = Path(base) / '.tubai-video-proxy-v1'
        if folder.is_absolute() and folder.exists() and safe_path(folder, (folder.parent,)):
            for _, info in _files(folder, report.errors):
                report.native_proxy += counter.charge(info.st_size, (info.st_dev, info.st_ino))
        report.proxy += report.native_proxy
    if notes.is_dir() and safe_path(notes, (studio,)):
        for record, path, data, idle in tracked_artifacts(notes):
            for _, info in _files(path, report.errors):
                report.export += counter.charge(info.st_size, (info.st_dev, info.st_ino))
            if idle and (receipt := reviewed_artifact(record, path, data)):
                report.scratch[record] = receipt
    return report


def clean(service, report):
    from ..exports.export_scratch import recover
    from ..projects.studio_project import STUDIO_DATA_DIRNAME
    from .render_cache_space import room

    if report.errors or service.manual_busy():
        raise ValueError("清点不完整或任务仍在运行，未清理。请稍后重新清点。")
    studio = service.paths.user_data_root / STUDIO_DATA_DIRNAME
    proxies = [item for item in report.candidates if item.category == 'media']
    cleaned = service.clean(proxies)
    renders = {Path(item.path): item for item in report.candidates if item.category == 'render'}
    if renders and not service.manual_busy():
        with room(studio / 'render-cache', 0, 0, clear=True, service=service, expected=renders) as space:
            cleaned.logical_removed_bytes += space.removed
    if report.scratch and not service.manual_busy():
        recover(notes=studio / 'render-queue-work', expected=report.scratch)
    return cleaned
