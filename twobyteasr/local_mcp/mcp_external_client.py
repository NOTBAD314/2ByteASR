"""Bunny's outbound MCP client. Import transports only in a requesting worker."""
from __future__ import annotations

import asyncio
import json
import os
import re
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from .mcp_common import settings_root

_TIMEOUT = 20
_lock = threading.Lock()


def _path() -> Path:
    return settings_root() / "mcp" / "external.json"


def validate(servers: dict) -> dict:
    if not isinstance(servers, dict) or len(servers) > 16:
        raise ValueError("请填入以服务名为键的 JSON 对象，最多 16 个服务。")
    for label, item in servers.items():
        if not re.fullmatch(r"[\w.-]{1,64}", label) or not isinstance(item, dict):
            raise ValueError("服务名请用文字、数字、点、横线或下划线，最多 64 字。")
        kind = item.get("transport")
        if kind == "stdio":
            command, args = item.get("command"), item.get("args", [])
            if (item.keys() - {"transport", "command", "args"} or not isinstance(command, str)
                    or not command.strip() or not isinstance(args, list)
                    or not all(isinstance(a, str) and "\0" not in a for a in args) or "\0" in command):
                raise ValueError(f"{label} 需要程序路径 command 和字符串数组 args。")
        elif kind in ("http", "sse"):
            url = item.get("url")
            parsed = urlsplit(url if isinstance(url, str) else "")
            if (item.keys() - {"transport", "url"} or parsed.scheme not in ("http", "https")
                    or not parsed.hostname or parsed.username is not None or parsed.port == 0
                    or parsed.fragment or any(ch.isspace() for ch in url)):
                raise ValueError(f"{label} 请填入 http 或 https 地址，不含账号密码和片段。")
        else:
            raise ValueError(f"{label} 的 transport 可填 stdio、http 或 sse。")
    return servers


def load_servers() -> tuple[dict, bool]:
    """A backup may include a since-revoked command. Show it only for manual recovery."""
    path = _path()
    for candidate in (path, path.with_suffix(".bak")):
        try:
            return validate(json.loads(candidate.read_text(encoding="utf-8"))), candidate != path
        except (ValueError, OSError, RecursionError):
            pass
    return {}, path.exists() or path.with_suffix(".bak").exists()


def _atomic(path: Path, servers: dict) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(json.dumps(servers, ensure_ascii=False, indent=2).encode())
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temp, path)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def save_servers(servers: dict) -> None:
    validate(servers)
    with _lock:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        previous, recovered = load_servers()
        if not recovered:
            _atomic(path.with_suffix(".bak"), previous if path.exists() else servers)
        _atomic(path, servers)


def _active() -> dict:
    if threading.current_thread() is threading.main_thread():
        raise RuntimeError("请在兔白工作线程连接外部 MCP。")
    servers, recovered = load_servers()
    if recovered:
        raise PermissionError("外部 MCP 配置损坏，请先在设置中核对备份并重新保存。")
    return servers


async def _exchange(label, spec, name=None, arguments=None):
    from contextlib import AsyncExitStack
    from mcp import ClientSession, StdioServerParameters, types

    async with AsyncExitStack() as scope:
        kind = spec["transport"]
        if kind == "stdio":
            from mcp.client.stdio import stdio_client
            err = scope.enter_context(open(os.devnull, "w"))
            transport = stdio_client(StdioServerParameters(command=spec["command"], args=spec.get("args", [])),
                                     errlog=err)
        elif kind == "http":
            from mcp.client.streamable_http import streamable_http_client
            transport = streamable_http_client(spec["url"])
        else:
            from mcp.client.sse import sse_client
            transport = sse_client(spec["url"])
        reader, writer, *_ = await scope.enter_async_context(transport)
        session = await scope.enter_async_context(ClientSession(reader, writer))
        await session.initialize()
        params = None
        tools = []
        for _ in range(32):
            page = await session.list_tools(params=params)
            for tool in page.tools:
                if name is not None and name == tool.name:
                    reply = await session.call_tool(name, arguments)
                    return reply.model_dump(mode="json", by_alias=True, exclude_none=True)
                tools.append(dict(server=label, name=tool.name, description=(tool.description or "")[:500],
                                  inputSchema=tool.input_schema))
            if not page.next_cursor:
                if name is not None:
                    raise ValueError("服务没有提供该工具")
                return tools
            params = types.PaginatedRequestParams(cursor=page.next_cursor)
        raise ValueError("外部 MCP 工具列表超过 32 页")


async def _discover(servers):
    results = await asyncio.gather(
        *(asyncio.wait_for(_exchange(label, spec), _TIMEOUT) for label, spec in servers.items()),
        return_exceptions=True,
    )
    tools = []
    for label, result in zip(servers, results):
        if isinstance(result, BaseException):
            tools.append({"server": label, "error": "连接失败或超时，请核对外部 MCP 配置。"})
        else:
            tools.extend(result)
    return tools


def discover() -> list[dict]:
    servers = _active()
    return asyncio.run(_discover(servers)) if servers else []


def call_tool(server: str, name: str, arguments: dict, *, confirm: Callable[[str], bool]) -> dict:
    """Require explicit approval even for tools advertising readOnlyHint."""
    spec = _active().get(server)
    if not spec or not isinstance(name, str) or not re.fullmatch(r"[\w./:-]{1,128}", name):
        raise ValueError("请先查找已配置的外部 MCP 服务和工具。")
    if not isinstance(arguments, dict):
        raise ValueError("工具参数必须是对象。")
    payload = json.dumps(arguments, ensure_ascii=False, allow_nan=False)
    source = spec["command"] if "command" in spec else spec["url"].split("?")[0]
    summary = payload if len(payload) <= 800 else payload[:800] + f"…（共 {len(payload)} 字）"
    prompt = f"允许这次外部 MCP 调用？\n服务 {server}（{source}）\n工具 {name}\n发送参数 {summary}"
    if confirm(prompt) is not True or spec != _active().get(server):
        raise PermissionError("未确认调用或服务配置已变化，未执行。")
    try:
        return asyncio.run(asyncio.wait_for(_exchange(server, spec, name, json.loads(payload)), _TIMEOUT))
    except Exception as exc:
        raise RuntimeError("外部 MCP 连接失败或超时，执行结果未知，请核对后再试。") from exc
