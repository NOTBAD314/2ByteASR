import threading
import time

import pytest

from twobyteasr.llm_adapter import post_responses, get_last_llm_response_diagnostics, LLMRequestError


def test_design_json_mode_preserves_usage_without_unsupported_schema(monkeypatch):
    sent = []
    class Response:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return dict(id='fixture-request', output_text='{"ok":true}',
                usage=dict(input_tokens=20, output_tokens=10, total_tokens=30))
        def close(self): pass
    monkeypatch.setattr('requests.post', lambda *a, **k: sent.append(k['json']) or Response())
    result = post_responses([dict(role='user', content=[dict(type='text',text='Return JSON.'),
        dict(type='image_url',image_url=dict(url='data:image/png;base64,fixture'))])], model='fixture', api_key='fixture',
        url='https://example.invalid/responses', max_tokens=40, json_schema={'allOf':[]}, json_mode=True)
    assert result == '{"ok":true}'
    assert sent[0]['text']['format'] == {'type':'json_object'}
    assert sent[0]['input'][0]['content'] == [dict(type='input_text',text='Return JSON.'),
        dict(type='input_image',image_url='data:image/png;base64,fixture')]
    assert get_last_llm_response_diagnostics()['total_tokens'] == 30
    assert get_last_llm_response_diagnostics()['output_delivery'] == 'json_object'


def test_responses_parent_cancel_discards_late_result_without_retry(monkeypatch):
    started, release, closed = threading.Event(), threading.Event(), threading.Event()
    calls = []
    class Response:
        def close(self): closed.set()
    def send(*a, **k):
        calls.append(1); started.set(); release.wait(2); return Response()
    monkeypatch.setattr('requests.post', send)
    begin = time.monotonic()
    with pytest.raises(LLMRequestError) as error:
        post_responses([], model='fixture', api_key='fixture', url='https://example.invalid/responses',
            max_tokens=40, cancel_check=started.is_set, timeout=3)
    assert error.value.category == 'cancelled'
    assert time.monotonic()-begin < .5
    release.set()
    assert closed.wait(1)
    assert len(calls)==1
