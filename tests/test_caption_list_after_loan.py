"""The caption list after some code borrowed all captions at once, as opening the translation window does."""
import pytest

from tests import translation_layers as walk


@pytest.mark.parametrize('query', ['', 'the'])
def test_the_list_shows_an_edit_made_after_the_window_read_the_captions(tmp_path, monkeypatch, query):
    from PySide6.QtCore import Qt
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        model = page.cue_model
        model.set_query(query)
        assert len(page.project.cues) == 8               # what the translation window does first
        kept = [model.cue_at(row).id for row in range(model.rowCount())]
        assert page.cue_controller.set_text('c2', 'Watch the other side')
        model.refresh_cues({'c2'}, recheck_filter=False)
        row = model.row_for_cue_id('c2')
        assert model.data(model.index(row, 3), Qt.ItemDataRole.DisplayRole) == 'Watch the other side'
        assert [model.cue_at(row).id for row in range(model.rowCount())] == kept


def test_a_long_film_whose_list_is_read_in_pages(tmp_path, monkeypatch):
    """2026-12-26: with hundreds of captions the rows are pages of a published revision. After the translation window
    had borrowed the captions, every refresh of the list ended in an error and the old words stayed."""
    lines = {f'c{n}': f'This is the sentence number {chr(97 + n // 26)}{chr(97 + n % 26)}' for n in range(300)}
    path = walk.film(tmp_path, lines)
    with walk.opened(path, monkeypatch) as page:
        walk.window(page, 'pending')
        walk.closed(page)
        for cue_id in ('c4', 'c150', 'c299'):
            assert page.cue_controller.set_text(cue_id, f'Another sentence for {cue_id}')
            walk.pump(.2)
        shown = walk.on_screen(page)
        assert [shown[key]['text'] for key in ('c4', 'c150', 'c299')] == [f'Another sentence for {key}' for key in ('c4', 'c150', 'c299')]
        assert len(shown) == 300 and shown['c5']['text'] == lines['c5']
