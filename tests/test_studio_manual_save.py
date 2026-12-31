"""Formal save durability and GUI responsiveness at the real controller boundary."""
import json
import threading
import time
from pathlib import Path
from types import MethodType, SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects.autosave_deadline import AutosaveDeadline
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
    project_backup_path, save_autosave_revision, save_project,
)
from twobyteasr.projects.studio_project_controller import StudioProjectController
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.studio_save import (
    cancel_navigation_after_save, capture_manual_save, defer_navigation_until_saved,
)
from twobyteasr.projects.studio_session import StudioSession


class _Page(QWidget):
    def __init__(self, project, target):
        super().__init__()
        self.session = StudioSession(project=project, project_path=target, undo_stack=QUndoStack(self))
        self._revision_store = StudioRevisionStore(project)
        self._autosave_timer = QTimer(self)
        self._autosave_deadline = AutosaveDeadline()
        self.save_state = QLabel("", self)
        self._recovered_autosave_pending = False
        self._canvas_editor = None
        self.scheduled = 0
        self.errors = []
        self.project_controller = StudioProjectController(self, self.session)

    @property
    def project(self):
        return self.session.project

    @property
    def undo_stack(self):
        return self.session.undo_stack

    def _capture_studio_state(self):
        self.project.studio_state["playhead_ms"] = 350

    def _schedule_autosave(self):
        self.scheduled += 1

    def save(self):
        self.project_controller.save(message_box_fn=lambda *args: self.errors.append(str(args[-1])))


def drain(page):
    deadline = time.monotonic()+10
    while time.monotonic()<deadline:
        QApplication.processEvents()
        time.sleep(.002)
        queue = getattr(page, '_persistence_queue', None)
        if queue is None or not queue.busy:
            QApplication.processEvents()
            return
    raise AssertionError('persistence did not finish')


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def page(app, tmp_path):
    project = SubtitleProject(
        media=StudioMedia(path="", duration_ms=2_000),
        cues=[StudioCue("cue-a", 100, 900, "before", speaker_id="speaker-a")],
        speakers=[StudioSpeaker("speaker-a", "host", hidden=True, is_host=True)],
        asr_evidence={"local-private-evidence": {"text": "before"}},
    )
    target = save_project(project, tmp_path / "save.2byteproj")
    widget = _Page(project, target)
    widget.undo_stack.push(QUndoCommand("edited"))
    project.cues[0].text = "after direct edit"
    yield widget
    widget.deleteLater()
    app.processEvents()


def test_formal_save_slow_disk_keeps_timers_and_defers_navigation(page, monkeypatch):
    import twobyteasr.projects.studio_project as persistence
    original = persistence._atomic_json_blob_write
    workers, ticks, navigation = [], [], []
    gui_thread = threading.get_ident()
    def slow_write(path, content):
        workers.append(threading.get_ident())
        time.sleep(.22)
        return original(path, content)
    monkeypatch.setattr(persistence, '_atomic_json_blob_write', slow_write)
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda:ticks.append(time.perf_counter()))
    timer.start()
    target = page.session.project_path
    old_bytes = target.read_bytes()
    started = time.perf_counter()
    allowed = ProjectDirtyGuard(page).confirm('关闭', choice_provider=lambda _:DirtyGuardChoice.SAVE,
        on_saved=lambda:navigation.append('ready'))
    assert time.perf_counter()-started < .15
    assert allowed is False and page._manual_save_in_progress
    assert QApplication.activeModalWidget() is None
    QTimer.singleShot(50,page.save)
    drain(page)
    timer.stop()
    assert navigation == ['ready']
    assert len(ticks)>=10 and max(b-a for a,b in zip(ticks,ticks[1:])) < .15
    assert all(t!=gui_thread for t in workers)
    assert page.errors==[] and page.undo_stack.isClean()
    assert project_backup_path(target).read_bytes()==old_bytes
    loaded=load_project(target)
    assert loaded.cues[0].text=='after direct edit'
    assert loaded.speakers[0].hidden and loaded.speakers[0].is_host
    assert loaded.studio_state['playhead_ms']==350


def test_formal_save_failure_preserves_formal_copy_and_stays_dirty(page, monkeypatch):
    import twobyteasr.projects.studio_project as persistence
    target = page.session.project_path
    original = target.read_bytes()

    def fail_write(*args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(persistence, "_atomic_json_blob_write", fail_write)
    allowed = ProjectDirtyGuard(page).confirm(
        "关闭", choice_provider=lambda _: DirtyGuardChoice.SAVE)
    drain(page)
    assert allowed is False
    assert target.read_bytes() == original
    assert project_backup_path(target).read_bytes() == original
    assert not page.undo_stack.isClean()
    assert page.errors == ["simulated disk failure"]
    assert page.scheduled == 1
    assert page.isEnabled() and not page._manual_save_in_progress


def test_formal_save_as_failure_does_not_install_unsaved_path(page, monkeypatch, tmp_path):
    import twobyteasr.projects.studio_project as persistence
    from PySide6.QtWidgets import QFileDialog
    page.session.project_path = None
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *args: (str(tmp_path / "failed.2byteproj"), ""))
    monkeypatch.setattr(persistence, "_atomic_json_blob_write",
                        lambda *args: (_ for _ in ()).throw(OSError("full")))
    page.save()
    drain(page)
    assert page.session.project_path is None
    assert not page.undo_stack.isClean()


@pytest.mark.parametrize('event,output_kind,saved', [
    ('success', 'video', True), ('success', 'audio', False),
    ('failure', 'video', False), ('cancelled', 'video', False),
])
def test_export_completion_uses_formal_save_only_for_video_success(page, monkeypatch, tmp_path,
                                                                  event, output_kind, saved):
    from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    monkeypatch.setattr(StudioExportWorkspace, '_populate_encoders', lambda self: None)
    monkeypatch.setattr(StudioExportWorkspace, '_notify_completed', lambda *args: None)
    monkeypatch.setattr('twobyteasr.exports.studio_export_ui.visible_product_presets', lambda *_: [])
    monkeypatch.setattr('twobyteasr.exports.studio_export_ui.encoder_choices_from_snapshot', lambda *_: ['libx264'])
    workspace = StudioExportWorkspace(page.project, '', page.session.project_path)
    page.project_controller.bind_export_saves(workspace)
    output = tmp_path / 'published.mp4'
    workspace._last_job = RenderJob('', '', str(output), RenderSettings(output_kind=output_kind))
    workspace._run_generation = 1
    workspace._running = True
    try:
        workspace._receive_run_event(1, event, str(output))
        if saved:
            assert page._manual_save_in_progress
        QApplication.processEvents()
        drain(page)
        assert page.undo_stack.isClean() is saved
        loaded = load_project(page.session.project_path)
        assert loaded.cues[0].text == ('after direct edit' if saved else 'before')
        if saved:
            assert ProjectDirtyGuard(page).confirm('关闭', choice_provider=lambda _:
                pytest.fail('saved project must close without prompting'))
        assert QApplication.activeModalWidget() is None
    finally:
        workspace.release_preview()
        workspace.deleteLater()
        QApplication.processEvents()


@pytest.mark.parametrize('scenario', ['success', 'same_path_reopened', 'failure', 'audio'])
def test_queue_video_finishes_after_workspace_closed(page, monkeypatch, tmp_path, scenario):
    from types import SimpleNamespace
    from twobyteasr.exports import studio_export_ui as ui
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
    from PySide6.QtCore import QCoreApplication, QEvent
    finish = threading.Event()
    def runner(*args, **kwargs):
        assert finish.wait(3)
        if scenario == 'failure':
            raise OSError('test encoder failed')
    queue = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path/'queue.json'), runner=runner)
    monkeypatch.setattr(ui, 'get_render_queue', lambda _: queue)
    monkeypatch.setattr(ui, 'validate_export_config', lambda _: None)
    monkeypatch.setattr(ui.StudioExportWorkspace, '_populate_encoders', lambda _: None)
    workspace = ui.StudioExportWorkspace(page.project, '', page.session.project_path)
    page.project_controller.bind_export_saves(workspace)
    output = tmp_path / 'out'
    kind = 'audio' if scenario == 'audio' else 'video'
    job = RenderJob('', '', str(output), RenderSettings(output_kind=kind))
    monkeypatch.setattr(workspace, '_request', lambda _: SimpleNamespace(build=lambda: job))
    monkeypatch.setattr(workspace, '_job', lambda _: job)
    if kind == 'audio':
        from twobyteasr.exports import audio_export_ui
        monkeypatch.setattr(audio_export_ui, 'is_audio', lambda _: True)
    monkeypatch.setattr(workspace, 'export_target', lambda: SimpleNamespace(full_path=output))
    monkeypatch.setattr(workspace, '_confirm_export_preferences', lambda: None)
    target = page.session.project_path
    try:
        assert workspace._enqueue()
        workspace._queue_worker.join(5)
        assert len(queue.jobs()) == 1
        workspace.release_preview()
        workspace.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        if scenario == 'same_path_reopened':
            page.session.close()
            page.session.project_path = target
            page.session.project = load_project(target)
            page.undo_stack.push(QUndoCommand("new session edit"))
        finish.set()
        deadline = time.monotonic() + 3
        while queue.jobs()[0].status in ('Queued', 'Rendering') and time.monotonic() < deadline:
            time.sleep(.005)
        queue.stop()
        assert queue.jobs()[0].status == ('Failed' if scenario == 'failure' else 'Completed')
        drain(page)
        saved = scenario == 'success'
        assert page.undo_stack.isClean() is saved
        assert load_project(target).cues[0].text == ('after direct edit' if saved else 'before')
    finally:
        finish.set()
        queue.stop()


def test_export_save_leaves_active_translation_and_ime_alone(page):
    from types import SimpleNamespace
    page.translation_text = SimpleNamespace(dirty=True, composing=True,
        commit=lambda: pytest.fail('background export committed an active editor'))
    flushes = []
    page._timing_journal = SimpleNamespace(flush=lambda **kwargs: flushes.append(kwargs['wait']))
    page.project_controller.save_after_video_export(page.project, page.session.generation)
    drain(page)
    assert flushes == [False]
    assert not page.undo_stack.isClean() and page.translation_text.composing
    assert load_project(page.session.project_path).cues[0].text == 'after direct edit'


@pytest.mark.parametrize('reason', ['no_path', 'foreign_suffix', 'clean', 'replaced', 'new_session'])
def test_video_export_save_rejects_ineligible_or_replaced_session(page, monkeypatch, reason):
    project, generation = page.project, page.session.generation
    if reason == 'no_path':
        page.session.project_path = None
    elif reason == 'foreign_suffix':
        page.session.project_path = page.session.project_path.with_suffix('.mp4')
    elif reason == 'clean':
        page.undo_stack.setClean()
    elif reason == 'replaced':
        project = SubtitleProject(media=StudioMedia(path=''))
    else:
        generation += 1
    monkeypatch.setattr('twobyteasr.projects.studio_save.request_formal_save', lambda *_args, **_kwargs:
                        pytest.fail('ineligible export must not save'))
    page.project_controller.save_after_video_export(project, generation)


def test_export_save_failure_remains_dirty_without_dialog(page, monkeypatch):
    import twobyteasr.projects.studio_project as persistence
    before = page.session.project_path.read_bytes()
    monkeypatch.setattr(persistence, '_atomic_json_blob_write', lambda *args:
                        (_ for _ in ()).throw(OSError('disk full')))
    page.project_controller.save_after_video_export(page.project, page.session.generation)
    drain(page)
    assert not page.undo_stack.isClean() and page.errors == []
    assert page.session.project_path.read_bytes() == before
    assert '保存失败' in page.save_state.text()


def test_programmatic_edit_during_save_cannot_mark_newer_state_clean(page, monkeypatch):
    import twobyteasr.projects.studio_project as persistence
    original = persistence._atomic_json_blob_write

    def slow_write(path, content):
        time.sleep(.12)
        return original(path, content)

    def newer():
        page.undo_stack.push(QUndoCommand("newer edit"))
        page.project.cues[0].text = "newer committed change"

    monkeypatch.setattr(persistence, "_atomic_json_blob_write", slow_write)
    QTimer.singleShot(30, newer)
    page.save()
    drain(page)
    assert load_project(page.session.project_path).cues[0].text == "after direct edit"
    assert page.project.cues[0].text == "newer committed change"
    assert not page.undo_stack.isClean()
    assert page.scheduled == 1


def test_snapshot_detaches_full_formal_schema_and_preserves_automatic_speaker_flags(page, tmp_path):
    project = page.project
    project.studio_state["review_risks"] = {"transient": "do not save"}
    # Capture following the same viewport step as the controller.
    page._capture_studio_state()
    snapshot = capture_manual_save(page, project, 3)
    expected = project.to_dict()
    expected["updated_at"] = snapshot.updated_at
    payload = snapshot.to_payload()
    payload["studio_state"].pop("review_risks", None)
    assert payload == expected
    project.cues[0].text = "later edit"
    project.speakers[0].hidden = False
    assert snapshot.to_payload()["cues"][0]["text"] == "after direct edit"
    assert snapshot.to_payload()["speakers"][0]["hidden"] is True
    # This is the existing automatic-save API, not the new manual writer.
    autosave, _ = save_autosave_revision(snapshot, base=tmp_path)
    recovered = load_project(autosave)
    assert recovered.speakers[0].hidden is True
    assert recovered.speakers[0].is_host is True


def test_late_save_result_does_not_publish_into_replaced_session(page, monkeypatch):
    import twobyteasr.projects.studio_project as persistence
    original = persistence._atomic_json_blob_write
    old_target = page.session.project_path
    replacement = SubtitleProject(media=StudioMedia(path="", duration_ms=0))
    replacement.validate()

    def slow_write(path, content):
        time.sleep(.12)
        return original(path, content)

    def bypass_navigation_guard():
        page.session.close("programmatic replacement")
        page.session.project = replacement
        page.undo_stack.push(QUndoCommand("replacement edit"))

    monkeypatch.setattr(persistence, "_atomic_json_blob_write", slow_write)
    QTimer.singleShot(30, bypass_navigation_guard)
    page.save()
    drain(page)
    assert page.project is replacement
    assert page.session.project_path is None
    assert not page.undo_stack.isClean()
    assert load_project(old_target).cues[0].text == "after direct edit"



def test_pending_older_autosave_finishes_before_formal_file_without_gui_join(page):
    from twobyteasr.projects.studio_project import recoverable_autosave
    old_revision = page._revision_store._persistence
    page._autosave_write_lock = threading.Lock()
    written = []

    def older_autosave():
        with page._autosave_write_lock:
            time.sleep(.15)
            written.append(save_autosave_revision(
                old_revision, page.session.project_path, session_id="older")[0])

    page._autosave_thread = threading.Thread(target=older_autosave)
    page._autosave_thread.start()
    timeouts = []
    page._autosave_timer.setSingleShot(True)
    page._autosave_timer.timeout.connect(lambda: timeouts.append("new autosave"))
    # Simulate an older completion scheduling its next generation during Save.
    QTimer.singleShot(25, lambda: page._autosave_timer.start(1))
    page.save()
    drain(page)
    assert written and not page._autosave_thread.is_alive()
    assert timeouts == ['new autosave']
    assert not page._autosave_timer.signalsBlocked()
    assert recoverable_autosave(page.session.project_path) is None
    assert load_project(page.session.project_path).cues[0].text == "after direct edit"


def test_invalid_captured_cue_is_rejected_before_replacing_formal_file(page):
    target = page.session.project_path
    old_bytes = target.read_bytes()
    page.project.cues[0].end_ms = -1
    page.save()
    drain(page)
    assert page.errors and "invalid timing" in page.errors[0]
    assert target.read_bytes() == old_bytes
    assert not page.undo_stack.isClean()


def test_save_in_the_leave_prompt_leaves_once_the_save_is_done(page, monkeypatch):
    """2026-11-20 (user): 保存 in 退出工程's prompt saved and stayed in the project; leaving
    took a second click. The save runs in the background queue; the leave resumes after it."""
    import twobyteasr.projects.studio_project as persistence
    from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin
    original = persistence._atomic_json_blob_write
    monkeypatch.setattr(persistence, '_atomic_json_blob_write',
                        lambda path, content: (time.sleep(.15), original(path, content))[1])
    # dirty_guard is a new ProjectDirtyGuard on every read: answer the prompt on the class.
    monkeypatch.setattr(ProjectDirtyGuard, '_prompt', lambda self, _action: DirtyGuardChoice.SAVE)
    left = []

    def show_project_hub(*, skip_dirty_guard=False):
        if not skip_dirty_guard and not page.project_controller.dirty_guard.confirm(
                '关闭当前工程', on_saved=show_project_hub):
            return False
        left.append(skip_dirty_guard)
        return True

    page.show_project_hub = show_project_hub
    page._confirm_leave_project = StudioProjectFlowMixin._confirm_leave_project.__get__(page)
    StudioProjectFlowMixin._request_return_library(page)
    assert left == [] and page._manual_save_in_progress     # still saving: not gone yet
    drain(page)
    assert left == [False]                                   # one leave, after the guard saw it clean
    assert page.errors == [] and page.undo_stack.isClean()


def test_dont_save_in_the_leave_prompt_leaves_at_once(page, monkeypatch):
    from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin
    monkeypatch.setattr(ProjectDirtyGuard, '_prompt', lambda self, _action: DirtyGuardChoice.DISCARD)
    left = []
    page.show_project_hub = lambda *, skip_dirty_guard=False: left.append(skip_dirty_guard)
    page._confirm_leave_project = StudioProjectFlowMixin._confirm_leave_project.__get__(page)
    StudioProjectFlowMixin._request_return_library(page)
    assert left == [True]


@pytest.fixture
def saving_page(page, monkeypatch):
    """A page whose formal save is on the disk thread until page.release is set."""
    import twobyteasr.projects.studio_project as persistence
    original = persistence._atomic_json_blob_write
    page.release, started = threading.Event(), threading.Event()
    page.fail_write = False
    def write(path, content):
        started.set()
        page.release.wait(5)
        if page.fail_write:
            raise OSError('controlled save failure')
        return original(path, content)
    monkeypatch.setattr(persistence, '_atomic_json_blob_write', write)
    page.save()
    assert started.wait(2)
    yield page
    page.release.set()


def _finish_save(page):
    page.release.set()
    drain(page)
    QApplication.processEvents()
    QApplication.processEvents()


@pytest.mark.parametrize('decision', ['latest', 'cancel', 'replace_session'])
def test_save_continuation_is_latest_only_and_revocable(saving_page, decision):
    page, calls = saving_page, []
    assert defer_navigation_until_saved(page, lambda: calls.append('A'))
    assert defer_navigation_until_saved(page, lambda: calls.append('B'))
    QApplication.processEvents()
    assert not calls
    if decision == 'cancel':
        cancel_navigation_after_save(page)
    if decision == 'replace_session':
        page.session.generation += 1
    _finish_save(page)
    assert calls == (['B'] if decision == 'latest' else [])


def test_main_open_during_save_does_not_start_loading_and_resumes_latest(saving_page):
    from twobyteasr.app.ui import MainWindow
    page, calls = saving_page, []
    page._studio_trace = lambda *_args, **_kwargs: None
    window = SimpleNamespace(built_page=lambda _: page, studio_page=page,
                             _open_subtitle_studio=lambda path, **_kwargs: calls.append(path))
    window.open_studio_project = MethodType(MainWindow.open_studio_project, window)
    window.open_studio_project('A')
    window.open_studio_project('B')
    assert not calls and not hasattr(window, '_studio_loading_session')
    _finish_save(page)
    assert calls == ['B']


@pytest.mark.parametrize('failed', [False, True])
def test_opening_after_a_save_waits_for_it_and_stays_put_when_it_fails(saving_page, failed):
    """A failed save keeps the user on the project that is not on disk yet."""
    page, order = saving_page, []
    page.fail_write = failed
    page.errors = SimpleNamespace(append=lambda _text: order.append('error-presented'))
    defer_navigation_until_saved(page, lambda: order.append('open-A'))
    defer_navigation_until_saved(page, lambda: order.append('open-B'))
    assert page._manual_save_in_progress and not order
    _finish_save(page)
    assert not page._manual_save_in_progress
    assert order == (['error-presented'] if failed else ['open-B'])
    assert page.undo_stack.isClean() is not failed
