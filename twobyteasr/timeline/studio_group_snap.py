"""Resolve one rigid displacement against stationary project geometry."""
from bisect import bisect_left, bisect_right
from itertools import chain

from .studio_edit_sequence import projected_cues, sequence_of
from .studio_snap_policy import SnapPoint, rank


def snap_group_delta(project, selection, delta, *, playhead, threshold, held=None, extra_targets=None,
                     cue_destinations=None):
    moving, stationary, lanes = set(), [SnapPoint(0, '时间轴零点'), SnapPoint(playhead, '播放头')], []
    moving_video = selection.video_ids
    linked = {g.id for g in project.av_track_groups if g.linked}
    for kind, tracks, ids in (('video', project.video_tracks, moving_video),
                              ('audio', project.audio_tracks, selection.audio_ids)):
        for track in tracks:
            selected, fixed = [], []
            lane = kind, track.id
            for clip in track.clips:
                interval = clip.timeline_in_ms, clip.timeline_out_ms
                follows = (kind == 'audio' and (track.stream_ordinal >= 0 or clip.link_group_id in linked)
                           and clip.linked_video_clip_id in moving_video)
                if clip.id in ids or follows:
                    moving.update((value, lane) for value in interval)
                    selected.append(interval)
                else:
                    stationary.extend(SnapPoint(value, f'{track.id} 片段边界', lane) for value in interval)
                    fixed.append(interval)
            if selected:
                lanes.append((selected, fixed))
    for cue in projected_cues(project):
        if cue.id in selection.cue_ids:
            lane = 'subtitle', (cue_destinations or {}).get(cue.id, cue.speaker_id)
            moving.update(((cue.start_ms, lane), (cue.end_ms, lane)))
        else:
            lane = 'subtitle', cue.speaker_id
            stationary.extend((SnapPoint(cue.start_ms, '字幕开头', lane), SnapPoint(cue.end_ms, '字幕结尾', lane)))
    stationary.extend(SnapPoint(m.time_ms, f'标记 {m.label}') for m in sequence_of(project).markers)
    stationary.sort(key=lambda p: p.time)
    times = [p.time for p in stationary]
    minimum = min((value for value, _lane in moving), default=0)
    delta = max(-minimum, int(delta))
    choices = []
    radius = threshold * 1.5
    collisions = {}
    for edge, lane in moving:
        value = edge + delta
        lo, hi = bisect_left(times, value - radius), bisect_right(times, value + radius)
        targets = stationary[lo:hi]
        if extra_targets:
            targets = chain(targets, (SnapPoint(t, label) for t, label in extra_targets(value, radius)))
        for point in targets:
            moving_edge = lane, edge
            priority = rank(point, value, lane, threshold, held=held, moving_edge=moving_edge)
            candidate = point.time - edge
            if priority is None or candidate < -minimum:
                continue
            if candidate not in collisions:
                collisions[candidate] = any(a+candidate < d and b+candidate > c
                    for selected, fixed in lanes for a, b in selected for c, d in fixed)
            if not collisions[candidate]:
                key = (*priority, point.time, edge, point.label, lane, point.lane or ('', ''))
                choices.append((key, point, moving_edge, candidate))
    if not choices:
        return delta, None
    _, point, moving_edge, delta = min(choices, key=lambda item: item[0])
    return delta, point.guide(moving_edge)
