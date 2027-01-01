"""A catalog file is not its payload. A cache folder is not permission to delete its contents."""
import os
import shutil

import pytest

from tests.test_unified_document import session  # noqa: F401
from tests.test_version_protection import edited_frame, first_version
from twobyteasr.exports import export_scratch
from twobyteasr.projects.studio_project import STUDIO_DATA_DIRNAME
from twobyteasr.projects.version_vault import DEFAULTS, Vault, restore
from twobyteasr.storage import version_space
from twobyteasr.storage.storage_service import StorageService


def _service(tmp_path):
    from twobyteasr.runtime_paths import RuntimePaths
    data = tmp_path / 'service-data'
    paths = RuntimePaths(tmp_path, data, data/'models', data/'cache', data/'projects',
                         data/'settings', data/'logs', data/'renderer', data/'temp')
    return StorageService(paths, media_validator=lambda _: '')


def test_catalog_bytes_include_both_copies_metadata_and_reusable_pages(session, tmp_path):
    v = Vault(tmp_path / 'local')
    first = first_version(session, v)
    raw = v.read(first)[0]
    for i in range(2):
        raw2 = edited_frame(raw, {}, {'test_attachment': os.urandom(340_000).hex()})
        key = v.archive(raw2, 'sample', '快照', str(i))
        v.safeguard(key)
    before = v.usage()
    assert all(0 < c.payload_bytes < c.file_bytes < 1 << 20 for c in before)
    assert sum(c.total_bytes for c in before) > 1 << 20
    # Neither file alone reaches the 1 MiB budget.
    size = v.prune(dict(DEFAULTS, count=100, mib=1))
    measured = v.usage()
    assert [r['id'] for r in v.list()] == [key] and v.list() == v.standby().list()
    assert size == v.file.stat().st_size + v.standby().file.stat().st_size
    for catalog, counted in zip((v, v.standby()), measured):
        with catalog.connect() as db:
            free = db.execute('PRAGMA freelist_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]
        assert counted.free_bytes == free > 0
        assert counted.payload_bytes + counted.overhead_bytes + free == catalog.file.stat().st_size
        assert counted.overhead_bytes > 0
        if counted.index_bytes is not None:
            assert counted.overhead_bytes >= counted.index_bytes > 0
    # Reusable pages are not a reason to keep pruning the last version.
    assert v.prune(dict(DEFAULTS, count=100, mib=1)) == size
    data = v.read(key)[1]
    assert v.compact_unused() > 0
    assert sum(c.total_bytes for c in v.usage()) < size
    assert v.read(key)[1] == v.standby().read(key)[1] == data


def test_low_space_rejects_before_new_copy_or_new_catalog_row(session, tmp_path, monkeypatch):
    v = Vault(tmp_path / 'local')
    key = first_version(session, v)
    raw, data = v.read(key)
    tiny = shutil.disk_usage(tmp_path)._replace(free=version_space.RESERVE)
    monkeypatch.setattr(version_space.shutil, 'disk_usage', lambda _: tiny)
    with pytest.raises(OSError, match='保留'):
        v.archive(raw, 'sample', 'other')
    target = tmp_path / 'new.2byteproj'
    with pytest.raises(OSError, match='保留'):
        restore(v, key, target)
    assert not target.exists()
    assert v.list() == v.standby().list() and len(v.list()) == 1
    assert v.read(key)[1] == data


def _write(path, count):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'z' * count)
    return path


def test_count_and_cleanup_recheck_lease_identity_original_and_export_owner(tmp_path, monkeypatch):
    service = _service(tmp_path)
    studio = service.paths.user_data_root / STUDIO_DATA_DIRNAME
    v = Vault(tmp_path / 'local')
    v.options(dict(mib=123))
    v.standby().options()
    proxy_base = tmp_path / 'external-cache'
    native = _write(proxy_base / '.tubai-video-proxy-v1' / 'cache.mov', 120)
    original = _write(tmp_path / 'source.mp4', 100)
    registered = _write(service.paths.cache_root / 'media' / 'proxy' / 'x' / 'preview.mp4', 55)
    assert service.register(registered, 'media', producer='media_proxy', source=str(original))
    render_root = studio / 'render-cache' / 'aa'
    render = _write(render_root / ('a' * 64 + '.mkv'), 23)
    info = _write(render.with_suffix('.json'), 33)
    for p in (render, info):
        assert service.register(p, 'render', producer='studio_render_cache')
    unknown = _write(render_root / 'my-film.mkv', 41)
    duplicate = render_root / 'same-file.mkv'
    os.link(unknown, duplicate)
    retained = _write(studio / 'cache/export-segments-v1' / 'job' / 'pending' / 'resume.ass', 61)
    output = _write(tmp_path / 'final.mp4', 157)
    notes = studio / 'render-queue-work'
    with export_scratch.temporary_artifact(output, 'partial', notes=notes) as active:
        _write(active, 111)
        record, = notes.glob('*.json')
        counted = service.version_space(v, proxy_base=proxy_base)
        assert not counted.errors
        assert counted.vault_bytes == v.file.stat().st_size + v.standby().file.stat().st_size
        assert counted.budget_bytes == 123 << 20
        assert counted.render == 23 + 33 + 41
        assert counted.proxy == 120 + 55 and counted.native_proxy == 120
        assert counted.export == counted.checkpoints + 111 + record.stat().st_size
        assert counted.checkpoints == 61 and not counted.scratch
        assert counted.total_bytes == counted.vault_bytes + counted.render + counted.proxy + counted.export
        original.unlink()
        with service.lease(info):
            service.clean_version_space(counted)
        assert all(p.is_file() for p in (active, registered, render, info, unknown, native, retained, output))
        # A stale scan may not delete an unrelated replacement of one member of a group.
        render.write_bytes(b'new')
        service.clean_version_space(counted)
        assert render.is_file() and info.is_file()
        fresh = service.version_space(v, proxy_base=proxy_base)
        service.clean_version_space(fresh)
        assert render.read_bytes() == b'new' and info.exists()
        assert service.register(render, 'render', producer='studio_render_cache')
        republished = service.version_space(v, proxy_base=proxy_base)
        service.clean_version_space(republished)
        assert not render.exists() and not info.exists()
        assert all(p.is_file() for p in (unknown, duplicate, native, retained, output, active, registered))
        monkeypatch.setattr(export_scratch, 'owner_alive', lambda _: False)
        monkeypatch.setattr(export_scratch, 'encoder_uses', lambda _: False)
        stale = service.version_space(v, proxy_base=proxy_base)
        assert record in stale.scratch
        monkeypatch.setattr(export_scratch, 'owner_alive', lambda _: True)
        service.clean_version_space(stale)
        assert active.exists()
        monkeypatch.setattr(export_scratch, 'owner_alive', lambda _: False)
        service.clean_version_space(stale)
        assert not active.exists() and not record.exists()
        assert output.read_bytes() == b'z' * 157


def test_no_unowned_database_and_no_unconfirmed_clean(tmp_path):
    service = _service(tmp_path)
    v = Vault(tmp_path / 'local')
    report = service.version_space(v, proxy_base=tmp_path)
    assert not v.file.exists() and not v.standby().file.exists()
    with pytest.raises(ValueError):
        report.errors.append('incomplete')
        service.clean_version_space(report)
    v.root.mkdir()
    v.file.write_bytes(b'not a version database')
    with pytest.raises((ValueError, version_space.sqlite3.DatabaseError)):
        service.version_space(v)
    assert v.file.read_bytes() == b'not a version database'

def test_post_scan_additions_and_rewrites_are_never_authorized(tmp_path, monkeypatch):
    service = _service(tmp_path)
    studio = service.paths.user_data_root / STUDIO_DATA_DIRNAME
    notes = studio / 'render-queue-work'
    output = tmp_path / 'output.mp4'
    monkeypatch.setattr(export_scratch, 'owner_alive', lambda _: False)
    monkeypatch.setattr(export_scratch, 'encoder_uses', lambda _: False)
    v = Vault(tmp_path / 'local')
    with export_scratch.temporary_artifact(output, 'partial', notes=notes) as partial, \
            export_scratch.temporary_artifact(output, '.parallel-video-', notes=notes) as folder, \
            export_scratch.temporary_artifact(output, 'composition', notes=notes) as composition:
        _write(partial, 10)
        media = _write(composition / 'audio.wav', 50)
        plan = service.version_space(v, proxy_base=tmp_path)
        assert len(plan.scratch) == 3
        unexpected = _write(folder / 'user-project.2byteproj', 257)
        _write(partial, 250)
        media.unlink()
        _write(media, 60)
        service.clean_version_space(plan)
        assert unexpected.read_bytes() == b'z' * 257
        assert partial.stat().st_size == 250 and media.stat().st_size == 60
        assert len(list(notes.glob('*.json'))) == 3
    # An unknown file must also outlive normal export teardown and the
    # independent recovery pass on a subsequent launch.
    assert unexpected.read_bytes() == b'z' * 257
    export_scratch.recover(notes=notes)
    assert unexpected.read_bytes() == b'z' * 257
    assert len(list(notes.glob('*.json'))) == 1


def test_seek_cache_is_counted_and_only_registered_rebuildable_proxies_can_go(tmp_path):
    service = _service(tmp_path)
    v = Vault(tmp_path / 'local')
    source = _write(tmp_path / 'original.mov', 1200)
    seek = _write(service.paths.cache_root / 'media' / 'seek' / 'v2' / 'source' / 'continuous.mkv', 432)
    proxy = _write(service.paths.cache_root / 'media' / 'proxy' / 'video' / 'preview.mp4', 510)
    assert service.register(proxy, 'media', source=source, producer='media_proxy')
    plan = service.version_space(v, proxy_base=tmp_path)
    assert plan.proxy == 942
    assert [r.path for r in plan.candidates] == [str(proxy)]
    service.clean_version_space(plan)
    assert seek.exists() and source.exists() and not proxy.exists()


def test_recovery_space_counts_clip_source_and_film_only_once(tmp_path):
    from twobyteasr.playback import code_store
    from twobyteasr.projects.version_attachments import copy_bytes
    key = code_store.keep_source('<html>original</html>')
    token = 'a' * 64
    movie = _write(code_store.library() / (token + '.mkv'), 807)
    doc = dict(source=key, render=dict(digest=token))
    data = {'studio_state': {'codeClips': {'first': doc, 'second': doc}}}
    dest = tmp_path / 'out.2byteproj'
    assert copy_bytes(data, dest) == 807 + len(b'<html>original</html>')
    assert not dest.exists() and movie.is_file()

def test_window_invalidates_a_cleanup_when_the_open_project_changes(session, tmp_path):
    import time
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.version_browser import Center
    from twobyteasr.studio.project_defaults import ProjectDefaultsCommand
    page, project, _ = session
    page.project_path = tmp_path / 'test.2byteproj'
    page._versions_enabled = True
    center = Center(page)
    try:
        popup = center.disk_space()
        until = time.monotonic() + 12
        while popup.task is not None and time.monotonic() < until:
            QApplication.processEvents()
            time.sleep(.005)
        assert popup.report is not None and popup.table.topLevelItemCount() == 5
        popup.busy.clear()
        service = popup._service()
        assert not service.manual_busy()
        page.undo_stack.push(ProjectDefaultsCommand(project, {'project_name': 'change'}, 'edit'))
        assert service.manual_busy()
        popup.reject()
    finally:
        center.close()
