"""Undo and redo give back the exact speaker list of every step: same people, same details, same order.

Merging speakers and deleting a caption track put their own stored lists into the project. A later
step that added a speaker to such a list in place changed the earlier step as well, and the project
could no longer be saved ("duplicate speaker id").
"""
import copy
import random

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_a_long_row_of_edits_leaves_a_sound_project import FIRST, film, page_of
from twobyteasr.projects.speaker_organization import speaker_edit_command
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker, load_project, save_project
from twobyteasr.recognition.range_recognition import RangePayload, history_entry, splice_range
from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
from twobyteasr.timeline.studio_track_delete import AddSubtitleTrackCommand, add_subtitle_track, delete_track


def three_people():
    project = film(random.Random(5))
    project.media.path = ""
    project.studio_state["speaker_track_order"] = ["C", "A", "B"]
    return project


def recognize_again(project, task="again"):
    """Two people nobody has confirmed yet are heard in the first ten seconds."""
    heard = RangePayload(1000, 11_000, speaker_scope=task, speakers=[StudioSpeaker("S00", "S00"), StudioSpeaker("S01", "S01")],
                         cues=[StudioCue(task + "-1", 1500, 3000, "第一位", "S00"), StudioCue(task + "-2", 4000, 6000, "第二位", "S01")])
    plan = splice_range(project, (1000, 11_000), heard, foreign_speakers=True)
    assert len(plan.extra_speakers) == 2
    return ReplaceRangeCuesCommand(project, plan, history_entry(plan))


LATER = {"new caption track": lambda project: AddSubtitleTrackCommand(page_of(project)),
         "range recognized again": recognize_again}


def people(project):
    return copy.deepcopy(project.speakers), list(project.studio_state["speaker_track_order"])


def walk(project, stack, states, folder):
    """All the way back and forward again, three times, looking at and saving every step."""
    count = len(states) - 1
    assert stack.count() == stack.index() == count
    for _ in range(3):
        for index in [*range(count - 1, -1, -1), *range(1, count + 1)]:
            stack.setIndex(index)
            assert people(project) == states[index]
            assert load_project(save_project(project, folder / "a.2byteproj")).speakers == states[index][0]


@pytest.mark.parametrize("later", LATER)
@pytest.mark.parametrize("first", FIRST)
def test_every_step_keeps_its_own_speaker_list(tmp_path, first, later):
    project, stack = three_people(), QUndoStack()
    states = [people(project)]
    for step in (FIRST[first], LATER[later]):
        stack.push(step(project))
        states.append(people(project))
    assert len(states[2][0]) > len(states[1][0])
    walk(project, stack, states, tmp_path)


def test_several_additions_after_one_merge_do_not_mix(tmp_path):
    project, stack = three_people(), QUndoStack()
    states = [people(project)]
    for step in (FIRST["merge two people"], LATER["new caption track"], recognize_again, LATER["new caption track"],
                 lambda project: speaker_edit_command(project, {"C"}, target="A")):
        stack.push(step(project))
        states.append(people(project))
    walk(project, stack, states, tmp_path)


@pytest.mark.parametrize("first", ["merge two people", "delete a caption track"])
def test_a_range_that_cannot_be_applied_leaves_the_earlier_step_alone(monkeypatch, first):
    project, stack = three_people(), QUndoStack()
    before = people(project)
    stack.push(FIRST[first](project))
    after = people(project)

    def fail(*_):
        raise ValueError("cannot be applied")

    # The last part of the replacement fails, after the new speakers were added.
    monkeypatch.setattr("twobyteasr.projects.range_speakers.clean_range_speakers", fail)
    command = recognize_again(project)
    outcome = command.outcome
    stack.push(command)
    assert not outcome["applied"] and stack.count() == 1 and people(project) == after
    stack.undo()
    assert people(project) == before
    stack.redo()
    assert people(project) == after


@pytest.mark.parametrize("first", ["merge", "delete"])
def test_the_studio_page_saves_after_two_undos_and_two_redos(tmp_path, monkeypatch, first):
    from tests.test_studio_manual_save import drain
    from tests.test_studio_style_controller import _finish, _page
    errors = []
    monkeypatch.setattr("twobyteasr.studio.studio_ui.studio_message_box", lambda *args, **_: errors.append(args[-1]))
    _app, page = _page(tmp_path, monkeypatch)
    try:
        project, stack = page.project, page.undo_stack
        project.media.path = ""
        states = [people(project)]
        if first == "merge":
            stack.push(speaker_edit_command(project, {"S02"}, target="S01", refreshed=page._populate_speakers))
        else:
            delete_track(page, "subtitle", "S02")
        states.append(people(project))
        add_subtitle_track(page)
        states.append(people(project))
        assert [len(speakers) for speakers, _ in states] == [2, 1, 2]
        for _ in range(2):
            for index in (1, 0, 1, 2):
                stack.setIndex(index)
                assert people(project) == states[index]
        page.save()
        drain(page)
        assert errors == []
        assert load_project(page.project_path).speakers == states[2][0]
    finally:
        _finish(page)
