"""Distinguish source acoustic overlap from editorial display tails.

Unknown evidence is retained for review. No text, speaker, or cue is removed.
"""
from __future__ import annotations


def classify_overlap(left_spans, right_spans):
    if not left_spans or not right_spans:
        return "uncertain"
    if any(min(b, d) > max(a, c) for a, b in left_spans for c, d in right_spans):
        return "acoustic"
    if max(b for _, b in left_spans) <= min(a for a, _ in right_spans):
        return "display_compensation"
    if max(b for _, b in right_spans) <= min(a for a, _ in left_spans):
        return "display_compensation"
    return "uncertain"


def protect_intervals(rows, acoustic):
    """Return end-only changes and a pre-change cross-speaker overlap audit."""
    ends = {row["id"]: row["end_ms"] for row in rows}
    audit = []
    ordered = sorted(rows, key=lambda row: (row["start_ms"], row["end_ms"], row["id"]))
    for index, left in enumerate(ordered):
        for right in ordered[index+1:]:
            if right["start_ms"] >= left["end_ms"]:
                break
            a, b = acoustic.get(left["id"], []), acoustic.get(right["id"], [])
            kind = classify_overlap(a, b)
            if left["speaker"] != right["speaker"]:
                audit.append({"left": left["id"], "right": right["id"], "classification": kind,
                              "left_acoustic": a, "right_acoustic": b,
                              "overlap_ms": min(left["end_ms"], right["end_ms"]) - right["start_ms"]})
            if kind == "display_compensation" and a and b and max(end for _, end in a) <= min(start for start, _ in b):
                if right["start_ms"] > left["start_ms"]:
                    ends[left["id"]] = min(ends[left["id"]], right["start_ms"])
    return {row["id"]: ends[row["id"]] for row in rows if ends[row["id"]] != row["end_ms"]}, audit


def project_acoustics(project, cue):
    spans = []
    for ref in cue.evidence_refs:
        row = project.asr_evidence.get(ref, {})
        if "acoustic_start_ms" in row and "acoustic_end_ms" in row:
            a, b = row["acoustic_start_ms"], row["acoustic_end_ms"]
        elif (row.get("firered_end", 0) > row.get("firered_start", 0)
              and row.get("firered_alignment_confidence", 0) >= 0.65
              and "degraded" not in str(row.get("final_timing_owner", "")).lower()):
            a, b = round(row["firered_start"]*1000), round(row["firered_end"]*1000)
        elif row.get("moss_end", 0) > row.get("moss_start", 0):
            a, b = round(row["moss_start"]*1000), round(row["moss_end"]*1000)
        else:
            continue
        if b > a:
            spans.append((a, b))
    return sorted(set(spans))


def protect_project_display_tails(project):
    rows = [dict(id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms, speaker=cue.speaker_id) for cue in project.cues]
    acoustic = {cue.id: project_acoustics(project, cue) for cue in project.cues}
    changes, audit = protect_intervals(rows, acoustic)
    for cue in project.cues:
        if cue.id in changes:
            cue.end_ms = changes[cue.id]
    project.generation_metadata["display_overlap_audit"] = {
        "pairs_before": audit, "changed_ends": changes,
        "counts": {name: sum(pair["classification"] == name for pair in audit)
                   for name in ("display_compensation", "acoustic", "uncertain")},
        "source": "MOSS fallback / available FireRed evidence; identity not inferred",
    }
    return audit


def protect_runtime_display_tails(cues, segments):
    if not segments:
        return []  # No source evidence: leave timing unchanged for review.
    rows = [dict(id=str(cue.cue_id), start_ms=round(cue.start*1000), end_ms=round(cue.end*1000), speaker=cue.speaker)
            for cue in cues]
    acoustic = {}
    for cue in cues:
        spans = []
        for segment in segments:
            if segment.speaker != cue.speaker or segment.end <= cue.start or segment.start >= cue.end:
                continue
            firered = (getattr(segment, "firered_alignment_confidence", 0) >= .65
                       and "degraded" not in str(getattr(segment, "final_timing_owner", "")).lower()
                       and getattr(segment, "firered_end", 0) > getattr(segment, "firered_start", 0))
            a = getattr(segment, "firered_start", 0) if firered else getattr(segment, "moss_start", 0)
            b = getattr(segment, "firered_end", 0) if firered else getattr(segment, "moss_end", 0)
            if b > a:
                spans.append((round(a*1000), round(b*1000)))
        acoustic[str(cue.cue_id)] = spans
    changes, audit = protect_intervals(rows, acoustic)
    for cue in cues:
        if str(cue.cue_id) in changes:
            cue.end = changes[str(cue.cue_id)] / 1000
    return audit
