"""Undo and journal a replacement of one clip effect without owning the media graph."""
from copy import deepcopy
import marshal


def _clone(value):
    # Effect payloads are JSON-compatible. Large key arrays can be detached in C;
    # extension records keep their own copy semantics.
    try:
        return marshal.loads(marshal.dumps(value))
    except (TypeError,ValueError,OverflowError):
        return deepcopy(value)

from PySide6.QtGui import QUndoCommand

from .video_keyframes import MOTION


MERGE_ID = 0x4B46  # 'KF': consecutive edits of one drag gesture merge into one undo step


def property_command(project, track_id, clip_id, name, before, after, label, merge=None):
    """Undoable write of ``clip.effects[name]``.

    ``merge`` (any hashable) lets a drag commit throttled live updates that collapse into
    one undo step: a pushed command with the same key replaces the previous one's result.
    """
    from ..projects.studio_runtime_state import DirtyDomain, media_state_for

    class Edit(QUndoCommand):
        def studio_proposal(self, owner):
            from ..projects.edit_journal import changes
            if owner is not project:
                raise ValueError('工程已切换')
            (ti,ci,target),=((ti,ci,c) for ti,t in enumerate(owner.video_tracks) if t.id==track_id
                             for ci,c in enumerate(t.clips) if c.id==clip_id)
            if owner.video_tracks[ti].locked or (name in target.effects,target.effects.get(name))!=expected:
                raise ValueError('目标轨道已锁定或片段已变化')
            self.location=ti,ci
            self.old_present,self.old=expected
            sample=name==MOTION or name in ('layer3d','camera3d') and self.old and self.after
            dirty=DirtyDomain.VIDEO_KEYFRAMES if sample else DirtyDomain.VIDEO_COMPOSITION
            return self.journal_delta(owner,changes),dirty|DirtyDomain.AUTOSAVE

        def journal_delta(self, project, changes):
            track, clip = self.location
            result = []
            changes({name: self.old} if self.old_present else {}, {name: self.after} if self.after is not None else {},
                    ['video_tracks', track, 'clips', clip, 'effects'], result)
            return result

        def id(self):
            return MERGE_ID if merge is not None else -1

        def mergeWith(self, other):
            if (merge is None or getattr(other, 'merge_key', None) != merge or other.name != name
                    or getattr(other, 'clip_key', None) != self.clip_key):
                return False
            self.after = other.after
            return True

        def write(self, value):
            found = next(((ti, ci, clip) for ti, track in enumerate(project.video_tracks) if track.id == track_id
                          for ci, clip in enumerate(track.clips) if clip.id == clip_id), None)
            if found is None:
                raise ValueError('关键帧目标片段已不存在')
            ti, ci, target = found
            self.location = ti, ci
            if not hasattr(self, 'old_present'):
                self.old_present, self.old = name in target.effects, _clone(target.effects.get(name))
            sample_only = name == MOTION or name in ('layer3d', 'camera3d') and self.old and self.after
            dirty = (DirtyDomain.VIDEO_KEYFRAMES if sample_only else DirtyDomain.VIDEO_COMPOSITION) | DirtyDomain.AUTOSAVE
            transaction = media_state_for(project).transaction(project, action_id='video_keyframe', dirty=dirty, snapshot_cues=False,
                                                affected_sequence_ids=(clip_id,))
            transaction.keyframe_change = target, target.effects
            with transaction:
                effects = dict(target.effects)
                present = self.old_present if self.restoring else value is not None
                if present:
                    effects[name] = _clone(self.old if self.restoring else value)
                else:
                    effects.pop(name, None)
                target.effects = effects

        def redo(self):
            self.restoring = False
            self.write(self.after)

        def undo(self):
            self.restoring = True
            self.write(None)

    initial=next((c for t in project.video_tracks if t.id==track_id for c in t.clips if c.id==clip_id),None)
    expected=(name in initial.effects,_clone(initial.effects.get(name))) if initial is not None else None
    command = Edit(label)
    command.project=project
    command.name, command.after, command.merge_key = name, _clone(after) if after else None, merge
    command.clip_key = (track_id, clip_id)
    return command
