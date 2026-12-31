"""MCP declarations of the layer tools (2026-12-09); the work is done in production_layers."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def _given(**values):
    return {name: value for name, value in values.items() if value is not None}


def register_layer_tools(server, call):
    read = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
    # ``why`` is one short Chinese sentence for the person: it stands beside the edit in the 「AI 剪辑」 window.

    @server.tool(annotations=read)
    def inspect_timeline_layers(ctx: Context, project_id: str = "", caption_offset: int = 0, caption_limit: int = 200,
                                start_s: float | None = None, end_s: float | None = None) -> dict:
        """Read the video layer stack of the open project: every track and clip with its kind
        (video / adjustment / control / matte), timing, transform, blend mode, crop, keyframes (timeline
        seconds), motion presets, looks, effects, grade, masks, parent and volume_db (its own sound), plus the
        transitions on the cuts, the fades at clip ends (edge in / out), the captions and a parent → children map.
        start_s and end_s (timeline seconds): only the clips, transitions and captions seen in that time;
        give them for a long film. Returns project_id and revision for the write tools. Changes nothing."""
        return call("inspect_timeline_layers", ctx, project_id=project_id, caption_offset=caption_offset,
                    caption_limit=caption_limit, start_s=start_s, end_s=end_s)

    @server.tool(annotations=write)
    def set_clip_crop(ctx: Context, project_id: str, revision: int, clip_id: str, track_id: str = "",
                      left: float | None = None, right: float | None = None, top: float | None = None,
                      bottom: float | None = None, feather: float | None = None,
                      zoom_to_fill: bool | None = None, reset: bool = False,
                      shape: Literal["rect", "ellipse"] | None = None, invert: bool | None = None, why: str = "") -> dict:
        """Crop one clip: edges and feather in percent (0–100) of the picture; values not given keep
        their current setting (reset=True starts from no crop). shape="ellipse" keeps the oval that fits
        between the edges; invert=True cuts the shape out and keeps what is around it. zoom_to_fill scales
        the cropped picture to cover the canvas. One undoable step."""
        return call("set_clip_crop", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, track_id=track_id, left=left, right=right, top=top, bottom=bottom, feather=feather,
            zoom_to_fill=zoom_to_fill, reset=reset, shape=shape, invert=invert))

    @server.tool(annotations=write)
    def set_clip_transform(ctx: Context, project_id: str, revision: int, clip_id: str, track_id: str = "",
                           position_x: float | None = None, position_y: float | None = None,
                           scale_x: float | None = None, scale_y: float | None = None,
                           rotation: float | None = None, opacity: float | None = None,
                           anchor_x: float | None = None, anchor_y: float | None = None,
                           fit_mode: Literal["contain", "cover", "stretch"] | None = None,
                           at_s: float | None = None,
                           ease: Literal["linear", "ease-in", "ease-out", "ease-in-out"] = "linear", why: str = "") -> dict:
        """Move, scale, rotate or fade one clip. Position and anchor are canvas fractions (0.5 = centre),
        scale 1 = original size, rotation in degrees, opacity 0–1. Without at_s the values are the clip's
        fixed transform, refused for a property that already has keyframes; with at_s (timeline seconds,
        inside the clip) they become keyframes there with the given ease. One undoable step."""
        return call("set_clip_transform", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, track_id=track_id, position_x=position_x, position_y=position_y, scale_x=scale_x,
            scale_y=scale_y, rotation=rotation, opacity=opacity, anchor_x=anchor_x, anchor_y=anchor_y,
            fit_mode=fit_mode, at_s=at_s, ease=ease))

    @server.tool(annotations=write)
    def set_motion_modifier(ctx: Context, project_id: str, revision: int, clip_id: str,
                            group: Literal["position", "scale", "rotation", "opacity"],
                            kind: Literal["wiggle", "loop", "bounce", "elastic", "none"], track_id: str = "",
                            params: dict | None = None, why: str = "") -> dict:
        """Add a motion preset to one property group of a clip, or remove it with kind="none".
        wiggle: amplitude (position: canvas fraction, scale: fraction, rotation: degrees, opacity: 0–1),
        frequency (Hz, 0.1–20), octaves (1–6), seed (0–9999); works without keyframes.
        loop: mode cycle / pingpong / continue, keys (0 = all); repeats the keyframes after the last one.
        bounce / elastic settle after each keyframe. One undoable step."""
        return call("set_motion_modifier", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, group=group, kind=kind, track_id=track_id, params=params))

    @server.tool(annotations=write)
    def create_adjustment_layer(ctx: Context, project_id: str, revision: int, start_s: float, end_s: float,
                                affect_below: bool = True,
                                edge_mode: Literal["black", "mirror", "tile", "clamp"] = "black",
                                shutter_angle: float = 0, transform: dict | None = None, why: str = "") -> dict:
        """Add an adjustment layer on the timeline from start_s to end_s. affect_below=True: its transform,
        looks and grade change everything beneath it (edge_mode fills what a move uncovers, shutter_angle
        0–360 adds motion blur). affect_below=False makes a control layer (a null) that only carries
        children. transform takes the set_clip_transform values. Returns its clip_id. One undoable step."""
        return call("create_adjustment_layer", ctx, project_id=project_id, revision=revision, **_given(
            why=why, start_s=start_s, end_s=end_s, affect_below=affect_below, edge_mode=edge_mode,
            shutter_angle=shutter_angle, transform=transform))

    @server.tool(annotations=write)
    def set_parent(ctx: Context, project_id: str, revision: int, parent_clip_id: str, clip_id: str = "",
                   track_id: str = "", cue_ids: list[str] | None = None, at_s: float | None = None, why: str = "") -> dict:
        """Make a clip (clip_id) or captions (cue_ids) follow another clip's movement. They keep their
        place on screen at at_s (default: the playhead). A parent cannot follow its own child.
        One undoable step."""
        return call("set_parent", ctx, project_id=project_id, revision=revision, **_given(
            why=why, parent_clip_id=parent_clip_id, clip_id=clip_id, track_id=track_id, cue_ids=cue_ids, at_s=at_s))

    @server.tool(annotations=write)
    def clear_parent(ctx: Context, project_id: str, revision: int, clip_id: str = "", track_id: str = "",
                     cue_ids: list[str] | None = None, at_s: float | None = None, why: str = "") -> dict:
        """Stop a clip or captions following their parent; they stay where they are at at_s
        (default: the playhead). One undoable step."""
        return call("clear_parent", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, track_id=track_id, cue_ids=cue_ids, at_s=at_s))

    @server.tool(annotations=write)
    def bind_to_mask_anchor(ctx: Context, project_id: str, revision: int, mask_clip_id: str, mask_id: str,
                            clip_id: str = "", track_id: str = "", cue_ids: list[str] | None = None,
                            follow_size: bool = True, at_s: float | None = None, why: str = "") -> dict:
        """Make a clip or captions follow a tracked object mask (mask ids from inspect_timeline_layers);
        follow_size also scales them with the mask. One undoable step."""
        return call("bind_to_mask_anchor", ctx, project_id=project_id, revision=revision, **_given(
            why=why, mask_clip_id=mask_clip_id, mask_id=mask_id, clip_id=clip_id, track_id=track_id, cue_ids=cue_ids,
            follow_size=follow_size, at_s=at_s))

    @server.tool(annotations=read)
    def list_looks_presets(ctx: Context, category: str = "", query: str = "") -> dict:
        """List the built-in looks (id, name, category, the tools they use) and the looks tool chain:
        five stages (subject, matte, lens, camera, post), each tool with its parameters and ranges.
        Use the ids with apply_looks_preset and configure_looks_toolchain. Changes nothing."""
        return call("list_looks_presets", ctx, category=category, query=query)

    @server.tool(annotations=write)
    def apply_looks_preset(ctx: Context, project_id: str, revision: int, clip_id: str, preset_id: str,
                           track_id: str = "", strength: float | None = None, why: str = "") -> dict:
        """Give a clip (or an adjustment layer) a built-in look, replacing its current look;
        strength 0–1. One undoable step."""
        return call("apply_looks_preset", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, preset_id=preset_id, track_id=track_id, strength=strength))

    @server.tool(annotations=write)
    def configure_looks_toolchain(ctx: Context, project_id: str, revision: int, clip_id: str,
                                  tools: dict | None = None, track_id: str = "", strength: float | None = None,
                                  on: bool | None = None, replace: bool = False, why: str = "") -> dict:
        """Change the looks tool chain of a clip: tools maps a tool id to the parameters to change
        (merged into the current ones) or to null to remove that tool; replace=True starts from an empty
        chain. strength 0–1 for the whole look; on=False keeps it but turns it off. One undoable step."""
        return call("configure_looks_toolchain", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, tools=tools, track_id=track_id, strength=strength, on=on, replace=replace))

    @server.tool(annotations=write)
    def grade_clip(ctx: Context, project_id: str, revision: int, clip_id: str, grade: dict,
                   track_id: str = "", merge: bool = False, why: str = "") -> dict:
        """Colour-grade a clip. grade keys: temperature, tint, exposure, contrast, highlights, shadows,
        whites, blacks, vibrance, saturation (numbers); lift, gamma, gain, offset ([r, g, b]);
        hsl ({hue: [shift°, saturation, lightness]}); curves ({channel: [[x, y], ...]}).
        Replaces the clip's grade unless merge=True; an empty grade removes it. One undoable step."""
        return call("grade_clip", ctx, project_id=project_id, revision=revision, **_given(
            why=why, clip_id=clip_id, grade=grade, track_id=track_id, merge=merge))

    @server.tool(annotations=write)
    def run_edit_plan(ctx: Context, project_id: str, revision: int, steps: list[dict], label: str = "") -> dict:
        """Apply several layer writes, camera moves, effects and transitions as one undoable step, or none of them
        if any step fails.
        steps: [{"tool": "<write tool name>", "args": {...that tool's arguments without project_id
        and revision}}]. In args, "@N" stands for the clip made or changed by step N (its track for
        track_id), e.g. create a control layer, then set_parent with parent_clip_id "@1". Give each args
        a "why": one short sentence in Chinese, shown to the person beside that edit.
        label names the step in the app's undo list."""
        return call("run_edit_plan", ctx, project_id=project_id, revision=revision, steps=steps, label=label)
