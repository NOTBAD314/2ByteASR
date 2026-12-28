"""背景工作做完時，常常是它自己最後放手。那一刻不准去動視窗的訊號連線：Qt 的連線只能在畫面的執行緒上拆，
在別的執行緒上拆會讓整個程式卡死或閃退（匯出字幕剛完成時，沒存的內容就沒了）。按取消、關掉視窗時照樣要停下來。"""
import json
import os
import threading
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import SIGNAL, QCoreApplication, QEvent
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from tests.puppet_fakes import quiet_hooks  # noqa: F401
from tests.test_export_subtitle_files_20261220 import make, make_project  # noqa: F401
from tests.test_puppet_face_lines import page  # noqa: F401
from tests.test_puppet_project import data_root  # noqa: F401

APP = QApplication.instance() or QApplication([])
WORKERS = ("subtitle-export-", "OptionalFont", "caption-lively-marks", "puppet-auto-faces")


def wait(ready, seconds=20):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "timed out"
        APP.processEvents()
        time.sleep(.005)


def connected(window, signal):
    return window.receivers(SIGNAL(signal))


@pytest.fixture
def last(monkeypatch):
    """The work is done, but its thread ends only when the test says so: it is the last to hold on to what it used."""
    let_go, threads = threading.Event(), []

    class Thread(threading.Thread):
        def __init__(self, *args, target=None, name=None, **more):
            work = target
            if str(name).startswith(WORKERS):
                threads.append(self)

                def work(*given, target=target):
                    target(*given)
                    let_go.wait(30)
            super().__init__(*args, target=work, name=name, **more)
    monkeypatch.setattr(threading, "Thread", Thread)

    def end():
        assert len(threads) == 1 and threads[0].is_alive()
        let_go.set()
        threads[0].join(10)
        assert not threads[0].is_alive()
    yield end
    let_go.set()


@pytest.fixture
def here(monkeypatch):
    """The export runs in this process, so that the thread and not a second program does the work."""
    from twobyteasr.exports.subtitle_export_task import SubtitleExportTask as Task
    monkeypatch.setattr(Task, "_run_process", Task._run)
    return Task


def studio_dialog(tmp_path, monkeypatch):
    from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
    dialog = SubtitleExportDialog(make_project(tmp_path, count=3), tmp_path / "p.2byteproj", export_on_accept=True)
    dialog.show()
    return dialog, dialog._accept


def completion_dialog(tmp_path, monkeypatch):
    from twobyteasr.exports import completion_export
    dialog = completion_export.CompletionExportDialog(make_project(tmp_path, count=3), "直播")
    monkeypatch.setattr(completion_export.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    dialog.show()
    return dialog, dialog.export_button.click


@pytest.mark.parametrize("window", [studio_dialog, completion_dialog])
def test_an_export_that_ends_does_not_touch_its_window(window, tmp_path, monkeypatch, here, last):
    dialog, export = window(tmp_path, monkeypatch)
    export()
    wait(lambda: dialog._subtitle_task is None)
    assert dialog.artifacts and all(item.path.is_file() for item in dialog.artifacts)
    before = connected(dialog, "destroyed(QObject*)")
    last()
    assert connected(dialog, "destroyed(QObject*)") == before
    dialog.deleteLater()


def test_an_export_from_the_export_page_does_not_touch_the_page(make, here, last):
    app, create = make
    window = create()
    window._export_subtitles()
    wait(lambda: window._subtitle_task is None)
    assert window._last_subtitle_artifacts
    before = connected(window, "destroyed(QObject*)")
    last()
    assert connected(window, "destroyed(QObject*)") == before


@pytest.mark.parametrize("window", [studio_dialog, completion_dialog])
def test_an_export_still_stops_when_its_window_is_gone(window, tmp_path, monkeypatch, here):
    going, run = threading.Event(), here._run

    def slow(self):
        going.wait(20)
        run(self)
    monkeypatch.setattr(here, "_run_process", slow)
    dialog, export = window(tmp_path, monkeypatch)
    export()
    task = dialog._subtitle_task
    assert not task.cancel.is_set()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    try:
        assert task.cancel.is_set()
    finally:
        going.set()
    wait(task.done.is_set)
    assert not task.artifacts and not list(tmp_path.glob("*.srt"))


def font_panel(monkeypatch, install):
    """The panel with its download running; its button can be pressed once it has looked whether the font is there."""
    from twobyteasr.caption_design import title_fonts
    from twobyteasr.studio.title_controls import ArtControls
    monkeypatch.setattr(title_fonts, "wenkai_installed", lambda: False)
    monkeypatch.setattr(title_fonts, "install_wenkai", install)
    panel = ArtControls(None)
    button = panel.findChild(QPushButton, "aiWenkaiInstall")
    wait(button.isEnabled)
    button.click()
    return panel, button


def test_the_font_download_does_not_touch_its_panel(monkeypatch, last):
    asked = []
    panel, button = font_panel(monkeypatch, lambda cancel_check: asked.append(cancel_check()))
    wait(lambda: panel.stop is None)
    assert asked == [False] and not button.isEnabled()
    before = connected(panel, "destroyed(QObject*)")
    last()
    assert connected(panel, "destroyed(QObject*)") == before
    panel.deleteLater()


def test_the_font_download_stops_when_its_panel_is_gone(monkeypatch):
    stopped = threading.Event()

    def install(cancel_check):
        end = time.monotonic() + 20
        while not cancel_check() and time.monotonic() < end:
            time.sleep(.005)
        if cancel_check():
            stopped.set()
    panel, _button = font_panel(monkeypatch, install)
    panel.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert stopped.wait(10)


@pytest.fixture
def progress(monkeypatch):
    """The progress windows that were opened."""
    from twobyteasr.app import busy_dialog
    opened = []

    class Dialog(busy_dialog.BusyDialog):
        def __init__(self, *args, **more):
            super().__init__(*args, **more)
            opened.append(self)
    monkeypatch.setattr(busy_dialog, "BusyDialog", Dialog)
    return opened


def mark_captions(tmp_path, monkeypatch, answer):
    """Run「AI 生動標記」with ``answer(cancel_check)`` in place of the AI; returns what was said at the end."""
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.design import studio_theme
    from twobyteasr.providers import llm_config
    from twobyteasr.studio import lively_marks
    said, project = [], make_project(tmp_path, count=3)
    monkeypatch.setattr(type(GLOBAL_PROVIDER_REGISTRY), "settings", lambda self: SimpleNamespace())
    monkeypatch.setattr(llm_config, "text_ai_key_missing", lambda *a: False)
    monkeypatch.setattr(studio_theme, "studio_message_box", lambda *a, **k: said.append(a[-1]))
    monkeypatch.setattr(lively_marks, "request_lively_marks",
                        lambda rows, *, cancel_check, **more: answer(cancel_check) or lively_marks.LivelyResult({}))
    window = QWidget()
    window.project, window.selected_cue_ids = project, lambda: []
    window.session = SimpleNamespace(project=project, selected_cue_id="", undo_stack=QUndoStack(window))
    window.show()
    lively_marks.run_lively_marks(window)
    return window, said


def test_marking_captions_does_not_touch_its_progress_window(tmp_path, monkeypatch, progress, last):
    window, said = mark_captions(tmp_path, monkeypatch, lambda cancelled: None)
    wait(lambda: said)
    before = connected(progress[0], "canceled()")
    last()
    assert connected(progress[0], "canceled()") == before
    window.deleteLater()


def test_marking_captions_still_stops_at_cancel(tmp_path, monkeypatch, progress):
    stopped = []

    def answer(cancelled):
        end = time.monotonic() + 20
        while not cancelled() and time.monotonic() < end:
            time.sleep(.005)
        stopped.append(cancelled())
    window, said = mark_captions(tmp_path, monkeypatch, answer)
    progress[0].canceled.emit()
    wait(lambda: said)
    assert stopped == [True]
    window.deleteLater()


def test_choosing_faces_does_not_touch_its_progress_window(page, monkeypatch, progress, last):
    from twobyteasr.studio import puppet_auto_faces, puppet_entry
    results = []
    monkeypatch.setattr(puppet_entry, "notice", lambda *a: None)
    answer = json.dumps({"faces": [{"cue_id": "c1", "expression": "happy", "strength": .8}]})
    ai = SimpleNamespace(complete=lambda messages, **more: answer)      # keeps nothing of what it was given
    assert puppet_auto_faces.start(page, provider=ai, done=results.append, ui=True) == ""
    wait(lambda: results)
    assert results[0]["placed"] == 1
    before = connected(progress[0], "canceled()")
    last()
    assert connected(progress[0], "canceled()") == before


def test_choosing_faces_still_stops_at_cancel(page, monkeypatch, progress):
    from twobyteasr.studio import puppet_auto_faces, puppet_entry
    results, asked = [], []
    monkeypatch.setattr(puppet_entry, "notice", lambda *a: None)

    def complete(messages, *, cancel_check, **more):
        end = time.monotonic() + 20
        while not cancel_check() and time.monotonic() < end:
            time.sleep(.005)
        asked.append(cancel_check())
        raise RuntimeError("stopped")
    assert puppet_auto_faces.start(page, provider=SimpleNamespace(complete=complete), done=results.append, ui=True) == ""
    progress[0].canceled.emit()
    wait(lambda: results)
    assert asked == [True] and results[0].get("placed", 0) == 0
