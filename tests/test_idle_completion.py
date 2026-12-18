import time
from threading import Event
from types import SimpleNamespace
import json
import os

from PySide6.QtWidgets import QWidget
from tests.test_storage_maintenance_ui import qapp, service
from twobyteasr.storage import storage_ui as ui


def test_no_files_still_reports_finished(service):
    ui.maintain_registered_storage(service, Event())
    assert ui._read_receipt(service, 'last-cleanup.json')['counts']['deleted'] == 0


def test_old_audio_contract_only_and_unmanaged_pressure(service, tmp_path):
    import numpy as np
    from twobyteasr.recognition.cache import stable_digest
    source = tmp_path / '长录音.wav'
    source.write_bytes(b'abcd')
    identity = dict(path=str(source), size=4, mtime_ns=source.stat().st_mtime_ns)
    key = stable_digest(identity)
    root = service.paths.cache_root / key[:24]
    root.mkdir()
    np.save(root / 'audio_16k.npy', np.zeros(256, dtype=np.float32))
    old = time.time() - 10 * 86400
    meta = dict(identity=identity, schema=3, sample_rate=16000, samples=256, signature='c'*64,
                dependency_hash=key, created_at=old-10)
    (root / 'audio_meta.json').write_text(json.dumps(meta), 'utf8')
    (root / 'paid.json').write_bytes(b'preserve')
    for path in [*root.iterdir(), root]:
        os.utime(path, (old, old))
    service.save_policy(dict(budget_bytes=4))
    result = ui.maintain_registered_storage(service, Event())
    assert service.maintenance_stats['adopted'] == len(result.deleted) == 2
    assert service.maintenance_stats['over_budget']
    assert list(root.iterdir()) == [root / 'paid.json']


def test_overdue_helper_is_stopped_reaped_and_reported(monkeypatch, qapp):
    from tests.test_storage_maintenance_process import _FakeProcess
    from twobyteasr.storage import maintenance_process
    fake = _FakeProcess()
    monkeypatch.setattr(maintenance_process, 'start_helper', lambda: fake)
    worker = ui.StorageMaintenanceProcess(lambda: False)
    done = []
    worker.finished.connect(lambda: done.append(True))
    worker.start()
    worker._deadline = 0
    worker._poll()
    assert fake.stdin.getvalue().endswith(b'stop\n')
    worker._deadline = 0
    worker._poll()
    worker._poll()
    assert fake.code == -9 and done and not worker.timer.isActive()
    worker.deleteLater()


def test_failed_start_retries_and_only_success_waits_six_hours(service, qapp, monkeypatch):
    owner = QWidget()
    monkeypatch.setattr(ui, 'StorageService', lambda: service)
    started = []
    def start(worker):
        started.append(worker)
        if len(started) == 1:
            raise OSError('no process')
        worker.process = SimpleNamespace(poll=lambda: 0)
    monkeypatch.setattr(ui.StorageMaintenanceProcess, 'start', start)
    task = ui.IdleStorageMaintenance(owner)
    task.check()
    assert ui._read_receipt(service, task.STATE)['status'] == 'failed'
    task.check()
    assert len(started) == 1
    task.retry_after = 0
    task.check()
    started[-1].finished.emit()  # No completion receipt, even though return code is zero.
    assert ui._read_receipt(service, task.STATE)['status'] != 'completed'
    task.retry_after = 0
    task.check()
    service.write_state_json('maintenance-result.json', dict(status='completed', time=time.time()))
    started[-1].finished.emit()
    assert ui._read_receipt(service, task.STATE)['last_success'] > 0
    task.check()
    assert len(started) == 3
    task.stop()
    owner.deleteLater()


def test_busy_check_uses_short_retry_and_no_six_hour_hold(service, qapp, monkeypatch):
    owner = QWidget()
    monkeypatch.setattr(ui, 'StorageService', lambda: service)
    monkeypatch.setattr(ui, '_maintenance_busy', lambda x: True)
    task = ui.IdleStorageMaintenance(owner)
    task.check()
    assert 5000 <= task.timer.interval() <= 60000
    assert not ui._read_receipt(service, task.STATE)
    task.stop()
    owner.deleteLater()
