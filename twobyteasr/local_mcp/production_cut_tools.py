"""MCP declarations of the cut-sheet tools (2026-12-13); the work is done in production_cut."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def register_cut_tools(server, call):
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=read)
    def get_cut_context(ctx: Context, project_id: str = "") -> dict:
        """Everything needed to edit the open project to its narration with a cut sheet: the captions
        (id, timeline time, time in the recording, text), the timeline as a table, the current cut sheet
        read back from the timeline (people's changes included; null before the first one), the footage
        index pages, and format_guide, which describes the sheet. Returns project_id and revision for
        apply_cut_sheet. Changes nothing. Index new footage first with
        `2ByteASR --ai-cut index <files> --out <footage_index_dir>`."""
        return call("get_cut_context", ctx, project_id=project_id)

    @server.tool(annotations=write)
    def apply_cut_sheet(ctx: Context, project_id: str, revision: int, sheet: dict,
                        action: Literal["preview", "apply"] = "preview") -> dict:
        """Check a cut sheet (format 2byteasr-cut/1) against the open project. preview lists every shot
        with its time, reason and footage, plus missing media and warnings, and changes nothing. apply cuts
        the narration's unwanted parts and lays the picture, titles, boxes, placeholders and sounds on
        their tracks as one undoable step, replacing what the previous sheet made, and saves the sheet
        next to the project. Send the whole sheet each time."""
        return call("apply_cut_sheet", ctx, project_id=project_id, revision=revision, sheet=sheet, action=action)

    @server.tool(annotations=read)
    def find_footage(ctx: Context, words: list[str], project_id: str = "") -> dict:
        """Search the screen text of the indexed footage (subtitles burned into a trailer, signs, UI) for
        lines containing every word. Returns footage folder, from_s, to_s and the text."""
        return call("find_footage", ctx, project_id=project_id, words=words)
