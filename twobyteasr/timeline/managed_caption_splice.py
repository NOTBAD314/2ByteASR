"""Localized add, delete and merge of independently owned captions."""
from copy import deepcopy
import marshal
from types import MappingProxyType

from PySide6.QtGui import QUndoCommand

from .caption_interval_tree import EditCost
from .caption_locks import CaptionWrites, begin_caption_edit
from .caption_revision import available, CaptionRevision, editable
from .studio_caption_timeline import KEY
from ..projects.studio_project import SubtitleProject
from ..projects.studio_revisions import RenderCueDTO
from ..projects.studio_runtime_state import state_for, DirtyDomain as D


def replace_rows(tree, operations, cost):
    if len(operations) > 1 and all(not children for _, children in operations):
        return tree.without_rows((key for key, _ in operations), cost)
    for anchor, children in operations:
        tree = tree.replace_row(anchor, children, cost)
    return tree


class ManagedSplice(QUndoCommand):
    def __init__(self, project, before, after, affected, name, selection, changed):
        super().__init__(name)
        self.project, self.caption_roots = project, (before, after)
        self.ids, self.changed = affected, changed
        runtime = state_for(project)
        self.old_epochs = {key: runtime.entity_epochs.get(key) for key in affected}
        runtime.entity_epoch_sequence += 1
        self.epoch = runtime.entity_epoch_sequence
        self.selection = runtime.selected_cue_id, selection
        self.hand_typed = None

    def _apply(self, forward):
        a, b = self.caption_roots if forward else self.caption_roots[::-1]
        runtime = state_for(self.project)
        selected = self.selection[int(forward)]
        if selected and b.tree.get_by_id(selected) is None:
            selected = ''
        dirty = D.CUE_MODEL|D.CUE_CONTENT|D.CUE_TIMING|D.TIMELINE_INDEX|D.TIMELINE_PIXELS|D.NATIVE_SUBTITLE|D.QC|D.AUTOSAVE
        if self.hand_typed:
            self.project.studio_state, self.project.generation_metadata       # both banks exist before the switch
        with runtime.transaction(self.project, action_id=self.text(), dirty=dirty, affected_cue_ids=self.ids,
                                 affected_ranges=self.caption_roots[1].dirty_ranges, selection_after=selected,
                                 studio_state_keys=self.hand_typed.keys if self.hand_typed else None,
                                 replace_cues=True, caption_switch=(a,b)):
            b.install(self.project, previous=a)
            if self.hand_typed:
                self.hand_typed.apply(self.project, forward)
            for key in self.ids:
                epoch = (self.epoch if b.tree.get_by_id(key) is not None else None) if forward else self.old_epochs[key]
                if epoch:
                    runtime.entity_epochs[key] = epoch
                else:
                    runtime.entity_epochs.pop(key,None)
        if self.changed and not runtime.has_subscribers:
            self.changed()

    def caption_writes(self):
        after = self.caption_roots[1].tree
        return CaptionWrites(self.ids, destinations=(row.speaker_id for key in self.ids
                                                     if (row := after.get_by_id(key)) is not None))

    def redo(self):
        if begin_caption_edit(self):
            self._apply(True)
    def undo(self): self._apply(False)


def prepare(project, action, ids, inserted, changed):
    owner = vars(project).get('_formal_owner')
    if not owner or not owner.studio_bound or owner.legacy or getattr(project, '_caption_preview_active', False):
        return None
    root = available(project)
    # translation_keys enumerates candidates, including the right-hand ID
    # from every split even when neither half has a translation: count real ones.
    if root is None:
        return None
    header = root.translation_record_header()
    translated = header is not None or root.translation_count() != 0
    # A merge derives one translation from its two parents. Texts without records become records first,
    # and that is a change of every other caption's: the ordinary command does it.
    if action == 'merge' and header is None and translated:
        return None
    base = getattr(root, 'base', root)
    if not len(root.tree) or base.overrides or 'review_confirmations' in root.state_keys:
        return None
    tree = root.tree
    def rank(key):
        return tree.original_ranks[key] if tree.original_ranks is not None else tree.row_number(key)
    old = [row for key in ids if (row := tree.get_by_id(key)) is not None]
    old.sort(key=lambda row: rank(row.id))
    if action == 'merge' and (len(old) != 2 or rank(old[1].id) != rank(old[0].id)+1):
        return None
    if action == 'delete' and not old:
        return None
    if action == 'add' and tree.get_by_id(inserted.id) is not None:
        return None

    if action == 'delete':
        # Removing a row derives no words, boundaries or new text. The
        # sealed before-tree already owns the exact undo values.
        children, boundaries, label, selection = (), {}, "Delete subtitles", None
    else:
        # Compute receipt derivation, language joining, text marks and validation
        # with the existing command over only the rows it owns.
        from .studio_commands import _splice_merge_adjacent, _splice_add
        from ..projects.document_read import read_value
        receipts = {r.id: value for r in old if (value := root.row_state(r.id)[0]) is not None}
        state = {KEY: dict(version=1, instances=deepcopy(receipts))} if KEY in root.state_keys else {}
        metadata = {'language':read_value(project,'generation_metadata','language',{})}
        if action == 'merge' and header is not None:
            metadata.update(
                translations={r.id: text for r in old if (text := root.translation_at(r.id)) is not None},
                translation_records=dict(header, records={
                    r.id: record for r in old if (record := root.translation_at(r.id, record=True)) is not None}))
        small = SubtitleProject(media=project.media, cues=[editable(r) for r in old],
                                render_settings={'_cue_domain':'timeline'}, studio_state=state,
                                generation_metadata=metadata)
        small.asr_evidence = root.evidence
        if action == 'merge':
            command = _splice_merge_adjacent(small, *small.cues, None)
        else:
            command = _splice_add(small, inserted, None)
        if command is None:
            return None
        children = tuple(RenderCueDTO.capture(cue) for cue in command._after_cues)
        boundaries = command._caption_after or {}
        label, selection = command.text(), command._selection_after
    if action == 'add':
        import bisect
        from dataclasses import replace
        # Beside its neighbour in time, also in a document whose captions are not in time order.
        timed = tree if tree.original_order is None else replace(tree, original_order=None, original_ranks=None)
        index = bisect.bisect_right(timed, (inserted.start_ms,inserted.end_ms,inserted.id),
                                    key=lambda r:(r.start_ms,r.end_ms,r.id))
        anchor = timed[min(index,len(tree)-1)]
        operations = [(anchor.id, (*children,anchor) if index<len(tree) else (anchor,*children))]
    else:
        operations = [(row.id,()) for row in reversed(old[1:])]
        operations.append((old[0].id,children))
    after = CaptionRevision()
    after.parent, after.base = root, base
    after.evidence, after.light, after.state_keys = root.evidence, root.light, root.state_keys
    after.start = after.end = 0
    after.locked = frozenset(tree.lanes)
    after.cost = EditCost()
    after.tree = replace_rows(tree,operations,after.cost)
    after.splice_operations = marshal.dumps([(key,[r.to_dict() for r in rows]) for key,rows in operations], 4)
    after.wire_geometry = after.statuses = MappingProxyType({})
    after.boundaries = MappingProxyType({key:marshal.dumps((value,None),2)
                                         for key,value in boundaries.items()})
    after.dirty_ranges = tuple((r.start_ms,r.end_ms) for r in (*old,*children))
    after.splice_ids = frozenset([r.id for r in old]+[r.id for r in children])
    if translated and action == 'delete':
        # The removed captions take their translations with them; every other one stays where it is.
        gone = [r.id for r in old if root.translation_at(r.id) is not None or root.translation_at(r.id, record=True) is not None]
        if gone:
            from .managed_caption_fields import RowTranslations
            from ..subtitle_rules.subtitle_translation import _now
            nothing = dict.fromkeys(gone)
            header = root.translation_record_header()
            after.metadata_patch = RowTranslations(root, after.tree, marshal.dumps((nothing, nothing, header), 4), _now())
    if action == 'merge' and header is not None:
        from .managed_caption_fields import RowTranslations
        from ..subtitle_rules import subtitle_translation as tr
        result = command._translation_states[1]
        view, bank = result.get(tr.RENDER_KEY) or {}, dict(result[tr.RECORDS_KEY])
        records = bank.pop('records')
        after.metadata_patch = RowTranslations(root, after.tree, marshal.dumps((
            {r.id: view.get(r.id) for r in old}, {r.id: records.get(r.id) for r in old}, bank), 4), tr._now())
    # 2026-12-23: a new caption lasts two seconds and mostly reaches into the next one. The
    # overlap rule reads the captions around the edit, as it does for a retimed caption.
    from .managed_handoffs import settled, _giving_way
    near = dict.fromkeys(row.id for row in children)
    near.update((key, None) for row in old for key in _giving_way(tree, row.id) if after.tree.get_by_id(key) is not None)
    final = settled(project, after.seal(), near, before=root)
    if final is not after:
        affected = after.splice_ids | final.splice_ids
        final.dirty_ranges = (*after.dirty_ranges, *final.dirty_ranges)
        final.splice_ids = affected
        after = final
    runtime = state_for(project)
    selected = selection or runtime.selected_cue_id
    if selected and after.tree.get_by_id(selected) is None:
        selected = after.tree[min(rank(selected),len(after.tree)-1)].id if len(after.tree) and tree.get_by_id(selected) else ''
    result = ManagedSplice(project,root,after.seal(),after.splice_ids,label,selected,changed)
    result.translation_history = action == 'merge' and header is not None
    if action == 'merge':
        from .hand_typed import HandedOn
        result.hand_typed = HandedOn(project, [(old, children)])
    return result


class ManagedIntervals(ManagedSplice):
    """Same entities at new intervals. Existing text drafts retain their epochs."""
    def journal_delta(self,project,changes):
        old,new=self.caption_roots
        records=[]
        for cid in self.ids:
            rank=old.tree.original_ranks[cid] if old.tree.original_ranks is not None else old.tree.row_number(cid)
            changes(old.tree.get_by_id(cid).to_dict(),new.tree.get_by_id(cid).to_dict(),['cues',rank],records)
            prior,fresh=old.row_state(cid),new.row_state(cid)
            for path,first,last in zip((['studio_state',KEY,'instances',cid],['studio_state','term_word_overrides',cid]),prior,fresh):
                if first is not None and last is not None:changes(first,last,path,records)
        return records

    def _apply(self,forward):
        a,b = self.caption_roots if forward else self.caption_roots[::-1]
        runtime = state_for(self.project)
        dirty = D.CUE_TIMING|D.TIMELINE_INDEX|D.TIMELINE_PIXELS|D.NATIVE_SUBTITLE|D.ADVANCED_PREVIEW|D.QC|D.AUTOSAVE
        with runtime.transaction(self.project,action_id=self.text(),dirty=dirty,affected_cue_ids=self.ids,
                affected_ranges=self.caption_roots[1].dirty_ranges,replace_cues=True,caption_switch=(a,b)):
            b.install(self.project,previous=a)
        from .rust_edit import travel
        travel(self, forward)
        if self.changed and not runtime.has_subscribers: self.changed()


def prepare_intervals(project,values,name,changed=None):
    """Update only touched DTOs and their word clocks on a managed timeline."""
    if not values or vars(project).get('render_settings',{}).get('_cue_domain')!='timeline': return None
    owner=vars(project).get('_formal_owner')
    if not owner or owner.legacy or not owner.studio_bound: return None
    root=available(project)
    if root is None:return None
    from .studio_caption_timeline import sync_caption_interval_words
    after=CaptionRevision()
    after.parent,after.base=root,getattr(root,'base',root)
    after.evidence,after.light,after.state_keys=root.evidence,root.light,root.state_keys
    after.start=after.end=0
    after.locked=frozenset(root.tree.lanes)
    after.cost=EditCost()
    operations=[];boundaries={};intervals=[]
    for key,(start,end,speaker) in values.items():
        row=root.tree.get_by_id(key)
        if row is None or end-start<50 or start<0:return None
        for left,right in ((row.start_ms,row.end_ms),(start,end)):
            # Neighbours with an authored editorial tail may also have to
            # change. Let their reconciliation transaction capture that edit.
            if any(r.id!=key and (r.start_ms < right and r.end_ms > left or
                    editable(r).transform.get('display_handoff',{}).get('successor_id')==key)
                    for r in root.tree.query_range(max(0,left-200),right+200)):
                return None
        cue=editable(row);cue.start_ms, cue.end_ms=int(start),int(end)
        cue.speaker_id=speaker or row.speaker_id
        cue.validate()
        mini=root._mini(key,*deepcopy(root.row_state(key)))
        sync_caption_interval_words(mini,cue,(row.start_ms,row.end_ms))
        boundaries[key]=marshal.dumps((mini.studio_state[KEY]['instances'].get(key),
                                       mini.studio_state['term_word_overrides'].get(key)),2)
        operations.append((key,(RenderCueDTO.capture(cue),)))
        intervals.extend(((row.start_ms,row.end_ms),(cue.start_ms,cue.end_ms)))
    after.tree=replace_rows(root.tree,operations,after.cost)
    after.splice_operations=marshal.dumps([(k,[r.to_dict() for r in rows]) for k,rows in operations],4)
    after.wire_geometry=after.statuses=MappingProxyType({})
    after.boundaries=MappingProxyType(boundaries)
    after.dirty_ranges=tuple(intervals)
    after.splice_ids=frozenset(values)
    after.seal()
    from .managed_handoffs import carries_further
    if carries_further(project,root,after,after.splice_ids):
        return None
    return ManagedIntervals(project,root,after,after.splice_ids,name,state_for(project).selected_cue_id,changed)
