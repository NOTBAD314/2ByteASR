"""Attach local, time-scoped picture suggestions to a detached recognition result."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from ..glossary.terminology import GlossarySnapshot
from ..subtitle_rules.multimodal_context import CaptionSpan, recommend_layout
from ..timeline.studio_edit_sequence import projected_cues
from .visual_glossary_bridge import analyze_project


@dataclass(frozen=True)
class PictureSuggestion:
    cue_id: str
    start_ms: int
    end_ms: int
    bottom_ratio: float
    spelling: str
    terms: tuple[str, ...]


def picture_suggestions(project, context, glossary, *, protected=()):
    """A text proposal must be backed by a visual hit for this cue only."""
    cues = projected_cues(project)
    protected = set(protected)
    spans = [CaptionSpan(c.id, c.start_ms, c.end_ms, c.speaker_id, c.id in protected) for c in cues]
    layout = recommend_layout(context, spans)
    snapshot = GlossarySnapshot.from_dict(project.generation_metadata.get("terminology_snapshot") or {})
    script = (project.generation_metadata.get("language") or {}).get("script") or "zh-Hans"
    suggestions = []
    for span, cue, rec in zip(spans, cues, layout, strict=True):
        if span.protected:
            continue
        check = glossary.for_caption(cue.start_ms, cue.end_ms, cue.text, snapshot=snapshot, script=script)
        hits = check.resolution.hits
        spelling = ""
        if (check.resolution.text != cue.text and hits
                and all(h.reason == "visual_suggestion" for h in hits)):
            spelling = check.resolution.text
        if (not check.terms and not rec.bottom_ratio
                and (rec.start_ms, rec.end_ms) == (cue.start_ms, cue.end_ms)):
            continue
        suggestions.append(PictureSuggestion(
            cue.id, rec.start_ms, rec.end_ms, rec.bottom_ratio, spelling,
            tuple(dict.fromkeys(t.text for t in check.terms))))
    return tuple(suggestions)


def delivery_review(project, *, cancelled=lambda: False, backend=None):
    """Finalization advice only. Never persist full frames or a second transcript."""
    context, glossary = analyze_project(project, ocr=True, backend=backend, cancelled=cancelled)
    suggestions = picture_suggestions(project, context, glossary)
    return dict(cuts_ms=list(context.cuts_ms), frames=context.frame_count,
                ocr=glossary.status, ocr_calls=glossary.ocr_calls,
                failed_clips=list(context.failed_clips), terms=[asdict(t) for t in glossary.terms],
                suggestions=[asdict(s) for s in suggestions])
