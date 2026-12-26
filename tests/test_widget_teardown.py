"""Dialogs and popup combos dropped in a reference cycle (2026-10-14).

Left to Python's cycle collector, a dialog was cleared wrapper by wrapper.
When the ``QWidgetItem`` wrapper of a filled sub-layout went before its
layout, Shiboken handed the item to Python, Python deleted it and the layout
deleted it again: 0xC0000374 on Windows, SIGSEGV on macOS, after all tests had
passed. Which wrapper goes first depends on the generations: a full collection
clears what is still in gen0 before what an earlier gen0 pass moved to gen1.
A heap corruption kills the interpreter, so those cases run in a child
process and assert its exit code.
"""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import shiboken6
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.design.main_ui_popup import FramelessPopupCombo
from twobyteasr.design.widget_teardown import delete_tree_before_collection

ROOT = Path(__file__).resolve().parents[1]

PRELUDE = """
import faulthandler, gc, threading
faulthandler.enable()
from twobyteasr.test_isolation import install
install()
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout
app = QApplication([])
from twobyteasr.recognition import mlx_backend
from twobyteasr.app import guided_setup_dialog, ui
from twobyteasr.design.main_ui_dialogs import SpringDialog
from twobyteasr.design.main_ui_popup import FramelessPopupCombo
# GuidedSetupDialog (app/guided_setup_dialog.py since 2026-10-15) runs the CUDA probe.
guided_setup_dialog.detect_cuda_runtime = lambda: None
mlx_backend.platform_supported = lambda: False


class FilledRowDialog(SpringDialog):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        gc.collect(0)  # an ordinary young pass: this dialog now sits in gen1
        row = QHBoxLayout()
        row.addWidget(QLabel("model"))
        row.addWidget(FramelessPopupCombo())
        layout.addLayout(row)  # PySide wraps row's QWidgetItems now, in gen0
"""


def _run_child(body):
    script = PRELUDE + textwrap.dedent(body) + "\nprint('survived', flush=True)\n"
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0 and "survived" in result.stdout, (
        f"exit {result.returncode:#x}\n{result.stdout[-2000:]}\n{result.stderr[-6000:]}")
    return result.stdout


def test_dialog_whose_items_are_cleared_first_survives_the_collector():
    _run_child("""
        for _ in range(5):
            gc.disable()
            dialog = FilledRowDialog()
            app.processEvents()  # WindowBounds' pending singleShot pins the dialog
            del dialog
            for _ in range(3):
                gc.collect()
            gc.enable()
        assert not [w for w in app.topLevelWidgets() if isinstance(w, FilledRowDialog)]
    """)


def test_guided_setup_dialogs_survive_varied_collection_orders():
    # Each threshold moves the last young pass to a different point of the
    # dialog's construction; before the fix several of them corrupted the heap.
    _run_child("""
        for threshold in range(20, 1520, 13):
            gc.collect()
            gc.set_threshold(threshold, 10**6, 10**6)
            dialog = ui.GuidedSetupDialog()
            gc.disable()
            dialog.close()
            app.processEvents()
            del dialog
            gc.collect()
            gc.enable()
        gc.set_threshold(700, 10, 10)
        assert not [w for w in app.topLevelWidgets() if isinstance(w, ui.GuidedSetupDialog)]
    """)


def test_collection_on_a_worker_thread_deletes_the_dialog_on_the_gui_thread():
    output = _run_child("""
        gc.disable()
        dialog = FilledRowDialog()
        deleted_on = []
        dialog.destroyed.connect(lambda *_: deleted_on.append(threading.current_thread().name))
        app.processEvents()
        del dialog
        collector = threading.Thread(target=gc.collect, name="collector")
        collector.start()
        collector.join()
        print("after worker", deleted_on, flush=True)
        app.processEvents()
        gc.collect()
        gc.enable()
        print("after events", deleted_on, flush=True)
    """)
    assert "after worker []" in output
    assert "after events ['MainThread']" in output


def test_only_python_owned_widgets_are_deleted_by_the_finalizer():
    QApplication.instance() or QApplication([])
    parent = QWidget()
    owned_by_qt = FramelessPopupCombo(parent)
    delete_tree_before_collection(owned_by_qt)
    assert shiboken6.isValid(owned_by_qt)
    standalone = FramelessPopupCombo()
    popup = standalone._popup
    delete_tree_before_collection(standalone)
    assert not shiboken6.isValid(standalone) and not shiboken6.isValid(popup)


# 2026-12-26: the proofreading page's private undo stack. Its commands call back into its owner, so only
# the collector frees them. A command cleared before the stack was deleted by Python and again by the stack.
PROOFREAD = """
import tempfile
from pathlib import Path
from types import SimpleNamespace
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.studio.subtitle_text_targets import text_entries
from twobyteasr.studio.text_edit_submission import submit_text_changes


def project(name="a"):
    return SubtitleProject(
        media=StudioMedia(name + ".mp4", duration_ms=60_000), speakers=[StudioSpeaker("S01", "A")],
        cues=[StudioCue(f"c{i}", i * 3000, i * 3000 + 1500, "text", speaker_id="S01", original_text="text")
              for i in range(3)], generation_metadata={"language": {"code": "zh"}})


def standalone(edits):
    page = _StandalonePage(project())
    gc.collect(0)  # an ordinary young pass: the stack now sits in gen1, its commands will be in gen0
    for number in range(edits):
        entries = {entry.key: entry for entry in text_entries(page.session.project, mode="original")}
        submit_text_changes(page, {"c0": f"edit {number}"}, {"c0": entries["c0"]}, label="x", operation="edit")
    assert page.session.undo_stack.count() == edits
    return page


gc.collect()
gc.disable()
"""


def test_a_private_undo_stack_survives_the_collector():
    _run_child(PROOFREAD + textwrap.dedent("""
        for edits in (0, 1, 2, 3):
            page, gone = standalone(edits), []
            page.session.undo_stack.destroyed.connect(lambda *_: gone.append(True))
            del page
            gc.collect()
            assert gone == [True]
    """))


def test_proofreading_another_project_survives_the_collector():
    _run_child(PROOFREAD + textwrap.dedent("""
        folder = Path(tempfile.mkdtemp())
        paths = [save_project(project(name), folder / f"{name}.2byteproj") for name in "ab"]
        page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
        for number in range(4):
            assert page.open_task(paths[number % 2]) is not False
            gc.collect(0)
            for row in (0, 1):
                page._edit_committed(page._rows[row]["cue_id"], f"edit {number}")
            assert page._standalone.session.undo_stack.count() == 2
            page._undo()
            assert page._rows[1]["base"] != f"edit {number}" and page._rows[0]["base"] == f"edit {number}"
            assert page.open_task(paths[(number + 1) % 2]) is not False
            gc.collect()
            app.processEvents()
        page.shutdown()
        page.close()
    """))


def test_a_private_undo_stack_collected_on_a_worker_thread_dies_on_the_gui_thread():
    output = _run_child(PROOFREAD + textwrap.dedent("""
        page, deleted_on = standalone(2), []
        page.session.undo_stack.destroyed.connect(lambda *_: deleted_on.append(threading.current_thread().name))
        del page
        collector = threading.Thread(target=gc.collect, name="collector")
        collector.start()
        collector.join()
        print("after worker", deleted_on, flush=True)
        app.processEvents()
        gc.collect()
        print("after events", deleted_on, flush=True)
    """))
    assert "after worker []" in output
    assert "after events ['MainThread']" in output
