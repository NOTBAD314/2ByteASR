"""Exercise the real strict dispatch, with the HTTP boundary replaced by a local callable."""
import pytest
from twobyteasr.providers.ai_providers import AIProviderError, OpenAICompatibleProvider
from twobyteasr.providers import strict_tool_output as strict
from tests.test_n15_strict_delivery import SCHEMA


@pytest.mark.parametrize('entry', ['complete', 'structured'])
@pytest.mark.parametrize('outcome', ['ok', 'missing', 'text', 'truncated', 'empty', 'cancelled',
                                      'timeout', 'ambiguous', 'paid', 'denied', 'cancel_after_reject'])
def test_no_repeat_and_an_explicit_next_action(monkeypatch, entry, outcome):
    monkeypatch.setattr(strict, '_REJECTED', set())
    api = OpenAICompatibleProvider(endpoint=dict(provider='deepseek',model='deepseek-v4-flash',
        api_key='fixture',base_url='https://api.deepseek.com', url='https://api.deepseek.com/chat/completions'))
    sent, stopped = [], []
    messages = [{'role':'user', 'content':'JSON'}]

    def capture(rows, **kw):
        sent.append(bool(kw.get('strict_answer')))
        if len(sent) > 1 or outcome == 'ok':
            return '{"ok":true}'
        if outcome in ('missing', 'text', 'empty'):
            return {'missing': '{}', 'text': '{not json', 'empty': ''}[outcome]
        if outcome in ('paid', 'denied', 'ambiguous', 'cancel_after_reject'):
            error = AIProviderError('rejected', category='request_rejected')
            if outcome != 'ambiguous':
                error.status_code = 400
            if outcome == 'paid':
                error.report = {'total_tokens': 1}
            if outcome == 'cancel_after_reject':
                stopped.append(True)
            raise error
        raise AIProviderError('not delivered', category=outcome)

    api._sender = capture

    def invoke():
        options = dict(operation_kind='generate', input_scope={'kind':'three_new_candidates'},
                       cancel_check=lambda:bool(stopped))
        if entry == 'structured':
            return api.structured_complete(messages, SCHEMA, **options)
        return strict.checked(api.complete(messages,json_schema=SCHEMA,**options), SCHEMA)

    if outcome == 'denied':
        assert invoke() == {'ok':True}
        assert sent == [True,False]
    elif outcome == 'ok':
        assert invoke() == {'ok':True} and sent == [True]
    else:
        with pytest.raises((AIProviderError, ValueError)):
            invoke()
        assert sent == [True]
        stopped.clear()
        assert invoke() == {'ok':True} and sent == [True, True]
    assert messages == [{'role':'user', 'content':'JSON'}]
