"""Resolve Q/W from one playhead snapshot before any change is made."""
from dataclasses import dataclass, replace

from .studio_edit_sequence import projected_cues


MAIN_LOCKED = 'V1 已锁定，没有剪；要剪别的轨道，请先点选那里的片段'


class NothingToCut(ValueError):
    """Q/W left everything as it was; ``reason`` is what the diagnostics record."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class Target:
    start: int
    end: int
    video_ids: tuple[str, ...]
    independent_audio: bool = False
    gap: bool = False
    trim_id: tuple = ()
    lane_id: str = ''
    clip_id: str = ''


def resolve(project, point, before, *, timeline=None, track_id='', locked_speakers=()):
    """The one interval Q (``before``) or W removes at the playhead.

    What counts, in this order (user, 2026-12-23): a chosen track header; a chosen
    clip the playhead stands in; V1; the other picture tracks from the top; sound.
    A chosen clip somewhere else decides nothing, and neither does any caption.
    A clip holds [start, end): exactly on a cut the playhead is at the start of the
    clip on its right, so Q has no length and W would take that whole clip. Both
    leave the film alone and say so.

    Without a choice V1 decides alone: where V1 is locked nothing is cut, since its captions would
    leave it, and where V1 has a hole nothing beyond that hole goes, however long the clip or the
    music across it is.
    """
    from .studio_clip_edit import video_track_locked
    from .studio_media_pool import SOUND_LOCKED, primary_video_track_id
    from .native_intervals import media
    from .studio_caption_timeline import DISABLED_KEY, locked_caption_speakers

    video, audio = project.video_tracks, project.audio_tracks
    locked_video = {t.id for t in video if video_track_locked(project, t)}
    linked = {g.id for g in project.av_track_groups if g.linked}
    locked_follows = {c.linked_video_clip_id for t in audio if t.locked for c in t.clips
                      if t.stream_ordinal >= 0 or c.link_group_id in linked}
    owners = {c.id: t.id for t in video for c in t.clips}
    locked_until = {t.id: (max((c.timeline_out_ms for c in t.clips if c.id in locked_follows), default=0)
                           if locked_follows else 0) for t in video}
    header = getattr(timeline, 'selected_track_header', None)
    preferred = ('', track_id) if track_id else header if header and header[0] in {'video', 'audio'} else None
    primary = primary_video_track_id(project)
    # Keep every explicitly selected clip in candidate ranking. A stale
    # selection off the playhead can never extend the interval.
    selected = (set(getattr(timeline, 'selected_segment_ids', ()))
                | set(getattr(timeline, 'selected_audio_clip_ids', ())))
    active_video = getattr(timeline, 'selected_video_clip_id', '')
    if active_video:
        selected.add(active_video)
    active_audio_track = (getattr(timeline, 'selected_audio_track_id', '')
                          if getattr(timeline, 'selected_audio_clip_ids', ()) else '')

    def affected_video_ids(start):
        return tuple(t.id for t in video if t.id not in locked_video and locked_until[t.id] <= start)

    ranked = []
    for is_audio, lanes in ((False, sorted(reversed(video), key=lambda t: t.id != primary)), (True, audio)):
        for order, lane in enumerate(lanes):
            if (lane.locked if is_audio else lane.id in locked_video):
                continue
            # Include the outgoing edge so an exact cut remains a protected miss.
            hits = (media(timeline, lane, max(0, point - 1), point + 1)
                    if getattr(timeline, 'project', None) is project else None)
            for clip in lane.clips if hits is None else hits:
                if not clip.timeline_in_ms <= point <= clip.timeline_out_ms:
                    continue
                start, end = ((clip.timeline_in_ms, point) if before else (point, clip.timeline_out_ms))
                participates = affected_video_ids(start)
                if is_audio:
                    follows = lane.stream_ordinal >= 0 or clip.link_group_id in linked
                    owner = owners.get(clip.linked_video_clip_id) if follows else None
                    if follows and owner not in participates:
                        continue
                else:
                    if lane.id not in participates:
                        continue
                    owner = lane.id
                lane_kind = 'audio' if is_audio else 'video'
                is_preferred = bool(preferred and preferred[1] == lane.id and preferred[0] in ('', lane_kind))
                chosen = clip.id in selected and point < clip.timeline_out_ms
                # A clip of V1 that is switched off is still V1's piece of the film: a longer clip
                # above it does not take its place.
                shown = lane.enabled and clip.enabled or not is_audio and lane.id == primary
                rank = (not is_preferred, not chosen, point == clip.timeline_out_ms,
                        lane.id != active_audio_track, not shown, is_audio, order, clip.id)
                trim_id = () if is_audio else (lane.id, clip.id, point, before)
                ranked.append((rank, Target(start, end, participates, is_audio and not owner,
                                            trim_id=trim_id, lane_id=lane.id, clip_id=clip.id),
                               point in (clip.timeline_in_ms, clip.timeline_out_ms)))

    main = next((t.clips for t in video if t.id == primary), ())
    hole = None
    if ranked:
        rank, target, at_edge = min(ranked, key=lambda item: item[0])
        chosen = not rank[0] or not rank[1]
        if not chosen and primary in locked_video and main:
            raise NothingToCut('track_locked', MAIN_LOCKED)
        if (not chosen and main and target.lane_id != primary
                and not any(c.timeline_in_ms <= point < c.timeline_out_ms for c in main)):
            hole = (max((c.timeline_out_ms for c in main if c.timeline_out_ms <= point), default=0),
                    min((c.timeline_in_ms for c in main if c.timeline_in_ms > point), default=None))
            start = max(target.start, hole[0])
            target = replace(target, trim_id=(), start=start, end=target.end if hole[1] is None else min(target.end, hole[1]),
                             video_ids=affected_video_ids(start))
            if not target.independent_audio or hole[1] is None:
                hole = None                 # a picture there, or sound after the end of the film: that is cut
    if ranked and hole is None:
        if at_edge or target.start == target.end:
            raise NothingToCut('exact_boundary', '播放头已在剪辑边界，未波纹删除')
        if main and primary not in locked_video and primary not in target.video_ids:
            # Only the sound of the recording is locked. Moving everything else would take the captions off it.
            raise NothingToCut('track_locked', SOUND_LOCKED)
        return target

    all_clips = [c for t in (*video, *audio) for c in t.clips]
    if hole is None and any(c.timeline_in_ms <= point <= c.timeline_out_ms for c in all_clips):
        raise NothingToCut('track_locked', '播放头没有可编辑的音视频片段；锁定轨道保持原位')

    # Empty space: remove only the part towards the previous / next boundary.
    # Never touch content on another lane or operate in the infinite tail. Music across a hole of V1
    # plays on, as it does when a piece of V1 is cut.
    if hole is not None:
        previous, following = hole
    else:
        following = min((c.timeline_in_ms for c in all_clips if c.timeline_in_ms > point), default=None)
        if following is None:
            raise NothingToCut('no_clip', '播放头没有可编辑的音视频片段或有界空隙')
        previous = max((c.timeline_out_ms for c in all_clips if c.timeline_out_ms < point), default=0)
    start, end = (previous, point) if before else (point, following)
    if start >= end:
        raise NothingToCut('exact_boundary', '播放头已在剪辑边界，未波纹删除')
    for lane in (*video, *audio):
        if lane.locked and any(c.timeline_out_ms > start for c in lane.clips):
            raise NothingToCut('track_locked', '空隙后方有锁定音视频轨道，不能同步闭合')
    locked_cues = locked_caption_speakers(project, None, set(locked_speakers) | set(
        getattr(timeline, 'locked_speakers', ())))
    locked_cues.update(project.studio_state.get(DISABLED_KEY, ()))
    if any((c.start_ms < end and c.end_ms > start) or
           (c.end_ms > start and c.speaker_id in locked_cues) for c in projected_cues(project)):
        raise NothingToCut('captions_in_gap', '空隙中有字幕或受影响的字幕轨道不能波纹同步，未删除')
    return Target(start, end, affected_video_ids(start), gap=True)
