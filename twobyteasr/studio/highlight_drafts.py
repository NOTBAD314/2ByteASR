"""Project existing event evidence onto the StoryPlan and OUTPUTS-22 clocks."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from ..timeline.studio_edit_sequence import sequence_of
from .highlight_evidence import clock, source_project
from .highlight_links import context_clip, event_trace, source_index, verify_source
from .highlight_quality import clean


def selected(project, suggestions=(), *, view=None):
    """No implicit change in acceptance. Preview the offered rows only when the bin is empty."""
    all_rows = sequence_of(project).clip_candidates
    rows = [c for c in all_rows if c.status=="accepted"]
    if not rows:
        live = {c.id:c for c in all_rows if c.status=="suggested"}
        for c in suggestions:
            original = live.get(c.id)
            if (original is None or c.status!="suggested" or not event_trace(c)
                    or original.source_path!=c.source_path or original.evidence!=c.evidence
                    or c.key_moment_ref!=original.key_moment_ref):
                raise ValueError("推荐内容已变化，请重新打开")
            if c.clip_range != original.clip_range:
                trace = event_trace(original)
                room = trace.get("room")
                if (not original.clip_range or trace.get("prior_ref")
                        or original.user_adjusted or original.user_confirmed
                        or not isinstance(room,list) or len(room)!=2
                        or not all(type(x) is int for x in room)
                        or not 0<=original.source_in_ms-c.source_in_ms<=min(room[0],750)
                        or not 0<=c.source_out_ms-original.source_out_ms<=min(room[1],750)):
                    raise ValueError("建议剪点已经变化，请重新打开")
            rows.append(c)
    if not any(event_trace(c) for c in rows):
        return rows, {}
    from ..media.danmaku_binding import normalized_source
    if view is None:
        view = source_project(project)
    index = source_index(view)
    source = normalized_source(view.media.path)
    ignored = [c.clip_range for c in all_rows if c.status=="ignored" and c.clip_range
               and normalized_source(c.source_path or view.media.path)==source]
    spans = {c.clip_range:c for c in rows}
    result, parent = [], {}
    for c in rows:
        verify_source(view,c,index=index)
        extra = context_clip(c)
        if extra:
            a,b = extra.clip_range
            if any(x<b and y>a for x,y in ignored):
                raise ValueError("所需前因已被忽略，请先核对原片或手动设置剪点")
            if extra.clip_range not in spans:
                spans[extra.clip_range] = extra
                result.append(extra)
            parent[c.id] = spans[extra.clip_range].id
        result.append(c)
    return result, parent


def group_traced(ordered, parents):
    from .highlight_story import StoryBeat
    groups, duplicates, seen = {}, {}, {}
    prior = set(parents.values())
    members = set(prior)
    for c in ordered:
        if c.id in prior:
            roles, reason = ("前因",), "铺垫 · "+c.title
        else:
            trace = event_trace(c)
            if not trace:
                continue
            members.add(c.id)
            roles = tuple(dict.fromkeys(
                "转折" if r["role"]=="反转" else r["role"] for r in c.evidence
                if r.get("role") and c.source_in_ms<=r["start_ms"]<c.source_out_ms))
            reason = c.clip_reason
            if "转折" in roles and "反应" in roles and "结果" not in roles:
                roles = (*roles,"结果")
            signature = clean("".join(r.get("text","") for r in c.evidence
                                        if r.get("kind")=="subtitle" and r.get("role")))
            if len(signature)>=10 and signature in seen and c.id not in parents:
                duplicates[c.id] = seen[signature]
            elif signature:
                seen[signature] = c.id
        event = parents.get(c.id,c.id)
        requires = (parents[c.id],) if c.id in parents else ()
        beat = StoryBeat(c,event,roles,requires,reason,"",False)
        groups.setdefault(event,[]).append(beat)
    return members,groups,duplicates


def split_proposals(plan):
    """Offer balanced, non-overlapping parts. Never split an event or reassign a pinned beat."""
    if plan.problems or any(b.pinned for b in plan.beats):
        return []
    groups = defaultdict(list)
    for b in plan.beats:
        groups[b.event].append(b)
    if len(groups)<2:
        return []
    count = min(3, max(2,(len(groups)+2)//3))
    buckets = [[] for _ in range(count)]
    duration = [0]*count
    for group in sorted(groups.values(),key=lambda g:-max(b.candidate.score for b in g)):
        dest = min(range(count),key=lambda i:duration[i])
        buckets[dest].extend(group)
        duration[dest] += sum(b.candidate.source_out_ms-b.candidate.source_in_ms for b in group)
    result = []
    for i,members in enumerate(buckets):
        main = max((b.candidate for b in members),
                   key=lambda c:(c.score,bool(event_trace(c))))
        title = main.title if len(main.title)<=24 else main.title[:23]+"…"
        result.append((f"短片 {i+1} · {clock(duration[i])} · {title}",
                       tuple(b.candidate.id for b in members)))
    return result


def frame_windows(plan):
    """Use real event PTS via the same cover sampler used by the final output."""
    from ..exports.story_chapters import from_plan
    rows = []
    at = 0
    for i,p in enumerate(from_plan(plan)["parts"]):
        a,b = p["span"]
        rows.append(dict(index=i,event=p["event"],start=a,end=b,at=at,finish=at+b-a,
                         title=p["marks"][0]["title"],focus=p["focus"]))
        at += b-a
    return rows


def confirm(plan):
    """Called only by the explicit post-preview commit buttons; no project mutations."""
    if plan.problems:
        raise ValueError(plan.problems[0])
    return replace(plan,beats=tuple(replace(b,candidate=replace(b.candidate,status="accepted"))
                                    for b in plan.beats))
