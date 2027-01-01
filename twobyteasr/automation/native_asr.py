"""Bind a recipe to the supervised recognition/service.run_media_queue entry."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import hashlib
import json
from pathlib import Path

from ..recognition.recognition_plans import recognition_plan
from ..recognition.service import RunOptions, MediaResult
from ..recognition.task_journal import TaskJournal, read_record, resume_options
from ..storage import settings
from .profile import automation_root
from .queue_store import read_json, save_json
from .report import reason


class BudgetExceeded(RuntimeError):
    """The provider cannot guarantee the requested upper bound, or the budget is exhausted."""


def recognition_settings(profile):
    saved = None
    if profile.recognition_profile_id:
        from ..recognition.recognition_profiles import ProjectProfileStore
        saved = ProjectProfileStore().get(profile.recognition_profile_id)
        if not saved:
            raise ValueError("找不到本机识别方案，请检查 recognition_profile_id")
    plan = recognition_plan(saved.recognition_plan if saved else profile.recognition_plan)
    primary, timeline, review = plan.backends(profile.language)
    if saved:
        primary = saved.primary_asr or primary
        timeline = saved.timestamp_model or timeline or "off"
        review = saved.evidence_model or review or "off"
    if not primary or primary == "none":
        raise ValueError("识别方案未指定主识别模型")
    snapshot = deepcopy(settings.DEFAULT_SETTINGS)
    models = snapshot["models"]
    paid = "api" in (primary, timeline, review)
    if paid:
        live, _, _ = settings.load_runtime_settings()
        models.update(live["models"])
    if saved:
        models.update(saved.asr_config)
    models.update(primary_asr_backend=primary, firered_asr_backend=timeline, qwen_asr_backend=review)
    snapshot["switches"].update(
        enable_ai_polish=False, use_ai_grouping=False, grouping_ai_editor=False,
        background_lyrics=False, unified_glm_processing=False, enable_qwen_asr_reference=review != "off",
        enable_firered_boundary_refinement=timeline != "off", dialogue_coverage_mode=profile.dialogue_coverage_mode)
    snapshot["subtitle_language"].update(recognition_language=profile.language, output="original",
                                         auto_language_repair=False, language_backup_review=False)
    merged, _ = settings._merge_known_settings(settings.DEFAULT_SETTINGS, snapshot)
    for key in ("primary_asr_backend", "firered_asr_backend", "qwen_asr_backend"):
        if merged["models"][key] != models[key]:
            raise ValueError(f"识别方案中的模型不可用 {models[key]}")
    return merged, paid, plan


def recognition_key(snapshot):
    # Fingerprint a resolved route, never copy the local settings or keys into the queue.
    models = {k: v for k, v in snapshot["models"].items()
              if not k.startswith(("group_", "polish_", "ai_", "provider_profiles", "reasoning_profiles"))}
    return hashlib.sha256(json.dumps(models, sort_keys=True).encode()).hexdigest()


def charge_route(snapshot):
    # A changed writing model, vocabulary or delivery folder cannot release a pending charge.
    keys = ("qwen_asr_api_provider", "qwen_asr_api_protocol", "qwen_asr_api_model")
    return hashlib.sha256(json.dumps([snapshot["models"].get(k) for k in keys]).encode()).hexdigest()


def options_for(store, item):
    profile = store.profile
    snapshot, paid, plan = recognition_settings(profile)
    if paid and store.max_cost_usd is not None:
        raise BudgetExceeded("预算熔断。云端识别无法保证含重试在内的美元费用上限，未发出请求")
    if recognition_key(snapshot) != store.recognition_key:
        raise ValueError("本机识别方案已改变，未发出请求。请恢复原方案或另建队列")
    models = snapshot["models"]
    if paid and plan.cloud_model and not plan.cloud_model.is_it(
            models.get("qwen_asr_api_provider"), models.get("qwen_asr_api_model")):
        raise ValueError(f"请在本机先配置配方要求的 {plan.cloud_model.name} 服务")
    path = store.work(item) / item.job_id / "recognized.2byteproj"
    options = RunOptions(
        job_id=item.job_id, studio_project_path=str(path), recognition_language=profile.language,
        expected_speakers=profile.expected_speakers, dialogue_coverage_mode=profile.dialogue_coverage_mode,
        enable_domain_terms=bool(profile.glossary_ids), enabled_glossary_ids=profile.glossary_ids,
        enable_term_search=False, subtitle_output="original", settings_snapshot_json=json.dumps(snapshot))
    return options, paid


def _engine_receipt(item, result):
    from ..projects.studio_project import load_project
    from ..storage.project_stage_history import model_execution_receipt
    project = load_project(result.project_path)
    identity = project.generation_metadata.get("media_identity") or {}
    if Path(project.media.path).resolve() != Path(item.source) or identity.get("sha256") != item.digest:
        raise ValueError("识别返回的工程不属于本条素材")
    report = {}
    if result.report_json_path:
        try:
            report = json.loads(Path(result.report_json_path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            item.notes.append("未读到识别报告，使用工程内回执")
    statuses = project.generation_metadata.get("model_statuses") or report.get("result", {}).get("model_statuses") or {}
    if isinstance(statuses, dict):
        outcome, source = model_execution_receipt(statuses, "primary_transcription")
        engines = []
        for status in statuses.values():
            if not isinstance(status, dict):
                continue
            if status.get("completed"):
                key = status.get("model_id") or status.get("backend")
                if key:
                    engines.append(str(key))
            if status.get("failure_reason"):
                item.fallbacks.append(reason(status["failure_reason"]))
        item.engine = ", ".join(dict.fromkeys(engines)) or (source if outcome == "completed" else "")
    for event in report.get("events", []):
        if not isinstance(event, dict):
            continue
        kind = str(event.get("event", ""))
        if kind == "model_degraded" or kind.endswith("_fallback"):
            item.fallbacks.append(reason(event.get("reason") or event.get("fallback_owner") or kind))
    if result.status == "degraded_success" and not item.fallbacks:
        item.fallbacks.append("识别服务报告降级，未提供详细原因")
    item.fallbacks = list(dict.fromkeys(item.fallbacks))
    item.cue_count = len(project.cues)


def _committed(journal):
    from ..recognition.recognition_result import verify_result_reference
    from ..projects.studio_project import load_project
    if journal.path.is_file():
        record = read_record(journal.path)
        for record_item in record["task"].get("results", ()):
            if record_item.get("status") in ("success", "degraded_success") and record_item.get("result_ref_json"):
                result = MediaResult(**record_item)
                project = load_project(result.project_path)
                verify_result_reference(json.loads(result.result_ref_json), project=project,
                                        project_path=result.project_path)
                return result
    return None


def recognize(store, item, control, progress):
    from ..recognition.queue_process import supervise
    journal = TaskJournal(item.job_id)
    charge = automation_root() / "charges" / store.charge_route / f"{item.digest}.json"
    result = _committed(journal)
    if result is None:
        options, paid = options_for(store, item)
        path = Path(options.studio_project_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if journal.path.is_file():
            resumed, inputs = resume_options(journal.path, json.loads(options.settings_snapshot_json))
            if inputs != [item.source] or resumed.studio_project_path != str(path):
                raise ValueError("识别断点与素材或工程不匹配")
            # Never reintroduce an old cloud switch when a local recipe resumes.
            options = replace(options, resume=True, retry_incomplete=resumed.retry_incomplete,
                              glossary_snapshot_json=resumed.glossary_snapshot_json)
        control.raise_if_cancelled()
        if paid:
            # Serialized by the shared recognition/render lease, including across queues.
            recipe = [store.recognition_key, options.recognition_language, options.expected_speakers,
                      options.dialogue_coverage_mode, list(options.enabled_glossary_ids)]
            if charge.exists():
                prior = read_json(charge)
                if prior["status"] == "pending":
                    item.paid_pending = True
                    raise RuntimeError(f"相同内容已有待确认的付费请求，原队列 {prior['queue_id']}")
                if prior.get("recipe") == recipe and (item.paid_pending or store.profile.skip_processed):
                    delivered = _committed(TaskJournal(prior["job_id"]))
                    if not delivered or Path(delivered.media_path).resolve() != Path(item.source):
                        raise ValueError(f"相同内容已付费识别，请先续跑原队列 {prior['queue_id']}")
                    _engine_receipt(item, delivered)
                    item.paid_pending = False
                    item.notes.append("复用已交付的付费识别工程")
                    return Path(delivered.project_path)
            if item.paid_pending:
                raise RuntimeError("上一次付费请求交付不明，保留记录，不自动重发")
            item.paid_pending = True
            store.save(item)
            save_json(charge, dict(status="pending", queue_id=store.id, job_id=item.job_id, recipe=recipe))

        def event(update):
            progress(update.label or update.kind, update.stage_index, update.stage_total)

        # The worker installs the isolated snapshot BEFORE subtitle_core is imported.
        # It owns its process tree and forwards the cancellation token to run_media_queue.
        response = supervise([item.source], options, control, event, lambda *args: None)
        if not response.results:
            raise RuntimeError("识别未返回结果")
        result = response.results[0]
    if result.status not in ("success", "degraded_success"):
        control.raise_if_cancelled()
        raise RuntimeError(result.error or f"识别未完整交付（{result.status}），请查看识别记录")
    if Path(result.project_path).resolve() != (store.work(item) / item.job_id / "recognized.2byteproj"):
        raise ValueError("识别没有交付到本条素材的隔离工程目录")
    _engine_receipt(item, result)
    if item.paid_pending and charge.exists() and read_json(charge).get("job_id") == item.job_id:
        save_json(charge, {**read_json(charge), "status": "delivered"})
    item.paid_pending = False
    return Path(result.project_path)
