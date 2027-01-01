"""One entered caption split shares the same two-root undo contract as a ripple."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
import marshal
from types import MappingProxyType,SimpleNamespace
from PySide6.QtGui import QUndoCommand

from .caption_interval_tree import EditCost
from .caption_locks import CaptionWrites, begin_caption_edit
from .caption_revision import CaptionRevision, available, editable
from .studio_caption_timeline import KEY
from ..projects.studio_project import SubtitleProject
from ..projects.studio_revisions import RenderCueDTO
from ..projects.studio_runtime_state import state_for, DirtyDomain as D


@dataclass(frozen=True,eq=False)
class SplitTranslations:
    before: CaptionRevision
    geometry: object
    parent: object
    left: object
    right: object
    small: bytes
    stamp: str

    @property
    def added_ids(self):return (self.right.id,)

    @property
    def changed_ids(self):return (self.left.id,self.right.id)

    def record_header(self):
        # The mini transaction already captured the exact delivery timestamp
        # and bounded split history. Keep lazy reads and saved metadata equal.
        stored=marshal.loads(self.small).get('translation_records')
        return {k:v for k,v in stored.items() if k!='records'} if stored else None

    @cached_property
    def narrow(self):
        state=marshal.loads(self.small)
        return state.get('translations') or {}, (state.get('translation_records') or {}).get('records',{}), {}

    @cached_property
    def wrote_text_bank(self):
        # Even an intentionally empty translation has a render view.
        return marshal.loads(self.small).get('translations') is not None

    @property
    def creates_records(self):
        return self.before.translation_record_header() is None and bool(self.narrow[1])

    @cached_property
    def result(self):
        from ..subtitle_rules.subtitle_translation import split_snapshot
        meta=self.before.field('generation_metadata', inline_only=True)
        p=SimpleNamespace(generation_metadata=meta,cues=self.before.tree)
        _,after=split_snapshot(p,self.parent,self.left,self.right,stamp=self.stamp)
        for k,v in after.items():
            if v is None:meta.pop(k,None)
            else:meta[k]=v
        return marshal.dumps(meta,2),MappingProxyType({})


class CaptionSplitCommand(QUndoCommand):
    def __init__(self,project,before,after,ids,changed,hand_typed):
        super().__init__('Split subtitle')
        self.project,self.caption_roots,self.ids,self.changed=project,(before,after),ids,changed
        rt=state_for(project)
        self.old_epochs={key:rt.entity_epochs.get(key) for key in ids}
        rt.entity_epoch_sequence+=1
        self.epoch=rt.entity_epoch_sequence
        self._after_cues=[editable(after.tree.get_by_id(key)) for key in ids]
        self._before_cues=[editable(before.tree.get_by_id(ids[0]))]
        self.hand_typed=hand_typed

    def _apply(self,forward):
        project=self.project;rt=state_for(project)
        a,b=self.caption_roots if forward else self.caption_roots[::-1]
        dirty=D.CUE_MODEL|D.CUE_CONTENT|D.CUE_TIMING|D.TIMELINE_INDEX|D.TIMELINE_PIXELS|D.NATIVE_SUBTITLE|D.QC|D.AUTOSAVE
        selected=rt.selected_cue_id
        if not forward and selected==self.ids[1]:selected=self.ids[0]
        if self.hand_typed:project.studio_state,project.generation_metadata      # both banks exist before the switch
        with rt.transaction(project,action_id='Split subtitle',dirty=dirty,affected_cue_ids=self.ids,
                affected_ranges=self.caption_roots[1].dirty_ranges,selection_after=selected,
                studio_state_keys=self.hand_typed.keys or None,replace_cues=True,caption_switch=(a,b)):
            b.install(project,previous=a)
            self.hand_typed.apply(project,forward)
            for key in self.ids:
                epoch=self.epoch if forward else self.old_epochs[key]
                if epoch:rt.entity_epochs[key]=epoch
                else:rt.entity_epochs.pop(key,None)
        project.__dict__.setdefault('_pending_translation_intents',[]).append((a,b))
        if self.changed and not rt.has_subscribers:self.changed()

    def undo(self):self._apply(False)
    def caption_writes(self):
        return CaptionWrites(self.ids, destinations=(cue.speaker_id for cue in self._after_cues))

    def redo(self):
        if begin_caption_edit(self):
            self._apply(True)


def prepare_split(project,identity,point,left_text,right_text,changed):
    owner=vars(project).get('_formal_owner')
    if owner is None or not owner.studio_bound or owner.legacy:return None
    before=available(project)
    if before is None:return None
    row=before.tree.get_by_id(identity)
    if row is None:raise KeyError(identity)
    if not row.start_ms<point<row.end_ms:raise ValueError('split position must be inside the cue')
    from ..subtitle_rules import subtitle_translation as tr
    from .studio_commands import _splice_split
    parent=editable(row);receipt,override=before.row_state(identity)
    mini_state=before._mini(identity,receipt,override).studio_state
    if KEY not in before.state_keys:mini_state.pop(KEY)
    value=before.translation_at(identity)
    meta={'translations':{identity:value}} if value is not None else {}
    header=before.translation_record_header()
    if header is not None:
        record=before.translation_at(identity,record=True)
        meta['translation_records']=dict(header,records={identity:record} if record is not None else {})
    mini=SubtitleProject(media=project.media,cues=[parent],studio_state=mini_state,generation_metadata=meta,
                         render_settings={'_cue_domain':'timeline'})
    mini.asr_evidence=before.evidence
    stamp=tr._now()
    work=_splice_split(mini,parent,point,left_text,right_text,None,stamp=stamp)
    left,right=(RenderCueDTO.capture(cue) for cue in work._after_cues)
    result=CaptionRevision()
    result.parent=before;result.base=getattr(before,'base',before)
    result.start=result.end=point
    result.locked=frozenset(before.tree.lanes)
    result.evidence,result.light=before.evidence,before.light
    result.cost=EditCost()
    result.tree=before.tree.replace_row(identity,(left,right),result.cost)
    result.dirty_ranges=((row.start_ms,row.end_ms),)
    result.split_ids=(left.id,right.id)
    result.wire_geometry=MappingProxyType({identity:marshal.dumps([left.to_dict(),right.to_dict()],4)})
    result.state_keys=before.state_keys
    result.boundaries=MappingProxyType({key:marshal.dumps((r,override if key==identity else None),2)
                                       for key,r in (work._caption_after or {}).items()})
    result.statuses=MappingProxyType({})
    from .managed_handoffs import carries_further
    if carries_further(project,before,result,result.split_ids):return None
    result.metadata_patch=SplitTranslations(before,result.tree,row,left,right,marshal.dumps(work._translation_states[1],2),stamp)
    from .hand_typed import HandedOn
    return CaptionSplitCommand(project,before,result.seal(),(left.id,right.id),changed,HandedOn(project,[((row,),(left,right))]))
