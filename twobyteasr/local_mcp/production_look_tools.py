"""MCP declarations of the tools in production_look (2026-12-22)."""
from __future__ import annotations

import json

from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, TextContent

from .puppet_tools import drawn

WAIT_S = 50.                    # clients give up on a tool after a minute


def register_look_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    read = {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}

    @server.tool(annotations=read)
    def look_at_timeline(ctx: Context, times_s: list[float] | None = None, start_s: float | None = None,
                         end_s: float | None = None, count: int = 6, width: int = 960, captions: bool = True) -> CallToolResult:
        """See the edit as the finished film shows it: effects, transitions, layers and captions included. Look after
        every edit that changes the picture; do not guess from numbers. times_s: one picture for each time (at most 12).
        start_s and end_s instead: count moments of that stretch in one picture, each with its time in the corner; good
        for a movement or a transition. Times are timeline seconds; width is that of each picture, or of the whole strip
        (160–1280). captions=False leaves the captions out. ``pictures`` tells for every time whether it is black
        and which sides have a black edge (percent of the picture, captions not counted): black_edges after a zoom or a move
        usually means the clip no longer covers the frame. The empty corners of a turned clip are not measured: look for
        them. Changes nothing."""
        asked = dict(times_s=times_s, start_s=start_s, end_s=end_s, count=count, width=width, captions=captions)
        answer = dict(call('look_at_timeline', ctx, **{name: value for name, value in asked.items() if value is not None}))
        state, images = drawn(call, ctx, 'look_at_timeline', answer.pop('ticket'), 'look', wait_s=WAIT_S, late='请少看几张再试')
        return CallToolResult(content=[TextContent(text=json.dumps({**answer, **state}, ensure_ascii=False)), *images])

    @server.tool(annotations=read)
    def render_preview(ctx: Context, start_s: float, end_s: float, height: int = 540) -> dict:
        """Render at most 30 s of the edit to an MP4 on this computer and check every frame and the sound. A job: ask
        get_job until it is completed, cancel_job stops it. The result has path, frames, fps and, in timeline seconds:
        repeated (frames that show the one before again although the picture moves; a picture held for half a second or
        longer is named once), longest_repeat_s, black_edges and black (stretches [from, to] with a black side, or all black),
        loudest_db (the loudest 0.1 s, K-weighted, the ruler of the sound tools) and peak_db, null without sound. Use it
        to check movements, freezes and sound effects before you say that something is done. Changes nothing."""
        return call('render_preview', ctx, start_s=start_s, end_s=end_s, height=height)
