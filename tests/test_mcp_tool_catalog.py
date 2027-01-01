"""The compact catalog is a view of the tools, never a second dispatcher."""
import asyncio
from collections import Counter
import json

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedResourceError
import pytest

from twobyteasr.local_mcp.mcp_stdio import build_server
from twobyteasr.local_mcp.tool_catalog import GROUP_KEY, GROUPS, _compact_schema


def wire(tools):
    return [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


async def resource(server, suffix):
    result, = await server.read_resource("tubai://tools/" + suffix)
    assert result.mime_type == "application/json"
    return json.loads(result.content)


def test_catalog_matches_all_registrations_and_preserves_contract():
    async def check():
        server = build_server()
        original = wire(await MCPServer.list_tools(server))
        actual = wire(await server.list_tools())
        index = await resource(server, "catalog")
        assert set(index) == set(GROUPS)
        assert len(actual) == len(original) == 104
        assert Counter(name for names in GROUPS.values() for name in names) == Counter(
            tool["name"] for tool in actual)
        for group, names in GROUPS.items():
            assert set(index[group]) == set(names)
            assert await resource(server, "group/" + group) == [t for t in actual if t["name"] in names]
        assert await resource(server, "detail/apply_plan") == next(t for t in actual if t["name"] == "apply_plan")
        assert size(index) < size(original) / 20
        assert size(actual) < size(original)
        assert size([t["inputSchema"] for t in actual]) < size([t["inputSchema"] for t in original]) * .8
        # The SDK still owns the original schema. Only redundant display
        # labels, docstring indentation and the new group metadata may differ.
        assert original == wire(await MCPServer.list_tools(server))
        for old, new in zip(original, actual, strict=True):
            assert new.pop("_meta") == {GROUP_KEY: next(g for g, names in GROUPS.items() if old["name"] in names)}
            assert old.pop("description").split() == new.pop("description").split()
            schema = old["inputSchema"]
            assert schema.pop("title") == old["name"] + "Arguments"
            for key, value in schema["properties"].items():
                assert value.pop("title") == key.replace("_", " ").title()
            assert old == new

    asyncio.run(check())


def test_internal_discovery_never_exposes_external_only_tools_or_dispatches():
    calls = []

    async def check():
        server = build_server(lambda *args, **kwargs: calls.append((args, kwargs)))
        index = await resource(server, "catalog")
        names = {name for tools in index.values() for name in tools}
        assert len(names) == 95
        assert {name for tools in GROUPS.values() for name in tools} - names == {
            "plan_huazi", "revise_huazi", "get_huazi_preview", "apply_huazi", *GROUPS["director"]}
        for suffix in ("group/unknown", "detail/apply_huazi", "detail/run_shell"):
            with pytest.raises(UnexpectedResourceError):
                await resource(server, suffix)
        assert not calls

    asyncio.run(check())


def test_compact_schema_keeps_title_argument_custom_labels_and_nested_data():
    fields = {"title": {"type": "string", "title": "Title"},
              "value": {"title": "Display this value", "default": {"title": "Hello"}}}
    schema = {"type": "object", "title": "Document", "properties": fields, "required": ["title"]}
    compact = _compact_schema("example", schema)
    assert compact == {**schema, "properties": {**fields, "title": {"type": "string"}}}
    assert schema["properties"]["title"]["title"] == "Title"


def test_arguments_checked_against_live_registration_even_after_discovery(monkeypatch):
    async def check():
        server = build_server()
        await server.list_tools()
        calls = []

        @server.tool()
        def later(title: str) -> dict:
            calls.append(title)
            return {"title": title}

        if callable(getattr(server, "_tool_input_schema", None)):
            monkeypatch.setattr(server, "list_tools", lambda: pytest.fail("rebuilt the discovery catalog"))
        with pytest.raises(ToolError, match="bad_params"):
            await server.call_tool("later", {"title": "blocked", "extra": "unknown"})
        result = await server.call_tool("later", {"title": "ok"})
        assert not result.is_error and calls == ["ok"]

    asyncio.run(check())

def test_unavailable_internal_adapter_never_falls_through_to_external_bridge(monkeypatch):
    calls = []
    from twobyteasr.local_mcp import mcp_stdio
    monkeypatch.setattr(mcp_stdio, '_call', lambda *a, **k: pytest.fail('used the external bridge'))

    class Adapter:
        def __bool__(self):
            return False

        def __call__(self, operation, context):
            calls.append(operation)
            return {'available': False}

    async def check():
        server = build_server(Adapter())
        index = await resource(server, 'catalog')
        names = {name for group in index.values() for name in group}
        assert len(names) == 95 and not names.intersection(
            {'plan_huazi', 'revise_huazi', 'get_huazi_preview', 'apply_huazi'})
        assert not calls
        result = await server.call_tool('get_status', {})
        assert not result.is_error and calls == ['status']
    asyncio.run(check())
