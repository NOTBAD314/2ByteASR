"""Live Studio bridge for FinishChecklistPanel (left tab), MicroUpgradePill,
and Speaker Manager cast memory (2026-11-25).

Connects UI actions directly to real undoable Studio commands:
  - Term fix -> ``BatchReplaceTextCommand`` (Ctrl+Z undoable) + glossary commit
  - Review jump -> ``page.select_cue(cue_id)`` + seek playhead
  - Save to plan -> ``SeriesStore.settle(...)``
  - Manual edit observer -> ``MicroUpgradeTracker`` -> ``page.micro_upgrade_pill``
"""
from __future__ import annotations

from twobyteasr.projects.document_read import read_records_only, root_of

from typing import Any

from PySide6.QtGui import QUndoCommand

from ..app.micro_upgrade import MicroUpgradeOffer, MicroUpgradeTracker
from ..projects.mission_plan import (
    MissionItem,
    MissionPlan,
    attach_to_project,
    build_mission_plan,
    load_from_project,
)
from ..projects.series_store import SeriesStore, has_saved_style, last_useful_series
from ..projects.studio_revisions import FrozenMap, thaw_json


def binding_id(project: Any) -> str:
    """The id of the scheme this project is bound to (``studio_state["series_binding"]``), or ''."""
    state = getattr(project, "studio_state", None) if project is not None else None
    binding = state.get("series_binding") if isinstance(state, dict) else None
    return str(binding.get("series_id") or "") if isinstance(binding, dict) else ""


def ensure_tracker(page: Any) -> MicroUpgradeTracker:
    tracker = getattr(page, "_micro_upgrade_tracker", None)
    if tracker is None:
        tracker = MicroUpgradeTracker()
        page._micro_upgrade_tracker = tracker
    return tracker


_MIGRATED_ROOTS: set[str] = set()


def ensure_series_migrated(store: SeriesStore) -> None:
    """Import old 兔白 recipes into schemes once (2026-12-09: never called).

    2026-12-10: home-page recognition profiles are no longer copied in; they are a different thing."""
    key = str(store.root)
    if key in _MIGRATED_ROOTS:
        return
    _MIGRATED_ROOTS.add(key)
    try:
        store.migrate_legacy_sources()
    except (OSError, ValueError, TypeError):
        _MIGRATED_ROOTS.discard(key)


def _legacy():
    import subtitle_core as legacy
    return legacy


def project_glossaries(page: Any) -> tuple[list[str], str]:
    """(glossary ids this episode uses, where they come from: project / global / none)."""
    project = getattr(page, "project", None)
    ids = list(dict.fromkeys(str(g).strip() for g in (getattr(project, "glossary_ids", None) or ()) if str(g).strip()))
    if ids:
        return ids, "project"
    window = page.window() if callable(getattr(page, "window", None)) else None
    getter = getattr(window, "_enabled_glossary_ids", None)
    if callable(getter):
        try:
            ids = list(dict.fromkeys(str(g).strip() for g in getter() if str(g).strip()))
        except Exception:  # noqa: BLE001
            ids = []
    return ids, ("global" if ids else "none")


def glossary_labels(ids) -> list[tuple[str, str]]:
    """(id, display name) for each glossary id; a missing one keeps its id as the name."""
    try:
        catalog = {str(row["id"]): str(row.get("name") or row["id"]) for row in _legacy().glossary_catalog()}
    except Exception:  # noqa: BLE001
        catalog = {}
    return [(gid, catalog.get(gid, gid)) for gid in ids]


def glossary_catalog_labels() -> list[tuple[str, str]]:
    try:
        return [(str(row["id"]), str(row.get("name") or row["id"])) for row in _legacy().glossary_catalog()]
    except Exception:  # noqa: BLE001
        return []


def term_target_glossary(page: Any) -> str:
    ids, _source = project_glossaries(page)
    return ids[0] if ids else ""


def _original_preset(cue):
    override = getattr(cue, "appearance_override", None)
    if isinstance(override, FrozenMap):
        override = thaw_json(override) if override.items else None
    layer = override.get("original") if isinstance(override, dict) else None
    if isinstance(layer, dict) and layer.get("preset_id"):
        return str(layer["preset_id"])
    for value in (getattr(cue, "base_preset_id", ""), getattr(cue, "style_id", "")):
        if value and value != "default":
            return str(value)
    return ""


def _most_used_preset(rows):
    from collections import Counter
    counts = Counter(key for row in rows if (key := _original_preset(row)))
    return counts.most_common(1)[0][0] if counts else ""


def _updated_preset(edit, previous):
    # Text edits keep the original preset and document order. If a preset
    # really changed, recount in order to preserve the first-in-document tie.
    for key in edit.splice_ids:
        if _original_preset(edit.parent.tree.get_by_id(key)) != _original_preset(edit.tree.get_by_id(key)):
            return _most_used_preset(edit.tree)
    return previous


def current_style_visual(project: Any) -> dict[str, Any]:
    """The style preset most of this episode's captions use, as a scheme's ``visual``."""
    root = root_of(project)
    preset = (_most_used_preset(read_records_only(project)) if root is None else
              root._carried('_finish_preset', lambda revision: _most_used_preset(revision.tree), _updated_preset))
    if not preset:
        return {}
    name = preset
    try:
        from ..caption_style.style_presets import StylePresetStore
        style = StylePresetStore().all().get(preset)
        name = str(getattr(style, "name", "") or preset)
    except Exception:  # noqa: BLE001
        pass
    return {"subtitle_style_preset": preset, "preset_name": name}


def _named_speakers(project: Any) -> list[dict[str, Any]]:
    rows = []
    for sp in getattr(project, "speakers", ()) or ():
        speaker_id = str(getattr(sp, "id", "") or "")
        name = str(getattr(sp, "name", "") or "").strip()
        if speaker_id in _IGNORED_SPEAKER_IDS or is_anonymous_speaker_name(name, speaker_id):
            continue
        rows.append({"name": name, "color": str(getattr(sp, "color", "") or ""),
                     "role": "host" if getattr(sp, "is_host", False) else ""})
    return rows


_KEEP = object()


def _project_setting_command(project: Any, text: str, before: tuple, after: tuple, changed: Any):
    """Undoable project-level edit: the scheme binding and this episode's glossaries.

    Goes through the editor's mutation commit, so the project is marked changed and autosaved."""
    class ProjectSettingCommand(QUndoCommand):
        def _apply(self, state: tuple) -> None:
            from ..projects.studio_runtime_state import DirtyDomain
            from ..timeline.studio_commands import _commit_mutation

            def mutate() -> None:
                if state[0] is None:
                    project.studio_state.pop("series_binding", None)
                else:
                    project.studio_state["series_binding"] = dict(state[0])
                project.glossary_ids = list(state[1])

            _commit_mutation(project, action_id=self.text(), dirty=DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE,
                             cue_ids=(), mutate=mutate, changed=changed, studio_state_keys=("series_binding",))

        def redo(self) -> None:
            self._apply(after)

        def undo(self) -> None:
            self._apply(before)

    return ProjectSettingCommand(text)


def _set_project_setting(page: Any, text: str, *, binding: Any = _KEEP, glossary_ids: Any = None) -> None:
    project = getattr(page, "project", None)
    if project is None:
        return
    if not isinstance(getattr(project, "studio_state", None), dict):
        project.studio_state = {}
    old_binding = project.studio_state.get("series_binding")
    before = (dict(old_binding) if isinstance(old_binding, dict) else None, list(getattr(project, "glossary_ids", ()) or ()))
    after = (before[0] if binding is _KEEP else (dict(binding) if binding else None),
             before[1] if glossary_ids is None else list(glossary_ids))
    if after == before:
        return
    command = _project_setting_command(project, text, before, after, getattr(page, "_changed", None))
    stack = getattr(page, "undo_stack", None)
    if stack is not None:
        stack.push(command)
    else:
        command.redo()


def _note_scheme(page: Any, rec: Any) -> None:
    """The project says which scheme it uses."""
    _set_project_setting(page, f"本片使用方案「{rec.name}」", binding={"series_id": rec.id, "series_name": rec.name})


def _bind(page: Any, rec: Any, store: SeriesStore | None = None) -> None:
    """Write the project's ``series_binding`` (undoable), then ``_after_bind``."""
    if getattr(page, "project", None) is None or rec is None:
        return
    _note_scheme(page, rec)
    _after_bind(page, rec, store)


def _after_bind(page: Any, rec: Any, store: SeriesStore | None = None) -> None:
    """Once the project is bound to ``rec``: remember it as last used, and (2026-12-10) the scheme
    remembers this episode (for 「这像是『X』的新一集」) and that question goes away."""
    if store is not None:
        store.set_last_selected(rec.id)
    from .series_folder_flow import hide_episode_prompt, note_episode
    try:
        note_episode(store or SeriesStore(), rec, page.project)
    except (OSError, ValueError):
        pass
    hide_episode_prompt(page)


def _status(page: Any, text: str) -> None:
    panel = getattr(page, "finish_checklist_panel", None)
    show = getattr(panel, "show_status", None)
    if callable(show):
        show(text)


def _harvest_dirty(page: Any) -> None:
    harvest = getattr(page, "_term_harvest", None)
    dirty = getattr(harvest, "dirty", None)
    if callable(dirty):
        dirty()


def write_term(page: Any, source: str, target: str, glossary_id: str, category: str = "其他") -> bool:
    """One way into a glossary for this panel (2026-12-09).

    A pending learning candidate for the same pair is accepted through
    ``GlossaryLearningStore.accept`` (so 「本片术语」 drops it too); a pair
    nobody learned is confirmed into the glossary directly."""
    if not source or not target or not glossary_id:
        return False
    store = getattr(page, "_learning_store", None)
    if store is not None:
        try:
            rows = store.load()["candidates"]
        except Exception:  # noqa: BLE001
            rows = []
        ids = [row["id"] for row in rows if row.get("status") == "pending"
               and row.get("scope", "original") == "original"
               and row.get("original_term") == source and row.get("corrected_term") == target
               and str(row.get("glossary_id") or glossary_id) == glossary_id]
        if ids:
            try:
                accepted = store.accept(ids, glossary_id, categories={identity: category for identity in ids})
            except (OSError, ValueError, TypeError):
                accepted = 0
            if accepted:
                _harvest_dirty(page)
                return True
    try:
        return bool(_legacy().confirm_learning_candidate(glossary_id, source, target, category=category,
                                                         origin="Studio 专名与方案（用户确认）"))
    except Exception:  # noqa: BLE001
        return False


def save_project_as_scheme(page: Any, name: str, *, store: SeriesStore | None = None):
    """Save this project as a scheme (glossaries in use, named speakers, the style preset), then bind it."""
    project = getattr(page, "project", None)
    if project is None:
        return None
    store = store or SeriesStore()
    name = str(name or "").strip() or scheme_name_hint(project)
    rec = store.find_by_name(name) or store.create(name)
    ids, _source = project_glossaries(page)
    items = store.compute_delta(rec.id, glossary_ids=ids, speakers=_named_speakers(project),
                                visual=current_style_visual(project))
    rec = store.settle(rec.id, items, episode_label=_project_title(project))
    _bind(page, rec, store)
    refresh_finish_checklist(page)
    counts = _scheme_counts(rec)
    _status(page, f"已存为「{rec.name}」：词库 {counts['glossary']} 本、人名 {counts['cast']} 位、"
                  f"样式 {counts['style']} 套，本片已绑定。")
    return rec


def scheme_name_hint(project: Any) -> str:
    """The project title without a video, audio or project file extension (「洛克王国 第1集.mp4」 → 「洛克王国 第1集」)."""
    from ..projects.series_guess import title_stem
    for candidate in (getattr(project, "name", ""), getattr(getattr(project, "media", None), "display_name", "")):
        clean = str(candidate or "").strip()
        if clean:
            return title_stem(clean)[:24]
    return _project_title(project)


def check_with_glossaries(page: Any) -> None:
    """「用这些词库检查本片」: make the shown glossaries this episode's own, then open 词库校对."""
    project = getattr(page, "project", None)
    ids, source = project_glossaries(page)
    if project is not None and source == "global" and ids:
        _set_project_setting(page, "本片使用已启用的词库", glossary_ids=ids)
    signal = getattr(page, "glossary_proofread_requested", None)
    if signal is not None:
        signal.emit()


def bind_scheme(page: Any, series_id: str, *, store: SeriesStore | None = None):
    """Choose an existing scheme for this project (nothing is applied until 「现在套用到本片」)."""
    store = store or SeriesStore()
    rec = store.get(series_id) if series_id else None
    if rec is None:
        return None
    _bind(page, rec, store)
    refresh_finish_checklist(page)
    _status(page, f"本片已选「{rec.name}」，点「现在套用到本片」套用。")
    return rec


def toggle_project_glossary(page: Any, glossary_id: str, enabled: bool) -> list[str]:
    """Add or remove one glossary from this episode's own list (``project.glossary_ids``)."""
    project = getattr(page, "project", None)
    if project is None or not glossary_id:
        return []
    current, source = project_glossaries(page)
    ids = list(current) if source != "none" else []
    if enabled and glossary_id not in ids:
        ids.append(glossary_id)
    if not enabled:
        ids = [gid for gid in ids if gid != glossary_id]
    _set_project_setting(page, "修改本片词库", glossary_ids=ids)
    refresh_finish_checklist(page)
    return ids


def _active_series(page: Any) -> tuple[SeriesStore, str, str]:
    store = SeriesStore()
    sid = binding_id(getattr(page, "project", None))
    rec = store.get(sid) if sid else None
    if rec is None:
        # 2026-11-30: an unbound project only borrows the last scheme when it holds something;
        # an empty one (often auto-named after another video) is not shown on unrelated projects.
        rec = last_useful_series(store)
    return (store, rec.id, rec.name) if rec is not None else (store, "", "")


def _series_is_borrowed(page: Any, series_id: str) -> bool:
    """True when the shown scheme is the last-used one, not one this project is bound to."""
    return bool(series_id) and binding_id(getattr(page, "project", None)) != series_id


def _project_review_issues(page: Any, limit: int = 30) -> list[dict[str, Any]]:
    project = getattr(page, "project", None)
    if project is None:
        return []
    try:
        from ..subtitle_rules.current_issues import published_issue_view
        view = published_issue_view(project)
    except Exception:  # noqa: BLE001
        return []
    if view is None:
        return []
    root = root_of(project)
    cue_of = root.tree.get_by_id if root is not None else {c.id: c for c in read_records_only(project)}.get
    out: list[dict[str, Any]] = []
    for rec in getattr(view, "records", ()):
        if getattr(rec, "disposition", "") != "actionable":
            continue
        if getattr(rec, "level", "") not in {"high", "suggested"}:
            continue
        cid = str(getattr(rec, "cue_id", "") or "")
        cue = cue_of(cid)
        title = str(getattr(cue, "text", "") or getattr(rec, "summary", "") or cid)[:48]
        reason = str(getattr(rec, "reason", "") or getattr(rec, "category", "") or "建议听一下确认")
        out.append({"cue_id": cid, "title": title, "reason": reason, "kind": str(getattr(rec, "category", "issue"))})
        if len(out) >= limit:
            break
    return out


def _update_tab_chrome(page: Any, plan: MissionPlan | None) -> None:
    tabs = getattr(page, "source_tabs", None)
    panel = getattr(page, "finish_checklist_panel", None)
    if tabs is None or panel is None:
        return
    idx = tabs.indexOf(panel)
    if idx < 0:
        return
    label = plan.tab_badge_label() if plan is not None else "专名与方案"
    tabs.setTabText(idx, label)
    pending = plan.total_pending() if plan is not None else 0
    desired = "true" if pending > 0 else "false"
    if tabs.property("finishPending") != desired:
        tabs.setProperty("finishPending", desired)
        try:
            tabs.style().unpolish(tabs)
            tabs.style().polish(tabs)
            tabs.tabBar().style().unpolish(tabs.tabBar())
            tabs.tabBar().style().polish(tabs.tabBar())
        except Exception:  # noqa: BLE001
            pass
    try:
        from PySide6.QtGui import QColor
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        tabs.tabBar().setTabTextColor(idx, QColor(t.accent_text if pending > 0 else t.text_secondary))
    except Exception:  # noqa: BLE001
        pass


def _scheme_counts(rec: Any) -> dict[str, int]:
    """What a scheme holds, for ``save_project_as_scheme``'s message: term libraries, cast, style."""
    if rec is None:
        return {"glossary": 0, "cast": 0, "style": 0}
    return {
        "glossary": len(getattr(rec, "glossary_ids", ()) or ()),
        "cast": len(getattr(rec, "cast", ()) or ()),
        "style": 1 if has_saved_style(getattr(rec, "visual", None)) else 0,
    }


class SchemeCommand(QUndoCommand):
    """All a scheme does to the open project, as one step the writer decides about."""

    def __init__(self, project: Any, text: str, also: Any, shown: Any):
        super().__init__(text)
        self.project, self.also, self.shown, self.outcome = project, also, shown, {}

    def redo(self) -> None:
        self.outcome["receipt"] = self.also(self.project)

    def on_screen(self) -> Any:
        shown = self.shown
        return lambda _undone: shown()


def run_scheme(page: Any, rec: Any, *, config: Any = None, store: SeriesStore | None = None) -> Any:
    """Run a scheme on the open project. Names, styles, words and the note of the scheme are one step of the history."""
    from ..projects.auto_pipeline import run_auto_pipeline
    from ..projects.unified_document import attached

    def run(project: Any) -> Any:
        return run_auto_pipeline(project, rec, config=config, store=store)
    if attached(page.project) is None:
        return run(page.project)            # without a writer it never was a step
    def shown() -> None:
        changed = getattr(page, "_speaker_structure_changed", None)
        if callable(changed):
            changed()
    command = SchemeCommand(page.project, f"套用方案「{rec.name}」", run, shown)
    page.undo_stack.push(command)
    return command.outcome.get("receipt")


def run_scheme_now(page: Any) -> str:
    """「现在套用到本片」 on the scheme card: run the scheme's lit parts on this episode once."""
    from ..projects.auto_pipeline import AutoPipelineConfig

    store, series_id, _name = _active_series(page)
    project = getattr(page, "project", None)
    rec = store.get(series_id) if series_id else None
    if project is None or rec is None:
        return ""
    cfg = AutoPipelineConfig.from_dict(rec.pipeline)
    try:
        receipt = run_scheme(page, rec, config=cfg, store=store)
    except (RuntimeError, ValueError) as exc:
        _status(page, str(exc))
        return ""
    if receipt is None:
        return ""
    _bind(page, rec, store)
    changed = getattr(page, "_speaker_structure_changed", None) or getattr(page, "_changed", None)
    if callable(changed):
        changed()
    page._scheme_receipt = scheme_receipt_rows(receipt, project)
    refresh_finish_checklist(page)
    reveal = getattr(getattr(page, "finish_checklist_panel", None), "reveal_receipt", None)
    if callable(reveal):
        reveal()
    summary = receipt.one_line_summary()
    _status(page, f"已按「{rec.name}」套用：{summary}")
    return summary


def scheme_receipt_rows(receipt: Any, project: Any) -> dict[str, Any]:
    """What 「现在套用到本片」 actually did, for the panel (stage lines + replaceable words)."""
    lines, hits = [], {}
    titles = {"glossary": "词库", "speakers": "人名", "style": "样式"}
    for stage in getattr(receipt, "stages", ()):
        if stage.status == "skipped":
            continue
        lines.append(f"{titles.get(stage.stage, stage.title)}：{stage.summary}")
        for hit in (stage.details or {}).get("hits", ()):
            key = (str(hit.get("source") or ""), str(hit.get("target") or ""))
            if key[0] and key[1] and key[0] != key[1]:
                hits[key] = hits.get(key, 0) + 1
    if any(getattr(stage, "stage", "") == "glossary" for stage in getattr(receipt, "stages", ())):
        names = [name for _gid, name in glossary_labels(getattr(project, "glossary_ids", ()) or ())]
        if names:
            lines.insert(0, "本片词库：" + "、".join(names[:4]) + ("…" if len(names) > 4 else ""))
    texts = [str(getattr(cue, "text", "") or "") for cue in read_records_only(project)]
    rows = [{"from": source, "to": target, "count": sum(text.count(source) for text in texts)}
            for (source, target) in hits]
    return {"lines": lines, "hits": [row for row in rows if row["count"] > 0][:12]}


def locked_note(page: Any, source: str) -> str:
    """What :func:`_replace_everywhere` left alone, or '' when no locked caption has ``source``."""
    from ..i18n import tr
    from .studio_text_tools import cue_locked, locked_caption_ids
    project = getattr(page, "project", None)
    if project is None or not source:
        return ""
    locks = locked_caption_ids(project, getattr(page, "timeline", None))
    count = sum(cue.text.count(source) for cue in read_records_only(project)
                if source in (cue.text or "") and cue_locked(cue, locks))
    return tr("锁定的字幕里还有 {count} 处「{word}」，没有改。", count=count, word=source) if count else ""


def apply_glossary_hit(page: Any, source: str, target: str) -> int:
    """Replace one glossary suggestion everywhere in this episode (undoable; the glossary already has it)."""
    hits = _replace_everywhere(page, source, target)
    receipt = getattr(page, "_scheme_receipt", None)
    if isinstance(receipt, dict):
        receipt["hits"] = [row for row in receipt.get("hits", ()) if (row["from"], row["to"]) != (source, target)]
    refresh_finish_checklist(page)
    skipped = locked_note(page, source)
    text = f"已把「{source}」改成「{target}」，共 {hits} 处，可 Ctrl+Z 撤回。" if hits else ""
    _status(page, (text + skipped) or f"本片已经没有「{source}」了。")
    return hits


def refresh_finish_checklist(page: Any) -> MissionPlan | None:
    """Rebuild ``收尾清单`` from live project learned pairs, review issues, and series delta."""
    timer = getattr(page, '_finish_edit_timer', None)
    if timer is not None:
        timer.stop()
        page._finish_edit_owner = None
    panel = getattr(page, "finish_checklist_panel", None)
    project = getattr(page, "project", None)
    if panel is None or project is None:
        _update_tab_chrome(page, None)
        return None
    if getattr(page, "_finish_panel_owner", None) is not project:
        # Another project is open: the last status line and apply receipt belonged to the old one.
        page._finish_panel_owner = project
        page._scheme_receipt = None
        _status(page, "")
        from .series_folder_flow import project_opened
        project_opened(page)

    try:
        from ..app.bunny_subtitle_tools import learned_pairs
        from ..glossary.glossary_learning import dirty_term_pair
        pairs = [r for r in learned_pairs(page, limit=12, settled=False) if int(r.get("left", 0)) > 0
                 and not dirty_term_pair(r["source"], r["target"])]
    except Exception:  # noqa: BLE001
        pairs = []

    issues = _project_review_issues(page)
    store, series_id, series_name = _active_series(page)
    ensure_series_migrated(store)
    glossary_ids, glossary_source = project_glossaries(page)
    # 2026-12-09: an unbound project is diffed against an empty scheme, so the
    # save card (and 「收进方案卡」) exists before the first scheme does.
    visual = current_style_visual(project)
    save_items: list[dict[str, Any]] = store.compute_delta(
        series_id,
        glossary_ids=glossary_ids,
        speakers=_named_speakers(project),
        visual=visual,
        pending_terms=[{"from": r["source"], "to": r["target"]} for r in pairs],
    )
    names = dict(glossary_labels([item["payload"]["glossary_id"] for item in save_items
                                  if item.get("kind") == "glossary_link"]))
    for item in save_items:
        if item.get("kind") == "glossary_link":
            item["label"] = f"下次自动启用词库「{names.get(item['payload']['glossary_id'], item['payload']['glossary_id'])}」"

    from ..projects.auto_pipeline import AutoPipelineConfig
    rec = store.get(series_id) if series_id else None
    pipe_cfg = AutoPipelineConfig.from_dict(rec.pipeline) if rec is not None else AutoPipelineConfig()
    prev = load_from_project(project)
    plan = build_mission_plan(
        term_candidates=pairs,
        review_issues=issues,
        series_id=series_id,
        series_name=series_name,
        series_delta_count=len(save_items),
        previous_state=prev.to_state_dict() if prev is not None else None,
    )
    from ..projects.unified_document import attached
    if attached(project) is None:
        attach_to_project(project, plan)
    else:
        # A background refresh is not a user action. Keep this display
        # projection private until the user changes a checklist item.
        page._displayed_mission = (id(project), plan)
    target = term_target_glossary(page)
    harvest = getattr(getattr(page, "_term_harvest", None), "result", None)
    borrowed = _series_is_borrowed(page, series_id)
    from . import series_folder_flow as folder
    # 2026-12-10: untouched copies of recognition profiles are not offered; the shown one stays.
    schemes = [(item.id, item.name) for item in folder.offered_schemes(store, series_id)]
    if rec is not None and not borrowed:
        scheme_view, create_view = folder.scheme_view(page, rec, schemes=schemes), None
    else:
        # The borrowed last-used scheme is offered first, as a chip on 「给这个系列建一份方案」.
        offered = sorted(schemes, key=lambda row: row[0] != series_id)
        scheme_view, create_view = None, folder.create_view(page, schemes=offered, borrowed=series_id, visual=visual)
    panel.set_plan(plan, save_items=save_items, pipeline_config=pipe_cfg, scheme_borrowed=borrowed,
                   glossaries=glossary_labels(glossary_ids), glossary_source=glossary_source,
                   term_target=(glossary_labels([target])[0][1] if target else ""),
                   harvest_cards=tuple(getattr(harvest, "cards", ()) or ()),
                   schemes=schemes, scheme_view=scheme_view, create_view=create_view,
                   new_terms=sorted(folder.new_terms(page)),
                   receipt=getattr(page, "_scheme_receipt", None) if series_id else None)
    _update_tab_chrome(page, plan)
    return plan


def replace_all_and_add_term(page: Any, source: str, target: str, *, glossary_id: str | None = None) -> int:
    """Undoably replace all occurrences of ``source`` -> ``target``, then write the pair into
    ``glossary_id`` (default: the first glossary this episode uses) through ``write_term``.
    With no glossary in use only this episode changes."""
    hits = _replace_everywhere(page, source, target)
    destination = term_target_glossary(page) if glossary_id is None else str(glossary_id or "")
    written = bool(destination) and write_term(page, source, target, destination, "本片纠错")
    page_state = getattr(page, "__dict__", None)
    if isinstance(page_state, dict):
        page._last_term_write = (destination, written)
    try:
        from ..app import newbie_tasks
        newbie_tasks.mark("add_term")
    except Exception:  # noqa: BLE001
        pass
    return hits


def _replace_everywhere(page: Any, source: str, target: str) -> int:
    project = getattr(page, "project", None)
    if project is None or not source or not target or source == target:
        return 0

    from .translation_actions import locked_captions
    values: dict[str, str] = {}
    from .studio_text_tools import locked_caption_ids
    hits = 0
    locked = locked_captions(page, project, layer='original') | locked_caption_ids(project, getattr(page, 'timeline', None))
    for cue in read_records_only(project):
        if source in (cue.text or "") and cue.id not in locked:
            new_text = cue.text.replace(source, target)
            if new_text.strip():
                values[cue.id] = new_text
                hits += cue.text.count(source)

    if values:
        from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin
        undo_stack = getattr(page, "undo_stack", None)
        changed_cb = getattr(page, "_changed", None) or (lambda: None)
        cmd = BatchReplaceTextCommand(
            project, values, needle=source, changed=changed_cb, origin=MutationOrigin.USER_EDIT
        )
        if undo_stack is not None:
            undo_stack.push(cmd)
        else:
            cmd.redo()
    return hits


def _record_checklist_action(page, project, plan, item):
    import copy
    from ..projects.unified_document import attached
    if attached(project) is None:
        if plan is not None:
            plan.mark_item_done(item.id, True)
            attach_to_project(project, plan)
        return
    identity,shown=getattr(page,'_displayed_mission',(None,None))
    if identity==id(project):
        plan=copy.deepcopy(shown)
    if plan is not None and plan.mark_item_done(item.id, True):
        from .project_defaults import submit_defaults
        submit_defaults(page,{'mission_plan':plan.to_state_dict()},'更新收尾清单')


def handle_checklist_action(page: Any, action_kind: str, item: MissionItem) -> None:
    project = getattr(page, "project", None)
    if project is None:
        return
    plan = load_from_project(project)
    if action_kind == "skip":
        _record_checklist_action(page,project,plan,item)
        refresh_finish_checklist(page)
        return

    if item.station == "terms":
        src = str(item.payload.get("from") or "")
        dst = str(item.payload.get("to") or "")
        hits = replace_all_and_add_term(page, src, dst)
        _record_checklist_action(page,project,plan,item)
        refresh_finish_checklist(page)
        destination, written = getattr(page, "_last_term_write", ("", False))
        name = glossary_labels([destination])[0][1] if destination else ""
        _status(page, f"已改 {hits} 处，并加入「{name}」。" if written else
                (f"已改 {hits} 处；没能写进「{name}」，词条仍在「本片术语」里。" if name
                 else f"已改 {hits} 处（本片没有启用词库，只改了本片）。"))
    elif item.station == "review":
        cid = item.cue_ids[0] if item.cue_ids else ""
        if cid and hasattr(page, "select_cue"):
            page.select_cue(cid)
            cue = next((c for c in project.cues if c.id == cid), None)
            if cue is not None and hasattr(page, "_seek"):
                page._seek(cue.start_ms / 1000.0)


def _project_title(project: Any) -> str:
    if project is None:
        return "我的常用方案"
    for candidate in (
        getattr(project, "name", ""),
        getattr(getattr(project, "media", None), "display_name", ""),
    ):
        clean = str(candidate or "").strip()
        if clean:
            return clean[:24]
    return "我的常用方案"


def handle_save_to_plan(page: Any, selected_items: list[dict[str, Any]]) -> None:
    store, series_id, _name = _active_series(page)
    project = getattr(page, "project", None)
    if not series_id:
        base_name = _project_title(project)
        rec = store.find_by_name(base_name) or store.create(base_name)
        series_id = rec.id
    rec = store.settle(series_id, selected_items, episode_label=_project_title(project),
                       add_term=lambda glossary, source, target, category:
                       write_term(page, source, target, glossary, category))
    _bind(page, rec, store)
    refresh_finish_checklist(page)
    report = getattr(store, "last_settle_report", {}) or {}
    skipped = report.get("skipped") or []
    message = f"已收进「{rec.name}」，本片已绑定这个方案。"
    if skipped:
        message += f" {len(skipped)} 个词没写进词库（{skipped[0][2]}）。"
    _status(page, message)


def on_manual_text_edited(page: Any, old_text: str, new_text: str) -> MicroUpgradeOffer | None:
    """Called after a manual Studio text edit; checks local friction detectors & shows pill."""
    pill = getattr(page, "micro_upgrade_pill", None)
    if pill is None:
        return None
    tracker = ensure_tracker(page)

    offer = tracker.note_text_diff(old_text, new_text)
    if offer is None:
        try:
            from ..app.bunny_subtitle_tools import learned_pairs
            pairs = learned_pairs(page, limit=6, settled=False)
            offer = tracker.check_repeated_typo(pairs)
        except Exception:  # noqa: BLE001
            offer = None

    if offer is not None:
        pill.show_offer(offer)
    panel = getattr(page, 'finish_checklist_panel', None)
    if panel is None or panel.isVisible():
        refresh_finish_checklist(page)
    else:
        # Multiple evidence replies can land in the same GUI turn. Track
        # every edit above, but derive the hidden checklist only once. The
        # tab's currentChanged hook refreshes immediately if opened sooner.
        from PySide6.QtCore import QTimer
        timer = getattr(page, '_finish_edit_timer', None)
        if timer is None:
            timer = page._finish_edit_timer = QTimer(panel)
            timer.setSingleShot(True)
            def flush():
                owner, page._finish_edit_owner = page._finish_edit_owner, None
                if (owner is not None and page.project is owner
                        and not getattr(page, '_close_requested', False)):
                    refresh_finish_checklist(page)
            timer.timeout.connect(flush)
        page._finish_edit_owner = page.project
        timer.start(180)
    return offer


def handle_micro_upgrade_action(page: Any, offer: MicroUpgradeOffer) -> None:
    tracker = ensure_tracker(page)
    tracker.record_accepted(offer.kind)
    if offer.kind == "repeated_typo":
        replace_all_and_add_term(
            page,
            str(offer.payload.get("source") or ""),
            str(offer.payload.get("target") or ""),
        )
        refresh_finish_checklist(page)
    elif offer.kind == "manual_review":
        if hasattr(page, "_set_review_mode"):
            page._set_review_mode(True)


_IGNORED_SPEAKER_IDS = frozenset({"GAME_BACKGROUND", "SUBTITLES"})


def is_anonymous_speaker_name(name: str, speaker_id: str = "") -> bool:
    """Return True when ``name`` looks like an unnamed machine label (S00 / SPEAKER_01 / 说话人 1)."""
    clean = str(name or "").strip()
    if not clean:
        return True
    if speaker_id and clean == speaker_id and clean.upper().startswith(("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "SPEAKER_", "R00", "API_", "LOCAL_")):
        return True
    up = clean.upper()
    if up.startswith(("SPEAKER_", "R00", "API_", "LOCAL_")):
        return True
    if len(up) >= 2 and up[0] == "S" and up[1:].isdigit():
        return True
    if clean.startswith("说话人") and clean[3:].strip().isdigit():
        return True
    return False


def remember_project_speakers(
    page: Any,
    *,
    store: SeriesStore | None = None,
    series_id: str = "",
) -> tuple[str, list[str]]:
    """Save named speakers (name, color, host role) from current project into a saved scheme."""
    project = getattr(page, "project", None)
    if project is None:
        return "", []
    if store is None:
        store, active_id, _active_name = _active_series(page)
        series_id = series_id or active_id
    rec = store.get(series_id) if series_id else None
    if rec is None:
        base_name = _project_title(project)
        rec = store.find_by_name(base_name) or store.create(base_name)
    store.set_last_selected(rec.id)

    items: list[dict[str, Any]] = []
    saved_names: list[str] = []
    known = {m.name.casefold(): m for m in rec.cast}
    for sp in getattr(project, "speakers", ()):
        if getattr(sp, "id", "") in _IGNORED_SPEAKER_IDS:
            continue
        name = str(getattr(sp, "name", "") or "").strip()
        if is_anonymous_speaker_name(name, str(getattr(sp, "id", "") or "")):
            continue
        color = str(getattr(sp, "color", "") or "").strip()
        role = "host" if getattr(sp, "is_host", False) else ""
        existing = known.get(name.casefold())
        if existing is None:
            items.append({
                "kind": "cast_add",
                "checked": True,
                "payload": {"name": name, "color": color, "role": role},
            })
            saved_names.append(name)
        elif color and color != existing.color:
            items.append({
                "kind": "cast_update",
                "checked": True,
                "payload": {"cast_id": existing.cast_id, "color": color},
            })
            saved_names.append(name)
        else:
            saved_names.append(name)

    if items:
        store.settle(rec.id, items, episode_label=_project_title(project))
    _note_scheme(page, rec)
    refresh_finish_checklist(page)
    return rec.name, saved_names


def apply_series_cast_to_project(
    page: Any,
    series_id: str,
    *,
    selected_ids: tuple[str, ...] | list[str] = (),
    store: SeriesStore | None = None,
) -> tuple[list[tuple[str, str]], str]:
    """Undoably apply saved speaker names & colors onto anonymous (or selected) speakers."""
    import copy as _copy

    project = getattr(page, "project", None)
    if project is None:
        return [], "当前没有打开工程"
    store = store or SeriesStore()
    rec = store.get(series_id)
    if rec is None or not rec.cast:
        return [], "这个常用方案里还没有记住说话人"

    cue_counts: dict[str, int] = {}
    for cue in getattr(project, "cues", ()):
        cue_counts[cue.speaker_id] = cue_counts.get(cue.speaker_id, 0) + 1

    selected_set = {str(s) for s in selected_ids if str(s) and str(s) not in _IGNORED_SPEAKER_IDS}
    present = [sp for sp in getattr(project, "speakers", ()) if sp.id not in _IGNORED_SPEAKER_IDS]
    already_used_names = {
        str(sp.name or "").strip().casefold()
        for sp in present
        if not is_anonymous_speaker_name(str(sp.name or ""), sp.id) and sp.id not in selected_set
    }
    available_cast = [m for m in rec.cast if m.name.casefold() not in already_used_names]
    if not available_cast:
        return [], f"「{rec.name}」记住的说话人名字已经全部在工程里了"

    if selected_set:
        targets = [sp for sp in present if sp.id in selected_set]
    else:
        targets = [sp for sp in present if is_anonymous_speaker_name(str(sp.name or ""), sp.id)]
    targets.sort(key=lambda sp: cue_counts.get(sp.id, 0), reverse=True)
    if not targets:
        return [], "当前所有说话人都已命名；若想替换名字，请先选中要改的说话人再点套用"

    speakers_copy = _copy.deepcopy(project.speakers)
    by_id = {sp.id: sp for sp in speakers_copy}
    applied: list[tuple[str, str]] = []
    for sp, member in zip(targets, available_cast):
        target_sp = by_id.get(sp.id)
        if target_sp is None:
            continue
        target_sp.name = member.name
        if member.color:
            target_sp.color = member.color
        applied.append((sp.id, member.name))

    if not applied:
        return [], "没有可套用的说话人"

    from ..timeline.studio_commands import SpeakerStateCommand
    changed_cb = getattr(page, "_speaker_structure_changed", None) or getattr(page, "_changed", None) or (lambda: None)
    cmd = SpeakerStateCommand(project, speakers_copy, None, "套用常用说话人", changed_cb)
    undo_stack = getattr(page, "undo_stack", None)
    if undo_stack is not None:
        from .rehearsal import one_step
        with one_step(undo_stack, project, "套用常用说话人") as step:
            step.push(cmd)
            _note_scheme(page, rec)
    else:
        cmd.redo()
        _note_scheme(page, rec)
    store.set_last_selected(rec.id)
    refresh_finish_checklist(page)
    names_str = "、".join(name for _, name in applied[:4]) + ("…" if len(applied) > 4 else "")
    return applied, f"已从「{rec.name}」套用 {len(applied)} 位说话人（{names_str}），可按 Ctrl+Z 撤销。"


def handle_pipeline_quick_toggle(page: Any, cfg: Any) -> None:
    """The folder card's 「新片自动套用」 switch: save the auto-pipeline settings to the active scheme."""
    store, series_id, _name = _active_series(page)
    project = getattr(page, "project", None)
    rec = store.get(series_id) if series_id else None
    if rec is None:
        base_name = _project_title(project)
        rec = store.find_by_name(base_name) or store.create(base_name)
    rec.pipeline = cfg.to_dict()
    store.save(rec)
    store.set_last_selected(rec.id)
    _note_scheme(page, rec)
    refresh_finish_checklist(page)


def open_auto_pipeline_dialog(page: Any) -> None:
    """Open the 3-switch auto-pipeline dialog bound to the active scheme & project."""
    from ..projects.auto_pipeline import AutoPipelineConfig
    from .auto_pipeline_ui import AutoPipelineDialog

    store, series_id, series_name = _active_series(page)
    project = getattr(page, "project", None)
    rec = store.get(series_id) if series_id else None
    if rec is None:
        base_name = _project_title(project)
        rec = store.find_by_name(base_name) or store.create(base_name)
        series_id, series_name = rec.id, rec.name

    def _save_cfg(cfg: AutoPipelineConfig) -> str:
        latest = store.get(series_id)
        if latest is None:
            return "常用方案不存在"
        latest.pipeline = cfg.to_dict()
        store.save(latest)
        store.set_last_selected(latest.id)
        refresh_finish_checklist(page)
        return f"✓ 已保存到「{latest.name}」"

    def _run_now(cfg: AutoPipelineConfig) -> str:
        if project is None:
            return "请先打开一个工程"
        latest = store.get(series_id)
        if latest is None:
            return "常用方案不存在"
        latest.pipeline = cfg.to_dict()
        store.save(latest)
        store.set_last_selected(latest.id)
        try:
            receipt = run_scheme(page, latest, config=cfg, store=store)
        except (RuntimeError, ValueError) as exc:
            return str(exc)
        if receipt is None:
            return "没有套用"
        changed = getattr(page, "_speaker_structure_changed", None) or getattr(page, "_changed", None)
        if callable(changed):
            changed()
        refresh_finish_checklist(page)
        return f"✓ 已完成：{receipt.one_line_summary()}"

    dlg = AutoPipelineDialog(
        scheme_name=series_name or rec.name,
        config=AutoPipelineConfig.from_dict(rec.pipeline),
        on_save=_save_cfg,
        on_run_now=_run_now if project is not None else None,
        parent=page if hasattr(page, "window") else None,
    )
    dlg.exec()


def _open_glossary_library(page: Any) -> None:
    window = page.window() if callable(getattr(page, "window", None)) else None
    manage = getattr(window, "_manage_terms", None)
    if callable(manage):
        manage()
    else:
        _status(page, "从主页「术语库」管理词库。")


def install_studio_finish_wiring(page: Any) -> None:
    """Connect ``FinishChecklistPanel`` & ``MicroUpgradePill`` signals cleanly once."""
    panel = getattr(page, "finish_checklist_panel", None)
    tabs = getattr(page, "source_tabs", None)
    if panel is not None:
        panel.item_action_requested.connect(lambda kind, it: handle_checklist_action(page, kind, it))
        panel.save_to_plan_requested.connect(lambda rows: handle_save_to_plan(page, rows))

        def _jump_to_subtitle_review() -> None:
            if tabs is not None:
                tabs.setCurrentIndex(0)
            if hasattr(page, "_set_review_mode"):
                page._set_review_mode(True)

        panel.open_review_requested.connect(_jump_to_subtitle_review)
        panel.open_proofread_requested.connect(
            lambda: page.glossary_proofread_requested.emit() if hasattr(page, "glossary_proofread_requested") else None
        )
        panel.open_pipeline_config_requested.connect(lambda: open_auto_pipeline_dialog(page))
        panel.pipeline_config_changed.connect(lambda cfg: handle_pipeline_quick_toggle(page, cfg))
        panel.apply_now_requested.connect(lambda: run_scheme_now(page))
        from . import series_folder_flow as folder
        panel.glossary_catalog_provider = glossary_catalog_labels
        panel.check_with_glossary_requested.connect(lambda: check_with_glossaries(page))
        panel.bind_scheme_requested.connect(lambda series_id: bind_scheme(page, series_id))
        panel.glossary_toggle_requested.connect(lambda gid, on: toggle_project_glossary(page, gid, on))
        panel.apply_hit_requested.connect(lambda source, target: apply_glossary_hit(page, source, target))
        panel.open_harvest_requested.connect(lambda: folder.open_harvest(page))
        panel.manage_glossaries_requested.connect(lambda: _open_glossary_library(page))
        folder.install_panel_wiring(page, panel)
    if tabs is not None and panel is not None:
        tabs.currentChanged.connect(
            lambda idx: refresh_finish_checklist(page) if tabs.widget(idx) is panel else None
        )
    pill = getattr(page, "micro_upgrade_pill", None)
    if pill is not None:
        pill.action_clicked.connect(lambda offer: handle_micro_upgrade_action(page, offer))
        pill.dismissed.connect(lambda kind: ensure_tracker(page).record_dismissed(kind))


__all__ = [
    "apply_glossary_hit",
    "bind_scheme",
    "binding_id",
    "check_with_glossaries",
    "current_style_visual",
    "ensure_series_migrated",
    "glossary_labels",
    "project_glossaries",
    "scheme_name_hint",
    "save_project_as_scheme",
    "scheme_receipt_rows",
    "toggle_project_glossary",
    "write_term",
    "apply_series_cast_to_project",
    "ensure_tracker",
    "handle_checklist_action",
    "handle_micro_upgrade_action",
    "handle_pipeline_quick_toggle",
    "handle_save_to_plan",
    "install_studio_finish_wiring",
    "run_scheme_now",
    "is_anonymous_speaker_name",
    "on_manual_text_edited",
    "open_auto_pipeline_dialog",
    "refresh_finish_checklist",
    "remember_project_speakers",
    "replace_all_and_add_term",
]
