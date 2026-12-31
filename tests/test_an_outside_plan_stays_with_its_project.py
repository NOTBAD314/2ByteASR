"""外部 AI 的修改計畫只能寫進它預覽時的那個工程。

複製出來的工程檔和原檔有同一個工程 ID，字幕 ID 也一樣。計畫提出後切到另一個工程（或把同一個工程
重新打開），再按「批准」，都不能把舊計畫的文字寫進現在開著的工程。
"""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.local_mcp.mcp_bridge import BridgeError, McpBridge
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_project)
from twobyteasr.studio.studio_ui import SubtitleStudioPage

AI = {"cue_id": "1", "text": "甲一（AI）", "translation": "A one (AI)"}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def write(folder, texts, translations):
    project = SubtitleProject(
        project_id="copied-file", media=StudioMedia(path=str(folder / "video.mp4"), duration_ms=60_000),
        speakers=[StudioSpeaker("S01", "甲")],
        cues=[StudioCue(str(n), n * 3000, n * 3000 + 1500, text, speaker_id="S01") for n, text in enumerate(texts, 1)],
        generation_metadata={"translations": {str(n): text for n, text in enumerate(translations, 1)}})
    return save_project(project, folder / "work.2byteproj")


@pytest.fixture
def desk(app, tmp_path):
    first = write(tmp_path / "first", ["甲一", "甲二"], ["A one", "A two"])
    second = write(tmp_path / "second", ["乙一", "乙二"], ["B one", "B two"])
    page = SubtitleStudioPage()
    app.processEvents()
    window = QWidget()
    window.built_page = lambda _name: page
    bridge = McpBridge(window)
    bridge.settings = dict(bridge.settings, enabled=True, scope="current", allow_edits=True)

    def go(path):
        page.undo_stack.setClean()
        page.open_project(path)
        app.processEvents()

    go(first)
    yield SimpleNamespace(page=page, window=window, bridge=bridge, first=first, second=second, go=go)
    for dialog in list(bridge._dialogs.values()):
        dialog.close()
    if getattr(bridge, "_production", None) is not None:
        bridge._production.stop("test")
    page.undo_stack.setClean()
    page.close_page()
    page.deleteLater()
    app.processEvents()


def shown(page):
    return [cue.text for cue in page.project.cues], dict(page.project.generation_metadata["translations"])


def ask(desk, plan):
    desk.bridge.op_apply_plan(plan_id=plan["plan_id"])


def approve(desk, plan):
    desk.bridge._dialogs[plan["plan_id"]].approve_button.click()
    return desk.bridge.op_get_plan_status(plan_id=plan["plan_id"])["status"]


def test_a_plan_is_written_into_the_project_it_was_made_for(desk):
    plan = desk.bridge.op_preview_text_edits(edits=[AI])
    ask(desk, plan)
    assert approve(desk, plan) == "applied"
    assert shown(desk.page) == (["甲一（AI）", "甲二"], {"1": "A one (AI)", "2": "A two"})
    desk.page.undo_stack.undo()
    assert shown(desk.page) == (["甲一", "甲二"], {"1": "A one", "2": "A two"})


def test_a_plan_is_not_offered_in_another_project_with_the_same_id(desk):
    plan = desk.bridge.op_preview_text_edits(edits=[AI])
    desk.go(desk.second)
    before = shown(desk.page)
    with pytest.raises(BridgeError) as refused:
        ask(desk, plan)
    assert refused.value.code == "stale" and not desk.bridge._dialogs
    assert shown(desk.page) == before and desk.page.undo_stack.count() == 0


def test_approving_after_the_switch_writes_nothing(desk):
    plan = desk.bridge.op_preview_text_edits(edits=[AI])
    ask(desk, plan)                                              # the question is already on screen
    desk.go(desk.second)
    before = shown(desk.page)
    assert approve(desk, plan) == "stale"
    assert shown(desk.page) == before and desk.page.undo_stack.count() == 0


def test_a_correction_made_before_the_project_was_opened_again_is_kept(desk):
    plan = desk.bridge.op_preview_text_edits(edits=[AI])
    desk.go(desk.second)
    corrected = load_project(desk.first)
    corrected.cues[0].text = "人工改稿"
    corrected.generation_metadata["translations"]["1"] = "typed by hand"
    save_project(corrected, desk.first)
    desk.go(desk.first)
    with pytest.raises(BridgeError) as refused:
        ask(desk, plan)
    assert refused.value.code == "stale"
    assert shown(desk.page) == (["人工改稿", "甲二"], {"1": "typed by hand", "2": "A two"})


def test_the_assistant_in_the_app_is_held_to_the_same_rule(desk):
    from twobyteasr.app.bunny_mcp import _bridge
    own = _bridge(desk.window)                                   # asks no second time: consent was given in the chat
    plan = own.op_preview_text_edits(edits=[AI])
    desk.go(desk.second)
    before = shown(desk.page)
    with pytest.raises(BridgeError) as refused:
        own.op_apply_plan(plan_id=plan["plan_id"])
    own.stop("test")
    assert refused.value.code == "stale"
    assert shown(desk.page) == before and desk.page.undo_stack.count() == 0


def test_a_direct_edit_with_the_revision_of_the_other_project_is_refused(desk):
    look = dict(project_id="copied-file", style={"font_size": 77})
    seen = desk.bridge.op_status()["project"]
    desk.go(desk.second)
    with pytest.raises(BridgeError) as refused:
        desk.bridge._production_call("set_caption_style", dict(look, revision=seen["revision"]))
    assert refused.value.code == "stale_revision" and desk.page.undo_stack.count() == 0
    current = desk.bridge.op_status()["project"]                 # read again, the same edit is taken
    assert desk.bridge._production_call("set_caption_style", dict(look, revision=current["revision"]))["applied"]


def test_the_revision_told_after_opening_a_project_is_the_one_that_counts(desk, monkeypatch, tmp_path):
    from twobyteasr.local_mcp.production import make_production_service
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project, "project_library_root", lambda: tmp_path)
    desk.bridge.settings["scope"] = "library"
    desk.bridge.op_status()
    service = desk.bridge._production = make_production_service(desk.bridge)
    job = service._open_media_project(desk.page, desk.second)
    QApplication.instance().processEvents()
    told = service.jobs[job["job_id"]]["result"]
    assert shown(desk.page)[0] == ["乙一", "乙二"]
    service.require_project(told["project_id"], told["revision"])
