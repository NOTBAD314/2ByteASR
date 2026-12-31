"""Chapter edits owned by one OUTPUTS-22 film, anchored to source occurrences."""
from collections import defaultdict, deque
from copy import deepcopy
from fractions import Fraction
from uuid import uuid4

from .output_delivery import ranges

RATES = (.25, .5, .75, 1., 1.25, 1.5, 2., 3., 4.)


def plain_text(rows):
    """Plain text for a description. Floor once, never round a boundary forward."""
    lines = []
    for i, row in enumerate(rows, 1):
        seconds = max(0, int(row["start_ms"])) // 1000
        hours, seconds = divmod(seconds, 3600)
        stamp = f"{seconds//60:02d}:{seconds%60:02d}"
        if hours:
            stamp = f"{hours:02d}:"+stamp
        title = " ".join(str(row.get("title") or "").split()) or f"第 {i} 章"
        lines.append(f"{stamp} {title}")
    return "\n".join(lines)


def _mark(title="", *, identity=None):
    return dict(id=identity or uuid4().hex, title=" ".join(title.split())[:40], manual=False, locked=False)


def _part(a, b, *, beat=None, marker=None, uid=None):
    uid = uid or uuid4().hex
    title = beat.candidate.title if beat else ""
    moment = beat.candidate.key_moment_ms if beat else None
    anchor = dict(marker or _mark(title), at=[a,1])
    return dict(uid=uid, span=[a,b], rate=1., event=beat.event if beat else uid,
                candidate=beat.candidate.id if beat else "", pinned=bool(beat and beat.pinned),
                focus=moment if moment is not None and a<=moment<b else a, marks=[anchor])


def from_plan(plan):
    """An occurrence ID, not (in, out) or the list position, owns every override."""
    parts = []
    for beat in plan.beats:
        previous = parts[-1] if parts and parts[-1]["event"]==beat.event else None
        parts.append(_part(*beat.candidate.clip_range, beat=beat,
                           marker=previous["marks"][0] if previous else None))
    return dict(version=1, parts=parts)


def _metadata(state):
    if "story" in state:
        return deepcopy(state["story"])
    # Old sidecars stay byte-identical on preview. IDs are stable until the first explicit edit.
    parts = [_part(a,b,uid=f"part-{i}",marker=_mark(identity=f"chapter-{i}"))
             for i,(a,b) in enumerate(ranges(state))]
    return dict(version=1, parts=parts)


def span_ms(part):
    start, end = part["span"]
    return round(Fraction(end-start)/Fraction(str(part["rate"])))


def _project(mark, part, start, length):
    a,b = part["span"]
    return start+round((Fraction(*mark["at"])-a)*length/(b-a))


def _validate_parts(story, intervals):
    if not isinstance(story, dict) or story.get("version")!=1 or type(story.get("bar",False)) is not bool:
        raise ValueError("无法识别成片章节版本")
    parts = story["parts"]
    if not isinstance(parts,list) or len(intervals)!=len(parts):
        raise ValueError("章节与片段数量不符")
    seen, titles = set(), {}
    for p,span in zip(parts, intervals):
        if (not isinstance(p["uid"],str) or not p["uid"] or p["uid"] in seen
                or p["span"]!=list(span) or type(p["rate"]) not in (float,int)
                or p["rate"] not in RATES or span_ms(p)<50
                or not isinstance(p["event"],str) or not isinstance(p["candidate"],str)
                or type(p["pinned"]) is not bool or type(p["focus"]) is not int
                or not span[0]<=p["focus"]<span[1]):
            raise ValueError("片段来源或速度无效，不能保存章节")
        seen.add(p["uid"])
        if not isinstance(p["marks"],list) or not p["marks"] or p["marks"][0]["at"]!=[span[0],1]:
            raise ValueError("片段缺少章首")
        prev = -1
        length = span_ms(p)
        for m in p["marks"]:
            if (not isinstance(m["id"],str) or not m["id"] or not isinstance(m["title"],str)
                    or len(m["title"])>40 or type(m["locked"]) is not bool or type(m["manual"]) is not bool
                    or len(m["at"])!=2 or any(type(n) is not int for n in m["at"]) or m["at"][1]<=0
                    or not span[0]<=Fraction(*m["at"])<span[1]):
                raise ValueError("章节信息无效")
            at = _project(m,p,0,length)
            if not prev<at<length:
                raise ValueError("变速后章节过短，请先调整分界")
            prev = at
            title = m["title"],m["locked"],m["manual"]
            if titles.setdefault(m["id"],title)!=title:
                raise ValueError("章节标题冲突")


def validate(story, intervals):
    try:
        _validate_parts(story, intervals)
    except (KeyError, TypeError, IndexError, ArithmeticError) as exc:
        raise ValueError("成片章节信息不完整") from exc


def _mapping(parts, intervals, order):
    if order is not None:
        used = [i for i in order if i is not None]
        if (len(order)!=len(intervals) or any(type(i) is not int or not 0<=i<len(parts) for i in used)
                or len(set(used))!=len(used)):
            raise ValueError("片段次序与原清单不符")
        return order
    old = defaultdict(deque)
    fresh = [tuple(pair) for pair in intervals]
    for i,p in enumerate(parts):
        old[tuple(p["span"])].append(i)
    if [tuple(p["span"]) for p in parts]==fresh:
        return list(range(len(parts)))
    for span, uses in old.items():
        if len(uses)>1 and fresh.count(span)!=len(uses):
            raise ValueError("同一片段有多个副本，请从片段列表指定要修改的项")
    result = [old[pair].popleft() if old[pair] else None for pair in fresh]
    # A single in-place trim can be inferred only when no other occurrence could own it.
    unmatched = [i for q in old.values() for i in q]
    if len(parts)==len(fresh) and len(unmatched)==1 and result[unmatched[0]] is None:
        i = unmatched[0]
        a,b = fresh[i]
        left,right = parts[i]["span"]
        if min(right,b)>max(left,a):
            result[i] = i
    return result


def reconcile(old, state, order=None):
    """Re-project surviving markers after OUTPUTS-22 editing, including repeated source ranges."""
    story = _metadata(old)
    parts = story["parts"]
    spans = ranges(state)
    mapping = _mapping(parts, spans, order)
    # A moved/deleted pin is never an incidental consequence of editing another row.
    positions = {original:n for n,original in enumerate(mapping) if original is not None}
    for i,p in enumerate(parts):
        if not p["pinned"]:
            continue
        if (i not in positions or list(spans[positions[i]])!=p["span"]
                or any((j<i)!=(n<positions[i]) for j,n in positions.items() if j!=i)):
            raise ValueError("保留钉选片段的起止和顺序。请先在章节与封面中解除钉选")
    kept, identities = [], set()
    for (a,b),index in zip(spans,mapping):
        if index is None:
            kept.append(_part(a,b))
            continue
        p = parts[index]
        if p["span"]!=[a,b]:
            marks = p["marks"]
            prior = [m for m in marks if Fraction(*m["at"])<=a]
            left = prior[-1] if prior else marks[0]
            p["marks"] = [dict(left, at=[a,1])] + [m for m in marks if a<Fraction(*m["at"])<b]
            p["span"] = [a,b]
            if not a<=p["focus"]<b:
                p["focus"] = a
        kept.append(p)
        identities.update(m["id"] for m in p["marks"])
    locked = {m["id"] for p in old["story"]["parts"] for m in p["marks"] if m["locked"]}
    if locked-identities:
        raise ValueError("此操作将移除锁定章节，请先解锁")
    # A previously continuous chapter may now resume after an unrelated event.
    # Separate its occurrences so renaming one can never rename the other.
    seen, last, current = set(), None, None
    for p in kept:
        for m in p["marks"]:
            key = m["id"]
            if key!=last:
                current = uuid4().hex if key in seen else key
                seen.add(key)
                last = key
            m["id"] = current
    story["parts"] = kept
    return story


def _positions(story, sequence):
    if len(story["parts"]) != len(sequence.segments):
        raise ValueError("成片剪辑已变化，请刷新章节")
    for index,(part,segment) in enumerate(zip(story["parts"],sequence.segments)):
        if [segment.source_in_ms,segment.source_out_ms]!=part["span"]:
            raise ValueError("成片与章节引用了不同区间")
        for mark in part["marks"]:
            yield index, mark, _project(mark,part,segment.timeline_in_ms,segment.duration_ms)


def rows_for(story, sequence):
    from ..studio.chapter_plan_ai import renumber
    rows = []
    for _,mark,start in _positions(story,sequence):
        if rows and mark["id"]==rows[-1]["id"]:
            continue
        if rows:
            rows[-1]["end_ms"] = start
        rows.append(dict(id=mark["id"], start_ms=start, end_ms=sequence.timeline_duration_ms,
                         title=mark["title"], manual=mark["manual"], locked=mark["locked"]))
    numbered = renumber(rows)
    return [a if a["manual"] or a["locked"] else b for a,b in zip(rows,numbered)]


def outline(book, key):
    from ..timeline.studio_edit_sequence import sequence_of
    return rows_for(_metadata(book.settings(key)),sequence_of(book.compose(key)))


def _update_marks(story, sequence, rows, index, action, value):
    from ..studio import chapter_plan_ai as plan
    if type(index) is not int or not 0<=index<len(rows):
        raise ValueError("请先选中一章")
    target = rows[index]
    if target["locked"] and action!="lock":
        raise ValueError("本章已锁定，请先解锁")
    cells = list(_positions(story,sequence))
    key = target["id"]
    if action in ("rename","lock"):
        if action=="rename":
            title = plan.retitle(rows,index,value)[index]["title"]
            if not title:
                raise ValueError("请输入标题")
            change = dict(title=title,manual=True)
        else:
            change = dict(title=target["title"],locked=not target["locked"])
        for _,mark,_ in cells:
            if mark["id"]==key:
                mark.update(change)
    elif action=="merge":
        if type(value) is not int or not 0<=value<len(rows) or abs(value-index)!=1:
            raise ValueError("只能与相邻章节合并")
        into = rows[value]
        if into["locked"]:
            raise ValueError("相邻章节已锁定")
        joined = plan.join(rows,index,value)[min(value,index)]
        if target["manual"] and into["manual"] and target["title"]!=into["title"]:
            raise ValueError("两章都有手动标题，合并前请先统一标题")
        title = next((r["title"] for r in (into,target) if r["manual"]), joined["title"])
        for _,mark,_ in cells:
            if mark["id"] in (key,into["id"]):
                mark.update(id=joined["id"],title=title,manual=target["manual"] or into["manual"])
        for p in story["parts"]:
            p["marks"] = [m for n,m in enumerate(p["marks"]) if not n or m["id"]!=p["marks"][n-1]["id"]]
    elif action=="split":
        if type(value) is not int or not target["start_ms"]<value<target["end_ms"]:
            raise ValueError("分界必须位于选中章节内")
        split = plan.split_at(rows,value,sequence.timeline_duration_ms)
        if len(split)!=len(rows)+1:
            raise ValueError("分割后每章至少需要 0.2 秒")
        new = split[index+1]
        fresh = _mark(new["title"],identity=new["id"])
        already = False
        for _,mark,ms in cells:
            if mark["id"]==key and ms>=value:
                mark.update(fresh)
                already |= ms==value
        if not already:
            i = next(n for n,s in enumerate(sequence.segments) if s.timeline_in_ms<=value<s.timeline_out_ms)
            s = sequence.segments[i]
            moment = s.source_in_ms+Fraction((value-s.timeline_in_ms)*s.source_duration_ms,s.duration_ms)
            marks = story["parts"][i]["marks"]
            marks.append(dict(fresh,at=[moment.numerator,moment.denominator]))
            marks.sort(key=lambda m: Fraction(*m["at"]))
    else:
        raise ValueError("未知章节操作")


def edit(book, action, index=0, value=None):
    """One normal film-history step, including validation, atomic save and stale-sidecar checks."""
    from ..timeline.studio_edit_sequence import sequence_of
    state = book.settings(book.active)
    story = _metadata(state)
    if action=="pin":
        if type(index) is not int or not 0<=index<len(story["parts"]):
            raise ValueError("请先选中片段")
        part = story["parts"][index]
        part["pinned"] = not part["pinned"]
    elif action=="bar":
        if type(value) is not bool:
            raise ValueError("请确认是否采用画面章节条")
        story["bar"] = value
    elif action=="speed":
        if (type(index) is not int or not 0<=index<len(story["parts"])
                or type(value) not in (int,float) or value not in RATES):
            raise ValueError("请选择片段和支持的播放速度")
        story["parts"][index]["rate"] = value
    elif action!="create":
        sequence = sequence_of(book.compose(book.active))
        rows = rows_for(story,sequence)
        _update_marks(story,sequence,rows,index,action,value)
    book.edit(story=story)


def frame_windows(book,key):
    from ..timeline.studio_edit_sequence import sequence_of
    story = _metadata(book.settings(key))
    seq = sequence_of(book.compose(key))
    titles = {r["id"]:r["title"] for r in rows_for(story,seq)}
    return [dict(index=i, event=p["event"], uid=p["uid"], title=titles[p["marks"][0]["id"]],
                 focus=p["focus"], start=s.source_in_ms, end=s.source_out_ms,
                 at=s.timeline_in_ms, finish=s.timeline_out_ms)
            for i,(p,s) in enumerate(zip(story["parts"],seq.segments))]
