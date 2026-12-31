"""「确认全片只有一人」之後在卡片上按「拆开」：那個人確認當時的每一句都要回來，別人的一句也不能帶走。"""
import copy
from dataclasses import asdict

import pytest
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_a_speaker_set_aside_comes_back_in_place import film as recording, rows
from tests.test_left_out_captions_follow_their_speaker import CUTS, highlight
from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.speaker_organization import speaker_edit_command
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project, save_project
from twobyteasr.recognition.speaker_recovery import apply_candidate_role, candidate_snapshot
from twobyteasr.studio.studio_ui import SpeakerManagerDialog, SubtitleStudioPage
from twobyteasr.timeline.studio_commands import SetCandidateRoleCommand, _splice_split
from twobyteasr.timeline.studio_edit_commands import restore_full_sequence_command

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "GUEST", "PASSER", "HOST", "GUEST", "PASSER", "GUEST"]


def film(talk=TALK, *, cached=None):
    """``cached``：辨識完成時記下的歸屬（每個新工程都有）；使用者之後可能改過。"""
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who, style_id="default") for rank, who in enumerate(talk)]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), cues=cues, styles=[SubtitleStyle("default", "默认")], speakers=[
        StudioSpeaker("HOST", "主播", color="#AA3344"), StudioSpeaker("GUEST", "来宾", color="#33AAFF"), StudioSpeaker("PASSER", "路人", color="#FFAA33")])
    recovery = {**candidate_snapshot([dict(speaker=who, start=rank * 3, end=rank * 3 + 2, text=f"第{rank}句") for rank, who in enumerate(TALK)],
                                     source="filetrans"), "allow_raw_recovery": False}
    if cached:
        recovery["cue_cache"] = {who: [dict(asdict(cue), speaker_id=who) for cue, owner in zip(cues, cached) if owner == who] for who in set(cached)}
    project.generation_metadata["speaker_recovery"] = recovery
    project.studio_state["speaker_track_order"] = ["HOST", "GUEST", "PASSER"]
    project.validate()
    return project


def confirm(project, target="HOST"):
    command = confirm_single_speaker_command(project, target_id=target)
    command.redo()
    assert not command.error
    return command


def split(project, who, role="unconfirmed"):
    result = apply_candidate_role(project, project.generation_metadata["speaker_recovery"], who, role)
    command = SetCandidateRoleCommand(project, result)
    command.redo()
    assert not command.error
    project.validate(owned=True)
    return command


def owners(project):
    return [cue.speaker_id for cue in project.cues]


def everything(project):
    return copy.deepcopy(({**project.to_dict(), "updated_at": None}, project.studio_state, project.generation_metadata))


@pytest.mark.parametrize("target", ["HOST", "GUEST", "PASSER"])
@pytest.mark.parametrize("first", [0, 1])
def test_everybody_split_off_has_their_own_lines_and_looks_again(target, first):
    project = film()
    named = {speaker.id: (speaker.name, speaker.color) for speaker in project.speakers}
    confirm(project, target)
    others = [who for who in ("HOST", "GUEST", "PASSER") if who != target]
    if first:
        others.reverse()
    split(project, others[0])
    assert owners(project) == [who if who == others[0] else target for who in TALK]
    split(project, others[1])
    assert owners(project) == TALK
    assert {speaker.id: (speaker.name, speaker.color) for speaker in project.speakers} == named


@pytest.mark.parametrize("role", ["main", "game", "ignore"])
def test_another_use_than_split_takes_their_lines_too(role):
    """卡片上的「主要／游戏声／忽略」走同一條路。"""
    project = film()
    confirm(project)
    split(project, "GUEST", role)
    moved = {"main": "GUEST", "game": "GAME_BACKGROUND"}.get(role)
    assert owners(project) == [who for who in ("HOST" if who == "PASSER" else moved if who == "GUEST" else who for who in TALK) if who]
    if role == "ignore":
        split(project, "GUEST")
        assert owners(project) == ["HOST" if who == "PASSER" else who for who in TALK]


def test_lines_given_to_somebody_else_before_the_confirmation_stay_theirs():
    """辨識完成時記下的是舊歸屬：確認之前改過的，以確認當時為準。"""
    now = ["GUEST", "HOST", "PASSER", "HOST", "GUEST", "GUEST", "GUEST"]
    project = film(now, cached=TALK)
    confirm(project)
    split(project, "GUEST")
    assert owners(project) == [who if who == "GUEST" else "HOST" for who in now]
    split(project, "PASSER")
    assert owners(project) == now


def test_one_undo_puts_everything_back(tmp_path):
    project = film()
    confirm(project)
    before = everything(project)
    command = split(project, "GUEST")
    after = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


def test_both_halves_of_a_line_split_since_come_back():
    project = film()
    confirm(project)
    command = _splice_split(project, next(cue for cue in project.cues if cue.id == "c4"), 13_000, "第", "4句", None)
    command.redo()
    halves = [cue.id for cue in project.cues if cue.id.startswith("c4")]
    assert len(halves) == 2
    split(project, "GUEST")
    assert sorted(cue.id for cue in project.cues if cue.speaker_id == "GUEST") == sorted(["c1", "c6", *halves])


@pytest.mark.parametrize("cached", [None, TALK])
def test_half_a_line_given_away_before_the_confirmation_stays_given_away(cached):
    project = film(cached=cached)
    _splice_split(project, next(cue for cue in project.cues if cue.id == "c4"), 13_000, "第", "4句", None).redo()
    half = next(cue for cue in project.cues if cue.id.startswith("c4-"))
    half.speaker_id = "HOST"
    before = {cue.id: cue.speaker_id for cue in project.cues}
    confirm(project)
    split(project, "GUEST")
    assert {cue.id for cue in project.cues if cue.speaker_id == "GUEST"} == {"c1", "c4", "c6"}
    split(project, "PASSER")
    assert {cue.id: cue.speaker_id for cue in project.cues} == before


def test_lines_changed_after_the_confirmation():
    """確認之後交給別人的句子留在那個人名下；確認之後新增的留在現在這個人名下。"""
    project = film()
    confirm(project)
    split(project, "PASSER")
    next(cue for cue in project.cues if cue.id == "c4").speaker_id = "PASSER"
    project.cues.append(StudioCue("new", 30_000, 31_000, "新的一句", "HOST", style_id="default"))
    split(project, "GUEST")
    assert owners(project) == ["HOST", "GUEST", "PASSER", "HOST", "PASSER", "PASSER", "GUEST", "HOST"]


@pytest.mark.parametrize("target", ["HOST", "GUEST"])
def test_a_second_confirmation_still_knows_who_said_what(target):
    project = film()
    confirm(project)
    split(project, "GUEST")
    confirm(project, target)
    assert set(owners(project)) == {target}
    split(project, "PASSER")
    split(project, "HOST" if target == "GUEST" else "GUEST")
    assert owners(project) == TALK


@pytest.mark.parametrize("into", ["HOST", "PASSER"])
def test_somebody_merged_on_the_board_before_the_confirmation_can_be_split_off(into):
    project = film()
    command = speaker_edit_command(project, {"GUEST"}, target=into)
    command.redo()
    assert "GUEST" not in owners(project)
    before = everything(project)
    confirmation = confirm(project)
    confirmation.undo()
    assert everything(project) == before
    confirmation.redo()
    split(project, "PASSER")
    assert owners(project) == ["HOST" if who == "GUEST" else who for who in TALK]
    split(project, "GUEST")
    assert owners(project) == TALK


ORDERS = {"cut first": "cut confirm PASSER whole", "confirmed first": "confirm cut PASSER whole", "split at the end": "confirm cut whole PASSER",
          "whole again before the split": "cut confirm whole PASSER", "confirmed twice": "confirm cut GUEST confirm PASSER whole"}


@pytest.mark.parametrize("order", ORDERS.values(), ids=ORDERS)
@pytest.mark.parametrize("cut", CUTS)
def test_a_highlight_cut_in_between_makes_no_difference(cut, order):
    """精華沒收進去的句子返回完整錄影時，也要回到拆開的那個人名下；時間、譯文和逐字時間都和沒剪過一樣。"""
    straight, project = recording(), recording()
    whole = rows(straight)
    confirm(straight)
    split(straight, "PASSER")
    for step in order.split():
        if step == "confirm":
            confirm(project)
        elif step == "cut":
            highlight(project, cut)
            assert len(project.cues) < len(whole)
        elif step == "whole":
            restore_full_sequence_command(project).redo()
        else:
            split(project, step)
    assert rows(project) == rows(straight)
    split(project, "GUEST")
    assert rows(project) == whole


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    opened = []

    def show(path):
        page = SubtitleStudioPage()
        monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
        page.open_project(path)
        dialog = SpeakerManagerDialog(page)
        dialog.show()
        dialog.refresh()
        opened.append((page, dialog))
        return page, dialog

    yield show
    for page, dialog in opened:
        dialog.close()
        page.close_page()
        page.deleteLater()


def split_menu(dialog, key):
    menu = QMenu()
    dialog._card_fill_split_menu(type("Card", (), {"data": dialog._data[key]}), menu)
    return menu


def test_the_split_menu_of_a_project_saved_and_opened_again(tmp_path, window):
    """整條路：說話人管理按「确认全片只有一人」、存檔、重開、逐一拆開、存檔再重開。"""
    page, dialog = window(save_project(film(), tmp_path / "people.2byteproj"))
    dialog._confirm_single_identity()
    page, dialog = window(save_project(page.project, tmp_path / "one.2byteproj"))
    for left in (2, 1):
        menu = split_menu(dialog, "HOST")
        assert len(menu.actions()) == left
        menu.actions()[0].trigger()
        dialog.refresh()
    assert owners(page.project) == TALK and not split_menu(dialog, "HOST").actions()
    again = load_project(save_project(page.project, tmp_path / "three.2byteproj"))
    assert owners(again) == TALK and {speaker.id: speaker.name for speaker in again.speakers} == {"HOST": "主播", "GUEST": "来宾", "PASSER": "路人"}
