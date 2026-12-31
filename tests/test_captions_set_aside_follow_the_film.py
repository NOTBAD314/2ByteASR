"""忽略某位說話人之後剪了片：收起來的字幕回來時，要和從來沒收起來過一樣；每一步都要能原樣復原、重做。"""
import copy
import json
import re

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, owners, people, rows
from tests.test_highlights_make_the_cut_they_promise import pick
from tests.test_history_returns_to_every_step import content, head, workspace
from tests.test_managed_recognition_project_20261207 import opened, recognised
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.recognition.speaker_recovery import apply_candidate_roles, candidate_snapshot, load_candidate_snapshot
from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand, convert_project
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline import caption_revision, frame_hold
from twobyteasr.timeline.set_aside_captions import KEY as NOTED
from twobyteasr.timeline.studio_caption_timeline import KEY, set_caption_ripple_command
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand, split_cue_command
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command

APP = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def still_picture(monkeypatch):
    """定格要從影片取一格畫面；這裡沒有影片檔，只要那張圖存在就好。"""
    monkeypatch.setattr(frame_hold, "why_not", lambda *_: "")
    monkeypatch.setattr(frame_hold, "_picture", lambda clip, asset, at, directory: (
        int(clip.source_in_ms + at - clip.timeline_in_ms),
        MediaAsset(f"still-{at}", "D:/still.png", duration_ms=3_600_000, video_metadata=dict(has_video=True, generator=dict(kind="freeze")))))


def hold(at):
    def make(project):
        track = project.video_tracks[0]
        clip = next(clip for clip in track.clips if clip.timeline_in_ms < at < clip.timeline_out_ms)
        return frame_hold.insert_hold(project, track.id, clip.id, at)
    return make


EDITS = {
    "trim": lambda p: playhead_edit_command(p, "ripple_start", 5000),
    "two cuts": lambda p: ripple_ranges_command(p, [(8000, 10_000), (25_000, 28_000)]),
    "through a caption": lambda p: ripple_ranges_command(p, [(20_500, 20_800)]),
    "one caption gone": lambda p: ripple_ranges_command(p, [(4500, 7000)]),
    "highlight": lambda p: generate_edit_command(p, [pick("h", 19_000, 48_000), pick("g", 4000, 6000)]),
    "half a caption": lambda p: generate_edit_command(p, [pick("h", 20_500, 48_000)]),
    "without it": lambda p: generate_edit_command(p, [pick("h", 4000, 13_000)]),
    "whole again": lambda p: restore_full_sequence_command(p),
    "hold": hold(16_000),
    "traditional": lambda p: ConvertChineseScriptCommand(p, "zh-Hant"),
}
ORDERS = [("two cuts",), ("through a caption",), ("one caption gone",), ("highlight", "whole again"), ("hold",),
          ("trim", "two cuts", "traditional", "hold"), ("traditional", "highlight"), ("two cuts", "highlight", "through a caption")]


def named(project):
    """剪出來的新片段每次編號都不同，只留是從哪一句來的。"""
    return sorted((re.sub(r"-part-[0-9a-f]{10}", "-part", row[0]), *row[1:]) for row in rows(project))


def snapshot(project):
    return copy.deepcopy(project.to_dict())


def changed(before, project):
    """內容不同的地方。定格把影片撐長之後，素材長度在存檔時會跟著變長，復原定格也不會縮回：沒有人被忽略時也是這樣，不在這裡驗。"""
    return [row for row in differences(before, project.to_dict())
            if row[0] not in ("/updated_at", "/media/duration_ms", "/media_pool/0/duration_ms")]


# ---------------------------------------------------------------- 回來時和沒收起來過一樣

@pytest.mark.parametrize("order", ORDERS, ids=", ".join)
@pytest.mark.parametrize("saved", [False, True], ids=["same session", "saved in between"])
def test_whoever_was_ignored_comes_back_as_if_never_away(tmp_path, order, saved):
    straight, project = film(), film()
    give(project, ("PASSER", "ignore"))
    for number, name in enumerate(order):
        EDITS[name](straight).redo()
        EDITS[name](project).redo()
        if saved:
            project = load_project(save_project(project, tmp_path / f"{number}.2byteproj"))
    give(project, ("PASSER", OWN))
    assert named(project) == named(straight)
    assert NOTED not in project.studio_state


@pytest.mark.parametrize("order", ORDERS, ids=", ".join)
def test_every_step_goes_back_and_forward_exactly(order):
    project = film()
    commands, states = [], [snapshot(project)]
    for step in ("ignore", *order, OWN):
        if step in EDITS:
            commands.append(EDITS[step](project))
            commands[-1].redo()
        else:
            commands.append(give(project, ("PASSER", step)))
        states.append(snapshot(project))
    for _ in range(2):
        for number in reversed(range(len(commands))):
            commands[number].undo()
            assert not getattr(commands[number], "error", "") and not changed(states[number], project)
        for number, command in enumerate(commands):
            command.redo()
            assert not getattr(command, "error", "") and not changed(states[number + 1], project)


def test_taking_back_a_cut_takes_back_its_part_of_the_return():
    """忽略 → 剪 → 復原那一刀 → 恢復：字幕要在原位。"""
    project = film()
    before = rows(project)
    give(project, ("PASSER", "ignore"))
    command = EDITS["two cuts"](project)
    command.redo()
    command.undo()
    give(project, ("PASSER", OWN))
    assert rows(project) == before


# ---------------------------------------------------------------- 不只一個人

@pytest.mark.parametrize("first", ["PASSER", "GUEST"])
def test_people_ignored_at_different_times_each_get_the_cuts_they_missed(first):
    straight, project = film(), film()
    second = "GUEST" if first == "PASSER" else "PASSER"
    for who, edit in ((("PASSER", "ignore"), "two cuts"), (("GUEST", "ignore"), "hold"), ((first, OWN), "trim"), ((second, OWN), "traditional")):
        give(project, who)
        for each in (straight, project):
            EDITS[edit](each).redo()
    assert named(project) == named(straight)
    assert NOTED not in project.studio_state


@pytest.mark.parametrize("first", ["HOST", "GUEST"])
def test_someone_merged_into_an_ignored_speaker_gets_the_cuts_too(first):
    straight, project = film(), film()
    give(project, ("GUEST", "merge:HOST"))
    give(project, ("HOST", "ignore"))
    for each in (straight, project):
        EDITS["two cuts"](each).redo()
    give(project, (first, OWN))
    for each in (straight, project):
        EDITS["trim"](each).redo()
    give(project, ("HOST" if first == "GUEST" else "GUEST", OWN))
    assert named(project) == named(straight)


def test_someone_merged_into_an_ignored_speaker_can_be_ignored_on_their_own():
    straight, project = film(), film()
    give(project, ("GUEST", "merge:HOST"))
    give(project, ("HOST", "ignore"))
    for each in (straight, project):
        EDITS["two cuts"](each).redo()
    give(project, ("GUEST", "ignore"))
    give(project, ("HOST", OWN))
    assert owners(project).get("guest1") is None and owners(project)["host2"] == "HOST"
    give(project, ("GUEST", OWN))
    assert named(project) == named(straight)


# ---------------------------------------------------------------- 不該回來的、不該動的

def test_captions_whose_part_of_the_film_is_gone_stay_away():
    """整段都剪掉了：字幕不回來，也不能拿辨識原文補一份。"""
    project = film()
    project.generation_metadata["speaker_recovery"]["allow_raw_recovery"] = True
    give(project, ("PASSER", "ignore"))
    ripple_ranges_command(project, [(4000, 7000), (19_000, 23_000), (43_000, 46_000)]).redo()
    give(project, ("PASSER", OWN))
    assert set(owners(project).values()) == {"HOST", "GUEST"}
    assert not {"pass1", "pass2", "pass3"} & subtitle_translation.records_of(project).keys()


def test_a_track_that_does_not_follow_cuts_stays_where_it_was():
    straight, project = film(), film()
    for each in (straight, project):
        set_caption_ripple_command(each, "PASSER", False).redo()
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        EDITS["two cuts"](each).redo()
    give(project, ("PASSER", OWN))
    assert rows(project) == rows(straight) and rows(project, "PASSER") == rows(film(), "PASSER")


@pytest.mark.parametrize("still", [False, True], ids=["follows cuts", "told to stay put"])
def test_what_highlights_left_out_comes_back_with_the_whole_recording(still):
    """第一個精華只留半句，第二個整句不要，再回到完整錄影。"""
    straight, project = film(), film()
    give(project, ("PASSER", "ignore"))
    for each in (straight, project):
        EDITS["half a caption"](each).redo()
        if still:
            set_caption_ripple_command(each, "PASSER", False).redo()
        EDITS["without it"](each).redo()
        EDITS["whole again"](each).redo()
    give(project, ("PASSER", OWN))
    # 精華沒用到的字幕回來時本來就會掉譯文（沒有人被忽略時也是）；收起來的這位反而留著，所以不比譯文。
    assert [(*row[:5], row[6]) for row in rows(project)] == [(*row[:5], row[6]) for row in rows(straight)]
    assert {row[0] for row in rows(project, "PASSER")} == {"pass1", "pass2", "pass3"}


def test_nothing_is_noted_while_nobody_is_ignored():
    project = film()
    give(project, ("PASSER", "merge:HOST"))
    for name in ("two cuts", "highlight", "hold", "traditional"):
        EDITS[name](project).redo()
        assert NOTED not in project.studio_state


def test_captions_never_shown_before_arrive_at_the_right_time():
    """舊工程的標籤沒有存過字幕，只有辨識原文：剪片之後才拿回來，也要落在剪後的時間。"""
    project = film()
    recovery = {**candidate_snapshot([dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text)
                                      for cue in project.cues], source="moss")}
    recovery["roles"] = {**recovery["roles"], "PASSER": "ignore"}
    project.generation_metadata["speaker_recovery"] = recovery
    project.cues = [cue for cue in project.cues if cue.speaker_id != "PASSER"]
    project.speakers = [speaker for speaker in project.speakers if speaker.id != "PASSER"]
    project.validate()
    EDITS["two cuts"](project).redo()
    give(project, ("PASSER", "main"))
    assert [(cue.start_ms, cue.text) for cue in project.cues if cue.speaker_id == "PASSER"] == [
        (5000, "看这边"), (18_000, "等一下说话"), (39_000, "走了再见")]


# ---------------------------------------------------------------- 在一起的時候切開

def test_a_half_given_to_someone_else_is_not_taken_along():
    """切開後把後半句給了來賓，路人再併入來賓：分開時那半句仍是來賓的。"""
    project = film()
    split_cue_command(project, "pass2", 20_500, "等一", "下说话").redo()
    half = next(cue for cue in project.cues if cue.text == "下说话")
    half.speaker_id = "GUEST"
    before = owners(project)
    for _ in range(2):
        give(project, ("PASSER", "merge:GUEST"))
        assert owners(project)[half.id] == "GUEST"
        give(project, ("PASSER", OWN))
        assert owners(project) == before


def test_a_caption_cut_while_together_is_ignored_and_comes_back_as_a_whole():
    project = film()
    give(project, ("PASSER", "merge:HOST"))
    split_cue_command(project, "pass2", 20_500, "等一", "下说话").redo()
    give(project, ("PASSER", "ignore"))
    assert not {"等一", "下说话"} & {cue.text for cue in project.cues}
    EDITS["two cuts"](project).redo()
    give(project, ("PASSER", OWN))
    assert [(cue.text, cue.start_ms, cue.speaker_id) for cue in project.cues if cue.text in ("等一", "下说话")] == [
        ("等一", 18_000, "PASSER"), ("下说话", 18_500, "PASSER")]


# ---------------------------------------------------------------- 譯文

def test_a_translation_is_shown_again_after_others_were_edited():
    project = film()
    before = rows(project, "PASSER")
    give(project, ("PASSER", "ignore"))
    subtitle_translation.set_manual(project, "host1", "hello everyone")
    give(project, ("PASSER", OWN))
    assert rows(project, "PASSER") == before


def test_converting_all_translations_includes_whoever_is_ignored():
    project = film()
    for cue in project.cues:
        subtitle_translation.set_manual(project, cue.id, "这个说话的人")
    page, stack = workspace(project)
    page.undo_stack = stack
    give(project, ("PASSER", "ignore"))
    assert convert_project(page, "zh-Hant", layer="translation")
    give(project, ("PASSER", OWN))
    assert {project.generation_metadata["translations"][key] for key in owners(project)} == {"這個說話的人"}


@pytest.mark.parametrize("lock", [{"locked_cue_ids": ["pass2"]}, {"locked_speakers": ["translation"]}], ids=["caption", "translations"])
def test_what_is_locked_keeps_its_script_while_its_speaker_is_ignored(lock):
    """鎖定的字幕與譯文，人被忽略時也不跟著轉簡繁；沒鎖的照樣轉。"""
    project = film()
    for cue in project.cues:
        subtitle_translation.set_manual(project, cue.id, "这里")
    page, stack = workspace(project)
    page.undo_stack = stack
    give(project, ("PASSER", "ignore"))
    project.studio_state.update(copy.deepcopy(lock))
    convert_project(page, "zh-Hant", layer="translation")
    assert convert_project(page, "zh-Hant")
    give(project, ("PASSER", OWN))
    kept, lane = "locked_cue_ids" in lock, "locked_speakers" in lock
    assert {cue.id: cue.text for cue in project.cues if cue.speaker_id == "PASSER"} == {
        "pass1": "看這邊", "pass2": "等一下说话" if kept else "等一下說話", "pass3": "走了再見"}
    shown = project.generation_metadata["translations"]
    assert {key: shown[key] for key in owners(project)} == {
        key: "这里" if lane or kept and key == "pass2" else "這裡" for key in owners(project)}


def typed(project):
    """每句是不是使用者自己打的，記下的文字又是什麼。"""
    kept = project.studio_state["manual_caption_text"]
    return sorted((re.sub(r"-part-[0-9a-f]{10}", "-part", cue.id), cue.start_ms, cue.text, kept.get(cue.id)) for cue in project.cues)


@pytest.mark.parametrize("order", [*ORDERS, ("half a caption",), ("through a caption", "highlight", "whole again")], ids=", ".join)
def test_typed_text_stays_protected_when_its_speaker_was_ignored_during_the_cut(order):
    """自己打的字，人被忽略時剪開了，回來後每一段都還算自己打的，重新識別不會蓋掉。"""
    straight, project = film(), film()
    for one in (straight, project):
        one.studio_state["manual_caption_text"] = {cue.id: cue.text for cue in one.cues}
    give(project, ("PASSER", "ignore"))
    for name in order:
        EDITS[name](straight).redo()
        EDITS[name](project).redo()
    away = snapshot(project)
    command = give(project, ("PASSER", OWN))
    assert typed(project) == typed(straight) and all(row[-1] for row in typed(project))
    back = snapshot(project)
    command.undo()
    assert not changed(away, project)
    command.redo()
    assert not changed(back, project)


# ---------------------------------------------------------------- 長工程走的快速路徑

def long_film(path):
    """收起一位之後還有 80 句：少於 64 句時產品不用快速路徑。"""
    project = recognised(5, 120)
    project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in project.cues],
        source="filetrans"), "allow_raw_recovery": False}
    return opened(save_project(project, path))


def test_a_long_project_reopened_with_someone_ignored(tmp_path):
    straight, project = long_film(tmp_path / "a.2byteproj"), long_film(tmp_path / "b.2byteproj")
    give(project, ("S01", "ignore"))
    project = opened(save_project(project, tmp_path / "c.2byteproj"))
    assert people(project).keys() == {"S00"} and caption_revision.available(project) is not None
    before = snapshot(opened(tmp_path / "c.2byteproj"))
    cuts = ([(20_000, 23_000)], [(700, 900), (60_000, 61_000), (90_500, 99_000)])
    commands = []
    for ranges in cuts:
        ripple_ranges_command(straight, ranges).redo()
        assert caption_revision.available(project) is not None        # 這兩刀走的正是快速路徑
        commands.append(ripple_ranges_command(project, ranges))
        commands[-1].redo()
    for command in reversed(commands):
        command.undo()
    assert not changed(before, project)
    for command in commands:
        command.redo()
    project = opened(save_project(project, tmp_path / "d.2byteproj"))
    assert len(project.studio_state[NOTED]["edits"]) == len(cuts)
    give(project, ("S01", OWN))
    # 只比回來的這位：旁邊那位的字幕在這位不在時不再提早收尾，和剪片無關。
    back = [row for row in named(project) if row[4] == "S01"]
    assert back and back == [row for row in named(straight) if row[4] == "S01"]


def test_the_saved_history_steps_over_the_role_and_the_cut(tmp_path):
    """重新打開之後，編輯歷史仍能回到忽略之前、剪片之前，再回到最後。"""
    project = film()
    _page, stack = workspace(project)
    states = [(head(project), content(project))]
    for step in ("ignore", "two cuts", "hold", OWN):
        stack.push(EDITS[step](project) if step in EDITS else SetCandidateRoleCommand(
            project, apply_candidate_roles(project, load_candidate_snapshot(project), [("PASSER", step)])))
        states.append((head(project), content(project)))
    again = load_project(save_project(project, tmp_path / "saved.2byteproj"))
    _page, stack = workspace(again)
    for place in (3, 1, 0, 2, 4, 0, 4):
        assert stack.checkout(states[place][0])
        assert not differences(states[place][1], content(again))


# ---------------------------------------------------------------- 其他會剪片或換掉字幕的地方

def test_a_rough_cut_without_a_picture_track_reaches_them_too():
    from twobyteasr.studio.studio_autocut import rough_cut_apply_command
    straight, project = film(), film()
    for each in (straight, project):
        each.video_tracks, each.audio_tracks = [], []
    give(project, ("PASSER", "ignore"))
    before = snapshot(project)
    for each in (straight, project):
        command = rough_cut_apply_command(each, [(8000, 10_000), (25_000, 28_000)])
        command.redo()
    after = snapshot(project)
    command.undo()
    assert not changed(before, project)
    command.redo()
    assert not changed(after, project)
    give(project, ("PASSER", OWN))
    # 沒有畫面軌的粗剪本來就不會移動逐字時間（沒有人被忽略時也是），所以這裡只比字幕本身。
    assert [row[:6] for row in rows(project)] == [row[:6] for row in rows(straight)]


def test_a_new_recognition_does_not_inherit_the_old_cuts(tmp_path):
    from twobyteasr.recognition.recognition_input import attach_timeline_result, capture_recognition_snapshot
    project = film()
    give(project, ("PASSER", "ignore"))
    EDITS["two cuts"](project).redo()
    assert NOTED in project.studio_state
    heard = SubtitleProject(StudioMedia("D:/mix.wav", duration_ms=55_000), cues=copy.deepcopy(film().cues), speakers=copy.deepcopy(film().speakers))
    result = attach_timeline_result(heard, capture_recognition_snapshot(project))
    assert NOTED not in result.studio_state and NOTED in project.studio_state
    assert json.dumps(result.to_dict(), ensure_ascii=False)
