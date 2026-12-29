"""Frozen caption roots and their compatibility projections.

Geometry lives in CaptionTree. Receipt clocks can be evaluated for one ID at
an edit boundary, or expanded into the existing document schema by a reader.
The backing evidence and original metadata consist solely of immutable bytes.
"""
from __future__ import annotations

import marshal
from dataclasses import dataclass
from collections.abc import Mapping, Set
from types import MappingProxyType, SimpleNamespace

from .caption_interval_tree import CaptionTree, EditCost
from .studio_caption_timeline import KEY, shift_caption
from ..projects.document_read import EDIT_JOURNAL_KEY, StudioState, history_entry, read_value_of, split_history, state_copy
from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import CaptionField, FrozenMap, RenderCueDTO, _reuse_equal, freeze_json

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
        look = read_value_of                # a packed history is merged as it is held
        result = state_copy(target)
        for key in live.keys() - old.keys():
            if key not in result:
                result[key] = look(live, key)
        for key in old.keys() - live.keys():
            if key in result and look(result, key) == look(old, key):
                del result[key]
        for key in live.keys() & old.keys() & target.keys():
            result[key] = _merge_borrowed(look(old, key), look(live, key), look(target, key))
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
    history = None              # of the opened document: ``edit_journal.stored_graph``

    @classmethod
    def capture(cls, project, known=()):
        """``known``: immutable captions captured before. One that still says the same is used again."""
        from .studio_caption_timeline import independent_captions
        if not independent_captions(project) or project.studio_state.get("link_imports"):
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
        root.tree = CaptionTree.capture(_reuse_equal((RenderCueDTO.capture(c) for c in rows), known))
        root.wire_cues=marshal.dumps([vars(row) for row in rows],4)
        if KEY not in project.studio_state and root.tree.original_order is not None:
            return None
        root.evidence = PackedRows(evidence, reader_rows=getattr(project, '_reader_evidence', None))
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
        # The edit history is kept once and packed: it was in each of the three copies below, and a much-cut
        # project is nearly all history (2026-12-29).
        state, history = split_history(project.studio_state)
        if history is not None:
            from ..projects.edit_journal import stored_graph
            root.history = stored_graph(history)
        root.state_blobs = MappingProxyType({k:_PACK(v) for k,v in state.items()})
        root.metadata_blobs = MappingProxyType({k:_PACK(v) for k,v in project.generation_metadata.items()})
        root.base_state = _PACK(state)
        root.base_metadata = _PACK(dict(project.generation_metadata))
        root.state_keys = frozenset(project.studio_state)
        root.light = _PACK({k:v for k,v in state.items()
                            if k not in (KEY, 'term_word_overrides', 'cue_statuses')})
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
        steps = []
        node = self
        while node.parent is not None and identity not in node.boundaries:
            if node is not self and (known := vars(node).get('_row_states', {}).get(identity)) is not None:
                break
            parent = node.parent
            if node.start != node.end:
                row = parent.tree.get_by_id(identity)
                if row is not None and row.speaker_id not in node.locked and row.start_ms >= node.end:
                    steps.append((row, node.start-node.end))
            node = parent
        if known is not None:
            receipt, override = marshal.loads(known)
        elif node.parent is None:
            receipt, override = node.receipts.get(identity), node.overrides.get(identity)
        else:
            receipt, override = marshal.loads(node.boundaries[identity])
        for row, delta in reversed(steps):
            mini = self._mini(identity, receipt, override)
            shift_caption(mini, editable(row), delta)
            receipt = mini.studio_state[KEY]['instances'][identity]
            override = mini.studio_state['term_word_overrides'].get(identity)
        if len(memo) >= 2048:
            memo.clear()
        memo[identity] = _PACK((receipt, override))
        return receipt, override

    def cut(self, start, end, locked):
        from .studio_caption_timeline import _ripple_rows
        after = type(self)()
        after.parent, after.start, after.end = self.seal(), start, end
        after.base = getattr(self,'base',None) or self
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
            from .studio_caption_timeline import shift_caption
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
        value={key: freeze_json(light[key]) if key in light else CaptionField(self, 'studio_state', key)
               for key in self.state_keys}
        if (getattr(self,'base',None) or self).history is not None:value[EDIT_JOURNAL_KEY]=history_entry(self)
        value=FrozenMap(tuple(sorted(value.items(),key=lambda pair:pair[0])))
        vars(self)['_frozen_view_state']=value
        return value

    def field(self, name, *, history=True):
        """One document field here, for the caller to keep. ``history=False``: without the edit history."""
        if name == 'studio_state' and history:
            return StudioState(self.field(name, history=False), (getattr(self,'base',None) or self).history)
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
            return value
        if name == 'render_metadata':
            meta = self.field('generation_metadata')
            from ..subtitle_rules.punctuation_style import protected_terms_of
            language = meta.get('language') or {}
            from ..subtitle_rules.punctuation_style import manual_translation_epochs
            return dict(speaker_names=meta.get('speaker_names', {}), translations=meta.get('translations', {}),
                        manual_translation_epochs=manual_translation_epochs(meta),
                        canonical_terms=protected_terms_of(SimpleNamespace(generation_metadata=meta)),
                        language=language.get('code','') if isinstance(language,dict) else language)
        from .caption_revision_wire import keep_state, kept_state
        steps = []
        current = self
        while (known := kept_state(current)) is None and current.parent is not None:
            steps.append(current)
            current = current.parent
        state = marshal.loads(known if known is not None else current.base_state)
        from .studio_caption_timeline import shift_caption
        mini = SimpleNamespace(studio_state=state, render_settings={'_cue_domain':'timeline'}, asr_evidence=self.evidence)
        for step in reversed(steps):
            if KEY in step.state_keys:
                state.setdefault(KEY, {'version': 1, 'instances': {}})
            for lane, tree in step.parent.tree.lanes.items():
                if lane in step.locked or tree is None:
                    continue
                from .caption_interval_tree import _walk
                for row in _walk(tree, step.end, float('inf')):
                    if row.start_ms >= step.end:
                        shift_caption(mini, editable(row), step.start-step.end)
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
        if steps:
            keep_state(self, state)
        return state

    def value(self, name, key):
        """``field(name)[key]``, without working out what no edit since the opened document can have changed.

        A save asks for the marks of the captions alone; that used to work out every word time again,
        through all cuts since the project was opened, on the thread that saves (2026-12-29)."""
        if name == 'studio_state' and key == EDIT_JOURNAL_KEY and (base := getattr(self,'base',None) or self).history is not None:
            from ..projects.edit_journal import written_graph
            return written_graph(base.history)
        if name != 'studio_state' or key != 'cue_statuses':
            return self.field(name, history=False)[key]
        steps, node = [], self
        while node.parent is not None:
            steps.append(node.statuses)
            node = node.parent
        value = marshal.loads(node.state_blobs[key]) if key in node.state_blobs else None
        for statuses in reversed(steps):
            if statuses:
                value = {} if value is None else value
                value.update(statuses)
        if value is None:
            raise KeyError(key)
        return value

    def translation_record_header(self):
        node=self
        while node.parent is not None:
            change=node.metadata_patch
            own=getattr(change,'record_header',None)
            if own is not None and (header:=own()) is not None:return header
            if change is not None and change.creates_records:
                from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET
                return {'version':1,'target':DEFAULT_TARGET,'history':[]}
            node=node.parent
        return marshal.loads(node.translation_header) if node.translation_header is not None else None

    def translation_keys(self, *, record=False):
        base=getattr(self,'base',self)
        seen=set()
        sources=[base.translation_bank] if record else []
        sources.append(base.translation_view)
        node=self
        while node.parent is not None:
            if node.metadata_patch is not None:sources.append(node.metadata_patch.added_ids)
            node=node.parent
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
        from .caption_answers import identities
        return identities(self)

    def caption_ids(self):
        """The caption IDs alone, in the same order."""
        from .caption_answers import caption_ids
        return caption_ids(self)

    def untranslated(self):
        """IDs that show no translation; one object until one gets or loses its translation."""
        from .caption_answers import untranslated
        return untranslated(self)

    def _derived(self):
        """``{caption ID: the ID it was made from}`` for the captions that a cut or split made."""
        from .caption_answers import derived
        return derived(self)

    def faces(self, language):
        """``{face: (number of captions, the first one's ID)}``: how the captions look in one language."""
        from .caption_answers import faces
        return faces(self, language)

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
