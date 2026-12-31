"""One reversible edit to the transforms/effects of known clips, including parent changes."""
from copy import copy, deepcopy
from types import SimpleNamespace
from PySide6.QtGui import QUndoCommand
from ..projects.studio_runtime_state import DirtyDomain, media_state_for


def edited_clips(project, ids, text, mutate, *, picture_only=False):
    """``picture_only``: one clip, and only what its own pixels are drawn from. Such an edit is told like a moved
    keyframe, so a playing film plays on instead of being opened anew at the playhead."""
    wanted=set(ids)
    working=SimpleNamespace(video_tracks=[],media_pool=project.media_pool,media=project.media)
    pairs={}
    for track in project.video_tracks:
        edited=copy(track)
        edited.clips=[]
        working.video_tracks.append(edited)
        for clip in track.clips:
            if clip.id in wanted:
                if track.locked:
                    raise ValueError('轨道已锁定，请先解锁')
                item=deepcopy(clip)
                pairs[clip.id]=clip,item
            else:
                item=clip
            edited.clips.append(item)
    if wanted!=set(pairs):
        raise KeyError('片段已不存在')
    mutate(working)
    edits={}
    for identity,(before,after) in pairs.items():
        after.validate()
        keys=before.effects.keys()|after.effects.keys()
        effects={k:((k in before.effects,before.effects.get(k)), (k in after.effects,after.effects.get(k)))
                 for k in keys if k not in before.effects or k not in after.effects or before.effects[k]!=after.effects[k]}
        transform={k:(a,getattr(after.transform,k)) for k,a in vars(before.transform).items() if a!=getattr(after.transform,k)}
        if effects or transform:
            edits[identity]=deepcopy((effects,transform))
    if not edits:
        return None

    class Edit(QUndoCommand):
        def studio_proposal(self, owner):
            from ..projects.edit_journal import changes
            if owner is not project:
                raise ValueError('工程已切换')
            self.locations={}
            for ti,track in enumerate(owner.video_tracks):
                for ci,clip in enumerate(track.clips):
                    if clip.id not in edits:
                        continue
                    if track.locked or clip.id in self.locations:
                        raise ValueError('轨道已锁定或目标片段不唯一')
                    effects,pose=edits[clip.id]
                    if (any((k in clip.effects,clip.effects.get(k))!=pair[0] for k,pair in effects.items())
                            or any(getattr(clip.transform,k)!=pair[0] for k,pair in pose.items())):
                        raise ValueError('片段已变化')
                    self.locations[clip.id]=ti,ci
            if self.locations.keys()!=edits.keys():
                raise ValueError('目标片段已不存在')
            dirty=DirtyDomain.VIDEO_KEYFRAMES if picture_only else DirtyDomain.VIDEO_COMPOSITION
            return self.journal_delta(owner,changes),dirty|DirtyDomain.AUTOSAVE

        def apply(self, side):
            targets=[(ti,ci,c) for ti,t in enumerate(project.video_tracks) for ci,c in enumerate(t.clips) if c.id in edits]
            if len(targets)!=len(edits):
                raise ValueError('目标片段已不存在')
            self.locations={c.id:(ti,ci) for ti,ci,c in targets}
            tx=media_state_for(project).transaction(project,action_id='video_keyframe',
                dirty=(DirtyDomain.VIDEO_KEYFRAMES if picture_only else DirtyDomain.VIDEO_COMPOSITION)|DirtyDomain.AUTOSAVE,
                snapshot_cues=False,affected_sequence_ids=edits.keys())
            if picture_only:
                (_,_,clip),=targets
                tx.keyframe_change=clip,clip.effects
            tx.clip_composition_before=[(c,c.effects,c.transform) for _,_,c in targets]
            with tx:
                for _,_,clip in targets:
                    effects,pose=edits[clip.id]
                    changed=dict(clip.effects)
                    for key,pair in effects.items():
                        exists,value=pair[side]
                        if exists:changed[key]=deepcopy(value)
                        else:changed.pop(key,None)
                    clip.effects=changed
                    if pose:
                        clip.transform=copy(clip.transform)
                        for key,pair in pose.items():
                            setattr(clip.transform,key,pair[side])

        def redo(self):
            self.apply(1)

        def undo(self):
            self.apply(0)

        def journal_delta(self, project, changes):
            result=[]
            for identity,(ti,ci) in self.locations.items():
                effects,pose=edits[identity]
                path=['video_tracks',ti,'clips',ci]
                views=[{k:pair[s][1] for k,pair in effects.items() if pair[s][0]} for s in (0,1)]
                changes(*views,path+['effects'],result)
                changes(*[{k:pair[s] for k,pair in pose.items()} for s in (0,1)],path+['transform'],result)
            return result
    command=Edit(text)
    command.project=project
    return command
