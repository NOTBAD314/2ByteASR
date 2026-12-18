"""One schema for the local and external assistants."""
from __future__ import annotations

from mcp.server.mcpserver import Context


def register_chapter_tools(server, call):
    read = dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    write = dict(read, readOnlyHint=False)

    @server.tool(annotations=read)
    def get_chapter_bar(ctx: Context, project_id: str, revision: int) -> dict:
        """Read chapters, duration_ms, bar appearance and caption_color for a matching palette."""
        return call('get_chapter_bar', ctx, project_id=project_id, revision=revision)

    @server.tool(annotations=dict(write, openWorldHint=True))
    def propose_chapters(ctx: Context, project_id: str, revision: int, chapters: list[dict] | None = None,
                         count: int = 0, use_ai: bool = False, instruction: str = '') -> dict:
        """Suggest chapters from caption starts (count=0 auto). Or validate your own JSON chapters in order:
        {start_ref: exact caption ID OR start_ms: integer, title, optional end_ms, summary, id, color}.
        End defaults to next start or film end. No project changes.
        Only with consent, use_ai=true sends captions and optional instruction to the configured text AI
        (may cost money). Omit chapters then and poll get_job(job_id) for result.chapters and problems."""
        return call('propose_chapters', ctx, project_id=project_id, revision=revision, chapters=chapters,
                    count=count, use_ai=use_ai, instruction=instruction)

    @server.tool(annotations=read)
    def design_chapter_bar_look(ctx: Context, project_id: str, revision: int, look: dict | None = None) -> dict:
        """Suggest a bar matching the captions or validate your look patch. Fields include played, track,
        title_color (#RRGGBB), playhead (bunny/dot/line/none), position (top/bottom/custom), edge, y (0-100),
        height (2-80), enabled (boolean). No project changes."""
        return call('design_chapter_bar_look', ctx, project_id=project_id, revision=revision, look=look)

    @server.tool(annotations=write)
    def apply_chapters(ctx: Context, project_id: str, revision: int, chapters: list[dict],
                       look: dict | None = None) -> dict:
        """Replace chapters from propose_chapters and enable the bar. Include look from design_chapter_bar_look
        to set palette, position and playhead together as one undoable edit."""
        return call('apply_chapters', ctx, project_id=project_id, revision=revision, chapters=chapters, look=look)

    @server.tool(annotations=write)
    def apply_chapter_bar_look(ctx: Context, project_id: str, revision: int, look: dict | None = None,
                               colors: dict[str, str] | None = None) -> dict:
        """Apply look from design_chapter_bar_look and/or colors {chapter ID: #RRGGBB or empty to clear}.
        Use look={enabled:false} to hide the bar. One undoable edit."""
        return call('apply_chapter_bar_look', ctx, project_id=project_id, revision=revision, look=look, colors=colors)
