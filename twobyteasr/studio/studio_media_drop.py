"""Atomic, ordered media drops with asynchronous probing outside the GUI thread."""
import copy
from pathlib import Path

from PySide6.QtGui import QUndoCommand

from ..timeline.studio_edit_sequence import VideoSegment, sequence_of, replace_runtime_sequence
from ..timeline.studio_media_pool import (MediaAssetLookup, add_media_asset, add_video_clip, create_video_track, insert_video_track,
                                          linked_sound_locked, primary_video_track_id)
from ..projects.studio_runtime_state import DirtyDomain, state_for
from ..media.animated_gif import is_frame_image
from .timeline_lane_target import OUTSIDE


def _pool_asset(working, result, lookup, *, materialize_audio=True):
    """The pool asset for a probed file (the one already there for the same file).
    ``materialize_audio=False`` when the caller places the file's sound itself."""
    if result.error or result.duration_ms <= 0:
        raise ValueError(result.error or f"媒体时长无效：{result.source_path}")
    return add_media_asset(working, result.source_path, fingerprint=result.fingerprint,
        materialize_audio=materialize_audio, lookup=lookup,
        duration_ms=result.duration_ms,
        video_metadata={"width":result.width,"height":result.height,"fps":result.fps,
            "has_video":result.has_video,"source_start_ms":result.source_start_ms},
        audio_metadata={"has_audio":result.has_audio,"sample_rate":result.sample_rate,
            "channels":result.channels,"stream_index":0,
            "streams":[dict(row) for row in result.audio_streams],
            "source_start_ms":result.source_start_ms,
            "sample_timeline_origin_ms":result.sample_timeline_origin_ms})


def is_sound_only(result) -> bool:
    return not result.has_video and not is_frame_image(result.source_path)


def placed_length(result) -> int:
    """What a file takes on the timeline: a film or a sound its own length, one picture the length every
    new still gets (``still_length``)."""
    from ..timeline.still_length import placed_file_ms
    return placed_file_ms(result.source_path, result.duration_ms, getattr(result, "fps", None))


class MediaDropCommand(QUndoCommand):
    def __init__(self, project, results, position_ms, track_id="", *, on_picture_track=False):
        """``on_picture_track``: a sound file becomes a clip with its sound linked, because something is bound to that
        clip (the captions of a download); else it takes an A lane, as when it is let go on the timeline."""
        super().__init__("拖入媒体")
        self.project = project
        self.before = copy.deepcopy(self._snapshot(project))
        working = self._working(project)
        lookup = MediaAssetLookup(working.media_pool)
        total = sum(placed_length(r) for r in results)
        position = max(0, int(position_ms))
        selected = track_id or str(working.studio_state.get("selected_video_track_id") or "")
        tracks = sorted(working.video_tracks, key=lambda t: t.id != selected)
        primary = primary_video_track_id(working)
        # 2026-11-18: GIFs and pictures dropped without pointing at a track are
        # overlays. They stay off the main track once it holds the main video.
        overlay = not track_id and all(is_frame_image(r.source_path) for r in results)
        sound = any(r.has_audio for r in results)
        track = next((t for t in tracks if not t.locked and (not track_id or t.id == track_id)
                      and not (sound and linked_sound_locked(working, t.id))
                      and not (overlay and t.id == primary and t.clips)
                      and not any(c.timeline_in_ms < position+total and c.timeline_out_ms > position
                                  for c in t.clips)), None)
        sequence = sequence_of(working)
        if not working.media.path:
            sequence.segments = []
            first = results[0]
            working.media.path = first.source_path
            working.media.display_name = Path(first.source_path).name
            working.media.duration_ms = first.duration_ms
            working.media.width, working.media.height = first.width, first.height
            working.media.fingerprint = first.fingerprint
            sequence.source_path = first.source_path
            sequence.source_duration_ms = first.duration_ms
            sequence.video_track_locked = False
        sound_at = position
        for result in results:
            # The pool puts a sound file it did not know on an A lane by itself; with the clip placed here it was heard twice.
            asset = _pool_asset(working, result, lookup, materialize_audio=False)
            if is_sound_only(result) and primary and not (on_picture_track or getattr(result, "subtitle_bundle", None)):
                from ..timeline.studio_media_pool import add_audio_clip, create_audio_track, free_sound_lane
                end = sound_at + result.duration_ms
                lane = free_sound_lane(working, sound_at, end) or create_audio_track(working)
                add_audio_clip(working, lane.id, asset.asset_id, timeline_in_ms=sound_at)
                sound_at = end
                continue
            if track is None:
                track = create_video_track(working, locked=False,
                    synchronize=not is_frame_image(result.source_path))
            if not primary:
                # The first lane did not exist when primary was resolved.
                # Its clips must enter the same sequence used by seek/reload.
                primary = primary_video_track_id(working)
            length = placed_length(result)
            clip = add_video_clip(working, track.id, asset.asset_id, timeline_in_ms=position, source_out_ms=length)
            if track.id == primary:
                sequence.empty_timeline = False
                sequence.segments.append(VideoSegment(id=clip.id, source_path=result.source_path,
                    source_in_ms=0, source_out_ms=length,
                    timeline_in_ms=position, timeline_out_ms=position+length))
            position += length
        sequence.segments.sort(key=lambda s: (s.timeline_in_ms, s.id))
        if track is not None:
            working.studio_state["selected_video_track_id"] = track.id
        self._finish(working)

    _graph = ("media", "media_pool", "video_tracks", "audio_tracks", "av_track_groups")
    _selection = "selected_video_track_id"
    _state = (_selection,)

    @classmethod
    def _snapshot(cls, project):
        state = project.studio_state
        return dict({k: getattr(project, k) for k in cls._graph},
                    sequence=sequence_of(project),
                    selection={key: state[key] for key in cls._state if key in state})

    def _working(self, project):
        from ..timeline.studio_edit_sequence import EditSequenceRuntime
        # A shallow project must never share the mutable sequence runtime.
        from ..projects.save_ownership import access
        with access(project):
            working = copy.copy(project)
        for key in self._graph:
            setattr(working, key, copy.deepcopy(self.before[key]))
        working._edit_sequence_runtime = EditSequenceRuntime(copy.deepcopy(self.before["sequence"]))
        working.studio_state = {key: project.studio_state[key] for key in
                                {*self._state, "primary_video_track_id", "audio_track_gain_db", "audio_master_track_id"}
                                if key in project.studio_state}
        return working

    def _finish(self, working):
        from ..timeline.studio_media_pool import validate_media_graph
        validate_media_graph(working)
        sequence_of(working).validate()
        self.after = self._snapshot(working)

    def journal_delta(self, project, changes):
        from ..projects.studio_project import borrowed_record
        from .history_drawer_ui import FIELDS
        records = []
        for name in FIELDS:
            if name == "studio_state":
                changes(self.before["selection"], self.after["selection"], [name], records)
            elif name == "edit_sequence":
                changes(self.before["sequence"].to_dict(), sequence_of(project).to_dict(), [name], records)
            elif name in self._graph:
                old, new = self.before[name], getattr(project, name)
                if old != new:
                    changes(borrowed_record(old), borrowed_record(new), [name], records)
        # borrowed_record retains nested metadata from the live media graph.
        return copy.deepcopy(records)

    def _apply(self, data):
        dirty = (DirtyDomain.MEDIA_POOL | DirtyDomain.VIDEO_TRACKS | DirtyDomain.AUDIO_TRACKS
                 | DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.TIMELINE_INDEX | DirtyDomain.TIMELINE_PIXELS
                 | DirtyDomain.MEDIA_TIMING | DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.AUTOSAVE)
        main_changed = self.before["media"] != self.after["media"]
        if main_changed:
            dirty |= DirtyDomain.PROJECT_METADATA
        runtime = state_for(self.project)
        with runtime.transaction(self.project, action_id="media_drop", dirty=dirty,
                                 studio_state_keys=None if main_changed else set(self._state),
                                 replace_media=runtime._active is None):
            for key in self._graph:
                if key == "media" and not main_changed:
                    continue
                setattr(self.project, key, copy.deepcopy(data[key]))
            replace_runtime_sequence(self.project, copy.deepcopy(data["sequence"]))
            for key in self._state:
                if key in data["selection"]:
                    self.project.studio_state[key] = copy.deepcopy(data["selection"][key])
                else:
                    self.project.studio_state.pop(key, None)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


class MediaContractCommand(MediaDropCommand):
    """What a look at the main film found out: its length, picture, sound and lanes, in one step.

    ``rebuild`` starts from nothing, for the first film of a project."""
    _state = (MediaDropCommand._selection, "media_time_mapping", "primary_video_track_id")

    def __init__(self, project, identity, source_path, *, text, rebuild=False):
        QUndoCommand.__init__(self, text)
        from ..projects.studio_project import SubtitleProject, hydrate_media_contract
        from ..timeline.studio_edit_sequence import identity_sequence
        self.project = project
        self.before = copy.deepcopy(self._snapshot(project))
        working = self._working(project)
        if rebuild:
            media = working.media
            media.path, media.display_name = str(source_path), Path(source_path).name
            for name in ("duration_ms", "fingerprint", "width", "height"):
                setattr(media, name, identity[name])
            for name in self._graph[1:]:
                setattr(working, name, [])
        hydrate_media_contract(working, identity, source_path=source_path)
        if rebuild:
            sequence = identity_sequence(working.media)
            # A project gives its first film the first lane when it is checked.
            first = SubtitleProject(media=working.media, media_pool=working.media_pool,
                                    edit_sequence={"video_track_locked": sequence.video_track_locked})
            first.validate()
            for name in self._graph:
                setattr(working, name, getattr(first, name))
            replace_runtime_sequence(working, sequence, validate=False)
        self._finish(working)


class PlacedMediaDropCommand(MediaDropCommand):
    """Files dragged in from outside, put where the drag showed (2026-12-10, ``timeline_file_drop``).

    Pictures and videos go one after another from ``position_ms`` on ``track_id`` when that time is
    free there, else on a new track made at ``new_track_index`` in ``video_tracks`` (0 is the bottom;
    the main picture stays the bottom lane). Sound-only files go one after another from
    ``position_ms`` too, each on a free A lane of its own, or a new one: they do not push the
    pictures later than the drag showed them (2026-12-10 review). ``transform`` (a drop on the
    picture: a dict, or one per result) is given to every picture placed. One undo step;
    ``track_id`` / ``made_track`` say where they went."""

    def __init__(self, project, results, position_ms, *, track_id="", new_track_index=None, transform=None):
        QUndoCommand.__init__(self, "拖入媒体")
        from ..timeline.studio_media_pool import add_audio_clip, create_audio_track, free_sound_lane
        from ..projects.studio_project import sync_linked_av_contract
        self.project = project
        self.before = copy.deepcopy(self._snapshot(project))
        working = self._working(project)
        lookup = MediaAssetLookup(working.media_pool)
        if not working.media.path:
            raise ValueError("工程还没有主媒体")
        position = max(0, int(position_ms))
        pictures = [r for r in results if not is_sound_only(r)]
        span = sum(placed_length(r) for r in pictures)
        # Into the pool first: adding an asset settles the A rows, which would give a new, still empty track one.
        # Every clip and its sound is placed below; the pool's own placement would add a second copy
        # of a sound file at 0 ms on a new A lane (2026-12-10 review).
        assets = [_pool_asset(working, result, lookup, materialize_audio=False) for result in results]
        track = next((t for t in working.video_tracks if t.id == track_id), None) if track_id else None
        if track is not None and (track.locked or any(r.has_audio for r in pictures) and linked_sound_locked(working, track.id)
                                  or any(c.timeline_in_ms < position + span and c.timeline_out_ms > position
                                         for c in track.clips)):
            track = None
        self.made_track = bool(pictures) and track is None
        if self.made_track:
            if new_track_index is None:
                raise ValueError(OUTSIDE)
            track = create_video_track(working, locked=False, synchronize=False)
            working.video_tracks.remove(track)
            insert_video_track(working.video_tracks, track, new_track_index, primary_video_track_id(working))
            if any(r.has_audio for r in pictures):
                # A row for the sound of the videos; a track of pictures gets none.
                sync_linked_av_contract(working)
        primary = primary_video_track_id(working)
        sequence = sequence_of(working)
        at = sound_at = position            # pictures and sound files each in a row of their own
        for result, asset in zip(results, assets):
            if is_sound_only(result):
                end = sound_at + result.duration_ms
                lane = free_sound_lane(working, sound_at, end) or create_audio_track(working)
                add_audio_clip(working, lane.id, asset.asset_id, timeline_in_ms=sound_at)
                sound_at = end
                continue
            length = placed_length(result)
            clip = add_video_clip(working, track.id, asset.asset_id, timeline_in_ms=at, source_out_ms=length,
                                  audio_enabled=bool(result.has_audio))
            if transform:
                clip = next(c for c in track_of(working, track.id).clips if c.id == clip.id)
                values = transform(result) if callable(transform) else transform
                for key, value in values.items():
                    setattr(clip.transform, key, value)
                clip.transform.validate()
            if track.id == primary:
                sequence.empty_timeline = False
                sequence.segments.append(VideoSegment(id=clip.id, source_path=result.source_path,
                    source_in_ms=0, source_out_ms=length,
                    timeline_in_ms=at, timeline_out_ms=at+length))
            at += length
        sequence.segments.sort(key=lambda s: (s.timeline_in_ms, s.id))
        self.track_id = track.id if track is not None else ""
        if track is not None:
            working.studio_state["selected_video_track_id"] = track.id
        self._finish(working)


def track_of(project, track_id):
    return next(t for t in project.video_tracks if t.id == track_id)


def put_new_track_at(command, project, index):
    """Move the video track a ``SourceInsertCommand`` made on top to ``index`` in ``video_tracks``
    (0 is the bottom; the main picture stays the bottom lane) before the command is pushed."""
    made = str(command.placement.get('video_track_id') or '')
    if not made or index is None or any(t.id == made for t in project.video_tracks):
        return
    videos = command.after[0]
    track = next((t for t in videos if t.id == made), None)
    if track is None:
        return
    videos.remove(track)
    insert_video_track(videos, track, index, primary_video_track_id(project))


class LibraryDropCommand(QUndoCommand):
    """A 素材库 file dropped where the drag showed (2026-12-10): into the media pool and onto
    ``video_target``, or a new track made at ``new_index``; sound alone onto ``audio_target``. One undo
    step. ``asset_vault_ui.VaultInsert`` with the track chosen by the drop instead of the first free one;
    ``selection`` is the source monitor's marks, as there."""

    def __init__(self, project, path, identity, position, *, pip=False, video_target='new', new_index=None,
                 audio_target='new', selection=None):
        from ..timeline.source_selection import SourceInsertCommand, SourceSelection, source_state
        from ..timeline.studio_media_commands import MediaPoolAssetsCommand
        from .asset_vault_ui import vault_metadata
        super().__init__('贴图加入画中画' if pip else '从本机素材库加入时间线')
        self.project=project
        staging = copy.copy(project)
        staging.media_pool = copy.deepcopy(project.media_pool)
        staging.studio_state = dict(project.studio_state)
        staging.studio_state['source_monitor'] = copy.deepcopy(staging.studio_state.get('source_monitor', {}))
        duration, video, audio = vault_metadata(path, identity)
        asset = add_media_asset(staging, path, fingerprint=str(identity.get('fingerprint') or ''),
                                duration_ms=duration, video_metadata=video, audio_metadata=audio, materialize_audio=False)
        mode = 'auto'
        if selection:
            state = source_state(staging, asset.asset_id)
            for key in ('in_ms', 'out_ms', 'stream_index'):
                if selection.get(key) is not None:
                    state[key] = int(selection[key])
                elif key in selection:
                    state.pop(key, None)
            mode = str(selection.get('mode') or 'auto')
        chosen = SourceSelection.capture(staging, asset.asset_id, 'video' if pip else mode)
        targets = ('new', audio_target) if chosen.mode == 'audio' else (video_target, 'new')
        self.pool = MediaPoolAssetsCommand(project, staging.media_pool) if staging.media_pool != project.media_pool else None
        self.insert = SourceInsertCommand(staging, chosen, position, *targets)
        self.insert.project = project
        if chosen.mode != 'audio' and targets[0] == 'new':
            put_new_track_at(self.insert, project, new_index)
        self.made_track = 'new' in targets[:1] if chosen.mode != 'audio' else audio_target == 'new'
        self.track_id = str(self.insert.placement.get('audio_track_id' if chosen.mode == 'audio' else 'video_track_id') or '')
        if pip:
            track = next(t for t in self.insert.after[0] if t.id == self.insert.placement['video_track_id'])
            clip = next(c for c in track.clips if c.asset_id == asset.asset_id and c.timeline_in_ms == position)
            clip.transform.scale_x = clip.transform.scale_y = .4
            clip.transform.position_x = clip.transform.position_y = .73

    def redo(self):
        if self.pool:
            self.pool.redo()
        self.insert.redo()

    def undo(self):
        self.insert.undo()
        if self.pool:
            self.pool.undo()
