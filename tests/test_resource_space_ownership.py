"""One local file charged once. No cleanup is needed or used to meet a budget."""
import os
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from twobyteasr.storage import idle_inventory, render_cache_space as space
from twobyteasr.storage.storage_service import DEFAULT_POLICY, StorageService


def _shared(tmp_path):
    root = tmp_path / 'render-cache'
    a = root / 'aa' / ('a' * 64 + '.preview.mkv')
    b = root / 'bb' / ('b' * 64 + '.preview.mkv')
    for path in (a, b):
        path.parent.mkdir(parents=True)
    a.write_bytes(b'f' * 4096)
    os.link(a, b)
    assert a.samefile(b) and a.stat().st_nlink == 2
    return root, a, b


def _service(root, tmp_path, budget):
    from twobyteasr.runtime_paths import RuntimePaths

    data = tmp_path / 'local'
    paths = RuntimePaths(tmp_path, data, tmp_path / 'models', root, data / 'projects', data,
                         data / 'logs', data / 'renderer', data / 'temp')
    service = StorageService(paths, roots=(root, paths.user_data_root), state_root=tmp_path / 'db')
    service.policy = lambda: dict(DEFAULT_POLICY, budget_bytes=budget)
    return service


def _quota(monkeypatch, service, free):
    monkeypatch.setattr(space, 'StorageService', lambda: service)
    monkeypatch.setattr(space, 'shutil', SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=free)))


def test_render_charge_is_by_local_file_not_path_or_contents(tmp_path):
    root, a, b = _shared(tmp_path)
    other = root / 'cc' / a.name
    other.parent.mkdir()
    other.write_bytes(a.read_bytes())
    assert other.stat().st_ino and not a.samefile(other)
    assert space.usage(root) == 8192
    assert a.exists() and b.exists() and other.exists()


def test_fit_exactly_without_reclaiming_shared_content(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 4097)
    _quota(monkeypatch, service, 128 * 1024**2 + 1)
    keep = {'a' * 64, 'b' * 64}
    with service.lease(a):
        with space.room(root, 4097, 1, keep=keep) as amount:
            assert (amount.used, amount.removed) == (4096, 0)
        with pytest.raises(space.CacheFull):
            with space.room(root, 4096, 1, keep=keep):
                pytest.fail('one byte above budget')
        with space.room(root, 4097, 0, clear=True, keep=keep) as held:
            assert (held.used, held.held, held.removed) == (4096, 4096, 0)
    assert a.samefile(b)


def test_shared_target_does_not_finance_an_independent_replacement(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    outside = tmp_path / 'independent-owner.mkv'
    os.link(b, outside)
    service = _service(root, tmp_path, 4096)
    _quota(monkeypatch, service, 1024**3)
    with pytest.raises(space.CacheFull):
        with space.room(root, 4096, 4096, replacing=[a, b]):
            pytest.fail('other links still own the old bytes')
    assert a.samefile(b) and b.samefile(outside)
    with space.room(root, 8192, 4096, replacing=[a]) as amount:
        assert amount.used == 4096
    assert a.stat().st_size == outside.stat().st_size == 4096


def test_independent_replacement_staging_and_free_space(tmp_path, monkeypatch):
    root = tmp_path / 'render-cache'
    root.mkdir()
    service = _service(root, tmp_path, 8192)
    old = root / 'existing.mkv'
    staged = root / 'ready.partial'
    old.write_bytes(b'old.' * 1024)
    staged.write_bytes(b'new.' * 2048)
    _quota(monkeypatch, service, 128 * 1024**2)
    with space.room(root, 8192, 8192, ignore=(staged,), replacing=(old,)) as amount:
        assert amount.used == 4096 and not amount.removed
    with pytest.raises(space.CacheFull):
        with space.room(root, 8191, 8192, ignore=(staged,), replacing=(old,)):
            pytest.fail('caller budget exceeded')
    with service.lease(old), pytest.raises(space.CacheFull):
        with space.room(root, 8192, 8192, ignore=(staged,), replacing=(old,)):
            pytest.fail('active target')
    assert old.read_bytes() == b'old.' * 1024 and staged.read_bytes() == b'new.' * 2048


def test_shared_staged_names_do_not_restore_free_space_twice(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 8192)
    _quota(monkeypatch, service, 128 * 1024**2 - 1)
    with pytest.raises(space.CacheFull):
        with space.room(root, 8192, 4096, ignore=[a, b]):
            pytest.fail('staged aliases cannot double the free-space credit')
    assert a.samefile(b)


def test_idle_pressure_counts_shared_cache_across_roots_once(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 4096)
    more = service.paths.user_data_root / 'SubtitleStudioPreview' / 'waveform-cache' / a.name
    more.parent.mkdir(parents=True)
    os.link(a, more)
    monkeypatch.setattr(idle_inventory, 'shutil', SimpleNamespace(disk_usage=lambda _: SimpleNamespace(free=4 * 1024**3)))
    assert idle_inventory.cache_pressure(service, threading.Event()) == dict(over_budget=False, low_space=False)
    (root / 'new.bin').write_bytes(b'x')
    assert idle_inventory.cache_pressure(service, threading.Event()) == dict(over_budget=True, low_space=False)
    cancelled = threading.Event()
    cancelled.set()
    assert idle_inventory.cache_pressure(service, cancelled) == {}
    assert more.samefile(b)


def test_registered_hardlinks_cannot_push_a_private_file_into_cleanup(tmp_path, monkeypatch):
    from twobyteasr.storage import storage_ui

    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 4096 + 512)
    private = root / 'older.preview'
    private.write_bytes(b'p' * 512)
    for path in (private, a, b):
        assert service.register(path, 'preview', producer='test-preview')
    with service._db() as db:
        db.execute('UPDATE entries SET used=used-30 WHERE path=?', (str(private),))
    captured = []

    def capture(items, *_args, **_kw):
        captured.extend(row.path for row in items)
        raise PlanRecorded

    class PlanRecorded(Exception):
        pass

    monkeypatch.setattr(service, 'clean', capture)
    with pytest.raises(PlanRecorded):
        storage_ui.maintain_registered_storage(service, threading.Event())
    assert not captured
    assert all(path.exists() for path in (private, a, b))
    full = service.scan(include_models=False)
    assert not service.recommended(full)
    assert [Path(i.path) for i in full.items if i.cleanable] == [private]


def test_scan_preserves_per_name_size_but_counts_a_protected_file_once(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.i18n import tr
    from twobyteasr.local_models.model_storage import format_bytes
    from twobyteasr.storage.storage_ui import StoragePanel

    app = QApplication.instance() or QApplication([])
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 8192)
    assert service.register(a, 'preview', producer='test-preview')
    assert service.register(b, 'render', producer='studio_render_cache')
    result = service.scan(include_models=False)
    assert result.complete and result.total_bytes == 8192 and not result.manual_cleanable_bytes
    panel = StoragePanel(service=service)
    try:
        panel._scanned(result)
        assert panel.tree.topLevelItemCount() == 2
        assert [panel.tree.topLevelItem(i).text(1) for i in range(2)] == [format_bytes(4096)] * 2
        assert tr('应用管理范围（逻辑）：') + format_bytes(8192) in panel.summary.text()
        assert tr('；实际占用／保护：') + format_bytes(4096) in panel.summary.text()
        assert not service.recommended(result) and not service.manual_items(result)
    finally:
        panel.deleteLater()
        app.processEvents()
