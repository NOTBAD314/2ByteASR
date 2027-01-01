"""剪出精華再返回完整錄播：校正過文字的字幕一句都不能少，逐字時間要跟著字幕走，譯文不能跑到別句去，也不能因此失敗。"""
import copy
import re

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.subtitle_rules.sentence_refine import CueRefineAction, build_replacement_cues
from twobyteasr.timeline.studio_caption_timeline import STASH_KEY
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand, SpliceCuesCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])
WORDS = "term_word_overrides"
SHORTER = {"host1": "大家", "pass1": "看这", "host2": "我开始", "pass2": "等一说话", "guest1": "没题", "pass3": "走再见"}
HIGHLIGHTS = {
    "inside": [(11_000, 32_000)],
    "through captions": [(12_300, 30_300)],
    "only one": [(19_000, 22_000)],
    "one caption in two": [(19_000, 20_300), (20_800, 22_000)],
    "other order": [(29_000, 46_000), (4000, 13_000)],
}


def corrected(*keys, project=None):
    """校正文字（刪掉一個字）後，產品把這句的逐字時間另存一份。"""
    project = project or film()
    BatchReplaceTextCommand(project, {key: SHORTER[key] for key in keys}, needle="", glossary_ids=[]).redo()
    assert {project.studio_state[WORDS][key]["alignment_provenance"] for key in keys} == {"deletion_only"}
    return project


def highlight(project, ranges):
    command = generate_edit_command(project, [pick(f"h{n}", *span) for n, span in enumerate(ranges)])
    command.redo()
    return command


def without_translations(project):
    return [(*row[:5], row[6]) for row in rows(project)]


def saved(project, path):
    return load_project(save_project(project, path))


def state(project):
    return {key: value for key, value in copy.deepcopy(project.to_dict()).items() if key != "updated_at"}


# ---------------------------------------------------------------- 一句都不能少

@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
@pytest.mark.parametrize("keys", [("pass2",), ("host2", "guest1"), tuple(SHORTER)], ids=["one", "two", "all"])
def test_corrected_captions_are_all_there_again(tmp_path, keys, ranges, reopened):
    project = corrected(*keys)
    before, words = without_translations(project), copy.deepcopy(project.studio_state[WORDS])
    highlight(project, ranges)
    if reopened:
        project = saved(project, tmp_path / "cut.2byteproj")
    restore_full_sequence_command(project).redo()
    assert without_translations(project) == before
    assert project.studio_state[WORDS] == words
    assert STASH_KEY not in project.studio_state


@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_the_words_of_a_corrected_caption_move_with_it(ranges):
    project = corrected(*SHORTER)
    highlight(project, ranges)
    assert project.cues
    for cue in project.cues:
        words, _reason = cue_words(project, cue)
        assert "".join(word.text for word in words) == cue.text
        assert cue.start_ms <= words[0].start_ms and words[-1].end_ms <= cue.end_ms


def test_a_cut_made_in_between_does_not_disturb_the_words():
    project, plain = corrected(*SHORTER), corrected(*SHORTER)
    highlight(project, [(11_000, 32_000)])
    ripple_ranges_command(project, [(2000, 4000)]).redo()        # 精華裡 host2 與 pass2 之間的空檔
    restore_full_sequence_command(project).redo()
    assert without_translations(project) == without_translations(plain)
    assert project.studio_state[WORDS] == plain.studio_state[WORDS]


@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_both_steps_go_back_and_forward_exactly(ranges):
    project = corrected("host2", "pass2", "pass3")
    states, commands = [state(project)], []
    for make in (lambda: highlight(project, ranges), lambda: restore_full_sequence_command(project)):
        command = make()
        if len(commands):
            command.redo()
        commands.append(command)
        states.append(state(project))
    for _ in range(2):
        for number in (1, 0):
            commands[number].undo()
            assert not differences(states[number], state(project))
        for number in (0, 1):
            commands[number].redo()
            assert not differences(states[number + 1], state(project))


@pytest.mark.parametrize("reopened", [False, True], ids=["same session", "saved in between"])
@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
def test_a_project_cut_by_an_older_version_gets_every_caption_back(tmp_path, ranges, reopened):
    """以前剪精華時，校正後的逐字時間留在原處沒有跟著走，工程就這樣存了檔。"""
    project = corrected(*SHORTER)
    before, words = without_translations(project), copy.deepcopy(project.studio_state[WORDS])
    highlight(project, ranges)
    project.studio_state[WORDS] = copy.deepcopy(words)
    for entry in project.studio_state[STASH_KEY]["entries"]:
        entry.pop("override", None)
    if reopened:
        project = saved(project, tmp_path / "old.2byteproj")
    restore_full_sequence_command(project).redo()
    assert without_translations(project) == before


@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
@pytest.mark.parametrize("again", [False, True], ids=["cut", "cut and back"])
def test_a_corrected_speaker_ignored_meanwhile_comes_back_as_if_never_away(ranges, again):
    straight, project = corrected(*SHORTER), corrected(*SHORTER)
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        highlight(each, ranges)
        if again:
            restore_full_sequence_command(each).redo()
    give(project, ("PASSER", OWN))
    named = lambda each: sorted((re.sub(r"-part-[0-9a-f]{10}", "-part", row[0]), *row[1:]) for row in without_translations(each))
    assert named(project) == named(straight)
    assert (project.studio_state.get(WORDS) or {}) == (straight.studio_state.get(WORDS) or {})


# ---------------------------------------------------------------- 譯文留在自己那句

@pytest.mark.parametrize("ranges", HIGHLIGHTS.values(), ids=HIGHLIGHTS)
@pytest.mark.parametrize("keys", [(), ("pass2",), ("host2", "guest1"), tuple(SHORTER)], ids=["none", "one", "two", "all"])
def test_no_caption_ever_shows_the_translation_of_another(keys, ranges):
    project = corrected(*keys) if keys else film()

    def strangers():
        shown = project.generation_metadata.get("translations", {})
        return {cue.id: shown[cue.id] for cue in project.cues if shown.get(cue.id) and shown[cue.id] != f"line {cue.id}"}
    highlight(project, ranges)
    assert not strangers()
    restore_full_sequence_command(project).redo()
    assert not strangers()


def test_the_second_half_of_a_caption_does_not_get_the_deleted_translations():
    project = film()
    highlight(project, HIGHLIGHTS["one caption in two"])
    left, right = project.cues
    assert (left.text, right.text) == ("等", "话") and left.id == "pass2"
    shown = project.generation_metadata["translations"]
    assert shown.get("pass2") == "line pass2" and not shown.get(right.id)


@pytest.mark.parametrize("managed", [True, False], ids=["quick", "ordinary"])
@pytest.mark.parametrize("records", [True, False], ids=["records", "old text only"])
def test_deleting_captions_does_not_hand_their_translations_to_a_half(tmp_path, managed, records):
    """一刀刪掉幾句、又切過另一句中間：後半句不能拿到被刪那幾句的譯文。"""
    source = recognised(5, 90)
    first, second, third = source.cues[10:13]
    for key, cue in enumerate(source.cues):
        source.generation_metadata["translations"][cue.id] = f"Line {key}"
        # 2.0 的存檔不收「看到的譯文」和「記錄裡的譯文」不一樣的工程，兩邊一起改。
        source.generation_metadata["translation_records"]["records"][cue.id]["text"] = f"Line {key}"
    if not records:
        source.generation_metadata.pop("translation_records", None)
    first.end_ms = third.end_ms + 2000                              # 這一句說得久，中間停下來讓後面兩句說完
    first.transform.pop("display_handoff", None)
    evidence = source.asr_evidence[first.evidence_refs[0]]
    for number, word in enumerate(evidence["words"][3:]):
        word.update(start_ms=third.end_ms + 500 * (number + 1), end_ms=third.end_ms + 500 * (number + 2))
    evidence.update(end_ms=first.end_ms, moss_end=first.end_ms / 1000, firered_end=first.end_ms / 1000)
    source.validate()
    project = opened(save_project(source, tmp_path / "a.2byteproj"), managed=managed)
    ids = {cue.id for cue in project.cues}
    ripple_ranges_command(project, [(second.start_ms - 1, third.end_ms + 1)]).redo()
    now = {cue.id for cue in project.cues}
    assert ids - now == {second.id, third.id}
    (half,), shown = now - ids, project.generation_metadata["translations"]
    assert not shown.get(half)
    assert shown[first.id] == "Line 10"


# ---------------------------------------------------------------- 一句拆成好幾句

@pytest.mark.parametrize("cuts,text,expected", [
    ([1], "等一下，说话", ["等一下", "说话"]),
    ([0, 2], "Wait for a moment then speak", None),
    ([0, 1, 2], "短", ["短"] * 4),
], ids=["two", "three", "four, too short to share"])
def test_a_caption_split_into_several_shares_out_its_translation(cuts, text, expected):
    project = film()
    project.generation_metadata["translation_records"]["records"]["pass2"]["text"] = text
    project.generation_metadata["translations"]["pass2"] = text
    before = state(project)
    index = next(n for n, cue in enumerate(project.cues) if cue.id == "pass2")
    pieces = build_replacement_cues(project.cues[index], CueRefineAction("pass2", "split", split_after_chars=cuts), project=project)
    assert len(pieces) == len(cuts) + 1
    command = SpliceCuesCommand(project, index, 1, pieces, "AI 断句")
    command.redo()
    shown = [project.generation_metadata["translations"][piece.id] for piece in pieces]
    if expected is None:                                            # 每一段都有一份，合起來仍是原來那句
        assert all(part.strip() for part in shown) and "".join("".join(shown).split()) == "".join(text.split())
    else:
        assert shown == expected
    command.undo()
    assert not differences(before, state(project))
