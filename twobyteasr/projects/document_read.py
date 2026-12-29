"""Detached caption reads and JSON field ownership for a published Studio document.

Legacy project.cues still loans the canonical mutable list. Presentation reads
never obtain that list, including when a widget retains a row after an edit.
"""
from collections.abc import ItemsView, ValuesView, Mapping
from copy import deepcopy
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
    def __init__(self, lookup, materialize, candidates=None, count=None):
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
    def __bool__(self):return next(iter(self),_MISSING) is not _MISSING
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


def field_keys(root, name):
    base=getattr(root,'base',None) or root
    keys=set(root.state_keys if name=='studio_state' else base.metadata_blobs)
    if name=='generation_metadata' and root.translation_record_header() is not None:
        keys.add('translation_records')
        if 'translations' not in keys and any(text for text,_ in root._translation_changes()[0].values()):
            keys.add('translations')        # the first translation of a project that had none
    return keys


def root_entries(root, name):
    """``{key: frozen value}`` of one document field at a caption root.

    The same objects for the life of the root (base blobs: of the document), so
    a save reuses the text it encoded for them before.
    """
    from .studio_revisions import FrozenBlob, CaptionField
    cached=vars(root).setdefault('_field_entries',{})
    if name in cached:return cached[name]
    base=getattr(root,'base',None) or root
    blobs=base.state_blobs if name=='studio_state' else base.metadata_blobs
    shared=vars(base).setdefault('_frozen_blobs',{}).setdefault(name,{})
    structural=_HEAVY_STATE if name=='studio_state' else _HEAVY_META
    entries={}
    for key in field_keys(root,name):
        if key==EDIT_JOURNAL_KEY and name=='studio_state' and getattr(base,'history',None) is not None:
            entries[key]=history_entry(base)
        elif key not in blobs or (root is not base and key in structural):
            entries[key]=CaptionField(root,name,key)
        else:
            if key not in shared:shared[key]=FrozenBlob(blobs[key])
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


def _has_history(graph):
    return isinstance(graph,dict) and isinstance(graph.get('nodes'),dict)


class StudioState(dict):
    """``studio_state`` as an ordinary dictionary whose edit history stays packed until someone reads it.

    A history is by far the largest part of a much-cut project: 40 cuts through 5,000 captions are 90 MB of
    JSON and over 1 GB of dictionaries and lists. Copies of the state share its steps, which never change
    (2026-12-29; before, each copy, each undo after a jump and each opening wrote all of them out again).
    Whoever asks for the key itself gets the ordinary form, to keep and to change, as from any dictionary.
    """
    __slots__=('history',)

    def __init__(self,values=(),history=None):
        self.history=None
        dict.__init__(self,values.items() if isinstance(values,dict) and type(values) is not dict else values)
        if history is not None:self.hold(history)

    def hold(self,history):
        """Take the history of another state. Its nodes get new ones in place: not in that state's."""
        self[EDIT_JOURNAL_KEY]={**history,'nodes':dict(history['nodes'])} if _has_history(history) else history

    def peek(self,key,default=None):
        """A value to look at only; the history as it is held."""
        if key==EDIT_JOURNAL_KEY and self.history is not None:return self.history
        return dict.get(self,key,default)

    def rest(self):
        """An ordinary dictionary of everything but a packed history."""
        return {key:dict.__getitem__(self,key) for key in dict.__iter__(self) if key!=EDIT_JOURNAL_KEY or self.history is None}

    def detached(self,copy):
        """A copy that shares nothing anyone can change. ``copy`` copies plain values, and says what it refuses."""
        from .edit_journal import stored_graph
        return StudioState(copy(self.rest()),None if self.history is None else stored_graph(self.history,copy))

    def drop_history(self):
        self.history=None
        dict.pop(self,EDIT_JOURNAL_KEY,None)

    def __getitem__(self,key):
        value=dict.__getitem__(self,key)
        if value is not _MISSING:return value
        from .edit_journal import written_graph
        value=written_graph(self.history)
        dict.__setitem__(self,key,value)
        self.history=None
        return value

    def __setitem__(self,key,value):
        if key==EDIT_JOURNAL_KEY:
            from .edit_journal import packed
            self.history=value if packed(value) else None
            if self.history is not None:value=_MISSING
        dict.__setitem__(self,key,value)

    def __delitem__(self,key):
        dict.__delitem__(self,key)
        if key==EDIT_JOURNAL_KEY:self.history=None

    # The C methods of dict read the stored value itself.
    def __iter__(self):return dict.__iter__(self)
    def items(self):return ItemsView(self)
    def values(self):return ValuesView(self)
    def get(self,key,default=None):return self[key] if key in self else default

    def update(self,*args,**kw):
        for other in (*args,kw):
            if isinstance(other,StudioState) and other.history is not None:
                self[EDIT_JOURNAL_KEY]=other.history
                other=other.rest()
            for key,value in dict(other).items():self[key]=value

    def setdefault(self,key,default=None):
        if key not in self:self[key]=default
        return self[key]

    def pop(self,key,*default):
        if key not in self:return dict.pop(self,key,*default)
        value=self[key];del self[key]
        return value

    def popitem(self):
        if not self:raise KeyError('empty dictionary')
        key=next(reversed(self))
        return key,self.pop(key)

    def clear(self):
        self.history=None
        dict.clear(self)

    def copy(self):return StudioState(self.rest(),self.history)
    __copy__=copy

    def __deepcopy__(self,memo):return StudioState(deepcopy(self.rest(),memo),deepcopy(self.history,memo))

    def written(self):
        """An ordinary dictionary with everything, the history in the saved form. To read, not to change."""
        from .edit_journal import plain_graph
        return self.rest() if self.history is None else {**self.rest(),EDIT_JOURNAL_KEY:plain_graph(self.history)}

    def __reduce_ex__(self,protocol):return dict,(self.written(),)

    def __eq__(self,other):
        if isinstance(other,FieldDirectory):other=other.copy()
        if not isinstance(other,dict):return NotImplemented
        if dict.keys(self)!=other.keys():return False
        if any(dict.__getitem__(self,key)!=other[key] for key in dict.__iter__(self) if key!=EDIT_JOURNAL_KEY):return False
        if self.history is None and getattr(other,'history',None) is None:
            return dict.get(self,EDIT_JOURNAL_KEY)==other.get(EDIT_JOURNAL_KEY)
        from .edit_journal import plain_graph
        mine,theirs=self.peek(EDIT_JOURNAL_KEY),read_value_of(other,EDIT_JOURNAL_KEY)
        return mine==theirs or plain_graph(mine)==plain_graph(theirs)
    def __ne__(self,other):
        same=self.__eq__(other)
        return same if same is NotImplemented else not same
    __hash__=None
    def __or__(self,other):
        result=self.copy();result.update(other);return result
    def __ror__(self,other):
        result=StudioState(other);result.update(self);return result
    def __ior__(self,other):self.update(other);return self
    def __repr__(self):return repr(self.written())


def state_copy(state,without=()):
    """A shallow copy of a ``studio_state`` for a working project or a view, without these keys.

    ``dict(state)`` reads every value, and so writes the whole edit history out as lists and dictionaries:
    seconds, and several times the size of the file, for a copy that hardly ever looks at it."""
    if not isinstance(state,(StudioState,FieldDirectory)):return {key:state[key] for key in state if key not in without}
    result=StudioState({key:state[key] for key in state if key not in without and key!=EDIT_JOURNAL_KEY})
    if EDIT_JOURNAL_KEY in state and EDIT_JOURNAL_KEY not in without:result.hold(state.peek(EDIT_JOURNAL_KEY))
    return result


def split_history(state):
    """``(everything else, the history as it is held)`` of a ``studio_state``. The history is None when
    there is none in good form; a damaged one stays in the first part, as it is."""
    held=(state.peek(EDIT_JOURNAL_KEY) if isinstance(state,(StudioState,FieldDirectory))
          else state.get(EDIT_JOURNAL_KEY))
    if not _has_history(held):return dict(state.items()),None
    return {key:state[key] for key in state if key!=EDIT_JOURNAL_KEY},held


def history_entry(root):
    """What a save holds for the history the document had when it was opened; one object per document."""
    base=getattr(root,'base',None) or root
    entry=vars(base).get('_frozen_history')
    if entry is None:
        from .edit_journal import JournalFreezer
        entry=vars(base)['_frozen_history']=JournalFreezer().freeze(base.history)
    return entry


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
        self._journal_freezer = None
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
            return marshal.loads(self.blobs[key])
        return self.root.value(self.name,key)

    def peek(self,key,default=None):
        if self.released is not None:
            return read_value_of(self.released,key,default)
        if key in self.live:
            return self.live[key]
        if key==EDIT_JOURNAL_KEY and self.journal is not None:
            return self.journal
        if key not in self.read_cache:
            root=self.root
            # The opened document is read by caption ID too: decoding every receipt again
            # on the way back to it (undo) held the next repaint for 100 ms on 10,000 captions.
            if (key in self.structural and key in self and (root.parent is not None or
                    key!='cue_statuses' and (key!='translation_records' or root.translation_header is not None))):
                def whole():return root.field(self.name).get(key,{})
                if key=='translations':
                    value=IndexedDictionary(root.translation_at,whole,root.translation_keys,root.translation_count)
                elif key=='translation_records':
                    header=root.translation_record_header()
                    if header is None:return default
                    value=dict(header,records=IndexedDictionary(lambda k:root.translation_at(k,record=True),
                                                               lambda:whole().get('records',{}),lambda:root.translation_keys(record=True),
                                                               lambda:root.translation_count(record=True)))
                elif key=='caption_timeline':
                    if self._timeline_header is None or self._timeline_header[0] is not self.base:
                        self._timeline_header=self.base,marshal.loads(self.base.timeline_header)
                    value=dict(self._timeline_header[1])
                    value['instances']=IndexedDictionary(lambda k:root.row_state(k)[0],lambda:whole().get('instances',{}))
                    value['instances'].may_have_parents = root.may_have_parents
                    value['instances'].stored_parents = root.stored_parents
                elif key=='term_word_overrides':
                    value=IndexedDictionary(lambda k:root.row_state(k)[1],whole)
                else:
                    value=marshal.loads(self.blobs[key]) if key in self.blobs else {}
                    stack=[];step=root
                    while step.parent is not None:
                        stack.append(step);step=step.parent
                    for step in reversed(stack):value.update(step.statuses)
                self.read_cache[key]=value
                return value
            history=getattr(self.base,'history',None) if key==EDIT_JOURNAL_KEY and self.name=='studio_state' else None
            try:
                self.read_cache[key] = (self._decode(key) if history is None or key not in self
                                        else {**history,'nodes':dict(history['nodes'])})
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
            if key==EDIT_JOURNAL_KEY and self.journal is not None:
                # A plain reader gets (and may keep) the saved form.
                from .edit_journal import plain_graph
                value,self.journal = plain_graph(self.journal),None
                self.journal_serial += 1
            else:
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
        key=next(reversed(self.keys()))
        return key,self.pop(key)

    def clear(self):
        for key in list(self):del self[key]

    def copy(self):
        return state_copy(self) if self.name=='studio_state' else dict(self.items())
    __copy__=copy

    def __deepcopy__(self,memo):return deepcopy(self.copy(),memo)
    def __reduce_ex__(self,protocol):return dict,(dict(self.items()),)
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
            from .edit_journal import JournalFreezer
            if self._journal_freezer is None:self._journal_freezer=JournalFreezer()
            self.replacements[EDIT_JOURNAL_KEY]=self._journal_freezer.freeze(self.journal)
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
            values=self.root.field(self.name)
            values.update(self.live)
            if self.journal is not None:
                values[EDIT_JOURNAL_KEY]=self.journal
                self.journal=None
            for key in self.deleted:values.pop(key,None)
            self.released=values
            self.read_cache.clear()
        return self.released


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


def read_fields(project, name):
    data=getattr(project,name,{})
    if isinstance(data,FieldDirectory):
        view=getattr(data,'read_view',None)
        if view is None:
            view=data.read_view=ReadFields(data)
        return view
    return data


def read_records(project):
    meta=read_fields(project,'generation_metadata')
    container=meta.get('translation_records')
    return container.get('records',{}) if isinstance(container,Mapping) else {}


def read_value(project, name, key, default=None):
    if project is None:return default
    return read_value_of(getattr(project,name,{}),key,default)


def read_value_of(data, key, default=None):
    return data.peek(key,default) if isinstance(data,(FieldDirectory,StudioState)) else data.get(key,default)
