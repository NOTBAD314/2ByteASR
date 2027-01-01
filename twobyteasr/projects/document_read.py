"""Detached caption reads and JSON field ownership for a published Studio document.

Legacy project.cues still loans the canonical mutable list. Presentation reads
never obtain that list, including when a widget retains a row after an edit.
"""
from collections.abc import ItemsView, ValuesView, Mapping
from copy import deepcopy
from itertools import islice
import marshal


def root_of(project):
    attrs = getattr(project, '__dict__', {})
    if 'cues' in attrs:
        return None
    return attrs.get('_caption_revision')


def published_root(project):
    """The caption root while it alone decides the captions and their translations.

    Once any code has borrowed the whole captions or metadata (the owner is retired), the
    borrowed copies are the truth and the root says nothing certain about translations."""
    root=root_of(project)
    owner=vars(project).get('_formal_owner') if root is not None else None
    return root if owner is not None and owner.studio_bound and not owner.legacy else None


def read_records_only(project):
    """Scalar/dataclass DTOs for counts, IDs, times and transcript statistics."""
    root=root_of(project)
    return root.tree if root is not None else getattr(project,'cues',()) if project is not None else ()


def read_cues(project):
    if project is None:
        return ()
    root = root_of(project)
    if root is None:
        return getattr(project, 'cues', ())
    from ..timeline.caption_revision import TimelineRows
    attrs = vars(project)
    cached = attrs.get('_caption_read_rows')
    if cached is None or cached.tree is not root.tree:
        cached = attrs['_caption_read_rows'] = TimelineRows(root.tree)
    return cached


def caption_list(project):
    """Every caption in the document's order, to read. A command that only looks at them does not borrow them: once
    borrowed, each later edit compares and copies them all (``caption_reclaim``)."""
    return project.cues if root_of(project) is None else list(read_cues(project))


def find_cue(rows, cue_id):
    """The caption ``cue_id`` in ``rows``; the fast caption path looks it up directly."""
    tree = getattr(rows, 'tree', None)
    if tree is not None and hasattr(tree, 'get_by_id'):
        from ..timeline.caption_revision import editable
        row = tree.get_by_id(cue_id)
        return editable(row) if row is not None else None
    return next((cue for cue in rows if cue.id == cue_id), None)


def lookup_for_runtime(runtime):
    return runtime._view_by_id if getattr(runtime,'_caption_tree',None) is not None else runtime.cue_by_id


class EvidenceReadView:
    """The recognizer's existing read API, scoped to the published document."""
    def __init__(self, project):
        self.project=project
        self.cues=read_cues(project)
        self.studio_state=read_fields(project,'studio_state')
        self.generation_metadata=read_fields(project,'generation_metadata')
    def __getattr__(self,name):return getattr(self.project,name)


def evidence_view(project):
    root=root_of(project)
    owner=vars(project).get('_formal_owner') if project is not None else None
    if root is None or owner is None or not owner.studio_bound:return project
    cache=vars(project).get('_caption_evidence_view')
    if cache is None or cache[0] is not root:
        cache=vars(project)['_caption_evidence_view']=(root,EvidenceReadView(project))
    return cache[1]


def read_cue_by_id(project, identity):
    root=root_of(project)
    if root is None:
        from ..timeline.studio_commands import cue_by_id
        return cue_by_id(project,identity)
    from ..timeline.caption_revision import editable
    row=root.tree.get_by_id(identity)
    if row is None:raise KeyError(identity)
    return editable(row)


def read_selected(project, identities):
    """These captions in document order."""
    root=root_of(project)
    if root is None:
        wanted=set(identities)
        return [cue for cue in getattr(project,'cues',()) if cue.id in wanted]
    from ..timeline.caption_revision import editable
    tree=root.tree
    return [editable(tree.get_by_id(key)) for key in
            sorted({key for key in identities if tree.get_by_id(key) is not None},key=tree.row_number)]


def read_lookup(project):
    from .studio_runtime_state import state_for
    rt = state_for(project)
    return rt._view_by_id if getattr(rt, '_caption_tree', None) is not None else rt.cue_by_id


_MISSING = object()
EDIT_JOURNAL_KEY = 'editor_branch_journal_v1'       # studio_revisions.EDIT_JOURNAL_KEY (imports this package late)
_HEAVY_STATE = frozenset(('caption_timeline','term_word_overrides','cue_statuses'))
_HEAVY_META = frozenset(('translations','translation_records'))


class IndexedDictionary(dict):
    """Detached ID reads; enumeration explicitly asks for the complete schema map."""
    def __init__(self, lookup, materialize, candidates=None, count=None, likely=None):
        self.likely=likely          # some IDs to try before all is read only to say that there is something
        self.candidates=candidates
        self.count=count            # the number of entries without decoding them; may answer None
        self.lookup=lookup
        self.materialize=materialize
        self._all=None

    def full(self):
        if self._all is None:self._all=self.materialize()
        return self._all

    def __getitem__(self,key):
        value=self.lookup(key)
        if value is None:raise KeyError(key)
        return value

    def get(self,key,default=None):
        value=self.lookup(key)
        return default if value is None else value

    def __contains__(self,key):return self.lookup(key) is not None
    def __iter__(self):
        if self.candidates is None:return iter(self.full())
        return (k for k in self.candidates() if self.lookup(k) is not None)
    def __bool__(self):
        if self._all is None and self.likely is not None and any(self.lookup(k) is not None for k in self.likely()):
            return True
        return next(iter(self),_MISSING) is not _MISSING
    def __len__(self):
        known=self.count() if self.count is not None and self._all is None else None
        return len(self.full()) if known is None else known
    def keys(self):
        from collections.abc import KeysView
        return KeysView(self)
    def items(self):return ItemsView(self)
    def values(self):return ValuesView(self)
    def copy(self):return self.full().copy()
    def __deepcopy__(self,memo):return deepcopy(self.full(),memo)


def _view_below(root):
    """The view that a caption revision is, or was made on; None on the opened document. Kept per revision."""
    steps = []
    while '_view_below' not in vars(root) and not hasattr(root, 'facts') and root.parent is not None:
        steps.append(root)
        root = root.parent
    found = root if hasattr(root, 'facts') else vars(root).get('_view_below')
    for step in steps:
        vars(step)['_view_below'] = found
    return found


def _text_written(root):
    """Whether a translation was written since the opened document or the view below. The bank it made stays, also
    when that caption is gone or its translation was cleared. Kept per revision."""
    steps = []
    while '_text_written' not in vars(root) and not hasattr(root, 'facts') and root.parent is not None:
        steps.append(root)
        root = root.parent
    found = vars(root).get('_text_written', False)
    for step in reversed(steps):
        patch = step.metadata_patch
        found = found or patch is not None and (
            getattr(patch, 'wrote_text_bank', False) or any(patch.narrow[0].values()))
        vars(step)['_text_written'] = found
    return found


def field_keys(root, name):
    base=getattr(root,'base',None) or root
    keys=set(root.state_keys if name=='studio_state' else base.metadata_blobs)
    if name == 'generation_metadata':
        keys.update(base.attachments)
        view=_view_below(root)
        if view is not None:                # a step made on a view adds to the banks of the view, not to those of the opening
            keys=keys-_HEAVY_META | view.facts.meta_banks
            if view is root:
                return keys
    if name=='generation_metadata' and root.translation_record_header() is not None:
        keys.add('translation_records')
        if 'translations' not in keys and _text_written(root):
            keys.add('translations')        # the first translation of a project that had none
    return keys


def _unchanged_banks(root):
    """Which base archives still represent this exact revision?

    Mirror CaptionRevision.field conservatively. Row edits lock all old
    lanes. A receipt patch, unlocked ripple or translation patch invalidates
    the corresponding archive for *all* its descendants, including branches.
    """
    chain = []
    while root.parent is not None and '_unchanged_banks' not in vars(root):
        chain.append(root)
        root = root.parent
    safe = vars(root).get('_unchanged_banks', _HEAVY_STATE | _HEAVY_META)
    for step in reversed(chain):
        if step.boundaries or step.statuses or not step.parent.tree.lanes.keys() <= step.locked:
            safe = safe - _HEAVY_STATE
        if step.metadata_patch is not None:
            safe = safe - _HEAVY_META
        vars(step)['_unchanged_banks'] = safe
    return safe


def root_entries(root, name):
    """``{key: frozen value}`` of one document field at a caption root.

    The same objects for the life of the root (base blobs: of the document), so
    a save reuses the text it encoded for them before.
    """
    from .studio_revisions import FrozenBlob, FrozenMap, CaptionField
    cached=vars(root).setdefault('_field_entries',{})
    if name in cached:return cached[name]
    base=getattr(root,'base',None) or root
    blobs=base.state_blobs if name=='studio_state' else base.metadata_blobs
    shared=vars(base).setdefault('_frozen_blobs',{}).setdefault(name,{})
    structural=(_HEAVY_STATE if name=='studio_state' else _HEAVY_META) - _unchanged_banks(root)
    entries={}
    for key in field_keys(root,name):
        if name == 'generation_metadata' and key in base.attachments:
            entries[key] = base.attachments[key]
        elif key not in blobs or (root is not base and key in structural):
            entries[key]=CaptionField(root,name,key)
        else:
            if key not in shared:
                shared[key] = blobs[key] if isinstance(blobs[key], FrozenMap) else FrozenBlob(blobs[key])
            entries[key]=shared[key]
    cached[name]=entries
    return entries


def field_map(value):
    """A pinned document field as one frozen entry per key (text is encoded and reused per key)."""
    from .studio_revisions import CaptionField, FieldChanges, FrozenMap
    source,deleted,replacements=((value.source,value.deleted,value.replacements)
                                 if isinstance(value,FieldChanges) else (value,(),()))
    if not isinstance(source,CaptionField) or source.key is not None or source.name not in ('studio_state','generation_metadata'):
        return value
    entries={key:item for key,item in root_entries(source.revision,source.name).items() if key not in deleted}
    entries.update(replacements)
    return FrozenMap(tuple(sorted(entries.items(),key=lambda pair:pair[0])))


def thawed_fields(value, *, skip=(), only=None):
    """A pinned document field as a plain dict the caller owns, without the keys in ``skip``.

    2026-12-23: whoever wanted the settings of a pinned document wrote its whole edit history
    out first and then dropped it (24 s for one volume change on a long project)."""
    from .studio_revisions import CaptionField, FrozenMap, thaw_json
    frozen = field_map(value)
    wanted = lambda key: key not in skip and (only is None or key in only)
    if not isinstance(frozen, FrozenMap):
        return {key: item for key, item in thaw_json(frozen).items() if wanted(key)}
    result, states = {}, {}
    for key, item in frozen.items:
        if not wanted(key):
            continue
        if isinstance(item, CaptionField) and item.name == 'studio_state' and item.key not in (None, EDIT_JOURNAL_KEY):
            root = item.revision
            if id(root) not in states:
                states[id(root)] = root.field('studio_state', history=False)
            result[key] = states[id(root)][item.key]
        else:
            result[key] = thaw_json(item)
    return result


def same_entry(left, right):
    """Do two frozen entries certainly hold the same value? (False only means: look closer.)"""
    from .studio_revisions import CaptionField, FrozenBlob
    if left is right:
        return True
    if type(left) is not type(right):
        return False
    if isinstance(left, FrozenBlob):
        return left.data == right.data
    if isinstance(left, CaptionField):
        return left.revision is right.revision and left.name == right.name and left.key == right.key
    return left is None or type(left) in (bool, int, float, str) and left == right


class FieldDirectory(dict):
    """A dict-compatible directory. Only requested keys are decoded.

    Reading via the public dict lends an ordinary writable value; its exact
    bytes are checked on capture. Explicit display reads use a separate copy.
    Unopened archive/translation fields are carried into saves by reference.
    """
    def __init__(self, root, name, owner):
        self.owner = owner
        self.name = name
        self.live = {}
        self.deleted = set()
        self.read_cache = {}
        self.signatures = {}
        self.replacements = {}
        self.released = None
        # The edit journal (studio_state only): packed nodes, see projects/edit_journal.py.
        # Outside ``live``, whose every byte is compared again by each capture.
        self.journal = None
        self._timeline_header = None
        self.journal_serial = 0
        self._journal_frozen = None
        self.bind(root)

    def bind(self, root):
        previous_base=getattr(self,"base",None)
        self.root = root
        self.base = getattr(root, 'base', None) or root
        self.blobs = self.base.state_blobs if self.name == 'studio_state' else self.base.metadata_blobs
        self.structural = _HEAVY_STATE if self.name == 'studio_state' else _HEAVY_META
        for key in self.structural:
            self.live.pop(key,None)
            self.replacements.pop(key,None)
            self.signatures.pop(key,None)
            self.deleted.discard(key)
        if self.base is previous_base:
            # These are read-only views of the same frozen blobs. Only the
            # revision-backed caption and translation fields can have changed.
            for key in self.structural:self.read_cache.pop(key,None)
        else:
            self.read_cache.clear()
        keys = field_keys(root,self.name)
        self.pinned = None
        from .studio_revisions import CaptionField
        self.source_field=CaptionField(root,self.name)
        self.frozen=root_entries(root,self.name)
        dict.clear(self)
        for key in (keys | self.live.keys() | ({EDIT_JOURNAL_KEY} if self.journal is not None else set()))-self.deleted:
            dict.__setitem__(self,key,_MISSING)

    def _decode(self,key):
        if key not in self or key in self.deleted:
            raise KeyError(key)
        if key in self.blobs and (self.root is self.base or key not in self.structural):
            if key == EDIT_JOURNAL_KEY and self.name == 'studio_state':
                from .edit_journal import live_graph
                return live_graph(self.blobs[key])
            return marshal.loads(self.blobs[key])
        if self.name == 'generation_metadata' and key in self.base.attachments:
            return self.base.attachments[key].thaw()
        return self.root.field(self.name, lazy=True)[key]

    def peek(self,key,default=None):
        if self.released is not None:
            return self.released.get(key,default)
        if key in self.live:
            return self.live[key]
        if key==EDIT_JOURNAL_KEY and self.journal is not None:
            return self.journal
        if key not in self.read_cache:
            root=self.root
            # The opened document is read by caption ID too: decoding every receipt again
            # on the way back to it (undo) held the next repaint for 100 ms on 10,000 captions.
            if (key in self.structural and key in self and (root.parent is not None or
                    root is not self.base or
                    key!='cue_statuses' and (key!='translation_records' or root.translation_header is not None))):
                def whole():
                    # These are individual structural fields, never a request
                    # for the saved undo graph. Preserve lazy attachment access.
                    return root.field(self.name, lazy=True, history=False).get(key, {})
                if key=='translations':
                    value=IndexedDictionary(root.translation_at,whole,root.translation_keys,root.translation_count)
                elif key=='translation_records':
                    header=root.translation_record_header()
                    if header is None:return default
                    value=dict(header,records=IndexedDictionary(lambda k:root.translation_at(k,record=True),
                                                               lambda:whole().get('records',{}),lambda:root.translation_keys(record=True),
                                                               lambda:root.translation_count(record=True)))
                elif key=='caption_timeline':
                    first=root
                    while first.parent is not None:first=first.parent
                    if self._timeline_header is None or self._timeline_header[0] is not first.timeline_header:
                        self._timeline_header=first.timeline_header,marshal.loads(first.timeline_header)
                    value=dict(self._timeline_header[1])
                    value['instances']=IndexedDictionary(lambda k:root.row_state(k)[0],lambda:whole().get('instances',{}),
                        likely=lambda:(row.id for row in islice(root.tree.query_range(float('-inf'),float('inf')),32)))
                    value['instances'].may_have_parents = root.may_have_parents
                    value['instances'].stored_parents = root.stored_parents
                elif key=='term_word_overrides':
                    value=IndexedDictionary(lambda k:root.row_state(k)[1],whole)
                else:
                    value=marshal.loads(self.blobs[key]) if key in self.blobs else {}
                    stack=[];step=root
                    while step.parent is not None:
                        stack.append(step);step=step.parent
                    if hasattr(step,'native_statuses'):value=step.with_statuses(value) or {}
                    for step in reversed(stack):value.update(step.statuses)
                self.read_cache[key]=value
                return value
            try:self.read_cache[key] = self._decode(key)
            except KeyError:return default
        return self.read_cache[key]

    def __getitem__(self,key):
        if self.released is not None:return self.released[key]
        if key in self.structural and key in self and not self.owner.legacy:
            # Returning a mutable structural bank permits retaining nested rows.
            # Retire before handing out the first live reference.
            self.owner.retire()
            return self.released[key]
        if key not in self.live:
            if key == EDIT_JOURNAL_KEY and self.name == 'studio_state' and key in self:
                # The history reads like the saved one and stays packed. Its nodes are
                # append-only: a writer assigns a new graph, nobody edits this one.
                value = self.peek(key)
                if isinstance(value, dict):
                    return value
            value = self._decode(key)
            dict.__setitem__(self,key,value)
            if isinstance(value,(dict,list)):
                self.live[key] = value
                self.signatures[key] = marshal.dumps(value,2)
            return value
        return self.live[key]

    def __setitem__(self,key,value):
        if self.released is not None:
            self.released[key]=value
            return
        dict.__setitem__(self,key,value)
        if key==EDIT_JOURNAL_KEY and self.name=='studio_state':
            from .edit_journal import well_formed
            if well_formed(value):
                self.journal = value
                self.journal_serial += 1
                for held in (self.live,self.signatures,self.read_cache):held.pop(key,None)
                self.deleted.discard(key)
                return
            self.journal = None
        self.live[key]=value
        self.deleted.discard(key)
        self.read_cache.pop(key,None)
        # An assignment of equal content can retain its immutable encoding.

    def __delitem__(self,key):
        if self.released is not None:
            del self.released[key]
            return
        dict.__delitem__(self,key)
        self.pinned=None
        self.deleted.add(key)
        if key==EDIT_JOURNAL_KEY:
            self.journal=None
            self.journal_serial += 1
        self.signatures.pop(key,None)
        self.live.pop(key,None)
        self.read_cache.pop(key,None)
        self.replacements.pop(key,None)

    def __iter__(self):
        return iter(self.released) if self.released is not None else dict.__iter__(self)

    def __len__(self):
        return len(self.released) if self.released is not None else dict.__len__(self)

    def __contains__(self,key):
        return key in self.released if self.released is not None else dict.__contains__(self,key)

    def keys(self):return self.released.keys() if self.released is not None else dict.keys(self)
    def items(self):return ItemsView(self)
    def values(self):return ValuesView(self)
    def get(self,key,default=None):
        try:return self[key]
        except KeyError:return default

    def update(self,*args,**kw):
        for k,v in dict(*args,**kw).items():self[k]=v

    def setdefault(self,key,default=None):
        if key not in self:self[key]=default
        return self[key]

    def pop(self,key,default=_MISSING):
        if key not in self:
            if default is _MISSING:raise KeyError(key)
            return default
        value=self[key];del self[key]
        return value

    def popitem(self):
        if not self:raise KeyError('empty dictionary')
        # A released EvidenceDirectory exposes a non-reversible KeysView.
        # Enumerate only keys, never load all attachments to find the last.
        keys = self.keys()
        key = next(reversed(keys if hasattr(keys, "__reversed__") else tuple(keys)))
        return key,self.pop(key)

    def clear(self):
        for key in list(self):del self[key]

    def copy(self):return dict(self.items())
    __copy__=copy

    def __deepcopy__(self,memo):return deepcopy(self.copy(),memo)
    def __reduce_ex__(self,protocol):return dict,(self.copy(),)
    def __eq__(self,other):return self.copy()==other
    def __ne__(self,other):return not self==other
    def __or__(self,other):return self.copy()|other
    def __ror__(self,other):return other|self.copy()
    def __ior__(self,other):self.update(other);return self
    def __repr__(self):return repr(self.copy())

    def structural_change(self):
        if self.deleted & self.structural:return True
        return any(key in self.structural and marshal.dumps(value,2)!=self.signatures.get(key)
                   for key,value in self.live.items()) or bool(self.structural & self.replacements.keys())

    def frozen_value(self):
        from .studio_revisions import FrozenMap,FrozenBlob
        from .studio_revisions import CaptionField, FieldChanges
        for key,value in self.live.items():
            packed=marshal.dumps(value,2)
            if self.signatures.get(key)!=packed:
                self.replacements[key]=FrozenBlob(packed)
                self.signatures[key]=packed
                self.pinned=None
        if self.journal is not None and self._journal_frozen!=self.journal_serial:
            from .edit_journal import freezer_of
            self.replacements[EDIT_JOURNAL_KEY]=freezer_of(self.owner).freeze(self.journal)
            self._journal_frozen=self.journal_serial
            self.pinned=None
        if self.pinned is None:
            self.pinned=FieldChanges(self.source_field,
                                     tuple(sorted(self.replacements.items())),frozenset(self.deleted))
        return self.pinned

    def frozen_map(self, keys=None, *, history=True):
        from .studio_revisions import FrozenMap
        self.frozen_value()
        names=(self.keys() if keys is None else keys)
        if not history:names=[key for key in names if key!=EDIT_JOURNAL_KEY]
        return FrozenMap(tuple((key,self.replacements.get(key,self.frozen.get(key,FrozenMap())))
                               for key in sorted(names) if key not in self.deleted))

    def release(self):
        if self.released is None:
            values=self.root.field(self.name, lazy=True, history=False)
            if self.name == 'studio_state' and EDIT_JOURNAL_KEY in self:
                values[EDIT_JOURNAL_KEY] = self.peek(EDIT_JOURNAL_KEY)
                self.journal=None
            values.update(self.live)
            for key in self.deleted:
                if key in values:
                    del values[key]
            self.released=values
            self.read_cache.clear()
        return self.released

    def snapshot_metadata(self, clone):
        """Detach the metadata bank, including any live in-place mutations."""
        from .recognition_evidence_store import EvidenceDirectory, with_attachments
        if self.released is not None:
            if isinstance(self.released, EvidenceDirectory):
                return self.released.snapshot(clone)
            return clone(self.released)
        refs = {k: v for k, v in self.base.attachments.items() if k in self and k not in self.live}
        inline = self.root.field(self.name, inline_only=True)
        inline.update(self.live)
        for key in self.deleted:
            inline.pop(key, None)
        return with_attachments(clone(inline), refs)


class ReadFields(dict):
    """Non-authoring lookup, including for old consumers testing isinstance(dict)."""
    def __init__(self, directory):
        self.directory=directory
        super().__init__(dict.fromkeys(directory.keys()))

    def __getitem__(self,key):
        value=self.directory.peek(key,_MISSING)
        if value is _MISSING:raise KeyError(key)
        return value

    def get(self,key,default=None):return self.directory.peek(key,default)
    def __iter__(self):return iter(self.directory)
    def __len__(self):return len(self.directory)
    def __contains__(self,key):return key in self.directory
    def keys(self):return self.directory.keys()
    def items(self):return ItemsView(self)
    def values(self):return ValuesView(self)


def _read_bank(project, name):
    # Before the first panel opens, a scoped command can request a field while inside access().
    owner = getattr(project, '__dict__', {}).get('_formal_owner')
    if owner is not None and owner.read_depth and name in ('studio_state', 'generation_metadata'):
        bank = owner.directory(project, name)
        if bank is not None:
            return bank
    return getattr(project, name, {})


def read_fields(project, name):
    data=_read_bank(project, name)
    if isinstance(data,FieldDirectory):
        view=getattr(data,'read_view',None)
        if view is None:
            view=data.read_view=ReadFields(data)
        return view
    return data


def read_records(project):
    """Translation records, by ID. Never borrow the writable metadata bank."""
    container = read_value(project, 'generation_metadata', 'translation_records')
    records = container.get('records') if isinstance(container, Mapping) else None
    return records if isinstance(records, Mapping) else {}


def read_value(project, name, key, default=None):
    if project is None:return default
    data=_read_bank(project, name)
    if data is None:return default
    return data.peek(key,default) if isinstance(data,FieldDirectory) else data.get(key,default)
