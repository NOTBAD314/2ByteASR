"""Two analyses of the same video, before and after an edit or a new recognition: what became different.

Chapters are matched by the captions they share: by id and text, or by text alone when the captions were
recognized again and have new ids. Time is reported but never used to match, because a cut moves everything
behind it.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .contract import Understanding


@dataclass
class ChapterChange:
    status: str                     # same / moved / reworded / changed / added / removed
    old_id: str = ''
    new_id: str = ''
    old_title: str = ''
    new_title: str = ''
    shift_ms: int = 0
    shared: float = 0.0             # share of captions both versions have
    details: list[str] = field(default_factory=list)


@dataclass
class Comparison:
    detail: str
    changes: list[ChapterChange]
    lost_events: list[str]          # event ids only the old version has
    new_events: list[str]
    goals: list[str]                # goals whose outcome changed, in words

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(row.status for row in self.changes))


def compare(old: Understanding, new: Understanding, detail: str = 'standard') -> Comparison:
    before, after = old.chapters[detail], new.chapters[detail]
    texts = [{cue.id: cue.text for cue in result.cues} for result in (old, new)]
    renamed = len(set(texts[0]) & set(texts[1])) < .5 * min(len(texts[0]), len(texts[1]))      # recognized again: new ids

    def tokens(chapter, side):
        return Counter(texts[side][cue_id] if renamed else (cue_id, texts[side][cue_id]) for cue_id in chapter.cue_ids)
    left, right = [tokens(row, 0) for row in before], [tokens(row, 1) for row in after]
    pairs = sorted(((sum((a & b).values()) * 2 / (sum(a.values()) + sum(b.values())), -i, -j)
                    for i, a in enumerate(left) for j, b in enumerate(right) if a & b), reverse=True)
    matched_old, matched_new = {}, {}
    for share, i, j in pairs:
        if share >= .3 and -i not in matched_old and -j not in matched_new:
            matched_old[-i], matched_new[-j] = (-j, share), -i
    changes = []
    for j, row in enumerate(after):
        if j not in matched_new:
            changes.append(ChapterChange('added', '', row.id, '', row.title))
            continue
        was = before[matched_new[j]]
        share = matched_old[matched_new[j]][1]
        details = []
        if was.content_type != row.content_type:
            details.append('内容类型')
        if share < 1:
            details.append('字幕')
        if was.summary_text != row.summary_text:
            details.append('简介')
        if was.title != row.title:
            details.append('标题')
        shift = row.start_ms - was.start_ms
        status = 'changed' if share < 1 or was.content_type != row.content_type else 'reworded' if details else 'moved' if shift else 'same'
        changes.append(ChapterChange(status, was.id, row.id, was.title, row.title, shift, round(share, 3), details))
    changes.extend(ChapterChange('removed', row.id, '', row.title, '') for i, row in enumerate(before) if i not in matched_old)
    old_events, new_events = {row.id for row in old.events}, {row.id for row in new.events}
    outcomes = {arc.id: arc for arc in old.arcs}
    goals = [f'「{arc.goal}」：{outcomes[arc.id].status} → {arc.status}' for arc in new.arcs if arc.id in outcomes and outcomes[arc.id].status != arc.status]
    return Comparison(detail, changes, sorted(old_events - new_events), sorted(new_events - old_events), goals)
