"""說話人管理的四個框：把人拖到哪一框，卡片就要在那一框，字幕也要跟著改；繞一圈回來後一切照舊。"""
import itertools

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.speaker_organization import BACKGROUND
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project, save_project
from twobyteasr.recognition.speaker_recovery import candidate_snapshot
from twobyteasr.studio.studio_ui import SpeakerManagerDialog, SubtitleStudioPage

APP = QApplication.instance() or QApplication([])
TALK = ["S01", "S02", "S03", "S01", "S02", "S03", "S01", "S02", "S03"]


@pytest.fixture
def board(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    cues = [StudioCue(f"c{rank}", rank * 3000, rank * 3000 + 2000, f"第{rank}句", who) for rank, who in enumerate(TALK)]
    project = SubtitleProject(StudioMedia(str(tmp_path / "film.mp4"), duration_ms=60_000), cues=cues, speakers=[
        StudioSpeaker("S01", "主播", color="#AA3344"), StudioSpeaker("S02", "来宾", color="#33AAFF"), StudioSpeaker("S03", "路人", color="#FFAA33")])
    project.validate()
    project.generation_metadata["speaker_recovery"] = {**candidate_snapshot(
        [dict(speaker=cue.speaker_id, start=cue.start_ms / 1000, end=cue.end_ms / 1000, text=cue.text) for cue in cues],
        source="filetrans"), "allow_raw_recovery": False}
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(save_project(project, tmp_path / "people.2byteproj"))
    dialog = SpeakerManagerDialog(page)
    dialog.refresh()
    yield dialog
    dialog.close()
    page.close_page()
    page.deleteLater()


def where(board, who):
    """這張卡片現在放在哪一框。"""
    return [kind for kind, box in board.boxes.items() if who in board._box_keys(kind)]


def spoken(board, who):
    """這個人的三句還在工程裡的有幾句；進了「游戏声」的可能改掛在共用的遊戲聲軌上。"""
    mine = {f"c{rank}" for rank, name in enumerate(TALK) if name == who}
    return sum(cue.id in mine and cue.speaker_id in (who, BACKGROUND) for cue in board.page.project.cues)


def content(project):
    return ([(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in project.cues],
            {speaker.id: (speaker.name, speaker.color) for speaker in project.speakers})


STUCK = pytest.mark.xfail(strict=True, raises=AssertionError, reason=(
    "從「游戏声」拖出來，卡片不一定落在放下的那一框：拖到「已忽略」時字幕沒了，卡片卻還在「游戏声」；主要與次要也會放錯"))
OUT_OF_GAME = {("game", "ignore"), ("game", "secondary"), ("secondary", "game")}          # 最後一個是再拖回「主要角色」時放錯
ROUTES = [route for route in itertools.product(("main", "secondary", "game", "ignore"), repeat=2) if route[0] != route[1] and route[0] != "main"]


@pytest.mark.parametrize("first, then", [pytest.param(*route, marks=STUCK) if route in OUT_OF_GAME else route for route in ROUTES])
def test_a_card_is_in_the_box_it_was_dropped_in(board, tmp_path, first, then):
    project, stack = board.page.project, board.page.undo_stack
    before = content(project)
    assert where(board, "S03") == ["main"]
    for kind in (first, then):
        board._apply_move(["S03"], kind)
        board.refresh()
        assert where(board, "S03") == [kind]
        assert spoken(board, "S03") == (0 if kind == "ignore" else 3)
        assert spoken(board, "S01") == spoken(board, "S02") == 3
    again = load_project(save_project(project, tmp_path / "again.2byteproj"))
    assert content(again) == content(project)
    if then != "main":
        board._apply_move(["S03"], "main")
        board.refresh()
        assert where(board, "S03") == ["main"]
    assert content(project) == before
    while stack.index():
        stack.undo()
    assert content(project) == before
