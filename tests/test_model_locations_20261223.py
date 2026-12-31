"""A start uses the model folders it knows and leaves every other disk alone (2026-12-23).

User: opening takes about ten seconds. Every start looked for old model folders on every disk, on the
window's thread and before Home; one sleeping or unplugged disk was enough. The disks here are
folders: DriveD is ``d:`` and so on, and everything else is ``c:``.
"""
import json
import os
import time
from pathlib import Path

import pytest

from twobyteasr import runtime_paths as rp
from twobyteasr.local_models import model_locations as ml


class Disks:
    def __init__(self, root, monkeypatch):
        self.root, self.letters, self.sleeping, self.listed = root, {'c'}, {}, []
        real_drive = ml.drive_of
        monkeypatch.setattr(ml, 'drive_of', lambda path: self.letter(path) + ':' if real_drive(path) else '')
        monkeypatch.setattr(ml, 'letters_present', lambda: frozenset(f'{name}:' for name in self.letters))
        monkeypatch.setattr(rp, '_iter_local_drive_roots', self.drives)
        for name in ('is_dir', 'resolve', 'exists', 'mkdir'):
            real = getattr(Path, name)

            def slow(path, *args, _real=real, **kwargs):
                self.wait(path)
                return _real(path, *args, **kwargs)
            monkeypatch.setattr(Path, name, slow)
        for owner, name in ((os, 'scandir'), (os.path, 'isdir'), (os, 'stat')):
            real = getattr(owner, name)

            def slow(path='.', *args, _real=real, **kwargs):
                self.wait(path)
                return _real(path, *args, **kwargs)
            monkeypatch.setattr(owner, name, slow)

    def letter(self, path):
        for part in Path(os.path.abspath(str(path))).parts:
            if part.startswith('Drive') and len(part) == 6:
                return part[-1].lower()
        return 'c'

    def wait(self, path):
        if isinstance(path, (str, Path)):
            awake = self.sleeping.get(self.letter(path))
            if awake is not None:
                time.sleep(max(0, awake - time.monotonic()))

    def drives(self, *, check=True):
        self.listed.append(check)
        return [self.root / f'Drive{name.upper()}' for name in sorted(self.letters - {'c'})]

    def models(self, letter, *parts):
        folder = self.root.joinpath(f'Drive{letter.upper()}', *parts)
        (folder / 'MOSS-Transcribe-Diarize').mkdir(parents=True)
        (folder / 'MOSS-Transcribe-Diarize' / 'a.bin').write_bytes(b'weights')
        self.letters.add(letter)
        return folder


@pytest.fixture
def disks(tmp_path, monkeypatch):
    for name in ('TWOBYTEASR_TEST_ROOT', rp.MODEL_ROOT_ENV, rp.RUNTIME_ROOT_ENV, rp.INSTALL_ROOT_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv(rp.USER_DATA_ENV, str(tmp_path / 'local' / '2ByteASR'))
    install = tmp_path / 'Program' / '2ByteASR'
    install.mkdir(parents=True)
    (install / 'dependencies.lock.json').write_text(json.dumps(dict(schema_version=1, models=dict(
        moss=dict(path='models/MOSS-Transcribe-Diarize', required_files=['a.bin'])))), 'utf-8')
    rp.reset_runtime_paths()
    yield Disks(tmp_path, monkeypatch)
    rp.reset_runtime_paths()


def registered(root, *, source='user_selected', earlier=()):
    data = rp.user_data_root()
    data.mkdir(parents=True, exist_ok=True)
    (data / rp.RUNTIME_PATHS_FILENAME).write_text(json.dumps(dict(
        schema_version=1, model_root=str(root), model_root_source=source,
        discovered_model_roots=[str(path) for path in earlier])), 'utf-8')


def start(tmp_path):
    """A new process: nothing is remembered but the files. Returns the paths and the seconds."""
    os.environ.pop(rp.MODEL_ROOT_ENV, None)
    rp.reset_runtime_paths()
    began = time.monotonic()
    paths = rp.bootstrap_runtime_paths(install_root=tmp_path / 'Program' / '2ByteASR', persist=True, defer=True)
    rp.resolve_model_dir('MOSS-Transcribe-Diarize')
    return paths, time.monotonic() - began


def test_a_normal_start_lists_no_disk_and_finds_the_known_models(disks, tmp_path):
    known = disks.models('e', 'Backup', 'Weights')
    own = tmp_path / 'Program' / '2ByteASR' / 'models'
    own.mkdir()
    registered(own)
    ml.save(rp.user_data_root(), [known], {'c:', 'e:'})
    start(tmp_path)
    assert disks.listed == [], 'no search over the disks'
    assert rp.resolve_model_dir('MOSS-Transcribe-Diarize') == known / 'MOSS-Transcribe-Diarize'
    assert rp.confirm_model_locations() == dict(state='here', changed=False, notice='', searched=[])


def test_a_sleeping_disk_does_not_hold_the_start_and_its_models_come_back(disks, tmp_path):
    root = disks.models('d', 'Models')
    registered(root)
    ml.save(rp.user_data_root(), [], {'c:', 'd:'})
    disks.sleeping['d'] = time.monotonic() + 1.6
    paths, took = start(tmp_path)
    assert took < 0.9, 'the window waited for the disk'
    assert rp.model_root_state() == 'waiting'
    assert paths.model_root == root, 'the registered folder is kept'
    result = rp.confirm_model_locations()
    assert (result['state'], result['changed'], rp.model_root_state()) == ('here', True, '')
    assert rp.resolve_model_dir('MOSS-Transcribe-Diarize') == root / 'MOSS-Transcribe-Diarize'


def test_an_unplugged_disk_lets_home_open_and_wakes_no_other(disks, tmp_path):
    disks.models('e', 'Films')
    gone = tmp_path / 'DriveD' / 'MyModels'
    registered(gone)
    ml.save(rp.user_data_root(), [], {'c:', 'd:', 'e:'})
    disks.sleeping['e'] = time.monotonic() + 30
    paths, took = start(tmp_path)
    assert took < 0.9 and rp.model_root_state() == 'missing' and paths.model_root == gone
    began = time.monotonic()
    result = rp.confirm_model_locations()
    assert time.monotonic() - began < 2, 'a sleeping disk that was searched before is left alone'
    assert result['state'] == 'missing' and str(gone) in result['notice']
    assert not gone.exists(), 'no empty folder in its place'
    # The place for models stays the registered one; nothing is quietly downloaded somewhere else.
    assert rp.resolve_model_dir('MOSS-Transcribe-Diarize') == gone / 'MOSS-Transcribe-Diarize'
    disks.models('d', 'MyModels')
    assert rp.confirm_model_locations()['state'] == 'here'


def test_the_same_disk_under_another_letter_is_found_again(disks, tmp_path):
    # (Any path is looked for under the new letter; these letters are folders, so a usual one is used.)
    registered(tmp_path / 'DriveD' / '2ByteASR' / 'models')
    ml.save(rp.user_data_root(), [], {'c:', 'd:'})
    moved = disks.models('f', '2ByteASR', 'models')
    start(tmp_path)
    result = rp.confirm_model_locations()
    assert rp.get_runtime_paths().model_root == moved.resolve() and '自动找回' in result['notice']
    assert 'f:' in ml.load(rp.user_data_root())['drives']


def test_first_start_after_the_update_finds_old_models_after_home(disks, tmp_path):
    own = tmp_path / 'Program' / '2ByteASR' / 'models'
    own.mkdir()
    old = disks.models('e', '2ByteASR', 'models')
    away = tmp_path / 'DriveG' / 'Old' / 'models'
    # What the old versions wrote: every place they had looked at.
    registered(own, earlier=[own, old, tmp_path / 'DriveE' / 'Models', away])
    disks.sleeping['e'] = time.monotonic() + 1.4
    _paths, took = start(tmp_path)
    assert took < 0.9
    result = rp.confirm_model_locations()
    assert result['changed'] and result['searched'] == ['e:']
    assert rp.resolve_model_dir('MOSS-Transcribe-Diarize') == old / 'MOSS-Transcribe-Diarize'
    assert ml.load(rp.user_data_root())['roots'] == [old, away], 'places that were never there are gone'
    disks.listed.clear()
    start(tmp_path)
    assert disks.listed == []
    assert rp.resolve_model_dir('MOSS-Transcribe-Diarize') == old / 'MOSS-Transcribe-Diarize'


def test_a_new_install_takes_over_the_models_of_an_old_one(disks, tmp_path):
    old = disks.models('d', '2ByteASR', 'models')
    start(tmp_path)
    assert disks.listed == [], 'not before Home'
    assert rp.confirm_model_locations()['changed']
    assert rp.get_runtime_paths().model_root == old.resolve()


def test_a_damaged_index_is_only_an_unsearched_one(disks, tmp_path):
    own = tmp_path / 'Program' / '2ByteASR' / 'models'
    own.mkdir()
    registered(own)
    found = disks.models('d', '2ByteASR', 'models')
    index = rp.user_data_root() / ml.FILENAME
    for damaged in ('{', '[]', '{"roots": 3, "drives": []}', '{"roots": ["x"], "drives": []}', ''):
        index.write_text(damaged, 'utf-8')
        start(tmp_path)
        rp.confirm_model_locations()
        assert ml.load(rp.user_data_root())['roots'] == [found], damaged


def test_looking_again_finds_moved_folders_and_drops_the_old_place(disks, tmp_path):
    own = tmp_path / 'Program' / '2ByteASR' / 'models'
    own.mkdir()
    registered(own)
    first = disks.models('d', '2ByteASR', 'models')
    start(tmp_path)
    rp.confirm_model_locations()
    (tmp_path / 'DriveE').mkdir()
    disks.letters.add('e')
    os.rename(first, tmp_path / 'DriveE' / 'Models')
    assert rp.search_model_locations(tmp_path / 'Program' / '2ByteASR', rp.user_data_root()) == [tmp_path / 'DriveE' / 'Models']
    assert ml.load(rp.user_data_root())['roots'] == [tmp_path / 'DriveE' / 'Models']
