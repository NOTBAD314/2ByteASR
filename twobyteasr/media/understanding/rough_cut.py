"""For the rough-cut engine: what a cut would break, and what has to stay when something else stays.

The rough cut judges captions a few minutes at a time. It cannot know that a dull sentence at minute 5 is the
bet that the shout at minute 95 pays off. This module knows, and says it as data: ranges to protect with a
reason, and dependencies from a moment back to what explains it. It decides nothing, writes nothing, and
does not import the rough-cut code; ``guard_ranges`` has the shape its ``protected_ranges`` argument takes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .contract import EVENT_KINDS, Understanding

STRONG, WEAK = 'must', 'prefer'
MARGIN_MS = 150


@dataclass
class Protection:
    """Cutting inside this range spoils an event."""
    id: str
    strength: str                   # must / prefer
    start_ms: int
    end_ms: int
    cue_ids: list[str]
    event_id: str
    reason: str


@dataclass
class Dependency:
    """Whoever keeps ``event_id`` needs ``needs`` as well."""
    event_id: str
    needs: list[str]                # caption ids
    source_id: str                  # the earlier node they belong to
    distance_ms: int
    reason: str


@dataclass
class Conflict:
    """A caption that is cut although something kept depends on it."""
    cue_id: str
    needed_by: str
    reason: str
    chain: list[str] = field(default_factory=list)
    source_id: str = ''             # the event the cut caption belongs to


@dataclass
class Reminder:
    """Captions that are about to be cut and should be looked at first."""
    kind: str                       # one of REMINDERS
    cue_ids: list[str]              # all of them are cut
    because: str = ''               # the caption elsewhere that has to do with it; '' when the kind says it all
    goal: str = ''                  # the goal, in the streamer's words


# goal: a later result needs it.  result: how a goal ended.  story: it was reached, and all of it is cut.
# change: a later success came from it.  set_up, punch: the other half of the joke stays.
# old_joke: it is mentioned again much later.  question, answer: only the other one stays.
REMINDERS = ('goal', 'result', 'story', 'change', 'set_up', 'punch', 'old_joke', 'question', 'answer')
_ENDS = {'success': '目标的结果', 'abandon': '目标的结果', 'match_end': '对局的结果', 'gacha_result': '抽卡的结果', 'rank_change': '段位的变化'}


def protections(result: Understanding) -> list[Protection]:
    """Ranges that only work whole: a joke with its set-up, a goal, how it ended, a question with its answer."""
    known = result.cue_ids
    order = {cue_id: at for at, cue_id in enumerate(known)}
    spans = _spans(result)
    decisive = {}                   # events of a goal story that carry it
    for arc in result.arcs:
        for step in arc.steps:
            if step.phase in ('goal', 'challenge', 'success', 'abandon'):
                decisive[step.event_id] = (STRONG if arc.stated else WEAK, f'目标「{arc.goal[:18]}」的{EVENT_KINDS[step.phase]}')
    wanted = {rel.source for rel in result.relations if rel.kind == 'prerequisite'}
    rows = []
    for event in result.events:
        cue_ids, strength, reason = list(event.cue_ids), None, ''
        if event.kind == 'joke':
            cue_ids = [*event.context_cue_ids[-3:], *event.cue_ids]
            strength, reason = STRONG if event.confidence >= .6 else WEAK, '铺垫、笑点和笑声要连在一起'
        elif event.id in decisive:
            strength, reason = decisive[event.id]
        elif event.id in wanted:
            strength, reason = WEAK, '后面的成功靠这里的调整'
        elif event.kind in _ENDS:
            strength, reason = WEAK, _ENDS[event.kind]
        elif event.kind == 'question' and event.context_cue_ids:
            cue_ids = [*event.cue_ids, *event.context_cue_ids]
            strength, reason = WEAK, '问题和回答要一起留'
        if strength:
            cue_ids = sorted(dict.fromkeys(cue_ids), key=order.get)
            cue_ids = known[order[cue_ids[0]]:order[cue_ids[-1]] + 1]
            rows.append(Protection(f'keep-{event.id}', strength, spans[cue_ids[0]][0], spans[cue_ids[-1]][1], cue_ids, event.id, reason))
    return rows


def _spans(result):
    return {cue.id: (cue.start_ms, cue.end_ms) for cue in result.cues}


def dependencies(result: Understanding) -> list[Dependency]:
    """From each moment back to what a viewer has to have seen, however long ago it was."""
    events = {event.id: event for event in result.events}
    rows = []
    for rel in result.relations:
        if rel.kind in ('prerequisite', 'callback'):
            source, target = (rel.source, rel.target) if rel.kind == 'prerequisite' else (rel.target, rel.source)
            before = events.get(source)
            later = result.find(target)
            if before is None or later is None:
                continue
            needs = [*(before.context_cue_ids[-3:] if before.kind == 'joke' else ()), *before.cue_ids]
            rows.append(Dependency(target, needs, source, max(0, later.start_ms - before.end_ms), rel.reason))
    for event in result.events:
        if event.kind == 'joke' and event.context_cue_ids:
            rows.append(Dependency(event.id, event.context_cue_ids[-3:], event.id, 0, '笑点前的铺垫'))
        elif event.kind == 'question' and event.context_cue_ids:
            rows.append(Dependency(event.id, event.context_cue_ids[:3], event.id, 0, '问题的回答'))
    return sorted(rows, key=lambda row: (row.event_id, -row.distance_ms))


def conflicts(result: Understanding, cut_cue_ids) -> list[Conflict]:
    """What the given cuts would break. Follows dependencies of dependencies."""
    cut = set(cut_cue_ids)
    needs = {}
    for row in dependencies(result):
        needs.setdefault(row.event_id, []).append(row)
    turns = {}                      # a callback hangs on a turn: it is kept when its captions are
    for rel in result.relations:
        if rel.kind == 'callback':
            turns.setdefault(rel.source, []).append(rel.cue_ids[0])
    kept = [event.id for event in result.events if not cut & set(event.cue_ids) and event.id in needs]
    kept += [turn_id for turn_id, cue_ids in turns.items() if not cut & set(cue_ids)]
    found, seen = {}, set()
    queue = [(event_id, [event_id]) for event_id in kept]
    while queue:
        event_id, chain = queue.pop(0)
        if event_id in seen:
            continue
        seen.add(event_id)
        for row in needs.get(event_id, ()):
            for cue_id in row.needs:
                if cue_id in cut and cue_id not in found:
                    found[cue_id] = Conflict(cue_id, event_id, row.reason, chain, row.source_id)
            if row.source_id != event_id:
                queue.append((row.source_id, [*chain, row.source_id]))
    order = {cue_id: at for at, cue_id in enumerate(result.cue_ids)}
    return sorted(found.values(), key=lambda row: order[row.cue_id])


def reminders(result: Understanding, cut_cue_ids) -> list[Reminder]:
    """The few places somebody should look at before these captions are cut, in the order of the video.

    Narrower than ``protections``: only what a viewer would miss. A goal counts when the streamer said it and it
    came to something, a joke or a question when half of it stays. What a reminder would bring back is counted
    as kept when the next one is looked for, so keeping all of them leaves nothing new to remind of.
    """
    order = {cue_id: at for at, cue_id in enumerate(result.cue_ids)}
    left = {cue_id for cue_id in cut_cue_ids if cue_id in order}
    rows: list[Reminder] = []
    while True:
        fresh = []
        for row in _broken(result, left, order):
            row.cue_ids = sorted((cue_id for cue_id in dict.fromkeys(row.cue_ids) if cue_id in left), key=order.get)
            left -= set(row.cue_ids)
            if row.cue_ids:
                fresh.append(row)
        if not fresh:
            return sorted(rows, key=lambda row: order[row.cue_ids[0]])
        rows += fresh


def _broken(result, cut, order):
    """One pass of ``reminders`` over what is still cut. A caption belongs to the first row that names it."""
    cut = frozenset(cut)
    events = {event.id: event for event in result.events}
    needs = {}
    for row in dependencies(result):
        needs.setdefault(row.event_id, []).append(row)
    for arc in result.arcs:
        said = [step for step in arc.steps if step.phase in ('goal', 'challenge')]
        end = next((step for step in reversed(arc.steps) if step.phase in ('success', 'abandon')), None)
        if not said or end is None or said[0].event_id == end.event_id:
            continue
        if all(cut.issuperset(step.cue_ids) for step in arc.steps):
            if end.phase == 'abandon':
                continue            # tried, given up and cut as a whole: nobody misses it
            yield Reminder('story', [*said[0].cue_ids, *(cue_id for row in needs.get(end.event_id, ()) for cue_id in row.needs), *end.cue_ids], '', arc.goal)
            continue
        if cut.issuperset(end.cue_ids):
            yield Reminder('result', list(end.cue_ids), '', arc.goal)
        yield Reminder('goal', list(said[0].cue_ids), end.cue_ids[0], arc.goal)
    for row in protections(result):
        event = events[row.event_id]
        if event.kind == 'joke' and row.strength == STRONG and not cut.issuperset(row.cue_ids):
            stays = next((cue_id for cue_id in [*event.cue_ids, *row.cue_ids] if cue_id not in cut))
            yield Reminder('punch', list(event.cue_ids), stays)
    for event in result.events:
        said = event.context_cue_ids[:3]
        if event.kind == 'question' and said:
            if cut.issuperset(event.cue_ids) and not cut.issuperset(said):
                yield Reminder('question', list(event.cue_ids), next(cue_id for cue_id in said if cue_id not in cut))
            elif cut.issuperset(said) and not cut & set(event.cue_ids):
                yield Reminder('answer', said, event.cue_ids[0])
    found = {}
    for row in conflicts(result, cut):
        if events[row.source_id].kind == 'question':
            continue                # above: a single line of an answer may go
        found.setdefault((row.source_id, row.needed_by), []).append(row.cue_id)
    for (source_id, needed_by), cue_ids in found.items():
        joke, later = events[source_id].kind == 'joke', events.get(needed_by)
        because = later.cue_ids[0] if later else next(
            rel.cue_ids[0] for rel in result.relations if rel.kind == 'callback' and (rel.source, rel.target) == (needed_by, source_id))
        yield Reminder(('set_up' if later else 'old_joke') if joke else 'change', cue_ids, because)


def guard_ranges(result: Understanding, strength: str = STRONG, extra_cue_ids=()) -> list[tuple[int, int]]:
    """Merged (start, end) ranges for ``compute_rough_cut_ranges(..., protected_ranges=...)``.

    ``extra_cue_ids``: captions to protect as well, for example those ``conflicts`` found.
    """
    spans = _spans(result)
    ranges = [(row.start_ms, row.end_ms) for row in protections(result) if strength == WEAK or row.strength == STRONG]
    ranges += [spans[cue_id] for cue_id in extra_cue_ids if cue_id in spans]
    merged: list[list[int]] = []
    for start, end in sorted((max(0, start - MARGIN_MS), end + MARGIN_MS) for start, end in ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]
