"""斷句選本機服務、校對選 CLI 帳號時，工作台的 AI 斷句要送到本機服務，不能把字幕交給 CLI 帳號。

收件的兩邊都是替身：本機服務是這個測試自己開的迴路埠，CLI 是 fixtures 裡只會記錄的假程式。
設定由設定頁自己的存檔函式產生；斷句走工作台背景工作呼叫的同一個函式。
"""
import copy
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.providers import agent_cli_providers as agents
from twobyteasr.providers.ai_providers import AITransport, provider_for_stage, transport_for_stage
from twobyteasr.providers.llm_config import AI_SERVICE_SPECS
from twobyteasr.storage.settings import DEFAULT_SETTINGS
from twobyteasr.subtitle_rules.sentence_refine import refine_cues_with_llm

FAKE = Path(__file__).parent / 'fixtures' / 'agent_cli' / 'fake_agent_cli.py'
CLI_SERVICES = sorted(name for name, spec in AI_SERVICE_SPECS.items() if spec['transport'].endswith('_cli'))
LINES = {'c1': '今天天气很好我们继续出发', 'c2': '昨天下雨了大家待在家里'}
SCHEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}, 'text': {'type': 'string'}},
          'required': ['ok', 'text'], 'additionalProperties': False}


@pytest.fixture
def local_service():
    """一個 OpenAI 相容的本機服務：記下每次收到的內容，對每條字幕都回答「不用改」。"""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            text = '\n'.join(str(message['content']) for message in request['messages'])
            received.append(text)
            rows = [{'cue_id': cue_id, 'action': 'keep'} for cue_id, line in LINES.items() if line in text]
            body = json.dumps({'id': 'x', 'object': 'chat.completion', 'model': 'local-model', 'choices': [{
                'index': 0, 'finish_reason': 'stop',
                'message': {'role': 'assistant', 'content': json.dumps({'results': rows})}}]}).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SimpleNamespace(base=f'http://127.0.0.1:{server.server_address[1]}/v1', received=received)
    server.shutdown()
    server.server_close()


@pytest.fixture
def cli_account(tmp_path, monkeypatch):
    """假的 Claude Code CLI；回傳它收到的每一份標準輸入。"""
    log = tmp_path / 'calls.jsonl'
    monkeypatch.setenv('FAKE_LOG', str(log))
    monkeypatch.setenv('FAKE_FLAVOR', 'claude')
    monkeypatch.setenv('FAKE_REPLY', 'ok')
    monkeypatch.setenv('TWOBYTEASR_CLAUDE_CODE_EXECUTABLE', str(FAKE))
    monkeypatch.setattr(agents.ClaudeCodeCLIProvider, '_launch_prefix', lambda self: [sys.executable, str(FAKE)])
    agents.AgentCLIProvider._help_cache.clear()
    yield lambda: ([json.loads(line)['stdin'] for line in log.read_text('utf-8').splitlines()] if log.exists() else [])
    agents.AgentCLIProvider._help_cache.clear()


def role(service, *, base_url='', model=''):
    spec = AI_SERVICE_SPECS[service]
    return dict(service=service, transport=spec['transport'], provider=spec['provider'], base_url=base_url, model=model,
                key='', key_state='unchanged', protocol='auto', json_mode=True, structured_output=True, stream=False)


def saved(*, correction, line_breaking, unified=False):
    """設定頁按下儲存後，兩個角色會得到的設定。"""
    from twobyteasr.app.ui import persist_ai_configuration
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    result = persist_ai_configuration(SimpleNamespace(RUNTIME_SETTINGS=settings), correction, line_breaking,
                                      unified=unified, share_key=False, require_ready=False, dry_run=True)
    settings['models'].update(result['models'])
    settings['switches']['unified_glm_processing'] = result['unified']
    return settings


def test_captions_go_to_the_local_service_and_not_to_the_cli_account(local_service, cli_account):
    settings = saved(correction=role('claude_code_cli', model='sonnet'),
                     line_breaking=role('custom', base_url=local_service.base, model='local-model'))
    project = SubtitleProject(media=StudioMedia('fixture.mp4'), generation_metadata={'language': 'zh'}, cues=[
        StudioCue(cue_id, index * 5000, index * 5000 + 4000, line) for index, (cue_id, line) in enumerate(LINES.items())])
    try:
        outcome = refine_cues_with_llm(project.cues, project=project, runtime_settings=settings, boundary_only=True)
    finally:
        leaked = [line for line in LINES.values() if any(line in text for text in cli_account())]
        assert leaked == [], '字幕被交給了校對用的 CLI 帳號'
    assert len(local_service.received) == 1 and all(line in local_service.received[0] for line in LINES.values())
    assert {action.cue_id: action.action for action in outcome.actions} == {'c1': 'keep', 'c2': 'keep'}


def test_correction_still_goes_to_the_cli_account(local_service, cli_account):
    settings = saved(correction=role('claude_code_cli', model='sonnet'),
                     line_breaking=role('custom', base_url=local_service.base, model='local-model'))
    answer = provider_for_stage(settings, 'polish').structured_complete(
        [{'role': 'user', 'content': LINES['c1']}], SCHEMA, timeout=30)
    assert answer == {'ok': True, 'text': '兔白字幕'}
    assert len(cli_account()) == 1 and LINES['c1'] in cli_account()[0]
    assert local_service.received == []


@pytest.mark.parametrize('service', CLI_SERVICES)
def test_each_role_keeps_its_own_way_out(service):
    settings = saved(correction=role(service), line_breaking=role('custom', base_url='http://127.0.0.1:1/v1', model='m'))
    assert transport_for_stage(settings, 'group') is AITransport.OPENAI_COMPATIBLE
    assert transport_for_stage(settings, 'polish') is AITransport(AI_SERVICE_SPECS[service]['transport'])


@pytest.mark.parametrize('service', CLI_SERVICES)
def test_the_other_way_round_as_well(service):
    """校對用 API 服務、斷句用 CLI 帳號：斷句交給它自己的 CLI，校對不受影響。"""
    api = role('deepseek', base_url=AI_SERVICE_SPECS['deepseek']['base_url'], model='deepseek-chat')
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    settings['switches']['unified_glm_processing'] = False
    spec = AI_SERVICE_SPECS[service]
    settings['models'].update(ai_service='deepseek', polish_provider=api['provider'], polish_transport=api['transport'],
                              group_provider=spec['provider'], group_transport=spec['transport'], group_base_url='')
    assert transport_for_stage(settings, 'group') is AITransport(spec['transport'])
    assert transport_for_stage(settings, 'polish') is AITransport.OPENAI_COMPATIBLE


@pytest.mark.parametrize('service', CLI_SERVICES)
def test_one_service_for_both_is_unchanged(service):
    """「統一模型」開著時兩個角色都用同一個帳號；殘留的平鋪欄位不改變這一點。"""
    settings = saved(correction=role(service), line_breaking=role(service), unified=True)
    settings['models'].update(group_provider='bailian', group_transport='openai_compatible')
    assert {transport_for_stage(settings, stage) for stage in ('group', 'polish')} == {
        AITransport(AI_SERVICE_SPECS[service]['transport'])}


@pytest.mark.parametrize('service', CLI_SERVICES)
def test_the_same_account_for_both_ignores_an_old_flat_transport(service):
    """兩個角色分開設定但選同一個帳號：仍以帳號本身的通道為準，不理會過期的平鋪欄位。"""
    settings = saved(correction=role(service), line_breaking=role(service))
    settings['models']['group_transport'] = 'openai_compatible'
    assert transport_for_stage(settings, 'group') is AITransport(AI_SERVICE_SPECS[service]['transport'])
