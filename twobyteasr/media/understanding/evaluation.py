"""How good a result is, against annotated streams.

Boundaries are compared as cuts between captions. ``f1`` counts a cut as found when an annotated one lies
within three captions or fifteen seconds (each used once); Pk and WindowDiff are the usual segmentation
error rates (lower is better, 0 is perfect). One annotation is one opinion about where chapters start, and
the sets are small: ``evenly`` shows what cuts without any understanding score, and differences of a few
hundredths between strategies mean nothing.
"""
from __future__ import annotations

from .contract import Understanding
from .rough_cut import reminders
from .titles import empty_title

NEAR_CUES, NEAR_MS = 3, 15_000


def _ratio(number, total):
    return number / total if total else None


def f1(precision, recall):
    return 2 * precision * recall / (precision + recall) if precision and recall else 0.0


def match_cuts(cues, found, gold) -> list[tuple[int, int]]:
    """Pairs (found, gold) of cut positions, nearest first, each used once."""
    pairs = sorted((abs(a - b), a, b) for a in found for b in gold
                   if abs(a - b) <= NEAR_CUES or abs(cues[a].start_ms - cues[b].start_ms) <= NEAR_MS)
    used_a, used_b, rows = set(), set(), []
    for _, a, b in pairs:
        if a not in used_a and b not in used_b:
            used_a.add(a)
            used_b.add(b)
            rows.append((a, b))
    return rows


def segmentation(cues, found, gold) -> dict:
    """``found`` and ``gold``: the captions that start a part, 0 not counted."""
    found, gold = sorted(set(found) - {0}), sorted(set(gold) - {0})
    pairs = match_cuts(cues, found, gold)
    precision, recall = len(pairs) / len(found) if found else 0.0, len(pairs) / len(gold) if gold else 0.0
    count = len(cues)
    window = max(2, round(count / (len(gold) + 1) / 2))
    a, b = [0] * (count + 1), [0] * (count + 1)
    marks_a, marks_b = set(found), set(gold)
    for at in range(count):
        a[at + 1], b[at + 1] = a[at] + (at in marks_a), b[at] + (at in marks_b)
    miss = differ = 0
    for at in range(count - window):
        cuts_a, cuts_b = a[at + window + 1] - a[at + 1], b[at + window + 1] - b[at + 1]
        miss += (cuts_a == 0) != (cuts_b == 0)
        differ += cuts_a != cuts_b
    total = max(1, count - window)
    return {'precision': precision, 'recall': recall, 'f1': f1(precision, recall), 'pk': miss / total,
            'window_diff': differ / total, 'found': len(found), 'gold': len(gold), 'matched': len(pairs)}


def evenly(stream, count: int) -> dict:
    """The scores of ``count`` chapters of equal length: what a result has to beat."""
    cues, total = stream.source.cues, stream.source.duration_ms
    cuts = {min(range(len(cues)), key=lambda at: abs(cues[at].start_ms - total * part / count)) for part in range(1, count)}
    return segmentation(cues, cuts, [row.first for row in stream.gold.chapters])


def _overlap(a, b):
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


def evaluate(result: Understanding, stream, detail: str = 'standard') -> dict:
    """Every number for one stream."""
    cues, gold = stream.source.cues, stream.gold
    position = {cue.id: at for at, cue in enumerate(cues)}
    chapters = result.chapters[detail]
    numbers = {'cuts': segmentation(cues, [position[row.cue_ids[0]] for row in chapters], [row.first for row in gold.chapters])}

    # Content type: how much of the video carries the annotated type.
    spans = []
    for at, row in enumerate(gold.chapters):
        end = cues[gold.chapters[at + 1].first].start_ms if at + 1 < len(gold.chapters) else stream.source.duration_ms
        spans.append((0 if at == 0 else cues[row.first].start_ms, end))
    right = close = 0
    for chapter in chapters:
        for span, row in zip(spans, gold.chapters):
            shared = _overlap((chapter.start_ms, chapter.end_ms), span)
            right += shared * (chapter.content_type == row.content_type)
            close += shared * (row.content_type in (chapter.content_type, *chapter.secondary_types))
    numbers['type_accuracy'] = right / stream.source.duration_ms
    numbers['type_accuracy_top'] = close / stream.source.duration_ms

    # Titles: not empty, and naming what the annotators would name in the part that covers most of the chapter.
    named = 0
    for chapter in chapters:
        at = max(range(len(spans)), key=lambda index: _overlap((chapter.start_ms, chapter.end_ms), spans[index]))
        title = chapter.title.casefold()
        named += any(word.casefold() in title for word in gold.chapters[at].keywords)
    numbers['titles_empty'] = sum(empty_title(row.title) for row in chapters)
    numbers['titles_named'] = _ratio(named, len(chapters))
    numbers['chapters'] = len(chapters)
    numbers['arcs'] = _arcs(result, stream, position)
    numbers['jokes'] = _jokes(result, stream, position)
    numbers['returns'] = _returns(result, stream, spans, chapters)
    numbers['repeats'] = _repeats(result, stream, position)
    return numbers


def _arcs(result, stream, position):
    """Goal stories: steps found with the right meaning, and steps gathered under the right goal."""
    gold = {name: rows for name, rows in stream.gold.arcs.items()}
    if not gold:
        return None
    found = [[(step.phase, sorted(position[cue_id] for cue_id in step.cue_ids)) for step in arc.steps] for arc in result.arcs]

    def same(step, phase, at):
        kinds = {'attempt': ('attempt', 'retry'), 'retry': ('attempt', 'retry'), 'challenge': ('challenge', 'goal'),
                 'goal': ('challenge', 'goal')}.get(phase, (phase,))
        return step[0] in kinds and min(abs(at - index) for index in step[1]) <= NEAR_CUES
    pairing, used = {}, set()
    for name, rows in sorted(gold.items(), key=lambda row: -len(row[1])):
        scores = [(sum(any(same(step, phase, at) for step in arc) for phase, at in rows), -len(arc), index)
                  for index, arc in enumerate(found) if index not in used]
        if scores and max(scores)[0]:
            pairing[name] = max(scores)[2]
            used.add(pairing[name])
    hits = total = extra = linked = ends = closed = 0
    for name, rows in gold.items():
        arc = found[pairing[name]] if name in pairing else []
        total += len(rows)
        hits += sum(any(same(step, phase, at) for step in arc) for phase, at in rows)
        extra += sum(not any(same(step, phase, at) for phase, at in rows) for step in arc)
        final = next((phase for phase, _ in reversed(rows) if phase in ('success', 'abandon')), '')
        if final:
            ends += 1
            closed += any(step[0] == final and any(phase == final and same(step, phase, at) for phase, at in rows) for step in arc)
        # Is the far end of the story joined to its beginning?
        first, last = rows[0], [row for row in rows if row[0] in ('success', 'abandon', 'fail')][-1:]
        linked += bool(last) and any(same(step, *first) for step in arc) and any(same(step, *last[0]) for step in arc)
    steps = hits + extra
    precision, recall = hits / steps if steps else 0.0, hits / total
    return {'step_precision': precision, 'step_recall': recall, 'step_f1': f1(precision, recall), 'steps': total,
            'ends_found': closed, 'ends': ends, 'joined': linked, 'arcs': len(gold), 'arcs_found': len(result.arcs)}


def _jokes(result, stream, position):
    if not stream.gold.jokes:
        return None
    jokes = [event for event in result.events if event.kind == 'joke']
    punched = setups = callbacks = far = 0
    for row in stream.gold.jokes.values():
        punch, setup = row.get('punch', [None])[0], row.get('setup', [None])[0]
        hit = next((event for event in jokes if punch is not None
                    and min(abs(position[cue_id] - punch) for cue_id in event.cue_ids) <= 2), None)
        punched += hit is not None
        setups += hit is not None and setup in [position[cue_id] for cue_id in (*hit.context_cue_ids, *hit.cue_ids)]
        for at in row.get('callback', ()):
            far += 1
            callbacks += any(rel.kind == 'callback' and any(abs(position[cue_id] - at) <= 2 for cue_id in rel.cue_ids)
                             for rel in result.relations)
    return {'punch': punched, 'setup': setups, 'jokes': len(stream.gold.jokes), 'callbacks_found': callbacks, 'callbacks': far}


def _returns(result, stream, spans, chapters):
    wanted = [(at, row.resumes) for at, row in enumerate(stream.gold.chapters) if row.resumes >= 0]
    if not wanted:
        return None

    def covering(at):
        return {row.id for row in chapters if _overlap((row.start_ms, row.end_ms), spans[at]) > .3 * min(row.end_ms - row.start_ms, spans[at][1] - spans[at][0])}
    found = 0
    for later, earlier in wanted:
        old, new = covering(earlier), covering(later)
        found += any(link.kind in ('returns_to', 'retry', 'result_of') and link.chapter_id in old
                     for row in chapters if row.id in new for link in (*row.related, row.previous) if link)
    return {'found': found, 'wanted': len(wanted)}


def _repeats(result, stream, position):
    if not stream.gold.repeats:
        return None
    rows = [sorted(position[cue_id] for cue_id in rel.cue_ids) for rel in result.relations if rel.kind == 'repeats']
    found = sum(any(any(abs(at - index) <= 4 for index in row) and any(abs(places[0] - index) <= 4 for index in row) for row in rows)
                for places in stream.gold.repeats.values() for at in places[1:])
    return {'found': found, 'wanted': sum(len(places) - 1 for places in stream.gold.repeats.values()), 'claimed': len(rows)}


def reminded(result: Understanding, stream) -> dict:
    """What ``rough_cut.reminders`` says when half of an annotated goal or joke is cut: ``(reminded, cut)`` for each half.

    ``idle``: reminders, and captions cut, when every other short caption outside the annotated ones goes.
    """
    ids = [cue.id for cue in stream.source.cues]
    halves = {'goal': [], 'result': [], 'set_up': [], 'punch': [], 'old_joke': []}
    used = {at for places in stream.gold.repeats.values() for at in places}
    for steps in stream.gold.arcs.values():
        used |= {at for _phase, at in steps}
        said, ends = [at for phase, at in steps if phase in ('goal', 'challenge')], [at for phase, at in steps if phase in ('success', 'abandon')]
        if said and ends:
            halves['goal'].append(said)
            halves['result'].append(ends[-1:])
    for joke in stream.gold.jokes.values():
        parts = [joke.get(role, []) for role in ('setup', 'punch', 'callback')]
        used |= {at for part in parts for at in part}
        if parts[0] and parts[1]:
            halves['set_up'].append(parts[0])
            halves['punch'].append(parts[1])
        if parts[2]:
            halves['old_joke'].append([*parts[0], *parts[1]])
    numbers = {kind: (sum(bool(reminders(result, [ids[at] for at in cut])) for cut in rows), len(rows)) for kind, rows in halves.items()}
    short = [ids[at] for at, cue in enumerate(stream.source.cues) if at not in used and len(cue.text) <= 8]
    numbers['idle'] = (sum(len(reminders(result, short[first::2])) for first in (0, 1)), len(short))
    return numbers


def average(rows: list[dict]) -> dict:
    """The mean of each number over streams, counts added up; None where no stream has it."""
    def mean(values):
        values = [value for value in values if value is not None]
        return sum(values) / len(values) if values else None

    def total(name, key):
        values = [row[name][key] for row in rows if row[name]]
        return sum(values) if values else None
    result = {f'cuts_{key}': mean([row['cuts'][key] for row in rows]) for key in ('precision', 'recall', 'f1', 'pk', 'window_diff')}
    result.update({key: mean([row[key] for row in rows]) for key in ('type_accuracy', 'type_accuracy_top', 'titles_named')})
    result.update({key: sum(row[key] for row in rows) for key in ('titles_empty', 'chapters')})
    result['arc_step_f1'] = mean([row['arcs']['step_f1'] if row['arcs'] else None for row in rows])
    result['arc_step_precision'] = mean([row['arcs']['step_precision'] if row['arcs'] else None for row in rows])
    result['arc_step_recall'] = mean([row['arcs']['step_recall'] if row['arcs'] else None for row in rows])
    for name, keys in (('arcs', ('ends_found', 'ends', 'joined', 'arcs')), ('jokes', ('punch', 'setup', 'jokes', 'callbacks_found', 'callbacks')),
                       ('returns', ('found', 'wanted')), ('repeats', ('found', 'wanted', 'claimed'))):
        for key in keys:
            result[f'{name}_{key}'] = total(name, key)
    return result
