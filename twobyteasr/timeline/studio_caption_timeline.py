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
from fractions import Fraction
from pathlib import Path
from PySide6.QtGui import QUndoCommand

from . import retime_clock

KEY = 'caption_timeline'
DISABLED_KEY = 'caption_ripple_disabled_speakers'
# Receipt field: project time minus the clock of the caption's evidence rows.
# Kept through moves, ripples, splits and merges; absent when unknown.
CLOCK = 'evidence_clock_offset_ms'


SPLICED = 'evidence_clock_spliced'
NO_WHOLE_WORD = 'no_complete_surviving_token'
CLIP_EDIT = 'clip_edit_requires_review'     # a recognition result fitted to a timeline cut meanwhile
CUT_REVIEW = 'ripple_boundary_requires_manual_text_review:'


def cut_through(receipt):
    """Whether a deletion went through this caption's sound (see ``SPLICED``).

    Builds before 2026-12-26 wrote only the review note and the reason."""
    return bool(receipt.get(SPLICED) or receipt.get('word_alignment') in (NO_WHOLE_WORD, CLIP_EDIT)
                or str(receipt.get('needs_review') or '').startswith(CUT_REVIEW))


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


class CaptionPathMismatch(ValueError):
    """The edit decision list no longer identifies the caption manuscript."""


def _check_empty_projection(project):
    from ..projects.studio_project import _normalized_media_source as source
    from .studio_edit_sequence import caption_projection_sequence
    sequence = caption_projection_sequence(project)
    if sequence.empty_timeline or not sequence.segments:
        return
    captured = (project.generation_metadata.get('timeline_recognition') or {}).get('sequence') or {}
    previous = captured.get('segments', ())
    if previous:
        # Recognition matches exact paths and clip ancestry. A surviving clip
        # with no speech says nothing about a different, renamed source.
        from ..recognition.recognition_input import matching_recognition_segments
        covered = [old for old in previous if any(
            cue.start_ms < old['timeline_out_ms'] and cue.end_ms > old['timeline_in_ms']
            for cue in project.cues)]
        known = {row['id'] for row in previous}
        def cut_out(old):
            related = [row for row in sequence.segments if row.id == old['id']
                       or old['id'] in sequence.segment_lineage.get(row.id, ())]
            if related:
                return all(row.source_path == old['source_path'] for row in related)
            if any(matching_recognition_segments(sequence, previous, old)):
                return True
            # All surviving instances came from other captured clips.
            return all(row.id in known or known.intersection(sequence.segment_lineage.get(row.id, ()))
                       for row in sequence.segments)
        if covered and all(map(cut_out, covered)):
            return
    elif any(source(row.source_path or sequence.source_path) == source(project.media.path)
             for row in sequence.segments):
        return  # Same material, but the cuts removed all of its captions.
    raise CaptionPathMismatch(
        f'旧工程有 {len(project.cues)} 条字幕，剪辑中的素材路径与字幕来源不符。'
        '已停止迁移并保留原稿。请在原版本重新链接素材，或用字幕救援保存原稿副本。')


def ensure_independent_captions(project):
    """Idempotently freeze actual visible positions, never replay a historic cut."""
    if project is None or independent_captions(project):
        return False
    from .studio_edit_sequence import projected_cues, source_cue_id_of
    from ..recognition.cue_word_alignment import cue_words, evidence_tokens, TokenAlignmentIndex
    original = copy.deepcopy(project.cues)
    visible = copy.deepcopy(projected_cues(project))
    if original and not visible:
        _check_empty_projection(project)
    sources = {c.id: c for c in original}
    instances = {}
    nest_hosts = None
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
        # A saved nest may already have a caption before the first migration to
        # timeline time. Rebuilding the word receipt must not release its parent.
        if prior.get('parentRef') and project.studio_state.get('nestedSequences'):
            from . import nested_sequences as nests, parenting
            if nest_hosts is None:
                pictures = nests.picture_ids(project)
                nest_hosts = {
                    clip.id for track in project.video_tracks for clip in track.clips
                    if (sid := pictures.get(clip.asset_id))
                    and nests.host_id(project, clip, pictures) == sid and nests.record_of(project, sid)
                }
            ref = parenting.ref_of(prior['parentRef'])
            if ref and ref['clip_id'] in nest_hosts:
                instances[cue.id]['parentRef'] = copy.deepcopy(prior['parentRef'])
    project.studio_state[KEY] = {
        'version': 1, 'source_archive': [asdict(c) for c in original],
        'instances': instances,
    }
    project.cues = visible
    project.render_settings['_cue_domain'] = 'timeline'
    _carry_translations(project, {cue.id: row['source_cue_id'] for cue, row in zip(visible, instances.values())})
    return True


def _carry_translations(project, sources):
    """A caption keeps its translation when a project from before 2026-10 gives it a number of its own.

    The list looks a translation up under the old number as well, exports and the translation window do not:
    without this they called every translated line of an old cut project untranslated.
    """
    meta = project.generation_metadata
    container = meta.get('translation_records')
    records = container.get('records') if isinstance(container, dict) else None
    texts = meta.get('translations')
    if not isinstance(records, dict):
        records = {}
    if not isinstance(texts, dict):
        texts = {}
    cleared_parents = set()
    for key, source in sources.items():
        if key == source:
            continue
        if key not in records and source in records:
            records[key] = copy.deepcopy(records[source])
        if key in texts or source not in texts:
            continue
        # A child can have its own decision with no entry in the render map.
        # Copying the parent's text here would later look like a manual edit.
        row = records.get(key)
        if isinstance(row, dict) and row.get('origin') == 'manual' and row.get('cleared') is True:
            cleared_parents.add(source)
        elif isinstance(row, dict) and 'text' in row:
            if row['text']:
                texts[key] = row['text']
        else:
            texts[key] = copy.deepcopy(texts[source])
    if cleared_parents:
        # View readers also fall back from 'a#clip' to 'a'. Retire an archived
        # render alias only if its exact text is safe in its own source record.
        from ..subtitle_rules import subtitle_translation as translations
        live = {cue.id for cue in project.cues}
        for source in cleared_parents:
            if source in live:
                raise ValueError('原句与留空的剪辑字幕共用翻译，请先用原版本核对。原文件没有改动。')
            if source not in records:
                records[source] = translations._record(texts[source], '', origin=translations.ORIGIN_MANUAL,
                    legacy=True, target=translations.container_target_value(container))
            saved = records[source]
            if not isinstance(saved, dict) or saved.get('text') != texts[source]:
                raise ValueError('原句的译文与记录不一致，请先用原版本核对。原文件没有改动。')
            texts.pop(source)


def old_translations(project):
    """The same for a project that was given its numbers before this was known: the captions still without a translation of their own."""
    held = (project.studio_state.get(KEY) or {}).get('instances') or {}
    texts = project.generation_metadata.get('translations')
    if not isinstance(texts, dict) or not independent_captions(project):
        return {}
    return {cue.id: source for cue in project.cues if '#' in cue.id and cue.id not in texts
            and (source := (held.get(cue.id) or {}).get('source_cue_id')) in texts}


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
    if borrowed:
        receipt[SPLICED] = True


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
        if retime_clock.REMAINDERS not in receipt and not receipt.get("acoustic_word_observation"):
            _forget_one_clock_words(project, cue, receipt)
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
    recovered, changed = 0, []
    from ..projects.edit_journal import changes, note_step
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
        before = dict(receipt)
        rows = [asdict(w) for w in words]
        receipt.update(text=cue.text, words=rows, word_alignment=reason,
                       word_base_interval=[cue.start_ms, cue.end_ms], word_base_words=copy.deepcopy(rows),
                       word_base_alignment=reason, word_clock_offset_ms=0)
        if cut_through(before):
            receipt[SPLICED] = True
        receipt[CLOCK] = offset
        receipt['word_recovery'] = {'source': 'project_asr_evidence', 'clock_offset_ms': offset,
                                    'previous_alignment': previous}
        changes(before, receipt, ['studio_state', KEY, 'instances', cue.id], changed)
        recovered += 1
    note_step(project, copy.deepcopy(changed))
    return recovered


def locked_caption_speakers(project, page=None, explicit=()):
    from ..projects.document_read import read_value
    locked = set(explicit) | set(read_value(project, 'studio_state', 'locked_speakers') or ())
    locked.update(read_value(project, 'studio_state', 'subtitle_track_locks') or ())
    if page is not None:
        locked.update(getattr(getattr(page, 'timeline', None), 'locked_speakers', ()) or ())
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
    if cue.id != parent.id and parent.id in project.studio_state.get('manual_caption_text', {}):
        project.studio_state['manual_caption_text'] = {**project.studio_state['manual_caption_text'], cue.id: cue.text}
    # The next assignments replace both word streams and their clocks.
    # Copy only surviving metadata, preserving ownership of arbitrary
    # historical annotations without cloning two discarded word lists.
    replaced = {"text", "words", "word_alignment", "word_base_interval",
                "word_base_words", "word_base_alignment", "word_clock_offset_ms"}
    receipt = dict(original) if original else {}
    if original:
        receipt.update(_json_snapshot({k: v for k, v in original.items() if k not in replaced}))
    # AlignedWord is a projection. Carry opaque annotations of the same
    # measured token through timing edits, never across a text realignment.
    prior = (original or {}).get('words') or ()
    if words and len(prior) == len(words) and any(len(old) > len(new) for old, new in zip(prior, words)):
        words = [{**old, **new} if retime_clock.word_owner([], old) == retime_clock.word_owner([], new)
                 else new for old, new in zip(prior, words)]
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


def shift_caption(project, cue, delta, *, known=None):
    """``known``: the caption's own ``(words, reason)`` when the caller has just read them."""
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
    words, reason = _words(project, cue) if known is None else known
    for word in words:
        word['start_ms'] += delta; word['end_ms'] += delta
    cue.start_ms += delta; cue.end_ms += delta
    previous = (timeline or {}).get('instances', {}).get(cue.id) or {}
    _remember(project, cue, cue, words, reason, clock_delta=delta)
    if retime_clock.REMAINDERS in previous:
        retime_clock.translate(project.studio_state[KEY]['instances'][cue.id],
                               delta + previous.get('word_clock_offset_ms', 0))
    _shift_term_override(project, cue.id, delta)


_INTERVAL_NOTES = ('display_interval', 'word_clock_offset_ms', 'word_alignment')
_BASE_NOTES = ('word_base_interval', 'word_base_words', 'word_base_alignment')


def sync_caption_interval_words(project, cue, previous, *, known=None, undoing=False):
    """Trim only the display envelope; move measured words by a rigid offset.

    ``known``: a dict of the command that moves the caption. What the first move adds to the receipt is noted
    there, and an undo takes it away again: left behind, the next jump in the history was refused."""
    if not independent_captions(project):
        return
    receipt = project.studio_state.get(KEY, {}).get('instances', {}).get(cue.id)
    if not receipt:
        return
    if known is not None and not undoing:
        known.setdefault(cue.id, {**{key: copy.deepcopy(receipt[key]) if key in receipt else None for key in _INTERVAL_NOTES},
                                  **{key: None for key in _BASE_NOTES if key not in receipt}})
    receipt.setdefault('word_base_interval', list(previous))
    if 'word_base_words' not in receipt:
        receipt['word_base_words'] = copy.deepcopy(receipt.get('words', []))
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
    if undoing and known:
        for key, value in known.pop(cue.id, {}).items():
            if value is None:
                receipt.pop(key, None)
            else:
                receipt[key] = value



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
    archive=project.studio_state[KEY].get('source_archive')
    typed=set() if archive is None or all(c.id in receipts for c in removed) else (
        {c.id for c in removed if c.id not in receipts}-{row.get('id') for row in archive})
    if len(inserted) == 1:
        removed = sorted(removed, key=lambda c: (c.start_ms, c.end_ms, c.id))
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
        # A caption typed by hand is nobody's source: a project that names it as one does not open again.
        ids=list(dict.fromkeys(source for c in removed if c.id not in typed for source in receipts.get(c.id,{}).get(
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
        if len(clocks - {None}) > 1 or any(cut_through(receipts.get(c.id, {})) for c in removed):
            receipt[SPLICED] = True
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
    from ..caption_style.caption_keyframes import begin_later, close_gap
    from ..projects.studio_project import StudioCue
    skipped = caption_ripple_skipped(project, locked)
    output = []
    for cue in project.cues:
        a, b = cue.start_ms, cue.end_ms
        receipt = project.studio_state.get(KEY, {}).get('instances', {}).get(cue.id) or {}
        begin, finish = a, b
        if retime_clock.REMAINDERS in receipt:
            owner = [cue.id, cue.text]
            begin = retime_clock.exact(receipt, 'start', a, owner)
            finish = retime_clock.exact(receipt, 'end', b, owner)
        if cue.speaker_id in skipped or finish <= start:
            output.append(cue); continue
        if begin >= end:
            if shared_cues:
                cue = cue.with_interval(a,b)
                if rigid_shifts is not None and type(cue) is StudioCue:
                    rigid_shifts[cue.id] = (a, b, -delta)
            shift_caption(project, cue, -delta); output.append(cue); continue
        if start <= begin and finish <= end:
            continue
        if (retime_clock.REMAINDERS in receipt
                and project.studio_state.get('term_word_overrides', {}).get(cue.id)):
            raise ValueError('变速字幕的术语时间跨越剪口，无法安全拆分')
        words, reason = _words(project, cue)
        if words:
            spans, left, right = retime_clock.surviving_ticks(receipt, cue, words, start, end)
            removed_boundary_words = len(left) + len(right) != len(words)
            from .link_timing import bind_part, part_basis, source_span
            basis = part_basis(project, cue)
            cut_word = bool(basis) and any(w["start_ms"] < edge < w["end_ms"] for w in words for edge in (start, end))
            kept = 0
            for indices, offset in ((left, 0), (right, -delta)):
                if not indices:
                    continue
                rows = [words[i] for i in indices]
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
                begin_later(item, item.start_ms - offset - a)
                adjusted = copy.deepcopy(rows)
                for w in adjusted:
                    w['char_start'] -= lo; w['char_end'] -= lo
                    w['start_ms'] += offset; w['end_ms'] += offset
                _remember(project, item, cue, adjusted, reason,
                          'word_crosses_deleted_boundary' if removed_boundary_words else None,
                          clock_delta=offset)
                if item.id == cue.id and item.text == cue.text:
                    _shift_term_override(project, item.id, offset)
                if retime_clock.REMAINDERS in receipt:
                    child = project.studio_state[KEY]['instances'][item.id]
                    ticks = [spans[i] for i in indices]
                    retime_clock.fragment(child, item, adjusted, ticks, offset,
                                          max(begin, ticks[0][0]), min(finish, ticks[-1][1]))
                if basis:
                    bind_part(project, basis, item, lo, offset, source_span(
                        project, basis, item.start_ms-offset, item.end_ms-offset), cut_word)
                if receipt.get('semantic_use'):
                    from .semantic_recut import mark_fragment
                    mark_fragment(project.studio_state[KEY]['instances'][item.id], receipt, item, lo, hi)
                output.append(item); kept += 1
            if kept:
                continue
            # No complete token survives, but surviving speech time is still
            # retained once with an explicit review receipt.
            if retime_clock.REMAINDERS in receipt:
                words, reason = [], NO_WHOLE_WORD
        item = copy.deepcopy(cue)
        item.start_ms = a if a < start else start
        item.end_ms = b-delta if b > end else start
        if item.end_ms > item.start_ms:
            begin_later(item, 0 if a < start else end - a)
            if a < start and b > end:
                close_gap(item, start - a, end - a)
            review = NO_WHOLE_WORD if words else reason
            if words:
                words, reason = _heard_after_cut(words, start, end, (item.start_ms, item.end_ms), reason)
            _cut_term_override(project, item, words, start, end)
            _remember(project, item, cue, words, reason, CUT_REVIEW + review)
            child = project.studio_state[KEY]['instances'][item.id]
            child[SPLICED] = True
            if receipt.get('semantic_use'):
                from .semantic_recut import mark_fragment
                mark_fragment(child, receipt, item, 0, len(cue.text))
            if retime_clock.REMAINDERS in child:
                retime_clock.fragment(child, item, [], [], 0, min(begin, start),
                                      finish - delta if finish > end else start)
            if a < start and b > end:
                # Text spans both sides of the deleted range: no single clock.
                project.studio_state[KEY]['instances'][item.id].pop(CLOCK, None)
            elif a >= start and CLOCK in project.studio_state[KEY]['instances'][item.id]:
                project.studio_state[KEY]['instances'][item.id][CLOCK] -= delta
            output.append(item)
    project.cues = sorted(output, key=lambda c: (c.start_ms, c.end_ms, c.id))
    return skipped


STASH_KEY = 'generated_edit_caption_stash'


def _segment_rate(segment):
    """Keep fractional source positions exact until the final project ms.

    A float can put the last whole word just beyond the clip's end. The
    common 1x path needs only integer additions and subtractions.
    """
    source, duration = segment.source_duration_ms, max(1, segment.duration_ms)
    return 1 if source == duration else Fraction(source, duration)


def _to_source(sequence, time_ms, *, end=False):
    """(segment, source ms) for a project time on V1; ``end`` closes the interval."""
    for segment in sequence.segments:
        inside = (segment.timeline_in_ms < time_ms <= segment.timeline_out_ms if end
                  else segment.timeline_in_ms <= time_ms < segment.timeline_out_ms)
        if inside:
            rate = _segment_rate(segment)
            return segment, segment.source_in_ms + (time_ms - segment.timeline_in_ms) * rate
    return None, None


def _to_time(segment, source_ms):
    rate = _segment_rate(segment)
    if not rate:
        raise CaptionPathMismatch('定格片段的来源时刻不能唯一确定字幕位置，已停止重剪。')
    delta = source_ms - segment.source_in_ms
    return round(segment.timeline_in_ms + (delta if rate == 1 else delta / rate))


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
    """``sequence`` with every split that removed nothing joined again: a caption plays on across it.

    A joined piece is still known by the names of all it was joined from."""
    joined, names = [], dict(sequence.segment_lineage)
    for segment in sorted(sequence.segments, key=lambda s: (s.timeline_in_ms, s.id)):
        last = joined[-1] if joined else None
        if (last is not None and last.timeline_out_ms == segment.timeline_in_ms
                and last.source_out_ms == segment.source_in_ms and last.source_duration_ms
                and _source_of(sequence, last) == _source_of(sequence, segment)
                and last.source_duration_ms * segment.duration_ms == segment.source_duration_ms * last.duration_ms):
            joined[-1] = replace(last, source_out_ms=segment.source_out_ms, timeline_out_ms=segment.timeline_out_ms)
            names[last.id] = list(dict.fromkeys([*names.get(last.id, ()), segment.id, *names.get(segment.id, ())]))
        else:
            joined.append(segment)
    return replace(sequence, segments=joined, segment_lineage=names)


def _source_clock(segment):
    """Project time -> source time on the clock of one V1 segment, also a little outside it."""
    rate = _segment_rate(segment)
    return lambda time_ms: round(segment.source_in_ms + (time_ms - segment.timeline_in_ms) * rate)


def _retime(rows, clock):
    for row in rows or ():
        row['start_ms'], row['end_ms'] = clock(row['start_ms']), clock(row['end_ms'])


def _clip_of(sequence, word):
    """The V1 segment that plays a whole word, or None when the word lies on an edge."""
    segment, _source = _to_source(sequence, word['start_ms'])
    return segment if segment is _to_source(sequence, word['end_ms'], end=True)[0] else None


def time_in_recording(sequence, segment, cue, words):
    """Start and end of a caption in the time of the recording that ``segment`` of the ``sequence`` plays.

    Its own time can lie before the recording, when it has only words there: then these say where it is."""
    clock = _source_clock(segment)
    start, end = max(0, clock(cue.start_ms)), clock(cue.end_ms)
    if start >= end and (heard := [word for word in words if _clip_of(sequence, word) is segment]):
        return clock(heard[0]['start_ms']), clock(heard[-1]['end_ms'])
    return start, end


def _whole_caption(project, cue, before, words=()):
    """The caption as it is now, in the time of its recording: what a later cut starts from.

    ``clips`` in its anchor are the names of the clip it is on, when it follows that clip or is carried by it."""
    from ..projects.studio_runtime_state import _json_snapshot
    from .link_timing import following, starts_in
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
        row['start_ms'], row['end_ms'] = time_in_recording(before, segment, cue, words)
        names, link = clip_names(before, segment), following(receipt, cue.start_ms, cue.end_ms)
        on_it = bool(link) and not {link['clip_id'], link.get('instance_id')}.isdisjoint(names)
        if on_it:
            row['start_ms'], row['end_ms'] = _as_downloaded(link, (row['start_ms'], row['end_ms']), segment)
        anchor = dict(source_path=_source_of(before, segment),
                      source_start_ms=row['start_ms'], source_end_ms=row['end_ms'])
        if receipt:
            interval, same_speed = [row['start_ms'], row['end_ms']], segment.source_duration_ms == segment.duration_ms
            _retime(receipt.get('words'), clock)
            receipt.update(word_base_interval=interval, word_clock_offset_ms=0,
                           word_base_words=_json_snapshot(receipt.get('words', [])))
            if CLOCK in receipt and same_speed:
                receipt[CLOCK] = int(receipt[CLOCK]) + clock(0)
            else:
                receipt.pop(CLOCK, None)
            if starts := starts_in(receipt, cue):
                receipt.update(segment_anchors=starts_on(clock, starts, on_it and link), anchor_base_interval=interval)
            follow_in_recording(receipt, link, interval, names)
            if on_it or parent_on(receipt, names):
                anchor['clips'] = list(dict.fromkeys([*names, *([link['clip_id']] if on_it else ())]))
        _retime((override or {}).get('words'), clock)
    entry = dict(cue=row, receipt=receipt, anchor=anchor)
    if override:
        entry['override'] = override
    return entry


def starts_on(clock, starts, link=None):
    """The known word starts of a caption (``segment_anchors``) in the time of its recording.

    One that follows its clip by ``link`` has them as they were downloaded, not rounded by the speed of the clip."""
    return [dict(start, **{key: start['source_' + key] if link and 'source_' + key in start else clock(start[key])
                           for key in ('start_ms', 'end_ms') if key in start}) for start in starts]


def clip_names(sequence, segment):
    """What a clip is called now and what the clips it was cut from were called, nearest first."""
    return [segment.id, *sequence.segment_lineage.get(segment.id, ())]


def _as_downloaded(link, source, segment):
    """``source`` as the caption's download has it: a clip at another speed gives it only to within its rounding."""
    rate = segment.source_duration_ms / max(1, segment.duration_ms)
    exact = link['source_interval']
    return tuple(exact) if max(abs(a - b) for a, b in zip(exact, source)) <= max(1, rate) else source


def follow_in_recording(receipt, link, interval, names=(), *, own=False):
    """Note in a receipt kept in recording time that its caption follows its clip by ``link`` (None: it does not).

    ``names`` are those of the clip it is on; which of its pieces that was says nothing in the recording. ``own``: the
    caption stands for ``interval`` of the recording, no more."""
    receipt.pop('link_follow', None)
    if link:
        link = receipt['link_follow'] = dict(link, timeline_interval=list(interval))
        if link.get('instance_id') in names:
            del link['instance_id']
        if own:
            link['source_interval'] = list(interval)


def parent_on(receipt, names):
    """The parent of a caption when that is the clip with these ``names``, or None."""
    from .parenting import KEY as PARENT, each_of, ref_of
    ref = ref_of((receipt or {}).get(PARENT))
    return ref and next((one for one in each_of(ref) if one['clip_id'] in names), None)


def _hang_on(receipt, names, clip_id):
    """A caption carried by the clip with these ``names`` is carried by ``clip_id``, which plays that part now."""
    from .parenting import KEY as PARENT
    if ref := parent_on(receipt, names):
        receipt[PARENT] = dict(ref, clip_id=clip_id)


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
            rate = _segment_rate(segment)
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


def _project_edits(pieces, spans):
    """Map the chosen source characters to their edited spelling. No new observation is created."""
    claimed = set()
    for piece in pieces:
        lo, hi = piece['chars']
        start, end = lo, hi
        for a, b, c, d in spans:
            if a < hi and lo < b:
                piece['words'] = []  # edited text is indivisible and needs review
            if b <= lo:
                start = d + lo - b
            elif a <= lo < b:
                # Two disjoint cuts can touch one indivisible rewrite. Only
                # the first carries it, but the second may have a real tail.
                start = d if (a, b) in claimed and lo > a else c
            if a < hi and lo < b:
                claimed.add((a, b))
            if b <= hi:
                end = d + hi - b
            elif a < hi < b:
                end = d
        piece['chars'] = (start, end)
        for word in piece['words']:
            word['char_start'] += start - lo
            word['char_end'] += start - lo
    return [piece for piece in pieces if piece['chars'][0] < piece['chars'][1]]


def _carry_caption(project, cue, before, after, targets, output, *, taken=(), held=(), names=(), kept=False, edits=()):
    """Put one caption where ``after`` plays its sound, adding the rows to ``output``.

    Returns ``(entry, left_out)``. ``entry`` is None when the caption came through
    whole; otherwise it is the caption before this cut (``_whole_caption``) with the
    ids of the pieces now on the timeline and, under ``shown``, how the cut left
    each of them. ``left_out`` says that some of its text is not shown.
    ``taken`` ids belong to other captions. ``held`` pieces ``(target, lo, hi, id)``
    are on the timeline already, or were deleted there. ``names`` ``(lo, hi, id)``
    are ids to use again for the same text. ``kept``: the caption was not on the
    timeline, ``before`` is its recording.
    """
    from ..caption_style.text_marks import layer_marks, normalize_marks
    from .hand_typed import KEY as TYPED, is_typed
    from .link_timing import bind_part, part_basis
    from .studio_edit_sequence import source_cue_id_of
    receipts = project.studio_state[KEY]['instances']
    words, reason = _words(project, cue)
    pieces, crossed = _caption_pieces(cue, words, before, after, targets)
    if crossed and not pieces and words:
        # A clip can contain only half a word. Show the protected sentence once,
        # mark it for listening and keep its full measurements in the source stash.
        pieces, _ = _caption_pieces(cue, [], before, after, targets)
    alignment = reason
    if edits and not words and (raw := (receipts.get(cue.id) or {}).get('text')):
        measured = replace(cue, text=raw)
        observed, alignment = _words(project, measured)
        if observed:
            pieces, crossed = _caption_pieces(measured, observed, before, after, targets)
            pieces = _project_edits(pieces, edits)
    came_whole = len(pieces) == 1 and pieces[0]['whole']
    entry = None if came_whole else _whole_caption(project, cue, before, words)
    typed, basis = is_typed(project.studio_state.get(TYPED), cue.id), part_basis(project, cue)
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
        if basis and basis[0] and piece['whole']:
            piece['source'] = _as_downloaded(basis[0], piece['source'], piece['origin'])
            piece['at'] = tuple(_to_time(piece['target'], time) for time in piece['source'])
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
            if adjusted:
                if crossed and not piece['whole']:
                    review = 'word_crosses_generated_cut'
                elif lo or hi != len(cue.text):
                    review = '剪口截断了整句，请核对保留的字词'
            elif not piece['whole']:
                review = ('剪口仅保留了部分发音，需听原声确认' if crossed else
                          'generated_edit_cut_requires_manual_text_review:' + reason)
            previous = receipts.get(cue.id) or {}
            _remember(project, item, cue, adjusted, alignment if adjusted else reason, review, clock_delta=piece['moved'])
            if not words and piece['whole'] and previous.get('words') and previous.get('text') != cue.text:
                # These measurements belong to the earlier spelling. Keep the
                # observation on its new clock, without labelling the edit as
                # measured or letting an invalid source pass the word reader.
                observed = copy.deepcopy(previous['words'])
                source_clock = _source_clock(piece['origin'])
                _retime(observed, lambda time: _to_time(target, source_clock(time)))
                previous_alignment = previous.get('word_alignment', reason)
                receipts[item.id].update(text=previous['text'], words=observed, word_alignment=previous_alignment,
                                         word_base_words=copy.deepcopy(observed), word_base_alignment=previous_alignment)
            if not adjusted and not piece['whole']:
                receipts[item.id].pop(CLOCK, None)
            origin, clock = clip_names(before, piece['origin']), _source_clock(piece['origin'])
            _hang_on(receipts[item.id], origin, target.id)
            if adjusted:
                starts = basis and [dict(start, **{key: _to_time(target, start[key]) for key in ('start_ms', 'end_ms') if key in start})
                                    for start in starts_on(clock, basis[1], basis[0])]
                bind_part(project, basis and (basis[0], starts), item, lo, 0, piece['source'], crossed,
                          on=target.id, cut_from=origin)
            elif basis:
                receipts[item.id].pop('link_follow', None)
                if link := basis[0] and dict(basis[0]):
                    its = {link['clip_id'], link.get('instance_id')}
                    if not its.isdisjoint(origin) and its.isdisjoint(clip_names(after, target)):
                        link['instance_id'] = target.id     # cut from none of the clips that played it before
                    if kept:
                        link['timeline_interval'] = None
                    receipts[item.id]['link_follow'] = link
            if item.id == cue.id and item.text == cue.text:
                # The word override of a replaced spelling outranks the receipt: it moves too.
                override = project.studio_state.get('term_word_overrides', {}).get(cue.id)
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
    return dict(entry, parts=list(shown), shown=shown, **({'typed': True} if typed else {})), left_out


def _frozen_offsets(project, before, after, locked=(), protected=()):
    """Check holds before touching receipts. A still has no inverse source clock.

    Follow a unique, same-length hold by its local time. A cut through the
    caption or a missing/ambiguous hold cannot safely produce a source stash.
    """
    holds = [s for s in before.segments if s.source_in_ms == s.source_out_ms and s.duration_ms]
    if not holds:
        return {}
    if not independent_captions(project) and project.cues:
        raise CaptionPathMismatch('定格片段上的旧版字幕仍使用来源时间，请先转为独立字幕再重剪。')
    unchanged = before.source_path == after.source_path and before.segments == after.segments
    blocked = set(locked) | set(project.studio_state.get(DISABLED_KEY, ()))

    def key(sequence, clip):
        return _source_of(sequence, clip), clip.source_in_ms, clip.duration_ms

    targets = {}
    for segment in after.segments:
        if segment.source_in_ms == segment.source_out_ms and segment.duration_ms:
            targets.setdefault(key(after, segment), []).append(segment)
    # Match both ways. One destination can name two old clips in its
    # lineage; accepting those independently would stack both sets of words.
    origins = {}
    for hold in holds:
        origins.setdefault(key(before, hold), []).append(hold)
    moves = {}
    for signature, old in origins.items():
        candidates = targets.get(signature, ())
        for origin in old:
            matches = [s for s in candidates if origin.id in clip_names(after, s)] or candidates
            if len(matches) == 1:
                target, = matches
                owners = [s for s in old if s.id in clip_names(after, target)] or old
                if len(owners) == 1 and owners[0] is origin:
                    moves[id(origin)] = target.timeline_in_ms - origin.timeline_in_ms
    offsets = {}
    for cue in project.cues:
        words, _ = _words(project, cue)
        start = min([cue.start_ms] + [word['start_ms'] for word in words])
        end = max([cue.end_ms] + [word['end_ms'] for word in words])
        touched = [s for s in holds if start < s.timeline_out_ms and s.timeline_in_ms < end]
        if not touched:
            continue
        if unchanged or cue.speaker_id in blocked or cue.id in protected:
            offsets[cue.id] = 0
            continue
        origin = touched[0]
        if (len(touched) == 1 and id(origin) in moves
                and origin.timeline_in_ms <= start and end <= origin.timeline_out_ms):
            offsets[cue.id] = moves[id(origin)]
            continue
        raise CaptionPathMismatch(f'定格片段上的字幕 {cue.id} 无法唯一定位，已停止重剪并保留原稿。')
    return offsets


def _move_frozen_cue(project, cue, delta):
    if not delta:
        return cue
    moved = copy.deepcopy(cue)
    shift_caption(project, moved, delta)
    return moved


def remap_captions_to_sequence(project, before, after, *, locked=(), originals=None, protected=()):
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
    locked, protected = frozenset(locked), frozenset(protected)
    frozen = _frozen_offsets(project, before, after, locked, protected)
    ensure_independent_captions(project)
    skipped = caption_ripple_skipped(project, locked)
    before = _without_seams(before)
    targets = sorted(after.segments, key=lambda s: (s.timeline_in_ms, s.id))
    project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
    output, dropped = [], []
    for cue in project.cues:
        if cue.speaker_id in skipped or cue.id in protected or cue.id in frozen:
            output.append(_move_frozen_cue(project, cue, frozen.get(cue.id)))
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
    from .hand_typed import KEY as TYPED, is_typed
    from .link_timing import following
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
        if 'shown' not in entry and is_typed(project.studio_state.get(TYPED), cue['id']):
            entry['typed'] = True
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
        link = following(receipt, cue['start_ms'], cue['end_ms'])
        cue['start_ms'], cue['end_ms'] = interval
        _retime(entry.get('override', {}).get('words'), lambda time: time + delta)
        if receipt:
            _retime(receipt.get('words'), lambda time: time + delta)
            receipt.update(word_base_interval=interval, word_clock_offset_ms=0,
                           word_base_words=copy.deepcopy(receipt.get('words', [])))
            if CLOCK in receipt:
                receipt[CLOCK] = int(receipt[CLOCK]) + delta
            follow_in_recording(receipt, link, interval)
    return entries


def note_followed_pieces(project):
    """A caption that follows its clip is timed by that clip after a cut has placed it. Note where that is with the
    captions put aside: the next cut tells from it whether a person moved the piece."""
    from .link_timing import following, shown_source
    entries = (project.studio_state.get(STASH_KEY) or {}).get('entries') or ()
    receipts, live = project.studio_state[KEY]['instances'], {cue.id: cue for cue in project.cues} if entries else {}
    for entry in entries:
        for part, row in entry.get('shown', {}).items():
            cue = live.get(part)
            link = cue and following(receipts.get(part), cue.start_ms, cue.end_ms)
            if link and (source := shown_source(project, link)):
                row.update(source=source, at=[cue.start_ms, cue.end_ms])


def take_back_review_mark(project, cue_id, entry):
    """Undo the review mark a cut set on a caption, unless a person has changed it since."""
    from .studio_edit_sequence import source_cue_id_of
    statuses, key = project.studio_state.get('cue_statuses', {}), source_cue_id_of(cue_id)
    if 'status_before' in entry and statuses.get(key) == 'issue':
        statuses[key] = entry['status_before']
        if statuses[key] is None:
            del statuses[key]


def restore_generated_edit_captions(project, media_path, returned=None, *, clip=()):
    """Put stashed captions back on the full recording (project time = source time), exactly as they were.

    Returns how many; ``returned`` receives each new caption with the id it was stashed under.
    ``clip``: the names of the clip that plays the recording now.
    """
    from ..projects.studio_project import StudioCue, _normalized_media_source
    from .hand_typed import mark
    from .link_timing import follow_again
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
            receipt = receipts[cue.id] = entry['receipt']
            follow_again(project, entry['cue'], receipt)
            if clip:
                names, link = entry['anchor'].get('clips') or (), receipt.get('link_follow') or {}
                _hang_on(receipt, names, clip[0])
                if link.get('clip_id') in names and link['clip_id'] not in clip:
                    link['instance_id'] = clip[0]
        else:
            receipts.pop(cue.id, None)
        if entry.get('override'):
            state.setdefault('term_word_overrides', {})[cue.id] = entry['override']
        else:
            state.get('term_word_overrides', {}).pop(cue.id, None)
        mark(state, cue, entry.get('typed'))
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
