"""A jump in the history panel, words typed after it, then undo all the way: the captions come back and the project can be saved.

Found by the QA platform on 2026-12-25 (F44) in the running window; failed before its repair.
"""
import time

import pytest
from PySide6.QtWidgets import QApplication

from tests.studio_layers import opened
from tests.layer_parity import FPS, SIZE, write_movie


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QApplication.processEvents()
        time.sleep(.005)
    return bool(until())


def film(folder):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    QApplication.instance() or QApplication([])
    movie = write_movie(folder/'film.mkv', frames=250)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 10_000, '', width=SIZE[0], height=SIZE[1]),
                              speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')],
                              cues=[StudioCue('one', 0, 900, 'first words'), StudioCue('two', 3000, 4900, 'second words', speaker_id='S01'),
                                    StudioCue('three', 7000, 7900, 'third words')])
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    project.media_pool[0].audio_metadata.update(has_audio=False)
    return save_project(project, folder/'p.2byteproj')


@pytest.fixture
def page(tmp_path, monkeypatch):
    with opened(film(tmp_path), monkeypatch) as page:
        page.activateWindow()
        QApplication.processEvents()
        yield page


def typed(page, text, cue):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    page.undo_stack.push(SetCueFieldsCommand(page.project, cue, {'text': text}, 'typed'))


def saves(page):
    done = []
    page.project_controller.save(on_finished=lambda path, error: done.append(error))
    assert pump(40, lambda: done) and done[0] is None, done


def test_a_jump_back_is_taken_back_after_the_words_typed_since(page):
    """The jump was refused (a paint counter had moved), the next undo put the deleted caption in twice and the project could not be saved."""
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.studio.history_drawer_ui import ROOT
    from twobyteasr.timeline.studio_commands import delete_cues_command
    words = lambda project: [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues]
    first = words(page.project)
    page.undo_stack.push(delete_cues_command(page.project, ['two']))
    gone = words(page.project)
    assert [row[0] for row in gone] == ['one', 'three']
    page.undo_stack.checkout(ROOT)
    assert words(page.project) == first
    typed(page, 'other words', 'two')
    seen = []
    for _ in range(3):
        page.undo_stack.undo()
        pump(.05)
        seen.append(words(page.project))
    assert seen == [first, gone, first]
    saves(page)
    assert words(load_project(page.project_path)) == first
