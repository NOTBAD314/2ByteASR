def test_library_and_pool_actions():
    from PySide6.QtWidgets import QApplication, QMenu
    from twobyteasr.studio.studio_hub import StudioHubMixin
    from twobyteasr.studio.studio_media_pool_ui import StudioMediaPoolPanel
    app = QApplication.instance() or QApplication([])
    menu = QMenu()
    StudioHubMixin._recent_actions(menu)
    assert any("工程依赖" in action.text() for action in menu.actions())
    assert callable(StudioMediaPoolPanel._open_dependencies)


import copy
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack

from twobyteasr.media.relocation_identity import FINGERPRINT_FIELDS, fingerprint_at_source
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, load_project
from twobyteasr.studio import media_dependencies as hub
from twobyteasr.timeline.studio_media_pool import add_media_asset


def project(root):
    p = SubtitleProject(StudioMedia(str(root/'a.mp4'), duration_ms=3000),
                        cues=[StudioCue('c', 100, 400, '字幕原文')])
    p.validate()
    add_media_asset(p, root/'music.wav', duration_ms=3000)
    return p


def test_inventory(tmp_path):
    p = project(tmp_path)
    p.media_pool[0].proxy_identity = 'opaque-id'
    payload = p.to_dict()
    payload['video_tracks'][0]['clips'][0]['effects'] = {'object_masks': [{'id': 'a'}]}
    folder = tmp_path/'id'
    folder.mkdir()
    proxy = folder/'proxy.mp4'
    proxy.write_bytes(b'proxy')
    source = p.media.path
    (folder/'manifest.json').write_text(json.dumps(dict(source={'path': source}, identity_key='id',
                                                      state='READY', proxy_path=str(proxy))))
    cache = tmp_path/'wave.dat'
    cache.write_bytes(b'wave')
    entries = {str(proxy): ('media', 'media_proxy', source), str(cache): ('media', 'wave', source)}
    service = SimpleNamespace(_registered=lambda read_only: (entries, {str(cache): 'x'}))
    rows = hub.inventory(payload, tmp_path/'a.2byteproj',
                         [{'path': str(tmp_path/'b.2byteproj'), 'source_media': source}], set(), service)
    assert {'原片', 'BGM / 音频', '代理', '缓存', '字体', '内嵌蒙版'} <= {r.kind for r in rows}
    assert '可用代理' in rows[0].status and '导出受阻' in rows[0].status and '共用' in rows[0].detail
    assert any('占用中' in r.detail for r in rows)
    assert not hub.available('//simulated.invalid/store/never-access.mp4')
    assert not hub.available('https://simulated.invalid/file')


def test_mapping_and_atomic_undo(tmp_path):
    p = project(tmp_path/'missing')
    old = p.media.path
    base = dict.fromkeys(FINGERPRINT_FIELDS, 0)
    base.update(size=1234, mtime_ns=123, duration_ms=3000, width=320, height=180)
    for asset in p.media_pool:
        asset.fingerprint = fingerprint_at_source(base, asset.canonical_source)
    for name in ('wrong', 'short', 'right', 'duplicate'):
        folder = tmp_path/name
        folder.mkdir()
        (folder/'a.mp4').write_bytes(name.encode())
    (tmp_path/'right/music.wav').write_bytes(b'music')
    def probe(paths, **kw):
        path, = paths
        info = dict(base, size=111 if 'wrong' in path else 1234,
                    duration_ms=1000 if Path(path).parent.name == 'short' else 3000)
        info['fingerprint'] = fingerprint_at_source(info, path)
        return {path: dict(status='available', path=path, identity=info)}
    rows = hub.preview(copy.deepcopy(p.media_pool), tmp_path, lambda: False, probe)
    assert [len(r.candidates) for r in rows] == [2, 1]
    assert len(rows[0].rejected) == 2 and p.media.path == old
    stack = QUndoStack()
    selected = [(row, row.candidates[-1]) for row in rows]
    stack.push(hub.command(p, selected))
    assert stack.count() == 1 and all(Path(a.canonical_source).is_file() for a in p.media_pool)
    assert p.media.path == selected[0][1].path
    stack.undo()
    assert p.media.path == old and all('missing' in a.canonical_source for a in p.media_pool)
    Path(selected[-1][1].path).write_bytes(b'changed')
    with pytest.raises(ValueError):
        hub.command(p, selected)
    assert p.media.path == old
    with pytest.raises(InterruptedError):
        hub.preview(p.media_pool, tmp_path, lambda: True, probe)


def test_copy_and_failure(tmp_path, monkeypatch):
    p = project(tmp_path)
    files = [Path(a.canonical_source) for a in p.media_pool]
    for path in files:
        path.write_bytes(b'keep'*300000)
    original = tmp_path/'official.2byteproj'
    original.write_bytes(b'protected')
    folder = tmp_path/'out'
    folder.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(shutil, 'disk_usage', lambda _: SimpleNamespace(free=1))
        with pytest.raises(OSError, match='空间不足'):
            hub.deliver(p.to_dict(), original, folder, lambda: False)
    assert not list(folder.iterdir())
    ticks = iter([False, False, True])
    with pytest.raises(InterruptedError):
        hub.deliver(p.to_dict(), original, folder, lambda: next(ticks))
    assert list(folder.iterdir()) and not list(folder.glob('*.2byteproj'))
    with pytest.raises(ValueError, match='空白'):
        hub.deliver(p.to_dict(), original, folder, lambda: False)
    dest = tmp_path/'second'
    dest.mkdir()
    target = hub.deliver(p.to_dict(), original, dest, lambda: False)
    loaded = load_project(target)
    assert loaded.cues[0].text == '字幕原文' and loaded.project_id != p.project_id
    assert all(Path(a.canonical_source).parent == dest for a in loaded.media_pool)
    assert all(path.read_bytes() == b'keep'*300000 for path in files)
    assert original.read_bytes() == b'protected'



def test_stale_proxy_and_indexed_copy(tmp_path):
    p = project(tmp_path)
    source = p.media.path
    path = tmp_path/'optimized.mp4'
    path.write_bytes(b'copy')
    service = SimpleNamespace(_registered=lambda read_only: (
        {str(path): ('media', 'indexed_media', source)}, {}))
    def state():
        return hub.inventory(p.to_dict(), tmp_path/'p.2byteproj', [], set(), service)[0].status
    assert '可用代理' not in state()
    (tmp_path/'ready.json').write_text(json.dumps(dict(source=source, container='mp4')))
    assert '可用代理' in state()
    (tmp_path/'ready.json').write_text(json.dumps(dict(source='other.mp4', container='mp4')))
    assert '可用代理' not in state()


def test_stale_preview_does_not_edit(tmp_path):
    p = project(tmp_path/'old')
    (tmp_path/'a.mp4').write_bytes(b'new')
    def probe(paths, **kw):
        path, = paths
        return {path: dict(status='available', path=path, identity=dict(duration_ms=3000))}
    rows = hub.preview(copy.deepcopy(p.media_pool), tmp_path, lambda: False, probe)
    assert not rows[0].candidates[0].verified and not rows[1].candidates
    p.media_pool[0].fingerprint = 'changed'
    with pytest.raises(ValueError, match='已变化'):
        hub.command(p, [(rows[0], rows[0].candidates[0])])
    assert p.media.path.endswith('old'+hub.os.sep+'a.mp4')


def test_mid_copy_foreign_file_and_missing_inputs(tmp_path, monkeypatch):
    p = project(tmp_path)
    dest = tmp_path/'empty'
    dest.mkdir()
    original = tmp_path/'p.2byteproj'
    with pytest.raises(ValueError, match='离线'):
        hub.deliver(p.to_dict(), original, dest, lambda: False)
    for a in p.media_pool:
        Path(a.canonical_source).write_bytes(b'keep')
    payload = p.to_dict()
    payload['studio_state']['cache_path'] = str(tmp_path/'not-generated.dat')
    foreign = dest/'other'
    def inject():
        if not foreign.exists():
            foreign.write_bytes(b'other')
        return False
    with pytest.raises(ValueError, match='其他文件'):
        hub.deliver(payload, original, dest, inject)
    assert foreign.read_bytes() == b'other' and not list(dest.glob('*.2byteproj'))


def test_folder_limit_and_partial_evidence(tmp_path, monkeypatch):
    p = project(tmp_path)
    monkeypatch.setattr(hub.os, 'walk', lambda *args, **kw: [(tmp_path, [], ['x']*50001)])
    with pytest.raises(ValueError, match='缩小'):
        hub.preview(p.media_pool, tmp_path, lambda: False)
    payload = p.to_dict()
    payload['studio_state']['codeClips'] = {'clip': {'path': 'unverified'}}
    with pytest.raises(ValueError, match='旁档'):
        hub.deliver(payload, tmp_path/'p.2byteproj', tmp_path, lambda: False)
