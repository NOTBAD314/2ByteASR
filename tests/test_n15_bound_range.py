"""The very first I/O edit belongs to the writer as well as the working copy."""
from tests.studio_layers import studio, still_the_writers
from twobyteasr.projects.project_range import set_range, range_points


def test_first_range_owns_one_history_step(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        old = range_points(page.project)
        start = page.undo_stack.index()
        set_range(page.project, 0, 800)
        assert page.undo_stack.index() == start + 1
        assert range_points(page.project) == (0, 800)
        still_the_writers(page)
        page.undo_stack.undo()
        assert range_points(page.project) == old
        still_the_writers(page)
        page.undo_stack.redo()
        assert range_points(page.project) == (0, 800)
