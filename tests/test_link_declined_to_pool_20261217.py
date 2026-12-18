"""2026-12-17 (user): a download that is not placed on the timeline still lands in 素材; the popup's tabs
stay where they are in every mode."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QWidget

from tests.test_link_dialog import Engine, catalog
from tests.test_link_import import bundle, media
from twobyteasr.app.link_download_controller import LinkDownloadController
from twobyteasr.app.link_quick_card import LinkQuickCard
from twobyteasr.projects.link_import import LinkImportCommand, pool_command
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _bundle():
    value = bundle()
    value["media_result"] = media()
    value["manifest"]["media"] = {"sha256": "abc"}
    return value


def test_pool_command_adds_the_file_and_nothing_else():
    project = SubtitleProject(media=StudioMedia(path="", display_name="x"))
    stack = QUndoStack()
    stack.push(pool_command(project, _bundle()))
    (asset,) = project.media_pool
    assert asset.canonical_source.endswith("video.mp4") and asset.duration_ms == 6000
    assert asset.video_metadata["link_source"]["video_id"] == "BaW_jenozKc"
    assert not any(t.clips for t in project.video_tracks) and not any(t.clips for t in project.audio_tracks)
    assert not project.cues
    assert pool_command(project, _bundle()) is None        # there already: no empty undo step
    # Placing it later uses this very asset.
    stack.push(LinkImportCommand(project, _bundle(), media(), position_ms=0))
    assert [a.asset_id for a in project.media_pool] == [asset.asset_id]
    assert sum(len(t.clips) for t in project.video_tracks) == 1
    stack.undo(); stack.undo()
    assert not project.media_pool


def test_captions_alone_add_nothing():
    project = SubtitleProject(media=StudioMedia(path="", display_name="x"))
    value = _bundle()
    value["media_result"] = None
    assert pool_command(project, value) is None


@pytest.mark.parametrize("declined, same_project, pooled", [(True, True, True), (True, False, False)])
def test_a_declined_import_reaches_the_pool_of_its_own_project(app, tmp_path, monkeypatch, declined, same_project, pooled):
    host = QWidget()
    controller = LinkDownloadController(host, engine=Engine(), storage=tmp_path / "queue.json")
    controller.timer.stop()
    project = SubtitleProject(media=StudioMedia(path="", display_name="x"))
    page = SimpleNamespace(project=project, session=SimpleNamespace(generation=3), undo_stack=QUndoStack(),
                           isVisible=lambda: False, save_state=None)
    try:
        monkeypatch.setattr(controller, "page", lambda: page)
        target = dict(kind="current", project_id=project.project_id if same_project else "other", generation=3)
        controller.queue.tasks["task1"] = dict(task_id="task1", video_id="BaW_jenozKc", title="t", state="pending_import",
                                               mode="both", auto_import=not declined, target=target, directory=str(tmp_path))
        monkeypatch.setattr(controller.queue, "events", lambda: [
            dict(task_id="task1", state="pending_import", error="", bundle=_bundle(), terminal=True)])
        controller.poll()
        assert bool(project.media_pool) is pooled
        assert not any(t.clips for t in project.video_tracks)
        assert controller.queue.tasks["task1"]["state"] == "pending_import"       # still to be placed, when wanted
        assert bool(controller.queue.tasks["task1"].get("import_note")) is pooled
    finally:
        controller.shutdown()
        host.close()


@pytest.fixture
def card(app, tmp_path):
    host = QWidget()
    host.resize(1400, 900)
    host.project = SubtitleProject(media=StudioMedia(path="", display_name="x"))
    host.timeline = SimpleNamespace(playhead_ms=12_000, isVisible=lambda: False)
    host.show()
    controller = LinkDownloadController(host, engine=Engine(), storage=tmp_path / "queue.json")
    controller.timer.stop()
    widget = LinkQuickCard(controller, host)
    widget.start("https://youtu.be/BaW_jenozKc")
    widget.set_catalog(catalog())
    for _ in range(4):
        app.processEvents()
    yield widget
    widget.close()
    controller.shutdown()
    host.close()


def test_tabs_and_card_keep_their_place_in_every_mode(app, card):
    seen = set()
    for index in range(card.mode.count()):
        card.mode.setCurrentIndex(index)
        for _ in range(4):
            app.processEvents()
        seen.add((card.mode_segment.mapTo(card, QPoint(0, 0)).y(), card.height(), card.download_button.mapTo(card, QPoint(0, 0)).y()))
        captions = card.mode.currentData() in ("both", "subtitles")
        assert card.subtitle_box.isVisible() and card.chip_host.isEnabled() is captions
        assert bool(card.subtitle_note.text()) is not captions
    assert len(seen) == 1, seen


def test_only_the_chosen_tab_is_lit(app, card):
    for index in (2, 1, 3, 0):
        card.mode.setCurrentIndex(index)
        for _ in range(4):
            app.processEvents()
        image = card.mode_segment.grab().toImage()
        ratio = image.width() / card.mode_segment.width()
        fills = []
        for button in card.mode_segment.buttons:
            at = button.mapTo(card.mode_segment, QPoint(16, button.height() - 5))
            fills.append(image.pixelColor(round(at.x() * ratio), round(at.y() * ratio)).name())
        assert [fill == fills[index] for fill in fills] == [i == index for i in range(4)], (index, fills)


def test_the_card_says_where_the_file_goes(card):
    assert card.download_button.text() == "下载并导入" and "0:12" in card.auto_import.text()
    card.auto_import.setChecked(False)
    assert card.download_button.text() == "下载到素材" and "只进素材" in card.import_note.text()
    assert card.selection()["auto_import"] is False
    card.page.project = None
    card._say_what_follows()
    assert card.download_button.text() == "开始下载"
