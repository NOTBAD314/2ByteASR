"""Claude Code / Gemini / CodeBuddy CLI as text providers (2026-12-09).

A fake CLI script stands in for the real programs: the tests check the
command line (only flags the installed help lists), the prompt on standard
input, the empty working folder, envelope parsing and error categories.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from twobyteasr.providers import agent_cli_providers as agents
from twobyteasr.providers.ai_providers import AIProviderError, AITransport, adapter_for_stage

FAKE = Path(__file__).parent / 'fixtures' / 'agent_cli' / 'fake_agent_cli.py'
SCHEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean', 'const': True},
                                           'text': {'type': 'string', 'const': '兔白字幕'}},
          'required': ['ok', 'text'], 'additionalProperties': False}
MESSAGES = [{'role': 'system', 'content': '你是字幕校对。'}, {'role': 'user', 'content': '请只返回 JSON。'}]


@pytest.fixture
def fake(tmp_path, monkeypatch):
    log = tmp_path / 'calls.jsonl'
    monkeypatch.setenv('FAKE_LOG', str(log))
    agents.AgentCLIProvider._help_cache.clear()

    def make(cls, flavor, reply='ok', model=''):
        monkeypatch.setenv('FAKE_FLAVOR', flavor)
        monkeypatch.setenv('FAKE_REPLY', reply)
        provider = cls(model=model, executable=str(FAKE))
        monkeypatch.setattr(provider, '_launch_prefix', lambda: [sys.executable, str(FAKE)])
        return provider

    def calls():
        return [json.loads(line) for line in log.read_text('utf-8').splitlines()] if log.exists() else []
    make.calls = calls
    return make


def test_claude_code_uses_native_schema_no_tools_and_stdin(fake):
    provider = fake(agents.ClaudeCodeCLIProvider, 'claude', model='sonnet')
    assert provider.structured_complete(MESSAGES, SCHEMA, timeout=30) == {'ok': True, 'text': '兔白字幕'}
    call = fake.calls()[-1]
    call['stdin'] = call['stdin'].replace('\r\n', '\n')     # text pipes on Windows send CRLF
    argv = call['argv']
    assert argv[:3] == ['-p', '--output-format', 'json']
    assert argv[argv.index('--model') + 1] == 'sonnet'
    assert json.loads(argv[argv.index('--json-schema') + 1]) == SCHEMA
    assert argv[argv.index('--tools') + 1] == '' and '--strict-mcp-config' in argv
    assert '--disallowedTools' not in argv
    assert call['cwd_files'] == []                                   # empty temporary folder
    assert call['stdin'].startswith(agents.PROMPT_PREAMBLE)
    assert '[SYSTEM]\n你是字幕校对。' in call['stdin'] and 'JSON Schema' not in call['stdin']
    assert '你是字幕校对' not in ' '.join(argv)                         # the prompt is never on argv
    assert provider.structured_output_mode().value == 'STRICT_JSON_SCHEMA'


def test_gemini_gets_the_schema_in_the_prompt_and_its_envelope_is_read(fake):
    provider = fake(agents.GeminiCLIProvider, 'gemini')
    assert provider.structured_complete(MESSAGES, SCHEMA, timeout=30) == {'ok': True, 'text': '兔白字幕'}
    argv = fake.calls()[-1]['argv']
    assert argv[argv.index('--output-format') + 1] == 'json'
    assert argv[argv.index('--approval-mode') + 1] == 'default'
    assert argv[argv.index('--extensions') + 1] == 'none'
    assert '--prompt' in argv and '--model' not in argv
    assert 'JSON Schema' in fake.calls()[-1]['stdin']
    assert provider.structured_output_mode().value == 'TEXT_JSON'
    assert provider.complete(MESSAGES, timeout=30).startswith('```json')


def test_older_cli_only_gets_flags_its_help_lists(fake):
    provider = fake(agents.CodeBuddyCLIProvider, 'codebuddy-old')
    assert provider.structured_complete(MESSAGES, SCHEMA, timeout=30) == {'ok': True, 'text': '兔白字幕'}
    argv = fake.calls()[-1]['argv']
    assert argv[0] == '-p' and '--output-format' not in argv and '--json-schema' not in argv
    assert '--tools' not in argv and argv[argv.index('--disallowedTools') + 1].startswith('Bash,')
    assert 'JSON Schema' in fake.calls()[-1]['stdin']


@pytest.mark.parametrize('cls,flavor', [(agents.ClaudeCodeCLIProvider, 'claude'), (agents.GeminiCLIProvider, 'gemini')])
def test_sign_in_problems_are_reported_as_authentication(fake, cls, flavor):
    provider = fake(cls, flavor, reply='auth')
    with pytest.raises(AIProviderError) as caught:
        provider.complete(MESSAGES, timeout=30)
    assert caught.value.category == 'authentication_required'


def test_images_are_refused_before_starting_the_cli(fake):
    provider = fake(agents.ClaudeCodeCLIProvider, 'claude')
    with pytest.raises(AIProviderError) as caught:
        provider.complete([{'role': 'user', 'content': [
            {'type': 'text', 'text': '看图'}, {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AA=='}}]}],
            timeout=30)
    assert caught.value.category == 'unsupported_image'
    assert fake.calls() == []


def test_validate_reports_installed_and_missing(fake, monkeypatch):
    provider = fake(agents.ClaudeCodeCLIProvider, 'claude')
    monkeypatch.setattr(provider, '_version_command', lambda: [sys.executable, str(FAKE), '--version'])
    status = provider.validate(timeout=20, use_cache=False)
    assert status.available and '9.9.9' in status.message and 'sonnet' in status.models
    missing = agents.GeminiCLIProvider(executable=str(Path(FAKE).with_name('nope.exe')))
    missing._explicit_executable = True
    assert not missing.validate(timeout=5, use_cache=False).available


def test_npm_shim_runs_through_node_and_unresolved_shims_keep_argv_plain(tmp_path, monkeypatch):
    npm = tmp_path / 'npm'
    script = npm / 'node_modules' / '@anthropic-ai' / 'claude-code' / 'cli.js'
    script.parent.mkdir(parents=True)
    script.write_text('// cli', 'utf-8')
    shim = npm / 'claude.cmd'
    shim.write_text('@ECHO off\r\nGOTO start\r\n:start\r\nSETLOCAL\r\nSET dp0=%~dp0\r\n'
                    '"%_prog%"  "%dp0%\\node_modules\\@anthropic-ai\\claude-code\\cli.js" %*\r\n', 'utf-8')
    node = tmp_path / 'node.exe'
    node.write_bytes(b'')
    monkeypatch.setattr(agents.shutil, 'which', lambda name: str(node) if name == 'node' else None)
    provider = agents.ClaudeCodeCLIProvider(executable=str(shim))
    assert provider._launch_prefix() == [str(node), str(script)] and provider._argv_safe()
    monkeypatch.setattr(agents.shutil, 'which', lambda name: None)
    assert provider._launch_prefix() == [str(shim)] and not provider._argv_safe()
    help_text = '-p --output-format --json-schema --tools --disallowedTools'
    argv = provider._request_command(help_text, '', argv_safe=False)
    assert '--tools' not in argv and '--disallowedTools' in argv


def test_settings_factory_and_service_list_know_the_new_transports():
    from twobyteasr.providers.llm_config import AI_SERVICE_SPECS, activate_ai_service
    from twobyteasr.providers.endpoint_editor_ui import EndpointEditor
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, _merge_known_settings
    for service, cls in (('claude_code_cli', agents.ClaudeCodeCLIProvider), ('gemini_cli', agents.GeminiCLIProvider),
                         ('codebuddy_cli', agents.CodeBuddyCLIProvider)):
        spec = AI_SERVICE_SPECS[service]
        assert spec['transport'] == service and spec['provider'] == cls.provider_id
        settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        activate_ai_service(settings, service, stage='polish')       # edits settings in place
        merged, warnings = _merge_known_settings(DEFAULT_SETTINGS, settings)
        assert merged['models']['polish_transport'] == service, warnings
        adapter = adapter_for_stage(merged, 'polish')
        assert isinstance(adapter, cls) and adapter.transport is AITransport(service)
        assert EndpointEditor._service_for_settings(service, '', '') == service
