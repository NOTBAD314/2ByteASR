"""Resolve Q/W from one playhead snapshot before any change is made."""
from dataclasses import dataclass

from .studio_edit_sequence import projected_cues


@dataclass(frozen=True)
class Target:
    start: int
    end: int
    video_ids: tuple[str, ...]
    independent_audio: bool = False
    gap: bool = False


def resolve(project, point, before, *, timeline=None, track_id='', locked_speakers=()):
    from .studio_clip_edit import video_track_locked
    from .studio_caption_timeline import DISABLED_KEY, locked_caption_speakers

    video, audio = project.video_tracks, project.audio_tracks
    locked_video = {t.id for t in video if video_track_locked(project, t)}
    linked = {g.id for g in project.av_track_groups if g.linked}
    locked_follows = {c.linked_video_clip_id for t in audio if t.locked for c in t.clips
                      if t.stream_ordinal >= 0 or c.link_group_id in linked}
    owners = {c.id: t.id for t in video for c in t.clips}
    locked_until = {t.id: max((c.timeline_out_ms for c in t.clips if c.id in locked_follows), default=0)
                    for t in video}
    header = getattr(timeline, 'selected_track_header', None)
    preferred = ('', track_id) if track_id else header if header and header[0] in {'video', 'audio'} else None
    if preferred is None and getattr(timeline, 'selected_video_track_id', ''):
        preferred = ('video', timeline.selected_video_track_id)
    # Keep every explicitly selected clip in candidate ranking. A stale
    # selection off the playhead can never extend the interval.
    selected = (set(getattr(timeline, 'selected_segment_ids', ()))
                | set(getattr(timeline, 'selected_audio_clip_ids', ())))
    active_video = getattr(timeline, 'selected_video_clip_id', '')
    if active_video:
        selected.add(active_video)
    active_audio_track = getattr(timeline, 'selected_audio_track_id', '') if getattr(
        timeline, 'selected_audio_clip_ids', ()) else ''

    def affected_video_ids(start):
        return tuple(t.id for t in video if t.id not in locked_video and locked_until[t.id] <= start)

    ranked = []
    for is_audio, lanes in ((False, list(reversed(video))), (True, audio)):
        for order, lane in enumerate(lanes):
            if (lane.locked if is_audio else lane.id in locked_video):
                continue
            for clip in lane.clips:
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
                rank = (not is_preferred, clip.id not in selected,
                        lane.id != active_audio_track, not (lane.enabled and clip.enabled), is_audio, order,
                        point == clip.timeline_out_ms, clip.id)
                ranked.append((rank, Target(start, end, participates, is_audio and not owner),
                               point in (clip.timeline_in_ms, clip.timeline_out_ms)))

    if ranked:
        _, target, at_edge = min(ranked, key=lambda item: item[0])
        if at_edge or target.start == target.end:
            raise ValueError('播放头已在剪辑边界，未波纹删除')
        return target

    all_clips = [c for t in (*video, *audio) for c in t.clips]
    if any(c.timeline_in_ms <= point <= c.timeline_out_ms for c in all_clips):
        raise ValueError('播放头没有可编辑的音视频片段；锁定轨道保持原位')

    # Empty space: remove only the part towards the previous / next boundary.
    # Never touch content on another lane or operate in the infinite tail.
    following = min((c.timeline_in_ms for c in all_clips if c.timeline_in_ms > point), default=None)
    if following is None:
        raise ValueError('播放头没有可编辑的音视频片段或有界空隙')
    previous = max((c.timeline_out_ms for c in all_clips if c.timeline_out_ms < point), default=0)
    start, end = (previous, point) if before else (point, following)
    if start >= end:
        raise ValueError('播放头已在剪辑边界，未波纹删除')
    for lane in (*video, *audio):
        if lane.locked and any(c.timeline_out_ms > start for c in lane.clips):
            raise ValueError('空隙后方有锁定音视频轨道，不能同步闭合')
    locked_cues = locked_caption_speakers(project, None, set(locked_speakers) | set(
        getattr(timeline, 'locked_speakers', ())))
    locked_cues.update(project.studio_state.get(DISABLED_KEY, ()))
    if any((c.start_ms < end and c.end_ms > start) or
           (c.end_ms > start and c.speaker_id in locked_cues) for c in projected_cues(project)):
        raise ValueError('空隙中有字幕或受影响的字幕轨道不能波纹同步，未删除')
    return Target(start, end, affected_video_ids(start), gap=True)
