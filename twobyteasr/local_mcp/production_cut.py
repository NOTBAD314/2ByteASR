"""MCP tools for AI editing with a cut sheet (2026-12-13).

An outside agent (Claude Code, Gemini CLI, …) edits the open project the way the Studio's「AI 剪辑」window
does: it reads the captions, the timeline as a table and the current cut sheet (read back from the timeline,
with what people changed), writes a sheet, previews it, and applies it as one undo step. The sheet is saved
next to the project as ``<工程名>.aicut.json``; the format is ``timeline.cut_sheet``.

Footage indexes (cuts, screen text, contact sheets) are made by ``2ByteASR --ai-cut index`` — they take
minutes, longer than a tool call should hold the window — and ``find_footage`` searches them.
"""
from __future__ import annotations

from pathlib import Path

from .mcp_bridge import BridgeError

CUT_OPERATIONS = frozenset({"get_cut_context", "apply_cut_sheet", "find_footage"})


def _project_path(page):
    path = getattr(getattr(page, "session", None), "project_path", None)
    if not path:
        raise BridgeError("not_saved", "工程还没有保存：剪辑稿和素材索引存在工程旁边，请先在应用里保存工程。")
    return Path(path)


def _sidecar(project_path):
    import json
    from ..timeline.cut_compile import sidecar_path
    path = sidecar_path(project_path)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (OSError, ValueError):
        return None


class CutOperations:
    """Mixed into the production service next to the layer and media operations."""

    def op_get_cut_context(self, project_id="", revision=None):
        from ..timeline import cut_ai, cut_compile as cc
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        path = _project_path(page)
        sidecar = _sidecar(path)
        footage = cut_ai.footage_dir(path)
        folders = sorted(p.parent for p in footage.glob("*/index.json")) if footage.is_dir() else []
        return {**self.snapshot(page, project),
                "sheet_path": str(cc.sidecar_path(path)),
                "sheet": cc.read_back(project, sidecar) if sidecar else None,
                "transcript": cc.transcript_table(project),
                "timeline": cc.timeline_table(project, sidecar),
                "footage_index_dir": str(footage),
                "footage": cut_ai.footage_pages(folders),
                "format_guide": cut_ai.GUIDE}

    def op_apply_cut_sheet(self, project_id, revision, sheet, action="preview"):
        from ..timeline import cut_compile as cc, cut_sheet as cs
        if action not in ("preview", "apply"):
            raise BridgeError("bad_params", "action 须是 preview 或 apply")
        if not isinstance(sheet, dict):
            raise BridgeError("bad_params", "sheet 须是剪辑稿 JSON 对象（格式见 get_cut_context 的 format_guide）")
        page, project = self.require_project(project_id, revision, permission=None if action == "preview"
                                             else "allow_edits", idle=action == "apply")
        path = _project_path(page)
        try:
            if action == "preview":
                shown = cc.preview(project, sheet, base_dir=path.parent)
                return {**self.snapshot(page, project), "preview": shown.table(),
                        "missing": sorted({what for _shot, what in shown.report.missing}),
                        "warnings": shown.report.warnings, "applied": False}
            from ..i18n import tr
            report = cc.apply_on_stack(project, sheet, path, page.undo_stack, tr("AI 剪辑"))
        except cs.CutSheetError as error:
            raise BridgeError("bad_sheet", "剪辑稿用不了：" + "；".join(error.problems[:20])) from None
        except ValueError as error:
            raise BridgeError("execution_failed", str(error)) from None
        for name in ("_ensure_timeline_lane_space", "_sync_video_empty_state", "_refresh_edit_playback_state"):
            if hasattr(page, name):
                getattr(page, name)()
        timeline = getattr(page, "timeline", None)
        if timeline is not None and hasattr(timeline, "refresh_media_graph"):
            timeline.refresh_media_graph()
        return {**self.snapshot(page, project), "summary": report.summary(), "shots": report.shots,
                "clips": report.clips, "dropped_s": round(report.dropped_ms / 1000, 3),
                "length_s": round(report.end_ms / 1000, 3), "sheet_path": str(cc.sidecar_path(path)),
                "applied": True, "undoable": True}

    def op_find_footage(self, project_id="", revision=None, words=()):
        from ..media.footage_index import search
        from ..timeline import cut_ai
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        words = [str(word) for word in (words or ()) if str(word).strip()]
        if not words:
            raise BridgeError("bad_params", "words 至少给一个词")
        hits = search(cut_ai.footage_dir(_project_path(page)), words)
        return {"hits": [{"footage": folder, "from_s": round(start / 1000, 3), "to_s": round(end / 1000, 3),
                          "text": text} for folder, start, end, text in hits[:200]],
                "count": len(hits)}
