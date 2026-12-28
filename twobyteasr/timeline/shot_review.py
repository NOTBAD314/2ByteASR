"""Project source-frame evidence onto an immutable view of the current edit.

A correction rolls one existing join. It never fills a gap, changes the
overall duration, or publishes partly validated edits.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class ShotTarget:
    project_id: int
    track_id: str
    clip_id: str
    asset_id: str
    path: str
    source_in_ms: int
    source_out_ms: int
    timeline_in_ms: int
    timeline_out_ms: int
    playback_rate: float
    duration_ms: int
    fingerprint: str
    audio: tuple
    reason: str

    def timeline(self, source_ms):
        delta = Fraction((source_ms-self.source_in_ms)*(self.timeline_out_ms-self.timeline_in_ms),
                         self.source_out_ms-self.source_in_ms)
        return self.timeline_in_ms + round(delta)


@dataclass(frozen=True)
class ReviewEvent:
    time_ms: int
    kind: str
    frame_count: int
    clip_id: str
    track_id: str
    action: str
    reason: str
    label: str
    source_ms: int
    score: float
    edge_ms: int | None = None
    neighbor_id: str = ''
    source_stamp: tuple = ()
    neighbor_stamp: tuple = ()
    trim_ms: int | None = None


def snapshot_targets(project):
    """GUI thread only. No open, stat, media decoding, or project edits here."""
    from .held_pictures import held
    from .studio_clip_edit import video_track_locked
    from .studio_transitions import transition_records
    assets = {a.asset_id:a for a in project.media_pool}
    transitions = {str(r.get(k)) for r in transition_records(project)
                   for k in ('left_clip_id','right_clip_id','left_linked_video_clip_id','right_linked_video_clip_id')
                   if r.get(k)}
    links = {g.audio_track_id:g.video_track_id for g in project.av_track_groups if g.linked}
    sounds = defaultdict(list)
    for lane in project.audio_tracks:
        for sound in lane.clips:
            if sound.linked_video_clip_id:
                sounds[sound.linked_video_clip_id].append((lane.id, sound.id, sound.asset_id, lane.locked,
                    links.get(lane.id), sound.source_in_ms, sound.source_out_ms, sound.timeline_in_ms,
                    sound.timeline_out_ms, sound.playback_rate))
    out = []
    for track in project.video_tracks:
        if not track.enabled:
            continue
        for c in track.clips:
            asset = assets.get(c.asset_id)
            if (not c.enabled or asset is None or asset.offline or not asset.canonical_source or held(asset)
                    or c.timeline_out_ms <= c.timeline_in_ms or c.source_out_ms <= c.source_in_ms):
                continue
            audio = tuple(sounds[c.id])
            reason = ''
            if video_track_locked(project, track):
                reason = '视频轨已锁定'
            elif any(row[3] for row in audio):
                reason = '关联音轨已锁定'
            elif c.id in transitions or any(row[1] in transitions for row in audio):
                reason = '片段带有转场，请手动复核'
            elif any(row[4] not in (None,track.id) for row in audio):
                reason = '关联音轨与视频轨不匹配'
            out.append(ShotTarget(id(project), track.id, c.id, c.asset_id, str(asset.canonical_source),
                                  c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms,
                                  c.playback_rate, asset.duration_ms, asset.fingerprint, audio, reason))
    return tuple(sorted(out,key=lambda t:(t.track_id,t.timeline_in_ms,t.clip_id)))


def _unit(clip):
    return (clip.playback_rate == 1 and
            clip.source_out_ms-clip.source_in_ms == clip.timeline_out_ms-clip.timeline_in_ms)


def _roll_check(clip, adjacent, head, time, kind):
    if clip.reason:
        return clip.reason, False
    edge = clip.timeline_in_ms if head else clip.timeline_out_ms
    if adjacent is None or (adjacent.timeline_out_ms if head else adjacent.timeline_in_ms) != edge:
        return '没有紧邻的片段，修剪会留下空隙', False
    if adjacent.reason:
        return adjacent.reason, False
    if not _unit(clip) or not _unit(adjacent):
        return '变速片段，请手动对齐', False
    if not clip.timeline_in_ms < time < clip.timeline_out_ms:
        return '片段太短，请手动复核', False
    if head and adjacent.source_out_ms + time-edge > adjacent.duration_ms:
        return '前一段没有足够的尾部素材', False
    if not head and adjacent.source_in_ms + time-edge < 0:
        return '后一段没有足够的开头素材', False
    continuous = clip.path == adjacent.path and (adjacent.source_out_ms == clip.source_in_ms if head
                                                else clip.source_out_ms == adjacent.source_in_ms)
    if continuous and kind != 'residual':
        return '源画面连续，移动剪辑点无法消除异常帧', True
    return '',continuous


def _unsafe_handle(lookup, neighbor, head, delta):
    """The frames revealed by a roll must not contain another detected defect."""
    events, starts, limits = lookup[neighbor.path]
    boundary = neighbor.source_out_ms if head else neighbor.source_in_ms
    lo, hi = sorted((boundary, boundary + delta))
    for event in events[bisect_right(limits,lo):bisect_right(starts,hi)]:
        if event.kind == 'cut':
            # A cut exactly at the new join is fine. A cut at the old join
            # puts frames from a different shot inside the extended clip.
            if event.start_ms == boundary or lo < event.start_ms < hi:
                return True
        elif event.start_ms < hi and event.end_ms > lo:
            return True
    return False


def project_events(targets, results_by_str_path):
    """Count actual presented frames, not a nominal fps approximation."""
    projected = []
    # A recording may be used thousands of times. Restrict each lookup to
    # events that intersect this occurrence, including runs spanning its in point.
    lookup = {}
    for path, result in results_by_str_path.items():
        events = sorted(result.events, key=lambda e:e.start_ms)
        limits = []
        for event in events:
            limits.append(max(limits[-1] if limits else 0, event.end_ms, event.start_ms+1))
        lookup[path] = (events, [e.start_ms for e in events], limits)
    for index, clip in enumerate(targets):
        result = results_by_str_path.get(clip.path)
        if not result:
            continue
        pts = result.pts_ms
        lo, hi = clip.source_in_ms, clip.source_out_ms
        first = max(0, bisect_right(pts,lo)-1)
        last = min(len(pts)-1, bisect_left(pts,hi))
        events, starts, limits = lookup[clip.path]
        for event in events[bisect_right(limits,lo):bisect_left(starts,hi)]:
            kind = event.kind
            a, b = max(lo,event.start_ms), min(hi,event.end_ms)
            if kind == 'cut':
                if not lo < event.start_ms < hi:
                    continue
                left = bisect_left(pts, a)-first
                right = last-bisect_left(pts, a)
                count = min(left,right)
                near = 1 <= count <= 3 and lo >= pts[0] and hi <= pts[-1]
                head = left < right or (left == right and
                       (index+1 == len(targets) or targets[index+1].track_id != clip.track_id
                        or targets[index+1].timeline_in_ms != clip.timeline_out_ms))
                source = a
                if near:
                    kind = 'residual'
                else:
                    count = 1
            elif kind in ('black','flash') and b > a:
                count = (bisect_left(pts,b)-max(0,bisect_right(pts,a)-1)) if pts else event.frame_count
                near = 1 <= count <= 3 and (a == lo or b == hi)
                head = a == lo
                source = b if near and head else a
            else:
                continue
            time = clip.timeline(source)
            edge,neighbor,continuous = None,None,False
            neighbor_stamp = ()
            reason = clip.reason
            if near:
                pos = index + (-1 if head else 1)
                if 0 <= pos < len(targets) and targets[pos].track_id == clip.track_id:
                    neighbor = targets[pos]
                edge = clip.timeline_in_ms if head else clip.timeline_out_ms
                reason,continuous = _roll_check(clip, neighbor, head, time, kind)
                if neighbor and not reason:
                    other = results_by_str_path.get(neighbor.path)
                    if other is None:
                        reason = '相邻片段未完成检测，无法确认可用素材'
                    else:
                        neighbor_stamp = tuple(other.source_stamp)
                        if (head and other.pts_ms and
                                neighbor.source_out_ms+time-edge > other.pts_ms[-1]):
                            reason = '前一段的实际画面不足以补齐'
                        elif not continuous and _unsafe_handle(lookup,neighbor,head,time-edge):
                            reason = '相邻片段补入的画面另有切镜或异常帧，请手动复核'
                action = 'trim'
            elif kind == 'cut':
                if not clip.timeline_in_ms < time < clip.timeline_out_ms:
                    reason = '与已有剪辑点重合'
                action = 'split'
            else:
                reason = reason or '请确认是否为有意保留的画面'
                action = ''
            label = {'cut':'镜头切换','residual':'剪辑点附近残帧','black':'黑帧','flash':'闪帧'}[kind]
            if near:
                label += (' · 片头' if head else ' · 片尾') + f' {count} 帧'
                if continuous and not reason:
                    label += ' · 仅对齐剪辑点，内容不变'
            # Jump to the first offending frame. At a clip head the safe
            # correction lies after that frame, not at the marker itself.
            projected.append(ReviewEvent(clip.timeline(a),kind,count,clip.clip_id,clip.track_id,'' if reason else action,
                                         reason,label,source,event.score,edge,neighbor.clip_id if neighbor else '',
                                         tuple(result.source_stamp),neighbor_stamp,
                                         time if near and not reason else None))
    return tuple(sorted(projected,key=lambda e:(e.time_ms,e.track_id,e.clip_id,e.kind)))


def build_review_command(project, targets, choices, *, page=None, checked_stamps=None):
    """Construct one standard media edit. All mutations happen on its private draft."""
    from .studio_clip_edit import _working_copy, _split, _split_preserves_captions, trim_picture, _finalize_edit
    from .studio_media_pool import asset_by_id
    choices = tuple(choices)
    if not choices:
        raise ValueError('请先选择要处理的镜头')
    if tuple(targets) != snapshot_targets(project):
        raise ValueError('工程或轨道已变化，请重新检测')
    index = {(c.track_id,c.clip_id):c for c in targets}
    stamps = {} if checked_stamps is None else checked_stamps

    def verify(path, expected):
        if not expected:
            return
        if checked_stamps is None and path not in stamps:
            from ..media.shot_cache import source_stamp
            try:
                stamps[path] = source_stamp(path)
            except OSError as exc:
                raise ValueError('素材不可用，请重新检测') from exc
        if stamps.get(path) != expected:
            raise ValueError('原素材发生变化，请重新检测')

    rolls, splits = {}, set()
    for item in choices:
        clip = index.get((item.track_id,item.clip_id))
        if not clip or clip.reason or item.action not in ('split','trim'):
            raise ValueError(item.reason or '该标记仅供复核')
        edit_time = item.trim_ms if item.action == 'trim' else item.time_ms
        if clip.timeline(item.source_ms) != edit_time or not clip.source_in_ms < item.source_ms < clip.source_out_ms:
            raise ValueError('切点不在片段内，请重新检测')
        verify(clip.path,item.source_stamp)
        if item.action == 'split':
            if item.kind != 'cut':
                raise ValueError('只能在镜头切换处切割')
            splits.add((clip.track_id,clip.clip_id,item.time_ms))
            continue
        head = item.edge_ms == clip.timeline_in_ms
        adjacent = index.get((clip.track_id,item.neighbor_id))
        why,_ = _roll_check(clip,adjacent,head,edit_time,item.kind)
        if why or not 1 <= item.frame_count <= 3 or item.edge_ms not in (clip.timeline_in_ms,clip.timeline_out_ms):
            raise ValueError(why or '当前剪辑点不适合修剪')
        verify(adjacent.path,item.neighbor_stamp)
        key = clip.track_id,item.edge_ms
        if key in rolls:
            raise ValueError('同一剪辑点只能选择一个修正位置')
        rolls[key] = (adjacent,clip,edit_time) if head else (clip,adjacent,edit_time)
    working = _working_copy(project, independent=bool(rolls), preserve_captions=_split_preserves_captions(project))
    tracks = {t.id:t for t in working.video_tracks}
    clips = {(t.id,c.id):c for t in tracks.values() for c in t.clips}
    for (lane,_),(left,right,time) in sorted(rolls.items()):
        l,r = clips[lane,left.clip_id],clips[lane,right.clip_id]
        trim_picture(working,l,l.timeline_in_ms,time,asset_by_id(working,l.asset_id))
        trim_picture(working,r,time,r.timeline_out_ms,asset_by_id(working,r.asset_id))
    for lane,key,time in sorted(splits,reverse=True):
        _split(working, tracks[lane], clips[lane,key], time)
    for lane in tracks.values():
        lane.clips.sort(key=lambda c:(c.timeline_in_ms,c.id))
    return _finalize_edit(project,working,'调整镜头剪辑点',page=page,
                          playhead_after=page.timeline.playhead_ms if page else None)
