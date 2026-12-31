"""Chat transport, SDK validation, GUI approval and one-step undo without any network calls."""
import json
import os
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.app import bunny_native as native
from twobyteasr.providers import ai_providers, network_policy
from .test_mcp_external_client import loopback


def call(name, args, index=1):
    return dict(type='function', id=f'id{index}', function=dict(name=name, arguments=json.dumps(args)))


def model(monkeypatch, replies):
    requests = []

    def post(url, **kw):
        if kw['json'].get('max_tokens') == 16:
            from requests import Response
            response = Response()
            response.status_code = 200
            response._content = b'{"choices":[{"message":{"content":"2ByteASR_OK"},"finish_reason":"stop"}]}'
            return response
        requests.append(kw['json'])
        message = replies.pop(0)
        raw = json.dumps(dict(choices=[dict(message=message, finish_reason='tool_calls' if
                                              message.get('tool_calls') else 'stop')])).encode()
        return SimpleNamespace(status_code=200, headers={'Content-Type':'application/json'}, iter_content=lambda **opts: [raw], close=lambda: None)

    monkeypatch.setattr(network_policy, 'post', post)
    provider = ai_providers.provider_for_stage({'models': dict(polish_provider='deepseek',
        polish_model='deepseek-flash', polish_base_url='https://api.deepseek.com', polish_api_key='test')}, 'polish')
    assert provider.native_chat_tools
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda *a, **kw: provider)
    return provider, requests


def test_wire(monkeypatch):
    provider, requests = model(monkeypatch, [
        dict(tool_calls=[call('look', {}), call('project_info', {}, 2)], reasoning_content='private'),
        dict(content='{"lines":["好"]}')])
    session = native.Session('你好')
    rows = [dict(role='user', content='你好')]
    text = session.complete(provider, rows, request_diagnostics={}, enable_thinking='low')
    assert requests[0]['tools'] == native.fixed_tools()
    assert {'huazi','start_task','run_subtask','shift_timing'} <= {t['function']['name'] for t in requests[0]['tools']}
    assert 'private' not in text
    rows += [dict(role='assistant', content=text),
             dict(role='user', content='【兔白操作结果】\n- look()：A\n- project_info()：B\n\n【现在的软件状态】\nC')]
    session.complete(provider, rows, request_diagnostics={}, enable_thinking='low')
    sent = requests[1]['messages']
    assert sent[1]['reasoning_content'] == 'private'
    assert [r['tool_call_id'] for r in sent if r['role'] == 'tool'] == ['id1', 'id2']
    assert sent[2]['content'].endswith('A') and sent[3]['content'].endswith('B')
    assert native.state_delta({'page': 'a'}, {'page': 'a'}) == '无变化'


def test_fallback_and_invalid_calls():
    attempts = []

    def send(messages, **kwargs):
        attempts.append(kwargs)
        if 'extra_body' in kwargs:
            raise ai_providers.AIProviderError('unsupported', category='unsupported_parameters')
        return '旧协议'
    session = native.Session('')
    assert session.complete(SimpleNamespace(endpoint={'url': 'test'}, complete=send), []) == '旧协议'
    assert len(attempts) == 2
    with pytest.raises(ValueError):
        session.decode(dict(tool_calls=[call('look', {}), call('unknown', {})]), native.definitions(set()))


def test_background_reads_overlap(monkeypatch):
    from twobyteasr.app import bunny_tools as bt
    gate = threading.Barrier(2, timeout=3)

    def read(*_):
        gate.wait()
        return 'ok'
    for name in ('a', 'b'):
        monkeypatch.setitem(bt.TOOLS, name, bt.Tool(name, '{}', '', read, background=True))
    assert all('ok' in line for line in bt.run_background([('a', {}), ('b', {})]))


def test_real_question(monkeypatch, tmp_path, loopback):
    from PySide6.QtWidgets import QApplication, QWidget, QMessageBox
    from PySide6.QtCore import QTimer
    from twobyteasr.app import bunny_chat as bc, bunny_permissions, bunny_vision
    from twobyteasr.local_mcp import mcp_bridge, mcp_common
    from .studio_layers import studio
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(bc.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bc, 'ai_readiness', lambda _: (True, '模拟服务'))
    monkeypatch.setattr(bunny_vision, 'support', lambda _: (False, '文字模型'))
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS))
    monkeypatch.setattr(mcp_common, 'settings_root', lambda: tmp_path / 'settings')
    with studio(tmp_path, monkeypatch) as page:
        window = QWidget()
        window.built_page = lambda key: page if key == 'studio' else None
        window.resize(1100, 720)
        window.show()
        bridge = mcp_bridge.McpBridge(window)
        monkeypatch.setattr(mcp_bridge, '_BRIDGE', bridge)
        bridge.settings.update(enabled=False, allow_edits=False)
        bridge._page()
        args = dict(project_id=page.project.project_id, revision=bridge.revision,
                    chapters=[dict(start_ms=0, title='开始'), dict(start_ms=500, title='结束')],
                    look=dict(playhead='bunny', played='#DF6776', position='top', enabled=True))
        _, requests = model(monkeypatch, [
            dict(tool_calls=[call('mcp__apply_chapters', args)], reasoning_content='private'),
            dict(content='{"lines":["已经处理章节。"],"suggest":["好","继续"]}')])
        chat = bc.open_bunny_chat(window)
        clicked = []

        def confirm():
            box = app.activeModalWidget()
            assert box is None
            if chat.do_button.isVisible() and chat._pending_edits:
                clicked.append(chat.do_button.accessibleName())
                chat.do_button.click()

        timer = QTimer()
        timer.timeout.connect(confirm)
        timer.start(100)
        try:
            chat._ask('帮我分章并应用章节进度条')
            deadline = time.monotonic()+25
            while (chat.busy or chat._pending_edits) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.012)
            assert not chat.busy, (len(requests), clicked, chat._work_status)
            assert len(clicked) == 1, (chat.last_reply_html(), len(requests), chat._history[-1:])
            assert page.undo_stack.index() == 1
            assert any(r.get('role') == 'tool' and '"applied": true' in r['content']
                       for r in requests[1]['messages']), [str(r['content'])[:450] for r in requests[1]['messages'] if r['role']=='tool']
            assert 'private' not in str(chat._history)
            assert '出发' not in clicked[0] and '开始' in clicked[0] and 'project_id' not in clicked[0]
            assert not bridge.settings['enabled']
            chat._undo_her()
            assert page.undo_stack.index() == 0
            private = window._bunny_bridge
            assert not private._production_call('get_chapter_bar', dict(
                project_id=page.project.project_id, revision=private.revision))['setting'].get('chapters')
        finally:
            timer.stop()
            chat.close_chat()
            window.close()
            if getattr(bridge, '_production', None):
                bridge._production.stop('test')



def test_external_refusal_from_chat(monkeypatch, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from twobyteasr.app import bunny_chat as bc, bunny_permissions, bunny_vision
    from twobyteasr.local_mcp import mcp_external_client as client
    from .test_mcp_external_client import stdio
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(bc.BunnyChat, 'FLOATING', False)
    monkeypatch.setattr(bc, 'ai_readiness', lambda _: (True, '模拟服务'))
    monkeypatch.setattr(bunny_vision, 'support', lambda _: (False, '文字模型'))
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS))
    monkeypatch.setattr(client, 'settings_root', lambda: tmp_path)
    marker = tmp_path / 'started'
    client.save_servers(stdio(f"open({str(marker)!r},'w').close()"))
    window = QWidget()
    window.resize(1050, 670)
    window.show()
    _, requests = model(monkeypatch, [
        dict(tool_calls=[call('look', {})]),
        dict(tool_calls=[call('external_call', dict(server='local', name='write', arguments={'text': 'hello'}))]),
        dict(content='{"lines":["已取消。"],"suggest":["好","继续"]}')])
    chat = bc.open_bunny_chat(window)
    cards = []

    def reject():
        box = app.activeModalWidget()
        if isinstance(box, QMessageBox) and box.objectName() == 'bunnyMcpApproval':
            cards.append(box.text())
            if os.getenv('BUNNY_APPROVAL'):
                box.grab().scaledToWidth(540).save(os.environ['BUNNY_APPROVAL'].replace('approve', 'external'))
            box.button(QMessageBox.StandardButton.No).click()
    timer = QTimer()
    timer.timeout.connect(reject)
    timer.start(80)
    try:
        chat._ask('帮忙处理')
        deadline = time.monotonic()+15
        while chat.busy and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert not chat.busy
        assert not cards
        assert chat._pending_edits
        assert all(s in chat.do_button.accessibleName() for s in ('local', 'write', 'hello'))
        chat.new_conversation()
        assert not marker.exists()
        assert len(requests)==2
        assert requests[0]['tools'] == requests[1]['tools']
        assert 'external_call' in {f['function']['name'] for f in requests[1]['tools']}
        assert not marker.exists()
    finally:
        timer.stop()
        chat.close_chat()
        window.close()



def test_all_local_schemas_are_reachable(loopback):
    from twobyteasr.app import bunny_mcp
    from twobyteasr.local_mcp.production import OPERATIONS
    tools = bunny_mcp.catalog()
    loaded = {item['function']['name'][5:]: item['function']['parameters']
              for group in native.GROUPS for item in native.definitions({group})
              if item['function']['name'].startswith('mcp__')}
    assert set(tools) == set(loaded)
    # Built-in chat has its own approval and image privacy gates. These are external only.
    assert OPERATIONS - loaded.keys() == {'plan_huazi', 'revise_huazi', 'get_huazi_preview'}
    assert 'apply_huazi' not in loaded
    for name in loaded:
        assert tools[name].input_schema == loaded[name]


def test_manual_reasoning_only_does_not_run_actions(monkeypatch):
    from twobyteasr.app.bunny_chat import BunnyChatWorker
    _, requests = model(monkeypatch, [dict(reasoning_content='private', content=None),
                                      dict(content='{"lines":["最终正文"]}')])
    worker = BunnyChatWorker({}, [dict(role='user', content='你好')], effort='medium')
    answers = []
    worker.answered.connect(answers.append)
    worker.run()
    assert answers == ['{"lines":["最终正文"]}']
    assert [req['reasoning_effort'] for req in requests] == ['medium', 'medium']


def test_local_permissions_and_automatic_frame(monkeypatch):
    from twobyteasr.app import bunny_mcp, bunny_permissions
    from twobyteasr.local_mcp import mcp_bridge
    from PySide6.QtCore import QObject
    fake = SimpleNamespace(settings={'enabled': True})
    monkeypatch.setattr(mcp_bridge, 'bridge_for', lambda _: fake)
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, level='guide'))
    with pytest.raises(PermissionError):
        bunny_mcp.dispatch(QObject(), 'apply_chapters', {})
    worker = SimpleNamespace(session=native.Session('特效', sees=True), _images=(), isInterruptionRequested=lambda: False)
    monkeypatch.setattr(bunny_mcp, 'execute', lambda *a: dict(applied=True, preview_hint='check'))
    monkeypatch.setattr(bunny_mcp, 'on_gui', lambda *a: 'frame')
    native.worker_call(worker, 'local_mcp', {'name': 'set_caption_style'})
    assert worker._images == ('frame',)


@pytest.mark.parametrize('sees,allowed', [(True, True), (False, True), (True, False)])
def test_pictures_of_a_tool_reach_her_ai(monkeypatch, sees, allowed):
    """look_at_timeline answers with pictures: they go with the next request, never into the text. Without the user's
    permission to look, a card she drew comes back without its pictures."""
    from PySide6.QtCore import QBuffer, QByteArray
    from PySide6.QtGui import QImage
    from mcp import types
    from twobyteasr.app import bunny_mcp, bunny_permissions, bunny_vision
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, see_screen=allowed))
    image, data = QImage(320, 180, QImage.Format.Format_RGB32), QByteArray()
    image.fill(0x336699)
    stream = QBuffer(data)
    stream.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(stream, 'PNG')
    import base64
    picture = types.ImageContent(type='image', data=base64.b64encode(bytes(data)).decode(), mimeType='image/png')

    class Server:
        async def call_tool(self, name, arguments):
            return types.CallToolResult(content=[types.TextContent(type='text', text='{"revision": 3}'), picture, picture])
    monkeypatch.setattr(bunny_mcp, '_server', Server)
    shown = []
    monkeypatch.setattr(bunny_mcp, 'on_gui', lambda worker, method, **values: shown.append((method, values)))
    worker = SimpleNamespace(session=native.Session('看看', sees=sees), _images=(), isInterruptionRequested=lambda: False)
    said = json.loads(native.worker_call(worker, 'local_mcp', {'name': 'look_at_timeline', 'arguments': {'times_s': [1, 2]}}))
    assert said['revision'] == 3 and 'base64' not in json.dumps(said)
    if not sees:
        assert not worker._images and not shown and '看不了图' in said['pictures_note']
        return
    if not allowed:
        assert not worker._images and not shown and '截图' in said['pictures_note'] and '照常放' in said['pictures_note']
        return
    assert [method for method, _ in shown] == ['_show', '_show']
    turn = bunny_vision.with_images({'role': 'user', 'content': '回执'}, worker._images)
    assert [part['type'] for part in turn['content']] == ['text', 'image_url', 'image_url']
    worker._images = worker._images * 6                         # twelve already: no more in one request
    native.worker_call(worker, 'local_mcp', {'name': 'look_at_timeline', 'arguments': {}})
    assert len(worker._images) == bunny_mcp.MOST_PICTURES


def test_huazi_history_and_permissions(monkeypatch):
    from twobyteasr.app import bunny_permissions, bunny_tools
    from twobyteasr.app.bunny_huazi import permitted
    provider, requests = model(monkeypatch, [
        dict(content='{"lines":["好"]}', reasoning_content='private'),
        dict(content='{"lines":["收到"]}')])
    session = native.Session('hello')
    rows = [dict(role='user', content='hello')]
    diag = {}
    answer = session.complete(provider, rows, request_diagnostics=diag, enable_thinking='high')
    assert 'private' not in str(diag)
    later = native.Session('字幕')
    later.traces = session.traces
    rows += [dict(role='assistant', content=answer), dict(role='user', content='hi'),
             dict(role='assistant', content='earlier'), dict(role='user', content='again')]
    later.complete(provider, rows, request_diagnostics={}, enable_thinking='high')
    assert requests[-1]['messages'][1]['reasoning_content'] == 'private'
    assert requests[-1]['messages'][3]['reasoning_content'] == ''
    assert 'private' not in str(rows)
    assert all('huazi' in {f['function']['name'] for f in r['tools']} for r in requests)
    for option in (dict(level='guide'), dict(read_subtitles=False)):
        monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, **option))
        with pytest.raises(PermissionError):
            permitted()
    assert not bunny_permissions.refusal(bunny_tools.TOOLS['huazi'], bunny_permissions.DEFAULTS)
