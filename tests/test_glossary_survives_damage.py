"""2026-12-24: a damaged glossary file no longer costs the user's words.

Opening the program was enough: the idle preparation read the damaged file as an empty glossary and saved that.
"""
import json
from pathlib import Path

import pytest

import subtitle_core as core
from twobyteasr.storage import kept_copy

KEPT = []
BROKEN = [b'', b'\0' * 4096, None]          # None: cut in half, as a power failure leaves it
WORDS = {'schema': 2, 'games': {'mygame': {'game': '我的游戏', 'mappings': [
    {'from': f'错字{i}', 'to': f'词{i}', 'confirmed': True, 'provenance': 'user_confirmed'} for i in range(40)]}}}
PROFILES = {'自带游戏': {'identity': 'builtin', 'terms': [
    {'canonical': '旧词', 'aliases': ['旧错字'], 'sources': ['user_verified']}]}}


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / 'learned_game_terms.json'
    monkeypatch.setattr(core, 'LEARNED_TERMS_PATH', str(path))
    path.write_text(json.dumps(WORDS, ensure_ascii=False), 'utf-8')
    return path


def damage(path, broken):
    raw = path.read_bytes()[:len(path.read_bytes()) // 2] if broken is None else broken
    path.write_bytes(raw)
    return raw


def changes(monkeypatch):
    """Everything that used to save an empty glossary over a file it could not read."""
    monkeypatch.setattr(core, 'load_game_profiles', lambda: PROFILES)
    monkeypatch.setattr('twobyteasr.glossary.catalog_metadata.user_confirmed_term', lambda term: True)
    monkeypatch.setattr('twobyteasr.glossary.catalog_metadata.unmoved_user_rows', lambda profile, rows: [{'from': '旧错字', 'to': '旧词'}])
    return {
        'start': core.migrate_user_verified_profile_terms,
        'hide a library': lambda: core.hide_runtime_game_profile('自带游戏'),
        'bring a library back': lambda: core.unhide_runtime_game_profile('自带游戏'),
        'hide a word': lambda: core.set_reference_terms_hidden('我的游戏', ['词'], True),
    }


@pytest.mark.parametrize('broken', BROKEN, ids=['empty', 'zeros', 'cut'])
@pytest.mark.parametrize('what', ['start', 'hide a library', 'bring a library back', 'hide a word'])
def test_nothing_is_saved_over_a_file_nobody_could_read(path, monkeypatch, what, broken):
    raw = damage(path, broken)
    with pytest.raises((OSError, ValueError)):
        changes(monkeypatch)[what]()
    assert path.read_bytes() == raw


@pytest.mark.parametrize('broken', BROKEN, ids=['empty', 'zeros', 'cut'])
def test_the_spare_copy_puts_every_word_back(path, broken):
    assert core.load_learned_term_payload() == WORDS         # the first reading keeps a copy
    raw = damage(path, broken)
    assert core.load_learned_term_payload() == WORDS
    assert json.loads(path.read_text('utf-8')) == WORDS
    aside, = path.parent.glob(path.name + '.damaged-*')
    assert aside.read_bytes() == raw
    core.add_learned_mapping('我的游戏', '新错字', '新词')
    assert core.load_learned_term_payload()['games']['mygame']['mappings'].__len__() == 41


def test_the_copy_follows_what_is_saved(path):
    core.load_learned_term_payload()
    core.add_learned_mapping('我的游戏', '新错字', '新词')
    core.load_learned_term_payload()
    assert '新词' in kept_copy.good_path(path).read_text('utf-8')


def test_the_first_home_shows_the_words_of_the_copy(path):
    from twobyteasr.app.recognition_entry import _learned
    core.load_learned_term_payload()
    damage(path, None)
    assert _learned(str(path)) == WORDS
    kept_copy.forget(path)
    assert _learned(str(path)) == {}


def test_a_glossary_that_vanished_comes_back_before_anything_is_saved(path):
    """2026-12-25: the copy lay beside it, was not used, and the next word replaced it."""
    core.load_learned_term_payload()
    path.unlink()
    with pytest.raises(OSError, match='再保存一次'):
        core.add_learned_mapping('我的游戏', '新错字', '新词')
    core.add_learned_mapping('我的游戏', '新错字', '新词')
    assert len(core.load_learned_term_payload()['games']['mygame']['mappings']) == 41
    path.unlink()
    assert len(core.load_learned_term_payload()['games']['mygame']['mappings']) == 41
    assert kept_copy.take_notice(path) == (None, True)


@pytest.mark.parametrize('copy', [True, False])
def test_the_window_repairs_it_or_makes_room_and_says_so(path, copy, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.app import settings_recovery_notice as notice
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local' / '2ByteASR'))
    app = QApplication.instance() or QApplication([])
    if copy:
        core.load_learned_term_payload()
    raw = damage(path, None)
    said = []
    class Window(QWidget):
        legacy = SimpleNamespace(LEARNED_TERMS_PATH=str(path))
        def _show_startup_notice(self, text):
            said.append(text)
    owner = Window()
    watcher = notice.watch_settings_recovery(owner)
    QTest.qWait(400)
    aside, = path.parent.glob(path.name + '.damaged-*')
    assert aside.read_bytes() == raw and len(said) == 1 and aside.name in said[0]
    assert said[0].startswith('我的词库的文件坏了，已换回上一次能用的内容' if copy else '我的词库的文件坏了，也没有可用的备份')
    core.add_learned_mapping('我的游戏', '新错字', '新词')     # and the glossary can be written again
    assert len(core.load_learned_term_payload()['games']) == 1
    assert ('词3' in path.read_text('utf-8')) is copy
    KEPT.append((owner, watcher))        # Qt objects of one test must not be collected in the middle of the next


def test_a_file_in_use_is_not_taken_for_a_damaged_one(path, monkeypatch):
    real = Path.read_bytes
    def held(self):
        if self == path:
            raise PermissionError(13, 'sharing violation')
        return real(self)
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', held)
        patch.setattr('time.sleep', lambda _s: None)
        from twobyteasr.app.settings_recovery_notice import _repair_glossary
        _repair_glossary(path)
        assert core.load_learned_term_payload() == {'schema': 1, 'games': {}}
    assert json.loads(path.read_text('utf-8')) == WORDS and not list(path.parent.glob('*.damaged-*'))
