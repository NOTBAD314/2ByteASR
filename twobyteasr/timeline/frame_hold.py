"""Frame holds inside a clip, as Premiere has them (2026-12-16, user: 「右键希望能添加静止帧，跟 Premiere 一样的功能」).

* ``hold_from`` (Add Frame Hold, 添加帧定格): from a moment on, the clip shows the picture of that moment until
  its end. Its sound goes on underneath.
* ``insert_hold`` (Insert Frame Hold Segment, 插入帧定格分段): the clip is cut there, the picture of that moment
  stands for two seconds, and everything after it moves on by as much: clips, captions, marks.

The picture is the one-frame asset of ``freeze_frame``, so the preview and the export treat it like any clip.
The third way, a held picture on a track above, is ``freeze_frame.freeze_at``.
"""
from __future__ import annotations

import copy
from fractions import Fraction
import uuid

from PySide6.QtGui import QUndoCommand

from ..projects.studio_runtime_state import DirtyDomain as D, state_for
from . import layer3d
from .clip_time_mapper import project_to_source
from .freeze_frame import FREEZE_ASSET_MS, frame_pixels, freeze_asset, is_freeze
from .held_pictures import held, later, made_layer
from .video_keyframes import FX, MODIFIERS, MOTION, sample, sampled_effects, sampled_transform

HOLD_MS = 2_000                      # Premiere's length for an inserted hold
PIP = 'pip_keyframes'
DRAWN = ('puppet', 'nestedSequence')  # already in the held picture


class HoldCommand(QUndoCommand):
    """The picture joins the pool before the edit that uses it and leaves after it, as one undo step.

    Not inside one transaction: the window would hear of the edit after it had put the playhead back, and would
    move it once more to wherever the film's picture of that moment is now (the end, or two seconds on)."""

    def __init__(self, project, asset, edit, clip_id, track_id):
        super().__init__(edit.text())
        self.project, self.asset, self.edit = project, asset, edit
        self.clip_id, self.track_id = clip_id, track_id

    def redo(self):
        with state_for(self.project).transaction(self.project, action_id='frame_hold_add', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.project.media_pool = [*self.project.media_pool, self.asset]
        self.edit.redo()

    def undo(self):
        self.edit.undo()
        with state_for(self.project).transaction(self.project, action_id='frame_hold_remove', dirty=D.ASSET_CATALOG | D.AUTOSAVE):
            self.project.media_pool = [asset for asset in self.project.media_pool if asset.asset_id != self.asset.asset_id]


def _located(project, track_id, clip_id):
    track = next(track for track in project.video_tracks if track.id == track_id)
    clip = next(clip for clip in track.clips if clip.id == clip_id)
    return track, clip, next((asset for asset in project.media_pool if asset.asset_id == clip.asset_id), None)


def why_not(project, track_id, clip_id):
    """'' when the clip has moving pictures to hold, else the reason."""
    from .object_masks import is_adjustment
    from .studio_clip_edit import video_track_locked
    try:
        track, clip, asset = _located(project, track_id, clip_id)
    except StopIteration:
        return '片段已经不在时间轴上'
    if video_track_locked(project, track):
        return '轨道已锁定'
    if asset is None or asset.offline:
        return '素材已离线，取不到画面'
    if is_adjustment(clip, asset):
        return '调整图层没有自己的画面'
    from ..media.animated_gif import is_one_picture
    nested = (clip.effects or {}).get('nestedSequence')
    if is_freeze(asset) or made_layer(asset) and not nested or held(asset) and is_one_picture(
            asset.canonical_source, int(asset.duration_ms or 0), (asset.video_metadata or {}).get('fps')):
        return '这个片段本来就是静止的'
    return ''


def _picture(clip, asset, at_ms, directory):
    source_ms = project_to_source(clip, at_ms)
    if source_ms is None:
        raise ValueError('位置不在这个片段里')
    pixels, receipt = frame_pixels(asset.canonical_source, Fraction(int(source_ms), 1000), clip.effects)
    return int(source_ms), freeze_asset(pixels, source_asset_id=asset.asset_id, source_name=asset.display_name,
                                        source_ms=round(receipt['frame_seconds']*1000), directory=directory)


def _onto(clip, picture):
    """The clip shows ``picture`` instead of its source. It keeps its source times, and with them every key;
    only past the hour the picture lasts (a long recording) they start over together."""
    shift = -int(clip.source_in_ms) if clip.source_out_ms > FREEZE_ASSET_MS else 0
    clip.asset_id = picture.asset_id
    clip.source_in_ms, clip.source_out_ms = clip.source_in_ms + shift, clip.source_out_ms + shift
    clip.effects = {name: value for name, value in later(clip.effects, shift).items() if name not in DRAWN}
    clip.audio_enabled = False


def _standing(clip, source_ms, at_ms):
    """Transform and effects as they are at ``source_ms`` (``at_ms`` on the timeline), with nothing left that moves."""
    effects = copy.deepcopy(dict(clip.effects or {}))
    values = sampled_transform(dict(vars(clip.transform)), effects, source_ms)
    if effects.get(PIP):
        from .pip_keyframes import sample_transform
        pose = sample_transform(effects, source_ms, clip.transform)
        values = {**values, **(pose if isinstance(pose, dict) else vars(pose))}
    transform = copy.deepcopy(clip.transform)
    for name in vars(transform):
        if name in values:
            setattr(transform, name, values[name])
    stack = sampled_effects(effects, source_ms).get(FX)
    if stack is not None:
        effects[FX] = [{key: value for key, value in entry.items() if key not in ('source_keys', 'start_ms', 'end_ms')}
                       for entry in stack]
    for name in (MOTION, MODIFIERS, PIP):
        effects.pop(name, None)
    if (effects.get('colorGradeV1') or {}).get('keyframes'):            # its keys count from the clip's start
        from ..playback.color_grading_engine import at_time
        effects['colorGradeV1'] = at_time(effects['colorGradeV1'], at_ms - clip.timeline_in_ms)
    if (space := layer3d.sampled(effects, source_ms, sample)) is not None:
        stored = {name: value for name, value in effects[layer3d.KEY].items() if name != 'keys'}
        effects[layer3d.KEY] = {**stored, 'position_z': space['z'], 'rotation_x': space['rx'], 'rotation_y': space['ry'],
                                layer3d.ORIENTATION: list(space['q'])}
    return transform, effects


def _own_sound(working, track_id, clip):
    """The clip's sound goes on as its own clip. A source with several sound tracks says no (``detach``)."""
    from .studio_media_pool import can_detach_clip_audio, detach_clip_audio, linked_audio_clip, sync_linked_av_contract
    if not clip.audio_enabled or linked_audio_clip(working, track_id, clip.id) is None:
        return
    if reason := can_detach_clip_audio(working, track_id, clip.id):
        raise ValueError(reason)
    sync_linked_av_contract(working)             # a fresh cut: its sound still has the times of the whole clip
    detach_clip_audio(working, track_id, clip.id)


def hold_from(project, track_id, clip_id, at_ms, *, page=None, directory=None):
    """The clip holds the picture at ``at_ms`` from there to its end."""
    from .studio_clip_edit import _editable, _finalize_edit, _split, _working_copy
    if reason := why_not(project, track_id, clip_id):
        raise ValueError(reason)
    _editable(project, track_id, clip_ids=(clip_id,))
    _, clip, asset = _located(project, track_id, clip_id)
    at = int(at_ms)
    _, picture = _picture(clip, asset, at, directory)
    working = _working_copy(project)
    working.media_pool = [*project.media_pool, picture]
    track, right, _ = _located(working, track_id, clip_id)
    if at > right.timeline_in_ms:
        right = _split(working, track, right, at)
    _own_sound(working, track_id, right)
    _onto(right, picture)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    return HoldCommand(project, picture, _finalize_edit(project, working, '添加帧定格', page=page, playhead_after=at), right.id, track_id)


def _open_captions(working, at, width, locked):
    """Captions after ``at`` move on by ``width``; one that is being said there stays for as long as it is held."""
    from .studio_caption_timeline import _remember, _shift_term_override, _words, caption_ripple_skipped, shift_caption
    skipped = caption_ripple_skipped(working, locked)
    for cue in working.cues:
        if cue.speaker_id in skipped or cue.end_ms <= at:
            continue
        if cue.start_ms >= at:
            shift_caption(working, cue, width)
            continue
        words, reason = _words(working, cue)
        for word in words:
            if word['start_ms'] >= at:
                word['start_ms'] += width
                word['end_ms'] += width
            elif word['end_ms'] > at:
                word['end_ms'] += width
        cue.end_ms += width
        _remember(working, cue, cue, words, reason)
        override = working.studio_state.get('term_word_overrides', {}).get(cue.id) or {}
        for word in override.get('words', ()):
            if word['start_ms'] >= at:
                word['start_ms'] += width
                word['end_ms'] += width
            elif word['end_ms'] > at:
                word['end_ms'] += width
    return skipped


def insert_hold(project, track_id, clip_id, at_ms, *, hold_ms=HOLD_MS, page=None, directory=None):
    """The picture at ``at_ms`` stands for ``hold_ms``; what follows moves on by as much."""
    from dataclasses import replace
    from .studio_clip_edit import _editable, _finalize_edit, _rate, _shift, _split, _working_copy, video_track_locked
    from .studio_caption_timeline import locked_caption_speakers
    from .studio_edit_sequence import sequence_of
    if reason := why_not(project, track_id, clip_id):
        raise ValueError(reason)
    _editable(project, track_id)
    _, clip, asset = _located(project, track_id, clip_id)
    at, width = int(at_ms), int(hold_ms)
    source_ms, picture = _picture(clip, asset, at, directory)
    working = _working_copy(project)
    working.media_pool = [*project.media_pool, picture]
    assets = {item.asset_id: item for item in working.media_pool}
    _, chosen, _ = _located(working, track_id, clip_id)
    transform, effects = _standing(chosen, source_ms, at)
    segment = copy.deepcopy(chosen)
    segment.id = 'clip-' + uuid.uuid4().hex[:12]
    segment.transform, segment.effects, segment.playback_rate = transform, effects, 1.
    segment.source_in_ms, segment.source_out_ms = source_ms, source_ms + width
    segment.timeline_in_ms, segment.timeline_out_ms = at, at + width
    _onto(segment, picture)
    offset = lambda item: item.timeline_in_ms - Fraction(item.source_in_ms) / _rate(item)
    in_step = chosen.asset_id, chosen.playback_rate, offset(chosen)
    from . import nest_sound
    nested = nest_sound.cut_by(project, (item.id for track in project.video_tracks if not video_track_locked(project, track)
                                         for item in track.clips), at)
    for track in working.video_tracks:
        if video_track_locked(project, track) or not any(item.timeline_out_ms > at for item in track.clips):
            continue
        _editable(project, track.id)
        for item in list(track.clips):
            if not item.timeline_in_ms < at < item.timeline_out_ms:
                continue
            if track.id != track_id and held(assets[item.asset_id]):
                item.source_out_ms += round(width * _rate(item))          # a picture over the cut simply stays longer
                item.timeline_out_ms += width
            else:
                _split(working, track, item, at)
        for item in track.clips:
            if item.timeline_in_ms >= at:
                _shift(item, width)
        if track.id == track_id:
            track.clips.append(segment)
        track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    along = {lane.id for lane in working.audio_tracks}
    for lane in working.audio_tracks:
        if lane.locked:
            along.discard(lane.id)
            continue
        for item in list(lane.clips):
            if item.linked_video_clip_id:
                continue                                                   # follows its picture (the linked contract)
            if item.timeline_in_ms < at < item.timeline_out_ms:
                if item.id not in nested and ((item.asset_id, item.playback_rate) != in_step[:2] or abs(offset(item) - in_step[2]) > 2):
                    along.discard(lane.id)
                    continue                                               # music under it plays on
                right = copy.deepcopy(item)
                right.id = 'audio-' + uuid.uuid4().hex[:12]
                cut = item.source_in_ms + round((at - item.timeline_in_ms) * _rate(item))
                item.timeline_out_ms, item.source_out_ms = at, cut
                right.timeline_in_ms, right.source_in_ms = at, cut
                lane.clips.append(right)
                item = right
            if item.timeline_in_ms >= at:
                _shift(item, width)
        lane.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    from .audio_keyframes import curves_follow, opened
    curves_follow(working, lambda curve: opened(curve, at, width), along)
    locked = locked_caption_speakers(project, page)
    skipped = _open_captions(working, at, width, locked)
    from .set_aside_captions import note, waiting
    note(working.studio_state, waiting(project), 'open', locked=locked, at=at, width=width)
    sequence = sequence_of(working)
    for name in ('in_point_ms', 'out_point_ms'):
        value = getattr(sequence, name)
        if value is not None and value > at:
            setattr(sequence, name, value + width)
    sequence.markers = [replace(mark, time_ms=mark.time_ms + width) if mark.time_ms > at else mark for mark in sequence.markers]
    from .cut_ripple import chapters_follow
    chapters_follow(working, lambda ms: ms + width if ms > at else ms)
    edit = _finalize_edit(project, working, '插入帧定格分段', page=page, playhead_after=at)
    edit.skipped_caption_speakers = frozenset(skipped)
    return HoldCommand(project, picture, edit, segment.id, track_id)
