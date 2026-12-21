"""A translation through a self-hosted OpenAI-compatible server (2026-12-20, user report).

「重新测试」 passed, the workbench then failed 866 of 866 captions with "circuit 已打开": the
first batches were refused for their size, and the pause that followed hid the reason and never
ended. A real loopback HTTP server stands in for llama.cpp / LM Studio.
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from twobyteasr.providers import endpoint_limits, llm_adapter, llm_config
from twobyteasr.providers.provider_service import ProviderHealthState, ProviderService
from twobyteasr.subtitle_rules.subtitle_translation import SourceCue, TranslationSource, translate


class LocalServer:
    """``refuse(body)`` returns (status, error) to reject a request, or None to answer it."""

    def __init__(self, refuse=lambda body: None):
        self.refuse, self.bodies = refuse, []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.bodies.append(body)
                refused = outer.refuse(body)
                if refused:
                    return self.reply(refused[0], {'error': refused[1]})
                text = body['messages'][-1]['content']
                ids = json.loads(text)['output_ids'] if text.startswith('{') else []
                answer = json.dumps({'items': [{'id': i, 'translation': '今天天气真好'} for i in ids]}, ensure_ascii=False)
                self.reply(200, {'id': 'x', 'model': 'm', 'usage': {}, 'choices': [
                    {'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': answer}}]})

            def reply(self, status, body):
                raw = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.http.server_port}/v1'

    def client(self, service=None):
        settings = {'switches': {}, 'models': {
            'polish_provider': 'custom', 'polish_base_url': self.base, 'polish_model': 'local-model',
            'polish_protocol': 'openai_compatible_chat', 'polish_transport': 'openai_compatible',
            llm_config.ACTIVE_SERVICE_KEY: 'custom',
            llm_config.PROFILES_KEY: {'custom': dict(provider='custom', base_url=self.base, model='local-model',
                                                     protocol='openai_compatible_chat', transport='openai_compatible')}}}
        return (service or ProviderService(workers=4)).client_for_stage(settings, 'polish')


@pytest.fixture
def serve():
    servers = []

    def start(refuse=lambda body: None):
        servers.append(LocalServer(refuse))
        return servers[-1]
    yield start
    for server in servers:
        server.http.shutdown()
        server.http.server_close()


def source(count):
    return TranslationSource(cues=tuple(SourceCue(f'c{i}', '今日はいい天気ですね', i * 2000, i * 2000 + 1800, '', '', i)
                                        for i in range(count)), records={}, references={}, language='ja')


def lines_in(body):
    return len(json.loads(body['messages'][-1]['content'])['output_ids'])


def too_long(limit):
    def refuse(body):
        if lines_in(body) > limit:
            return 400, {'code': 400, 'type': 'exceed_context_size_error',
                         'message': 'request (5239 tokens) exceeds the available context size (4096 tokens), try increasing it'}
    return refuse


def test_a_batch_that_does_not_fit_the_context_is_split_until_it_does(serve):
    server = serve(too_long(6))
    result = translate(source(120), None, server.client(), target='zh-Hans', workers=4, max_items=40)
    assert len(result.translations) == 120 and not result.failed


def test_the_size_that_fits_is_remembered_for_the_rest_of_the_run(serve):
    server = serve(too_long(6))
    translate(source(400), None, server.client(), target='zh-Hans', workers=1, max_items=40)
    refused = [body for body in server.bodies if lines_in(body) > 6]
    assert len(refused) <= 3                        # 40, 20, 10: learned once, not once per batch


def test_one_caption_that_does_not_fit_stops_the_run_and_says_why(serve):
    server = serve(too_long(0))
    result = translate(source(200), None, server.client(), target='zh-Hans', workers=4, max_items=40)
    assert len(result.failed) == 200
    assert endpoint_limits.CONTEXT_HINT in result.fatal_error and 'circuit' not in result.fatal_error
    assert len(server.bodies) < 40


def test_json_mode_that_the_server_does_not_know_is_left_out(serve):
    def refuse(body):
        if (body.get('response_format') or {}).get('type') == 'json_object':
            return 400, "'response_format.type' must be 'json_schema' or 'text'"
    llm_adapter._RESPONSE_FORMAT_REJECTED.clear()
    server = serve(refuse)
    result = translate(source(120), None, server.client(), target='zh-Hans', workers=1, max_items=40)
    assert len(result.translations) == 120
    assert sum('response_format' in body for body in server.bodies) == 1


def test_a_refused_request_does_not_pause_the_service(serve):
    server = serve(lambda body: (400, {'message': 'unknown field', 'type': 'invalid_request_error'}))
    service = ProviderService(workers=2)
    result = translate(source(200), None, server.client(service), target='zh-Hans', workers=2, max_items=40)
    assert all('unknown field' in reason for reason in result.failed.values())


def test_the_pause_ends_and_names_what_went_wrong(serve):
    down = [True]
    server = serve(lambda body: (500, {'message': 'out of memory'}) if down[0] else None)
    service = ProviderService(workers=1, circuit_failures=2, circuit_seconds=1.0)
    client = server.client(service)
    failed = translate(source(160), None, client, target='zh-Hans', workers=1, max_items=40, retry_wait=lambda seconds: True)
    assert len(failed.failed) == 160
    paused = [reason for reason in failed.failed.values() if 'degraded' in reason]
    assert paused and all('out of memory' in reason for reason in paused)
    down[0] = False
    time.sleep(1.1)
    again = translate(source(40), None, client, target='zh-Hans', workers=1, max_items=40)
    assert len(again.translations) == 40
    assert client.cached_health().state is ProviderHealthState.READY


@pytest.mark.parametrize('error, expected', [
    ({'type': 'exceed_context_size_error', 'message': ''}, True),
    ({'code': 'context_length_exceeded', 'message': ''}, True),
    ({'message': "This model's maximum context length is 8192 tokens. However, you requested 15239 tokens"}, True),
    ('Trying to keep the first 5000 tokens when context overflows. However, the model is loaded with context length of only 4096 tokens', True),
    ({'message': 'model not found'}, False),
    (None, False),
])
def test_how_servers_say_the_context_is_too_small(error, expected):
    assert endpoint_limits.context_overflow(400, error) is expected


@pytest.mark.parametrize('host', ['127.0.0.1', 'localhost'])
def test_this_computer_is_reached_without_the_proxy(serve, monkeypatch, host):
    """A proxy (common in mainland China) that cannot reach back into this computer."""
    from twobyteasr.providers import network_policy
    server = serve()
    for name in ('HTTP_PROXY', 'http_proxy', 'ALL_PROXY', 'all_proxy'):
        monkeypatch.setenv(name, 'http://127.0.0.1:9')
    for name in ('NO_PROXY', 'no_proxy'):
        monkeypatch.delenv(name, raising=False)
    reply = network_policy.request('post', server.base.replace('127.0.0.1', host) + '/chat/completions',
                                   json={'messages': [{'role': 'user', 'content': 'x'}]}, timeout=5)
    assert reply.status_code == 200
    with pytest.raises(network_policy.requests.exceptions.ProxyError):      # anything else keeps the proxy
        network_policy.request('get', 'http://example.invalid/', timeout=5)
