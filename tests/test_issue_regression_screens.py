"""Window-level cases for public issues #22 and #24, written to outlive timing changes.

The original projects behind both issues are not available; every caption and job here is made
up (尚未重現原案例). Both issues already have tests from their fix, but those read a value at
one instant. The app has since moved that work to the background, so here each step waits for
the state the user waits for.
"""
import json
import os
import threading
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

PATIENCE = 45  # seconds; a slow CI machine needs 8 to open Studio for the first time


def eventually(predicate, what):
    deadline = time.monotonic() + PATIENCE
    while not predicate():
        assert time.monotonic() < deadline, f'still not true after {PATIENCE} s: {what}'
        QTest.qWait(20)


def _split_in_review(tmp_path, monkeypatch, text, cut, terms):
    """Review mode, E to edit, Shift+C at ``cut``: the keys named in #22."""
    from tests.test_editor_review_interaction import focus, key
    from tests.test_review_replay_and_window_bounds import _page
    from twobyteasr.projects.studio_project import StudioCue
    from twobyteasr.subtitle_rules.studio_qc import TerminologyEntry
    app, studio = _page(tmp_path, monkeypatch, [StudioCue('a', 1000, 7000, text), StudioCue('b', 8000, 9000, '好的')])
    studio._qc_terminology = tuple(TerminologyEntry(*term) for term in terms)
    studio._refresh_review_risks(cue_ids={'a'}, sync=True)
    studio._set_cue_filter('all')
    studio.select_cue('a')
    studio._set_review_mode(True)
    studio.timeline.set_subtitle_layer('original')
    focus(studio.timeline)
    QTest.keyClick(studio.timeline, Qt.Key.Key_E)
    editor = studio.subtitle_edit_input
    cursor = editor.textCursor()
    cursor.setPosition(cut)
    editor.setTextCursor(cursor)
    key(editor, Qt.Key.Key_C)
    return app, studio


@pytest.mark.parametrize('left, right', [
    ('正常的一句。', '精凌在这里等候。'),
    ('これは普通です。', '精凌がここにいます。'),
    ('好😀，', '精凌来了'),
], ids=['chinese', 'japanese', 'emoji'])
def test_issue22_the_new_part_is_listed_and_gets_its_own_review_mark(tmp_path, monkeypatch, left, right):
    from twobyteasr.subtitle_rules.current_issues import current_issue_view
    cut = len(left.encode('utf-16-le')) // 2                    # a text cursor counts UTF-16 units
    app, studio = _split_in_review(tmp_path, monkeypatch, left + right, cut, [('精灵', ('精凌',))])
    try:
        part = studio._caption_draft.target.cue_id
        assert part != 'a' and studio.cue_model.row_for_cue_id(part) >= 0
        assert [cue.text for cue in studio.project.cues] == [left, right, '好的']
        marked = lambda cue_id: any(issue.kind == 'terminology_mismatch'  # noqa: E731
                                    for issue in current_issue_view(studio.project).for_cue(cue_id))
        eventually(lambda: marked(part), 'the part with the wrong name is marked for review')
        assert not marked('a')
    finally:
        studio.close_page()
        studio.deleteLater()
        app.processEvents()


@pytest.mark.parametrize('ending', ['cancelled', 'failed', 'success'])
def test_issue24_a_running_job_can_be_found_again_and_ends_in_its_real_state(tmp_path, monkeypatch, ending):
    from PySide6.QtWidgets import QMessageBox, QPushButton
    from tests.test_progress_presentation import _window
    from tests.test_recognition_result_identity import create, media
    from twobyteasr.app.pipeline_worker import PipelineWorker
    from twobyteasr.recognition.service import MediaResult, PipelineEvent, QueueResult, RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(TaskJournal, 'create', lambda *_: None)
    finish = threading.Event()

    def run(worker):
        """A recognition that does no work: one stage, then the wanted ending."""
        job, path = worker.options.job_id, worker.media_paths[0]

        def emit(kind, **values):
            worker.event_received.emit(PipelineEvent(kind=kind, timestamp='', job_id=job, media_path=path, **values))

        emit('media_started', media_index=1, media_total=1)
        emit('stage_started', stage_index=1, stage_total=11, label='统一 16k 音频采样时钟')
        while not finish.wait(.02) and not worker.token.is_cancelled:
            pass
        if ending == 'failed':
            worker.unexpected_error.emit('made-up failure')
            return
        if ending == 'cancelled':
            emit('asr_worker_exited', payload={'backend': 'moss'})
            result = MediaResult(path, 'cancelled', job_id=job)
        else:
            output = create(Path(path), job, target=str(tmp_path / 'result.2byteproj'))
            result = MediaResult(path, 'success', project_path=output['project'],
                                 result_ref_json=output['result_ref_json'], job_id=job)
            emit('media_delivered', payload={'result': {
                'project_path': result.project_path, 'result_ref_json': result.result_ref_json,
                'project_id': json.loads(result.result_ref_json)['project_id']}})
        worker.result_ready.emit(QueueResult((result,), .2, job_id=job))

    monkeypatch.setattr(PipelineWorker, 'run', run)
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.No)
    win = _window()
    app = QApplication.instance()
    monkeypatch.setattr(win, '_show_task_notification', lambda *_: None)
    monkeypatch.setattr(win, '_refresh_home_after_return', lambda: None)
    win.show()
    win._ensure_recognition_page()
    win.media_paths = [str(media(tmp_path, 'made-up.wav'))]
    win._run_in_progress = True
    win._launch_pipeline_worker(RunOptions())
    worker = win.worker
    try:
        # The way the issue describes it: open the editor during recognition, then go Home.
        win._open_subtitle_studio()
        eventually(lambda: win.pages.currentWidget() is win.built_page('studio'), 'Studio is open')
        win._return_to_settings()
        entry = win.active_recognition_entry
        eventually(entry.isVisible, 'Home shows the running job')
        QTest.mouseClick(entry.findChild(QPushButton, 'activeRecognitionProgressButton'), Qt.MouseButton.LeftButton)
        assert win.pages.currentWidget() is win.pages.widget(1)
        assert win.worker is worker and win.cancel_run_button.isEnabled()
        if ending == 'cancelled':
            QTest.mouseClick(win.cancel_run_button, Qt.MouseButton.LeftButton)
            eventually(lambda: worker.token.is_cancelled, 'the cancel button reaches the job')
        finish.set()
        eventually(lambda: not worker.isRunning() and not win._run_in_progress, 'the job is over')
        eventually(lambda: win._recognition_terminal == ending, f'the window knows it ended as {ending}')
        if ending == 'success':
            eventually(lambda: win.progress_percent.text() == '100%', 'the progress page says 100%')
        assert entry.isHidden()
    finally:
        finish.set()
        worker.token.cancel()
        worker.wait(3000)
        win.close()
        win.deleteLater()
        app.processEvents()


def test_issue24_the_report_page_opened_from_settings_takes_text_and_writes_its_file(tmp_path, monkeypatch):
    from zipfile import BadZipFile, ZipFile
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QFileDialog, QPushButton, QWidget
    from twobyteasr.app import application_settings as settings
    from twobyteasr.diagnostics import editor_diagnostics

    QApplication.instance() or QApplication([])
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(editor_diagnostics, 'install_early', lambda: None)
    folder = tmp_path / 'diagnostics'
    folder.mkdir()
    monkeypatch.setattr(editor_diagnostics, 'root_dir', lambda: folder)
    target = tmp_path / 'report.zip'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_args, **_kwargs: (str(target), 'ZIP'))
    owner = QWidget()
    owner.resize(1150, 850)
    owner.show()
    dialog = settings._new_dialog(owner, owner, settings._preferences_snapshot()[0], (),
                                  clear_recent=None, reset_layout=None)
    problems = []

    def written():
        try:
            with ZipFile(target) as bundle:
                return bundle.testzip() is None and 'manifest.json' in bundle.namelist()
        except (OSError, BadZipFile):
            return False

    def use():
        report = None
        try:
            dialog.root_edit.setText('not saved yet')
            button = next(item for item in dialog.findChildren(QPushButton) if '导出诊断' in item.text())
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            report = owner._support_dialog
            QTest.mouseClick(report.description, Qt.MouseButton.LeftButton)
            QTest.keyClicks(report.description, 'typed in the report')
            assert report.description.text() == 'typed in the report', 'the report page takes no input'
            QTest.mouseClick(report.export, Qt.MouseButton.LeftButton)
            eventually(written, 'the report file is complete')
            QTest.keyClick(report, Qt.Key.Key_Escape)
            assert dialog.isVisible() and dialog.root_edit.text() == 'not saved yet'
        except BaseException as exc:  # noqa: BLE001 - raised again after the modal loop has ended
            problems.append(exc)
        finally:
            if report is not None and report.isVisible():
                report.close()
            dialog.done(QDialog.DialogCode.Rejected)

    QTimer.singleShot(0, dialog, use)
    dialog.exec()
    owner.close()
    if problems:
        raise problems[0]
