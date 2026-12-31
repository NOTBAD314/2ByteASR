"""An explicit local subtitle action must never silently lose its schema."""
import copy
import pytest
from requests import Response

from twobyteasr.providers import llm_adapter, network_policy
from twobyteasr.providers.ai_providers import AIProviderError, OpenAICompatibleProvider


@pytest.mark.parametrize('stage,stream', [('polished', True), ('studio_proofread_sentences', False)])
def test_local_review_rejection_keeps_contract(monkeypatch, stage, stream):
    base = 'http://127.0.0.1:1234/v1'
    model = 'qwen/qwen3.5-9b'
    client = OpenAICompatibleProvider(dict(provider='custom', base_url=base, url=base+'/chat/completions',
                                          api_key='', model=model, protocol='openai_compatible_chat'))
    calls = []
    monkeypatch.setattr(llm_adapter, '_RESPONSE_FORMAT_REJECTED', set())

    def reject(url, **kwargs):
        calls.append((url, copy.deepcopy(kwargs['json'])))
        response = Response()
        response.url = url
        response.status_code = 400
        response.headers['Content-Type'] = 'application/json'
        response._content = b'{"error":{"message":"response_format json_schema is not supported"}}'
        response._content_consumed = True
        return response

    monkeypatch.setattr(network_policy, 'post', reject)
    schema = {'type': 'object', 'properties': {'items': {'type': 'array', 'items': {'type': 'string'}}}}
    for attempt in (1, 2):
        with pytest.raises((AIProviderError, llm_adapter.LLMRequestError)):
            client.complete([{'role': 'user', 'content': '今天天气很好我们继续出发'}],
                            stage=stage, timeout=(2, 4), max_tokens=4096, json_schema=schema,
                            on_stream_event=(lambda *_: None) if stream else None)
        assert len(calls) == attempt
        url, sent = calls[-1]
        assert url == base+'/chat/completions'
        assert sent['model'] == model and sent['max_tokens'] == 4096
        assert bool(sent.get('stream')) == stream
        assert sent['response_format'] == {'type': 'json_schema', 'json_schema': {'name': stage, 'schema': schema}}
    assert not llm_adapter._RESPONSE_FORMAT_REJECTED
