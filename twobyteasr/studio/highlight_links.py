"""Source-backed event annotations on the existing subtitle evidence.

The primary cut is always a single playable range. A distant setup is a second,
explicit source reference, never the bounding interval between two excerpts.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from ..media.recording_identity import file_identity
from ..media.danmaku_binding import normalized_source
from .highlight_evidence import stable_id


@dataclass(frozen=True)
class Episode:
    first: int
    key: int
    last: int
    reason: str
    score: float
    setup: int | None = None
    relation: str = ""
    semantic: float = 0.
    prior: int | None = None
    turns: int = 0
    twist: bool = False
    lead: int | None = None

    def members(self):
        if self.lead is not None:
            yield self.lead
        if self.prior is not None:
            yield self.prior
        yield from range(self.first, self.last + 1)


def annotate(project, local, rows):
    """Keep only quotes actually belonging to this explanation, on the source clock."""
    from .highlight_quality import SETUP, TURN
    from .highlight_signals import CHANGE, EXPECT
    event = local.episode
    cues = project.cues
    members = list(event.members())
    by_index = {}
    for i in members:
        c = cues[i]
        if i == event.key:
            role = "反转" if event.twist else "结果"
        elif i == members[0]:
            role = "前因"
        elif i < event.key:
            role = "铺垫"
        elif i == event.last:
            role = "反应"
        elif TURN.search(c.text) or CHANGE.search(c.text):
            role = "反转"
        elif SETUP.search(c.text) or EXPECT.search(c.text):
            role = "铺垫"
        else:
            role = "结果"
        by_index[i] = dict(id=f"s:{c.id}:{c.start_ms}:{c.end_ms}", kind="subtitle",
                           start_ms=c.start_ms, end_ms=c.end_ms, text=c.text,
                           speaker_id=c.speaker_id, role=role, source_path=project.media.path)
    before = cues[event.first-1].end_ms if event.first else 0
    after = cues[event.last+1].start_ms if event.last+1 < len(cues) else project.media.duration_ms
    trace = dict(room=[max(0,local.start_ms-before), max(0,after-local.end_ms)], reason=event.reason, relation=event.relation, speaker_turns=event.turns,
                 weights=local.contributions, observations=local.observations,
                 required=[local.start_ms, local.end_ms], stamp=local.source_stamp,
                 setup_ref=by_index[event.setup]["id"] if event.setup is not None else "",
                 prior_ref=by_index[event.prior]["id"] if event.prior is not None else "",
                 question_ref=by_index[event.lead]["id"] if event.lead is not None else "")
    by_index[event.key]["event_link"] = trace
    # Do not make an unrelated comment in the ±45 s search window part of a quote.
    key = cues[event.key].start_ms
    crowd = [r for r in rows if r["kind"] == "danmaku" and key <= r["start_ms"] <= key + 8000]
    return [*by_index.values(), *crowd]


def event_trace(candidate):
    if candidate.origin != "local" or not candidate.key_moment_ref or not candidate.clip_range:
        return {}
    for row in candidate.evidence:
        if (row.get("kind") == "subtitle" and row.get("id") == candidate.key_moment_ref
                and row.get("start_ms") == candidate.key_moment_ms):
            link = row.get("event_link")
            if isinstance(link, dict):
                return link
    return {}


def source_ranges(candidate):
    """Project a verified link. Ignore arbitrary extra intervals from loaded data."""
    if not candidate.clip_range:
        return ()
    one = (candidate.clip_range,)
    trace = event_trace(candidate)
    prior = trace.get("prior_ref")
    if not prior or candidate.user_adjusted or candidate.user_confirmed or candidate.range_status != "suggested":
        return one
    if prior != trace.get("setup_ref") or trace.get("required") != list(candidate.clip_range):
        return one
    setup = next((r for r in candidate.evidence if r.get("id") == prior), None)
    if not setup or setup.get("kind") != "subtitle" or setup.get("role") not in ("前因","铺垫"):
        return one
    lo, hi = setup.get("start_ms"), setup.get("end_ms")
    if (type(lo) is not int or type(hi) is not int or not 0 <= lo < hi < candidate.source_in_ms
            or not 40 <= hi-lo <= 30000 or not candidate.source_path
            or setup.get("source_path") != candidate.source_path or not setup.get("text")):
        return one
    first = trace.get("question_ref")
    if first:
        question = next((r for r in candidate.evidence if r.get("id")==first),None)
        if not question or question.get("role")!="前因" or question.get("kind")!="subtitle":
            return one
        begin,end = question.get("start_ms"),question.get("end_ms")
        if (type(begin) is not int or type(end) is not int or not 0<=begin<end<=lo
                or lo-end>=1800 or hi-begin>30000 or question.get("source_path")!=candidate.source_path):
            return one
        lo = begin
    return ((lo, hi), *one)


def verify_source(view, candidate, *, index=None):
    """Reject stale speech, a same-name replacement or a source switch before use."""
    trace = event_trace(candidate)
    if not trace:
        return
    stamp = trace.get("stamp")
    if (normalized_source(candidate.source_path) != normalized_source(view.media.path)
            or candidate.source_duration_ms != view.media.duration_ms
            or "stamp" not in trace or stamp != file_identity(view.media.path)):
        raise ValueError("原片已更换，请重新分析。")
    index = index if index is not None else source_index(view)
    for r in candidate.evidence:
        if r.get("kind") != "subtitle" or not r.get("role"):
            continue
        expected = (r.get("start_ms"), r.get("end_ms"), r.get("text"), r.get("speaker_id"))
        if not isinstance(r.get("id"), str) or index.get(r["id"]) != expected:
            raise ValueError("原片字幕或说话人已变化，请重新分析。")
    if (trace.get("prior_ref") and not candidate.user_adjusted and not candidate.user_confirmed
            and len(source_ranges(candidate)) != 2):
        raise ValueError("前因引用不完整，请重新分析。")


def source_index(view):
    return {f"s:{c.id}:{c.start_ms}:{c.end_ms}": (c.start_ms, c.end_ms, c.text, c.speaker_id)
            for c in view.cues}


def context_clip(candidate):
    """Materialize only in a reviewed plan, never insert a suggested clip into a project."""
    spans = source_ranges(candidate)
    if len(spans) != 2:
        return None
    lo, hi = spans[0]
    prior = event_trace(candidate)["prior_ref"]
    row = next(r for r in candidate.evidence if r.get("id") == prior)
    refs = (event_trace(candidate).get("question_ref") or prior, prior)
    quotes = [dict(r) for r in candidate.evidence if r.get("id") in refs]
    return replace(candidate, id="setup-" + stable_id(candidate.source_path, lo, hi),
                   source_in_ms=lo, source_out_ms=hi, signal_in_ms=lo, signal_out_ms=hi,
                   context_in_ms=lo, context_out_ms=hi, key_moment_ms=row["start_ms"], key_moment_ref=prior,
                   evidence=quotes, boundary_refs=list(refs), danmaku_signal={},
                   title="「" + row["text"][:32] + "」", quotes=[], risk_notes=[],
                   reason="交代后续回收所需的前因", clip_reason="交代后续回收所需的前因")


def describe(candidate, format_range):
    trace = event_trace(candidate)
    if not trace:
        return ""
    spans = source_ranges(candidate)
    if len(spans) == 2:
        lo, hi = spans[0]
        return f"先播前因 {format_range(lo,hi)}，再接上方片段"
    return "含前因与回收" if trace.get("setup_ref") and not candidate.user_adjusted else ""
