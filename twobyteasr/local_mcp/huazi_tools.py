"""External clients only. Bunny has a separate route to the same planner."""
from __future__ import annotations

from mcp.server.mcpserver import Context
from mcp_types import CallToolResult, ImageContent


def register_huazi_tools(server, call):
    paid = dict(readOnlyHint=False, destructiveHint=False, openWorldHint=True)

    @server.tool(annotations=paid)
    def plan_huazi(ctx: Context, project_id: str, revision: int, prompt: str,
                   scope: list[int] | None = None, density: float | None = None) -> dict:
        """Use configured text AI (may cost credit) to pick and style highlights. No project writes.
        Scope is one-based cue numbers, density is per minute. Poll get_job for plan_id and cue_numbers."""
        return call('plan_huazi', ctx, project_id=project_id, revision=revision,
                    prompt=prompt, scope=scope, density=density)

    @server.tool(annotations=paid)
    def revise_huazi(ctx: Context, plan_id: str, prompt: str) -> dict:
        """Use configured AI to edit a highlight proposal. Poll get_job for the replacement plan_id."""
        return call('revise_huazi', ctx, plan_id=plan_id, prompt=prompt)

    @server.tool(annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def get_huazi_preview(ctx: Context, plan_id: str, number: int) -> CallToolResult:
        """Review one rendered highlight over its actual frame. Requires Bunny screen permission.
        Use each one-based cue number from the finished job before asking for approval."""
        answer = call('get_huazi_preview', ctx, plan_id=plan_id, number=number)
        return CallToolResult(content=[ImageContent(data=answer['data'], mime_type='image/png')])

    @server.tool(annotations=dict(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
    def apply_huazi(ctx: Context, plan_id: str, wait_seconds: float = 60) -> dict:
        """After getting every preview, ask the user in Studio to apply the plan as a single undo step."""
        return call('apply_huazi', ctx, plan_id=plan_id, wait_seconds=wait_seconds)
