"""說話人管理的「整理」：合成單軌、歸到遊戲聲、併到別人，之後按「恢复原归属」，每一句都要回到本人名下，名稱與顏色照舊。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.speaker_organization import BACKGROUND, UNIFIED, organization_command, utterance_counts
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project,
                                                speaker_record)
from twobyteasr.studio.studio_ui import SpeakerManagerDialog, SubtitleStudioPage

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "GUEST", "PASSER", "HOST", "CROWD", "GUEST", "PASSER", "HOST", "GUEST", "CROWD"]   # 最後一句不是主播說的


def film():
    people = [StudioSpeaker("HOST", "主播", color="#AA3344"), StudioSpeaker("GUEST", "来宾", color="#33AAFF"),
              StudioSpeaker("PASSER", "路人", color="#FFAA33"), StudioSpeaker("CROWD", "观众", color="#22CC88")]
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(TALK)]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), cues=cues, speakers=people)
    project.studio_state["speaker_track_order"] = ["CROWD", "GUEST", "HOST", "PASSER"]
    project.validate()
    return project


def owners(project):
    return [cue.speaker_id for cue in project.cues]


def lines(project):
    """除了歸誰之外，每一句的內容。"""
    return [(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.style_id) for cue in project.cues]


def people(project):
    return {speaker.id: speaker_record(speaker) for speaker in project.speakers}


def state(project):
    return copy.deepcopy((owners(project), lines(project), people(project), project.studio_state.get("speaker_track_order"),
                          project.generation_metadata.get("speaker_organization")))


def sort_people(project, who, action, target=None):
    """按一次整理，並確認它自己就能復原、重做。"""
    before = state(project)
    command = organization_command(project, set(who), action, target)
    command.redo()
    after = state(project)
    command.undo()
    assert state(project) == before
    command.redo()
    assert state(project) == after
    return command


MOVES = {"single": (["HOST", "GUEST", "PASSER", "CROWD"], "single", None, UNIFIED),
         "one role as single": (["CROWD"], "identity_delete", None, UNIFIED),
         "game sound": (["PASSER", "CROWD"], "background", None, BACKGROUND),
         "merge two": (["PASSER", "CROWD"], "merge", "GUEST", "GUEST"),
         "merge, target picked too": (["CROWD", "GUEST"], "merge", "GUEST", "GUEST")}


@pytest.mark.parametrize("move", MOVES)
def test_the_chosen_people_move_and_nobody_else(move):
    project = film()
    everyone, text = people(project), lines(project)
    chosen, action, target, landing = MOVES[move]
    sort_people(project, chosen, action, target)
    moved = {key for key in chosen if key != landing}
    assert owners(project) == [landing if who in moved else who for who in TALK]
    assert lines(project) == text
    now = people(project)
    assert set(now) == (set(everyone) - moved) | {landing}
    assert {key: row for key, row in now.items() if key in everyone} == {key: row for key, row in everyone.items() if key not in moved}
    if landing not in everyone:
        assert now[landing]["name"] == {UNIFIED: "统一字幕", BACKGROUND: "游戏背景声"}[landing]
    assert project.studio_state["speaker_track_order"] == [key for key in ("CROWD", "GUEST", "HOST", "PASSER") if key not in moved]


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("back", ["restore", "main"])
@pytest.mark.parametrize("reopened", [False, True])
def test_everyone_gets_every_line_back(tmp_path, move, back, reopened):
    project = film()
    everyone, text = people(project), lines(project)
    chosen, action, target, landing = MOVES[move]
    sort_people(project, chosen, action, target)
    if reopened:
        project = load_project(save_project(project, tmp_path / "again.2byteproj"))
    sort_people(project, [landing], back)
    assert owners(project) == TALK and lines(project) == text
    assert people(project) == everyone                                   # 也不能留下一條空的「统一字幕」或「游戏背景声」
    again = load_project(save_project(project, tmp_path / "end.2byteproj"))
    assert owners(again) == TALK and people(again) == everyone


def test_people_who_were_not_chosen_stay_where_they_were_put():
    """路人和觀眾都歸到遊戲聲、來賓併到主播；只恢復遊戲聲，來賓仍留在主播名下。"""
    project = film()
    sort_people(project, ["PASSER", "CROWD"], "background")
    sort_people(project, ["GUEST"], "merge", "HOST")
    sort_people(project, [BACKGROUND], "restore")
    assert owners(project) == ["HOST" if who == "GUEST" else who for who in TALK]
    assert set(people(project)) == {"HOST", "PASSER", "CROWD"}
    sort_people(project, ["HOST"], "restore")
    assert owners(project) == TALK


@pytest.mark.parametrize("action, target", [("merge", "NOBODY"), ("merge", None), ("shuffle", None)])
def test_a_move_that_cannot_be_done_is_refused(action, target):
    project = film()
    before = state(project)
    with pytest.raises(ValueError):
        organization_command(project, {"PASSER"}, action, target)
    assert state(project) == before


def test_a_person_who_is_the_last_to_speak_is_still_a_target():
    project = film()
    sort_people(project, ["HOST"], "merge", "CROWD")
    assert owners(project) == ["CROWD" if who == "HOST" else who for who in TALK]
    sort_people(project, ["CROWD"], "restore")
    assert owners(project) == TALK


# ---------------------------------------------------------------- 按原始發言數整理

def said(speaker, start, text="嗯", **more):
    return dict(speaker=speaker, start=start, end=start + 0.8, text=text, **more)


def test_one_utterance_cut_into_pieces_counts_once():
    """一次發言被切成幾條字幕只算一次；隔幾秒又說同一個字，算另外一次。"""
    pieces = [said("A", 1, "我们", utterance_id="u1"), said("A", 2, "现在", utterance_id="u1"), said("A", 3, "出发", utterance_id="u1"),
              said("A", 9, "走", source_utterance_id="s7"), said("A", 10, "吧", source_utterance_id="s7")]
    assert utterance_counts(pieces) == {"A": 2}
    assert utterance_counts([said("B", time) for time in (1, 5, 9, 13)]) == {"B": 4}
    assert utterance_counts([said("B", 5), said("B", 5, " 嗯 "), said("B", 5, "对")]) == {"B": 2}         # 重複的一列不算，同時說的另一句算
    assert utterance_counts([dict(start=0, end=1, text="开始"), said("C", 8)]) == {"S00": 1, "C": 1}
    longer = dict(said("D", 1), end=4.0)
    assert utterance_counts([said("D", 1), longer]) == {"D": 2}


@pytest.fixture
def manager(tmp_path, monkeypatch):
    """真的說話人管理視窗。原始發言數：主播 3、來賓 5、路人 2、觀眾 1。"""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    project = film()
    talk = {"HOST": 3, "GUEST": 5, "PASSER": 2, "CROWD": 1}
    project.generation_metadata["speaker_recovery"] = {"raw_segments": [
        said(who, 10 * rank + place, f"话{rank}") for place, (who, count) in enumerate(talk.items()) for rank in range(count)]}
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(save_project(project, tmp_path / "people.2byteproj"))
    dialog = SpeakerManagerDialog(page)
    yield dialog
    dialog.close()
    page.close_page()
    page.deleteLater()


def test_only_people_who_rarely_speak_go_to_the_game_sound(manager):
    project, stack = manager.page.project, manager.page.undo_stack
    before = owners(project), people(project)
    manager.utterance_threshold.setValue(2)
    manager._apply_count_policy()
    assert owners(project) == [BACKGROUND if who in ("PASSER", "CROWD") else who for who in TALK]
    assert project.generation_metadata["speaker_organization"]["threshold"] == 2
    stack.undo()
    assert (owners(project), people(project)) == before


def test_someone_the_user_took_back_is_not_swept_away_again(manager):
    """把觀眾從遊戲聲移回主要角色之後，再按一次「按原始发言数整理」，不能又把他收走。"""
    project = manager.page.project
    manager.utterance_threshold.setValue(2)
    manager._apply_count_policy()
    manager._batch("main", ids={BACKGROUND})
    assert owners(project) == TALK
    manager._batch("background", ids={"PASSER"})
    manager._apply_count_policy()
    assert owners(project) == [BACKGROUND if who == "PASSER" else who for who in TALK]
