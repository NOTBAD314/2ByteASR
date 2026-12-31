"""The captions of one document revision: the opened archive and what has changed since.

The writer holds the document. What the editor keeps of it is this view: the rows of every caption
in a persistent tree, and beside the archive read at opening only the receipts, statuses and
translations that are different now. Undo and redo make a new view each, never a longer chain, and
the cost of one follows what it changes.

``flatten`` reads any managed root as such a view, whatever steps the editor added on top of it.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, replace
import marshal
import os
from types import MappingProxyType, SimpleNamespace

from .caption_interval_tree import CaptionTree
from .caption_revision import CaptionRevision, names_after
from .studio_edit_sequence import source_cue_id_of
from .studio_caption_timeline import KEY, _shift_term_override
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import RenderCueDTO

TERMS, STATUSES = 'term_word_overrides', 'cue_statuses'
TEXTS, RECORDS = 'translations', 'translation_records'
STATE_BANKS, META_BANKS = frozenset((KEY, TERMS, STATUSES)), frozenset((TEXTS, RECORDS))
_NOTHING = MappingProxyType({})
_PACK = lambda value: marshal.dumps(value, 2)


@dataclass(frozen=True)
class Facts:
    """What a view holds beside its rows and receipts."""
    state_keys: frozenset           # every entry of studio_state, the caption banks included
    statuses: object                # {caption: status, None: it has none}, where not as opened
    timeline_header: bytes          # caption_timeline without its receipts
    translations: object            # {caption: (text, record)}, where not as opened
    record_header: bytes | None     # translation_records without the records; None: there are none
    meta_banks: frozenset           # which of the translation banks exist
    epochs: tuple                   # manual_translation_epochs, plain and frozen
    parents: bool                   # a caption may be bound to another


def entry(start, receipt, override=None, *, cut=False):
    """A caption's receipt and word override as they stood while it began at ``start``.

    ``start`` None: the caption is gone, its receipt stays in the document. ``cut``: a later move
    counts from these words."""
    return marshal.dumps((start, receipt, cut, override))


class _Lookup:
    """A step made on a view reads the view at its present clock."""
    def __init__(self, view, part):
        from weakref import ref
        self._view, self._part = ref(view), part

    def get(self, key):
        return self._view().row_state(key)[self._part]


class CaptionView(CaptionRevision):
    """A disposable view sharing the opening archive, never a chain of edits.

    ``bands``: ``(opened start, offset)`` of the captions without an entry, for another process.
    ``entries``: ``{caption: entry(...)}`` or the root that knows it, for captions that changed."""

    def __init__(self, base, tree, bands, entries, facts):
        self.base, self.tree, self.bands, self.facts = base, tree, bands, facts
        self.native_receipts, self.native_statuses = MappingProxyType(entries), facts.statuses
        self.receipts, self.overrides = _Lookup(self, 0), _Lookup(self, 1)
        for name in ('light', 'evidence', 'translation_view', 'translation_bank', 'state_blobs',
                     'metadata_blobs', 'attachments'):
            setattr(self, name, getattr(base, name))
        self.state_keys, self.timeline_header = facts.state_keys, facts.timeline_header
        self.translation_header = self._record_header = facts.record_header
        self._translations_since, self._manual_epochs = (facts.translations, None), facts.epochs
        self._may_have_parents = facts.parents
        same = not facts.translations and facts.record_header == base.translation_header
        self._unchanged_banks = META_BANKS if same else frozenset()

    def _still_without_preset(self):
        """Prove absence from the opening data, never copy a winning preset.

        Like _restore, a view reads an untouched ID from the opening tree
        with only a time offset. Changed or born rows are in native_receipts.
        Removing or reordering rows cannot create a first nonempty preset.
        """
        from os import getenv
        if (not getattr(self, 'native_translate', None) or len(self.native_receipts) > 64
                or getenv('TWOBYTE_QUERY_EMPTY_PRESET', getenv('TWOBYTE_SUBTITLE_INDEX')) != '1'):
            return False
        known = vars(self.base).get('_finish_preset')
        if type(known) is not str or known:
            return False
        # Reject a notification whose sparse receipts do not cover its
        # boundary edits, even when the total count stayed unchanged.
        for field in ('native_modified', 'native_inserted', 'native_removed'):
            ids = getattr(self, field, None)
            if (type(ids) is not frozenset or len(ids) > len(self.native_receipts)
                    or any(key not in self.native_receipts for key in ids)):
                return False
        from ..projects.accepted_caption_order import _same_original_preset
        remaining = len(self.base.tree)
        for key in self.native_receipts:
            now = self.tree.get_by_id(key)
            opened = self.base.tree.get_by_id(key)
            if now is None:
                if opened is not None:
                    remaining -= 1
            elif not _same_original_preset(opened, now):
                return False
        return remaining == len(self.tree)

    def _carried(self, name, whole, step):
        # Only on demand. In particular an acknowledgement still supplies
        # its own explicit value, and a tie is always resolved in file order.
        if name == '_finish_preset' and name not in vars(self) and self._still_without_preset():
            vars(self)[name] = ''
        return super()._carried(name, whole, step)

    def with_statuses(self, held):
        """The caption statuses here; None where the project has no such entry at all."""
        if STATUSES not in self.state_keys:
            return None
        return {key: value for key, value in {**(held or {}), **self.native_statuses}.items() if value is not None}

    def __reduce__(self):
        entries, rows = {}, []
        for key in self.native_receipts:
            row = self.tree.get_by_id(key)
            entries[key] = entry(row.start_ms if row is not None else None, *self.row_state(key))
            if row is not None:
                rows.append(row.to_dict())
        order = self.tree.original_order
        facts = {name: getattr(self.facts, name) for name in Facts.__dataclass_fields__}
        facts.update(statuses=dict(facts['statuses']), translations=dict(facts['translations']))
        return _restore, (self.base, self.bands, entries, rows, facts, None if order is None else tuple(order))

    @property
    def wire_cues(self):
        # Only the legacy caption codec requests a full checkpoint of a
        # native root when exporting a compatibility child to another process.
        return marshal.dumps([r.to_dict() for r in self.tree], 4)

    @property
    def base_state(self):
        return marshal.dumps(self.field('studio_state', history=False), 4)

    def _opened_state(self):
        return self.field('studio_state', history=False)

    def _opened_translations(self):
        value = self.base._opened_translations()
        if value is not None and META_BANKS - self._unchanged_banks:
            self._translate(value)
        return value

    @property
    def base_metadata(self):
        known = vars(self).get('_metadata')
        if known is None:
            known = self.base.base_metadata
            if META_BANKS - self._unchanged_banks:
                value = marshal.loads(known)
                self._translate(value)
                known = _PACK(value)
            vars(self)['_metadata'] = known
        return known

    def _translate(self, value):
        texts, stored = value.pop(TEXTS, None) or {}, value.pop(RECORDS, None)
        records = stored['records'] if self.base.translation_header is not None else {}
        for key, (text, record) in self._translations_since[0].items():
            for bank, now in ((texts, text), (records, record)):
                if now is None:
                    bank.pop(key, None)
                else:
                    bank[key] = now
        if TEXTS in self.facts.meta_banks:
            value[TEXTS] = texts
        if self._record_header is not None:
            value[RECORDS] = {**marshal.loads(self._record_header), 'records': records}
        elif stored is not None and self.base.translation_header is None:
            value[RECORDS] = stored             # not a bank this version reads: kept as it is

    def row_state(self, identity):
        row, held = self.tree.get_by_id(identity), self.native_receipts.get(identity)
        if held is None:
            receipt, override = self.base.receipts.get(identity), self.base.overrides.get(identity)
            opened = self.base.tree.get_by_id(identity)
            start, cut = opened.start_ms if opened is not None else None, False
        elif isinstance(held, bytes):
            start, receipt, cut, override = marshal.loads(held)
        else:
            receipt, override = held.row_state(identity)
            opened = held.tree.get_by_id(identity)
            start, cut = opened.start_ms if opened is not None else None, False
        by = row.start_ms - start if row is not None and start is not None else 0
        if by and receipt is not None:
            receipt['display_interval'] = [row.start_ms, row.end_ms]
            if 'evidence_clock_offset_ms' in receipt:
                receipt['evidence_clock_offset_ms'] += by
            for word in receipt.get('words', ()):
                word['start_ms'] += by
                word['end_ms'] += by
            if cut:
                receipt['word_base_interval'] = list(receipt['display_interval'])
                receipt['word_base_words'] = [dict(w) for w in receipt['words']]
            else:
                receipt['word_clock_offset_ms'] = receipt.get('word_clock_offset_ms', 0) + by
        if by and override is not None:
            _shift_term_override(SimpleNamespace(studio_state={TERMS: {identity: override}}), identity, by)
        return receipt, override

    def field(self, name, **options):
        if name != 'studio_state':
            return super().field(name, **options)
        value = self.base.field(name, **options)
        timeline, overrides = value.pop(KEY, None) or {}, value.pop(TERMS, None) or {}
        receipts = timeline.get('instances') or {}
        for key in receipts.keys() | overrides.keys() | self.native_receipts.keys():
            if key not in self.native_receipts:
                opened, row = self.base.tree.get_by_id(key), self.tree.get_by_id(key)
                if opened is None or row is None or opened.start_ms == row.start_ms:
                    continue                    # as in the archive, a historical receipt included
            for bank, now in zip((receipts, overrides), self.row_state(key)):
                if now is None:
                    bank.pop(key, None)
                else:
                    bank[key] = now
        if KEY in self.state_keys:
            value[KEY] = {**marshal.loads(self.timeline_header), 'instances': receipts}
        if TERMS in self.state_keys:
            value[TERMS] = overrides
        statuses = self.with_statuses(value.pop(STATUSES, None))
        if statuses is not None:
            value[STATUSES] = statuses
        return value


def _restore(base, bands, entries, rows, facts, order=None):
    """Compatibility process reader. The GUI only transmits sparse changes."""
    def records():
        for row in base.tree:
            if row.id not in entries:
                by = bands[bisect_right(bands, row.start_ms, key=lambda pair: pair[0]) - 1][1]
                yield row.with_interval(row.start_ms + by, row.end_ms + by) if by else row
        for data in rows:
            yield RenderCueDTO.capture(StudioCue(**data))

    if order is None:
        tree = CaptionTree.capture(sorted(records(), key=lambda r: (r.start_ms, r.end_ms, r.id)))
    else:
        found = {row.id: row for row in records()}
        tree = CaptionTree.capture(found[key] for key in order)
    return CaptionView(base, tree, bands, entries, Facts(**facts)).seal()


def bands_after(bands, pivot, by):
    """Current absolute offset by imported start time, for worker transport.

    Deleted and trimmed IDs are sparse exceptions. A packet describes one
    geometry, independently of the number of preceding undo/redo operations.
    """
    result = []

    def put(start, offset):
        if not result or result[-1][1] != offset:
            result.append((start, offset))

    for i, (start, offset) in enumerate(bands):
        stop = bands[i + 1][0] if i + 1 < len(bands) else float('inf')
        cut = pivot - offset
        if start < cut:
            put(start, offset)
        if cut < stop:
            put(max(start, cut), offset + by)
    return tuple(result)


def timeline_header(root):
    """``caption_timeline`` of this revision without its receipts."""
    node = root
    while node.parent is not None:
        node = node.parent
    header = marshal.loads(node.timeline_header)
    if KEY in root.state_keys and KEY not in node.state_keys:
        header.setdefault('version', 1)         # the first receipt of the project made the entry
    return header


def _translations(root):
    values, creator = root._translation_changes()
    if creator is None:
        return values
    # The texts of an old project became records in this session, all of them at once.
    return {key: (root.translation_at(key), root.translation_at(key, record=True))
            for key in {*root.translation_keys(record=True), *root.translation_keys(), *values}}


def facts_of(root):
    if isinstance(root, CaptionView):
        return root.facts
    opening = getattr(root, 'base', None) or root
    node, steps = root, []
    while node.parent is not None:
        steps.append(node)
        node = node.parent
    statuses = dict(getattr(node, 'native_statuses', None) or {})
    for step in reversed(steps):
        statuses.update(step.statuses)
    header = vars(root)['_record_header'] if root.translation_record_header() is not None else None
    translations = _translations(root)
    banks = set(node.facts.meta_banks if isinstance(node, CaptionView) else META_BANKS & opening.metadata_blobs.keys())
    if header is not None:
        banks.add(RECORDS)
    if any(text for text, _ in translations.values()):
        banks.add(TEXTS)
    root.manual_epochs()
    return Facts(root.state_keys, MappingProxyType(statuses), _PACK(timeline_header(root)),
                 MappingProxyType(translations), header, frozenset(banks),
                 vars(root)['_manual_epochs'], bool(root.may_have_parents()))


def flatten(root):
    """``(opening root, bands, entries, facts)`` of a managed root, with every step on it folded in."""
    from .caption_moves import rewritten
    node, written, moved = root, set(), False
    while node.parent is not None:
        written |= rewritten(node)
        moved |= node.start != node.end
        node = node.parent
    entries = dict(getattr(node, 'native_receipts', ()))
    if moved:
        # A cut of the editor moved captions by its own rules (a lane may have stayed, words may have
        # been measured again). That root answers for them; asking all of them now would cost a pause.
        # The captions it took away whole are named too: a copy for another process is made from the opened
        # captions and these notes, and one without a note came back there.
        opened = (getattr(root, 'base', None) or node).tree
        entries.update(dict.fromkeys((row.id for tree in (opened, root.tree) for row in tree), root))
        entries.update(dict.fromkeys(written, root))
    elif written:
        for key in written:
            row = root.tree.get_by_id(key)
            entries[key] = entry(row.start_ms if row is not None else None, *root.row_state(key))
    return getattr(root, 'base', None) or root, getattr(node, 'bands', ((0, 0),)), entries, facts_of(root)


def published(before, view, *, shift=None, removed=(), inserted=(), modified=()):
    """Seal ``view`` with what tells it from ``before``, for the readers that follow one change."""
    view.native_previous_tree_id = id(before.tree)
    view.native_translate = shift
    view.native_removed, view.native_inserted = frozenset(removed), frozenset(inserted)
    view.native_modified = frozenset(modified)
    _carry(before, view, shift)
    return view.seal()


def _time_names(root):
    """Reuse the last reverse ripple's ID column across proven field edits.

    Same document order alone is insufficient: a time edit in an unsorted
    project can move a caption even when its file position did not change.
    This cache contains no rows or search structure and owns no prior root.
    """
    budget = 64
    while root.same_captions and budget:
        keys = getattr(root, 'splice_ids', None)
        if not keys or len(keys) > budget:
            return None
        parent = root.parent
        for key in keys:
            old, new = parent.tree.get_by_id(key), root.tree.get_by_id(key)
            if old is None or new is None or (old.start_ms, old.end_ms, old.speaker_id) != (
                    new.start_ms, new.end_ms, new.speaker_id):
                return None
        budget -= len(keys)
        root = parent
    return vars(root).get('_time_identities')


def _opening_pairs(view, names):
    """Share only a fully verified chronological ID/speaker column.

    A reverse edit has already computed its own answer. Keep the opening
    tuple when those values agree, including every tie and speaker. This
    retains neither a prior tree nor a history of queries.
    """
    if not view.native_inserted or os.getenv('TWOBYTE_QUERY_SHARE_IDS') != '1':
        return names
    base = view.base
    key = '_time_identities' if base.tree.original_order is not None else '_identities'
    opened = vars(base).get(key)
    return opened if type(opened) is tuple and opened == names else names


def _carry(before, view, shift):
    """Give ``view`` what ``before`` already knows about all captions, corrected for the few that changed.

    Whatever cannot be told from those few is left out, and read from all captions when somebody asks."""
    if before.known('_identities') is None:
        return
    now, gone, new = vars(view), view.native_removed, view.native_inserted
    touched = gone | new | view.native_modified
    old, pairs = before.tree, before.identities()
    if '_identities' in now:
        # An acknowledged undo restored an immutable *file* order. The
        # inspector may also have read the chronological order after the cut.
        # Splice those tuples for a subsequent ripple, without sorting again.
        if old.original_order is None and view.tree.original_order is not None:
            chronological = replace(view.tree, original_order=None, original_ranks=None)
            names = names_after(pairs, old, chronological, touched, shift)
            if names is not None:
                now['_time_identities'] = _opening_pairs(view, names)
        return
    if old.original_order is not None and view.tree.original_order is None:
        pairs = _time_names(before)
        if pairs is None:
            return
        old = replace(old, original_order=None, original_ranks=None)
    names = names_after(pairs, old, view.tree, touched, shift)
    if names is None:
        return
    now['_identities'] = _opening_pairs(view, names) if view.tree.original_order is None else names
    derived = before._derived() if before.known('_has_derived') is not None else None
    if derived is not None and not (derived and gone):
        now['_has_derived'] = derived or any(source_cue_id_of(key) != key for key in new)
    if before.known('_untranslated') is not None and now.get('_has_derived') is False:
        was, creator = before._translation_changes()
        held = view.facts.translations
        if creator is None:
            empty = before.untranslated()
            keys = {key for key in held.keys() | was.keys() if held.get(key) != was.get(key)} if held is not was else ()
            keys = {key for key in (*keys, *new) if view.tree.get_by_id(key) is not None}
            changed = {key for key in keys if (key in empty) == bool(view.translation_at(key))}
            if gone & empty or changed:
                empty = (empty - gone - changed) | {key for key in changed if not view.translation_at(key)}
            now['_untranslated'] = empty


def epochs_after(facts, changed):
    """The manual translation epochs once these captions' records are ``changed``."""
    from ..projects.studio_revisions import freeze_json
    epochs, _ = facts.epochs
    new = {key: record.get('manual_punctuation_epoch', 0) for key, (_, record) in changed.items()
           if record and record.get('origin') == 'manual'}
    if not new and changed.keys().isdisjoint(epochs):
        return facts.epochs
    epochs = {**{key: value for key, value in epochs.items() if key not in changed}, **new}
    return epochs, freeze_json(epochs)


def with_statuses(opening, facts, statuses, *, only_from_cuts=False):
    """``facts`` with these statuses written over (None: taken away).

    ``only_from_cuts``: the project has the entry only while a cut left one in it."""
    if not statuses:
        return facts
    now = {**facts.statuses, **statuses}
    held = marshal.loads(opening.state_blobs[STATUSES]) if STATUSES in opening.state_blobs else {}
    left = any(value is not None for value in {**(held or {}), **now}.values())
    keep = left or STATUSES in facts.state_keys and not only_from_cuts
    return replace(facts, statuses=MappingProxyType(now),
                   state_keys=facts.state_keys | {STATUSES} if keep else facts.state_keys - {STATUSES})
