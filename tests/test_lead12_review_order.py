"""Hidden captions keep their full chronological position during filtered review."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.projects.studio_revisions import RenderCueDTO
from twobyteasr.studio.published_caption_edit import TableRows
from twobyteasr.studio.studio_cue_table import CueTableModel
from twobyteasr.timeline.caption_interval_tree import CaptionTree


@pytest.mark.parametrize('view', ['published', 'materialized'])
@pytest.mark.parametrize('end,identity,expected', [
    (1200, 'h', ('a', 'c')),
    (1300, 'h', ('c', 'k')),
    (1300, 'z', ('k', 'e')),
    (1350, 'h', ('k', 'e')),
])
def test_filtered_rank_uses_time_end_and_id(view, end, identity, expected, monkeypatch):
    app = QApplication.instance() or QApplication([])
    model = CueTableModel()
    visible = [StudioCue('a', 500, 800, 'find'),
               StudioCue('c', 1000, 1300, 'find'),
               StudioCue('k', 1000, 1300, 'find'),
               StudioCue('e', 2000, 2200, 'find')]
    hidden = StudioCue(identity, 1000, end, 'hidden')
    model.project = SimpleNamespace()
    model.query = 'find'
    model._cue_row_lookup = {cue.id: i for i, cue in enumerate(visible)}
    if view == 'published':
        model._filtered_root = SimpleNamespace()
        model._view_cues = TableRows(CaptionTree.capture(RenderCueDTO.capture(c) for c in visible))
        model._rows = range(len(visible))
    else:
        from twobyteasr.projects import unified_document
        monkeypatch.setattr(unified_document, 'attached', lambda project: True)
        model._view_cues = [hidden, *visible]
        model._rows = [1, 2, 3, 4]
    assert tuple(model.review_neighbor(hidden, d).id for d in (-1, 1)) == expected
    assert model.review_neighbor(visible[1], 1).id == 'k'
    assert app is not None


def test_unbound_rows_keep_equal_start_input_order():
    app = QApplication.instance() or QApplication([])
    model = CueTableModel()
    rows = [StudioCue('z', 1000, 1600, 'find'), StudioCue('m', 1000, 1400, 'hidden'),
            StudioCue('a', 1000, 1200, 'find')]
    model._view_cues = rows
    model._rows = [0, 2]
    model._cue_row_lookup = {'z': 0, 'a': 1}
    assert tuple(model.review_neighbor(rows[1], d).id for d in (-1, 1)) == ('z', 'a')
    assert app is not None
