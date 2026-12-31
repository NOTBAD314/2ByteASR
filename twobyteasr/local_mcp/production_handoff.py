"""MCP tools for agent handoff (2026-12-14).

Pictures and caption looks an agent made in code outside the app go straight into the open project and stay
editable there: a caption style or web theme on a style, a transparent video or picture on a track above V1,
a Lottie file as layers. Each is one undo step. The work is ``timeline.agent_handoff``, shared with
``2ByteASR --ai-cut new / style / overlay / lottie``; ``create_media_project`` takes the same captions and look.
"""
from __future__ import annotations

from .mcp_bridge import BridgeError

HANDOFF_OPERATIONS = frozenset({"set_caption_style", "add_overlay_clip", "import_lottie",
                                "generate_caption_theme", "import_caption_theme", "export_caption_theme"})


def file_arg(value, what):
    """An absolute, existing path that goes through no link (the MCP rule for every file it reads)."""
    from .production_media import _path
    if not isinstance(value, str) or not value.strip():
        raise BridgeError("bad_params", f"{what} 要是文件的绝对路径")
    return _path(value)


def theme_arg(theme):
    """A web theme given as an object, or as the absolute path of its JSON file."""
    return theme if isinstance(theme, dict) else file_arg(theme, "theme")


def handoff_call(work):
    from ..timeline.agent_handoff import HandoffError
    try:
        return work()
    except HandoffError as error:
        raise BridgeError("bad_params", "没有改工程：" + "；".join(error.problems)) from None


def _refresh_timeline(page):
    for name in ("_ensure_timeline_lane_space", "_sync_video_empty_state", "_refresh_edit_playback_state",
                 "_refresh_video_transform_panel"):
        if hasattr(page, name):
            getattr(page, name)()
    timeline = getattr(page, "timeline", None)
    if timeline is not None and hasattr(timeline, "refresh_media_graph"):
        timeline.refresh_media_graph()
    pool = getattr(page, "media_pool_panel", None)
    if pool is not None and hasattr(pool, "refresh"):
        pool.refresh(page.project)


def _listed(page, project, command, what, about) -> str:
    """Do ``command`` as one undo step that is a row of the AI's list; the row's id."""
    from ..studio.rehearsal import one_step
    from ..timeline import edit_ledger
    from ..timeline.edit_ledger_commands import NEWER, Writing
    if edit_ledger.newer(project):
        raise BridgeError("newer_project", NEWER)
    with one_step(page.undo_stack, project, command.text()) as step:
        writing = Writing(step.project, step.push)
        step.push(command)
        change = writing.note(what, about=about)
        writing.close()
    return change["id"]


class HandoffOperations:
    """Mixed into the production service next to the cut, layer and media operations."""

    def op_generate_caption_theme(self, project_id, revision, prompt, current=None):
        from ..caption_design.theme_generation import generate_theme
        from ..providers.ai_providers import provider_for_stage
        from ..timeline.agent_handoff import preflight_theme
        from .production_text import _settings
        page, project = self.require_project(project_id, revision)
        if not isinstance(prompt, str) or not prompt.strip():
            raise BridgeError("bad_params", "请说明主题设计要求")
        base = handoff_call(lambda: preflight_theme(current)) if current is not None else None
        settings = _settings("polish")

        def work(token, progress):
            provider = provider_for_stage(settings, "polish")
            return handoff_call(lambda: generate_theme(provider, prompt, base, progress=progress,
                                                       cancel_check=lambda: token.is_cancelled))

        return self.run_job("generate_caption_theme", self.snapshot(page, project), work)

    def op_import_caption_theme(self, project_id, revision, path="", style_id="default"):
        from ..timeline.agent_handoff import preflight_theme, read_json
        _, project = self.require_project(project_id, revision, permission=None)
        if path:
            source = file_arg(path, "path")
            if source.suffix.lower() != ".json" or source.stat().st_size > 1024 * 1024:
                raise BridgeError("bad_params", "主题文件须为 1 MiB 以内的 JSON")
            data = handoff_call(lambda: read_json(source, "Web 主题"))
        else:
            data = (project.style_recipes.get(style_id) or {}).get("webTheme")
            if not data:
                raise BridgeError("bad_params", "这个样式还没有 Web 主题")
        return {"theme": handoff_call(lambda: preflight_theme(data)), "applied": False}

    def op_export_caption_theme(self, project_id, revision, name, theme=None, style_id="default",
                                destination="project_folder"):
        import json
        from ..timeline.agent_handoff import preflight_theme
        from .production_media import _output, _check_output
        page, project = self.require_project(project_id, revision, permission="allow_export")
        if theme is None:
            theme = (project.style_recipes.get(style_id) or {}).get("webTheme")
        document = handoff_call(lambda: preflight_theme(theme))
        payload = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False).encode("utf8")
        if len(payload) > 1024 * 1024:
            raise BridgeError("bad_params", "主题文件超过 1 MiB")
        root, target = _output(self.bridge.settings, page, name, destination, suffix=".json")
        target.parent.mkdir(exist_ok=True)
        _check_output(root, target)
        with target.open("xb") as stream:
            stream.write(payload)
        return {"path": str(target), "name": document["name"], "bytes": len(payload)}

    def op_set_caption_style(self, project_id, revision, style=None, theme=None, remove_theme=False,
                             style_id="default"):
        from ..i18n import tr
        from ..timeline import agent_handoff as ah
        if remove_theme and theme is not None:
            raise BridgeError("bad_params", "theme 和 remove_theme 只能给一个")
        if style is None and theme is None and not remove_theme:
            raise BridgeError("bad_params", "style、theme、remove_theme 至少给一个")
        page, project = self.require_project(project_id, revision)
        chosen = None if remove_theme else ah.UNSET if theme is None else theme_arg(theme)
        if theme is not None:
            chosen = handoff_call(lambda: ah.preflight_theme(ah.read_json(chosen, "Web 主题")))
        look = handoff_call(lambda: ah.look_change(project, style=style, theme=chosen, style_id=str(style_id)))
        if look.changed:
            page.undo_stack.push(ah.look_command(project, look, text=tr("AI 字幕外观"),
                                                 changed=getattr(page, "_changed", None)))
            for name in ("_load_style_inspector",):
                if hasattr(page, name):
                    getattr(page, name)()
        preview = {}
        if theme is not None:
            target = next(style for style in look.styles if style.id == look.style_id)
            preview = {"preview_hint": "请在预览里检查长句换行、字号和安全区。支持看图时可用 look_screen 核对当前帧。",
                       "appearance": {"font_size": target.font_size, "color": target.primary_color,
                                      "stroke_width": target.outline_width, **chosen.get("appearance", {})}}
        return {**self.snapshot(page, project), **look.summary(), **preview, "applied": bool(look.changed),
                "undoable": bool(look.changed)}

    def op_add_overlay_clip(self, project_id, revision, media_path, start_s=0.0, duration_s=None, in_s=0.0,
                            position=(0.5, 0.5), scale=1.0, opacity=1.0, fit="contain", audio=False, track="叠加"):
        from ..i18n import tr
        from ..timeline import agent_handoff as ah
        page, project = self.require_project(project_id, revision)
        path = file_arg(media_path, "media_path")
        command, info = handoff_call(lambda: ah.overlay_command(
            project, path, start_s=start_s, duration_s=duration_s, in_s=in_s, position=position, scale=scale,
            opacity=opacity, fit=fit, audio=bool(audio), track=track, label=tr("AI 叠加画面")))
        edit_id = _listed(page, project, command, f"叠加画面：{path.stem}", f"overlay:{path.stem}")
        _refresh_timeline(page)
        return {**self.snapshot(page, project), **info, "edit_id": edit_id, "applied": True, "undoable": True}

    def op_import_lottie(self, project_id, revision, path, start_s=0.0):
        from ..studio.lottie_actions import measure
        from ..timeline import agent_handoff as ah
        page, project = self.require_project(project_id, revision)
        source = file_arg(path, "path")
        command, info = handoff_call(lambda: ah.lottie_command(project, source, start_s=start_s, measure=measure))
        edit_id = _listed(page, project, command, f"Lottie 动画：{source.stem}", f"lottie:{source.stem}")
        _refresh_timeline(page)
        return {**self.snapshot(page, project), **info, "edit_id": edit_id, "applied": True, "undoable": True}
