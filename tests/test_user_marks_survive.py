"""2026-12-25: what the user added by hand outlives the index, a locked file and an older or newer version."""
import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def vault(tmp_path):
    from twobyteasr.studio.local_asset_vault import AssetVault
    root = tmp_path / 'assets'
    (root / 'whoosh').mkdir(parents=True)
    for n in range(4):
        (root / 'whoosh' / f's{n}.wav').write_bytes(b'x' * (100 + n))
        os.utime(root / 'whoosh' / f's{n}.wav', ns=(10 ** 18 + n, 10 ** 18 + n))
    (root / 'plain.wav').write_bytes(b'y')
    vault = AssetVault(tmp_path / 'vault.sqlite3')
    vault.mount(root)
    for row in vault.browse():
        if row['name'].startswith('s'):
            vault.edit(row['id'], tags=['转场', row['name']], favorite=True)
    return vault, root


def marked(vault):
    return {Path(r['path']).name: (r['favorite'], tuple(r['tags'])) for r in vault.browse() if r['favorite'] or r['tags']}


def test_a_renamed_folder_keeps_its_stars_and_tags(vault):
    vault, root = vault
    before = marked(vault)
    assert len(before) == 4
    (root / 'whoosh').rename(root / '转场音效')
    vault.sync(root)
    assert marked(vault) == before and all('转场音效' in r['path'] for r in vault.browse(favorite=True))
    assert [r['name'] for r in vault.search('转场', favorite=True)]                        # and they are found by their tags
    (root / '转场音效' / 's1.wav').rename(root / 's1 新名字.wav')
    vault.sync(root), vault.sync(root / '转场音效')
    assert len(marked(vault)) == 4 and marked(vault)['s1 新名字.wav'] == before['s1.wav']


def test_a_file_saved_anew_a_drive_away_and_a_folder_taken_out_and_back(vault):
    vault, root = vault
    before = marked(vault)
    (root / 'whoosh' / 's0.wav').unlink()
    vault.sync(root / 'whoosh')
    assert len(marked(vault)) == 3
    (root / 'whoosh' / 's0.wav').write_bytes(b'another sound')
    vault.sync(root / 'whoosh')
    assert marked(vault) == before
    away = root.with_name('away')
    (root / 'whoosh').rename(away)
    vault.sync(root)
    assert not marked(vault)
    away.rename(root / 'whoosh')
    vault.sync(root)
    assert marked(vault) == before
    vault.unmount(root)
    assert not vault.browse()
    vault.mount(root)
    assert marked(vault) == before


def test_marks_taken_off_by_the_user_do_not_come_back(vault):
    vault, root = vault
    for row in vault.browse():
        vault.edit(row['id'], tags=[], favorite=False)
    (root / 'whoosh').rename(root / 'other')
    vault.sync(root)
    assert not marked(vault)


def test_shortcuts_read_while_the_settings_are_held_are_the_users(tmp_path, monkeypatch):
    from twobyteasr.studio import shortcut_registry as module
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'shortcuts': {'play_pause': 'Ctrl+Alt+P'}}), 'utf-8')
    monkeypatch.setattr(module, 'settings_path', lambda: path)
    assert module.read_stored() == {'play_pause': 'Ctrl+Alt+P'}
    real = Path.read_bytes
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', lambda self: (_ for _ in ()).throw(PermissionError(13, 'held')) if self == path else real(self))
        patch.setattr('time.sleep', lambda _s: None)
        assert module.read_stored() == {'play_pause': 'Ctrl+Alt+P'}


def test_a_motion_of_a_newer_version_is_written_back(tmp_path):
    from twobyteasr.caption_style.motion_library import SYSTEM_MOTIONS, MotionPreset, MotionPresetStore
    store = MotionPresetStore(tmp_path)
    store.upsert(MotionPreset('mine', '我的', next(iter(SYSTEM_MOTIONS.values())).motion, system=False))
    payload = json.loads(store.path.read_text('utf-8'))
    later = {'id': 'later', 'name': '新版的', 'motion': {}, 'preview_effect_id': 'an effect this version does not have'}
    payload['presets'].append(later)
    store.path.write_text(json.dumps(payload), 'utf-8')
    assert set(store.load_user()) == {'mine'}
    store.rename('mine', '改过名')
    assert later in json.loads(store.path.read_text('utf-8'))['presets']
    store.delete('mine')
    assert [row['id'] for row in json.loads(store.path.read_text('utf-8'))['presets']] == ['later']


def test_the_users_changes_of_a_newer_version_survive_the_start(tmp_path, monkeypatch):
    from twobyteasr.app import user_overlay as module
    monkeypatch.setattr(module, 'root', lambda: tmp_path)
    kind = sorted(module.KINDS)[0]
    module.store_path().write_text(json.dumps(dict(module._empty(), entries=[{'id': 'u1', 'kind': kind}, {'id': 'u2', 'kind': 'from a newer version'}])), 'utf-8')
    module.mark_seen_version('1.3.3')
    after = json.loads(module.store_path().read_text('utf-8'))
    assert [row['id'] for row in after['entries']] == ['u1', 'u2'] and after['last_app_version'] == '1.3.3'


def test_a_damaged_chat_stays_beside_the_new_one(tmp_path, monkeypatch):
    from twobyteasr.app import bunny_memory as module
    monkeypatch.setattr(module, 'store_path', lambda: tmp_path / 'memory.json')
    module.save_chat('film', [('user', '第一句')])
    path = module._chat_path('film')
    path.write_bytes(b'{"items": [["user", "a long ta')
    module.save_chat('film', [('user', '新的')])
    assert module.load_chat('film') == [('user', '新的')]
    aside, = path.parent.glob(path.name + '.damaged-*')
    assert b'a long ta' in aside.read_bytes()


def test_the_own_pictures_of_home_come_back(tmp_path, monkeypatch):
    from twobyteasr.app import home_showcase as module
    monkeypatch.setattr(module, 'folder', lambda: tmp_path)
    (tmp_path / 'own-1.jpg').write_bytes(b'x')
    choice = module.ShowcaseChoice(module.PICTURES, pictures=('own-1.jpg',))
    module.save(choice)
    assert module.load().pictures == ('own-1.jpg',)
    (tmp_path / 'showcase.json').write_bytes(b'')
    assert module.load().pictures == ('own-1.jpg',)
