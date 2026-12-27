"""「确认全片只有一人」：每一句都歸給同一個人，內容、時間、外觀都不變；復原後不留痕跡；之後拆開，字幕要回到原來的人。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.single_speaker import confirm_single_speaker_command
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, SubtitleStyle, load_project,
                                                save_project, speaker_record)
from twobyteasr.recognition.speaker_recovery import candidate_snapshot
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.studio.studio_ui import SpeakerManagerDialog, SubtitleStudioPage

APP = QApplication.instance() or QApplication([])
TALK = ["HOST", "GUEST", "PASSER", "HOST", "GUEST", "PASSER", "GUEST"]
LOOKS = ["red", "gone", "gone", "blue", "gone", "blue", "gone"]                                   # gone：樣式已經刪掉，畫面用說話人的樣式


def film(recorded=True):
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who, style_id=look)
            for rank, (who, look) in enumerate(zip(TALK, LOOKS))]
    project = SubtitleProject(StudioMedia("D:/rec.flv", duration_ms=60_000), cues=cues, styles=[
        SubtitleStyle("default", "默认"), SubtitleStyle("red", "红", primary_color="#FF0000"), SubtitleStyle("blue", "蓝", font_size=70)],
        speakers=[StudioSpeaker("HOST", "主播", color="#AA3344", style_id="red"), StudioSpeaker("GUEST", "来宾", color="#33AAFF", style_id="blue"),
                  StudioSpeaker("PASSER", "路人", color="#FFAA33")])
    project.validate()
    if recorded:
        project.studio_state["speaker_track_order"] = ["PASSER", "HOST", "GUEST"]
        project.studio_state["speaker_roles"] = {"grouped": True, "expanded": True, "manual": {"PASSER": "secondary"}}
        project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
            [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues],
            source="filetrans"), "allow_raw_recovery": False, "needs_confirmation": True, "unconfirmed_candidates": sorted(set(TALK))}
        project.generation_metadata["speaker_organization"] = {"note": "其他紀錄", "decisions": {"OLD": "ignore"}}
    return project


def drawn(project):
    """匯出的字幕檔裡每一句的時間、文字，以及實際用的字體、大小、顏色、位置。"""
    text = compile_ass(project).splitlines()
    looks = dict(line.split(":", 1)[1].strip().split(",", 1) for line in text if line.startswith("Style:"))
    rows = [line.split(":", 1)[1].split(",", 9) for line in text if line.startswith("Dialogue:")]
    return sorted((row[1], row[2], looks[row[3]], row[9]) for row in rows)


def everything(project):
    """整個工程；存檔時間本來就會變，不比。"""
    return copy.deepcopy(({**project.to_dict(), "updated_at": None}, project.studio_state, project.generation_metadata))


@pytest.mark.parametrize("target", [None, "HOST", "GUEST", "PASSER"])
@pytest.mark.parametrize("recorded", [True, False])
def test_every_line_changes_owner_and_nothing_else(tmp_path, target, recorded):
    project = film(recorded)
    before, look = everything(project), drawn(project)
    assert len({row[2] for row in look}) > 1
    kept = {speaker.id: speaker_record(speaker) for speaker in project.speakers}
    lines = [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues]
    command = confirm_single_speaker_command(project, target_id=target)
    assert everything(project) == before
    command.redo()
    assert not command.error
    target = target or "HOST"
    after = everything(project)
    assert {cue.speaker_id for cue in project.cues} == {target}
    assert [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues] == lines
    assert {speaker.id: speaker_record(speaker) for speaker in project.speakers} == {target: {**kept[target], "is_host": True}}
    assert drawn(project) == look
    assert project.studio_state["speaker_track_order"] == [target]
    project.validate(owned=True)
    again = load_project(save_project(project, tmp_path / "one.2byteproj"))
    assert drawn(again) == look and [speaker.id for speaker in again.speakers] == [target]
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


@pytest.fixture
def window(tmp_path, monkeypatch):
    """開啟工程並打開說話人管理視窗。"""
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


def test_nobody_has_to_be_confirmed_afterwards(tmp_path, window):
    page, dialog = window(save_project(film(), tmp_path / "people.2byteproj"))
    dialog._confirm_single_identity()
    dialog.refresh()
    assert [speaker.id for speaker in page.project.speakers] == ["HOST"]
    evidence = page.project.generation_metadata["speaker_recovery"]
    assert not evidence["needs_confirmation"] and not evidence["unconfirmed_candidates"]
    assert page.project.generation_metadata["speaker_organization"]["note"] == "其他紀錄"
    page.undo_stack.undo()
    assert [cue.speaker_id for cue in page.project.cues] == TALK


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "确认全片只有一人之後按「拆开」：畫面說可以復原、顯示成功，但一句字幕都沒有回到那個人名下，而且「拆开」選項從此消失"))
@pytest.mark.parametrize("who", ["GUEST", "PASSER"])
def test_splitting_someone_off_again_gives_back_their_lines(tmp_path, window, who):
    page, dialog = window(save_project(film(), tmp_path / "people.2byteproj"))
    dialog._confirm_single_identity()
    page, dialog = window(save_project(page.project, tmp_path / "later.2byteproj"))
    offered = [label for label, _name in dialog._data["HOST"]["merged"]]
    if who not in offered:
        pytest.fail("沒有「拆开」可選")
    dialog._set_role(who, "unconfirmed")                                                          # 選單「拆开」做的事
    dialog.refresh()
    if who in [label for label, _name in dialog._data["HOST"]["merged"]]:
        return                                                                                     # 沒有假裝成功也可以
    assert [cue.id for cue in page.project.cues if cue.speaker_id == who] == [f"c{rank}" for rank, name in enumerate(TALK) if name == who]
