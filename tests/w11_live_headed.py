"""Opt-in live recording desktop check: python -m tests.w11_live_headed <new folder under tmp>."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]


def launch(out):
    from scripts.isolated_windows_desktop import run_on_desktop

    out.mkdir(parents=True, exist_ok=False)
    data = out/"sandbox"
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(data), QT_QPA_PLATFORM="windows",
               TWOBYTEASR_SKIP_FIRST_RUN_WIZARD="1", TWOBYTEASR_DISABLE_UPDATE_CHECK="1",
               PYTHONPATH=str(ROOT), TWOBYTEASR_INVOKER_CWD=str(ROOT), TWOBYTEASR_ASR_NEXTGEN="1",
               LOCALAPPDATA=str(data/"local"), APPDATA=str(data/"roaming"),
               PYTHONDONTWRITEBYTECODE="1", **{"2BYTEASR_USER_DATA_ROOT": str(data/"local")})
    rc = run_on_desktop([sys.executable, "-X", "utf8", "-u", "-m", "tests.w11_live_headed", "--child", str(out)],
                        cwd=ROOT, env=env, output=out, timeout=180)
    result = out/"check.json"
    if result.is_file():
        data = json.loads(result.read_text("utf8"))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return rc or int(not data.get("passed"))
    print((out/"stderr.log").read_text("utf8", errors="replace")[-1800:])
    return rc or 1


def child(out):
    import quick_start
    from twobyteasr.test_isolation import install_pytest_network_guard
    install_pytest_network_guard()
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QAction, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog
    from tests.test_w11_live_ingest import movie, recognize
    from twobyteasr.projects.series_store import SeriesStore
    from twobyteasr.recognition import asr
    from twobyteasr.recognition.live_ingest import session_info
    from twobyteasr.timeline.studio_edit_sequence import sequence_of

    sys.argv = [str(ROOT/"quick_start.py")]
    heard = []

    def infer(backend, wav, regions, pcm, seconds):
        assert backend == "sensevoice" and Path(wav).is_file()
        heard.append(len(pcm))
        if len(heard) == 2:
            raise RuntimeError("controlled recognition failure")
        row, = recognize(pcm, 16000)
        return [dict(start=row.start, end=row.end, text=row.text, confidence=row.confidence)]

    asr.transcribe_primary_reference = infer
    raw = movie(out/"input").read_bytes()
    source = out/"OBS 连麦测试.mkv"
    series = SeriesStore().create("双人连麦 · 第一季")
    app = QApplication.instance() or QApplication(sys.argv)
    assert app.platformName() == "windows"
    result = dict(platform=app.platformName(), driver="QTest, injected file picker and local ASR inference",
                  samples=heard, shots=[])

    def write():
        (out/"check.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")

    def wait(check, why, seconds=30):
        until = time.monotonic()+seconds
        while not check():
            if time.monotonic() > until:
                raise TimeoutError(why)
            QTest.qWait(40)
            time.sleep(.005)

    def shot(widget, name):
        QTest.qWait(420)
        assert widget.isVisible() and widget.windowHandle().isExposed()
        pixels = widget.screen().grabWindow(int(widget.winId()))
        assert not pixels.isNull() and pixels.save(str(out/f"{name}.png"))
        result["shots"].append([name, int(widget.winId()), pixels.width(), pixels.height()])
        write()

    def click(button):
        assert button.isVisible() and button.isEnabled(), button.text()
        QTest.mouseClick(button, Qt.LeftButton)
        QTest.qWait(150)

    def work():
        owner = dialog = None
        try:
            wait(lambda: any(w.isVisible() and hasattr(w, "task_center_button")
                             for w in QApplication.topLevelWidgets()), "Home", 45)
            owner = next(w for w in QApplication.topLevelWidgets()
                         if w.isVisible() and hasattr(w, "task_center_button"))
            QTest.qWait(1200)
            click(owner.task_center_button)
            center = owner.user_tasks
            action = center.findChild(QAction, "liveIngest")
            menu = action.parent()
            button = menu.parent()
            menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
            shot(center, "01-task-center")
            shot(menu, "02-live-action")
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
            wait(lambda: getattr(owner, "live_ingest_dialog", None) and
                 not owner.live_ingest_dialog.loading, "Live panel")
            dialog = owner.live_ingest_dialog
            with source.open("wb", buffering=0) as writer:
                size = len(raw)//2
                writer.write(raw[:size])
                QFileDialog.getOpenFileName = lambda *args: (str(source), "")
                click(dialog.file)
                dialog.window_s.setValue(2)
                dialog.series.setCurrentIndex(dialog.series.findData(series.id))
                shot(dialog, "03-ready")
                click(dialog.action)
                wait(lambda: dialog.record and dialog.record.phase == "waiting" and len(heard) == 1,
                     "First committed window while writer open")
                assert dialog.record.progress.draft.is_file() and not dialog.record.progress.project
                shot(dialog, "04-recording")
                click(dialog.action)
                wait(lambda: dialog.record.phase == "paused" and not dialog.run, "Pause")
                writer.write(raw[size:])
                shot(dialog, "05-paused")
                assert len(heard) == 1
                click(dialog.action)
                wait(lambda: dialog.record.phase == "blocked" and not dialog.run, "Unconfirmed window")
                assert session_info(dialog.record.folder)["pending"]
                shot(dialog, "06-retry")
                assert len(heard) == 2
            click(dialog.action)
            click(dialog.finish)
            wait(lambda: dialog.record.phase == "complete" and not dialog.run, "Drain")
            status = session_info(dialog.record.folder)
            assert status["count"] == len(heard)-1 and heard[1] == heard[2]
            result.update(project=str(status["project"]), captions=status["captions"], duration_ms=status["duration_ms"])
            shot(dialog, "07-complete")
            click(dialog.action)
            wait(lambda: owner.built_page("studio") is not None and owner.studio_page.isVisible()
                 and owner.studio_page.project is not None, "Open Studio", 45)
            studio = owner.studio_page
            from twobyteasr.studio.studio_readiness import player_surface_ready
            wait(lambda: studio._readiness.ready and player_surface_ready(studio)
                 and studio.video._startup_state == "READY" and studio.video._media_has_video
                 and not studio.video._clock_only, "Native video", 35)
            assert Path(studio.project.media.path) == source
            assert len(studio.project.cues) == status["captions"]
            assert studio.project.studio_state["series_binding"]["series_id"] == series.id
            result["markers"] = len(sequence_of(studio.project).markers)
            assert result["markers"]
            QTest.qWait(1000)
            shot(owner, "08-open-project")
            image = out/"09-native-player.png"
            studio.video.controller.screenshot_to_file(str(image), mode="window")
            wait(image.is_file, "mpv capture", 8)
            pixels = QImage(str(image))
            assert pixels.width() > 100 and pixels.height() > 80
            result.update(player=[pixels.width(), pixels.height()], passed=True)
        except BaseException:
            result.update(passed=False, error=traceback.format_exc())
            if dialog:
                result.update(note=dialog.note.text(), state=dialog.state.text())
            for index, widget in enumerate(app.topLevelWidgets()):
                if widget.isVisible() and widget.windowHandle():
                    widget.screen().grabWindow(int(widget.winId())).save(str(out/f"error-{index}.png"))
        finally:
            write()
            if dialog:
                dialog.shutdown()
                dialog.hide()
            if owner:
                owner.close()
            QTimer.singleShot(700, app.quit)

    QTimer.singleShot(1450, work)
    return quick_start.main()


if __name__ == "__main__":
    folder = Path(sys.argv[-1]).resolve()
    if "tmp" not in folder.parts:
        raise SystemExit("Use a new output directory under tmp")
    if "--child" in sys.argv:
        if Path(os.environ["TWOBYTEASR_TEST_ROOT"]).resolve() != folder/"sandbox":
            raise SystemExit("Missing isolated desktop profile")
        raise SystemExit(child(folder))
    raise SystemExit(launch(folder))
