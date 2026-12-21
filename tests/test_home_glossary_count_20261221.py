"""Home and the term library write the same number for one library (2026-12-21).

Home said 词库是空的 for 明日方舟 while the term library said 453: it counted only the words the user had
confirmed, not those that came with the program.
"""
import json
import os
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt

import subtitle_core as legacy
from tests.first_paint_window import close, main_window, prepare, spin
from twobyteasr.app import idle_prepare
from twobyteasr.i18n import tr

ARKNIGHTS, LARGE, EMPTY = '明日方舟', '空洞骑士', '空白的一本'


def _mapping(source, target):
    return {'from': source, 'to': target, 'category': '角色', 'confirmed': True, 'origin': '手动', 'updated': '2026-08-13'}


@pytest.fixture
def window():
    games = {
        ARKNIGHTS: [_mapping('阿米亚', '阿米娅'), _mapping('阿咪娅', '阿米娅'), _mapping('自己加的词', '自己加的词')],
        LARGE: [_mapping(f'{LARGE}{i}號', f'{LARGE}{i}号') for i in range(900)],      # read through an index
        EMPTY: [],
    }
    path = Path(legacy.LEARNED_TERMS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'schema': 1, 'games': {
        legacy.runtime_game_identity(name): dict(game=name, content_type='game', mappings=rows)
        for name, rows in games.items()}}, ensure_ascii=False), 'utf8')
    previous = legacy.RUNTIME_SETTINGS.get('glossary')
    legacy.RUNTIME_SETTINGS['glossary'] = {'enabled_glossary_ids': [
        legacy.runtime_game_identity(name) for name in (ARKNIGHTS, LARGE, EMPTY)]}
    shown = main_window()
    shown.terms.setChecked(True)
    try:
        yield shown
    finally:
        close(shown)
        legacy.RUNTIME_SETTINGS['glossary'] = previous


def _home(window):
    """{library: what its tile says}, once every tile on Home has its number."""
    tiles = [tile for tile in window.home_content.tiles.tiles if tile.entry is not None]
    assert spin(5, lambda: all(tile.entry.count is not None for tile in tiles))
    return {tile.entry.identity: tile.note for tile in tiles}


def _library_page(window):
    """{library: the number beside its name on the term library page}"""
    if window.term_library_page.library is None:
        prepare(idle_prepare._term_library_steps(window))
    page = window.term_library_page.library
    rows = {str(page.game_list.item(i).data(Qt.ItemDataRole.UserRole + 1)): page.game_list.itemWidget(page.game_list.item(i))
            for i in range(page.game_list.count())}
    assert all(row.count_label.text().isdigit() for row in rows.values())
    return {identity: int(row.count_label.text()) for identity, row in rows.items()}


def _note(count):
    return str(tr('词库 {count} 条', count=count) if count else tr('词库是空的'))


def test_home_writes_the_number_the_term_library_writes(window):
    home, library = _home(window), _library_page(window)
    assert {ARKNIGHTS, LARGE, EMPTY} <= set(home)
    assert library[ARKNIGHTS] > 400 and library[LARGE] == 900 and library[EMPTY] == 0
    assert home == {identity: _note(library[identity]) for identity in home}


def test_a_reference_word_put_away_leaves_the_number_on_home(window):
    before, page = _home(window), _library_page(window)
    assert legacy.set_reference_terms_hidden(ARKNIGHTS, ['能天使'], True) == 1
    window.term_library_page.library._notify_library_changed()
    assert spin(5, lambda: _home(window)[ARKNIGHTS] == _note(page[ARKNIGHTS] - 1)), _home(window)[ARKNIGHTS]
    assert {k: v for k, v in _home(window).items() if k != ARKNIGHTS} == {k: v for k, v in before.items() if k != ARKNIGHTS}


def test_counting_at_start_up_does_not_wait_for_the_recognition_modules(window):
    """Home stands before ``subtitle_core`` is imported; asking its start-up object for anything else
    imports it on the window's thread."""
    from twobyteasr.app.recognition_entry import RecognitionEntry
    from twobyteasr.glossary.library_words import words_in_library
    entry = RecognitionEntry(Path(legacy.SCRIPT_DIR), 'python', 'test')
    rows = entry.legacy.glossary_catalog()
    counted = {row['id']: words_in_library(entry.legacy, row['name'], row['id'], page_built=False) for row in rows}
    assert entry.modules is None
    assert counted == _library_page(window)


def test_a_word_the_user_takes_out_leaves_the_number_on_home(window):
    """Words confirmed in the program's own lists move into the user's file when the page is built."""
    before, shown = _home(window), _library_page(window)
    name = '洛克王国：世界'
    identity = legacy.runtime_game_identity(name)
    assert before[identity] == _note(shown[identity])
    moved = legacy.learned_mappings_for_game(name)
    assert moved and legacy.delete_learned_mappings(name, [(row['from'], row['to']) for row in moved])
    page = window.term_library_page.library
    page._notify_library_changed()
    stats = page._library_stats(name, identity)
    left = stats['confirmed'] + stats['reference']
    assert 1000 < left < shown[identity]
    assert spin(5, lambda: _home(window)[identity] == _note(left)), _home(window)[identity]


def test_a_word_written_in_the_library_page_is_on_home(window):
    name = '明日方舟'
    identity = legacy.runtime_game_identity(name)
    before = _library_page(window)[identity]
    page = window.term_library_page.library
    page.game_list.setCurrentItem(next(
        row for row in map(page.game_list.item, range(page.game_list.count()))
        if row.data(Qt.ItemDataRole.UserRole + 1) == identity))
    assert spin(5, lambda: page._library_key(page.state['game']) == identity)
    page.word_box.take_text('只在测试里的词（只在测试离的词）')
    assert spin(5, lambda: len(page.word_box.found.words) == 1)
    page.word_box.remember_button.click()
    assert spin(8, lambda: _home(window)[identity] == _note(before + 1)), _home(window)[identity]
    assert _library_page(window)[identity] == before + 1
