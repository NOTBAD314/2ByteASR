"""Going to a recorded step of the edit history: check it against the project, then apply it.

A jump first checks that the project still holds what the step recorded, so that nothing done
outside the history is lost. Ten things change without anybody editing the project, and a
difference in them alone is no such edit:
  * ``appearance_generation`` counts repaints: every undo and redo raises it again. The step puts
    the count it recorded back;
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
    was written before (``_nothing``), and another branch may never have had the container;
  * an opening takes the words of a caption that was cut through away again where an older version
    had laid them on one clock (``_forget_one_clock_words`` there), and marks the caption. The step
    is then taken without its words: they were on the wrong side of the cut;
  * that mark (``evidence_clock_spliced``) is no edit of its own. Until 2026-12-28 going back in the
    history could lose it, and an older version never writes it. The steps tell whether it belongs there;
  * editing a caption that is empty on purpose takes the user's confirmation of that away
    (``intentional_empty_sources``), and the step does not say so.

A step knows its captions by their place in the list. ``CaptionPlaces`` finds where they stand now,
and ``edit_journal_rows`` does the same for clips, tracks and the other lists.

No Qt here. ``edit_journal`` makes and stores the records.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from itertools import groupby

from .edit_journal import splices_captions
from .edit_journal_rows import RowPlaces

COUNTER = 'appearance_generation'
NOTE = 'display_handoff'
CONTEXT = ('source_context_identity', 'source_context_cues', 'source_context_basis')
TRANSLATIONS = ['generation_metadata', 'translation_records']
RECEIPTS = ['studio_state', 'caption_timeline', 'instances']
INTERVAL, CLOCK = 'display_interval', 'word_clock_offset_ms'
RECOVERY, WORDS = 'word_recovery', ('words', 'word_base_words')
MATCHED = ('word_alignment', 'word_base_alignment')
# Where the words of a caption stand. An opening that finds them writes these anew.
EVIDENCE_CLOCK = 'evidence_clock_offset_ms'
PLACED = (CLOCK, EVIDENCE_CLOCK, 'word_base_interval')
CUT_MARK = 'evidence_clock_spliced'
SPEED = 'clip_speed_times'       # written when the clip under the caption gets another speed
CONFIRMED = ['studio_state', 'intentional_empty_sources']
SHIFTED = '字幕的位置已在历史之外改变，未覆盖当前内容'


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


def _known_cut(receipt):
    """Whether a word receipt says without the mark that a deletion went through its caption."""
    from ..timeline.studio_caption_timeline import cut_through
    return cut_through({key: value for key, value in receipt.items() if key != CUT_MARK})


def _own_receipt(receipt):
    if not isinstance(receipt, dict):
        return receipt
    return {key: value for key, value in receipt.items() if key not in (INTERVAL, CUT_MARK) and (key != CLOCK or value)}


def _wordless(receipt):
    """A word receipt as it was before an opening found the caption's words."""
    before = receipt[RECOVERY].get('previous_alignment', '')
    return {**{key: value for key, value in receipt.items() if key != RECOVERY}, **{key: [] for key in WORDS},
            'word_alignment': before, 'word_base_alignment': before, CLOCK: 0}


def _silenced(receipt):
    """Whether a caption stands as an opening leaves it that took the words of an older version away."""
    from ..timeline.studio_caption_timeline import CLIP_EDIT, NO_WHOLE_WORD
    return (not receipt.get('words') and receipt.get('word_alignment') in (NO_WHOLE_WORD, CLIP_EDIT)
            and _known_cut(receipt))


def _same_receipt(now, then):
    if now == then or _own_receipt(now) == _own_receipt(then):
        return True
    if not isinstance(now, dict) or not isinstance(then, dict):
        return False

    def agree(first, second, *more):
        first, second = _own_receipt(first), _own_receipt(second)
        apart = {*PLACED, *WORDS, 'word_base_alignment', *more}
        return all(first.get(key, '') == second.get(key, '') for key in first.keys() | second.keys() if key not in apart)
    if bool(now.get(RECOVERY)) != bool(then.get(RECOVERY)):
        found, bare = (now, then) if now.get(RECOVERY) else (then, now)
        if not bare.get('words') and agree(_wordless(found), bare):
            return True
    now = _wordless(now) if now.get(RECOVERY) else now
    return bool(then.get('words')) and CUT_MARK not in then and _silenced(now) and agree(now, then, *MATCHED, RECOVERY)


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


class CaptionPlaces:
    """Where the captions that the steps of one jump are about stand now.

    Not everything that adds, removes or sorts captions goes through the history: an older version
    edits the project without knowing it, a repair of the AI is taken back, one sound lane is recognised
    again. The recorded places are off then, and another caption that stands there may well hold the same
    text or style. So each caption is looked up by the id its step names (``edit_journal.named_captions``).

    Steps of older versions name none. Until a caption was met at another place than recorded, theirs are
    taken as they are; a jump that needs both is refused, because it could change the wrong caption."""

    def __init__(self):
        self.shifted = self.guessed = False
        self.offset = 0
        self.rows = RowPlaces()     # the same for everything but captions

    def begin(self, data, records, named, reverse):
        """The step ``records`` (in the order they were made) comes next."""
        self.data = data
        self.sorts = any(record[0][0] == 'cues' and record[0][2:] == ['id'] for record in records)
        named = named or _typed_captions(records)
        ends = [record[3] + len(record[1]) + len(record[2]) if splices_captions(record) else record[0][1] + 1
                for record in records if record[0][0] == 'cues' and (len(record[0]) > 1 or splices_captions(record))]
        # Who stands where, as far as the step tells: at first after the step, where ``named`` is right.
        self.names = [None] * (max([*ends, *(place + 1 for place in named.values())], default=0) + sum(
            len(record[1]) + len(record[2]) for record in records if splices_captions(record)) + 1)
        for identity, place in named.items():
            self.names[place] = identity
        if not reverse:
            for record in reversed(records):
                self.passed(record, True)

    def passed(self, record, reverse):
        """This record was applied, or taken back: from now on others stand there."""
        path, old, new, *start = record
        if reverse:
            old, new = new, old
        if splices_captions(record):
            self.names[start[0]:start[0]+len(old)] = [row.get('id') for row in new]
        elif path[0] == 'cues' and path[2:] == ['id'] and new:
            self.names[path[1]] = new[0]

    def _find(self, identity, recorded):
        """The place of this caption, None when it is gone. The one recorded and one as far off as the last come first."""
        rows = self.data['cues']
        place = next((at for at in (recorded, recorded + self.offset)
                      if 0 <= at < len(rows) and rows[at].get('id') == identity), None)
        if place is None:
            place = next((at for at, row in enumerate(rows) if row.get('id') == identity), None)
        if place is None or place == recorded:
            return place
        if self.guessed or self.sorts:      # a step that sorts the captions is about their places
            raise ValueError(SHIFTED)
        self.shifted, self.offset = True, place - recorded
        return place

    def caption(self, recorded):
        """Where the caption stands that a record found at ``recorded``."""
        identity = self.names[recorded]
        if identity is None:
            if self.shifted or recorded >= len(self.data['cues']):
                raise ValueError(SHIFTED)
            self.guessed = True
            return recorded
        place = self._find(identity, recorded)
        if place is None:
            raise ValueError('这一步改过的字幕已不在工程里，未覆盖当前内容')
        return place

    def splice(self, record, reverse):
        """``record`` with the place where the captions it takes out stand, or those it brings back belong."""
        path, old, new, start = record
        gone, back = (new, old) if reverse else (old, new)
        place = self._find(gone[0].get('id'), start) if gone else self._opening(start, back)
        return [path, old, new, start if place is None else place]     # when it is gone, ``replay`` refuses

    def _opening(self, start, back):
        before, after = self.names[start-1] if start else None, self.names[start]
        if not (before or after or self.shifted):
            return start
        for neighbour, place in ((before, start - 1), (after, start)):
            found = self._find(neighbour, place) if neighbour else None
            if found is not None:
                return found + start - place
        # Its neighbours are gone or unknown: where it belongs by its time.
        self.shifted = True
        rows = self.data['cues']
        return next((at for at, row in enumerate(rows) if row['start_ms'] > back[0]['start_ms']), len(rows))


def _typed_captions(records):
    """The captions of a step that names none, as far as what was typed tells: ``{caption id: its place}``.

    A typed text is kept under the id of its caption too (``timeline.hand_typed``). A text that several
    captions got in this step says nothing."""
    typed, shown = {}, {}
    for path, _old, new, *more in records:
        if path == ['cues'] and more:
            return {}
        if path[:2] == ['studio_state', 'manual_caption_text'] and new:
            typed.update(new[0] if len(path) == 2 else {path[2]: new[0]})
        elif path[0] == 'cues' and path[2:] == ['text'] and new:
            shown[path[1]] = new[0]
    ids, places = Counter(typed.values()), Counter(shown.values())
    where = {text: place for place, text in shown.items()}
    return {identity: where[text] for identity, text in typed.items() if ids[text] == 1 == places[text]}


def replay_step(data, records, reverse, find_words=None, named=None, places=None, rows=None, earlier=None):
    """Apply one step's records, or take them back.

    Records about the same caption, word receipt or translation stand together, and are met
    together: what one field may hold depends on the others. ``find_words(data)`` does what an
    opening does for captions without words; it is asked when a step was made after one.
    ``named`` are the captions the step names and ``rows`` the clips and so on; ``places`` serves
    all steps of one jump. ``earlier(path)`` is what the steps before this one left at ``path``."""
    places = places or CaptionPlaces()
    places.begin(data, records, named, reverse)
    places.rows.begin(data, records, rows, reverse)
    records = list(reversed(records)) if reverse else records
    if find_words is not None and any(_wants_words(data, record, reverse) for record in records):
        find_words(data)
    standing = [dict(row) for row in data['cues']] if any(record[0][2:] == ['end_ms'] for record in records) else ()
    whole = _whole_translations(records)
    for (kind, key), run in groupby(records, _subject):
        run = list(run)
        if kind == 'cues':
            place = places.caption(key)
            for record in run:
                places.passed(record, reverse)
            if place != key:
                run = [[['cues', place, *path[2:]], *sides] for path, *sides in run]
            run = _meet_caption(data['cues'][place], run, reverse, standing)
        elif kind == 'instances':
            receipt = data[RECEIPTS[0]][RECEIPTS[1]][RECEIPTS[2]][key]
            unsaid = reverse and _known_cut(receipt) and all(record[0][4] != CUT_MARK for record in run)
            run = _meet_receipt(receipt, run, reverse)
        elif kind == 'records':
            _meet_translation(data[TRANSLATIONS[0]][TRANSLATIONS[1]]['records'][key], run, reverse, whole)
        elif kind == 'history' and not _fits(data[TRANSLATIONS[0]][TRANSLATIONS[1]].get('history'), 3, run, reverse):
            continue        # a log of the last fifty translation runs, and adoptions are among them
        elif kind == 'confirmed':
            _meet_confirmations(data[CONFIRMED[0]], run, reverse)
            continue
        for record in run:
            if splices_captions(record):
                replay(data, places.splice(record, reverse), reverse)
                places.passed(record, reverse)
            else:
                replay(data, places.rows.found(record, reverse), reverse)
                places.rows.passed(record, reverse)
        if kind == 'instances' and unsaid and not _known_cut(receipt):
            # The step cut the caption and says nothing of the mark. Either an earlier one had made it (a caption
            # joined to a cut one has it too), or an older version made the step: it marked nothing.
            _set(receipt, [CUT_MARK], earlier([*RECEIPTS, key, CUT_MARK]) if earlier else None)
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
    if path[:2] == CONFIRMED:
        return 'confirmed', None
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


def _meet_confirmations(state, run, reverse):
    """Apply what a step says of the captions that are empty on purpose. One may be missing by now, but not differ."""
    for record in run:
        path, *sides = record
        key = path[1]
        if len(path) > 3:       # a part of one confirmation
            if path[2] in state.get(key, {}):
                replay({CONFIRMED[0]: state}, record, reverse)
            continue
        old, new = (({path[2]: side[0]} if len(path) > 2 else side[0]) if side else {}
                    for side in (sides[:2][::-1] if reverse else sides[:2]))
        held = state.setdefault(key, {})
        for cue_id in old.keys() | new.keys():
            if held.get(cue_id) not in (None, old.get(cue_id)):
                raise ValueError('字段已在历史之外改变，未覆盖当前内容')
            held.pop(cue_id, None)
            if cue_id in new:
                held[cue_id] = deepcopy(new[cue_id])
        if len(path) == 2 and not held and not sides[0 if reverse else 1]:
            del state[key]


def _successor(row, end, standing):
    """The next speaker's caption that ``row`` gives way to when it ends at ``end``, by the rule that shortens captions."""
    from ..subtitle_rules.display_timing import editorial_handoff_reason
    left = {**row, 'speaker': row['speaker_id']}
    return next((other for other in standing if other['start_ms'] == end and other['id'] != row['id'] and editorial_handoff_reason(
        left, {**other, 'speaker': other['speaker_id']}) == 'bounded_tail_handoff'), None)


def _meet_caption(row, run, reverse, standing):
    """The records of ``run`` still to be applied to ``row``, once its repaints and its giving way are settled.

    The count of that time comes back as it is, like after an undo: the previews tell pictures apart by their content."""
    for path, *sides in (record for record in run if record[0][2] == COUNTER):
        row[COUNTER] = sides[0 if reverse else 1][0]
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
        # A ripple moves a caption that gives way and leaves its note behind, so the step names no note.
        # Undoing that puts the caption back at its full length. Let it give way again as the step found it.
        successor = _successor(row, then['own'], standing) if note is None and then['start'] == start else None
        if successor is None:
            raise ValueError('字幕时间已在历史之外改变，未覆盖当前内容')
        row['end_ms'] = then['own']
        row['transform'][NOTE] = dict(
            version='editorial-handoff-v1', base_display_interval_ms=[start, end], display_interval_ms=[start, then['own']],
            reason='bounded_tail_handoff', adjustment_ms=then['own'] - end, acoustic_overlap_claim='unchanged',
            successor_id=successor['id'])
        return run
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


def _asks_words(record, reverse):
    """Whether this record about a word receipt was made on words."""
    path = record[0]
    if path[4] not in WORDS:
        return False
    then = record[2] if reverse else record[1]
    listed = len(path) == 5 and len(record) == 3
    return bool(then and then[0] if listed else then or len(path) > 5 or record[3])


def _wants_words(data, record, reverse):
    """Whether the step was made on words that this caption does not have (now)."""
    path = record[0]
    if path[:3] != RECEIPTS or len(path) < 5 or not _asks_words(record, reverse):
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
    if (CUT_MARK,) in asked:
        _set(receipt, [CUT_MARK], asked[(CUT_MARK,)])       # going back could lose it (until 2026-12-28)
    run = [record for record in run if record[0][4] != INTERVAL]
    clock = asked.get((CLOCK,))
    if clock is not None and not receipt.get(CLOCK) and not (clock and clock[0]):
        _set(receipt, [CLOCK], clock)       # zero and nothing written say the same
    if not receipt.get('words'):
        for path, then in asked.items():
            if path[0] == PLACED[2]:
                _set(receipt, path, then)   # where words stood that there are none of
    fields = {record[0][4] for record in run}
    if not run:
        return run
    if not receipt.get(RECOVERY) or RECOVERY in fields:
        if CUT_MARK not in fields and _silenced(receipt) and not _fits(receipt, 4, run, reverse):
            return _meet_silenced(receipt, run, asked, reverse)
        return run
    # Words are recorded when their caption moves or plays at another speed. If they are not, it had none at that step.
    if 'words' not in fields and (_moves(run) or SPEED in fields) or not _fits(receipt, 4, run, reverse):
        bare = _wordless(receipt)
        if SPEED in fields and (EVIDENCE_CLOCK,) not in asked:
            bare.pop(EVIDENCE_CLOCK, None)      # that of the opening: it holds at the clip's own speed only
        if clock and isinstance(bare.get(PLACED[2]), list):
            bare[PLACED[2]] = [at - clock[0] for at in bare[PLACED[2]]]
        for path, then in asked.items():
            if path[0] in PLACED or path[0] == 'word_base_alignment':
                _set(bare, path, then)
        if not _fits(bare, 4, run, reverse):
            if CUT_MARK in fields or not _silenced(bare):
                raise ValueError('字幕的逐字时间已在历史之外改变，未覆盖当前内容')
            run = _meet_silenced(bare, run, asked, reverse)
        receipt.clear()
        receipt.update(bare)
    return run


def _meet_silenced(receipt, run, asked, reverse):
    """The records of ``run`` still to be applied to the receipt of a cut caption whose words an opening
    took away: all but those about words it no longer has, and about a clock taken away with them."""
    words = any(_asks_words(record, reverse) for record in run)
    ends_bare = any(record[0][4:] == ['words'] and not (record[1] if reverse else record[2]) for record in run)
    gone = {*WORDS, RECOVERY} if words else set()
    if words and not ends_bare:
        gone.update(MATCHED)
    if EVIDENCE_CLOCK not in receipt and asked.get((EVIDENCE_CLOCK,)):
        gone.add(EVIDENCE_CLOCK)
    if words and ends_bare and not reverse:
        # The way back brings those words again. They must still say that an opening found them.
        receipt.setdefault(RECOVERY, {'source': 'project_asr_evidence', 'previous_alignment': receipt[MATCHED[0]]})
    for path, then in asked.items():
        if path[0] not in gone and path[0] in (*PLACED, *(MATCHED if words else ())):
            _set(receipt, path, then)
    return [record for record in run if record[0][4] not in gone]


def _moves(run):
    """Whether these records about one word receipt carry its caption to another time."""
    shift = {}
    for path, old, new, *_splice in run:
        if path[4] in PLACED[:2] and (old or [0]) != (new or [0]):
            return True
        if path[4] == PLACED[2] and len(path) == 6:
            shift[path[5]] = new[0] - old[0]
        elif path[4] == PLACED[2] and old and new and len(old[0]) == len(new[0]) == 2:      # both ends in one record
            shift.update(enumerate(now - then for then, now in zip(old[0], new[0])))
    return len(shift) == 2 and shift[0] == shift[1]


def _set(receipt, path, value):
    """Put a recorded value (``[]``: nothing) into a word receipt."""
    if len(path) == 1:
        receipt.pop(path[0], None)
        if value:
            receipt[path[0]] = deepcopy(value[0])
    elif isinstance(receipt.get(path[0]), list) and path[1] < len(receipt[path[0]]):
        receipt[path[0]] = [value[0] if index == path[1] else item for index, item in enumerate(receipt[path[0]])]


def _whole_translations(records):
    """The translation records that a step wrote down whole, because it added them or took them away."""
    return [value for path, *sides in records if path[:3] == [*TRANSLATIONS, 'records'] and len(path) == 4
            and [] in sides[:2] for side in sides[:2] for value in side if isinstance(value, dict)]


def _kept_context(translation, changed, whole):
    """Whether a step that changed the text of a translation, and names no context, left the one it had.

    What the step wrote down whole tells. A split at the cursor changes the record in place, and the
    other half is a copy of it. Every other step writes a new record, with its own time, origin or
    earlier texts, and that has the same context only where the halves of such a split are joined again:
    the half that was taken in had one too."""
    anew = changed & {'updated_at', 'origin', 'previous'}
    if not anew:
        whole = [record for record in whole if record.get('updated_at') == translation.get('updated_at')]
    return bool(whole or not anew) and all(record.get('source_context_identity') for record in whole)


def _meet_translation(translation, run, reverse, whole=()):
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
    changed = {record[0][4] for record in others}
    then = {} if not recorded and changed & {'text', 'source_sha'} and not _kept_context(translation, changed, whole) else dict(now)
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
