"""Named Studio workspaces are UI state, never project edits."""
import json

import pytest

from twobyteasr.studio.workspace_store import DEFAULT, WorkspaceStore, read_layout


def test_legacy_version_and_builtin_ids_stay_readable(tmp_path):
    path = tmp_path / 'profiles.json'
    path.write_text(json.dumps({'version': 1, 'active': 'user:初稿', 'current': DEFAULT.as_dict(),
                                'saved': [{'name': '初稿', 'layout': DEFAULT.as_dict()}]}), encoding='utf8')
    store = WorkspaceStore(path)
    assert store.current == store.named('user:初稿') == DEFAULT
    assert store.active == 'user:初稿'
    for name in ('default', 'captions', 'edit', 'picture', 'highlights', 'style', 'audio', 'dual'):
        assert store.named(name) is not None
    assert store.named('captions').closed == {'tools'}
    assert store.named('edit').closed == {'list'}
    assert store.named('highlights').tool == 'highlight'
    assert store.named('highlights').clip_tool == 'clips'
    assert store.named('style').tool == 'style'
    assert store.named('audio').timeline > store.named('edit').timeline
    assert store.named('dual').preview == 'second'
    assert store.previous is None


def test_new_fields_validate_individually_and_roundtrip(tmp_path):
    store = WorkspaceStore(tmp_path / 'workspace.json')
    custom = DEFAULT.moved(tool='motion', source='media', preview='window')
    store.current = custom
    store.previous = ('picture', store.named('picture'))
    store.saved['自用'] = custom
    store.active = 'user:自用'
    store.save(wait=True)
    restored = WorkspaceStore(store.path)
    assert restored.previous == store.previous
    assert restored.current == restored.named('user:自用') == custom
    assert read_layout(dict(custom.as_dict(), tool='mask', source=8, preview={})) == DEFAULT


@pytest.mark.parametrize('value', [float('inf'), -float('inf'), 10**400, True, {}, []])
def test_corrupt_geometry_cannot_break_startup(value):
    raw = dict(DEFAULT.as_dict(), timeline=value, widths={'left': value})
    layout = read_layout(raw)
    assert layout == DEFAULT


def test_invalid_previous_does_not_hide_a_valid_layout(tmp_path):
    path = tmp_path / 'test.json'
    path.write_text(json.dumps({'version': 1, 'active': 'missing', 'current': DEFAULT.as_dict(),
                                'previous': {'key': 1, 'layout': None},
                                'saved': [{'name': {}, 'layout': DEFAULT.as_dict()}]}), encoding='utf8')
    loaded = WorkspaceStore(path)
    assert loaded.current == DEFAULT
    assert loaded.previous is None
    assert loaded.active == 'default' and not loaded.saved


def test_preserve_every_damaged_original_and_recover(tmp_path):
    path = tmp_path / 'layout.json'
    for text in ('{', '{"version":52}', '[]'):
        path.write_text(text, encoding='utf8')
        store = WorkspaceStore(path)
        assert store.current is None and store.problem
        assert path.read_text('utf8') == text
        store.current = DEFAULT
        store.save(wait=True)
        assert WorkspaceStore(path).current == DEFAULT
    assert {p.read_text('utf8') for p in tmp_path.glob('layout.unread*.json')} == {'{', '{"version":52}', '[]'}


def test_async_write_failure_retains_prior_bytes_and_next_save_recovers(tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project
    store = WorkspaceStore(tmp_path / 'profiles.json')
    store.current = DEFAULT
    store.save(wait=True)
    prior = store.path.read_bytes()
    with monkeypatch.context() as m:
        def full(*_args, **_kwargs):
            raise OSError('simulated disk full')
        m.setattr(studio_project, '_atomic_json_write', full)
        store.current = store.named('picture')
        store.save(wait=True)
        assert store.write_error and store.path.read_bytes() == prior
    store.save(wait=True)
    assert not store.write_error and WorkspaceStore(store.path).current == store.current


def test_individual_window_validation_and_sizes(tmp_path):
    store = WorkspaceStore(tmp_path / 'windows.json')
    store.current = DEFAULT.moved(floating={'tools': ('副屏', (-1600, 80, 600, 720))})
    store.sizes['edit'] = ({**DEFAULT.widths, 'right': .31}, .56)
    store.save(wait=True)
    loaded = WorkspaceStore(store.path)
    assert loaded.current == store.current and loaded.sizes == store.sizes
    raw = dict(DEFAULT.as_dict(), floating={'fake': {}, 'tools': 'no', 'list': {'bounds': [1, 2, -1, 0]}})
    assert read_layout(raw).floating == {'list': ('', ())}
