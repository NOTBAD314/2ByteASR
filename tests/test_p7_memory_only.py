"""A local structured review owns exactly one HTTP attempt per explicit action."""
import json
from types import SimpleNamespace
from requests import Response
from twobyteasr.providers import network_policy
import pytest
import subtitle_core  # initialize the legacy rules
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider


@pytest.fixture
def local(monkeypatch):
    sent = []
    server = SimpleNamespace(server_port=11434)
    def receive(url, **kw):
        assert url == 'http://127.0.0.1:11434/v1/chat/completions'
        sent.append(json.loads(json.dumps(kw['json'])))
        content, reason = server.answer
        message = dict(role='assistant', content=content, reasoning_content='{"moves":[{"line":1}]}')
        r = Response()
        r.status_code, r.url = 200, url
        r.headers['Content-Type']='application/json'
        r._content=json.dumps(dict(choices=[dict(index=0, finish_reason=reason, message=message)])).encode()
        r._content_consumed=True
        return r
    monkeypatch.setattr(network_policy, 'post', receive)
    return server, sent


@pytest.mark.parametrize('stage,field', [('studio_proofread_sentences', 'moves'), ('studio_translation_proofread', 'changes')])
@pytest.mark.parametrize('provider,model', [('custom', 'qwen/qwen3.5-9b'), ('lmstudio', 'local-alias')])
@pytest.mark.parametrize('finish', ['stop', 'length'])
def test_review_does_not_resend_or_publish_reasoning(local, stage, field, provider, model, finish):
    server, sent = local
    base = 'http://127.0.0.1:%d/v1' % server.server_port
    client = OpenAICompatibleProvider(dict(provider=provider, model=model, api_key='', base_url=base,
                                           url=base+'/chat/completions', protocol='openai_compatible_chat'))
    schema = dict(type='object', properties={field: dict(type='array')}, required=[field])
    def call():
        return client.complete([dict(role='user', content='Synthetic caption c1')], stage=stage,
                               max_tokens=512, temperature=.1, timeout=(2, 5), json_schema=schema,
                               response_format={'type': 'json_object'}, structured_retry_system_prompt='Return JSON')
    server.answer = ('', finish)
    with pytest.raises(Exception) as error:
        call()
    assert getattr(error.value, 'category', '') in ('reasoning_only', 'structured_output_truncated_before_answer')
    assert len(sent) == 1
    server.answer = (json.dumps({field: []}), 'stop')
    assert json.loads(call()) == {field: []}
    assert len(sent) == 2
    assert all(r['response_format']['type'] == 'json_schema' and r['model'] == model for r in sent)


@pytest.mark.parametrize('stage,model', [('general_chat','qwen3.5'),('studio_proofread_sentences','other')])
def test_unrelated_profiles_keep_their_prompt(stage, model):
    seen = []
    base = 'http://127.0.0.1:1234/v1'
    def capture(*args, **kwargs):
        seen.append(kwargs)
        return '{}'
    client = OpenAICompatibleProvider(dict(provider='custom', model=model, api_key='', base_url=base,
                                           url=base+'/chat/completions'), sender=capture)
    client.complete([], stage=stage, json_schema={'type':'object'}, structured_retry_system_prompt='keep')
    assert seen[0]['structured_retry_system_prompt'] == 'keep'
