"""The term library is in its final state from the first frame the user sees (2026-12-21).

User: the term library has the same problem as the workshop - what is there on entering differs
from what is there once loaded, with numbers changing in between.
"""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

import subtitle_core as legacy
from tests.first_paint_window import Frames, changed, close, main_window, prepare, spin, write_terms
from twobyteasr.app import idle_prepare

UNFINISHED = ('正在统计', '正在准备术语', '加载中', '…')


@pytest.fixture(scope='module')
def home():
    QApplication.instance() or QApplication([])
    # More than 96 KB of terms in the file: its libraries are read through an index made on a thread.
    write_terms({'空洞骑士': 900, '双人成行': 120, '动物森友会': 35})
    previous = legacy.RUNTIME_SETTINGS.get('glossary')
    legacy.RUNTIME_SETTINGS['glossary'] = {'enabled_glossary_ids': [legacy.runtime_game_identity('空洞骑士')]}
    window = main_window()
    window.terms.setChecked(True)
    yield SimpleNamespace(window=window, page=window.term_library_page)
    close(window)
    legacy.RUNTIME_SETTINGS['glossary'] = previous


def _unfinished(frames):
    """Counters that say they are not ready yet (a button like 「批量映射…」 is not one)."""
    return sorted({value for frame in frames for name, value, _rect in frame.values()
                   if name.startswith('QLabel#') and (value == '…' or value.startswith(UNFINISHED[:3]))})


def test_visit_before_the_preparation_shows_the_page_once_complete(home, monkeypatch):
    frames = Frames(monkeypatch).visit(home.page, home.window._manage_terms, 5)
    library = home.page.library
    assert library is not None and library.isVisible()
    complete = [frame for frame in frames if any(name.endswith('#termGameList') for name, _v, _r in frame.values())]
    assert complete and _unfinished(complete) == []
    assert [item for item in changed(complete) if 'pageCrossfade' not in item[0]] == []


@pytest.mark.parametrize('indexed', [True, False])
def test_first_visit_moves_and_changes_nothing(home, monkeypatch, indexed):
    """A window whose page was prepared while Home was shown. Without an index more than 1000
    cards are grouped on a thread."""
    if not indexed:
        from twobyteasr.glossary.main_ui_glossary import TermLibraryDialog
        monkeypatch.setattr(TermLibraryDialog, '_index_spec', lambda *_args: None)
    window = main_window()
    window.terms.setChecked(True)
    try:
        prepare(idle_prepare._term_library_steps(window))
        frames = Frames(monkeypatch).visit(window.term_library_page, window._manage_terms)
        assert window.term_library_page.library._term_model.rowCount() > 1000
        assert _unfinished(frames) == []
        assert changed(frames) == []
    finally:
        close(window)


@pytest.mark.parametrize('still', [False, True])
def test_another_library_replaces_the_old_one_once(home, monkeypatch, still):
    from twobyteasr.design import motion_tokens, ui_motion
    monkeypatch.setattr(motion_tokens, 'PAGE_SETTLE_LIMIT_MS', 5000)    # recording each paint is slow
    monkeypatch.setattr(ui_motion, 'reduced_motion', lambda: still)
    library = home.page.library
    seen = Frames(monkeypatch)
    rows = range(library.game_list.count())
    # Every library's index is made on its first showing: half of them per case.
    for row in [row for row in rows if row % 2 == still and row != library.game_list.currentRow()]:
        frames = seen.visit(home.page, lambda: library.game_list.setCurrentRow(row), 1.2)
        assert _unfinished(frames) == [], row
        # An empty list is only ever under the picture of the cards that were there before.
        for frame in frames:
            names = {name: value for name, value, _rect in frame.values()}
            assert names['TermCardView#termCardView'] != '0 rows' or 'PageCrossfade#pageCrossfade' in names, row


def test_coming_back_after_another_library_moves_nothing(home, monkeypatch):
    home.window._return_to_settings()
    spin(.8)
    frames = Frames(monkeypatch).visit(home.page, home.window._manage_terms)
    assert changed(frames) == []


def _apart(row, widgets):
    """The rectangles of ``widgets`` seen from ``row``, left to right, none on another."""
    places = [QRect(widget.mapTo(row, widget.rect().topLeft()), widget.size()) for widget in widgets if widget.isVisible()]
    assert all(left.right() < right.left() for left, right in zip(places, places[1:])), places
    assert places[-1].right() < row.width()
    return places


@pytest.mark.parametrize('size', [(1440, 900), (1280, 760), (1100, 760)])
def test_nothing_lies_on_its_neighbour_and_names_keep_one_line(home, size):
    window, library = home.window, home.page.library
    window.resize(*size)
    spin(.6)
    card = library.library_card
    _apart(card, [library.selected_title, library.selected_stats, library.use_game, library.share_button,
                  library.more_button])
    _apart(card, [library.wall_title, library.search, library.filter_button, library.language_button])
    _apart(card, [library.word_box.field, library.word_box.remember_button])
    for index in range(library.game_list.count()):
        row = library.game_list.itemWidget(library.game_list.item(index))
        row.set_in_use(True)
        spin(.01)
        _apart(row, [row.name_label, row.count_label])
        assert row.name_label.height() >= row.name_label.sizeHint().height()
        assert '\n' not in row.name_label.text()
