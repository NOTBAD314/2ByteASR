"""人工标注文件：把一个人在智能听校里的回答导成一个 JSON，以后能再载入，也能拿去评估规则。

一行就是一处回答：哪一处（编号、录音、哪几秒、哪个字）、回答是什么、当时听没听过原声、这一句回答
前后的文字、什么时候、谁做的。还没回答的也列出来，所以看得出做了多少。文件里没有声音，也不带任何
程序猜的分数。

三条不变的规矩：

- 只有人的回答算标注。``made_by`` 不是 ``person`` 的行导出时不放进去（只记条数），载入和评估时也跳过。
- 练习用的标注集（``practice``）导出的文件和每一行都带着这个记号，载不进正式标注集，评估也不收。
- 载入时按编号对；没有编号就按原素材的 SHA-256、哪几秒、哪个字对。对不上的列出来，不猜。

载入的回答走平常的决定命令，整批是一步撤销。默认不再拿去学习：同一个回答学两次没有意义，但
「当时听过原声」这件事留在记录里。已经有的同样回答不动，所以同一个文件载入两次，第二次什么都不变；
这里已经有不同回答的，保留这里的，并说出来。

不引入 Qt；决定命令在函数里才载入。
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import listen_label_set as label_set
from .listen_candidates import DECISIONS as DECISIONS_KEY

SCHEMA = '2byteasr.listen-labels'
VERSION = 1
PERSON = 'person'
# the workbench's decision name <-> the word used in the file
NAMES = {'confirm_extra': 'extra', 'keep_spoken': 'spoken', 'correct': 'corrected', 'move_prev': 'moved_left',
         'move_next': 'moved_right', 'unsure': 'not_sure', 'editing_choice': 'editing_need', 'skip': 'skipped'}
COMMANDS = {word: name for name, word in NAMES.items()}
_NEAR_S = 0.03                      # two source ranges are the same place when both ends are this close
MAX_BYTES = 64*1024*1024


class LabelFileError(ValueError):
    """The file cannot be used; ``str()`` is one plain sentence for the user."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _word(item):
    case = item.get('label_case')
    if case:
        return str(case['word'])
    span, text = item.get('span'), str(item.get('text') or '')
    return text[span[0]:span[1]] if span and span[1] > span[0] else str((item.get('suggestion') or {}).get('text') or '')


def _identity(item):
    identity = (item.get('media') or {}).get('identity') or {}
    return str(identity.get('sha256') or '').lower(), identity.get('size')


def _place(item):
    """What says which spot an item is, in every row whether it is answered or not."""
    case = item.get('label_case') or {}
    row = dict(case_id=case.get('id'), item_id=item['id'], word=_word(item), kind=item.get('kind'),
               clock=item.get('clock') or 'source', source_range=[round(float(v), 3) for v in item['source_range']])
    if case:
        row.update(set=case['set'], original_time=[case['start'], case['end']])
    return row


# ---------------------------------------------------------------- export

def payload(project, items, *, program_version='', include_others=False):
    """The label file of this project as a dict. ``items``: its listen list (``ListenItems``).

    ``include_others``: also write decisions that no person made, still marked as such; reloading and
    evaluation skip them in any case."""
    from ..projects.document_read import read_value
    decisions = read_value(project, 'studio_state', DECISIONS_KEY, None) or {}
    found = label_set.info(project)
    practice = bool(found and found.get('practice'))
    rows, undecided, left_out = [], [], {}
    digest = size = None
    for item in items.items:
        if digest is None or not digest:
            digest, size = _identity(item)
        saved = decisions.get(item['id'])
        name = saved.get('decision') if isinstance(saved, dict) else None
        if NAMES.get(name) is None:
            undecided.append(dict(_place(item), line=item.get('text') or ''))
            continue
        by = PERSON if saved.get('made_by') in (None, 'user', PERSON) else str(saved['made_by'])
        if by != PERSON and not include_others:
            left_out[by] = left_out.get(by, 0)+1
            undecided.append(dict(_place(item), line=item.get('text') or ''))
            continue
        heard = saved.get('heard')
        if saved.get('unverified'):
            heard = False
        elif heard is None and saved.get('learned'):
            heard = True                                   # a sample is only learned from a heard decision
        row = dict(_place(item), project_id=str(project.project_id), media_sha256=_identity(item)[0], decision=NAMES[name],
                   line_before=saved.get('text_before'), line_after=saved.get('text_after'),
                   corrected_text=saved.get('text_after') if name == 'correct' else None,
                   edit_intent=saved.get('edit_intent'), heard=heard, made_by=by, made_at=saved.get('made_at'),
                   learned=bool(saved.get('learned')), practice=practice)
        if saved.get('neighbour'):
            row['neighbour'] = dict(saved['neighbour'])
        if saved.get('reloaded'):
            row['reloaded'] = dict(saved['reloaded'])
        if item.get('label_case'):
            row['rule'] = dict(item['label_case'].get('rule') or {})
        rows.append(row)
    return dict(
        schema=SCHEMA, version=VERSION, tool='program', program_version=str(program_version or ''), made_at=_now(),
        practice=practice,
        label_set=(dict(title=found.get('title'), digest=found.get('digest'), cases=len(found['cases'])) if found else None),
        project=dict(id=str(project.project_id)), media=dict(sha256=digest or '', size=size),
        coverage=dict(total=len(items.items), decided=len(rows), undecided=len(undecided)),
        left_out=[dict(made_by=by, count=count) for by, count in sorted(left_out.items())],
        labels=rows, undecided=undecided)


def write(path, data):
    """Replace the file in one step: a reader sees the old one or the new one, never half of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        with scratch.open('w', encoding='utf-8', newline='\n') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(scratch, path)
    finally:
        try:
            scratch.unlink()
        except OSError:
            pass
    return path


# ---------------------------------------------------------------- reading

def check(data):
    """The payload when it is a label file this version can read, else ``LabelFileError``."""
    if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('labels'), list):
        raise LabelFileError('schema', '这不是人工标注文件，没有载入。')
    if data.get('version') != VERSION:
        raise LabelFileError('version', '这个标注文件是另一个版本的程序写的，这里读不了，没有载入。')
    seen = set()
    for row in data['labels']:
        try:
            low, high = (float(v) for v in row['source_range'])
            good = (row['decision'] in COMMANDS and isinstance(row['word'], str) and 0 <= low <= high < 1e7
                    and (row['decision'] != 'corrected' or isinstance(row.get('corrected_text'), str))
                    and row.get('heard') in (True, False, None))
        except (KeyError, TypeError, ValueError):
            good = False
        if not good:
            raise LabelFileError('row', '标注文件里有一行不完整，整个文件都没有载入。')
        if row.get('case_id'):
            if row['case_id'] in seen:
                raise LabelFileError('twice', '标注文件里同一个编号出现了两次，整个文件都没有载入。')
            seen.add(row['case_id'])
    return data


def read(path):
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise LabelFileError('schema', '这不是人工标注文件，没有载入。')
        data = json.loads(path.read_text('utf-8-sig'))
    except (OSError, UnicodeError) as exc:
        raise LabelFileError('unreadable', '标注文件打不开，没有载入。') from exc
    except ValueError as exc:
        raise LabelFileError('schema', '这不是人工标注文件，没有载入。') from exc
    return check(data)


def by_person(row):
    return row.get('made_by') == PERSON


def is_practice(data):
    return bool(data.get('practice') or any(row.get('practice') for row in data.get('labels') or ()))


# ---------------------------------------------------------------- reload

def match(row, items):
    """(item, '') for the item this row is about, or (None, why not: 'other_word' / 'other_place' / 'not_here')."""
    if row.get('case_id'):
        for item in items.items:
            case = item.get('label_case')
            if case and case['id'] == row['case_id']:
                if case['word'] != row['word']:
                    return None, 'other_word'
                if row.get('set') != case['set'] or abs(float((row.get('original_time') or [-1])[0])-float(case['start'])) > _NEAR_S:
                    return None, 'other_place'
                return item, ''
    digest = str(row.get('media_sha256') or '').lower()
    low, high = row['source_range']
    if not digest or not row['word']:
        return None, 'not_here'
    found = [item for item in items.items
             if _identity(item)[0] == digest and _word(item) == row['word'] and (item.get('clock') or 'source') == row.get('clock', 'source')
             and abs(item['source_range'][0]-low) <= _NEAR_S and abs(item['source_range'][1]-high) <= _NEAR_S]
    if len(found) == 1:
        return found[0], ''
    return None, 'not_here'


def _order(pairs):
    """The answers in the order they were given. A whole-line correction typed over the untouched line
    comes before the others of its line: the line it was typed over is only there at the start."""
    def key(pair):
        row, item = pair
        case = item.get('label_case')
        first = row['decision'] == 'corrected' and row.get('line_before') == item.get('text') and case is not None
        return (not first, str(row.get('made_at') or ''))
    return sorted(pairs, key=key)


def _same(row, saved):
    return (NAMES.get(saved.get('decision')) == row['decision']
            and (row['decision'] != 'corrected' or saved.get('text_after') == row.get('corrected_text')))


def load(target, data, items, *, learn=False):
    """Put a label file's answers back as decisions. ``target``: a workbench page or a bare project.

    Returns ``{applied, unchanged, kept, skipped, unmatched, refused, text_differs}``: counts and, for
    everything that was not applied, one row ``{case_id, word, source_range, why}``. On a page the whole
    load is one undo step. ``learn``: hand heard answers to the personal learning as if just given
    (off: a reload is the same answer again, not a new one)."""
    from ..projects.document_read import read_value
    from ..timeline import listen_commands as commands
    data = check(data)
    project, page = (target.project, target) if hasattr(target, 'undo_stack') else (target, None)
    found = label_set.info(project)
    if is_practice(data) != bool(found and found.get('practice')):
        raise LabelFileError('practice', '这是练习时的标注，不能载入正式的工程。' if is_practice(data)
                             else '这是正式的标注，不能载入练习用的工程。')
    report = dict(applied=[], unchanged=0, kept=[], skipped=[], unmatched=[], refused=[], text_differs=[])

    def note(row, why, message=''):
        out = dict(case_id=row.get('case_id'), word=row.get('word'), source_range=row.get('source_range'), why=why)
        return dict(out, message=message) if message else out
    pairs, taken = [], set()
    items.refresh(project)
    for row in data['labels']:
        if not by_person(row):
            report['skipped'].append(note(row, 'not_a_person'))
            continue
        item, why = match(row, items)
        if item is None or item['id'] in taken:
            report['unmatched'].append(note(row, why or 'twice'))
            continue
        taken.add(item['id'])
        saved = (read_value(project, 'studio_state', DECISIONS_KEY, None) or {}).get(item['id'])
        if isinstance(saved, dict) and saved.get('decision'):
            if _same(row, saved):
                report['unchanged'] += 1
            else:
                report['kept'].append(note(row, 'other_answer_here'))
            continue
        pairs.append((row, item))
    stack = page.undo_stack if page is not None and pairs else None
    from ..projects.unified_document import attached
    # Each signed decision needs a separate current source and Rust revision.
    # Group only the Qt undo cursor, never bypass per-decision validation.
    native = stack is not None and attached(project) is not None
    if native and getattr(stack,'_listen_import',None) is not None:
        raise LabelFileError('busy','已有标注正在载入')
    opened, last = False, {}
    try:
        for row, item in _order(pairs):
            name = COMMANDS[row['decision']]
            typed = row.get('corrected_text') if name == 'correct' else None
            try:
                if name == 'correct' and row.get('line_before') != item.get('text'):
                    raise commands.DecisionRefused('stale', '这一句现在的文字和标注时不一样，没有改动。')
                record = commands.make_record(project, item, name, typed=typed, edit_intent=(row.get('edit_intent') or 'UNKNOWN')
                                              if name == 'correct' else None, sound_checked=row.get('heard') is True)
            except (commands.DecisionRefused, ValueError) as exc:
                report['refused'].append(note(row, 'refused', str(exc)))
                continue
            record.update(decision_id=uuid.uuid4().hex, made_by='user', made_at=row.get('made_at') or record['made_at'],
                          reloaded=dict(tool=str(data.get('tool') or ''), file_made_at=data.get('made_at'), loaded_at=_now()))
            if row.get('heard') is None:
                record['sound_checked'] = None
            if stack is not None and not opened:           # nothing to load leaves no empty step behind
                if native:
                    stack._listen_import=object()
                else:
                    stack.beginMacro('载入人工标注')
                opened = True
            result = commands.apply(target, record, item=item, learning='auto' if learn and row.get('heard') is True else None)
            if not result.ok:
                report['refused'].append(note(row, 'refused', str(result.message)))
                continue
            report['applied'].append(note(row, ''))
            items.refresh(project)
            when = str(row.get('made_at') or '')
            if row.get('line_after') is not None and when >= last.get(item['cue_id'], ('',))[0]:
                last[item['cue_id']] = (when, row, item)   # the line as the person last left it
    finally:
        if opened:
            if native:
                del stack._listen_import
            else:
                stack.endMacro()
    for _when, row, item in last.values():
        if item.get('text') != row['line_after']:
            report['text_differs'].append(note(row, 'text_differs'))
    return report


__all__ = ['COMMANDS', 'LabelFileError', 'NAMES', 'PERSON', 'SCHEMA', 'VERSION', 'by_person', 'check', 'is_practice', 'load',
           'match', 'payload', 'read', 'write']
