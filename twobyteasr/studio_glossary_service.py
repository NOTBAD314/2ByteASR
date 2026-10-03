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


def preview_glossary_correction(project, cue_ids, snapshot, settings, *, cancel_token=None):
    import subtitle_core  # Initialize the legacy facade before its correction re-exports.
    from .service import CancellationToken
    from .runtime import RuntimeContext, activate_runtime_context
    from .asr_provider_snapshot import resolve_provider_snapshot
    from .models import SpeechSegment
    from .polishing import call_correction_api
    from .terminology import TermResolver, GlossarySnapshot
    from .studio_text_tools import TextOccurrence, cue_locked
    from .correction import split_items_for_api

    token = cancel_token or CancellationToken()
    token.raise_if_cancelled()
    frozen = copy.deepcopy(settings)
    provider = resolve_provider_snapshot(frozen, stage="polish")
    context = RuntimeContext(enable_domain_terms=bool(snapshot.libraries),
        enabled_glossary_ids=[x.id for x in snapshot.libraries], glossary_snapshot=snapshot,
        cancellation_token=token, asr_settings_snapshot=frozen,
        provider_snapshots={"polish": provider})
    wanted = set(cue_ids)
    locked = set((project.studio_state or {}).get("locked_cue_ids", ()))
    cues = [c for c in project.cues if c.id in wanted and not cue_locked(c, locked)]
    resolver = TermResolver(snapshot)
    segments = []
    for index, cue in enumerate(cues, 1):
        raw = cue.original_text or cue.text
        evidence = [project.asr_evidence.get(ref, {}) for ref in cue.evidence_refs]
        field = lambda key: "".join(dict.fromkeys(str(row.get(key) or "") for row in evidence))
        segments.append(SpeechSegment(index, cue.start_ms/1000, cue.end_ms/1000,
            resolver.resolve(raw).text, .0, [], speaker=cue.speaker_id,
            moss_text=field("moss_text"), firered_text=field("firered_text"),
            qwen_asr_text=field("qwen_asr_text"), firered_llm_text=field("firered_llm_text")))
    receipt = {"job_id": context.job_id, "kind": "current_glossary_text_review",
        "project_id": project.project_id, "parent_snapshot_digest":
            GlossarySnapshot.from_dict(project.generation_metadata.get("terminology_snapshot") or {}).digest,
        "snapshot": snapshot.to_dict(), "snapshot_summary": snapshot.summary(),
        "provider": provider.public_identity(), "asr_run": False, "audio_verified": False,
        "web_search_run": False, "successful_cues": 0, "fallback_cues": 0, "segments": []}
    proposed = {}
    with activate_runtime_context(context):
        batches = split_items_for_api(segments, max_cues=20)
        for number, batch in enumerate(batches, 1):
            token.raise_if_cancelled()
            first, last = batch[0].segment_id-1, batch[-1].segment_id
            result = call_correction_api(batch, list(snapshot.canonical_terms),
                "".join(s.text for s in segments[max(0, first-20):first])[-300:],
                "".join(s.text for s in segments[last:last+20])[:300],
                project.media.display_name or project.media.path, "", [], [], [],
                glossary_evidence=snapshot.evidence(), batch_index=number, batch_total=len(batches))
            proposed.update(result)
            receipt["successful_cues"] += len(getattr(result,"succeeded",set(result)))
            receipt["fallback_cues"] += len(getattr(result,"failures",{}))
            for segment in batch:
                receipt["segments"].append({"cue_id": cues[segment.segment_id-1].id,
                    "input_text": segment.text, "final_text": result.get(segment.segment_id,segment.text),
                    "detail": getattr(result,"details",{}).get(segment.segment_id,{})})
        token.raise_if_cancelled()
    hits = []
    for segment, cue in zip(segments, cues):
        final = proposed.get(segment.segment_id, segment.text)
        raw = cue.original_text or cue.text
        # An unchanged raw transcript is not a proposal to undo manual work.
        if final != cue.text and final != raw:
            reason = "当前词库 AI 校对建议（未核验原音）"
            if cue.original_text and cue.text != cue.original_text:
                reason += "；此条已有人工修改，请核对差异"
            hits.append(TextOccurrence(cue.id, cue.start_ms, cue.text, final,
                (0,len(cue.text)),reason=reason))
    receipt["proposed_cues"] = len(hits)
    receipt = json.loads(json.dumps(receipt, ensure_ascii=False))
    return GlossaryReviewPreview(tuple(hits), receipt)
