"""說話人用途（主要、遊戲聲、忽略、併入）：只搬這個人的字幕，名稱與外觀原樣帶回，改錯了不留痕跡，隨機改幾次也不會亂。"""
import copy
import random

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.speaker_organization import BACKGROUND
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project,
                                                save_project, speaker_record)
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, apply_candidate_roles, candidate_snapshot, load_candidate_snapshot
from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "GUEST", "PASSER", "HOST", "CROWD", "GUEST", "PASSER", "CROWD", "GUEST", "HOST", "PASSER"]
PEOPLE = {
    "HOST": dict(name="主播", color="#AA3344", is_host=True),
    "GUEST": dict(name="来宾", color="#33AAFF", style_id="big", name_color="#112233", name_font="KaiTi", name_bold=True),
    "PASSER": dict(name="路人", color="#FFAA33"),
    "CROWD": dict(name="观众", color="#22CC88", style_id="big"),
}


def film(source=None, silent=()):
    """十一句、四個人；silent 的人只在原始辨識紀錄裡，工程裡沒有他的字幕。"""
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(TALK)]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), styles=[SubtitleStyle("default", "默认"), SubtitleStyle("big", "大字")],
                              cues=[cue for cue in cues if cue.speaker_id not in silent],
                              speakers=[StudioSpeaker(key, **row) for key, row in PEOPLE.items() if key not in silent])
    project.validate()
    project.studio_state["speaker_track_order"] = [key for key in ("CROWD", "GUEST", "HOST", "PASSER") if key not in silent]
    evidence = candidate_snapshot([dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=f"原始{cue.text}")
                                   for cue in cues], source=source)
    evidence["roles"] = {key: "ignore" if key in silent else "unconfirmed" if source else "main" for key in PEOPLE}
    project.generation_metadata["speaker_recovery"] = {**evidence, **({} if silent else {"allow_raw_recovery": False})}
    return project


def content(project):
    return ([(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id, cue.style_id) for cue in project.cues],
            {speaker.id: speaker_record(speaker) for speaker in project.speakers})


def whole(project):
    """整個工程。補上原始句子時會先登記它們的辨識依據（沒有字幕用到就沒有作用），所以那一欄不比。"""
    return {key: copy.deepcopy(value) for key, value in project.to_dict().items() if key != "asr_evidence"}


def give(project, *changes):
    """按一次；確認原工程沒被動到，復原與重做都對，再留在改完的狀態。"""
    before, evidence = whole(project), load_candidate_snapshot(project)
    kept = copy.deepcopy(evidence)
    after = apply_candidate_roles(project, evidence, changes)
    assert whole(project) == before and evidence == kept
    if after is None:
        return None
    first = content(project), list(project.studio_state["speaker_track_order"])
    command = SetCandidateRoleCommand(project, after)
    command.redo()
    assert not command.error
    second = content(project), list(project.studio_state["speaker_track_order"])
    command.undo()
    assert (content(project), project.studio_state["speaker_track_order"]) == first
    command.redo()
    assert (content(project), project.studio_state["speaker_track_order"]) == second
    project.validate(owned=True)
    return command


def owners(project):
    return {cue.id: cue.speaker_id for cue in project.cues}


@pytest.mark.parametrize("source", [None, "filetrans"])
@pytest.mark.parametrize("who", PEOPLE)
@pytest.mark.parametrize("role, landing", [("ignore", None), ("game", BACKGROUND), ("merge", "other")])
def test_only_this_persons_lines_move_and_come_back_with_every_detail(tmp_path, source, who, role, landing):
    project = film(source)
    before, order = content(project), list(project.studio_state["speaker_track_order"])
    if role == "merge":
        landing = "PASSER" if who != "PASSER" else "HOST"
        role = f"merge:{landing}"
    give(project, (who, role))
    expected = {f"c{rank}": landing if name == who else name for rank, name in enumerate(TALK)}
    assert owners(project) == {key: name for key, name in expected.items() if name is not None}
    assert {speaker.id for speaker in project.speakers} == set(PEOPLE) - {who} | ({landing} if landing else set())
    now = project.studio_state["speaker_track_order"]
    assert [key for key in now if key in PEOPLE] == [key for key in order if key != who]
    project = load_project(save_project(project, tmp_path / "again.2byteproj"))
    give(project, (who, "unconfirmed" if source else "main"))
    lines, people = content(project)
    assert lines == before[0]
    assert {key: {**row, "is_host": None} for key, row in people.items()} == {key: {**row, "is_host": None} for key, row in before[1].items()}
    assert [key for key in project.studio_state["speaker_track_order"] if key != who] == [key for key in order if key != who]


@pytest.mark.parametrize("who", ["HOST", "GUEST"])
def test_the_host_is_still_the_host_after_being_away(who):
    project = film()
    give(project, (who, "ignore"))
    give(project, (who, "main"))
    assert next(speaker for speaker in project.speakers if speaker.id == who).is_host


def test_someone_who_only_exists_in_the_record_gets_the_raw_sentences():
    """舊工程：來賓從來沒有字幕。選成主要後，用原始辨識的句子補上，標明要檢查；之後的修改在忽略再恢復時保留。"""
    project = film(silent=("GUEST",))
    others = content(project)
    give(project, ("GUEST", "main"))
    mine = [cue for cue in project.cues if cue.speaker_id == "GUEST"]
    assert [(cue.start_ms, cue.end_ms, cue.text) for cue in mine] == [(rank * 3000, rank * 3000 + 2000, f"原始第{rank}句")
                                                                       for rank, name in enumerate(TALK) if name == "GUEST"]
    assert all(project.asr_evidence[ref]["review_required"] for cue in mine for ref in cue.evidence_refs)
    assert [row for row in content(project)[0] if row[4] != "GUEST"] == others[0]
    assert [cue.start_ms for cue in project.cues] == sorted(cue.start_ms for cue in project.cues)
    mine[0].text = "校对过的"
    give(project, ("GUEST", "ignore"))
    assert content(project)[0] == others[0]
    give(project, ("GUEST", "game"))
    assert [cue.text for cue in project.cues if cue.speaker_id == BACKGROUND] == ["校对过的", "原始第5句", "原始第8句"]


def test_a_line_the_user_gave_to_someone_else_stays_there():
    project = film()
    next(cue for cue in project.cues if cue.id == "c2").speaker_id = "HOST"                       # 路人的第一句其實是主播說的
    give(project, ("PASSER", "ignore"))
    assert owners(project)["c2"] == "HOST" and {"c6", "c10"}.isdisjoint(owners(project))
    give(project, ("PASSER", "main"))
    assert owners(project)["c2"] == "HOST" and owners(project)["c6"] == owners(project)["c10"] == "PASSER"


def test_the_game_track_goes_away_with_its_last_person_only():
    project = film()
    give(project, ("PASSER", "game"), ("CROWD", "game"))
    give(project, ("PASSER", "main"))
    assert owners(project)["c4"] == BACKGROUND and BACKGROUND in {speaker.id for speaker in project.speakers}
    give(project, ("CROWD", "main"))
    assert BACKGROUND not in {speaker.id for speaker in project.speakers} and BACKGROUND not in project.studio_state["speaker_track_order"]


@pytest.mark.parametrize("source, who, role", [
    (None, "NOBODY", "main"), (None, "HOST", "boss"), (None, "HOST", "unconfirmed"), (None, "HOST", "merge:HOST"), (None, "HOST", "merge:NOBODY"),
    ("filetrans", "HOST", "merge:CROWD")])
def test_a_role_that_cannot_be_given_changes_nothing(source, who, role):
    project = film(source)
    if source:
        give(project, ("CROWD", "ignore"))                                                       # 已忽略的人沒有軌道，不能併給他
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError):
        apply_candidate_role(project, load_candidate_snapshot(project), who, role)
    assert project.to_dict() == before


def test_the_same_role_again_is_not_a_step():
    project = film("filetrans")
    assert give(project, ("HOST", "unconfirmed")) is None
    give(project, ("HOST", "main"))
    assert give(project, ("HOST", "main")) is None


def test_the_request_to_confirm_ends_when_nobody_is_left_unclear():
    """匿名編號一開始都要確認；選完一位少一位，被忽略的不用再問。"""
    project = film("filetrans")
    evidence = lambda: project.generation_metadata["speaker_recovery"]
    for who, role, left in (("HOST", "main", ["CROWD", "GUEST", "PASSER"]), ("PASSER", "ignore", ["CROWD", "GUEST"]),
                            ("CROWD", "game", ["GUEST"]), ("GUEST", "main", [])):
        give(project, (who, role))
        assert sorted(evidence()["unconfirmed_candidates"]) == left and evidence()["needs_confirmation"] is bool(left)
    assert evidence()["ignored_cue_count"] == 3


@pytest.mark.parametrize("seed", range(24))
def test_any_order_of_changes_ends_where_it_should(tmp_path, seed):
    """隨機改用途、改字、存檔重開；每一步後每句都在該在的軌，最後全部改回來就和一開始一樣（加上改過的字）。"""
    dice = random.Random(seed)
    source = dice.choice([None, "filetrans", "native"])
    rest = "unconfirmed" if source else "main"
    project = film(source)
    start, texts, roles = content(project), {cue.id: cue.text for cue in project.cues}, dict.fromkeys(PEOPLE, rest)
    for _step in range(dice.randrange(3, 9)):
        move = dice.choice(["role", "role", "two", "text", "reopen"])
        if move in ("role", "two"):
            changes = [(who, dice.choice(["main", "game", "ignore", rest])) for who in dice.sample(list(PEOPLE), 1 if move == "role" else 2)]
            give(project, *changes)
            roles.update(changes)
        elif move == "text" and project.cues:
            cue = dice.choice(project.cues)
            cue.text = texts[cue.id] = texts[cue.id] + "改"
        elif move == "reopen":
            project = load_project(save_project(project, tmp_path / "again.2byteproj"))
        landing = {who: {"ignore": None, "game": BACKGROUND}.get(role, who) for who, role in roles.items()}
        assert [(cue.id, cue.text, cue.speaker_id) for cue in project.cues] == [
            (f"c{rank}", texts[f"c{rank}"], landing[who]) for rank, who in enumerate(TALK) if landing[who]]
    for who in PEOPLE:
        give(project, (who, rest))
    lines, people = content(project)
    assert lines == [(*row[:3], texts[row[0]], *row[4:]) for row in start[0]]
    assert {key: {**row, "is_host": None} for key, row in people.items()} == {key: {**row, "is_host": None} for key, row in start[1].items()}
