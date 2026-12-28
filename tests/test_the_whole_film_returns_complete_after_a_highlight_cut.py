"""生成精彩剪輯，做點別的事，再返回完整錄影：沒選到的字幕要連同譯文、說話人、檢查狀態回來，並跟上這段期間對全片做的改動。"""
import copy
import json
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_a_long_row_of_edits_leaves_a_sound_project import exported, sound
from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import film, give, owners, people, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_history_returns_to_every_step import head, workspace
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.speaker_organization import BACKGROUND, UNIFIED, organization_command, speaker_edit_command
from twobyteasr.projects.studio_project import SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
from twobyteasr.recognition.cue_word_alignment import cue_words
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand, convert_project, plan_conversion
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.studio_caption_timeline import KEY, STASH_KEY
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, SetCueTranslationCommand, SetSpeakerCommand
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_track_delete import DeleteSubtitleTracksCommand

APP = QApplication.instance() or QApplication([])
# 留下 host2、pass2，把 pass2 切成一半；host1、pass1、guest1、pass3 收起來。
KEPT = (11_000, 20_750)


def content(project):
    """整份工程；存檔時間與編輯歷史本身不算。"""
    value = json.loads(json.dumps(project.to_dict()))
    value.pop("updated_at", None)
    value["studio_state"].pop(EDIT_JOURNAL_KEY, None)
    return value


def cut(project, *ranges):
    command = generate_edit_command(project, [pick(f"h{number}", *span) for number, span in enumerate(ranges or [KEPT])])
    command.redo()
    return command


def back(project):
    command = restore_full_sequence_command(project)
    command.redo()
    return command


def do(project, command):
    command.redo()
    assert not getattr(command, "error", "")
    return command


def text_only(project):
    """舊版工程：只有「字幕 → 譯文」，沒有記錄來源與狀態。"""
    project.generation_metadata.pop("translation_records")
    return project


def checked(project):
    project.studio_state["cue_statuses"] = {cue.id: "checked" for cue in project.cues}
    return project


# ---------------------------------------------------------------- 什麼都沒做

@pytest.mark.parametrize("make", [film, lambda: text_only(film())], ids=["records", "text only"])
@pytest.mark.parametrize("ranges", [[KEPT], [(28_000, 32_000), KEPT], [(11_000, 11_900)]], ids=["one part", "two parts", "no captions"])
def test_nothing_is_lost_by_looking_at_a_cut(tmp_path, make, ranges):
    project = checked(make())
    before, who = rows(project), people(project)
    migrated = copy.deepcopy(project)
    subtitle_translation.migrate(migrated)                    # 舊版的譯文第一次用到時會補上記錄
    states = subtitle_translation.statuses(migrated)
    cut(project, *ranges)
    assert len(project.cues) < len(before)
    back(project)
    assert rows(project) == before and people(project) == who
    assert subtitle_translation.statuses(project) == states and set(states.values()) == {"manual"}
    assert project.studio_state["cue_statuses"] == {row[0]: "checked" for row in before}
    assert STASH_KEY not in project.studio_state
    project.media.path = ""
    assert rows(load_project(save_project(project, tmp_path / "a.2byteproj"))) == before


def test_the_cut_can_be_saved_and_opened_in_between(tmp_path):
    project = film()
    before, who = rows(project), people(project)
    cut(project)
    again = SubtitleProject.from_dict(content(project))
    back(again)
    assert rows(again) == before and people(again) == who


def test_translations_of_captions_left_out_do_not_land_on_the_ones_that_stay():
    """收起好幾句，同時有一句從中間切成前後兩段：後半段是新的字幕，不能帶著別人的譯文。"""
    project = film()
    cut(project, (20_000, 20_500), (20_750, 21_300))
    assert [cue.text for cue in project.cues] == ["等一", "说话"]
    first, second = project.cues
    shown = project.generation_metadata["translations"]
    assert first.id == "pass2" and shown == {"pass2": "line pass2"}
    assert set(project.generation_metadata["translation_records"]["records"]) == {"pass2"}
    assert second.id != "pass2" and "translation_group" not in second.appearance_override


# ---------------------------------------------------------------- 剪輯期間說話人不在了

GONE = {
    "merged": (lambda p: do(p, speaker_edit_command(p, {"PASSER"}, target="HOST")), "HOST"),
    "organized": (lambda p: do(p, organization_command(p, {"PASSER"}, "merge", "HOST")), "HOST"),
    "only one person": (lambda p: do(p, confirm_single_speaker_command(p, target_id="HOST")), "HOST"),
    "one track for everyone": (lambda p: do(p, organization_command(p, {"HOST", "GUEST", "PASSER"}, "single")), UNIFIED),
    "no names": (lambda p: do(p, organization_command(p, {"PASSER"}, "identity_delete")), UNIFIED),
    "background": (lambda p: do(p, organization_command(p, {"PASSER"}, "background")), BACKGROUND),
    "game sound": (lambda p: give(p, ("PASSER", "game")), BACKGROUND),
    "merged by role": (lambda p: give(p, ("PASSER", "merge:HOST")), "HOST"),
    "merged twice": (lambda p: (do(p, speaker_edit_command(p, {"PASSER"}, target="GUEST")),
                                do(p, speaker_edit_command(p, {"GUEST"}, target="HOST"))), "HOST"),
    "track deleted": (lambda p: do(p, DeleteSubtitleTracksCommand(p, ["PASSER"])), "PASSER"),
    "merged, then that track deleted": (lambda p: (do(p, speaker_edit_command(p, {"PASSER"}, target="GUEST")),
                                                   do(p, DeleteSubtitleTracksCommand(p, ["GUEST"]))), "GUEST"),
}


@pytest.mark.parametrize("how", GONE)
def test_captions_come_back_to_someone_who_is_there(tmp_path, how):
    project = film()
    before, who = rows(project), people(project)
    go, owner = GONE[how]
    cut(project)
    go(project)
    back(project)
    sound(project)
    assert [row[:4] + row[5:] for row in rows(project)] == [row[:4] + row[5:] for row in before]
    assert {owners(project)[key] for key in ("pass1", "pass2", "pass3")} == {owner}
    if owner in who:
        assert people(project)[owner][1:] == who[owner][1:]
    else:
        assert next(speaker for speaker in project.speakers if speaker.id == owner).name in ("统一字幕", "游戏背景声")
    assert "看这边" in exported(project, tmp_path)
    do(project, SetSpeakerCommand(project, "HOST" if how != "one track for everyone" else owner, {"name": "新名字"}))


def test_a_deleted_track_comes_back_with_its_name_and_place():
    project = film()
    project.studio_state["speaker_track_order"] = ["PASSER", "HOST", "GUEST"]
    do(project, SetSpeakerCommand(project, "PASSER", {"name": "店员", "color": "#123456"}))
    cut(project)
    do(project, DeleteSubtitleTracksCommand(project, ["PASSER"]))
    back(project)
    assert people(project)["PASSER"][:2] == ("店员", "#123456")
    assert sorted(project.studio_state["speaker_track_order"]) == ["GUEST", "HOST", "PASSER"]


@pytest.mark.parametrize("how", ["merged", "organized", "background"])
def test_captions_merged_while_away_can_still_be_given_back(how):
    project = film()
    before = owners(project)
    go, owner = GONE[how]
    cut(project)
    go(project)
    back(project)
    do(project, organization_command(project, {owner}, "restore"))
    assert owners(project) == before


@pytest.mark.parametrize("roles", [[("PASSER", "merge:HOST")], [("PASSER", "game")], [("PASSER", "merge:GUEST"), ("GUEST", "merge:HOST")]],
                         ids=["merged", "game sound", "merged twice"])
def test_captions_given_a_role_while_away_can_be_split_off_again(roles):
    """說話人管理的「拆开」：剪輯期間收起來的那幾句也要跟著回到本人名下。"""
    project = film()
    before = rows(project)
    cut(project)
    for change in roles:
        give(project, change)
    back(project)
    for label, _role in reversed(roles):
        give(project, (label, "unconfirmed"))
    assert rows(project) == before


@pytest.mark.parametrize("group, action", [(UNIFIED, "single"), (BACKGROUND, "background")])
def test_a_group_taken_apart_during_the_cut_stays_apart(group, action):
    project = film()
    before = owners(project)
    do(project, organization_command(project, {"HOST", "GUEST", "PASSER"}, action))
    cut(project)
    do(project, organization_command(project, {group}, "restore"))
    back(project)
    assert owners(project) == before and set(people(project)) == {"HOST", "GUEST", "PASSER"}


def test_someone_ignored_during_the_cut_stays_ignored_and_can_be_restored(tmp_path):
    project = film()
    before = rows(project)
    cut(project, (20_000, 20_500), (20_750, 21_300))          # 路人的一句切成前後兩段，兩段都在畫面上時忽略他
    give(project, ("PASSER", "ignore"))
    changed, kept = content(project), back(project)
    assert "PASSER" not in people(project) and set(owners(project).values()) == {"HOST", "GUEST"}
    assert "看这边" not in exported(project, tmp_path)
    assert project.generation_metadata["speaker_recovery"]["ignored_cue_count"] == 3
    kept.undo()
    assert not differences(content(project), changed)
    kept.redo()
    give(project, ("PASSER", "unconfirmed"))
    assert rows(project) == before


# ---------------------------------------------------------------- 剪輯期間換了字形

def test_captions_put_aside_follow_the_script_of_the_project():
    """文字、逐字時間、譯文狀態都要和「沒剪過直接轉」一樣。"""
    straight, project = film(), film()
    for one in (straight, project):
        one.studio_state["term_word_overrides"] = {"pass1": {"text": "看这边", "words": [
            {"text": "看这", "start_ms": 5000, "end_ms": 5500}, {"text": "边", "start_ms": 5500, "end_ms": 5750}]}}
        one.validate()
    do(straight, ConvertChineseScriptCommand(straight, "zh-Hant"))
    cut(project)
    do(project, ConvertChineseScriptCommand(project, "zh-Hant"))
    back(project)
    assert [cue.text for cue in project.cues] == ["大家好", "看這邊", "我們開始", "等一下說話", "沒問題", "走了再見"]
    assert rows(project) == rows(straight)
    assert [cue.original_text for cue in project.cues] == [cue.original_text for cue in straight.cues]
    assert subtitle_translation.statuses(project) == subtitle_translation.statuses(straight)
    assert project.studio_state["term_word_overrides"] == straight.studio_state["term_word_overrides"]


def test_only_a_conversion_made_since_then_counts():
    """收起來之前轉的不再轉一次；只轉選取的幾句也不算全片；轉過去又轉回來就是原樣。"""
    project = film()
    do(project, ConvertChineseScriptCommand(project, "zh-Hant"))
    do(project, SetCueFieldsCommand(project, "pass1", {"text": "看这邊"}, "字幕"))     # 使用者故意留一個簡體字
    cut(project)
    back(project)
    assert next(cue.text for cue in project.cues if cue.id == "pass1") == "看这邊"
    project = film()
    cut(project)
    do(project, ConvertChineseScriptCommand(project, "zh-Hant", plan_conversion(project, "zh-Hant", ["host2"]), set_project_script=False))
    back(project)
    assert [cue.text for cue in project.cues if cue.id in ("pass1", "guest1")] == ["看这边", "没问题"]
    project, before = film(), rows(film())
    cut(project)
    for script in ("zh-Hant", "zh-Hans"):
        do(project, ConvertChineseScriptCommand(project, script))
    back(project)
    assert [row[3] for row in rows(project)] == [row[3] for row in before]


@pytest.mark.parametrize("whole", [True, False], ids=["all translations", "one translation"])
def test_chinese_translations_put_aside_follow_too(whole):
    def spoken():
        project = film()
        for cue in project.cues:
            subtitle_translation.set_manual(project, cue.id, "这边说话")
        return SimpleNamespace(project=project, undo_stack=QUndoStack())

    straight, page = spoken(), spoken()
    chosen = None if whole else ["host2"]
    assert convert_project(straight, "zh-Hant", layer="translation", cue_ids=chosen)
    cut(page.project)
    assert convert_project(page, "zh-Hant", layer="translation", cue_ids=chosen)
    back(page.project)
    assert page.project.generation_metadata["translations"] == straight.project.generation_metadata["translations"]
    assert page.project.generation_metadata["translations"]["pass1"] == ("這邊說話" if whole else "这边说话")
    assert subtitle_translation.statuses(page.project) == subtitle_translation.statuses(straight.project)


# ---------------------------------------------------------------- 剪輯期間改過譯文

def test_a_translation_corrected_during_the_cut_is_kept():
    """沒有逐字時間的字幕剪到時整句保留，期間改好的譯文是最新的。"""
    project = film()
    receipt = project.studio_state[KEY]["instances"]["pass2"]
    receipt.update(words=[], word_alignment="unavailable")
    project.asr_evidence.clear()
    cut(project)
    assert next(cue.text for cue in project.cues if cue.id == "pass2") == "等一下说话"
    do(project, SetCueTranslationCommand(project, "pass2", "a better line"))
    back(project)
    shown = project.generation_metadata["translations"]
    assert shown["pass2"] == "a better line" and shown["pass1"] == "line pass1"


# ---------------------------------------------------------------- 舊版存下的剪輯

@pytest.mark.parametrize("how", ["nothing", "merged", "track deleted", "traditional"])
def test_a_cut_saved_by_an_earlier_version_can_still_be_left(tmp_path, how):
    """以前存的檔只有字幕列與逐字時間：譯文當時就沒了，但全片要完整、匯得出、同一種字形。"""
    project = film()
    before = rows(project)
    cut(project)
    if how == "traditional":
        do(project, ConvertChineseScriptCommand(project, "zh-Hant"))
    elif how != "nothing":
        GONE[how][0](project)
    project.studio_state[STASH_KEY] = {"version": 1, "entries": [
        {key: entry[key] for key in ("cue", "receipt", "anchor", "parts")} for entry in project.studio_state[STASH_KEY]["entries"]]}
    project = SubtitleProject.from_dict(content(project))
    back(project)
    sound(project)
    if how == "traditional":
        assert [cue.text for cue in project.cues] == ["大家好", "看這邊", "我們開始", "等一下說話", "沒問題", "走了再見"]
    else:
        assert [row[:4] for row in rows(project)] == [row[:4] for row in before]
    assert exported(project, tmp_path).count(" --> ") == len(before)


# ---------------------------------------------------------------- 復原、重做、編輯歷史

BETWEEN = {
    "nothing": lambda p, s: None,
    "merge": lambda p, s: s.push(speaker_edit_command(p, {"PASSER"}, target="HOST")),
    "organize": lambda p, s: s.push(organization_command(p, {"PASSER"}, "merge", "HOST")),
    "one person": lambda p, s: s.push(confirm_single_speaker_command(p, target_id="HOST")),
    "delete the track": lambda p, s: s.push(DeleteSubtitleTracksCommand(p, ["PASSER"])),
    "script": lambda p, s: s.push(ConvertChineseScriptCommand(p, "zh-Hant")),
}


@pytest.mark.parametrize("make", [film, lambda: text_only(film())], ids=["records", "text only"])
@pytest.mark.parametrize("between", BETWEEN)
def test_undo_and_redo_return_exactly(make, between):
    project, stack = checked(make()), QUndoStack()
    cutting = generate_edit_command(project, [pick("h", *KEPT)])
    states = [content(project)]
    for step in (lambda: stack.push(cutting), lambda: BETWEEN[between](project, stack),
                 lambda: stack.push(restore_full_sequence_command(project))):
        count = stack.count()
        step()
        if stack.count() > count:
            states.append(content(project))
    for _round in range(2):
        for wanted in reversed(states[:-1]):
            stack.undo()
            assert not differences(content(project), wanted)
        for wanted in states[1:]:
            stack.redo()
            assert not differences(content(project), wanted)


@pytest.mark.parametrize("between", BETWEEN)
def test_the_history_can_jump_over_the_return(between):
    project = checked(film())
    page, stack = workspace(project)
    stack.push(SetCueFieldsCommand(project, "guest1", {"end_ms": 30_800}, "時間"))
    seen = {head(project): content(project)}
    stack.push(generate_edit_command(project, [pick("h", *KEPT)]))
    seen[head(project)] = content(project)
    BETWEEN[between](project, stack)
    seen[head(project)] = content(project)
    stack.push(restore_full_sequence_command(project))
    seen[head(project)] = content(project)
    nodes = list(seen)
    # 不從合併之前往後跳：合併說話人本身就擋住那一步，和剪輯無關（沒剪過也一樣）。
    for node in [nodes[-2], nodes[-1], nodes[-2], nodes[-1], *reversed(nodes)]:
        if node != head(project):
            assert stack.checkout(node)
        assert not differences(content(project), seen[node])


def test_a_return_that_fails_leaves_everything_as_it_was(monkeypatch):
    from twobyteasr.timeline import studio_clip_edit
    project = film()
    cut(project)
    do(project, DeleteSubtitleTracksCommand(project, ["PASSER"]))
    before, speakers = content(project), copy.deepcopy(project.speakers)
    command = restore_full_sequence_command(project)

    def refuse(*_args, **_kwargs):
        raise ValueError("磁碟忙碌")

    with monkeypatch.context() as patch:
        patch.setattr(studio_clip_edit, "replace_runtime_sequence", refuse)
        with pytest.raises(ValueError):
            command.redo()
    assert project.speakers == speakers and not differences(content(project), before)
    command.redo()
    assert "PASSER" in people(project)
    assert all(cue_words(project, cue)[1] == "exact_token_text" for cue in project.cues)
