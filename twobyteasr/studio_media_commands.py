"""Undoable media-pool and multi-track project commands."""

from __future__ import annotations

import copy
from collections.abc import Callable

from PySide6.QtGui import QUndoCommand

from .studio_project import SubtitleProject
from .studio_runtime_state import DirtyDomain, state_for


MediaMutation = Callable[[SubtitleProject], None]


def _video_timing_signature(tracks) -> tuple:
    return tuple(
        (
            str(track.id),
            tuple(
                (
                    str(clip.id),
                    int(clip.timeline_in_ms),
                    int(clip.timeline_out_ms),
                    int(clip.source_in_ms),
                    int(clip.source_out_ms),
                    float(getattr(clip, "playback_rate", 1.0) or 1.0),
                )
                for clip in track.clips
            ),
        )
        for track in tracks
    )


def _video_composition_signature(tracks) -> tuple:
    return tuple(
        (
            str(track.id),
            int(track.z_index),
            bool(track.enabled),
            tuple(
                (
                    str(clip.id),
                    str(clip.asset_id),
                    bool(clip.enabled),
                    repr(getattr(clip, "transform", None)),
                )
                for clip in track.clips
            ),
        )
        for track in tracks
    )


class MediaGraphCommand(QUndoCommand):
    """Replace only the small media graph, never the cue/style project body."""

    def __init__(
        self,
        project: SubtitleProject,
        after_pool,
        after_tracks,
        after_audio_tracks,
        after_av_track_groups,
        text: str,
    ) -> None:
        super().__init__(str(text))
        self.project = project
        self.before_pool = copy.deepcopy(project.media_pool)
        self.before_tracks = copy.deepcopy(project.video_tracks)
        self.before_audio_tracks = copy.deepcopy(project.audio_tracks)
        self.before_av_track_groups = copy.deepcopy(project.av_track_groups)
        self.after_pool = copy.deepcopy(after_pool)
        self.after_tracks = copy.deepcopy(after_tracks)
        self.after_audio_tracks = copy.deepcopy(after_audio_tracks)
        self.after_av_track_groups = copy.deepcopy(after_av_track_groups)

    def _apply(self, media_pool, video_tracks, audio_tracks, av_track_groups) -> None:
        pool_changed = media_pool != self.project.media_pool
        tracks_changed = video_tracks != self.project.video_tracks
        audio_tracks_changed = (
            audio_tracks != self.project.audio_tracks
            or av_track_groups != self.project.av_track_groups
        )
        dirty = DirtyDomain.AUTOSAVE | DirtyDomain.TIMELINE_PIXELS
        if pool_changed:
            dirty |= DirtyDomain.MEDIA_POOL
        if tracks_changed:
            dirty |= DirtyDomain.VIDEO_TRACKS
            if _video_timing_signature(video_tracks) != _video_timing_signature(
                self.project.video_tracks
            ):
                # Timing changes can change the visible base at the current
                # project time, so cached composition ownership is stale too.
                dirty |= DirtyDomain.MEDIA_TIMING | DirtyDomain.VIDEO_COMPOSITION
            if _video_composition_signature(video_tracks) != _video_composition_signature(
                self.project.video_tracks
            ):
                dirty |= DirtyDomain.VIDEO_COMPOSITION
        if audio_tracks_changed:
            dirty |= DirtyDomain.AUDIO_TRACKS
        from .studio_edit_sequence import sequence_of
        from .studio_media_pool import primary_video_track_id

        sequence = sequence_of(self.project)
        primary_id = primary_video_track_id(self.project)
        primary_track = next(
            (track for track in video_tracks if track.id == primary_id),
            None,
        )
        target_primary_lock = (
            bool(primary_track.locked)
            if primary_track is not None
            else bool(sequence.video_track_locked)
        )
        if bool(sequence.video_track_locked) != target_primary_lock:
            dirty |= DirtyDomain.SEQUENCE_STRUCTURE
        with state_for(self.project).transaction(
            self.project,
            action_id=self.text(),
            dirty=dirty,
        ):
            self.project.media_pool = copy.deepcopy(media_pool)
            self.project.video_tracks = copy.deepcopy(video_tracks)
            self.project.audio_tracks = copy.deepcopy(audio_tracks)
            self.project.av_track_groups = copy.deepcopy(av_track_groups)
            sequence_of(self.project).video_track_locked = target_primary_lock

    def redo(self) -> None:
        self._apply(
            self.after_pool,
            self.after_tracks,
            self.after_audio_tracks,
            self.after_av_track_groups,
        )

    def undo(self) -> None:
        self._apply(
            self.before_pool,
            self.before_tracks,
            self.before_audio_tracks,
            self.before_av_track_groups,
        )


def media_graph_command(
    project: SubtitleProject,
    text: str,
    mutate: MediaMutation,
) -> MediaGraphCommand:
    """Build one command by mutating an isolated copy of the media graph."""

    working = copy.copy(project)
    working.media_pool = copy.deepcopy(project.media_pool)
    working.video_tracks = copy.deepcopy(project.video_tracks)
    working.audio_tracks = copy.deepcopy(project.audio_tracks)
    working.av_track_groups = copy.deepcopy(project.av_track_groups)
    mutate(working)
    return MediaGraphCommand(
        project,
        working.media_pool,
        working.video_tracks,
        working.audio_tracks,
        working.av_track_groups,
        text,
    )


class AudioMasterCommand(QUndoCommand):
    def __init__(self, project: SubtitleProject, track_id: str) -> None:
        super().__init__("设置 Audio Master Track")
        from .studio_media_pool import audio_master_track_id, track_by_id

        track_by_id(project, track_id)
        self.project = project
        self.before = audio_master_track_id(project)
        self.after = str(track_id)

    def _apply(self, value: str) -> None:
        from .studio_media_pool import set_audio_master_track

        with state_for(self.project).transaction(
            self.project,
            action_id=self.text(),
            dirty=DirtyDomain.AUTOSAVE | DirtyDomain.VIDEO_TRACKS,
        ):
            set_audio_master_track(self.project, value)

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)
