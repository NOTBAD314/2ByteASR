"""Read-only editorial projection of already analysed clips. Never persist ranks."""
from collections import defaultdict
from dataclasses import replace
from statistics import median
from uuid import uuid4

from ..glossary.creator_memory import Choice, HIGHLIGHT_TYPES, highlight_label


def topic(c):
    if c.origin == "manual" or not c.clip_range or "subtitle" not in c.evidence_kinds:
        return None
    if c.category in HIGHLIGHT_TYPES:
        return c.category
    from .highlight_links import event_trace
    trace = event_trace(c)
    if trace.get("setup_ref"):
        return "story"
    weights = trace.get("weights")
    if isinstance(weights,dict):
        if weights.get("laughter"):
            return "funny"
        if weights.get("sound_event") or weights.get("emotion"):
            return "reaction"
    return _shape(c)


def _shape(c):
    if "danmaku" in c.evidence_kinds:
        return "mixed"
    # Raw clips often carry category=other. Use existing evidence structure,
    # never the title, displayed position, speaker name or a new classifier.
    subtitles = [r for r in c.evidence if r.get("kind") == "subtitle"
                 and type(r.get("start_ms")) is int
                 and c.source_in_ms <= r["start_ms"] < c.source_out_ms]
    if len(subtitles) < 2:
        return "solo"
    if c.key_moment_ms is not None and not any(r["start_ms"] < c.key_moment_ms for r in subtitles):
        return "direct"
    return "dialogue"


def core(c):
    for row in c.evidence:
        if row.get("kind") != "subtitle" or not c.key_moment_ref or row.get("id") != c.key_moment_ref:
            continue
        start, end = row.get("start_ms"), row.get("end_ms")
        if (type(start) is int and type(end) is int and c.key_moment_ms == start
                and c.source_in_ms <= start < end <= c.source_out_ms):
            return start, end


def offer(project, candidate, action, series, *, original=None):
    """Only the review dialog can turn this transient offer into a saved choice."""
    # A trim may remove the setup itself. Learn against the pre-edit type.
    slot = topic(original or candidate)
    if not slot:
        return None
    if action == "keep":
        # Explicitly kept highlights use the existing positive category. Retain
        # compatibility with older memory readers and never infer from exposure.
        if candidate.status != "accepted":
            return None
        action = "accept"
    if action == "trim":
        key = core(candidate)
        if not key or not candidate.user_adjusted:
            return None
        lead = key[0] - candidate.source_in_ms
        tail = candidate.source_out_ms - key[1]
        if max(lead, tail) > 99999:
            return None
        action = f"trim:{lead}:{tail}"
    return Choice("highlight", slot, action, project.project_id, uuid4().hex,
                  "series" if series else "project", series)


def _adjust(c, key, lead, tail):
    # Never expand past known context or cut the quoted sentence in half.
    start = max(0, c.context_in_ms or 0, key[0] - lead)
    end = min(c.source_duration_ms, c.context_out_ms or c.source_out_ms, key[1] + tail)
    if not c.source_duration_ms or end - start < 40:
        return c
    for row in c.evidence:
        if row.get("kind") != "subtitle":
            continue
        left, right = row.get("start_ms"), row.get("end_ms")
        if type(left) is not int or type(right) is not int:
            continue
        if left < start < right:
            start = left
        if left < end < right:
            end = right
    if (start < (c.context_in_ms or 0) or end > min(c.source_duration_ms, c.context_out_ms or c.source_out_ms)
            or (start, end) == c.clip_range):
        return c
    return replace(c, source_in_ms=start, source_out_ms=end, boundary_refs=[])


def _protected_trim(c, key, lead, tail, items):
    from .highlight_links import event_trace
    trace = event_trace(c)
    if not trace:
        # Legacy local and reviewed AI cards may only have boundary refs.
        # Never adjust a remembered cut past the quoted start or final reply.
        if len(c.boundary_refs)==2:
            refs = [r for r in c.evidence if r.get("kind")=="subtitle"
                    and r.get("id") in c.boundary_refs]
            if len(refs)!=len(set(c.boundary_refs)):
                return c
            for edge in refs:
                lo,hi = edge.get("start_ms"),edge.get("end_ms")
                if not (type(lo) is int and type(hi) is int and
                        c.source_in_ms<=lo<hi<=c.source_out_ms):
                    return c
                lead = max(lead,key[0]-lo)
                tail = max(tail,hi-key[1])
        return _adjust(c,key,lead,tail)
    # Only move through measured silence. A single episode in a series cannot
    # redefine every other episode's pacing, and a linked setup is indivisible.
    samples = [i for i in items if i.target.startswith("trim:") or i.target in ("long","short","tail")]
    if (trace.get("prior_ref") or not samples or
            not any(i.scope=="project" for i in samples) and len({i.project for i in samples})<2):
        return c
    protected = trace.get("required")
    room = trace.get("room")
    if (not isinstance(protected,list) or protected!=list(c.clip_range) or
            not isinstance(room,list) or len(room)!=2 or any(type(x) is not int for x in room)):
        return c
    a,b = protected
    limit_left,limit_right = (max(0,min(750,x)) for x in room)
    lo = min(a,max(a-limit_left,key[0]-lead))
    hi = max(b,min(b+limit_right,key[1]+tail))
    return _adjust(c,key,key[0]-lo,hi-key[1])


def _balance(items):
    # Repeated clicks from a single episode cannot outweigh several independent
    # episodes. A split vote has no influence. Accumulate evidence by project.
    votes = defaultdict(int)
    for item in items:
        if item.target in ("accept","dislike"):
            votes[item.project] += 1 if item.target=="accept" else -1
    return sum((v>0)-(v<0) for v in votes.values())


def _pacing(items, key, old):
    """A short-cut preference can rank concise stories without deleting their context."""
    durations = defaultdict(list)
    for item in items:
        if item.target.startswith("trim:"):
            _,a,b = item.target.split(":")
            durations[item.project].append((int(a),int(b)))
    if not durations or (len(durations)<2 and not any(i.scope=="project" for i in items)):
        return None
    # Each episode contributes at most one timing estimate. Ignore conflicting
    # evidence rather than averaging two incompatible editing conventions.
    by_episode = [(median(a for a,_ in samples),median(b for _,b in samples))
                  for samples in durations.values()]
    lead,tail = (round(median(seq)) for seq in zip(*by_episode))
    deviation = median(abs(a-lead)+abs(b-tail) for a,b in by_episode)
    if deviation>1000:
        return ()
    distance = abs((key[0]-old[0])-lead)+abs((old[1]-key[1])-tail)
    return lead,tail,.016/(1+distance/1500)


def _nearby(ranked):
    """Bound rank drift even when many saved votes agree on one category."""
    result = ranked[:]
    origin = {old:pos for pos,(_,old,_) in enumerate(ranked)}
    for _ in range(2):
        for i in range(len(result)-1):
            left,a,x = result[i]
            right,b,y = result[i+1]
            if right<=left or x.score-y.score>.3:
                continue
            if i+1-origin[a]>2 or origin[b]-i>2:
                continue
            result[i],result[i+1]=result[i+1],result[i]
    return result


def project_choices(rows, choices):
    """Stable preference groups, with fixed slots for pending and human decisions."""
    from .highlight_links import event_trace
    groups = defaultdict(list)
    for item in choices:
        # Older rough-cut choices only transfer for an exact known category.
        if item.kind == "cut":
            target = {"keep": "accept", "remove": "dislike"}.get(item.target)
            if not target or item.source not in HIGHLIGHT_TYPES:
                continue
            item = replace(item, kind="highlight", target=target)
        if item.kind == "highlight":
            groups[item.source].append(item)
    if not groups:
        return rows, {}
    slots, ranked, reasons = [], [], {}
    traced = any(event_trace(c) for c in rows)
    # Rank only inside comparable evidence bands. Keep the unpersonalized
    # order when votes cancel; never edit the underlying candidate or score.
    influenced = False
    for index, c in enumerate(rows):
        if c.status != "suggested" or c.user_adjusted or c.user_confirmed or c.range_status != "suggested":
            continue
        slot = topic(c)
        if not slot:
            continue
        slots.append(index)
        items = groups.get(slot, ())
        # Old episodes recorded dialogue/mixed shapes before the new event
        # analysis existed. Use that signal only when no specific lesson exists.
        if not items and event_trace(c):
            items = groups.get(_shape(c), ())
        local = [i for i in items if i.scope == "project"]
        items = local or items
        vote = 0
        pace = 0.
        key = core(c)
        leads, tails, notes = [], [], []
        for item in items:
            target = item.target
            notes.append(highlight_label(item))
            if target in ("accept", "dislike"):
                vote += 1 if target == "accept" else -1
            elif key:
                lead, tail = key[0] - c.source_in_ms, c.source_out_ms - key[1]
                if target.startswith("trim:"):
                    _, left, right = target.split(":")
                    leads.append(int(left))
                    tails.append(int(right))
                elif target == "tail":
                    tails.append(max(0, tail - 1000))
                    vote -= int(tail > 1000)
                elif target == "long":
                    leads.append(max(0, lead - 1000))
                    vote -= int(lead > 1000)
                elif target == "short":
                    leads.append(lead + 1000)
                    vote -= int(lead < 2000)
        if traced:
            vote = _balance(items)
            influenced |= bool(vote)
        if notes:
            scope = "本工程" if local else "系列 " + items[0].series
            priority = "优先推荐" if vote > 0 else "降低优先级" if vote < 0 else "保持原优先级"
            why = f"{scope} · {'、'.join(dict.fromkeys(notes))} · {priority}"
            if key and (leads or tails):
                old = c.clip_range
                estimate = _pacing(items,key,old) if event_trace(c) else None
                if estimate == ():
                    why += " · 剪点偏好有分歧，不调整"
                else:
                    lead = round(median(leads)) if leads else key[0]-old[0]
                    tail = round(median(tails)) if tails else old[1]-key[1]
                    if estimate:
                        lead,tail,pace = estimate
                        why += " · 按完整片段与惯用节奏的接近程度排序"
                        influenced = True
                    c = _protected_trim(c,key,lead,tail,items)
                if event_trace(c) and c.clip_range==old:
                    why += " · 保留完整事件，剪点不变"
                why += (f" · 铺垫 {(key[0]-old[0])/1000:g}→{(key[0]-c.source_in_ms)/1000:g} 秒"
                        f" · 收尾 {(old[1]-key[1])/1000:g}→{(c.source_out_ms-key[1])/1000:g} 秒")
            reasons[c.id] = why
        if traced:
            link = event_trace(c)
            boost = .045*vote/(1+abs(vote)) + pace
            # Scaled local preference may resolve close calls, never promote
            # unverified evidence above a complete exchange.
            rank = (bool(link), c.score + boost)
        else:
            rank = (True, vote)
        ranked.append((rank,index,c))
    result = list(rows)
    ordered = ranked if traced and not influenced else _nearby(ranked)
    for dest, (_, old, c) in zip(slots, ordered):
        result[dest] = c
        if dest != old:
            reasons[c.id] = reasons.get(c.id, "其他候选的偏好改变了顺序") + f" · 第 {old+1}→{dest+1} 位"
    return result, reasons
