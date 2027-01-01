"""Finish a precision draft that stopped half way (「修好再试」, 「补全没写完的部分」, 「按原说明重新写」).

Every answer the AI gave is still on disk. They are read again first, with today's rules, so a draft that was
only refused over a number is finished without asking anybody. What is really missing goes out in one request,
with the reason the last attempt was refused. A saved answer that still cannot be used is never tried twice: its reason is sent instead.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..providers.structured_output import response_object
from . import open_design

STAGES = ('geometry', 'lettering', 'motion')
UNUSABLE = (ValueError, KeyError, TypeError, IndexError)


def saved_folders(ledger_path, limit=4):
    """The draft's folder, then the attempts it was itself resumed from, newest first."""
    folders, path = [], Path(ledger_path)
    while len(folders) < limit and path.is_file() and path.parent not in folders:
        folders.append(path.parent)
        try:
            child = json.loads(path.read_text('utf8'))
            parent = json.loads(Path(child['parent_ledger']).read_text('utf8'))
            path = Path(parent['resumed_from']['ledger'])
        except (OSError, ValueError, KeyError, TypeError):
            break
    return folders


def _answer(path):
    try:
        reader = open_design.geometry_answer if path.parent.name.startswith('geometry') else response_object
        value = reader(path.read_text('utf8'))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def saved_answers(folders):
    """``(whole answers, {stage: answers})``, the newest first."""
    whole, stages = [], {name: [] for name in STAGES}
    for folder in folders:
        folder = Path(folder)
        for name in ('repair', *STAGES):
            for attempt in ('-repair-2', '-repair-1', ''):
                found = _answer(folder/(name+attempt)/'provider-original.txt')
                if found is not None:
                    (whole if name == 'repair' else stages[name]).append(found)
    return whole, stages


class _Tasks:
    """The three questions of one draft and the reader of each answer.

    A draft begun with one of the five fixed media (before 2027) has answers these readers cannot use; it is
    drawn again from its own description instead."""

    def __init__(self, job, idea):
        self.job, self.idea = job, idea
        job.context.update(idea=idea, language=open_design.LANGUAGE)
        job.preview.update(name=idea['name'], text=idea['design'])

    def geometry(self):
        return open_design.sketch_task(self.job, self.idea)

    def lettering(self, rows):
        return open_design.lettering_task(self.job, rows)

    def motion(self, rows, style):
        """The reader returns the finished work."""
        return open_design.motion_task(self.job, self.idea, rows, style)


def _first_usable(answers, read, refused):
    for answer in answers:
        try:
            return read(answer)
        except UNUSABLE as exc:
            refused.append(str(exc) or type(exc).__name__)
    return None


def finish_draft(job, idea, *, folders=(), refused_before='', feedback='', from_scratch=False):
    """``(finished work, receipt)``. At most one request; none when the saved answers are enough."""
    from .atelier_direction import save_design
    tasks, refused = _Tasks(job, idea), []
    rows = style = work = None
    if not from_scratch:
        whole, stages = saved_answers(folders)
        job.progress('review', dict(preview=dict(job.preview), public_summary='重新读取已保存的回复，不调用 AI'))
        work = _first_usable(whole, lambda answer: _combined(job, idea, tasks, answer), refused)
        if work is None:
            rows = _first_usable(stages['geometry'], tasks.geometry()[1], refused)
            if rows is not None:
                job.context['layers'] = rows
                style = _first_usable(stages['lettering'], tasks.lettering(rows)[1], refused)
            if style is not None:
                job.context['style'] = style
                work = _first_usable(stages['motion'], tasks.motion(rows, style)[1], refused)
    if work is not None:
        save_design(job, work)
        return work, dict(mode='saved_answers', requests=0, refused=refused[:6])
    reason = '；'.join(dict.fromkeys(filter(None, (*refused, str(refused_before or ''))))).strip()[:900]
    missing = [name for name, have in zip(STAGES, (rows, style, None)) if have is None]
    job.context.pop('directions', None)             # the other directions are not this draft's business
    if rows is None:
        job.context.pop('layers', None)
    if style is None:
        job.context.pop('style', None)
    work = job.ask('repair', _request(tasks, rows, style, missing, reason, feedback),
                   lambda answer: _combined(job, idea, tasks, answer, rows, style))
    save_design(job, work)
    return work, dict(mode='from_scratch' if from_scratch else 'missing_parts', requests=1, asked_for=missing,
                      told_reason=reason, refused=refused[:6])


def _request(tasks, rows, style, missing, reason, feedback):
    contracts = dict(geometry=lambda: tasks.geometry()[0], lettering=lambda: tasks.lettering(rows)[0],
                     motion=lambda: tasks.motion(rows, style)[0] if rows else open_design.MOTION)
    keys = dict(geometry='studies', lettering='style', motion='score')
    lines = [f'继续完成同一稿。一次返回一个 JSON 对象，顶层键为 {"、".join(keys[name] for name in missing)}，缺一不可。'
             '下面每一段里“只返回”“仅输出”说的是该键自己的内容。']
    if reason:
        lines.append('上一次的回复没有通过检查，原因：'+reason+'。这次的数值必须避开这个问题，不要照抄上一次的坐标。')
    if feedback:
        lines.append('用户意见优先：'+str(feedback)[:600])
    if rows:
        lines.append('主体图形已经画好，见 layers，不要重画。')
    lines += [f'【{keys[name]}】\n'+contracts[name]() for name in missing]
    return '\n'.join(lines)


def _combined(job, idea, tasks, answer, rows=None, style=None):
    """Read one answer that carries every missing part."""
    if rows is None and not isinstance(answer.get('studies', answer.get('options')), list):
        return open_design.read_whole(job, idea, answer)        # layers, style and score together
    if rows is None:
        rows = job.context['layers'] = tasks.geometry()[1](answer)
    if style is None:
        style = job.context['style'] = tasks.lettering(rows)[1](answer.get('style') if isinstance(answer.get('style'), dict) else answer)
    score = answer.get('score', {})
    if not isinstance(score, dict):
        raise ValueError('回复里缺少动作（score）')
    return tasks.motion(rows, style)[1](score)
