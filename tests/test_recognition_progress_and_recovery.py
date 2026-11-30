import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('terminal', ['cancelled', 'failed', 'success'])
def test_live_job_routes_keep_progress_and_cancel_the_same_worker(tmp_path, monkeypatch, terminal):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton
    from tests.test_progress_presentation import _window
    from twobyteasr.app.bunny_actions import open_recognition, recognition_intent
    from twobyteasr.app.pipeline_worker import PipelineWorker
    from twobyteasr.recognition.service import MediaResult, PipelineEvent, QueueResult, RunOptions
    from twobyteasr.recognition.task_journal import TaskJournal
    from tests.test_recognition_result_identity import create, media

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(TaskJournal, 'create', lambda *_: None)
    advance = threading.Event()
    end = threading.Event()
    cancelled = threading.Event()
    launches = []

    def run(worker):
        job, media = worker.options.job_id, worker.media_paths[0]
        launches.append(job)

        def emit(kind, **values):
            worker.event_received.emit(PipelineEvent(kind=kind, timestamp='', job_id=job,
                                                     media_path=media, **values))

        emit('media_started', media_index=1, media_total=2)
        emit('stage_started', stage_index=1, stage_total=11, label='统一 16k 音频采样时钟')
        worker.console_received.emit('test worker stderr', 'stderr')
        if not advance.wait(10):
            return
        emit('stage_completed', stage_index=1, stage_total=11, label='统一 16k 音频采样时钟')
        emit('stage_started', stage_index=2, stage_total=11, label='MOSS 全局说话人与粗时间转写')
        if terminal == 'cancelled':
            deadline = time.monotonic() + 10
            while not worker.token.is_cancelled and time.monotonic() < deadline:
                time.sleep(.01)
            if not worker.token.is_cancelled:
                return
            cancelled.set()
            emit('asr_worker_exited', payload={'backend': 'moss'})
            if not end.wait(10):
                return
            worker.result_ready.emit(QueueResult((MediaResult(media, 'cancelled', job_id=job),), .2, job_id=job))
        elif terminal == 'success' and end.wait(10):
            output = create(Path(media), job, target=str(tmp_path / 'result.2byteproj'))
            result = MediaResult(media, 'success', project_path=output['project'],
                                 result_ref_json=output['result_ref_json'], job_id=job)
            emit('media_delivered', payload={'result': {
                'project_path': result.project_path, 'result_ref_json': result.result_ref_json,
                'project_id': json.loads(result.result_ref_json)['project_id'],
            }})
            worker.result_ready.emit(QueueResult((result,), .2, job_id=job))
        elif terminal == 'failed' and end.wait(10):
            worker.unexpected_error.emit('test worker failed')

    def wait_for(predicate):
        deadline = time.monotonic() + 6
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        assert predicate()

    monkeypatch.setattr(PipelineWorker, 'run', run)
    win = _window()
    app = QApplication.instance()
    monkeypatch.setattr(win, '_show_task_notification', lambda *_: None)
    monkeypatch.setattr(win, '_refresh_home_after_return', lambda: None)
    win.resize(1450, 900)
    win.show()
    win._ensure_recognition_page()
    win.media_paths = [str(media(tmp_path, name)) for name in ('first.wav', 'pending.wav')]
    win._run_in_progress = True
    win._launch_pipeline_worker(RunOptions())
    worker = win.worker
    try:
        job_id = worker.options.job_id
        wait_for(lambda: 'test worker stderr' in win._console_lines)
        before = win.progress_percent.text()
        win._open_subtitle_studio()
        wait_for(lambda: win.pages.currentWidget() is win.built_page('studio'))
        win._return_to_settings()
        assert win.pages.currentWidget() is win.settings_scroll
        advance.set()
        wait_for(lambda: win.progress_percent.text() != before)
        home = win.active_recognition_entry
        assert home.isVisible() and 'first.wav' in home.detail.text()
        assert win.progress_percent.text() in home.detail.text()
        if app.platformName() == 'windows':
            assert win.grab().save(str(tmp_path / 'home-progress.png'))
        button = home.findChild(QPushButton, 'activeRecognitionProgressButton')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert win.pages.currentWidget() is win.pages.widget(1)
        assert not win._open_active_recognition('stale-job')
        assert 'stderr' in win._console_levels and win.worker is worker and launches == [job_id]
        win._open_recognition_history()
        entry = win.history_page.active_recognition_entry
        assert entry.isVisible() and entry.detail.text() == home.detail.text()
        if app.platformName() == 'windows':
            assert win.grab().save(str(tmp_path / 'history-progress.png'))
        QTest.mouseClick(entry.findChild(QPushButton, 'activeRecognitionProgressButton'), Qt.MouseButton.LeftButton)
        assert win.pages.currentWidget() is win.pages.widget(1)
        win._return_to_settings()
        assert recognition_intent('兔白，返回进度页！') == 'progress'
        if terminal == 'failed':
            from twobyteasr.app.bunny_chat import BunnyChat
            monkeypatch.setattr(BunnyChat, '_ask', lambda *_: pytest.fail('built-in command used remote AI'))
            chat = BunnyChat(win)
            chat.show()
            chat.input.setText('兔白，返回进度页！')
            chat.send()
            chat.hide()
            chat.deleteLater()
        else:
            open_recognition(win)
        assert win.pages.currentWidget() is win.pages.widget(1)
        if terminal == 'cancelled':
            monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.No)
            open_recognition(win, 'cancel')
            assert not worker.token.is_cancelled
            QTest.mouseClick(win.cancel_run_button, Qt.MouseButton.LeftButton)
            wait_for(cancelled.is_set)
            assert not win.cancel_run_button.isEnabled()
            assert win.running_indicator.text() == '取消中'
        if terminal == 'success':
            def confirm_after_completion(*_):
                end.set()
                wait_for(lambda: not win._run_in_progress)
                return QMessageBox.StandardButton.Yes

            monkeypatch.setattr(QMessageBox, 'question', confirm_after_completion)
            assert '已经结束' in open_recognition(win, 'cancel')
            assert not worker.token.is_cancelled
        end.set()
        wait_for(lambda: not worker.isRunning() and not win._run_in_progress)
        assert win._recognition_terminal == terminal
        if terminal == 'success':
            assert win._delivery_verified and win.progress_percent.text() == '100%'
        assert not win._open_active_recognition(job_id)
        assert home.isHidden() and entry.isHidden()
        assert '没有' in open_recognition(win)
    finally:
        advance.set()
        end.set()
        worker.token.cancel()
        worker.wait(3000)
        win.close()
        win.deleteLater()
        app.processEvents()


def test_recovery_reuses_edited_project_without_duplicating(tmp_path):
    from twobyteasr.recognition.recognition_recovery import recover_report
    from twobyteasr.projects.studio_project import load_project, save_project
    srt=tmp_path/'captions.srt';srt.write_text('1\n00:00:01,000 --> 00:00:02,000\n真实字幕\n','utf8')
    report=tmp_path/'report.json';report.write_text(json.dumps({'media':{'path':str(tmp_path/'missing.mp4')},
        'result':{'outputs':{'srt':str(srt)}}}),'utf8')
    path=recover_report(report,recovery_root=tmp_path/'recovery')
    project=load_project(path);assert len(project.cues)==1
    project.cues[0].text='用户后续修改';save_project(project,path)
    saved=path.read_bytes()
    assert recover_report(report,recovery_root=tmp_path/'recovery')==path
    assert path.read_bytes()==saved and load_project(path).cues[0].text=='用户后续修改'


def test_incremental_ids_are_stable_and_sorted(monkeypatch):
    from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context
    from twobyteasr.recognition.asr_progress import PrimaryProgress
    events=[];monkeypatch.setattr('twobyteasr.recognition.cache.record_run_event',lambda kind,**kw:events.append((kind,kw)))
    context=RuntimeContext(job_id='fixed')
    with activate_runtime_context(context):
        progress=PrimaryProgress('source.flv',3)
        progress.complete(2,[dict(start=20,end=22,text='第三段')],force=True)
        progress.complete(0,[dict(start=0,end=2,text='第一段')],force=True)
        progress.complete(0,[dict(start=0,end=2,text='第一段修订')],force=True)
    assert [r['text'] for r in context.asr_provisional_cues]==['第一段修订','第三段']
    assert len({r['id'] for r in context.asr_provisional_cues})==2
    assert events[-1][1]['completed_batches']==2


def test_owned_api_cancel_terminates_requests_and_process_tree(tmp_path,monkeypatch):
    import numpy as np
    import psutil
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    import subtitle_core
    from twobyteasr.recognition import asr
    from twobyteasr.recognition.run_context import RuntimeContext,activate_runtime_context
    from twobyteasr.recognition.service import CancellationToken,CancelledError
    from twobyteasr.recognition.cache import run_event_observer
    arrived=threading.Event();release=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length','0')))
            arrived.set();release.wait(20)
            try:self.send_response(200);self.end_headers();self.wfile.write(b'{"text":"late"}')
            except OSError:pass
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    endpoint=dict(provider='custom',protocol='openai_transcription',model='test',
        url=f'http://127.0.0.1:{server.server_port}/audio/transcriptions',api_key='test-only-dummy')
    monkeypatch.setattr('twobyteasr.providers.llm_config.qwen_asr_endpoint_from_settings',lambda _:endpoint)
    monkeypatch.setattr(asr,'build_qwen_asr_context',lambda *_:'')
    monkeypatch.setattr(asr,'CLOUD_BATCH_WORKERS',1)
    token=CancellationToken();context=RuntimeContext(cancellation_token=token)
    events=[];outcome={}
    def work():
        with activate_runtime_context(context),run_event_observer(lambda kind,payload:events.append((kind,payload))):
            try:outcome['value']=asr._transcribe_api_owned('local-test.wav',[
                dict(start=i,end=i+1,audio=(np.zeros(16000,dtype='float32'),16000)) for i in range(4)],publish_primary=True)
            except BaseException as exc:
                import traceback
                outcome['error']=exc;outcome['traceback']=traceback.format_exc()
    thread=threading.Thread(target=work)
    try:
        thread.start();assert arrived.wait(15),repr(outcome)
        parent=next(p['pid'] for k,p in events if k=='asr_worker_started')
        owned=[psutil.Process(parent),*psutil.Process(parent).children(recursive=True)]
        start=time.monotonic();token.cancel();thread.join(8)
        assert not thread.is_alive() and isinstance(outcome.get('error'),CancelledError),outcome
        assert time.monotonic()-start<8
        assert all(not p.is_running() for p in owned)
        assert not context.asr_provisional_cues
        assert any(k=='asr_worker_exited' and p['readers_stopped'] for k,p in events)
    finally:
        token.cancel();release.set();server.shutdown();server.server_close();thread.join(10)
