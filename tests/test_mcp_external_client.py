import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from twobyteasr.local_mcp import mcp_external_client as client


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "settings_root", lambda: tmp_path)


def worker(fn, *args, **kwargs):
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(fn, *args, **kwargs).result(timeout=30)


def stdio(program):
    return {"local": {"transport": "stdio", "command": sys.executable, "args": ["-c", program]}}


def test_recovery_requires_review(tmp_path):
    config = stdio("pass")
    client.save_servers(config)
    client.save_servers({})
    with pytest.raises(ValueError):
        client.save_servers({"bad": {"transport": "http", "url": "file:///tmp/test"}})
    assert client.load_servers() == ({}, False)
    client._path().write_text("{")
    assert client.load_servers() == (config, True)
    with pytest.raises(PermissionError):
        worker(client.discover)
    client.save_servers({})
    assert worker(client.discover) == []
    with pytest.raises(RuntimeError):
        client.discover()


def test_denied_never_starts_process(tmp_path):
    path = tmp_path / "started"
    client.save_servers(stdio(f"open({str(path)!r},'w').close()"))
    prompts = []
    with pytest.raises(PermissionError):
        worker(client.call_tool, "local", "write", {"text": "hello"}, confirm=prompts.append)
    assert all(word in prompts[0] for word in ("local", "write", "hello"))
    assert not path.exists()

    def revoke(prompt):
        client.save_servers({})
        return True

    with pytest.raises(PermissionError):
        worker(client.call_tool, "local", "write", {}, confirm=revoke)
    assert not path.exists()


@pytest.fixture
def loopback():
    # Windows asyncio makes a socketpair even for stdio. With loopback denied
    # the CPython 3.10 fallback can block forever in accept before our deadline.
    with socket.socket() as listener, socket.socket() as peer:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        peer.settimeout(1)
        if peer.connect_ex(listener.getsockname()) in (13, 10013):
            pytest.skip("MCP integration tests require local loopback access")


def test_timeout_ends_process(tmp_path, monkeypatch, loopback):
    import psutil
    import mcp.client.stdio
    path = tmp_path / "pid"
    client.save_servers(stdio(f"import os,time;open({str(path)!r},'w').write(str(os.getpid()));time.sleep(90)"))
    monkeypatch.setattr(client, "_TIMEOUT", 1)
    assert "error" in worker(client.discover)[0]
    assert not psutil.pid_exists(int(path.read_text()))


def test_stdio(loopback):
    client.save_servers(stdio("""
import sys,json
for line in sys.stdin:
    q=json.loads(line)
    if 'id' not in q: continue
    result={'initialize':dict(protocolVersion='2025-06-18',capabilities={'tools':{}},serverInfo=dict(name='demo',version='1')),
            'tools/list':{'tools':[dict(name='write',inputSchema={'type':'object'})]},
            'tools/call':{'content':[dict(type='text',text='received')]}}[q['method']]
    print(json.dumps(dict(jsonrpc='2.0',id=q['id'],result=result)),flush=True)
"""))
    assert worker(client.discover)[0]["name"] == "write"
    result = worker(client.call_tool, "local", "write", {}, confirm=lambda _: True)
    assert result["content"][0]["text"] == "received"


def test_http_and_sse(loopback):
    from contextlib import asynccontextmanager
    import uvicorn
    from mcp import types
    from mcp.server import Server
    from mcp.server.sse import SseServerTransport
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from starlette.applications import Starlette
    from starlette.routing import Mount

    async def listing(ctx, params):
        return types.ListToolsResult(tools=[types.Tool(name="write", input_schema={"type": "object"})])

    async def calling(ctx, params):
        return types.CallToolResult(content=[types.TextContent(type="text", text="ok")])

    app = Server("demo", on_list_tools=listing, on_call_tool=calling)
    http = StreamableHTTPSessionManager(app)
    sse = SseServerTransport("/messages/")

    async def connect(scope, receive, send):
        async with sse.connect_sse(scope, receive, send) as (r, w):
            await app.run(r, w, app.create_initialization_options())

    @asynccontextmanager
    async def lifespan(app):
        async with http.run():
            yield

    web = Starlette(lifespan=lifespan, routes=[Mount("/http", app=http.handle_request),
                                              Mount("/sse/messages", app=sse.handle_post_message),
                                              Mount("/sse", app=connect)])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(web, log_level="error", timeout_graceful_shutdown=1))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.02)
            assert server.started
            client.save_servers({kind: {"transport": kind, "url": f"{base}/{kind}/"} for kind in ("http", "sse")})
            tools = worker(client.discover)
            assert [tool.get("name") for tool in tools] == ["write", "write"], tools
            for kind in ("http", "sse"):
                result = worker(client.call_tool, kind, "write", {}, confirm=lambda _: True)
                assert result["content"][0]["text"] == "ok"
        finally:
            server.should_exit = True
            thread.join(5)


def test_settings_editor():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.settings_external_mcp import ExternalServersDialog
    app = QApplication.instance() or QApplication([])
    dlg = ExternalServersDialog(None)
    dlg.editor.setPlainText("{")
    dlg.accept()
    assert dlg.status.text() and not client._path().exists()
    dlg.editor.setPlainText('{"demo":{"transport":"sse","url":"http://localhost/sse"}}')
    dlg.accept()
    assert dlg.result() == 1 and "demo" in client.load_servers()[0]
