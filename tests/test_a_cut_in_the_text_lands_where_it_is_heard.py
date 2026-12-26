"""在文字中間切開字幕：切點要落在聽得到的地方（停頓的正中間）；切不開的不硬切並給出可行的選擇；兩邊都有字、都夠長；只能估算時要說明是估算；切完再復原一切如初。"""
import copy

import pytest

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules.subtitle_translation import records_of, set_manual
from twobyteasr.timeline.caret_split import caret_split_command, plan_caret_cut
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.text_split import plan_text_split

HEARD = [("今天", 1100, 1500), ("我们", 1500, 1900), ("去", 2100, 2300), ("打怪", 2310, 2800)]
TEXT = "今天我们去打怪"


def make(text=TEXT, heard=HEARD, start=1000, end=3000, grades=None, translation=None):
    cue = StudioCue("a", start, end, text, evidence_refs=["seg"], original_text=text)
    project = SubtitleProject(media=StudioMedia("沒有.mp4", duration_ms=9000), cues=[StudioCue("z", 0, 900, "前一句"), cue, StudioCue("b", 4000, 5000, "後一句")],
                              asr_evidence={"seg": {"words": [dict(text=word, start_ms=first, end_ms=last) for word, first, last in heard]}})
    project.validate()
    cue = project.cues[1]
    if translation:
        set_manual(project, "a", translation)
    if grades is not None:
        project.studio_state = {**(project.studio_state or {}), KEY: {"version": 1, "instances": {"a": {"text": text, "boundaries": [dict(pos=at, grade=grade, reason=reason) for at, grade, reason in grades]}}}}
    return project, cue


# --- 照可靠程度切 -----------------------------------------------------------

@pytest.mark.parametrize("position, at, left, right", [(2, 1500, "今天", "我们去打怪"), (4, 2000, "今天我们", "去打怪"), (5, 2310, "今天我们去", "打怪")])
def test_a_reliable_place_is_cut_in_the_middle_of_its_pause(position, at, left, right):
    project, cue = make(grades=[(2, "independent", ""), (4, "independent", ""), (5, "independent", "")])
    plan = plan_text_split(project, cue, position)
    assert (plan.grade, plan.position, plan.split_ms, plan.left_text, plan.right_text) == ("independent", position, at, left, right)       # 停頓不到 20 毫秒的切在後一個字開始
    (choice,) = plan.choices
    assert (choice.kind, choice.position, choice.split_ms, choice.left_text, choice.right_text) == ("cut", position, at, left, right)


def test_inside_a_word_the_nearest_reliable_places_are_offered():
    project, cue = make(grades=[(2, "independent", ""), (4, "unreliable", "aligners_disagree"), (5, "independent", "")])
    plan = plan_text_split(project, cue, 3)
    assert (plan.grade, plan.reason, plan.split_ms) == ("whole", "inside_unit", None)
    assert [(choice.kind, choice.position, choice.split_ms, choice.left_text) for choice in plan.choices] == [("cut", 2, 1500, "今天"), ("cut", 5, 2310, "今天我们去")]
    project, cue = make(grades=[(4, "unreliable", "x")])
    assert [choice.kind for choice in plan_text_split(project, cue, 3).choices] == ["realign"]                                              # 沒有可靠的地方：請他重新對齊


def test_an_unreliable_place_offers_to_listen_again_first_and_an_estimate_last():
    project, cue = make(grades=[(2, "independent", ""), (4, "unreliable", "aligners_disagree")])
    plan = plan_text_split(project, cue, 4)
    assert (plan.grade, plan.reason, plan.split_ms) == ("unreliable", "aligners_disagree", None)
    assert [(choice.kind, choice.split_ms) for choice in plan.choices] == [("realign", 0), ("cut", 1500), ("estimate", 2000)] and plan.choices[-1].right_text == "去打怪"


@pytest.mark.parametrize("position, shortest, at", [(2, 500, 1500), (2, 501, None), (5, 690, 2310), (5, 691, None)])
def test_neither_half_becomes_too_short_to_read(position, shortest, at):
    plan = plan_text_split(*make(grades=[(2, "independent", ""), (5, "independent", "")]), position, min_duration_ms=shortest)      # 前半 500 毫秒、後半 690 毫秒
    assert plan.split_ms == at and (plan.grade == "independent") is (at is not None)
    if at is None:
        assert plan.reason == "words_mismatch_or_too_short" and plan.choices[0].kind == "realign" and all(1000 + shortest <= choice.split_ms <= 3000 - shortest for choice in plan.choices[1:])


@pytest.mark.parametrize("position", [0, 7, 9, -1])
def test_the_edges_of_the_text_are_no_place_to_cut(position):
    plan = plan_text_split(*make(grades=[(2, "independent", "")]), position)
    assert (plan.grade, plan.split_ms, plan.choices) == ("blocked", None, ())


def test_text_that_was_never_checked_says_so():
    project, cue = make()
    plan = plan_text_split(project, cue, 4)
    assert plan.grade == "unreliable" and plan.reason.startswith("not_graded") and [choice.kind for choice in plan.choices] == ["realign", "estimate"] and plan.choices[1].split_ms == 2000
    assert (plan_text_split(project, cue, 3).grade, plan_text_split(project, cue, 3).reason) == ("whole", "inside_word")
    alone = plan_text_split(None, cue, 4)                                                                                                  # 連工程都沒有：按字數估
    assert alone.choices[-1].kind == "estimate" and alone.choices[-1].split_ms == round(1000 + 2000 * 4 / 7)


# --- 在游標處切 -------------------------------------------------------------

@pytest.mark.parametrize("position, at, measured", [(2, 1500, True), (4, 2000, True), (5, 2310, True), (3, round(1000 + 2000 * 3 / 7), False)])
def test_the_cursor_cut_uses_what_was_heard_or_says_it_is_an_estimate(position, at, measured):
    project, cue = make()
    cut = plan_caret_cut(project, cue, cue.text, position)
    assert (cut.position, cut.split_ms, cut.measured) == (position, at, measured)


@pytest.mark.parametrize("text, position, share", [("甲乙丙丁戊", 2, 2 / 5), ("甲 乙 丙 丁", 4, 2 / 4), ("甲👨‍👩‍👧‍👦乙丙", 8, 2 / 4), ("e\u0301ab", 2, 1 / 3), ("甲乙", 1, 1 / 2)])
def test_changed_text_is_shared_out_by_whole_letters(text, position, share):
    project, cue = make()
    cut = plan_caret_cut(project, cue, text, position)
    assert (cut.split_ms, cut.measured, cut.reason) == (round(1000 + 2000 * share), False, "text_changed")


def test_the_playhead_can_say_where():
    project, cue = make()
    assert plan_caret_cut(project, cue, cue.text, 3, playhead_ms=1050).split_ms == 1050 and plan_caret_cut(project, cue, cue.text, 3, playhead_ms=2950).split_ms == 2950
    for outside in (1049, 2951, 0, 9000):
        with pytest.raises(ValueError, match="播放头"):
            plan_caret_cut(project, cue, cue.text, 3, playhead_ms=outside)


@pytest.mark.parametrize("text, position", [(TEXT, 0), (TEXT, 7), ("  甲乙", 2), ("甲乙  ", 2), ("甲👨‍👩‍👧‍👦乙", 3)])
def test_a_place_without_words_on_both_sides_is_refused(text, position):
    project, cue = make()
    with pytest.raises(ValueError):
        plan_caret_cut(project, cue, text, position)


def test_a_line_that_is_only_just_long_enough_can_be_cut():
    project, cue = make("甲乙", [], 1000, 1100)
    assert plan_caret_cut(project, cue, "甲乙", 1).split_ms == 1050
    project, cue = make("甲乙", [], 1000, 1099)
    with pytest.raises(ValueError, match="太短"):
        plan_caret_cut(project, cue, "甲乙", 1)


def everything(project):
    return copy.deepcopy(([cue.__dict__ for cue in project.cues], project.generation_metadata, project.studio_state, project.asr_evidence))


@pytest.mark.parametrize("changed", [False, True])
def test_cutting_and_taking_it_back(changed):
    project, cue = make(translation="今日は戦いに行く")
    before = everything(project)
    text = TEXT + "吧" if changed else TEXT
    cut = plan_caret_cut(project, cue, text, 4)
    command = caret_split_command(project, cue, text, cut)
    assert everything(project) == before                                                                                                    # 只是準備，還沒動到工程
    command.redo()
    _first, left, right, last = project.cues
    assert (left.id, left.start_ms, left.end_ms, left.text) == ("a", 1000, cut.split_ms, text[:4]) and (right.start_ms, right.end_ms, right.text) == (cut.split_ms, 3000, text[4:]) and last.id == "b"
    if not changed:
        assert (left.original_text, right.original_text) == (TEXT[:4], TEXT[4:])                                                            # 沒改過字就不算人工修改
    records = records_of(project)
    assert records["a"]["text"] == "今日は戦いに行く" and records[right.id]["text"] == "" and records["a"]["split_from"] == records[right.id]["split_from"] == dict(cue_id="a", source_text=TEXT, translation="今日は戦いに行く")
    assert records["a"]["source_text"] == text[:4] and records[right.id]["source_text"] == text[4:]
    after = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after
