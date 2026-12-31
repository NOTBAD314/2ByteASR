"""Detached plans for changes of track membership and subtitle import."""
from copy import deepcopy
from types import SimpleNamespace
from ..projects.document_read import read_fields,read_cues
from ..projects.edit_journal import changes
from ..projects.studio_project import borrowed_record
from ..projects.studio_runtime_state import DirtyDomain as D,state_for
from ..projects.speaker_names import ensure_speaker_names


def _require(test):
    if not test:
        raise ValueError('轨道内容已变化，请重新选择')


def _limited(project,cmd):
    tracks=[*project.video_tracks,*project.audio_tracks]
    _require([(t.id,t.soloed) for t in tracks if t.soloed]==cmd.solo_flags)
    _require(all(t.id!=cmd.lane.id for t in tracks))
    _require(all(a.asset_id!=cmd.asset.asset_id for a in project.media_pool))
    state=read_fields(project,'studio_state')
    _require(all(state.get(k)==v for k,v in cmd.settings.items()))
    rows=[]
    for key in ('audio_tracks','video_tracks'):
        for i,track in enumerate(getattr(project,key)):
            if track.soloed:
                changes(True,False,[key,i,'soloed'],rows)
    for key,entry in (('media_pool',cmd.asset),('audio_tracks',cmd.lane)):
        rows.append([[key],[],[deepcopy(borrowed_record(entry))],len(getattr(project,key))])
    changes({k:state[k] for k in cmd.settings if k in state},
            dict(project_gain_db=0.,audio_solo_track_ids=[cmd.lane.id]),['studio_state'],rows)
    return rows,D.MEDIA_POOL|D.AUDIO_TRACKS|D.ASSET_CATALOG|D.AUDIO_GAIN|D.AUTOSAVE|D.TIMELINE_PIXELS


def _import(project,cmd):
    from ..projects.subtitle_import import IMPORT_KEY
    if cmd.legacy is not None:
        return None
    _require(cmd.expected_revision==state_for(project).revision)
    plan=cmd.plan
    old=read_cues(project)
    if not plan.cues:
        raise ValueError('字幕导入为空')
    _require(not any(row.id in cmd.ids for row in old))
    _require(cmd.track_ids.isdisjoint(s.id for s in project.speakers))
    meta=read_fields(project,'generation_metadata')
    state=read_fields(project,'studio_state')
    _require(meta.get(IMPORT_KEY)==cmd.before_imports and state.get('speaker_track_order')==cmd.before_order)
    rows=[]
    if plan.replace_track_id:
        _require([(i,row) for i,row in enumerate(old) if row.speaker_id==plan.replace_track_id]==cmd.removed)
    for i,cue in reversed(cmd.removed):
        rows.append([['cues'],[deepcopy(borrowed_record(cue))],[],i])
    imported=deepcopy(plan.cues)
    for cue in imported:
        cue.validate()
    _require({c.id for c in imported}==cmd.ids and len(imported)==len(cmd.ids))
    rows.append([['cues'],[],[borrowed_record(c) for c in imported],len(old)-len(cmd.removed)])
    speakers=deepcopy([*project.speakers,*plan.speakers])
    if plan.replace_track_id:
        target=next(s for s in speakers if s.id==plan.replace_track_id)
        _require(target.name==cmd.before_name)
        target.name=plan.replacement_name
    before={k:deepcopy(meta[k]) for k in ('speaker_names',IMPORT_KEY) if k in meta}
    after=deepcopy(before)
    ensure_speaker_names(SimpleNamespace(project_id=project.project_id,generation_metadata=after,
                        cues=plan.cues,speakers=[s for s in speakers if s.id in cmd.named_tracks]))
    imports=after.setdefault(IMPORT_KEY,{'version':1})
    for name,value in (('tracks',plan.tracks),('instances',plan.instances),('cues',plan.cue_sources)):
        imports.setdefault(name,{}).update(deepcopy(value))
    order=list(cmd.before_order or ())
    order.extend(s.id for s in speakers if s.id not in order)
    changes(borrowed_record(project.speakers),borrowed_record(speakers),['speakers'],rows)
    changes(before,after,['generation_metadata'],rows)
    changes({'speaker_track_order':cmd.before_order} if 'speaker_track_order' in state else {},
            {'speaker_track_order':order},['studio_state'],rows)
    cmd._publish_tracks=cmd.tracks_changed
    return rows,(D.PROJECT_METADATA|D.CUE_MODEL|D.CUE_CONTENT|D.CUE_TIMING|D.TIMELINE_INDEX|
                 D.TIMELINE_PIXELS|D.NATIVE_SUBTITLE|D.ADVANCED_PREVIEW|D.QC|D.AUTOSAVE)


def prepare(project,cmd):
    if type(cmd).__module__=='twobyteasr.studio.studio_realign':
        from .studio_realign import RealignWordsCommand
        from ..timeline.studio_caption_timeline import KEY
        from ..projects.document_read import read_selected
        from ..timeline.caption_locks import locked_ids
        if type(cmd) is RealignWordsCommand:
            _require(cmd.expected_revision==state_for(project).revision)
            _require(not locked_ids(project,ids=cmd.after))
            state=read_fields(project,'studio_state')
            bank=state.get(KEY,{})
            instances=bank.get('instances',{})
            cues={c.id:c for c in read_selected(project,cmd.after)}
            _require(cues.keys()==cmd.after.keys())
            rows=[]
            for key,value in cmd.after.items():
                _require(cues[key].text==value.get('text') and instances.get(key)==cmd.before[key])
            if KEY not in state:
                rows.append([['studio_state',KEY],[],[dict(version=1,instances=deepcopy(cmd.after))]])
            elif 'instances' not in bank:
                rows.append([['studio_state',KEY,'instances'],[],[deepcopy(cmd.after)]])
            else:
                changes({k:instances[k] for k in cmd.after if k in instances},cmd.after,
                        ['studio_state',KEY,'instances'],rows)
            if cmd.pending_overrides:
                overrides=state.get('term_word_overrides',{})
                _require(all(overrides.get(k)==v for k,v in cmd.pending_overrides.items()))
                if len(overrides)==len(cmd.pending_overrides):
                    rows.append([['studio_state','term_word_overrides'],[cmd.pending_overrides],[]])
                else:
                    changes(cmd.pending_overrides,{},['studio_state','term_word_overrides'],rows)
            return rows,D.TIMELINE_PIXELS|D.AUTOSAVE
    if type(cmd).__module__=='twobyteasr.studio.live_audio_meter':
        from .live_audio_meter import ApplyLimitedMaster
        if type(cmd) is ApplyLimitedMaster:
            return _limited(project,cmd)
    if type(cmd).__module__=='twobyteasr.timeline.subtitle_import_command':
        from ..timeline.subtitle_import_command import ImportSubtitlesCommand
        if type(cmd) is ImportSubtitlesCommand:
            return _import(project,cmd)
    from ..timeline.studio_commands import SetSpeakersVisibilityCommand
    if type(cmd) is SetSpeakersVisibilityCommand:
        _require(cmd.before_speakers==project.speakers)
        rows=[]
        for i,(old,new) in enumerate(zip(cmd.before_speakers,cmd.after_speakers,strict=True)):
            _require(old.id==new.id)
            changes(old.hidden,new.hidden,['speakers',i,'hidden'],rows)
        return rows,D.TIMELINE_INDEX|D.TIMELINE_PIXELS|D.NATIVE_SUBTITLE|D.ADVANCED_PREVIEW|D.AUTOSAVE
    return None
