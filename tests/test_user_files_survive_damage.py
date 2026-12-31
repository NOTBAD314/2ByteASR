"""2026-12-12: a damaged settings, key or preset file no longer costs what was in it.

Every store answered 「unreadable」 with its defaults and the next save wrote those over the only
file. Written against the stores themselves, so the same tests run on the code before the change.
"""
import json
import os
from pathlib import Path

import pytest

BROKEN = [b'', b'\0' * 4096, b'{"presets": [{"id": "mine"']


def _profiles(root):
    from twobyteasr.recognition.recognition_profiles import ProjectProfileStore
    store = ProjectProfileStore(root / 'profiles.json')
    def put(name):
        store.record_started('', {'recognition_plan': name})
    return store.path, put, lambda: [store.startup_profile().recognition_plan]


def _motions(root):
    from twobyteasr.caption_style.motion_library import SYSTEM_MOTIONS, MotionPreset, MotionPresetStore
    store = MotionPresetStore(root)
    def put(name):
        store.upsert(MotionPreset(name, name, next(iter(SYSTEM_MOTIONS.values())).motion, system=False))
    return store.path, put, lambda: sorted(store.load_user())


def _styles(root):
    from twobyteasr.caption_style.style_presets import StylePresetStore
    from twobyteasr.projects.studio_project import SubtitleStyle
    store = StylePresetStore(root)
    return store.path, lambda name: store.upsert(SubtitleStyle(name, name)), lambda: sorted(store.load_user())


def _exports(root):
    from twobyteasr.exports import export_presets as module
    def put(name):
        module.save_user_presets(module.load_user_presets() + [dict(id=name)])
    return module._user_preset_path(), put, lambda: sorted(row['id'] for row in module.load_user_presets())


def _series(root):
    from twobyteasr.projects.series_store import SeriesStore
    store = SeriesStore(root)
    def put(name):
        store.create(name) if hasattr(store, 'create') else store.save(__import__(
            'twobyteasr.projects.series_store', fromlist=['SeriesRecord']).SeriesRecord(id=name, name=name))
    return store.index_path, put, lambda: sorted(row.name for row in store.list())


def _memory(root):
    from twobyteasr.app import bunny_memory as module
    return module.store_path(), module.add, lambda: sorted(row['text'] for row in module.load())


def _keys(root):
    from twobyteasr.providers import llm_config as module
    def put(name):
        module.save_api_key_for('custom', f'https://{name}.example/v1', 'key-' + name)
    return (module.secrets_path(), put,
            lambda: sorted(key for key in module._read_secrets() if key.startswith('API__') and key.endswith('.example')))


def _curves(root):
    from twobyteasr.studio import keyframe_tools as module
    def put(name):
        module._CACHE.clear()
        module.save_custom_presets([*module.load_custom_presets(), (name, 'linear')])
    def shown():
        module._CACHE.clear()
        return sorted(row[0] for row in module.load_custom_presets())
    return module._preset_path(), put, shown


def _notes(root):
    from twobyteasr.app import film_notes as module
    kind = next(iter(module.BY_KEY))
    return module._path(), lambda name: module.set_kind(kind, name), lambda: sorted(module.load()['films'])


def _cards(root):
    from twobyteasr.caption_style.motion_card_prefs import FAVOURITES_FILE, CardPrefs
    folder = root / 'cards'
    return folder / FAVOURITES_FILE, lambda name: CardPrefs(folder).set_favourite(name), lambda: sorted(CardPrefs(folder).favourites)


def _dictionaries(root):
    from twobyteasr.glossary import official_dictionary as module
    def put(name):
        value = module.load_registry()
        value['dictionaries'][name] = dict(id=name, title=name, game_names=[], languages=[], file=name)
        module._save_registry(value)
    return module._registry_path(), put, lambda: sorted(module.load_registry()['dictionaries'])


def _runtimes(root):
    from twobyteasr.system import runtime_registry as module
    def put(name):
        module._save_registry({**module.load_registry(), name: {'root': name}})
    return module.registry_path(), put, lambda: sorted(module.load_registry())


STORES = [_profiles, _motions, _styles, _exports, _series, _memory, _keys, _curves, _notes, _cards, _dictionaries, _runtimes]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local' / '2ByteASR'))
    for name in ('DASHSCOPE_API_KEY', '2BYTEASR_DASHSCOPE_API_KEY'):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.mark.parametrize('broken', BROKEN, ids=['empty', 'zeros', 'cut'])
@pytest.mark.parametrize('store', STORES, ids=lambda f: f.__name__[1:])
def test_a_damaged_file_comes_back_and_the_next_save_keeps_it(store, broken, root):
    path, put, shown = store(root)
    put('first')
    before = shown()
    assert before
    path.write_bytes(broken)
    assert shown() == before
    assert path.read_bytes() != broken                       # repaired for every other reader too
    aside, = path.parent.glob(path.name + '.damaged-*')
    assert aside.read_bytes() == broken
    path.write_bytes(broken)
    put('second')                                            # the save that used to finish it off
    if store is not _profiles:
        assert set(before) < set(shown())


@pytest.mark.parametrize('store', STORES, ids=lambda f: f.__name__[1:])
def test_without_a_copy_the_damaged_bytes_are_kept_before_anything_is_saved(store, root):
    path, put, shown = store(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b'{"presets": [{"id": "only copy')
    put('new')
    assert shown()
    aside, = path.parent.glob(path.name + '.damaged-*')
    assert aside.read_bytes() == b'{"presets": [{"id": "only copy'


@pytest.mark.parametrize('store', STORES, ids=lambda f: f.__name__[1:])
def test_a_file_held_by_another_program_is_never_written_over(store, root, monkeypatch):
    """Keys were the worst: adding one while a scanner held the file dropped all the others."""
    path, put, shown = store(root)
    put('first')
    before, raw = shown(), path.read_bytes()
    for spare in path.parent.glob(path.name + '.last-good'):
        spare.unlink()
    from twobyteasr.providers import llm_config
    llm_config._DECRYPTED_SECRETS = None
    reads, real = [], Path.read_bytes
    def held(self):
        if self == path and len(reads) < 5:
            reads.append(self)
            raise PermissionError(13, 'sharing violation')
        return real(self)
    text = Path.read_text
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', held)
        patch.setattr(Path, 'read_text', lambda self, *a, **k: held(self).decode('utf-8') if self == path
                      else text(self, *a, **k))
        patch.setattr('time.sleep', lambda _s: None)
        try:
            put('second')
        except (OSError, RuntimeError):
            assert path.read_bytes() == raw
    assert set(before) <= set(shown()) or store is _profiles


@pytest.mark.parametrize('store', STORES, ids=lambda f: f.__name__[1:])
def test_a_file_that_vanished_comes_back_and_the_next_save_keeps_it(store, root):
    path, put, shown = store(root)
    put('first')
    before = shown()
    path.unlink()
    assert shown() == before and path.is_file()
    path.unlink()
    put('second')
    assert store is _profiles or set(before) < set(shown())


@pytest.mark.parametrize('store', STORES, ids=lambda f: f.__name__[1:])
def test_what_was_deleted_on_purpose_stays_deleted(store, root):
    from twobyteasr.storage import kept_copy
    path, put, shown = store(root)
    put('first')
    kept_copy.forget(path)
    assert not list(path.parent.glob(path.name + '*'))
    from twobyteasr.providers import llm_config
    llm_config._DECRYPTED_SECRETS = None
    assert store is _profiles or not shown()


def test_a_shrunken_save_leaves_the_fuller_copy_but_not_of_private_things(root):
    from twobyteasr.storage import kept_copy
    path, full = root / 'a.json', {'rows': [f'number {n}' for n in range(200)]}
    kept_copy.write_json(path, full)
    kept_copy.write_json(path, {})
    for n in range(5):
        kept_copy.write_json(path, {'rows': [n]})
    fuller, = root.glob('a.json.last-good-fuller-*')
    assert json.loads(fuller.read_text('utf-8')) == full
    kept_copy.write_json(path, full, private=True)
    kept_copy.write_json(path, {}, private=True)
    assert not list(root.glob('a.json.last-good-fuller-*'))


def test_the_same_damage_is_kept_once(root):
    from twobyteasr.storage import kept_copy
    path = root / 'a.json'
    for _ in range(4):
        kept_copy.write_json(path, {'a': 1})
        path.write_bytes(b'{"a')
        assert kept_copy.load(path) == {'a': 1}
    assert len(list(root.glob('a.json.damaged-*'))) == 1


def test_defaults_read_from_a_locked_file_are_refused_until_it_was_read(root, monkeypatch):
    """The first save was refused; the second one saved the same defaults over everything."""
    from twobyteasr.storage import kept_copy
    path, real = root / 'a.json', Path.read_bytes
    path.write_text('{"mine": 1}', 'utf-8')
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', lambda self: (_ for _ in ()).throw(PermissionError(13, 'held')) if self == path else real(self))
        patch.setattr('time.sleep', lambda _s: None)
        with pytest.raises(OSError):
            kept_copy.load(path)
    for _ in range(3):
        with pytest.raises(OSError, match='没有保存'):
            kept_copy.write_json(path, {'mine': 0})
    assert json.loads(path.read_text('utf-8')) == {'mine': 1}


def test_recognition_settings_come_back(root):
    from twobyteasr.storage.settings import load_runtime_settings, save_runtime_settings
    settings, path, _ = load_runtime_settings(root)
    settings['processing'] = dict(settings.get('processing') or {})
    key, value = next((k, v) for k, v in settings['switches'].items() if isinstance(v, bool))
    settings['switches'][key] = not value
    save_runtime_settings(settings, root)
    Path(path).write_bytes(b'\0' * 512)
    again, _, warnings = load_runtime_settings(root)
    assert again['switches'][key] is not value and not [w for w in warnings if 'could not be read' in w]


def test_workspace_settings_come_back(root):
    from twobyteasr.storage.studio_settings import update_settings
    path = root / 'settings.json'
    update_settings(path, lambda d: d.update(recent_projects=['a']))
    path.write_bytes(b'\0' * 512)
    update_settings(path, lambda d: d.update(shortcuts={}))
    assert json.loads(path.read_text('utf-8')) == {'recent_projects': ['a'], 'shortcuts': {}}


def test_the_registered_model_folder_comes_back(root):
    from twobyteasr import runtime_paths as rp
    config = rp._config_path(root)
    from twobyteasr.storage import kept_copy
    kept_copy.write_json(config, {'model_root': 'D:/models'})
    config.write_bytes(b'')
    assert rp._read_persisted_payload(root) == {'model_root': 'D:/models'}


def test_one_unreadable_preset_does_not_hide_or_delete_the_others(root):
    path, put, shown = _styles(root)
    put('mine')
    payload = json.loads(path.read_text('utf-8'))
    future = dict(payload['presets'][0], id='future', font_size='from a newer version')
    payload['presets'].append(future)
    path.write_text(json.dumps(payload), 'utf-8')
    assert shown() == ['mine']
    put('another')
    assert shown() == ['another', 'mine']
    assert next(row for row in json.loads(path.read_text('utf-8'))['presets'] if row['id'] == 'future') == future


def test_the_window_says_what_was_replaced(root):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.app.settings_recovery_notice import watch_settings_recovery
    app = QApplication.instance() or QApplication([])
    path, put, shown = _memory(root)
    put('first')
    keys = _keys(root)[0]
    keys.parent.mkdir(parents=True, exist_ok=True)
    keys.write_bytes(b'not encrypted')
    said = []
    class Window(QWidget):
        def _show_startup_notice(self, text):
            said.append(text)
    owner = Window()
    path.write_bytes(b'')
    watcher = watch_settings_recovery(owner)        # repairs what it can before others read it
    QTest.qWait(400)
    assert len(said) == 1 and said[0].startswith('兔白的记忆的文件坏了，已换回上一次能用的内容')
    _keys(root)[1]('mine')
    QTest.qWait(400)
    assert len(said) == 2 and '之前保存的密钥需要重新填写' in said[1]
    watcher.deleteLater()
