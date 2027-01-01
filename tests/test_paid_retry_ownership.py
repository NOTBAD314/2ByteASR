"""Each paid retry needs a live owner. A usable reply to the original request survives."""
from copy import deepcopy
import json
import threading
import time

import numpy as np
import pytest

from scripts.fault_ai_service import FaultAIService
from twobyteasr.providers import ai_journal, llm_adapter, llm_config
from twobyteasr.providers.provider_service import ProviderService
from twobyteasr.recognition.service import RunOptions
from twobyteasr.recognition.speech_coverage import transcribe_recovery_window
from twobyteasr.storage.settings import DEFAULT_SETTINGS


@pytest.mark.parametrize('reply,stream', [('empty', False), ('ok', False), ('ok', True)])
def test_cancel_between_payment_and_reply(monkeypatch, tmp_path, reply, stream):
    service = FaultAIService()
    broker = ProviderService()
    stop = threading.Event()
    committed, events = [], []
    try:
        for name, value in service.environment().items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(ai_journal, 'path', lambda: tmp_path / 'answers.sqlite3')
        client = broker.client_for_stage(service.settings(), 'polish')
        def answer(messages, name):
            stop.set()
            return json.dumps(dict(question=name))
        service.answer = answer
        service.plan = [reply]
        def ask(run):
            with ai_journal.keeping('test', run=run):
                return client.complete([dict(role='user', content='窗口 A')], timeout=5,
                    response_format={'type': 'json_object'}, structured_retry_system_prompt='仅 JSON',
                    cancel_check=stop.is_set, on_complete=committed.append,
                    on_stream_event=(lambda kind, value: events.append(kind)) if stream else None)
        with pytest.raises(Exception) as error:
            ask('one')
        assert error.value.category == 'cancelled'
        assert not committed and 'delta' not in events
        if reply == 'ok':
            stop.clear()
            assert json.loads(ask('two'))['question']
    finally:
        broker.shutdown(timeout=3)
        service.close()
    assert service.came == 1


@pytest.mark.parametrize('stream', [True, False])
@pytest.mark.parametrize('cancel', [True, False])
def test_rejected_format_does_not_restart_the_request_clock(monkeypatch, stream, cancel):
    from twobyteasr.providers.provider_stream import StreamProtocolError
    calls, stop = [], threading.Event()
    class Rejected:
        status_code = 400
        text = 'response_format is not supported'
        headers = {}
        def close(self): pass

    def decline(*args, **kwargs):
        calls.append(1)
        if cancel:
            stop.set()
        else:
            now = time.monotonic()
            monkeypatch.setattr(time, 'monotonic', lambda: now + 100)
        if stream:
            args[4].update(http_status=400, provider_error_message=Rejected.text)
            raise StreamProtocolError(Rejected.text, 'request_rejected')
        return Rejected()
    monkeypatch.setattr('twobyteasr.providers.provider_stream.request_chat', decline)
    monkeypatch.setattr(llm_adapter.network_policy, 'post', decline)
    monkeypatch.setattr(llm_adapter, '_RESPONSE_FORMAT_REJECTED', set())
    call = llm_adapter.post_chat_completion_stream if stream else llm_adapter.post_chat_completion
    with pytest.raises(llm_adapter.LLMRequestError) as error:
        call([dict(role='user', content='JSON')], model='m', api_key='fixture', max_tokens=128,
             url='https://fixture.invalid/v1/chat/completions', timeout=10,
             cancel_check=stop.is_set, response_format={'type': 'json_object'})
    assert error.value.category == ('cancelled' if cancel else 'total_timeout')
    assert calls == [1]


def test_recovery_uses_speech_identity_instead_of_ui_and_only_retries_unconfirmed_empty(tmp_path, monkeypatch):
    import subtitle_core as core
    from twobyteasr.recognition.cache import media_cache_context
    from twobyteasr.recognition.run_context import activate_runtime_context
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    settings = deepcopy(DEFAULT_SETTINGS)
    settings['models']['primary_asr_backend'] = 'api'
    options = RunOptions(settings_snapshot_json=json.dumps(settings), recognition_language='zh')
    task = options.create_runtime_context(core)
    task.asr_settings_snapshot = json.loads(options.settings_snapshot_json)
    monkeypatch.setattr(llm_config, 'read_asr_api_key', lambda *_: ('fixture-private', 'fixture'))
    task.asr_endpoint_snapshot = llm_config.qwen_asr_endpoint_from_settings(task.asr_settings_snapshot)
    pcm = np.sin(np.arange(16000, dtype='f') * .3)
    path = tmp_path / '测试.pcm'
    path.write_bytes(pcm.tobytes())
    task.media_identity = media_identity_for_task(path)
    calls = []
    def recognize(*args):
        calls.append(True)
        return [] if len(calls) in (1, 5) else [dict(start=0., end=.9, text='原声', source='api-primary')]
    monkeypatch.setattr(core, 'transcribe_primary_reference', recognize)
    monkeypatch.setattr('twobyteasr.recognition.cache.CACHE_ROOT', str(tmp_path))
    with activate_runtime_context(task, legacy=core):
        cache = media_cache_context(path)
        def window():
            return transcribe_recovery_window('api', str(path), pcm, 0, 1, cache, task, core)
        assert window().outcome == 'model_empty'
        for i in range(6):
            task.asr_settings_snapshot.update(ui=dict(scale=i), export=dict(width=720+i))
            task.asr_settings_snapshot['models']['polish_model'] = str(i)
            task.asr_endpoint_snapshot['api_key'] = str(i)
            assert window().cache_hit
        assert len(calls) == 1
        RunOptions(retry_incomplete=True, recognition_language='zh').apply(core, task)
        assert window()[0]['text'] == '原声'
        assert window().cache_hit and len(calls) == 2
        task.asr_endpoint_snapshot['model_version'] = 'next'
        assert not window().cache_hit and len(calls) == 3
        task.speaker_source = 'native' if task.speaker_source != 'native' else 'single'
        assert not window().cache_hit and len(calls) == 4
        pcm.fill(0)
        assert window().outcome == 'confirmed_silence'
        assert window().cache_hit and len(calls) == 5


def test_journal_wait_is_capped_and_slow_receipt_cannot_publish(monkeypatch):
    from twobyteasr.providers.provider_service import ProviderRequestHandle
    handle = ProviderRequestHandle('request', 'fixture', 10., absolute_deadline=12.)
    handle.waited(30.)
    assert handle.deadline_monotonic == 12. and handle.waited_seconds == 2.
    service = FaultAIService()
    broker = ProviderService()
    committed = []
    try:
        for name, value in service.environment().items():
            monkeypatch.setenv(name, value)
        client = broker.client_for_stage(service.settings(), 'polish')
        original = broker._record
        now = time.monotonic
        def slow(runtime, kind, *args):
            original(runtime, kind, *args)
            if kind == 'request':
                monkeypatch.setattr(time, 'monotonic', lambda: now() + 20)
        monkeypatch.setattr(broker, '_record', slow)
        with pytest.raises(Exception) as error:
            client.complete([dict(role='user', content='超时')], timeout=10,
                            _total_deadline=now()+5, on_complete=committed.append)
        assert error.value.category == 'timeout'
        assert not committed and service.came == 1
    finally:
        broker.shutdown(timeout=3)
        service.close()


def test_haas_variants_are_distinct_even_with_one_repository_revision():
    import subtitle_core as core
    from twobyteasr.recognition.speech_coverage import _recovery_model
    task = RunOptions(recognition_language='ja').create_runtime_context(core)
    variants = []
    for quantization in ('q8_0', 'q4_k', 'f16'):
        settings = deepcopy(DEFAULT_SETTINGS)
        settings['models']['haas_quantization'] = quantization
        variants.append(_recovery_model('haas_ja', settings, task))
    assert len({model['variant'] for model in variants}) == 3
    assert all(model['runtime'] for model in variants)
