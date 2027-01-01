"""Studio adapter for one-to-many re-cuts. Operates only on the command's private draft.

The ordinary cut reconciler knows how to stitch different *parts* of a sentence.
Two complete uses instead own independent translations and edits. Keep them out
of the piece reconciler, preserving absent uses in the existing receipt directory.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict, replace
from uuid import uuid4

from ..projects.studio_project import StudioCue
from . import retime_clock
from .caption_translation_splice import stored_translations
from .semantic_provenance import SemanticCue, SemanticTimeline, SourceEvidence, SourceIndex, SourceSpan, Use, Word
from .studio_caption_timeline import CLOCK, DISABLED_KEY, KEY, STASH_KEY, _without_seams
from .studio_edit_sequence import TemporalIntervalIndex

USE = 'semantic_use'
HIDDEN = 'semantic_copies'
HOME = 'recording'
# Records tied to the sentence id, including manual decisions made before a cut.
BANKS = ('manual_caption_text', 'review_confirmations', 'cue_statuses', 'glossary_proofread_decisions',
         'term_word_overrides')


def candidate_keys(candidates):
    """A regenerated clip gets a new id. Its accepted bin item keeps the use stable across reorder."""
    seen = Counter()
    keys = []
    for item in candidates:
        seen[item.id] += 1
        keys.append(f'candidate:{seen[item.id]}:{item.id}')
    return tuple(keys)


def same_uses(project, keys):
    from ..projects.document_read import read_value

    timeline = read_value(project, 'studio_state', KEY, {}) or {}
    prior = timeline.get('semantic_order')
    return not prior or list(keys) == prior


def _associated(state, identity):
    rows = {key: deepcopy(state[key][identity]) for key in BANKS if identity in (state.get(key) or {})}
    reviews = (state.get('glossary_proofread_review') or {}).get('rows') or {}
    if identity in reviews:
        rows['review'] = deepcopy(reviews[identity])
    return rows


def _install(state, identity, rows):
    for key in BANKS:
        if key in rows:
            state.setdefault(key, {})[identity] = deepcopy(rows[key])
    if 'review' in rows:
        state.setdefault('glossary_proofread_review', {'version': 1, 'rows': {}})['rows'][identity] = deepcopy(rows['review'])


def _remove(state, identity):
    state[KEY]['instances'].pop(identity, None)
    for key in BANKS:
        if key in state and identity in state[key]:
            state[key].pop(identity)
            if not state[key]:
                state.pop(key)
    (state.get('glossary_proofread_review') or {}).get('rows', {}).pop(identity, None)


def copy_annotations(state, cue_id, clone_id, clip_id, *, snapshot=None):
    """Clone author confirmations alongside the normal clipboard payload, never by equal text."""
    rows = snapshot if snapshot is not None else _associated(state, cue_id)
    _install(state, clone_id, {k: v for k, v in rows.items() if k not in ('manual_caption_text', 'term_word_overrides')})
    receipt = state[KEY]['instances'].get(clone_id)
    if receipt is not None and cue_id != clone_id:
        prior = receipt.pop(USE, None) or {}
        if clip_id and not receipt.get('link_follow'):
            receipt[USE] = dict(root=prior.get('root', cue_id), slot='copy:' + clip_id,
                                master=prior.get('master', HOME))


def _rename(packet):
    from .caption_copy_command import _remap

    result = deepcopy(packet)
    old = packet['cue']['id']
    new = f'{old}-part-{uuid4().hex[:12]}'
    result['cue']['id'] = new
    result['translation'] = _remap(result['translation'], {old: new})
    retime_clock.translate(result['receipt'], 0, copy_ids=(old, new))
    return result


class _ToSource:
    """Translate editorial keyframes with the same guarded fractional ticks as clip_speed."""
    def __init__(self, index, receipt, span, cue):
        self.index, self.receipt = index, receipt
        self.owner = index.placement(cue.start_ms, cue.end_ms)
        current = index.displayed_span(cue)
        self.shift = span.start_ms - current.start_ms if current else 0
        self.new = {}

    def map(self, key, ms, owner, minimum=0):
        value = retime_clock.exact(self.receipt, key, ms, owner)
        placed = self.owner
        if placed is None or not placed.start_ms <= value <= placed.end_ms:
            placed = self.index.at_edge(value, end=key.endswith('.end'))
        if placed is None:
            raise ValueError('字幕的逐字时间或动画位于素材空隙，请先检查剪口')
        tick = self.index._at(placed, value) + self.shift
        visible = max(minimum, round(tick))
        retime_clock.record(self.new, key, visible, tick, owner)
        return visible


def _capture(cue, span, index, state, translation):
    from .clip_speed import _retime_caption_motion, _retime_karaoke

    receipt = deepcopy(index.receipts.get(cue.id) or {})
    receipt.pop(USE, None)
    associated = _associated(state, cue.id)
    # Evidence and display handles have different owners. Keep a local lead,
    # tail or shift in source units, without rebinding the recording to it.
    current = index.displayed_span(cue)
    display = current if current and current.intersection(span) else span
    clock = _ToSource(index, receipt, display, cue)
    row = deepcopy(cue)
    _retime_karaoke(row, clock, display.start_ms, display.end_ms)
    _retime_caption_motion(row, clock, display.start_ms, display.end_ms)
    row.start_ms, row.end_ms = display.start_ms, display.end_ms
    # Do not re-align a hand correction by spelling. Carry the observations, including opaque annotations.
    for group, words in (('word', receipt.get('words')), ('term', associated.get('term_word_overrides', {}).get('words'))):
        for i, word in enumerate(words or ()):
            owner = retime_clock.word_owner([cue.id, cue.text], word)
            for edge in ('start', 'end'):
                key = edge + '_ms'
                # Receipt words already include the rigid display offset. Only the fractional
                # remainder guard (retime_clock.exact) uses word_clock_offset_ms.
                value = word[key]
                word[key] = clock.map(f'{group}.{i}.{edge}', value, owner)
    if receipt.get('words'):
        receipt['word_base_words'] = deepcopy(receipt['words'])
    receipt.update(word_base_interval=[row.start_ms, row.end_ms], word_clock_offset_ms=0,
                   source_start_ms=span.start_ms, source_end_ms=span.end_ms,
                   source_cue_id=receipt.get('source_cue_id') or cue.id, source_path=span.path,
                   asset_id=span.media_id)
    if clock.new:
        receipt[retime_clock.REMAINDERS] = clock.new
    else:
        receipt.pop(retime_clock.REMAINDERS, None)
    if CLOCK in receipt:
        receipt[CLOCK] += display.start_ms - cue.start_ms
    return dict(cue=asdict(row), span=asdict(span), receipt=receipt, associated=associated,
                translation=deepcopy(translation))


def _caption(root, packet):
    row, receipt = packet['cue'], packet['receipt']
    words = tuple(Word(w.get('text', ''), w['start_ms'], w['end_ms'], w.get('evidence_ref', ''))
                  for w in receipt.get('words') or ())
    evidence = SourceEvidence(root, SourceSpan(**packet['span']), row['speaker_id'], words,
                              tuple(row.get('evidence_refs') or ()))
    return SemanticCue(evidence, row['text'], (packet.get('translation') or {}).get('text'),
                       speaker=row['speaker_id'], style=row['style_id'],
                       confirmed='manual_caption_text' in packet['associated'])


def _materialize(state, packet, projection, mapping, reference):
    """Make a detached instance from a source packet. Generated clips play at 1x."""
    data = deepcopy(packet)
    receipt, rows = data['receipt'], data['associated']
    cue = StudioCue(**data['cue'])
    delta = mapping.start_ms - mapping.source.start_ms
    if projection.review:
        cue.start_ms, cue.end_ms = round(projection.start_ms), round(projection.end_ms)
    else:
        cue.start_ms = round(mapping.project_at(max(mapping.source.start_ms, cue.start_ms)))
        cue.end_ms = round(mapping.project_at(min(mapping.source.end_ms, cue.end_ms)))
    if cue.start_ms >= cue.end_ms:
        raise ValueError('字幕短于当前剪辑的可用时钟，已保留原稿')
    if projection.review:
        receipt['needs_review'] = ('剪口切进了词，请对照原声' if projection.review == 'word_cut'
                                   else '剪口截断了整句，请核对保留部分')
        rows['cue_statuses'] = 'issue'
        # A partial clip must not claim that words outside it were heard. Keep the full
        # observations in the source packet until an uncut use comes back.
        receipt.update(words=[], word_base_words=[], word_alignment='semantic_cut')
        rows.pop('term_word_overrides', None)
        receipt.pop(CLOCK, None)
    else:
        for bank in (receipt.get('words'), receipt.get('word_base_words'),
                     rows.get('term_word_overrides', {}).get('words')):
            for word in bank or ():
                word['start_ms'] += delta
                word['end_ms'] += delta
        if CLOCK in receipt:
            receipt[CLOCK] += delta
        retime_clock.translate(receipt, delta)
    receipt['word_base_interval'] = [cue.start_ms, cue.end_ms]
    if reference:
        receipt[USE] = reference
    state[KEY]['instances'][cue.id] = receipt
    _install(state, cue.id, rows)
    return cue


def _by_media(placements):
    grouped = defaultdict(list)
    for mapping in placements:
        span = mapping.source
        grouped[span.media_id].append((span.start_ms, span.end_ms, mapping))
    return {key: TemporalIntervalIndex(rows) for key, rows in grouped.items()}


def _touching(index, span):
    items = index.get(span.media_id)
    return sorted(items.query(span.start_ms, span.end_ms), key=lambda m: m.start_ms) if items else []


def _root(cue, receipts):
    return ((receipts.get(cue.id) or {}).get(USE) or {}).get('root', cue.id)


def _group(families, root, master):
    family = families.setdefault(root, dict(master=master, uses={}))
    return family['uses']


def _assign(family, hits):
    """Match by named use before choosing any default. Never infer identity from identical text."""
    slots, master = family['uses'], family['master']
    original = slots.get(master)
    reserved = {m.instance_id for m in hits} & slots.keys()
    for mapping in hits:
        key = mapping.instance_id
        if key not in slots:
            if original is not None and master not in reserved:
                key = master
                reserved.add(key)
            elif original is not None:
                slots[key] = _rename(original)
            else:
                # An explicitly deleted sentence has no default to duplicate.
                # Never make another use's private edit the new original.
                continue
        yield mapping, key, slots[key]


def _restore_families(project, families, mappings, returning, locked, raw, by_id):
    from .semantic_provenance import project_cue

    state = project.studio_state
    hidden, missing = {}, []
    primaries = {root: family['uses'].get(family['master']) or next(iter(family['uses'].values()))
                 for root, family in families.items() if family['uses']}
    timeline = SemanticTimeline(_caption(root, packet) for root, packet in primaries.items())
    placements = {mapping.instance_id: mapping for mapping in mappings}
    uses = defaultdict(list)
    for projected in timeline.project_all(Use(m) for m in mappings):
        uses[projected.cue.evidence.cue_id].append(projected)
    occupied = {cue.id for cue in project.cues}
    deleted = defaultdict(set)
    for identity, receipt in state[KEY]['instances'].items():
        ref = receipt.get(USE) or {}
        if identity not in occupied and ref.get('root') in families:
            # A subtitle-only deletion leaves its receipt. A media deletion
            # instead supplies its complete packet to the shelf for restoration.
            deleted[ref['root']].add(ref['slot'])
    for root, packet in primaries.items():
        family = families[root]
        slots = family['uses']
        hits, planned = [], {}
        for item in uses[root]:
            # A joined razor keeps timing continuous. The clip owning the first
            # retained instant still determines which independently edited use it is.
            owner = raw.at_edge(item.start_ms)
            identity = by_id[owner.instance_id] if owner else item.instance_id
            if identity in deleted[root] and identity not in slots:
                continue
            hits.append(replace(placements[item.instance_id], instance_id=identity))
            planned[identity] = replace(item, instance_id=identity)
        if not hits:
            missing.append(packet)
        if len(hits) > 1 and family['master'] == HOME and HOME in slots:
            first = next((m.instance_id for m in hits if not planned[m.instance_id].review
                          and m.instance_id not in slots), None)
            if first:
                family['master'] = first
                slots[first] = slots.pop(HOME)
        # A drag-copy has a unique clip id, but no bin item yet. Bind it once in the
        # order actually shown. Future cuts use that explicit key even after a reorder.
        unbound = [k for k in slots if k.startswith('copy:')]
        if len(hits) > 1:
            for placement in hits:
                if placement.instance_id not in slots and unbound:
                    slots[placement.instance_id] = slots.pop(unbound.pop(0))
        if any(info['cue']['speaker_id'] in locked for info in slots.values()):
            hidden[root] = family
            continue
        active = set()
        for mapping, slot, version in _assign(family, hits):
            item = (planned[mapping.instance_id] if version is packet else
                    project_cue(mapping, _caption(root, version)))
            if item is None:
                continue
            tag = None
            if len(slots) > 1 or len(hits) > 1 or item.review or family['master'] != HOME:
                tag = dict(root=root, master=family['master'], slot=slot, partial=bool(item.review))
            cue = _materialize(state, version, item, mapping, tag)
            if cue.id in occupied:
                raise ValueError('同一字幕实例不能占用两个位置，已保留原稿')
            occupied.add(cue.id)
            project.cues.append(cue)
            returning[cue.id] = version['translation']
            if not item.review:
                active.add(slot)
        absent = {key: version for key, version in slots.items() if key not in active}
        if absent:
            hidden[root] = dict(master=family['master'], uses=absent)
    if hidden:
        state[KEY][HIDDEN] = hidden
    else:
        state[KEY].pop(HIDDEN, None)
    project.cues.sort(key=lambda c: (c.start_ms, c.end_ms, c.id))
    return missing


def _restore_edited_pieces(draft, entries, before, families, blocked):
    """Ask the existing word/character reconciler to apply edits to the original exactly once.

    This private subset is needed only when a sentence previously cut into pieces
    is now requested whole in more than one clip.
    """
    from copy import copy
    from .generated_cut_captions import carry_captions_through_cut
    from .studio_edit_sequence import identity_sequence

    selected = {part for entry in entries for part in entry.get('parts', ())}
    folded = copy(draft)
    folded.studio_state = deepcopy(draft.studio_state)
    folded.studio_state[STASH_KEY]['entries'] = deepcopy(entries)
    folded.cues = [deepcopy(c) for c in draft.cues if c.id in selected]
    folded.generation_metadata = dict(draft.generation_metadata)
    folded.speakers = deepcopy(draft.speakers)
    full = identity_sequence(draft.media)
    _, _, translations = carry_captions_through_cut(folded, before, full, locked=blocked, whole_recording=True)
    records = stored_translations(draft, [c for c in draft.cues if c.id in selected])
    records.update(translations)
    index = SourceIndex(folded, sequence=full)
    restored, expected = set(), {e['cue']['id'] for e in entries}
    for cue in folded.cues:
        if cue.id not in expected or not (span := index.displayed_span(cue)):
            raise ValueError('字幕在剪口处拆分或合并，无法唯一还原，请先检查')
        _group(families, cue.id, HOME)[HOME] = _capture(cue, span, index, folded.studio_state, records.get(cue.id))
        restored.add(cue.id)
    if restored != expected:
        raise ValueError('无法安全还原手改片段，已保留原稿')
    draft.cues = [c for c in draft.cues if c.id not in selected]
    for key in selected:
        _remove(draft.studio_state, key)


def _recover_waiting(project, families, target_index, before_index, blocked, singles, before):
    """An unplayed sentence can first be duplicated on the second or a later cut."""
    stash = project.studio_state.get(STASH_KEY)
    if not stash:
        return
    waiting, to_rejoin = [], []
    for entry in stash['entries']:
        anchor, cue = entry.get('anchor') or {}, entry['cue']
        path = anchor.get('source_path') or ''
        key = anchor.get('asset_id') or before_index.asset(path)
        if (not key or cue['id'] in singles or cue['speaker_id'] in blocked
                or entry.get('stayed') or anchor.get('clips')
                or cue['start_ms'] >= cue['end_ms']):
            waiting.append(entry)
            continue
        span = SourceSpan(key, cue['start_ms'], cue['end_ms'], path)
        hits = _touching(target_index, span)
        if len(hits) < 2 or not any(span.intersection(m.source) == span for m in hits):
            waiting.append(entry)
            continue
        if entry.get('parts') or entry.get('text_edits'):
            if singles.intersection(entry.get('parts', ())) or any(
                    c.speaker_id in blocked and c.id in entry.get('parts', ()) for c in project.cues):
                raise ValueError('重复使用的句子有锁定片段，无法安全重剪')
            to_rejoin.append(entry)
            continue
        associated = _associated(project.studio_state, cue['id'])
        if entry.get('typed'):
            associated['manual_caption_text'] = cue['text']
        if entry.get('override'):
            associated['term_word_overrides'] = entry['override']
        _group(families, cue['id'], HOME)[HOME] = dict(
            cue=cue, receipt=entry.get('receipt') or {}, span=asdict(span),
            associated=associated, translation=entry.get('translation'))
    if to_rejoin:
        _restore_edited_pieces(project, to_rejoin, before, families, blocked)
    stash['entries'] = waiting


def _take_live(project, index, target_index, families, blocked, singles, repeated):
    state = project.studio_state
    receipts = state[KEY]['instances']
    tagged = {_root(c, receipts) for c in project.cues if (receipts.get(c.id) or {}).get(USE)}
    immovable = {_root(c, receipts) for c in project.cues if c.id in singles or c.speaker_id in blocked}
    if immovable.intersection(tagged | families.keys()):
        raise ValueError('重复片段中的字幕已锁定或关闭跟随，请先核对后再重剪')
    held = {part for entry in (state.get(STASH_KEY) or {}).get('entries', ()) for part in entry.get('parts', ())}
    take = []
    for cue in project.cues:
        receipt = receipts.get(cue.id) or {}
        ref, root = receipt.get(USE) or {}, _root(cue, receipts)
        if root in immovable or cue.id in held or receipt.get('link_follow'):
            continue
        if ref.get('partial') and ref['slot'] in (families.get(root) or {}).get('uses', {}):
            span = SourceSpan(**families[root]['uses'][ref['slot']]['span'])
        else:
            span = index.span_for(cue)
        if not span:
            if ref:
                raise ValueError('重复使用的字幕失去了原片对应关系，请先核对剪口')
            continue
        use = index.placement(cue.start_ms, cue.end_ms)
        changed_rate = (span.duration_ms != cue.end_ms - cue.start_ms or
                        bool(receipt.get('word_clock_offset_ms') and span != index.displayed_span(cue)) or
                        use is not None and use.source.duration_ms != use.duration_ms)
        if root not in tagged and root not in families:
            if not repeated and not changed_rate:
                continue
            hits = _touching(target_index, span)
            whole = sum(span.intersection(m.source) == span for m in hits)
            if (not whole or len(hits) < 2) and not changed_rate:
                continue
        take.append((cue, span, root, ref))
    records = stored_translations(project, [cue for cue, *_ in take]) if take else {}
    removed = set()
    # Apply multiple edits to the same original from right to left, so character
    # positions always identify the original, even if the replacement is longer.
    take.sort(key=lambda item: (item[3].get('slice') or [0])[0], reverse=True)
    for cue, span, root, ref in take:
        slots = _group(families, root, ref.get('master', HOME))
        slot = ref.get('slot', HOME)
        if ref.get('partial') and slot in slots:
            # The card showed the whole line for review. A change of wording on it belongs
            # to that use, but clipped display edges are not new source measurements.
            prior = slots[slot]
            piece = ref.get('slice')
            if piece:
                a, b, spelling = piece
                if cue.text != spelling:
                    old = prior['cue']['text']
                    if old[a:b] != spelling:
                        raise ValueError('手改片段与保留的原句不一致，请先核对')
                    prior['cue']['text'] = old[:a] + cue.text + old[b:]
                    prior['associated']['manual_caption_text'] = prior['cue']['text']
            else:
                row = asdict(cue)
                for name in ('start_ms', 'end_ms', 'id'):
                    row[name] = prior['cue'][name]
                prior['cue'] = row
            if cue.id in records:
                prior['translation'] = records[cue.id]
            notes = _associated(state, cue.id)
            if piece:
                notes.pop('manual_caption_text', None)
                notes.pop('term_word_overrides', None)
            if notes.get('cue_statuses') == 'issue':
                notes.pop('cue_statuses')
            prior['associated'].update(notes)
        else:
            if slot in slots:
                raise ValueError('字幕实例归属冲突，请先检查保留的片段')
            slots[slot] = _capture(cue, span, index, state, records.get(cue.id))
        removed.add(cue.id)
        _remove(state, cue.id)
    project.cues = [cue for cue in project.cues if cue.id not in removed]


def carry_through_edit(project, before, after, *, locked=(), whole_recording=False, keys=(), source_project=None):
    from .generated_cut_captions import carry_captions_through_cut

    state = project.studio_state
    clock_changed = any(s.source_duration_ms and s.duration_ms != s.source_duration_ms for s in before.segments)
    keys = keys or (HOME,)
    by_id = {segment.id: key for segment, key in zip(after.segments, keys)}
    continuous = _without_seams(after)
    destinations = SourceIndex(project, sequence=continuous)
    targets = tuple(replace(m, instance_id=by_id[m.instance_id]) for m in destinations.placements)
    target_index = _by_media(targets)
    repeated = any(len(_touching(target_index, m.source)) > 1 for m in targets)
    directory = state.setdefault(KEY, {'version': 1, 'instances': {}})
    if project.generation_metadata.get('timeline_recognition'):
        directory['semantic_task_projection'] = True
    families = directory.get(HIDDEN) or {}
    _combine(families, (state.get(STASH_KEY) or {}).pop(HIDDEN, {}))
    had_copies = bool(families) or any(r.get(USE) for r in directory['instances'].values())
    moved = any(r.get('word_clock_offset_ms') and r.get('source_end_ms') for r in directory['instances'].values())
    if repeated or had_copies or clock_changed or moved:
        if len(targets) != len(continuous.segments):
            raise ValueError('剪辑中的片段缺少唯一的素材来源，已保留原稿')
        original = SourceIndex(project, sequence=before)
        if source_project is not None and clock_changed:
            original._clocks = SourceIndex(source_project)._clocks
        blocked = set(locked) | (set() if whole_recording else set(state.get(DISABLED_KEY, ())))
        singles = set(state.get('locked_cue_ids', ()))
        _take_live(project, original, target_index, families, blocked, singles, repeated)
        if repeated:
            _recover_waiting(project, families, target_index, original, blocked, singles, before)
        if repeated or had_copies:
            directory['semantic_order'] = list(keys)
    # A razor with no gap in source or project time does not cut a word in two.
    skipped, dropped, returning = carry_captions_through_cut(
        project, before, continuous, locked=locked, whole_recording=whole_recording)
    if families:
        dropped.extend(_restore_families(project, families, targets, returning, blocked,
                                         SourceIndex(project, sequence=after), by_id))
    return skipped, dropped, returning


def with_source_captions(project, selection, page=None, locked=(), *, copying=False):
    """Carry recognized V1 sentences, preserving explicit detach, track locks and independent titles."""
    from ..projects.document_read import read_records_only, read_value, root_of
    from .studio_caption_timeline import locked_caption_speakers

    if (selection.alone or not selection.video_ids or selection.subtitle_layer != 'original'
            or read_value(project, 'studio_state', 'link_imports')):
        return selection
    index = SourceIndex(project)
    clips = [c for c in index.placements if c.instance_id in selection.video_ids]
    if not clips:
        return selection
    excluded = locked_caption_speakers(project, page, locked) | set(read_value(project, 'studio_state', DISABLED_KEY, ()))
    singles = set(read_value(project, 'studio_state', 'locked_cue_ids', ()))
    from .caption_locks import translation_links
    # Legacy independent captions are not linked by time alone. In particular an
    # explicit selection of unrelated title cards must not drag all ASR rows.
    authored = [read_value(project, 'studio_state', name, {}) or {} for name in
                ('manual_caption_text', 'review_confirmations', 'glossary_proofread_decisions')]
    root = root_of(project)
    translations = read_value(project, 'generation_metadata', 'translations', {}) if root is None else {}
    records = (read_value(project, 'generation_metadata', 'translation_records', {}) or {}).get('records', {}) if root is None else {}
    if root is not None:
        candidates = (row for clip in clips for row in root.tree.query_range(clip.start_ms, clip.end_ms))
    else:
        candidates = read_records_only(project)
    selected = set()
    for row in candidates:
        if row.speaker_id in excluded or row.id in singles:
            continue
        proof = index.receipts.get(row.id) or {}
        if proof.get('link_follow') or proof.get('parentRef'):
            continue
        # Hand-placed titles have no such association. A matching timestamp alone is insufficient.
        if not (proof.get(USE) or proof.get('source_spans') or proof.get('source_cue_id')
                and (proof.get('evidence_refs') or proof.get('words') or getattr(row, 'evidence_refs', None))):
            continue
        if not (copying or proof.get(USE) or proof.get('source_spans') or
                any(row.id in bank for bank in authored) or row.id in (translations or {}) or row.id in records or
                root is not None and (root.translation_at(row.id) or root.translation_at(row.id, record=True))):
            continue
        owner = index.placement(row.start_ms, row.end_ms)
        span = index.span_for(row)
        if (owner and owner.instance_id in selection.video_ids and span and
                span.intersection(owner.source) == span):
            selected.add(row.id)
    if 'translation' in excluded:
        selected -= translation_links(project, selected)
    return replace(selection, cue_ids=selection.cue_ids | selected) if selected else selection


def removed_uses(project, *, ids=None, ranges=(), locked=()):
    """Capture the removed uses before ripple changes their clocks, querying only affected rows.

    This extra shelf is for authored speech removed *with its media*. A standalone
    deletion in the subtitle editor continues to mean that the sentence was deleted.
    """
    from ..projects.document_read import read_fields, read_records_only, read_selected, root_of

    root = root_of(project)
    if ids is not None:
        if not ids:
            return {}
        candidates = read_selected(project, ids)
    elif ranges:
        hits = set()
        for a, b in ranges:
            rows = root.tree.query_range(a, b) if root is not None else read_records_only(project)
            hits.update(c.id for c in rows if a < c.end_ms and c.start_ms < b)
        if not hits:
            return {}
        candidates = read_selected(project, hits)
    else:
        return {}
    index = SourceIndex(project)
    state = read_fields(project, 'studio_state')
    blocked = set(locked) | set(state.get(DISABLED_KEY, ())) | set(state.get('subtitle_track_locks', ()))
    singles = set(state.get('locked_cue_ids', ()))
    held = {part for entry in (state.get(STASH_KEY) or {}).get('entries', ()) for part in entry.get('parts', ())}
    selected = []
    for cue in candidates:
        note = index.receipts.get(cue.id) or {}
        if cue.id in singles or cue.speaker_id in blocked or cue.id in held or note.get('link_follow'):
            continue
        ref = note.get(USE) or {}
        if ref.get('partial'):
            continue
        if not ref and not (note.get('source_cue_id') or note.get('source_spans')):
            continue
        if ranges and not ref and not any(a <= cue.start_ms and cue.end_ms <= b for a, b in ranges):
            # Ordinary captions stay with the existing word-aware ripple reconciler.
            continue
        span = index.span_for(cue)
        if span and index.placement(cue.start_ms, cue.end_ms):
            selected.append((cue, ref, span))
    if not selected:
        return {}
    if root is not None:
        records = {c.id: root.translation_at(c.id, record=True) for c, _, _ in selected}
        from ..subtitle_rules.subtitle_translation import _migrated_container
        for c, _, _ in selected:
            if not records[c.id] and (text := root.translation_at(c.id)):
                container, _ = _migrated_container({'translations': {c.id: text}}, [c])
                records[c.id] = container['records'][c.id]
    else:
        records = stored_translations(project, [c for c, _, _ in selected])
    result = {}
    for cue, ref, span in selected:
        if not (ref or records.get(cue.id) or any(cue.id in state.get(k, {}) for k in BANKS)):
            continue
        slots = _group(result, ref.get('root', cue.id), ref.get('master', HOME))
        slots[ref.get('slot', HOME)] = _capture(cue, span, index, state, records.get(cue.id))
    return result


def _combine(bank, incoming):
    for root, family in incoming.items():
        slots = _group(bank, root, family['master'])
        slots.update(family['uses'])


def put_away(state, packets):
    if packets:
        # A managed ripple publishes only its small non-caption state patch beside
        # the indexed caption revision. The next generated cut consumes the shelf.
        shelf = state.setdefault(STASH_KEY, {'version': 1, 'entries': []})
        _combine(shelf.setdefault(HIDDEN, {}), packets)


def trim_followers(project, draft, followers, clip):
    """A trimmed edge can leave a partial phrase. Keep one review card and the complete source packet."""
    affected = [c for c in draft.cues if c.id in followers and
                (c.start_ms < clip.timeline_in_ms or c.end_ms > clip.timeline_out_ms)]
    if not affected:
        return
    packets = removed_uses(project, ids={c.id for c in affected})
    state = draft.studio_state
    put_away(state, packets)
    gone = set()
    for cue in affected:
        note = state[KEY]['instances'][cue.id]
        ref = note.get(USE) or {}
        lo = max(cue.start_ms, clip.timeline_in_ms)
        hi = min(cue.end_ms, clip.timeline_out_ms)
        if lo >= hi:
            gone.add(cue.id)
            _remove(state, cue.id)
            continue
        cue.start_ms, cue.end_ms = lo, hi
        note[USE] = dict(root=ref.get('root', cue.id), slot=ref.get('slot', HOME),
                         master=ref.get('master', HOME), partial=True)
        note.update(needs_review='裁边截断了整句，请核对保留的发音', words=[], word_base_words=[],
                    word_alignment='semantic_cut', word_base_interval=[lo, hi], word_clock_offset_ms=0)
        note.pop(CLOCK, None)
        state.get('term_word_overrides', {}).pop(cue.id, None)
        state.setdefault('cue_statuses', {})[cue.id] = 'issue'
    if gone:
        draft.cues = [c for c in draft.cues if c.id not in gone]


def follows_task(project, *, restore=False):
    """Only an untouched, newly recognized montage has the old 'return to pre-ASR draft' action."""
    from ..projects.document_read import read_value

    info = read_value(project, 'generation_metadata', 'timeline_recognition')
    if not info:
        return True
    timeline = read_value(project, 'studio_state', KEY, {})
    if timeline.get('semantic_task_projection'):
        return True
    if any(read_value(project, 'studio_state', key) for key in BANKS):
        return True
    if not (info.get('fingerprint') and timeline.get('instances') is not None):
        # An older partial recognition record offers no manuscript to restore.
        return 'original_cues' not in info
    if not restore:
        return True
    from .caption_source_receipts import translation_stamp
    from ..projects.document_read import read_cues
    # A legacy receipt cannot prove that a paid translation is disposable.
    if timeline.get('translation_stamp', '') != translation_stamp(project):
        return True
    if 'source_archive' in timeline:
        original = timeline['source_archive']
        current = read_cues(project)
        authored = ('id', 'text', 'speaker_id', 'style_id', 'base_preset_id', 'effect_id',
                    'appearance_override', 'transform', 'start_ms', 'end_ms')
        if len(current) != len(original) or any(
                any(getattr(c, field) != row[field] for field in authored if field in row)
                for c, row in zip(current, original)):
            return True
    # A recut or a speed change already moved the active manuscript onto the new clock.
    from .studio_edit_sequence import sequence_of
    now, then = sequence_of(project).segments, (info.get('sequence') or {}).get('segments', [])
    return len(now) != len(then) or any(
        any(getattr(c, k) != old.get(k) for k in ('id', 'source_in_ms', 'source_out_ms', 'timeline_in_ms', 'timeline_out_ms'))
        for c, old in zip(now, then))


def mark_fragment(receipt, original, item, lo, hi):
    """Tie a ripple fragment to one use. Never let siblings masquerade as whole independent copies."""
    use = original.get(USE)
    if not use:
        return
    base = (use.get('slice') or [0])[0]
    receipt[USE] = dict(use, partial=True, slice=[base + lo, base + hi, item.text])


def take_cut_identity(state, snapshot, cue, live):
    """The first paste of a cut may reclaim its absent use. A second paste is a copy.

    Compare the captured content and paid record too, so pasting a stale clipboard
    cannot replace a version edited after the copy was made.
    """
    if snapshot is None or cue.id in live:
        return False
    shelf = state.get(STASH_KEY) or {}
    hidden = shelf.get(HIDDEN) or {}
    ref = (snapshot.receipts.get(cue.id) or {}).get(USE) or {}
    root, slot = ref.get('root', cue.id), ref.get('slot', HOME)
    uses = hidden.get(root, {}).get('uses', {})
    packet = uses.get(slot)
    if packet is None or packet.get('translation') != snapshot.translations.get(cue.id):
        return False
    saved = packet['cue']
    if any(saved.get(name) != getattr(cue, name) for name in (
            'id', 'text', 'speaker_id', 'style_id', 'appearance_override', 'evidence_refs')):
        return False
    del uses[slot]
    if not uses:
        del hidden[root]
    if not hidden:
        del shelf[HIDDEN]
        if not shelf.get('entries') and set(shelf) <= {'version', 'entries'}:
            state.pop(STASH_KEY, None)
    return True
