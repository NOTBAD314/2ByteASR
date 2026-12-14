"""A single isolated Windows Studio session on generated media, including conflict reload."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def run(folder):
    sys.path.insert(0, str(ROOT))
    from twobyteasr.test_isolation import install, install_pytest_network_guard
    install()
    install_pytest_network_guard()
    from PySide6.QtCore import QCoreApplication, QEvent, QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton
    from twobyteasr.projects import studio_project as sp
    from twobyteasr.projects.persistence_queue import queue_for
    from twobyteasr.projects.project_read_cache import identity
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.nested_sequence_ui import nest_selection
    from twobyteasr.timeline.nested_sequences import record_of
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.design import transitions
    from twobyteasr.design.soft_message import SoftMessage
    from twobyteasr.playback.playback_gc_budget import install_gui_thread_collector

    assert sp.studio_data_root().resolve().is_relative_to(folder)
    assert sp.project_library_root().resolve().is_relative_to(folder)
    from twobyteasr import i18n
    i18n._CURRENT_LANGUAGE_CACHE = "zh-Hant"
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(folder / "qsettings"))
    app = QApplication([])
    assert app.platformName() == "windows"
    app.setQuitOnLastWindowClosed(False)
    install_gui_thread_collector(app)
    apply_application_theme(app)
    transitions.install(app)
    errors = []
    def failure(*args):
        traceback.print_exception(*args)
        errors.append(str(args[1]))
    sys.excepthook = failure
    movie = folder / "測試 [A] 01.mp4"
    run_hidden_subprocess([str(ROOT / "tools/ffmpeg/bin/ffmpeg.exe"), "-v", "error", "-nostdin",
                           "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=4", "-f", "lavfi", "-i",
                           "anullsrc=r=48000:cl=stereo:d=4", "-c:v", "libx264", "-preset", "ultrafast",
                           "-threads", "2", "-c:a", "aac", str(movie)],
                          purpose="studio save roundtrip fixture", check=True, timeout=20)
    source = sp.SubtitleProject(media=sp.StudioMedia(str(movie), duration_ms=4000, width=320, height=180),
        cues=[sp.StudioCue("c0", 0, 1450, "original"), sp.StudioCue("c1", 1600, 3100, "第二條")])
    source.validate()
    source.video_tracks.append(sp.VideoTrack("V2", "V2", [
        sp.VideoClip("overlay", source.media_pool[0].asset_id, 0, 2000, 0, 2000, audio_enabled=False)], z_index=1))
    source.validate()
    path = sp.save_project(source, sp.project_library_root() / "存檔" / "測試.2byteproj")
    page = SubtitleStudioPage()
    page.resize(1500, 930)
    page.show()
    page.activateWindow()
    transitions.install_stage_cover(page)
    log = []

    def wait(predicate, name, timeout=18):
        end = time.monotonic() + timeout
        while not predicate():
            app.processEvents()
            if errors or time.monotonic() >= end:
                raise AssertionError((name, errors, page.save_state.text(),
                                      getattr(getattr(page, "_readiness", None), "last_error_detail", "")))
            time.sleep(.003)
        QTest.qWait(120)
        assert not errors, errors

    def click(button):
        assert button.isVisible() and button.isEnabled(), button.objectName()
        QTest.mouseClick(button, Qt.LeftButton)

    def shot(name, widget=page):
        assert widget.window().windowHandle().isExposed()
        image = widget.grab()
        if image.width() > 1440:
            image = image.scaledToWidth(1440, Qt.SmoothTransformation)
        assert image.save(str(folder / (name + ".png")))

    def read(project):
        return [row.text for row in project.cues]

    def check(name, expected, disk=None):
        shown = read(page.project)
        saved = read(sp.load_project(path))
        expected_disk = expected if disk is None else disk
        assert shown == [expected, "第二條"] and saved == [expected_disk, "第二條"], (name, shown, saved)
        log.append(dict(step=name, shown=shown, disk=saved, index=page.undo_stack.index(),
                        clean=page.undo_stack.isClean()))
        print(log[-1], flush=True)
        shot(name)

    def open_file():
        ready = []
        page.open_project(path, on_ready=lambda: ready.append(True))
        wait(lambda: ready, "open")
        assert Path(page.project_path) == path
        page._set_cue_list_view("reading", remember=False)
        page.timeline.set_subtitle_layer("original")
        QTest.qWait(300)

    def save():
        queue = queue_for(page)
        before = queue.jobs_started
        click(page.studio_save_button)
        wait(lambda: queue.jobs_started > before and not queue.busy, "save")
        assert not page._save_conflict and page.undo_stack.isClean(), page.save_state.text()

    def position(project, sequence_id):
        record = record_of(project, sequence_id)
        return next(c for row in record["video_tracks"] for c in row["clips"]
                    if c["id"] == "overlay")["transform"]["position_x"]

    try:
        open_file()
        check("01-open", "original")
        table = page.cue_table
        index = page.cue_model.index(page.cue_model.row_for_cue_id("c0"), 3)
        table.scrollTo(index)
        QTest.qWait(80)
        for event in (QTest.mouseClick, QTest.mouseDClick):
            event(table.viewport(), Qt.LeftButton, pos=table.visualRect(index).center())
        wait(lambda: page._list_inline_editor.is_open, "list editor")
        field = page._list_inline_editor.fields["original"]
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "saved-in-list")
        assert field.toPlainText() == "saved-in-list"
        shot("02-edit")
        save()  # no Enter before clicking the toolbar
        check("03-saved", "saved-in-list")
        click(page.studio_undo_button)
        wait(lambda: read(page.project)[0] == "original", "undo")
        check("04-undo", "original", "saved-in-list")
        click(page.studio_redo_button)
        wait(lambda: read(page.project)[0] == "saved-in-list", "redo")
        check("05-redo", "saved-in-list")
        info = nest_selection(page, {"overlay"})
        assert info, page.save_state.text()
        sid = info["sequence_id"]
        page.timeline.nested_sequence_requested.emit(info["track_id"], info["clip_id"])
        window = page._nested_editors[sid]
        wait(lambda: window.ready, "nested open")
        inner = window.page
        track = next(t.id for t in inner.project.video_tracks if any(c.id == "overlay" for c in t.clips))
        inner._video_transform_committed(track, "overlay", dict(position_x=.75))
        assert inner.undo_stack.canUndo()
        QTest.qWait(150)
        shot("06-child", window)
        click(window.done)
        wait(lambda: sid not in page._nested_editors, "write back")
        assert position(page.project, sid) == .75
        wait(lambda: Path(record_of(page.project, sid)["render"]["path"]).is_file(), "nested render")
        save()
        check("07-nested", "saved-in-list")
        assert position(sp.load_project(path), sid) == .75
        click(page.studio_back_button)
        wait(lambda: page.project is None and page._project_view_state == "hub", "project library")
        shot("08-hub")
        open_file()
        check("09-reopen", "saved-in-list")
        assert position(page.project, sid) == .75 and position(sp.load_project(path), sid) == .75
        assert page.project.project_id == source.project_id
        # A second document writes a different version after this one opens.
        page.cue_controller.set_text("c0", "local-only")
        disk = sp.load_project(path)
        disk.cues[0].text = "external-version"
        sp.save_project(disk, path)
        click(page.studio_save_button)
        wait(lambda: page._save_conflict and not queue_for(page).busy, "conflict")
        check("10-conflict", "local-only", "external-version")

        def choose(confirm):
            seen = []
            def answer():
                # SpringDialog uses its own input guard and nested event loop.
                box = next((item for item in app.topLevelWidgets() if isinstance(item, SoftMessage)
                            and item.isVisible() and item not in seen and item.windowHandle()
                            and item.windowHandle().isExposed()), None)
                if box is None:
                    return
                seen.append(box)
                print("choice", box.objectName(), box.text_label.text(), flush=True)
                if box.objectName() == "studioSaveConflict":
                    shot("11-choices", box)
                    next(b for b in box.findChildren(QPushButton) if b.text() == "重新載入磁碟版本").click()
                else:
                    assert "放棄" in box.text_label.text() and box.reject_button.isDefault()
                    shot("12-confirm", box)
                    (box.accept_button if confirm else box.reject_button).click()
            poll = QTimer(page)
            poll.timeout.connect(answer)
            poll.start(240)
            def dismiss_stuck_dialog():
                if poll.isActive():
                    for item in app.topLevelWidgets():
                        if isinstance(item, SoftMessage) and item.isVisible():
                            item.reject()
            QTimer.singleShot(6000, page, dismiss_stuck_dialog)
            try:
                click(page.studio_save_button)
            finally:
                poll.stop()
            assert len(seen) == 2, (len(seen), errors)

        choose(False)
        check("13-cancel", "local-only", "external-version")
        assert page.undo_stack.canUndo()
        before = page.session.generation
        choose(True)
        wait(lambda: page.session.generation > before and page._readiness.ready, "reload")
        check("14-reloaded", "external-version")
        assert not page._save_conflict and page.undo_stack.isClean() and not page.undo_stack.canUndo()
        assert page.project._studio_disk_version == identity(path)
        assert position(page.project, sid) == .75
        page.cue_controller.set_text("c0", "after-reload")
        save()
        check("15-resaved", "after-reload")

        # With only a historical failure count, retry must display the
        # missing-input row without submitting or rewriting anything.
        from twobyteasr.app.stage_retry_ui import open_failed_stage_review
        previous = identity(path)
        def inspect_retry():
            dialog = page._stage_retry_dialog
            try:
                assert dialog._retry_tasks.isVisible() and dialog._retry_tasks.topLevelItemCount() == 1
                assert not dialog.text_targets.isVisible() and not dialog.terms_libraries.isVisible()
                shot("16-stage-retry", dialog)
            finally:
                dialog.reject()
        QTimer.singleShot(750, page, inspect_retry)
        receipt = open_failed_stage_review(page, {"polishing_summary": {"fallback_cues": 1}})
        assert not receipt["saved"] and identity(path) == previous and not errors
    finally:
        page.close_page()
        page.hide()
        transitions.end_all()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QTest.qWait(250)
        app.shutdown()
    assert not errors, errors
    (folder / "checks.json").write_text(json.dumps(dict(steps=log, position_x=.75, errors=errors),
                                                  ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", action="store_true")
    options = parser.parse_args()
    dest = options.output.resolve()
    assert dest.is_relative_to(ROOT.parents[1] / "tmp") and dest != ROOT.parents[1] / "tmp"
    if options.worker:
        assert Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() == dest / "data"
        run(dest)
    else:
        from isolated_windows_desktop import run_on_desktop
        dest.mkdir(parents=True, exist_ok=False)
        env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(dest / "data"), QT_QPA_PLATFORM="windows",
                   TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1", PYTHONDONTWRITEBYTECODE="1")
        code = run_on_desktop([sys.executable, "-B", "-X", "utf8", "-u", __file__, "--worker", "--output", dest],
                              cwd=ROOT, env=env, output=dest, timeout=100)
        print((dest / "stdout.log").read_text(encoding="utf8"))
        print((dest / "stderr.log").read_text(encoding="utf8")[-2400:])
        if not code and not (dest / "checks.json").exists():
            raise SystemExit("Verification ended before the final read-back")
        raise SystemExit(code)
