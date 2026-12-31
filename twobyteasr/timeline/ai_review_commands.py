"""Writing the notes and locks of ``ai_review``, one undo step each (2026-12-23).

Each function gives a command to push, or None when there is nothing to do."""
from __future__ import annotations

import copy
import time
from contextlib import contextmanager

from . import ai_review as ar
from . import edit_ledger as el
from .edit_ledger_commands import LedgerCommand, drop_last_macro

NEWER = '这个工程里的意见和锁来自更新版本的兔白字幕，请先更新兔白字幕'
NO_LOCK = {'withdrawn': '已经撤掉了，不用锁', 'fixed': '切开、删段和换顺序没有东西可以锁', 'old': '太久以前的修改，不能锁'}


class ReviewCommand(LedgerCommand):
    """Only the notes and locks: the timeline does not change."""
    KEY, TEXT = ar.KEY, 'AI 剪辑：意见'


_writes = {}                    # {project id: steps an AI made since the program runs}


def writes(project) -> int:
    """Another number than before: an AI, not the person, changed something since. Its answers to notes do not count."""
    return _writes.get(getattr(project, 'project_id', None), 0)


def _last_step(stack):
    try:
        return stack.index(), stack.command(stack.index() - 1)
    except (AttributeError, RuntimeError):                  # there is none, or it went with its project
        return None


@contextmanager
def held(project, stack, later=False):
    """An AI writes in here without a ``Writing``: a tool that knows nothing of locks. When it is done and a lock did not
    hold, what it did on the undo ``stack`` is taken back and ``Locked`` is raised. What stays is one of ``writes``;
    ``later``: it is one in any case, a button that was pressed in here may write a moment after."""
    guard, was = ar.Guard(project), _last_step(stack)
    there = [stack.command(number) for number in range(stack.count())] if guard else []
    top = stack.command(stack.index() - 1) if there else None
    yield
    said = guard.broken(project)
    if not said:
        now = _last_step(stack)
        if later or None not in (was, now) and now != was and not isinstance(now[1], ReviewCommand):
            _writes[getattr(project, 'project_id', None)] = writes(project) + 1
        return
    while stack.index() and stack.command(stack.index() - 1) not in there:     # by the steps, not by their number: a full
        drop_last_macro(stack)                                                 # stack drops its oldest one at each push
    if top is None:
        stack.setIndex(0)
    elif top in (left := [stack.command(number) for number in range(stack.count())]):       # it may have gone back or forward
        stack.setIndex(left.index(top) + 1)
    raise ar.Locked(said)


def _table(project) -> tuple:
    if ar.newer(project):
        raise ValueError(NEWER)
    return ar._stored(project), ar.read(project)


def _command(project, before, table, text):
    command = ReviewCommand(project, before, table)
    command.setText(text)
    return command


def _said(text) -> str:
    return ' '.join(str(text or '').split())[:ar.MOST_TEXT]


def ring_of(points) -> list:
    """A drawn line as a note keeps it: shares of the picture inside it, not more points than a round line needs."""
    points = [[round(min(1., max(0., float(x))), 4), round(min(1., max(0., float(y))), 4)] for x, y in points]
    step = max(1., (len(points) - 1) / (ar.MOST_POINTS - 1))
    return [points[round(number * step)] for number in range(int((len(points) - 1) / step) + 1)] if points else []


def note_command(project, at_ms, text, ring=(), note_id=''):
    """A note at this moment of the film, or the one with ``note_id`` said again: then it is open once more."""
    before, table = _table(project)
    if not _said(text):
        return None
    if note_id:
        note = next(item for item in table['notes'] if item['id'] == note_id)
    else:
        if len(table['notes']) >= ar.MOST_NOTES:            # the oldest ones that are settled make room
            settled = [item for item in table['notes'] if item['state'] in ('done', 'left')]
            if not settled:
                raise ValueError(f'意见最多记 {ar.MOST_NOTES} 条，先把记好的交给 AI')
            table['notes'].remove(settled[0])
        note = {'id': f'n{table["next"]}'}
        table['next'] += 1
        table['notes'].append(note)
    at_ms = max(0, round(at_ms))
    note.update(at=time.strftime('%Y-%m-%dT%H:%M:%S'), at_ms=at_ms, **el.pinned(el.moments(project), at_ms),
                ring=ring_of(ring), text=_said(text), state='open', answer='', edits=[],
                on=ar.seen_at(project, at_ms), since=el.read(project)['next'])
    _believe(note)
    return _command(project, before, table, 'AI 剪辑：改意见' if note_id else 'AI 剪辑：记下意见')


def drop_command(project, note_ids):
    before, table = _table(project)
    left = [note for note in table['notes'] if note['id'] not in set(note_ids)]
    if len(left) == len(table['notes']):
        return None
    table['notes'] = left
    return _command(project, before, table, 'AI 剪辑：删掉意见')


def hand_command(project):
    """All open notes are the AI's to do now."""
    before, table = _table(project)
    found = [note for note in table['notes'] if note['state'] == 'open']
    for note in found:
        note['state'] = 'handed'
    return _command(project, before, table, 'AI 剪辑：把意见交给 AI') if found else None


def _believe(note, *doubts):
    for doubt in ('claimed', 'unnamed'):
        note.pop(doubt, None)
    note.update(dict.fromkeys(doubts, True))


def answer_command(project, answers, unchanged=None, stood=None):
    """What the AI says to notes: ``[{'id', 'done': bool, 'say', 'edits': [ids of its edits]}]``; None when they say so
    already. ``unchanged``: ids of the notes since which the AI changed nothing; None when the caller does not know. Such
    a note is only done with an edit that was made for it and stands; else it is ``left``, and ``claimed``. ``stood``:
    ``{note id: ids of the edits there were when the AI read it}``: one of them that it took back is an answer too."""
    before, table = _table(project)
    known, edits = {note['id']: note for note in table['notes']}, {change['id']: change['state'] for change in el.read(project)['changes']}
    was = copy.deepcopy(table)
    for answer in answers:
        note = known.get(str(answer.get('id')))
        if note is None:
            raise ValueError(f'没有意见「{answer.get("id")}」，编号看 list_notes')
        unknown = [str(item) for item in answer.get('edits') or () if str(item) not in edits]
        if unknown:
            raise ValueError(f'没有修改「{"、".join(unknown)}」，编号看 list_edits 或写入结果里的 edit_id')
        if not _said(answer.get('say')):
            raise ValueError('每条意见都要写 say：怎么改的，或为什么没改，一句话，写给用户看')
        named = [str(item) for item in answer.get('edits') or ()]
        stands = {*((note.get('on') or {}).get('edits') or ()), *(stood or {}).get(note['id'], ())}
        proof = unchanged is None or any(
            edits[item] in ('on', 'fixed') and int(item[1:]) >= note.get('since', 0)
            or edits[item] == 'withdrawn' and item in stands and note['id'] not in unchanged for item in named)
        claimed = bool(answer.get('done')) and not proof and note['id'] in unchanged
        note.update(state='done' if answer.get('done') and not claimed else 'left', answer=_said(answer['say']), edits=named)
        _believe(note, *(['claimed'] if claimed else ['unnamed'] if answer.get('done') and not proof else []))
    return _command(project, before, table, 'AI 剪辑：AI 回复了意见') if table != was else None


def lock_command(project, edit_id, on=True):
    """Lock one of the AI's edits for as long as it is seen or heard, or let it go again."""
    before, table = _table(project)
    others = [lock for lock in table['locks'] if lock['edit'] != edit_id]
    if not on:
        if len(others) == len(table['locks']):
            return None
        table['locks'] = others
        return _command(project, before, table, 'AI 剪辑：解锁')
    row = next((row for row in el.rows(project) if row['id'] == edit_id), None)
    if row is None or row['gone'] or row['off'] or row['state'] in NO_LOCK:
        raise ValueError('没有这一处' if row is None else NO_LOCK.get(row['state'], '已经不在时间轴上'))
    table['locks'] = others + [{'id': f'k{table["next"]}', 'edit': edit_id}]
    table['next'] += 1
    return _command(project, before, table, 'AI 剪辑：锁住')
