"""Exclusive ownership of a freshly opened document's formal-save revision.

Plain project constructors and importers may retain arbitrary nested aliases.
Only a loader-owned graph can promise that no such alias exists. Lending any
mutable document field to a compatibility reader retires that promise for the
session. Its formal saves use the existing deep comparison.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from functools import wraps
from operator import is_

from .document_read import FieldDirectory
from .studio_project import SubtitleProject

MUTABLE_FIELDS = frozenset((
    'cues', 'studio_state', 'generation_metadata', 'asr_evidence', 'media', 'media_pool',
    'video_tracks', 'audio_tracks', 'av_track_groups', 'speakers', 'styles', 'effects',
    'style_recipes', 'glossary_ids', 'edit_history', 'render_settings', 'original_outputs',
    'edit_sequence', '_edit_sequence_runtime',
))


class SaveOwner:
    def __init__(self):
        self.read_depth = 0
        self.legacy = False
        self.borrowed_caption_rows = False
        self.snapshot = None
        self.banks = {}
        self.exposed = set()
        self.field_signatures = {}
        self.cue_borrows = 0
        self.studio_bound = False
        self._evidence = {}
        self.watched = ()           # borrowed captions someone still holds (caption_reclaim)
        self.on_retire = None

    def watched_change(self):
        """Someone wrote to a caption borrowed before the managed document: publish that write.

        Asked before every managed edit and save."""
        if not self.watched or self.legacy or self.read_depth:return
        from marshal import dumps
        late = {cue.id for cue, data in self.watched if dumps(vars(cue), 2) != data}
        if not late:return
        from .studio_runtime_state import DirtyDomain as D, state_for
        project = self.project()
        self.retire()
        runtime = state_for(project)
        if runtime._active is None:
            with runtime.transaction(project, action_id='borrowed_caption_write', affected_cue_ids=late,
                                     dirty=D.CUE_MODEL|D.CUE_CONTENT|D.CUE_TIMING|D.CUE_STYLE|D.TIMELINE_INDEX|D.TIMELINE_PIXELS
                                     |D.NATIVE_SUBTITLE|D.ADVANCED_PREVIEW|D.QC|D.AUTOSAVE):
                pass

    def _lend_watched(self, project):
        """The caption list again, with the objects others still hold in their old places."""
        from marshal import dumps, loads
        rows = vars(project)['_caption_revision'].field('cues')
        places = {cue.id: i for i, cue in enumerate(rows)}
        for cue, data in self.watched:
            before = loads(data)
            i = places.get(before['id'])
            if i is None:continue
            written = {key: value for key, value in vars(cue).items() if value != before.get(key)} if dumps(vars(cue), 2) != data else {}
            for key, value in {**vars(rows[i]), **written}.items():setattr(cue, key, value)
            rows[i] = cue
        vars(project)['cues'] = rows

    def know_evidence(self, kind, subject, rows):
        self._evidence[kind] = subject, dict(rows)

    def knows_evidence(self, kind, subject, rows):
        """These recognition rows are the objects whose content ``subject`` holds.

        Comparing 10,000 rows by content took 30 ms of every edit. Editing code adds
        or replaces rows and never changes one in place (studio_revisions._frozen_evidence);
        a formal save still compares their content."""
        known = self._evidence.get(kind)
        return (known is not None and known[0] is subject and len(known[1]) == len(rows)
                and all(map(is_, rows.values(), map(known[1].get, rows))))

    @contextmanager
    def reading(self):
        self.read_depth += 1
        try:
            yield
        finally:
            self.read_depth -= 1

    def retire(self):
        if self.legacy:return
        self.legacy = True
        self.snapshot = None
        project = self.project()
        if self.watched and project is not None and 'cues' not in vars(project):self._lend_watched(project)
        self.watched = ()
        if project is not None:
            for name,bank in self.banks.items():
                vars(project).setdefault(name,bank.release())
        if self.on_retire is not None and self.studio_bound:self.on_retire()

    def lend(self, name=None):
        if self.read_depth:return
        if name == 'cues':
            self.cue_borrows += 1
            self.borrowed_caption_rows = True
        if not self.studio_bound or name is None or name in ('cues','studio_state','generation_metadata'):
            self.retire()
        else:
            self.exposed.add(name)

    def directory(self, project, name):
        root=vars(project).get('_caption_revision')
        if (not self.studio_bound or self.legacy or self.snapshot is None or root is None or 'cues' in vars(project)
                or name in vars(project) or (self.read_depth and name not in self.banks)):
            return None
        if name not in self.banks:
            self.banks[name]=FieldDirectory(root,name,self)
            if name == 'studio_state' and vars(project).get('_caption_view_state'):
                import marshal
                self.banks[name].update(marshal.loads(vars(project)['_caption_view_state']))
        return self.banks[name]

    def pin(self, project, *, deep=True):
        """Capture only previously lent non-caption fields; cue geometry stays pinned.

        ``deep=False`` trusts recognition rows it has seen before."""
        if self.snapshot is None or not self.studio_bound:return self.snapshot
        import marshal
        from .studio_revisions import FrozenBlob, RenderStyleDTO, SpeakerDTO, MediaDTO, freeze_json
        from .studio_project import borrowed_media_records
        from ..timeline.studio_edit_sequence import sequence_of
        graph={'media_pool','video_tracks','audio_tracks','av_track_groups'}
        values={}
        attrs=vars(project)
        sequence=None
        def record(item):
            raw=vars(item)
            schema=item.__dataclass_fields__
            return raw if raw.keys()==schema.keys() else {k:getattr(item,k) for k in schema}
        with self.reading():
            if self.exposed & graph:values.update(borrowed_media_records(project))
            for name in self.exposed-graph-{'edit_sequence','_edit_sequence_runtime'}:
                if name not in attrs:continue
                v=attrs[name]
                if name=='asr_evidence' and not deep and self.knows_evidence('pin',self.snapshot.asr_evidence,v):continue
                if name=='media':v=record(v)
                elif name in ('styles','speakers'):v=[record(row) for row in v]
                values[name]=v
            if self.exposed & {'edit_sequence','_edit_sequence_runtime'}:
                sequence=sequence_of(project)
                values['edit_sequence']=dict(record(sequence),segments=[record(s) for s in sequence.segments],
                    clip_candidates=[record(c) for c in sequence.clip_candidates],markers=[record(m) for m in sequence.markers])
            # A single C-level equality proof covers mutable non-caption fields
            # and exactly the bank keys that have real outstanding aliases.
            bank_inputs=[(name,id(bank.root),bank.live,bank.journal_serial,tuple(sorted(bank.deleted))) for name,bank in self.banks.items()]
            proof=marshal.dumps((values,bank_inputs),2)
            prior=getattr(self,'_last_pin',None)
            if prior is not None and prior[0] is self.snapshot and prior[1]==proof:return self.snapshot
            updates={}
            signatures=dict(self.field_signatures)
            for name,bank in self.banks.items():
                value=bank.frozen_value()
                if value!=getattr(self.snapshot,name):updates[name]=value
            for name,value in values.items():
                data=marshal.dumps(value,2)
                if signatures.get(name)==data:continue
                signatures[name]=data
                if name=='media':updates[name]=MediaDTO.capture(project.media)
                elif name in ('styles','speakers'):
                    dto=RenderStyleDTO if name=='styles' else SpeakerDTO
                    updates[name]=tuple(dto.capture(item) for item in attrs[name])
                elif name=='edit_sequence':updates[name]=FrozenBlob.capture(sequence.to_dict(borrow_lineage=True))
                elif name=='glossary_ids':updates[name]=tuple(value)
                elif name in ('effects','style_recipes','render_settings'):updates[name]=freeze_json(value)
                elif name in ('report_path','project_id','schema_version','created_at','updated_at'):updates[name]=value
                else:updates[name]=FrozenBlob(data)
            if updates:self.publish(replace(self.snapshot,**updates))
            self.field_signatures=signatures
            if 'asr_evidence' in values:self.know_evidence('pin',self.snapshot.asr_evidence,values['asr_evidence'])
            self._last_pin=self.snapshot,proof
            return self.snapshot

    def committed_clip(self, project, delta):
        if self.snapshot is None:
            return
        if delta.retained_razor or delta.action_id == 'video_keyframe':
            # Media alias checks run when a save is pinned. The edit does not
            # lend a caption row or need to re-encode the graph on the GUI.
            self.exposed.add('video_tracks')
            if delta.retained_razor:
                self.exposed.update(('audio_tracks', 'edit_sequence'))
            return
        root = delta.caption_revision
        if root is None:
            self.retire()
            return
        from .studio_revisions import CaptionField, FrozenBlob
        from .studio_project import borrowed_media_records
        from ..timeline.studio_edit_sequence import sequence_of
        state = root.render_state()
        from .studio_revisions import FrozenMap, freeze_json
        from marshal import loads
        view = vars(project).get('_caption_view_state')
        if view:
            state = FrozenMap(tuple(sorted({**dict(state.items), **{k:freeze_json(v) for k,v in loads(view).items()}}.items())))
        if delta.local_caption_state and not delta.affected_sequence_ids:
            # Text, translation or look of some captions: the media graph is the one already held.
            self.publish(replace(self.snapshot, generation=delta.revision, cues=root.tree,
                                 studio_state=state, generation_metadata=CaptionField(root, 'generation_metadata')))
            return
        self.publish(replace(self.snapshot, generation=delta.revision, cues=root.tree,
                             studio_state=state, generation_metadata=CaptionField(root, 'generation_metadata'),
                             edit_sequence=FrozenBlob.capture(sequence_of(project).to_dict(borrow_lineage=True)),
                             **{k:FrozenBlob.capture(v) for k,v in borrowed_media_records(project).items()}))

    def publish(self, snapshot):
        if not self.legacy:
            self.snapshot = replace(snapshot, content_token=object())


class OwnedProject(SubtitleProject):
    def __getattribute__(self, name):
        if name in MUTABLE_FIELDS:
            owner = object.__getattribute__(self, '__dict__').get('_formal_owner')
            if owner is not None:
                if name in ('studio_state','generation_metadata'):
                    directory = owner.directory(self,name)
                    if directory is not None:return directory
                owner.lend(name)
        return super().__getattribute__(name)

    def __setattr__(self, name, value):
        if name in self.__dataclass_fields__ or name == '_edit_sequence_runtime':
            owner = vars(self).get('_formal_owner')
            if owner is not None:
                owner.lend(name)
        super().__setattr__(name, value)

    def __copy__(self):
        owner = vars(self).get('_formal_owner')
        if owner is not None and not owner.read_depth:
            if not owner.studio_bound:owner.lend()
            if 'cues' in vars(self):owner.lend('cues')
            owner.exposed.update(MUTABLE_FIELDS-{'cues','studio_state','generation_metadata'})
        result = object.__new__(SubtitleProject)
        vars(result).update(vars(self))
        vars(result).pop('_formal_owner', None)
        if owner is not None and not owner.legacy:
            vars(result).update(owner.banks)
        return result

    def __deepcopy__(self, memo):
        from copy import deepcopy
        result = object.__new__(SubtitleProject)
        memo[id(self)] = result
        for key, value in vars(self).items():
            if key not in ('_formal_owner','_caption_evidence_view','_caption_paint_fence'):
                vars(result)[key] = deepcopy(value, memo)
        owner=vars(self).get('_formal_owner')
        if owner is not None and not owner.legacy:
            for name,bank in owner.banks.items():
                vars(result)[name]=bank.frozen_value().thaw()
        return result

    def validate(self, *, owned=False):
        owner=vars(self).get('_formal_owner')
        if owner is not None and owner.banks:owner.retire()
        return super().validate(owned=owned)

    def __eq__(self, other):
        if not isinstance(other, SubtitleProject):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__dataclass_fields__)


def capture_view_fields(project, values):
    """The save dialog owns these new viewport values and lends no model data."""
    from marshal import dumps, loads
    owner = vars(project).get('_formal_owner')
    if owner is None or owner.snapshot is None:
        project.studio_state.update(values)
        return
    if 'studio_state' in vars(project):
        owner.retire()
        project.studio_state.update(values)
        return
    from .studio_revisions import FrozenMap, freeze_json
    if 'studio_state' in owner.banks:
        owner.banks['studio_state'].update(values)
        return
    prior = vars(project).get('_caption_view_state')
    view = loads(prior) if prior else {}
    view.update(values)
    vars(project)['_caption_view_state'] = dumps(view, 2)
    state = dict(owner.snapshot.studio_state.items)
    state.update({k:freeze_json(v) for k,v in values.items()})
    owner.publish(replace(owner.snapshot, studio_state=FrozenMap(tuple(sorted(state.items())))))


def bind_studio_reader(project):
    owner=vars(project).get('_formal_owner')
    if owner is None or owner.legacy:return
    if owner.snapshot is None:
        from .project_open_preparation import prepare
        prepare(project)
    if vars(project).get('_caption_revision') is not None:
        owner.studio_bound=True


def own_loaded_project(project):
    """Called before the loader hands its first public reference to the caller."""
    project.__class__ = OwnedProject
    from weakref import ref
    owner = vars(project)['_formal_owner'] = SaveOwner()
    owner.project = ref(project)


def access(project):
    owner = vars(project).get('_formal_owner')
    return owner.reading() if owner is not None else nullcontext()


def reads_owned_project(function):
    """For a bounded internal read whose return value contains no live model fields."""
    @wraps(function)
    def run(project, *args, **kwargs):
        with access(project):
            return function(project, *args, **kwargs)
    return run
