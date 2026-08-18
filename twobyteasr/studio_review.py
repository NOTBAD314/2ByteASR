"""Deterministic review-risk scoring for Subtitle Studio cues."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
import re
from typing import Any, Mapping

from .studio_project import StudioCue, SubtitleProject


@dataclass(frozen=True)
class CueReviewRisk:
    cue_id: str
    score: int
    level: str
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["reasons"] = list(self.reasons)
        return payload


def _normalized(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def _evidence_values(project: SubtitleProject, cue: StudioCue) -> tuple[set[str], list[float]]:
    texts: set[str] = set()
    confidences: list[float] = []
    for reference in cue.evidence_refs:
        row = project.asr_evidence.get(reference, {})
        if not isinstance(row, Mapping):
            continue
        for key, value in row.items():
            name = str(key).lower()
            if name == "text" or name.endswith("_text"):
                normalized = _normalized(value)
                if normalized:
                    texts.add(normalized)
            if "confidence" in name:
                try:
                    confidence = float(value)
                except (TypeError, ValueError):
                    continue
                if 0.0 <= confidence <= 1.0:
                    confidences.append(confidence)
    return texts, confidences


def analyze_review_risks(project: SubtitleProject) -> dict[str, CueReviewRisk]:
    """Score cues using timing, readability, edit, and evidence signals."""
    ordered = sorted(project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id))
    overlaps: set[str] = set()
    short_gaps: set[str] = set()
    for left, right in zip(ordered, ordered[1:]):
        if right.start_ms < left.end_ms:
            overlaps.update((left.id, right.id))
        elif right.start_ms - left.end_ms < 80:
            short_gaps.update((left.id, right.id))

    result: dict[str, CueReviewRisk] = {}
    for cue in project.cues:
        score = 0
        reasons: list[str] = []
        duration_ms = cue.end_ms - cue.start_ms
        visible_chars = len(re.sub(r"\s+", "", cue.text))
        cps = visible_chars / max(0.001, duration_ms / 1000)

        if not cue.text.strip():
            score += 100
            reasons.append("空字幕")
        if cue.id in overlaps:
            score += 60
            reasons.append("时间轴重叠")
        if duration_ms < 400:
            score += 30
            reasons.append("时长过短")
        elif duration_ms > 7_000:
            score += 25
            reasons.append("时长过长")
        if cps > 20:
            score += 55
            reasons.append(f"阅读速度过快 {cps:.1f} 字/秒")
        elif cps > 15:
            score += 25
            reasons.append(f"阅读速度偏快 {cps:.1f} 字/秒")
        if max((len(line) for line in cue.text.splitlines()), default=0) > 28:
            score += 20
            reasons.append("单行过长")
        if cue.id in short_gaps:
            score += 15
            reasons.append("字幕间隔过短")

        evidence_texts, confidences = _evidence_values(project, cue)
        if len(evidence_texts) > 1:
            score += 45
            reasons.append("多模型文本不一致")
        if confidences:
            confidence = min(confidences)
            if confidence < 0.5:
                score += 60
                reasons.append(f"低置信度 {confidence:.0%}")
            elif confidence < 0.75:
                score += 25
                reasons.append(f"置信度偏低 {confidence:.0%}")

        if cue.original_text and cue.text != cue.original_text:
            similarity = SequenceMatcher(None, _normalized(cue.original_text), _normalized(cue.text)).ratio()
            if similarity < 0.55:
                score += 25
                reasons.append("相对原始识别改动较大")

        level = "high" if score >= 60 else "suggested" if score >= 25 else "confident"
        result[cue.id] = CueReviewRisk(cue.id, score, level, tuple(reasons))
    return result


def store_review_risks(project: SubtitleProject) -> dict[str, CueReviewRisk]:
    risks = analyze_review_risks(project)
    project.studio_state["review_risks"] = {
        cue_id: risk.to_dict() for cue_id, risk in risks.items()
    }
    return risks
