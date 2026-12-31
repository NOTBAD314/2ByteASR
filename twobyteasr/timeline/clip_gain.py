"""The volume of single clips, in dB.

2026-12-16 (user): 「按 G 我希望能单独调整选中的 dB，而不是整条音轨一起改」. ``AudioClip.gain_db`` was already
stored, played and exported (an imported cut sheet fills it); this is its control. It adds to the track's
volume (``studio_track_gain``) and to the project's.
"""
from __future__ import annotations

from dataclasses import dataclass

from .studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB, audio_track_locked


@dataclass(frozen=True)
class Sound:
    track_id: str
    clip_id: str
    gain_db: float
    start_ms: int
    end_ms: int


def chosen_sounds(project, video_ids=(), audio_ids=(), lane_id=''):
    """The sounds of the chosen clips, in time order. A video clip stands for every sound linked to it;
    ``lane_id`` (the waveform row that was clicked) keeps to that row when it holds one of them."""
    videos, sounds = set(video_ids), set(audio_ids)
    found = [(track, clip) for track in project.audio_tracks for clip in track.clips
             if clip.id in sounds or clip.linked_video_clip_id and clip.linked_video_clip_id in videos]
    on_lane = [(track, clip) for track, clip in found if track.id == lane_id]
    rows = [Sound(track.id, clip.id, float(clip.gain_db or 0.), clip.timeline_in_ms, clip.timeline_out_ms)
            for track, clip in (on_lane or found)]
    return sorted(rows, key=lambda row: (row.start_ms, row.track_id, row.clip_id))


def clamped(value):
    return round(max(MIN_GAIN_DB, min(MAX_GAIN_DB, float(value))), 1)


def clip_gains_command(project, values, label='调整片段音量'):
    """One undo step; ``values`` maps (audio track id, audio clip id) to dB."""
    from PySide6.QtGui import QUndoCommand
    from ..projects.studio_runtime_state import DirtyDomain, state_for
    if any(audio_track_locked(project, track_id) for track_id, _ in values):
        raise ValueError('音轨或关联视频轨已锁定，请先解锁')
    after = {key: clamped(value) for key, value in values.items()}

    def clips():
        return {(track.id, clip.id): clip for track in project.audio_tracks for clip in track.clips if (track.id, clip.id) in after}

    present = clips()
    if len(present) != len(after):
        raise ValueError('片段已经不在时间轴上')
    before = {key: float(clip.gain_db or 0.) for key, clip in present.items()}

    class ClipGainCommand(QUndoCommand):
        def studio_proposal(self, current):
            if current is not project:
                raise ValueError('工程已切换')
            records=[]
            for i,track in enumerate(project.audio_tracks):
                for j,clip in enumerate(track.clips):
                    key=track.id,clip.id
                    if key not in after:
                        continue
                    if audio_track_locked(project,track.id) or clip.gain_db != before[key]:
                        raise ValueError('片段音量或锁定状态已改变')
                    if before[key] != after[key]:
                        records.append([['audio_tracks',i,'clips',j,'gain_db'],[before[key]],[after[key]]])
            if len(clips()) != len(after):
                raise ValueError('片段已经不在时间轴上')
            return records, (DirtyDomain.AUDIO_GAIN | DirtyDomain.AUDIO_TRACKS |
                             DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS)

        def apply(self, wanted):
            with state_for(project).transaction(project, action_id='clip_gain', snapshot_cues=False,
                    dirty=DirtyDomain.AUDIO_GAIN | DirtyDomain.AUDIO_TRACKS | DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS):
                for key, clip in clips().items():
                    clip.gain_db = wanted[key]

        def redo(self):
            self.apply(after)

        def undo(self):
            self.apply(before)

    command=ClipGainCommand(label)
    command.project=project
    return command
