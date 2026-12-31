import time
from contextlib import closing
from pathlib import Path

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QUndoStack

from twobyteasr.studio.local_asset_vault import AssetVault, VaultWatcher, classify
from twobyteasr.studio.asset_vault_ui import VaultInsert
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


def test_10000_files_search_latency(tmp_path):
    root = tmp_path / '音效'
    root.mkdir()
    for index in range(10000):
        (root / f'爆炸冲击{index:05d}.wav').touch()
    vault = AssetVault(tmp_path / 'vault.db')
    vault.mount(root)
    with closing(vault.connect()) as db:
        assert db.execute('SELECT count(*) FROM assets').fetchone()[0] == 10000
    timings = []
    for query in ('爆炸冲击08654', 'bzcj0865', 'baozhachongji08', '炸冲', '8654', '爆', 'bzcj', '不存在') * 4:
        start = time.perf_counter_ns()
        matches = vault.search(query)
        timings.append((time.perf_counter_ns() - start) / 1e6)
        assert bool(matches) == (query != '不存在')
    print(f'10k files / {len(timings)} searches: p50={sorted(timings)[16]:.2f}ms p95={sorted(timings)[30]:.2f}ms max={max(timings):.2f}ms')
    assert max(timings) < 15


def test_mount_cache_tags_sync_and_unmount(tmp_path):
    first, second = tmp_path / '素材', tmp_path / 'BGM'
    first.mkdir(); second.mkdir()
    source = first / '火焰.png'; source.touch()
    (second / '开场.mp3').touch()
    vault = AssetVault(tmp_path / 'vault.db')
    vault.mount(first); vault.mount(second)
    row, = vault.search('hy')
    vault.edit(row['id'], tags=['转场'], favorite=True)
    vault.cache(row['id'], row['modified'], duration_ms=750, thumbnail=b'preview')
    assert AssetVault(vault.path).search('转场', favorite=True)[0]['duration_ms'] == 750
    assert vault.thumbnail(row['id']) == b'preview'
    source.write_bytes(b'changed'); vault.sync(first)
    assert vault.thumbnail(row['id']) is None and vault.search('huoyan')[0]['favorite']
    child = first / '贴纸'; child.mkdir(); (child / '烟.png').touch(); vault.sync(first)
    assert vault.search('烟')[0]['kind'] == 'sticker'
    (child / '烟.png').unlink(); child.rmdir(); vault.sync(first)
    assert not vault.search('烟') and vault.search('', kind='bgm')
    vault.unmount(first)
    assert not vault.search('huoyan') and source.exists()
    assert classify('绿幕/奔跑.mov') == 'green'


def test_watcher_discovers_new_files(tmp_path):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'watch'; root.mkdir()
    vault = AssetVault(tmp_path / 'vault.db'); vault.mount(root)
    watcher = VaultWatcher(vault)
    def wait(predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(25)
        assert predicate()
    try:
        wait(lambda: bool(watcher.watcher.directories()))
        source = root / 'button.wav'; source.touch()
        wait(lambda: bool(vault.search('button')))
        row, = vault.search('button')
        vault.edit(row['id'], tags=['保留'], favorite=True)
        vault.cache(row['id'], row['modified'], duration_ms=650, thumbnail=b'cached')
        source.write_bytes(b'new audio content')
        wait(lambda: vault.thumbnail(row['id']) is None)
        updated, = vault.search('保留', favorite=True)
        assert updated['id'] == row['id'] and updated['duration_ms'] is None
    finally:
        watcher.close()


def test_vault_import_and_insert_is_one_reversible_operation(tmp_path):
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(str(tmp_path / 'primary.mp4'), duration_ms=9000))
    project.validate()
    image = tmp_path / '贴纸.png'; image.touch()
    original = len(project.media_pool)
    stack = QUndoStack(); stack.push(VaultInsert(project, str(image), {'fingerprint': 'image'}, 2750, True))
    assert len(project.media_pool) == original + 1
    clip = next(clip for track in project.video_tracks for clip in track.clips if clip.timeline_in_ms == 2750)
    assert clip.transform.scale_x == .4 and stack.count() == 1
    stack.undo(); assert len(project.media_pool) == original
    stack.redo(); assert len(project.media_pool) == original + 1


def test_the_index_is_made_in_one_transaction_and_only_once(tmp_path, monkeypatch):
    from twobyteasr.studio.local_asset_vault import AssetVault
    seen = []
    real = AssetVault.connect

    def connect(self):
        db = real(self)
        db.set_trace_callback(seen.append)
        return db
    monkeypatch.setattr(AssetVault, 'connect', connect)
    vault = AssetVault(tmp_path / 'vault.sqlite3')
    assert sum(text.strip().startswith('COMMIT') for text in seen) == 1
    seen.clear()
    assert AssetVault(vault.path).roots() == []
    assert seen and not any('CREATE' in text or 'BEGIN' in text for text in seen)
