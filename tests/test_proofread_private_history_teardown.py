"""2026-12-26 The proofreading page's own undo history, dropped when another project opens.

Its commands hold the history's owner, so the cycle collector takes both. With the commands
cleared first, Python deleted a command and the stack deleted it again (see widget_teardown).
That kills the interpreter, so it runs in a child process, like test_widget_teardown.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = """
import faulthandler, gc, sys
from pathlib import Path
faulthandler.enable()
from twobyteasr.test_isolation import install
install()
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication
app = QApplication([])
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project


def open_new(name):
    project = SubtitleProject(media=StudioMedia(name + ".mp4", duration_ms=9000), speakers=[StudioSpeaker("S01", "A")],
                              cues=[StudioCue(f"c{i}", i * 2000, i * 2000 + 1500, "text", speaker_id="S01",
                                              original_text="text") for i in range(3)])
    path = Path(sys.argv[1]) / (name + ".2byteproj")
    save_project(project, path)
    page.open_task(str(path), project)


page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
page._schedule_local_checks = page._run = lambda *a, **k: None
gc.disable()
for turn in range(4):
    open_new(f"typed{turn}")
    gc.collect(0)  # an ordinary young pass: the history now sits in gen1, its commands will not
    for i in range(3):
        page._edit_committed(f"c{i}", f"typed {turn}")
    assert page._standalone.session.undo_stack.count() == 3
    page._undo()
    open_new(f"next{turn}")
    gc.collect()
    app.processEvents()
print("survived", flush=True)
page.shutdown()
"""


def test_opening_another_project_after_typing_survives_the_collector(tmp_path):
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(tmp_path)], cwd=ROOT,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0 and "survived" in result.stdout, (
        f"exit {result.returncode}\n{result.stdout[-2000:]}\n{result.stderr[-6000:]}")
