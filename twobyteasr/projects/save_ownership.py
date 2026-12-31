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


def _make_storable(groups):
    """A date or a path that a job noted becomes the text it is saved as. It stopped every save and recovery point."""
    from marshal import dumps
    from ..storage.atomic_files import storable
    for held in groups:
        for key, value in list(held.items()):
            try:
                dumps(value, 2)
            except ValueError:
                held[key] = storable(value)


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
        self.reader_journal = False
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

    def lend_reader_journal(self, project):
        """Before publication a compatibility reader can still request plain JSON.

        A document Studio has bound keeps its history packed (``edit_journal.set_aside``)."""
        if self.reader_journal:
            from .edit_journal import KEY, plain_graph
            state = vars(project).get('studio_state')
            if isinstance(state, dict) and KEY in state and not self.studio_bound:
                state[KEY] = plain_graph(state[KEY])
            self.reader_journal = False

    def retire(self):
        if self.legacy:return
        project = self.project()
        if project is not None and self.studio_bound and vars(project).get('_caption_revision') is not None:
            # The settings are asked for before the door closes: their directory hands
            # the history on as it is, the caption root would write every step out.
            self.directory(project, 'studio_state')
        self.legacy = True
        self.snapshot = None
        vars(self).pop('prepared_history', None)
        if project is not None:
            self.lend_reader_journal(project)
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
            if name == 'edit_sequence':
                self.watch_sequence_payload()

    def watch_sequence_payload(self):
        """The compatibility dict may lag the indexed sequence by many edits.

        Capture it once per actual loan, not on timeline reads. Replacing
        the dict invalidates the runtime or accompanies persist_sequence().
        """
        if getattr(self, 'rust', None) is None or self.legacy:
            return
        payload = vars(self.project()).get('edit_sequence')
        if getattr(self, '_sequence_payload', None) is not payload:
            import marshal
            self._sequence_payload = payload
            self._sequence_bytes = marshal.dumps(payload, 2)

    def directory(self, project, name):
        # 2026-12-23: inside a read (``access``) the first request used to get None, and the
        # project then unpacked the whole field into itself. A clip split did that: the captions
        # stayed "managed" but had no usable root any more, so every edit after it took the slow
        # path and nothing ever took them back.
        root=vars(project).get('_caption_revision')
        if (not self.studio_bound or self.legacy or self.snapshot is None or root is None or 'cues' in vars(project)
                or name in vars(project)):
            if self.studio_bound and not self.legacy and name in self.banks and name not in vars(project):
                # A read unpacked the captions. What was written to this field since they were
                # published, the history among it, is in the directory and nowhere else.
                return self.banks[name]
            return None
        if name not in self.banks:
            self.banks[name]=FieldDirectory(root,name,self)
            if name == 'studio_state':
                history = vars(self).pop('prepared_history', None)
                if history is not None and history[0] is (getattr(root, 'base', None) or root):
                    from .edit_journal import KEY
                    self.banks[name].read_cache[KEY] = history[1]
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
                    segment_lineage=sequence.lineage_records(borrow=True),
                    clip_candidates=[record(c) for c in sequence.clip_candidates],markers=[record(m) for m in sequence.markers])
            # A single C-level equality proof covers mutable non-caption fields
            # and exactly the bank keys that have real outstanding aliases.
            bank_inputs=[(name,id(bank.root),bank.live,bank.journal_serial,tuple(sorted(bank.deleted))) for name,bank in self.banks.items()]
            # Evidence can be tens of MB. Check it exactly once per pin, including
            # nested in-place edits. Reuse those same bytes for the detached save.
            evidence = marshal.dumps(values['asr_evidence'], 2) if 'asr_evidence' in values else None
            try:
                small = marshal.dumps(({k:v for k,v in values.items() if k != 'asr_evidence'}, bank_inputs), 2)
            except ValueError:
                _make_storable([*(bank.live for bank in self.banks.values()),
                                *(values[name] for name in ('studio_state','generation_metadata') if name in values)])
                small = marshal.dumps(({k:v for k,v in values.items() if k != 'asr_evidence'}, bank_inputs), 2)
            proof = (small, evidence)
            prior=getattr(self,'_last_pin',None)
            if prior is not None and prior[0] is self.snapshot and prior[1]==proof:return self.snapshot
            updates={}
            signatures=dict(self.field_signatures)
            for name,bank in self.banks.items():
                value=bank.frozen_value()
                if value!=getattr(self.snapshot,name):updates[name]=value
            for name,value in values.items():
                data = evidence if name == 'asr_evidence' else marshal.dumps(value, 2)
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
        from .studio_runtime_state import DirtyDomain, MEDIA_DOMAINS, SEQUENCE_DOMAINS
        graph = MEDIA_DOMAINS | (SEQUENCE_DOMAINS & ~DirtyDomain.TIMELINE_INDEX)
        if not delta.affected_sequence_ids and (delta.local_caption_state or not delta.dirty & graph):
            # Only captions changed: the media graph is the one already held.
            self.publish(replace(self.snapshot, generation=delta.revision, cues=root.tree,
                                 studio_state=state, generation_metadata=CaptionField(root, 'generation_metadata')))
            return
        film = {k:FrozenBlob.capture(v) for k,v in borrowed_media_records(project).items()}
        self.publish(replace(self.snapshot, generation=delta.revision, cues=root.tree,
                             studio_state=state, generation_metadata=CaptionField(root, 'generation_metadata'),
                             edit_sequence=FrozenBlob.capture(sequence_of(project).to_dict(borrow_lineage=True)), **film))
        for name in ('edit_sequence', *film):               # what ``pin`` remembers belongs to the state before
            self.field_signatures.pop(name, None)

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
                if owner.read_depth and (name == '_edit_sequence_runtime' or name in MUTABLE_FIELDS
                                         and name not in ('cues', 'studio_state', 'generation_metadata')):
                    owner.exposed.add(name)         # a jump installs its fields inside a read; the next save must see them
                owner.lend(name)
        super().__setattr__(name, value)
        if name == 'edit_sequence' and owner is not None and (not owner.read_depth or
                vars(self).get('_persisting_edit_sequence')):
            owner.watch_sequence_payload()

    def __copy__(self):
        owner = vars(self).get('_formal_owner')
        if owner is not None and owner.reader_journal:
            owner.lend_reader_journal(self)
        if owner is not None and not owner.read_depth:
            if not owner.studio_bound:owner.lend()
            if 'cues' in vars(self):owner.lend('cues')
            owner.exposed.update(MUTABLE_FIELDS-{'cues','studio_state','generation_metadata'})
            owner.watch_sequence_payload()
        result = object.__new__(SubtitleProject)
        vars(result).update(vars(self))
        vars(result).pop('_formal_owner', None)
        if owner is not None and not owner.legacy:
            vars(result).update(owner.banks)
        return result

    def __deepcopy__(self, memo):
        from copy import deepcopy
        owner = vars(self).get('_formal_owner')
        if owner is not None and owner.reader_journal:
            owner.lend_reader_journal(self)
        result = object.__new__(SubtitleProject)
        memo[id(self)] = result
        for key, value in vars(self).items():
            if key not in ('_formal_owner','_caption_evidence_view','_caption_paint_fence'):
                vars(result)[key] = deepcopy(value, memo)
        owner=vars(self).get('_formal_owner')
        if owner is not None and not owner.legacy:
            from .document_read import EDIT_JOURNAL_KEY, thawed_fields
            for name,bank in owner.banks.items():
                fields=thawed_fields(bank.frozen_value(),skip=(EDIT_JOURNAL_KEY,)) if name=='studio_state' else (
                    bank.frozen_value().thaw())
                if name=='studio_state' and EDIT_JOURNAL_KEY in bank:
                    # Its steps never change: the copy shares them, as copies off this path do.
                    fields[EDIT_JOURNAL_KEY]=deepcopy(bank.peek(EDIT_JOURNAL_KEY),memo)
                vars(result)[name]=fields
        return result

    def validate(self, *, owned=False):
        owner=vars(self).get('_formal_owner')
        if owner is not None and owner.reader_journal:
            owner.lend_reader_journal(self)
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
    if owner is None:return
    if owner.legacy:
        # Something borrowed the captions before the editor had them. Every edit would compare and
        # copy the whole project for the rest of the session (2026-12-23: a recovered autosave,
        # Q/W 700 ms); as a Studio document it gets its captions back at the first rest
        # (studio/caption_ownership).
        owner.studio_bound=True
        return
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
