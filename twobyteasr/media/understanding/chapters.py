"""Chapters at three levels of detail: spans, titles, summaries, neighbours, key moments, cover candidates.

The three levels nest: every coarse chapter starts where a standard one starts, every standard one where a
fine one does. A chapter's id is its level and its first caption, so an edit elsewhere never renames it.
"""
from __future__ import annotations

from collections import Counter

from .contract import CONTENT_TYPES, EVENT_KINDS, Chapter, ChapterLink, ClipCandidate, KeyMoment, Sentence, key_of
from .lexicon import ROLE_CATEGORIES
from .structure import GRAINS, Reading, choose, content_type
from .titles import Wording, spoken

MOMENTS = {'coarse': 8, 'standard': 6, 'fine': 4}
_WORTH = {'success': 5, 'match_end': 4, 'rank_change': 4, 'gacha_result': 4, 'goal': 4, 'abandon': 3.5, 'challenge': 3.2, 'reveal': 3,
          'fail': 2.5, 'joke': 2.4, 'question': 2.2, 'choice': 2, 'match_start': 1.8, 'gacha_pull': 1.8, 'adjust': 1.6, 'explain': 1.5,
          'review': 1.4, 'retry': 1.2, 'attempt': 1.2, 'scene_change': 1.0, 'recap': 1.0, 'guest_join': .8}
_CLIMAX = ('success', 'match_end', 'rank_change', 'gacha_result', 'reveal', 'joke', 'fail')


def cuts(source, scores) -> dict[str, list[int]]:
    """Caption indexes where each level starts a part; each level is chosen among the cuts of the finer one."""
    found = {'topic': choose(source, scores, GRAINS['topic'])}
    finer = found['topic']
    for detail in ('fine', 'standard', 'coarse'):
        finer = found[detail] = choose(source, scores, GRAINS[detail], finer)
    return found


def recut(source, scores, found, starts) -> dict[str, list[int]]:
    """The same levels around standard chapters chosen elsewhere: finer cuts right beside a new one give way."""
    cues = source.cues
    starts = sorted({0, *starts})

    def around(rows):
        return sorted({*starts, *(at for at in rows if all(abs(at - row) > 3 and abs(cues[at].start_ms - cues[row].start_ms) > 25_000 for row in starts))})
    return {'topic': around(found['topic']), 'fine': around(found['fine']), 'standard': starts, 'coarse': choose(source, scores, GRAINS['coarse'], starts)}


def build(reading: Reading, detail: str, starts: list[int], scores, topics, arcs, relations, wording: Wording, cache, words=None) -> list[Chapter]:
    """The chapters of one level. Titles and summaries come from ``cache`` when nothing they depend on changed.

    ``words``: {first caption id: (title, summary, content type or '')} written by a model and already checked.
    """
    source, cues = reading.source, reading.source.cues
    why = {row.at: row.reasons for row in scores}
    bounds = list(zip(starts, [*starts[1:], len(cues)]))
    rows, taken = [], []
    for index, (first, last) in enumerate(bounds):
        start = 0 if index == 0 else cues[first].start_ms
        end = source.duration_ms if last == len(cues) else cues[last].start_ms
        inside = [event for event in reading.events if first <= reading.position[event.cue_ids[0]] < last]
        speakers = list(dict.fromkeys(cue.speaker for cue in cues[first:last] if cue.speaker))
        spoken_ms = sum(cue.end_ms - cue.start_ms for cue in cues[first:last])
        kind, others, reasons = content_type(reading, first, last, inside, speakers=len(speakers), quiet=1 - spoken_ms / max(1, end - start))
        names = wording.names(first, last)
        said = (words or {}).get(cues[first].id)
        if said and said[2] and said[2] != kind:
            others, kind = [kind, *(name for name in others if name != said[2])][:3], said[2]
        key = wording.key(first, last, kind, detail)
        made = cache.take('chapter', key, lambda: {
            'titles': wording.titles(first, last, kind), 'keywords': wording.keywords(first, last),
            'summary': [[row.text, row.cue_ids] for row in wording.summary(first, last, detail)]})
        title, how = next(((text, how) for text, how, _ in made['titles'] if text not in taken), made['titles'][0][:2])
        summary = [Sentence(text, list(cue_ids)) for text, cue_ids in made['summary']]
        if said:
            title, how, summary = said[0], 'model', said[1] or summary
        taken.append(title)
        rows.append(Chapter(
            id=f'ch-{detail}-{key_of(cues[first].id)}', detail=detail, index=index + 1, start_ms=start, end_ms=end, title=title,
            summary=summary, content_type=kind, secondary_types=others, people=speakers,
            roles=[name for name, category, _ in names if category in ROLE_CATEGORIES][:8], terms=[name for name, _, _ in names][:20],
            keywords=list(made['keywords']), event_ids=[event.id for event in inside],
            topic_ids=[row.id for row in topics if first <= reading.position[row.first_cue] < last],
            round_ids=[row.id for row in reading.rounds if reading.position[row.first_cue] < last and reading.position[row.last_cue] >= first],
            arc_ids=[arc.id for arc in arcs if any(first <= reading.position[step.cue_ids[0]] < last for step in arc.steps)],
            cue_ids=[cue.id for cue in cues[first:last]], previous=None, next=None, related=[],
            key_moments=_moments(inside, MOMENTS[detail]), clips=_clips(reading, first, last, start, end, inside), title_source=how, content_key=key,
            reasons=[*why.get(first, ()), *reasons]))
    _link(rows, arcs, relations, reading)
    return rows


def _moments(inside, size):
    best = sorted((event for event in inside if event.kind in _WORTH), key=lambda row: (-_WORTH[row.kind] * row.confidence, row.start_ms))
    kept = []
    for event in best:
        if all(abs(event.start_ms - other.start_ms) > 8_000 for other in kept):
            kept.append(event)
        if len(kept) == size:
            break
    return [KeyMoment(event.start_ms, f'{EVENT_KINDS[event.kind]}：{spoken(event.text, 18)}', event.cue_ids[0], event.kind)
            for event in sorted(kept, key=lambda row: row.start_ms)]


def _clips(reading, first, last, start, end, inside):
    """Where to look for a cover frame, and a stretch that teases without telling how it ends."""
    cues = reading.source.cues
    signals = reading.source.signals

    def boost(low, high):
        return .1 * min(2, sum(low <= row.start_ms <= high for row in signals if row.kind in ('scene_cut', 'danmaku_peak')))
    rows = []
    peaks = sorted((event for event in inside if event.kind in _CLIMAX), key=lambda row: (-_WORTH[row.kind] * row.confidence, row.start_ms))[:2]
    for event in peaks:
        low, high = max(start, event.start_ms - 1_500), min(end, event.end_ms + 3_000)
        rows.append(ClipCandidate('cover', low, high, round(min(1.0, _WORTH[event.kind] / 5 * event.confidence + boost(low, high)), 2),
                                  f'{EVENT_KINDS[event.kind]}的画面：{spoken(event.text, 14)}', list(event.cue_ids),
                                  event.kind in ('success', 'match_end', 'rank_change', 'gacha_result', 'reveal')))
    if not rows:                    # nothing happens here: the first named subject is the best guess
        at = next((at for at in range(first, last) if reading.feats[at].mentions), min(first + 1, last - 1))
        rows.append(ClipCandidate('cover', cues[at].start_ms, min(end, cues[at].end_ms + 2_000), .25, '第一次提到主要内容', [cues[at].id]))
    if peaks:
        event = peaks[0]
        at = reading.position[event.cue_ids[0]]
        if event.kind == 'joke':
            low = reading.position[event.context_cue_ids[-1]] if event.context_cue_ids else at
            span, why = range(max(first, low), reading.position[event.cue_ids[-1]] + 1), '铺垫和笑点都在里面'
        else:
            low = at
            while low > first and cues[at].start_ms - cues[low - 1].start_ms <= 22_000:
                low -= 1
            span, why = range(low, at), f'停在{EVENT_KINDS[event.kind]}之前，不说结果'
        if len(span):
            rows.append(ClipCandidate('teaser', cues[span[0]].start_ms, min(end, cues[span[-1]].end_ms),
                                      round(min(1.0, _WORTH[event.kind] / 5 * event.confidence), 2), why, [cues[row].id for row in span]))
    return rows


def _link(rows, arcs, relations, reading):
    """How each chapter relates to the one before, the one after and the ones it goes back to."""
    owner = {cue_id: at for at, row in enumerate(rows) for cue_id in row.cue_ids}
    of_topic = {topic_id: at for at, row in enumerate(rows) for topic_id in row.topic_ids}
    story = {}
    for arc in arcs:
        places = [(owner[step.cue_ids[0]], step) for step in arc.steps]
        for (before, _), (here, step) in zip(places, places[1:]):
            if here != before:
                kind = 'result_of' if step.phase in ('success', 'abandon', 'review') else 'retry' if step.phase in ('retry', 'attempt', 'fail') else 'continues'
                story.setdefault((here, before), (kind, f'同一个目标：{spoken(arc.goal, 16)}'))
        said = next((at for at, step in places if step.phase in ('goal', 'challenge')), None)
        end = next((at for at, step in reversed(places) if step.phase in ('success', 'abandon')), None)
        if said is not None and end is not None and said != end:
            story.setdefault((end, said), ('result_of', f'目标在那一章提出：{spoken(arc.goal, 16)}'))
    for rel in relations:
        if rel.kind == 'returns_to' and rel.source in of_topic and rel.target in of_topic:
            here, before = of_topic[rel.source], of_topic[rel.target]
            if here != before:
                story.setdefault((here, before), ('returns_to', rel.reason))
        elif rel.kind in ('callback', 'repeats') and rel.cue_ids:
            places = [owner[cue_id] for cue_id in rel.cue_ids]
            if max(places) != min(places):
                story.setdefault((max(places), min(places)), ('returns_to', rel.reason))
    for at, row in enumerate(rows):
        if at:
            kind, reason = story.get((at, at - 1)) or (
                ('interlude', f'插入{CONTENT_TYPES[row.content_type]}') if row.content_type in ('waiting', 'chat') and rows[at - 1].content_type != row.content_type
                else ('continues', '还是同类内容') if row.content_type == rows[at - 1].content_type and set(row.terms) & set(rows[at - 1].terms)
                else ('new_topic', next((reason.rule for reason in row.reasons), '')))
            row.previous = ChapterLink(rows[at - 1].id, kind, reason)
            rows[at - 1].next = ChapterLink(row.id, kind, reason)
        seen = Counter()
        for (here, before), (kind, reason) in sorted(story.items()):
            if here == at and at - before > 1 and seen[before] == 0:
                row.related.append(ChapterLink(rows[before].id, kind, reason))
                seen[before] += 1
