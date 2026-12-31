"""MCP declarations of the puppet tools (2026-12-12); the work is done in production_puppet, inside the app.

A tool that answers with a picture gets a ticket from the app at once, asks here every 100 ms whether the file is there
and returns it as an image next to the text: for the client it is one call.
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, ImageContent, TextContent

WAIT_S, EVERY_S = 20., .1
_FILE = re.compile(r'[0-9a-f]{32}(-\d{1,2})?\.(png|jpg)')
_MIME = {'.png': 'image/png', '.jpg': 'image/jpeg'}
Overlay = Literal['wireframe', 'bones', 'weights', 'pins', 'names', 'grid']
Action = Literal['preview', 'apply']


def _given(**values):
    return {name: value for name, value in values.items() if value is not None}


def drawn(call, ctx, method, ticket, folder, *, wait_s=WAIT_S, late='请缩小 max_side 或少画几格再试') -> tuple[dict, list]:
    """What ``ticket`` stands for once it is ready: what the app says about it, and its pictures, read from ``folder``
    of the MCP settings. ``method`` is the tool that is asked for it; ``late`` tells what to do when it takes too long."""
    from . import mcp_common as common
    until = time.monotonic()+wait_s
    while (state := dict(call(method, ctx, ticket=ticket))).pop('status', None) == 'pending':
        if time.monotonic() > until:
            raise ToolError(f'[timeout] 图片 {wait_s:g} 秒还没画好，{late}')
        time.sleep(EVERY_S)
    names = [str(name) for name in state.pop('files', None) or [state.pop('file', '')]]
    if not all(_FILE.fullmatch(name) for name in names):
        raise ToolError('[execution_failed] 图片没有画出来')
    try:
        return state, [ImageContent(data=base64.b64encode((common.settings_root()/'mcp'/folder/name).read_bytes()).decode('ascii'),
                                    mime_type=_MIME[name[-4:]]) for name in names]
    except OSError as error:
        raise ToolError(f'[execution_failed] 图片读不出来：{error}') from error


def _shown(call, ctx, answer) -> CallToolResult:
    """The app's answer, with the picture its ``ticket`` stands for."""
    answer, image = dict(answer), []
    ticket = answer.pop('ticket', None)
    if ticket:
        own = 'steps' not in answer                 # nothing but the picture was asked for: without it the call failed
        try:
            answer['picture'], image = drawn(call, ctx, 'puppet_observe_snapshot', ticket, 'puppet-observe')
        except ToolError as error:
            if own:
                raise
            answer['picture_error'] = str(error)
    text = TextContent(text=json.dumps(answer, ensure_ascii=False))
    return CallToolResult(content=[text, *image])


def register_puppet_tools(server, call):
    read = {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}
    write = {'readOnlyHint': False, 'destructiveHint': False, 'openWorldHint': False}

    @server.tool(annotations=read)
    def puppet_list_layers(ctx: Context) -> dict:
        """List the puppet clips of the open project (characters that can be posed and animated): puppet_id,
        puppet_revision, clip, timing, whether it can be edited and how many parts, bones, pins and
        parameters it has. Also project_id and revision for the write tools, and which optional components
        are installed (puppet-core-pack draws puppets). Start here. Changes nothing."""
        return call('puppet_list_layers', ctx)

    @server.tool(annotations=read)
    def puppet_get_structure(ctx: Context, puppet_id: str = '', clip_id: str = '', job_id: str = '',
                             sections: list[Literal['canvas', 'parts', 'meshes', 'pins', 'chains', 'bones', 'ik', 'parameters',
                                                    'keyforms', 'expressions', 'animations', 'keys']] | None = None) -> dict:
        """Read what a puppet is made of, with every id the write tools take: parts (layers, with tags such as
        head, hair_front, arm_l; _l is the left side of the picture), pins and sway chains, bones, parameters
        (breath, eye_open, mouth_open, head_x ...), keyforms, expressions, animations and which channels have
        keys. The section 'keys' (not read by default) adds the keyframes in timeline seconds. clip_id is only
        needed when several clips show the same puppet. job_id instead of puppet_id reads what a finished
        preview job (import, decompose, auto rig, speech) would give. Places are canvas pixels of the picture
        at rest, y down. Changes nothing."""
        return call('puppet_get_structure', ctx, **_given(puppet_id=puppet_id, clip_id=clip_id, job_id=job_id, sections=sections))

    @server.tool(annotations=read)
    def puppet_get_bounds(ctx: Context, puppet_id: str = '', clip_id: str = '', job_id: str = '', targets: list[str] | None = None,
                          at_s: float | None = None, params: dict[str, float] | None = None) -> dict:
        """Where parts, bones, pins and chains are at a moment, as boxes in canvas pixels (the same system as the
        picture at rest). targets: 'all', 'part:<id>', 'tag:head', 'bone:<id>', 'pin:<id>', 'chain:<id>';
        without it the whole puppet and every visible part. at_s: timeline seconds inside the clip (default:
        the playhead). params holds parameters at values, for example {"head_x": 1}. Changes nothing."""
        return call('puppet_get_bounds', ctx, **_given(puppet_id=puppet_id, clip_id=clip_id, job_id=job_id, targets=targets, at_s=at_s,
                                                       params=params))

    @server.tool(annotations=read)
    def puppet_observe_snapshot(ctx: Context, puppet_id: str = '', clip_id: str = '', job_id: str = '', at_s: float | None = None,
                                params: dict[str, float] | None = None, roi: list[float] | str | None = None,
                                overlays: list[Overlay] | None = None, bone: str = '',
                                sweep: dict[str, list[float]] | None = None, max_side: int = 1024) -> CallToolResult:
        """Look at a puppet: one picture drawn by the real engine, as the app shows and exports it (without video
        effects). at_s: timeline seconds inside the clip (default: the playhead). params holds parameters at
        values. Without roi the picture is cropped to what is drawn (and what the overlays mark) with a little air,
        not the whole stage with its empty room for swaying; canvas_at still maps picture pixels to canvas pixels.
        roi: [x, y, width, height] in canvas pixels (the stage of puppet_get_structure for all of it), or an id to
        zoom in on such as 'part:p3' or 'tag:head'. overlays: wireframe (meshes), bones, weights (which bone moves which piece; with bone=<id>
        a heat map of that one), pins (and sway chains), names (part ids, names, tags and boxes), grid (canvas
        coordinates: use it before you give places). sweep: one or two parameters with up to 7 values each,
        {"head_x": [-1, 0, 1], "head_y": [-1, 0, 1]}, gives a grid, the first across and the second down.
        max_side: pixels of the longer side, 128-2048. job_id instead of puppet_id shows the result of a
        finished preview job. Needs the puppet core pack. Changes nothing."""
        return _shown(call, ctx, call('puppet_observe_snapshot', ctx, **_given(
            puppet_id=puppet_id, clip_id=clip_id, job_id=job_id, at_s=at_s, params=params, roi=roi, overlays=overlays, bone=bone,
            sweep=sweep, max_side=max_side)))

    @server.tool(annotations=read)
    def puppet_render_preview_strip(ctx: Context, puppet_id: str, start_s: float | None = None, end_s: float | None = None,
                                    clip_id: str = '', frames: int = 8, overlays: list[Overlay] | None = None,
                                    roi: list[float] | str | None = None, max_side: int | None = None,
                                    as_video: bool = False) -> CallToolResult:
        """Check movement: frames moments (2-24) between start_s and end_s (timeline seconds, default four seconds
        from the clip's start) side by side in one picture, each with its time. Sway, breathing, blinking and
        speech are in it. Without roi every frame shows the same crop round what is drawn in any of them. as_video=True instead starts a job that writes an animated WebP of up to 20 seconds
        and gives its file path through get_job (no picture in the answer). Needs the puppet core pack.
        Changes nothing."""
        return _shown(call, ctx, call('puppet_render_preview_strip', ctx, **_given(
            puppet_id=puppet_id, start_s=start_s, end_s=end_s, clip_id=clip_id, frames=frames, overlays=overlays, roi=roi,
            max_side=max_side, as_video=as_video)))

    @server.tool(annotations=write)
    def puppet_import_asset(ctx: Context, project_id: str, revision: int, path: str = '', job_id: str = '', action: Action = 'preview',
                            name: str = '', track_id: str = '', at_s: float | None = None, end_s: float | None = None, rig: bool = True,
                            label: str = '') -> dict:
        """Bring a character in as a puppet clip above the film: a single picture (PNG, WebP, JPEG), a layered PSD
        (also one another program made from a picture), a Spine skeleton (.json or .skel with its .atlas and
        pictures beside it) or a DragonBones one (_ske.json). path is absolute. Starts a job: action='preview'
        reads the file and tells parts, tags and notes without touching the project; look at it with
        puppet_observe_snapshot(job_id=...), then call again with action='apply' and the job_id alone.
        action='apply' with a path does both. rig=True gives a PSD bones, sway and the standard parameters by
        its layer names. at_s: where it starts (default: the playhead). end_s: timeline seconds where the clip
        ends, after at_s (default: 5 seconds long); give it with the path, so that speech and expressions can cover
        every subtitle the character is to act. One undoable step."""
        return call('puppet_import_asset', ctx, project_id=project_id, revision=revision, **_given(
            path=path, job_id=job_id, action=action, name=name, track_id=track_id, at_s=at_s, end_s=end_s, rig=rig, label=label))

    @server.tool(annotations=write)
    def puppet_decompose_image(ctx: Context, project_id: str, revision: int, path: str = '', clip_id: str = '', job_id: str = '',
                               action: Action = 'preview', layers: list[dict] | None = None, rig: bool = True, name: str = '',
                               track_id: str = '', at_s: float | None = None, label: str = '') -> dict:
        """Split one picture of a character into layers on this computer and fill in what they hid, so that head,
        hair and body can move apart. Give path (absolute) or the clip_id of a picture or a single-picture
        puppet. layers tells where things are, in pixels of the picture, when you can see it:
        [{"tag": "head", "points": [[x, y], ...], "box": [left, top, right, bottom], "exclude": [[x, y], ...]}, ...]
        with the tags of puppet_get_structure; without it they are guessed. A job, previewed and applied like
        puppet_import_asset. Without the model it answers configuration_required with what the person has to
        install; nothing is downloaded. For the best split let the person use a dedicated program and import its
        layered PSD. One undoable step."""
        return call('puppet_decompose_image', ctx, project_id=project_id, revision=revision, **_given(
            path=path, clip_id=clip_id, job_id=job_id, action=action, layers=layers, rig=rig, name=name, track_id=track_id, at_s=at_s,
            label=label))

    @server.tool(annotations=write)
    def puppet_auto_rig(ctx: Context, project_id: str, revision: int, puppet_id: str = '', puppet_revision: str = '',
                        mode: Literal['geometric_psd', 'single_image_pins', 'ai_pose_rig'] = 'geometric_psd',
                        joints: dict[str, list[float]] | None = None, job_id: str = '', action: Action = 'preview', clip_id: str = '',
                        label: str = '') -> dict:
        """Rig a puppet in one go. geometric_psd: bones, weights, sway and the standard parameters (breathing,
        blinking, eyes, mouth, turning the head) of a layered character, from where its parts are and their
        tags: set the tags first. single_image_pins: pins for one undivided picture (fixed at the feet, a bend
        pin at the neck, ears that sway). ai_pose_rig: bones from the joints of a pose, found by a model or,
        better, given by you in joints as you see them in a picture with the grid overlay: {"head_top": [x, y],
        "chin", "neck", "hip", "shoulder_l", "elbow_l", "wrist_l", "hip_l", "knee_l", "ankle_l" and the same with
        _r}; _l is the left side of the picture; leave out what is not to be seen. A job: preview, look with
        job_id, apply with job_id. The two bone modes replace the bones and parameters there are. One undoable
        step."""
        return call('puppet_auto_rig', ctx, project_id=project_id, revision=revision, **_given(
            puppet_id=puppet_id, puppet_revision=puppet_revision, mode=mode, joints=joints, job_id=job_id, action=action,
            clip_id=clip_id, label=label))

    @server.tool(annotations=write)
    def puppet_apply_physics_preset(ctx: Context, project_id: str, revision: int, puppet_id: str, puppet_revision: str,
                                    targets: list[str | list[list[float]] | dict],
                                    preset: Literal['breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia'] = 'breeze',
                                    soft: float | None = None, bounce: float | None = None, wind: float | None = None,
                                    wind_left: bool | None = None, depth: float | None = None, period: float | None = None,
                                    action: Action = 'preview', clip_id: str = '', observe: dict | None = None,
                                    label: str = '') -> CallToolResult:
        """Let hair, skirts, tails and ribbons sway. Each target is a sway chain there is ('chain:c0': it gets this
        preset), a part by id, name or tag ('part:p4', 'hair_back': a chain is laid down its middle), a line of
        places [[x, y], ...] from the root that holds still to the tip, or {"part", "stroke", "name"}.
        breeze and gale blow all the time, long_hair, ahoge, skirt and inertia follow the movement, breath
        swells. soft, bounce, wind 0-1 and wind_left fine-tune; depth 0-0.5 and period (seconds) are for breath.
        puppet_revision comes from puppet_list_layers. observe: see puppet_edit_transaction. One undoable step."""
        return _shown(call, ctx, call('puppet_apply_physics_preset', ctx, project_id=project_id, revision=revision, puppet_id=puppet_id,
                                      puppet_revision=puppet_revision, targets=targets, preset=preset, action=action, **_given(
                                          soft=soft, bounce=bounce, wind=wind, wind_left=wind_left, depth=depth, period=period,
                                          clip_id=clip_id, observe=observe, label=label)))

    @server.tool(annotations=write)
    def puppet_setup_parameter_rig(ctx: Context, project_id: str, revision: int, puppet_id: str, puppet_revision: str,
                                   parameters: list[dict] | None = None, keyforms: list[dict] | None = None,
                                   expressions: list[dict] | None = None, action: Action = 'preview', clip_id: str = '',
                                   observe: dict | None = None, label: str = '') -> CallToolResult:
        """Set up a Live2D-style parameter rig by hand: dials that shape parts and bones (puppet_auto_rig makes the
        usual ones by itself). parameters, new or changed: [{"param": "eye_open", "name": "睁眼", "min": 0,
        "max": 1, "default": 1, "auto": "blink"}]; auto: null, "breath", "blink" or "sway", a motion it has by
        itself. keyforms: how a part or bone looks at a value, [{"param": "eye_open", "target": "part:p5",
        "value": 0, "scale_y": 0.1}], fields x, y, rotation, scale_x, scale_y, and for parts opacity and warp
        (offsets of a 5 x 5 grid of points, rows first); between values it is interpolated, and the default value
        is unchanged unless you say otherwise. expressions: [{"name": "开心", "params": {"mouth_form": 1,
        "eye_open": 0.8}}]. Use the known ids for what speech and the app look for: breath, eye_open, eye_x,
        eye_y, brow_y, mouth_open, mouth_form, head_x, head_y, head_tilt, body_x. Check with
        puppet_observe_snapshot and sweep. observe: see puppet_edit_transaction. One undoable step."""
        return _shown(call, ctx, call('puppet_setup_parameter_rig', ctx, project_id=project_id, revision=revision, puppet_id=puppet_id,
                                      puppet_revision=puppet_revision, action=action, **_given(
                                          parameters=parameters, keyforms=keyforms, expressions=expressions, clip_id=clip_id,
                                          observe=observe, label=label)))

    @server.tool(annotations=write)
    def puppet_bind_speech_animation(ctx: Context, project_id: str, revision: int, puppet_id: str = '', puppet_revision: str = '',
                                     speaker: str = '', strength: float | None = None, mouth: bool | None = None,
                                     head: bool | None = None, body: bool | None = None, head_part: str = '', remove: bool = False,
                                     job_id: str = '', action: Action = 'preview', clip_id: str = '', label: str = '') -> dict:
        """Let the puppet speak with the subtitles under its clip: keys for mouth, nods and body from the words'
        times and the loudness (an estimate, not exact lip reading). speaker: the id or name of a speaker, or
        empty for everybody. strength 0-1 (default 0.6). head_part: on a single picture without parameters the
        bend pin ('pin:q0') or bone that nods. Calling it again makes the keys anew; remove=True takes them
        away (at once, no job). Otherwise a job: preview, look with job_id, apply with job_id alone. One
        undoable step."""
        return call('puppet_bind_speech_animation', ctx, project_id=project_id, revision=revision, **_given(
            puppet_id=puppet_id, puppet_revision=puppet_revision, speaker=speaker, strength=strength, mouth=mouth, head=head, body=body,
            head_part=head_part, remove=remove, job_id=job_id, action=action, clip_id=clip_id, label=label))

    @server.tool(annotations=write)
    def puppet_edit_transaction(ctx: Context, project_id: str, revision: int, puppet_id: str, puppet_revision: str, steps: list[dict],
                                label: str = '', action: Action = 'preview', clip_id: str = '',
                                observe: dict | None = None) -> CallToolResult:
        """Change a puppet with up to 64 steps that apply together or not at all, as one undo step. Each step is
        {"op": ..., arguments}; "@2" stands for the id step 2 made. Places are canvas pixels at rest, degrees
        turn clockwise, times are timeline seconds inside the clip.
        Names: rename(target, name), set_tags(target, tags), set_visibility(target, visible), set_order(part,
        order) (higher draws above), set_opacity(part, opacity).
        Bones: add_bone(head, tail, name, parent, tags), move_bone(bone, head, tail), remove_bone(bone),
        parent_bone(bone, parent), attach_part(part, bone) (the part moves stiffly with it), auto_weights(part,
        bones) (the part bends between them).
        Pins: add_pin(kind: fixed | position | bend, at, name, part), move_pin(pin, to), remove_pin(pin or chain),
        add_chain(stroke, name, preset, part), set_physics(chain, preset, soft, bounce, wind, ...), follow(target,
        follows).
        Dials: add_parameter(param, name, min, max, default, auto), set_parameter(param, ...),
        remove_parameter(param), set_keyform(param, target, value, x, y, rotation, scale_x, scale_y, opacity,
        warp | remove), set_expression(name, params | expression, remove), apply_expression(expression, at_s,
        until_s) (with until_s she makes the face between the two and goes back by herself; without it, it stays),
        remove_act(act).
        Motion: set_keys(channel, keys: [[second, value, curve]], replace), remove_keys(target, from_s, to_s),
        set_animation(animation, start_s, speed, loop). Channels: root.x/.y/.rotation/.scale, pin:<id>.x/.y/
        .rotation/.scale (x and y are places, not offsets), bone:<id>.rotation/.x/.y/.scale_x/.scale_y (changes
        from rest; x runs along the parent bone, y across it), param:<id>, part:<id>.opacity. Curves: linear, ease-in, ease-out, ease-in-out, hold,
        bezier:x1,y1,x2,y2.
        action='preview' (default) only tells what would change; then repeat the same call with 'apply'. observe:
        the arguments of puppet_observe_snapshot without the ids ({} for a plain one), to get a picture of the
        result. stale_puppet or stale_revision: read again and redo the plan."""
        return _shown(call, ctx, call('puppet_edit_transaction', ctx, project_id=project_id, revision=revision, puppet_id=puppet_id,
                                      puppet_revision=puppet_revision, steps=steps, action=action, **_given(
                                          label=label, clip_id=clip_id, observe=observe)))
