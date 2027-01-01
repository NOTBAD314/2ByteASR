"""剪成精彩片段後動過全片（併掉說話人、換字形、改譯文），再剪一次或返回完整錄影：結果要和「沒剪之前就動」一樣。"""
import copy
import random

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_long_row_of_edits_leaves_a_sound_project import sound, written
from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import film, give, owners, people, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_making_the_cut_again_brings_the_right_lines import recording
from tests.test_the_whole_film_returns_complete_after_a_highlight_cut import GONE, content, do, text_only
from twobyteasr.studio.studio_bilingual import ApplyTranslationSnapshotCommand
from twobyteasr.projects.speaker_organization import organization_command
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import STASH_KEY
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCueTranslationCommand, split_cue_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand

APP = QApplication.instance() or QApplication([])
FIRST, SECOND = [(11_000, 20_750)], [(4000, 7000), (20_250, 32_000)]


class Steps:
    """一步一步做，最後一路復原、再一路重做，每一步都要和當時一模一樣。"""

    def __init__(self, project):
        self.project, self.done, self.states = project, [], [written(project)]

    def add(self, command):
        if command is not None:
            command.redo()
            assert not getattr(command, "error", "")
            sound(self.project)
            self.done.append(command)
            self.states.append(written(self.project))
        return command

    def cut(self, ranges):
        return self.add(generate_edit_command(self.project, [pick(f"h{number}", *span) for number, span in enumerate(ranges)]))

    def back(self):
        return self.add(restore_full_sequence_command(self.project))

    def walk(self):
        for command, state in zip(reversed(self.done), reversed(self.states[:-1])):
            command.undo()
            assert not differences(written(self.project), state)
        for command, state in zip(self.done, self.states[1:]):
            command.redo()
            assert not differences(written(self.project), state)

    def translate(self, key, text):
        """譯文編輯框裡改一句。"""
        before, draft = subtitle_translation.snapshot(self.project), copy.deepcopy(self.project)
        subtitle_translation.set_manual(draft, key, text)
        return self.add(ApplyTranslationSnapshotCommand(self.project, before, subtitle_translation.snapshot(draft), [key]))


def states(project, recorded):
    """每句譯文是不是最新的；舊版工程沒有記錄，談不上狀態。"""
    return subtitle_translation.statuses(project) if recorded else {}


def seen(project, recorded):
    """畫面上的字幕；切成幾段的那句，由哪一段帶著整句的譯文不重要。"""
    shown = [(start, end, text, speaker, words) for _key, start, end, text, speaker, _translation, words in rows(project)]
    view, now = project.generation_metadata.get("translations", {}), states(project, recorded)
    return shown, sorted((view[cue.id], now.get(cue.id)) for cue in project.cues if cue.id in view)


def spans(rng):
    starts = [rng.randrange(0, 46_000, 250) for _ in range(rng.randrange(1, 4))]
    return [(start, start + rng.choice([700, 1500, 6000, 12_000])) for start in starts]


# ---------------------------------------------------------------- 先剪再動，等於先動再剪

CHANGES = {name: go for name, (go, owner) in GONE.items() if owner != "PASSER" and name != "merged, then that track deleted"}
CHANGES["traditional"] = lambda project: do(project, ConvertChineseScriptCommand(project, "zh-Hant"))
CHANGES["nothing"] = lambda project: None


@pytest.mark.parametrize("recorded", [True, False], ids=["records", "text only"])
@pytest.mark.parametrize("change", CHANGES)
def test_a_change_during_the_cut_reaches_the_captions_left_out(change, recorded):
    def make():
        return film() if recorded else text_only(film())
    for seed in range(6):
        rng, project, straight = random.Random(seed), make(), make()
        CHANGES[change](straight)
        whole = copy.deepcopy(straight)
        steps = Steps(project)
        steps.cut(spans(rng))
        CHANGES[change](project)
        steps = Steps(project)
        for _again in range(2):
            wanted = spans(rng)
            made, direct = steps.cut(wanted), copy.deepcopy(whole)
            generate_edit_command(direct, [pick(f"h{number}", *span) for number, span in enumerate(wanted)]).redo()
            assert made is None or seen(project, recorded) == seen(direct, recorded), (seed, wanted)
        steps.back()
        assert rows(project) == rows(whole), seed
        assert people(project).keys() == people(whole).keys() and STASH_KEY not in project.studio_state
        assert states(project, recorded) == states(whole, recorded)
        steps.walk()


@pytest.mark.parametrize("how", ["merged", "organized", "background"])
def test_a_caption_shown_by_a_later_cut_can_be_given_back(how):
    project = film()
    before = owners(project)
    go, owner = GONE[how]
    do(project, generate_edit_command(project, [pick("h", *FIRST[0])]))
    go(project)
    do(project, generate_edit_command(project, [pick(f"h{number}", *span) for number, span in enumerate(SECOND)]))
    assert owners(project)["pass1"] == owner
    do(project, organization_command(project, {owner}, "restore"))
    assert owners(project)["pass1"] == "PASSER"
    do(project, restore_full_sequence_command(project))
    assert owners(project) == before


@pytest.mark.parametrize("role", ["game", "merge:HOST"])
def test_a_caption_shown_by_a_later_cut_can_be_split_off_again(role):
    project = film()
    before = rows(project)
    steps = Steps(project)
    steps.cut(FIRST)
    steps.add(give(project, ("PASSER", role)))
    steps.cut(SECOND)
    steps.add(give(project, ("PASSER", "unconfirmed")))
    assert owners(project)["pass1"] == "PASSER"
    steps.back()
    assert rows(project) == before
    steps.walk()


# ---------------------------------------------------------------- 說話人不在了

def test_a_deleted_speaker_is_not_in_a_new_cut_but_in_the_whole_film():
    steps = Steps(film())
    project, who = steps.project, people(steps.project)
    steps.cut(FIRST)
    steps.add(DeleteSubtitleTracksCommand(project, ["PASSER"]))
    steps.cut(SECOND)
    assert "PASSER" not in people(project) and set(owners(project)) == {"guest1"}
    steps.back()
    assert people(project) == who and [row[0] for row in rows(project, "PASSER")] == ["pass1", "pass2", "pass3"]
    assert [row[5] for row in rows(project)] == [f"line {row[0]}" for row in rows(project)]
    steps.walk()


def test_a_caption_deleted_with_all_its_words_shown_stays_deleted_through_a_new_cut():
    """一句切成兩段、兩段都在畫面上時刪掉整條軌：這句是看著刪的，之後怎麼剪都不該再出現。"""
    steps = Steps(film())
    steps.cut([(19_000, 20_500), (20_500, 20_750), (20_750, 22_000), (4000, 5250)])
    texts = "".join(cue.text for cue in steps.project.cues if cue.id.startswith("pass2"))
    assert texts == "等一下说话"
    steps.add(DeleteSubtitleTracksCommand(steps.project, ["PASSER"]))
    steps.cut(FIRST[:1])
    steps.back()
    assert "pass3" in owners(steps.project) and not any(key.startswith("pass2") for key in owners(steps.project))
    steps.walk()


@pytest.mark.parametrize("cuts", [[[(19_000, 20_500), (21_000, 22_000), (20_500, 21_000)]], [FIRST, SECOND], [FIRST, [(30_000, 31_000)]]],
                         ids=["every part shown", "cut again", "cut again without them"])
def test_an_ignored_speaker_keeps_every_line(cuts):
    """忽略不是刪除：就算那句的每一段都在畫面上，返回完整錄影後恢復這個人，整句都在。"""
    steps = Steps(film())
    project, before = steps.project, rows(steps.project)
    steps.cut(cuts[0])
    steps.add(give(project, ("PASSER", "ignore")))
    for ranges in cuts[1:]:
        steps.cut(ranges)
    steps.back()
    assert "PASSER" not in people(project)
    steps.add(give(project, ("PASSER", "unconfirmed")))
    assert rows(project) == before
    steps.walk()


def test_what_was_changed_before_the_speaker_was_ignored_is_kept():
    steps = Steps(film())
    project = steps.project
    steps.cut([(20_000, 20_500), (21_000, 21_250)])
    steps.add(SetCueFieldsCommand(project, "pass2", {"text": "等二"}, "字幕"))
    steps.add(give(project, ("PASSER", "ignore")))
    steps.back()
    steps.add(give(project, ("PASSER", "unconfirmed")))
    assert next(cue.text for cue in project.cues if cue.id == "pass2") == "等二下说话"
    steps.walk()


# ---------------------------------------------------------------- 剪輯裡改的譯文

def translated(project):
    """每句的譯文，和它是不是照現在這句原文翻的；前後句換過時另有「需更新」，與這裡無關。"""
    records, view = subtitle_translation.records_of(project), project.generation_metadata["translations"]
    return {cue.text: (view.get(cue.id), subtitle_translation.status_of(records.get(cue.id), cue.text)) for cue in project.cues}


def test_a_translation_for_the_part_that_is_shown_stays_with_it():
    """「等一下」另外翻過：這半句還在就用這半句的，整句回來就用整句的，半句的留在舊版本裡。"""
    steps = Steps(film())
    project = steps.project
    steps.cut(FIRST)
    assert translated(project)["等一下"] == ("line pass2", "needs_update")
    steps.translate("pass2", "wait")
    steps.cut([*FIRST, (43_000, 47_000)])
    assert translated(project)["等一下"] == ("wait", "manual") and translated(project)["走了再见"] == ("line pass3", "manual")
    steps.cut([(20_000, 20_500)])
    assert translated(project) == {"等一": ("line pass2", "needs_update")}
    steps.back()
    assert translated(project)["等一下说话"] == ("line pass2", "manual")
    record = subtitle_translation.records_of(project)["pass2"]
    assert [row["text"] for row in record["previous"]].count("wait") == 1
    steps.walk()


def test_translations_of_both_halves_are_not_lost():
    steps = Steps(film())
    project = steps.project
    steps.cut([(20_000, 20_500), (20_750, 21_250)])
    first, second = project.cues
    steps.translate(first.id, "wait")
    steps.translate(second.id, "talk")
    steps.cut([(30_000, 31_000)])
    steps.back()
    assert translated(project)["等一下说话"] == ("line pass2", "manual")
    assert {row["text"] for row in subtitle_translation.records_of(project)["pass2"]["previous"]} >= {"wait", "talk"}
    steps.walk()


def test_a_translation_made_before_the_words_were_left_out_is_the_newest():
    """沒有逐字時間的句子剪到也整句保留；期間重翻的譯文，之後整句沒選到也不能丟。"""
    project = film()
    project.studio_state["caption_timeline"]["instances"]["pass2"].update(words=[], word_alignment="unavailable")
    project.asr_evidence.clear()
    steps = Steps(project)
    steps.cut(FIRST)
    steps.translate("pass2", "a better line")
    steps.cut([(30_000, 31_000)])
    steps.back()
    assert translated(project)["等一下说话"] == ("a better line", "manual")
    steps.walk()


def test_marked_words_of_a_translation_stay_the_marked_ones():
    marks = {"translation": {"text_marks": [dict(start=0, end=4, bold=True)]}}
    steps = Steps(film())
    project = steps.project
    steps.add(SetCueFieldsCommand(project, "pass2", {"appearance_override": copy.deepcopy(marks)}, "樣式"))
    steps.cut(FIRST)
    steps.translate("pass2", "wait")
    steps.add(SetCueFieldsCommand(project, "pass2", {"appearance_override": {"translation": {
        "text_marks": [dict(start=1, end=2, bold=True)], "font_size": 40}}}, "樣式"))
    steps.back()
    line = next(cue for cue in project.cues if cue.id == "pass2")
    assert translated(project)[line.text] == ("line pass2", "manual")
    assert line.appearance_override["translation"] == {**marks["translation"], "font_size": 40}
    steps.walk()


def test_a_split_half_keeps_its_own_translation_and_the_rest_comes_back():
    steps = Steps(film())
    project = steps.project
    steps.cut(FIRST)
    start = next(cue.start_ms for cue in project.cues if cue.id == "pass2")
    steps.add(split_cue_command(project, "pass2", start + 250, "等", "一下"))
    steps.translate("pass2", "wait")
    steps.back()
    assert [cue.text for cue in project.cues if cue.start_ms >= 20_000 and cue.end_ms <= 21_250] == ["等", "一下", "说话"]
    assert translated(project)["等"] == ("wait", "manual")
    assert {key: value for key, value in translated(project).items() if key in ("大家好", "看这边", "没问题", "走了再见")} == {
        "大家好": ("line host1", "manual"), "看这边": ("line pass1", "manual"),
        "没问题": ("line guest1", "manual"), "走了再见": ("line pass3", "manual")}
    steps.walk()


def test_a_line_the_assistant_translated_is_undone_exactly():
    """兔白改譯文只改顯示的文字，不動記錄；之後剪輯、返回、復原都要認得，也要原樣退回。"""
    steps = Steps(film())
    project = steps.project
    steps.cut(FIRST)
    steps.add(SetCueTranslationCommand(project, "host2", "let us begin"))
    steps.cut([(30_000, 31_000)])
    steps.back()
    assert translated(project)["我们开始"] == ("let us begin", "manual")
    steps.walk()


def test_a_first_translation_by_the_assistant_is_undone_exactly():
    """原本沒有譯文的一句，兔白第一次填上：剪輯後復原，不能憑空多出一筆記錄。"""
    project = film()
    for table in (project.generation_metadata["translation_records"]["records"], project.generation_metadata["translations"]):
        table.pop("host2")
    steps = Steps(project)
    steps.add(SetCueTranslationCommand(project, "host2", "let us begin"))
    steps.cut([(30_000, 31_000)])
    steps.back()
    assert translated(project)["我们开始"] == ("let us begin", "manual")
    steps.walk()


# ---------------------------------------------------------------- 存檔與畫面

def test_a_second_cut_can_be_saved_in_between():
    project = film()
    before, who = rows(project), people(project)
    for ranges in (FIRST, SECOND):
        do(project, generate_edit_command(project, [pick(f"h{number}", *span) for number, span in enumerate(ranges)]))
        project = SubtitleProject.from_dict(content(project))
    do(project, restore_full_sequence_command(project))
    assert rows(project) == before and people(project) == who


OLD_ENTRIES = {"1.2.2": {"cue", "receipt", "anchor", "parts"}, "cutting again": {"cue", "receipt", "anchor", "parts", "shown"}}


@pytest.mark.parametrize("version", OLD_ENTRIES)
@pytest.mark.parametrize("cut_again", [False, True], ids=["back", "cut again, then back"])
@pytest.mark.parametrize("how", ["nothing", "merged", "track deleted", "traditional"])
def test_a_cut_saved_by_an_earlier_version_still_gives_the_whole_film(how, cut_again, version):
    """以前存的檔只有字幕列、逐字時間和位置：收起來的譯文當時就沒了，但全片要完整、說話人要在、字形要一致。"""
    project = film()
    before = rows(project)
    do(project, generate_edit_command(project, [pick("h", *FIRST[0])]))
    if how == "traditional":
        do(project, ConvertChineseScriptCommand(project, "zh-Hant"))
    elif how != "nothing":
        GONE[how][0](project)
    old = content(project)
    old["studio_state"][STASH_KEY] = {"version": 1, "entries": [
        {key: entry[key] for key in entry.keys() & OLD_ENTRIES[version]} for entry in old["studio_state"][STASH_KEY]["entries"]]}
    steps = Steps(SubtitleProject.from_dict(old))
    if cut_again:
        steps.cut(SECOND)
    steps.back()
    if how == "traditional":
        assert [cue.text for cue in steps.project.cues] == ["大家好", "看這邊", "我們開始", "等一下說話", "沒問題", "走了再見"]
    else:
        assert [row[:4] for row in rows(steps.project)] == [row[:4] for row in before]
    steps.walk()


@pytest.mark.parametrize("shown", [(0, 5000), (29_000, 33_000)], ids=["partly shown", "not shown"])
def test_a_line_that_began_before_the_picture_never_claims_half_its_words(shown):
    """畫面往後移過，第一個字在畫面開始之前：返回後文字完整；逐字時間要嘛齊全，要嘛沒有。"""
    project = recording()
    sequence = sequence_of(project)
    clip = sequence.segments[0]
    clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.timeline_out_ms = 0, 49_500, 10_500, 60_000
    store_sequence(project, sequence)
    steps = Steps(project)
    steps.cut([shown])
    steps.back()
    assert [cue.text for cue in project.cues] == ["第一句话", "中间一句", "跨越剪点"]
    steps.walk()
