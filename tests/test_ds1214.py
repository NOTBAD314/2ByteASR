import json
import pytest
import subtitle_core  # initialize shared subtitle rules

from twobyteasr.providers import strict_tool_output as strict
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
from twobyteasr.providers.reasoning_adapter import apply_thinking
from twobyteasr.subtitle_rules.grouping_editor import SCHEMA
from twobyteasr.subtitle_rules.polishing import POLISH_SCHEMA


@pytest.fixture
def provider(monkeypatch):
    strict.clear_rejections()
    monkeypatch.setattr(strict, 'enabled_for_task', lambda stage, default: default)
    yield OpenAICompatibleProvider(dict(provider='deepseek', model='deepseek-flash', api_key='test',
        base_url='https://api.deepseek.com', url='https://api.deepseek.com/v1/chat/completions'))
    strict.clear_rejections()


@pytest.mark.parametrize('operation,schema,answer', [
    ('group', SCHEMA, {'groups': [{'id': 1, 'lines': ['第一行']}]}),
    ('polish', POLISH_SCHEMA, {'checked_ids': [1], 'cues': []}),
])
def test_direct_and_structured(provider, operation, schema, answer):
    calls = []

    def send(messages, **options):
        calls.append(options)
        wire = dict(answer)
        if operation == 'polish':
            wire.update(suspect_results=None)
        return json.dumps(wire)
    provider._sender = send
    opts = dict(operation_kind=operation, _model_limits={})
    assert json.loads(provider.complete([], json_schema=schema, **opts)) == answer
    assert provider.structured_complete([], schema, **opts) == answer
    assert len(calls) == 2
    for call in calls:
        assert call['url'].endswith('/beta/chat/completions')
        assert call['extra_body']['tools'][0]['function']['strict'] is True
        assert call['response_format'] is None


def test_missing_fields_retry_once(provider):
    calls = []

    def send(messages, **options):
        calls.append(options)
        return '{}' if options.get('strict_answer') else '{"groups":[]}'
    provider._sender = send
    assert provider.complete([], stage='studio_chapter_plan', json_schema=SCHEMA) == '{"groups":[]}'
    assert [c['response_format'] for c in calls] == [None, {'type': 'json_object'}]
    assert strict.request_for(provider.endpoint, SCHEMA, streamed=True) is None
    assert strict.request_for(dict(provider.endpoint, model='deepseek-v4-pro'), SCHEMA, streamed=True)


def test_compatible_and_unknown(provider):
    assert strict.arguments({'tool_calls': [{'function': {'name': strict.STRICT_TOOL_NAME, 'arguments': '{}'}}]}) == '{}'
    endpoint = dict(provider.endpoint, url='https://example.org/chat/completions')
    assert not strict.request_for(endpoint, SCHEMA, streamed=True)
    assert strict.request_for(dict(endpoint, strict_tools=True), SCHEMA, streamed=False)['url'] == endpoint['url']


def test_bunny_routes_and_ocr(provider):
    from twobyteasr.app.bunny_chat import route_effort
    from twobyteasr.app.bunny_vision import advice
    assert '画面文字识别（OCR）' in advice('文字模型')
    assert route_effort('auto', '设置在哪') == 'low'
    assert route_effort('auto', '帮我做章节和特效') == 'high'
    for level in ('off', 'low', 'medium', 'high', 'max'):
        assert route_effort(level, '工程报错') == level
        body = dict(model='deepseek-flash', tools=[{}])
        apply_thinking(body, provider='deepseek', base_url=provider.endpoint['base_url'],
                       enabled=False if level == 'off' else level)
        assert body['thinking']['type'] == ('disabled' if level == 'off' else 'enabled')
        if level != 'off':
            assert body['reasoning_effort'] == level


@pytest.mark.parametrize('enabled', [False, True])
def test_frozen_stage_honors_strict_option(enabled):
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    config = {'models': dict(group_provider='deepseek', group_model='deepseek-flash',
                             group_transport='openai_compatible', group_protocol='openai_compatible_chat', group_base_url='https://api.deepseek.com',
                             group_strict_output=enabled, group_api_key='test')}
    snapshot = resolve_provider_snapshot(config, stage='group')
    assert snapshot.endpoint()['strict_output'] is enabled
    assert bool(strict.request_for(snapshot.endpoint(), SCHEMA, streamed=False, stage='group')) == enabled
