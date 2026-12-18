"""AI 特效文字 thinks as hard as asked, at every stage and on every route (2026-12-15)."""
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.caption_design import design_effort
from twobyteasr.providers import agent_cli_providers as agents
from twobyteasr.providers.ai_providers import AIProviderError, OpenAICompatibleProvider, cli_effort_choices, cli_effort_value

DEEPSEEK = dict(provider='deepseek', model='fixture', api_key='fixture', url='https://api.deepseek.com/chat/completions',
                base_url='https://api.deepseek.com')


class Recorder:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def complete(self, messages, **kwargs):
        self.calls.append(kwargs)
        if self.fail and kwargs.get('enable_thinking'):
            raise AIProviderError('refused', category=self.fail)
        return 'ok'

    def invocation_trace(self):
        return {}


def settings(level='high'):
    return {'models': {'ai_design_effort': level, 'ai_design_effort_sent': level}}


def test_the_choice_is_high_until_changed_and_each_place_keeps_its_own():
    assert design_effort.LEVELS == ('low', 'medium', 'high', 'max')
    store = design_effort._store()
    for scope in design_effort.SCOPES:
        store.remove(f'ai_design/effort_{scope}')
    assert design_effort.current('caption') == design_effort.current('chapter') == 'high'
    design_effort.remember('caption', 'max')
    assert (design_effort.current('caption'), design_effort.current('chapter')) == ('max', 'high')
    store.setValue('ai_design/effort_caption', 'nonsense')
    assert design_effort.current('caption') == 'high'
    with pytest.raises(ValueError):
        design_effort.remember('caption', 'extreme')
    with pytest.raises(ValueError):
        design_effort.current('subtitles')
    store.remove('ai_design/effort_caption')


@pytest.mark.parametrize('operation', ['generate', 'local_patch', 'visual_feedback'])
def test_every_request_of_a_design_carries_the_level(operation):
    inner = Recorder()
    client = design_effort.wrap(inner, settings('max'))
    client.complete([], operation_kind=operation, max_tokens=3000, input_scope={'kind': 'x'})
    call = inner.calls[0]
    assert call['enable_thinking'] == 'max' and call['reasoning_user_override'] is True
    if operation == 'generate':
        assert call['max_tokens'] == 3000
    else:                                   # a small repair gets the thinking's share on top
        assert call['max_tokens'] == 27000 and call['input_scope'] == {'kind': 'x', 'thinking_room': 24000}


def test_an_explicit_choice_of_the_caller_is_kept():
    inner = Recorder()
    design_effort.wrap(inner, settings()).complete([], enable_thinking=False)
    assert inner.calls == [{'enable_thinking': False}]


def test_nothing_is_wrapped_when_the_service_takes_no_level():
    inner = Recorder()
    assert design_effort.wrap(inner, {'models': {'ai_design_effort_sent': ''}}) is inner


def test_a_refused_level_falls_back_once_for_the_rest_of_the_task():
    inner = Recorder(fail='reasoning_parameter_incompatible')
    client = design_effort.wrap(inner, settings())
    assert client.complete([]) == 'ok' and client.complete([]) == 'ok'
    assert [call.get('enable_thinking') for call in inner.calls] == ['high', None, None]
    inner = Recorder(fail='quota_exhausted')
    with pytest.raises(AIProviderError):
        design_effort.wrap(inner, settings()).complete([])


@pytest.mark.parametrize('kind', ['one_candidate', 'render_repair', 'implementation_completion'])
def test_the_chosen_level_is_not_switched_off_for_writing_the_source(monkeypatch, kind):
    """DeepSeek used to get thinking disabled for every stage that writes code."""
    bodies = []
    monkeypatch.setattr('twobyteasr.providers.provider_input_budget.prepare_input', lambda messages, **kw: (messages, {}))
    monkeypatch.setattr('twobyteasr.providers.provider_stream.request_chat',
                        lambda url, headers, body, *a, **kw: bodies.append(body) or 'source')
    client = design_effort.wrap(OpenAICompatibleProvider(dict(DEEPSEEK, model='deepseek-v4-flash')), settings('high'))
    client.complete([dict(role='user', content='方向')], json_schema=None, on_stream_event=lambda *_: None,
                    operation_kind='generate', input_scope={'kind': kind})
    assert bodies[0]['thinking'] == {'type': 'enabled'} and bodies[0]['reasoning_effort'] == 'high'


def test_output_leaves_room_for_thinking():
    from twobyteasr.caption_design.theme_generation_policy import authored_request_budget, direction_tokens
    from twobyteasr.providers.provider_input_budget import prepare_input
    on, off = settings()['models'], {}
    assert direction_tokens('deepseek', on) > direction_tokens('deepseek', off)
    assert authored_request_budget('deepseek', dict(on, ai_design_candidate_count=1))[0] > 24000
    ask = [dict(role='user', content='x')]
    _, plain = prepare_input(ask, operation='local_patch', max_tokens=3000, scope=dict(allowed_paths=['cueCss']))
    _, roomy = prepare_input(ask, operation='local_patch', max_tokens=27000,
                             scope=dict(allowed_paths=['cueCss'], thinking_room=24000))
    assert plain['passed'] and roomy['passed']
    assert roomy['policy']['input_tokens'] == plain['policy']['input_tokens']


def test_the_panel_says_when_a_service_cannot_take_the_level(monkeypatch):
    from twobyteasr.providers import llm_config
    api = {'models': {}}
    llm_config.activate_ai_service(api, 'deepseek', stage='polish')
    llm_config.update_active_profile(api, stage='polish', model='deepseek-v4-flash')
    for level in design_effort.LEVELS:
        assert design_effort.delivery(api, level) == dict(sent=level, note='')
    cli = {'models': {}}
    llm_config.activate_ai_service(cli, 'codex_cli', stage='polish')
    found = design_effort.delivery(cli, 'high')
    assert found['sent'] == 'high' and 'CLI' in found['note']
    monkeypatch.setattr(llm_config, 'endpoint_from_settings', lambda *_a: dict(
        provider='openai_compatible', model='my-model', base_url='https://models.example.test/v1',
        url='https://models.example.test/v1/chat/completions'))
    found = design_effort.delivery(api, 'high')
    assert found['sent'] is None and '没有发送' in found['note']
    assert design_effort.settle(api, 'high')['models']['ai_design_effort_sent'] == ''


@pytest.mark.parametrize('help_text,level,expected', [
    ('  --effort <level>  Effort level (low, medium, high, max)\n  --model <m>', 'max', 'max'),
    ('  --effort <level>  Effort level (low, medium, high, xhigh)\n  --model max', 'max', 'xhigh'),
    ('  --reasoning-effort <low|high>\n', 'medium', 'high'),
    ('  --reasoning-effort <VALUE>\n', 'max', 'high'),
])
def test_a_cli_gets_the_level_in_its_own_words(help_text, level, expected):
    assert cli_effort_value(cli_effort_choices(help_text), level) == expected


FAKE = Path(__file__).parent / 'fixtures' / 'agent_cli' / 'fake_agent_cli.py'


@pytest.mark.parametrize('flavor,expected', [('claude', None), ('claude-effort', 'high')])
def test_claude_code_gets_the_level_only_when_its_help_lists_the_flag(tmp_path, monkeypatch, flavor, expected):
    log = tmp_path / 'calls.jsonl'
    agents.AgentCLIProvider._help_cache.clear()
    for name, value in dict(FAKE_LOG=str(log), FAKE_FLAVOR=flavor, FAKE_REPLY='ok').items():
        monkeypatch.setenv(name, value)
    provider = agents.ClaudeCodeCLIProvider(model='sonnet', executable=str(FAKE))
    monkeypatch.setattr(provider, '_launch_prefix', lambda: [sys.executable, str(FAKE)])
    provider.complete([dict(role='user', content='设计')], timeout=30, enable_thinking='high', reasoning_user_override=True)
    provider.complete([dict(role='user', content='校对')], timeout=30, enable_thinking=True)
    design, other = [json.loads(line)['argv'] for line in log.read_text('utf8').splitlines()]
    assert (design[design.index('--effort')+1] if '--effort' in design else None) == expected
    assert '--effort' not in other


def test_codex_gets_the_level_as_a_config_value_only_when_it_takes_one():
    from twobyteasr.providers.codex_cli_provider import CodexCLIProvider
    provider = CodexCLIProvider(executable='fixture-official-codex.exe', model='m')
    evidence = {'version': 'test', 'image_flag': True, 'disabled_features': provider._disabled_features}
    provider._capability_cache[provider.executable] = evidence
    try:
        assert provider._effort_value('high') == ''
        evidence['config_flag'] = True
        assert provider._effort_value('high') == 'high' and provider._effort_value(True) == ''
        command = provider._exec_command('.', effort='high')
        assert command[command.index('--config')+1] == 'model_reasoning_effort="high"'
        assert '--config' not in provider._exec_command('.')
    finally:
        provider._capability_cache.pop(provider.executable, None)
