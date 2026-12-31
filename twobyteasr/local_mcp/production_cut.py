"""MCP tools for AI editing with a cut sheet (2026-12-13).

An outside agent (Claude Code, Gemini CLI, …) edits the open project the way the Studio's「AI 剪辑」window
does: it reads the captions, the timeline as a table, the current cut sheet (read back from the timeline, with what
people changed) and the clips people added, writes a sheet, previews it, and applies it as one undo step that changes
only what differs from the last sheet. The sheet is saved in the project and next to it as ``<工程名>.aicut.json``;
the format is ``timeline.cut_sheet``.

Footage indexes (cuts, screen text, contact sheets) are made by ``2ByteASR --ai-cut index`` — they take
minutes, longer than a tool call should hold the window — and ``find_footage`` searches them.
"""
from __future__ import annotations

from pathlib import Path

from .mcp_bridge import BridgeError

CUT_OPERATIONS = frozenset({"get_cut_context", "apply_cut_sheet", "find_footage"})

# After the sheet's own format text, which the window's AI reads too.
RECORDING_NOTE = """
主录像（实况、访谈）只删段的时候：
- 只写 format 和 narration.drop，不用写 shots；工程里已经有镜头时照样整份带回。主录像不要放进 picture，会把剪好的盖住。
- narration.drop 的 vo_from、vo_to 是录像（配音文件）里的秒数，就是 transcript 第三列；整份稿只有这两个这样算，其他都是时间轴上的秒数。
  看到时间轴上的一段想删，先在 transcript 里换成录像里的秒数，或直接用 cues 写字幕编号。
- 先 preview：它列出每一段要删的位置（两种时间）和删掉、切短的字幕，对了再 apply。
- 删过的段留在 narration.drop 里不会再删一次。从稿里拿掉也不会回来，只有用户按 Ctrl+Z 才能退回。
"""


def _others_by_hand(project, table) -> dict:
    """What the person did to edits the other tools made, by the id ``list_edits`` has for them."""
    from ..timeline import cut_sheet as cs, edit_ledger
    ours = {item["id"] for key, item in table["objects"].items() if cs.is_item_key(key)}
    return {row["id"]: f"{row['what']}：" + ("用户后来把它删掉了" if row["gone"] else f"用户后来动过它（{row['hand']}）")
            for row in edit_ledger.rows(project)
            if row["hand"] and not (row["clips"] and ours.issuperset(row["clips"]))}


def _project_path(page):
    path = getattr(getattr(page, "session", None), "project_path", None)
    if not path:
        raise BridgeError("not_saved", "工程还没有保存：剪辑稿和素材索引存在工程旁边，请先在应用里保存工程。")
    return Path(path)


class CutOperations:
    """Mixed into the production service next to the layer and media operations."""

    def op_get_cut_context(self, project_id="", revision=None, start_s=None, end_s=None):
        from ..timeline import cut_ai, cut_compile as cc, edit_ledger
        from .production_layers import _stretch
        self.require_access()
        page, project = self.bridge._project()
        if project_id and project_id != project.project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        path, stretch = _project_path(page), _stretch(start_s, end_s)
        whole = start_s is None and end_s is None
        saved, table = cc.saved_sheet(project, path), edit_ledger.read(project)
        cc.last_sheet(project, table, saved, base_dir=path.parent)      # what a released version made is the AI's too
        footage = cut_ai.footage_dir(path)
        folders = sorted(p.parent for p in footage.glob("*/index.json")) if footage.is_dir() else []
        transcript = cc.transcript_table(project, stretch)
        seen, recording = self.bridge.book.read(project, self.bridge.revision), {
            clip.id for kind, _track, clip in cc.recording_pieces(project, table) if kind == "video"}
        seen.shown(*stretch)
        seen.shown(*stretch, ("sound",), {clip.id for _kind, _track, clip in cc.timeline_clips(project)} - recording)
        seen.listed([cue.id for cue in project.cues if cue.start_ms < stretch[1] and cue.end_ms > stretch[0]], *stretch)
        return {**self.snapshot(page, project),
                "sheet_path": str(cc.sidecar_path(path)),
                **({"sheet": cc.read_back(project, saved, base_dir=path.parent) if saved else None} if whole else
                   {"sheet_left_out": "这是只读一段。要改剪辑稿，先不给 start_s、end_s 再读一次：那时才有整份 sheet 和 format_guide"}),
                "hand_changes": {**cc.hand_changes(project, table), **_others_by_hand(project, table)},
                "user_clips": cc.user_clips(project, table, stretch),
                "transcript": transcript,
                "timeline": cc.timeline_table(project, saved, stretch),
                "footage_index_dir": str(footage),
                "footage": cut_ai.footage_pages(folders),
                **({"format_guide": cut_ai.GUIDE + RECORDING_NOTE} if whole else {})}

    def op_apply_cut_sheet(self, project_id, revision, sheet, action="preview", asked=()):
        from ..timeline import cut_compile as cc, cut_sheet as cs
        from ..timeline.ai_review import Locked
        if action not in ("preview", "apply"):
            raise BridgeError("bad_params", "action 须是 preview 或 apply")
        if not isinstance(sheet, dict):
            raise BridgeError("bad_params", "sheet 须是剪辑稿 JSON 对象（格式见 get_cut_context 的 format_guide）")
        page, project, seen = self.require_known(project_id, revision, permission=None if action == "preview"
                                                 else "allow_edits", idle=action == "apply")
        path = _project_path(page)
        self.refuse_clashes(seen.clashes(project, cues=True))       # what else the user changed, the sheet leaves as it is
        meanwhile = self.meanwhile(seen, project)
        try:
            if action == "preview":
                shown = cc.preview(project, sheet, base_dir=path.parent, previous=cc.saved_sheet(project, path), asked=asked, who="用户")
                return {**self.snapshot(page, project), "preview": shown.table(),
                        "missing": sorted({what for _shot, what in shown.report.missing}),
                        "warnings": shown.report.warnings, "length_s": round(shown.report.end_ms / 1000, 3), "applied": False,
                        **meanwhile}
            from ..i18n import tr
            report = cc.apply_on_stack(project, sheet, path, page.undo_stack, tr("AI 剪辑"), asked=asked, who="用户")
        except cs.CutSheetError as error:
            raise BridgeError("bad_sheet", "剪辑稿用不了：" + "；".join(error.problems[:20])) from None
        except Locked:
            raise                                           # own_write says it as every other write does
        except ValueError as error:
            raise BridgeError("execution_failed", str(error)) from None
        from .production_layers import _refresh_cut
        _refresh_cut(page)
        return {**self.snapshot(page, project), "summary": report.summary(), "shots": report.shots,
                "clips": report.clips, "dropped_s": round(report.dropped_ms / 1000, 3),
                "length_s": round(report.end_ms / 1000, 3), "warnings": report.warnings,
                "kept": report.kept, "removed": report.removed, "review": report.review,
                "sheet_path": str(cc.sidecar_path(path)),
                "applied": True, "undoable": True, **meanwhile}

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
