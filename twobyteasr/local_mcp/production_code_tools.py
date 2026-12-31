"""MCP declarations of the tools in production_code (2026-12-23)."""
from __future__ import annotations

import json
import time

from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, TextContent

from .puppet_tools import drawn

WAIT_S = 50.                    # clients give up on a tool after a minute


def register_code_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=write)
    def draw_code_clip(ctx: Context, name: str = "", source: str = "", params: dict | None = None, fields: list[dict] | None = None,
                       seconds: float | None = None, images: dict[str, str] | None = None, clip_id: str = "", code_id: str = "",
                       look_at_s: list[float] | None = None, card: str = "", ticket: str = "") -> CallToolResult:
        """Draw a small web page into a transparent clip: cards with numbers, charts, moving explanations that no
        built-in effect can do. Read get_editing_guide(about="code_clip") first: it lists the ready-made cards, the rules and an
        example. card: one of those cards; give only its params (and images), no source. Otherwise you write the page.
        Draws only; put it on the film with place_code_clip. The page has function frame(t), its words in a JSON script
        id="params", no network. source: the whole page. params: values over the page's own. fields: which of them the user
        may change, [{key, label (Chinese), type: text|number|colour|choice, min, max, choices}]. seconds: its length, at
        most 60. images: {name: absolute path of a picture}, used in the page as {{image:name}}.
        To change one: clip_id (on the timeline) or code_id (drawn before); what you leave out stays as it is.
        The answer has code_id, warnings and small pictures of a few moments (look_at_s: your own, at most 6) over grey: look
        at them. Long ones answer status "drawing" with a ticket: call again with only that ticket."""
        if not ticket:
            asked = dict(name=name, source=source, params=params, fields=fields, seconds=seconds, images=images, clip_id=clip_id,
                         code_id=code_id, look_at_s=look_at_s, card=card)
            ticket = call("draw_code_clip", ctx, **{key: value for key, value in asked.items() if value not in (None, "")})["ticket"]
        until = time.monotonic() + WAIT_S
        while call("draw_code_clip", ctx, ticket=ticket).get("status") == "pending":
            if time.monotonic() > until:
                return CallToolResult(content=[TextContent(text=json.dumps(dict(status="drawing", ticket=ticket), ensure_ascii=False))])
            time.sleep(.2)
        state, pictures = drawn(call, ctx, "draw_code_clip", ticket, "look")
        return CallToolResult(content=[TextContent(text=json.dumps(state, ensure_ascii=False)), *pictures])

    @server.tool(annotations=write)
    def place_code_clip(ctx: Context, project_id: str, revision: int, code_id: str, start_s: float | None = None,
                        clip_id: str = "", what: str = "", why: str = "", asked: bool = False) -> dict:
        """Put a clip drawn by draw_code_clip on the film from start_s (timeline seconds), above the pictures and below the
        captions; it stays editable: the user changes its words in the tool panel. clip_id instead of start_s: replace the
        one that is there, same place and movement. A card whose words the user changed keeps them, unless asked=true, which
        is only for when the user asked for it. Move, fade or resize it with the clip tools. One undo step; also a step of
        run_edit_plan. what, why: a few words each in Chinese, for the user's list. Look at it with look_at_timeline."""
        return call("place_code_clip", ctx, project_id=project_id, revision=revision, code_id=code_id, start_s=start_s,
                    clip_id=clip_id, what=what, why=why, asked=asked)

    @server.tool(annotations=read)
    def read_code_clip(ctx: Context, clip_id: str = "", card: str = "") -> dict:
        """The page a code clip on the timeline was drawn from, with its values as the user left them: source, params,
        fields, seconds. Pictures inside it are written {{image:kept1}}; keep that and they stay when you draw from clip_id.
        card instead: the page of a ready-made card. Read one before you write another, so that a film's cards look alike.
        Changes nothing."""
        return call("read_code_clip", ctx, **({"card": card} if card else {"clip_id": clip_id}))
