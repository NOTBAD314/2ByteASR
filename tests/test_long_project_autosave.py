"""Every edit of a long project reaches the caption list and asks for a recovery point, as it does in a short one.

Found by the QA platform on 2026-12-26 (F70): from some sixty captions on the list raised after a move, so nobody planned the recovery point.
"""
import pytest

from tests.layer_parity import SIZE, write_movie
from tests.studio_layers import opened
from tests.test_history_jump_undo import pump, typed


@pytest.mark.parametrize('size', [8, 160])
def test_an_edit_asks_for_a_recovery_point(tmp_path, monkeypatch, size):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    QApplication.instance() or QApplication([])
    movie = write_movie(tmp_path/'film.mkv', frames=250)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 10_000, '', width=SIZE[0], height=SIZE[1]),
                              cues=[StudioCue(f'c{n}', n*60, n*60 + 50, f'word {n}') for n in range(size)])
    project.validate()
    with opened(save_project(project, tmp_path/'p.2byteproj'), monkeypatch) as page:
        def followed():
            pump(.4)
            row = lambda cue: (cue.id, cue.start_ms, cue.text)
            assert [row(page.cue_model.cue_at(n)) for n in range(page.cue_model.rowCount())] == [row(cue) for cue in page.project.cues]
            assert not list(getattr(page.project._studio_state_runtime, 'subscriber_errors', ()))
            assert page._autosave_deadline.dirty_since is not None or page._autosave_worker_running
        page.undo_stack.push(SetCueFieldsCommand(page.project, 'c2', {'start_ms': 125}, 'move'))
        followed()
        typed(page, 'other words', 'c4')
        followed()
        page.undo_stack.undo()
        followed()
