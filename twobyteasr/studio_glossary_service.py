"""Service boundary for a new, immutable text-only glossary review job.

The recognition correction API and safety adjudicator are reused. Existing
projects and ASR caches are never mutated here; Studio applies chosen diffs.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class GlossaryReviewPreview:
    hits: tuple
    receipt: dict[str, Any]


def _optional_metadata_review(details, unassigned):
    scoped = [row for detail in details for row in detail.get('new_suspects', ())]
    return {'status': 'pending_review' if scoped or unassigned else 'none',
        'unassigned_rows': len(unassigned), 'scoped_new_suspect_rows': len(scoped),
        'invalid_scoped_new_suspect_rows': sum(row.get('validation_state') == 'invalid' for row in scoped)}


def preview_glossary_correction(project, cue_ids, snapshot, settings, *, cancel_token=None):
    import subtitle_core  # Initialize the legacy facade before its correction re-exports.
    from .service import CancellationToken
    from .runtime import RuntimeContext, activate_runtime_context
    from .asr_provider_snapshot import resolve_provider_snapshot
    from .models import SpeechSegment
    from .polishing import call_correction_api, correction_batches
    from .terminology import TermResolver, GlossarySnapshot
    from .studio_text_tools import TextOccurrence, cue_locked
    from .correction import split_items_for_api
    from .cue_evidence_slice import cue_evidence

    token = cancel_token or CancellationToken()
    token.raise_if_cancelled()
    frozen = copy.deepcopy(settings)
    provider = resolve_provider_snapshot(frozen, stage="polish")
    from .provider_input_budget import RetryBudget
    from .polishing import API_RETRIES
    retry_budget = RetryBudget(API_RETRIES-1, total_seconds=provider.timeout_policy.total)
    context = RuntimeContext(enable_domain_terms=bool(snapshot.libraries),
        enabled_glossary_ids=[x.id for x in snapshot.libraries], glossary_snapshot=snapshot,
        cancellation_token=token, asr_settings_snapshot=frozen,
        provider_snapshots={"polish": provider})
    from .content_scene import resolve_content_scene
    previous_scene = (project.generation_metadata.get('runtime_profile') or {}).get('resolved_context') or {}
    if previous_scene.get('source') == 'user_selected':
        context.game_name = str(previous_scene.get('domain') or '')
    scene = resolve_content_scene(context, snapshot)
    wanted = set(cue_ids)
    locked = set((project.studio_state or {}).get("locked_cue_ids", ()))
    cues = [c for c in project.cues if c.id in wanted and not cue_locked(c, locked)]
    resolver = TermResolver(snapshot)
    segments = []
    local_normalizations = {}
    for index, cue in enumerate(cues, 1):
        # Current editable text is the review baseline. Original ASR remains
        # independent evidence, never a way to overwrite intervening edits.
        raw = cue.text
        normalized = resolver.resolve(raw, scene=scene)
        if normalized.hits:
            local_normalizations[index] = {'cue_id': cue.id, 'source': raw,
                'result': normalized.text, 'hits': [hit.to_dict() for hit in normalized.hits],
                'kind': 'confirmed_local_name_normalization', 'acoustic_verified': False}
        evidence = [project.asr_evidence.get(ref, {}) for ref in cue.evidence_refs]
        field = lambda key: cue_evidence(project, cue, key)
        segments.append(SpeechSegment(index, cue.start_ms/1000, cue.end_ms/1000,
            normalized.text, .0, [], speaker=cue.speaker_id,
            primary_source=next((str(row.get('primary_source')) for row in evidence
                                 if row.get('primary_source')), 'project-original'),
            moss_text=field("moss_text"), firered_text=field("firered_text"),
            qwen_asr_text=field("qwen_asr_text"), firered_llm_text=field("firered_llm_text")))
    receipt = {"job_id": context.job_id, "kind": "current_glossary_text_review",
        "project_id": project.project_id, "parent_snapshot_digest":
            GlossarySnapshot.from_dict(project.generation_metadata.get("terminology_snapshot") or {}).digest,
        "snapshot": snapshot.to_dict(), "snapshot_summary": snapshot.summary(),
        "resolved_context": scene.to_dict(),
        "provider": provider.public_identity(), "asr_run": False, "audio_verified": False,
        "web_search_run": False, "successful_cues": 0, "fallback_cues": 0, "segments": [],
        'unassigned_new_suspects': []}
    receipt['local_normalizations'] = list(local_normalizations.values())
    receipt['local_normalization_count'] = sum(len(row['hits']) for row in local_normalizations.values())
    proposed = {}
    with activate_runtime_context(context):
        batches = correction_batches(segments)
        for number, batch in enumerate(batches, 1):
            token.raise_if_cancelled()
            first, last = batch[0].segment_id-1, batch[-1].segment_id
            result = call_correction_api(batch, list(snapshot.canonical_terms),
                "".join(s.text for s in segments[max(0, first-20):first])[-300:],
                "".join(s.text for s in segments[last:last+20])[:300],
                project.media.display_name or project.media.path, "", [], [], [],
                glossary_evidence=snapshot.evidence(), batch_index=number, batch_total=len(batches),
                _retry_budget=retry_budget)
            proposed.update(result)
            receipt["successful_cues"] += len(getattr(result,"succeeded",set(result)))
            receipt["fallback_cues"] += len(getattr(result,"failures",{}))
            receipt['unassigned_new_suspects'].extend({**copy.deepcopy(row),
                'source_review_kind': receipt['kind'], 'source_batch_index': number,
                'source_processing_ids': [segment.segment_id for segment in batch],
                'source_project_cue_ids': [cues[segment.segment_id-1].id for segment in batch]}
                for row in getattr(result, 'unassigned_new_suspects', ()))
            for segment in batch:
                receipt["segments"].append({"cue_id": cues[segment.segment_id-1].id,
                    "input_text": segment.text, "final_text": result.get(segment.segment_id,segment.text),
                    'local_normalization': local_normalizations.get(segment.segment_id),
                    "detail": getattr(result,"details",{}).get(segment.segment_id,{})})
        token.raise_if_cancelled()
    hits = []
    for segment, cue in zip(segments, cues):
        final = proposed.get(segment.segment_id, segment.text)
        raw = cue.original_text or cue.text
        # An unchanged raw transcript is not a proposal to undo manual work.
        if final != cue.text and final != raw:
            if segment.segment_id in local_normalizations and final == segment.text:
                reason = '当前词库本地确认名称规范化（未核验原音）'
            elif segment.segment_id in local_normalizations:
                reason = '当前词库本地名称规范化及 AI 校对建议（未核验原音）'
            else:
                reason = "当前词库 AI 校对建议（未核验原音）"
            if cue.original_text and cue.text != cue.original_text:
                reason += "；此条已有人工修改，请核对差异"
            hits.append(TextOccurrence(cue.id, cue.start_ms, cue.text, final,
                (0,len(cue.text)),reason=reason))
    receipt["proposed_cues"] = len(hits)
    receipt['pending_optional_metadata'] = _optional_metadata_review(
        [row['detail'] for row in receipt['segments']], receipt['unassigned_new_suspects'])
    receipt = json.loads(json.dumps(receipt, ensure_ascii=False))
    return GlossaryReviewPreview(tuple(hits), receipt)
