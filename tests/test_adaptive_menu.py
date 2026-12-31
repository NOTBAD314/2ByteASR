"""Studio right-click actions on a synthetic recording and an isolated worker."""
from hashlib import sha256
import os
from pathlib import Path
import time
import wave

import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit

from twobyteasr.design.studio_theme import create_studio_menu
from twobyteasr.design.theme_manager import apply_application_theme
from twobyteasr.glossary import adaptive_service
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio.studio_translation_edit import build_cue_list_menu
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_edit_sequence import EditSequence, VideoSegment, store_sequence
from twobyteasr.timeline.studio_media_pool import sync_primary_video_track_from_sequence


def pump(predicate, timeout=2):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(.01)
    return False


def project_file(tmp):
    path = tmp / "studio.wav"
    tone = np.sin(2 * np.pi * 240 * np.arange(48000) / 16000)
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        output.writeframes((tone * 4000).astype("<i2").tobytes())
    project = SubtitleProject(media=StudioMedia(path=str(path), duration_ms=3000, width=160, height=90))
    project.validate()
    project.speakers = [StudioSpeaker("HOST", name="主播")]
    project.cues = [StudioCue("a", 0, 1300, "十亿之境", "HOST", original_text="十亿之境"),
                    StudioCue("b", 1500, 2800, "好久不见", "HOST", original_text="好久不见")]
    project.generation_metadata.update(language={"code": "zh"}, job_id="test",
        media_identity={"path": str(path), "sha256": sha256(path.read_bytes()).hexdigest()})
    sequence = EditSequence(source_path=str(path), source_duration_ms=3000, video_track_locked=False,
                            segments=[VideoSegment("full", str(path), 0, 3000, 0, 3000)])
    store_sequence(project, sequence)
    sync_primary_video_track_from_sequence(project, sequence)
    ensure_independent_captions(project)
    return save_project(project, tmp / "studio.2byteproj")


def capture(widget, label):
    if directory := os.getenv("TWOBYTEASR_UI_EVIDENCE"):
        assert QApplication.platformName() == "windows"
        assert QTest.qWaitForWindowExposed(widget, 1000)
        QTest.qWait(60)
        folder = Path(directory)
        folder.mkdir(exist_ok=True, parents=True)
        assert widget.grab().save(str(folder / f"studio-{label}-{widget.devicePixelRatioF():.2f}.png"))


def test_studio_menu_tracks_undo_and_explicit_sound(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    apply_application_theme(app, "warm")
    worker = adaptive_service.Engine(tmp_path / "studio.sqlite")
    monkeypatch.setattr(adaptive_service, "_instance", worker)
    assert pump(worker.ready.done)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *a, **k: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *a, **k: None)
    hints = []
    original_hint = page._show_studio_hint

    def hint(text):
        hints.append(str(text))
        original_hint(text)

    monkeypatch.setattr(page, "_show_studio_hint", hint)

    def query(name, *args):
        future = worker.submit(name, *args)
        assert pump(future.done)
        return future.result()

    def menu(key):
        root = create_studio_menu(page.cue_table)
        build_cue_list_menu(page, root, key)
        entry = next(a for a in root.actions() if a.text() == "兔白记忆")
        group = entry.menu()
        actions = {a.text(): a for a in group.actions() if not a.isSeparator()}
        assert {"记住这次纠错…", "标记为正常对白", "标记为背景歌词", "这是剪辑改写，不要学习",
                "查看本句应用的记忆", "撤销自动纠错", "添加到术语库…"} <= actions.keys()
        return root, entry, group, actions

    try:
        ready = []
        page.resize(1420, 815)
        page.show()
        page.open_project(project_file(tmp_path), on_ready=lambda: ready.append(True))
        assert pump(lambda: ready, timeout=4)
        page.select_cue("a")
        assert page.cue_controller.set_text("a", "拾忆之境")
        assert query("summary")["evidence"] == 1, (query("page"), page.undo_stack.memory_observer.errors)
        capture(page, "edited")
        root, entry, group, actions = menu("a")
        root.popup(page.mapToGlobal(QPoint(100, 80)))
        root.setActiveAction(entry)
        group.popup(root.mapToGlobal(root.actionGeometry(entry).topRight()))
        app.processEvents()
        capture(root, "context")
        capture(group, "memory-menu")
        confirmed = []
        original_exec = QDialog.exec

        def show(dialog):
            if dialog.windowTitle() == "记住这次纠错":
                def accept():
                    try:
                        confirmed.extend(f.text() for f in dialog.findChildren(QLineEdit))
                        capture(dialog, "confirm")
                    finally:
                        dialog.accept()
                QTimer.singleShot(80, accept)
            return original_exec(dialog)

        monkeypatch.setattr(QDialog, "exec", show)
        QTest.mouseClick(group, Qt.MouseButton.LeftButton,
                         pos=group.actionGeometry(actions["记住这次纠错…"]).center())
        assert pump(lambda: hints), (confirmed, hints)
        assert confirmed[:2] == ["十亿之境", "拾忆之境"], hints
        project_id = str(page.project.project_id)
        latest = query("latest", project_id, "a")
        assert latest and latest["origin"] == "explicit" and latest["active"], (latest, hints)
        page.undo_stack.undo()
        assert read_cue_by_id(page.project, "a").text == "十亿之境"
        assert query("summary")["evidence"] == 0
        page.undo_stack.redo()
        assert read_cue_by_id(page.project, "a").text == "拾忆之境"
        assert query("latest", project_id, "a")["id"] == latest["id"]
        hints.clear()
        actions["这是剪辑改写，不要学习"].trigger()
        assert pump(lambda: hints)
        assert query("latest", project_id, "a") is None
        page.select_cue("b")
        def choose_mark(label):
            overlay, link, marking, actions = menu("b")
            overlay.popup(page.mapToGlobal(QPoint(120, 90)))
            overlay.setActiveAction(link)
            marking.popup(overlay.mapToGlobal(overlay.actionGeometry(link).topRight()))
            app.processEvents()
            QTest.mouseClick(marking, Qt.MouseButton.LeftButton, pos=marking.actionGeometry(actions[label]).center())
            overlay.close()

        for label, kind in (("标记为背景歌词", "lyrics"), ("标记为正常对白", "speech")):
            hints.clear()
            choose_mark(label)
            assert pump(lambda: hints)
            sound = query("latest", project_id, "b")
            assert sound and sound["intent"] == kind, (hints, sound)
            assert read_cue_by_id(page.project, "b").text == "好久不见"
        assert not worker.failures
        choose_mark("查看本句应用的记忆")
        manager = page.window()._adaptive_memory_dialog
        assert pump(lambda: manager.waiting is None)
        assert manager.isVisible() and manager.tabs.currentIndex() == 1
        assert manager.context == ("", "b", "test")
        manager.close()
        # A recorded application is only reversible when cue ID, text, job
        # and both endpoints still match. The change itself is a real Studio
        # command and a negative observation on exactly that rule.
        def seed(db):
            from twobyteasr.glossary.adaptive_policy import Plan
            db.configure({"mode":"auto","streamer":"测试主播"})
            scope=dict(streamer="测试主播",language="zh")
            db.record([dict(scope,project=f"p{n}",cue="b",node=f"n{n}",media=f"fixture{n}",
                            before="好酒不见",after="好久不见",origin="explicit",kind="homophone")
                       for n in range(3)])
            policy=Plan(db,dict(scope,project=project_id,media=sound["media"]))
            hit=policy.evaluate("好酒不见")
            assert hit["outcome"]=="applied"
            db.log_applications([dict(hit,project=project_id,job="test",media=sound["media"],
                                      cue="b",start_ms=1500,end_ms=2800)],policy.fence)
        query(seed)
        hints.clear()
        choose_mark("撤销自动纠错")
        assert pump(lambda:read_cue_by_id(page.project,"b").text=="好酒不见"),hints
        assert query("summary")["reversed"]==1
        page.undo_stack.undo()
        assert query("summary")["reversed"]==0
        assert read_cue_by_id(page.project,"b").text=="好久不见"
        page.undo_stack.redo()
        assert query("summary")["reversed"]==1
        page.save()
        from twobyteasr.projects.persistence_queue import queue_for
        from twobyteasr.projects.studio_project import load_project
        assert pump(lambda:not queue_for(page).busy,timeout=4)
        assert load_project(tmp_path/"studio.2byteproj").cues[1].text=="好酒不见"
        root.close()
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()
        worker.close()
