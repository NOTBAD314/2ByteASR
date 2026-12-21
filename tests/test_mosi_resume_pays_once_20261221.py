"""安全取消 and starting the same file again never pays MOSS cloud twice (2026-12-21 user report).

Two ways the same audio was billed again:

* cancelled while a request was being uploaded: MOSI had the whole body, the
  worker was killed before the task id came back, and the next run could only
  offer to upload everything in question again;
* 识别语言 changed between the runs: MOSI is never told a language, but the
  language was part of the saved job's name, so its finished result was not found.
"""
import json
import sys
import threading
import time

import numpy as np
import pytest

from tests.test_no_cuda_cloud_asr import MosiClient, mosi_endpoint


class Cancelled(RuntimeError):
    pass


def states(root):
    return [json.loads(path.read_text('utf8')) for path in root.rglob('task.json')]


class BlockClient(MosiClient):
    """Reads the body in blocks like http.client; ``after`` runs between blocks."""
    def __init__(self, after=lambda sent: None, **kw):
        super().__init__(**kw)
        self.after, self.bodies = after, []

    def post(self, url, **kw):
        body, form = b'', kw['data']
        self.bodies.append(b'')
        while block := form.read(16384):
            body += block
            self.bodies[-1] = body
            self.after(len(body))
        assert len(body) == len(form)
        import io
        kw['data'] = io.BytesIO(body)
        kw['data'].tell()
        return super().post(url, **kw)


def test_cancel_stops_an_unfinished_upload_and_the_next_run_simply_sends_it(tmp_path):
    from twobyteasr.providers.mosi_asr import transcribe
    cancelled = threading.Event()

    def check():
        if cancelled.is_set():
            raise Cancelled('cancelled')

    first = BlockClient(after=lambda sent: cancelled.set())
    audio = np.zeros(160000, dtype=np.float32)
    with pytest.raises(Cancelled):
        transcribe(audio, mosi_endpoint(), tmp_path, client=first, check=check, sleep=lambda *_: None)
    # The closing multipart boundary never left: MOSI cannot have taken the request.
    assert not first.posts and 0 < len(first.bodies[0]) < 320000
    state, = states(tmp_path)
    assert state['status'] == 'UPLOAD_CANCELLED' and not state.get('task_id')

    second = BlockClient()
    rows = transcribe(audio, mosi_endpoint(), tmp_path, client=second, sleep=lambda *_: None)
    assert [row['text'] for row in rows] == ['你好。', '欢迎。'] and len(second.posts) == 1


def test_an_upload_that_was_complete_still_needs_its_receipt(tmp_path):
    """Everything was sent, no answer: accepted or not is unknown, so it is never resent alone."""
    import requests
    from twobyteasr.providers.mosi_asr import transcribe
    from twobyteasr.providers.qwen31_asr import ASRProtocolError
    client = BlockClient(submit_error=requests.exceptions.ConnectionError('reset'))
    for _ in range(2):
        with pytest.raises(ASRProtocolError) as error:
            transcribe(np.zeros(16000, dtype=np.float32), mosi_endpoint(), tmp_path, client=client)
        assert error.value.category == 'submission_uncertain'
    assert len(client.posts) == 1


WORKER = '''
import json, sys, time
from pathlib import Path
cancel, saved, output, reply = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), float(sys.argv[4])
def event(kind, **payload):
    print('[2BYTEASR_API] ' + json.dumps(dict(kind=kind, payload=payload)), flush=True)
if reply:
    event('remote_submission_intent', request_key='request-000', client_request_id='a', status='SUBMITTING')
Path(str(cancel) + '.ready').write_text('ready')
while not cancel.exists():
    time.sleep(.05)
time.sleep(reply or 60)
saved.write_text('task-1')
event('remote_task_accepted', request_key='request-000', client_request_id='a', task_id='task-1', status='PENDING')
'''


@pytest.mark.parametrize('reply, waits', [(6.0, True), (0, False)])
def test_cancel_waits_for_the_task_id_of_a_finished_upload(tmp_path, monkeypatch, reply, waits):
    from twobyteasr.providers.cloud_api_worker import remote_cancel_receipt
    from twobyteasr.recognition import asr
    script = tmp_path / 'worker.py'
    script.write_text(WORKER, 'utf8')
    cancel, saved, seen = tmp_path / 'cancel', tmp_path / 'task-id', []

    def cancelled():
        if (tmp_path / 'cancel.ready').exists():
            raise Cancelled('cancelled')

    monkeypatch.setattr(asr, '_raise_if_queue_cancelled', cancelled)
    started = time.monotonic()
    with pytest.raises(Cancelled):
        asr._run_isolated_asr_worker(
            [sys.executable, '-u', str(script), str(cancel), str(saved), str(tmp_path / 'out.json'), str(reply)],
            str(tmp_path / 'out.json'), model_id='PRIMARY_API', audio_input='', model_path='', entrypoint='worker.py',
            event_handler=lambda event: seen.append(event) if remote_cancel_receipt(event) else cancelled(),
            cancel_handler=lambda: cancel.write_text('x'))
    waited = time.monotonic() - started
    if waits:
        assert saved.read_text() == 'task-1'
        assert [event['payload']['task_id'] for event in seen] == ['task-1']
    else:
        assert not saved.exists() and waited < 9  # nothing is owed: the old short limit


@pytest.mark.parametrize('first, second', [
    ({}, dict(requested_language='zh', strict_language=True)),
    (dict(requested_language='zh', strict_language=True), {}),
    (dict(requested_language='ja', strict_language=True), dict(requested_language='en', strict_language=False)),
])
def test_another_recognition_language_reuses_the_paid_transcript(tmp_path, first, second):
    """MOSI has no language field: both runs would send the same bytes."""
    from twobyteasr.providers.mosi_asr import transcribe
    audio, client = np.zeros(16000, dtype=np.float32), MosiClient()
    before = transcribe(audio, mosi_endpoint(**first), tmp_path, client=client, sleep=lambda *_: None)
    after = transcribe(audio, mosi_endpoint(**second), tmp_path, client=client, sleep=lambda *_: None)
    assert len(client.posts) == 1 and [r['text'] for r in after] == [r['text'] for r in before]


@pytest.mark.parametrize('change', [
    dict(mosi_keyterms=['芙宁娜']),                                              # sent to MOSI
    dict(api_key='sk-other'),                                                    # another account
    dict(requested_language='zh', strict_language=True, language_guard_repair=True),  # a wanted second opinion
    dict(requested_language='zh', strict_language=True, asr_request_generation='job-2'),  # 重新云端转写此范围
])
def test_a_request_that_really_differs_is_still_sent(tmp_path, change):
    from twobyteasr.providers.mosi_asr import transcribe
    audio, client = np.zeros(16000, dtype=np.float32), MosiClient()
    client.get = lambda url, **kw: type('R', (), dict(status_code=200, headers={}, json=lambda self: dict(
        id='task-1', status='SUCCESS', text='你好。', segments=client.segments)))()
    transcribe(audio, mosi_endpoint(), tmp_path, client=client, sleep=lambda *_: None)
    transcribe(audio, mosi_endpoint(**change), tmp_path, client=client, sleep=lambda *_: None)
    assert len(client.posts) == 2


def test_the_window_says_once_that_the_cloud_transcript_was_not_sent_again():
    from types import SimpleNamespace
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.recognition.service import PipelineEvent
    rows = []
    window = SimpleNamespace(_active_job_id='job', _append_feed=lambda badge, text, *a, **k: rows.append(text))
    for payload in ({}, {}):
        event = PipelineEvent('cloud_transcript_reused', 'now', payload=payload, media_index=1)
        MainWindow._announce_cloud_reuse(window, event)
    MainWindow._announce_cloud_reuse(window, PipelineEvent('cloud_transcript_reused', 'now', payload={}, media_index=2))
    assert rows == ['沿用上次的云端转写，没有重新上传，不会重复计费'] * 2
