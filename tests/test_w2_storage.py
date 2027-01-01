"""Trusted append versions must make same-size external edits visible."""
import os

import pytest

from tests.test_unified_background import studio  # noqa: F401
from tests.test_unified_incremental import write
from twobyteasr.projects import unified_storage as store
from twobyteasr.projects.project_disk import SaveConflictError
from twobyteasr.projects.studio_project import project_backup_path, load_project


def test_checked_append_never_accepts_an_old_prefix_even_with_preserved_mtime(tmp_path):
    path = tmp_path / 'file.2byteproj'
    initial = store.MAGIC + b'a' * (2 << 20)
    path.write_bytes(initial)
    before = store._saved(path)
    stamp = path.stat()
    with path.open('r+b') as stream:
        stream.seek(1 << 20)
        stream.write(b'b')
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    changed = path.read_bytes()
    assert changed != before and len(changed) == len(before)
    with pytest.raises(SaveConflictError):
        store._append(path, before, b'never')
    assert path.read_bytes() == changed
    assert store._saved(path) == changed


def test_repeated_append_reuses_scanned_directory_and_keeps_backup(studio, monkeypatch):
    page, _, _ = studio
    path = write(page)
    page.undo_stack.undo()
    write(page)
    scans = []
    original = store._scan

    def counted(raw, *args, **kwargs):
        scans.append(len(raw))
        return original(raw, *args, **kwargs)

    monkeypatch.setattr(store, '_scan', counted)
    for move in (page.undo_stack.redo, page.undo_stack.undo, page.undo_stack.redo):
        before = path.read_bytes()
        move()
        write(page)
        assert path.read_bytes().startswith(before)
        assert project_backup_path(path).read_bytes() == before
    assert not scans
    assert len(load_project(path).cues) == 50


def test_append_without_change_clock_checks_every_byte(tmp_path, monkeypatch):
    from twobyteasr.projects import project_recovery_inspection

    monkeypatch.setattr(project_recovery_inspection, '_changed_at', lambda *args: None)
    path = tmp_path / 'file.2byteproj'
    path.write_bytes(store.MAGIC + b'a' * (2 << 20))
    first = store._saved(path)
    store._append(path, first, b'second')
    second = store._saved(path)
    with path.open('r+b') as stream:
        stream.seek((1 << 20) + 15)
        stream.write(b'B')
    with pytest.raises(SaveConflictError):
        store._append(path, second, b'third')


@pytest.mark.skipif(os.name != 'nt', reason='Windows exclusive writer')
def test_in_progress_writer_blocks_even_a_cached_prefix(tmp_path):
    path = tmp_path / 'held.2byteproj'
    path.write_bytes(store.MAGIC + b'old')
    prefix = store._saved(path)
    with path.open('r+b') as other:
        other.seek(len(store.MAGIC))
        other.write(b'new')
        other.flush()
        with pytest.raises(OSError):
            store._append(path, prefix, b'not ours')
    assert path.read_bytes() == store.MAGIC + b'new'


def test_a_different_handle_cannot_supply_the_cached_prefix(tmp_path, monkeypatch):
    from pathlib import Path
    path, replacement = tmp_path/'live', tmp_path/'other'
    path.write_bytes(store.MAGIC + b'live')
    replacement.write_bytes(store.MAGIC + b'fake')
    real_open = Path.open
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'open', lambda self, *args: real_open(replacement, *args))
        with pytest.raises(SaveConflictError):
            store._saved(path)
    assert store._saved(path) == store.MAGIC + b'live'


def test_append_never_caches_the_path_swapped_after_fsync(tmp_path, monkeypatch):
    from contextlib import contextmanager
    path, other = tmp_path/'live', tmp_path/'other'
    original = store.MAGIC + b'old'
    path.write_bytes(original)
    other.write_bytes(store.MAGIC + b'bad!')

    @contextmanager
    def writer(target):
        with target.open('r+b', buffering=0) as stream:
            yield stream

    # Simulate an advisory lock, including on Windows where the real
    # exclusive handle prevents the replacement in the first place.
    actual = store._version
    def version(target, stream=None):
        return actual(other if stream is not None and stream.tell() > len(original) else target, stream)
    with monkeypatch.context() as patch:
        patch.setattr(store, '_writer', writer)
        patch.setattr(store, '_version', version)
        with pytest.raises(SaveConflictError):
            store._append(path, store._saved(path), b'!')
    assert path.read_bytes() == original
    assert store._saved(other) == store.MAGIC + b'bad!'
