"""Copy what was done to one clip onto others (2026-12-16, user: 「右键选择复制，然后右键选择其它素材后能粘贴属性，
类似 Premiere 那种，能选择复制哪些属性」). Pure model: what a clip has, and the edit that gives it to others.

Keys are stored in source time. They are moved so that a key two seconds after the first clip's start comes two
seconds after the other clip's start. What ties a clip to another one, to its own drawing or to its own sound
(parent, matte source, puppet, nest, shape and text documents) is never copied.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from ..projects.studio_project import VideoTransform
from .held_pictures import later
from .video_keyframes import MOTION

PLACE_FIELDS = ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation', 'anchor_x', 'anchor_y', 'fit_mode')
MODIFIERS = 'video_keyframe_modifiers'
# (key, words, transform fields, effect keys, channels of the motion keys)
GROUPS = (
    ('place', '位置、大小和旋转', PLACE_FIELDS, ('pip_keyframes', 'layer3d'), ('position_x', 'position_y', 'scale_x', 'scale_y', 'rotation')),
    ('opacity', '不透明度和混合模式', ('opacity',), ('blendMode',), ('opacity',)),
    ('crop', '裁剪', (), ('crop',), ()),
    ('key', '绿幕抠像', (), ('chromaKey',), ()),
    ('colour', '调色和 Looks', (), ('colorGradeV1', 'looksV1', 'colorShadersV1', 'colorOfxFiltersV1'), ()),
    ('effects', '画面效果', (), ('fxStack',), ()),
    ('masks', '蒙版和打码', (), ('object_masks', 'redactions'), ()),
    ('volume', '音量', (), (), ()),
)
WORDS = {key: words for key, words, *_ in GROUPS}
_PLAIN = vars(VideoTransform())


@dataclass
class Copied:
    """One clip's attributes, independent of the clip: it may be cut or deleted afterwards."""
    name: str
    source_in_ms: int
    transform: dict
    effects: dict
    gain_db: float = 0.
    groups: tuple = field(default=())


def _set(name, value):
    """Whether an effect record does anything."""
    if name == 'blendMode':
        return value not in (None, '', 'normal')
    if name in ('chromaKey', 'layer3d'):
        return bool(value) and bool(value.get('enabled'))
    return bool(value)


def _has(copied, group):
    key, _, fields, effects, channels = group
    if key == 'volume':
        return bool(copied.gain_db)
    curves = copied.effects.get(MOTION) or {}
    return (any(copied.transform.get(name) != _PLAIN[name] for name in fields) or any(curves.get(name) for name in channels)
            or any(_set(name, copied.effects.get(name)) for name in effects))


def _sounds(project, clip_id):
    return [(track.id, clip) for track in project.audio_tracks for clip in track.clips if clip.linked_video_clip_id == clip_id]


def capture(project, clip_id):
    """What the clip has, or None when it is gone. ``groups`` names the parts that are not at their default."""
    clip = next((clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id), None)
    if clip is None:
        return None
    asset = next((asset for asset in project.media_pool if asset.asset_id == clip.asset_id), None)
    sounds = _sounds(project, clip_id)
    copied = Copied(asset.display_name if asset is not None else '', int(clip.source_in_ms), copy.deepcopy(vars(clip.transform)),
                    copy.deepcopy(dict(clip.effects or {})), float(sounds[0][1].gain_db or 0.) if sounds else 0.)
    copied.groups = tuple(group[0] for group in GROUPS if _has(copied, group))
    return copied


def pasted(copied, groups, clip):
    """(transform, effects) of ``clip`` with the chosen groups taken over; the rest of it stays as it is."""
    given = later(copied.effects, int(clip.source_in_ms) - copied.source_in_ms)
    transform, effects = copy.deepcopy(clip.transform), copy.deepcopy(dict(clip.effects or {}))
    curves = dict(effects.get(MOTION) or {})
    for key, _, fields, names, channels in GROUPS:
        if key not in groups:
            continue
        for name in fields:
            setattr(transform, name, copied.transform[name])
        for name in names:
            if name in given:
                effects[name] = given[name]
            else:
                effects.pop(name, None)
        for name in channels:
            rows = (given.get(MOTION) or {}).get(name)
            if rows:
                curves[name] = rows
            else:
                curves.pop(name, None)
        if key == 'place':                           # wiggle, spring and loop belong to the moves they act on
            if MODIFIERS in given:
                effects[MODIFIERS] = given[MODIFIERS]
            else:
                effects.pop(MODIFIERS, None)
    if curves:
        effects[MOTION] = curves
    else:
        effects.pop(MOTION, None)
    return transform, effects


def paste_command(project, copied, groups, clip_ids):
    """One undo step that gives the chosen groups to every clip; ValueError says why none can take them."""
    from PySide6.QtGui import QUndoCommand
    from ..projects.studio_runtime_state import DirtyDomain as D, state_for
    from .object_masks import is_adjustment
    from .studio_clip_edit import video_track_locked
    from .studio_track_gain import audio_track_locked
    wanted, groups = set(clip_ids), set(groups)
    assets = {asset.asset_id: asset for asset in project.media_pool}
    found = [(track, clip) for track in project.video_tracks for clip in track.clips if clip.id in wanted]
    free = [(track, clip) for track, clip in found if not video_track_locked(project, track)]
    if not free:
        raise ValueError('轨道已锁定' if found else '先选中要贴上属性的片段')
    if not groups:
        raise ValueError('至少选一项属性')
    before, after = {}, {}
    for _, clip in free:
        before[clip.id] = clip.transform, clip.effects
        chosen = groups - {'place', 'opacity', 'crop'} if is_adjustment(clip, assets.get(clip.asset_id)) else groups
        after[clip.id] = pasted(copied, chosen, clip)
    old_gain, new_gain = {}, {}
    if 'volume' in groups:
        for _, clip in free:
            for track_id, sound in _sounds(project, clip.id):
                if not audio_track_locked(project, track_id):
                    old_gain[track_id, sound.id], new_gain[track_id, sound.id] = float(sound.gain_db or 0.), copied.gain_db
    dirty = D.AUTOSAVE | D.TIMELINE_PIXELS
    if groups - {'volume'}:
        dirty |= D.VIDEO_COMPOSITION | D.VIDEO_TRACKS
    if new_gain:
        dirty |= D.AUDIO_GAIN | D.AUDIO_TRACKS

    class PasteAttributes(QUndoCommand):
        def studio_proposal(self,owner):
            from ..projects.edit_journal import changes
            from ..projects.studio_project import borrowed_record
            if owner is not project:
                raise ValueError('工程已切换')
            rows=[]
            seen=set()
            for ti,t in enumerate(project.video_tracks):
                for ci,c in enumerate(t.clips):
                    if c.id not in before:
                        continue
                    if (c.id in seen or video_track_locked(project,t)
                            or (c.transform,c.effects)!=before[c.id]):
                        raise ValueError('粘贴目标已改变或已锁定')
                    seen.add(c.id)
                    for i,key in enumerate(('transform','effects')):
                        changes(borrowed_record(before[c.id][i]),borrowed_record(after[c.id][i]),
                                ['video_tracks',ti,'clips',ci,key],rows)
            if seen!=before.keys():
                raise ValueError('粘贴目标已删除')
            audio=set()
            for ti,t in enumerate(project.audio_tracks):
                for ci,c in enumerate(t.clips):
                    k=t.id,c.id
                    if k not in old_gain:
                        continue
                    if k in audio or audio_track_locked(project,t.id) or float(c.gain_db or 0.)!=old_gain[k]:
                        raise ValueError('音频片段已改变或已锁定')
                    audio.add(k)
                    changes(c.gain_db,float(new_gain[k]),['audio_tracks',ti,'clips',ci,'gain_db'],rows)
            if audio!=old_gain.keys():
                raise ValueError('音频片段已删除')
            return rows,dirty

        def apply(self, looks, gains):
            with state_for(project).transaction(project, action_id='paste_attributes', dirty=dirty, snapshot_cues=False,
                                                affected_sequence_ids=tuple(looks)):
                for track in project.video_tracks:
                    for clip in track.clips:
                        if clip.id in looks:
                            clip.transform, clip.effects = copy.deepcopy(looks[clip.id])
                for track in project.audio_tracks:
                    for clip in track.clips:
                        if (track.id, clip.id) in gains:
                            clip.gain_db = gains[track.id, clip.id]

        def redo(self):
            self.apply(after, new_gain)

        def undo(self):
            self.apply(before, old_gain)

    command = PasteAttributes('粘贴属性')
    command.project=project
    command.clip_ids = tuple(after)
    return command
