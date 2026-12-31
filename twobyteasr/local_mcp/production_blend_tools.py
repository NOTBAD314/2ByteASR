"""MCP declarations of the tools in production_blend (2026-12-23)."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def register_blend_tools(server, call):
    """Declare the tools on ``server``; ``call`` forwards one request to the app."""
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations=write)
    def set_blend_mode(ctx: Context, project_id: str, revision: int, clip_id: str, mode: str, why: str = "",
                       asked: bool = False) -> dict:
        """Set how one picture mixes with what is under it (its blend mode); mode="normal" takes it away.
        Light on black (light bursts, sparks, smoke, light leaks): screen or, stronger, addition; the black disappears.
        Dark on white (ink, line drawings, paper texture): multiply; the white disappears. Texture and contrast:
        overlay, softLight. mode: an id or its Chinese name:
        normal; darken, multiply, colorBurn, linearBurn, darkerColor; lighten, screen, colorDodge, addition, lighterColor;
        overlay, softLight, hardLight, vividLight, linearLight, pinLight, hardMix; difference, exclusion, subtract, divide;
        hue, saturation, color, luminosity.
        How strong it is: opacity in set_clip_transform. Refused: adjustment and control layers, a clip used as a matte,
        and a mode the user chose, unless asked=true, which is only for when the user asked for it.
        why: the reason, one short sentence in Chinese."""
        return call("set_blend_mode", ctx, project_id=project_id, revision=revision, clip_id=clip_id, mode=mode, why=why,
                    asked=asked)

    @server.tool(annotations=write)
    def set_fade(ctx: Context, project_id: str, revision: int, clip_id: str, in_s: float | None = None,
                 out_s: float | None = None, what: Literal["picture", "sound", "both"] = "both", why: str = "",
                 asked: bool = False) -> dict:
        """Fade one clip in over its first in_s seconds and out over its last out_s seconds. 0 takes that fade away,
        a value left out stays as it is. what: "both" is the picture with its own sound; clip_id may also be a sound's.
        A picture fades to black, or to what is under it. Between two clips that touch, use add_transition instead.
        in_s and out_s in the answer are the real lengths: shorter than asked when the clip is short.
        A fade of the user's own is kept, unless asked=true, which is only for when the user asked for it.
        Example: clip_id=<the last clip>, out_s=1.5 ends the film softly. why: the reason, one short sentence in Chinese."""
        return call("set_fade", ctx, project_id=project_id, revision=revision, clip_id=clip_id, in_s=in_s, out_s=out_s,
                    what=what, why=why, asked=asked)
