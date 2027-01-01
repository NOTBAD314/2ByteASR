"""One list of Studio's AI actions for the left AI page and the AI 指令框 (2026-12-03, user).

The user approved design 合并版 ③: a left「AI」page next to 字幕列表 and a centered command
palette. Both read this catalog, so a title, its line of description, the scopes it works
on and its handler are written once. Every handler is the one the old「AI 工具」menu used
(``studio_ai_menu``); nothing here runs AI itself.

Scope is picked first: the whole project, the selected subtitles, or the in / out range.
An action that cannot run in the picked scope stays listed, muted, with the reason as its
description (for example 对齐歌词 needs an in / out range). Rarely used variants (重新识别
with vocal enhancement, the current speaker, ...) are a small "更多" menu on their row
instead of rows of their own.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Callable

from ..i18n import tr

PROJECT, SELECTED, INOUT = "project", "selected", "inout"
SCOPES = (PROJECT, SELECTED, INOUT)
ALL_SCOPES = frozenset(SCOPES)
# 2026-12-23: 其他 takes what makes a document or fills the knowledge base instead of changing the subtitles.
TEXT, TIME, PICTURE, OTHER = GROUPS = ("文字处理", "时间与识别", "画面与素材", "其他")
RECENT_LIMIT = 3


@dataclass(frozen=True)
class Variant:
    title: str
    caption: str
    run: Callable
    available: Callable = lambda page: ""   # '' when it can run, else the reason


@dataclass(frozen=True)
class AiAction:
    id: str
    group: str
    title: str
    caption: str
    icon: str
    scopes: frozenset
    run: Callable                      # run(page, scope)
    aliases: tuple = ()
    check: Callable | None = None      # check(page, scope) -> '' or a reason
    variants: Callable | None = None   # variants(page) -> list[Variant]
    unsupported: str = ""              # reason shown when the picked scope is not in scopes
    keys: tuple = field(default=(), compare=False)


# ---------------------------------------------------------------- scope facts

def selected_ids(page) -> list[str]:
    try:
        return list(page.selected_cue_ids()) if getattr(page, "project", None) is not None else []
    except Exception:  # noqa: BLE001 - a half-built page has no selection yet
        return []


def in_out_points(page):
    """(start, end) in ms when an in and an out point are set, else None."""
    project = getattr(page, "project", None)
    if project is None:
        return None
    try:
        from ..recognition.range_recognition import requested_range
        points = requested_range(project)
    except Exception:  # noqa: BLE001
        return None
    if not points or points[1] <= points[0]:
        return None
    return int(points[0]), int(points[1])


def scope_label(page, scope: str) -> str:
    if scope == SELECTED:
        return str(tr("选中 {count} 条", count=len(selected_ids(page))))
    return str(tr({PROJECT: "整个工程", INOUT: "入点到出点"}[scope]))


def default_scope(page) -> str:
    return SELECTED if len(selected_ids(page)) >= 2 else PROJECT


def availability(page, action: AiAction, scope: str) -> str:
    """'' when ``action`` can run on ``scope`` now, otherwise the reason (one short line)."""
    if getattr(page, "project", None) is None:
        return "请先打开字幕工程"
    if scope not in action.scopes:
        return action.unsupported or "这个范围用不了"
    if scope == SELECTED and action.scopes != ALL_SCOPES and not selected_ids(page):
        return "先在字幕列表里选中字幕"
    if scope == INOUT and action.scopes != ALL_SCOPES and in_out_points(page) is None:
        return "需要先设入点和出点"
    if action.check is not None:
        try:
            return action.check(page, scope) or ""
        except Exception as exc:  # noqa: BLE001 - a row must never break the list
            return str(exc) or "暂时不能运行"
    return ""


def run_action(page, action: AiAction, scope: str) -> bool:
    """Run ``action`` through its existing handler and remember it; False when unavailable."""
    if availability(page, action, scope):
        return False
    remember(page, action, scope)
    action.run(page, scope)
    return True


RECENT_KEY = "studio/ai_palette/recent"


def _preferences():
    from PySide6.QtCore import QSettings
    return QSettings("2ByteASR", "2ByteASR")


def _recent_ids(page) -> list[str]:
    """This window's recent actions; the first call reads the last session's (QSettings, an
    interface preference, never the settings file or the project)."""
    ids = getattr(page, "_ai_recent_actions", None)
    if ids is None:
        try:
            stored = _preferences().value(RECENT_KEY, [])
        except Exception:  # noqa: BLE001
            stored = []
        stored = [stored] if isinstance(stored, str) else list(stored or [])
        ids = page._ai_recent_actions = [str(item) for item in stored if str(item) in BY_ID][:RECENT_LIMIT]
    return ids


def remember(page, action: AiAction, scope: str) -> None:
    recent = [item for item in _recent_ids(page) if item != action.id]
    page._ai_recent_actions = [action.id, *recent][:RECENT_LIMIT]
    page._ai_last_action = (action.title, scope_label(page, scope), time.strftime("%H:%M"))
    try:
        _preferences().setValue(RECENT_KEY, page._ai_recent_actions)
    except Exception:  # noqa: BLE001
        pass


def recent_actions(page) -> list[AiAction]:
    return [BY_ID[item] for item in _recent_ids(page) if item in BY_ID]


# ---------------------------------------------------------------- handlers (the old menu's)

def _click(page, name):
    button = getattr(page, name, None)
    if button is not None:
        button.click()


def _visual(page, mode):
    from .visual_context_ui import open_visual_panel
    open_visual_panel(page, mode)


def _proofread(page, _scope):
    page.glossary_proofread_requested.emit()


def _cleanup(page, scope):
    if scope == PROJECT:
        page._open_ai_cleanup()
        return
    from .studio_find_replace import AiCleanupDialog
    from .studio_text_tools import SCOPE_SELECTED
    dialog = AiCleanupDialog(page, page)
    index = dialog.ai_scope.findData(SCOPE_SELECTED)
    if index >= 0:
        dialog.ai_scope.setCurrentIndex(index)
    dialog.exec()


def _refine(page, scope):
    page.run_sentence_refine(whole_project=scope == PROJECT)


def _refine_check(page, _scope):
    worker = getattr(page, "_refine_worker", None)
    return "AI 断句正在进行" if worker is not None and worker.isRunning() else ""


def _lively(page, scope):
    from .lively_marks import run_lively_marks
    run_lively_marks(page, selected=scope == SELECTED)


def _translate(page, scope):
    if scope == PROJECT:
        page._open_translation_dialog(scope="all")
        return
    from .translation_actions import translate_selected
    translate_selected(page)


def _knowledge(page, _scope):
    from .knowledge_extract_ui import open_knowledge_extraction
    open_knowledge_extraction(page)


def _highlight_summary(page, _scope):
    from .highlight_summary_ui import open_highlight_summary
    open_highlight_summary(page)


def _story_drafts(page, _scope):
    from .story_drafts_ui import open_dialog
    open_dialog(page)


def _ai_cut(page, _scope):
    from .ai_cut_ui import open_ai_cut
    open_ai_cut(page)


def _smart_align(page, _scope):
    page._smart_align_selected()


def _reasr(page, scope):
    from .studio_reasr_batch import start, start_in_out
    if scope == INOUT:
        start_in_out(page)
    else:
        start(page, page.selected_cue_ids())


def _enhancement_reason(page):
    if not selected_ids(page):
        return "先选中字幕"
    from ..media.vocal_enhancement import assets_present
    return "" if assets_present() else "人声增强模型还没准备"


def _range_reason(page):
    from .studio_range_recognition import range_state
    problem, _points = range_state(page)
    return problem


def _current_reason(page):
    return "" if getattr(page, "selected_cue_id", None) else "先点选一条字幕"


def _reasr_variants(page) -> list[Variant]:
    from .studio_audio_setup import show as show_audio_setup
    from .studio_range_recognition import open_range_recognition
    from .studio_reasr_batch import start

    def button_reason(name):
        button = getattr(page, name, None)
        return _current_reason(page) or ("" if button is None or button.isEnabled() else "当前字幕不能重新识别")
    return [
        Variant("只重新识别当前这一条", "对当前字幕的这段声音重新识别一次",
                lambda: _click(page, "reasr_button"), lambda p: button_reason("reasr_button")),
        Variant("增强人声后重新识别", "只处理所选字幕的音频，生成待采用建议",
                lambda: start(page, page.selected_cue_ids(), voice_mode="prefer"), _enhancement_reason),
        Variant("自动选择音频后重新识别", "已确认的音乐占字幕一半以上时尝试增强，其余用原音",
                lambda: start(page, page.selected_cue_ids(), voice_mode="auto"), _enhancement_reason),
        Variant("重新识别当前说话人的字幕", "只读取该说话人未锁定、未确认的字幕",
                lambda: start(page, speaker=True), _current_reason),
        Variant("用新结果替换入点到出点这一段…", "只对这一段重新识别并替换字幕，可一步撤销",
                lambda: open_range_recognition(page), _range_reason),
        Variant("准备选用音频模型…", "下载并核验人声增强、歌词对齐或歌唱检测组件",
                lambda: show_audio_setup(page)),
    ]


def _lyrics(page, _scope):
    from .studio_lyrics_alignment import show
    show(page)


def _lyrics_check(page, _scope):
    points = in_out_points(page)
    return "" if points and points[1] - points[0] <= 30000 else "入点到出点要在 30 秒以内"


def _design(page, _scope):
    _click(page, "ai_optimize_button")


def _design_check(page, _scope):
    button = getattr(page, "ai_optimize_button", None)
    if not getattr(page, "selected_cue_id", None):
        return "先点选一条字幕"
    return "" if button is None or button.isEnabled() else "当前字幕不能设计"


TEXT_SCOPES = frozenset({PROJECT, SELECTED})

ACTIONS: tuple[AiAction, ...] = (
    AiAction("proofread", TEXT, "AI 校对", "按词库找错字和专有名词，勾选后应用", "fa5s.spell-check",
             frozenset({PROJECT}), _proofread, ("校对", "错字", "专有名词", "词库", "jiaodui"),
             unsupported="对整个工程运行"),
    AiAction("cleanup", TEXT, "AI 清理", "去掉口癖、重复字和多余标点，逐条确认", "fa5s.broom",
             TEXT_SCOPES, _cleanup, ("清理", "口癖", "口头禅", "标点", "qingli"),
             unsupported="对整个工程或选中的字幕运行"),
    AiAction("refine", TEXT, "AI 断句", "重新断成好读的句子，只改断点不改字", "fa5s.paragraph",
             TEXT_SCOPES, _refine, ("断句", "分句", "duanju"), check=_refine_check,
             unsupported="对整个工程或选中的字幕运行"),
    AiAction("lively", TEXT, "AI 生动标记", "加粗体、重点和删除线，不改文字", "fa5s.highlighter",
             TEXT_SCOPES, _lively, ("生动", "标记", "粗体", "重点", "markdown"),
             unsupported="对整个工程或选中的字幕运行"),
    AiAction("translate", TEXT, "翻译…", "生成译文，可切换原文 / 译文 / 双语", "fa5s.language",
             TEXT_SCOPES, _translate, ("翻译", "译文", "双语", "fanyi", "translate"),
             unsupported="对整个工程或选中的字幕运行"),
    # 2026-12-09: living knowledge base and the stream summary table.
    AiAction("knowledge", OTHER, "提炼到知识库…", "找出这次的新名称和梗，看改动后写进主播或游戏资料",
             "fa5s.book", frozenset({PROJECT}), _knowledge, ("知识库", "提炼", "梗", "主播", "zhishiku"),
             unsupported="对整个工程运行"),
    AiAction("highlight_summary", OTHER, "选片汇总表…", "整场分段写出起止、分类、话题、摘要和高能切点",
             "fa5s.table", frozenset({PROJECT}), _highlight_summary,
             ("选片", "汇总", "高能", "切片", "直播", "xuanpian"), unsupported="对整个工程运行"),
    AiAction("smart_align", TIME, "智能修轴", "按声音重新对齐起止时间，保留锁定和手动时间",
             "fa5s.wave-square", frozenset({SELECTED}), _smart_align, ("修轴", "对齐", "时间", "xiuzhou"),
             unsupported="先选中要修轴的字幕"),
    AiAction("reasr", TIME, "重新识别", "重新听这段声音，生成待采用建议", "fa5s.microphone",
             frozenset({SELECTED, INOUT}), _reasr, ("重识别", "重听", "识别", "asr", "chongxin"),
             variants=_reasr_variants, unsupported="选中字幕，或先设入点和出点"),
    AiAction("lyrics", TIME, "对齐歌词…", "检测歌唱、对齐歌词并新增独立轨道", "fa5s.music",
             frozenset({INOUT}), _lyrics, ("歌词", "唱歌", "lyrics", "geci"), check=_lyrics_check,
             unsupported="需要先设入点和出点"),
    AiAction("visual_ocr", PICTURE, "视频 OCR 扫字", "扫描画面文字，保留时间与缩略图", "fa5s.film",
             ALL_SCOPES, lambda page, _scope: _visual(page, "ocr"), ("ocr", "扫字", "画面文字")),
    AiAction("visual_nex", PICTURE, "画面语境纠错", "把关键帧发给 Nex-N2.6，查看改字建议", "fa5s.eye",
             ALL_SCOPES, lambda page, _scope: _visual(page, "nex"), ("纠错", "画面", "nex", "语境")),
    AiAction("visual_search", PICTURE, "按画面文字搜帧", "在本地索引里找字，双击跳到时间轴", "fa5s.search",
             ALL_SCOPES, lambda page, _scope: _visual(page, "search"), ("搜帧", "搜索画面", "找帧")),
    # 2026-12-13: 按配音和素材让文字 AI 写剪辑稿，预览后一步应用（ai_cut_ui）。
    AiAction("ai_cut", PICTURE, "AI 剪辑…", "按配音和素材写剪辑稿，看过再一步放到时间轴", "fa5s.cut",
             frozenset({PROJECT}), _ai_cut, ("剪辑", "粗剪", "配画面", "按配音剪", "jianji", "edit"),
             unsupported="对整个工程运行"),
    AiAction("story_drafts", PICTURE, "导演草案审阅台", "对比剪辑、锁定片段并交给外部导演续剪", "fa5s.film",
             frozenset({PROJECT}), _story_drafts, ("剪辑", "审片", "草案", "续剪", "Harness", "MCP", "story"),
             unsupported="对整个工程运行"),
    AiAction("design", PICTURE, "AI 字幕设计", "给当前字幕生成视觉与动效方案（工具面板 AI 页）", "fa5s.magic",
             ALL_SCOPES, _design, ("设计", "样式", "特效", "优化", "AI 优化"), check=_design_check),
)
if os.environ.get("TWOBYTEASR_ASR_NEXTGEN") == "1":
    from .director_agent_ui import director_entry
    ACTIONS += (director_entry(AiAction, PICTURE, PROJECT),)
BY_ID = {action.id: action for action in ACTIONS}
# What a row says under its name when the row is short: the sentence of the catalog stays in the row's tooltip.
SHORT = dict(
    proofread="找错字和专有名词", cleanup="去口癖和重复字", refine="断成好读的句子", lively="标出粗体和重点",
    translate="生成译文或双语", knowledge="新名称和梗存起来", highlight_summary="整场分段找高能",
    smart_align="按声音对齐起止", reasr="重新听这段声音", lyrics="歌词对到歌声上", visual_ocr="读出画面里的字",
    visual_nex="看着画面改错字", visual_search="按字找到那一帧", ai_cut="按配音和素材剪好", story_drafts="对比和锁定剪辑", design="做字幕样式和动效")


def grouped(actions=ACTIONS):
    return [(group, [action for action in actions if action.group == group]) for group in GROUPS]


def columns(actions=ACTIONS):
    """The groups side by side for the command box: three columns, 其他 under the shortest of them."""
    by = dict(grouped(actions))
    return [[(TEXT, by[TEXT])], [(TIME, by[TIME]), (OTHER, by[OTHER])], [(PICTURE, by[PICTURE])]]


def busy(page, action: AiAction) -> str:
    """What to say on the row of a job that is running now, '' otherwise."""
    if action.id == "refine":
        worker = getattr(page, "_refine_worker", None)
        return "正在断句…" if worker is not None and worker.isRunning() else ""
    if action.id == "reasr":
        task = getattr(page, "_reasr_task", None)
        return "正在重新识别…" if task is not None and getattr(task, "ended", 0) is None else ""
    return ""


def search(text: str, actions=ACTIONS) -> list[AiAction]:
    """Actions matching ``text`` (pinyin and aliases too), best first; all of them for ''."""
    from .local_asset_vault import match_score, normalized, search_keys
    query = normalized(text or "")
    if not query:
        return list(actions)
    ranked = []
    for order, action in enumerate(actions):
        keys = [search_keys(item) for item in (action.title, action.caption, *action.aliases) if item]
        score = max(match_score(query, key) for key in keys)
        if score >= 0:
            ranked.append((-score, order, action))
    return [action for *_rest, action in sorted(ranked, key=lambda row: row[:2])]


def status_lines(page) -> list[tuple[str, str, Callable | None]]:
    """(text, button label, callback) rows for the running or last job and missing models."""
    rows = []
    project = getattr(page, "project", None)
    worker = getattr(page, "_refine_worker", None)
    if worker is not None and worker.isRunning():
        # This row can still be visible until the panel's next refresh.
        task_id = getattr(getattr(page, "_refine_task", None), "task_id", None)

        def cancel_refine():
            if getattr(getattr(page, "_refine_task", None), "task_id", None) == task_id:
                page.cancel_sentence_refine()

        rows.append(("AI 断句进行中…", "取消", cancel_refine))
    elif project is not None:
        failed = False
        try:
            from ..subtitle_rules.segmentation_review import history_rows
            state = project.studio_state.get("ai_sentence_refine") or {}
            failed = bool(state.get("failed_cue_ids")) or any(
                status == "actionable" for _, _, status in history_rows(project))
        except Exception:  # noqa: BLE001
            failed = False
        if failed:
            rows.append(("有断句失败的范围", "重试",
                         lambda: page.run_sentence_refine(whole_project=False, retry_failed=True)))
    last = getattr(page, "_ai_last_action", None)
    if last and not rows:
        title, scope, clock = last
        rows.append((str(tr("上次：{title} · {scope} · {clock}", title=str(tr(title)), scope=scope, clock=clock)), "", None))
    if project is not None:
        try:
            from ..media.vocal_enhancement import assets_present
            missing = not assets_present()
        except Exception:  # noqa: BLE001
            missing = False
        if missing:
            from .studio_audio_setup import show as show_audio_setup
            rows.append(("人声增强模型还没准备", "准备", lambda: show_audio_setup(page)))
    return rows
