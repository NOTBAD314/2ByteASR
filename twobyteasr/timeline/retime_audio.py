"""Audio ownership and conflict checks for the Studio constant-speed transaction.

Resolve against the *original* half-open timeline. A sound that overlaps any
changed shot and has its own project clock must stay whole throughout a batch.
Linked components are materialized from picture, never shifted by this plan.
"""
from __future__ import annotations

from types import SimpleNamespace

from ..projects.save_ownership import reads_owned_project
from .audio_keyframes import KEY as CURVES
from .studio_transitions import KEY as TRANSITIONS


def _where(project, lane, clip):
    from .cut_compile import clip_name
    asset = next((a for a in project.media_pool if a.asset_id == clip.asset_id), None)
    name = clip_name(clip, asset) or clip.asset_id
    return (f'音轨「{lane.name or lane.id}」({lane.id}) 的「{name}」'
            f'（{clip.timeline_in_ms}–{clip.timeline_out_ms} 毫秒）')


@reads_owned_project
def check_components(project, *, multistream_only=False):
    """A timing command must not repair a stale link or publish probe metadata.

    sync_linked_av_contract can otherwise overwrite a stale component or
    write stream_lanes_for on the shared asset even if the edit is refused.
    """
    from ..media.audio_streams import asset_streams

    # AudioClip.stream_index is the relative audio ordinal, not the container index.
    # Check before the AV materializer can normalize a changed stream or drop it.
    if multistream_only and not any(t.stream_ordinal >= 0 for t in project.audio_tracks):
        # Keep ordinary single-stream razor edits independent of film length.
        if not any(isinstance(rows := (a.audio_metadata or {}).get('streams'), (tuple, list))
                   and len(rows) > 1 for a in project.media_pool):
            return
    streams, pending, silent = {}, {}, set()
    for asset in project.media_pool:
        if (asset.audio_metadata or {}).get('has_audio') is False:
            silent.add(asset.asset_id)
        if (asset.audio_metadata or {}).get('streams'):
            rows = asset_streams(asset)
            streams[asset.asset_id] = {row['ordinal'] for row in rows}
            if len(rows) > 1:
                pending[asset.asset_id] = asset
    occupied = set()
    groups = {g.audio_track_id: g for g in project.av_track_groups if g.linked}
    videos = {(t.id, c.id): c for t in project.video_tracks for c in t.clips}
    attached = set()
    for lane in project.audio_tracks:
        group = groups.get(lane.id)
        if group is None and lane.stream_ordinal < 0:
            continue
        owner = group.video_track_id if group else lane.linked_video_track_id
        seen = set()
        for sound in lane.clips:
            key = sound.linked_video_clip_id
            if not key:
                if lane.stream_ordinal >= 0:
                    raise ValueError(f'{_where(project, lane, sound)}缺少关联片段，请先检查音频流')
                continue
            picture = videos.get((owner, key))
            if (key in seen or picture is None or sound.link_group_id != (group.id if group else '')
                    or any(getattr(sound, field) != getattr(picture, field)
                           for field in ('asset_id', 'source_in_ms', 'source_out_ms',
                                         'timeline_in_ms', 'timeline_out_ms', 'playback_rate'))):
                raise ValueError(f'{_where(project, lane, sound)}与关联画面不一致，请先检查音画关联')
            available = streams.get(sound.asset_id)
            stream = (owner, key, sound.stream_index)
            if (stream in occupied
                    or (available is not None and sound.stream_index not in available)
                    or (lane.stream_ordinal >= 0 and (sound.asset_id in silent or not available
                                                       or sound.stream_index != lane.stream_ordinal))):
                raise ValueError(f'{_where(project, lane, sound)}的音频流与素材或关联轨道不一致，请先检查音频流')
            occupied.add(stream)
            seen.add(key)
            if group:
                attached.add((owner, key))
    for (track, key), clip in videos.items():
        asset = pending.get(clip.asset_id)
        if (asset and (clip.audio_enabled or (track, key) in attached)
                and track not in (asset.audio_metadata.get('stream_lanes_for') or ())):
            raise ValueError(f'「{asset.display_name}」在 {track} 的音频流尚未同步，请等音轨加载完成后再试')


class ConfirmIndependentSound(ValueError):
    """A duration heuristic alone cannot decide whether the user meant a music bed."""
    def __init__(self, project, lane, clip, identity):
        self.identity = identity
        super().__init__(f'{_where(project, lane, clip)}的时长接近原片，可能是同步录音。'
                         '若它是独立配乐，请确认保留原位后再应用。')


def _possible_bed(project, lane, clip):
    from .cut_ripple import SPOKEN, STEMS
    asset = next((item for item in project.media_pool if item.asset_id == clip.asset_id), None)
    if (not asset or lane.stream_ordinal >= 0 or lane.linked_video_track_id or lane.locked
            or clip.linked_video_clip_id or clip.link_group_id
            or any(g.audio_track_id == lane.id for g in project.av_track_groups)
            or any(lane.id == row.get('source') or lane.id in row.get('lanes', ())
                   for row in project.studio_state.get(STEMS) or ())
            or SPOKEN.search(f'{lane.name} {asset.display_name} {asset.canonical_source}')
            or any(v.asset_id == clip.asset_id for t in project.video_tracks for v in t.clips)):
        return None
    return (lane.id, lane.name, clip.id, clip.asset_id, asset.canonical_source, str(asset.fingerprint),
            clip.stream_index, clip.source_in_ms, clip.source_out_ms,
            clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate)


def fixed_sounds(project, moves, ripple, ledger, recordings, *, confirmed=()):
    """Prove which overlapping sounds can remain on their project clock.

    A detached recording can still carry a video ID. Conversely, a standalone
    sound can have no link at all and still have a recorded sync relationship.
    Neither is safe to classify by duration.
    """
    from .cut_compile import ai_clips

    own, beside = recordings
    placed = ai_clips(project, ledger)
    groups = {g.audio_track_id: g for g in project.av_track_groups}
    first = min(m.start for m in moves)
    fixed = set()
    for lane in project.audio_tracks:
        group = groups.get(lane.id)
        follower = lane.stream_ordinal >= 0
        for clip in lane.clips:
            a, b = clip.timeline_in_ms, clip.timeline_out_ms
            if b <= first:
                continue
            # Expansion must not run into a detached recording either.
            reaches = any(a < max(m.end, m.until) and b > m.start for m in moves)
            if not ripple and not reaches:
                continue
            if ripple and lane.locked:
                raise ValueError(f'{_where(project, lane, clip)}已锁定，请先解锁或关闭波纹')
            if reaches and clip.id in beside and clip.id not in own and clip.id not in placed:
                identity = _possible_bed(project, lane, clip)
                if identity is not None and any(a < m.end and b > m.start for m in moves):
                    if identity not in confirmed:
                        raise ConfirmIndependentSound(project, lane, clip, identity)
                    fixed.add((lane.id, clip.id))
                    continue
            if reaches and (clip.id in own or clip.id in beside):
                reason = '分离录音' if clip.id in own else '同步录音'
                raise ValueError(f'{_where(project, lane, clip)}是{reason}，请先处理与画面的同步')
            if clip.linked_video_clip_id:
                if group and not group.linked:
                    raise ValueError(f'{_where(project, lane, clip)}是分离录音，请先检查与画面的同步')
                if not follower and not group:
                    raise ValueError(f'{_where(project, lane, clip)}的画面关联已失效，请先检查关联音轨')
                continue
            if not any(a < m.end and b > m.start for m in moves):
                continue
            if follower or clip.link_group_id or group or lane.linked_video_track_id:
                raise ValueError(f'{_where(project, lane, clip)}的关联关系不明确，请先移到独立音轨')
            if clip.id in placed:
                raise ValueError(f'{_where(project, lane, clip)}按画面时刻放置，请先移开，变速后重新定位')
            fixed.add((lane.id, clip.id))
    return fixed


def manual_lanes(project, moved, fixed):
    """A manual envelope belongs to its lane. A ducking envelope follows picture."""
    lanes = set()
    for lane in project.audio_tracks:
        record = project.studio_state.get(CURVES, {}).get(lane.id, {})
        if not record:
            continue
        held = [c for c in lane.clips if (lane.id, c.id) in fixed]
        follows = any((c.linked_video_clip_id and c.timeline_out_ms > moved.start)
                      or (c.timeline_in_ms >= moved.end and (lane.id, c.id) not in fixed)
                      for c in lane.clips)
        if lane.locked and (record.get('duck') or follows and record.get('manual')):
            raise ValueError(f'音轨「{lane.name or lane.id}」已锁定，不能移动音量包络')
        if follows and record.get('manual'):
            if held:
                raise ValueError(f'{_where(project, lane, held[0])}要留在原位，同轨还有片段跟随波纹，'
                                 '音量包络无法同时对齐，请分轨或关闭波纹')
            lanes.add(lane.id)
        for kind in ('manual', 'duck'):
            if kind == 'manual' and lane.id not in lanes:
                continue
            points = record.get(kind) or ()
            if len({moved(row[0]) for row in points}) != len(points):
                raise ValueError(f'音轨「{lane.name or lane.id}」在 {moved.start}–{moved.end} 毫秒'
                                 '变速后音量包络关键帧会重合，请先调整关键帧')
    return lanes


def _transition_error(lane, row):
    edge = '转场' if row['edge'] == 'seam' else '淡入淡出'
    return ValueError(f'音轨「{lane.name or lane.id}」({lane.id}) 在 {row["start_ms"]}–{row["end_ms"]} 毫秒'
                      f'的{edge}无法保留，请先调整{edge}或更改变速范围')


def audio_state(project, draft):
    """Re-anchor a selected audio lane's transitions in the same MediaGraphCommand."""
    from .studio_transitions import _constraint, _graph

    rows = project.studio_state.get(TRANSITIONS, ())
    indices = [i for i, row in enumerate(rows)
               if row.get('media') == 'audio' and row.get('track_id') == draft.id]
    if not indices:
        return None
    after = list(rows)
    graph = _graph(SimpleNamespace(video_tracks=[], audio_tracks=[draft], media_pool=project.media_pool,
                                   studio_state={TRANSITIONS: [rows[i] for i in indices]}))
    for i in indices:
        try:
            result = _constraint(graph, rows[i])
        except ValueError as exc:
            raise _transition_error(draft, rows[i]) from exc
        if result['duration_ms'] != rows[i]['duration_ms']:
            raise _transition_error(draft, rows[i])
        after[i] = result
    return {**project.studio_state, TRANSITIONS: after}


def follow_manual(project, state, track, draft, chosen, ripple):
    """Transform a selected independent track only. Automatic ducking stays on the picture clock."""
    from .audio_keyframes import GainCurve, retimed
    from .clip_speed import Moved
    from .retime_clock import ClipClock
    from fractions import Fraction
    base = project.studio_state if state is None else state
    bank = base[CURVES]
    record = bank[track.id]
    curve = GainCurve.from_rows(record['manual'])
    after = {c.id: c for c in draft.clips}
    for clip in sorted(track.clips, key=lambda c: -c.timeline_in_ms):
        if clip.id not in chosen:
            continue
        other = after[clip.id]
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
        until = start + other.timeline_out_ms - other.timeline_in_ms
        if until == end:
            continue
        before = ClipClock(Fraction(clip.source_out_ms - clip.source_in_ms, end - start))
        new = ClipClock(Fraction(other.source_out_ms - other.source_in_ms, until - start))
        move = Moved(start, end, until, before, new)
        # Without ripple, the next clip and its keys stay at their project positions.
        # A key exactly on a butt cut could belong to either sound.
        if not ripple and (any(end < t <= until for t in curve.times)
                           or (end in curve.times and any(c.timeline_in_ms == end for c in track.clips))):
            raise ValueError('音量包络与后段冲突，请开启波纹或调整接缝处的关键帧')
        def mapped(at):
            return move(at) if ripple or at <= end else at
        stamps = [mapped(t) for t in curve.times]
        if any(a >= b for a, b in zip(stamps, stamps[1:])):
            raise ValueError('变速后音量包络关键帧会重合，请先调整关键帧')
        if ripple:
            curve = retimed(curve, move, start, end)
        else:
            curve = GainCurve.from_rows([[at, p.db, p.interpolation] for at, p in zip(stamps, curve.points)])
    return {**base, CURVES: {**bank, track.id: {**record, 'manual': curve.rows()}}}


def check_audio_draft(project, draft, fixed):
    """After AV materialization, before push: no lost fades, collisions or overtakes."""
    lanes = {track.id: track for track in project.audio_tracks}
    after = {r['id']: r for r in draft.studio_state.get(TRANSITIONS, ()) if r.get('media') == 'audio'}
    for row in project.studio_state.get(TRANSITIONS, ()):
        if row.get('media') != 'audio' or row.get('track_id') not in lanes:
            continue
        current = after.get(row['id'])
        if not current or any(current.get(k) != row.get(k)
                              for k in ('track_id', 'left_clip_id', 'right_clip_id', 'duration_ms', 'edge')):
            raise _transition_error(lanes[row['track_id']], row)
    for lane in draft.audio_tracks:
        old = lanes.get(lane.id)
        if old is None or old == lane:
            continue
        prior = {c.id: c for c in old.clips}
        active = []
        previous = None
        for clip in lane.clips:
            before = prior.get(clip.id)
            if (lane.id, clip.id) in fixed and before != clip:
                raise ValueError(f'{_where(project, lane, clip)}必须保留原时间，请检查音轨关联')
            active = [c for c in active if c.timeline_out_ms > clip.timeline_in_ms]
            for left in active:
                original = prior.get(left.id)
                overlap = min(left.timeline_out_ms, clip.timeline_out_ms) - clip.timeline_in_ms
                if original and before and overlap <= (min(original.timeline_out_ms, before.timeline_out_ms)
                                                       - max(original.timeline_in_ms, before.timeline_in_ms)):
                    continue
                raise ValueError(f'{_where(project, lane, clip)}变速后与同轨片段'
                                 f'（{left.timeline_in_ms}–{left.timeline_out_ms} 毫秒）重叠，请分轨或关闭波纹')
            if previous and before and previous.timeline_in_ms > before.timeline_in_ms:
                raise ValueError(f'{_where(project, lane, clip)}变速后会改变同轨片段顺序，请分轨或关闭波纹')
            active.append(clip)
            previous = before
