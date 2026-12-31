"""MCP declarations of the tools in production_edits (2026-12-22)."""
from __future__ import annotations

import json
from typing import Literal

from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, TextContent

from .production_look_tools import WAIT_S
from .puppet_tools import drawn


def register_edit_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=read)
    def get_editing_guide(ctx: Context, video_type: str = "", about: Literal["", "code_clip"] = "") -> dict:
        """Read this first whenever you edit a video: steps (which tool when, and the rules to keep) and
        preferences, the user's own wishes, which you follow. video_type picks one kind of video from types,
        for example "游戏实况"; without it you get all of them. preferences_path is the text file the user
        can open and change; note says when something about that file needs the user. about="code_clip" instead: how to
        write a page for draw_code_clip, with an example and the fonts. Changes nothing."""
        return call("get_editing_guide", ctx, video_type=video_type, **({"about": about} if about else {}))

    @server.tool(annotations=read)
    def list_edits(ctx: Context, project_id: str = "", state: str = "", start_s: float | None = None,
                   end_s: float | None = None) -> dict:
        """List what you (or an AI before you) changed in the open project, in film order: id, start_s, end_s,
        what, why, state (on / deleted by the person / removed by the AI later / withdrawn / fixed / old), changed_by_user when they
        changed it since, locked: true when they locked it, and clip_id for a sound you placed: move_clip takes it.
        user_clips are clips the person added themselves. start_s and end_s (timeline seconds): only what lies in
        that time; give them for a long film. Read it before another round of editing: leave what the person
        changed or withdrew alone. Changes nothing."""
        return call("list_edits", ctx, project_id=project_id, state=state, start_s=start_s, end_s=end_s)

    @server.tool(annotations=write)
    def withdraw_edits(ctx: Context, project_id: str, revision: int, ids: list[str], asked: bool = False) -> dict:
        """Take back some of your own edits by id (from list_edits, or edit_id in a write's answer), for example
        an effect that looks wrong: withdraw_edits(ids=["e4"]). Everything else stays, also what the person did
        later. An edit the person changed since is kept and named, unless they told you to take back exactly that
        one (asked=True). A clip's place and length go back only when nobody touched them since, also with
        asked=True; the answer says why not. What the person locked is kept as well, whatever asked says. Cuts and
        reordering cannot be taken back here. One undoable step."""
        return call("withdraw_edits", ctx, project_id=project_id, revision=revision, ids=ids, asked=asked)

    @server.tool(annotations=read)
    def list_notes(ctx: Context, project_id: str = "", ids: list[str] | None = None, pictures: bool = True) -> CallToolResult:
        """Read the notes the user left on your edit while they watched it: change what a note says and nothing else, then
        answer each with answer_notes. `where` is the place they drew a ring round. `locked` lists the stretches they locked:
        a write that would change what is seen or heard there is refused (locked_by_user), also with asked=true, and
        only they can unlock.
        Without ids: the notes that are not settled; ids: exactly these. Each note: id, at_s (timeline seconds; null when that
        moment was cut away since), text, state (open / handed: to do; done / left: answered), answer, where {x, y, w, h}:
        the middle and the size of the ring in percent of the picture as it is seen (region takes the same as 0–1), absent
        when the note is about the whole moment or its sound; aim {x, y}: there when a camera move has shifted the picture
        then: the ring's middle as camera_move wants it, 0–1 (without aim give it the middle in where / 100); edits_there: ids
        of your edits that are seen or heard then, with the sounds that came in with them, as in list_edits; was_there: what was
        seen or heard when the user wrote the note and is not at that moment now (edit_id, clip_id or cue_id; gone, or where it
        is now): the note is about that, not about what lies there instead; picture: the number of its picture below. The pictures
        show the film as it is now with the ring in red, at most 12: look at all of them before you change anything, after
        another framing a ring no longer fits. pictures=false leaves them out. locked: framing_held_to_s is there when a
        locked push-in stays; another camera move before that is refused too. Changes nothing."""
        answer, images = dict(call("list_notes", ctx, project_id=project_id, ids=ids, pictures=pictures)), []
        ticket = answer.pop("ticket", None)
        if ticket:
            try:
                _state, images = drawn(call, ctx, "list_notes", ticket, "look", wait_s=WAIT_S, late="用 ids 少看几条再试")
            except Exception as error:  # noqa: BLE001 - whatever became of the pictures, the words are what counts
                answer["pictures_note"] = f"图没有画出来，先照文字和 where 做：{error}"
                for note in answer["notes"]:
                    note.pop("picture", None)
        return CallToolResult(content=[TextContent(text=json.dumps(answer, ensure_ascii=False)), *images])

    @server.tool(annotations=write)
    def answer_notes(ctx: Context, project_id: str, revision: int, answers: list[dict]) -> dict:
        """Tell the user what became of their notes, once the edits are made; they read it beside each note. One entry a
        note: {"id": "n2", "done": true, "say": "放慢到 0.8 秒", "edits": ["e7"]}.
        - done: true when you did what it says, false when you left it.
        - say: one sentence in the user's language: what is different now, or why you left it.
        - edits: ids of the edits you made for it (edit_id in a write's answer) or took back for it, so that the user can go
          to them. Without them the user is told that you did not say where (not_named in the answer). done=true while you
          have changed nothing since you read the note is written down as not done (nothing_changed).
        Answer every note you were given, also those you did not follow. Refused for a note you have not read, or that the
        user changed after you read it: read it again. One undoable step."""
        return call("answer_notes", ctx, project_id=project_id, revision=revision, answers=answers)
