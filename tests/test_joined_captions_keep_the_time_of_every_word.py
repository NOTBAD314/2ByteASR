"""合併字幕後，每個字仍然用自己被量到的時間；先前調換過先後的字幕也一樣。

合併的文字照時間先後接起來，不管工程檔裡哪一句寫在前面；逐字時間要用同一個順序。
順序不同時，以前整句的逐字時間會全部遺失，逐字高亮和在句子中間切開就不能用了。
"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.timeline import studio_commands as commands
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command

TEXT = {"c0": "甲乙丙", "c1": "丁戊己", "c2": "庚辛壬"}


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


def measured(count):
    """Captions of three words, two seconds apart, every word heard for 100 ms."""
    cues = [StudioCue(f"c{i}", 2000 * i, 2000 * i + 900, TEXT.get(f"c{i}", "真好玩"), "S00") for i in range(count)]
    project = SubtitleProject(StudioMedia("/lab/film.mp4", duration_ms=2000 * count + 60_000, width=100, height=100),
                              speakers=[StudioSpeaker("S00", "A")], cues=cues, render_settings={"_cue_domain": "timeline"})
    project.validate()
    rows = {}
    for cue in cues:
        words = [dict(text=word, char_start=i, char_end=i + 1, start_ms=cue.start_ms + 100 * i, end_ms=cue.start_ms + 100 * i + 100,
                      evidence_ref="") for i, word in enumerate(cue.text)]
        rows[cue.id] = dict(source_cue_id=cue.id, source_start_ms=cue.start_ms, source_end_ms=cue.end_ms, source_path="/lab/film.mp4",
                            evidence_refs=[], text=cue.text, words=words, word_alignment="exact_token_text",
                            word_base_words=copy.deepcopy(words), word_base_alignment="exact_token_text",
                            word_base_interval=[cue.start_ms, cue.end_ms])
    project.studio_state["caption_timeline"] = {"version": 1, "source_archive": [], "instances": rows}
    return project


@pytest.fixture(params=[(3, False), (3, True), (90, True)], ids=["never saved", "a short project", "a long project"])
def desk(request, tmp_path):
    count, saved = request.param
    project = measured(count)
    if saved:
        project = opened(save_project(project, tmp_path / "work.2byteproj"))
    page, stack = workspace(project)
    yield project, stack
    page.deleteLater()


def heard(project, key):
    return [(word.text, word.start_ms, word.end_ms) for word in cue_words(project, read_cue_by_id(project, key))[0]]


def move(project, stack, key, delta):
    stack.push(move_selection_command(project, ClipSelection(cue_ids={key}), delta))


def far_away(project, stack):
    """Behind everything else: the captions to be joined are alone there."""
    for number, key in enumerate(("c2", "c0", "c1")):
        cue = read_cue_by_id(project, key)
        move(project, stack, key, project.media.duration_ms - 50_000 + 2000 * number - cue.start_ms)


@pytest.mark.parametrize("asked", [("c0", "c1"), ("c1", "c0")])
def test_two_captions_that_changed_places(desk, asked):
    project, stack = desk
    move(project, stack, "c0", 3000)                              # now behind c1, 3000 to 3900
    before = content(project)
    expected = heard(project, "c1") + heard(project, "c0")
    assert len(expected) == 6
    stack.push(commands.merge_cues_command(project, list(asked)))
    joined = next(cue for cue in content(project)["cues"] if cue["id"] in asked)
    assert joined["text"] == "丁戊己甲乙丙" and heard(project, joined["id"]) == expected
    after = content(project)
    stack.undo()
    assert content(project) == before
    stack.redo()
    assert content(project) == after and heard(project, joined["id"]) == expected


@pytest.mark.parametrize("pair", [("c2", "c0"), ("c0", "c2"), ("c0", "c1"), ("c1", "c0"), ("c0", "c1", "c2")])
def test_whatever_is_joined_after_a_new_order_keeps_all_its_words(desk, pair):
    project, stack = desk
    far_away(project, stack)
    order = [key for key in ("c2", "c0", "c1") if key in pair]
    expected = [word for key in order for word in heard(project, key)]
    assert len(expected) == 3 * len(pair)
    stack.push(commands.merge_cues_command(project, list(pair)))
    assert heard(project, order[0]) == expected
    assert read_cue_by_id(project, order[0]).text == "".join(TEXT[key] for key in order)


def test_captions_in_their_first_order_are_joined_as_before(desk):
    project, stack = desk
    expected = heard(project, "c0") + heard(project, "c1")
    stack.push(commands.merge_cues_command(project, ["c0", "c1"]))
    assert heard(project, "c0") == expected and read_cue_by_id(project, "c0").text == "甲乙丙丁戊己"


def test_a_joined_caption_can_be_divided_between_its_words_again(desk):
    project, stack = desk
    move(project, stack, "c0", 3000)
    expected = heard(project, "c1") + heard(project, "c0")
    stack.push(commands.merge_cues_command(project, ["c0", "c1"]))
    stack.push(commands.split_cue_command(project, "c1", 2950, "丁戊己", "甲乙丙"))
    halves = sorted((cue for cue in content(project)["cues"] if cue["text"] in ("丁戊己", "甲乙丙")), key=lambda cue: cue["start_ms"])
    assert [word for cue in halves for word in heard(project, cue["id"])] == expected
