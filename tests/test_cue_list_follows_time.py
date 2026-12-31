"""The list of captions follows the timeline: a caption moved past another one takes its new place, with what was chosen."""
from PySide6.QtCore import Qt
import pytest

from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command

from tests import translation_layers as walk


def listed(page):
    model = page.cue_model
    return [model.data(model.index(row, 0), Qt.ItemDataRole.UserRole) for row in range(model.rowCount())]


def by_time(page):
    # The unified timeline breaks ties at 0 ms by end time then ID.
    # A negative offset can clamp a moved row to the first row's start.
    from twobyteasr.projects.unified_document import attached
    if attached(page.project) is None:
        return [cue.id for cue in sorted(page.project.cues, key=lambda cue: cue.start_ms)]
    return [cue.id for cue in sorted(page.project.cues, key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))]


@pytest.mark.parametrize('some,by', [(['c4'], -2600), (['c2', 'c4'], -2600), (['c1'], 3000), (['c0', 'c1', 'c2'], 3000), (['c1'], 200)])
def test_moved_past_its_neighbours(tmp_path, monkeypatch, some, by):
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        walk.pump(.4)
        page.cue_table.selectRow(page.cue_model.row_for_cue_id('c5'))
        page.undo_stack.push(set_cues_timing_offset_command(page.project, some, by))
        walk.pump(.2)
        assert listed(page) == by_time(page)
        assert [listed(page).index(key) for key in some] == [page.cue_model.row_for_cue_id(key) for key in some]
        chosen = {page.cue_model.data(index, Qt.ItemDataRole.UserRole) for index in page.cue_table.selectionModel().selectedIndexes()}
        assert chosen == {'c5'}
        for step in ('undo', 'redo'):
            getattr(page.undo_stack, step)()
            walk.pump(.2)
            assert listed(page) == by_time(page), step
