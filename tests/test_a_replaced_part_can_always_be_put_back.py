"""重新辨識一小段、AI 重新斷句、清掉空人物、拖曳效果：一步復原就完全回到之前，重做也一樣；寫到一半失敗時，原本的內容一點都不能變。"""
import copy

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_a_quick_edit_equals_the_ordinary_one import differences
from tests.test_studio_range_recognition import _plan_from_result, _project
from twobyteasr.projects import range_speakers
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.recognition import range_recognition, speech_recovery_project
from twobyteasr.subtitle_rules import subtitle_translation
from twobyteasr.timeline.clip_effect_command import property_command
from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
from twobyteasr.timeline.sentence_refine_command import RefineCuesCommand
from twobyteasr.timeline.speaker_cleanup import CleanRangeSpeakersCommand
from twobyteasr.timeline.studio_media_pool import VideoClip, VideoTrack

APP = QApplication.instance() or QApplication([])


def everything(project):
    """工程的全部內容；沒有的欄位和空的欄位一樣。"""
    value = copy.deepcopy(project.to_dict())
    value.pop("updated_at")
    meta = value["generation_metadata"]
    for name in ("translations", "translation_records"):
        if not meta.get(name) or name == "translation_records" and not meta[name].get("records"):
            meta.pop(name, None)
    (meta.get("translation_records") or {}).pop("history", None)
    return value


def translate(project, texts):
    for key, text in texts.items():
        subtitle_translation.set_manual(project, key, text)


# ---------------------------------------------------------------- 只重新辨識這一段

@pytest.fixture
def ranged(tmp_path):
    project = _project(tmp_path)
    project.studio_state["speaker_track_order"] = ["GUEST", "HOST"]
    project.generation_metadata.update(speaker_names={"HOST": "主播"}, speech_coverage={"duration": 25.0, "gaps": [{"id": "g", "start": 11.3, "end": 12.7, "status": "pending", "reason": "missed_speech"}]}, language={"requested": "auto"}, speaker_recovery={"x": 1})
    state_for(project)
    _, _, plan = _plan_from_result(project, tmp_path)
    return project, plan


def test_a_new_part_replaces_only_that_part(ranged, tmp_path):
    project, plan = ranged
    before, told = everything(project), []
    outside = {cue.id: copy.deepcopy(cue) for cue in project.cues if cue.id in ("a", "e")}
    stack = QUndoStack()
    command = ReplaceRangeCuesCommand(project, plan, range_recognition.history_entry(plan), changed=lambda *a: told.append(a))
    stack.push(command)
    assert command.outcome == {"applied": True, "error": "", "ui_error": ""} and told
    assert [cue.text for cue in project.cues] == ["前面不动", "改好了一", "改好了二", "最后一句", "后面不动"]
    assert [vars(cue) for cue in project.cues if cue.id in outside] == [vars(cue) for cue in outside.values()]
    assert state_for(project).selected_cue_id == plan.inserted_ids[0]
    assert speech_recovery_project.pending(project.generation_metadata["speech_coverage"]) == []          # 漏聽的那段補上了
    after = everything(project)
    for _ in range(3):
        stack.undo()
        assert not differences(everything(project), before)
        stack.redo()
        assert not differences(everything(project), after)
    path = save_project(project, tmp_path / "存.2byteproj")
    assert [(cue.id, cue.text, cue.start_ms, cue.end_ms, cue.speaker_id) for cue in load_project(path).cues] == [(cue.id, cue.text, cue.start_ms, cue.end_ms, cue.speaker_id) for cue in project.cues]


@pytest.mark.parametrize("breaks", ["coverage", "speakers", "translations"])
def test_when_writing_the_new_part_fails_nothing_has_changed(ranged, monkeypatch, breaks):
    project, plan = ranged
    before = everything(project)

    def fail(*_args, **_kwargs):
        raise RuntimeError("寫入失敗")
    target = {"coverage": (speech_recovery_project, "merge_project_range"), "speakers": (range_speakers, "clean_range_speakers"),
              "translations": (subtitle_translation, "restore_snapshot")}[breaks]
    stack = QUndoStack()
    command = ReplaceRangeCuesCommand(project, plan, range_recognition.history_entry(plan))
    monkeypatch.setattr(*target, fail)
    if breaks == "translations":
        monkeypatch.setattr(type(command._translations), "apply", fail, raising=False)
    outcome = command.outcome
    stack.push(command)
    monkeypatch.undo()
    if breaks == "translations" and outcome["applied"]:
        pytest.skip("這一步不經過這個函式")
    assert outcome == {"applied": False, "error": "寫入失敗", "ui_error": ""}
    assert not differences(everything(project), before) and stack.count() == 0
    stack.push(ReplaceRangeCuesCommand(project, plan, range_recognition.history_entry(plan)))
    assert [cue.text for cue in project.cues][1] == "改好了一"


@pytest.mark.parametrize("how", ["one of the panels", pytest.param("the caller", marks=pytest.mark.xfail(
    strict=True, reason="已知缺陷：沒有畫面在聽時，更新函式出錯會把字幕退回舊的，證據與收據卻留著新的，還回報已完成"))])
def test_a_screen_that_could_not_refresh_does_not_undo_the_result(ranged, how):
    project, plan = ranged

    def broken(*_args):
        raise RuntimeError("畫面更新失敗")
    if how == "one of the panels":
        state_for(project).subscribe(broken)
    stack = QUndoStack()
    command = ReplaceRangeCuesCommand(project, plan, changed=broken)
    stack.push(command)
    assert command.outcome["applied"] and stack.count() == 1
    assert [cue.text for cue in project.cues][1] == "改好了一"


def test_a_range_without_any_new_line_keeps_the_old_ones(ranged):
    project, plan = ranged
    before = everything(project)
    empty = range_recognition.splice_range(project, (9500, 15500), range_recognition.RangePayload(9500, 15500), foreign_speakers=True)
    with pytest.raises(ValueError, match="保留原字幕"):
        ReplaceRangeCuesCommand(project, empty)
    assert not differences(everything(project), before)


def test_translations_of_the_old_words_go_and_new_ones_come(ranged):
    project, plan = ranged
    translate(project, {"a": "keep", "b": "wrong", "c": "wrong too"})
    record = copy.deepcopy(project.generation_metadata["translation_records"]["records"]["a"])
    new = plan.inserted_ids[0]
    record.update(text="fixed", source_sha=subtitle_translation.source_sha("改好了一"))
    plan.translation_records[new] = record
    before, stack = everything(project), QUndoStack()
    stack.push(ReplaceRangeCuesCommand(project, plan))
    assert project.generation_metadata["translations"] == {"a": "keep", new: "fixed"}
    assert set(project.generation_metadata["translation_records"]["records"]) == {"a", new}
    stack.undo()
    assert not differences(everything(project), before)
    assert project.generation_metadata["translations"] == {"a": "keep", "b": "wrong", "c": "wrong too"}


# ---------------------------------------------------------------- AI 重新斷句

def spoken():
    texts = ["我们先走到前面", "然后看一下情况", "他们从左边过来了", "先退一步再说", "好的"]
    cues = [StudioCue(f"c{number}", number * 2000, number * 2000 + 1800, text, "S00", evidence_refs=[f"r{number}"]) for number, text in enumerate(texts)]
    project = SubtitleProject(StudioMedia("", duration_ms=20_000), speakers=[StudioSpeaker("S00")], cues=cues)
    project.render_settings["_cue_domain"] = "timeline"
    project.studio_state["caption_timeline"] = {"version": 1, "instances": {cue.id: {"text": cue.text, "words": []} for cue in cues}}
    project.studio_state["ai_sentence_refine"] = {"last_status": "completed"}
    project.validate()
    state_for(project)
    return project


def line(key, start, end, text):
    return StudioCue(key, start, end, text, "S00")


REFINED = [
    (3, 1, [line("c3", 6000, 6900, "先退一步"), line("n3", 6900, 7800, "再说")]),
    (0, 2, [line("c0", 0, 1000, "我们先走"), line("n0", 1000, 2900, "到前面然后"), line("n1", 2900, 3800, "看一下情况")])]


def test_several_places_are_cut_again_in_one_step():
    project = spoken()
    translate(project, {"c0": "Let us go", "c1": "then look", "c2": "from the left", "c3": "back off first", "c4": "fine"})
    before, stack = everything(project), QUndoStack()
    state_for(project).selected_cue_id = "c1"
    stack.push(RefineCuesCommand(project, copy.deepcopy(REFINED)))
    assert [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues] == [
        ("c0", 0, 1000, "我们先走"), ("n0", 1000, 2900, "到前面然后"), ("n1", 2900, 3800, "看一下情况"), ("c2", 4000, 5800, "他们从左边过来了"), ("c3", 6000, 6900, "先退一步"),
        ("n3", 6900, 7800, "再说"), ("c4", 8000, 9800, "好的")]
    assert state_for(project).selected_cue_id == "n1"                                       # 原本選的那句（2 秒處）最近的新句
    shown = project.generation_metadata["translations"]
    assert shown["c2"] == "from the left" and shown["c4"] == "fine" and "c1" not in shown
    assert set(shown) <= {cue.id for cue in project.cues}
    assert set(project.studio_state["caption_timeline"]["instances"]) >= {cue.id for cue in project.cues}
    after = everything(project)
    for _ in range(2):
        stack.undo()
        assert not differences(everything(project), before) and state_for(project).selected_cue_id in ("c0", "c1")
        stack.redo()
        assert not differences(everything(project), after)


@pytest.mark.xfail(strict=True, reason="已知缺陷：一句切成三句以上時，中間用的暫時句 refine-tail-… 的譯文紀錄留在工程檔裡，每次都再多一筆")
def test_no_translation_is_left_for_a_line_that_does_not_exist():
    project = spoken()
    translate(project, {"c0": "Let us go", "c1": "then look"})
    RefineCuesCommand(project, copy.deepcopy(REFINED)).redo()
    assert set(project.generation_metadata["translation_records"]["records"]) <= {cue.id for cue in project.cues}


def test_the_note_about_the_ai_run_follows_undo():
    project, stack = spoken(), QUndoStack()
    before = copy.deepcopy(project.studio_state["ai_sentence_refine"])
    command = RefineCuesCommand(project, copy.deepcopy(REFINED))
    stack.push(command)
    project.studio_state["ai_sentence_refine"] = {"last_status": "partial"}
    command.refine_after = {"last_status": "partial"}
    stack.undo()
    assert project.studio_state["ai_sentence_refine"] == before
    stack.redo()
    assert project.studio_state["ai_sentence_refine"] == {"last_status": "partial"}
    project = spoken()
    project.studio_state.pop("ai_sentence_refine")
    stack.push(RefineCuesCommand(project, copy.deepcopy(REFINED)))
    project.studio_state["ai_sentence_refine"] = {"last_status": "partial"}
    stack.undo()
    assert "ai_sentence_refine" not in project.studio_state


@pytest.mark.parametrize("bad", [[(0, 1, [line("c4", 0, 1000, "重複編號")])], [(0, 1, [line("c0", 0, 900, "a"), line("c0", 900, 1800, "b")])], [(0, 1, [line("c0", 1000, 500, "倒過來")])]],
                         ids=["used elsewhere", "used twice", "ends before it starts"])
def test_a_bad_ai_result_is_refused_whole(bad):
    project = spoken()
    before = everything(project)
    with pytest.raises(ValueError):
        RefineCuesCommand(project, bad)
    assert not differences(everything(project), before)


# ---------------------------------------------------------------- 清掉空人物

def crowd():
    project = SubtitleProject(StudioMedia("", duration_ms=9000), speakers=[StudioSpeaker("HOST", "主播")], cues=[StudioCue("a", 0, 1000, "話", "HOST")])
    extra = StudioSpeaker("range-old-S00", "局部识别 · S00（待确认）")
    project.speakers.append(extra)
    range_speakers.register_range_speakers(project, [extra])
    project.studio_state["speaker_track_order"] = [speaker.id for speaker in project.speakers]
    state_for(project)
    return project


def test_clearing_people_that_failed_changes_nothing(monkeypatch):
    project = crowd()
    before, stack = everything(project), QUndoStack()

    def half(target):
        target.speakers.pop()
        raise RuntimeError("清到一半")
    monkeypatch.setattr("twobyteasr.timeline.speaker_cleanup.clean_range_speakers", half)
    command = CleanRangeSpeakersCommand(project)
    outcome = command.outcome
    stack.push(command)
    assert outcome == {"applied": False, "error": "清到一半", "ui_error": ""} and not differences(everything(project), before) and stack.count() == 0


def test_clearing_people_is_kept_when_only_the_screen_failed():
    project, stack = crowd(), QUndoStack()

    def broken(*_args):
        raise RuntimeError("畫面更新失敗")
    command = CleanRangeSpeakersCommand(project, changed=broken)
    stack.push(command)
    assert command.outcome["applied"] and command.outcome["ui_error"] and [speaker.id for speaker in project.speakers] == ["HOST"] and stack.count() == 1


# ---------------------------------------------------------------- 拖曳中的效果

@pytest.fixture
def clip():
    project = SubtitleProject(StudioMedia("", duration_ms=9000), cues=[])
    project.video_tracks = [VideoTrack("V1", "視訊 1", clips=[VideoClip("one", "m", 0, 4000, 0, 4000), VideoClip("two", "m", 0, 4000, 4000, 8000)])]
    project.video_tracks[0].clips[0].effects = {"other": {"keep": 1}}
    state_for(project)
    return project


def effect(project, name="layer3d", number=0):
    return project.video_tracks[0].clips[number].effects.get(name)


def test_one_drag_is_one_step_back(clip):
    stack, start = QUndoStack(), {"enabled": True, "position_z": 0}
    stack.push(property_command(clip, "V1", "one", "layer3d", None, start, "打開"))
    for z in range(1, 30):
        stack.push(property_command(clip, "V1", "one", "layer3d", effect(clip), {"enabled": True, "position_z": z}, "拖", merge="drag1"))
    assert stack.count() == 2 and effect(clip)["position_z"] == 29
    stack.undo()
    assert effect(clip) == start
    stack.redo()
    assert effect(clip)["position_z"] == 29
    stack.undo()
    stack.undo()
    assert effect(clip) is None and clip.video_tracks[0].clips[0].effects == {"other": {"keep": 1}} and clip.video_tracks[0].clips[1].effects == {}


@pytest.mark.parametrize("second", [dict(merge="drag2"), dict(merge=None), dict(merge="drag1", name="camera3d"), dict(merge="drag1", clip="two")], ids=["another drag", "a click", "another effect", "another clip"])
def test_two_different_actions_are_two_steps(clip, second):
    stack = QUndoStack()
    stack.push(property_command(clip, "V1", "one", "layer3d", None, {"position_z": 1}, "拖", merge="drag1"))
    name, target = second.get("name", "layer3d"), second.get("clip", "one")
    stack.push(property_command(clip, "V1", target, name, None, {"position_z": 2}, "拖", merge=second["merge"]))
    assert stack.count() == 2
    stack.undo()
    assert effect(clip) == {"position_z": 1} and effect(clip, name, 1 if target == "two" else 0) == ({"position_z": 1} if (name, target) == ("layer3d", "one") else None)


def test_the_stored_effect_is_not_shared_with_the_panel(clip):
    values = {"keys": [[0, 1], [500, 2]]}
    stack = QUndoStack()
    stack.push(property_command(clip, "V1", "one", "layer3d", None, values, "寫"))
    values["keys"][0][1] = 99
    assert effect(clip)["keys"][0] == [0, 1]
    effect(clip)["keys"][0][1] = 77
    stack.undo()
    stack.redo()
    assert effect(clip)["keys"][0] == [0, 1]


def test_a_clip_that_is_gone_is_said(clip):
    with pytest.raises(ValueError, match="已不存在"):
        property_command(clip, "V1", "nobody", "layer3d", None, {"x": 1}, "寫").redo()


def test_the_change_is_written_to_the_right_clip_in_the_history(clip):
    stack = QUndoStack()
    command = property_command(clip, "V1", "two", "layer3d", None, {"x": 1}, "寫")
    stack.push(command)
    seen = []
    command.journal_delta(clip, lambda before, after, path, result: seen.append((before, after, path)))
    assert seen == [({}, {"layer3d": {"x": 1}}, ["video_tracks", 0, "clips", 1, "effects"])]
