"""說話人的名稱：自動編號不會重複、不會因為別人離開而改變；使用者取的名字永遠留住；同名的人在文字稿裡分得出來。"""
import copy
import random

import pytest

from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.projects.speaker_names import default_names, display_speaker_name
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project


def film(*people, lines=None):
    """每人一句；lines 可以另外指定每一句是誰說的。"""
    speakers = [StudioSpeaker(who) if isinstance(who, str) else StudioSpeaker(who[0], name=who[1]) for who in people]
    talk = lines if lines is not None else [speaker.id for speaker in speakers]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=600_000), speakers=speakers, cues=[
        StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(talk)])
    project.validate()
    return project


def names(project):
    return {speaker.id: speaker.name for speaker in project.speakers}


def test_people_without_a_name_are_numbered_in_the_order_they_speak():
    project = film("NEMO_07", "NEMO_02", "NEMO_05", lines=["NEMO_05", "NEMO_07", "NEMO_05"])
    assert names(project) == {"NEMO_05": "S00", "NEMO_07": "S01", "NEMO_02": "S02"}                # 沒說過話的排最後


@pytest.mark.parametrize("raw", ["S03", "NEMO_03", "moss-3", "ECAPA 3", "speaker3", "说话人 3", "3"])
def test_a_number_from_the_recognizer_is_not_a_name(raw):
    project = film((raw, raw))
    assert names(project)[raw] == ("S03" if raw == "S03" else "S00")


@pytest.mark.parametrize("name", ["主播", "S", "S3", "Nemo", "玩家 3", "speaker"])
def test_a_name_somebody_chose_is_kept(tmp_path, name):
    project = film(("NEMO_00", name), "NEMO_01")
    assert names(project)["NEMO_00"] == name
    assert names(load_project(save_project(project, tmp_path / "names.2byteproj"))) == names(project)


def test_renaming_wins_and_stays_when_the_person_leaves_and_returns(tmp_path):
    project = film("NEMO_00", "NEMO_01", "NEMO_02")
    project.speakers[1].name = "嘉宾"
    project.validate()
    gone, cue = project.speakers.pop(1), project.cues.pop(1)
    project.validate()
    project = load_project(save_project(project, tmp_path / "names.2byteproj"))
    assert names(project) == {"NEMO_00": "S00", "NEMO_02": "S02"}
    project.speakers.append(gone)
    project.cues.append(cue)
    project.validate()
    assert names(project) == {"NEMO_00": "S00", "NEMO_02": "S02", "NEMO_01": "嘉宾"}


def test_someone_without_a_name_gets_the_old_number_back():
    project = film("NEMO_00", "NEMO_01", "NEMO_02")
    project.speakers.pop(1), project.cues.pop(1)
    project.speakers.append(StudioSpeaker("NEMO_08"))
    project.validate()
    project.speakers.append(StudioSpeaker("NEMO_01"))
    project.validate()
    assert names(project) == {"NEMO_00": "S00", "NEMO_02": "S02", "NEMO_08": "S03", "NEMO_01": "S01"}


def test_a_new_person_never_gets_the_number_of_someone_who_left():
    project = film("NEMO_00", "NEMO_01")
    project.speakers.pop(1), project.cues.pop(1)
    project.speakers.append(StudioSpeaker("NEMO_09"))
    project.validate()
    assert names(project) == {"NEMO_00": "S00", "NEMO_09": "S02"}


def test_a_new_number_avoids_names_people_already_use():
    project = film(("host", "S00"), ("guest", "S01"), "NEMO_00", "NEMO_01")
    assert names(project) == {"host": "S00", "guest": "S01", "NEMO_00": "S02", "NEMO_01": "S03"}


def test_default_numbers_skip_reserved_names_in_any_case():
    assert default_names(["a", "b", "GAME_BACKGROUND", "a"], ["s00", "S02"]) == {"a": "S01", "b": "S03", "GAME_BACKGROUND": "游戏背景声"}
    assert default_names(["S05", "x"]) == {"S05": "S05", "x": "S00"}
    assert default_names(["S05", "x"], preserve_canonical=False) == {"S05": "S00", "x": "S01"}


@pytest.mark.parametrize("seed", range(12))
def test_numbers_stay_unique_and_unchanged_whatever_happens(tmp_path, seed):
    dice = random.Random(seed)
    project, chosen, seen = film("NEMO_00", "S01", "MOSS_1"), {}, {}
    for step in range(14):
        move = dice.choice(["add", "leave", "rename", "reopen", "reorder"])
        if move == "add":
            who = dice.choice(["NEMO", "MOSS", "S"]) + f"_{step:02d}" if dice.random() < .7 else f"S{step + 10}"
            project.speakers.append(StudioSpeaker(who))
        elif move == "leave" and len(project.speakers) > 1:
            who = project.speakers.pop(dice.randrange(len(project.speakers))).id
            project.cues = [cue for cue in project.cues if cue.speaker_id != who]
        elif move == "rename":
            speaker = dice.choice(project.speakers)
            speaker.name = chosen[speaker.id] = f"玩家{step}"
        elif move == "reopen":
            project = load_project(save_project(project, tmp_path / "names.2byteproj"))
        else:
            dice.shuffle(project.speakers)
        project.validate()
        now = names(project)
        assert len(set(now.values())) == len(now)
        for who, name in now.items():
            assert name == chosen.get(who, seen.get(who, name))
            seen[who] = name


def test_two_people_of_the_same_name_can_be_told_apart_in_the_manuscript(tmp_path):
    project = film(("A1", "玩家"), ("A2", "玩家"), ("A3", "主播"), ("A4", "玩家（A1）"))
    artifact, = export_subtitle_artifacts(project, tmp_path, "talk", SubtitleExportOptions(formats=frozenset({"txt"}), label_combined_txt=True))
    labels = [line.split("：", 1)[0] for line in artifact.path.read_text("utf-8-sig").splitlines() if "：" in line]
    assert len(labels) == 4 and len(set(labels)) == 4
    assert labels[2:] == ["主播", "玩家（A1）"] and all("玩家" in label for label in labels[:2]) and "A2" in labels[1]


def test_a_line_break_in_a_name_does_not_break_the_manuscript(tmp_path):
    project = film(("A1", "主播\n二号"), ("A2", "来宾"))
    artifact, = export_subtitle_artifacts(project, tmp_path, "talk", SubtitleExportOptions(formats=frozenset({"txt"}), label_combined_txt=True))
    assert artifact.path.read_text("utf-8-sig").splitlines()[0].startswith("主播 二号：第0句")


def test_lists_show_a_plain_number_only_for_people_without_a_name():
    project = film("NEMO_00", ("NEMO_01", "嘉宾"), "GAME_BACKGROUND")
    shown = [display_speaker_name(project, speaker, number=rank) for rank, speaker in enumerate(project.speakers, 1)]
    assert "1" in shown[0] and shown[0] != "S00" and shown[1] == "嘉宾" and "2" not in shown[2]
    before = copy.deepcopy(project.to_dict())
    assert [display_speaker_name(project, speaker) for speaker in project.speakers][:2] == ["S00", "嘉宾"]
    assert project.to_dict() == before
