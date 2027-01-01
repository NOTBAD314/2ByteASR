"""Discovery only. The bridge and the application's approval rules own every call."""
from __future__ import annotations

import json
from inspect import cleandoc

from mcp.server.mcpserver import MCPServer

from .director_harness_tools import DIRECTOR_TOOLS


# One primary topic per tool. The director and huazi tools only exist on the
# external server. Never present a tool that isn't registered on this server.
GROUPS = {
    "director": DIRECTOR_TOOLS,
    "projects": ("get_status", "list_projects", "create_media_project", "open_project", "save_project"),
    "jobs": ("get_job", "cancel_job"),
    "subtitles": ("get_cues", "search_cues", "get_speakers", "get_alignment_status",
                  "preview_text_edits", "preview_replace", "preview_punctuation_style",
                  "preview_role_changes", "preview_bilingual_layout"),
    "glossaries": ("list_glossaries", "search_glossary", "preview_glossary_changes"),
    "approvals": ("apply_plan", "get_plan_status", "undo_plan"),
    "recognition": ("start_recognition", "start_glossary_proofread", "start_sentence_refine",
                    "cleanup_stutter", "get_review_summary"),
    "exports": ("export_subtitles", "export_video"),
    "layers": ("inspect_timeline_layers", "set_clip_crop", "set_clip_transform", "set_motion_modifier",
               "create_adjustment_layer", "set_parent", "clear_parent", "bind_to_mask_anchor", "run_edit_plan"),
    "puppet": ("puppet_list_layers", "puppet_get_structure", "puppet_get_bounds", "puppet_observe_snapshot",
               "puppet_render_preview_strip", "puppet_import_asset", "puppet_decompose_image", "puppet_auto_rig",
               "puppet_apply_physics_preset", "puppet_setup_parameter_rig", "puppet_bind_speech_animation",
               "puppet_edit_transaction"),
    "cuts": ("get_cut_context", "apply_cut_sheet", "find_footage", "detect_speech_pauses", "apply_pause_cuts",
             "cut_out", "split_clip", "trim_clip", "move_clip", "delete_clip", "set_clip_speed"),
    "effects": ("camera_move", "add_effect", "add_transition", "list_effects", "set_blend_mode", "set_fade",
                "list_looks_presets", "apply_looks_preset", "configure_looks_toolchain", "grade_clip"),
    "overlays": ("draw_code_clip", "place_code_clip", "read_code_clip", "add_overlay_clip", "import_lottie"),
    "preview": ("look_at_timeline", "render_preview"),
    "sound": ("list_sounds", "add_sounds", "lower_loud_lines"),
    "edit_review": ("get_editing_guide", "list_edits", "withdraw_edits", "list_notes", "answer_notes"),
    "caption_style": ("generate_caption_theme", "import_caption_theme", "export_caption_theme",
                      "set_caption_style", "plan_huazi", "revise_huazi", "get_huazi_preview", "apply_huazi"),
    "chapters": ("get_chapter_bar", "propose_chapters", "design_chapter_bar_look", "apply_chapters",
                 "apply_chapter_bar_look"),
}
_GROUP_BY_TOOL = {name: group for group, names in GROUPS.items() for name in names}
GROUP_KEY = "2byteasr/group"


def _compact_schema(name, schema):
    """Remove only SDK-generated display labels. Keep defaults, nullability and user-defined titles."""
    result = schema.copy()
    if result.get("title") == name + "Arguments":
        del result["title"]
    if "properties" in result:
        fields = result["properties"].copy()
        for key, field in fields.items():
            if isinstance(field, dict) and field.get("title") == key.replace("_", " ").title():
                fields[key] = field.copy()
                del fields[key]["title"]
        result["properties"] = fields
    return result


class CatalogServer(MCPServer):
    async def list_tools(self):
        # The SDK creates fresh Tool objects for discovery. Don't change the
        # registration, argument validator, or the annotations seen on a call.
        tools = await super().list_tools()
        for tool in tools:
            tool.meta = {**(tool.meta or {}), GROUP_KEY: _GROUP_BY_TOOL.get(tool.name, "other")}
            tool.input_schema = _compact_schema(tool.name, tool.input_schema)
            if tool.description:
                tool.description = cleandoc(tool.description)
        return tools

    def register_catalog(self):
        """Read-only static MCP resources. No GUI call, project data or file access."""
        @self.resource("tubai://tools/catalog", mime_type="application/json")
        async def catalog() -> str:
            """Tool names by topic. Read tubai://tools/group/{group} or tubai://tools/detail/{name} for schemas."""
            groups = {}
            for tool in await self.list_tools():
                groups.setdefault(tool.meta[GROUP_KEY], []).append(tool.name)
            return json.dumps(groups, separators=(",", ":"))

        @self.resource("tubai://tools/group/{group}", mime_type="application/json")
        async def group_tools(group: str) -> str:
            """Descriptions, schemas and annotations for one topic from tubai://tools/catalog."""
            tools = [t.model_dump(mode="json", by_alias=True, exclude_none=True)
                     for t in await self.list_tools() if t.meta[GROUP_KEY] == group]
            if not tools:
                raise ValueError("Unknown tool group")
            return json.dumps(tools, ensure_ascii=False, separators=(",", ":"))

        @self.resource("tubai://tools/detail/{name}", mime_type="application/json")
        async def tool_detail(name: str) -> str:
            """Full documentation for one registered tool, including all restrictions and parameters."""
            for tool in await self.list_tools():
                if tool.name == name:
                    return tool.model_dump_json(by_alias=True, exclude_none=True)
            raise ValueError("Unknown tool")
