"""Catalog ordering survives store reloads and unrelated preset mutations."""
import json
import pytest

from twobyteasr.caption_style.style_presets import BUILTIN_PRESETS, StylePresetStore
from twobyteasr.projects.studio_project import SubtitleStyle


def test_order_reload_new_entries_and_metadata_edits(tmp_path):
    store = StylePresetStore(tmp_path)
    store.upsert(SubtitleStyle('z', 'Zulu'), recipe={'name': 'sparse'}, source='ai')
    store.upsert(SubtitleStyle('a', 'Alpha'))
    assert store.move('a', -1)
    order = list(store.all())
    assert order[-2:] == ['a', 'z']
    assert list(StylePresetStore(tmp_path).all()) == order
    store.rename('a', 'Renamed')
    store.set_favorite('a', True)
    store.set_favorite('game', True)
    store.hide_builtin('default')
    assert list(store.all()) == [item for item in order if item != 'default']
    store.restore_builtins()
    assert list(store.all()) == order
    store.upsert(SubtitleStyle('new', 'A new preset'))
    assert list(store.all()) == [*order, 'new']
    store.upsert(SubtitleStyle('a', 'Edited'))
    assert list(store.all()) == [*order, 'new']
    assert store.load_recipes()['z'] == {'name': 'sparse'}
    store.delete('a')
    assert list(StylePresetStore(tmp_path).all()) == [item for item in [*order, 'new'] if item != 'a']


def test_filtered_move_and_invalid_order_preserve_catalog(tmp_path):
    store = StylePresetStore(tmp_path)
    for name in ['first', 'between', 'last']:
        store.upsert(SubtitleStyle(name, name))
    assert store.move('last', -1, within=['first', 'last'])
    assert list(store.all())[-3:] == ['last', 'between', 'first']
    assert not store.move('last', -1, within=['last', 'first'])
    store.set_order(['first', 'first', 'unknown', 'game'])
    assert list(store.all())[:2] == ['first', 'game']
    assert set(store.all()) == {*BUILTIN_PRESETS, 'first', 'between', 'last'}


def test_legacy_picker_order_hidden_slots_and_opaque_fields(tmp_path):
    store = StylePresetStore(tmp_path)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{'id': 'ai-old', 'name': 'Old', 'created_at': '2025'},
            {'id': 'z', 'name': 'Zulu', 'external': [9]},
            {'id': 'ai-new', 'name': 'New', 'created_at': '2026'},
            {'id': 'a', 'name': 'Alpha'}]
    store.path.write_text(json.dumps({'presets': rows, 'extension': 7}), encoding='utf-8')
    original = [*BUILTIN_PRESETS, 'a', 'z', 'ai-new', 'ai-old']
    assert list(store.all()) == original
    store.hide_builtin('game')
    assert store.move('livestream', -1)
    store.restore_builtins()
    expected = original.copy()
    expected[1], expected[3] = expected[3], expected[1]
    assert list(StylePresetStore(tmp_path).all()) == expected
    data = json.loads(store.path.read_bytes())
    assert data['presets'] == rows and data['extension'] == 7


def test_legacy_store_order_and_sparse_fields_are_retained(tmp_path):
    store = StylePresetStore(tmp_path)
    store.path.parent.mkdir(parents=True, exist_ok=True)
    store.path.write_text(json.dumps({'presets': [
        {'id': 'z', 'name': 'Z', 'font_size': 65}, {'id': 'a', 'name': 'A'}],
        'preset_order': ['a', None, ['bad'], 'a', 'missing']}), encoding='utf-8')
    assert list(store.all())[:1] == ['a']
    store.move('z', -1)
    metadata = {'source', 'favorite', 'created_at'}
    assert {k: v for k, v in store.load_patch('z').items() if k not in metadata} == {
        'id': 'z', 'name': 'Z', 'font_size': 65}
    assert {k: v for k, v in store.load_patch('a').items() if k not in metadata} == {'id': 'a', 'name': 'A'}


def test_order_write_failure_preserves_original_file(tmp_path, monkeypatch):
    store = StylePresetStore(tmp_path)
    store.upsert(SubtitleStyle('z', 'Zulu'))
    previous = store.path.read_bytes()
    def disk_full(*_args):
        raise OSError("disk full")
    monkeypatch.setattr('twobyteasr.caption_style.style_presets.os.replace', disk_full)
    with pytest.raises(OSError, match="disk full"):
        store.move('z', -1)
    assert store.path.read_bytes() == previous
