"""Editorial grouping; never claims that grouped voices are one person."""
import copy
from dataclasses import asdict, replace
from time import perf_counter
from uuid import uuid4

UNIFIED = 'SUBTITLES'
BACKGROUND = 'GAME_BACKGROUND'
CATEGORIES = 'speaker_categories'


def normalized_speaker_mode(mode):
    return str(mode) if mode in {'moss','ecapa','filetrans','native','nemotron','diarizen'} else 'single'


def utterance_counts(rows):
    """Count unique pre-subtitle ASR utterances, not display cue fragments."""
    counts = {}
    for row in rows:
        label = str(row.get('speaker') or 'S00')
        unit = row.get('utterance_id') or row.get('source_utterance_id')
        key = str(unit) if unit is not None else (
            round(float(row['start'])*1000),round(float(row['end'])*1000),
            ''.join(str(row.get('text','')).split()))
        counts.setdefault(label,set()).add(key)
    return {label:len(values) for label,values in counts.items()}


def organize(project, selected, action, target=None):
    """Pure complete project result for one undoable explicit operation."""
    from .studio_project import SubtitleProject, StudioSpeaker
    result = SubtitleProject.from_dict(project.to_dict())
    selected = set(selected) & {s.id for s in result.speakers}
    state = result.generation_metadata.setdefault('speaker_organization',{})
    origins = state.setdefault('cue_origins',{})
    identities = state.setdefault('original_speakers',{})
    from .studio_project import speaker_record
    for speaker in result.speakers:identities.setdefault(speaker.id,speaker_record(speaker))
    for cue in result.cues:origins.setdefault(cue.id,cue.speaker_id)
    state.setdefault('decisions',{})
    if action == 'merge' and target not in {s.id for s in result.speakers}:
        raise ValueError('请选择仍存在的目标说话人。')
    if action == 'merge':selected.discard(target)
    destination = {'single':UNIFIED,'identity_delete':UNIFIED,'background':BACKGROUND}.get(action,target)
    if action in {'single','identity_delete','background','merge'} and selected:
        if destination not in {s.id for s in result.speakers}:
            result.speakers.append(StudioSpeaker(destination,name='统一字幕' if destination==UNIFIED else '游戏背景声'))
        for cue in result.cues:
            if cue.speaker_id in selected:cue.speaker_id=destination
        result.speakers=[s for s in result.speakers if s.id not in selected or s.id==destination]
    elif action == 'delete':
        state.setdefault('deleted_cues',[]).extend(asdict(c) for c in result.cues if c.speaker_id in selected)
        result.cues=[c for c in result.cues if c.speaker_id not in selected]
        result.speakers=[s for s in result.speakers if s.id not in selected]
    elif action in {'restore','main'}:
        for cue in result.cues:
            if cue.speaker_id not in selected:continue
            original=origins.get(cue.id,cue.speaker_id)
            cue.speaker_id=original
            if original not in {s.id for s in result.speakers}:
                result.speakers.append(StudioSpeaker(**identities.get(original,{'id':original})))
            state['decisions'][original]='main' if action=='main' else 'restored'
        used={c.speaker_id for c in result.cues}
        result.speakers=[s for s in result.speakers if s.id in used or s.id not in {UNIFIED,BACKGROUND}]
    elif selected:raise ValueError('未知的说话人整理操作')
    # A merge says into whom: captions put aside by a generated edit still have to find that person.
    for label in selected:state['decisions'][label]='merge:'+target if action=='merge' else action
    state['mode']='single' if action=='single' else state.get('mode','separated')
    valid={s.id for s in result.speakers}
    result.studio_state['speaker_track_order']=[s for s in result.studio_state.get('speaker_track_order',[]) if s in valid]
    result.validate()
    return result


def _path(project, label):
    """The speakers this one's captions went to, step by step; the last one has them today.

    That one is not in the roster when that speaker was deleted or is ignored."""
    present = {speaker.id for speaker in project.speakers}
    organization = project.generation_metadata.get('speaker_organization') or {}
    decisions, aliases = organization.get('decisions') or {}, organization.get('current_speaker_ids') or {}
    roles = (project.generation_metadata.get('speaker_recovery') or {}).get('roles') or {}
    path = [label]
    while label not in present:
        decision, role = str(decisions.get(label) or ''), str(roles.get(label) or '')
        if role.startswith('merge:'):
            label = role[6:]
        elif role == 'game':
            label = BACKGROUND
        elif role == 'ignore':
            break
        elif decision.startswith('merge:'):
            label = decision[6:]
        elif decision == 'merge':
            label = aliases.get(label)
        elif decision in {'single', 'identity_delete', 'background'}:
            label = BACKGROUND if decision == 'background' else UNIFIED
        else:
            break
        if not label or label in path:
            break
        path.append(label)
    return path


def present_owner(project, cue_id, label):
    """Who has the captions of ``label`` today; not in the roster when that speaker was deleted or is ignored."""
    now = _path(project, label)[-1]
    organization = project.generation_metadata.get('speaker_organization') or {}
    if (now in {UNIFIED, BACKGROUND} and now not in {speaker.id for speaker in project.speakers}
            and (organization.get('decisions') or {}).get(now) in {'restore', 'main'}):
        # The group was taken apart again. An older decision may still send its member back into it.
        origin = (organization.get('cue_origins') or {}).get(cue_id, now)
        owner = _path(project, origin)[-1]
        return origin if owner == now else owner
    return now


def rejoin_speakers(project, back, known):
    """Settle the speakers of captions that a generated edit had put aside and that came back to a draft.

    ``back``: ``(caption, the speaker it was put aside with, ids of the pieces it replaces)``; the caption
    already names its ``present_owner``. ``known``: the speakers as they were when it was put aside.
    Captions of a merged speaker can still be returned by 恢复原归属 or 拆开. An ignored speaker keeps
    them with the other ignored captions. A deleted speaker comes back with them. The draft's captions,
    state and metadata must be its own; what they hold is replaced, never changed."""
    from .studio_project import StudioSpeaker
    metadata = project.generation_metadata
    organization = metadata.get('speaker_organization') or {}
    roles = (metadata.get('speaker_recovery') or {}).get('roles') or {}
    present, paths = {speaker.id for speaker in project.speakers}, {}
    origins, remembered, returning, ignored = {}, {}, {}, {}
    for cue, previous, pieces in back:
        if cue.speaker_id != previous:
            origins[cue.id] = previous
        elif previous in present:
            continue
        for step in paths.get(previous) or paths.setdefault(previous, _path(project, previous)):
            if step not in present and str(roles.get(step) or '').startswith(('merge:', 'game', 'ignore')):
                remembered.setdefault(step, []).append((cue, pieces))
        label = cue.speaker_id
        if label in present:
            continue
        if roles.get(label) == 'ignore':
            ignored.setdefault(label, set()).add(cue.id)
        elif label not in returning:
            names = (metadata.get('speaker_names') or {}).get('entries') or {}
            record = (known.get(label) or (organization.get('original_speakers') or {}).get(label) or names.get(label)
                      or {'name': {UNIFIED: '统一字幕', BACKGROUND: '游戏背景声'}.get(label, '')})
            returning[label] = StudioSpeaker(**{**{key: value for key, value in record.items()
                                                   if key in StudioSpeaker.__dataclass_fields__}, 'id': label})
    if origins:
        metadata['speaker_organization'] = dict(
            organization, cue_origins={**origins, **(organization.get('cue_origins') or {})})
    if returning:
        for speaker in returning.values():speaker.validate()
        project.speakers = [*project.speakers, *returning.values()]
        order = project.studio_state.get('speaker_track_order')
        if order:
            project.studio_state['speaker_track_order'] = [*order, *(key for key in returning if key not in order)]
    for label, ids in ignored.items():
        # Also what a split had made of them before the speaker was ignored.
        remembered[label] += [(cue, ()) for cue in project.cues if cue.speaker_id == label and cue.id not in ids]
    if remembered:
        _remember_by_role(metadata, remembered, roles)
    if ignored:
        project.cues = [cue for cue in project.cues if cue.speaker_id not in ignored]


def _remember_by_role(metadata, captions, roles):
    """Where 说话人管理 looks for the captions of someone merged, set to game sound or ignored."""
    recovery = dict(metadata['speaker_recovery'])
    cache = dict(recovery.get('cue_cache') or {})
    for label, rows in captions.items():
        replaced = {key for _cue, pieces in rows for key in pieces}
        kept = {row['id']: row for row in cache.get(label) or () if row['id'] not in replaced}
        kept.update((cue.id, dict(asdict(cue), speaker_id=label)) for cue, _pieces in rows)
        cache[label] = list(kept.values())
    recovery.update(cue_cache=cache, ignored_cue_count=sum(
        len(rows) for key, rows in cache.items() if roles.get(key) == 'ignore'))
    metadata['speaker_recovery'] = recovery


def apply_new_project_policy(project):
    evidence = project.generation_metadata.get('speaker_recovery',{})
    # Keep finalized, edited caption text available before identities are grouped.
    # Raw ASR evidence is not an acceptable replacement for these captions.
    cache = evidence.setdefault('cue_cache',{})
    by_speaker = {}
    for cue in project.cues:
        by_speaker.setdefault(cue.speaker_id,[]).append(asdict(cue))
    cache.update(by_speaker)
    processing = evidence.get('processing', {})
    mode = normalized_speaker_mode(processing.get('mode'))
    # This policy only constructs NEW projects. Recognition-stage 'single'
    # bookmarks are retired; explicit editorial merges still use organize().
    if mode == 'single':
        mode = 'native'

    state = project.generation_metadata.setdefault('speaker_organization',{})
    state.update(mode=mode,threshold=int(state.get('threshold',10)),
        counting_unit='unique original ASR utterance before caption segmentation',
        utterance_counts=utterance_counts(evidence.get('raw_segments',[])))
    if mode in {'moss','nemotron','native','filetrans','diarizen'} or (
            mode == 'ecapa' and processing.get('preserve_detected_tracks')):
        # Explicit diarization labels have no automatic editorial host identity.
        # Keep every lane until an explicit, undoable editorial decision.
        state['needs_manual_host_selection']=len(project.speakers) > 1
        evidence['roles']={label:'unconfirmed' for label in evidence.get('roles',{})}
        evidence['needs_confirmation']=len(project.speakers) > 1
        for speaker in project.speakers:speaker.is_host=False
        return
    if mode == 'single':
        result=organize(project,[s.id for s in project.speakers],'single')
    else:
        counts=state['utterance_counts']; decisions=state.get('decisions',{})
        main={s.id for s in project.speakers if s.is_host or decisions.get(s.id)=='main'
              or counts.get(s.id,0)>state['threshold']}
        if not main:
            result=organize(project,[s.id for s in project.speakers],'single')
            result.generation_metadata['speaker_organization']['insufficient_sample']=True
        else:
            result=organize(project,[s.id for s in project.speakers if s.id not in main],'background')
    project.cues,project.speakers=result.cues,result.speakers
    project.generation_metadata=result.generation_metadata
    project.studio_state=result.studio_state


def organization_command(project, selected, action, target=None, changed=None, threshold=None):
    from PySide6.QtGui import QUndoCommand
    from .studio_runtime_state import state_for,DirtyDomain
    after=organize(project,selected,action,target)
    if threshold is not None:after.generation_metadata['speaker_organization']['threshold']=int(threshold)
    fields=('speakers','cues','generation_metadata','studio_state')
    before={k:copy.deepcopy(getattr(project,k)) for k in fields}
    desired={k:copy.deepcopy(getattr(after,k)) for k in fields}
    class Command(QUndoCommand):
        def __init__(self):super().__init__('批量整理说话人')
        def apply(self,data):
            with state_for(project).transaction(project,action_id='speaker_organization',
                    dirty=DirtyDomain.CUE_MODEL|DirtyDomain.CUE_STYLE|DirtyDomain.NATIVE_SUBTITLE
                          |DirtyDomain.ADVANCED_PREVIEW|DirtyDomain.PROJECT_METADATA|DirtyDomain.AUTOSAVE):
                for k,v in data.items():setattr(project,k,copy.deepcopy(v))
            if changed:changed()
        def redo(self):self.apply(desired)
        def undo(self):self.apply(before)
    return Command()


def merged_display_edges(project, original, destination, *, protected_cuts=(), decisions=None):
    """Only boundaries newly shared by the same speaker. Plan against old display geometry."""
    if isinstance(decisions,dict):
        # One-use prepared geometry belongs to this editor revision. No
        # template has been installed in the project before this call.
        edges = {}
        for key,(left,right,edge) in decisions.items():
            if left!=right and destination.get(left,left)==destination.get(right,right):
                edge[3]['display_handoff']['successor_speaker']=destination.get(right,right)
                edges[key]=edge
        return edges
    candidates = prepare_merge_edges(project,decisions=decisions,protected_cuts=protected_cuts,original=original)
    return merged_display_edges(project,original,destination,decisions=candidates)


def prepare_merge_edges(project, *, decisions=None, protected_cuts=(), original=None, uncovered=None):
    """Display edges a speaker edit closes: ``{cue id: (speaker, next speaker, edge)}``.

    A merge closes the gaps between two speakers that become one. Deleting a track passes
    ``uncovered(left, right)``: the gaps its captions used to fill."""
    from bisect import bisect_left
    from ..subtitle_rules.display_continuity import project_gap_plan, FINAL_HANDOFF_VERSION, reference_display_end_ms
    original = original or {}
    rows = {cue.id:cue for cue in project.cues}
    cuts = sorted(protected_cuts)
    edges = {}
    for decision in project_gap_plan(project) if decisions is None else decisions:
        if not decision['bridged']:
            continue
        key, next_key = decision['cue_id'], decision['successor_id']
        left,right = rows[key],rows[next_key]
        old_left,old_right = original.get(key,left.speaker_id),original.get(next_key,right.speaker_id)
        if old_left==old_right if uncovered is None else not uncovered(left,right):
            continue
        from ..subtitle_rules.display_continuity import display_boundary_reason
        if any(display_boundary_reason(c,edge,c.transform.get('display_timing_receipt')) for c,edge in ((left,'end'),(right,'start'))):
            continue
        cut = bisect_left(cuts,left.end_ms)
        if cut < len(cuts) and cuts[cut] <= right.start_ms:
            continue
        mark = dict(version=FINAL_HANDOFF_VERSION,base_display_interval_ms=[left.start_ms,reference_display_end_ms(left)],
                    display_interval_ms=[left.start_ms,right.start_ms],successor_id=right.id,reason='bounded_display_continuation',
                    speech_evidence_changed=False)
        edges[key] = old_left,old_right,(left.end_ms,left.transform,right.start_ms,{**left.transform,'display_handoff':mark})
    return edges


def speaker_edit_command(project, selected, *, target=None, category=None, rename='', label='', refreshed=None, gap_plan=None):
    """Prepare one reversible edit of speaker ownership or board membership."""
    from PySide6.QtGui import QUndoCommand
    from .studio_project import speaker_record
    from .studio_runtime_state import DirtyDomain, state_for
    from ..diagnostics.event_log import emit

    started = perf_counter()
    state = state_for(project)
    operation_id = uuid4().hex
    speakers = {speaker.id: speaker for speaker in project.speakers}
    selected = (set(selected) & speakers.keys()) - {target, BACKGROUND, UNIFIED}
    previous_categories = project.studio_state.get(CATEGORIES)
    categories = dict(previous_categories or {})
    before_speakers = project.speakers
    after_speakers = before_speakers
    changes = {}
    before_org = project.generation_metadata.get('speaker_organization')
    after_org = before_org
    before_order = project.studio_state.get('speaker_track_order')
    after_order = before_order
    if target:
        if not selected or target not in speakers or target in {BACKGROUND, UNIFIED}:
            return None
        after_speakers = [replace(speaker, name=rename) if speaker.id == target and rename else speaker
                          for speaker in before_speakers if speaker.id not in selected]
        changes = {cue.id: cue.speaker_id for cue in project.cues if cue.speaker_id in selected}
        before = before_org or {}
        origins = dict(before.get('cue_origins', {}))
        for cue_id, speaker_id in changes.items():
            origins.setdefault(cue_id, speaker_id)
        identities = dict(before.get('original_speakers', {}))
        for speaker_id in selected:
            identities.setdefault(speaker_id, speaker_record(speakers[speaker_id]))
            categories.pop(speaker_id, None)
        decisions = {**before.get('decisions', {}), **dict.fromkeys(selected, 'merge')}
        aliases = {key: target if value in selected else value
                   for key, value in before.get('current_speaker_ids', {}).items()}
        aliases.update(dict.fromkeys(selected, target))
        after_org = dict(before, cue_origins=origins, original_speakers=identities,
                         decisions=decisions, current_speaker_ids=aliases)
        after_order = [key for key in before_order if key not in selected] if before_order is not None else None
    else:
        selected = {key for key in selected if (previous_categories or {}).get(key) != category}
        if not selected:
            return None
        for key in selected:
            if category:
                categories[key] = category
            else:
                categories.pop(key, None)
    edges = merged_display_edges(project,changes,dict.fromkeys(selected,target),decisions=gap_plan) if target else {}
    affected = tuple(changes.keys() | edges.keys()) if target else tuple(cue.id for cue in project.cues if cue.speaker_id in selected)
    prepare_ms = (perf_counter() - started) * 1000

    def write(container, key, value):
        if value is None:
            container.pop(key, None)
        else:
            container[key] = value

    class Command(QUndoCommand):
        def journal_delta(self, doc, compare):
            # This command owns these paths on formal and compatibility projects.
            # Retain list ranks for history checkout, without walking ASR evidence.
            out = []
            prior, updated = [], []
            for rank,cue in enumerate(doc.cues):
                if cue.id not in changes and cue.id not in edges:
                    continue
                old_sp = changes.get(cue.id,cue.speaker_id)
                if cue.id in edges:
                    a,b,c,d = edges[cue.id]
                    prior.append([rank,cue.id,old_sp,a,b.get('display_handoff')])
                    updated.append([rank,cue.id,cue.speaker_id,c,d['display_handoff']])
                else:
                    prior.append([rank,cue.id,old_sp])
                    updated.append([rank,cue.id,cue.speaker_id])
            if prior:
                out.append([['cues'],prior,updated,'speaker_fields_v1'])
            compare([speaker_record(x) for x in before_speakers],
                    [speaker_record(x) for x in after_speakers], ['speakers'],out)
            for key, container, old, new in (
                    (CATEGORIES,'studio_state',previous_categories,categories),
                    ('speaker_track_order','studio_state',before_order,after_order),
                    ('speaker_organization','generation_metadata',before_org,after_org)):
                if old is None or new is None:
                    if old is not new:
                        out.append([[container,key],[] if old is None else [old],[] if new is None else [new]])
                else:
                    compare(old,new,[container,key],out)
            return out

        error = ''

        def apply(self, forward):
            revision = state.revision
            commit_start = perf_counter()
            stage = dict(project_id=project.project_id, operation_id=operation_id, revision=revision,
                         source_ids=sorted(selected), target_type='speaker' if target else 'category',
                         target_id=target or category or 'main', affected_cues=len(affected),
                         prepare_ms=round(prepare_ms, 2), direction='redo' if forward else 'undo')
            old_speakers = project.speakers
            # Stage only affected cue objects. This also preserves the previous
            # revision used by background recognition and autosave.
            old_cues = project.cues
            new_cues = list(old_cues) if affected and target else old_cues
            for rank,cue in enumerate(old_cues) if target else ():
                fields = {}
                if cue.id in changes:
                    fields['speaker_id'] = target if forward else changes[cue.id]
                if cue.id in edges:
                    old_end,old_transform,new_end,new_transform = edges[cue.id]
                    fields.update(end_ms=new_end if forward else old_end,transform=new_transform if forward else old_transform)
                if fields:
                    row = cue.with_interval(cue.start_ms,fields.get("end_ms",cue.end_ms))
                    vars(row).update(fields)
                    new_cues[rank] = row
            dirty = DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE
            if target:
                dirty |= (DirtyDomain.CUE_MODEL | DirtyDomain.CUE_STYLE | DirtyDomain.QC
                          | DirtyDomain.TIMELINE_INDEX | DirtyDomain.TIMELINE_PIXELS
                          | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW)
            try:
                with state.transaction(project, action_id='speaker_edit', dirty=dirty,
                        affected_cue_ids=affected, snapshot_cues=False,
                        studio_state_keys=(CATEGORIES, 'speaker_track_order'),
                        generation_metadata_keys=('speaker_organization',)):
                    project.speakers = after_speakers if forward else before_speakers
                    project.cues = new_cues
                    write(project.studio_state, CATEGORIES, categories if forward else previous_categories)
                    write(project.studio_state, 'speaker_track_order', after_order if forward else before_order)
                    write(project.generation_metadata, 'speaker_organization', after_org if forward else before_org)
            except (ValueError, TypeError, KeyError, RuntimeError) as exc:
                project.speakers, project.cues = old_speakers, old_cues
                state.reindex_cues(project)
                self.error = str(exc)
                self.setObsolete(True)
                emit('studio.speaker_edit', result='failed', rolled_back=True, **stage)
                return
            committed = perf_counter()
            if refreshed is not None:
                refreshed()
            emit('studio.speaker_edit', result='success', **stage,
                 commit_ms=round((committed-commit_start)*1000, 2),
                 refresh_ms=round((perf_counter()-committed)*1000, 2),
                 commits=state.revision-revision, refreshes=int(refreshed is not None), autosave_requests=1)

        def redo(self):
            self.apply(True)

        def undo(self):
            self.apply(False)

    return Command(label)
