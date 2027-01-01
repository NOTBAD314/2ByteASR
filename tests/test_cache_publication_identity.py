"""A filename does not prove the bytes at that name still belong to the cache."""
from copy import deepcopy
import os
from pathlib import Path
import sqlite3

import pytest

from twobyteasr.exports import render_cache_worker
from twobyteasr.projects import studio_project
from twobyteasr.projects.version_vault import Vault
from twobyteasr.storage import storage_service as storage
from twobyteasr.storage.render_cache_space import room
from .test_render_chunks import fixture as movie
from .test_version_space import _service, _write


@pytest.fixture(params=["media_proxy", "studio_render_cache", "studio_render_run"])
def published(tmp_path, request):
    store = _service(tmp_path)
    render = store.paths.user_data_root / studio_project.STUDIO_DATA_DIRNAME / "render-cache"
    producer = request.param
    if producer == "media_proxy":
        path = store.paths.cache_root / "media" / "proxy" / "entry" / "preview.mp4"
        source = _write(tmp_path / "original.mov", 1200)
        category = "media"
    else:
        path = (render / "aa" / ("a" * 64 + ".mkv") if producer == "studio_render_cache"
                else render / ("b" * 64 + ".ffconcat"))
        source, category = "", "render"
    _write(path, 512)
    return store, path, render, dict(category=category, source=source, producer=producer)


def _item(store, path):
    return next(item for item in store.scan(include_models=False).items if item.path == str(path))


def _replace(path, *, in_place=False):
    original = path.stat()
    other = path if in_place else path.with_suffix(".new")
    other.write_bytes(b"U" * original.st_size)
    os.utime(other, ns=(original.st_atime_ns, original.st_mtime_ns))
    if not in_place:
        os.replace(other, path)


@pytest.mark.parametrize("in_place", [False, True])
def test_old_registration_does_not_authorize_a_reused_name_even_after_rescan(published, tmp_path, in_place):
    store, path, root, params = published
    vault = Vault(tmp_path / "versions")
    assert store.register(path, **params)
    plan = store.version_space(vault, proxy_base=tmp_path)
    assert [item.path for item in plan.candidates] == [str(path)]
    _replace(path, in_place=in_place)
    store.clean_version_space(plan)
    assert path.read_bytes() == b"U" * 512
    item = _item(store, path)
    assert not item.cleanable and not item.manual_cleanable
    newer = store.version_space(vault, proxy_base=tmp_path)
    assert not newer.candidates and newer.total_bytes == 512
    # The ordinary and idle cleaner may still receive an earlier plan.
    assert store.clean(plan.candidates).skipped
    assert store.clean(plan.candidates, automatic=True).skipped
    if params["category"] == "render":
        with room(root, 0, 0, clear=True, service=store) as report:
            assert report.removed == 0
    assert path.read_bytes() == b"U" * 512
    path.write_bytes(b"again")
    assert store.register(path, **params)
    current = _item(store, path)
    assert current.cleanable
    with store.lease(path):
        assert store.clean([current]).skipped and path.exists()
    store.clean_version_space(store.version_space(vault, proxy_base=tmp_path))
    assert not path.exists()


def test_old_seven_column_catalog_is_readable_without_adopting_the_file(published):
    store, path, root, params = published
    store.state_root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(store.db_path)
    try:
        with db:
            db.execute("CREATE TABLE entries(path TEXT PRIMARY KEY, category TEXT, producer TEXT, source TEXT, "
                       "rebuild TEXT, protected TEXT, used REAL)")
            db.execute("CREATE TABLE leases(path TEXT, owner TEXT, token TEXT PRIMARY KEY)")
            db.execute("INSERT INTO entries VALUES(?,?,?,?,?,?,?)", (str(path), params["category"], params["producer"],
                                                                   str(params["source"]), "local", "", 1.))
        item = _item(store, path)
        assert item.size == 512 and not item.cleanable
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall() == [
            ("entries",), ("leases",)]
        store.touch(path)
        assert not _item(store, path).cleanable
        if params["category"] == "render":
            with room(root, 0, 0, clear=True, service=store) as report:
                assert report.removed == 0 and path.exists()
        assert store.register(path, **params)
        assert len(db.execute("SELECT * FROM entries").fetchone()) == 7
        assert store.clean([_item(store, path)]).deleted and not path.exists()
    finally:
        db.close()


def test_republication_within_sixty_seconds_is_not_a_touch(published, monkeypatch):
    store, path, _, params = published
    monkeypatch.setattr(storage, "StorageService", lambda: store)
    assert storage.register_cache(path, **params)
    first = _item(store, path)
    _replace(path, in_place=True)
    assert storage.register_cache(path, **params)
    assert store.clean([first]).skipped and path.exists()
    assert store.clean([_item(store, path)]).deleted


def test_real_chunk_and_playlist_receipts_follow_publication_and_preserve_active_files(tmp_path):
    store = storage.StorageService()
    root = studio_project.studio_data_root() / "render-cache"
    request = dict(graph=movie(tmp_path), range=(0, 400), position=0, profile="exact")
    results = []
    render_cache_worker.run(deepcopy(request), results.append, lambda: False)
    chunks = {Path(row["path"]) for row in results if row.get("path") and not row.get("run")}
    playlist, = (Path(row["path"]) for row in results if row.get("run"))
    files = {playlist, *chunks, *(chunk.with_suffix(".json") for chunk in chunks)}
    assert len(chunks) == 2 and all(path.exists() for path in files)
    items = {Path(item.path): item for item in store.scan(include_models=False).items}
    assert all(items[file].cleanable for file in files)
    with store.lease(playlist):
        with room(root, 0, 0, clear=True, service=store):
            assert all(path.exists() for path in files)
    with room(root, 0, 0, clear=True, service=store):
        assert not any(path.exists() for path in files)


def test_legacy_hits_are_reusable_but_rebuilding_cannot_overwrite_a_foreign_file(tmp_path):
    from twobyteasr.exports.render_chunks import chunks
    store = storage.StorageService()
    root = studio_project.studio_data_root() / "render-cache"
    graph = movie(tmp_path)
    request = dict(graph=graph, range=(0, 400), position=0, profile="exact")
    first = []
    render_cache_worker.run(deepcopy(request), first.append, lambda: False)
    outputs = {Path(row["path"]) for row in first if row.get("path")}
    assert len(outputs) == 3
    with store._db() as db:
        db.execute("DELETE FROM cache_publications")
    second = []
    render_cache_worker.run(deepcopy(request), second.append, lambda: False)
    assert {Path(row["path"]) for row in second if row.get("path")} == outputs
    assert not any(item.cleanable for item in store.scan(include_models=False).items if Path(item.path) in outputs)
    chunk = next(chunks(graph, 0, 200, "replacement"))
    target = render_cache_worker.write_chunk(root, chunk, "replacement", lambda: False)
    note = target.with_suffix(".json")
    # Use the production admission lock; checking the old name cannot require
    # a second writer or overrule another consumer's lease.
    def admit(size, ignore, replacing):
        return room(root, 1 << 30, size, ignore=ignore, replacing=replacing, service=store)

    assert render_cache_worker.write_chunk(root, chunk, "replacement", lambda: False, admit=admit) == target
    original = target.read_bytes()
    _replace(note)
    with pytest.raises(OSError, match="未覆盖"):
        render_cache_worker.write_chunk(root, chunk, "replacement", lambda: False, admit=admit)
    assert target.read_bytes() == original and note.read_bytes() == b"U" * note.stat().st_size


def test_replacement_during_final_busy_check_is_not_deleted(published):
    store, path, _, params = published
    assert store.register(path, **params)
    item = _item(store, path)
    visits = []

    def inspect():
        visits.append(1)
        if len(visits) == 2:
            _replace(path)
        return False

    store.manual_busy = inspect
    assert store.clean([item]).skipped and len(visits) == 2
    assert path.read_bytes() == b"U" * 512


def test_untracked_fallback_lease_keeps_the_render_group(tmp_path, monkeypatch):
    store = _service(tmp_path)
    root = store.paths.user_data_root / studio_project.STUDIO_DATA_DIRNAME / "render-cache"
    target = _write(root / "aa" / ("a" * 64 + ".mkv"), 50)
    note = _write(target.with_suffix(".json"), 23)
    for path in (target, note):
        assert store.register(path, "render", producer="studio_render_cache")
    monkeypatch.setitem(storage._UNTRACKED_ACTIVE, str(target), 1)
    with room(root, 0, 0, clear=True, service=store) as space:
        assert space.removed == 0 and target.exists() and note.exists()


def test_unverifiable_clock_keeps_cache_and_source(published, monkeypatch):
    store, path, _, params = published

    def unavailable(*args, **kwargs):
        assert kwargs.get("allow_scan") is False
        raise OSError("no stable file identity")

    monkeypatch.setattr(storage, "file_revision", unavailable)
    assert store.register(path, **params)
    item = _item(store, path)
    assert not item.cleanable and store.clean([item]).skipped and path.exists()


def test_no_change_clock_allows_new_playback_without_giving_deletion_rights(tmp_path, monkeypatch):
    from twobyteasr.exports.render_chunks import chunks
    monkeypatch.setattr(storage, "file_revision", lambda *a, **kw: "")
    root = studio_project.studio_data_root() / "render-cache"
    chunk = next(chunks(movie(tmp_path), 0, 200, "unknown-clock"))
    path = render_cache_worker.write_chunk(root, chunk, "unknown-clock", lambda: False)
    assert render_cache_worker.available(root, chunk.key, chunk.frames) == path
    store = storage.StorageService()
    assert not _item(store, path).cleanable
    with room(root, 0, 0, service=store, clear=True):
        assert path.exists() and path.with_suffix(".json").exists()


def test_staging_must_match_the_file_actually_registered(published):
    store, path, _, params = published
    target = path.stat()
    _replace(path)
    assert not store.register(path, **params, published_from=target)
    assert not _item(store, path).cleanable and path.read_bytes() == b"U" * 512
