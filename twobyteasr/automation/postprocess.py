"""Prepare a detached, reviewable Studio copy. Keep the ASR delivery immutable."""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid

from .profile import automation_root, series_record
from .queue_store import local_model_key, read_json, resource_key, save_json


def _voice_observations(project, control):
    """Use the same isolated ECAPA worker, speech windows and two-half evidence as Studio."""
    import numpy as np
    from ..model_integrity import verify_model_files
    from ..projects.series_store import VoiceprintObservation
    from ..recognition import scoped_voiceprint as voice
    from ..runtime_paths import get_runtime_paths, resolve_model_dir
    from ..system.platform_media import ffmpeg_tool
    from ..system.processes import main_python_executable, run_speaker_embed_worker
    from ..system.runtime_registry import resolve_runtime_python

    # The sampler accepts scoped anonymous labels. Restore Studio IDs before matching.
    rows = voice.acoustic_rows(project.cues)
    for row in rows:
        row["speaker"] = "LOCAL_" + row["speaker"]
    samples = voice.sample_windows(rows)
    if not samples:
        return []
    install = get_runtime_paths().install_root
    model = resolve_model_dir("spkrec-ecapa-voxceleb")
    worker = install / "workers" / "speaker_embed_worker.py"
    if not worker.is_file():
        worker = install / "speaker_embed_worker.py"
    verify_model_files("speaker_embedding", model)
    parts = voice.decode_sample_windows(project.media.path, samples, ffmpeg=ffmpeg_tool(root=install),
                                        cancel_check=control.is_set)
    segments, seconds = [], defaultdict(float)
    offset = 0
    for sample, part in zip(samples, parts):
        start = offset / 16000
        offset += len(part)
        label = sample["label"]
        seconds[label] += max(0., len(part) / 16000 - 2 * voice.TRIM)
        tags = ("p" + sample["id"],) if sample.get("piece") else ("w", sample["part"])
        for tag in tags:
            segments.append(dict(speaker=f"{label}#{tag}", start=start, end=offset / 16000))
    control.raise_if_cancelled()
    with TemporaryDirectory(prefix="batch-voice-") as folder:
        audio = Path(folder) / "samples.npy"
        np.save(audio, np.concatenate(parts), allow_pickle=False)
        manifest = dict(audio_npy=str(audio), model_dir=str(model), sample_rate=16000,
                        max_audio_seconds=2 * voice.HALF_SECONDS + voice.MAX_PIECE,
                        audio_seconds=offset / 16000, chunk_overlap_seconds=0, threads=4, batch_size=12,
                        piece_normalization="robust_rms",
                        chunks=[dict(offset=0, duration=offset / 16000, segments=segments)])
        vectors = run_speaker_embed_worker(worker_path=str(worker),
                                            main_python=str(resolve_runtime_python("main") or main_python_executable()),
                                            manifest=manifest, cancel_check=control.is_set)
    vectors, across = voice._across_voices(samples, vectors)
    return [VoiceprintObservation(label.removeprefix("LOCAL_"), *(
        vectors.get(f"0|{label}#{tag}", []) for tag in ("w", 0, 1)), duration)
            for label, duration in seconds.items() if "0|" + label + "#w" in vectors
            and (label not in across or across[label]["agreeing"] >= voice.MOST_AGREE * across[label]["pieces"])]


def _apply_series(project, profile, control, item):
    from ..projects.auto_pipeline import AutoPipelineConfig, default_style_applier, run_auto_pipeline
    from ..projects.series_store import CastMember, SeriesRecord, SeriesStore, VOICEPRINT_EMBEDDING_VERSION

    visual = {"subtitle_style_preset": profile.style_preset} if profile.style_preset else {}
    if not profile.series_id and not profile.host_voiceprint_ids:
        if visual and profile.style_preset != "default" and not default_style_applier(project, visual)["found"]:
            raise ValueError(f"本机没有字幕样式 {profile.style_preset}")
        return
    series = series_record(profile.series_id) if profile.series_id else SeriesRecord(id="", name=profile.name)
    series.visual = visual or series.visual
    series.glossary_ids = list(profile.glossary_ids)
    series.cast = [member for member in series.cast if member.cast_id in profile.host_voiceprint_ids]
    store = SeriesStore()
    observations = []
    if profile.host_voiceprint_ids:
        bank = store.load_voiceprints(series.id) if series.id else {}
        selected = {member.cast_id: bank[member.cast_id] for member in series.cast if member.cast_id in bank}
        if any(key.startswith("registry:") for key in profile.host_voiceprint_ids):
            from ..recognition.speakers import load_host_voiceprint_registry
            for host in load_host_voiceprint_registry()["hosts"]:
                key = "registry:" + host["id"]
                if key in profile.host_voiceprint_ids:
                    series.cast.append(CastMember(key, host["name"]))
                    selected[key] = dict(centroid=host["embedding"], embedding_version=VOICEPRINT_EMBEDDING_VERSION)
        if set(profile.host_voiceprint_ids) - set(selected):
            raise ValueError("系列主播声纹已不可用")

        class SelectedBank(SeriesStore):
            """One read-only snapshot for the check and the match, even if Studio edits the bank."""

            def get(self, series_id):
                return series if series_id == series.id else None

            def load_voiceprints(self, series_id):
                return selected if series_id == series.id else {}

        store = SelectedBank()
        observations = _voice_observations(project, control)
        if not observations:
            item.notes.append("可用的独立人声不足，未自动命名")
    # Without embeddings the interactive series helper can use cast order. An
    # unattended job must never guess a host from their share of the dialogue.
    config = AutoPipelineConfig(enabled=True, run_glossary=bool(profile.glossary_ids),
                                auto_apply_graduated=False, run_speakers=bool(observations))
    result = run_auto_pipeline(project, series, config=config, store=store, voiceprint_observations=observations,
                               cancel_check=control.is_set)
    if not profile.series_id:
        project.studio_state.pop("series_binding", None)
    for stage in result.stages:
        if stage.status in ("needs_review", "failed"):
            if stage.stage == "style" or stage.status == "failed":
                raise ValueError(stage.summary)
            item.notes.append(stage.summary)


def translation_role():
    from ..providers.asr_provider_snapshot import resolve_provider_snapshot
    from ..storage.settings import load_runtime_settings
    return resolve_provider_snapshot(load_runtime_settings()[0], stage="polish")


class _TranslationReceipt:
    """One durable request guard across queues. Studio owns validation of each cached reply."""

    def __init__(self, store, item, role):
        key = [item.digest, role.fingerprint, store.profile.translation_target]
        digest = hashlib.sha256(json.dumps(key).encode()).hexdigest()
        self.path = automation_root() / "translated" / f"{digest}.json"
        self.store, self.item = store, item
        self.owner = dict(queue_id=store.id, index=item.index)
        prior = read_json(self.path) if self.path.is_file() else {}
        if prior.get("pending"):
            item.paid_pending = True
            if prior["owner"] != self.owner:
                raise RuntimeError(f"这条素材的翻译交付待确认，请先恢复原队列 {prior['owner']['queue_id']}")
        elif prior:
            item.paid_pending = False
        self.cache = prior.get("cache", {}) if store.profile.skip_processed or item.paid_pending else {}

    def before_request(self, _ids):
        # The native TranslationJob will additionally record each individual dispatch.
        save_json(self.path, dict(pending=True, owner=self.owner, cache=self.cache))
        self.item.paid_pending = True
        self.store.save(self.item)

    def delivered(self):
        save_json(self.path, dict(pending=False, owner=self.owner, cache=self.cache))
        self.item.paid_pending = False
        self.store.save(self.item)


def _translate(project, store, item, control, progress):
    from ..local_models import local_translation
    from ..caption_style.bilingual_layout import BilingualSettings, compact_defaults
    from ..subtitle_rules.subtitle_translation import translate, apply_translation_result

    from ..subtitle_rules.translation_jobs import TranslationJob
    from .native_asr import BudgetExceeded

    profile = store.profile
    local = profile.translation == "hy-mt3"
    receipt = None
    if local:
        choice = local_translation.chosen()
        if not choice or not choice.ready:
            raise ValueError("请先在模型工坊启用本机 Hy-MT3，未调用云端翻译")
        if local_model_key(choice) != store.local_model:
            raise ValueError("本机翻译模型已改变，请恢复原模型或另建队列")
        provider = local_translation.LocalTranslator(choice)
    else:
        if store.max_cost_usd is not None:
            raise BudgetExceeded("预算熔断。无法保证文字 AI 的美元费用上限，未发送字幕")
        from ..providers.ai_providers import provider_for_stage
        role = translation_role()
        if resource_key(profile, role=role) != store.resource_key:
            raise ValueError("翻译服务已改变，未发送字幕")
        receipt = _TranslationReceipt(store, item, role)
        provider = provider_for_stage(role.execution_settings(), "polish")
    job = TranslationJob(project.project_id, project=project, where=store.work(item) / "translation")
    try:
        result = translate(project, None, provider, job=job,
                           cache=receipt.cache if receipt else {},
                           cache_only=bool(receipt and item.paid_pending),
                           before_request=receipt.before_request if receipt else None,
                           glossary_pairs=project.generation_metadata.get("translation_glossary") or (),
                           target=profile.translation_target, cancel_check=control.is_set, workers=1,
                           progress=lambda n, total, text: progress(text, n, total))
        control.raise_if_cancelled()
        if result.failed or result.cancelled or result.fatal_error or result.pending:
            detail = result.fatal_error or next(iter(result.failed.values()), "")
            raise ValueError(f"翻译未完成，失败 {len(result.failed)} 句。{detail}")
        apply_translation_result(project, result)
        if result.failed or result.discarded or not result.translations:
            raise ValueError("没有完整可用的译文，请检查语言和术语设置")
        if receipt:
            receipt.delivered()
        project.studio_state.update(bilingual=BilingualSettings(mode="bilingual", **compact_defaults()).to_dict(),
                                    bilingual_mode=True)
        item.notes.append(f"{'本机 Hy-MT3' if local else result.model} 翻译至 {profile.translation_target}")
    finally:
        job.finish()
        # The batch process is separate from Studio and owns this server.
        if local:
            local_translation.SERVER.stop()


def _cut(project, profile, control, progress, item):
    from ..studio.cut_safety import AUTO, pause_limit
    from ..studio.studio_autocut import rough_cut_apply_command
    from ..studio.studio_speech_cut import analyze_speech_pauses
    from ..timeline.studio_clip_edit import merge_ranges
    from ..timeline.studio_edit_sequence import projected_cues

    with TemporaryDirectory(prefix="batch-cut-") as work:
        analysis = analyze_speech_pauses(project, work, mode=profile.pause_mode,
                                         minimum_s=profile.minimum_pause_s, padding_s=profile.padding_s,
                                         request=control, progress=progress)
    covered = merge_ranges((cue.start_ms, cue.end_ms) for cue in projected_cues(project))
    starts = [a for a, _ in covered]
    ranges = []
    for row in analysis["candidates"]:
        if pause_limit(row) != AUTO:
            continue
        a, b = row["start_ms"], row["end_ms"]
        i = bisect_left(starts, b)
        if not i or covered[i - 1][1] <= a:
            ranges.append((a, b))
    if ranges:
        rough_cut_apply_command(project, ranges).redo()
    item.notes.append(f"按停顿规则剪去 {len(ranges)} 处，保留有字幕或待确认的区间")


def postprocess(store, item, stage, control, progress):
    from ..projects.studio_project import load_project, save_project
    from ..subtitle_rules.studio_review import analyze_review_risks, ReviewReasonCode

    profile = store.profile
    project = load_project(item.raw_project)
    # Stable across retries so the translation journal can reuse accepted replies.
    project.project_id = uuid.uuid5(uuid.UUID(hex=store.id), str(item.index)).hex
    project.generation_metadata.pop("recognition_result", None)
    project.glossary_ids = list(profile.glossary_ids)
    if profile.translation != "off":
        _translate(project, store, item, control, progress)
    control.raise_if_cancelled()
    _apply_series(project, profile, control, item)
    control.raise_if_cancelled()
    if profile.pause_mode != "off":
        _cut(project, profile, control, progress, item)
    control.raise_if_cancelled()
    risks = analyze_review_risks(project).values()
    item.cue_count = len(project.cues)
    item.low_confidence = sum(any(i.reason_code == ReviewReasonCode.LOW_CONFIDENCE for i in risk.items)
                              for risk in risks)
    item.needs_review = sum(risk.level in ("suggested", "high") for risk in risks)
    actionable = {risk.cue_id for risk in risks if risk.level in ("suggested", "high")}
    targets = actionable or {r.cue_id for r in risks
                             if any(i.reason_code == ReviewReasonCode.LOW_CONFIDENCE for i in r.items)}
    item.review_cue_id = next((cue.id for cue in project.cues if cue.id in targets), "")
    target = save_project(project, stage / f"{item.stem}.2byteproj")
    loaded = load_project(target)
    if loaded.project_id != project.project_id or len(loaded.cues) != item.cue_count:
        raise ValueError("自动化工程回读检查失败")
