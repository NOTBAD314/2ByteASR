"""MCP declarations of the tools in production_effects (2026-12-22)."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def register_effect_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=write)
    def camera_move(ctx: Context, project_id: str, revision: int, start_s: float, end_s: float, zoom: float,
                    x: float = .5, y: float = .5, ease: str | list[float] = "expo-out", centre: bool = False,
                    drift: float = 0., back_s: float | None = None, hold_s: float = 0., clip_id: str = "",
                    why: str = "", asked: bool = False) -> dict:
        """Push in, pull out or pan on the picture people see at start_s, until end_s (timeline seconds): one laid
        over the whole recording, else the recording itself. track in the answer names the track it is on.
        zoom is measured from the picture's normal framing: 1.3 = 1.3 times, 1 = normal again. x, y (0–1) is the
        point to look at, as the frame looks without any camera move; it stays where it is on screen, or goes to the
        middle with centre=true. The move starts from wherever the picture is then, so moves can follow each other.
        hold_s waits at the end, drift adds that much more zoom during it (0.05 is slow), back_s returns to normal
        in that many seconds. Without back_s the framing stays until the next move or cut.
        ease: a name from list_effects(kind="easing"), or [x1, y1, x2, y2].
        Example: start_s=8.35, end_s=8.75, zoom=1.35, x=0.72, y=0.7, hold_s=1.5, back_s=0.4 looks at the health bar.
        Refused: a move over a cut (the answer gives the cut and what fits), one that would show the background at an
        edge (gives the zoom that works), one over the user's own keyframes. visible in the answer is the part of the
        normal frame seen at the closest moment: [left, top, right, bottom].
        clip_id: only for another picture, such as a sticker. Not for shakes or flashes: use add_effect.
        asked=true only when the user asked for exactly this. why: the reason, one short sentence in Chinese."""
        return call("camera_move", ctx, project_id=project_id, revision=revision, start_s=start_s, end_s=end_s, zoom=zoom,
                    x=x, y=y, ease=ease, centre=centre, drift=drift, back_s=back_s, hold_s=hold_s, clip_id=clip_id,
                    why=why, asked=asked)

    @server.tool(annotations=write)
    def add_effect(ctx: Context, project_id: str, revision: int, effect: str, start_s: float, end_s: float,
                   params: dict | None = None, fade_in_s: float = 0., fade_out_s: float = 0., clip_id: str = "",
                   region: dict | None = None, why: str = "", asked: bool = False) -> dict:
        """Put one picture effect (shake, blur, glitch, colour …) on the film from start_s to end_s, over every
        picture there and under the captions. effect: an id or name from list_effects(kind="effect"); params: what
        list_effects(query=<id>) lists for it. fade_in_s and fade_out_s bring it in and out.
        region={"x": .5, "y": .4, "w": .2, "h": .3} keeps it to one part of the frame, "outside": true to all but that.
        Example: effect="impact_shake", start_s=9.6, end_s=9.9, params={"amount": 0.8} shakes for a hit.
        In region x, y is the middle and w, h the size, 0–1 of the finished frame; shape "ellipse" (default) or "rect";
        feather 0–1 is how soft its edge is for its size (default 0.3, 0 is hard). It stays where it is: it does not
        follow a camera move, a cut or somebody who walks.
        To hide a face: effect="mosaic" with a region a little larger than the face and no more feather than the default.
        To blur all but the subject: "gaussian_blur" with outside=true. A spotlight: "solid_color",
        params={"color": "#000000", "mix": 0.6}, outside=true, feather 1, with fades.
        clip_id puts it on that clip alone; leave it out for a short moving effect such as a shake, whose motion would
        otherwise be spread over the whole clip. Not for zooming in (camera_move), not for the change between two
        shots (add_transition). Refused: a start after the end of the film, the same effect within 0.3 s of one that is
        there already in the same place, whoever put it there, and an effect the user took back near that time;
        asked=true only when the user asked for it. why: the reason, one short sentence in Chinese."""
        return call("add_effect", ctx, project_id=project_id, revision=revision, effect=effect, start_s=start_s,
                    end_s=end_s, params=params, fade_in_s=fade_in_s, fade_out_s=fade_out_s, clip_id=clip_id, region=region,
                    why=why, asked=asked)

    @server.tool(annotations=write)
    def add_transition(ctx: Context, project_id: str, revision: int, at_s: float, look: str, duration_s: float = .5,
                       params: dict | None = None, track_id: str = "", why: str = "", asked: bool = False) -> dict:
        """Put a transition on the cut nearest to at_s (within 0.5 s) in the picture people see, or on track_id.
        look: an id or name from list_effects(kind="transition"). A straight cut is the normal choice: use this for a
        change of place, time or chapter, not between two sentences of the same shot.
        Example: at_s=62.4, look="impact_push", duration_s=0.4, params={"angle": 90}.
        Without a cut there it is refused with the nearest ones; where the recording itself changes scene, it says where to
        split_clip first. duration_s in the answer may be shorter than asked
        when the clips are short. A transition the user made is kept unless asked=true, which is only for when the
        user asked for it. why: the reason, one short sentence in Chinese."""
        return call("add_transition", ctx, project_id=project_id, revision=revision, at_s=at_s, look=look,
                    duration_s=duration_s, params=params, track_id=track_id, why=why, asked=asked)

    @server.tool(annotations=read)
    def list_effects(ctx: Context, kind: Literal["", "effect", "transition", "look", "easing"] = "", query: str = "") -> dict:
        """Find an effect, transition, colour look or easing by its name or by what it is for, in Chinese or English:
        query="震动", "回忆", "紧张", "flash". Read not_here first: what the software does not have, or which other tool does
        it. tip: how to get it out of what is there. found, best first: how each looks, its uses, and the tool that
        takes its id. An id as the query also gives its parameters with range and default.
        Without query: every use, and all ids and names by category. Changes nothing."""
        return call("list_effects", ctx, kind=kind, query=query)
