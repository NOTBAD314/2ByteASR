"""What an AI editor is told, and how a misspelt call is answered (2026-12-22).

The tools are called the two ways they really are: through the outside MCP server, and through the chat's own
server inside the app with the chat's permissions.
"""
import asyncio
import gc
import json
from types import SimpleNamespace

import pytest
from anyio import from_thread
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.timeline import editing_guide

from .studio_layers import studio


def answers(server, calls):
    """What a client gets for ``calls`` (name, arguments), over the MCP protocol."""
    async def talk():
        async with Client(server) as client:
            return [await client.call_tool(name, arguments) for name, arguments in calls]
    return asyncio.run(talk())


@pytest.fixture
def collected_here():
    """The SDK runs each tool in a thread of its own; a garbage collection there would free the last page's widgets off
    the GUI thread and crash. The app has the same rule (``playback_gc_budget.install_gui_thread_collector``).

    First among a test's fixtures, so that nothing holds the page any more when it is freed; and freed before collecting
    is allowed again, or a thread the page left behind may be the one to do it."""
    gc.disable()
    yield
    gc.collect()
    gc.enable()


@pytest.fixture
def desk(collected_here, tmp_path, monkeypatch):
    """An open project and both ways to reach it: ``outside(name, **arguments)`` and ``chat(name, **arguments)``."""
    from PySide6.QtCore import QObject
    from twobyteasr.app import bunny_mcp, bunny_permissions
    from twobyteasr.local_mcp import mcp_common as common, mcp_stdio
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path / 'settings')
    monkeypatch.setattr(bunny_permissions, 'load', lambda: dict(bunny_permissions.DEFAULTS, level='auto', folders=[]))
    with studio(tmp_path, monkeypatch) as page:
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()                                   # follows the undo stack from now on

        # Only the pipe and the chat's worker are left out: both hand the request to the app on the GUI thread, which
        # is the one asyncio.run() runs in here (the SDK runs a tool in a thread of its own).
        def through_the_pipe(method, ctx=None, **params):
            try:
                return from_thread.run_sync(lambda: bridge._production_call(method, params))
            except BridgeError as error:
                raise mcp_stdio.BridgeRefused(f'[{error.code}] {error}') from error

        monkeypatch.setattr(mcp_stdio, '_call', through_the_pipe)
        monkeypatch.setattr(bunny_mcp, 'on_gui', lambda worker, method, _follow_job=False, **params: from_thread.run_sync(
            lambda: bunny_mcp.dispatch(window, method, params, confirmed=True)))
        server = mcp_stdio.build_server()

        def outside(name, **arguments):
            result, = answers(server, [(name, arguments)])
            if result.is_error:
                raise ToolError(result.content[0].text)
            return result.structured_content or json.loads(result.content[0].text)

        def chat(name, **arguments):
            return bunny_mcp.local_call(None, name, arguments)

        yield SimpleNamespace(page=page, bridge=bridge, outside=outside, chat=chat, server=server,
                              chat_server=bunny_mcp._server(), chat_bridge=lambda: bunny_mcp._bridge(window))
        for one in (bridge, getattr(window, '_bunny_bridge', None)):
            if getattr(one, '_production', None) is not None:
                one._production.stop('test')


def test_an_unknown_argument_is_named(desk):
    page = desk.page
    clip = page.project.video_tracks[0].clips[0]
    for call, bridge in ((desk.outside, desk.bridge), (desk.chat, desk.chat_bridge())):
        bridge._page()
        before, steps = page.project.to_dict(), page.undo_stack.count()
        right = dict(project_id=page.project.project_id, revision=bridge.revision, clip_id=clip.id, left=10)
        for wrong in (dict(clip='x'), dict(right, clip='x')):               # nothing else given; all the rest right
            with pytest.raises(ToolError) as error:
                call('set_clip_crop', **wrong)
            assert '没有参数「clip」' in str(error.value) and '「clip_id」' in str(error.value)
            assert 'zoom_to_fill' in str(error.value)                        # the whole list, not only the closest
        with pytest.raises(ToolError) as error:
            call('set_clip_crop', **right, lefts=3, zoom=2, colour='red')    # every one of them, not the first
        assert ('「lefts」（最接近的是「left」）、「zoom」（最接近的是「zoom_to_fill」）、「colour」。'
                in str(error.value))
        assert page.project.to_dict() == before and page.undo_stack.count() == steps
        assert call('set_clip_crop', **right)['undoable']                    # the same call without them goes through
        assert page.undo_stack.count() == steps + 1
        page.undo_stack.undo()
        page.undo_stack.clear()


def test_no_tool_takes_an_argument_it_does_not_have(desk):
    wrong = {'no_such_argument': 1}
    outside = asyncio.run(desk.server.list_tools())
    told = [result.content[0].text for result in answers(desk.server, [(tool.name, wrong) for tool in outside])
            if result.is_error]
    assert len(told) == len(outside) > 50
    inside = asyncio.run(desk.chat_server.list_tools())
    for tool in inside:
        with pytest.raises(ToolError) as error:
            desk.chat(tool.name, **wrong)
        told.append(str(error.value))
    for tool, text in zip([*outside, *inside], told, strict=True):
        assert f'{tool.name} 没有参数「no_such_argument」' in text
        assert all(name in text for name in tool.input_schema.get('properties', {}))


def test_the_guide_is_one_text_for_both(desk):
    desk.bridge.settings['allow_edits'] = False                              # reading it needs access, nothing more
    told = desk.outside('get_editing_guide')
    assert told == desk.chat('get_editing_guide')
    assert told['steps'] == editing_guide.STEPS and 500 < len(told['steps']) < 3500
    assert '游戏实况' in told['types'] and '特效少而准' in told['preferences'] and 'note' not in told
    desk.bridge.settings['enabled'] = False
    with pytest.raises(ToolError, match='unauthorized'):
        desk.outside('get_editing_guide')


def test_a_persons_preferences_are_not_overwritten(desk):
    from pathlib import Path
    first = desk.outside('get_editing_guide')
    path = Path(first['preferences_path'])
    assert path == editing_guide.preferences_path() and path.name == 'AI剪辑偏好.md'
    assert path.read_text(encoding='utf-8') == editing_guide.DEFAULT_PREFERENCES == first['preferences']
    assert '\n音效文件夹：\n' in first['preferences']

    # As Notepad saves it: a byte order mark and Windows line ends.
    mine = '音效文件夹：D:\\音效\r\n\r\n## 游戏实况\r\n\r\n- 每分钟最多两处\r\n\r\n## 访谈\r\n\r\n- 不加特效\r\n'
    path.write_bytes(b'\xef\xbb\xbf' + mine.encode('utf-8'))
    written = path.read_bytes()
    whole = desk.outside('get_editing_guide')
    assert whole['preferences'] == mine.replace('\r\n', '\n') and whole['types'] == ['游戏实况', '访谈']
    one = desk.outside('get_editing_guide', video_type='访谈')               # what holds for all, and that type
    assert 'D:\\音效' in one['preferences'] and '不加特效' in one['preferences'] and '每分钟' not in one['preferences']
    other = desk.outside('get_editing_guide', video_type='旅行')
    assert other['preferences'] == whole['preferences'] and '旅行' in other['note']
    assert path.read_bytes() == written

    for unusable in (b'', b' \r\n\r\n', '音效'.encode('gbk')):
        path.write_bytes(unusable)
        answer = desk.outside('get_editing_guide')
        assert answer['preferences'] == editing_guide.DEFAULT_PREFERENCES and path.name in answer['note']
        assert path.read_bytes() == unusable

    path.write_text('好' * 20001, encoding='utf-8')
    answer = desk.outside('get_editing_guide')
    assert answer['preferences'] == '好' * 20000 and '20000' in answer['note']


def test_every_tool_the_steps_name_exists():
    import asyncio
    import re
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.timeline.editing_guide import STEPS
    tools = {tool.name for tool in asyncio.run(build_server().list_tools())}
    assert set(re.findall(r'`([a-z_]+)`', STEPS)) <= tools
