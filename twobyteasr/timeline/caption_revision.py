"""Frozen caption roots and their compatibility projections.

Geometry lives in CaptionTree. Receipt clocks can be evaluated for one ID at
an edit boundary, or expanded into the existing document schema by a reader.
The backing evidence and original metadata consist solely of immutable bytes.
"""
from __future__ import annotations

import marshal
import os
from dataclasses import dataclass
from collections.abc import Mapping, Set
from types import MappingProxyType, SimpleNamespace

from .caption_interval_tree import CaptionTree, EditCost
from .studio_caption_timeline import KEY, shift_caption
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import CaptionField, EDIT_JOURNAL_KEY, FrozenBlob, FrozenMap, RenderCueDTO, freeze_json

_FIELDS = ('cues', 'studio_state', 'generation_metadata')
_PACK = lambda value: marshal.dumps(value, 2)


@dataclass(frozen=True, slots=True, eq=False)
class PackedRows(Mapping):
    data: Mapping

    def __init__(self, rows, *, reader_rows=None):
        if reader_rows:
            data = {}
            for key, row in rows.items():
                original = reader_rows.get(key)
                data[key] = original[1] if original is not None and original[0] is row else _PACK(row)
        else:
            data = {key: _PACK(row) for key, row in rows.items()}
        object.__setattr__(self, 'data', MappingProxyType(data))

    def __contains__(self, key):
        return key in self.data

    def __getitem__(self, key):
        return marshal.loads(self.data[key])

    def __len__(self):
        return len(self.data)

    def __iter__(self):
        return iter(self.data)


class TreeLookup(Mapping):
    def __init__(self, tree):
        self.tree = tree

    def __getitem__(self, key):
        row = self.tree.get_by_id(key)
        if row is None:
            raise KeyError(key)
        return editable(row)

    def __contains__(self, key):
        return self.tree.get_by_id(key) is not None

    def __len__(self):
        return len(self.tree)

    def __iter__(self):
        return (row.id for row in self.tree)


class TimelineRowNumbers(TreeLookup):
    def __getitem__(self, key):
        return self.tree.row_number(key)


class TimeColumn:
    def __init__(self, tree, column):
        self.tree, self.column = tree, column

    def __len__(self):
        return len(self.tree)

    def __getitem__(self, key):
        if isinstance(key, slice):
            from itertools import islice
            start, stop, step = key.indices(len(self))
            if step == 1:
                return tuple(getattr(row, self.column) for row in islice(self.tree.from_rank(start), max(0, stop-start)))
            return tuple(getattr(self.tree.at_rank(i), self.column) for i in range(start, stop, step))
        index = key + len(self) if key < 0 else key
        return getattr(self.tree.at_rank(index), self.column)


class TimelineRows:
    def __init__(self, tree, *, chronological=False):
        self.tree, self.chronological = tree, chronological

    def __len__(self):
        return len(self.tree)

    def __iter__(self):
        rows = self.tree.query_range(float('-inf'), float('inf')) if self.chronological else self.tree
        return (editable(row) for row in rows)

    def __getitem__(self, key):
        if self.chronological:
            if isinstance(key, slice):
                return [editable(self.tree.at_rank(i)) for i in range(*key.indices(len(self)))]
            return editable(self.tree.at_rank(key + len(self) if key < 0 else key))
        if isinstance(key, slice):
            return [editable(row) for row in self.tree[key]]
        return editable(self.tree[key])


class ChangedIds(Set):
    """A pinned delta. Enumeration belongs to a consumer that needs all IDs."""
    def __init__(self, before, after):
        self.before, self.after = before, after

    def __contains__(self, key):
        return self.before.get_by_id(key) != self.after.get_by_id(key)

    def __iter__(self):
        for row in self.before:
            if self.after.get_by_id(row.id) != row:
                yield row.id
        for row in self.after:
            if self.before.get_by_id(row.id) is None:
                yield row.id

    def __bool__(self):
        return self.before is not self.after

    def __len__(self):
        return sum(1 for _ in self)

    def union(self, other):
        return frozenset(self).union(other)

    @classmethod
    def _from_iterable(cls, it):
        return frozenset(it)


def editable(row):
    return StudioCue(**row.to_dict())


def _merge_borrowed(old, live, target):
    """Keep unrelated legacy edits across an inverse root switch."""
    if live == old:
        return target
    if target == old:
        return live
    if isinstance(live, dict) and isinstance(old, dict) and isinstance(target, dict):
        result = dict(target)
        for key in live.keys() - old.keys():
            result.setdefault(key, live[key])
        for key in old.keys() - live.keys():
            if result.get(key) == old[key]:
                result.pop(key, None)
        for key in live.keys() & old.keys() & target.keys():
            result[key] = _merge_borrowed(old[key], live[key], target[key])
        return result
    return target


def _legacy_record(change, key, text):
    """The record an old text-only translation gets when the first record is written."""
    if not str(text or '').strip():return None
    from ..subtitle_rules import subtitle_translation as tr
    row=change.before.tree.get_by_id(key)
    return tr._record(text,row.text if row else '',origin=tr.ORIGIN_MANUAL,legacy=True,updated_at=change.stamp)


def changed_translation_ids(a, b):
    """Captions whose record differs between two revisions."""
    keys=set()
    for side in (a,b):
        values,creator=side._translation_changes()
        keys.update(values)
        if creator is not None:keys.update(side.translation_keys(record=True))
    return [key for key in keys if a.translation_at(key,record=True)!=b.translation_at(key,record=True)]


def names_after(names, old, new, touched, shift=None):
    """``identities`` of the tree ``new`` from those of ``old``, where only the captions ``touched`` came, went or
    changed. The same object while they are the same. None: only reading all captions can tell.

    ``shift``: ``(from, by)``, everything from there on moved."""
    if len(touched) > 64:
        return None
    lanes = {key: row.speaker_id for key in touched if (row := new.get_by_id(key)) is not None}
    was = {key: row for key in touched if (row := old.get_by_id(key)) is not None}
    alike = lanes.keys() == was.keys() and all(was[key].speaker_id == lane for key, lane in lanes.items())
    if new.original_order is not None:
        if alike and new.original_order is old.original_order:
            return names
        speakers = {**dict(names), **lanes}
        after = tuple((key, speakers[key]) for key in new.original_order)
        return names if after == names else after
    if old.original_order is not None:
        return None
    if shift:
        # Everything that moved is still behind all that stayed, unless a caption began in between.
        pivot, by = shift
        def staying(tree, time, keys):
            return tree.starts_before(time) - sum(tree.get_by_id(key).start_ms < time for key in keys)
        if staying(old, pivot, was) != staying(new, pivot + by, lanes):
            return None
    places = {key: old.row_number(key) for key in was}
    now = sorted((new.row_number(key), key) for key in lanes)
    if alike and all(places[key] == place for place, key in now):
        return names
    taken = set(places.values())
    if not now and taken and max(taken) - min(taken) + 1 == len(taken):
        after = names[:min(taken)] + names[max(taken)+1:]
        return after if len(after) == len(new) else None
    if not taken and now and now[-1][0] - now[0][0] + 1 == len(now):
        at = now[0][0]
        after = names[:at] + tuple((key, lanes[key]) for _, key in now) + names[at:]
        return after if len(after) == len(new) else None
    after = [pair for place, pair in enumerate(names) if place not in taken]
    for place, key in now:
        after.insert(place, (key, lanes[key]))
    return tuple(after) if len(after) == len(new) else None


def _prepare_tied_identities(root, rows):
    """Prime the existing columns when only equal-start rows break time order.

    The reader still has the tuple it passed to CaptionTree.capture. Reuse
    each immutable (ID, speaker) pair in both orders, without retaining the
    rows or rebuilding a shifted DTO per cue on the first ripple.
    """
    if type(rows) is not tuple or root.tree.original_order is None:
        return
    # Decline general imports with out-of-order starts. They still use the
    # normal projection from the published tree.
    first = 0
    ties = []
    for i, row in enumerate(rows):
        if row.start_ms == rows[first].start_ms:
            continue
        if row.start_ms < rows[first].start_ms:
            return
        if i - first > 1:
            ties.append((first, i))
        first = i
    if len(rows) - first > 1:
        ties.append((first, len(rows)))
    pairs = tuple((row.id, row.speaker_id) for row in rows)
    chronological = list(pairs)
    for low, high in ties:
        order = sorted(range(low, high), key=lambda i: (rows[i].end_ms, rows[i].id))
        chronological[low:high] = [pairs[i] for i in order]
    root._identities = pairs
    root._time_identities = tuple(chronological)


class CaptionRevision:
    def __setattr__(self, name, value):
        if vars(self).get('_sealed'):
            raise AttributeError('caption revision is immutable')
        object.__setattr__(self, name, value)

    def seal(self):
        if not vars(self).get('_sealed'):
            from weakref import ref
            object.__setattr__(self.tree,'_transport_owner',ref(self))
        object.__setattr__(self, '_sealed', True)
        return self

    def __reduce__(self):
        from .caption_revision_wire import reduce_revision
        return reduce_revision(self)

    def __deepcopy__(self, memo):
        return self

    parent = None
    metadata_patch = None

    @classmethod
    def capture(cls, project, *, draft=False, journal_blob=None, frozen_cues=None):
        """``draft``: a command's own copy. It settles downloaded captions itself after the cuts.
        ``journal_blob``: the frozen edit history, ``False`` to leave it out (its holder keeps it)."""
        from .studio_caption_timeline import independent_captions
        if not independent_captions(project) or project.studio_state.get("link_imports") and not draft:
            return None
        timeline = project.studio_state.get(KEY)
        # Domain migration has separate source-clock semantics: keep the established
        # transaction for it. Editorial hand-offs are settled per edit (managed_handoffs).
        if timeline is None:
            if project.asr_evidence or project.studio_state.get('term_word_overrides'):
                return None
            timeline = {'instances': {}}
        if (not isinstance(timeline, dict) or not isinstance(timeline.get('instances'), dict)
                or project.studio_state.get('intentional_empty_sources')):
            return None
        rows = project.cues
        if any(type(c) is not StudioCue or
               vars(c).keys() != StudioCue.__dataclass_fields__.keys() for c in rows):
            return None
        evidence = project.asr_evidence
        root = cls()
        root.tree = CaptionTree.capture(frozen_cues if frozen_cues is not None else
                                        (RenderCueDTO.capture(c) for c in rows))
        root.wire_cues=marshal.dumps([vars(row) for row in rows],4)
        if KEY not in project.studio_state and root.tree.original_order is not None:
            return None
        if not draft and os.getenv('TWOBYTE_QUERY_ORDER', os.getenv('TWOBYTE_SUBTITLE_INDEX')) == '1':
            _prepare_tied_identities(root, frozen_cues)
        root.evidence = evidence if type(evidence) is PackedRows else PackedRows(
            evidence, reader_rows=getattr(project, '_reader_evidence', None))
        root.receipts = PackedRows(timeline['instances'])
        # The parent inspector can rule out all bindings without unpacking
        # thousands of word receipts on each selection. Only the immutable
        # directory gets this hint, never a borrowed, mutable state dictionary.
        from .parenting import KEY as parent_key
        root._may_have_parents = any(isinstance(row, dict) and parent_key in row
                                     for row in timeline['instances'].values())
        root.timeline_header = _PACK({k:v for k,v in timeline.items() if k!='instances'})
        meta=project.generation_metadata
        if meta.get('translations') is not None and not isinstance(meta['translations'],Mapping):
            return None
        root.translation_view=PackedRows(meta.get('translations') or {})
        stored=meta.get('translation_records')
        valid=isinstance(stored,dict) and isinstance(stored.get('records'),dict)
        root.translation_bank=PackedRows(stored['records'] if valid else {})
        root.translation_header=_PACK({k:v for k,v in stored.items() if k!='records'}) if valid else None
        from ..subtitle_rules.punctuation_style import manual_translation_epochs
        epochs=manual_translation_epochs(meta) if valid else {}
        root._manual_epochs=epochs,freeze_json(epochs)
        if not valid and root.translation_view:
            # The reader already has the strings. First manual edit of a
            # text-only translation bank must not unpack all those rows and
            # then freeze the same zero epochs on the GUI thread.
            legacy = {key: 0 for key, text in meta['translations'].items() if str(text or '').strip()}
            root._legacy_epochs = legacy, FrozenMap(tuple((str(k), 0) for k in sorted(legacy, key=str)))
        root.overrides = PackedRows(project.studio_state.get('term_word_overrides', {}))
        if journal_blob is None:
            from ..projects.edit_journal import freezer_of, packed
            history = project.studio_state.get(EDIT_JOURNAL_KEY)
            if packed(history):
                journal_blob = freezer_of(vars(project).get('_formal_owner') or project).freeze(history)
        blobs = {k: _PACK(v) for k, v in project.studio_state.items()
                 if journal_blob is None or k != EDIT_JOURNAL_KEY}
        if journal_blob is not None and journal_blob is not False:
            blobs[EDIT_JOURNAL_KEY] = journal_blob
        root.state_blobs = MappingProxyType(blobs)
        from ..projects.recognition_evidence_store import EvidenceDirectory
        root.attachments = MappingProxyType(meta.attachments() if isinstance(meta, EvidenceDirectory) else {})
        inline = meta.plain if isinstance(meta, EvidenceDirectory) else meta
        root.metadata_blobs = MappingProxyType({k:_PACK(v) for k,v in inline.items()})
        # A worker replaying a caption field must not decode the history of
        # every earlier command. Its independent bytes still travel with the root.
        root.base_state = _PACK({k:v for k,v in project.studio_state.items() if k != EDIT_JOURNAL_KEY})
        root.base_metadata = _PACK(dict(inline))
        root.state_keys = frozenset(blobs)
        # Checking speaker visibility must not unpack every proposal. The sealed
        # per-field bytes still belong to render_state and to the saved project.
        root.light = _PACK({k:v for k,v in project.studio_state.items()
                            if k not in (KEY, 'term_word_overrides', 'cue_statuses', EDIT_JOURNAL_KEY,
                                         'glossary_proofread_review')})
        root.cost = EditCost()
        return root.seal()

    def _mini(self, identity, receipt, override):
        timeline = dict(version=1, instances={identity:receipt} if receipt is not None else {})
        state = {KEY:timeline, 'term_word_overrides':{identity:override} if override else {}}
        return SimpleNamespace(studio_state=state, render_settings={'_cue_domain':'timeline'},
                               asr_evidence=self.evidence)

    def may_have_parents(self):
        """A clock shift preserves parents. Only a boundary can introduce one."""
        from .parenting import KEY as parent_key
        node, steps = self, []
        while node.parent is not None and '_may_have_parents' not in vars(node):
            steps.append(node)
            node = node.parent
        possible = getattr(node, '_may_have_parents', True)
        for edit in reversed(steps):
            possible = possible or any(parent_key in (marshal.loads(blob)[0] or {})
                                       for blob in edit.boundaries.values())
            vars(edit)['_may_have_parents'] = possible
        return possible

    def stored_parents(self):
        """``{caption ID: stored parent}`` as the stored receipts have it, without moving any caption's words.

        Like the receipts, it still names a caption that was cut away whole."""
        from .parenting import KEY as parent_key
        name, found, node = parent_key.encode(), {}, self if self.may_have_parents() else None
        while node is not None:         # a later edit wins; a shift in time leaves the parent as it is
            for key, blob in (node.receipts.data if node.parent is None else node.boundaries).items():
                if key not in found:
                    found[key] = (marshal.loads(blob) if node.parent is None else marshal.loads(blob)[0]) if name in blob else None
            node = node.parent
        return {key: ref for key, receipt in found.items() if receipt and (ref := receipt.get(parent_key))}

    def parents(self):
        """``{caption ID: stored parent}`` of every caption that hangs on a clip."""
        return {key: ref for key, ref in self.stored_parents().items() if self.tree.get_by_id(key) is not None}

    def row_state(self, identity):
        """One caption's receipt and word override here: fresh objects, the caller may change them."""
        # A repaint asks for every visible caption again after each ripple and
        # undo; replaying all earlier cuts for each took 6 ms of the paint.
        memo = vars(self).setdefault('_row_states', {})
        known = memo.get(identity)
        if known is not None:
            return marshal.loads(known)
        runs = [[]]     # cuts between two steps that wrote this caption's row, the latest first
        node = self
        while node.parent is not None and identity not in node.boundaries:
            if node is not self and (known := vars(node).get('_row_states', {}).get(identity)) is not None:
                break
            if node.start != node.end:
                runs[-1].append(node)
            elif identity in getattr(node, 'splice_ids', ()) or identity in getattr(node, 'split_ids', ()):
                runs.append([])
            node = node.parent
        if known is not None:
            receipt, override = marshal.loads(known)
        elif node.parent is None:
            receipt, override = node.receipts.get(identity), node.overrides.get(identity)
        else:
            receipt, override = marshal.loads(node.boundaries[identity])
        if any(runs):
            from .caption_moves import move_one
            mini = self._mini(identity, receipt, override)
            if any([move_one(mini, identity, run[::-1]) for run in reversed(runs)]):
                receipt = mini.studio_state[KEY]['instances'][identity]
                override = mini.studio_state['term_word_overrides'].get(identity)
        if len(memo) >= 2048:
            memo.clear()
        memo[identity] = _PACK((receipt, override))
        return receipt, override

    def cut(self, start, end, locked):
        from .studio_caption_timeline import _ripple_rows
        # A native projection is a sealed source, not the constructor for
        # a compatibility splice. Its index and receipts stay on the parent.
        after = CaptionRevision()
        after.parent, after.start, after.end = self.seal(), start, end
        after.base = self if self.parent is None else (getattr(self,'base',None) or self)
        after.locked = frozenset(locked)
        after.light, after.evidence = self.light, self.evidence
        after.cost = EditCost()
        boundaries, statuses, geometry = {}, {}, {}
        first = self.tree.first_writer(start, end, after.locked) if KEY not in self.state_keys else None
        def boundary(row):
            mini = self._mini(row.id, *self.row_state(row.id))
            mini.cues = [editable(row)]
            if first is not None and row.id == first.id:
                del mini.studio_state[KEY]
            _ripple_rows(mini, start, end)
            statuses.update(mini.studio_state.get('cue_statuses', {}))
            for cue in mini.cues:
                boundaries[cue.id] = _PACK((mini.studio_state[KEY]['instances'].get(cue.id),
                                            mini.studio_state['term_word_overrides'].get(cue.id)))
            geometry[row.id]=marshal.dumps([vars(c) for c in mini.cues],4)
            return [RenderCueDTO.capture(c) for c in mini.cues]
        after.tree, _, after.dirty_ranges = self.tree.apply(start, end, after.locked, boundary, after.cost)
        if first is not None and first.start_ms >= end:
            mini = self._mini(first.id, None, None)
            del mini.studio_state[KEY]
            mini.cues = [editable(first)]
            shift_caption(mini, mini.cues[0], start - end)
            boundaries[first.id] = _PACK((mini.studio_state[KEY]['instances'][first.id], None))
        after.wire_geometry=MappingProxyType(geometry)
        after.boundaries = MappingProxyType(boundaries)
        after.statuses = MappingProxyType(statuses)
        after.state_keys = self.state_keys | ({'cue_statuses'} if statuses else set()) | ({KEY} if first else set())
        return after

    def render_state(self):
        existing=vars(self).get('_frozen_view_state')
        if existing is not None:return existing
        light = marshal.loads(self.light)
        # SaveOwner also uses this view. Preserve the original journal bytes
        # without decoding the entire edit history to inspect one visibility flag.
        base = getattr(self, 'base', None) or self
        def entry(key):
            if key == EDIT_JOURNAL_KEY and isinstance(base.state_blobs[key], FrozenMap):
                return base.state_blobs[key]
            if key in (EDIT_JOURNAL_KEY, 'glossary_proofread_review') or (
                    key in light and len(base.state_blobs.get(key, b'')) >= 8192):
                return FrozenBlob(base.state_blobs[key])
            return freeze_json(light[key]) if key in light else CaptionField(self, 'studio_state', key)
        value = FrozenMap(tuple((key, entry(key)) for key in sorted(self.state_keys)))
        vars(self)['_frozen_view_state']=value
        return value

    def _opened_state(self):
        return marshal.loads(self.base_state)

    def _opened_translations(self):
        """Its own copy of the translation banks as this revision was read, without the rest of the metadata."""
        blobs = getattr(self, 'metadata_blobs', None)
        return None if blobs is None else {
            key: marshal.loads(blobs[key]) for key in ('translations', 'translation_records') if key in blobs}

    def translation_banks(self):
        """The two banks as ``field('generation_metadata')`` has them; None where only that can tell.

        The rest of the metadata is the recognition's: nine megabytes read again for each bank at every check."""
        current, changes = self, []
        while current.parent is not None:
            if hasattr(current.metadata_patch, 'apply'):
                changes.append(current.metadata_patch)
            elif current.metadata_patch is not None:
                return None
            current = current.parent
        value = current._opened_translations()
        if value is not None:
            for change in reversed(changes):
                change.apply(value)
        return value

    def field(self, name, *, history=True, lazy=False, inline_only=False, ripple_draft=None):
        if name == 'cues':
            return [editable(row) for row in self.tree]
        if name == 'generation_metadata':
            # Proofreading makes one small step per caption: they are applied in turn to
            # one copy of the bank, not each to its own.
            current, rows = self, []
            while current.parent is not None:
                if hasattr(current.metadata_patch, 'apply'):
                    rows.append(current.metadata_patch)
                elif current.metadata_patch is not None:
                    break
                current = current.parent
            value = marshal.loads(current.metadata_patch.result[0] if current.parent is not None else current.base_metadata)
            for change in reversed(rows):
                change.apply(value)
            base = getattr(self, 'base', None) or self
            if base.attachments and not inline_only:
                from ..projects.recognition_evidence_store import with_attachments
                directory = with_attachments(value, base.attachments)
                return directory if lazy else dict(directory)
            return value
        if name == 'render_metadata':
            meta = self.field('generation_metadata', inline_only=True)
            from ..projects.studio_revisions import render_translation_fields
            from ..subtitle_rules.punctuation_style import protected_terms_of
            language = meta.get('language') or {}
            from ..subtitle_rules.punctuation_style import manual_translation_epochs
            view = SimpleNamespace(generation_metadata=meta)
            return dict(speaker_names=meta.get('speaker_names', {}), translations=meta.get('translations', {}),
                        manual_translation_epochs=manual_translation_epochs(meta),
                        canonical_terms=protected_terms_of(view), **render_translation_fields(view),
                        language=language.get('code','') if isinstance(language,dict) else language)
        steps = []
        current = self
        while current.parent is not None and '_replayed' not in vars(current):
            steps.append(current)
            current = current.parent
        settled = ()
        # Only the command's private draft may reuse its mutable receipt directory.
        reuse = ripple_draft is not None and current is ripple_draft[0] and KEY in ripple_draft[1]
        if reuse:
            state = ripple_draft[1]
        elif current.parent is not None:
            state, settled = marshal.loads(vars(current)['_replayed'])
        else:
            state = current._opened_state()
        base = getattr(current, 'base', None) or current
        if history and EDIT_JOURNAL_KEY in base.state_blobs:
            from ..projects.studio_revisions import thaw_json
            journal = base.state_blobs[EDIT_JOURNAL_KEY]
            import os
            if lazy and os.getenv("TWOBYTE_UNIFIED_STUDIO") == "1":
                from ..projects.edit_journal import live_graph
                state[EDIT_JOURNAL_KEY] = live_graph(journal)
            else:
                state[EDIT_JOURNAL_KEY] = thaw_json(journal) if isinstance(journal, FrozenMap) else marshal.loads(journal)
        if not steps:
            return state
        from .caption_moves import CaptionMoves
        steps.reverse()
        mini = SimpleNamespace(studio_state=state, render_settings={'_cue_domain':'timeline'}, asr_evidence=ripple_draft[2] if reuse else self.evidence)
        moves = CaptionMoves(mini, current.tree, steps, settled)
        from ..projects.window_first import breathe
        for index, step in enumerate(steps):
            breathe()
            if KEY in step.state_keys:
                state.setdefault(KEY, {'version': 1, 'instances': {}})
            moves.cut(index)
            for key, packed in step.boundaries.items():
                receipt, override = marshal.loads(packed)
                if receipt is not None:
                    state[KEY]['instances'][key] = receipt
                elif hasattr(step, 'splice_ids') and KEY in state:
                    state[KEY]['instances'].pop(key, None)
                if override is not None:
                    state.setdefault('term_word_overrides', {})[key] = override
            if step.statuses:
                state.setdefault('cue_statuses', {}).update(step.statuses)
            moves.written(index)
        moves.finish()
        if not history and '_kept' in vars(self):
            _note_replay(self, state, moves.settled)
        return state

    def translation_record_header(self):
        """The translation bank's own fields, without its records; None: old text-only translations.

        Each step asks the revision before it whether there were records already (``creates_records``),
        so the answer is kept per revision, the oldest first. It used to be looked for again by every
        step inside every other: twice the calls for each caption split since the project was opened,
        456,000 of them after 130 edits, two seconds per key press (2026-12-23)."""
        steps,node=[],self
        while '_record_header' not in vars(node):
            steps.append(node)
            if node.parent is None:break
            node=node.parent
        for step in reversed(steps):
            if step.parent is None:
                header=step.translation_header
            else:
                header=vars(step.parent)['_record_header']
                change=step.metadata_patch
                own=getattr(change,'record_header',None)
                if own is not None and (written:=own()) is not None:
                    header=_PACK(written)
                elif change is not None and change.creates_records:
                    from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET
                    header=_PACK({'version':1,'target':DEFAULT_TARGET,'history':[]})
            vars(step)['_record_header']=header
        header=vars(self)['_record_header']
        return marshal.loads(header) if header is not None else None

    def translation_keys(self, *, record=False):
        base=getattr(self,'base',self)
        seen=set()
        sources=[base.translation_bank] if record else []
        sources.append(base.translation_view)
        node=self
        while node.parent is not None:
            if node.metadata_patch is not None:sources.append(node.metadata_patch.added_ids)
            node=node.parent
        if hasattr(node,'native_receipts'):sources.append(vars(node)['_translations_since'][0])
        for source in sources:
            for key in source:
                if key not in seen:
                    seen.add(key)
                    yield key

    def translation_count(self, *, record=False):
        """How many captions hold a translation (``record``: a record), from the opened
        document's count and this session's changes. ``None``: only the whole bank can tell
        (old text-only translations got their records in this session)."""
        values,creator=self._translation_changes()
        if record and creator is not None:return None
        base=getattr(self,'base',None) or self
        stored=(base.translation_bank if record else base.translation_view).data
        index=1 if record else 0
        return len(stored)+sum((value[index] is not None)-(key in stored) for key,value in values.items())

    def _translation_changes(self):
        """``({caption id: (text, record)}, step that created the records)`` since the opened document.

        Kept per revision: a paint and the preview ask for many captions, and a
        proofreading session is hundreds of steps long."""
        known=vars(self).get('_translations_since')
        if known is not None:return known
        steps,node=[],self
        while node.parent is not None and '_translations_since' not in vars(node):
            if node.metadata_patch is not None:steps.append(node.metadata_patch)
            node=node.parent
        values,creator=vars(node).get('_translations_since') or ({},None)
        if steps:values=dict(values)
        for change in reversed(steps):
            if creator is None and change.creates_records:
                creator=change
                for key,(text,record) in values.items():
                    if record is None:values[key]=text,_legacy_record(change,key,text)
            for row in getattr(change,'removed',()):values[row.id]=None,None
            texts,records,_=change.narrow
            for key in getattr(change,'changed_ids',change.added_ids):values[key]=texts.get(key),records.get(key)
        vars(self)['_translations_since']=result=values,creator
        return result

    def translation_at(self, key, *, record=False):
        values,creator=self._translation_changes()
        if key in values:return values[key][1 if record else 0]
        base=getattr(self,'base',None) or self
        if not record:return base.translation_view.get(key)
        value=base.translation_bank.get(key)
        return _legacy_record(creator,key,base.translation_view.get(key)) if value is None and creator is not None else value

    same_captions = False       # with_rows: the same captions, order and speakers as the parent

    def known(self, name):
        """A per-document answer (``_carried``) if this revision has it without reading all captions, else None."""
        node = self
        while name not in vars(node) and node.same_captions:
            node = node.parent
        return vars(node).get(name)

    def _carried(self, name, whole, step):
        """A per-document answer: the nearest revision that has it, then one ``step`` per edit of a few rows."""
        steps,node=[],self
        while name not in vars(node) and node.same_captions:
            steps.append(node);node=node.parent
        if name not in vars(node):vars(node)[name]=whole(node)
        value=vars(node)[name]
        for edit in reversed(steps):vars(edit)[name]=value=step(edit,value)
        return value

    def identities(self):
        """``(caption ID, speaker ID)`` in document order; one object until a caption comes, goes or changes speaker."""
        def whole(root):
            parent = root.parent
            if parent is not None and root.start == root.end and parent.known('_identities') is not None:
                from .caption_moves import rewritten
                names = names_after(parent.identities(), parent.tree, root.tree, rewritten(root))
                if names is not None:
                    return names
            return root.tree.identities_in_order()

        return self._carried('_identities', whole, lambda _, value: value)

    def untranslated(self):
        """IDs that show no translation; one object until one gets or loses its translation."""
        from .studio_edit_sequence import source_cue_id_of
        def empty(root,key):
            text=root.translation_at(key)
            return not (root.translation_at(source_cue_id_of(key)) if text is None else text)
        def whole(root):
            # Bind the two immutable sources once. A missing key needs
            # neither a Mapping exception nor a second read of the same ID.
            changes, _ = root._translation_changes()
            bank = (getattr(root, 'base', None) or root).translation_view
            if not isinstance(bank, PackedRows):
                return frozenset(key for key, _ in root.identities() if empty(root, key))
            get = bank.data.get

            def read(key):
                if key in changes:
                    return changes[key][0]
                value = get(key)
                return marshal.loads(value) if value is not None else None

            missing = set()
            for key, _ in root.identities():
                text = read(key)
                if text is None and '#' in key:
                    text = read(source_cue_id_of(key))
                if not text:
                    missing.add(key)
            return frozenset(missing)

        def step(root,value):
            change=root.metadata_patch
            flipped = []
            for key in change.changed_ids if change is not None else ():
                now, old = root.translation_at(key), root.parent.translation_at(key)
                if bool(now) != bool(old) or ('#' in key and (now is None) != (old is None)):
                    flipped.append(key)
            if not flipped:return value
            # A caption derived from another one shows that one's translation.
            if root._derived():return whole(root)
            return value.difference(flipped).union(key for key in flipped if empty(root,key))
        return self._carried('_untranslated',whole,step)

    def _derived(self):
        from .studio_edit_sequence import source_cue_id_of
        return self._carried('_has_derived',lambda root:any(source_cue_id_of(key)!=key for key,_ in root.identities()),
                             lambda _,value:value)

    def manual_epochs(self):
        """``punctuation_style.manual_translation_epochs`` of this revision, frozen.

        Each edit starts from the answer of the one before it: reading all 10,000
        records again took 60 ms of every ripple and undo."""
        steps,node=[],self
        while '_manual_epochs' not in vars(node):
            steps.append(node);node=node.parent
        for step in reversed(steps):
            epochs,frozen=vars(step.parent)['_manual_epochs']
            change=step.metadata_patch
            if change is not None:
                if change.creates_records:
                    changes, creator = step._translation_changes()
                    base = step.base
                    if creator is change and not base.translation_bank:
                        prepared = getattr(base, '_legacy_epochs', None)
                        if not changes and prepared is not None:
                            vars(step)['_manual_epochs'] = prepared
                            continue
                        # An untouched nonblank legacy string always becomes a
                        # manual record with epoch zero. No source hash, lookup
                        # or history is needed for this render-only question.
                        kept = {key: 0 for key, text in base.translation_view.items()
                                if key not in changes and str(text or '').strip()}
                        keys = changes.keys()
                    else:
                        keys, kept = step.translation_keys(record=True), {}
                else:
                    keys=getattr(change,'changed_ids',change.added_ids)
                    gone={row.id for row in getattr(change,'removed',())}.union(keys)
                    kept=epochs if gone.isdisjoint(epochs) else {k:v for k,v in epochs.items() if k not in gone}
                new={k:record.get('manual_punctuation_epoch',0) for k in keys
                     if (record:=step.translation_at(k,record=True)) and record.get('origin')=='manual'}
                if new or kept is not epochs:
                    epochs={**kept,**new};frozen=freeze_json(epochs)
            vars(step)['_manual_epochs']=epochs,frozen
        return vars(self)['_manual_epochs'][1]

    def bind_translations(self, before, *, stamp=None):
        from .caption_translation_revision import TranslationChange, TranslatedCue
        added = set()
        step = self
        cuts = []
        while step is not before:
            cuts.append((step.parent.tree,step.start,step.end,step.locked))
            added.update(key for key in step.boundaries if before.tree.get_by_id(key) is None)
            step = step.parent
        added = sorted((k for k in added if self.tree.get_by_id(k) is not None),
                       key=lambda k: (self.tree.get_by_id(k).start_ms, self.tree.get_by_id(k).end_ms, k))
        if added or len(self.tree) != len(before.tree):
            change = TranslationChange(before, self.tree, added, tuple(reversed(cuts)),stamp=stamp)
            self.metadata_patch = change
            if added:
                self.tree = self.tree.map_rows({k: TranslatedCue(self.tree.get_by_id(k), change) for k in added}, self.cost)

    def install(self, project, previous=None):
        self.seal()
        attrs = vars(project)
        retained = {}
        if previous is not None and attrs.get('_caption_revision') is not None:
            for name in _FIELDS:
                if name not in attrs:
                    continue
                old, live = previous.field(name), attrs[name]
                if name == 'generation_metadata' and not isinstance(live, dict):
                    live = dict(live)
                if live == old:
                    continue
                if name == 'cues':
                    original = {row.id:vars(row) for row in old}
                    edits = {row.id:vars(row) for row in live if row.id in original and vars(row) != original[row.id]}
                    selected = self.field(name)
                    for row in selected:
                        if row.id in edits:
                            vars(row).update(_merge_borrowed(original[row.id], edits[row.id], vars(row)))
                    retained[name] = selected
                else:
                    retained[name] = _merge_borrowed(old, live, self.field(name))
        attrs['_caption_revision'] = self
        for field in _FIELDS:
            attrs.pop(field, None)
        attrs.update(retained)
        owner=attrs.get('_formal_owner')
        if owner is not None and not owner.legacy:
            for bank in owner.banks.values():bank.bind(self)


_noted = []


def _note_replay(root, state, settled):
    """A worker that keeps roots replays the next one from here, not from the opened document:
    otherwise every save of a long session costs more than the one before it."""
    vars(root)['_replayed'] = _PACK((state, frozenset(settled)))
    _noted.append(root)
    while len(_noted) > 3:
        vars(_noted.pop(0)).pop('_replayed', None)


def current(project):
    attrs = vars(project)
    if any(k in attrs for k in _FIELDS):
        return None
    return attrs.get('_caption_revision')


def available(project):
    owner = vars(project).get('_formal_owner')
    if owner is not None and not owner.legacy:
        owner.watched_change()
    if owner is not None and not owner.legacy:
        state=owner.banks.get('studio_state')
        if (any(bank.structural_change() for bank in owner.banks.values()) or
                state is not None and (state.peek('link_imports') or state.peek('intentional_empty_sources'))):
            owner.retire()
    if owner is not None and owner.legacy:
        return None  # A legacy editor may still own a mutable prefix row.
    existing = current(project)
    if existing is not None and vars(project).get('render_settings', {}).get('_cue_domain') == 'timeline':
        owner = vars(project).get('_formal_owner')
        if owner is not None and not owner.legacy and 'asr_evidence' not in owner.exposed:
            return existing
        live = vars(project).get('asr_evidence', {})
        base = getattr(existing, 'base', None) or existing
        if owner is not None and owner.knows_evidence('root', base, live):
            return existing
        if len(live) == len(existing.evidence) and all(existing.evidence.data.get(k) == _PACK(v) for k,v in live.items()):
            if owner is not None:
                owner.know_evidence('root', base, live)
            return existing
        if owner is not None and not owner.legacy:
            owner.retire()
            return None
    # Tiny documents avoid the fixed cost of creating an interval index.
    rows = vars(project).get('cues')
    if rows is not None and len(rows) < 64:
        return None
    return CaptionRevision.capture(project)
