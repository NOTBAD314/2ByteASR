"""MCP declarations of the tools in production_clips (2026-12-23)."""
from __future__ import annotations

from mcp.server.mcpserver import Context


def register_clip_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    from .production_layer_tools import _given
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=write)
    def cut_out(ctx: Context, project_id: str, revision: int, start_s: float, end_s: float, why: str = "",
                asked: bool = False) -> dict:
        """Cut start_s to end_s (timeline seconds) out of the whole film: picture, sound and captions of that time go,
        and everything after it closes up. Later times are then earlier by cut_s: read them again before the next edit,
        or cut from the back to the front. Refused where something the user put there would be cut; the answer names it.
        This is the tool for a pause, a slip or a boring stretch. For many cuts at once, with a reason for each, or for
        the shots of a narrated film use a cut sheet (apply_cut_sheet). captions_removed and captions_shortened are
        caption ids. note says what else went: effects of yours in that time, transitions. A microphone or game sound
        recorded beside the film is cut at the same places, music stays in one piece; note says which long sound was taken
        for which. Only the user's Ctrl+Z brings it back. asked=true only when the user asked to lose what they put there
        as well.
        why: the reason, one short sentence in Chinese."""
        return call("cut_out", ctx, project_id=project_id, revision=revision, start_s=start_s, end_s=end_s, why=why, asked=asked)

    @server.tool(annotations=write)
    def split_clip(ctx: Context, project_id: str, revision: int, clip_id: str, at_s: float, why: str = "",
                   asked: bool = False) -> dict:
        """Cut one clip in two at at_s (timeline seconds); nothing moves and nothing looks different yet. left_clip_id
        and right_clip_id are the halves: the left one keeps the id. In a plan "@1" is the right half made by step 1.
        Use it to change only a part of a clip, such as its speed, look or crop: split at the beginning and at the end
        of the part first. Not needed to take a stretch out (cut_out) nor for a camera move or an effect, which take
        their own times. The recording may be split freely; a clip the user placed only with asked=true. A sound on its
        own cannot be split. Only the user's Ctrl+Z joins the halves again. why: the reason, one short sentence in
        Chinese."""
        return call("split_clip", ctx, project_id=project_id, revision=revision, clip_id=clip_id, at_s=at_s, why=why, asked=asked)

    @server.tool(annotations=write)
    def trim_clip(ctx: Context, project_id: str, revision: int, clip_id: str, start_s: float | None = None,
                  end_s: float | None = None, why: str = "", asked: bool = False) -> dict:
        """Move the beginning (start_s) or the end (end_s) of one clip or sound to another time, in timeline seconds;
        leave out the one that stays. On an overlay or sound track nothing else moves. On the main track that time is cut
        out of the whole film and everything after closes up, as with cut_out: start_s and end_s in the answer are where
        the clip is then. A clip can also be made longer, as far as its file goes and up to the next clip; the refusal
        gives the limits. A clip the user placed or changed needs asked=true. What a cut sheet placed is changed in the
        sheet; the refusal says which entry. why: the reason, one short sentence in Chinese."""
        return call("trim_clip", ctx, project_id=project_id, revision=revision, clip_id=clip_id, why=why, asked=asked,
                    **_given(start_s=start_s, end_s=end_s))

    @server.tool(annotations=write)
    def move_clip(ctx: Context, project_id: str, revision: int, clip_id: str, to_s: float | None = None,
                  track_id: str = "", why: str = "", asked: bool = False) -> dict:
        """Move one clip or sound so that it starts at to_s (timeline seconds), or onto another picture track with
        track_id; its length stays and nothing makes way for it. When the place is taken the refusal gives the nearest
        free time on that track and the tracks that are free then. For effect layers, stickers, titles, pictures and
        sounds you placed; what the user placed, and the recording, only with asked=true. A clip taken from the main
        track leaves black behind and its captions stay where they are. To change the order of the recording is not
        possible here. why: the reason, one short sentence in Chinese."""
        return call("move_clip", ctx, project_id=project_id, revision=revision, clip_id=clip_id, why=why, asked=asked,
                    track_id=track_id, **_given(to_s=to_s))

    @server.tool(annotations=write)
    def delete_clip(ctx: Context, project_id: str, revision: int, clip_id: str, why: str = "", asked: bool = False) -> dict:
        """Delete one clip or sound with its own sound. On an overlay or sound track it leaves a gap and nothing moves; on
        the main track its time is cut out of the whole film and everything after closes up, as with cut_out. For effect
        layers, stickers, titles and sounds you placed, and for pieces of the recording; what the user placed or changed
        only with asked=true. To take back an edit of yours as it was, use withdraw_edits instead. note names layers that
        followed it and transitions that are gone. why: the reason, one short sentence in Chinese."""
        return call("delete_clip", ctx, project_id=project_id, revision=revision, clip_id=clip_id, why=why, asked=asked)

    @server.tool(annotations=write)
    def set_clip_speed(ctx: Context, project_id: str, revision: int, clip_id: str, speed: float, why: str = "",
                       asked: bool = False) -> dict:
        """Play one whole clip at a constant speed: 2 is twice as fast, 0.5 half as fast, 1 normal again (0.125 to 8, of
        the file's own speed). To speed up a part, split_clip at both ends of it first. On the main track everything
        after it closes up or is pushed later; on another track only its own end moves. Refused on the main track where
        somebody speaks unless asked=true; captions there are then scaled along. Its sound changes with it and keeps its
        pitch, and so does a sound recorded beside the film; music under it is not stretched. Refused, with names, when a
        sticker or a sound lies on part of the stretch, or on another track when the slower clip would run into the next
        one (gives the slowest that fits). There are no speed ramps. A film with a changed speed cannot be handed to
        Premiere or EDL, nor exported by 「精确导出」; tell the user. why: the reason, one short sentence in Chinese."""
        return call("set_clip_speed", ctx, project_id=project_id, revision=revision, clip_id=clip_id, speed=speed, why=why,
                    asked=asked)
