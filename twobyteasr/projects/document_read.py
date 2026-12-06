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


def read_lookup(project):
    from .studio_runtime_state import state_for
    rt = state_for(project)
    return rt._view_by_id if getattr(rt, '_caption_tree', None) is not None else rt.cue_by_id


_MISSING = object()
_HEAVY_STATE = frozenset(('caption_timeline','term_word_overrides','cue_statuses'))
_HEAVY_META = frozenset(('translations','translation_records'))


class IndexedDictionary(dict):
    """Detached ID reads; enumeration explicitly asks for the complete schema map."""
    def __init__(self, lookup, materialize, candidates=None):
        self.candidates=candidates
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
    def __len__(self):return len(self.full())
    def keys(self):
        from collections.abc import KeysView
        return KeysView(self)
    def items(self):return ItemsView(self)
    def values(self):return ValuesView(self)
    def copy(self):return self.full().copy()
    def __deepcopy__(self,memo):return deepcopy(self.full(),memo)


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
        self.bind(root)

    def bind(self, root):
        previous_base=getattr(self,"base",None)
        self.root = root
        self.base = getattr(root, 'base', None) or root
        self.blobs = self.base.state_blobs if self.name == 'studio_state' else self.base.metadata_blobs
        self.structural = _HEAVY_STATE if self.name == 'studio_state' else _HEAVY_META
        changed = self.structural if root is not self.base else ()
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
        keys = set(root.state_keys if self.name == 'studio_state' else self.blobs)
        if self.name == 'generation_metadata' and root.translation_record_header() is not None:
            keys.add('translation_records')
        self.pinned = None
        self.frozen = {}
        from .studio_revisions import FrozenBlob, CaptionField
        self.source_field=CaptionField(root,self.name)
        for key in keys:
            if key in changed or key not in self.blobs:
                self.frozen[key] = CaptionField(root, self.name, key)
            else:
                self.frozen[key] = FrozenBlob(self.blobs[key])
        dict.clear(self)
        for key in (keys | self.live.keys())-self.deleted:
            dict.__setitem__(self,key,_MISSING)

    def _decode(self,key):
        if key not in self or key in self.deleted:
            raise KeyError(key)
        if key in self.blobs and (self.root is self.base or key not in self.structural):
            return marshal.loads(self.blobs[key])
        return self.root.field(self.name)[key]

    def peek(self,key,default=None):
        if self.released is not None:
            return self.released.get(key,default)
        if key in self.live:
            return self.live[key]
        if key not in self.read_cache:
            root=self.root
            if root.parent is not None and key in self.structural and key in self:
                def whole():return root.field(self.name).get(key,{})
                if key=='translations':
                    value=IndexedDictionary(root.translation_at,whole,root.translation_keys)
                elif key=='translation_records':
                    header=root.translation_record_header()
                    if header is None:return default
                    value=dict(header,records=IndexedDictionary(lambda k:root.translation_at(k,record=True),
                                                               lambda:whole().get('records',{}),lambda:root.translation_keys(record=True)))
                elif key=='caption_timeline':
                    value=marshal.loads(self.base.timeline_header)
                    value['instances']=IndexedDictionary(lambda k:root.row_state(k)[0],lambda:whole().get('instances',{}))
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
        if self.pinned is None:
            self.pinned=FieldChanges(self.source_field,
                                     tuple(sorted(self.replacements.items())),frozenset(self.deleted))
        return self.pinned

    def frozen_map(self, keys=None):
        from .studio_revisions import FrozenMap
        self.frozen_value()
        names=(self.keys() if keys is None else keys)
        return FrozenMap(tuple((key,self.replacements.get(key,self.frozen.get(key,FrozenMap())))
                               for key in sorted(names) if key not in self.deleted))

    def release(self):
        if self.released is None:
            values=self.root.field(self.name)
            values.update(self.live)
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
    data=getattr(project,name,{})
    return data.peek(key,default) if isinstance(data,FieldDirectory) else data.get(key,default)
