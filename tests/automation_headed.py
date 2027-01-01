"""Windows native-desktop acceptance. Run: python -m tests.automation_headed <fresh tmp directory>."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def launch(directory):
    from scripts.isolated_windows_desktop import run_on_desktop
    directory.mkdir(parents=True, exist_ok=False)
    data = directory / "sandbox"
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(data), QT_QPA_PLATFORM="windows",
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1", TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
               PYTHONPATH=str(ROOT), TWOBYTEASR_INVOKER_CWD=str(ROOT),
               LOCALAPPDATA=str(data / "local"), APPDATA=str(data / "roaming"),
               **{"2BYTEASR_USER_DATA_ROOT": str(data / "local")})
    return run_on_desktop([sys.executable, "-X", "utf8", "-u", "-m", "tests.automation_headed",
                           "--child", str(directory)], cwd=ROOT, env=env, output=directory, timeout=210)


def child(directory):
    import quick_start
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from tests.automation_fixtures import movie, offline_env
    from twobyteasr.automation.profile import AutomationProfile, bind_series
    from twobyteasr.projects.series_store import SeriesStore
    from PySide6.QtCore import QMimeData, QPointF, QTimer, QUrl, Qt
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QTextBrowser, QTabWidget

    sys.argv = [str(ROOT / "quick_start.py")]
    options = directory / "offline"
    os.environ.update(offline_env(options))
    series = SeriesStore().create("游戏实况 · 第一季")
    bind_series(series.id, AutomationProfile(name="第一季 · 双格式", language="zh", exports=("srt", "ass"),
                                            style_preset="game", output_dir=str(directory / "exports")))
    sources = [movie(directory / ("文件夹" if i < 3 else "多选") / f"第 {i:02d} 集.mp4", i) for i in range(1, 5)]
    failure, hold = options / "fail-第 02 集", options / "hold-第 03 集"
    failure.touch()
    hold.touch()
    app = QApplication.instance() or QApplication(sys.argv)
    assert app.platformName() == "windows"
    results = dict(platform=app.platformName(), real_user_click=False, input="QTest and Qt drop events", shots=[])

    def write():
        (directory / "check.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")

    def wait(check, why, timeout=30):
        deadline = time.monotonic() + timeout
        while not check():
            if time.monotonic() > deadline:
                raise TimeoutError(why)
            QTest.qWait(40)

    def shot(widget, name, settle=360):
        QTest.qWait(settle)
        assert widget.isVisible() and widget.windowHandle().isExposed(), name
        image = widget.screen().grabWindow(int(widget.winId()))
        assert not image.isNull() and image.save(str(directory / f"{name}.png"))
        results["shots"].append(dict(name=name, hwnd=int(widget.winId()), pixels=[image.width(), image.height()]))
        print(name, flush=True)
        write()

    def click(button):
        assert button.isVisible() and button.isEnabled(), button.text()
        QTest.mouseClick(button, Qt.LeftButton)
        QTest.qWait(140)

    def select(dialog, i):
        tree = dialog.table
        row = dialog.items_by_index[i]
        QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=tree.visualItemRect(row).center())
        assert tree.currentItem() is row

    def drop(dialog, paths, hover=False):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        enter = QDragEnterEvent(dialog.rect().center(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog, enter)
        assert enter.isAccepted()
        if hover:
            shot(dialog, "03-drag")
        deliver = QDropEvent(QPointF(dialog.rect().center()), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(dialog, deliver)
        assert deliver.isAccepted()
        wait(lambda: not dialog.scanning, "directory scan")

    def work():
        window = dialog = None
        try:
            wait(lambda: any(w.isVisible() and hasattr(w, "task_center_button") for w in QApplication.topLevelWidgets()),
                 "home", 30)
            window = next(w for w in QApplication.topLevelWidgets() if w.isVisible() and hasattr(w, "task_center_button"))
            shot(window, "01-home", 1400)
            click(window.task_center_button)
            center = window.user_tasks
            shot(center, "02-entry")
            click(center.automation_button)
            dialog = window.automation_queue
            QTest.qWait(400)
            recipes = dialog.recipes
            recipes.setFocus()
            QTest.keyClick(recipes, Qt.Key_End)
            wait(lambda: dialog.profile.series_id == series.id, "select series", 4)
            def edit():
                editor = QApplication.activeModalWidget()
                try:
                    assert editor.objectName() == "automationProfile"
                    shot(editor, "03-profile")
                    editor.findChild(QTabWidget).setCurrentIndex(2)
                    shot(editor, "03-profile-export")
                    click(editor.bind)
                except BaseException:
                    results["edit_error"] = traceback.format_exc()
                    if editor:
                        editor.reject()
            QTimer.singleShot(650, edit)
            click(dialog.edit)
            assert "edit_error" not in results and "绑定" in dialog.note.text(), results.get("edit_error")
            drop(dialog, [sources[0].parent], True)
            assert len(dialog.rows) == 2
            drop(dialog, sources[2:])
            assert len(dialog.rows) == 4
            shot(dialog, "04-added")
            click(dialog.run_button)
            dialog.close()
            QTest.qWait(500)
            assert not dialog.isVisible() and dialog.busy
            click(window.task_center_button)
            QTest.qWait(260)
            click(window.user_tasks.automation_button)
            assert window.automation_queue is dialog and dialog.isVisible()
            wait(lambda: (options / "calls.jsonl").is_file() and
                 len((options / "calls.jsonl").read_text("utf8").splitlines()) == 3, "third ASR worker", 48)
            select(dialog, 2)
            assert dialog.rows[2]["state"] == "failed"
            shot(dialog, "05-failure")
            click(dialog.pause)
            assert dialog.session.control.paused.is_set()
            shot(dialog, "06-pause")
            click(dialog.cancel)
            wait(lambda: not dialog.busy, "cancel", 32)
            states = [row["state"] for row in dialog.rows.values()]
            assert states == ["done", "failed", "pending", "pending"], states
            results["cancel"] = states
            shot(dialog, "07-cancel")
            failure.unlink()
            hold.unlink()
            select(dialog, 2)
            click(dialog.retry)
            wait(lambda: not dialog.busy, "single retry")
            states = [row["state"] for row in dialog.rows.values()]
            assert states == ["done", "done", "pending", "pending"], states
            results["retry"] = states
            shot(dialog, "08-retry")
            click(dialog.run_button)
            wait(lambda: not dialog.busy, "continue", 50)
            assert all(row["state"] == "done" for row in dialog.rows.values())
            assert dialog.report.isEnabled() and dialog.review.isEnabled()
            click(dialog.report)
            assert "共 4 条" in dialog.report_view.findChild(QTextBrowser).toPlainText()
            shot(dialog.report_view, "09-report")
            assert dialog.report_view.findChild(QTextBrowser).verticalScrollBar().value() == 0
            dialog.report_view.close()
            QTest.qWait(360)
            results["queue"] = str(dialog.store.directory)
            results["report"] = str(dialog.store.directory / "batch-report.md")
            select(dialog, 1)
            shot(dialog, "09-complete")
            row = dialog.rows[1]
            assert row["needs_review"] > 0 and row["review_cue_id"]
            click(dialog.review)
            wait(lambda: window.built_page("studio") is not None and window.studio_page.isVisible()
                 and window.studio_page.project is not None
                 and window.studio_page.selected_cue_id == row["review_cue_id"], "review first cue", 48)
            studio = window.studio_page
            from twobyteasr.studio.studio_readiness import player_surface_ready, player_wait_snapshot
            try:
                wait(lambda: studio._readiness.ready and player_surface_ready(studio)
                     and not getattr(studio, "_empty_playback_state", False)
                     and studio.video._startup_state == "READY" and not studio.video._clock_only
                     and studio.video._media_has_video, "visible review frame", 35)
            finally:
                (directory / "review-state.json").write_text(json.dumps(
                    player_wait_snapshot(studio), ensure_ascii=False, indent=2, default=str), encoding="utf8")
            assert Path(studio.project.media.path) == sources[0]
            results.update(selected_cue=studio.selected_cue_id, source=studio.project.media.path)
            shot(window, "10-review", 1800)
            pixels = directory / "10-review-mpv.png"
            studio.video.controller.screenshot_to_file(str(pixels), mode="window")
            wait(pixels.is_file, "native player capture", 8)
            from PySide6.QtGui import QImage
            image = QImage(str(pixels))
            assert image.width() > 100 and image.height() > 80
            results["player_pixels"] = [image.width(), image.height()]
            trace = studio.subtitle_visibility_trace(reason="batch-review")
            results["visible_cues"] = list(trace.get("rendered_cue_ids", ()))
            assert row["review_cue_id"] in results["visible_cues"], trace
            results["passed"] = True
        except BaseException:
            results.update(passed=False, error=traceback.format_exc())
            traceback.print_exc()
            if dialog is not None:
                results.update(note=dialog.note.text(), rows=dialog.rows)
            for i, widget in enumerate(QApplication.topLevelWidgets()):
                if widget.isVisible() and widget.isWindow() and widget.windowHandle():
                    widget.screen().grabWindow(int(widget.winId())).save(str(directory / f"error-{i}.png"))
        finally:
            write()
            if dialog is not None:
                dialog.session.shutdown()
                dialog.hide()
            if window is not None:
                window.close()
            QTimer.singleShot(800, app.quit)

    QTimer.singleShot(1500, work)
    return quick_start.main()


if __name__ == "__main__":
    out = Path(sys.argv[-1]).resolve()
    if "tmp" not in out.parts:
        raise SystemExit("Use a fresh directory under tmp")
    if "--child" in sys.argv:
        if Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() != out / "sandbox":
            raise SystemExit("Missing isolated profile")
        raise SystemExit(child(out))
    rc = launch(out)
    result = out / "check.json"
    if not result.is_file():
        print((out / "stderr.log").read_text("utf8", errors="replace")[-1800:])
        raise SystemExit(rc or 1)
    data = json.loads(result.read_text("utf8"))
    print(json.dumps(data, ensure_ascii=False, indent=2)[:1800])
    raise SystemExit(rc or int(not data["passed"]))
