"""MCP declarations of the agent-handoff tools (2026-12-14); the work is done in production_handoff."""
from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import Context


def register_handoff_tools(server, call):
    write = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}

    @server.tool(annotations={**write, "openWorldHint": True})
    def generate_caption_theme(ctx: Context, project_id: str, revision: int, prompt: str,
                               current: dict | None = None) -> dict:
        """Ask the configured AI to create a Web theme or revise current. Sends prompt and current only.
        Query get_job for result.theme. Show user before applying with set_caption_style or exporting."""
        return call("generate_caption_theme", ctx, project_id=project_id, revision=revision,
                    prompt=prompt, current=current)

    @server.tool(annotations={**write, "readOnlyHint": True})
    def import_caption_theme(ctx: Context, project_id: str, revision: int, path: str = "",
                             style_id: str = "default") -> dict:
        """Validate a theme JSON at an absolute path or read the current style's theme if path is omitted.
        No changes. Pass returned theme to generate_caption_theme as current or set_caption_style as theme."""
        return call("import_caption_theme", ctx, project_id=project_id, revision=revision,
                    path=path, style_id=style_id)

    @server.tool(annotations=write)
    def export_caption_theme(ctx: Context, project_id: str, revision: int, name: str,
                             theme: dict | None = None, style_id: str = "default",
                             destination: Literal["project_folder", "authorized_folder"] = "project_folder") -> dict:
        """Save a validated theme (or current style's Web theme) as a new JSON. Give name without extension."""
        return call("export_caption_theme", ctx, project_id=project_id, revision=revision,
                    name=name, theme=theme, style_id=style_id, destination=destination)

    @server.tool(annotations=write)
    def set_caption_style(ctx: Context, project_id: str, revision: int, style: dict | None = None,
                          theme: dict | str | None = None, remove_theme: bool = False,
                          style_id: str = "default") -> dict:
        """Change one caption style of the open project as one undoable step; every caption using it follows.
        style: SubtitleStyle fields, e.g. {"font_family": "Source Han Sans SC Heavy", "font_size": 54,
        "primary_color": "#F4F1EA", "outline_color": "#0A121C", "outline_width": 3, "alignment": 2,
        "margin_v": 60, "position_x": 960, "position_y": 900} (pixels of the picture; alignment 1-9 as on a
        keypad). theme: a web theme (schema "2byte.web-visual-theme" version 1: cueHtml with {{text}} or
        {{words}} (one span.wt-w per character), cueCss using var(--wt-font), var(--wt-size), var(--wt-dur))
        as an object or the absolute path of its JSON file; the app's Remotion renders it in preview and
        export, and it stays editable in the caption style panel. The host's .wt-cue covers the whole
        picture: place the caption bar with the theme's own class. remove_theme takes the web theme off.
        Nothing changes when any value is wrong; the reply lists every problem."""
        return call("set_caption_style", ctx, project_id=project_id, revision=revision, style=style,
                    theme=theme, remove_theme=remove_theme, style_id=style_id)

    @server.tool(annotations=write)
    def add_overlay_clip(ctx: Context, project_id: str, revision: int, media_path: str, start_s: float = 0.0,
                         duration_s: float | None = None, in_s: float = 0.0, position: list[float] | None = None,
                         scale: float | list[float] = 1.0, opacity: float = 1.0,
                         fit: Literal["contain", "cover", "stretch"] = "contain", audio: bool = False,
                         track: str = "叠加") -> dict:
        """Put a video or picture made outside the app (a Remotion render, a title card) on a track above V1
        from start_s, as one undoable step; it stays a normal clip you can move, trim and transform.
        Transparency: FFV1 in .mkv (pix_fmt bgra or yuva444p) and ProRes 4444 in .mov keep it; WebM VP8/VP9
        alpha is lost (the reply warns). position: the centre as fractions of the picture ([0.5, 0.5] is the
        middle); scale 1 fits the picture by fit. Without duration_s a video plays from in_s to its end and a
        picture lasts the app's still length (3 s unless the user changed it). Uses the track named track, or a new one ("叠加 2", …) when that one is busy."""
        return call("add_overlay_clip", ctx, project_id=project_id, revision=revision, media_path=media_path,
                    start_s=start_s, duration_s=duration_s, in_s=in_s, position=position or [0.5, 0.5],
                    scale=scale, opacity=opacity, fit=fit, audio=audio, track=track)

    @server.tool(annotations=write)
    def import_lottie(ctx: Context, project_id: str, revision: int, path: str, start_s: float = 0.0) -> dict:
        """Import a Lottie animation (.json or .lottie, absolute path) as editable layers from start_s, one
        undoable step, as the Studio's 「导入 Lottie 动画」 does. The reply lists the layers made, what was
        left out and what was done another way."""
        return call("import_lottie", ctx, project_id=project_id, revision=revision, path=path, start_s=start_s)
