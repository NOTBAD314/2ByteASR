"""Persist the verified source draft and independently validated grouping ranges."""
from __future__ import annotations

import copy
from pathlib import Path
import time

from .delivery_checkpoint import dependency as delivery_dependency
from .run_context import sync_legacy_runtime
from .task_journal import digest
from ..subtitle_rules.grouping_contract import capture_grouping_source
from ..subtitle_rules.number_fidelity import OLDER_RULE_VERSIONS, RULE_VERSION


CONTEXT_FIELDS = (
    "task_language", "language_evidence", "language_mode", "language_decision",
    "review_items", "polishing_summary", "terminology_status", "speech_coverage",
    "speaker_recovery", "transcript_acceptance", "independent_asr_runs",
)


def _key(context):
    return f"pre-grouping:{context.media_index}"


def _source_dependency(context):
    dependency = delivery_dependency(context)
    # A grouping change invalidates its outputs, not the adopted ASR draft.
    del dependency["rules"]["group_cache"], dependency["rules"]["group_prompt"], dependency["rules"]["timing"]
    return dependency


def save(context, legacy, segments, tokens, regions, *, seconds, fps, stage,
         use_ai, cache_context, delivery=None, grouping_seed=None):
    journal = context.task_journal
    if journal is None or context.recognition_snapshot or context.shard_id:
        return
    source = capture_grouping_source(segments, job_id=context.job_id)
    binding = _source_dependency(context)
    payload = {
        "version": 1, "state": "pre_grouping_draft", "media": context.media_identity,
        "source": source.identity(), "segments": legacy.serialize_segments(segments),
        "tokens": list(tokens), "regions": list(regions), "seconds": seconds, "fps": fps,
        "stage": stage, "use_ai": use_ai, "cache_identity": cache_context["identity"],
        "ai_workers": getattr(context.execution_budget, "ai_requests", None),
        "context": {key: copy.deepcopy(getattr(context, key)) for key in CONTEXT_FIELDS},
        "configuration": binding,
    }
    if delivery is not None:
        payload["delivery"] = delivery
    if grouping_seed is not None:
        adopted_ids = {row.segment_id for row in segments}
        payload["dropped_source_copies"] = legacy.serialize_segments([
            row for row in grouping_seed if row.segment_id not in adopted_ids])
    path = journal.publish(_key(context), payload, binding)
    legacy.record_run_event("grouping_checkpoint_saved", path=str(path), source_rows=len(segments),
                            source_sha256=source.fingerprint, status="pre_grouping_draft")


def load(context, *, cache_context=None):
    if not context.task_journal or not context.resume or context.recognition_snapshot:
        return None
    binding = _source_dependency(context)
    payload = context.task_journal.load_artifact(_key(context), binding)
    # This checkpoint already owns the polished wording. Resume that exact
    # draft after a display-rule upgrade, never renormalize or re-polish it.
    for numbers in OLDER_RULE_VERSIONS if not payload and binding["rules"].get("numbers") == RULE_VERSION else ():
        old = copy.deepcopy(binding)
        old["rules"]["numbers"] = numbers
        receipt = context.task_journal.record["task"]["artifacts"].get(_key(context))
        if receipt and receipt.get("dependency") == digest(old):
            payload = context.task_journal.load_artifact(_key(context), old)
            if payload and digest(payload) != receipt.get("sha256"):
                raise ValueError("旧版校对稿与当前任务记录不相符，已保留原稿。")
            binding = old
            break
    if payload:
        source = capture_grouping_source(payload["segments"], job_id=context.job_id)
        if (payload.get("version") == 1 and digest(payload.get("configuration")) == digest(binding)
                and payload.get("media") == context.media_identity
                and payload.get("source") == source.identity()
                and (cache_context is None or payload.get("cache_identity") == cache_context["identity"])):
            return payload
    artifacts = context.task_journal.record["task"]["artifacts"]
    if not payload and _key(context) in artifacts and 'firered_evidence' in binding['rules']:
        # Only retire a pre-admission draft whose remaining dependencies still
        # match. The normal pipeline can reuse the original ASR and PCM.
        previous = copy.deepcopy(binding)
        del previous['rules']['firered_evidence']
        if context.task_journal.load_artifact(_key(context), previous):
            return None
    if payload or _key(context) in artifacts:
        raise ValueError("断句恢复检查点与当前素材、配置或缓存不相符，已保留原稿。")
    return None


def range_dependency(context, dependency_data, snapshot):
    from ..providers.asr_provider_snapshot import GROUP_CACHE_VERSION
    return {"input": context.media_identity.get("fingerprint"), "rules": GROUP_CACHE_VERSION,
            "provider": snapshot.fingerprint if snapshot else "", "range": dependency_data}


def range_key(context, index):
    return f"grouping:{context.media_index}:{context.shard_id}:{index}"


def resume(payload, *, context, legacy, cache_context, file_index, file_total, started=None):
    """Enter the production grouping and delivery stages from the frozen source."""
    from . import last_good_result
    from .pipeline_runtime import complete_media_run, finalize_cues
    from .speech_coverage import checkpoint
    from ..subtitle_rules.display_timing import protect_runtime_display_tails
    from ..providers.asr_provider_snapshot import task_provider_snapshot

    for field in CONTEXT_FIELDS:
        setattr(context, field, copy.deepcopy(payload["context"][field]))
    sync_legacy_runtime(legacy, context)
    rows = legacy.deserialize_segments(payload["segments"])
    discarded = legacy.deserialize_segments(payload.get("dropped_source_copies") or [])
    from .source_duplicates import remove_exact_source_copies
    draft = rows
    rows = remove_exact_source_copies(draft, record=legacy.record_run_event, stage="resume_draft")
    packing_segments = [*draft, *discarded] if discarded or rows is not draft else None
    tokens, regions = payload["tokens"], payload["regions"]
    # A draft saved before 2027-01-01 may hold 53 and 54 without the space line breaking puts between them.
    from ..subtitle_rules.cue_cleanup import prepare_effective_sources
    rows = prepare_effective_sources(rows, speech_regions=regions)
    seconds, fps = payload["seconds"], payload["fps"]
    stage = payload["stage"]
    use_ai = payload["use_ai"]
    snapshot = task_provider_snapshot("group") if use_ai else None
    context.provider_snapshot = snapshot
    if payload.get("ai_workers"):
        from dataclasses import replace
        from ..system.task_resources import task_budget
        context.execution_budget = replace(task_budget(), ai_requests=payload["ai_workers"])
    legacy.record_run_event("grouping_checkpoint_resumed", source_rows=len(rows),
                            repeated_asr_calls=0, repeated_polish_calls=0)
    legacy.record_run_event("task_audio_ready", seconds=round(seconds, 3))
    cues = legacy.run_timed_stage(stage, stage + 2, "全文断句（由校对恢复稿继续）", "断句",
        lambda: last_good_result.grouped(lambda: legacy.group_subtitles(
            rows, tokens, regions, cache_context=cache_context, use_ai=use_ai,
            provider_snapshot=snapshot, **({"packing_segments": packing_segments} if packing_segments else {})),
            rows, legacy, context, use_ai, tokens))
    from . import mai_boundaries
    if context.task_language == 'zh' and mai_boundaries.enabled(context, legacy):
        def repair_long_pauses():
            audio = None
            if any(c.end - c.start > 5.05 for c in cues) and context.media_path:
                try:
                    audio = legacy.load_shared_audio(context.media_path, cache_context)
                except (OSError, RuntimeError, ValueError) as error:
                    if last_good_result.cancelled(error):
                        raise
                    legacy.record_run_event('mai_pause_audio_unavailable', reason=type(error).__name__)
            mai_boundaries.repair_pauses(cues, rows, audio, legacy)
        last_good_result.optional(repair_long_pauses, cues, legacy, step='mai_pauses')
    checkpoint(context.speech_coverage, "segmentation", cues)
    cues = legacy.run_timed_stage(stage + 1, stage + 2, "锁定最终字幕时间轴", "CPU+帧量化",
        lambda: last_good_result.finalized(lambda: finalize_cues(list(cues), rows, tokens, regions, seconds, fps, legacy),
                                           cues, rows, legacy, audio_seconds=seconds, fps=fps))
    last_good_result.optional(lambda: protect_runtime_display_tails(cues, rows), cues, legacy, step='display_tails')
    options = dict(payload.get("delivery") or {})
    if options.pop("local_alignment", False):
        from .cue_boundary_refine import apply_to_runtime_cues
        from .cue_forced_alignment import align_final_cues
        from .timing_evidence import FOLDER
        def refine_word_times():
            audio = legacy.load_shared_audio(context.media_path, cache_context)
            align_final_cues(cues, audio, legacy, language="Japanese", speech_regions=regions,
                             evidence_dir=Path(cache_context["cache_dir"]) / FOLDER)
            apply_to_runtime_cues(cues, audio, legacy, fps=fps)
            legacy.relock_display_timing(cues, seconds, fps, stage="after_word_refinements")
        last_good_result.optional(refine_word_times, cues, legacy, step='final_word_timing', category='字级对齐失败',
            detail='按最终文字重新量时间这一步没有完成，字幕沿用断句时的时间；可以在工作台重新对齐。')
    txt_path, srt_path = legacy.output_paths_for_media(context.media_path) if options else ("", "")
    options.setdefault("include_srt", False)
    return complete_media_run(cues=cues, segments=rows, file_index=file_index, file_total=file_total,
        started=started if started is not None else time.perf_counter(), audio_seconds=seconds, timeline_fps=fps,
        txt_path=txt_path, srt_path=srt_path, stage_index=stage + 2, stage_total=stage + 2,
        legacy=legacy, runtime_context=context, **options)


class SplitPlan:
    """Persist the failed parent's partition, never its unusable text or an instruction to pay."""

    def __init__(self, owner, cache, batch, binding):
        self.key = range_key(owner, f"{batch}:split")
        self.binding = binding
        self.journal = owner.task_journal if not owner.shard_id and not owner.recognition_snapshot else None
        self.path = None
        if not self.journal and cache and cache.get('cache_dir') and cache.get('identity') and owner.job_id:
            # Shard workers have no authority to publish into the whole-task journal.
            # Their batches already use this task's isolated API cache.
            identity = {
                'key': self.key, 'job': owner.job_id, 'cache': cache['identity'],
                'shard': owner.shard_input_version, 'bounds': owner.shard_bounds,
                'snapshot': (owner.recognition_snapshot or {}).get('fingerprint'),
                'binding': binding,
            }
            self.name = digest(identity)
            self.path = Path(cache['cache_dir']) / 'api_batches' / 'grouping_splits' / (self.name + '.json')

    def save(self, midpoint, category):
        plan = dict(midpoint=midpoint, reason=category)
        if self.journal:
            self.journal.publish(self.key, plan, self.binding)
        elif self.path is not None:
            import json
            from ..storage.atomic_files import write_text_atomic
            self.path.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(self.path, json.dumps(dict(plan=plan, receipt=digest([self.name, plan]))))

    def load(self):
        from .task_journal import TaskJournal
        hold = dict(midpoint=0, reason='submission_uncertain')
        if isinstance(self.journal, TaskJournal):
            return self.journal.load_artifact(self.key, self.binding, invalid=hold)
        if self.journal:
            return self.journal.load_artifact(self.key, self.binding)
        if self.path is not None:
            import json
            try:
                if self.path.stat().st_size > 1024:
                    return hold
                saved = json.loads(self.path.read_text('utf8'))
                if (isinstance(saved, dict) and isinstance(saved.get('plan'), dict)
                        and saved.get('receipt') == digest([self.name, saved['plan']])):
                    return saved['plan']
            except FileNotFoundError:
                return None
            except (OSError, ValueError, RecursionError):
                return hold
            return hold
        return None
