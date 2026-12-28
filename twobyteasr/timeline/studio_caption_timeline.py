"""Independent caption objects in integer project time, with immutable source receipts.

The additive studio_state receipt freezes the currently displayed legacy projection
once. It preserves original cues and acoustic evidence; video ownership never grants
or denies caption editing. All destructive interval edits use [start, end).
"""
from __future__ import annotations
import copy
import marshal
import uuid
from dataclasses import asdict
from pathlib import Path
from PySide6.QtGui import QUndoCommand

KEY = 'caption_timeline'
DISABLED_KEY = 'caption_ripple_disabled_speakers'
# Receipt field: project time minus the clock of the caption's evidence rows.
# Kept through moves, ripples, splits and merges; absent when unknown.
CLOCK = 'evidence_clock_offset_ms'
# Receipt field, True once a deletion went through this caption's sound while its
# text was kept whole. One clock no longer fits every evidence token: without CLOCK
# the caption has sound from both sides of the cut, with CLOCK only what lies inside
# the caption is left.
SPLICED = 'evidence_clock_spliced'
NO_WHOLE_WORD = 'no_complete_surviving_token'
CLIP_EDIT = 'clip_edit_requires_review'     # a recognition result fitted to a timeline cut meanwhile
CUT_REVIEW = 'ripple_boundary_requires_manual_text_review:'


class CaptionReceiptSplice:
    """Undo only changed instance records in an already independent caption timeline."""
    @classmethod
    def capture(cls, before, after):
        if not isinstance(before,dict) or not isinstance(after,dict):
            return None
        old, new = before.get('instances'), after.get('instances')
        if not isinstance(old,dict) or not isinstance(new,dict) or before.keys()!=after.keys():
            return None
        if any(before[key] is not after[key] and before[key] != after[key] for key in before if key!='instances'):
            return None
        changed = old.keys() ^ new.keys()
        changed.update(key for key in old.keys() & new.keys() if old[key] is not new[key] and old[key]!=new[key])
        return cls(old,new,changed)

    def __init__(self, before, after, changed):
        from ..projects.studio_runtime_state import encode_snapshot
        self.before=encode_snapshot({key:before[key] for key in changed if key in before})
        self.after=encode_snapshot({key:after[key] for key in changed if key in after})
        self.added=after.keys()-before.keys()
        self.removed=before.keys()-after.keys()
        self.orders=(tuple(before),tuple(after)) if self.added or self.removed else None

    def apply(self, project, forward):
        import marshal
        timeline=project.studio_state[KEY]
        instances=dict(timeline['instances'])
        for key in self.removed if forward else self.added:
            instances.pop(key,None)
        instances.update(marshal.loads(self.after if forward else self.before))
        if self.orders:
            order=self.orders[int(forward)]
            ordered={key:instances[key] for key in order if key in instances}
            ordered.update((key,row) for key,row in instances.items() if key not in ordered)
            instances=ordered
        project.studio_state[KEY]=dict(timeline,instances=instances)


def independent_captions(project):
    return project.render_settings.get('_cue_domain') == 'timeline'


def ensure_independent_captions(project):
    """Idempotently freeze actual visible positions, never replay a historic cut."""
    if project is None or independent_captions(project):
        return False
    from .studio_edit_sequence import projected_cues, source_cue_id_of
    from ..recognition.cue_word_alignment import cue_words, evidence_tokens, TokenAlignmentIndex
    original = copy.deepcopy(project.cues)
    visible = copy.deepcopy(projected_cues(project))
    sources = {c.id: c for c in original}
    instances = {}
    fallback_evidence = None
    if any(not cue.evidence_refs for cue in original):
        records, pending, derived = evidence_tokens(project, list(project.asr_evidence))
        fallback_evidence = records, pending, derived, TokenAlignmentIndex(records)
    for cue in visible:
        source = sources.get(source_cue_id_of(cue.id), cue)
        words, reason = cue_words(project, cue, fallback_evidence=fallback_evidence, source_cue=source)
        instances[cue.id] = {
            'source_cue_id': source.id,
            'source_start_ms': source.start_ms, 'source_end_ms': source.end_ms,
            'source_path': project.media.path,
            'evidence_refs': list(source.evidence_refs),
            'text': cue.text,
            'word_alignment': reason,
            'words': [asdict(w) for w in words],
            'word_base_interval': [cue.start_ms, cue.end_ms],
            'word_base_words': [asdict(w) for w in words],
            'word_base_alignment': reason,
        }
        if cue.end_ms - cue.start_ms == source.end_ms - source.start_ms:
            # An unclipped 1x projection: evidence time + this offset is
            # project time, so missing words can be re-derived later.
            instances[cue.id][CLOCK] = cue.start_ms - source.start_ms
        prior = (project.studio_state.get(KEY) or {}).get('instances', {}).get(source.id, {})
        if prior.get('source_spans'):
            instances[cue.id]['source_spans'] = copy.deepcopy(prior['source_spans'])
    project.studio_state[KEY] = {
        'version': 1, 'source_archive': [asdict(c) for c in original],
        'instances': instances,
    }
    project.cues = visible
    project.render_settings['_cue_domain'] = 'timeline'
    return True


def _word_clock(project, words, cache):
    """Most common project-minus-evidence offset of measured caption words."""
    from collections import Counter
    from ..recognition.cue_word_alignment import evidence_tokens, normalized_content
    votes = Counter()
    for word in words:
        ref = word.evidence_ref
        if ref not in cache:
            records, _pending, _derived = evidence_tokens(project, [ref])
            index = {}
            for a, b, text, _ref in records:
                index.setdefault((text, b - a), []).append(a)
            cache[ref] = index
        # Records are normalized (case and 简/繁 folded); a word carries the cue's characters.
        starts = cache[ref].get((normalized_content(word.text), word.end_ms - word.start_ms), ())
        if len(starts) == 1:
            votes[word.start_ms - starts[0]] += 1
    if not votes:
        return None
    (offset, count), *rest = votes.most_common(2)
    return offset if count >= 2 and (not rest or rest[0][1] * 2 < count) else None


def cut_through(receipt):
    """Whether a deletion went through this caption's sound (see ``SPLICED``).

    Builds before 2026-12-26 wrote only the review note and the reason."""
    return bool(receipt.get(SPLICED) or receipt.get('word_alignment') in (NO_WHOLE_WORD, CLIP_EDIT)
                or str(receipt.get('needs_review') or '').startswith(CUT_REVIEW))


def _forget_one_clock_words(project, cue, receipt):
    """Drop word times an earlier build laid whole over a caption that was cut through.

    It moved every token by one offset, although not all of them had moved, or
    not whole. A clock the caption kept from before the cut stays, so its words can be
    recovered inside the caption; one borrowed from a neighbour goes too. Words
    measured since then no longer match the evidence that way and are left alone."""
    from ..recognition.cue_word_alignment import evidence_tokens, normalized_content
    words, clock = receipt.get('words'), receipt.get(CLOCK)
    if SPLICED in receipt or not words or clock is None:
        return
    borrowed = (receipt.get('word_recovery') or {}).get('previous_alignment') in (NO_WHOLE_WORD, CLIP_EDIT)
    if not borrowed and receipt.get('needs_review') != CUT_REVIEW + NO_WHOLE_WORD:
        return
    records, _pending, _derived = evidence_tokens(project, receipt.get('evidence_refs') or cue.evidence_refs)
    onsets = {(start + int(clock), text) for start, _end, text, _ref in records}
    if any((word['start_ms'], normalized_content(word['text'])) not in onsets for word in words):
        return
    if borrowed:
        receipt.pop(CLOCK)
        receipt.pop('word_recovery')
    receipt.update(words=[], word_base_words=[], word_alignment=NO_WHOLE_WORD, word_base_alignment=NO_WHOLE_WORD)
    receipt[SPLICED] = True


def recover_caption_words(project, *, allow_realign=True):
    """Re-derive missing caption words from the project's saved evidence.

    Earlier builds froze an empty word list whenever an edited spelling,
    a removed filler or a duplicated FireRed token blocked an exact match,
    and a split of such a caption stayed empty forever. The evidence is still
    in the project. Each caption is re-aligned on a clock taken from its own
    receipt, else from the nearest captions whose words map back to evidence,
    else zero; a clock counts only when the text aligns on the caption itself.
    A caption that was cut through and has no clock of its own stays without
    words: its sound comes from both sides of the cut, a borrowed clock is wrong
    on one of them. Recovered receipts say so in ``word_recovery``. Returns the count.
    """
    if project is None or not independent_captions(project) or KEY not in project.studio_state:
        return 0
    import bisect
    from ..recognition.cue_word_alignment import cue_words, recover_words_from_evidence
    receipts = project.studio_state[KEY].setdefault('instances', {})
    ordered = sorted(project.cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    cache = {}
    clocks = []
    missing = []
    for cue in ordered:
        receipt = receipts.get(cue.id)
        if not receipt:
            continue
        _forget_one_clock_words(project, cue, receipt)
        if not allow_realign and receipt.get('text', cue.text) != cue.text:
            continue  # Loading must keep an edited caption on sentence time.
        words, _reason = cue_words(project, cue, allow_realign=allow_realign)
        if not words:
            if CLOCK in receipt or not cut_through(receipt):
                missing.append(cue)
        elif CLOCK in receipt:
            clocks.append((cue.start_ms, cue.speaker_id, int(receipt[CLOCK])))
        else:
            offset = _word_clock(project, words, cache)
            if offset is not None:
                clocks.append((cue.start_ms, cue.speaker_id, offset))
    starts = [row[0] for row in clocks]
    recovered = 0
    for cue in missing:
        receipt = receipts[cue.id]
        if CLOCK in receipt:
            candidates = [int(receipt[CLOCK])]
        else:
            at = bisect.bisect_left(starts, cue.start_ms)
            nearby = sorted(clocks[max(0, at - 4):at + 4],
                            key=lambda row: (row[1] != cue.speaker_id, abs(row[0] - cue.start_ms)))
            candidates = list(dict.fromkeys([row[2] for row in nearby] + [0]))
        words, reason, offset = recover_words_from_evidence(project, cue, receipt, candidates, allow_realign=allow_realign)
        if not words:
            continue
        previous = receipt.get('word_alignment', '')
        rows = [asdict(w) for w in words]
        receipt.update(text=cue.text, words=rows, word_alignment=reason,
                       word_base_interval=[cue.start_ms, cue.end_ms], word_base_words=copy.deepcopy(rows),
                       word_base_alignment=reason, word_clock_offset_ms=0)
        if cut_through(receipt):
            receipt[SPLICED] = True
        receipt[CLOCK] = offset
        receipt['word_recovery'] = {'source': 'project_asr_evidence', 'clock_offset_ms': offset,
                                    'previous_alignment': previous}
        recovered += 1
    return recovered


def locked_caption_speakers(project, page=None, explicit=()):
    locked = set(explicit) | set(project.studio_state.get('locked_speakers', ()))
    if page is not None:
        locked.update(getattr(page.timeline, 'locked_speakers', ()))
    return locked


def caption_ripple_skipped(project, locked=()):
    present = {c.speaker_id for c in project.cues}
    return present.intersection(set(locked) | set(project.studio_state.get(DISABLED_KEY, ())))


def _words(project, cue):
    from ..recognition.cue_word_alignment import cue_words
    words, reason = cue_words(project, cue)
    # AlignedWord is a flat record of primitive values. asdict recursively
    # deep-copied every scalar on every group move.
    return [{name: getattr(w, name) for name in w.__dataclass_fields__} for w in words], reason


def _remember(project, cue, parent, words, reason, review=None, clock_delta=0):
    from ..projects.studio_runtime_state import _json_snapshot
    state = project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}})
    receipts = state.setdefault('instances', {})
    original = receipts.get(parent.id)
    # The next assignments replace both word streams and their clocks.
    # Copy only surviving metadata, preserving ownership of arbitrary
    # historical annotations without cloning two discarded word lists.
    replaced = {"text", "words", "word_alignment", "word_base_interval",
                "word_base_words", "word_base_alignment", "word_clock_offset_ms"}
    receipt = dict(original) if original else {}
    if original:
        receipt.update(_json_snapshot({k: v for k, v in original.items() if k not in replaced}))
    receipt.update(text=cue.text, words=_json_snapshot(words) if words else [], word_alignment=reason,
                   word_base_interval=[cue.start_ms, cue.end_ms], word_base_words=_json_snapshot(words) if words else [],
                   word_base_alignment=reason, word_clock_offset_ms=0)
    if CLOCK in receipt:
        receipt[CLOCK] = int(receipt[CLOCK]) + int(clock_delta)
    if review:
        receipt['needs_review'] = review
        from .studio_edit_sequence import source_cue_id_of
        statuses = project.studio_state.setdefault('cue_statuses', {})
        statuses[source_cue_id_of(cue.id)] = 'issue'
    receipts[cue.id] = receipt
    from .hand_typed import hand_on
    hand_on(project.studio_state, parent, cue)


def _shift_term_override(project, cue_id, delta):
    """A batch-replace word override is measured on the project clock too.

    cue_words prefers an exact (case/deletion-only) override over the
    receipt, so it has to travel with the caption; otherwise a moved caption
    keeps its old word times and the razor cuts at the wrong place. Shifted
    regardless of the current text so an undone text edit finds it in place.
    """
    override = project.studio_state.get('term_word_overrides', {}).get(cue_id)
    if not delta or not override:
        return
    for word in override.get('words', ()):
        word['start_ms'] += delta; word['end_ms'] += delta


def _on_the_clock(override, receipt, cue):
    """The word override of ``cue`` on that caption's clock, or None when it cannot be placed.

    Until 2026-12-27 a highlight moved the caption and its receipt and left the override behind,
    and projects were saved like that. The receipt has the same words where they belong.
    """
    from ..recognition.cue_word_alignment import normalized_content
    words = override.get('words')
    if not words:
        return override
    receipt = receipt or {}
    kept = receipt.get('words') or ()
    if kept and receipt.get('text') == override.get('text') and kept[0].get('evidence_ref') == 'term:' + cue.id:
        first = next((word for word in words if normalized_content(word['text'])), words[0])
        return _moved_override(override, kept[0]['start_ms'] - first['start_ms'])
    return override if words[0]['start_ms'] < cue.end_ms and cue.start_ms < words[-1]['end_ms'] else None


def _moved_override(override, delta):
    if not delta:
        return override
    return dict(override, words=[dict(word, start_ms=word['start_ms'] + delta, end_ms=word['end_ms'] + delta)
                                 for word in override.get('words', ())])


def shift_caption(project, cue, delta):
    timeline = project.studio_state.get(KEY)
    if (independent_captions(project) and isinstance(timeline, dict)
            and cue.id not in timeline.get('instances', {}) and not cue.evidence_refs
            and cue.id not in project.studio_state.get('term_word_overrides', {})
            and not cue.appearance_override.get('_translation_display')):
        # There is no caption-owned observation or recovery clock to move.
        # Preserve the same explicit unresolved receipt as cue_words.
        cue.start_ms += delta
        cue.end_ms += delta
        reason = 'independent_caption_requires_acoustic_alignment'
        timeline.setdefault('instances', {})[cue.id] = dict(
            text=cue.text, words=[], word_alignment=reason, word_base_interval=[cue.start_ms,cue.end_ms],
            word_base_words=[], word_base_alignment=reason, word_clock_offset_ms=0)
        return
    words, reason = _words(project, cue)
    for word in words:
        word['start_ms'] += delta; word['end_ms'] += delta
    cue.start_ms += delta; cue.end_ms += delta
    _remember(project, cue, cue, words, reason, clock_delta=delta)
    _shift_term_override(project, cue.id, delta)


def sync_caption_interval_words(project, cue, previous):
    """Trim only the display envelope; move measured words by a rigid offset."""
    if not independent_captions(project):
        return
    receipt = project.studio_state.get(KEY, {}).get('instances', {}).get(cue.id)
    if not receipt:
        return
    base_start, base_end = receipt.setdefault('word_base_interval', list(previous))
    if 'word_base_words' not in receipt:
        receipt['word_base_words'] = copy.deepcopy(receipt.get('words', ()))
    base_words = receipt['word_base_words']
    base_alignment = receipt.setdefault('word_base_alignment', receipt.get('word_alignment', 'missing_word_timestamps'))
    offset = int(receipt.get('word_clock_offset_ms', 0))
    if cue.end_ms-cue.start_ms == previous[1]-previous[0]:
        offset += cue.start_ms-previous[0]
        if CLOCK in receipt:
            receipt[CLOCK] = int(receipt[CLOCK]) + cue.start_ms-previous[0]
        _shift_term_override(project, cue.id, cue.start_ms-previous[0])
    receipt['word_clock_offset_ms'] = offset
    receipt['words'] = copy.deepcopy(base_words)
    for word in receipt['words']:
        word['start_ms'] += offset; word['end_ms'] += offset
    receipt['word_alignment'] = base_alignment
    receipt['display_interval'] = [cue.start_ms, cue.end_ms]



def caption_replacement_receipts(project, removed, inserted):
    """Keep proven token order for structural splits/merges, with local undo data."""
    if not independent_captions(project) or KEY not in project.studio_state:
        return None, None
    if not inserted:
        # Deletion neither derives new words nor changes existing receipts.
        # Keep this branch empty rather than reading/alignment-scanning every
        # removed cue and copying its identical before/after word evidence.
        # The splice still owns cue/translation undo; receipts stay untouched.
        return {}, {}
    from ..recognition.cue_word_alignment import content_positions
    receipts=project.studio_state[KEY].get('instances', {})
    keys={c.id for c in (*removed,*inserted)}
    before={key:copy.deepcopy(receipts.get(key)) for key in keys}
    after=copy.deepcopy(before)
    from ..recognition.cue_word_alignment import DOWNLOADED_WORD_ONSETS
    stream=[];tokens=[];cursor=0;derived=False;downloaded=False
    if len(inserted)==1:
        # Joined text follows the time line, whatever order the rows are stored in.
        removed=sorted(removed,key=lambda c:(c.start_ms,c.end_ms,c.id))
    for cue in removed:
        positions=content_positions(cue.text);stream.extend(char for _,char in positions)
        words,source_reason=_words(project,cue)
        derived=derived or source_reason=='derived_term_source_span'
        downloaded=downloaded or (bool(words) and source_reason==DOWNLOADED_WORD_ONSETS)
        for word in words:
            lo=cursor+sum(index<word['char_start'] for index,_ in positions)
            hi=cursor+sum(index<word['char_end'] for index,_ in positions)
            tokens.append((lo,hi,word))
        cursor+=len(positions)
    wanted=[char for cue in inserted for _,char in content_positions(cue.text)]
    conserved=wanted==stream and bool(tokens)
    cursor=0
    for cue in inserted:
        positions=content_positions(cue.text);end=cursor+len(positions)
        rows=[(lo,hi,word) for lo,hi,word in tokens if cursor<=lo<hi<=end]
        complete=bool(rows) and rows[0][0]==cursor and rows[-1][1]==end and all(
            b[0]==a[1] for a,b in zip(rows,rows[1:]))
        words=[]
        if conserved and complete:
            for lo,hi,word in rows:
                item=copy.deepcopy(word)
                item['char_start']=positions[lo-cursor][0]
                item['char_end']=positions[hi-cursor-1][0]+1
                words.append(item)
        parent=next((c for c in removed if c.id==cue.id),removed[0] if removed else None)
        receipt=copy.deepcopy(receipts.get(parent.id,{})) if parent else {}
        ids=list(dict.fromkeys(source for c in removed for source in receipts.get(c.id,{}).get(
            'source_cue_ids',[receipts.get(c.id,{}).get('source_cue_id',c.id)])))
        spans = []
        for original in removed:
            for span in receipts.get(original.id, {}).get('source_spans', []):
                if span not in spans:
                    spans.append(copy.deepcopy(span))
        if spans:
            receipt['source_spans'] = spans
        translation_parents = list(dict.fromkeys(parent_id for original in removed
            for parent_id in receipts.get(original.id, {}).get("translation_parent_ids", ())))
        if translation_parents:
            receipt["translation_parent_ids"] = translation_parents
        clocks={receipts.get(c.id,{}).get(CLOCK) for c in removed}
        if len(clocks)==1 and None not in clocks:
            receipt[CLOCK]=next(iter(clocks))
        else:
            receipt.pop(CLOCK,None)
        if len(clocks-{None})>1 or any(cut_through(receipts.get(c.id,{})) for c in removed):
            receipt[SPLICED]=True  # sound from both sides of a cut: no neighbour's clock fits it
        # A split keeps the measured basis of its parent words, including
        # whole replaced spans; it never re-allocates them.
        # Downloaded word onsets keep that basis (the weaker one when mixed).
        reason=('derived_term_source_span' if derived else DOWNLOADED_WORD_ONSETS if downloaded
                else 'exact_token_text') if words else 'structural_edit_requires_acoustic_alignment'
        receipt.update(text=cue.text,words=words,word_alignment=reason,
            word_base_interval=[cue.start_ms,cue.end_ms],word_base_words=copy.deepcopy(words),
            word_base_alignment=reason,source_cue_ids=ids,word_clock_offset_ms=0)
        # Graded cut positions (2026-10-22, re-alignment receipts): a split keeps its own
        # slice of its parent's; a merge has none until it is aligned again.
        graded=None
        if len(removed)==1 and receipts.get(removed[0].id,{}).get('text')==removed[0].text:
            from ..recognition.boundary_grades import slice_rows
            parent_rows=receipts.get(removed[0].id,{}).get('boundaries')
            graded=slice_rows(parent_rows,removed[0].text,cue.text) if parent_rows else None
        if graded:
            receipt['boundaries']=graded
        else:
            for key in ('boundaries','boundary_policy','boundary_second'):
                receipt.pop(key,None)
        after[cue.id]=receipt;cursor=end
    from .link_timing import inherit_start_anchors
    inherit_start_anchors(project, removed, inserted, after)
    return before,after

def ripple_caption_range(project, start, end, *, locked=(), shared_cues=False, rigid_shifts=None):
    """Apply one deletion once to all eligible caption tracks.

    Exact tokens remain indivisible. Without an exact token stream, retain text
    once in the surviving compressed interval and mark it for manual review.
    This never distributes text proportionally or duplicates a whole sentence.
    """
    from .caption_revision import available
    # Explicit legacy callers asking for each shifted ID own that expansion.
    owner=vars(project).get('_formal_owner')
    if owner is not None and owner.snapshot is not None and not owner.read_depth:
        # An unversioned caller asked to mutate the live document directly.
        # Managed commands use CaptionRevision.cut inside their transaction.
        owner.retire()
    revision = available(project) if rigid_shifts is None else None
    if revision is not None and end > start:
        disabled = marshal.loads(revision.light).get(DISABLED_KEY, ())
        skipped = set(revision.tree.lanes) & (set(locked) | set(disabled))
        after = revision.cut(start, end, skipped)
        after.install(project)
        return skipped
    return _ripple_rows(project, start, end, locked=locked, shared_cues=shared_cues, rigid_shifts=rigid_shifts)


def _heard_after_cut(words, start, end, interval, reason):
    """Words of a caption none of whose tokens a deletion left whole, on the sound that is left.

    Each side keeps its own clock: sound before the deletion stays, sound after it
    moves back. A word whose sound is gone entirely shares the span of both
    neighbours, as unheard text always does. Returns ``(words, reason)``; no words
    when less than ``MIN_VERBATIM_SHARE`` of the text can still be heard.
    """
    from ..recognition.cue_word_alignment import DOWNLOADED_WORD_ONSETS, MIN_VERBATIM_SHARE, normalized_content
    kept = [_closed(word, start, end, interval) for word in words]
    size = [len(normalized_content(word['text'])) for word in words]
    heard = sum(n for n, word in zip(size, kept) if word)
    if not heard or heard < MIN_VERBATIM_SHARE * sum(size):
        return [], NO_WHOLE_WORD
    groups, joined = [], False
    for original, word in zip(words, kept):
        if groups and (joined or not word):
            groups[-1].append((original, word))
        else:
            groups.append([(original, word)])
        joined = not word
    rows = []
    for group in groups:
        sounding = [word for _original, word in group if word]
        rows.append(dict(sounding[0], text=''.join(original['text'] for original, _word in group),
                         char_start=group[0][0]['char_start'], char_end=group[-1][0]['char_end'],
                         end_ms=max(word['end_ms'] for word in sounding)))
    if len(rows) < len(words) and reason != DOWNLOADED_WORD_ONSETS:
        reason = 'derived_term_source_span'
    return rows, reason


def _closed(word, start, end, interval):
    """``word`` after ``[start, end)`` was removed, inside ``interval``; None when nothing of it is left."""
    a, b = (time if time <= start else max(start, time - (end - start))
            for time in (word['start_ms'], word['end_ms']))
    a, b = max(a, interval[0]), min(b, interval[1])
    return dict(word, start_ms=a, end_ms=b) if b > a else None


def _cut_term_override(project, cue, words, start, end):
    """A word override outranks the receipt, so it takes the same cut (see ``_shift_term_override``)."""
    override = project.studio_state.get('term_word_overrides', {}).get(cue.id)
    if not override or not override.get('words'):
        return
    if words and override.get('text') == cue.text:
        override['words'] = [dict(text=cue.text[w['char_start']:w['char_end']], start_ms=w['start_ms'],
                                  end_ms=w['end_ms']) for w in words]
    else:
        kept = (_closed(word, start, end, (cue.start_ms, cue.end_ms)) for word in override['words'])
        override['words'] = [word for word in kept if word]


def _ripple_rows(project, start, end, *, locked=(), shared_cues=False, rigid_shifts=None):
    ensure_independent_captions(project)
    delta = end-start
    from ..caption_style.caption_keyframes import cut_keys, start_later
    from ..projects.studio_project import StudioCue
    skipped = caption_ripple_skipped(project, locked)
    output = []
    for cue in project.cues:
        a, b = cue.start_ms, cue.end_ms
        if cue.speaker_id in skipped or b <= start:
            output.append(cue); continue
        if a >= end:
            if shared_cues:
                cue = cue.with_interval(a,b)
                if rigid_shifts is not None and type(cue) is StudioCue:
                    rigid_shifts[cue.id] = (a, b, -delta)
            shift_caption(project, cue, -delta); output.append(cue); continue
        if start <= a and b <= end:
            continue
        words, reason = _words(project, cue)
        if words:
            left = [w for w in words if w['end_ms'] <= start]
            right = [w for w in words if w['start_ms'] >= end]
            removed_boundary_words = any(w['start_ms'] < end and w['end_ms'] > start for w in words)
            groups = [(left, 0), (right, -delta)]
            kept = 0
            for rows, offset in groups:
                if not rows:
                    continue
                item = copy.deepcopy(cue)
                if kept:
                    item.id = cue.id + '-part-' + uuid.uuid4().hex[:10]
                lo, hi = rows[0]['char_start'], rows[-1]['char_end']
                if rows[0] is words[0]: lo = 0
                if rows[-1] is words[-1]: hi = len(cue.text)
                item.text = cue.text[lo:hi]
                item.start_ms = max(a, rows[0]['start_ms']) + offset
                item.end_ms = min(b, rows[-1]['end_ms']) + offset
                if item.end_ms <= item.start_ms or not item.text.strip():
                    continue
                start_later(item, item.start_ms - offset - a)
                adjusted = copy.deepcopy(rows)
                for w in adjusted:
                    w['char_start'] -= lo; w['char_end'] -= lo
                    w['start_ms'] += offset; w['end_ms'] += offset
                _remember(project, item, cue, adjusted, reason,
                          'word_crosses_deleted_boundary' if removed_boundary_words else None,
                          clock_delta=offset)
                _shift_term_override(project, item.id, offset)
                output.append(item); kept += 1
            if kept:
                continue
            # No complete token survives. The surviving speech time keeps the
            # whole text once, for a person to check, and each word keeps what is
            # left of its sound on its own side of the deletion.
        item = copy.deepcopy(cue)
        item.start_ms = a if a < start else start
        item.end_ms = b-delta if b > end else start
        if item.end_ms > item.start_ms:
            if a >= start:
                start_later(item, end - a)
            elif b > end:
                cut_keys(item, start - a, end - a)
            note = NO_WHOLE_WORD if words else reason
            if words:
                words, reason = _heard_after_cut(words, start, end, (item.start_ms, item.end_ms), reason)
            _cut_term_override(project, item, words, start, end)
            _remember(project, item, cue, words, reason, CUT_REVIEW + note)
            receipt = project.studio_state[KEY]['instances'][item.id]
            receipt[SPLICED] = True
            if a < start and b > end:
                # Text spans both sides of the deleted range: no single clock.
                receipt.pop(CLOCK, None)
            elif a >= start and CLOCK in receipt:
                receipt[CLOCK] -= delta
            output.append(item)
    project.cues = sorted(output, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return skipped


STASH_KEY = 'generated_edit_caption_stash'


def _to_source(sequence, time_ms, *, end=False):
    """(segment, source ms) for a project time on V1; ``end`` closes the interval."""
    for segment in sequence.segments:
        inside = (segment.timeline_in_ms < time_ms <= segment.timeline_out_ms if end
                  else segment.timeline_in_ms <= time_ms < segment.timeline_out_ms)
        if inside:
            rate = segment.source_duration_ms / max(1, segment.duration_ms)
            return segment, segment.source_in_ms + (time_ms - segment.timeline_in_ms) * rate
    return None, None


def _to_time(segment, source_ms):
    rate = segment.source_duration_ms / max(1, segment.duration_ms)
    return round(segment.timeline_in_ms + (source_ms - segment.source_in_ms) / rate)


def _source_of(sequence, segment):
    from ..projects.studio_project import _normalized_media_source
    return _normalized_media_source(segment.source_path or sequence.source_path)


def media_paths(project):
    from ..projects.studio_project import _normalized_media_source
    return {asset.asset_id: _normalized_media_source(asset.canonical_source) for asset in project.media_pool}


def source_now(paths, path, asset_id=''):
    """Where the file is now that was at ``path``. Moved and linked again, it is still the same asset.
    ``paths`` are the ``media_paths`` of the project.

    What was kept until 2026-12-27 has no ``asset_id``. A path that nothing in the project has any more
    is then taken for the one file with that name, or for the only file there is."""
    if asset_id:
        return paths.get(asset_id, path)
    if path not in paths.values():
        named = [each for each in paths.values() if Path(each).stem == Path(path).stem]
        for only in (named, list(paths.values())):
            if len(only) == 1:
                return only[0]
    return path


def coming_back(project, media_path, entries=None):
    """The left-out captions that the full recording of ``media_path`` shows again: ``[(entry, track)]``."""
    from ..projects.studio_project import _normalized_media_source
    from .set_aside_captions import left_out, on_the_timeline
    wanted, paths = _normalized_media_source(media_path), media_paths(project)
    if entries is None:
        entries = left_out(project)
    here = [entry for entry in entries if (anchor := entry.get('anchor'))
            and source_now(paths, anchor['source_path'], anchor.get('asset_id')) == wanted]
    return [(entry, track) for entry, track in on_the_timeline(project, here) if track is not None]


def remap_captions_to_sequence(project, before, after, *, locked=()):
    """Carry independent captions from one V1 arrangement to another.

    Used when a whole sequence is replaced (generate from the clip bin, return
    to the full recording). Each caption is followed through SOURCE time: the
    old arrangement says which source moment it shows, the new one where that
    moment now plays. Measured words are indivisible, exactly as in a ripple:
    a cut keeps whole words on each side and never shares text by length.
    A caption without measured words is moved whole when it survives whole,
    otherwise kept once with a review receipt. Captions with no kept source are
    removed and returned (source anchored) so the full recording can restore
    them. Locked or ripple-disabled caption tracks are not moved.
    """
    ensure_independent_captions(project)
    skipped = caption_ripple_skipped(project, locked)
    targets = sorted(after.segments, key=lambda s: (s.timeline_in_ms, s.id))
    receipts = project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    overrides = project.studio_state.get('term_word_overrides') or {}
    assets = {path: asset_id for asset_id, path in media_paths(project).items()}
    output, dropped = [], []
    for cue in project.cues:
        if cue.speaker_id in skipped:
            output.append(cue)
            continue
        override = overrides.pop(cue.id, None)
        if override and (override := _on_the_clock(override, receipts.get(cue.id), cue)):
            overrides[cue.id] = override
        words, reason = _words(project, cue)
        overrides.pop(cue.id, None)             # a part of the caption has its words in its receipt
        if words and not (words[0]['start_ms'] < cue.end_ms and cue.start_ms < words[-1]['end_ms']):
            # Words that are somewhere else cannot tell which part of the caption is kept.
            words, reason = [], 'independent_caption_requires_acoustic_alignment'
        start_segment, start_source = _to_source(before, cue.start_ms)
        end_segment, end_source = _to_source(before, cue.end_ms, end=True)
        created = []
        original_receipt = copy.deepcopy(receipts.get(cue.id))
        mapped_words = []

        def follow(item, target):
            """The override goes with a caption that is still whole; its words move as the measured ones do."""
            if not override or item.text != cue.text:
                return
            def at(time_ms, end=False):
                segment, source = _to_source(before, time_ms, end=end)
                if segment is None or not target.source_in_ms <= source <= target.source_out_ms:
                    return time_ms + item.start_ms - cue.start_ms
                return _to_time(target, source)
            overrides[item.id] = dict(override, words=[
                dict(word, start_ms=at(word['start_ms']), end_ms=at(word['end_ms'], True))
                for word in override.get('words', ())])

        for word in words:
            first, a = _to_source(before, word['start_ms'])
            last, b = _to_source(before, word['end_ms'], end=True)
            mapped_words.append((word, first if first is not None and first is last else None, a, b))
        pieces = []
        if words:
            for target in targets:
                path = _source_of(after, target)
                runs, run = [], []
                for word, origin, a, b in mapped_words:
                    keep = (origin is not None and _source_of(before, origin) == path
                            and target.source_in_ms <= a and b <= target.source_out_ms)
                    if keep and run and run[-1][1] is origin:
                        run.append((word, origin, a, b))
                    elif keep:
                        if run:
                            runs.append(run)
                        run = [(word, origin, a, b)]
                    elif run:
                        runs.append(run); run = []
                if run:
                    runs.append(run)
                for run in runs:
                    pieces.append((target, run))
            pieces.sort(key=lambda item: _to_time(item[0], item[1][0][2]))

            def cut_through(origin, a, b):
                """A word that a kept-range boundary (or an old seam) cuts in two."""
                if origin is None:
                    return True
                path = _source_of(before, origin)
                same = [t for t in targets if _source_of(after, t) == path]
                inside = any(t.source_in_ms <= a and b <= t.source_out_ms for t in same)
                touched = any(a < t.source_out_ms and t.source_in_ms < b for t in same)
                return touched and not inside
            crossed = any(cut_through(origin, a, b) for _word, origin, a, b in mapped_words)
            kept_words = sum(len(run) for _target, run in pieces)
            for target, run in pieces:
                item = copy.deepcopy(cue)
                if created:
                    item.id = cue.id + '-part-' + uuid.uuid4().hex[:10]
                lo, hi = run[0][0]['char_start'], run[-1][0]['char_end']
                first_word, last_word = run[0][0] is words[0], run[-1][0] is words[-1]
                if first_word:
                    lo = 0
                if last_word:
                    hi = len(cue.text)
                item.text = cue.text[lo:hi]
                begin = _to_time(target, run[0][2])
                finish = _to_time(target, run[-1][3])
                if (first_word and start_segment is run[0][1]
                        and target.source_in_ms <= start_source < target.source_out_ms):
                    begin = _to_time(target, start_source)
                if (last_word and end_segment is run[-1][1]
                        and target.source_in_ms < end_source <= target.source_out_ms):
                    finish = _to_time(target, end_source)
                item.start_ms, item.end_ms = begin, finish
                if item.end_ms <= item.start_ms or not item.text.strip():
                    continue
                adjusted = copy.deepcopy([word for word, _origin, _a, _b in run])
                for word, (_w, _origin, a, b) in zip(adjusted, run):
                    word['char_start'] -= lo; word['char_end'] -= lo
                    word['start_ms'], word['end_ms'] = _to_time(target, a), _to_time(target, b)
                offset = adjusted[0]['start_ms'] - run[0][0]['start_ms']
                review = 'word_crosses_generated_cut' if crossed else None
                _remember(project, item, cue, adjusted, reason, review, clock_delta=offset)
                follow(item, target)
                output.append(item); created.append(item.id)
            if pieces and kept_words == len(words):
                continue
        else:
            # Source pieces this caption shows on the old V1 (several after a cut).
            spans = []
            for segment in before.segments:
                lo = max(cue.start_ms, segment.timeline_in_ms)
                hi = min(cue.end_ms, segment.timeline_out_ms)
                if hi > lo:
                    rate = segment.source_duration_ms / max(1, segment.duration_ms)
                    spans.append((segment, segment.source_in_ms + (lo - segment.timeline_in_ms) * rate,
                                  segment.source_in_ms + (hi - segment.timeline_in_ms) * rate))
            whole = len(spans) == 1 and start_segment is end_segment is spans[0][0]
            for target in targets:
                if not whole:
                    break
                origin, a, b = spans[0]
                if _source_of(before, origin) != _source_of(after, target):
                    continue
                if target.source_in_ms <= a and b <= target.source_out_ms:
                    item = copy.deepcopy(cue)
                    item.start_ms, item.end_ms = _to_time(target, a), _to_time(target, b)
                    _remember(project, item, cue, [], reason, clock_delta=item.start_ms - cue.start_ms)
                    follow(item, target)
                    output.append(item); created.append(item.id)
                    pieces.append((target, None))
                    break
            if pieces:
                continue
            # Cut across, or spanning several source pieces: keep the text once
            # where it first plays, for a person to check. Never split by length.
            for target in targets:
                overlaps = [(max(a, target.source_in_ms), min(b, target.source_out_ms))
                            for origin, a, b in spans
                            if _source_of(before, origin) == _source_of(after, target)]
                overlaps = [(a, b) for a, b in overlaps if b > a]
                if not overlaps:
                    continue
                item = copy.deepcopy(cue)
                item.start_ms, item.end_ms = _to_time(target, overlaps[0][0]), _to_time(target, overlaps[0][1])
                if item.end_ms > item.start_ms:
                    _remember(project, item, cue, [], reason,
                              'generated_edit_cut_requires_manual_text_review:' + reason,
                              clock_delta=item.start_ms - cue.start_ms)
                    receipts[item.id].pop(CLOCK, None)
                    follow(item, target)
                    output.append(item); created.append(item.id)
                    pieces.append((target, None))
                    break
            if pieces:
                continue
        anchor = None
        if start_segment is not None:
            path = _source_of(before, start_segment)
            anchor = dict(source_path=path, asset_id=assets.get(path, ''), source_start_ms=round(start_source),
                          source_end_ms=round(end_source) if end_segment is start_segment
                          else round(start_source + (cue.end_ms - cue.start_ms)))
        dropped.append(dict(cue=asdict(cue), receipt=original_receipt, anchor=anchor, parts=created,
                            **({'override': override} if override else {})))
    project.cues = sorted(output, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return skipped, dropped


def stash_generated_edit_captions(project, dropped):
    """Remember captions a generated edit left out, anchored in source time, with their translations."""
    if not dropped:
        return
    from ..projects.studio_project import StudioCue
    from .caption_translation_splice import records_for
    records = records_for(project.generation_metadata, [StudioCue(**entry['cue']) for entry in dropped])
    stash = project.studio_state.setdefault(STASH_KEY, {'version': 1, 'entries': []})
    for entry in copy.deepcopy(dropped):
        if record := records.get(entry['cue']['id']):
            entry['translation'] = record
        stash['entries'].append(entry)


def restore_generated_edit_captions(project, media_path):
    """Put stashed captions back on the full recording (project time = source time).

    Each goes to the track that has its speaker's captions now. Those of an ignored speaker, of a track
    that was deleted or of another file stay in the stash. Returns the translation records of those that
    were gone from the timeline, for the caller to put back."""
    from ..projects.studio_project import StudioCue
    from .set_aside_captions import keep_left_out, left_out
    if not (entries := left_out(project)):
        project.studio_state.pop(STASH_KEY, None)
        return {}
    back = coming_back(project, media_path, entries)
    # Captions that stood over no film have no place in any recording.
    going = {id(entry) for entry, _track in back}
    keep_left_out(project.studio_state, [entry for entry in entries if entry.get('anchor') and id(entry) not in going])
    shown = {cue.id for cue in project.cues}
    receipts = project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    overrides = project.studio_state.get('term_word_overrides') or {}
    removed = set()
    restored_rows = []
    last_removal = {}
    records = {}
    for entry, track in back:
        anchor = entry['anchor']
        parts = set(entry.get('parts') or ())
        removed.update(parts)
        last_removal.update((part, len(restored_rows)) for part in parts)
        original = StudioCue(**{**entry['cue'], 'speaker_id': track})
        override = overrides.pop(original.id, None)
        if 'override' in entry:
            override = entry['override']
        elif override:                          # stashed before entries had their own
            override = None if original.id in parts else _on_the_clock(override, entry.get('receipt'), original)
        for part in parts:
            receipts.pop(part, None)
            overrides.pop(part, None)
        delta = int(anchor['source_start_ms']) - original.start_ms
        if override:
            overrides[original.id] = _moved_override(override, delta)
        original.start_ms += delta
        original.end_ms = int(anchor['source_end_ms'])
        receipt = copy.deepcopy(entry.get('receipt') or {})
        for word in receipt.get('words', ()):
            word['start_ms'] += delta; word['end_ms'] += delta
        if receipt:
            receipt['word_base_interval'] = [original.start_ms, original.end_ms]
            receipt['word_base_words'] = copy.deepcopy(receipt.get('words', []))
            receipt['word_clock_offset_ms'] = 0
            if CLOCK in receipt:
                receipt[CLOCK] = int(receipt[CLOCK]) + delta
            receipts[original.id] = receipt
        typed = project.studio_state.get('manual_caption_text')
        if typed and original.id in typed:
            project.studio_state['manual_caption_text'] = dict(typed, **{original.id: original.text})
        restored_rows.append(original)
        records[original.id] = entry.get('translation')
    if overrides:
        project.studio_state['term_word_overrides'] = overrides
    cues = [cue for cue in project.cues if cue.id not in removed]
    cues.extend(cue for i, cue in enumerate(restored_rows) if last_removal.get(cue.id, -1) <= i)
    project.cues = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return {cue.id: records[cue.id] for cue in project.cues if records.get(cue.id) and cue.id not in shown}


class SetCaptionRippleCommand(QUndoCommand):
    def __init__(self, project, speaker_id, enabled, changed=None):
        super().__init__('跟随波纹编辑' if enabled else '停止跟随波纹编辑')
        self.project, self.changed = project, changed
        self.before = list(project.studio_state.get(DISABLED_KEY, ()))
        disabled = set(self.before)
        disabled.discard(speaker_id) if enabled else disabled.add(speaker_id)
        self.after = sorted(disabled)

    def _apply(self, values):
        from ..projects.studio_runtime_state import state_for, DirtyDomain as D
        with state_for(self.project).transaction(self.project, action_id=self.text(),
                dirty=D.PROJECT_METADATA | D.TIMELINE_PIXELS | D.AUTOSAVE):
            self.project.studio_state[DISABLED_KEY] = list(values)
        if self.changed: self.changed()

    def redo(self): self._apply(self.after)
    def undo(self): self._apply(self.before)


def set_caption_ripple_command(project, speaker_id, enabled, changed=None):
    return SetCaptionRippleCommand(project, speaker_id, enabled, changed)
