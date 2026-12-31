"""The personal collection owns an index, never the files it points to."""
import os
from pathlib import Path
import struct
import wave

import pytest

from twobyteasr.studio.sound_shelf import SoundShelf, checked_path


def pulse(path, offset=100):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as audio:
        audio.setparams((1, 2, 48000, 0, 'NONE', 'synthetic'))
        audio.writeframes(bytes(2 * offset) + struct.pack('<h', 26000) + bytes((9600-offset-1) * 2))
    return path


def test_single_file_does_not_mount_siblings_or_general_vault(tmp_path):
    selected = pulse(tmp_path / 'chosen' / '门铃.wav')
    other = pulse(selected.with_name('旁边.wav'))
    shelf = SoundShelf(tmp_path / 'private.sqlite3')
    assert shelf.index(files=[selected, selected]) == 1
    assert not shelf.roots() and not shelf.directories()
    assert [row['path'] for row in shelf.browse()] == [str(selected)]
    assert not shelf.search(other.stem)
    assert not (tmp_path / 'vault.sqlite3').exists()
    assert shelf.count() == 1


def test_tags_recent_favorite_reopen_and_forget_never_remove_a_file(tmp_path):
    folder = tmp_path / 'sounds'
    a, b = pulse(folder / 'a' / 'Click.wav'), pulse(folder / 'b' / 'Click.wav', 110)
    (folder / 'not-a-sound.txt').write_bytes(b'not media')
    outside = pulse(tmp_path / 'not-chosen.wav')
    before = {p: p.read_bytes() for p in (a, b, outside)}
    db = tmp_path / 'index.sqlite3'
    shelf = SoundShelf(db)
    assert shelf.index(folder=folder) == 2
    assert len(shelf.search('CLICK')) == 2 and not shelf.recent()
    ids = {row['path']: row['id'] for row in shelf.browse()}
    shelf.edit(ids[str(a)], favorite=True, tags=['重音', 'door', '重音'])
    shelf.used(ids[str(b)])
    shelf.used(ids[str(a)])
    again = SoundShelf(db)
    assert [x['path'] for x in again.recent()] == [str(a), str(b)]
    assert [x['path'] for x in again.recent('重音', favorite=True)] == [str(a)]
    assert again.search('DOOR', favorite=True)[0]['tags'] == ['重音', 'door']
    again.forget(ids[str(a)])
    with pytest.raises(ValueError, match='移出'):
        again.require_pick(ids[str(a)], a)
    assert not again.search('重音') and not again.recent(favorite=True)
    assert [x['path'] for x in again.browse()] == [str(b)]
    assert {p: p.read_bytes() for p in before} == before
    again.index(files=[a])
    assert not again.search('door') and not again.browse(favorite=True)


def test_changed_content_or_stale_drag_requires_reselection(tmp_path):
    path = pulse(tmp_path / 'hit.wav')
    db = SoundShelf(tmp_path / 'picked.sqlite3')
    db.index(files=[path])
    [row] = db.browse()
    assert db.require_pick(row['id'], row['path']) == path
    meta = path.stat()
    pulse(path, offset=10)
    os.utime(path, ns=(meta.st_atime_ns, meta.st_mtime_ns))
    with pytest.raises(ValueError, match='改版'):
        db.require_pick(row['id'], path)
    db.index(files=[path])
    assert db.require_pick(row['id'], path) == path
    path.rename(tmp_path / 'moved.wav')
    with pytest.raises(ValueError, match='失联'):
        db.require_pick(row['id'], path)


def test_cancelled_index_has_no_partial_rows_and_bad_input_does_not_expand_scope(tmp_path):
    files = [pulse(tmp_path / f'{i}.wav') for i in range(5)]
    db = SoundShelf(tmp_path / 'picked.sqlite3')
    with pytest.raises(InterruptedError):
        db.index(files=files, stopped=lambda: True)
    with pytest.raises(ValueError):
        db.index(files=files, folder=tmp_path)
    bad = tmp_path / 'no.txt'
    bad.write_bytes(b'text')
    with pytest.raises(ValueError, match='格式'):
        db.index(files=[files[1], bad])
    assert db.count() == 0 and all(p.is_file() for p in files)


@pytest.mark.parametrize('value', [r'\\server\sound\test.wav', 'https://invalid.invalid/x.wav', '../any.wav'])
def test_network_and_relative_paths_are_not_followed(value, monkeypatch):
    monkeypatch.setattr(Path, 'open', lambda *_a, **_kw: pytest.fail('opened a non-local file'))
    with pytest.raises(ValueError):
        checked_path(value)


def test_redirected_folder_is_rejected_before_scanning(tmp_path, monkeypatch):
    from twobyteasr.studio import sound_shelf
    folder = tmp_path / 'redirect'
    folder.mkdir()
    db = SoundShelf(tmp_path / 'picked.sqlite3')
    monkeypatch.setattr(sound_shelf, 'safe_path', lambda *_a: False)
    with pytest.raises(ValueError, match='链接'):
        db.index(folder=folder)
    assert not db.count()
