"""MCP declarations of the cut-sheet tools (2026-12-13); the work is done in production_cut."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def register_cut_tools(server, call):
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=read)
    def get_cut_context(ctx: Context, project_id: str = "", start_s: float | None = None, end_s: float | None = None) -> dict:
        """Everything needed to edit the open project to its narration with a cut sheet: the captions
        (id, timeline time, time in the recording, text), the timeline as a table, the current cut sheet
        read back from the timeline (people's changes included; null before the first one), hand_changes
        (what the person did since to an item of the sheet, by its key such as s01/layer/l1, and to an edit
        of the other tools, by its id e4 in list_edits), user_clips (clips the person added
        themselves: read them and lay the picture around them, they are not part of the sheet), the footage
        index pages, and format_guide, which describes the sheet. Returns project_id and revision for
        apply_cut_sheet. start_s and end_s (timeline seconds): only the captions and clips of that time, without the
        sheet and its guide; read a long film that way, a few minutes at a time. Changes nothing. Index new footage
        first with `2ByteASR --ai-cut index <files> --out <footage_index_dir>`."""
        return call("get_cut_context", ctx, project_id=project_id, start_s=start_s, end_s=end_s)

    @server.tool(annotations=write)
    def apply_cut_sheet(ctx: Context, project_id: str, revision: int, sheet: dict,
                        action: Literal["preview", "apply"] = "preview", asked: list[str] = []) -> dict:
        """Check a cut sheet (format 2byteasr-cut/1) against the open project. preview lists every stretch
        still to be cut (timeline and recording time, the captions it removes or shortens) and every shot
        with its time, reason and footage, plus missing media and warnings, and changes nothing. apply cuts
        the narration's unwanted parts and lays the picture, titles, boxes, placeholders and sounds on
        their tracks as one undoable step, and saves the sheet with the project. A recording that only needs
        cutting takes a sheet with narration.drop and no shots. vo_from and vo_to are seconds of the recording,
        not of the timeline; a stretch once cut comes back only with the user's Ctrl+Z, never by leaving it out
        of the sheet. Pass the warnings on to the user where they concern them. Send the whole sheet each
        time, with every item's id as get_cut_context gave it: only what differs from the last sheet is
        changed, in the clip that is there, so its effects stay. What the person changed, added or deleted
        stays and is listed in kept; removed lists what the sheet no longer has, review what needs another
        look. A cut through a clip the person added is refused. asked: item keys (s03/layer/l1) or shot ids
        (s03, everything in it) the person named in so many words; only those lose the person's changes."""
        return call("apply_cut_sheet", ctx, project_id=project_id, revision=revision, sheet=sheet, action=action,
                    asked=asked)

    @server.tool(annotations=read)
    def find_footage(ctx: Context, words: list[str], project_id: str = "") -> dict:
        """Search the screen text of the indexed footage (subtitles burned into a trailer, signs, UI) for
        lines containing every word. Returns footage folder, from_s, to_s and the text."""
        return call("find_footage", ctx, project_id=project_id, words=words)
