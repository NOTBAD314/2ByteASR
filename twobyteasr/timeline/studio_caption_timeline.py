"""Independent caption objects in integer project time, with immutable source receipts.

The additive studio_state receipt freezes the currently displayed legacy projection
once. It preserves original cues and acoustic evidence; video ownership never grants
or denies caption editing. All destructive interval edits use [start, end).
"""
from __future__ import annotations
import copy
import marshal
import uuid
from dataclasses import asdict, replace
from pathlib import Path
from PySide6.QtGui import QUndoCommand

KEY = 'caption_timeline'
DISABLED_KEY = 'caption_ripple_disabled_speakers'
# Receipt field: project time minus the clock of the caption's evidence rows.
# Kept through moves, ripples, splits and merges; absent when unknown.
CLOCK = 'evidence_clock_offset_ms'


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


def recover_caption_words(project, *, allow_realign=True):
    """Re-derive missing caption words from the project's saved evidence.

    Earlier builds froze an empty word list whenever an edited spelling,
    a removed filler or a duplicated FireRed token blocked an exact match,
    and a split of such a caption stayed empty forever. The evidence is still
    in the project. Each caption is re-aligned on a clock taken from its own
    receipt, else from the nearest captions whose words map back to evidence,
    else zero; a clock counts only when the text aligns on the caption itself.
    Recovered receipts say so in ``word_recovery``. Returns the count.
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
        if not allow_realign and receipt.get('text', cue.text) != cue.text:
            continue  # Loading must keep an edited caption on sentence time.
        words, _reason = cue_words(project, cue, allow_realign=allow_realign)
        if not words:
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
    words, receipt = override.get('words'), receipt or {}
    if not words:
        return override
    kept = receipt.get('words') or ()
    if kept and receipt.get('text') == override.get('text') and kept[0].get('evidence_ref') == 'term:' + cue.id:
        first = next((word for word in words if normalized_content(word['text'])), words[0])
        if delta := kept[0]['start_ms'] - first['start_ms']:
            override = copy.deepcopy(override)
            _retime(override['words'], lambda time: time + delta)
        return override
    return override if words[0]['start_ms'] < cue.end_ms and cue.start_ms < words[-1]['end_ms'] else None


def put_overrides_on_the_clock(project):
    """The word overrides that an older version's highlight left behind go to their captions."""
    overrides, receipts = project.studio_state.get('term_word_overrides'), project.studio_state[KEY]['instances']
    for cue in project.cues if overrides else ():
        if override := overrides.pop(cue.id, None):
            if override := _on_the_clock(override, receipts.get(cue.id), cue):
                overrides[cue.id] = override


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


def _ripple_rows(project, start, end, *, locked=(), shared_cues=False, rigid_shifts=None):
    ensure_independent_captions(project)
    delta = end-start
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
                adjusted = copy.deepcopy(rows)
                for w in adjusted:
                    w['char_start'] -= lo; w['char_end'] -= lo
                    w['start_ms'] += offset; w['end_ms'] += offset
                _remember(project, item, cue, adjusted, reason,
                          'word_crosses_deleted_boundary' if removed_boundary_words else None,
                          clock_delta=offset)
                output.append(item); kept += 1
            if kept:
                continue
            # No complete token survives, but surviving speech time is still
            # retained once with an explicit review receipt.
            reason = 'no_complete_surviving_token'
        item = copy.deepcopy(cue)
        item.start_ms = a if a < start else start
        item.end_ms = b-delta if b > end else start
        if item.end_ms > item.start_ms:
            _remember(project, item, cue, [], reason,
                      'ripple_boundary_requires_manual_text_review:' + reason)
            if a < start and b > end:
                # Text spans both sides of the deleted range: no single clock.
                project.studio_state[KEY]['instances'][item.id].pop(CLOCK, None)
            elif a >= start and CLOCK in project.studio_state[KEY]['instances'][item.id]:
                project.studio_state[KEY]['instances'][item.id][CLOCK] -= delta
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


def _without_seams(sequence):
    """``sequence`` with every split that removed nothing joined again: a caption plays on across it."""
    joined = []
    for segment in sorted(sequence.segments, key=lambda s: (s.timeline_in_ms, s.id)):
        last = joined[-1] if joined else None
        if (last is not None and last.timeline_out_ms == segment.timeline_in_ms
                and last.source_out_ms == segment.source_in_ms
                and _source_of(sequence, last) == _source_of(sequence, segment)
                and last.source_duration_ms * segment.duration_ms == segment.source_duration_ms * last.duration_ms):
            joined[-1] = replace(last, source_out_ms=segment.source_out_ms, timeline_out_ms=segment.timeline_out_ms)
        else:
            joined.append(segment)
    return replace(sequence, segments=joined)


def _source_clock(segment):
    """Project time -> source time on the clock of one V1 segment, also a little outside it."""
    rate = segment.source_duration_ms / max(1, segment.duration_ms)
    return lambda time_ms: round(segment.source_in_ms + (time_ms - segment.timeline_in_ms) * rate)


def _retime(rows, clock):
    for row in rows or ():
        row['start_ms'], row['end_ms'] = clock(row['start_ms']), clock(row['end_ms'])


def _clip_of(sequence, word):
    """The V1 segment that plays a whole word, or None when the word lies on an edge."""
    segment, _source = _to_source(sequence, word['start_ms'])
    return segment if segment is _to_source(sequence, word['end_ms'], end=True)[0] else None


def _whole_caption(project, cue, before, words=()):
    """The caption as it is now, in the time of its recording: what a later cut starts from."""
    from ..projects.studio_runtime_state import _json_snapshot
    receipt = _json_snapshot(project.studio_state[KEY]['instances'].get(cue.id))
    override = _json_snapshot(project.studio_state.get('term_word_overrides', {}).get(cue.id))
    row, anchor = asdict(cue), None
    # Its words say which clip it belongs to; without them, the first clip it shows on.
    segment = (next(filter(None, (_clip_of(before, word) for word in words)), None)
               or _to_source(before, cue.start_ms)[0]
               or next((s for s in before.segments
                        if s.timeline_in_ms < cue.end_ms and cue.start_ms < s.timeline_out_ms), None))
    if segment is not None:
        clock = _source_clock(segment)
        row['start_ms'], row['end_ms'] = max(0, clock(cue.start_ms)), clock(cue.end_ms)
        anchor = dict(source_path=_source_of(before, segment),
                      source_start_ms=row['start_ms'], source_end_ms=row['end_ms'])
        if receipt:
            _retime(receipt.get('words'), clock)
            receipt.update(word_base_interval=[row['start_ms'], row['end_ms']], word_clock_offset_ms=0,
                           word_base_words=_json_snapshot(receipt.get('words', [])))
            if CLOCK in receipt and segment.source_duration_ms == segment.duration_ms:
                receipt[CLOCK] = int(receipt[CLOCK]) + clock(0)
            else:
                receipt.pop(CLOCK, None)
        _retime((override or {}).get('words'), clock)
    entry = dict(cue=row, receipt=receipt, anchor=anchor)
    if override:
        entry['override'] = override
    return entry


def _spoken_pieces(cue, words, before, after, targets):
    """Runs of whole measured words that ``after`` plays; (pieces, a word is cut in two)."""
    start_segment, start_source = _to_source(before, cue.start_ms)
    end_segment, end_source = _to_source(before, cue.end_ms, end=True)
    mapped_words = []
    for word in words:
        first, a = _to_source(before, word['start_ms'])
        last, b = _to_source(before, word['end_ms'], end=True)
        mapped_words.append((word, first if first is not None and first is last else None, a, b))
    found = []
    for target in targets:
        run = []
        for word, origin, a, b in mapped_words:
            # Times first: comparing paths is slow, and a long recording has many words.
            keep = (origin is not None and target.source_in_ms <= a and b <= target.source_out_ms
                    and _source_of(before, origin) == _source_of(after, target))
            if keep and run and run[-1][1] is origin:
                run.append((word, origin, a, b))
                continue
            if run:
                found.append((target, run))
            run = [(word, origin, a, b)] if keep else []
        if run:
            found.append((target, run))
    found.sort(key=lambda item: _to_time(item[0], item[1][0][2]))

    def cut_through(origin, a, b):
        """A word that a kept-range boundary (or an old seam) cuts in two."""
        if origin is None:
            return True
        touched = [t for t in targets if a < t.source_out_ms and t.source_in_ms < b
                   and _source_of(after, t) == _source_of(before, origin)]
        return bool(touched) and not any(t.source_in_ms <= a and b <= t.source_out_ms for t in touched)
    pieces = []
    for target, run in found:
        first_word, last_word = run[0][0] is words[0], run[-1][0] is words[-1]
        a, b = run[0][2], run[-1][3]
        own_start = (first_word and start_segment is run[0][1]
                     and target.source_in_ms <= start_source < target.source_out_ms)
        own_end = (last_word and end_segment is run[-1][1]
                   and target.source_in_ms < end_source <= target.source_out_ms)
        a, b = start_source if own_start else a, end_source if own_end else b
        pieces.append(dict(
            target=target, origin=run[0][1], source=(a, b), whole=bool(own_start and own_end and len(run) == len(words)),
            chars=(0 if first_word else run[0][0]['char_start'], len(cue.text) if last_word else run[-1][0]['char_end']),
            words=[dict(word, start_ms=_to_time(target, x), end_ms=_to_time(target, y)) for word, _origin, x, y in run],
            moved=_to_time(target, run[0][2]) - run[0][0]['start_ms']))
    return pieces, any(cut_through(origin, a, b) for _word, origin, a, b in mapped_words)


def _silent_pieces(cue, before, after, targets):
    """The one place a caption without measured words goes to; its text is never shared by length."""
    # Source pieces this caption shows on the old V1 (several after a cut).
    spans = []
    for segment in before.segments:
        lo = max(cue.start_ms, segment.timeline_in_ms)
        hi = min(cue.end_ms, segment.timeline_out_ms)
        if hi > lo:
            rate = segment.source_duration_ms / max(1, segment.duration_ms)
            spans.append((segment, segment.source_in_ms + (lo - segment.timeline_in_ms) * rate,
                          segment.source_in_ms + (hi - segment.timeline_in_ms) * rate))

    def piece(target, origin, a, b, whole):
        return dict(target=target, origin=origin, source=(a, b), whole=whole, chars=(0, len(cue.text)), words=[],
                    moved=_to_time(target, a) - cue.start_ms)
    start_segment, _start = _to_source(before, cue.start_ms)
    end_segment, _end = _to_source(before, cue.end_ms, end=True)
    if len(spans) == 1 and start_segment is end_segment is spans[0][0]:
        origin, a, b = spans[0]
        for target in targets:
            if (target.source_in_ms <= a and b <= target.source_out_ms
                    and _source_of(before, origin) == _source_of(after, target)):
                return [piece(target, origin, a, b, True)]
    # Cut across, or spanning several source pieces: keep the text once
    # where it first plays, for a person to check. Never split by length.
    for target in targets:
        for origin, a, b in spans:
            a, b = max(a, target.source_in_ms), min(b, target.source_out_ms)
            if b > a and _source_of(before, origin) == _source_of(after, target):
                if _to_time(target, b) > _to_time(target, a):
                    return [piece(target, origin, a, b, False)]
                break
    return []


def _caption_pieces(cue, words, before, after, targets):
    """Where one caption shows on ``after``, in playing order: (pieces, a word is cut in two)."""
    pieces, crossed = (_spoken_pieces(cue, words, before, after, targets) if words
                       else (_silent_pieces(cue, before, after, targets), False))
    for piece in pieces:
        piece['at'] = tuple(_to_time(piece['target'], time) for time in piece['source'])
        piece['source'] = tuple(round(time) for time in piece['source'])
    return [piece for piece in pieces if piece['at'][1] > piece['at'][0]
            and cue.text[slice(*piece['chars'])].strip()], crossed


def _carry_caption(project, cue, before, after, targets, output, *, taken=(), held=(), names=()):
    """Put one caption where ``after`` plays its sound, adding the rows to ``output``.

    Returns ``(entry, left_out)``. ``entry`` is None when the caption came through
    whole; otherwise it is the caption before this cut (``_whole_caption``) with the
    ids of the pieces now on the timeline and, under ``shown``, how the cut left
    each of them. ``left_out`` says that some of its text is not shown.
    ``taken`` ids belong to other captions. ``held`` pieces ``(target, lo, hi, id)``
    are on the timeline already, or were deleted there. ``names`` ``(lo, hi, id)``
    are ids to use again for the same text.
    """
    from ..caption_style.text_marks import layer_marks, normalize_marks
    from .studio_edit_sequence import source_cue_id_of
    receipts = project.studio_state[KEY]['instances']
    words, reason = _words(project, cue)
    pieces, crossed = _caption_pieces(cue, words, before, after, targets)
    came_whole = len(pieces) == 1 and pieces[0]['whole']
    entry = None if came_whole else _whole_caption(project, cue, before, words)
    status_key = source_cue_id_of(cue.id)
    status = project.studio_state.get('cue_statuses', {}).get(status_key)
    used, shown = set(taken) | {row[3] for row in held}, {}

    def name(lo, hi):
        """Keep the id of the text that was there; the caption's own id goes to its first free piece."""
        again = [(min(b, hi) - max(a, lo), key) for a, b, key in names if key not in used and a < hi and lo < b]
        if again and not (hi - lo == len(cue.text) and cue.id not in used):
            return max(again, key=lambda row: row[0])[1]
        return cue.id if cue.id not in used else cue.id + '-part-' + uuid.uuid4().hex[:10]
    for piece in pieces:
        target, (lo, hi), adjusted = piece['target'], piece['chars'], copy.deepcopy(piece['words'])
        identity = next((key for where, a, b, key in held if where is target and a < hi and lo < b), None)
        if identity is None:
            identity = name(lo, hi)
            item = copy.deepcopy(cue)
            item.id, item.text = identity, cue.text[lo:hi]
            item.start_ms, item.end_ms = piece['at']
            if item.text != cue.text and layer_marks(cue):
                item.appearance_override['text_marks'] = normalize_marks(item.text, [
                    dict(mark, start=mark['start'] - lo, end=mark['end'] - lo) for mark in layer_marks(cue)])
            for word in adjusted:
                word['char_start'] -= lo; word['char_end'] -= lo
            review = None
            if words:
                review = 'word_crosses_generated_cut' if crossed else None
            elif not piece['whole']:
                review = 'generated_edit_cut_requires_manual_text_review:' + reason
            _remember(project, item, cue, adjusted, reason, review, clock_delta=piece['moved'])
            if not words and not piece['whole']:
                receipts[item.id].pop(CLOCK, None)
            if item.id == cue.id and item.text == cue.text:
                # The word override of a replaced spelling outranks the receipt: it moves too.
                clock, override = _source_clock(piece['origin']), project.studio_state.get('term_word_overrides', {}).get(cue.id)
                _retime((override or {}).get('words'), lambda time: _to_time(target, clock(time)))
            output.append(item)
        used.add(identity)
        shown[identity] = dict(chars=[lo, hi], source=list(piece['source']), at=list(piece['at']))
    if came_whole:
        return None, False
    if project.studio_state.get('cue_statuses', {}).get(status_key) != status:
        entry['status_before'] = status
    heard = {word['char_start'] for piece in pieces for word in piece['words']}
    left_out = not pieces or any(word['char_start'] not in heard for word in words)
    return dict(entry, parts=list(shown), shown=shown), left_out


def remap_captions_to_sequence(project, before, after, *, locked=(), originals=None):
    """Carry independent captions from one V1 arrangement to another.

    Used when a whole sequence is replaced (generate from the clip bin, return
    to the full recording). Each caption is followed through SOURCE time: the
    old arrangement says which source moment it shows, the new one where that
    moment now plays. Measured words are indivisible, exactly as in a ripple:
    a cut keeps whole words on each side and never shares text by length.
    A caption without measured words is moved whole when it survives whole,
    otherwise kept once with a review receipt. Captions that lost text are
    returned whole (source anchored) so a later cut or the full recording can
    show them; ``originals`` receives these and every caption that only lost
    some of its time. Locked or ripple-disabled caption tracks are not moved.
    """
    ensure_independent_captions(project)
    skipped = caption_ripple_skipped(project, locked)
    before = _without_seams(before)
    targets = sorted(after.segments, key=lambda s: (s.timeline_in_ms, s.id))
    project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    output, dropped = [], []
    for cue in project.cues:
        if cue.speaker_id in skipped:
            output.append(cue)
            continue
        entry, left_out = _carry_caption(project, cue, before, after, targets, output)
        if entry is None:
            continue
        if left_out:
            dropped.append(entry)
        if originals is not None and (left_out or entry['anchor']):
            originals.append(entry)
    project.cues = sorted(output, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return skipped, dropped


def stash_generated_edit_captions(project, entries):
    """Keep the captions a generated edit left out or shortened, anchored in source time.

    The anchor names the media asset too: linking the file again changes its path."""
    from ..projects.studio_runtime_state import _json_snapshot
    if entries:
        stash = project.studio_state.setdefault(STASH_KEY, {'version': 1, 'entries': []})
        assets = {path: asset for asset, path in media_paths(project).items()}
        entries = [dict(entry, anchor=dict(anchor, asset_id=assets.get(anchor['source_path'], '')))
                   if (anchor := entry.get('anchor')) else entry for entry in entries]
        stash['entries'].extend(_json_snapshot(list(entries)))


def take_stashed_captions(project):
    """Take the stash out of the project: one entry for each caption, in the time of its recording,
    with the path that recording has now.

    Older builds wrote project time beside the anchor, a second entry for what a
    second cut left of a piece (that one is only a shorter copy), and left the word
    override of a caption where it was.
    """
    from types import SimpleNamespace
    entries, overrides = [], project.studio_state.get('term_word_overrides') or {}
    live, paths = {cue.id for cue in project.cues} if overrides else (), media_paths(project)
    for entry in (project.studio_state.pop(STASH_KEY, None) or {}).get('entries', ()):
        cue, anchor, receipt = entry['cue'], entry.get('anchor'), entry.get('receipt')
        parts = entry['parts'] = list(entry.get('parts') or ())
        whole = None if 'shown' in entry else next((row for row in entries if cue['id'] in row['parts']), None)
        if whole is not None:
            whole['parts'] = [part for part in whole['parts'] if part != cue['id']] + parts
            whole.get('shown', {}).pop(cue['id'], None)
            continue
        entries.append(entry)
        if 'override' not in entry and cue['id'] in overrides and cue['id'] not in live:
            override = _on_the_clock(overrides.pop(cue['id']), receipt, SimpleNamespace(**cue))
            if override:
                entry['override'] = copy.deepcopy(override)
        if anchor:
            anchor['source_path'] = source_now(paths, anchor['source_path'], anchor.get('asset_id'))
        interval = [int(anchor['source_start_ms']), int(anchor['source_end_ms'])] if anchor else None
        if anchor is None or interval == [cue['start_ms'], cue['end_ms']]:
            continue
        delta = interval[0] - cue['start_ms']
        cue['start_ms'], cue['end_ms'] = interval
        _retime(entry.get('override', {}).get('words'), lambda time: time + delta)
        if receipt:
            _retime(receipt.get('words'), lambda time: time + delta)
            receipt.update(word_base_interval=interval, word_clock_offset_ms=0,
                           word_base_words=copy.deepcopy(receipt.get('words', [])))
            if CLOCK in receipt:
                receipt[CLOCK] = int(receipt[CLOCK]) + delta
    return entries


def take_back_review_mark(project, cue_id, entry):
    """Undo the review mark a cut set on a caption, unless a person has changed it since."""
    from .studio_edit_sequence import source_cue_id_of
    statuses, key = project.studio_state.get('cue_statuses', {}), source_cue_id_of(cue_id)
    if 'status_before' in entry and statuses.get(key) == 'issue':
        statuses[key] = entry['status_before']
        if statuses[key] is None:
            del statuses[key]


def restore_generated_edit_captions(project, media_path, returned=None):
    """Put stashed captions back on the full recording (project time = source time), exactly as they were.

    Returns how many; ``returned`` receives each new caption with the id it was stashed under.
    """
    from ..projects.studio_project import StudioCue, _normalized_media_source
    wanted = _normalized_media_source(media_path)
    entries = take_stashed_captions(project)
    back, waiting = [], []
    for entry in entries:
        (back if (entry.get('anchor') or {}).get('source_path') == wanted else waiting).append(entry)
    stash_generated_edit_captions(project, waiting)
    state = project.studio_state
    receipts = state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    gone = {part for entry in back for part in entry['parts']}
    for part in gone:
        receipts.pop(part, None)
    cues = [cue for cue in project.cues if cue.id not in gone]
    used = {cue.id for cue in cues}
    for entry in back:
        cue = StudioCue(**entry['cue'])
        take_back_review_mark(project, cue.id, entry)
        if cue.id in used:
            cue.id += '-part-' + uuid.uuid4().hex[:10]
        used.add(cue.id)
        if entry.get('receipt'):
            receipts[cue.id] = entry['receipt']
        else:
            receipts.pop(cue.id, None)
        if entry.get('override'):
            state.setdefault('term_word_overrides', {})[cue.id] = entry['override']
        else:
            state.get('term_word_overrides', {}).pop(cue.id, None)
        cues.append(cue)
        if returned is not None:
            returned.append((cue, entry['cue']['id']))
    project.cues = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return len(back)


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
