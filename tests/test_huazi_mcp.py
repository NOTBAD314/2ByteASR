"""Local transport and approval contracts. Does not evaluate model quality."""
from io import BytesIO
import base64

from PIL import Image
import pytest
from .test_mcp_bridge import make_window, application, run_until
from twobyteasr.local_mcp import production_huazi as ops, production_text, mcp_common
from twobyteasr.local_mcp.mcp_bridge import McpBridge, BridgeError


@pytest.mark.parametrize('change', ['edit', 'revoke', 'screen', 'undo'])
def test_huazi_job_guards(application, tmp_path, monkeypatch, change):
    from twobyteasr.app import bunny_permissions
    from twobyteasr.caption_design import huazi
    from twobyteasr.providers import ai_providers
    monkeypatch.setattr(mcp_common, 'settings_root', lambda: tmp_path)
    window, page, _ = make_window(tmp_path)
    page.project.cues[0].end_ms = 2800
    bridge = McpBridge(window)
    request = dict(project_id=page.project.project_id, revision=bridge.revision, prompt='选几句')
    with pytest.raises(BridgeError, match='未开启'):
        bridge._production_call('plan_huazi', request)
    bridge.settings.update(enabled=True, allow_edits=False)
    with pytest.raises(BridgeError, match='allow_edits'):
        bridge._production_call('plan_huazi', request)
    bridge.settings['allow_edits'] = True
    monkeypatch.setattr(production_text, '_settings', lambda *_: {})
    monkeypatch.setattr(ai_providers, 'provider_for_stage', lambda *_: None)
    master = dict(looks=['comic'], palette=['#E4B543', '#F7AF83'], items=[dict(
        id=1, word='天気', look='comic', size='medium', position='top', strength='normal', reason='开心')])
    monkeypatch.setattr(huazi, 'plan', lambda *a, **kw: master)
    png = BytesIO()
    Image.new('RGB', (100, 60), '#8D642C').save(png, format='PNG')
    monkeypatch.setattr(ops, 'render', lambda *a: (master, {1: png.getvalue()}))
    job = bridge._production_call('plan_huazi', request)
    service = bridge._production
    run_until(lambda: service.jobs[job['job_id']]['status'] != 'running')
    done = service.jobs[job['job_id']]
    assert done['status'] == 'completed', done
    key = done['result']['plan_id']
    assert not page.undo_stack.index()
    monkeypatch.setattr(bunny_permissions, 'load', lambda: {'see_screen': False})
    with pytest.raises(BridgeError, match='截图'):
        bridge.op_apply_huazi(plan_id=key)
    with pytest.raises(BridgeError, match='截图'):
        service.dispatch('get_huazi_preview', plan_id=key, number=1)
    monkeypatch.setattr(bunny_permissions, 'load', lambda: {'see_screen': True})
    with pytest.raises(BridgeError, match='逐句'):
        bridge.op_apply_plan(plan_id=key)
    from twobyteasr.local_mcp.huazi_tools import register_huazi_tools
    from mcp.server.mcpserver import MCPServer
    from mcp_types import ImageContent
    server = MCPServer(name='preview')
    register_huazi_tools(server, lambda method, ctx, **kw: service.dispatch(method, **kw))
    preview = server._tool_manager._tools['get_huazi_preview'].fn
    with pytest.raises(BridgeError, match='编号'):
        preview(None, key, 2)
    result = preview(None, key, 1)
    assert len(result.content) == 1 and isinstance(result.content[0], ImageContent)
    assert result.content[0].mime_type == 'image/png'
    assert base64.b64decode(result.content[0].data) == png.getvalue()
    monkeypatch.setattr(bridge, '_ask', lambda *a, **kw: None)
    assert bridge.op_apply_huazi(plan_id=key)['status'] == 'awaiting_approval'
    assert not page.undo_stack.index()
    if change == 'edit':
        page.project.cues[0].text += '変更'
    elif change == 'revoke':
        bridge.settings['allow_edits'] = False
    elif change == 'screen':
        monkeypatch.setattr(bunny_permissions, 'load', lambda: {'see_screen': False})
    bridge._decided(key, True, False)
    if change == 'undo':
        assert page.undo_stack.index() == 1, bridge.plans[key].message
        assert bridge.op_undo_plan(plan_id=key)['status'] == 'awaiting_undo_approval'
        bridge.settings['allow_edits'] = False
        bridge._decided(key, True, True)
        assert page.undo_stack.index() == 1
        bridge.settings['allow_edits'] = True
        bridge.op_undo_plan(plan_id=key)
        bridge._decided(key, True, True)
    assert not page.undo_stack.index()
    page.undo_stack.indexChanged.disconnect(bridge._bump)
    service.stop()
