"""Opening a project gives captions without word times those of the recording, moved as a whole.

On a clip at another speed that is wrong: the words are then further apart or closer together than in the
recording. Such a caption keeps its sentence time and gets its words when the clip is at its own speed again."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from tests.test_a_history_jump_keeps_the_cut_mark import app  # noqa: F401
from tests.test_history_returns_to_every_step import head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.studio_project import save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline.clip_speed import set_speed_command


def at_speed(project, speed):
    project.video_tracks[0].locked = False
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    sequence_of(project).video_track_locked = False
    workspace(project)[1].push(set_speed_command(project, project.video_tracks[0].clips[0].id, speed))
    return project


def words(project):
    return {cue.id: [(word.start_ms, word.end_ms) for word in cue_words(project, cue)[0]] for cue in read_cues(project)}


def outside(project):
    found = words(project)
    return [cue.id for cue in read_cues(project) if any(a < cue.start_ms - 1 or b > cue.end_ms + 1 for a, b in found[cue.id])]


def without_words(folder):
    project = recognised(13, 90)            # this recording has its words in the recognition only
    for cue, following in zip(project.cues, project.cues[1:]):
        cue.end_ms = min(cue.end_ms, following.start_ms - 40)
        cue.transform.pop('display_handoff', None)
    project.render_settings['_cue_domain'] = 'timeline'
    return opened(save_project(project, folder / 'work.2byteproj'))


@pytest.mark.parametrize('speed', ['3/2', '20', '1/2'])
def test_words_found_on_opening_are_not_those_of_another_speed(tmp_path, speed):
    project = at_speed(without_words(tmp_path), speed)
    assert not any(words(project).values())
    project = opened(save_project(project, tmp_path / 'fast.2byteproj'))
    assert outside(project) == []
    project = opened(save_project(at_speed(project, 1), tmp_path / 'back.2byteproj'))
    assert outside(project) == [] and words(project)['c0'][0] == (16, 311)


@pytest.mark.parametrize('speed', ['3/2', '20', '1/2'])
def test_words_found_at_the_own_speed_do_not_stay_when_the_history_goes_back_to_another(tmp_path, speed):
    project = without_words(tmp_path)
    steps = [head(project)]
    for value in (speed, 1):
        at_speed(project, value)
        steps.append(head(project))
    project = opened(save_project(project, tmp_path / 'again.2byteproj'))
    assert words(project)['c0'][0] == (16, 311)         # the opening has found them
    stack = workspace(project)[1]
    first, fast, last = steps
    for step in (fast, first, fast, last, first, last, fast):
        assert head(project) == step or stack.checkout(step)
        assert outside(project) == []
