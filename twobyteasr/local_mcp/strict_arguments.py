"""Refuse a tool call that carries an argument the tool does not have (2026-12-22).

The MCP SDK drops such an argument in silence: ``set_clip_crop(lefts=10)`` answered "done" and cropped nothing, so an
AI could not learn that it had written the name wrong. Only the names of a tool's own arguments are looked at here;
what is inside a sheet, a plan's steps or a list of sounds is checked by the operation that reads it.
"""
from __future__ import annotations

import difflib

from mcp.server.mcpserver.exceptions import ToolError


def check(server) -> None:
    """Put the check in front of ``server.call_tool``, the one way in for both the outside server (which answers a
    client through it) and the chat's own. The tools are looked up at the call, so later ones are covered too."""
    run = server.call_tool

    async def call_tool(name, arguments, context=None):
        # Use the SDK's live registration, without formatting the entire
        # discovery catalog for every call. Older SDKs only expose list_tools.
        lookup = getattr(server, "_tool_input_schema", None)
        schema = lookup(name) if callable(lookup) else None
        if schema is None:
            schema = next((tool.input_schema for tool in await server.list_tools() if tool.name == name), None)
        if schema is not None:                              # an unknown tool is the SDK's to refuse
            _refuse_unknown(name, arguments or {}, list(schema.get("properties", {})))
        return await run(name, arguments, context)

    server.call_tool = call_tool


def _refuse_unknown(tool, given, names) -> None:
    unknown = [str(name) for name in given if name not in names]
    if not unknown:
        return
    said = "、".join(f"「{name[:60]}」" + _closest(name, names) for name in unknown)
    usable = "能用的参数：" + "、".join(names) if names else "这个工具不用参数"
    raise ToolError(f"[bad_params] {tool} 没有参数{said}。{usable}。这次什么都没做，改好再调用。")


def _closest(name, names) -> str:
    # A cut-off name first: difflib finds "zoom" closer to "bottom" than to "zoom_to_fill".
    alike = [one for one in names if one.startswith(name)] or difflib.get_close_matches(name, names, n=1)
    return f"（最接近的是「{alike[0]}」）" if alike else ""
