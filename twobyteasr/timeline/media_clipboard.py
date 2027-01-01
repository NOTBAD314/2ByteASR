"""Same-project snapshot of explicit timeline objects, never paths or serialized objects from the OS."""
from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import dataclass, field

from .studio_selection import ClipSelection, expand_linked_selection, _duplicate
from .studio_clip_edit import _working_copy
from .studio_caption_timeline import KEY, locked_caption_speakers


@dataclass
class MediaSnapshot:
    project_id: str
    selection: ClipSelection
    videos: list
    audios: list
    groups: list
    cues: list
    receipts: dict
    translations: dict
    start: int
    manual_ids: frozenset[str] = frozenset()
    origins: dict = field(default_factory=dict)
    terms: dict = field(default_factory=dict)
    annotations: dict = field(default_factory=dict)


def capture(project, selection, locked=()):
    from ..subtitle_rules.subtitle_translation import _migrated_container
    from .semantic_recut import _associated, with_source_captions
    chosen = with_source_captions(project, expand_linked_selection(project, deepcopy(selection)), locked=locked, copying=True)
    if (selection.video_ids - chosen.video_ids or selection.audio_ids - chosen.audio_ids
            or any(t.locked and any(c.linked_video_clip_id in chosen.video_ids for c in t.clips)
                   for t in project.audio_tracks)):
        raise ValueError('选区包含已锁定或已移除的片段，未复制')
    if not chosen.video_ids and not chosen.audio_ids:
        raise ValueError('请先选中时间轴片段')

    def lanes(tracks, ids):
        result = []
        for index, lane in enumerate(tracks):
            clips = [deepcopy(c) for c in lane.clips if c.id in ids]
            if clips:
                shell = copy(lane)
                shell.clips = clips
                result.append((index, shell))
        return result
    videos = lanes(project.video_tracks, chosen.video_ids)
    audios = lanes(project.audio_tracks, chosen.audio_ids)
    groups = [copy(g) for g in project.av_track_groups if g.linked
              and any(g.video_track_id == lane.id for _, lane in videos)]
    cues, receipts, translations = [], {}, {}
    from ..projects.document_read import read_fields
    from .semantic_splice import selected_draft
    state = read_fields(project, 'studio_state')
    if chosen.cue_ids:
        scope = selected_draft(project, chosen.cue_ids)
        source_project = scope[0] if scope else project
        draft = _working_copy(source_project)
        cues = [deepcopy(c) for c in draft.cues if c.id in chosen.cue_ids]
        if len(cues) != len(chosen.cue_ids) or any(c.speaker_id in locked for c in cues):
            raise ValueError('选区含已锁定或已失效的字幕，未复制')
        source = draft.studio_state.get(KEY, {}).get('instances', {})
        records = (_migrated_container(source_project.generation_metadata, source_project.cues)[0] or {}).get('records', {})
        receipts = {c.id: deepcopy(source[c.id]) for c in cues if c.id in source}
        translations = {c.id: deepcopy(records[c.id]) for c in cues if c.id in records}
    start = min([c.timeline_in_ms for _, lane in videos + audios for c in lane.clips]
                + [c.start_ms for c in cues])
    manual = state.get('manual_caption_text') or {} if cues else {}
    protected = frozenset(c.id for c in cues if c.id in manual)
    from .retime_clock import ORIGINS
    bank = state.get(ORIGINS, {})
    origins = {key: deepcopy(bank[key]) for key in chosen.video_ids if key in bank}
    overrides = state.get('term_word_overrides', {}) if cues else {}
    terms = {c.id: deepcopy(overrides[c.id]) for c in cues if c.id in overrides}
    return MediaSnapshot(project.project_id, chosen, videos, audios, groups, cues, receipts, translations,
                         start, protected, origins, terms, {c.id: _associated(draft.studio_state, c.id) for c in cues})


def _restore(tracks, rows):
    # Cutting the last item on a secondary lane can remove the lane itself.
    for index, row in rows:
        if not any(t.id == row.id for t in tracks):
            lane = copy(row)
            lane.clips = []
            tracks.insert(min(index, len(tracks)), lane)


def _targets(tracks, rows, target):
    if not rows:
        return {}
    keys = [t.id for t in tracks]
    offset = keys.index(target) - keys.index(rows[0][1].id) if target else 0
    result = {}
    for _, lane in rows:
        index = keys.index(lane.id) + offset
        if not 0 <= index < len(tracks):
            raise ValueError('目标轨道不足，无法保留多轨相对位置')
        if tracks[index].locked:
            raise ValueError(f'{tracks[index].id} 已锁定，未粘贴')
        result[lane.id] = tracks[index]
    return result


def paste_command(project, data, at, *, target=None, page=None, locked=()):
    if data.project_id != project.project_id:
        raise ValueError('该片段来自其他工程，请在原工程粘贴')
    locks = locked_caption_speakers(project, page, locked)
    if any(c.speaker_id in locks for c in data.cues):
        raise ValueError('目标字幕已锁定，未粘贴')
    pool = {asset.asset_id for asset in project.media_pool}
    if any(c.asset_id not in pool for _, lane in data.videos + data.audios for c in lane.clips):
        raise ValueError('源素材已从媒体池移除')
    from .studio_clip_edit import media_edit_limit
    limits = {asset.asset_id: media_edit_limit(asset) for asset in project.media_pool if asset.duration_ms}
    if any(c.source_out_ms > limits.get(c.asset_id, c.source_out_ms) for _, lane in data.videos + data.audios for c in lane.clips):
        raise ValueError('源素材已换成更短的文件，请重新复制')
    from .semantic_splice import local_command
    local = local_command(project, {cue.id for cue in data.cues}, lambda draft:
                          paste_command(draft, data, at, target=target, page=page, locked=locks))
    if local is not None:
        return local
    draft = _working_copy(project)
    video, audio = draft.video_tracks, draft.audio_tracks
    _restore(video, data.videos)
    _restore(audio, data.audios)
    for group in data.groups:
        if (not any(g.video_track_id == group.video_track_id or g.audio_track_id == group.audio_track_id
                    for g in draft.av_track_groups)
                and any(a.id == group.audio_track_id for a in audio)):
            draft.av_track_groups.append(copy(group))
    present, paired = {t.id for t in project.audio_tracks}, {g.audio_track_id for g in draft.av_track_groups}
    for lane in audio:
        if lane.id not in present and lane.id not in paired and lane.stream_ordinal < 0:
            lane.linked_video_track_id = ''     # it came back alone: its picture lane has gone or does without
    kind, dest = target or ('', '')
    vtarget = dest if kind == 'video' else ''
    if kind == 'audio' and data.videos:
        vtarget = next((g.video_track_id for g in draft.av_track_groups if g.linked and g.audio_track_id == dest), '')
        if not vtarget:
            raise ValueError('请选有联动画面的目标音轨')
    if vtarget and data.videos and not any(v.id == vtarget for v in video):
        raise ValueError('目标视频轨已不存在')
    vmap = _targets(video, data.videos, vtarget)
    videos = [(vmap[lane.id], c) for _, lane in data.videos for c in lane.clips]
    linked = {c.id: lane for lane, c in videos}
    independent = [(i, row) for i, row in data.audios if any(c.linked_video_clip_id not in linked for c in row.clips)]
    atarget = dest if kind == 'audio' and not data.videos else ''
    if atarget and not any(a.id == atarget for a in audio):
        raise ValueError('目标音轨已不存在')
    amap = _targets(audio, independent, atarget)
    audios = []
    for _, lane in data.audios:
        for clip in lane.clips:
            owner = linked.get(clip.linked_video_clip_id)
            if owner is not None:
                target_id = next((g.audio_track_id for g in draft.av_track_groups
                                  if g.linked and g.video_track_id == owner.id), '')
                dest_lane = next((a for a in audio if (a.id == target_id if lane.stream_ordinal < 0 else
                    a.stream_ordinal == lane.stream_ordinal and a.linked_video_track_id == owner.id)), None)
                if dest_lane is None or dest_lane.locked:
                    raise ValueError('对应联动音轨缺失或已锁定，未粘贴')
            else:
                dest_lane = amap[lane.id]
                if dest_lane.stream_ordinal >= 0:
                    raise ValueError('不能把独立声音粘贴到跟随音轨')
            audios.append((dest_lane, clip))
    delta = max(0, int(at)) - data.start
    command = _duplicate(project, draft, videos, audios, data.cues, delta, page, locks, data)
    command.clipboard_selection = command.copied_selection
    return command
