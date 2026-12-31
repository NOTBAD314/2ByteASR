"""标注集：一批要请人听一遍、下结论的字，做成一个普通工程，在智能听校里逐处标注。

工程格式不变，多出来的内容只有 ``generation_metadata['listen_label_set']`` 这一格。里面每一处
有固定编号（``S-001``……）、它在哪段录音的哪一秒、哪个字、这一句识别写下的原文，还有现行规则当时
怎么处理它。没有任何一处事先认定是错的。

这样的工程，听校清单只列标注集里的字，按录音和时间排（``build``）；规则另外能挑出的提示不混进来。
个人学习的建议也不显示：它会影响人的判断。答案存在平常的地方
（``studio_state['current_issue_decisions']``）。同一句里可以有好几处，前一处删掉一个字以后，
后面几处的位置按标注集存下的原文重新对；已经回答过的不因为这一句后来又变了就重新变成没回答——
答案说的是那一秒的声音。

不引入 Qt，不读声音，不改工程。
"""
from __future__ import annotations

import hashlib
from difflib import SequenceMatcher

from . import listen_candidates as candidates

KEY = 'listen_label_set'                 # in generation_metadata
SCHEMA = '2byteasr.listen-label-set'
VERSION = 1
_WHERE_LABELS = {'extra_tail': '句尾的字', 'extra_head': '句首的字', 'extra_inside': '句中的字'}
_MOVED = frozenset(('move_prev', 'move_next'))
_GONE = _MOVED | {'confirm_extra'}

# What the rules did with the case when the set was made. One whole sentence per outcome, so every
# language can say it in its own order. No score, no percentage.
_SAID = {
    ('unjudged', ''): '{case} · 现行规则没有判断过这个字，原文保留',
    ('keep', ''): '{case} · 现行规则判断保留',
    ('keep', 'heard'): '{case} · 现行规则判断保留：至少一路本地声音证据听到了它',
    ('keep', 'not_sure'): '{case} · 现行规则判断保留：本地声音证据没有把握说它不在',
    ('review', ''): '{case} · 现行规则列为待听',
    ('review', 'another_sound'): '{case} · 现行规则列为待听：没听到这个字，但在这里听到别的音',
    ('review', 'listeners_disagree'): '{case} · 现行规则列为待听：两路本地声音证据意见不一',
    ('review', 'part_of_word'): '{case} · 现行规则列为待听：没听到，但它是一个词的一部分',
    ('review', 'text_only'): '{case} · 现行规则列为待听：只有主识别写了它，没有量到声音',
    ('remove', ''): '{case} · 现行规则会自动去掉它（这里没有去掉）',
    ('remove', 'absent_both'): '{case} · 现行规则会自动去掉它：两路本地声音证据都没听到（这里没有去掉）',
    ('move', ''): '{case} · 现行规则会把它移到相邻的一句（这里没有移）',
}
# The list says an item's reason through the candidates' own templates.
candidates._REASONS.update({f'label_{action}_{reason}': text for (action, reason), text in _SAID.items()})


def info(project):
    """The project's label set, or None for an ordinary project."""
    if project is None:
        return None
    try:
        from ..projects.document_read import read_value
        found = read_value(project, 'generation_metadata', KEY, None)
    except Exception:
        return None
    return found if hasattr(found, 'get') and found.get('schema') == SCHEMA and found.get('cases') else None


def digest(cases):
    """One short name for the cases themselves (not for what the rules said about them)."""
    rows = sorted((str(c['id']), str(c['set']), round(float(c['start'])*1000), str(c['word'])) for c in cases)
    return hashlib.sha256(repr(rows).encode('utf-8')).hexdigest()[:16]


def kind_text(item):
    """The tag of an item: its plain place in the line for a label case, which nobody has called wrong."""
    if isinstance(item.get('label_case'), dict):
        return _WHERE_LABELS.get(item.get('kind'), '需要确认')
    return candidates.kind_label(item['kind'])


def learning_of(project):
    """``{'learning': None}`` for a practice set: pressing keys there never teaches anything."""
    found = info(project)
    return {'learning': None} if found is not None and found.get('practice') else {}


def reason_code(rule):
    action = str((rule or {}).get('action') or 'unjudged')
    if not (rule or {}).get('judged'):
        action = 'unjudged'
    if action not in ('unjudged', 'keep', 'review', 'remove', 'move'):
        action = 'review'
    reason = str((rule or {}).get('reason') or '')
    return f"label_{action}_{reason if (action, reason) in _SAID else ''}"


def _blocks(base, text):
    if base == text:
        return [(0, 0, len(text))]
    return [m for m in SequenceMatcher(None, base, text, autojunk=False).get_matching_blocks() if m[2]]


def _without(line, gone):
    out = {i for low, high in gone for i in range(low, high)}
    kept = [i for i in range(len(line)) if i not in out]
    return kept, ''.join(line[i] for i in kept)


def locate(line, gone, at, text):
    """Where the characters ``line[at[0]:at[1]]`` stand in ``text`` now; None when they are not there.

    ``gone``: ranges of ``line`` that earlier answers took out of it. They are left out first, so of
    two equal neighbours the one that was removed is never taken for the one that is still there."""
    kept, base = _without(line, [spot for spot in gone if list(spot) != list(at)])
    if at[0] not in kept:
        return None
    start, size = kept.index(at[0]), at[1]-at[0]
    for a, b, length in _blocks(base, text):
        if a <= start and start+size <= a+length:
            return [b+start-a, b+start-a+size]
    return None


def place_of(line, gone, at, text):
    """The empty place ``[p, p]`` where those characters stood, so 「确实有说」 can put them back. When a
    correction replaced the words around them too, it is where the untouched words before them end."""
    kept, base = _without(line, [*gone, at])
    point = sum(1 for i in kept if i < at[0])
    if not any(c.isalnum() for c in base[:point]):
        return [0, 0]
    if not any(c.isalnum() for c in base[point:]):
        last = max((i for i, c in enumerate(text) if c.isalnum()), default=-1)+1
        return [last, last]
    last = 0
    for a, b, length in _blocks(base, text):
        if a < point <= a+length or a <= point < a+length:
            return [b+point-a, b+point-a]
        if a+length < point:
            last = b+length
    return [last, last]


def _item(case, place, identity):
    code = reason_code(case.get('rule'))
    evidence = dict(primary=dict(text=case['line'], **({'model': case['model']} if case.get('model') else {})),
                    sources=['label_set'])
    others = [dict(model=str(o.get('model') or ''), text=str(o['text'])) for o in case.get('others') or () if o.get('text')]
    if others:
        evidence['others'] = others
    if case.get('words'):
        evidence['words'] = [dict(w) for w in case['words']]
    return dict(
        id=candidates.item_id(case['kind'], case['cue_id'], case['at_s'][0], case['word']), kind=case['kind'], group='other',
        cue_id=case['cue_id'], prev_cue_id=case.get('prev_cue_id'), next_cue_id=case.get('next_cue_id'), text='', span=None,
        # What a decision reads when it needs the word; the set itself proposes nothing.
        suggestion=dict(action='none', text=case['word']), reason=dict(code=code, params=dict(case=case['id'])),
        source_range=[float(case['at_s'][0]), float(case['at_s'][1])], clock='source', media=dict(identity=identity, lane=None),
        priority=float(-place), evidence=evidence, state='open', decision=None, decision_name=None, tier=2, time_ms=0,
        prev_text='', next_text='', learn='',
        label_case=dict(id=case['id'], set=case['set'], start=case['start'], end=case['end'], word=case['word'],
                        rule=dict(case.get('rule') or {})))


class LabelSetItems(candidates.ListenItems):
    """The cases of a label set as listen items: the same list, settled by the set's own record."""

    def __init__(self, items, cases, build_ms=0.0):
        super().__init__(items, build_ms=build_ms)
        self.cases = {item['id']: case for item, case in zip(items, cases)}
        self.together = {}
        for item in items:
            self.together.setdefault(item['cue_id'], []).append(item['id'])

    @staticmethod
    def _span(case, gone, text, name):
        """The word's characters in the line, or the empty place it was taken from (by this answer, or by
        a correction of the whole line): every answer can still be given, and changed after a restart."""
        if name == 'confirm_extra':
            alone, without = _without(case['line'], gone)[1], _without(case['line'], [*gone, case['at']])[1]
            if text == without or text != alone:
                return place_of(case['line'], gone, case['at'], text)
        return locate(case['line'], gone, case['at'], text) or place_of(case['line'], gone, case['at'], text)

    def refresh(self, project, cue_ids=None):
        from ..projects.document_read import read_cues, read_value
        texts = {str(cue.id): (str(cue.text or ''), int(cue.start_ms)) for cue in read_cues(project)}
        decisions = read_value(project, 'studio_state', candidates.DECISIONS, None) or {}
        names = {}
        for item in self.items:
            saved = decisions.get(item['id'])
            names[item['id']] = saved.get('decision') if isinstance(saved, dict) else None
        changed = []
        for item in self.items:
            keys = ('text', 'span', 'prev_text', 'next_text', 'state', 'decision', 'learn', 'gone')
            before = tuple(item.get(key) for key in keys)
            case, saved, name = self.cases[item['id']], decisions.get(item['id']), names[item['id']]
            own = texts.get(item['cue_id'])
            if own is None:
                item['text'], item['gone'] = '', True
            else:
                item['text'], item['time_ms'] = own
                item.pop('gone', None)
            for field, key in (('prev_text', item['prev_cue_id']), ('next_text', item['next_cue_id'])):
                item[field] = texts.get(key, ('', 0))[0]
            gone = [self.cases[other]['at'] for other in self.together[item['cue_id']]
                    if names[other] in _GONE and other != item['id']]
            item['span'] = None if own is None or name in _MOVED else self._span(case, gone, item['text'], name)
            item['decision_name'] = name
            item['decision'] = (saved.get('decision_id') or name) if name else None
            item['state'] = 'open' if not name else 'skipped' if name == 'skip' else 'done'
            item['learn'] = ('' if not name else 'learned' if saved.get('learned') else 'unheard' if saved.get('unverified')
                             else 'excluded')
            if tuple(item.get(key) for key in keys) != before:
                changed.append(item['id'])
        if changed:
            self._selected, self._counts = {}, None
        return changed


def build(project, *, advise=None):
    """The listen list of this project: its label set when it has one, else the rules' own list."""
    found = info(project)
    if found is None:
        return candidates.build(project, advise=advise)
    import time
    from ..projects.document_read import read_value
    started = time.perf_counter()
    identity = read_value(project, 'generation_metadata', 'media_identity', None) or None
    cases = [dict(case) for case in found['cases']]
    items = LabelSetItems([_item(case, place, identity) for place, case in enumerate(cases)], cases)
    items.refresh(project)
    items.build_ms = (time.perf_counter()-started)*1000
    return items


__all__ = ['KEY', 'SCHEMA', 'VERSION', 'LabelSetItems', 'build', 'digest', 'info', 'kind_text', 'learning_of', 'locate', 'place_of',
           'reason_code']
