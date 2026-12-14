"""One editor's auxiliary writes must not authorize a second editor's saves."""
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QUndoCommand
from PySide6.QtWidgets import QApplication, QWidget, QLabel

from tests.test_studio_manual_save import _Page, drain
from twobyteasr.app.stage_retry_commit import commit_unit_result
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _SaveThread
from twobyteasr.projects import studio_project as files
from twobyteasr.projects.project_read_cache import identity
from twobyteasr.projects.persistence_queue import SaveConflictError
from twobyteasr.recognition.processing_recovery import save_unit_states
from twobyteasr.studio import studio_media_flow as media


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def path(tmp_path):
    source = tmp_path / "測試.mp4"
    source.write_bytes(b"local")
    project = files.SubtitleProject(files.StudioMedia(str(source), duration_ms=3000),
                                    cues=[files.StudioCue("a", 0, 1000, "before")])
    return files.save_project(project, tmp_path / "demo.2byteproj")


class Proofread(QWidget):
    saving_changed = Signal(bool, str, str)
    applied = Signal(str)
    _save_now = GlossaryProofreadPage._save_now
    _flush_save = GlossaryProofreadPage._flush_save
    SAVE_DRAIN_TIMEOUT_MS = 5000

    def __init__(self, page, path):
        super().__init__()
        self._project_path = str(path)
        self._save_timer = QTimer(self)
        self._save_to_result = True
        self._save_thread = None
        self._save_again = False
        self._save_error = ""
        self._live_project = lambda: (page.project, page)
        self.status_label = QLabel(self)
        self._set_status = self.status_label.setText


def auxiliary(page, path, kind, monkeypatch):
    if kind == "proofread":
        pane = Proofread(page, path)
        pane._save_now()
        ok = pane._flush_save()
        if not ok:
            raise OSError(pane._save_error)
        return
    monkeypatch.setattr("twobyteasr.recognition.task_journal.record_optional_result", lambda *args: None)
    unit = dict(project_id=page.project.project_id, stage="grouping", cue_ids=["a"],
                status="completed", key="retry-a")
    if kind == "result":
        commit_unit_result(page, {}, unit)
    else:
        save_unit_states(page.project, {}, [unit], path=path)


def external(path, text="external"):
    other = files.load_project(path)
    other.cues[0].text = text
    files.save_project(other, path)


@pytest.mark.parametrize("kind", ["proofread", "result", "state"])
def test_internal_save_then_manual_and_stale_window(path, kind, monkeypatch):
    page = _Page(files.load_project(path), path)
    stale = _Page(files.load_project(path), path)
    page.project.cues[0].text = "ours"
    page.undo_stack.push(QUndoCommand("edit"))
    auxiliary(page, path, kind, monkeypatch)
    assert files.load_project(path).cues[0].text == "ours"
    assert page.project._studio_disk_version == identity(path)
    page.project.cues[0].text = "next"
    page.undo_stack.push(QUndoCommand("next"))
    page.save()
    drain(page)
    assert not page.errors and files.load_project(path).cues[0].text == "next"
    stale.project.cues[0].text = "stale"
    stale.undo_stack.push(QUndoCommand("edit"))
    stale.save()
    drain(stale)
    assert stale.errors and not stale.undo_stack.isClean()
    assert files.load_project(path).cues[0].text == "next"


@pytest.mark.parametrize("kind", ["proofread", "result", "state"])
def test_internal_save_cannot_replace_an_external_version(path, kind, monkeypatch):
    page = _Page(files.load_project(path), path)
    page.project.cues[0].text = "unsaved"
    page.undo_stack.push(QUndoCommand("dirty"))
    before = page.project._studio_disk_version
    external(path)
    with pytest.raises(OSError):
        auxiliary(page, path, kind, monkeypatch)
    assert page.project._studio_disk_version == before
    assert files.load_project(path).cues[0].text == "external"
    assert page.project.cues[0].text == "unsaved" and not page.undo_stack.isClean()


def test_detached_proofreading_snapshot_loses_race_to_external_writer(path):
    worker = _SaveThread(files.load_project(path), path)
    external(path)
    worker.run()
    assert worker.error
    assert files.load_project(path).cues[0].text == "external"


def test_metadata_probe_finishes_after_the_user_opens_same_project(path, monkeypatch):
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    def probe(_source):
        entered.set()
        assert release.wait(5)
        return dict(width=320, height=180, duration_ms=3000)
    monkeypatch.setattr(media, "probe_media_identity", probe)
    page = SimpleNamespace(project_path=None, project=None, _ensure_project_cover=lambda *a: "",
                           cover_ready_signal=SimpleNamespace(emit=lambda *a: done.set()))
    media.StudioMediaFlowMixin._queue_project_metadata_repair(page, {"path": str(path)})
    try:
        assert entered.wait(4)
        page.project_path = path
        page.project = files.load_project(path)
        editor = _Page(page.project, path)
        editor.project.cues[0].text = "editing"
        editor.undo_stack.push(QUndoCommand("edit"))
    finally:
        release.set()
        assert done.wait(5)
    editor.save()
    drain(editor)
    assert not editor.errors
    assert files.load_project(path).cues[0].text == "editing"


def test_repair_does_not_apply_old_probe_to_new_file(path, monkeypatch):
    done = threading.Event()
    def probe(_source):
        external(path)
        return dict(width=320, height=180)
    monkeypatch.setattr(media, "probe_media_identity", probe)
    page = SimpleNamespace(project_path=None, project=None, _ensure_project_cover=lambda *a: "",
                           cover_ready_signal=SimpleNamespace(emit=lambda *a: done.set()))
    media.StudioMediaFlowMixin._queue_project_metadata_repair(page, {"path": str(path)})
    assert done.wait(5)
    current = files.load_project(path)
    assert current.cues[0].text == "external" and current.media.width != 320
    assert "library_metadata_repaired_at" not in current.studio_state


@pytest.mark.parametrize("phase", ["encoding", "after_publish"])
def test_external_change_during_formal_write_is_never_adopted_as_our_version(path, monkeypatch, phase):
    page = _Page(files.load_project(path), path)
    page.project.cues[0].text = "ours"
    page.undo_stack.push(QUndoCommand("dirty"))
    other = files.load_project(path)
    other.cues[0].text = "theirs"
    replacement = files.save_project(other, path.with_name("replacement.2byteproj"))
    real = files._atomic_json_blob_write

    def overlap(target, data):
        if phase == "encoding":
            replacement.replace(path)
        result = real(target, data)
        if phase == "after_publish":
            replacement.replace(path)
        return result
    monkeypatch.setattr(files, "_atomic_json_blob_write", overlap)
    page.save()
    drain(page)
    assert files.load_project(path).cues[0].text == "theirs"
    assert page.errors and page.project._studio_disk_version != identity(path)
    assert not page.undo_stack.isClean()
    backup = files.project_backup_path(path)
    if phase == "encoding":
        assert not backup.exists(), "a rejected save must not install the external file as our backup"
    else:
        assert files.load_project(backup).cues[0].text == "before"


def test_recognition_delivery_keeps_the_result_separate_if_open_file_changed(path, monkeypatch):
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition import recognition_input
    page = _Page(files.load_project(path), path)
    page._studio_trace = lambda *a, **k: None
    window = SimpleNamespace(studio_page=page)
    external(path)
    delivered = path.with_name("new.2byteproj")
    writes = []
    monkeypatch.setattr(recognition_input, "adoptable_result_path", lambda *args: True)
    def adopt(*args):
        writes.append(path)
        raise RuntimeError("should never reach overwrite")
    monkeypatch.setattr(recognition_input, "adopt_timeline_result", adopt)
    assert MainWindow._adopt_studio_recognition_result(window, str(delivered),
            {"project_path": str(path)}, {}) == (str(delivered), "")
    assert not writes


def test_library_rename_does_not_overwrite_edits_during_prompt(path, monkeypatch):
    from twobyteasr.studio import studio_hub
    page = SimpleNamespace(_refresh_studio_empty_state=lambda: None)
    actions = [object() for _ in range(5)]
    def rename(*args, **kwargs):
        external(path)
        return "new name", True
    monkeypatch.setattr(studio_hub.QInputDialog, "getText", rename)
    monkeypatch.setattr(studio_hub, "studio_message_box", lambda *a, **k: None)
    studio_hub.StudioHubMixin._run_recent_action(page, path, actions[1], actions)
    assert files.load_project(path).cues[0].text == "external"
