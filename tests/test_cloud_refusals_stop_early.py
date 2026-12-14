"""A refused account is asked once, a paid answer is bought once.

2026-12-12. Until now a wrong key was sent again a second later, every remaining piece and every
remaining file was still tried after the balance had run out, and a recognition that stopped half
way paid for its finished pieces again on the next run. All requests here go to a local fake.
"""
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import threading

import numpy as np
import pytest

import subtitle_core
from tests.test_service_layer import FakeLegacy, FakePipeline, _media, run_media_queue
from twobyteasr.providers import dashscope_service, mosi_asr
from twobyteasr.providers.ai_providers import AIProviderError, OpenAICompatibleProvider
from twobyteasr.recognition import asr
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.service import RunOptions


# ---- text AI ------------------------------------------------------------------------------------

@pytest.fixture
def service():
    reply = dict(status=401, body={'error': {'message': 'refused'}}, headers={})

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            body = json.dumps(reply['body']).encode()
            self.send_response(reply['status'])
            for key, value in {'Content-Type': 'application/json', 'Content-Length': str(len(body)),
                               **reply['headers']}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reply['url'] = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'
    yield reply
    server.shutdown()
    server.server_close()


def failure(service, *, stream=True):
    provider = OpenAICompatibleProvider(dict(provider='custom', model='m', api_key='fake', url=service['url'],
                                             base_url=service['url'].rsplit('/chat', 1)[0]))
    with pytest.raises(AIProviderError) as caught:
        provider.complete([dict(role='user', content='hi')], timeout=10, max_tokens=32,
                          **(dict(on_stream_event=lambda *_: None) if stream else {}))
    return caught.value


@pytest.mark.parametrize('status', [400, 401, 403, 404])
def test_a_streamed_refusal_is_not_sent_again(service, status):
    from twobyteasr.providers.provider_input_budget import http_status, retry_delay
    service['status'] = status
    error = failure(service)
    assert http_status(error) == status
    assert retry_delay(error, 1) is None


@pytest.mark.parametrize('status', [429, 503])
def test_a_streamed_request_waits_as_long_as_the_service_asks(service, status):
    from twobyteasr.providers.provider_input_budget import retry_delay
    service.update(status=status, headers={'Retry-After': '17'})
    assert retry_delay(failure(service), 1) == 17.


def test_without_a_hint_the_usual_wait_stays(service):
    from twobyteasr.providers.provider_input_budget import retry_delay
    service['status'] = 503
    assert retry_delay(failure(service), 1) == 1
    service['status'] = 429
    assert 4. <= retry_delay(failure(service), 1) <= 5.6


@pytest.mark.parametrize('category', ['auth_error', 'auth_config', 'quota_exhausted', 'model_not_supported'])
def test_a_wrong_key_or_empty_account_is_final_for_every_text_step(category):
    from twobyteasr.providers.provider_input_budget import DETERMINISTIC_FAILURES, retry_delay
    assert category in DETERMINISTIC_FAILURES            # translation stops asking for the other batches
    assert retry_delay(AIProviderError('fixture', category=category), 1) is None


def test_one_refused_paragraph_does_not_end_the_whole_step():
    """A content filter answers HTTP 400 for one batch; a wrong model answers 400 for all of them."""
    from twobyteasr.providers.account_refusal import refuses_whole_task
    def error(message, status):
        value = AIProviderError(message, category='request_rejected')
        value.status_code = status
        return value
    assert refuses_whole_task(error('HTTP 400: unknown parameter', 400))
    assert refuses_whole_task(error('HTTP 401', 401))
    assert not refuses_whole_task(error('HTTP 400: data_inspection_failed, inappropriate content', 400))
    assert not refuses_whole_task(error('HTTP 429', 429)) and not refuses_whole_task(ValueError('bad JSON'))


# ---- speech sent in short pieces -----------------------------------------------------------------

def speech(tmp_path, monkeypatch, pieces=12, **endpoint):
    """(run, POSTed piece numbers). The fake answers every piece until told otherwise."""
    from twobyteasr.providers import cloud_http_post
    import requests
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 1)
    ep = dict(provider='groq', protocol='openai_transcription', model='whisper', api_key='fake',
              url='https://example.invalid/v1/audio/transcriptions', audit_root=str(tmp_path / 'audit'), **endpoint)
    chunks = [dict(start=i, end=i + 1, audio=(np.full(1600, (i + 1) / 40, dtype=np.float32), 16000))
              for i in range(pieces)]
    sent, refuse = [], {}

    def post(url, *, files, **kwargs):
        wav = files['file'][1]
        piece = round(int.from_bytes(wav[-2:], 'little', signed=True) / 32767 * 40) - 1
        sent.append(piece)
        response = requests.Response()
        response.status_code, body = refuse.get(piece) or refuse.get('all') or (200, {'text': f'第{piece}句'})
        response._content = json.dumps(body, ensure_ascii=False).encode()
        return response

    monkeypatch.setattr(cloud_http_post, 'post', post)

    def run(**changes):
        with activate_runtime_context(RuntimeContext(requested_language='zh')):
            return asr._transcribe_qwen_api('absent.wav', chunks, _endpoint={**ep, **changes}, _context='')
    return run, sent, refuse


NO_MONEY = (402, {'error': {'code': 'insufficient_quota', 'message': 'Insufficient balance'}})
NO_MONEY_429 = (429, {'error': {'code': 'insufficient_quota', 'message': 'You exceeded your current quota'}})
BAD_KEY = (401, {'error': {'code': 'invalid_api_key', 'message': 'Incorrect API key provided'}})


@pytest.mark.parametrize('answer,word', [(NO_MONEY, '余额不足'), (NO_MONEY_429, '余额不足'), (BAD_KEY, 'API Key')])
def test_no_further_piece_is_sent_once_the_account_is_refused(tmp_path, monkeypatch, answer, word):
    run, sent, refuse = speech(tmp_path, monkeypatch)
    refuse.update({i: answer for i in range(4, 12)})
    with pytest.raises(RuntimeError) as caught:
        run()
    assert word in str(caught.value) and '4/12' in str(caught.value)
    assert sent == [0, 1, 2, 3, 4]


def test_the_next_run_pays_only_for_what_is_missing(tmp_path, monkeypatch):
    run, sent, refuse = speech(tmp_path, monkeypatch)
    refuse.update({i: NO_MONEY for i in range(4, 12)})
    with pytest.raises(RuntimeError):
        run()
    refuse.clear(); sent.clear()
    rows = run(api_key='another-key')                   # topped up, or a new key for the same service
    assert sent == list(range(4, 12))
    assert [row['text'] for row in rows] == [f'第{i}句' for i in range(12)]
    sent.clear()
    assert len(run(model='another-model')) == 12 and len(sent) == 12      # never another model's words


def test_a_piece_saved_by_a_retry_sweep_is_not_bought_again(tmp_path, monkeypatch):
    run, sent, refuse = speech(tmp_path, monkeypatch, pieces=3)
    monkeypatch.setattr(asr.time, 'sleep', lambda _s: None)
    refuse[1] = (404, {'error': {'message': 'gone'}})
    assert [bool(row.get('cloud_gap')) for row in run()] == [False, True, False]
    refuse.clear(); sent.clear()
    assert [row['text'] for row in run()] == ['第0句', '第1句', '第2句']
    assert sent == [1]


def test_an_explicit_new_transcription_is_really_new(tmp_path, monkeypatch):
    run, sent, _refuse = speech(tmp_path, monkeypatch, pieces=2)
    run(); sent.clear()
    run(asr_request_generation='user-asked-again')
    assert sent == [0, 1]


def test_a_connection_test_is_sent_every_time(tmp_path, monkeypatch):
    """The setup dialog sends the same sample again and again; an old answer would hide a broken key."""
    from twobyteasr.providers import cloud_api_worker
    run, sent, _refuse = speech(tmp_path, monkeypatch)
    sample = tmp_path / 'sample.wav'
    sample.write_bytes(b'sound')
    np.save(tmp_path / 'audio.npy', np.full(1600, 1 / 40, dtype=np.float32))
    for number in range(2):
        cloud_api_worker.run(dict(source_path=str(sample), audio_array=str(tmp_path / 'audio.npy'), workers=1, settings={},
            chunks=[dict(offset=0, samples=1600, start=0., end=1.)], publish_primary=False, context='', job_id='test',
            cache_root=str(tmp_path / f'throwaway{number}'),
            endpoint=dict(provider='groq', protocol='openai_transcription', model='whisper', api_key='fake',
                          url='https://example.invalid/v1/audio/transcriptions')))
    assert sent == [0, 0]


# ---- the queue -----------------------------------------------------------------------------------

def queue(tmp_path, error):
    class Pipeline(FakePipeline):
        def process_media(self, media_path, *args):
            if Path(media_path).name == 'bad.wav':
                self.processed.append(media_path)
                raise RuntimeError(error)
            return super().process_media(media_path, *args)
    pipeline = Pipeline()
    media = [_media(tmp_path, name) for name in ('first.wav', 'bad.wav', 'third.wav', 'fourth.wav')]
    result = run_media_queue(media, RunOptions(), _legacy=FakeLegacy(tmp_path), _pipeline=pipeline)
    return [Path(p).name for p in pipeline.processed], result.results


@pytest.mark.parametrize('error,word', [
    ('whisper 识别失败：ASR API 请求失败（HTTP 402 / insufficient_quota）：Insufficient balance', '余额'),
    ('MOSI 积分不足（insufficient_credits）', '余额'),
    ('Arrearage：账户欠费', '余额'),
    ('ASR API 请求失败（HTTP 401 / InvalidApiKey）：Invalid API-key provided.', 'API Key'),
    (mosi_asr.classify_http_error(401, {})[1], 'API Key'),
    (mosi_asr.classify_http_error(402, {})[1], '余额'),
    (dashscope_service.explain(401, {'code': 'InvalidApiKey', 'message': 'Invalid API-key'}).text(), 'API Key'),
    (dashscope_service.explain(400, {'code': 'Arrearage', 'message': 'overdue'}).text(), '余额'),
])
def test_files_after_an_empty_account_wait_instead_of_failing_one_by_one(tmp_path, error, word):
    processed, results = queue(tmp_path, error)
    assert processed == ['first.wav', 'bad.wav']
    assert [r.status for r in results] == ['success', 'failed', 'failed', 'failed']
    assert ' '.join(error.split()) in ' '.join(results[1].error.split())
    for waiting in results[2:]:
        assert word in waiting.error and '没有开始' in waiting.error and '重试未完成部分' in waiting.error


@pytest.mark.parametrize('error', ['视频文件损坏', 'HTTP 429 too many requests', '第 402 条字幕的时间无效'])
def test_an_ordinary_failure_still_lets_the_other_files_run(tmp_path, error):
    processed, results = queue(tmp_path, error)
    assert len(processed) == 4 and [r.status for r in results] == ['success', 'failed', 'success', 'success']


def test_the_balance_window_still_recognises_both_messages():
    from twobyteasr.app.quota_alert import detect
    from twobyteasr.providers.account_refusal import waiting_message
    assert detect('ASR API 请求失败（HTTP 402 / insufficient_quota）：Insufficient balance')
    assert detect(waiting_message('balance')) and not detect(waiting_message('key'))
