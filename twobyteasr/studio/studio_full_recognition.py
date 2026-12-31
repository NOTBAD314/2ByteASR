"""Apply a full recognition to the saved and live document independently."""
from copy import copy, deepcopy

from ..i18n import tr
from ..projects.studio_runtime_state import DirtyDomain
from ..recognition.recognition_input import _FULL_RESULT_CAPTION_METADATA
from ..recognition.recognition_result import verify_result_reference
from ..timeline.studio_commands import MutationOrigin, ReplaceCuesCommand
from .studio_range_recognition import _note


_STATE = ("caption_timeline", "speaker_track_order", "speaker_roles", "subtitle_track_visibility",
          "speaker_audio_sources", "recognition_audio_streams")
_FIELDS = ("speakers", "asr_evidence", "report_path", "original_outputs")


def _capture(project, keys):
    return deepcopy((
        {name: getattr(project, name) for name in _FIELDS},
        {k: project.studio_state[k] for k in _STATE if k in project.studio_state},
        {k: project.generation_metadata[k] for k in keys if k in project.generation_metadata},
    ))


def _restore(project, keys, data):
    fields, studio, meta = deepcopy(data)
    for name, value in fields.items():
        setattr(project, name, value)
    for target, subset, names in ((project.studio_state, studio, _STATE),
                                  (project.generation_metadata, meta, keys)):
        for name in names:
            target.pop(name, None)
        target.update(subset)


def _fit_sequence(result, target):
    """Project task time onto the target document, without editing it.

    A saved file and its dirty window can have different clocks. Legacy
    source-domain documents project at read time and must not be shifted twice.
    """
    from ..recognition.recognition_input import project_recognized_cues
    from ..timeline.studio_caption_timeline import independent_captions, sync_caption_interval_words
    from ..timeline.studio_edit_sequence import caption_projection_sequence

    if not independent_captions(target):
        return result, False
    previous = result.generation_metadata["timeline_recognition"]["sequence"]["segments"]
    active = caption_projection_sequence(target).segments
    fields = ("id", "source_path", "source_in_ms", "source_out_ms", "timeline_in_ms", "timeline_out_ms")
    if [tuple(getattr(s, k) for k in fields) for s in active] == [tuple(s[k] for k in fields) for s in previous]:
        return result, False

    # Use the recognition projector's instance/lineage checks, including
    # repeated sources, speed changes, razor joins and independent gaps.
    view = copy(target)
    # Use unambiguous temporary IDs. Both task IDs and clip IDs can contain #.
    view.cues = [copy(cue) for cue in result.cues]
    for i, cue in enumerate(view.cues):
        cue.id = str(i)
    view.generation_metadata = result.generation_metadata
    mapped = project_recognized_cues(view, domain="timeline")
    if not mapped:
        raise ValueError(tr("原识别片段已不在时间轴，保留当前编辑"))
    fitted = deepcopy(result)
    fitted.render_settings["_cue_domain"] = "timeline"
    instances = fitted.studio_state["caption_timeline"]["instances"]
    kept = set()
    for cue in mapped:
        old = result.cues[int(cue.id.partition("#")[0])]
        key = old.id
        if key in kept or cue.end_ms <= cue.start_ms:
            raise ValueError(tr("剪辑后同一句分散在多段，无法可靠合并，请按当前剪辑重新识别"))
        kept.add(key)
        cue.id = key
        sync_caption_interval_words(fitted, cue, (old.start_ms, old.end_ms))
        if cue.end_ms - cue.start_ms != old.end_ms - old.start_ms:
            # A cut may cross a word. Do not stretch the text or retain stale
            # timestamps as measured evidence for a different interval.
            from ..timeline.studio_caption_timeline import CLIP_EDIT, CLOCK, SPLICED
            receipt = instances[key]
            receipt.pop(CLOCK, None)
            receipt[SPLICED] = True     # opening the project must not put them back on one clock either
            receipt.update(words=[], word_base_words=[], word_base_interval=[cue.start_ms, cue.end_ms],
                           word_alignment=CLIP_EDIT, word_base_alignment=CLIP_EDIT, needs_review=CLIP_EDIT)
    fitted.cues = mapped
    fitted.studio_state["caption_timeline"]["instances"] = {c.id: instances[c.id] for c in mapped}
    return fitted, True


class _MergeCaptions(ReplaceCuesCommand):
    additional_dirty = DirtyDomain.PROJECT_METADATA

    def __init__(self, page, result, keys):
        def changed():
            page._populate_speakers()
            page._changed()
        super().__init__(page.project, result.cues, tr("识别字幕"), changed, MutationOrigin.ASR,
                         selection_after=result.cues[0].id)
        self.refresh_list = page._refresh_cue_list_summary
        self.keys = keys
        self.previous = _capture(page.project, keys)
        self.delivered = _capture(result, keys)

    def _apply(self, cues, selection_override=None):
        super()._apply(cues, selection_override)
        if (show := self.on_screen()) is not None:
            show(cues is not self.after)

    def on_screen(self):
        return lambda _undone: self.refresh_list()

    def _mutate(self, cues):
        self.project.cues = self._delta.materialize(cues, self.project.cues)
        _restore(self.project, self.keys, self.delivered if cues is self.after else self.previous)


def locked_for_recognition(project, timeline=None) -> str:
    """Why the whole video cannot be recognized again: every caption is replaced, so a locked one refuses it; '' when it can."""
    from .studio_text_tools import split_locked
    cues = getattr(project, "cues", None)
    if not cues:
        return ""
    _free, locked = split_locked(project, [cue.id for cue in cues], timeline, recut=True)
    return tr("重新识别整片会替换全部字幕；有 {count} 条字幕或译文已锁定，请先解锁", count=len(locked)) if locked else ""


def merge_result(window, path, snapshot, context, reference):
    page = window.studio_page
    project = page.project
    if (project is None or project.project_id != snapshot["project_id"]
            or getattr(page, "_close_requested", False)):
        raise ValueError(tr("工作台已经换了工程"))
    if (getattr(page, "_caption_split_session", None) is not None
            or getattr(project, "_caption_preview_active", False)):
        raise ValueError(tr("当前字幕切割草稿尚未确认"))
    result = verify_result_reference(reference, project_path=path)
    meta = result.generation_metadata
    origin = meta.get("timeline_recognition") or {}
    if (not result.cues or origin.get("source_project_revision") != snapshot["project_revision"]
            or origin.get("source_project_id") != project.project_id):
        raise ValueError(tr("识别结果与当前任务不符"))
    baseline = snapshot["project"]
    current = project.to_dict()
    if any(current.get(k) != baseline.get(k) for k in ("cues", "speakers")):
        raise ValueError(tr("识别期间字幕或说话人已修改，保留当前编辑"))
    old = baseline.get("generation_metadata") or {}
    keys = (*_FULL_RESULT_CAPTION_METADATA, "recognition_result", "timeline_recognition",
            "media_identity", "job_id", "audio_stream_recognition", "asr_replacement_receipts",
            "input_source_identities", "speaker_audio_sources", "background_lyrics")
    for key in ("translations", "translation_records"):
        if current["generation_metadata"].get(key) != old.get(key):
            raise ValueError(tr("识别期间译文已修改，保留当前编辑"))
    if reason := locked_for_recognition(project, getattr(page, "timeline", None)):
        raise ValueError(reason)

    # Keep unsaved visual edits unsaved. A later Ctrl+S publishes the live
    # version against the ticket returned by this caption-only disk write.
    clean = page.undo_stack.isClean() and not getattr(page, "_recovered_autosave_pending", False)
    live, remapped = _fit_sequence(result, project)
    from ..projects.unified_document import attached
    bound=attached(project) is not None
    command = None if bound and clean else _MergeCaptions(page, live, keys)

    saved_receipts = {}

    def merge_saved(saved, incoming):
        verify_result_reference(reference, project=incoming, project_path=path)
        disk, _ = _fit_sequence(result, saved)
        saved.cues = deepcopy(disk.cues)
        _restore(saved, keys, _capture(disk, keys))
        saved_receipts["project"] = saved

    if bound and not clean:
        # Preserve unsaved changes and the separate delivery. Do not adopt
        # that file's identity or mark unrelated live edits as durable.
        old_head=attached(project).head
        page.undo_stack.push(command)
        if attached(project).head==old_head:
            raise ValueError(tr('字幕未提交，请检查轨道锁定状态'))
        page._recognition_replace_baseline_ids=None
        page.select_cue(live.cues[0].id)
        _note(page,tr('识别字幕已合入，尚未保存。独立识别结果已保留。'))
        return
    _, adopted = window._adopt_studio_recognition_result(path, snapshot,
                                dict(context,merge_saved=merge_saved,delivery_reference=reference))
    if not adopted:
        raise ValueError(tr("未写入原工程，请检查工程路径和磁盘版本"))
    if bound:
        # The accepted checkpoint also published the cursor and projection.
        page._recognition_replace_baseline_ids=None
        page._populate_speakers()
        page._refresh_cue_list_summary()
        page.select_cue(live.cues[0].id)
        _note(page,tr("识别完成 · 已合入 {count} 条字幕（可撤销）",count=len(live.cues)))
        return
    # stamp_result also redirects each cue's source spans to the new revision.
    # Only the committed identity is shared. Keep the window's own word
    # receipts and intervals if a pending cut hasn't been saved yet.
    saved = saved_receipts["project"]
    stamp = saved.generation_metadata["recognition_result"]
    _, state, metadata = command.delivered
    metadata["recognition_result"] = deepcopy(stamp)
    metadata["timeline_recognition"]["written_to_source_project"] = True
    for receipt in state.get("caption_timeline", {}).get("instances", {}).values():
        for span in receipt.get("source_spans", ()):
            span.update(job_id=stamp["job_id"], result_revision=stamp["result_revision"])
    page.undo_stack.push(command)
    if clean:
        page.undo_stack.setClean()
    else:
        page.undo_stack.resetClean()
    page._recognition_replace_baseline_ids = None
    page.select_cue(live.cues[0].id)
    _note(page, tr("识别完成 · 已合入 {count} 条字幕（可撤销）", count=len(live.cues))
          + (tr(" · 已按当前剪辑对齐，请复核切点附近的字幕") if remapped else "")
          + ("" if clean else tr(" · 其他编辑尚未保存")))
