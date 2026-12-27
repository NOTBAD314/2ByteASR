"""Going to a recorded step of the edit history: check it against the project, then apply it.

A jump first checks that the project still holds what the step recorded, so that nothing done
outside the history is lost. Seven things change without anybody editing the project, and a
difference in them alone is no such edit:
  * ``appearance_generation`` counts repaints: every undo and redo raises it again;
  * a caption can end a little early to give way to the next speaker (``display_handoff``).
    Edits nearby and every opening plan that again. The caption's own end is in the note;
  * a translation nobody has edited yet is given the context it is first seen in when a
    project is opened (``subtitle_translation.prepare_context_dependencies``);
  * a translation written into the shown text alone (``SetCueTranslationCommand``) is adopted
    by its record at the next opening or translation dialog (``subtitle_translation.migrate``).
    The shown text itself is compared like any other field;
  * moving a caption, and moving it back, leaves its last interval in its word receipt
    (``display_interval``, a trace no rule goes by) and writes out a clock offset of zero;
  * an opening finds the words of a caption that has none in the recognition evidence
    (``studio_caption_timeline.recover_caption_words``) and says so in ``word_recovery``;
  * undoing a first entry can leave an empty list, an empty text or a default where nothing
    was written before (``_nothing``), and another branch may never have had the container.

No Qt here. ``edit_journal`` makes and stores the records.
"""
from __future__ import annotations

from copy import deepcopy
from itertools import groupby

COUNTER = 'appearance_generation'
NOTE = 'display_handoff'
CONTEXT = ('source_context_identity', 'source_context_cues', 'source_context_basis')
TRANSLATIONS = ['generation_metadata', 'translation_records']
RECEIPTS = ['studio_state', 'caption_timeline', 'instances']
INTERVAL, CLOCK = 'display_interval', 'word_clock_offset_ms'
RECOVERY, WORDS = 'word_recovery', ('words', 'word_base_words')
# Where the words of a caption stand. An opening that finds them writes these anew.
PLACED = (CLOCK, 'evidence_clock_offset_ms', 'word_base_interval')


def _observed(context):
    """Whether this context is only what an opening filled in, or names nothing: an opening fills those in too."""
    from ..subtitle_rules.subtitle_translation import OBSERVED_CONTEXT
    return not context.get('source_context_identity') or context.get('source_context_basis') == OBSERVED_CONTEXT


def _own_end(start, end, note):
    """Where a caption ends when it does not give way to the next speaker."""
    base = note.get('base_display_interval_ms') if isinstance(note, dict) else None
    if (base and note.get('version') == 'editorial-handoff-v1' and note.get('display_interval_ms') == [start, end]
            and len(base) == 2 and base[0] == start):
        return max(end, base[1])
    return end


def _own_row(row):
    transform = dict(row.get('transform') or {})
    end = _own_end(row.get('start_ms'), row.get('end_ms'), transform.pop(NOTE, None))
    return {**{key: value for key, value in row.items() if key != COUNTER}, 'end_ms': end, 'transform': transform}


def _own_translations(value):
    if not isinstance(value, dict):
        return value
    if 'source_context_basis' in value and _observed(value):
        value = {key: part for key, part in value.items() if key not in CONTEXT}
    return {key: _own_translations(part) for key, part in value.items()}


def _before_adoption(record):
    """A translation record as it was before it adopted the shown text; None for a person's edit or a request."""
    replaced = record.get('previous') or ()
    if (record.get('origin') != 'manual' or not replaced or 'manual_punctuation_epoch' in record
            or not _observed({key: record[key] for key in CONTEXT if key in record})):
        return None
    return {**record, **replaced[0], 'previous': replaced[1:]}


def _adopted(now, then):
    """Whether one of two translation records is the other after it adopted the shown text."""
    def leads(first, later):
        before = _before_adoption(later)
        # Four earlier texts and the replaced one are kept: the fifth may be gone.
        return before is not None and before['previous'] == list(first.get('previous') or ())[:4] and all(
            before.get(key) == first.get(key) for key in ('text', 'origin', 'source_text', 'updated_at', 'target'))
    return isinstance(now, dict) and isinstance(then, dict) and (leads(now, then) or leads(then, now))


def _same_translations(path, now, then):
    now, then = _own_translations(now), _own_translations(then)
    if now == then or path[2:] == ['history']:
        return True
    if len(path) == 4:
        return _adopted(now, then)
    if path[2:] not in ([], ['records']) or not isinstance(now, dict) or not isinstance(then, dict):
        return False
    return now.keys() - {'history'} == then.keys() - {'history'} and all(
        _same_translations([*path, key], now[key], then[key]) for key in now.keys() & then.keys())


def _own_receipt(receipt):
    if not isinstance(receipt, dict):
        return receipt
    return {key: value for key, value in receipt.items() if key != INTERVAL and (key != CLOCK or value)}


def _wordless(receipt):
    """A word receipt as it was before an opening found the caption's words."""
    before = receipt[RECOVERY].get('previous_alignment', '')
    return {**{key: value for key, value in receipt.items() if key != RECOVERY}, **{key: [] for key in WORDS},
            'word_alignment': before, 'word_base_alignment': before, CLOCK: 0}


def _same_receipt(now, then):
    if now == then or _own_receipt(now) == _own_receipt(then):
        return True
    if not isinstance(now, dict) or not isinstance(then, dict) or bool(now.get(RECOVERY)) == bool(then.get(RECOVERY)):
        return False
    found, bare = (now, then) if now.get(RECOVERY) else (then, now)
    apart = {INTERVAL, *PLACED, *WORDS, 'word_base_alignment'}
    found = _wordless(found)
    return not bare.get('words') and all(found.get(key, '') == bare.get(key, '')
                                         for key in found.keys() | bare.keys() if key not in apart)


def _same_receipts(now, then):
    return (isinstance(now, dict) and isinstance(then, dict) and now.keys() == then.keys()
            and all(_same_receipt(now[key], then[key]) for key in now))


def _nothing(key, value):
    """Whether ``value`` under ``key`` says the same as no entry at all."""
    from .studio_project import SPEAKER_NAME_STYLE_FIELDS
    return (value is None or value == '' or value == [] or value == {} or key == 'stream_ordinal' and value == -1
            or key in SPEAKER_NAME_STYLE_FIELDS and not value)


def _said(value):
    """``value`` without the entries that say nothing."""
    if isinstance(value, dict):
        return {key: _said(part) for key, part in value.items() if not _nothing(key, part)}
    return [_said(part) for part in value] if isinstance(value, (list, tuple)) else value


def unchanged(path, current, recorded):
    """Whether ``current`` is what was recorded at ``path``, apart from what the program fills in itself."""
    if current == recorded or _said(current) == _said(recorded):
        return True
    if path[:3] == RECEIPTS and len(path) == 4:
        return _same_receipt(current, recorded)
    if path == RECEIPTS:
        return _same_receipts(current, recorded)
    if path == RECEIPTS[:2] and isinstance(current, dict) and isinstance(recorded, dict):
        return (current.keys() == recorded.keys() and all(
            current[key] == recorded[key] or key == RECEIPTS[2] and _same_receipts(current[key], recorded[key])
            for key in current))
    if path == ['cues']:
        return len(current) == len(recorded) and all(
            now == then or isinstance(now, dict) and isinstance(then, dict) and _own_row(now) == _own_row(then)
            for now, then in zip(current, recorded))
    return path[:2] == TRANSLATIONS and _same_translations(path, current, recorded)


def replay(data, record, reverse):
    """Apply one record, or its reverse, to ``data``. ValueError when ``data`` holds something else there."""
    path, old, new, *splice = record
    if reverse:
        old, new = new, old
    parent = data
    for part in path[:-1]:
        if isinstance(parent, dict) and part not in parent and not old:
            parent[part] = {}       # this branch began without the container
        parent = parent[part]
    key = path[-1]
    if splice == ['speaker_fields_v1'] and path == ['cues']:
        _replay_speakers(parent[key], old, new)
    elif splice:
        start, sequence = splice[0], parent.setdefault(key, []) if isinstance(parent, dict) else parent[key]
        if (not isinstance(sequence, list) or not 0 <= start <= len(sequence)
                or not unchanged(path, sequence[start:start+len(old)], old)):
            raise ValueError('列表已在历史之外改变，未覆盖当前内容')
        sequence[start:start+len(old)] = deepcopy(new)
    else:
        present = not isinstance(parent, dict) or key in parent
        held = [parent[key]] if present else []
        if (not unchanged(path, held[0], old[0]) if held and old else not all(_nothing(key, value) for value in held or old)):
            raise ValueError('字段已在历史之外改变，未覆盖当前内容')
        if new:
            parent[key] = deepcopy(new[0])
        elif isinstance(parent, dict):
            parent.pop(key, None)
        else:
            del parent[key]


def _replay_speakers(cues, old, new):
    if len(old) != len(new):
        raise ValueError('无效的说话人历史')
    for previous, updated in zip(old, new):
        rank, identity, speaker, *timing = previous
        if updated[:2] != previous[:2] or not 0 <= rank < len(cues):
            raise ValueError('说话人历史位置已改变')
        cue = cues[rank]
        if cue['id'] != identity or cue['speaker_id'] != speaker or (timing and
                _own_end(cue['start_ms'], cue['end_ms'], cue['transform'].get(NOTE))
                != _own_end(cue['start_ms'], *timing)):
            raise ValueError('字幕在历史之外改变，未覆盖当前内容')
        cue['speaker_id'] = updated[2]
        if timing:
            cue['end_ms'] = updated[3]
            if updated[4] is None:
                cue['transform'].pop(NOTE, None)
            else:
                cue['transform'][NOTE] = deepcopy(updated[4])


def replay_step(data, records, reverse, find_words=None):
    """Apply one step's records, or take them back.

    Records about the same caption, word receipt or translation stand together, and are met
    together: what one field may hold depends on the others. ``find_words(data)`` does what an
    opening does for captions without words; it is asked when a step was made after one."""
    records = list(reversed(records)) if reverse else records
    if find_words is not None and any(_wants_words(data, record, reverse) for record in records):
        find_words(data)
    for (kind, key), run in groupby(records, _subject):
        run = list(run)
        if kind == 'cues':
            run = _meet_caption(data['cues'][key], run, reverse)
        elif kind == 'instances':
            run = _meet_receipt(data[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]][key], run, reverse)
        elif kind == 'records':
            _meet_translation(data[TRANSLATIONS[0]][TRANSLATIONS[1]]['records'][key], run, reverse)
        elif kind == 'history' and not _fits(data[TRANSLATIONS[0]][TRANSLATIONS[1]].get('history'), 3, run, reverse):
            continue        # a log of the last fifty translation runs, and adoptions are among them
        for record in run:
            replay(data, record, reverse)
        if kind == 'records':
            _drop_nameless_context(data[TRANSLATIONS[0]][TRANSLATIONS[1]]['records'][key])


def _subject(record):
    path = record[0]
    if path[0] == 'cues' and len(path) > 2:
        return 'cues', path[1]
    if path[:3] == [*TRANSLATIONS, 'records'] and len(path) > 4:
        return 'records', path[3]
    if path[:3] == [*TRANSLATIONS, 'history']:
        return 'history', None
    if path[:3] == RECEIPTS and len(path) > 4:
        return 'instances', path[3]
    return '', None


def _fits(value, depth, records, reverse):
    """Whether these records find exactly what they recorded in ``value``, which stands ``depth`` deep."""
    trial = deepcopy(value)
    for part in reversed(records[0][0][:depth]):
        trial = {part: trial}
    try:
        for record in records:
            replay(trial, record, reverse)
    except (ValueError, KeyError, IndexError, TypeError):
        return False
    return True


def _meet_caption(row, run, reverse):
    """The records of ``run`` still to be applied to ``row``, once its repaints and its giving way are settled."""
    run = [record for record in run if record[0][2] != COUNTER]
    showing = [record for record in run if record[0][2] == 'end_ms' or record[0][2:4] == ['transform', NOTE]]
    if not showing or _fits(row, 2, showing, reverse):
        return run
    # The caption gives way differently now than when the step was made.
    timing = [record for record in run if record[0][2] == 'start_ms' or record in showing]
    start, end, note = row['start_ms'], row['end_ms'], row['transform'].get(NOTE)
    then = _recorded_timing(timing[::-1], 2 if reverse else 1, start)
    later = _recorded_timing(timing, 1 if reverse else 2, start)
    if then['own'] not in (None, _own_end(start, end, note)):
        raise ValueError('字幕时间已在历史之外改变，未覆盖当前内容')
    if later['own'] is not None:
        row['transform'].pop(NOTE, None)
        row['end_ms'] = later['own']
        if later['note'] and _own_end(later['start'], later['end'], later['note']) == later['own']:
            row['end_ms'], row['transform'][NOTE] = later['end'], deepcopy(later['note'])
    return [record for record in run if record not in showing]


def _recorded_timing(records, side, start):
    """What ``records`` say about one caption's timing on one side of a step. ``own`` is None when they do not.

    ``records`` run towards that side, so the last word counts. A note that existed before and after
    is recorded by its changed entries only; those still name the caption's own end."""
    known = dict(start=start, end=None, note=None, base=None, shortened=None)
    for path, *sides in ((record[0], record[1], record[2]) for record in records):
        value = sides[side-1][0] if sides[side-1] else None
        if path[2] in ('start_ms', 'end_ms'):
            known[path[2][:-3]] = value
        elif len(path) == 4:
            known.update(note=value, base=None, shortened=None)
        elif path[4:] == ['base_display_interval_ms', 1]:
            known['base'] = value
        elif path[4:] == ['adjustment_ms']:
            known['shortened'] = value
    end = known['end']
    if known['base'] is not None:
        own = known['base']
    elif end is None:
        own = None
    elif known['shortened'] is not None:
        own = end - known['shortened']
    else:
        own = _own_end(known['start'], end, known['note'])
    return {**known, 'own': own}


def _wants_words(data, record, reverse):
    """Whether the step was made on words that this caption does not have (now)."""
    path = record[0]
    if path[:3] != RECEIPTS or len(path) < 5 or path[4] not in WORDS:
        return False
    then = record[2] if reverse else record[1]
    listed = len(path) == 5 and len(record) == 3
    if not (then and then[0] if listed else then or len(path) > 5 or record[3]):
        return False
    receipt = ((data[RECEIPTS[0]].get(RECEIPTS[1]) or {}).get(RECEIPTS[2]) or {}).get(path[3])
    return receipt is not None and not receipt.get(path[4])


def _meet_receipt(receipt, run, reverse):
    """The records of ``run`` still to be applied to ``receipt``, once what the program left in it is settled."""
    asked = {}
    for record in run:
        asked.setdefault(tuple(record[0][4:]), record[2] if reverse else record[1])
        if record[0][4] == INTERVAL:
            _set(receipt, record[0][4:], record[1] if reverse else record[2])
    run = [record for record in run if record[0][4] != INTERVAL]
    clock = asked.get((CLOCK,))
    if clock is not None and not receipt.get(CLOCK) and not (clock and clock[0]):
        _set(receipt, [CLOCK], clock)       # zero and nothing written say the same
    if not receipt.get('words'):
        for path, then in asked.items():
            if path[0] == PLACED[2]:
                _set(receipt, path, then)   # where words stood that there are none of
    fields = {record[0][4] for record in run}
    if not run or not receipt.get(RECOVERY) or RECOVERY in fields:
        return run
    # Words are recorded when their caption moves. If they are not, it had none at that step.
    if 'words' not in fields and _moves(run) or not _fits(receipt, 4, run, reverse):
        bare = _wordless(receipt)
        if clock and isinstance(bare.get(PLACED[2]), list):
            bare[PLACED[2]] = [at - clock[0] for at in bare[PLACED[2]]]
        for path, then in asked.items():
            if path[0] in PLACED or path[0] == 'word_base_alignment':
                _set(bare, path, then)
        if not _fits(bare, 4, run, reverse):
            raise ValueError('字幕的逐字时间已在历史之外改变，未覆盖当前内容')
        receipt.clear()
        receipt.update(bare)
    return run


def _moves(run):
    """Whether these records about one word receipt carry its caption to another time."""
    shift = {}
    for path, old, new, *_splice in run:
        if path[4] in PLACED[:2] and (old or [0]) != (new or [0]):
            return True
        if path[4] == PLACED[2] and len(path) == 6:
            shift[path[5]] = new[0] - old[0]
    return len(shift) == 2 and shift[0] == shift[1]


def _set(receipt, path, value):
    """Put a recorded value (``[]``: nothing) into a word receipt."""
    if len(path) == 1:
        receipt.pop(path[0], None)
        if value:
            receipt[path[0]] = deepcopy(value[0])
    elif isinstance(receipt.get(path[0]), list) and path[1] < len(receipt[path[0]]):
        receipt[path[0]] = [value[0] if index == path[1] else item for index, item in enumerate(receipt[path[0]])]


def _meet_translation(translation, run, reverse):
    """Undo an adoption the step does not know, and put the context it recorded in place of one
    that only an opening filled in, or left out."""
    recorded = {record[0][4]: (record[2] if reverse else record[1]) for record in reversed(run)
                if len(record[0]) == 5 and len(record) == 3}
    before = _before_adoption(translation)
    others = [record for record in run if record[0][4] not in CONTEXT]
    if before is not None and others and not _fits(translation, 4, others, reverse):
        for key, value in recorded.items():
            if key not in CONTEXT and key not in translation['previous'][0]:
                before.pop(key, None)       # an adopted record no longer says which model or request it came from
                before.update({key: value[0]} if value else {})
        translation.clear()
        translation.update(before)
    recorded = {key: value for key, value in recorded.items() if key in CONTEXT}
    now = {key: translation[key] for key in CONTEXT if key in translation}
    # A new text comes in a new record. If the step names no context, neither record had one.
    then = {} if not recorded and {record[0][4] for record in others} & {'text', 'source_sha'} else dict(now)
    for key, value in recorded.items():
        then.pop(key, None)
        then.update({key: value[0]} if value else {})
    if now != then and _observed(now) and _observed(then):
        for key in CONTEXT:
            translation.pop(key, None)
        if then:        # an opening always reads three captions to each side
            translation.update({'source_context_cues': 3, **then})


def _drop_nameless_context(translation):
    """A part of a context says nothing: the next opening fills in a whole one."""
    if 'source_context_identity' not in translation:
        for key in CONTEXT:
            translation.pop(key, None)


def raise_counters(rows, before):
    """Every caption of ``rows`` that looks different from ``before`` (by id) is to be painted again."""
    apart = {COUNTER, 'start_ms', 'end_ms'}
    for row in rows:
        previous = before.get(row['id'])
        if previous is None:
            row[COUNTER] = int(row.get(COUNTER) or 0) + 1
        elif any(previous.get(key) != value for key, value in row.items() if key not in apart):
            row[COUNTER] = max(int(row.get(COUNTER) or 0), int(previous.get(COUNTER) or 0)) + 1
