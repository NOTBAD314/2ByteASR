import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from twobyteasr.providers import ai_connection_record, llm_config
from twobyteasr.providers.ai_providers import OpenAICompatibleProvider
from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot


@pytest.fixture
def relay():
    bodies = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            bodies.append(body)
            usage = dict(prompt_tokens=12, completion_tokens=30,
                         completion_tokens_details=dict(reasoning_tokens=24))
            answer = '{"ok":true}'
            self.send_response(200)
            if self.path.endswith('/responses'):
                self.send_header('Content-Type','application/json')
                reply = json.dumps(dict(status='completed',output_text=answer,usage={
                    'input_tokens':12,'output_tokens':30,'output_tokens_details':{'reasoning_tokens':24}}))
            elif body.get('stream'):
                self.send_header('Content-Type','text/event-stream')
                reply = ''.join('data: '+json.dumps(event)+'\n\n' for event in [
                    dict(choices=[dict(delta=dict(content=answer),finish_reason='stop')]),
                    dict(choices=[],usage=usage)])+'data: [DONE]\n\n'
            else:
                self.send_header('Content-Type','application/json')
                reply = json.dumps(dict(choices=[dict(message=dict(content=answer), finish_reason='stop')],usage=usage))
            self.end_headers()
            self.wfile.write(reply.encode())
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}/v1', bodies
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def settings_for(url, stream=None):
    settings = {'models':{'ai_service':'custom'}, 'switches':{'unified_glm_processing':False}}
    llm_config.update_active_profile(settings,base_url=url,model='deepseek-v4.1-flash-1017',
                                     protocol='openai_compatible_chat',stream=stream,structured_output=True)
    return settings


@pytest.mark.parametrize('stream',[None,False])
def test_wire_request_and_observed_thinking(relay,stream,monkeypatch):
    url, bodies = relay
    settings = settings_for(url,stream)
    snapshot = resolve_provider_snapshot(settings,stage='polish')
    endpoint = snapshot.endpoint()
    assert snapshot.structured_output is False
    provider = OpenAICompatibleProvider(endpoint)
    events = []
    monkeypatch.setattr('twobyteasr.recognition.cache.record_run_event',lambda event, **d:events.append((event,d)))
    diag = {}
    result = provider.structured_complete([{'role':'user','content':'Return JSON.'}],
        {'type':'object','properties':{'ok':{'type':'boolean'}}}, max_tokens=100,
        stage='polished', operation_kind='polish', request_diagnostics=diag, timeout=3,
        on_stream_event=(lambda *_:None) if stream is False else None)
    assert result == {'ok':True} and len(bodies) == 1
    assert bool(bodies[0].get('stream')) is (stream is not False)
    assert bodies[0]['response_format']=={'type':'json_object'} and 'tools' not in bodies[0]
    assert any(k=='provider_thinking_warning' and v['reasoning_tokens']==24 and 'stream' in v['message']
               for k,v in events)


@pytest.mark.parametrize('stream', [True, False])
def test_unverified_responses_relay_gets_json_mode(relay, stream):
    url, bodies = relay
    settings = settings_for(url, stream)
    llm_config.update_active_profile(settings, protocol='responses')
    provider = OpenAICompatibleProvider(resolve_provider_snapshot(settings,stage='polish').endpoint())
    result = provider.structured_complete([{'role':'user','content':'Return JSON.'}],
        {'type':'object','properties':{'ok':{'type':'boolean'}}}, stage='polished',
        operation_kind='polish', max_tokens=100, request_diagnostics={}, timeout=3)
    assert result == {'ok':True}
    assert len(bodies)==1 and bodies[0]['text']['format'] == {'type':'json_object'}
    assert bool(bodies[0].get('stream')) is stream


def test_relay_editor_controls_and_probe_advice(monkeypatch,tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.providers.endpoint_editor_ui import EndpointEditor
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(EndpointEditor,'_queue_model_discovery',lambda *_:None)
    monkeypatch.setattr(ai_connection_record,'record_path',lambda:tmp_path/'probe.json')
    settings = settings_for('https://ai-api.minekuai.cn/v1')
    editor = EndpointEditor('字幕校对模型','#aa6677','polish',settings)
    try:
        assert not editor.stream_output.isHidden() and editor.stream_output.isChecked()
        assert not editor.structured_output.isChecked()
        editor.stream_output.setChecked(False)
        assert resolve_provider_snapshot(editor._provider_settings(), stage='polish').endpoint()['relay_stream']=='off'
        editor._tester = SimpleNamespace(settings=editor._provider_settings(), diagnostics={
            'reasoning_receipt':dict(thinking_compatibility='disable_not_configured',reasoning_tokens=24)})
        editor._connection_finished(True,'测试通过')
        assert '自定义思考 JSON' in editor.reasoning_status.text()
        frozen = resolve_provider_snapshot(editor._provider_settings(),stage='polish')
        assert ai_connection_record.probe_reasoning_tokens(frozen.execution_settings(),'polish')==24
        editor._tester = None
        editor.base_url.setText('https://api.deepseek.com/v1')
        assert editor.structured_output.isEnabled()
        editor.base_url.setText('https://relay.example/v1')
        assert editor.stream_output.isChecked() and not editor.structured_output.isChecked()
    finally:
        editor.close()
        editor.deleteLater()
        app.processEvents()
