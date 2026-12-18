"""Shared preview worker and the GUI-to-chat job handoff; offline Studio commands only."""
from threading import Event

import pytest
from PySide6.QtCore import QThread, Signal

from .test_bunny_mcp_access import case
from .test_mcp_bridge import application, run_until
from twobyteasr.app import bunny_jobs, bunny_mcp


class Caller(QThread):
    gui_call = Signal(object)
    progress = Signal(str)

    def __init__(self, chat, method, params):
        super().__init__(chat)
        self.method = method
        self.params = params
        self._hands_confirmed = True
        self._gui = bunny_mcp.GuiCalls(chat, self)
        self.answer = self.error = None
        self.messages = []
        self.progress.connect(self.messages.append)

    def run(self):
        try:
            self.answer = bunny_mcp.on_gui(self, self.method, _follow_job=True, **self.params)
        except Exception as exc:
            self.error = exc


def test_preview_job_permission_and_success(application):
    def check():
        if not ok:
            raise PermissionError

    for ok in (True, False):
        worker = bunny_jobs.Job(lambda send, cancelled: '预览', check, label='花字预览')
        done, errors = [], []
        worker.delivered.connect(done.append)
        worker.failed.connect(errors.append)
        worker.start()
        run_until(lambda: not worker.isRunning() and bool(done or errors))
        assert (done, errors) == ((['预览'], []) if ok else ([], ['没有读取字幕的权限']))


@pytest.mark.parametrize('mode', ['done', 'cancel', 'permission', 'stale', 'failure'])
def test_await_without_another_model_round(case, monkeypatch, mode):
    c = case
    c.permissions.update(level='auto')
    c.call('status')
    service = c.window._bunny_bridge._production
    release = Event()
    committed, started = [], []

    def work(token, progress):
        started.append(True)
        progress(dict(stage='读取素材', done=1, total=3))
        while not release.wait(.03):
            token.raise_if_cancelled()
        if mode == 'failure':
            raise ValueError('bad result')
        return dict(answer=42)

    def apply(value, job):
        committed.append(True)
        return value

    def submit(**kwargs):
        return service.run_job('read', service.snapshot(c.page,c.page.project), work, apply)

    monkeypatch.setattr(service, 'op_detect_speech_pauses', submit)
    worker = c.chat._worker = Caller(c.chat,'detect_speech_pauses',{})
    worker.start()
    try:
        run_until(lambda: '读取素材 1/3' in worker.messages, 4)
        assert worker.isRunning() and not worker.answer
        if mode == 'cancel':
            worker.requestInterruption()
        elif mode == 'permission':
            c.permissions['read_subtitles'] = False
        else:
            if mode == 'stale':
                c.chat._generation += 1
            release.set()
        run_until(lambda: not worker.isRunning() and not service._workers, 4)
        assert started == [True]
        assert worker._job_wait_seconds > 0
        if mode == 'done':
            assert committed == [True] and not worker.error
            assert worker.answer['status'] == 'completed' and worker.answer['result'] == {'answer':42}
        else:
            assert worker.error and not worker.answer and not committed
    finally:
        release.set()
        worker.requestInterruption()
        run_until(lambda: not worker.isRunning() and not service._workers, 4)


def test_file_receipt_checks_against_disk(case, tmp_path):
    path = tmp_path/'movie.mp4'
    result = dict(output_path=str(path), size_bytes=77)
    job = dict(kind='export_video', status='completed', result=result)
    with pytest.raises(ValueError):
        bunny_mcp.verify_completion(None, job)
    path.write_bytes(bytes(78))
    with pytest.raises(ValueError):
        bunny_mcp.verify_completion(None, job)
    path.write_bytes(bytes(77))
    bunny_mcp.verify_completion(None, job)
    result['api_completed'] = False
    with pytest.raises(ValueError):
        bunny_mcp.verify_completion(None, job)


def test_real_stutter_preview_job(case):
    c = case
    before = c.page.project.to_dict()
    worker = c.chat._worker = Caller(c.chat, 'cleanup_stutter',
                                     dict(project_id=c.page.project.project_id, revision=0, action='preview'))
    worker.start()
    run_until(lambda: not worker.isRunning(), 8)
    assert not worker.error, str(worker.error)
    assert worker.answer['status'] == 'completed'
    assert worker.answer['result']['snapshot_fresh']
    assert c.page.project.to_dict() == before
