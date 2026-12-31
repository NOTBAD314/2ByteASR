"""Counterexamples for quota credit and protected links; never remove a file to exercise a plan."""
from pathlib import Path
from types import SimpleNamespace
import os
import threading

import pytest

from twobyteasr.storage import idle_inventory, render_cache_space as space
from .test_resource_space_ownership import _service, _quota, _shared


def test_replacing_one_name_saves_no_bytes_held_by_other_project(tmp_path, monkeypatch):
    root = tmp_path / 'render-cache'
    root.mkdir()
    target = root / 'fragment.mkv'
    target.write_bytes(b'1' * 4096)
    share = tmp_path / 'other-project.mkv'
    os.link(target, share)
    _quota(monkeypatch, _service(root, tmp_path, 4096), 1024**3)
    with pytest.raises(space.CacheFull):
        with space.room(root, 4096, 4096, replacing=(target,)):
            pytest.fail('a separate owner retains the old file')
    with space.room(root, 8192, 4096, replacing=(target,)) as totals:
        assert totals.used == 4096 and totals.removed == 0
    assert share.samefile(target) and share.read_bytes() == b'1' * 4096


def test_shared_registered_blocks_are_not_counted_as_reclaimable(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 4096)
    _quota(monkeypatch, service, 1024**3)
    for leaf in (a, b):
        assert service.register(leaf, 'render', producer='studio_render_cache')
    original = Path.unlink
    attempts = []

    def observe(path, *args, **kw):
        if path in (a, b):
            attempts.append(path.name)
            raise OSError('intercepted before unlink')
        return original(path, *args, **kw)

    monkeypatch.setattr(Path, 'unlink', observe)
    with pytest.raises(space.CacheFull):
        with space.room(root, 4096, 1):
            pytest.fail('over budget and no private disposable block')
    assert attempts == []
    assert a.samefile(b) and a.stat().st_size == 4096


def test_idle_pressure_does_not_bill_a_nested_scan_root_twice(tmp_path):
    root = tmp_path / 'local' / 'SubtitleStudioPreview'
    single = root / 'filmstrip-v3' / 'one.jpg'
    single.parent.mkdir(parents=True)
    single.write_bytes(b't' * 510)
    service = _service(root, tmp_path, 510)
    assert single.stat().st_nlink == 1
    assert not idle_inventory.cache_pressure(service, threading.Event())['over_budget']
    (root / 'second').write_bytes(b'b')
    assert idle_inventory.cache_pressure(service, threading.Event())['over_budget']


@pytest.mark.parametrize('ids, expected', [([(4, 72), (4, 72)], 32),
                                         ([(4, 72), (5, 72)], 64),
                                         ([(4, 0), (4, 0)], 64)])
def test_only_confirmed_same_volume_and_id_can_share_a_charge(monkeypatch, tmp_path, ids, expected):
    rows = [(tmp_path / str(i), SimpleNamespace(st_dev=volume, st_ino=file_id, st_nlink=2, st_size=32))
            for i, (volume, file_id) in enumerate(ids)]
    monkeypatch.setattr(space, '_inventory', lambda _root: rows)
    assert space.usage(tmp_path) == expected


def test_replacing_every_link_in_a_private_pair_gets_one_credit(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    _quota(monkeypatch, _service(root, tmp_path, 4096), 1024**3)
    with space.room(root, 4096, 4096, replacing=(a, b)) as totals:
        assert totals.used == 4096 and not totals.removed
    with pytest.raises(space.CacheFull):
        with space.room(root, 4096, 4097, replacing=(a, b)):
            pytest.fail('one file cannot finance two replacements')
    assert a.samefile(b)


def test_idle_pressure_respects_unknown_and_busy(tmp_path):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 4096)
    service.busy = lambda: True
    assert idle_inventory.cache_pressure(service, threading.Event()) == {}
    assert a.samefile(b)


def test_under_budget_scan_keeps_the_cheap_directory_walk(tmp_path, monkeypatch):
    root, a, b = _shared(tmp_path)
    service = _service(root, tmp_path, 8192)
    opened = []

    def metadata(path):
        opened.append(path)
        return os.lstat(path)

    monkeypatch.setattr(idle_inventory, 'os', SimpleNamespace(name='nt', scandir=os.scandir, lstat=metadata))
    assert not idle_inventory.cache_pressure(service, threading.Event())['over_budget']
    assert not opened and a.samefile(b)
